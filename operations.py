"""Opt-in, workspace-local operational counters."""

from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS operation_settings (
    workspace TEXT PRIMARY KEY, enabled INTEGER NOT NULL, days INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS operation_metrics (
    id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, kind TEXT NOT NULL, value REAL NOT NULL, created TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS operation_workspace ON operation_metrics(workspace,created);
"""


def configure(db, workspace, enabled, retention_days):
    if type(enabled) is not bool or type(retention_days) is not int or not 1 <= retention_days <= 90:
        raise ValueError("Choose an explicit telemetry state and a retention window of 1–90 days.")
    db.execute("INSERT OR REPLACE INTO operation_settings VALUES (?,?,?)", (workspace, enabled, retention_days))
    if not enabled:
        db.execute("DELETE FROM operation_metrics WHERE workspace=?", (workspace,))
    else:
        prune(db, workspace, retention_days)


def prune(db, workspace, days):
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    db.execute("DELETE FROM operation_metrics WHERE workspace=? AND created<?", (workspace, cutoff))


def record(db, workspace, measures):
    settings = db.execute("SELECT enabled,days FROM operation_settings WHERE workspace=?", (workspace,)).fetchone()
    if not settings or not settings["enabled"]:
        return
    prune(db, workspace, settings["days"])
    created = datetime.now(timezone.utc).isoformat()
    db.executemany("INSERT INTO operation_metrics VALUES (NULL,?,?,?,?)",
                   [(workspace, kind, value, created) for kind, value in measures.items()])


def stats(db, workspace):
    settings = db.execute("SELECT enabled,days FROM operation_settings WHERE workspace=?", (workspace,)).fetchone()
    if not settings or not settings["enabled"]:
        return dict(enabled=False, metrics=[])
    prune(db, workspace, settings["days"])
    metrics = [dict(row) for row in db.execute(
        "SELECT kind,COUNT(*) AS count,SUM(value) AS total,AVG(value) AS mean "
        "FROM operation_metrics WHERE workspace=? GROUP BY kind ORDER BY kind", (workspace,))]
    return dict(enabled=True, retention_days=settings["days"], metrics=metrics)
