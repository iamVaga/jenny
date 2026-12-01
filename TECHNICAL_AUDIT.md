# Phase 4 technical audit

Scope includes the archived Phase 3 Python server, storage schema, financial
engines, access control, browser application, report generators, benchmarks,
tests, Docker files and documentation. The severity below is relative to a
supervised local pilot. This is an engineering audit of the repository.

| Severity | Component | Reproduction or inspection | Correction and status |
| --- | --- | --- | --- |
| High | Reported invoice mix | Import two recurring invoices with the same ID. Compare FIN-016 to the recurring invoice total. Phase 3 counted both copies in the headline metric despite flagging duplicates. | Withhold invoice mix when period invoices include a nonunique ID. |
| High | Account access | Read the Phase 3 auth handler. Basic credentials were checked per request and no server session could be revoked. | Added hashed, expiring, revocable local sessions and exact-origin protection for session mutations. Basic remains available for existing local clients. TLS and production authentication review remain open. |
| High | Original file provenance | Attempt to upload a workbook with two tabs or a vendor-specific header. The baseline had CSV-only upload and no original worksheet or cell evidence. | Guided CSV/XLSX validation, worksheet selection, explicit formats, preview approval, and persisted source bytes, digest and cell references. |
| High | Tenant lifecycle | Inspect the snapshot and authorization tables. Access is scoped to configured workspace names. Organization provisioning, deletion and retention workflows are absent. | Keep pilot testing on synthetic data. Tenant lifecycle and archival policy remain open. |
| Medium | Contract matching | Upload contracts with overlapping terms or unsupported billing-cycle conventions. Some rows correctly become ambiguous or unsupported. | Keep abstention behavior. Add more independent pricing tests before adopting new billing policies. |
| Medium | Identity decisions | Approve a proposed identity in one snapshot, then upload another snapshot. The decision is an attributed note, rather than a versioned identity rule used by finance. | Reusable mappings, conflict handling, reversal and financial recomputation remain open. |
| Medium | Deployment | Run a pristine installation and request PDF. Optional dependency omission can skip the existing report test. Docker also excludes optional packages. | Report dependencies were installed in a private target for verification. The minimal Docker image still omits PDF/XLSX packages. |
| Medium | External synchronization | Inspect scheduled execution. It reruns a stored upload. There is no Stripe connector, upstream cursor or evidence of live Stripe access. | Preserve the distinction between local retests and live source synchronization. |
| Medium | Evidence and reports | The graph is rendered from snapshot data. Its dependency impact is a conservative description. PDF/XLSX reports summarize evidence, while the underlying graph carries source detail. | Keep full recomputation. Test persisted report outputs and bound browser evidence traversal. |
| Medium | Request limits | The server reads a bounded request into memory and may expand a workbook during parsing. No streamed upload queue or server-wide workload quota exists. | Workbook import caps sheet width, row counts, archive entries and expanded size. Production workload controls remain open. |
| Low | Accuracy claims | Settlement cases and volume injections are synthetic cases. A correct result for those populations does not establish external audit accuracy. | Record dataset size, independent expectations and measured results separately. |

## Reproduction of the archived baseline

- Phase 3 reported 19 tests. The initial Windows reproduction ran 19 tests with
  18 passing and one optional PDF/Excel test skipped because ReportLab was absent.
- All 30 settlement cases matched. Eleven were discrepancy cases. All 46
  evidence references resolved and precision, recall and F1 each measured 1.0.
- The volume benchmark had 37,174 clean rows and 37,176 anomalous rows. Five
  of five planted anomalies were detected and no clean discrepancies were
  reported across 17,576 decisions. Expected ARR and MRR were USD 601,248
  and USD 50,104. Import times were 1.182 s clean and 0.838 s anomalous.
