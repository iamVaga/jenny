# Data handling

- Local SQLite contains normalized snapshots, original upload bytes, evidence,
  analyst history, and connector checkpoints. SQLite is unencrypted by
  default. Restrict filesystem access and keep any copied backups encrypted.
- The Stripe integration reads the connected sandbox using a server-held
  restricted key. Stored projections omit Stripe payment instrument data.
  Reconciliation identifiers, amounts, and customer names can still be
  confidential.
- OpenAI and Anthropic are optional and external. With workspace consent and
  an explicit request, the adapter transmits check code, outcome status, and
  opaque evidence aliases. Names, amounts, raw rows, paths, and file bytes
  stay local. The browser receives the verified discrepancy from SQLite.
- Workspace owners can delete a scoped workspace after supplying its exact
  name. Active snapshots, original uploads, reports' source data, revisions,
  findings, identity history, connector configuration and telemetry are
  deleted in a transaction. A workspace-name hash, actor, and timestamp remain
  as a deletion record and prevent recreation under the same name.
- Deleted data can remain in prior backups and SQLite storage pages. Apply the
  organization's media sanitization, backup lifecycle, and erasure procedures.
  The app does not implement automatic financial-record retention or physical
  erasure.
- Operational metrics are disabled by default. Configured metrics contain
  event kinds, counts, elapsed seconds and timestamps. No outbound telemetry
  is sent. Disabling metrics deletes their workspace history. Configured
  retention is evaluated during recording and reads.
