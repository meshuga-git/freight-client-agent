# Synthetic evaluation
Backend: **offline**. Split: **heldout**. Packs: 120.

| Metric | Measured |
|---|---|
| classification_accuracy | 1.0 |
| critical_field_accuracy | 0.9444444444444444 |
| all_field_accuracy | 0.94 |
| seeded_recall | 0.9666666666666667 |
| false_alarm_rate | 0.2 |
| straight_through_rate | 0.8 |
| silent_critical_errors | 0 |

## Limitations
- Offline mode uses deterministic text parsing and optional local OCR. Raster suggestions are never treated as grounded source evidence and require review.
- Rule precision is a seeded-error proxy: collateral mismatches and missing-field flags count as false positives unless explicitly seeded.
- Silent critical errors count wrong/missing critical fields in packs that were not routed to review, not independently verified semantic confidence.
- Clean means no seeded validation mismatch; degraded or adversarial clean packs remain in false-alarm denominators.
- Human manual baseline and reviewer time have not been measured; no time-saving claim.
- The original manifest's heldout split is a reused regression split. The separately generated release family runs after tuning, but remains synthetic and template-bounded. No external data or legal classification accuracy is established.

Full per-field/per-rule denominators and 218 failures: `heldout.json`.
