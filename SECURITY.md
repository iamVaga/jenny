# Security

The prototype binds to loopback by default and the Docker port publishes only on loopback. HTTP reads validate the local host and writes validate host and origin. Data stays in a local SQLite database. Queries are parameterized, request size is bounded, and the interface treats imported strings as text.

The default launch assumes a trusted local user and synthetic data. To exercise authenticated workspace access locally, generate a salted PBKDF2 password digest:

```powershell
python app.py --hash-password
```

Create a private `accounts.json` outside the source tree with account names as keys. Each entry needs a `password_hash` copied from the command and a `workspaces` array of exact workspace names.

```json
{"analyst": {"password_hash": "paste-the-generated-value", "workspaces": ["Synthetic SaaS demo"]}}
```

```powershell
python app.py --auth-file C:\path\to\accounts.json
```

The browser prompts for HTTP Basic credentials. The server restricts snapshot lists, reads, uploads, attachments, exports, reviews, scenarios and schedules to the assigned workspace names. The current authorization model grants equal permissions to all assigned users. Keep the endpoint local. HTTP Basic on this loopback server does not have TLS, logout, request rate limits, or a production session lifecycle. SQLite files are readable by principals with OS access. Customer pilots still require scoped roles, review actor attribution, retention and deletion controls, TLS, encryption at rest, backups, and a deployment security review.

## Phase 3 controls

Accounts can specify `role` as `analyst`, `reviewer`, or `viewer`. Existing configurations default to analyst. Reviewers may submit reviews and evidence events; viewers have read-only access. Scoped evidence, thesis and export routes check workspace access. Repeated unsuccessful Basic authentication attempts are throttled globally in the local process. Analyst evidence events retain server-attributed identities when authenticated and otherwise use the local demo actor.

The workbook sets cells to explicit text and the PDF escapes uploaded text. Investigation summaries run locally by default; the optional callable adapter requires an affirmative authorization argument, validates response shape and accepts only cited IDs drawn from the authorized input. The application has no configured external provider or outbound financial connector.

Keep the app local. Production sessions, granular permissions, durable rate-limit state, deletion and retention workflows, deployment audit controls, TLS, encrypted storage and backup verification remain open.
## Phase 4 local sessions and upload limits

Use `/login` with a configured account file. A random bearer value is stored in an HttpOnly, SameSite=Strict cookie and only its hash is persisted server-side. Sessions expire after eight hours. Logout revokes the current token, and account configuration changes invalidate existing tokens after restart. Cookie-authenticated writes require the exact local Origin. HTTP Basic remains supported for local compatibility and must not be exposed as a public service.

Guided imports accept only CSV and XLSX, with bounded request and file sizes,
worksheet dimensions, and expanded archive size. The workbook reader rejects
macros, known external references, embedded objects, XML declarations of
entities, and formula or error cells in mapped fields. Validation is repeated
on commit. Original uploaded bytes and source-row mappings are stored in
SQLite. Backups contain that same financial data.

For a consistent local backup, stop the application before copying its
database, or use SQLite's online backup API. Secure the copy with filesystem
permissions and encryption, then test a restore into a separate directory.
Keep the account file separately protected. Production TLS and Secure-cookie
deployment, database encryption at rest, organization-level provisioning,
retention and deletion workflows and independent security review remain open.
## Phase 5 connector and incident handling

Use a private account file and injected server environment secrets.
Authenticated startup is required when third-party credentials are
configured. Stripe accepts restricted test keys and issues GET requests only.
Provider and Stripe hosts are fixed and redirects are disabled. Error history
stores generic failure classes without credentials or response bodies.

For an incident, pause polling, revoke the affected restricted or provider
key at the issuer, revoke active sessions, and isolate the local database and
backups. Preserve access and deletion records separately for incident review.
Notify impacted customers through the responsible operator using the agreed
process and verify recovery in an isolated environment before restarting.
Production use requires TLS, a secret manager, encryption at rest, monitoring,
documented backup recovery targets and independent review.
## Studio controls

Definitions accept allowlisted metrics, operators and options. Numeric inputs
are parsed as Decimal. Uploaded content and rule instructions cannot execute
code. With authenticated accounts, a reviewer or owner separate from the
author must approve versions, while analysts or owners assign them. Drafts,
assignments and approvals are scoped by the authorized snapshot workspace.
Rule changes and scheduled results are stored in SQLite. Workspace deletion
also deletes Studio records.

Organization provisioning, invitation delivery, organization-level library
sharing, and automatic financial-record retention are still open. Live
Stripe and provider verification requires authorized credentials.
## Phase 7 local organization controls

Organization operations are available through authenticated same-origin
`POST /api/v1/organization`. A configured owner can provision an
organization using a workspace already granted to that account. The owner
can add unclaimed workspace names and invite existing configured accounts
with analyst, reviewer or viewer access. Invitation secrets expire after
24 hours and must be delivered privately by the operator. Recipients sign
in and redeem the token through the API. Each account belongs to one
organization. An organization database requires an account file.

Owner-configured retention applies to inactive workspaces, based on the
most recent published snapshot. Set 30–3650 days, or zero to disable.
Expiry retires the entire workspace and its financial history. Individual
record expiry and physical erasure of backups or database pages require
additional controls. See DEPLOYMENT_PREPARATION.md for production gates.
