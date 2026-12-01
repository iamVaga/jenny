"""Versioned thresholds over persisted snapshot metrics."""

from decimal import Decimal

from engine import money

SCHEMA = """
CREATE TABLE IF NOT EXISTS thesis_assumptions (
    workspace TEXT NOT NULL, metric TEXT NOT NULL, version INTEGER NOT NULL,
    snapshot INTEGER NOT NULL REFERENCES snapshots(id), threshold TEXT NOT NULL,
    actor TEXT NOT NULL, created TEXT NOT NULL, PRIMARY KEY(workspace, metric, version)
);
"""

METRICS = {
    "arr_growth": "min", "nrr": "min", "concentration": "max",
    "collection_rate": "min", "overdue_receivables": "max",
}


def observe(metric, current, baseline):
    if current["currency"] != baseline["currency"] and metric in {"arr_growth", "overdue_receivables"}:
        return None
    if metric == "arr_growth":
        if baseline["arr"] in (None, "0.00") or current["arr"] is None:
            return None
        return money((Decimal(current["arr"]) / Decimal(baseline["arr"]) - 1) * 100)
    if metric == "concentration":
        return current.get(metric)
    if metric == "nrr":
        return (current.get("revenue_intelligence") or {}).get(metric)
    return (current.get("reconciliation") or {}).get(metric)


def evaluate(assumption, snapshots):
    baseline = snapshots[0][1]
    threshold = Decimal(assumption["threshold"])
    metric = assumption["metric"]
    history = []
    for snapshot, report in snapshots:
        observed = observe(metric, report, baseline)
        status = "INSUFFICIENT_EVIDENCE"
        if observed is not None:
            passes = Decimal(observed) >= threshold if METRICS[metric] == "min" else Decimal(observed) <= threshold
            status = "PASS" if passes else "FAIL"
        history.append(dict(snapshot=snapshot, value=observed, status=status))
    return dict(assumption, operator=METRICS[metric], baseline=history[0], latest=history[-1], history=history)
