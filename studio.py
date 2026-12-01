"""Declarative financial rules. All operands are persisted, approved metrics."""

import json
import re
from contextlib import closing
from datetime import date
from decimal import Decimal

from reconciliation import finding_id

METRICS = {
    "arr": ("currency", "FIN-001"), "mrr": ("currency", "FIN-002"),
    "concentration": ("percent", "FIN-013"),
    "nrr": ("percent", None), "grr": ("percent", None),
    "customer_churn": ("percent", None), "revenue_churn": ("percent", None),
    "collection_rate": ("percent", None), "overdue_receivables": ("currency", None),
}
RETENTION = {"nrr", "grr", "customer_churn", "revenue_churn"}
COLLECTION = {"collection_rate", "overdue_receivables"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS studio_rules (
 id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, library TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS studio_versions (
 rule INTEGER NOT NULL REFERENCES studio_rules(id), version INTEGER NOT NULL, definition TEXT NOT NULL,
 actor TEXT NOT NULL, created TEXT NOT NULL, approved_by TEXT, approved_at TEXT,
 PRIMARY KEY(rule,version)
);
CREATE TABLE IF NOT EXISTS studio_assignments (
 rule INTEGER PRIMARY KEY REFERENCES studio_rules(id), version INTEGER NOT NULL, enabled INTEGER NOT NULL,
 FOREIGN KEY(rule,version) REFERENCES studio_versions(rule,version)
);
CREATE TABLE IF NOT EXISTS studio_audit (
 id INTEGER PRIMARY KEY, rule INTEGER NOT NULL REFERENCES studio_rules(id), version INTEGER NOT NULL,
 action TEXT NOT NULL, actor TEXT NOT NULL, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS studio_runs (
 id INTEGER PRIMARY KEY, workspace TEXT NOT NULL, snapshot INTEGER NOT NULL REFERENCES snapshots(id),
 evaluated_at TEXT NOT NULL, outcomes TEXT NOT NULL, alerts TEXT NOT NULL
);
"""


def numeric(value):
    result = Decimal(str(value))
    if not result.is_finite() or abs(result) > 10**16:
        raise ValueError("Threshold outside allowed range.")
    return result


def validate(data):
    fields = {"name", "description", "metric", "operator", "threshold", "upper", "unit", "currency", "materiality",
              "period", "evidence", "severity", "frequency", "review_required", "exclusion", "max_age_days"}
    if not isinstance(data, dict) or data.keys() - fields:
        raise ValueError("Unsupported rule field.")
    metric, operator = data["metric"], data["operator"]
    if metric not in METRICS or operator not in {"gt", "lt", "eq", "between", "pct_change"}:
        raise ValueError("Unsupported metric or operator.")
    unit, _ = METRICS[metric]
    if data["unit"] != ("percent" if operator == "pct_change" else unit):
        raise ValueError("Measurement units do not match the metric and operator.")
    currency = data.get("currency", "")
    if currency and not re.fullmatch("[A-Z]{3}", currency):
        raise ValueError("Use a three-letter currency code.")
    if unit == "currency" and not currency:
        raise ValueError("A currency is required for monetary metrics.")
    result = dict(data)
    for field in ("name", "description"):
        if not isinstance(data[field], str) or not 1 <= len(data[field].strip()) <= 250:
            raise ValueError("Name and description are required.")
    result["threshold"] = str(numeric(data["threshold"]))
    materiality = numeric(data.get("materiality", "0"))
    if materiality < 0:
        raise ValueError("Materiality must be nonnegative.")
    result["materiality"] = str(materiality)
    if operator == "between":
        result["upper"] = str(numeric(data["upper"]))
        if Decimal(result["upper"]) < Decimal(result["threshold"]):
            raise ValueError("Upper threshold must be at least the lower threshold.")
    elif data.get("upper") not in ("", None):
        raise ValueError("An upper threshold is only allowed for between.")
    defaults = dict(period="any", evidence="source_rows", severity="medium", frequency="each_snapshot",
                    review_required=True, exclusion="none", max_age_days=0)
    for field, default in defaults.items():
        result[field] = data.get(field, default)
    if (result["period"] not in {"any", "monthly"} or result["evidence"] != "source_rows" or
            result["severity"] not in {"low", "medium", "high"} or
            result["frequency"] not in {"each_snapshot", "manual"} or
            result["exclusion"] not in {"none", "zero_value"} or
            type(result["review_required"]) is not bool or type(result["max_age_days"]) is not int or
            not 0 <= result["max_age_days"] <= 3650):
        raise ValueError("Unsupported rule applicability, evidence or workflow settings.")
    if result["exclusion"] == "zero_value" and operator == "eq" and Decimal(result["threshold"]) == 0:
        raise ValueError("Zero exclusion conflicts with a zero equality threshold.")
    result["currency"] = currency
    return result


def observation(report, metric):
    if metric in RETENTION:
        return (report.get("revenue_intelligence") or {}).get(metric), report.get("studio_metric_evidence", {}).get("retention", [])
    if metric in COLLECTION:
        return (report.get("reconciliation") or {}).get(metric), report.get("studio_metric_evidence", {}).get("collection", [])
    check = next((item for item in report["tests"] if item["code"] ==
                  ("FIN-001" if metric == "mrr" else METRICS[metric][1])), {})
    return report.get(metric), check.get("evidence_refs", [])


def evaluate(rule, report, options, prior=None, clock=None):
    metric, op = rule["metric"], rule["operator"]
    materiality = Decimal(rule["materiality"])
    raw, refs = observation(report, metric)
    result = dict(title=rule["name"], expected=rule["threshold"], observed=raw, evidence=[],
                  evidence_refs=refs, materiality=rule["materiality"], methodology=f"Studio {metric} {op}",
                  severity=rule["severity"], review_required=rule["review_required"])
    if rule["currency"] and rule["currency"] != report["currency"]:
        return dict(result, status="NOT_APPLICABLE", reason="Snapshot currency differs.")
    if rule["period"] == "monthly":
        start, end = options.get("period_start"), options.get("period_end")
        if not start or not end:
            return dict(result, status="INSUFFICIENT_EVIDENCE", reason="Reporting period is missing.")
        first, last = date.fromisoformat(start), date.fromisoformat(end)
        if first.day != 1 or last.day != 1 or last.year * 12 + last.month - first.year * 12 - first.month != 1:
            return dict(result, status="NOT_APPLICABLE", reason="Not a calendar-month period.")
    if rule["max_age_days"] and clock and (clock - date.fromisoformat(options["as_of"])).days > rule["max_age_days"]:
        return dict(result, status="INSUFFICIENT_EVIDENCE", reason="Snapshot cutoff is stale.")
    if not refs or raw is None:
        return dict(result, status="INSUFFICIENT_EVIDENCE", reason="Metric or source evidence is missing.")
    try:
        value, threshold = numeric(raw), numeric(rule["threshold"])
        if rule["exclusion"] == "zero_value" and value == 0:
            return dict(result, status="NOT_APPLICABLE", reason="Approved zero-value exclusion.")
        if op == "pct_change":
            old, baseline_refs = observation(prior, metric) if prior and prior.get("currency") == report["currency"] else (None, [])
            if old is None or numeric(old) == 0 or not baseline_refs:
                return dict(result, status="INSUFFICIENT_EVIDENCE", reason="Comparable nonzero baseline required.")
            value = (value - numeric(old)) * 100 / abs(numeric(old))
            result["observed"] = str(value)
            result["baseline_observed"] = old
            result["baseline_evidence_refs"] = baseline_refs
        fail = {
            "gt": lambda: value > threshold + materiality,
            "lt": lambda: value < threshold - materiality,
            "eq": lambda: abs(value - threshold) <= materiality,
            "between": lambda: threshold - materiality <= value <= Decimal(rule["upper"]) + materiality,
            "pct_change": lambda: value > threshold + materiality,
        }[op]()
        return dict(result, status="FAIL" if fail else "PASS")
    except (ArithmeticError, ValueError, KeyError):
        return dict(result, status="ERROR", reason="Invalid persisted numeric inputs.")


def compile_text(text, adapter=None):
    if not isinstance(text, str) or len(text) > 500:
        raise ValueError("Enter a rule instruction of at most 500 characters.")
    if adapter is not None:
        return validate(adapter(text))
    match = re.fullmatch(r"\s*flag customer concentration (above|below) (\d+(?:\.\d+)?)\s*(?:percent|%)"
                         r"(?: whenever monthly recurring revenue is calculated)?\.?\s*", text, re.I)
    if not match:
        raise ValueError("Unsupported instruction. Use 'Flag customer concentration above 15 percent'.")
    return validate(dict(name="Customer concentration", description="Flag the specified concentration threshold.",
                         metric="concentration", operator="gt" if match[1].lower() == "above" else "lt",
                         threshold=match[2], unit="percent"))


def active_checks(db, workspace, report, options, prior):
    for item in db.execute("SELECT a.rule,a.version,v.definition FROM studio_assignments a "
                           "JOIN studio_rules r ON r.id=a.rule JOIN studio_versions v "
                           "ON v.rule=a.rule AND v.version=a.version WHERE r.workspace=? AND a.enabled=1",
                           (workspace,)):
        rule = json.loads(item["definition"])
        if rule["frequency"] == "each_snapshot":
            result = evaluate(rule, report, options, prior, date.today())
            code = f"STUDIO-{item['rule']}"
            identifier = finding_id(code, "snapshot", "")
            status = result["status"]
            exceptions = [dict(id=identifier, status=status, reason=result.get("reason", "Configured threshold triggered."),
                               exposure=None, evidence=result["evidence_refs"])] if status == "FAIL" else []
            yield dict(result, code=code, definition_version=item["version"], version=item["version"],
                       finding_id=identifier, exceptions=exceptions, passed=[identifier] if status == "PASS" else [])


def catalog(store, workspace):
    with closing(store.connect()) as db:
        return [dict(row, definition=json.loads(row["definition"])) for row in db.execute(
            "SELECT r.id,r.library,v.*,a.version AS assigned_version,a.enabled "
            "FROM studio_rules r JOIN studio_versions v ON v.rule=r.id "
            "LEFT JOIN studio_assignments a ON a.rule=r.id WHERE r.workspace=? ORDER BY r.id,v.version DESC",
            (workspace,))]


def audit(store, workspace):
    with closing(store.connect()) as db:
        return [dict(row) for row in db.execute(
            "SELECT a.rule,a.version,a.action,a.actor,a.created FROM studio_audit a "
            "JOIN studio_rules r ON a.rule=r.id WHERE r.workspace=? ORDER BY a.id DESC LIMIT 100",
            (workspace,))]


def scoped_workspace(store, snapshot, allowed):
    return store.get(int(snapshot), allowed)["workspace"]


def action(store, payload, actor, role, allowed, timestamp):
    workspace = scoped_workspace(store, payload["snapshot"], allowed)
    command = payload["action"]
    if command == "compile":
        return {"definition": compile_text(payload["instruction"])}
    if command == "preview":
        definition = validate(payload["definition"])
        with closing(store.connect()) as db:
            records = db.execute("SELECT id,report,options FROM snapshots WHERE workspace=? AND id<=? "
                                 "ORDER BY id DESC LIMIT 30", (workspace, int(payload["snapshot"]))).fetchall()
        outcomes, previous = [], None
        for row in reversed(records):
            report, options = json.loads(row["report"]), json.loads(row["options"])
            outcomes.append(dict(evaluate(definition, report, options, previous,
                                          date.fromisoformat(options["as_of"])), snapshot=row["id"]))
            previous = report
        return {"outcomes": outcomes}
    with closing(store.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM snapshots WHERE id=? AND workspace=?",
                          (int(payload["snapshot"]), workspace)).fetchone():
            raise LookupError("Snapshot no longer exists.")
        if command == "share":
            if role != "owner" or allowed is None:
                raise PermissionError("Organization owner required.")
            target = payload["target"].strip()
            scope = db.execute("SELECT a.org FROM org_workspaces a JOIN org_workspaces b ON a.org=b.org "
                               "JOIN org_members m ON m.org=a.org AND m.role='owner' "
                               "WHERE a.workspace=? AND b.workspace=? AND m.actor=?", (workspace, target, actor)).fetchone()
            if not scope or target == workspace or target not in allowed:
                raise LookupError("Choose another authorized workspace in the same organization.")
            library = payload["library"].strip()
            selected = db.execute(
                "SELECT r.id,v.version,v.definition FROM studio_rules r JOIN studio_versions v ON r.id=v.rule "
                "WHERE r.workspace=? AND r.library=? AND v.approved_by IS NOT NULL AND v.version=("
                "SELECT MAX(v2.version) FROM studio_versions v2 WHERE v2.rule=r.id AND v2.approved_by IS NOT NULL) "
                "ORDER BY r.id", (workspace, library)).fetchall()
            if not selected:
                raise LookupError("No approved rules in that library.")
            for item in selected:
                copied = db.execute("INSERT INTO studio_rules(workspace,library) VALUES (?,?)",
                                    (target, library)).lastrowid
                db.execute("INSERT INTO studio_versions VALUES (?,1,?,?,?,NULL,NULL)",
                           (copied, item["definition"], actor, timestamp))
                db.executemany("INSERT INTO studio_audit(rule,version,action,actor,created) VALUES (?,?,?,?,?)",
                               [(item["id"], item["version"], "shared", actor, timestamp),
                                (copied, 1, "shared draft", actor, timestamp)])
            return {"copied": len(selected)}
        if command == "create":
            library = payload["library"].strip()
            if not 1 <= len(library) <= 80:
                raise ValueError("Name the library.")
            identifier = db.execute("INSERT INTO studio_rules(workspace,library) VALUES (?,?)",
                                    (workspace, library)).lastrowid
        else:
            identifier = int(payload["rule"])
            if not db.execute("SELECT 1 FROM studio_rules WHERE id=? AND workspace=?",
                              (identifier, workspace)).fetchone():
                raise LookupError("Rule not found.")
        if command in {"create", "revise"}:
            definition = validate(payload["definition"])
            version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM studio_versions WHERE rule=?",
                                 (identifier,)).fetchone()[0]
            db.execute("INSERT INTO studio_versions VALUES (?,?,?,?,?,NULL,NULL)",
                       (identifier, version, json.dumps(definition), actor, timestamp))
        else:
            version = int(payload["version"])
            selected = db.execute("SELECT actor,approved_by FROM studio_versions WHERE rule=? AND version=?",
                                  (identifier, version)).fetchone()
            if selected is None:
                raise LookupError("Rule version not found.")
            if command == "approve":
                if ((role not in {"owner", "reviewer"} or selected["actor"] == actor) and allowed is not None):
                    raise PermissionError("A separate reviewer or owner must approve the rule.")
                if selected["approved_by"] is not None:
                    raise ValueError("This version is already approved.")
                db.execute("UPDATE studio_versions SET approved_by=?,approved_at=? WHERE rule=? AND version=?",
                           (actor, timestamp, identifier, version))
            elif command in {"enable", "disable"}:
                if role == "reviewer":
                    raise PermissionError("Only an analyst or owner can change assignments.")
                if selected["approved_by"] is None:
                    raise ValueError("Approve the rule version before assigning it.")
                db.execute("INSERT OR REPLACE INTO studio_assignments VALUES (?,?,?)",
                           (identifier, version, command == "enable"))
            else:
                raise ValueError("Unknown Studio action.")
        db.execute("INSERT INTO studio_audit(rule,version,action,actor,created) VALUES (?,?,?,?,?)",
                   (identifier, version, command, actor, timestamp))
        return {"rule": identifier, "version": version}


def delete(db, workspace):
    db.execute("DELETE FROM studio_runs WHERE workspace=?", (workspace,))
    for table in ("studio_assignments", "studio_audit", "studio_versions"):
        db.execute(f"DELETE FROM {table} WHERE rule IN (SELECT id FROM studio_rules WHERE workspace=?)", (workspace,))
    db.execute("DELETE FROM studio_rules WHERE workspace=?", (workspace,))


def signature(db, workspace):
    return [list(row) for row in db.execute(
        "SELECT a.rule,a.version FROM studio_assignments a JOIN studio_rules r ON r.id=a.rule "
        "WHERE r.workspace=? AND a.enabled=1 ORDER BY a.rule", (workspace,))]
