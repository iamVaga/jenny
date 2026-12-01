"""Local organization administration layered over authenticated accounts."""

import hashlib
import secrets
from contextlib import closing
from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS org_members (
 actor TEXT PRIMARY KEY, org INTEGER NOT NULL REFERENCES orgs(id), role TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS org_workspaces (
 workspace TEXT PRIMARY KEY, org INTEGER NOT NULL REFERENCES orgs(id),
 retention_days INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS org_invites (
 token_hash TEXT PRIMARY KEY, org INTEGER NOT NULL REFERENCES orgs(id),
 recipient TEXT NOT NULL, role TEXT NOT NULL, expires TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS org_audit (
 id INTEGER PRIMARY KEY, org INTEGER NOT NULL REFERENCES orgs(id), actor TEXT NOT NULL,
 action TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS snapshot_sequence (key INTEGER PRIMARY KEY CHECK(key=1), value INTEGER NOT NULL);
"""


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def scope(store, actor, legacy, role):
    with closing(store.connect()) as db:
        member = db.execute("SELECT org,role FROM org_members WHERE actor=?", (actor,)).fetchone()
        if member:
            return {row["workspace"] for row in db.execute("SELECT workspace FROM org_workspaces WHERE org=?",
                                                           (member["org"],))}, member["role"]
        claimed = {row["workspace"] for row in db.execute("SELECT workspace FROM org_workspaces")}
        return legacy - claimed, role


def admin(store, body, actor, legacy, role, accounts):
    command = body["action"]
    clock = datetime.now(timezone.utc)
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        member = db.execute("SELECT org,role FROM org_members WHERE actor=?", (actor,)).fetchone()
        if command == "accept":
            token = body["token"]
            if not isinstance(token, str) or len(token) > 128 or member:
                raise PermissionError("Invalid or unavailable invitation.")
            row = db.execute("DELETE FROM org_invites WHERE token_hash=? AND recipient=? AND expires>? "
                             "RETURNING org,role", (digest(token), actor, clock.isoformat())).fetchone()
            if row is None:
                raise PermissionError("Invalid or unavailable invitation.")
            org = row["org"]
            db.execute("INSERT INTO org_members VALUES (?,?,?)", (actor, org, row["role"]))
            result = {"organization": org}
        elif command == "provision":
            if member or role != "owner":
                raise PermissionError("An unassigned owner account is required.")
            name = body["name"].strip()
            workspace = body["workspace"].strip()
            if not 1 <= len(name) <= 100 or workspace not in legacy or workspace == "Synthetic Stripe sandbox" or db.execute(
                "SELECT 1 FROM org_workspaces WHERE workspace=? UNION ALL SELECT 1 FROM workspace_deletions "
                "WHERE workspace_hash=?", (workspace, digest(workspace))
            ).fetchone():
                raise PermissionError("Choose an unclaimed workspace already assigned to this owner.")
            org = db.execute("INSERT INTO orgs(name) VALUES (?)", (name,)).lastrowid
            db.execute("INSERT INTO org_members VALUES (?,?, 'owner')", (actor, org))
            db.execute("INSERT INTO org_workspaces(workspace,org) VALUES (?,?)", (workspace, org))
            result = {"organization": org}
        else:
            if not member or member["role"] != "owner":
                raise PermissionError("Organization owner required.")
            org = member["org"]
            result = {"organization": org}
            if command == "workspace":
                workspace = body["workspace"].strip()
                if not 1 <= len(workspace) <= 100 or workspace == "Synthetic Stripe sandbox" or any(workspace in account["workspaces"]
                                                          for account in accounts.values()) or db.execute(
                    "SELECT 1 FROM org_workspaces WHERE workspace=? UNION ALL "
                    "SELECT 1 FROM snapshots WHERE workspace=? UNION ALL "
                    "SELECT 1 FROM stripe_connections WHERE workspace=? UNION ALL "
                    "SELECT 1 FROM workspace_deletions WHERE workspace_hash=?",
                    (workspace, workspace, workspace, digest(workspace)),
                ).fetchone():
                    raise ValueError("Use a new, unclaimed workspace name.")
                db.execute("INSERT INTO org_workspaces(workspace,org) VALUES (?,?)", (workspace, org))
            elif command == "invite":
                recipient, invited_role = body["recipient"], body["role"]
                if recipient not in accounts or invited_role not in {"analyst", "reviewer", "viewer"} or db.execute(
                    "SELECT 1 FROM org_members WHERE actor=?", (recipient,)
                ).fetchone():
                    raise ValueError("Invite an eligible provisioned account.")
                token = secrets.token_urlsafe(32)
                expires = (clock + timedelta(hours=24)).isoformat()
                db.execute("DELETE FROM org_invites WHERE expires<=? OR (org=? AND recipient=?)",
                           (clock.isoformat(), org, recipient))
                db.execute("INSERT INTO org_invites VALUES (?,?,?,?,?)",
                           (digest(token), org, recipient, invited_role, expires))
                result.update(token=token, expires=expires)
            elif command == "retention":
                days = body["days"]
                if type(days) is not int or not (days == 0 or 30 <= days <= 3650):
                    raise ValueError("Use zero to disable, or 30–3650 days.")
                if db.execute("UPDATE org_workspaces SET retention_days=? WHERE org=? AND workspace=?",
                              (days, org, body["workspace"])).rowcount != 1:
                    raise LookupError("Workspace not found.")
            elif command == "audit":
                return {"events": [dict(row) for row in db.execute(
                    "SELECT actor,action,created FROM org_audit WHERE org=? ORDER BY id DESC LIMIT 100", (org,))]}
            else:
                raise ValueError("Unknown organization action.")
        db.execute("INSERT INTO org_audit(org,actor,action,created) VALUES (?,?,?,?)",
                   (org, actor, command, clock.isoformat()))
        return result


def next_snapshot(db):
    db.execute("INSERT OR IGNORE INTO snapshot_sequence SELECT 1,COALESCE(MAX(id),0) FROM snapshots")
    return db.execute("UPDATE snapshot_sequence SET value=value+1 WHERE key=1 RETURNING value").fetchone()[0]


def expire(store, clock):
    with closing(store.connect()) as db:
        policies = list(db.execute("SELECT workspace,retention_days FROM org_workspaces WHERE retention_days>0"))
    for policy in policies:
        cutoff = (clock - timedelta(days=policy["retention_days"])).isoformat()
        try:
            store.delete_workspace(policy["workspace"], "retention policy", {policy["workspace"]},
                                   cutoff=cutoff, retention_days=policy["retention_days"])
        except LookupError:
            continue
