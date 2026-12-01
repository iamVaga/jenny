# JENNY integration setup and verification

Start the local service from the repository:

```powershell
python -m pip install -r requirements-reports.txt
python app.py --db jenny-connected-demo.sqlite3
```

Open [JENNY](http://127.0.0.1:8080/) and use **Stripe polling** or **CRM integrations**.

## Synthetic CRM walkthrough

1. Select HubSpot or Salesforce and **Synthetic API fixture**. Choose one
   profile from the supplied eight-company archive and save the connection.
   Fixture workspaces are named `CRM fixture <profile>`.
2. Select **Sync CRM now**, then open the resulting snapshot. The first
   Freshworks-inspired fixture contains 50 fictional customers and
   50 fictional agreements, with billing-derived ARR of USD 660,000.
3. Select **Queue synthetic agreement change**. Leave polling running or
   select **Sync CRM now**. Open the new snapshot and inspect **CRM-001**.
   The first fictional agreement increases by USD 50 a month, while the
   subscription price and reconstructed ARR stay unchanged.
4. Open **Trace and review evidence** on the exception to see the CRM and
   billing rows. Snapshot history shows both snapshots and their test
   counts. Disconnect stops polling and preserves published evidence.

The named profiles are synthetic business-model examples. The packaged
fixture uses snapshot 1 of each profile for billing and projects its CRM
reference and contract records into provider-shaped API pages. The queued
change is an additional synthetic event. The fixture does not call providers.

## Authorized provider configuration

Use an authenticated local server with an account file and a separately
authorized test workspace. Keep all credentials in the server environment
or inject them from a secret manager. Browser forms take workspace and
schedule settings only. Restart the process after rotating authorization.

| Priority | Provider setup | Verification |
| --- | --- | --- |
| 1 | Configure the existing Stripe sandbox with `JENNY_STRIPE_KEY` and `JENNY_STRIPE_WORKSPACE`. Use a restricted `rk_test_` credential. | Fixture verified, authorized live call unavailable. |
| 2 | Configure HubSpot with `JENNY_HUBSPOT_TOKEN`, `JENNY_HUBSPOT_WORKSPACE`, and `JENNY_HUBSPOT_TEST_ONLY=1`. Use a read-scoped test-account token. | Provider-shaped fixture verified, authorized live call unavailable. |
| 3 | Configure Salesforce with `JENNY_SALESFORCE_TOKEN`, `JENNY_SALESFORCE_INSTANCE`, `JENNY_SALESFORCE_WORKSPACE`, and `JENNY_SALESFORCE_TEST_ONLY=1`. Use a Developer Edition My Domain HTTPS origin and a read-only API identity. | Provider-shaped fixture verified, authorized live call unavailable. |
| 4 | QuickBooks is deferred until authorized external verification of the first three. | Out of this implementation. |

HubSpot needs read access to companies, deals, and company associations.
Salesforce queries Account and Opportunity using REST v61.0. Install the
test-account field names shown in `crm_connector.py` before using either
connector. Mark an agreement as `confirmed` only after validating commercial
terms and its effective date. Use explicit billing customer and subscription
identifiers. Live Stripe links must use the identifiers emitted by the
Stripe normalization layer, including subscription item IDs where applicable.
Monetary terms must have the same currency and cadence as the billing record.

Credentials are operator-issued bearer tokens. OAuth browser consent,
refresh-token handling, and upstream token revocation are not implemented.
Disconnect stops local polling and clears the CRM source cache. Revoke
provider access at the provider. `TEST_ONLY=1` is operator attestation,
not a provider test-account attestation. The CRM transports issue GET
requests only and do not modify provider data.

## Seed planning

```powershell
python seed_crm_sandbox.py --provider hubspot --profile Freshworks
python seed_crm_sandbox.py --provider hubspot --profile Freshworks --approve <digest> --output freshworks-local.json
```

The first command is a dry-run and prints a content digest. The second
requires the exact digest and a new file path. The generated local payload
retains matching synthetic CRM and billing identifiers. The utility has no
network write path and cannot create a Stripe charge. Remote sandbox account
seeding remains unavailable.

## Synchronization and evidence limits

- CRM polling scans complete, paginated collections so omissions and deletes
  cannot be mistaken for an incremental result. A checkpoint and source cache
  record the last complete scan. CRM API delta synchronization is pending.
- A failed or incomplete run preserves the last complete snapshot and does
  not advance its checkpoint. Historical exports continue to reflect their
  original inputs. Credentials rejected by a provider require reauthorization.
- Only explicit, unique identities and confirmed comparable terms can produce
  a controlled financial mismatch. Closed-won alone, conflicting identities,
  missing agreement terms, potential unbilled services, and uncertain
  amendments or cancellation terms require analyst evidence.
- Linked customer concentration uses billing-derived ARR for confirmed
  comparable links only, separate from whole-snapshot concentration. CRM
  opportunity amounts do not enter verified ARR, MRR, cash collection, or
  customer concentration.
- No provider webhook or instantaneous streaming is enabled.

## Verification commands

`python -m unittest -v` runs the core and connector tests. The CRM tests
exercise all eight profiles across both API shapes, reject ambiguous
associations and repeated cursors, verify safe revoked-token behavior, and
verify snapshot idempotency, event publication, evidence and disconnection.
The full Playwright script in `verify-browser.cjs` additionally exercises
the connected CRM screen and its snapshot comparison.
