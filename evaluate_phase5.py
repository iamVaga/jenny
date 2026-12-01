"""Additional synthetic holdout checks for the connected workflow."""

import json
import tempfile
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from app import Store
from stripe_fixture import fixture_transport
from stripe_monitor import StripeMonitor
from stripe_readonly import StripeUnavailable


def evaluate():
    started = perf_counter()
    expected = {
        "baseline_arr_claim": "FAIL",
        "baseline_payout": "PASS",
        "revised_arr_claim": "PASS",
        "revised_payout": "FAIL",
        "incomplete_page": "partial",
        "transport_error": "failed",
        "aged_successful_sync": "stale",
    }
    observed, errors = {}, {}
    evidence_total = evidence_valid = 0
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "holdout.sqlite3")
        workspace = "Synthetic holdout"
        monitor = StripeMonitor(store, live_workspace=workspace, transport=fixture_transport())
        clock = datetime(2026, 11, 30, 23, tzinfo=timezone.utc)
        monitor.configure(workspace, "sandbox", 15, "6800", clock)
        baseline = monitor.sync(workspace, clock)
        monitor.transport = fixture_transport(True)
        monitor.configure(workspace, "sandbox", 15, "6000", clock)
        revised = monitor.sync(workspace, clock)
        for name, result in (("baseline", baseline), ("revised", revised)):
            current = store.get(result["snapshot"])
            checks = {test["code"]: test for test in current["report"]["tests"]}
            observed[f"{name}_arr_claim"] = checks["FIN-001"]["status"]
            observed[f"{name}_payout"] = checks["STRIPE-001"]["status"]
            errors[f"{name}_arr"] = str(abs(Decimal(current["report"]["arr"]) - Decimal("6000")))
            errors[f"{name}_mrr"] = str(abs(Decimal(current["report"]["mrr"]) - Decimal("500")))
            for check in (checks["FIN-001"], checks["STRIPE-001"]):
                for ref in check.get("evidence_refs", ()):
                    evidence_total += 1
                    source = current["sources"].get(ref["source"])
                    rows = current["rows"] if ref["source"] == "subscriptions" else source["rows"]
                    evidence_valid += any(row["line"] == ref["line"] and
                                          (not ref.get("record_id") or row["id"] == ref["record_id"])
                                          for row in rows)
        revised_check = next(test for test in store.get(revised["snapshot"])["report"]["tests"]
                             if test["code"] == "STRIPE-001")
        errors["revised_payout_difference"] = str(abs(Decimal(revised_check["exceptions"][0]["exposure"]) - Decimal("2")))
        observed["aged_successful_sync"] = monitor.state(workspace, datetime.now(timezone.utc)
                                                       + timedelta(hours=3))["status"]
        monitor.transport = lambda *_: {"data": [], "has_more": True}
        partial = monitor.sync(workspace, clock)
        observed["incomplete_page"] = partial["status"]

        def unavailable(*_):
            raise StripeUnavailable("Synthetic transport failure")

        monitor.transport = unavailable
        failed = monitor.sync(workspace, clock)
        observed["transport_error"] = failed["status"]
        preserved = baseline["snapshot"] != revised["snapshot"] == partial["snapshot"] == failed["snapshot"]
    errors_found = {key: observed.get(key) for key in expected if observed.get(key) != expected[key]}
    tp = sum(expected[key] == observed.get(key) == "FAIL" for key in expected)
    fp = sum(expected[key] != "FAIL" and observed.get(key) == "FAIL" for key in expected)
    fn = sum(expected[key] == "FAIL" and observed.get(key) != "FAIL" for key in expected)
    return dict(outcomes=len(expected), matches=len(expected) - len(errors_found),
                precision=tp / (tp + fp) if tp + fp else None, recall=tp / (tp + fn),
                f1=2 * tp / (2 * tp + fp + fn), false_positive_rate=fp / (len(expected) - tp - fn),
                absolute_calculation_error=errors, evidence_valid=evidence_valid, evidence_total=evidence_total,
                incomplete_runs_preserve_last_complete=preserved,
                seconds=round(perf_counter() - started, 4), mismatches=errors_found)


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
