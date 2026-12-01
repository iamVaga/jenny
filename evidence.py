"""Build evidence edges from immutable snapshot records."""

import json
import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher

SCHEMA = """
CREATE TABLE IF NOT EXISTS evidence_graphs (
    snapshot INTEGER PRIMARY KEY REFERENCES snapshots(id), graph TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS analyst_events (
    id INTEGER PRIMARY KEY, snapshot INTEGER NOT NULL REFERENCES snapshots(id),
    target TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL
);
"""


def graph(snapshot):
    nodes, edges, keys = {}, set(), defaultdict(list)

    def add(key, kind, label, **attributes):
        nodes[key] = dict(kind=kind, label=label, **attributes)

    def edge(left, right, relationship, confidence="direct"):
        edges.add((left, right, relationship, confidence))

    sources = dict(snapshot["sources"], subscriptions={"name": snapshot["name"], "rows": snapshot["rows"]})
    report = snapshot["report"]
    add("report", "report", "Snapshot report")
    add("metric:arr", "metric", "Reconstructed ARR", value=report["arr"])
    edge("report", "metric:arr", "DEPENDS_ON")
    cutoff = snapshot["options"]["as_of"]
    for kind, source in sources.items():
        for row in source["rows"]:
            key = f"{kind}:{row['line']}"
            add(key, kind, row["id"], file=source["name"], line=row["line"],
                date=row.get("date"), after_cutoff=bool(row.get("date") and row["date"] > cutoff),
                original=row.get("original"))
            keys[kind, row["id"]].append(key)
            if (kind == "subscriptions" and report["arr"] is not None and row["kind"] == "recurring" and
                    row["start"] <= cutoff and (not row["end"] or cutoff < row["end"])):
                edge("metric:arr", key, "DERIVED_FROM")
    links = {
        "contracts": {"subscription_id": "subscriptions", "customer": "customers"},
        "subscriptions": {"customer": "customers"},
        "invoices": {"subscription_id": "subscriptions", "contract_id": "contracts", "customer": "customers"},
        "payments": {"invoice_id": "invoices"}, "bank_transactions": {"payment_id": "payments"},
        "refunds": {"payment_id": "payments"}, "credit_notes": {"invoice_id": "invoices"},
        "payment_allocations": {"payment_id": "payments", "invoice_id": "invoices"},
        "deposit_allocations": {"payment_id": "payments", "deposit_id": "bank_transactions"},
    }
    for kind, fields in links.items():
        for row in sources.get(kind, {}).get("rows", ()):
            for field, target in fields.items():
                matches = keys[target, row.get(field)]
                if len(matches) == 1:
                    edge(f"{kind}:{row['line']}", matches[0], "MATCHES", "explicit ID reference")

    if snapshot["options"].get("reported") is not None:
        add("claim:arr", "claim", "Reported ARR", value=snapshot["options"]["reported"])
        status = next(test["status"] for test in report["tests"] if test["code"] == "FIN-001")
        if status in {"PASS", "FAIL"}:
            edge("metric:arr", "claim:arr", "SUPPORTS" if status == "PASS" else "CONTRADICTS")
    for test in report["tests"]:
        key = f"test:{test['code']}"
        add(key, "test", test["title"], status=test["status"])
        edge("report", key, "DEPENDS_ON")
        if test["code"] == "FIN-001":
            edge(key, "metric:arr", "DEPENDS_ON")
        for item in test.get("exceptions", ()):
            finding = f"finding:{item['id']}"
            add(finding, "finding", item["reason"], status=item["status"])
            edge(finding, key, "DERIVED_FROM")
            for ref in item["evidence"]:
                record = f"{ref['source']}:{ref['line']}"
                if record in nodes:
                    edge(finding, record, "DERIVED_FROM")
        for ref in test.get("evidence_refs", ()):
            record = f"{ref['source']}:{ref['line']}"
            if record in nodes:
                edge(key, record, "DERIVED_FROM")
    return {"nodes": nodes, "edges": sorted(edges)}


def neighborhood(data, key, offset):
    if key not in data["nodes"]:
        raise LookupError("Evidence node not found.")
    neighbors = [edge for edge in data["edges"] if key in edge[:2]]
    page = neighbors[offset:offset + 100]
    linked = {node for edge in page for node in edge[:2]}
    return dict(node=data["nodes"][key], edges=page,
                nodes={node: data["nodes"][node] for node in linked}, total=len(neighbors))


DEPENDENCIES = {
    "subscriptions": ("arr", "mrr", "retention", "concentration", "FIN-001", "FIN-002", "FIN-003",
                      "FIN-004", "FIN-005", "FIN-006", "FIN-009", "FIN-010", "FIN-011", "FIN-012",
                      "FIN-013", "FIN-015", "FIN-028", "FIN-029", "FIN-030", "FIN-031", "FIN-032", "FIN-033"),
    "customers": ("FIN-014", "FIN-033"),
    "contracts": ("FIN-024", "FIN-025", "FIN-026", "FIN-031"),
    "invoices": ("invoiced", "receivables", "collection_rate", "FIN-007", "FIN-016", "FIN-018", "FIN-019",
                 "FIN-020", "FIN-023", "FIN-024", "FIN-025", "FIN-026", "FIN-032"),
    "payments": ("receivables", "collection_rate", "FIN-017", "FIN-018", "FIN-019", "FIN-020", "FIN-021", "FIN-022"),
    "payment_allocations": ("receivables", "collection_rate", "FIN-018", "FIN-019", "FIN-020"),
    "credit_notes": ("receivables", "FIN-018", "FIN-020", "FIN-023"),
    "refunds": ("FIN-021",),
    "bank_transactions": ("FIN-022",),
    "deposit_allocations": ("FIN-022",),
    "financial_claims": ("FIN-002", "FIN-006", "FIN-009", "FIN-010", "FIN-011", "FIN-012", "FIN-015"),
    "adjustments": ("FIN-008", "FIN-027"),
    "adjustment_approvals": ("FIN-008", "FIN-027"),
    "stripe_payouts": ("STRIPE-001",),
    "stripe_balance": ("STRIPE-001",),
    "stripe_payout_memberships": ("STRIPE-001",),
    "crm_records": ("CRM-001", "CRM-002", "CRM-003", "CRM-004"),
}


def impact(old_options, options, subscription_changes):
    old_sources, new_sources = old_options.get("sources", {}), options.get("sources", {})
    changed = {key for key in old_sources.keys() | new_sources.keys()
               if old_sources.get(key, [None, None])[1] != new_sources.get(key, [None, None])[1]}
    if any(subscription_changes[name] for name in ("added", "removed", "changed")):
        changed.add("subscriptions")
    settings = {key for key in ("reported", "period_start", "period_end", "as_of", "materiality",
                                "settlement_days", "concentration", "extended_checks", "revision_materiality",
                                "identity_aliases")
                if old_options.get(key) != options.get(key)}
    affected = {node for key in changed for node in DEPENDENCIES[key]}
    if settings:
        affected.update(node for nodes in DEPENDENCIES.values() for node in nodes)
    return dict(changed_sources=sorted(changed), changed_settings=sorted(settings),
                potentially_affected=sorted(affected), execution="full recomputation")


def name_key(name):
    tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", name).casefold())
    while tokens and tokens[-1] in {"inc", "corp", "llc", "ltd", "limited", "pvt", "company"}:
        tokens.pop()
    return " ".join(tokens)


def candidates(snapshot, line):
    rows = snapshot["sources"].get("customers", {}).get("rows", [])
    original = next((row for row in rows if row["line"] == line), None)
    if original is None:
        raise LookupError("Customer row not found.")
    name = name_key(original["name"])
    domain = original.get("email", "").casefold().rpartition("@")[2]
    ranked = []
    for row in rows:
        if original["id"] == row["id"]:
            continue
        other_name = name_key(row["name"])
        similarity = SequenceMatcher(None, name, other_name, autojunk=False).ratio() if name and other_name else 0
        same_domain = bool(domain and domain == row.get("email", "").casefold().rpartition("@")[2])
        if similarity >= 0.8 or same_domain:
            ranked.append(dict(line=row["line"], id=row["id"], name=row["name"], name_similarity=round(similarity, 3),
                               same_email_domain=same_domain, normalized_names=[name, other_name]))
    return sorted(ranked, key=lambda row: (-int(row["same_email_domain"]), -row["name_similarity"], row["line"]))[:20]
