# JENNY

JENNY is a local financial verification MVP for historical SaaS revenue and cross-source reconciliation. The default launch is a synthetic-data demo. See [SECURITY.md](SECURITY.md) for authenticated local startup and remaining deployment limitations.

## Start

Requires Python 3.10 or later with SQLite JSON functions. In this folder, run:

```powershell
python app.py
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080). SQLite creates the database on first start. Use `--db PATH` to select a different database. For Docker, run `docker compose up --build`. The container configuration is provided and awaits runtime verification.

## Demo

1. Choose **Load synthetic baseline**. The 500-customer, 24-month fixture reconstructs USD 601,248 ARR and USD 50,104 MRR as of December 31, 2025.
2. Choose **Load synthetic revision**. Open FIN-024 for an invoice price difference or FIN-022 for a bank settlement difference. Expand the row evidence and record a reviewer decision.
3. Open the baseline in **Snapshot history** to reproduce the earlier result.
4. In **Scenario lab**, select the revision and apply 10% ARR loss with a 5× multiple. The stressed value is USD 2,705,616.
5. Download the JSON report or the findings CSV.

## Input and API

The upload accepts UTF-8 CSV. Header names can be mapped before import. Required fields are `id, customer, amount, currency, interval, start, end, kind, reported_active`. Dates use ISO format. End is optional and exclusive. Interval is `monthly` or `annual`. Kind is `recurring` or `one_time`. The seller flag is `yes` or `no`.

Set the reporting start and exclusive end for Phase 2 metrics. The as-of date must fall inside that period. Upload any of the additional files with the snapshot or attach one independently to the latest reporting-period snapshot via API. Use a header-only file to explicitly represent an empty ledger. Omitted ledgers produce insufficient evidence for dependent tests.

| Source | CSV headers |
| --- | --- |
| Customers | `id,name` |
| Contracts | `id,customer,subscription_id,amount,currency,interval,start,end` |
| Invoices | `id,customer,subscription_id,contract_id,amount,currency,date,due_date,kind` |
| Payments | `id,invoice_id,amount,currency,date` |
| Refunds | `id,payment_id,amount,currency,date` |
| Credit notes | `id,invoice_id,amount,currency,date` |
| Bank transactions | `id,payment_id,amount,currency,date` |

Base path is `/api/v1`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /snapshots | List the latest 200 snapshots |
| POST | /snapshots | Import `workspace, name, csv, as_of` with optional `mapping, reported, concentration` |
| POST | /source-preview | Validate `kind, name, csv` independently |
| POST | /financial-sources | Create a revision from `snapshot, kind, name, csv` |
| POST | /synthetic | Generate and import `variant` of `baseline` or `revision` |
| POST | /schedule | Set `snapshot, minutes`; zero disables |
| GET | /snapshots/{id} | Read normalized records, results and review history |
| GET | /snapshots/{id}/report.json | Download snapshot report |
| GET | /snapshots/{id}/findings.csv | Download failed checks |
| POST | /reviews | Append `snapshot, code, decision, note` |
| POST | /scenarios | Evaluate `snapshot, churn, multiple, threshold` |

For a multi-source import, include `period_start, period_end`, optional `materiality`, and a `sources` mapping of source type to `name, csv`. See [FINANCIAL_METHODOLOGY.md](FINANCIAL_METHODOLOGY.md) for definitions.

```powershell
python -m unittest -v
node --check ui.js
python benchmark.py
python benchmark.py --output synthetic
```

The last command writes both datasets and their separate evaluation manifest. Verification never reads that manifest.

See [PROGRESS.md](PROGRESS.md) for current coverage and gaps.

## Phase 3 analyst demonstration

Install optional report dependencies with `python -m pip install -r requirements-reports.txt`, then run `python app.py` and open [the local app](http://127.0.0.1:8080/).

1. Load **ARR investigation**. The claimed ARR is USD 620,000 and reconstructed ARR is USD 601,248. Expand FIN-001, follow the evidence to the subscription and contract records, and record a test review or evidence annotation.
2. Load **revised evidence**. The corrected claim clears FIN-001 and the revised ledgers introduce other exceptions. Use **Continuous testing** to schedule a retest and inspect the upload cutoff and execution result.
3. Open a row-level exception with **Trace and review evidence** to classify it, assign it using an analyst note, or add an annotation. Save a thesis threshold at the baseline snapshot and review its observed history after importing additional evidence.
4. Download PDF or Excel from **Financial tests**. JSON and CSV remain available without optional report packages.

The additional typed CSVs are:

| Source | CSV headers |
| --- | --- |
| Payment allocations | `id,payment_id,invoice_id,amount,currency,date` |
| Deposit allocations | `id,deposit_id,payment_id,amount,fee,currency,date` |
| Financial claims | `id,metric,subject,value` |
| Adjustments | `id,invoice_id,kind,amount,currency,date` |
| Adjustment approvals | `id,adjustment_id,amount,currency,date` |

Optional customer column: `email`. Optional invoice columns: `service_start,service_end`, provided together per row. Extended checks run when selected on a reporting-period upload or when claim or adjustment sources are provided. The claim subject is `workspace` for MRR and retention, a subscription ID for `annualized_subscription`, and a customer ID for `customer_active`.

Phase 3 routes include GET `/snapshots/{id}/evidence?node=metric:arr`, `/snapshots/{id}/thesis`, and `/snapshots/{id}/investigation?code=FIN-001`. POST `/analyst-events` accepts `snapshot,target,action,note` and a candidate row number for identity dispositions. POST `/thesis` accepts `snapshot,metric,threshold`. All routes use the existing `/api/v1` prefix.

Reproduce the expanded case benchmark with `python evaluate_phase3.py` and the volume benchmark with `python benchmark.py`.
## Phase 4 guided import and verification

See [PILOT_GUIDE.md](PILOT_GUIDE.md) for a complete synthetic walkthrough and
[TECHNICAL_AUDIT.md](TECHNICAL_AUDIT.md) for the baseline audit. Use **Guided financial
import** to inspect a CSV or choose a worksheet from an XLSX workbook. Enter
an optional mapping object keyed by canonical field, for example
`{"id":"Subscription ID"}`. Preview each source, approve it, then create
a snapshot with a cutoff and reporting period. Source files and row/cell
references are retained. Mapping templates are stored in the current
browser, and passwords and credentials are never included in templates.

Limits: 12 MB per source, 24 MB per guided request including base64, and
100,000 data rows per source. A sheet begins with one unique header row.
Formulas and error cells in mapped fields must be replaced with values.
The local workflow still supports the original direct CSV form.

Run tests and benchmarks with `python -m unittest -v`,
`python evaluate_phase3.py`, `python evaluate_phase4.py`, and
`python benchmark.py`. For the browser smoke test, install `playwright-core`
locally, point `JENNY_CHROMIUM` at an installed Chromium/Chrome executable,
and run `node verify-browser.cjs`. Set `JENNY_SCREENSHOTS` to a directory to
capture the synthetic evidence workflow and `JENNY_VERIFY_REPORTS=1` to
check PDF and Excel downloads with the reporting dependencies installed.
## Phase 5 connected demo

See [CUSTOMER_ONBOARDING.md](CUSTOMER_ONBOARDING.md), [INVESTOR_DEMO.md](INVESTOR_DEMO.md),
[DATA_HANDLING.md](DATA_HANDLING.md), and [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
Run `python app.py`, open [the local app](http://127.0.0.1:8080/), and choose
**Stripe polling** with the synthetic fixture. Use
`python -m pip install -r requirements-reports.txt` for reports and XLSX.

External model adapters use `JENNY_OPENAI_KEY` plus `JENNY_OPENAI_MODEL`,
or `JENNY_ANTHROPIC_KEY` plus `JENNY_ANTHROPIC_MODEL`. An analyst must grant
workspace consent and authorize each request. No external credentials are
needed for the synthetic workflow. Benchmark results and reproduction commands
are in [BENCHMARK_RESULTS.md](BENCHMARK_RESULTS.md).
## Phase 6 Studio

Run `python -m pip install -r requirements-reports.txt`, then `python app.py`.
Open [JENNY](http://127.0.0.1:8080/) and select an imported or synthetic
snapshot. In Studio, fill in the rule fields or interpret
`Flag customer concentration above 55 percent`. Backtest, save a draft,
approve the version, and assign it. Configured accounts require a separate
reviewer or owner to approve. Local unauthenticated mode permits synthetic
demonstration approval.

Workbook import, Stripe fixture polling, and existing scheduled retests
remain available. A rule evaluates on the next snapshot or scheduled retest;
the saved historical snapshot outcome remains intact. Restore a previous
approved rule by assigning that version again. Library names group rules
within a workspace.

Run `python -m unittest -v` and `python evaluate_phase5.py`. Run
`node verify-browser.cjs` with the browser settings in the Phase 4 section
to reproduce the Studio walkthrough.
## Phase 7 release

Start with `python -m pip install -r requirements-reports.txt`, then
`python app.py --db jenny-demo.sqlite3`. Open [the app](http://127.0.0.1:8080/).
See [the evaluation package](EVALUATION_PACKAGE.md), [three-minute demo](INVESTOR_DEMO.md),
[release audit](RELEASE_AUDIT.md), and [deployment preparation](DEPLOYMENT_PREPARATION.md).

Organization administration uses `POST /api/v1/organization` with the
same-origin authenticated session. Use action `provision` with `name`
and `workspace`, `workspace` with a new workspace name, `invite` with
`recipient` and `role`, `accept` with `token`, `retention` with
`workspace` and `days`, or `audit`. For same-organization rule library
sharing, send action `share` to `POST /api/v1/studio` with the source
`snapshot`, `library`, and destination workspace as `target`.
Approved source definitions copy as drafts and require destination approval.
## Enterprise frontend refresh

Start the existing application with `python app.py --db jenny-demo.sqlite3`.
Open [JENNY locally](http://127.0.0.1:8080/). Choose **Explore synthetic data**
to load the ARR investigation, or **Import data** to open guided import.
The overview uses the selected snapshot for the ARR comparison and status
counts. Select a status count to filter the Financial tests section.

The browser suite captures desktop and mobile overviews and follows the
existing workflow through source evidence, Studio, polling, and exports.
## Financial and CRM integrations

Follow [INTEGRATIONS_GUIDE.md](INTEGRATIONS_GUIDE.md) for the eight-company
fixture walkthrough, authorized test-mode setup, local seed approval, and
integration limitations. CRM polling is read-only and publishes a new
financial snapshot only after complete provider and billing retrieval.

## INVARIANT Research Lab

For the local Buildathon workflow, see [RESEARCH_LAB.md](RESEARCH_LAB.md) for synthetic fixture setup, verification, architecture and the three-minute demo.
