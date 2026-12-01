"""Customer-level SaaS calculations using unrounded annualized amounts."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from engine import money

ZERO = Decimal(0)


def active_arr(rows, cutoff):
    totals = defaultdict(Decimal)
    for row in rows:
        if row["kind"] == "recurring" and row["start"] <= cutoff and (not row["end"] or cutoff < row["end"]):
            totals[row["customer"]] += Decimal(row["amount"]) * (12 if row["interval"] == "monthly" else 1)
    return {customer: total for customer, total in totals.items() if total > ZERO}


def earlier_customers(rows, cutoff):
    return {row["customer"] for row in rows if row["kind"] == "recurring" and
            Decimal(row["amount"]) > ZERO and row["start"] <= cutoff}


def revenue_intelligence(rows, start, cutoff, opening_rows=None):
    opening_date = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
    if any(len({row["id"] for row in dataset}) != len(dataset)
           for dataset in (rows, opening_rows if opening_rows is not None else rows)):
        return None
    opening = active_arr(rows if opening_rows is None else opening_rows, opening_date)
    closing = active_arr(rows, cutoff)
    historically_active = earlier_customers(rows, opening_date)
    if opening_rows is not None:
        historically_active.update(earlier_customers(opening_rows, opening_date))
    movement = dict.fromkeys(("new", "expansion", "contraction", "churned", "reactivation"), ZERO)
    retained = opening.keys() & closing.keys()
    for customer in retained:
        change = closing[customer] - opening[customer]
        movement["expansion"] += max(ZERO, change)
        movement["contraction"] += max(ZERO, -change)
    for customer in closing.keys() - opening.keys():
        movement["reactivation" if customer in historically_active else "new"] += closing[customer]
    movement["churned"] = sum((opening[customer] for customer in opening.keys() - closing.keys()), ZERO)
    opening_total, closing_total = sum(opening.values(), ZERO), sum(closing.values(), ZERO)

    def percent(numerator, denominator):
        return money(Decimal(numerator) * 100 / denominator) if denominator else None

    original = {}
    for dataset in (opening_rows or [], rows):
        for row in dataset:
            if row["kind"] == "recurring" and Decimal(row["amount"]) > ZERO and row["start"] <= cutoff:
                customer = row["customer"]
                original[customer] = min(original.get(customer, row["start"]), row["start"])
    cohorts = defaultdict(set)
    for customer, first in original.items():
        cohorts[first[:7]].add(customer)
    loss = movement["contraction"] + movement["churned"]
    return dict(opening_date=opening_date, closing_date=cutoff,
                opening_mrr=money(opening_total / 12), closing_mrr=money(closing_total / 12),
                movement={kind: money(value / 12) for kind, value in movement.items()},
                customer_churn=percent(len(opening.keys() - closing.keys()), len(opening)),
                revenue_churn=percent(loss, opening_total),
                nrr=percent(sum((closing[customer] for customer in retained), ZERO), opening_total),
                grr=percent(opening_total - loss, opening_total),
                cohorts=[dict(month=month, customers=len(customers), active=len(customers & closing.keys()),
                              retention=percent(len(customers & closing.keys()), len(customers)))
                         for month, customers in sorted(cohorts.items())])
