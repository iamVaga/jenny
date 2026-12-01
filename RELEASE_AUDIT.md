# Phase 7 release audit

## Findings

| Risk | Result |
| --- | --- |
| Snapshot URLs could be reused after deleting the highest SQLite row | Fixed with a persistent allocator seeded from existing IDs. Tested through deletion and subsequent import. |
| Legacy workspace grants could expose an organization workspace after it was claimed | Authenticated sessions and Basic requests now derive effective scope from organization membership on each request. Legacy grants exclude claimed workspaces. An organization database requires authenticated startup. |
| Reusable invitations or tokens exposed in persistent data | Invitations are bound to an existing login, store only a token digest, expire after 24 hours, and are consumed transactionally. Delivery is operator-managed. |
| Financial history can be invalidated by deleting an individual opening snapshot | The retention control expires an entire inactive workspace by last published snapshot age. Individual snapshot expiry remains outside this release. |
| Studio could rely on an unrelated financial check to support an expanded metric | Added metric-specific input references for retention and receivables. Withhold Studio evaluation where an opening-snapshot citation cannot be represented. |
| Live integrations could be confused with fixture demonstrations | The demo uses the designated synthetic workspace. Stripe and AI credential presence checks found no configured authorized keys. Live results remain unverified. |

## Authorization review

| Routes | Authorization boundary |
| --- | --- |
| Snapshot list, data, evidence, reports, thesis, identity history | Workspace permission is applied before record or export retrieval. |
| Studio list, preview, audits, version changes and assignment | Selected snapshot scope, rule workspace match, and separate approval by an authorized reviewer or owner. Sharing additionally requires ownership and a common organization. |
| Guided and direct import, source attachment, Stripe, operations | Exact effective workspace membership, with mutation restrictions for viewer and reviewer accounts. Generic preview parses the submitting user's data and fetches no saved workspace records. |
| Review, analyst events, identity decisions, settings, scheduling and scenarios | Selected snapshot scope plus role restrictions. Workspace deletion requires owner role and exact confirmation. |
| Organization, invitation and audit commands | Authenticated same-origin request. Provisioning is owner-restricted, membership and audit operations are organization-scoped, and invitation redemption is recipient-bound. |
| AI consent and investigation | Scoped snapshot, stored provider consent and per-request authorization. |

This audit inspected route gates and tested representative end-to-end paths
and cross-organization cases. It is not an independent penetration test or an
exhaustive endpoint concurrency assessment.
