"""Workspace-scoped polling with atomic publication of complete Stripe runs."""

import json
import threading
import hashlib
from contextlib import closing
from datetime import datetime, timedelta, timezone

from stripe_readonly import Incomplete, StripeReader, StripeUnavailable, snapshot_payload
import operations

FIXTURE_WORKSPACE = "Synthetic Stripe sandbox"
FIXTURE_DATE = "2026-11-30"
SCHEMA = """
CREATE TABLE IF NOT EXISTS stripe_connections (
    workspace TEXT PRIMARY KEY, mode TEXT NOT NULL, minutes INTEGER NOT NULL, next_due TEXT NOT NULL,
    reported TEXT, checkpoint INTEGER, balance_cache TEXT NOT NULL DEFAULT '[]',
    last_complete TEXT, snapshot INTEGER REFERENCES snapshots(id), fixture_event INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS stripe_runs (
    id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, started TEXT NOT NULL, finished TEXT NOT NULL,
    status TEXT NOT NULL, detail TEXT NOT NULL, snapshot INTEGER REFERENCES snapshots(id)
);
"""


class StripeMonitor:
    def __init__(self, store, live_workspace=None, key=None, transport=None):
        self.store = store
        self.live_workspace = live_workspace
        self.transport = transport if transport is not None else StripeReader(key) if key else None
        self.lock = threading.RLock()

    def configure(self, workspace, mode, minutes, reported, clock):
        if mode == "fixture" and workspace != FIXTURE_WORKSPACE or mode == "sandbox" and (
            workspace != self.live_workspace or self.transport is None
        ) or mode not in {"fixture", "sandbox"}:
            raise ValueError("No connector is available for the selected workspace and mode.")
        if type(minutes) is not int or not 0 <= minutes <= 10080:
            raise ValueError("Poll interval must be 0–10080 minutes.")
        with self.lock, closing(self.store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM workspace_deletions WHERE workspace_hash=? LIMIT 1",
                          (hashlib.sha256(workspace.encode()).hexdigest(),)).fetchone():
                raise LookupError("Workspace is retired.")
            previous = db.execute("SELECT mode FROM stripe_connections WHERE workspace=?", (workspace,)).fetchone()
            if previous and previous["mode"] != mode:
                raise ValueError("Use a separate workspace to change connector mode.")
            db.execute("INSERT INTO stripe_connections(workspace, mode, minutes, next_due, reported) VALUES (?,?,?,?,?) "
                       "ON CONFLICT(workspace) DO UPDATE SET minutes=excluded.minutes, next_due=excluded.next_due, "
                       "reported=excluded.reported", (workspace, mode, minutes, clock.isoformat(), reported))

    def state(self, workspace, clock):
        row = self.connection(workspace)
        with closing(self.store.connect()) as db:
            runs = [dict(run) for run in db.execute(
                "SELECT started,finished,status,detail,snapshot FROM stripe_runs WHERE workspace=? ORDER BY id DESC LIMIT 20",
                (workspace,))]
        if row is None:
            return {"status": runs[0]["status"] if runs else "unconfigured", "runs": runs}
        fresh_until = (datetime.fromisoformat(row["last_complete"]) + timedelta(minutes=max(60, row["minutes"] * 2))
                       if row["last_complete"] else None)
        status = runs[0]["status"] if runs else "pending"
        if status == "complete" and fresh_until and clock > fresh_until:
            status = "stale"
        return {"status": status, "runs": runs, "mode": row["mode"], "minutes": row["minutes"],
                "last_complete": row["last_complete"], "snapshot": row["snapshot"], "next_due": row["next_due"],
                "fresh_until": fresh_until.isoformat() if fresh_until else None}

    def connection(self, workspace):
        with closing(self.store.connect()) as db:
            return db.execute("SELECT * FROM stripe_connections WHERE workspace=?", (workspace,)).fetchone()

    def queue_fixture(self, workspace):
        if workspace != FIXTURE_WORKSPACE:
            raise ValueError("Synthetic events require the synthetic workspace.")
        with self.lock, closing(self.store.connect()) as db, db:
            cursor = db.execute("UPDATE stripe_connections SET fixture_event=1, next_due=? WHERE workspace=?",
                                (datetime.now(timezone.utc).isoformat(), workspace))
            if not cursor.rowcount:
                raise LookupError("Configure the synthetic connector first.")

    def disconnect(self, workspace):
        with self.lock, closing(self.store.connect()) as db, db:
            if not db.execute("DELETE FROM stripe_connections WHERE workspace=? RETURNING workspace", (workspace,)).fetchone():
                raise LookupError("Stripe connection not found.")
            finished = datetime.now(timezone.utc).isoformat()
            db.execute("INSERT INTO stripe_runs VALUES (NULL,?,?,?,?,?,NULL)",
                       (workspace, finished, finished, "disconnected", "Polling stopped; published evidence retained."))

    def sync(self, workspace, clock, crm_source=None, on_publish=None):
        with self.lock:
            row = self.connection(workspace)
            if row is None:
                raise LookupError("Connector is not configured.")
            if row["mode"] == "fixture":
                from stripe_fixture import fixture_transport

                fetch, as_of = fixture_transport(bool(row["fixture_event"])), FIXTURE_DATE
            else:
                fetch = self.transport if workspace == self.live_workspace else None
                as_of = clock.date().isoformat()

            def log(db, status, detail, snapshot=None):
                finished = datetime.now(timezone.utc)
                db.execute("UPDATE stripe_connections SET next_due=? WHERE workspace=?",
                           ((finished + timedelta(minutes=max(1, row["minutes"]))).isoformat(), workspace))
                db.execute("INSERT INTO stripe_runs(workspace,started,finished,status,detail,snapshot) VALUES (?,?,?,?,?,?)",
                           (workspace, clock.isoformat(), finished.isoformat(), status, detail, snapshot))
                operations.record(db, workspace, {"sync_attempt": 1, f"sync_{status}": 1})

            try:
                if fetch is None:
                    raise StripeUnavailable("No sandbox key configured on this server.")
                checkpoint = min(int(clock.timestamp()), row["checkpoint"]) if row["checkpoint"] else None
                payload, _, cache = snapshot_payload(workspace, fetch, checkpoint, json.loads(row["balance_cache"]),
                                                     as_of, row["reported"])
                source = crm_source or self.store.crm.latest_source(workspace, clock)
                if source:
                    payload["sources"]["crm_records"] = source

                def publish(db, identifier):
                    db.execute("UPDATE stripe_connections SET checkpoint=?,balance_cache=?,last_complete=?,snapshot=? "
                               "WHERE workspace=?", (int(clock.timestamp()), json.dumps(cache),
                                                     datetime.now(timezone.utc).isoformat(), identifier, workspace))
                    log(db, "complete", "Published verified financial snapshot.", identifier)
                    if on_publish:
                        on_publish(db, identifier)

                self.store.add(payload, connector=dict(mode=row["mode"], publish=publish))
            except StripeUnavailable:
                with closing(self.store.connect()) as db, db:
                    log(db, "failed", "Stripe request failed. The last complete snapshot was preserved.")
            except (Incomplete, ValueError, TypeError, KeyError, OverflowError, ArithmeticError):
                with closing(self.store.connect()) as db, db:
                    log(db, "partial", "Source data was unsupported, incomplete or inconsistent. No snapshot was published.")
            return self.state(workspace, datetime.now(timezone.utc))

    def run_due(self, clock):
        with self.lock, closing(self.store.connect()) as db:
            workspaces = [row["workspace"] for row in db.execute(
                "SELECT workspace FROM stripe_connections WHERE minutes>0 AND next_due<=?", (clock.isoformat(),))]
            for workspace in workspaces:
                self.sync(workspace, clock)
