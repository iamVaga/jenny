# Supervised analyst onboarding

1. Extract the release. Install optional XLSX/PDF packages using
   `python -m pip install -r requirements-reports.txt`.
2. Start the local synthetic demo with `python app.py`. Open
   [JENNY](http://127.0.0.1:8080/). Use [INVESTOR_DEMO.md](INVESTOR_DEMO.md)
   to walk through evidence review and connected retesting.
3. For an authenticated exercise, run `python app.py --hash-password` and
   create a private local account file using the schema in SECURITY.md.
   Use the role `owner` for deletion tests. Add exact authorized workspace
   names to `workspaces`. Start with `python app.py --auth-file PATH` and
   sign in at [the local sign-in page](http://127.0.0.1:8080/login).
4. For a supervised sandbox test, give a dedicated test workspace a unique
   name. Configure a restricted `rk_test_` credential with read access to
   customers, subscriptions, invoices, charges, refunds, credit notes,
   payouts and balance transactions. Inject it as `JENNY_STRIPE_KEY` and
   set `JENNY_STRIPE_WORKSPACE` to the exact authorized workspace name.
   Start with the authenticated command above. Choose **Stripe test mode**
   in the Stripe polling panel. Keep API keys out of browser fields and
   shell transcripts.
5. Check the **last complete sync** before using a result. Open a finding,
   inspect original references, and document the reviewer decision.

For spreadsheet practice, use `demo-a.csv` as the subscriptions template.
Add a first-row header with the same field names for an Excel worksheet.
See README.md for the additional source schemas. Stripe workspaces and
manually uploaded workspaces have separate snapshot histories.

Running on actual customer information requires documented customer
authorization, independent security review, and signoff on the finance
methodology and retention obligations.
