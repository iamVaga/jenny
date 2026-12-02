# Build status

Phase 2 extends the original five-check workflow with seven typed CSV sources, financial-source-only revisions and an atomic, immutable snapshot. It supports twenty check codes, including the original five, cross-source reconciliation checks and customer evidence checks. Customer-level revenue movement, point-in-time cohorts, cash collection and outstanding receivables use Decimal calculations.

Stable finding identities distinguish new, resolved and reopened findings. An absent or inconclusive record does not clear a previous finding. A local worker recomputes stored checks on the configured schedule and records whether the snapshot changed since the previous run. It records results against the uploaded cutoff; it does not fetch data or publish previously sent alerts again.

Pending completion of the original check catalog, intra-period usage and billing schedules, installment and net bank deposit matching, recognized-revenue policy, multimonth cohort aging, row-level reviewer decisions and production security. The fixture benchmark is deterministic and covers five injected anomaly classes. It measures the local import and verification pipeline, rather than real-world detection or browser latency.

## Measured synthetic benchmark

The clean dataset contained 37,174 financial records and the anomalous dataset contained 37,176. Five of five injected anomalies produced matching failed test and record IDs with zero unexpected failures. The clean dataset produced zero false positives over 17,576 reconciliation decisions. Independently calculated MRR and ARR matched exactly at USD 50,104 and USD 601,248.

One measured run on the local Windows Python 3.13 environment imported, verified and persisted the clean dataset in 0.842 seconds and the anomalous dataset in 1.003 seconds. These timings cover import and verification only.

## Phase 3

Implemented explicit payment and deposit allocations, fee-aware net settlement, configurable settlement windows, effective-dated contract proration, evidence explorer with SQLite graph persistence, source-level dependency impact, row-level analyst events, customer candidate scoring and dispositions, all original check IDs on extended reporting-period runs, locally generated investigation summaries, versioned thesis thresholds and PDF/XLSX exports. The existing full recalculation remains authoritative.

The focused independent catalog covers 30 reconciliation cases, including 11 confirmed discrepancies. It obtained 30/30 exact result classifications, zero false positives, 1.00 precision/recall/F1, and validated 46/46 cited source references. Its coverage is limited to the catalog's bank and invoice settlement cases. Additional amendment, allocation, identity, reporting, and monitoring scenarios are exercised in the automated suite.

Remaining gaps include cross-snapshot reuse of approved identity mappings, approval-driven candidate bank matching, complete billing schedule generation, validated incremental financial computation, provider deployment, a Stripe connector, gross margin evidence, production session and retention workflows, and a broader independent anomaly holdout. Phase 3 remains a local analyst MVP.
## Phase 4

Reproduced the archived Phase 3 settlement and volume benchmarks on Windows.
The original 19-test suite initially skipped optional PDF/Excel verification
because ReportLab was unavailable. With the dependency installed into a writable
location, the original suite and new tests pass, including persisted reports.

Delivered a repository audit, corrected duplicated invoice mix reporting, and
added guided CSV/XLSX approval with immutable original bytes and source cells.
Added revocable eight-hour local sessions, same-origin enforcement, and desktop
Chrome coverage for login/logout, upload, mapping, review, file downloads,
revisions and scheduled retesting. Captures use only synthetic financial data.

The separate Phase 4 holdout measured 11/11 expected check statuses, 16/16
valid evidence citations, zero error on six stated financial metrics, 1.0
precision/recall/F1 and zero false positives. It is a small mixed fixture,
not a full independent corpus. The existing 30-case settlement and 37,000-row
volume benchmarks remain available.

Open work includes Stripe synchronization, persistent approved identity
mappings, external AI adapters and consent UI, production tenant lifecycle
and retention, portal provisioning, privacy-conscious operational telemetry,
and deeper independent holdout coverage. Supervised synthetic walkthroughs
are supported. Production security and customer data handling remain unverified.
## Phase 5

The 23-test Phase 4 release was reproduced before changes. Added a Stripe
test-mode GET connector with a fixture transport, bounded pagination/retries,
checkpointed balance reads, scoped polling, and atomic financial publication.
Verified end-to-end fixture polling, evidence, review, revised snapshots and
workspace deletion in desktop Chrome. Added consent-gated provider adapters
with deterministic fallback, reversible versioned identities, owner-only
logical deletion, and opt-in local operational metrics.

Open work includes live Stripe sandbox validation, external provider
verification, organization provisioning and invitations, automatic financial
record retention, production hosting controls and independent review.
Synthetic holdout and benchmark measurements are in BENCHMARK_RESULTS.md.
## Phase 6

Reproduced all 29 Phase 5 tests and seven connected evaluation outcomes before
development. No authorized Stripe, OpenAI or Anthropic keys were configured.

Added declarative Studio rules, named workspace libraries, historical
backtesting, immutable version definitions, approval and assignment, source
evidence, scheduled checks, and automatic evaluation on imported or connected
snapshots. The built-in instruction parser supports a narrow concentration
grammar. A callable compiler hook shares the schema validator. Live
natural-language provider wiring and organization administration remain open.
## Phase 7 release freeze

Added local organization provisioning, recipient-bound invitations, role
scoping, approved library copy as drafts, workspace-level retention and audit
events. Added Studio access to established revenue and receivables metrics
and a persistent snapshot ID allocator. The launch package covers audit,
deployment, evaluation and a three-minute synthetic demo.

Freeze speculative features. Prioritize independently validated customer
requirements and authorized integration, methodology and security review.

## INVARIANT Research Lab

Added read-only, snapshot-scoped research, deterministic claim gating, a consent-gated optional provider and four fictional research fixtures. See RESEARCH_LAB.md for limits and demo instructions.
