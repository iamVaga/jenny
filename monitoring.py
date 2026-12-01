"""Persistent finding transitions and deduplicated snapshot alerts."""

from reconciliation import finding_id

SCHEMA = """
CREATE TABLE IF NOT EXISTS finding_states (
    workspace TEXT NOT NULL, finding TEXT NOT NULL, code TEXT NOT NULL,
    active INTEGER NOT NULL, PRIMARY KEY(workspace, finding)
);
CREATE TABLE IF NOT EXISTS schedules (
    workspace TEXT PRIMARY KEY, minutes INTEGER NOT NULL, due TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS scheduled_runs (
    id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, snapshot INTEGER,
    ran_at TEXT NOT NULL, data_changed INTEGER NOT NULL, status TEXT NOT NULL
);
"""


def transitions(db, workspace, tests):
    prior = {row["finding"]: bool(row["active"]) for row in db.execute(
        "SELECT finding, active FROM finding_states WHERE workspace=?", (workspace,)
    )}
    changes = []
    for test in tests:
        if "exceptions" in test:
            failures = [entry["id"] for entry in test["exceptions"] if entry["status"] == "FAIL"]
            passes = test.pop("passed", [])
        else:
            identity = finding_id(test["code"], "snapshot", "")
            failures = [identity] if test["status"] == "FAIL" else []
            passes = [identity] if test["status"] == "PASS" else []
            test["finding_id"] = identity
        for identity in failures:
            if prior.get(identity):
                continue
            event = "reopened" if identity in prior else "new"
            changes.append(dict(id=identity, code=test["code"], event=event))
            db.execute("INSERT OR REPLACE INTO finding_states VALUES (?,?,?,1)",
                       (workspace, identity, test["code"]))
        for identity in passes:
            if not prior.get(identity):
                continue
            changes.append(dict(id=identity, code=test["code"], event="resolved"))
            db.execute("UPDATE finding_states SET active=0 WHERE workspace=? AND finding=?", (workspace, identity))
    return changes
