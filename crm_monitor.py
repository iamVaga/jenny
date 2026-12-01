"""Workspace-scoped CRM polling and atomic financial verification."""

import hashlib
import json
import os
from contextlib import closing
from datetime import datetime, timedelta, timezone

from crm_connector import ConnectorError, PROVIDERS, Reader, collect
from crm_fixture import PROFILES, build, transport
from reconciliation import SCHEMAS
from stripe_readonly import csv_text

SCHEMA = """
CREATE TABLE IF NOT EXISTS crm_connections (
 workspace TEXT PRIMARY KEY, provider TEXT NOT NULL, mode TEXT NOT NULL, profile TEXT,
 minutes INTEGER NOT NULL, next_due TEXT NOT NULL, state TEXT NOT NULL, event INTEGER NOT NULL DEFAULT 0,
 checkpoint TEXT, records INTEGER NOT NULL DEFAULT 0, snapshot INTEGER REFERENCES snapshots(id), source TEXT
);
CREATE TABLE IF NOT EXISTS crm_runs (
 id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, provider TEXT NOT NULL, completed TEXT NOT NULL,
 status TEXT NOT NULL, message TEXT NOT NULL, snapshot INTEGER REFERENCES snapshots(id)
);
"""


class CRMMonitor:
    def __init__(self, store):
        self.store = store

    def live_reader(self, workspace, provider):
        prefix = "JENNY_" + provider.upper()
        token = os.environ.get(prefix + "_TOKEN")
        if (not token or workspace != os.environ.get(prefix + "_WORKSPACE") or
                os.environ.get(prefix + "_TEST_ONLY") != "1"):
            raise ConnectorError("reauthorize", "No authorized test credential is configured for this workspace.")
        return Reader(provider, token, os.environ.get("JENNY_SALESFORCE_INSTANCE"))

    def configure(self, workspace, provider, mode, minutes, profile, clock):
        if provider not in PROVIDERS or mode not in {"fixture", "sandbox"}:
            raise ValueError("Choose HubSpot or Salesforce and a valid connection mode.")
        if type(minutes) is not int or not 0 <= minutes <= 10080:
            raise ValueError("Poll interval must be 0–10080 minutes.")
        if mode == "fixture" and (profile not in PROFILES or workspace != f"CRM fixture {profile}"):
            raise ValueError("Fixture connections require workspace CRM fixture followed by the selected profile.")
        with self.store.stripe.lock, closing(self.store.connect()) as db, db:
            if db.execute("SELECT 1 FROM workspace_deletions WHERE workspace_hash=?",
                          (hashlib.sha256(workspace.encode()).hexdigest(),)).fetchone():
                raise LookupError("Workspace is retired.")
            old = db.execute("SELECT provider,mode FROM crm_connections WHERE workspace=?", (workspace,)).fetchone()
            if old and (old["mode"], old["provider"]) != (mode, provider):
                raise ValueError("Use a separate workspace to change CRM mode or provider.")
            if mode == "sandbox":
                stripe = self.store.stripe.connection(workspace)
                if not stripe or stripe["mode"] != "sandbox":
                    raise ValueError("Configure the Stripe sandbox in this workspace first.")
                self.live_reader(workspace, provider)
            db.execute("INSERT INTO crm_connections(workspace,provider,mode,profile,minutes,next_due,state) "
                       "VALUES (?,?,?,?,?,?,'pending') ON CONFLICT(workspace) DO UPDATE SET "
                       "minutes=excluded.minutes,next_due=excluded.next_due,state='pending'",
                       (workspace, provider, mode, profile if mode == "fixture" else None, minutes, clock.isoformat()))

    def state(self, workspace):
        with closing(self.store.connect()) as db:
            row = db.execute("SELECT provider,mode,profile,minutes,next_due,state,checkpoint,records,snapshot "
                             "FROM crm_connections WHERE workspace=?", (workspace,)).fetchone()
            if row is None:
                return {"state": "unconfigured", "runs": []}
            state = dict(row)
            if state["state"] == "complete" and state["checkpoint"] and (
                datetime.now(timezone.utc) - datetime.fromisoformat(state["checkpoint"]) >
                timedelta(minutes=max(60, state["minutes"] * 2))
            ):
                state["state"] = "stale"
            state["runs"] = [dict(run) for run in db.execute(
                "SELECT provider,completed,status,message,snapshot FROM crm_runs WHERE workspace=? ORDER BY id DESC LIMIT 15",
                (workspace,))]
            return state

    def update(self, workspace, command):
        with self.store.stripe.lock, closing(self.store.connect()) as db, db:
            if command == "disconnect":
                row = db.execute("UPDATE crm_connections SET state='disconnected',source=NULL,minutes=0 WHERE workspace=? "
                                 "RETURNING provider", (workspace,)).fetchone()
                if not row:
                    raise LookupError("CRM connection not found.")
                db.execute("INSERT INTO crm_runs(workspace,provider,completed,status,message) VALUES (?,?,?,?,?)",
                           (workspace, row["provider"], datetime.now(timezone.utc).isoformat(),
                            "disconnected", "Connection disabled. Published evidence was retained."))
            elif command == "event":
                if not db.execute("UPDATE crm_connections SET event=1,next_due=? WHERE workspace=? "
                                  "AND mode='fixture' AND state!='disconnected' RETURNING workspace",
                                  (datetime.now(timezone.utc).isoformat(), workspace)).fetchone():
                    raise ValueError("Synthetic updates require an active fixture connection.")

    def latest_source(self, workspace, clock):
        with closing(self.store.connect()) as db:
            row = db.execute("SELECT source,checkpoint,minutes,state FROM crm_connections WHERE workspace=?",
                             (workspace,)).fetchone()
        if (row and row["source"] and row["state"] in {"complete", "pending"} and row["checkpoint"] and
                clock - datetime.fromisoformat(row["checkpoint"]) <= timedelta(minutes=max(60, row["minutes"] * 2))):
            return json.loads(row["source"])
        return None

    def sync(self, workspace, clock):
        with self.store.stripe.lock:
            with closing(self.store.connect()) as db:
                row = db.execute("SELECT * FROM crm_connections WHERE workspace=?", (workspace,)).fetchone()
            if not row or row["state"] == "disconnected":
                raise LookupError("Active CRM connection not found.")

            def log(db, status, message, identifier=None, source=None, count=0):
                finished = datetime.now(timezone.utc)
                db.execute("UPDATE crm_connections SET state=?,next_due=? WHERE workspace=?",
                           (status, (finished + timedelta(minutes=max(1, row["minutes"]))).isoformat(), workspace))
                if identifier is not None:
                    db.execute("UPDATE crm_connections SET checkpoint=?,records=?,snapshot=?,source=? WHERE workspace=?",
                               (finished.isoformat(), count, identifier, json.dumps(source), workspace))
                db.execute("INSERT INTO crm_runs(workspace,provider,completed,status,message,snapshot) VALUES (?,?,?,?,?,?)",
                           (workspace, row["provider"], finished.isoformat(), status, message, identifier))

            try:
                if row["mode"] == "fixture":
                    payload, entries = build(row["profile"], bool(row["event"]))
                    fetch = transport(entries, row["provider"])
                else:
                    fetch = self.live_reader(workspace, row["provider"])
                records = collect(fetch, row["provider"])
                source = dict(name=f"{row['provider']}-agreements.csv", csv=csv_text(SCHEMAS["crm_records"].split(), records))

                def publish(db, identifier):
                    log(db, "complete", "Complete CRM scan and financial checks published.", identifier, source, len(records))

                if row["mode"] == "fixture":
                    payload["sources"]["crm_records"] = source
                    self.store.add(payload, connector={"mode": "fixture", "publish": publish, "provider": "CRM fixture"})
                else:
                    outcome = self.store.stripe.sync(workspace, clock, crm_source=source, on_publish=publish)
                    if not outcome["runs"] or outcome["runs"][0]["status"] != "complete":
                        raise ConnectorError("partial", "Stripe refresh failed; the last complete CRM snapshot was preserved.")
            except ConnectorError as exc:
                with closing(self.store.connect()) as db, db:
                    log(db, exc.status, str(exc))
            except (ValueError, KeyError, ArithmeticError, TypeError, OSError):
                with closing(self.store.connect()) as db, db:
                    log(db, "partial", "Source data was incomplete or incompatible. No snapshot was published.")
            return self.state(workspace)

    def run_due(self, clock):
        with closing(self.store.connect()) as db:
            due = [row["workspace"] for row in db.execute(
                "SELECT workspace FROM crm_connections WHERE minutes>0 AND next_due<=? "
                "AND state NOT IN ('disconnected','reauthorize')", (clock.isoformat(),))]
        for workspace in due:
            try:
                self.sync(workspace, clock)
            except LookupError:
                continue
