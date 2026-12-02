"""Local JENNY demo server. Each upload is an immutable SQLite snapshot."""

import argparse
import csv
import research
import hashlib
import io
import json
import os
import re
import sqlite3
import threading
import secrets
from http.cookies import SimpleCookie, CookieError
from urllib.parse import parse_qs, urlsplit
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine import FIELDS, compare, money, parse, verify
from reconciliation import SCHEMAS, parse_source, reconcile
from intelligence import revenue_intelligence
import evidence
import ingestion
import stripe_monitor
import ai_adapter
import identity
import operations
import studio
import organizations
import crm_monitor
from time import perf_counter
import analyst_reports
import thesis
from investigation import summarize
from assurance import additional_checks
from access import Access, password_hash
from monitoring import SCHEMA as MONITORING_SCHEMA, transitions

ROOT = Path(__file__).resolve().parent
LIMIT = 5_000_000
IMPORT_LIMIT = 24_000_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, fingerprint TEXT NOT NULL,
    created TEXT NOT NULL, name TEXT NOT NULL, source BLOB NOT NULL,
    options TEXT NOT NULL, rows TEXT NOT NULL, report TEXT NOT NULL,
    UNIQUE(workspace, fingerprint)
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY, snapshot INTEGER NOT NULL REFERENCES snapshots(id),
    code TEXT NOT NULL, decision TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS financial_sources (
    snapshot INTEGER NOT NULL REFERENCES snapshots(id), kind TEXT NOT NULL, name TEXT NOT NULL,
    raw BLOB NOT NULL, normalized TEXT NOT NULL, PRIMARY KEY(snapshot, kind)
);
CREATE TABLE IF NOT EXISTS original_uploads (
    snapshot INTEGER NOT NULL REFERENCES snapshots(id), kind TEXT NOT NULL, name TEXT NOT NULL,
    raw BLOB NOT NULL, sha256 TEXT NOT NULL, origins TEXT NOT NULL, worksheet TEXT,
    PRIMARY KEY(snapshot, kind)
);
CREATE TABLE IF NOT EXISTS login_sessions (
    token_hash TEXT PRIMARY KEY, actor TEXT NOT NULL, account_revision TEXT NOT NULL, expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workspace_deletions (
    id INTEGER PRIMARY KEY, workspace_hash TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL
);
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def number(value, maximum=10**16):
    value = Decimal(str(value))
    if not value.is_finite() or not 0 <= value <= maximum:
        raise ValueError("Number is outside the allowed range.")
    return value


class Store:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db:
            db.executescript(SCHEMA + MONITORING_SCHEMA + evidence.SCHEMA + thesis.SCHEMA +
                             stripe_monitor.SCHEMA + ai_adapter.SCHEMA + identity.SCHEMA + operations.SCHEMA +
                             studio.SCHEMA + organizations.SCHEMA + crm_monitor.SCHEMA)
        self.stripe = stripe_monitor.StripeMonitor(
            self, os.environ.get("JENNY_STRIPE_WORKSPACE"), os.environ.get("JENNY_STRIPE_KEY"))
        self.crm = crm_monitor.CRMMonitor(self)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def create_session(self, actor, account_revision):
        token = secrets.token_urlsafe(32)
        expires = (datetime.now(timezone.utc) + timedelta(hours=8)).isoformat()
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM login_sessions WHERE expires<=?", (now(),))
            db.execute("INSERT INTO login_sessions VALUES (?,?,?,?)",
                       (hashlib.sha256(token.encode()).hexdigest(), actor, account_revision, expires))
        return token

    def session(self, token, revoke=False):
        key = hashlib.sha256(token.encode()).hexdigest()
        with closing(self.connect()) as db, db:
            if revoke:
                db.execute("DELETE FROM login_sessions WHERE token_hash=?", (key,))
                return None
            return db.execute("SELECT actor, account_revision FROM login_sessions WHERE token_hash=? AND expires>?",
                              (key, now())).fetchone()

    def add(self, payload, originals=None, connector=None, identity_change=None):
        started = perf_counter()
        workspace = payload["workspace"].strip()
        if not workspace or len(workspace) > 100:
            raise ValueError("Workspace name must contain 1–100 characters.")
        source = payload["csv"].encode("utf-8")
        mapping = payload.get("mapping") or {}
        if not isinstance(mapping, dict) or any(key not in FIELDS or not isinstance(value, str)
                                                for key, value in mapping.items()):
            raise ValueError("Invalid mapping.")
        as_of = date.fromisoformat(payload["as_of"]).isoformat()
        reported = number(payload["reported"]) if payload.get("reported") not in ("", None) else None
        concentration = number(payload.get("concentration", "25"), 100)
        options = dict(as_of=as_of, mapping=mapping, reported=str(reported) if reported is not None else None,
                       concentration=str(concentration))
        source_inputs = payload.get("sources", {})
        typed = "period_start" in payload or "period_end" in payload or bool(source_inputs)
        uploads = {}
        materiality = number(payload.get("materiality", "0.01"))
        settlement_days = number(payload.get("settlement_days", 3), 90)
        if settlement_days != int(settlement_days):
            raise ValueError("Settlement window must be a whole number of days.")
        settlement_days = int(settlement_days)
        if typed:
            start = date.fromisoformat(payload["period_start"]).isoformat()
            end = date.fromisoformat(payload["period_end"]).isoformat()
            if not start <= as_of < end:
                raise ValueError("As-of date must be within the reporting period (exclusive end).")
            if start == date.min.isoformat():
                raise ValueError("Reporting period needs a representable opening comparison date.")
            if not isinstance(source_inputs, dict) or not source_inputs.keys() <= SCHEMAS.keys():
                raise ValueError("Unknown financial source type.")
            for kind, supplied in source_inputs.items():
                raw = supplied["csv"].encode("utf-8")
                uploads[kind] = (raw, parse_source(kind, raw, supplied["name"][:255]))
            options.update(period_start=start, period_end=end, materiality=str(materiality),
                           sources={kind: [data["name"], data["sha256"]] for kind, (_, data) in uploads.items()})
            if settlement_days != 3:
                options["settlement_days"] = settlement_days
            if payload.get("extended_checks") in (True, "yes") or source_inputs.keys() & {
                "financial_claims", "adjustments", "adjustment_approvals"
            }:
                options["extended_checks"] = True
                options["revision_materiality"] = str(number(payload.get("revision_materiality", "100")))
        originals = originals or {}
        if originals:
            options["original_uploads"] = {kind: [item["sha256"], item["worksheet"], item.get("digest")]
                                           for kind, item in originals.items()}
        if connector:
            options["stripe_mode"] = connector["mode"]
        with closing(self.connect()) as db:
            aliases, identity_revision = identity.aliases(db, workspace)
            studio_signature = studio.signature(db, workspace)
        if studio_signature:
            options["studio_assignments"] = studio_signature
        if identity_change:
            identity.apply_decision(aliases, *identity_change[:3])
        if aliases or identity_revision or identity_change:
            options["identity_aliases"] = aliases
        if identity_change:
            options["identity_decision"] = list(identity_change[:5])
        encoded = json.dumps(options, sort_keys=True)
        key = hashlib.sha256(source + b"\0" + encoded.encode()).hexdigest()
        options["input_fingerprint"] = key
        encoded = json.dumps(options, sort_keys=True)
        rows = parse(source, mapping)
        identity.apply(rows, aliases)
        for _, item in uploads.values():
            identity.apply(item["rows"], aliases)
        if aliases and "customers" in uploads:
            for row in uploads["customers"][1]["rows"]:
                row["approved_identity"] = aliases.get(row["id"], row["id"])
        for kind, item in originals.items():
            records = rows if kind == "subscriptions" else uploads[kind][1]["rows"]
            for row in records:
                origin = item["origins"].get(row["line"], item["origins"].get(str(row["line"])))
                if origin:
                    row["original"] = dict(origin, sha256=item["sha256"], file=item["name"])
        checking = perf_counter()
        report = verify(rows, as_of, reported, concentration)
        source_ref = dict(source="subscriptions", file=payload["name"][:255], sha256=hashlib.sha256(source).hexdigest())
        for test in report["tests"]:
            test["evidence_refs"] = [dict(source_ref, line=line) for line in test["evidence"]]
        if typed:
            sources = {kind: item for kind, (_, item) in uploads.items()}
            sources["subscriptions"] = dict(rows=rows, name=payload["name"][:255],
                                            sha256=hashlib.sha256(source).hexdigest())
            reconciliation = reconcile(sources, start, end, as_of, report["currency"], materiality, settlement_days)
            report["tests"].extend(reconciliation.pop("tests"))
            report["reconciliation"] = reconciliation
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM workspace_deletions WHERE workspace_hash=? LIMIT 1",
                          (hashlib.sha256(workspace.encode()).hexdigest(),)).fetchone():
                raise LookupError("Workspace is retired.")
            if identity.aliases(db, workspace)[1] != identity_revision:
                raise ValueError("Identity mappings changed during import. Retry with the latest snapshot.")
            if studio.signature(db, workspace) != studio_signature:
                raise ValueError("Rule assignments changed during import. Retry with the latest configuration.")
            previous = db.execute("SELECT id, rows, report, options, fingerprint FROM snapshots WHERE workspace=? ORDER BY id DESC LIMIT 1",
                                  (workspace,)).fetchone()
            if typed:
                opening_date = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
                opening = db.execute(
                    "SELECT rows, report FROM snapshots WHERE workspace=? AND json_extract(options,'$.as_of')=? "
                    "ORDER BY id DESC LIMIT 1", (workspace, opening_date),
                ).fetchone()
                opening_rows = json.loads(opening["rows"]) if opening and (
                    json.loads(opening["report"])["currency"] == report["currency"]) else None
                if opening_rows:
                    identity.apply(opening_rows, aliases)
                report["revenue_intelligence"] = None if connector else revenue_intelligence(rows, start, as_of, opening_rows)
                metric_refs = {}
                if report["revenue_intelligence"] is not None and opening_rows is None:
                    metric_refs["retention"] = [dict(source_ref, line=row["line"], record_id=row["id"])
                                                for row in rows if row["kind"] == "recurring" and row["start"] <= as_of]
                if report["reconciliation"]["outstanding"] is not None:
                    metric_refs["collection"] = [
                        dict(source=kind, file=sources[kind]["name"], sha256=sources[kind]["sha256"],
                             line=row["line"], record_id=row["id"])
                        for kind in ("invoices", "payments", "payment_allocations", "credit_notes")
                        if kind in sources for row in sources[kind]["rows"]
                        if row["currency"] == report["currency"] and row["date"] <= as_of
                    ]
                report["studio_metric_evidence"] = metric_refs
                method = f"{connector.get('provider', 'Stripe')} {connector['mode']} polling" if connector else "manual upload"
                report["freshness"] = dict(method=method, as_of=as_of, received_at=now())
            if previous:
                old_options = json.loads(previous["options"])
                if old_options.get("stripe_mode") != options.get("stripe_mode"):
                    raise ValueError("Manual and connected data require separate workspaces.")
                if identity_change and previous["id"] != payload.get("base_snapshot"):
                    raise ValueError("The selected snapshot is no longer the latest.")
                if old_options.get("input_fingerprint", previous["fingerprint"]) == key:
                    if connector:
                        connector["publish"](db, previous["id"])
                    return previous["id"]
                if "period_start" in old_options and not typed:
                    raise ValueError("This workspace requires explicit reporting periods.")
                if payload.get("base_snapshot") is not None and previous["id"] != payload["base_snapshot"]:
                    raise ValueError("The source update must use the latest snapshot.")
                if as_of < old_options["as_of"]:
                    raise ValueError("Snapshot cutoff precedes the latest workspace cutoff.")
                if typed and "period_start" in old_options:
                    same_period = (start, end) == (old_options["period_start"], old_options["period_end"])
                    if not same_period and start < old_options["period_end"]:
                        raise ValueError("Reporting periods must be identical for a revision or advance without overlap.")
                prior = json.loads(previous["report"])
                report["revision"] = compare(json.loads(previous["rows"]), rows)
                report["revision"]["impact"] = evidence.impact(old_options, options, report["revision"])
                report["revision"]["previous"] = previous["id"]
                report["revision"]["previous_arr"] = prior["arr"]
                report["revision"]["previous_currency"] = prior["currency"]
                old_failures = {test["code"] for test in prior["tests"] if test["status"] == "FAIL"}
                new_failures = {test["code"] for test in report["tests"] if test["status"] == "FAIL"}
                report["revision"]["new_failures"] = sorted(new_failures - old_failures)
                report["revision"]["cleared_failures"] = sorted(
                    test["code"] for test in report["tests"] if test["code"] in old_failures and test["status"] == "PASS"
                )
                report["revision"]["period"] = "same" if (
                    options.get("period_start"), options.get("period_end")) == (
                    old_options.get("period_start"), old_options.get("period_end")) else "changed"
                if prior["currency"] == report["currency"]:
                    report["revision"]["metric_changes"] = {
                        key: money(Decimal(report[key]) - Decimal(prior[key]))
                        for key in ("arr", "mrr", "concentration")
                        if report[key] is not None and prior[key] is not None
                    }
                if db.execute("SELECT id FROM snapshots WHERE workspace=? AND fingerprint=?",
                              (workspace, key)).fetchone():
                    key = hashlib.sha256(f"{key}:{previous['id']}".encode()).hexdigest()
            if options.get("extended_checks"):
                report["tests"].extend(additional_checks(sources, report, options,
                                                         prior if previous else None,
                                                         old_options if previous else {}))
            report["tests"].extend(studio.active_checks(db, workspace, report, options, prior if previous else None))
            report["alerts"] = transitions(db, workspace, report["tests"])
            if originals:
                def annotate(ref):
                    item = originals.get(ref["source"])
                    if item:
                        origin = item["origins"].get(ref["line"], item["origins"].get(str(ref["line"])))
                        if origin:
                            ref["original"] = dict(origin, sha256=item["sha256"], file=item["name"])

                for outcome in report["tests"]:
                    for ref in outcome.get("evidence_refs", []):
                        annotate(ref)
                    for finding in outcome.get("exceptions", []):
                        for ref in finding["evidence"]:
                            annotate(ref)
                for refs in report.get("studio_metric_evidence", {}).values():
                    for ref in refs:
                        annotate(ref)
            snapshot = organizations.next_snapshot(db)
            db.execute(
                "INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?,?)",
                (snapshot, workspace, key, now(), payload["name"][:255], source, encoded, json.dumps(rows), json.dumps(report)),
            )
            db.executemany("INSERT INTO financial_sources VALUES (?,?,?,?,?)",
                           [(snapshot, kind, data["name"], raw, json.dumps(data))
                            for kind, (raw, data) in uploads.items()])
            db.executemany("INSERT INTO original_uploads VALUES (?,?,?,?,?,?,?)", [
                (snapshot, kind, item["name"], item["raw"], item["sha256"], json.dumps(item["origins"]),
                 item["worksheet"]) for kind, item in originals.items()
            ])
            if connector:
                connector["publish"](db, snapshot)
            if identity_change:
                action, alias, canonical, actor, reason, proof = identity_change
                db.execute("INSERT INTO identity_decisions(workspace,snapshot,alias,canonical,action,actor,evidence,reason,created) "
                           "VALUES (?,?,?,?,?,?,?,?,?)",
                           (workspace, snapshot, alias, canonical, action, actor, json.dumps(proof), reason, now()))
            measures = {"import_completed": 1, "import_seconds": perf_counter() - started,
                        "verification_and_persistence_seconds": perf_counter() - checking,
                        "checks_executed": len(report["tests"])}
            if not previous and any(test["status"] == "FAIL" for test in report["tests"]):
                measures["first_import_with_finding_seconds"] = perf_counter() - started
            operations.record(db, workspace, measures)
            return snapshot

    def guided_import(self, payload):
        documents = payload["documents"]
        if not isinstance(documents, dict) or "subscriptions" not in documents:
            raise ValueError("Include a subscriptions document.")
        approvals = payload["approvals"]
        if not isinstance(approvals, dict) or approvals.keys() != documents.keys():
            raise ValueError("Preview and approve each selected source.")
        originals = {}
        for kind, document in documents.items():
            item = ingestion.normalize(kind, document)
            digest = item["preview"]["digest"]
            if approvals[kind] != digest:
                raise ValueError(f"Preview expired or mapping changed for {kind}.")
            originals[kind] = dict(item, digest=digest)
        subscription = originals["subscriptions"]
        return self.add(dict(payload, name=subscription["name"], csv=subscription["csv"], mapping={},
                             sources={kind: item for kind, item in originals.items() if kind != "subscriptions"}),
                        originals)

    def history(self, allowed=None):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id, workspace, name, created FROM snapshots "
                "WHERE ? IS NULL OR workspace IN (SELECT value FROM json_each(?)) ORDER BY id DESC LIMIT 200",
                (None if allowed is None else 1, json.dumps(sorted(allowed or []))))]

    def delete_workspace(self, workspace, actor, allowed, cutoff=None, retention_days=None):
        if allowed is None or workspace not in allowed:
            raise LookupError("Workspace not found.")
        with self.stripe.lock, closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if cutoff is not None:
                eligible = db.execute("SELECT 1 FROM org_workspaces WHERE workspace=? AND retention_days=? "
                                      "AND EXISTS(SELECT 1 FROM snapshots WHERE workspace=?) "
                                      "AND NOT EXISTS(SELECT 1 FROM snapshots WHERE workspace=? AND created>=?)",
                                      (workspace, retention_days, workspace, workspace, cutoff)).fetchone()
                if not eligible:
                    raise LookupError("Workspace has not reached retention expiry.")
            exists = db.execute("SELECT 1 FROM snapshots WHERE workspace=? UNION ALL "
                                "SELECT 1 FROM stripe_connections WHERE workspace=? LIMIT 1",
                                (workspace, workspace)).fetchone()
            if not exists:
                raise LookupError("Workspace not found.")
            studio.delete(db, workspace)
            for table in ("identity_decisions", "thesis_assumptions", "stripe_runs", "stripe_connections", "crm_runs", "crm_connections",
                          "ai_permissions", "scheduled_runs", "schedules", "finding_states",
                          "operation_settings", "operation_metrics"):
                db.execute(f"DELETE FROM {table} WHERE workspace=?", (workspace,))
            for table in ("reviews", "original_uploads", "financial_sources", "evidence_graphs", "analyst_events"):
                db.execute(f"DELETE FROM {table} WHERE snapshot IN (SELECT id FROM snapshots WHERE workspace=?)",
                           (workspace,))
            db.execute("DELETE FROM snapshots WHERE workspace=?", (workspace,))
            db.execute("INSERT INTO org_audit(org,actor,action,created) SELECT org,?,?,? "
                       "FROM org_workspaces WHERE workspace=?", (actor, "delete workspace", now(), workspace))
            db.execute("DELETE FROM org_workspaces WHERE workspace=?", (workspace,))
            db.execute("INSERT INTO workspace_deletions(workspace_hash,actor,created) VALUES (?,?,?)",
                       (hashlib.sha256(workspace.encode()).hexdigest(), actor, now()))

    def get(self, snapshot, allowed=None):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM snapshots WHERE id=?", (snapshot,)).fetchone()
            if not row or allowed is not None and row["workspace"] not in allowed:
                raise LookupError("Snapshot not found.")
            result = dict(row)
            del result["source"]
            for field in ("options", "rows", "report"):
                result[field] = json.loads(result[field])
            result["sources"] = {item["kind"]: json.loads(item["normalized"]) for item in db.execute(
                "SELECT kind, normalized FROM financial_sources WHERE snapshot=?", (snapshot,))}
            result["reviews"] = [dict(review) for review in db.execute(
                "SELECT * FROM reviews WHERE snapshot=? ORDER BY id", (snapshot,))]
            result["schedule"] = [dict(run) for run in db.execute(
                "SELECT minutes, due FROM schedules WHERE workspace=?", (row["workspace"],))]
            result["scheduled_runs"] = [dict(run) for run in db.execute(
                "SELECT snapshot, ran_at, data_changed, status FROM scheduled_runs WHERE workspace=? "
                "ORDER BY id DESC LIMIT 10", (row["workspace"],))]
            result["studio_runs"] = [dict(run, outcomes=json.loads(run["outcomes"]),
                                          alerts=json.loads(run["alerts"])) for run in db.execute(
                "SELECT evaluated_at,outcomes,alerts FROM studio_runs WHERE snapshot=? ORDER BY id DESC LIMIT 5",
                (snapshot,))]
            return result

    def attach_source(self, snapshot, kind, payload, allowed=None):
        if kind not in SCHEMAS:
            raise ValueError("Unknown financial source type.")
        existing = self.get(snapshot, allowed)
        options = existing["options"]
        if "period_start" not in options:
            raise ValueError("A reporting-period snapshot is required.")
        with closing(self.connect()) as db:
            records = db.execute("SELECT kind, name, raw FROM financial_sources WHERE snapshot=?", (snapshot,))
            sources = {item["kind"]: dict(name=item["name"], csv=item["raw"].decode("utf-8")) for item in records}
            raw = db.execute("SELECT source FROM snapshots WHERE id=?", (snapshot,)).fetchone()["source"]
            originals = {item["kind"]: dict(item, origins=json.loads(item["origins"]),
                                             digest=options["original_uploads"][item["kind"]][2])
                         for item in db.execute("SELECT * FROM original_uploads WHERE snapshot=?", (snapshot,))
                         if item["kind"] != kind}
        sources[kind] = dict(name=payload["name"], csv=payload["csv"])
        return self.add(dict(options, workspace=existing["workspace"], name=existing["name"],
                             csv=raw.decode("utf-8"), sources=sources, base_snapshot=snapshot), originals)

    def identity_history(self, snapshot, allowed=None):
        selected = self.get(snapshot, allowed)
        with closing(self.connect()) as db:
            records = [dict(row) for row in db.execute(
                "SELECT id,snapshot,alias,canonical,action,actor,evidence,reason,created FROM identity_decisions "
                "WHERE workspace=? ORDER BY id DESC LIMIT 100", (selected["workspace"],))]
            active, _ = identity.aliases(db, selected["workspace"])
        return dict(history=records, active=active)

    def decide_identity(self, payload, actor, allowed=None):
        identifier = int(payload["snapshot"])
        selected = self.get(identifier, allowed)
        workspace, options = selected["workspace"], selected["options"]
        action, reason = payload["action"], payload["reason"].strip()
        if not reason or len(reason) > 2000:
            raise ValueError("Provide a reason for this identity decision.")
        with closing(self.connect()) as db:
            if action == "reverse":
                record = db.execute("SELECT alias,canonical,evidence FROM identity_decisions "
                                    "WHERE id=? AND workspace=? AND action='approve'",
                                    (int(payload["mapping"]), workspace)).fetchone()
                if record is None:
                    raise LookupError("Mapping not found.")
                active_record = db.execute("SELECT id,action FROM identity_decisions WHERE workspace=? AND alias=? "
                                           "AND action!='reject' ORDER BY id DESC LIMIT 1",
                                           (workspace, record["alias"])).fetchone()
                if active_record is None or active_record["id"] != int(payload["mapping"]):
                    raise ValueError("Only the current mapping version may be reversed.")
                alias, canonical, proof = record["alias"], record["canonical"], json.loads(record["evidence"])
            else:
                line, candidate = int(payload["line"]), int(payload["candidate"])
                match = next((row for row in evidence.candidates(selected, line) if row["line"] == candidate), None)
                if match is None or action not in {"approve", "reject"}:
                    raise ValueError("Select a valid identity candidate.")
                customers = selected["sources"]["customers"]
                canonical = next(row["id"] for row in customers["rows"] if row["line"] == line)
                alias = match["id"]
                if any(sum(row["id"] == key for row in customers["rows"]) != 1 for key in (alias, canonical)):
                    raise ValueError("Identity decisions require unique customer IDs.")
                proof = dict(snapshot=identifier, canonical_line=line, alias_line=candidate,
                             sha256=customers["sha256"], match=match)
            sources = {item["kind"]: dict(name=item["name"], csv=item["raw"].decode("utf-8")) for item in db.execute(
                "SELECT kind,name,raw FROM financial_sources WHERE snapshot=?", (identifier,))}
            raw = db.execute("SELECT source FROM snapshots WHERE id=?", (identifier,)).fetchone()["source"]
            originals = {item["kind"]: dict(item, origins=json.loads(item["origins"]),
                         digest=options["original_uploads"][item["kind"]][2])
                         for item in db.execute("SELECT * FROM original_uploads WHERE snapshot=?", (identifier,))}
        connector = None
        if options.get("stripe_mode"):
            def publish(db, snapshot):
                db.execute("UPDATE stripe_connections SET snapshot=? WHERE workspace=?", (snapshot, workspace))
            connector = dict(mode=options["stripe_mode"], publish=publish)
        return self.add(dict(options, workspace=workspace, name=selected["name"], csv=raw.decode("utf-8"),
                             sources=sources, base_snapshot=identifier), originals, connector,
                        identity_change=(action, alias, canonical, actor, reason, proof))

    def evidence_at(self, snapshot, key, offset, allowed=None):
        existing = self.get(snapshot, allowed)
        with closing(self.connect()) as db, db:
            stored = db.execute("SELECT graph FROM evidence_graphs WHERE snapshot=?", (snapshot,)).fetchone()
            if stored:
                graph = json.loads(stored["graph"])
            else:
                graph = evidence.graph(existing)
                db.execute("INSERT OR IGNORE INTO evidence_graphs VALUES (?,?)", (snapshot, json.dumps(graph)))
            page = evidence.neighborhood(graph, key, offset)
            page["events"] = [dict(row) for row in db.execute(
                "SELECT target, actor, action, note, created FROM analyst_events WHERE snapshot=? AND target=? "
                "ORDER BY id DESC LIMIT 50", (snapshot, key))]
        if page["node"]["kind"] == "customers":
            page["candidates"] = evidence.candidates(existing, page["node"]["line"])
        return page

    def analyst_event(self, payload, actor, allowed=None):
        snapshot = int(payload["snapshot"])
        target = payload["target"]
        page = self.evidence_at(snapshot, target, 0, allowed)
        action = payload["action"]
        note = payload["note"].strip()
        if not note or len(note) > 2000:
            raise ValueError("Enter an investigation note of at most 2000 characters.")
        if action in {"approve identity", "reject identity"}:
            candidate = int(payload["candidate"])
            if candidate not in {item["line"] for item in page.get("candidates", [])}:
                raise ValueError("Select a listed identity candidate.")
            note = f"Customer candidate line {candidate}. {note}"
        elif action not in {"annotate", "confirmed", "false positive", "assign"}:
            raise ValueError("Unknown analyst action.")
        elif action != "annotate" and page["node"]["kind"] != "finding":
            raise ValueError("Review decisions and assignments require a row-level finding.")
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO analyst_events VALUES (NULL,?,?,?,?,?,?)",
                       (snapshot, target, actor, action, note, now()))
            if action in {"confirmed", "false positive"}:
                source = db.execute("SELECT workspace,created FROM snapshots WHERE id=?", (snapshot,)).fetchone()
                operations.record(db, source["workspace"], {
                    "review_confirmed" if action == "confirmed" else "review_rejected": 1,
                    "seconds_from_snapshot_to_review": max(0, (datetime.now(timezone.utc) -
                                                              datetime.fromisoformat(source["created"])).total_seconds()),
                })

    def thesis_history(self, snapshot, allowed=None):
        existing = self.get(snapshot, allowed)
        with closing(self.connect()) as db:
            assumptions = db.execute("SELECT * FROM thesis_assumptions WHERE workspace=? AND snapshot<=? "
                                     "ORDER BY metric, version", (existing["workspace"], snapshot)).fetchall()
            reports = [(row["id"], json.loads(row["report"])) for row in db.execute(
                "SELECT id, report FROM snapshots WHERE workspace=? AND id<=? ORDER BY id",
                (existing["workspace"], snapshot))]
        return [thesis.evaluate(dict(assumption), [item for item in reports if item[0] >= assumption["snapshot"]])
                for assumption in assumptions]

    def ai_permission(self, snapshot, provider, actor, enabled, allowed=None):
        if provider not in ai_adapter.PROVIDERS or type(enabled) is not bool:
            raise ValueError("Select a provider and an explicit permission state.")
        workspace = self.get(snapshot, allowed)["workspace"]
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO ai_permissions(workspace,provider,enabled,actor,created) VALUES (?,?,?,?,?)",
                       (workspace, provider, enabled, actor, now()))

    def ai_investigation(self, payload, allowed=None):
        snapshot = self.get(int(payload["snapshot"]), allowed)
        name, code = payload["provider"], payload["code"]
        if name not in ai_adapter.PROVIDERS or payload.get("authorize") is not True:
            raise ValueError("Choose and explicitly authorize a provider for this investigation.")
        with closing(self.connect()) as db:
            permission = db.execute("SELECT enabled FROM ai_permissions WHERE workspace=? AND provider=? "
                                    "ORDER BY id DESC LIMIT 1", (snapshot["workspace"], name)).fetchone()
        if not permission or not permission["enabled"]:
            raise ValueError("Workspace consent for the selected provider is required.")
        if name == "fixture":
            if snapshot["workspace"] != stripe_monitor.FIXTURE_WORKSPACE or snapshot["options"].get("stripe_mode") != "fixture":
                raise ValueError("The fixture provider is limited to the synthetic Stripe demo.")
            generate = ai_adapter.fixture
        else:
            if allowed is None:
                raise LookupError("An authenticated workspace is required for external providers.")
            generate = ai_adapter.provider(name)
        if generate is None:
            return dict(summarize(snapshot, code), fallback_reason="No provider credentials or model are configured.")
        try:
            result = ai_adapter.investigate(snapshot, code, payload.get("evidence"), generate)
        except ValueError:
            return dict(summarize(snapshot, code), fallback_reason="Provider or evidence validation failed.")
        return dict(result, mode="synthetic fixture draft" if name == "fixture" else "provider draft")

    def add_thesis(self, payload, actor, allowed=None):
        snapshot = self.get(int(payload["snapshot"]), allowed)
        workspace, metric = snapshot["workspace"], payload["metric"]
        if metric not in thesis.METRICS:
            raise ValueError("Unknown thesis metric.")
        threshold = Decimal(str(payload["threshold"]))
        if not threshold.is_finite() or abs(threshold) > 10**16 or (threshold < 0 and metric != "arr_growth"):
            raise ValueError("Invalid threshold.")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT MAX(version) FROM thesis_assumptions WHERE workspace=? AND metric=?",
                             (workspace, metric)).fetchone()
            db.execute("INSERT INTO thesis_assumptions VALUES (?,?,?,?,?,?,?)",
                       (workspace, metric, (row[0] or 0) + 1, snapshot["id"], str(threshold), actor, now()))

    def review(self, payload, allowed=None):
        snapshot = self.get(int(payload["snapshot"]), allowed)
        code = payload["code"]
        if code not in {test["code"] for test in snapshot["report"]["tests"] if test["status"] == "FAIL"}:
            raise ValueError("Only failed tests can be reviewed.")
        if payload["decision"] not in {"confirmed", "accepted exception", "false positive", "under review"}:
            raise ValueError("Invalid review decision.")
        note = payload["note"].strip()
        if not note or len(note) > 2000:
            raise ValueError("Review note must contain 1–2000 characters.")
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO reviews VALUES (NULL,?,?,?,?,?)",
                       (snapshot["id"], code, payload["decision"], note, now()))

    def schedule(self, snapshot, minutes, allowed=None):
        workspace = self.get(snapshot, allowed)["workspace"]
        if not 0 <= minutes <= 10080:
            raise ValueError("Schedule must be 0–10080 minutes.")
        with closing(self.connect()) as db, db:
            if minutes:
                db.execute("INSERT OR REPLACE INTO schedules VALUES (?,?,?)", (workspace, minutes, now()))
            else:
                db.execute("DELETE FROM schedules WHERE workspace=?", (workspace,))

    def run_due(self, clock=None):
        clock = clock or datetime.now(timezone.utc)
        timestamp = clock.isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            for schedule in db.execute("SELECT * FROM schedules WHERE due<=?", (timestamp,)).fetchall():
                workspace = schedule["workspace"]
                latest = db.execute("SELECT * FROM snapshots WHERE workspace=? ORDER BY id DESC LIMIT 1",
                                    (workspace,)).fetchone()
                previous = db.execute("SELECT snapshot FROM scheduled_runs WHERE workspace=? ORDER BY id DESC LIMIT 1",
                                      (workspace,)).fetchone()
                snapshot_id = latest["id"] if latest else None
                changed = snapshot_id is not None and (previous is None or previous["snapshot"] != snapshot_id)
                status = "no_data"
                if latest:
                    options = json.loads(latest["options"])
                    rows = json.loads(latest["rows"])
                    report = verify(rows, options["as_of"], None if options["reported"] is None else
                                    Decimal(options["reported"]), Decimal(options["concentration"]))
                    if "period_start" in options:
                        sources = {item["kind"]: json.loads(item["normalized"]) for item in db.execute(
                            "SELECT kind, normalized FROM financial_sources WHERE snapshot=?", (snapshot_id,))}
                        sources["subscriptions"] = dict(rows=rows, name=latest["name"],
                                                        sha256=hashlib.sha256(latest["source"]).hexdigest())
                        report["tests"].extend(reconcile(
                            sources, options["period_start"], options["period_end"], options["as_of"],
                            report["currency"], Decimal(options["materiality"]), options.get("settlement_days", 3))["tests"])
                    saved = json.loads(latest["report"])
                    if options.get("extended_checks"):
                        report["revenue_intelligence"] = saved.get("revenue_intelligence")
                        report["tests"][0]["evidence_refs"] = saved["tests"][0]["evidence_refs"]
                        prior_id = saved.get("revision", {}).get("previous")
                        prior = db.execute("SELECT options, report FROM snapshots WHERE id=? AND workspace=?",
                                           (prior_id, workspace)).fetchone()
                        report["tests"].extend(additional_checks(sources, report, options,
                                                                 json.loads(prior["report"]) if prior else None,
                                                                 json.loads(prior["options"]) if prior else {}))
                    expected = {test["code"]: test["status"] for test in saved["tests"]
                                if not test["code"].startswith("STUDIO-")}
                    actual = {test["code"]: test["status"] for test in report["tests"]}
                    status = "matched_saved_results" if actual == expected else "results_changed"
                    prior_id = saved.get("revision", {}).get("previous")
                    previous_report = db.execute("SELECT report FROM snapshots WHERE id=? AND workspace=?",
                                                 (prior_id, workspace)).fetchone()
                    custom = list(studio.active_checks(db, workspace, saved, options,
                                  json.loads(previous_report["report"]) if previous_report else None))
                    if custom:
                        alerts = transitions(db, workspace, custom)
                        db.execute("INSERT INTO studio_runs VALUES (NULL,?,?,?,?,?)",
                                   (workspace, snapshot_id, timestamp, json.dumps(custom), json.dumps(alerts)))
                db.execute("INSERT INTO scheduled_runs VALUES (NULL,?,?,?,?,?)",
                           (workspace, snapshot_id, timestamp, changed, status))
                due = (clock + timedelta(minutes=schedule["minutes"])).isoformat()
                db.execute("UPDATE schedules SET due=? WHERE workspace=?", (due, workspace))


def spreadsheet_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    if isinstance(value, str) and value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


class Handler(BaseHTTPRequestHandler):
    def public_origin(self):
        return getattr(self.server, "public_origin", None) or f"http://127.0.0.1:{self.server.server_port}"

    timeout = 30

    def log_message(self, *_args):
        pass

    def cookie(self):
        try:
            return SimpleCookie(self.headers.get("Cookie", "")).get("jenny_session")
        except CookieError:
            return None

    def authenticate(self):
        access = getattr(self.server, "access", None)
        self.allowed = None
        self.actor = "local demo analyst"
        self.role = "analyst"
        if access is not None:
            cookie = self.cookie()
            if cookie is not None:
                session = self.server.store.session(cookie.value)
                if session is not None and session["account_revision"] == access.revision(session["actor"]):
                    self.actor = session["actor"]
                    account = access.users[self.actor]
                    self.allowed, self.role = organizations.scope(self.server.store, self.actor,
                                                                 set(account["workspaces"]), account.get("role", "analyst"))
                    return True
                self.send(401, {"error": "Session expired or revoked."}, cookie="jenny_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
                return False
            supplied = self.headers.get("Authorization", "")
            if supplied and access.limited():
                self.send(429, {"error": "Too many unsuccessful local login attempts."})
                return False
            identity = access.authenticate(supplied)
            if identity is None:
                if supplied:
                    access.record_failure()
                self.send(401, {"error": "Workspace login required."})
                return False
            self.actor, self.allowed = identity
            self.allowed, self.role = organizations.scope(self.server.store, self.actor, self.allowed,
                                                          access.users[self.actor].get("role", "analyst"))
        return True

    def send(self, status, body, mime="application/json", filename=None, cookie=None):
        data = json.dumps(body).encode() if mime == "application/json" else body
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if cookie:
            if self.public_origin().startswith("https://"):
                cookie += "; Secure"
            self.send_header("Set-Cookie", cookie)
        if status == 401 and not cookie:
            self.send_header("WWW-Authenticate", 'Basic realm="JENNY local", charset="UTF-8"')
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/health":
            self.send(200, {"ok": True})
            return
        if self.headers.get("Host") != urlsplit(self.public_origin()).netloc:
            self.send(403, {"error": "Use the local application URL."})
            return
        public_assets = {"/login": ("login.html", "text/html"), "/login.js": ("login.js", "text/javascript"),
                         "/style.css": ("style.css", "text/css")}
        if self.path in {"/fonts/geist.woff2", "/fonts/geist-mono.woff2",
                         "/fonts/newsreader-normal.woff2", "/fonts/newsreader-italic.woff2"}:
            self.send(200, (ROOT / self.path.lstrip("/")).read_bytes(), "font/woff2")
            return
        if self.path in public_assets:
            name, mime = public_assets[self.path]
            self.send(200, (ROOT / name).read_bytes(), mime + "; charset=utf-8")
            return
        if not self.authenticate():
            return
        try:
            url = urlsplit(self.path)
            if url.path in {"/api/v1/studio", "/api/v1/studio-audit"}:
                identifier = parse_qs(url.query).get("snapshot", [""])[0]
                workspace = studio.scoped_workspace(self.server.store, identifier, self.allowed)
                self.send(200, studio.audit(self.server.store, workspace) if url.path.endswith("-audit")
                          else studio.catalog(self.server.store, workspace))
                return
            if url.path == "/api/v1/stripe":
                workspace = parse_qs(url.query).get("workspace", [""])[0]
                if self.allowed is not None and workspace not in self.allowed:
                    raise LookupError
                self.send(200, self.server.store.stripe.state(workspace, datetime.now(timezone.utc)))
                return
            if url.path in {"/api/v1/crm", "/api/v1/financial-timeline"}:
                workspace = parse_qs(url.query).get("workspace", [""])[0]
                if self.allowed is not None and workspace not in self.allowed:
                    raise LookupError
                if url.path.endswith("/crm"):
                    self.send(200, self.server.store.crm.state(workspace))
                else:
                    with closing(self.server.store.connect()) as db:
                        entries = db.execute("SELECT id,options,report FROM snapshots WHERE workspace=? ORDER BY id DESC LIMIT 30",
                                             (workspace,)).fetchall()
                    timeline = []
                    for item in reversed(entries):
                        report, options = json.loads(item["report"]), json.loads(item["options"])
                        timeline.append(dict(snapshot=item["id"], as_of=options["as_of"], arr=report["arr"],
                                             mrr=report["mrr"], currency=report["currency"],
                                             failed=sum(test["status"] == "FAIL" for test in report["tests"]),
                                             checks=len(report["tests"])))
                    self.send(200, timeline)
                return
            if url.path == "/api/v1/operations":
                workspace = parse_qs(url.query).get("workspace", [""])[0]
                if self.allowed is not None and workspace not in self.allowed:
                    raise LookupError
                with closing(self.server.store.connect()) as db, db:
                    self.send(200, operations.stats(db, workspace))
                return
            assets = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
                      "/ui.js": ("ui.js", "text/javascript"),
                      "/demo-a.csv": ("demo-a.csv", "text/csv"), "/demo-b.csv": ("demo-b.csv", "text/csv")}
            if self.path in assets:
                name, mime = assets[self.path]
                self.send(200, (ROOT / name).read_bytes(), mime + "; charset=utf-8")
            elif self.path == "/api/v1/snapshots":
                self.send(200, self.server.store.history(self.allowed))
            elif self.path.startswith("/api/v1/snapshots/"):
                url = urlsplit(self.path)
                snapshot_id, _, export = url.path.removeprefix("/api/v1/snapshots/").partition("/")
                if export == "evidence":
                    args = parse_qs(url.query)
                    self.send(200, self.server.store.evidence_at(
                        int(snapshot_id), args.get("node", ["metric:arr"])[0],
                        max(0, int(args.get("offset", ["0"])[0])), self.allowed))
                    return
                if export == "thesis":
                    self.send(200, self.server.store.thesis_history(int(snapshot_id), self.allowed))
                    return
                if export == "identities":
                    self.send(200, self.server.store.identity_history(int(snapshot_id), self.allowed))
                    return
                snapshot = self.server.store.get(int(snapshot_id), self.allowed)
                if export == "investigation":
                    args = parse_qs(url.query)
                    self.send(200, summarize(snapshot, args.get("code", ["FIN-001"])[0]))
                elif export == "report.json":
                    self.send(200, snapshot, filename=f"jenny-{snapshot_id}.json")
                elif export in {"report.pdf", "report.xlsx"}:
                    started = perf_counter()
                    with closing(self.server.store.connect()) as db:
                        events = db.execute("SELECT * FROM analyst_events WHERE snapshot=? ORDER BY id",
                                            (snapshot["id"],)).fetchall()
                    try:
                        if export == "report.pdf":
                            self.send(200, analyst_reports.pdf(snapshot, events), "application/pdf", f"jenny-{snapshot_id}.pdf")
                        else:
                            self.send(200, analyst_reports.xlsx(snapshot, events),
                                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                      f"jenny-{snapshot_id}.xlsx")
                        with closing(self.server.store.connect()) as db, db:
                            operations.record(db, snapshot["workspace"], {"report_seconds": perf_counter() - started})
                    except ImportError:
                        self.send(503, {"error": "Install the optional report dependencies first."})
                elif export == "findings.csv":
                    output = io.StringIO()
                    writer = csv.writer(output)
                    writer.writerow(["Code", "Test", "Status", "Evidence lines", "Source references"])
                    for test in snapshot["report"]["tests"]:
                        if test["status"] == "FAIL":
                            writer.writerow(map(spreadsheet_cell, [test["code"], test["title"], test["status"],
                                                                  test["evidence"], json.dumps(test.get("evidence_refs", []))]))
                    self.send(200, output.getvalue().encode(), "text/csv; charset=utf-8", f"jenny-{snapshot_id}.csv")
                elif not export:
                    self.send(200, snapshot)
                else:
                    raise LookupError
            else:
                raise LookupError
        except (LookupError, ValueError):
            self.send(404, {"error": "Resource not found."})

    def do_POST(self):
        origin = self.public_origin()
        request_origin = self.headers.get("Origin")
        proxy_origin = getattr(self.server, "frontend_origin", None)
        if self.headers.get("Host") != urlsplit(origin).netloc or request_origin not in {None, origin, proxy_origin}:
            self.send(403, {"error": "Use the local application URL."})
            return
        if (self.cookie() is not None or self.path in {"/api/v1/login", "/api/v1/logout"}) and (
            request_origin is None or request_origin not in {origin, proxy_origin}
        ):
            self.send(403, {"error": "Same-origin request required."})
            return
        if self.path == "/api/v1/logout":
            cookie = self.cookie()
            if cookie is not None:
                self.server.store.session(cookie.value, revoke=True)
            self.send(200, {"saved": True}, cookie="jenny_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
            return
        if self.path == "/api/v1/login":
            self.handle_login()
            return
        if not self.authenticate():
            return
        if self.path not in {"/api/v1/organization", "/api/v1/research"} and (self.role == "viewer" or self.role == "reviewer" and self.path not in {
            "/api/v1/reviews", "/api/v1/analyst-events", "/api/v1/identity-decisions", "/api/v1/studio"
        }):
            self.send(403, {"error": "This role cannot perform the requested operation."})
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            limit = IMPORT_LIMIT if self.path in {"/api/v1/import-inspect", "/api/v1/import-preview",
                                                 "/api/v1/guided-import"} else LIMIT
            if size <= 0 or size > limit:
                self.send(413, {"error": "Request exceeds the size limit or is empty."})
                return
            if self.headers.get_content_type() != "application/json":
                self.send(415, {"error": "Expected application/json."})
                return
            body = json.loads(self.rfile.read(size))
            if self.path == "/api/v1/research":
                self.send(200, research.investigate(self.server.store, body, self.allowed))
            elif self.path == "/api/v1/organization":
                access = getattr(self.server, "access", None)
                if not access or request_origin is None or request_origin not in {origin, proxy_origin}:
                    raise PermissionError("Organization administration requires authenticated same-origin access.")
                account = access.users[self.actor]
                self.send(200, organizations.admin(self.server.store, body, self.actor, set(account["workspaces"]),
                                                    self.role, access.users))
            elif self.path == "/api/v1/studio":
                if self.role == "reviewer" and body.get("action") not in {"approve", "preview"}:
                    raise PermissionError("Reviewer access is limited to preview and approval.")
                self.send(200, studio.action(self.server.store, body, self.actor, self.role, self.allowed, now()))
            elif self.path in {"/api/v1/crm/configure", "/api/v1/crm/sync", "/api/v1/crm/disconnect", "/api/v1/crm/event"}:
                workspace = body["workspace"].strip()
                if self.allowed is not None and workspace not in self.allowed:
                    raise LookupError
                clock = datetime.now(timezone.utc)
                monitor = self.server.store.crm
                action = self.path.rsplit("/", 1)[1]
                if action == "configure":
                    if body["mode"] == "sandbox" and self.allowed is None:
                        raise LookupError("An authenticated workspace is required for CRM test mode.")
                    try:
                        monitor.configure(workspace, body["provider"], body["mode"], body["minutes"], body.get("profile"), clock)
                    except crm_monitor.ConnectorError as exc:
                        raise ValueError(str(exc)) from None
                elif action == "sync":
                    monitor.sync(workspace, clock)
                else:
                    monitor.update(workspace, action)
                self.send(200, monitor.state(workspace))
            elif self.path in {"/api/v1/stripe/configure", "/api/v1/stripe/sync", "/api/v1/stripe/fixture-event", "/api/v1/stripe/disconnect"}:
                workspace = body["workspace"].strip()
                if self.allowed is not None and workspace not in self.allowed:
                    raise LookupError
                clock = datetime.now(timezone.utc)
                monitor = self.server.store.stripe
                if self.path.endswith("/configure"):
                    if body["mode"] == "sandbox" and self.allowed is None:
                        raise LookupError("An authenticated workspace is required for Stripe test mode.")
                    claimed = None if body.get("reported") in (None, "") else str(number(body["reported"]))
                    monitor.configure(workspace, body["mode"], int(body["minutes"]), claimed, clock)
                elif self.path.endswith("/sync"):
                    monitor.sync(workspace, clock)
                elif self.path.endswith("/disconnect"):
                    monitor.disconnect(workspace)
                else:
                    monitor.queue_fixture(workspace)
                self.send(200, monitor.state(workspace, clock))
            elif self.path == "/api/v1/snapshots":
                if self.allowed is not None and body["workspace"].strip() not in self.allowed:
                    raise LookupError
                self.send(200, {"id": self.server.store.add(body)})
            elif self.path == "/api/v1/import-inspect":
                self.send(200, ingestion.inspect(body["document"]))
            elif self.path == "/api/v1/import-preview":
                self.send(200, ingestion.normalize(body["kind"], body["document"])["preview"])
            elif self.path == "/api/v1/guided-import":
                if self.allowed is not None and body["workspace"].strip() not in self.allowed:
                    raise LookupError
                workspace = body["workspace"].strip()
                try:
                    record = self.server.store.guided_import(body)
                except (ValueError, KeyError, ArithmeticError, TypeError, csv.Error):
                    with closing(self.server.store.connect()) as db, db:
                        operations.record(db, workspace, {"guided_import_attempt": 1, "guided_import_failed": 1})
                    raise
                with closing(self.server.store.connect()) as db, db:
                    operations.record(db, workspace, {"guided_import_attempt": 1, "guided_import_succeeded": 1})
                self.send(200, {"id": record})
            elif self.path == "/api/v1/source-preview":
                kind = body["kind"]
                if kind not in SCHEMAS:
                    raise ValueError("Unknown financial source type.")
                source = parse_source(kind, body["csv"].encode("utf-8"), body["name"][:255])
                self.send(200, {"row_count": len(source["rows"]), "sample": source["rows"][:5],
                                "sha256": source["sha256"]})
            elif self.path == "/api/v1/financial-sources":
                snapshot = self.server.store.attach_source(int(body["snapshot"]), body["kind"], body, self.allowed)
                self.send(200, {"id": snapshot})
            elif self.path == "/api/v1/synthetic":
                from benchmark import fixture

                workspace = "Synthetic SaaS demo"
                if self.allowed is not None and workspace not in self.allowed:
                    raise LookupError
                if body["variant"] not in ("baseline", "revision", "investigation", "corrected"):
                    raise ValueError("Unknown synthetic demo variant.")
                payload, _ = fixture(body["variant"] in {"revision", "corrected"})
                payload["workspace"] = workspace
                if body["variant"] == "investigation":
                    payload.update(reported="620000", extended_checks=True)
                if body["variant"] == "corrected":
                    payload.update(reported="601248", extended_checks=True)
                self.send(200, {"id": self.server.store.add(payload)})
            elif self.path == "/api/v1/reviews":
                self.server.store.review(body, self.allowed)
                self.send(200, {"saved": True})
            elif self.path == "/api/v1/analyst-events":
                self.server.store.analyst_event(body, self.actor, self.allowed)
                self.send(200, {"saved": True})
            elif self.path == "/api/v1/ai-consent":
                self.server.store.ai_permission(int(body["snapshot"]), body["provider"], self.actor,
                                                body["enabled"], self.allowed)
                self.send(200, {"saved": True})
            elif self.path == "/api/v1/identity-decisions":
                self.send(200, {"id": self.server.store.decide_identity(body, self.actor, self.allowed)})
            elif self.path == "/api/v1/workspace-delete":
                if self.role != "owner":
                    self.send(403, {"error": "An authenticated workspace owner is required."})
                    return
                if body["workspace"] != body.get("confirmation"):
                    raise ValueError("Enter the exact workspace name to confirm deletion.")
                self.server.store.delete_workspace(body["workspace"], self.actor, self.allowed)
                self.send(200, {"deleted": True})
            elif self.path == "/api/v1/operations":
                workspace = body["workspace"].strip()
                if self.allowed is not None and workspace not in self.allowed:
                    raise LookupError
                with closing(self.server.store.connect()) as db, db:
                    operations.configure(db, workspace, body["enabled"], body["retention_days"])
                self.send(200, {"saved": True})
            elif self.path == "/api/v1/ai-investigation":
                self.send(200, self.server.store.ai_investigation(body, self.allowed))
            elif self.path == "/api/v1/thesis":
                self.server.store.add_thesis(body, self.actor, self.allowed)
                self.send(200, {"saved": True})
            elif self.path == "/api/v1/schedule":
                self.server.store.schedule(int(body["snapshot"]), int(body["minutes"]), self.allowed)
                self.send(200, {"saved": True})
            elif self.path == "/api/v1/scenarios":
                snapshot = self.server.store.get(int(body["snapshot"]), self.allowed)
                arr = snapshot["report"]["arr"]
                if arr is None:
                    raise ValueError("Scenario requires verified calculation inputs.")
                arr = Decimal(arr)
                churn, multiple = number(body["churn"], 100), number(body["multiple"], 1000)
                threshold = number(body["threshold"])
                baseline = arr * multiple
                stressed = baseline * (1 - churn / 100)
                boundary = (1 - threshold / baseline) * 100 if baseline and threshold <= baseline else None
                self.send(200, dict(baseline=money(baseline), stressed=money(stressed),
                                    break_even_churn=money(boundary) if boundary is not None else None,
                                    below_threshold=stressed < threshold, currency=snapshot["report"]["currency"]))
            else:
                raise LookupError
        except PermissionError as exc:
            self.send(403, {"error": str(exc)})
        except KeyError as exc:
            self.send(400, {"error": f"Missing field: {exc}"})
        except LookupError:
            self.send(404, {"error": "Resource not found."})
        except (ValueError, TypeError, AttributeError, ArithmeticError, csv.Error) as exc:
            self.send(400, {"error": str(exc)})

    def handle_login(self):
        access = getattr(self.server, "access", None)
        if access is None:
            self.send(404, {"error": "Local account configuration is required."})
            return
        if access.limited():
            self.send(429, {"error": "Too many unsuccessful local login attempts."})
            return
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            body = json.loads(self.rfile.read(size))
            identity = access.verify(body["username"], body["password"])
        except (ValueError, TypeError, KeyError, AttributeError):
            self.send(400, {"error": "Invalid login request."})
            return
        if not identity:
            access.record_failure()
            self.send(401, {"error": "Invalid account credentials."},
                      cookie="jenny_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")
            return
        current = self.cookie()
        if current:
            self.server.store.session(current.value, revoke=True)
        actor, _ = identity
        token = self.server.store.create_session(actor, access.revision(actor))
        self.send(200, {"actor": actor},
                  cookie=f"jenny_session={token}; Path=/; Max-Age=28800; HttpOnly; SameSite=Strict")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--db", default=os.environ.get("JENNY_DB", str(ROOT / "jenny.sqlite3")))
    parser.add_argument("--auth-file", type=Path)
    parser.add_argument("--hash-password", action="store_true")
    args = parser.parse_args()
    if args.hash_password:
        from getpass import getpass

        print(password_hash(getpass("Password: ")))
        raise SystemExit
    config = os.environ.get("JENNY_ACCOUNTS_JSON")
    public_origin = os.environ.get("JENNY_PUBLIC_ORIGIN")
    if not public_origin and os.environ.get("RAILWAY_PUBLIC_DOMAIN"):
        public_origin = "https://" + os.environ["RAILWAY_PUBLIC_DOMAIN"]
    if (public_origin or os.environ.get("RAILWAY_ENVIRONMENT_ID")) and not (args.auth_file or config):
        parser.error("Hosted deployment requires JENNY_ACCOUNTS_JSON or --auth-file.")
    if public_origin and not re.fullmatch(r"https://[a-zA-Z0-9.-]+", public_origin):
        parser.error("JENNY_PUBLIC_ORIGIN must be a single HTTPS origin without a path.")
    if not (args.auth_file or config) and any(os.environ.get(key) for key in ("JENNY_STRIPE_KEY", "JENNY_OPENAI_KEY",
                               "JENNY_ANTHROPIC_KEY", "JENNY_HUBSPOT_TOKEN", "JENNY_SALESFORCE_TOKEN")):
        parser.error("External credentials require --auth-file.")
    frontend_origin = os.environ.get("JENNY_FRONTEND_ORIGIN")
    if frontend_origin and (not public_origin or not re.fullmatch(r"https://[a-zA-Z0-9.-]+", frontend_origin)):
        parser.error("JENNY_FRONTEND_ORIGIN requires a hosted backend and a single HTTPS origin.")
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    server.store = Store(args.db)
    if not (args.auth_file or config):
        with closing(server.store.connect()) as db:
            if db.execute("SELECT 1 FROM orgs LIMIT 1").fetchone():
                server.server_close()
                parser.error("An organization database requires --auth-file.")
    server.access = Access(args.auth_file, config) if args.auth_file or config else None
    server.public_origin = public_origin
    server.frontend_origin = frontend_origin

    def monitor():
        import time

        while True:
            try:
                server.store.run_due()
                server.store.stripe.run_due(datetime.now(timezone.utc))
                server.store.crm.run_due(datetime.now(timezone.utc))
                organizations.expire(server.store, datetime.now(timezone.utc))
            except (sqlite3.Error, ValueError, ArithmeticError) as exc:
                print(f"Scheduled verification failed ({type(exc).__name__}).", flush=True)
            time.sleep(15)

    threading.Thread(target=monitor, daemon=True).start()
    print(f"JENNY available at http://127.0.0.1:{server.server_port}", flush=True)
    server.serve_forever()
