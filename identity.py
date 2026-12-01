"""Explicit, versioned workspace customer aliases."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS identity_decisions (
    id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, snapshot INTEGER NOT NULL REFERENCES snapshots(id),
    alias TEXT NOT NULL, canonical TEXT NOT NULL, action TEXT NOT NULL, actor TEXT NOT NULL,
    evidence TEXT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS identity_workspace ON identity_decisions(workspace, id);
"""


def aliases(db, workspace):
    rows = db.execute("SELECT id,alias,canonical,action FROM identity_decisions WHERE workspace=? ORDER BY id", (workspace,))
    mapping, revision = {}, 0
    for row in rows:
        revision = row["id"]
        if row["action"] == "approve":
            mapping[row["alias"]] = row["canonical"]
        elif row["action"] == "reverse":
            mapping.pop(row["alias"], None)
    return mapping, revision


def apply_decision(mapping, action, alias, canonical):
    if action == "reject":
        return
    if action == "reverse":
        if mapping.get(alias) != canonical:
            raise ValueError("The selected mapping is no longer active.")
        del mapping[alias]
        return
    if action != "approve" or alias == canonical:
        raise ValueError("Invalid mapping decision.")
    if alias in mapping or canonical in mapping or alias in mapping.values():
        raise ValueError("Conflicting identity mapping. Reverse the existing link first.")
    mapping[alias] = canonical


def apply(rows, mapping):
    for row in rows:
        customer = row.get("source_customer", row.get("customer"))
        if "source_customer" in row:
            row["customer"] = row.pop("source_customer")
        if customer in mapping:
            row["source_customer"] = customer
            row["customer"] = mapping[customer]
