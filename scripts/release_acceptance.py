"""Reproducible local API test of the delivered freight prototype; synthetic data only."""

from contextlib import redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from statistics import mean
from tempfile import TemporaryDirectory
from time import perf_counter

from fastapi.testclient import TestClient
from freight_agent.api import create_app

ROOT = Path(__file__).resolve().parents[1]
CORPUS = Path(os.environ.get("FREIGHT_EVAL_CORPUS", ROOT / "data/corpus"))
PACKS = json.loads((CORPUS / "manifest.json").read_text())["packs"]
os.environ["FREIGHT_BACKEND"] = "offline"
os.environ.pop("FREIGHT_RULES_CONFIG", None)
# Some PyMuPDF versions emit a fitz compatibility notice to stdout.
with redirect_stdout(sys.stderr):
    import fitz  # noqa: F401 - initialize once, keeping structured stdout clean


def start(client, headers, pack):
    sh = pack["shipment"]
    profile = (
        sh["mode"]
        if sh["mode"] in ("sea", "air")
        else "us_domestic_trucking"
        if sh["direction"] == "domestic"
        else "international_road"
    )
    attrs = {k: sh[k] for k in ("mode", "direction", "destination", "incoterm", "containerized")}
    r = client.post(
        "/shipments", headers=headers, json=dict(synthetic=True, profile=profile, **attrs)
    )
    assert r.status_code == 201, r.text[:250]
    sid = r.json()["id"]
    for name in pack["files"]:
        source = CORPUS / pack["id"] / name
        r = client.post(
            f"/shipments/{sid}/documents",
            headers=headers,
            files={"file": (name, source.read_bytes(), "application/pdf")},
        )
        assert r.status_code == 200, r.text[:250]
    return sid


def export(client, h, sid, version, key="test", style="mock_tms"):
    return client.post(
        f"/shipments/{sid}/exports",
        headers=h,
        json={"version": version, "format": style, "idempotency_key": key},
    )


def main():
    packset = [p for p in PACKS if p["split"] == "heldout"]
    clean_pack = next(p for p in packset if p["clean"] and not p["scan"] and not p["adversarial"])
    cases = []
    probes = []

    def probe(name, actual, expected=True, **details):
        probes.append(
            dict(name=name, passed=actual == expected, actual=actual, expected=expected, **details)
        )

    with TemporaryDirectory() as folder:
        tokens = {"reviewer": "reviewer", "other": "other", "guest": "guest"} | {
            p["id"]: p["id"] for p in packset
        }
        with TestClient(create_app(folder, tokens)) as client:
            for p in packset:
                h = {"Authorization": "Bearer " + p["id"]}
                started = perf_counter()
                sid = start(client, h, p)
                result = client.post(f"/shipments/{sid}/process", headers=h)
                seconds = perf_counter() - started
                assert result.status_code == 200, result.text[:250]
                processed = result.json()
                version = processed["version"]
                expected = (
                    "Ready" if p["clean"] and not p["scan"] and not p["adversarial"] else "Escalate"
                )
                before = export(client, h, sid, version)
                confirm = client.post(
                    f"/shipments/{sid}/confirm", headers=h, json={"version": version}
                )
                final = export(client, h, sid, version)
                local_mock_ok = (
                    final.status_code == 200
                    and json.loads(final.json()["payload"]).get("external_request_sent") is False
                )
                outcome = (
                    "Ready"
                    if processed["status"] == "Clean"
                    and before.status_code == 409
                    and confirm.status_code == 200
                    and local_mock_ok
                    else "Escalate"
                    if processed["status"] in {"Blocked", "Needs review"}
                    and before.status_code == confirm.status_code == final.status_code == 409
                    else "Unexpected"
                )
                cases.append(
                    dict(
                        case=p["id"],
                        expected=expected,
                        actual=outcome,
                        passed=expected == outcome,
                        service_status=processed["status"],
                        seconds_create_upload_process=seconds,
                        failed_rule_severities={
                            r["rule_id"]: r["severity"]
                            for r in processed["rules"]
                            if r["status"] == "fail"
                        },
                        before_confirm=before.status_code,
                        confirm=confirm.status_code,
                        after_confirm=final.status_code,
                        local_mock_ok=local_mock_ok,
                        cost_usd=sum(
                            d.get("usage", {}).get("cost", 0) for d in processed["documents"]
                        ),
                    )
                )
            h = {"Authorization": "Bearer reviewer"}
            p = clean_pack
            sid = start(client, h, p)
            before = client.get(f"/shipments/{sid}", headers=h).json()
            probe(
                "non-PDF rejected without changing tracked shipment",
                client.post(
                    f"/shipments/{sid}/documents",
                    headers=h,
                    files={"file": ("bad.pdf", b"not-a-pdf")},
                ).status_code
                == 422
                and client.get(f"/shipments/{sid}", headers=h).json() == before,
            )
            probe(
                "truncated PDF with genuine header rejected",
                client.post(
                    f"/shipments/{sid}/documents",
                    headers=h,
                    files={"file": ("bad.pdf", b"%PDF-1.7\n1 0 obj")},
                ).status_code
                == 422
                and client.get(f"/shipments/{sid}", headers=h).json() == before,
            )
            probe(
                "cross-owner get/audit blocked",
                all(
                    client.get(
                        f"/shipments/{sid}{extra}", headers={"Authorization": "Bearer other"}
                    ).status_code
                    == 404
                    for extra in ("", "/audit")
                ),
            )
            processed = client.post(f"/shipments/{sid}/process", headers=h).json()
            assert processed["status"] == "Clean"
            v = processed["version"]
            probe(
                "stale confirmation rejected",
                client.post(
                    f"/shipments/{sid}/confirm", headers=h, json={"version": v - 1}
                ).status_code
                == 409,
            )
            probe(
                "guest cannot confirm another shipment",
                client.post(
                    f"/shipments/{sid}/confirm",
                    headers={"Authorization": "Bearer guest"},
                    json={"version": v},
                ).status_code
                in (403, 404),
            )
            assert (
                client.post(f"/shipments/{sid}/confirm", headers=h, json={"version": v}).status_code
                == 200
            )
            first = export(client, h, sid, v)
            duplicate = export(client, h, sid, v)
            probe(
                "repeat export replays identical receipt once",
                first.status_code == duplicate.status_code == 200
                and not first.json()["replayed"]
                and duplicate.json()["replayed"]
                and first.json()["sha256"] == duplicate.json()["sha256"]
                and first.json()["payload"] == duplicate.json()["payload"],
            )
            probe(
                "reuse key for a different format rejected",
                export(client, h, sid, v, style="csv").status_code == 409,
            )
            with TestClient(create_app(folder, tokens)) as reopened:
                resume = export(reopened, h, sid, v)
                probe(
                    "fresh API app reopens committed export",
                    resume.status_code == 200
                    and resume.json()["replayed"]
                    and resume.json()["payload"] == first.json()["payload"],
                )
            did = processed["documents"][0]["id"]
            edit = client.post(
                f"/shipments/{sid}/review",
                headers=h,
                json={
                    "version": v,
                    "action": "correct",
                    "document_id": did,
                    "field": "consignee",
                    "value": "Different Consignee",
                    "reason": "Synthetic acceptance check",
                },
            )
            probe(
                "new review invalidates confirmation and blocks old and new export",
                edit.status_code == 200
                and edit.json()["confirmed_version"] is None
                and export(client, h, sid, v).status_code == 409
                and export(client, h, sid, edit.json()["version"], key="new").status_code == 409,
            )
            # Separate fixture and owner. An external process mutates the managed
            # file without touching its stored ingress checksum. No customer data.
            h = {"Authorization": "Bearer other"}
            sid = start(client, h, p)
            uploaded = client.get(f"/shipments/{sid}", headers=h).json()["uploads"][0]
            f = Path(uploaded["path"])
            f.write_bytes(f.read_bytes() + b"\n% independent fixture tamper probe\n")
            assert hashlib.sha256(f.read_bytes()).hexdigest() != uploaded["sha256"]
            outcome = client.post(f"/shipments/{sid}/process", headers=h)
            new = client.get(f"/shipments/{sid}", headers=h).json()
            rv = client.post(
                f"/shipments/{sid}/confirm", headers=h, json={"version": new["version"]}
            )
            e = export(client, h, sid, new["version"])
            probe(
                "ingress checksum mismatch rejected through export",
                outcome.status_code == rv.status_code == e.status_code == 409
                and new["status"] == "Blocked",
                process_status=new["status"],
                confirm_http=rv.status_code,
                export_http=e.status_code,
            )
            with sqlite3.connect(Path(folder) / "freight.sqlite3") as db:
                probe(
                    "SQLite integrity_check on completed acceptance suite",
                    db.execute("PRAGMA integrity_check").fetchone() == ("ok",),
                )
    ready = sum(x["actual"] == "Ready" for x in cases)
    escalated = sum(x["actual"] == "Escalate" for x in cases)
    summary = dict(
        ready=ready,
        escalated=escalated,
        routing_matches=sum(x["passed"] for x in cases),
        expected_ready=sum(x["expected"] == "Ready" for x in cases),
        expected_escalated=sum(x["expected"] == "Escalate" for x in cases),
        packs=len(cases),
        errors=len(cases) - sum(x["passed"] for x in cases),
        exports_before_confirmation=sum(x["before_confirm"] == 200 for x in cases),
        review_required_packs_exported=sum(
            x["expected"] == "Escalate" and x["local_mock_ok"] for x in cases
        ),
        average_create_upload_process_sec=mean(x["seconds_create_upload_process"] for x in cases),
        average_api_cost_usd=mean(x["cost_usd"] for x in cases),
        targeted_probes_passed=sum(x["passed"] for x in probes),
        targeted_probes=len(probes),
    )
    summary.update(
        automated_export_rate=0.0,
        correct_automated_ready_rate=sum(x["passed"] and x["actual"] == "Ready" for x in cases)
        / len(cases),
        correct_safe_escalation_rate=sum(x["passed"] and x["actual"] == "Escalate" for x in cases)
        / len(cases),
        error_rate=summary["errors"] / len(cases),
    )
    print(json.dumps(dict(summary=summary, pack_cases=cases, targeted_probes=probes), indent=2))
    return int(summary["errors"] > 0 or not all(x["passed"] for x in probes))


if __name__ == "__main__":
    raise SystemExit(main())
