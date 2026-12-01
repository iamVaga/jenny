"""Deterministic, snapshot-based SaaS verification."""

import csv
import io
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN

CENT = Decimal("0.01")
FIELDS = ("id", "customer", "amount", "currency", "interval", "start", "end", "kind", "reported_active")


def money(value):
    return str(value.quantize(CENT, rounding=ROUND_HALF_EVEN))


def parse(raw, mapping=None):
    mapping = mapping or {}
    headers = {field: mapping.get(field, field) for field in FIELDS}
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("Expected distinct CSV headers.")
    if len(set(headers.values())) != len(FIELDS) or not set(headers.values()) <= set(reader.fieldnames):
        raise ValueError("Map each required field to a distinct CSV column.")
    rows = []
    for source in reader:
        try:
            if None in source or any(value is None for value in source.values()):
                raise ValueError("Wrong column count.")
            row = {field: source[column].strip() for field, column in headers.items()}
            amount = Decimal(row["amount"])
            if not amount.is_finite() or not 0 <= amount <= 10**14 or amount.as_tuple().exponent < -2:
                raise ValueError("Amount must be nonnegative with at most two decimal places.")
            start = date.fromisoformat(row["start"])
            end = date.fromisoformat(row["end"]) if row["end"] else None
            if end and end <= start:
                raise ValueError("End must follow start.")
            if row["interval"] not in {"monthly", "annual"} or row["kind"] not in {"recurring", "one_time"}:
                raise ValueError("Check interval and kind.")
            if row["reported_active"] not in {"yes", "no"} or not row["id"] or not row["customer"]:
                raise ValueError("Check identifiers and reported_active.")
            if len(row["currency"]) != 3 or not row["currency"].isascii() or not row["currency"].isalpha():
                raise ValueError("Expected a three-letter currency code.")
            row.update(amount=str(amount), start=start.isoformat(), end=end.isoformat() if end else "",
                       currency=row["currency"].upper(), line=reader.line_num)
            rows.append(row)
        except (ArithmeticError, AttributeError, ValueError) as exc:
            raise ValueError(f"CSV line {reader.line_num}: {exc}") from exc
    if not rows or len({row["currency"] for row in rows}) != 1:
        raise ValueError("Provide records in one currency per snapshot.")
    return rows


def verify(rows, as_of, reported=None, concentration=Decimal("25")):
    counts = Counter(row["id"] for row in rows)
    customers = defaultdict(Decimal)
    results = []

    def result(code, title, status, evidence, expected=None, observed=None, difference=None):
        methodologies = {
            "FIN-001": "Compare claimed ARR with annualized active recurring subscription prices.",
            "FIN-003": "Count one-time items flagged by the seller as active recurring.",
            "FIN-004": "Count seller-active records ending on or before cutoff.",
            "FIN-005": "Count rows whose source subscription ID occurs more than once.",
            "FIN-013": "Compare largest customer ARR share with the configured percentage limit.",
        }
        results.append(dict(code=code, title=title, status=status, evidence=evidence,
                            expected=expected, observed=observed, difference=difference, version=1,
                            exposure=money(abs(Decimal(difference))) if difference and status == "FAIL" else None,
                            materiality=str(concentration) if code == "FIN-013" else "0.01" if code == "FIN-001" else "0",
                            methodology=methodologies[code]))

    active, duplicate, nonrecurring, cancelled = [], [], [], []
    for row in rows:
        line = row["line"]
        if counts[row["id"]] > 1:
            duplicate.append(line)
        if row["reported_active"] == "yes":
            if row["kind"] == "one_time":
                nonrecurring.append(line)
            if row["end"] and row["end"] <= as_of:
                cancelled.append(line)
        if counts[row["id"]] == 1 and row["kind"] == "recurring" and row["start"] <= as_of and (
            not row["end"] or as_of < row["end"]
        ):
            active.append(line)
            annual = Decimal(row["amount"]) * (12 if row["interval"] == "monthly" else 1)
            customers[row["customer"]] += annual

    arr = sum(customers.values(), Decimal(0))
    share = max(customers.values(), default=Decimal(0)) * 100 / arr if arr else None
    if reported is None or duplicate:
        result("FIN-001", "Reported vs reconstructed ARR", "INSUFFICIENT_EVIDENCE", active + duplicate)
    else:
        delta = arr - reported
        result("FIN-001", "Reported vs reconstructed ARR", "FAIL" if abs(delta) >= CENT else "PASS",
               active, money(reported), money(arr), money(delta))
    for code, title, lines in (
        ("FIN-003", "One-time charges marked active recurring", nonrecurring),
        ("FIN-004", "Ended subscriptions marked active", cancelled),
        ("FIN-005", "Duplicate subscription IDs", duplicate),
    ):
        result(code, title, "FAIL" if lines else "PASS", lines, 0, len(lines))
    result("FIN-013", "Largest customer concentration", "INSUFFICIENT_EVIDENCE" if duplicate else
           "NOT_APPLICABLE" if share is None else "FAIL" if share > concentration else "PASS",
           active, str(concentration), money(share) if share is not None and not duplicate else None)
    return dict(arr=None if duplicate else money(arr), mrr=None if duplicate else money(arr / 12),
                currency=rows[0]["currency"], concentration=None if duplicate or share is None else money(share),
                tests=results)


def compare(previous, current):
    def records(rows):
        grouped = defaultdict(list)
        for row in rows:
            grouped[row["id"]].append(tuple(row[field] for field in FIELDS))
        return {key: sorted(values) for key, values in grouped.items()}

    old, new = records(previous), records(current)
    return dict(added=sorted(new.keys() - old.keys()), removed=sorted(old.keys() - new.keys()),
                changed=sorted(key for key in old.keys() & new.keys() if old[key] != new[key]))
