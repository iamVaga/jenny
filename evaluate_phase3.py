"""Run the independent reconciliation case catalog and verify source references."""

import json
from time import perf_counter

from evaluation_cases import BANK_CASES, INVOICE_CASES
from reconciliation import parse_source, reconcile


def run():
    started = perf_counter()
    outcomes = []
    valid = references = 0

    def check(name, expected, code, ledgers, cutoff, days=3):
        nonlocal valid, references
        sources = {kind: parse_source(kind, csv.encode(), kind + ".csv") for kind, csv in ledgers.items()}
        report = reconcile(sources, "2026-10-01", "2026-11-01", cutoff, "USD", settlement_days=days)
        result = next(test for test in report["tests"] if test["code"] == code)
        observed = result["exceptions"][0]["status"] if result["exceptions"] else result["status"]
        for ref in result["evidence_refs"]:
            references += 1
            source = sources[ref["source"]]
            if source["sha256"] == ref["sha256"] and any(row["line"] == ref["line"] and
                                                       row["id"] == ref["record_id"] for row in source["rows"]):
                valid += 1
        outcomes.append(dict(name=name, expected=expected, observed=observed))

    for name, cutoff, value, currency, deposited, days, expected in BANK_CASES:
        bank = "id,payment_id,amount,currency,date\n"
        if value == "duplicate":
            bank += f"B1,P,100,USD,{deposited}\nB2,P,100,USD,{deposited}\n"
        elif value is not None:
            bank += f"B1,P,{value},{currency},{deposited}\n"
        check(name, expected, "FIN-022", {"payments": "id,invoice_id,amount,currency,date\nP,,100,USD,2026-10-10\n",
                                          "bank_transactions": bank}, cutoff, days)
    for name, paid, credit, due, cutoff, expected in INVOICE_CASES:
        ledgers = {"invoices": "id,customer,subscription_id,contract_id,amount,currency,date,due_date,kind\n"
                               f"I,C,S,K,100,USD,2026-10-01,{due},recurring\n",
                   "payments": f"id,invoice_id,amount,currency,date\nP,I,{paid},USD,2026-10-02\n"}
        if credit is not None:
            ledgers["credit_notes"] = f"id,invoice_id,amount,currency,date\nC,I,{credit},USD,2026-10-02\n"
        check(name, expected, "FIN-018", ledgers, cutoff)

    tp = sum(item["expected"] == item["observed"] == "FAIL" for item in outcomes)
    fp = sum(item["expected"] != "FAIL" and item["observed"] == "FAIL" for item in outcomes)
    fn = sum(item["expected"] == "FAIL" and item["observed"] != "FAIL" for item in outcomes)
    return dict(cases=len(outcomes), discrepancy_cases=tp + fn, exact_status=sum(
        item["expected"] == item["observed"] for item in outcomes), precision=tp / (tp + fp),
        recall=tp / (tp + fn), f1=2 * tp / (2 * tp + fp + fn), false_positives=fp,
        false_positive_rate=fp / (len(outcomes) - tp - fn), valid_evidence=valid, evidence_references=references,
        seconds=round(perf_counter() - started, 4),
        mismatches=[item for item in outcomes if item["expected"] != item["observed"]])


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
