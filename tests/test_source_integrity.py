"""Lifecycle checks through real HTTP handlers and a fresh local store."""

import hashlib
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from freight_agent.api import create_app


CORPUS = Path(__file__).resolve().parents[1] / "data/corpus/pack-061"
HEADERS = {"Authorization": "Bearer alice"}


def post(client, sid, step, **body):
    return client.post(f"/shipments/{sid}/{step}", headers=HEADERS, json=body)


def export(client, sid, version, key="receipt"):
    return post(client, sid, "exports", version=version, format="mock_tms", idempotency_key=key)


def load(client):
    sid = client.post("/shipments", headers=HEADERS, json={"synthetic": True}).json()["id"]
    for name in ("bill_of_lading.pdf", "invoice.pdf", "packing_list.pdf"):
        data = (CORPUS / name).read_bytes()
        response = client.post(
            f"/shipments/{sid}/documents",
            headers=HEADERS,
            files={"file": (name, data, "application/pdf")},
        )
        assert response.status_code == 200, response.text
    return sid, response.json()


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("FREIGHT_BACKEND", "offline")
    monkeypatch.delenv("FREIGHT_RULES_CONFIG", raising=False)
    with TestClient(create_app(tmp_path, {"alice": "alice"})) as client:
        yield client


@pytest.mark.parametrize("step", ["process", "review", "confirm", "export", "replay", "page"])
def test_mutation_blocks_lifecycle(local, tmp_path, step):
    sid, uploaded = load(local)
    path = Path(uploaded["uploads"][0]["path"])
    original = path.read_bytes()
    if step != "process":
        result = post(local, sid, "process")
        assert result.json()["status"] == "Clean", result.text
    state = uploaded if step == "process" else result.json()
    version = state["version"]
    if step in ("export", "replay"):
        assert post(local, sid, "confirm", version=version).status_code == 200
    if step == "replay":
        assert export(local, sid, version).status_code == 200
    path.write_bytes(original + b"\n% changed source bytes\n")
    if step == "page":
        response = local.get(
            f"/shipments/{sid}/pages/{state['documents'][0]['id']}/1", headers=HEADERS
        )
    elif step in ("export", "replay"):
        response = export(local, sid, version)
    elif step == "review":
        response = post(
            local,
            sid,
            "review",
            version=version,
            action="override",
            reason="Must not override checksum",
            rule_id="SOURCE",
        )
    else:
        response = post(local, sid, step, **({} if step == "process" else {"version": version}))
    assert response.status_code == 409
    assert "integrity check failed" in response.json()["detail"]
    with TestClient(create_app(tmp_path, {"alice": "alice"})) as reopened:
        stopped = reopened.get(f"/shipments/{sid}", headers=HEADERS).json()
        assert stopped["status"] == "Blocked" and stopped["version"] == version + 1
        assert stopped["confirmed_version"] is None and not stopped["processed"]
        assert not stopped["documents"]
        assert stopped["source_integrity_errors"][0]["reason"] == "checksum_mismatch"
        assert post(reopened, sid, "process").status_code == 409
        audit = reopened.get(f"/shipments/{sid}/audit", headers=HEADERS).json()
        assert sum(row["step"] == "source_integrity_block" for row in audit) == 1
        path.write_bytes(original)
        assert export(reopened, sid, stopped["version"], key="after-restore").status_code == 409
        new = post(reopened, sid, "process").json()
        assert new["status"] == "Clean" and new["source_integrity_errors"] == []
        assert (
            new["processed_sources"][uploaded["uploads"][0]["id"]]
            == hashlib.sha256(original).hexdigest()
        )
        assert export(reopened, sid, new["version"], key="after-restore").status_code == 409
    with sqlite3.connect(tmp_path / "freight.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM exports").fetchone()[0] == (step == "replay")
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_parser_consumes_sealed_bytes_and_late_drift_blocks(local, monkeypatch):
    import docpipe

    sid, state = load(local)
    path = Path(state["uploads"][0]["path"])
    original = path.read_bytes()
    real = docpipe.process_pdf
    observed = []

    def mutate(filename, *args, **kwargs):
        if Path(filename) == path:
            path.write_bytes(original + b"\n% changed after preflight\n")
            observed.append(kwargs["source_bytes"] == original)
        return real(filename, *args, **kwargs)

    monkeypatch.setattr(docpipe, "process_pdf", mutate)
    assert post(local, sid, "process").status_code == 409
    assert observed == [True]
    assert local.get(f"/shipments/{sid}", headers=HEADERS).json()["documents"] == []


def test_missing_source_blocks_before_parsing(local, monkeypatch):
    import docpipe

    sid, state = load(local)
    Path(state["uploads"][-1]["path"]).unlink()
    monkeypatch.setattr(docpipe, "process_pdf", lambda *a, **k: pytest.fail("parser was reached"))
    assert post(local, sid, "process").status_code == 409
    blocked = local.get(f"/shipments/{sid}", headers=HEADERS).json()
    assert blocked["source_integrity_errors"][0]["reason"] == "source_unavailable"


def test_legacy_processed_state_requires_fresh_processing(local):
    store = local.app.state.store
    sid, _ = load(local)
    old = post(local, sid, "process").json()
    assert post(local, sid, "confirm", version=old["version"]).status_code == 200
    with store.transaction() as db:
        state = store._get(db, sid, "alice")
        del state["processed_sources"]
        store._save(db, state)
    assert export(local, sid, old["version"]).status_code == 409
    blocked = store.get(sid, "alice")
    assert blocked["source_integrity_errors"] == [{"reason": "unverified_processing_snapshot"}]
    new = post(local, sid, "process").json()
    assert new["status"] == "Clean" and new["confirmed_version"] is None


def test_ocr_suggestions_are_always_review_required(local, monkeypatch):
    import docpipe.pipeline as pipeline
    import fitz

    monkeypatch.setattr(
        pipeline,
        "scan_text",
        lambda *a: "COMMERCIAL INVOICE\nTotal: 100\nCurrency: USD\nConsignee: Acme",
    )
    sid, _ = load(local)
    with fitz.open() as pdf:
        pdf.new_page()
        blank = pdf.tobytes()
    assert (
        local.post(
            f"/shipments/{sid}/documents",
            headers=HEADERS,
            files={"file": ("scan.pdf", blank, "application/pdf")},
        ).status_code
        == 200
    )
    result = post(local, sid, "process").json()
    doc = result["documents"][-1]
    assert doc["type"] == "invoice" and doc["fields"]["total"]["model"] == "local-tesseract"
    assert not doc["fields"]["total"]["grounded"] and result["status"] == "Blocked"
    assert post(local, sid, "confirm", version=result["version"]).status_code == 409


def test_receipt_get_never_creates_export_and_rechecks_source(local):
    sid, uploaded = load(local)
    state = post(local, sid, "process").json()
    version = state["version"]
    assert post(local, sid, "confirm", version=version).status_code == 200

    def receipt():
        return local.get(
            f"/shipments/{sid}/exports/receipt",
            headers=HEADERS,
            params={"version": version, "format": "mock_tms"},
        )

    assert receipt().status_code == 404
    written = export(local, sid, version)
    assert written.status_code == 200 and not written.json()["replayed"]
    assert receipt().json()["payload"] == written.json()["payload"]
    p = Path(uploaded["uploads"][0]["path"])
    p.write_bytes(p.read_bytes() + b"\n% changed after export\n")
    assert receipt().status_code == 409
    audit = local.get(f"/shipments/{sid}/audit", headers=HEADERS).json()
    assert sum(row["step"] == "export" for row in audit) == 1


def test_concurrent_exact_export_commits_once(local):
    from concurrent.futures import ThreadPoolExecutor

    sid, _ = load(local)
    version = post(local, sid, "process").json()["version"]
    assert post(local, sid, "confirm", version=version).status_code == 200
    with ThreadPoolExecutor(max_workers=6) as workers:
        responses = list(workers.map(lambda _: export(local, sid, version), range(6)))
    assert all(r.status_code == 200 for r in responses)
    receipts = [r.json() for r in responses]
    assert len({r["sha256"] for r in receipts}) == 1
    assert sum(not r["replayed"] for r in receipts) == 1
