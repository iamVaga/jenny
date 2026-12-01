# Synthetic verification results

| Run | Population | Result |
| --- | --- | --- |
| Phase 3 settlement | 30 outcomes, 11 discrepancies | 30/30 statuses, 46/46 evidence references, precision/recall/F1 1.00, false-positive rate 0 |
| Phase 4 mixed holdout | 11 outcomes, six financial metrics | 11/11 statuses, 16/16 references, zero financial error, precision/recall/F1 1.00, false-positive rate 0 |
| Phase 5 connected evaluation | Seven outcomes, five numeric comparisons | 7/7 statuses, 7/7 references, zero financial error, precision/recall/F1 1.00, false-positive rate 0 |
| Volume benchmark | 37,174 clean and 37,176 anomalous rows | Five of five planted discrepancies detected, zero clean false positives across 17,576 decisions. Expected and measured ARR USD 601,248 and MRR USD 50,104. |

Measured on the Windows development executor, Phase 5 connected evaluation ran
in approximately 0.16 s. The baseline volume reproduction took 0.84 s clean and
1.08 s anomalous. Times are single-run observations. They exclude external Stripe
latency. The connected evaluation uses synthetic transport, plus analytically
specified expected values for ARR, MRR and net payout difference. The holdouts
do not establish commercial audit accuracy.

Reproduce with `python evaluate_phase3.py`, `python evaluate_phase4.py`,
`python evaluate_phase5.py`, and `python benchmark.py`.
