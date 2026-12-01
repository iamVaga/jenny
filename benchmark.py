"""Reproducible 24-month synthetic ledger and holdout anomaly evaluation."""

import argparse
import csv
import io
import json
import tempfile
from pathlib import Path
from time import perf_counter

from engine import FIELDS
from reconciliation import SCHEMAS

EXPECTED = {"FIN-016": "I-23-0", "FIN-017": "P-23-1", "FIN-024": "I-23-2",
            "FIN-022": "P-23-3", "FIN-021": "R-23-4"}


def csv_text(fields, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(fields)
    writer.writerows(rows)
    return output.getvalue()


def month(index):
    return f"{2024 + index // 12}-{index % 12 + 1:02d}-01"


def fixture(inject=False):
    data = {kind: [] for kind in ("customers", "contracts", "invoices", "payments", "refunds",
                                  "credit_notes", "bank_transactions")}
    subscriptions = []
    for index in range(500):
        customer = f"C-{index}"
        data["customers"].append([customer, f"Synthetic customer {index}"])
        price = 100 + index % 11
        terms = [(0, 12, price), (12, 24, price + 20)] if index < 25 else (
            [(0, 12, price), (12, 24, price - 10)] if index < 50 else
            [(0, 18, price)] if index < 75 else [(0, 24, price)])
        for first, last, value in terms:
            sub = f"S-{index}-{first}"
            contract = f"K-{index}-{first}"
            stop = month(last) if last < 24 else ""
            subscriptions.append([sub, customer, value, "USD", "monthly", month(first), stop, "recurring",
                                  "no" if stop else "yes"])
            data["contracts"].append([contract, customer, sub, value, "USD", "monthly", month(first), stop])
            for period in range(first, last):
                day = month(period)[:8]
                invoice, payment = f"I-{period}-{index}", f"P-{period}-{index}"
                billed = value + 7 if inject and invoice == EXPECTED["FIN-024"] else value
                invoice_row = [invoice, customer, sub, contract, billed, "USD", day + "02", day + "15", "recurring"]
                payment_row = [payment, invoice, billed, "USD", day + "05"]
                data["invoices"].append(invoice_row)
                data["payments"].append(payment_row)
                if inject and invoice == EXPECTED["FIN-016"]:
                    data["invoices"].append(invoice_row)
                if inject and payment == EXPECTED["FIN-017"]:
                    data["payments"].append(payment_row)
                bank_value = billed - 9 if inject and payment == EXPECTED["FIN-022"] else billed
                data["bank_transactions"].append([f"B-{period}-{index}", payment, bank_value, "USD", day + "06"])
                if index == 4:
                    refund = f"R-{period}-{index}"
                    data["refunds"].append([refund, payment, billed + 3 if inject and refund ==
                                            EXPECTED["FIN-021"] else 5, "USD", day + "10"])
    sources = {kind: dict(name=f"{kind}.csv", csv=csv_text(SCHEMAS[kind].split(), records))
               for kind, records in data.items()}
    return dict(workspace="Synthetic benchmark", name="subscriptions.csv", csv=csv_text(FIELDS, subscriptions),
                period_start="2025-12-01", period_end="2026-01-01", as_of="2025-12-31",
                concentration="60", sources=sources), len(subscriptions) + sum(map(len, data.values()))


def errors(snapshot):
    return {(test["code"], item["evidence"][0]["record_id"])
            for test in snapshot["report"]["tests"] for item in test.get("exceptions", ())
            if item["status"] == "FAIL"}


def run(output=None):
    from app import Store

    expected = set(EXPECTED.items())
    clean, size = fixture()
    anomalous, anomaly_size = fixture(True)
    if output:
        for name, payload in (("clean", clean), ("anomalous", anomalous)):
            folder = output / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / payload["name"]).write_text(payload["csv"], encoding="utf-8")
            for source in payload["sources"].values():
                (folder / source["name"]).write_text(source["csv"], encoding="utf-8")
        (output / "ground-truth.json").write_text(json.dumps(EXPECTED, indent=2), encoding="utf-8")
    with tempfile.TemporaryDirectory() as directory:
        store = Store(Path(directory) / "benchmark.sqlite3")
        timings = {}
        for name, payload in (("clean", clean), ("anomalous", anomalous)):
            payload["workspace"] += f" {name}"
            started = perf_counter()
            snapshot_id = store.add(payload)
            timings[name] = round(perf_counter() - started, 3)
            if name == "clean":
                baseline = store.get(snapshot_id)
            else:
                revised = store.get(snapshot_id)
    observed = errors(revised)
    tp = len(observed & expected)
    fp = len(observed - expected)
    decisions = sum(test.get("checked", 0) for test in baseline["report"]["tests"])
    independently_summed_mrr = sum(100 + index % 11 for index in range(500) if not 50 <= index < 75) + 250
    return dict(clean_rows=size, anomalous_rows=anomaly_size, targets=len(expected), detected=tp,
                unexpected_anomalous_failures=sorted(observed - expected),
                missed=sorted(expected - observed), precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / len(expected), clean_decisions=decisions, clean_false_positives=len(errors(baseline)),
                clean_false_positive_rate=len(errors(baseline)) / decisions if decisions else None,
                mrr=baseline["report"]["mrr"], expected_mrr=f"{independently_summed_mrr}.00",
                arr=baseline["report"]["arr"], expected_arr=f"{independently_summed_mrr * 12}.00",
                import_seconds=timings)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.output), indent=2))
