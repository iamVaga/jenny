# Financial professional evaluation

JENNY reconstructs SaaS revenue metrics, flags financial discrepancies,
and links findings to source evidence for human review. It supports guided
CSV and XLSX imports, synthetic Stripe polling, rule backtesting, and PDF
and Excel reports. Start with [README.md](README.md) and the
[financial methodology](FINANCIAL_METHODOLOGY.md).

Use `demo-a.csv` and `demo-b.csv` for spreadsheet import, or run
`python benchmark.py --output synthetic` to create the volume fixtures.
The Stripe panel generates its separate fixture dataset in the application.
See [data handling](DATA_HANDLING.md), [security](SECURITY.md), and
[known limitations](KNOWN_LIMITATIONS.md).

## Evaluation checklist

- [ ] Import a synthetic file and verify original row or worksheet evidence.
- [ ] Recompute ARR independently and compare the financial discrepancy.
- [ ] Review a finding, then verify the reviewer and evidence in the report.
- [ ] Backtest an explicit Studio threshold and approve it with a second account.
- [ ] Assign the approved version and verify the fixture poll triggers evaluation.
- [ ] Verify workspace access and exports with a restricted account.

## Analyst questionnaire

1. Which conclusions could you reproduce directly from the cited evidence?
2. Which discrepancies required additional diligence before you could rely on them?
3. Which spreadsheet steps did JENNY replace, and which did you still repeat?
4. What data, approval, or export constraint would block an authorized evaluation?
5. What requirement would justify adopting this workflow?

## Comparison worksheet

| Step | Manual time | JENNY time | Manual outcome | JENNY outcome | Evidence gaps or rework |
| --- | --- | --- | --- | --- | --- |
| Ingestion and mapping | | | | | |
| ARR reconstruction | | | | | |
| Exception review | | | | | |
| Evidence preparation | | | | | |
| Follow-up verification | | | | | |
| Report generation | | | | | |
