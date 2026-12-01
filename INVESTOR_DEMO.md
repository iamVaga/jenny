# Connected synthetic demonstration

Open the app locally and leave the process running. The browser workflow can
be reproduced from a new local database.

1. In **Stripe polling**, keep **Synthetic Stripe sandbox**, **Synthetic Stripe
   fixture**, a nonzero interval, and claimed ARR of **USD 6,800**. Choose
   **Save connection**, then **Sync now**. Open the complete snapshot.
2. Open FIN-001. JENNY reconstructs MRR of **USD 500** and ARR of **USD 6,000**.
   Trace the **USD 800** discrepancy from the finding to the source
   subscription items.
3. Choose the fixture investigation provider, grant workspace consent, select
   a source reference, and authorize the request. The synthetic draft shows
   validated citations beside locally verified financial values.
4. Record a reviewer annotation or confirmed decision, then download a PDF or
   Excel report. Install the optional reporting packages first.
5. Choose **Queue synthetic payout event**. Let the local polling worker run,
   then choose **Refresh sync history**. Open the new complete snapshot.
   STRIPE-001 flags a **USD 2** discrepancy between the new payout and the
   associated net balance transactions. No spreadsheet upload is used.

The browser automation generates evidence and sync screenshots in the
directory named by `JENNY_SCREENSHOTS`. It uses a disposable database and
synthetic credentials. The fixture demo performs no external transmission.
## Three-minute presentation

Preflight with a fresh synthetic database, configured analyst and reviewer
logins, the application open in both sessions, and report dependencies
installed. Rehearse with `node verify-browser.cjs` before presenting.

| Time | Narration and action |
| --- | --- |
| 0:00–0:30 | Ingest the synthetic subscription CSV or sync the Stripe fixture with a USD 6,800 claim. Open the USD 6,000 reconstruction and USD 800 discrepancy. |
| 0:30–1:00 | Trace FIN-001 to source subscription rows, generate the labeled fixture investigation, and record an analyst decision. |
| 1:00–1:45 | In Studio, interpret a rule that flags concentration above 55%. Backtest, save, approve in the reviewer session, and assign in the analyst session. |
| 1:45–2:30 | Queue the synthetic payout event. After the poll, open the new snapshot and show the USD 2 payout finding and custom rule outcome. |
| 2:30–3:00 | Download the report and point to its source evidence and approval history in the app. State that Stripe and AI use fixtures in this demonstration. |
