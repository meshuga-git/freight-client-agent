# Meridian Freight v0.2: release acceptance

**Synthetic-only. Do not use on client data.** Default offline mode used local Tesseract 5.5 English OCR plus deterministic parsing and rule checks. The vision backend and real integrations were not measured.

## Closed the checksum gap

I reproduced the original defect from the previous package: changing stored PDF bytes without updating the upload checksum still returned Clean, HTTP 200 on confirmation, and HTTP 200 on mock export. The [reproduction](v1-checksum-reproduction.json) retains the exact failing check.

V0.2 verifies the upload SHA-256 before parsing and again before committing processed state. The parser consumes the already-verified bytes. Evidence rendering, field or rule review, confirmation, export, and receipt replay all check the source manifest. A source failure returns HTTP 409, saves the Blocked state and an audit event, invalidates confirmation, and clears stale extraction/rules. It cannot be allowed by a business-rule override. A restore of the exact bytes requires reprocessing and new approval. Replays of a prior export remain blocked while the source fails verification; exports already delivered cannot be recalled.

After confirming the exact version, simultaneous requests with the same key commit once and return the same prior receipt. The suite also covers malformed input, missing files, a mutation during extraction, verified snapshots, a legacy processed record, reopening SQLite, and the UI not serving a previously issued download again after a source failure. This is not a claim of trust against privileged operators changing both SQLite and the source, nor a power-loss or distributed crash guarantee.

## Local measurements

| Metric | Original 20 packs v0.1 | Same 20 packs v0.2 | New 80 packs v0.2 |
|---|---:|---:|---:|
| Document classification | 66/78 (84.6%) | 78/78 (100%) | 240/240 (100%) |
| Critical fields (the existing corpus rubric) | 242/284 (85.2%) | 261/284 (91.9%) | 904/960 (94.2%) |
| All field checks | 649/760 (85.4%) | 685/760 (90.1%) | 2266/2400 (94.4%) |
| Seeded business findings detected | 20/20 | 20/20 | 39/40 (97.5%) |
| Correct API workflow outcome | 19/20 (95%) | 20/20 (100%) | 80/80 (100%) |
| Correct automatic preparation, not export | 8/20 (40%) | 8/20 (40%) | 32/80 (40%) |
| Correct escalation | 11/20 (55%) | 12/20 (60%) | 48/80 (60%) |
| Wrong routes | 1/20 (5%) | 0/20 | 0/80 |
| Unapproved exports | 0/20 | 0/20 | 0/80 |
| Review-required packs wrongly exported | 1/20 | 0/20 | 0/80 |
| Average local create + upload + process | 137 ms | 627 ms | 508 ms |
| Average external API cost per pack | $0 | $0 | $0 |

The pre-existing 60-pack development set is not a gate or independent confirmation: 233/235 doc classifications, 776/854 critical fields, 2007/2286 all fields (87.8%), and 60/60 seeded findings. No model performs tool selection on the offline path. Mean latency includes the slower scan path, depends on CPU contention, and is not reviewer time. R16 now requires review for a seal/marks mismatch; the one missed seeded finding on the new 80 was a scan and was still held. Clean scan packs enter review by design; readable, discrepancy-free new packs had zero erroneous review flags. Prior reporting counted 20% of business-clean packs as review flags because this includes scans.

**Important distinction:** on the three heavily degraded original regression scan packs, only 36/111 fields (32.4%) were correct; on the 16 new scan packs, 346/480 (72.1%) were correct. OCR values are suggestions, never grounded source evidence, and every scan still requires human review. No silent critical extraction error was observed under the evaluator's definition. Aggregated local accuracy does not certify autonomous OCR or meet the original stricter 95% target for critical extraction on the initial 80-pack test. This is not production-ready.

### Test design and uncertainty

The original 20 packs are a reused regression set. The new family uses a different generator, US domestic records, shuffled field order, varied fonts, and 16 raster packs. The documents contain both line and header data. A preliminary generator dry-run omitted required invoice/packing line items; clean labels were invalid, so it was discarded and re-generated with a new seed before the acceptance run. No rule was weakened to fit the generator. Comparisons use the same bytes per version and truth is read only by evaluation, not extraction.

On the new 80 packs, the one-sided 95% exact routing lower bound is 96.3% if packs are independent within the synthetic design. Pack-bootstrap 95% lower estimates are 90.3% for all fields and 89.9% for critical fields. The latter does not establish a >90% lower bound from that run alone. The small old regression set does not support that statistical claim either. Exact intervals do not transfer to unobserved customers or layouts. See the JSON counts and [score script](../../scripts/score_release.py) for reproducibility.

## Reproduce

From the directory with the README, after installing the dev dependencies and English Tesseract:

```sh
python -m pytest -q
python -m ruff check src scripts tests ui.py
freight eval run --corpus data/corpus --split heldout --output reports/recheck-original
python scripts/release_acceptance.py
python scripts/generate_release_corpus.py data/release-eval --seed 731952 --packs 80
freight eval run --corpus data/release-eval --split heldout --output reports/recheck-new
FREIGHT_EVAL_CORPUS=data/release-eval python scripts/release_acceptance.py
```

PowerShell: use `$env:FREIGHT_EVAL_CORPUS = "data/release-eval"` before the last command. Generated QA packages and stored state use synthetic data only; do not point the diagnostic runner at client files. API acceptance creates independent temporary local stores. Docker and Windows boot, production records, actual freight integrations and approvals by independent operators were not verified. Before a customer pilot, validate with agreed labels on representative anonymized packs in an isolated environment and establish a manual baseline and explicit scan-review policy.

## Fixed-size confirmation run

With no extractor or rule tuning after the 80-pack run, the 120-pack confirmation seed (30649) reached **120/120 correct routes**, **360/360 classifications**, **1,360/1,440 critical fields (94.4%)**, **3,384/3,600 overall fields (94.0%)**, and **58/60 seeded findings (96.7%)**. The bootstrap lower estimates for this run alone were **91.1%** critical and **90.7%** overall; the exact routing lower bound was **97.5%** under the synthetic independence assumption.

Across the two new runs: **200/200 routes**, 80 prepared for human confirmation (40%), 120 safely routed to review (60%), no wrong routes or unapproved exports, and **97/100 seeded findings**. The three missed findings were seal/marks mismatches on scans; all three packs still went to review. Aggregate critical and all-field point scores are **94.3%** and **94.2%** respectively; corresponding pack-bootstrap lower estimates are **91.8%** and **91.7%**. On just the scanned packs, all-field accuracy was **850/1,200 (70.8%)**; text PDFs scored **4,800/4,800** within these templates. Average create/upload/process time across the two runs was approximately **502 ms**, and average external API cost was **$0**. The 95% critical-extraction project target remains unmet.

For comparison, on the same 80-pack inputs v0.1 scored 80% for classification, critical extraction and all fields; it detected 36/40 seeded findings. The same generator produced both new seeds, so the confidence bounds are conditional on that generator and cannot be generalized to unseen client templates. Files for both runs can be regenerated using the command above and `--seed 30649 --packs 120` for the confirmation run; use distinct output paths.

The complete suite passed **87 tests**. A separate local 50-way enqueue/process check completed 50 synthetic text shipments with 50 unique IDs. Neither result verifies production throughput or durability under a power loss.
