"""Hand-specified synthetic revenue and reconciliation holdout."""

import io
import json
import csv
from decimal import Decimal
from time import perf_counter

from engine import FIELDS, verify
from intelligence import revenue_intelligence
from reconciliation import SCHEMAS, parse_source, reconcile

# Expected outcomes are stated independently of the engine's outputs.
SUBSCRIPTIONS = [
    ["M", "A", "100", "USD", "monthly", "2025-01-01", "2026-10-01", "recurring", "no"],
    ["M2", "A", "150", "USD", "monthly", "2026-10-01", "", "recurring", "yes"],
    ["Y", "B", "2400", "USD", "annual", "2025-12-01", "", "recurring", "yes"],
    ["C", "C", "50", "USD", "monthly", "2026-10-01", "", "recurring", "yes"],
    ["X", "D", "50", "USD", "monthly", "2025-01-01", "2026-10-01", "recurring", "no"],
    ["F", "C", "300", "USD", "monthly", "2026-10-01", "", "one_time", "yes"],
]
EXPECTED = {"arr": "4800.00", "mrr": "400.00", "nrr": "100.00", "grr": "85.71",
            "customer_churn": "33.33", "revenue_churn": "14.29"}
STATUSES = {"FIN-001": "FAIL", "FIN-003": "FAIL", "FIN-004": "PASS", "FIN-005": "PASS",
            "FIN-014": "INSUFFICIENT_EVIDENCE", "FIN-016": "FAIL", "FIN-018": "INSUFFICIENT_EVIDENCE",
            "FIN-021": "PASS", "FIN-022": "PASS", "FIN-024": "FAIL", "FIN-026": "PASS"}


def source(kind, rows):
    output = io.StringIO(newline="")
    csv.writer(output).writerows([SCHEMAS[kind].split(), *rows])
    return parse_source(kind, output.getvalue().encode(), kind + ".csv")


def evaluate():
    started = perf_counter()
    subs = [dict(zip(FIELDS, values), line=index) for index, values in enumerate(SUBSCRIPTIONS, 2)]
    sources = {
        "subscriptions": {"name": "subs.csv", "sha256": "synthetic", "rows": subs},
        "customers": source("customers", [["A", "Acme"], ["B", "Delta"], ["C", "Delta"]]),
        "contracts": source("contracts", [["K", "A", "M2", "150", "USD", "monthly", "2026-10-01", ""]]),
        "invoices": source("invoices", [
            ["I", "A", "M2", "K", "160", "USD", "2026-10-01", "2026-10-30", "recurring"],
            ["I", "A", "M2", "K", "160", "USD", "2026-10-01", "2026-10-30", "recurring"],
        ]),
        "payments": source("payments", [["P1", "I", "60", "USD", "2026-10-02"],
                                         ["P2", "I", "40", "USD", "2026-10-03"]]),
        "credit_notes": source("credit_notes", [["CN", "I", "20", "USD", "2026-10-10"]]),
        "refunds": source("refunds", [["R", "P1", "5", "USD", "2026-10-11"]]),
        "bank_transactions": source("bank_transactions", [["B", "", "96", "USD", "2026-10-06"]]),
        "deposit_allocations": source("deposit_allocations", [["D1", "B", "P1", "60", "2", "USD", "2026-10-06"],
                                                             ["D2", "B", "P2", "40", "2", "USD", "2026-10-06"]]),
    }
    financial = verify(subs, "2026-10-31", Decimal("4700"))
    metrics = dict(financial, **revenue_intelligence(subs, "2026-10-01", "2026-10-31"))
    cross = reconcile(sources, "2026-10-01", "2026-11-01", "2026-10-31", "USD")
    tests = {row["code"]: row for row in financial["tests"] + cross["tests"]}
    predicted = {code for code in STATUSES if tests[code]["status"] == "FAIL"}
    expected = {code for code, status in STATUSES.items() if status == "FAIL"}
    tp, fp, fn = len(predicted & expected), len(predicted - expected), len(expected - predicted)
    refs = [(ref["source"], ref["line"], ref["record_id"]) for code in STATUSES
            for ref in tests[code].get("evidence_refs", ())]
    refs.extend(("subscriptions", line, None) for code in STATUSES for line in tests[code]["evidence"])
    valid = sum(any(row["line"] == line and (identifier is None or row["id"] == identifier)
                    for row in sources[kind]["rows"]) for kind, line, identifier in refs)
    result = dict(outcomes=len(STATUSES), exact_status=sum(tests[code]["status"] == expectation
                  for code, expectation in STATUSES.items()), precision=tp / (tp + fp), recall=tp / (tp + fn),
                  f1=2 * tp / (2 * tp + fp + fn), false_positive_rate=fp / (len(STATUSES) - len(expected)),
                  absolute_metric_errors={key: str(abs(Decimal(metrics[key]) - Decimal(value)))
                                          for key, value in EXPECTED.items()},
                  evidence_valid=valid, evidence_total=len(refs), duplicate_mix_withheld=cross["invoiced"] is None,
                  seconds=round(perf_counter() - started, 4),
                  mismatches={code: tests[code]["status"] for code, status in STATUSES.items()
                              if tests[code]["status"] != status})
    return result


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
