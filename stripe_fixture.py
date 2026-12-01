"""Deterministic multi-page Stripe sandbox transport for the demo."""

from datetime import datetime


def stamp(day):
    return int(datetime.fromisoformat(day + "T12:00:00+00:00").timestamp())


def fixture_transport(new_event=False):
    created = stamp("2026-11-01")
    banked = stamp("2026-11-15")
    rows = {kind: [] for kind in ("customers", "subscriptions", "invoices", "charges", "refunds",
                                "credit_notes", "balance_transactions", "payouts")}
    for key, cents in (("alpha", 20000), ("beta", 30000)):
        customer = "cus_" + key
        rows["customers"].append(dict(id=customer, name=key.title(), created=created))
        rows["subscriptions"].append(dict(id="sub_" + key, customer=customer, created=created,
            status="active", start_date=created, items={"has_more": False, "data": [
                {"id": "si_" + key, "quantity": 1, "price": {
                    "currency": "usd", "billing_scheme": "per_unit", "unit_amount": cents,
                    "recurring": {"interval": "month", "interval_count": 1, "usage_type": "licensed"},
                }},
            ]}))
    rows["invoices"].append(dict(id="in_alpha", customer="cus_alpha", created=created,
        status="paid", amount_paid=19000, total=20000, currency="usd",
        lines={"has_more": False, "data": [{"type": "subscription"}]}))
    rows["charges"].append(dict(id="ch_alpha", created=created, status="succeeded", captured=True,
        amount_captured=19000, invoice="in_alpha", currency="usd"))
    rows["credit_notes"].append(dict(id="cn_alpha", created=created, invoice="in_alpha", status="issued",
        type="pre_payment", amount=1000, currency="usd"))
    rows["refunds"].append(dict(id="re_alpha", created=banked, status="succeeded", charge="ch_alpha",
        amount=500, currency="usd"))
    rows["balance_transactions"] += [
        dict(id="txn_alpha", created=created, currency="usd", amount=19000, fee=500, net=18500,
             type="charge", payout_id="po_alpha"),
        dict(id="txn_refund", created=banked, currency="usd", amount=-500, fee=0, net=-500,
             type="refund", payout_id="po_alpha"),
    ]
    rows["payouts"].append(dict(id="po_alpha", created=banked, status="paid", automatic=True,
                                currency="usd", amount=18000))
    if new_event:
        created = stamp("2026-11-30")
        rows["payouts"].append(dict(id="po_beta", created=created, status="paid", automatic=True,
                                    currency="usd", amount=13800))
        rows["balance_transactions"].append(dict(id="txn_beta", created=created, currency="usd",
            amount=14500, fee=500, net=14000, type="charge", payout_id="po_beta"))

    def fetch(kind, params):
        candidates = [row for row in rows[kind] if params.get("created[gte]", 0) <= row["created"] <
                      params.get("created[lt]", 10**12) and
                      (not params.get("payout") or row.get("payout_id") == params["payout"])]
        position = 0
        if params.get("starting_after"):
            position = 1 + next(index for index, row in enumerate(candidates)
                                if row["id"] == params["starting_after"])
        return dict(data=candidates[position:position + 1], has_more=position + 1 < len(candidates))

    return fetch
