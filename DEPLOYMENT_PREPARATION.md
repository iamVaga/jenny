# Deployment preparation

Use `python -m pip install -r requirements-reports.txt` for workbook and PDF
support and `python app.py --auth-file PATH --db PATH` for an authenticated
local evaluation. Use a dedicated database for synthetic demonstrations.

| Control | Operator requirement |
| --- | --- |
| Configuration and secrets | Store the account file and isolated SQLite data outside the code release. Inject restricted Stripe and provider credentials server-side through the deployment secret manager. Rotate and revoke at the issuer. |
| TLS and sessions | Keep the bundled HTTP app on loopback. Before deployment, implement and verify managed TLS, Secure session cookies, trusted proxy and origin handling, session revocation, and an unauthenticated access review. |
| Encryption | Encrypt database storage, originals, temporary exports and backups using customer-approved key handling. SQLite files are unencrypted by default. |
| Backup and recovery | Stop writes before a file copy or use the SQLite online backup API. Encrypt the backup, document deletion schedules, and test restoration in an isolated environment before relying on it. |
| Monitoring | Review sync failures, authentication failures, organization audit events and retention operations. Keep financial amounts, source files, secrets and invitation tokens out of logs. |
| Retention | Document the legal retention policy with the customer. This build expires inactive workspaces in full. Coordinate media erasure and backup expiry separately. |
| Dependency review | In the release environment, run `python -m pip_audit -r requirements-reports.txt` with a current advisory database and scan the chosen container base and browser tooling. Record the results and resolve material findings. |
| Incident response | Pause polling, isolate the app and backups, revoke secrets and sessions, retain audit evidence, and follow the documented reporting and recovery process. |

An independent security review and production configuration verification are
required before deploying or handling confidential financial data.
