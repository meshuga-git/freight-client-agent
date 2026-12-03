# Synthetic evaluation
Backend: **offline**. Split: **dev**. Packs: 60.

| Metric | Measured |
|---|---|
| classification_accuracy | 0.9914893617021276 |
| critical_field_accuracy | 0.9086651053864169 |
| all_field_accuracy | 0.8779527559055118 |
| seeded_recall | 1.0 |
| false_alarm_rate | 0.26666666666666666 |
| straight_through_rate | 0.7333333333333333 |
| silent_critical_errors | 0 |

## Limitations
- Offline mode uses deterministic text parsing and optional local OCR. Raster suggestions are never treated as grounded source evidence and require review.
- Rule precision is a seeded-error proxy: collateral mismatches and missing-field flags count as false positives unless explicitly seeded.
- Silent critical errors count wrong/missing critical fields in packs that were not routed to review, not independently verified semantic confidence.
- Clean means no seeded validation mismatch; degraded or adversarial clean packs remain in false-alarm denominators.
- Human manual baseline and reviewer time have not been measured; no time-saving claim.
- The original manifest's heldout split is a reused regression split. The separately generated release family runs after tuning, but remains synthetic and template-bounded. No external data or legal classification accuracy is established.

Full per-field/per-rule denominators and 281 failures: `dev.json`.
