# Supervised JENNY demonstration

## Set up

1. Extract the release into a project directory and install dependencies with
   `python -m pip install -r requirements-reports.txt`.
2. Run `python app.py` and open [the local demo](http://127.0.0.1:8080/). Use
   synthetic data for demonstrations.
3. To exercise roles and sessions, generate the account digest with
   `python app.py --hash-password`, configure a private account file as described
   in SECURITY.md, and launch with `--auth-file PATH`. Use the
   [sign-in page](http://127.0.0.1:8080/login).

## Repeatable demonstration

1. Select **Load ARR investigation** to start a synthetic diligence review.
   The claim is USD 620,000 and the reconstructed ARR is USD 601,248.
2. Open FIN-001 and trace the evidence to the source subscriptions and contracts.
   Add an analyst annotation, then download an exported report.
3. Select **Load revised evidence**. Review the resolved ARR claim and new
   reconciliation exceptions. Configure a local retest under **Continuous testing**.
4. For a separate guided import, open **Guided financial import** and select
   `demo-a.csv` as subscriptions. Inspect, validate and approve it. Enter a new
   synthetic workspace, cutoff **2026-10-31**, start **2026-10-01**, exclusive
   end **2026-11-01**, and claimed ARR **60000**. Open FIN-001 and inspect the
   source-row reference. For a workbook, use those CSV headers in row one and
   choose its worksheet during inspection.

The README lists source headers and mappings. The methodology explains
financial assumptions and when a check withholds a result.

## Pilot feedback form

| Question | Response |
| --- | --- |
| What decision were you trying to make? | |
| Time from opening the app to the first useful finding | |
| Which import or evidence step was unclear? | |
| Which finding did you confirm, reject, or leave unresolved? | |
| Could you reproduce the result from the cited worksheet or CSV row? | |
| Was the PDF or workbook useful for review? | |
| Which missing data source or control blocked your workflow? | |

Record feedback without attaching credentials or financial source rows.

## Current pilot boundaries

This release supports supervised synthetic walkthroughs. Live Stripe
synchronization and external AI providers are unavailable. Approved identity
decisions are not reused automatically. Organization provisioning, retention
and deletion, encrypted deployment, backup restoration verification, and
production security review remain open. Operational telemetry is not enabled.
## Phase 5 connected walkthrough

Follow [INVESTOR_DEMO.md](INVESTOR_DEMO.md) for the synthetic connected
demonstration. For an authenticated sandbox configuration use
[CUSTOMER_ONBOARDING.md](CUSTOMER_ONBOARDING.md), and review
[DATA_HANDLING.md](DATA_HANDLING.md) before configuring any external source.
