"""Read-only Stripe sandbox ingestion and explicit payout reconciliation."""

import csv
import io
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import build_opener, HTTPRedirectHandler, Request

from engine import FIELDS
from reconciliation import SCHEMAS

COLLECTIONS = ("customers", "subscriptions", "invoices", "charges", "refunds", "credit_notes",
               "balance_transactions", "payouts")
SUPPORTED_CURRENCIES = {"usd", "eur", "gbp", "inr", "cad", "aud"}


class Incomplete(ValueError):
    """A readable source did not provide sufficient, supported evidence."""


class StripeUnavailable(RuntimeError):
    """The source could not be read."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class StripeReader:
    def __init__(self, key, opener=None, pause=time.sleep):
        if not re.fullmatch(r"rk_test_[A-Za-z0-9_]+", key):
            raise ValueError("Stripe requires a restricted sandbox key (rk_test_).")
        self.key = key
        self.opener = opener or build_opener(NoRedirect)
        self.pause = pause

    def __call__(self, collection, params):
        if collection not in COLLECTIONS:
            raise ValueError("Unknown Stripe collection.")
        url = "https://api.stripe.com/v1/" + collection + "?" + urlencode(params)
        request = Request(url, method="GET", headers={
            "Authorization": "Bearer " + self.key, "Stripe-Version": "2024-06-20", "Accept": "application/json",
        })
        for attempt in range(4):
            delay = 2**attempt
            try:
                with self.opener.open(request, timeout=15) as response:
                    raw = response.read(8_000_001)
                    if len(raw) > 8_000_000:
                        raise Incomplete("Stripe response exceeded the limit.")
                    return json.loads(raw)
            except HTTPError as error:
                if error.code != 429 and not 500 <= error.code < 600:
                    raise StripeUnavailable(f"Stripe read returned HTTP {error.code}.") from None
                header = error.headers.get("Retry-After", "")
                if header.isdigit():
                    delay = min(30, max(delay, int(header)))
            except (URLError, TimeoutError):
                pass
            except (UnicodeError, ValueError) as error:
                raise Incomplete("Unreadable Stripe response.") from error
            if attempt < 3:
                self.pause(delay)
        raise StripeUnavailable("Stripe read exhausted its retry budget.")


def collect(fetch, collection, filters=None):
    params = {"limit": 100, **(filters or {})}
    seen = set()
    records = []
    for _ in range(1000):
        page = fetch(collection, params.copy())
        if not isinstance(page, dict) or not isinstance(page.get("data"), list) or type(page.get("has_more")) is not bool:
            raise Incomplete("Invalid Stripe page shape.")
        for record in page["data"]:
            if (not isinstance(record, dict) or not isinstance(record.get("id"), str) or not record["id"] or
                    record["id"] in seen or record.get("livemode", False) is not False):
                raise Incomplete("Duplicate, missing or live Stripe record.")
            seen.add(record["id"])
            records.append(record)
        if not page["has_more"]:
            return sorted(records, key=lambda row: row["id"])
        if not page["data"]:
            raise Incomplete("Stripe pagination did not advance.")
        params["starting_after"] = page["data"][-1]["id"]
    raise Incomplete("Stripe pagination exceeded the page limit.")


def as_date(value):
    if type(value) is not int or value < 0:
        raise Incomplete("Missing or invalid Stripe timestamp.")
    return datetime.fromtimestamp(value, timezone.utc).date().isoformat()


def currency(row):
    code = row["currency"]
    if code not in SUPPORTED_CURRENCIES:
        raise Incomplete("Unsupported Stripe currency.")
    return code.upper()


def amount(row, field):
    value = row[field]
    if type(value) is not int:
        raise Incomplete("Invalid Stripe minor-unit amount.")
    return f"{Decimal(value) / 100:.2f}"


def csv_text(fields, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(fields)
    writer.writerows(rows)
    return output.getvalue()


def snapshot_payload(workspace, fetch, previous_checkpoint, previous_balance, as_of, reported=None):
    cutoff = date.fromisoformat(as_of)
    period = cutoff.replace(day=1)
    end = (period.replace(day=28) + timedelta(days=4)).replace(day=1)
    until = int(datetime.combine(cutoff + timedelta(days=1), datetime.min.time(), timezone.utc).timestamp())
    scope = {"created[lt]": until}
    objects = {kind: collect(fetch, kind, dict(scope, **({"status": "all"} if kind == "subscriptions" else {})))
               for kind in COLLECTIONS if kind != "balance_transactions"}
    balances = collect(fetch, "balance_transactions", dict(scope, **(
        {"created[gte]": max(previous_checkpoint - 172800, 0)} if previous_checkpoint is not None else {}
    )))
    # Persist only reconciliation fields, excluding descriptions and payment metadata.
    balance_fields = ("id", "created", "currency", "amount", "fee", "net", "type")
    cache = {row["id"]: row for row in previous_balance}
    cache.update({row["id"]: {key: row[key] for key in balance_fields} for row in balances})
    subscriptions = []
    for sub in objects["subscriptions"]:
        if sub["status"] in {"incomplete", "incomplete_expired"}:
            continue
        if sub["status"] not in {"active", "canceled"} or sub.get("pause_collection") or sub.get("discount"):
            raise Incomplete("A subscription requires unsupported status, pause or discount handling.")
        item_list = sub["items"]
        if item_list["has_more"] or not item_list["data"]:
            raise Incomplete("Subscription item list is incomplete.")
        for item in item_list["data"]:
            price = item["price"]
            recurring = price["recurring"]
            units = item.get("quantity")
            if (not recurring or recurring.get("usage_type") != "licensed" or recurring["interval_count"] != 1 or
                    recurring["interval"] not in {"month", "year"} or price.get("billing_scheme") != "per_unit" or
                    type(units) is not int or units < 1 or type(price.get("unit_amount")) is not int):
                raise Incomplete("Subscription price is outside the fixed-rate monthly or annual scope.")
            stopped = sub.get("ended_at") if sub["status"] == "canceled" else None
            if sub["status"] == "canceled" and not stopped:
                raise Incomplete("Canceled subscription is missing its effective end.")
            subscriptions.append([item["id"], sub["customer"],
                                  amount({"price": units * price["unit_amount"]}, "price"), currency(price),
                                  "monthly" if recurring["interval"] == "month" else "annual",
                                  as_date(sub["start_date"]), as_date(stopped) if stopped else "", "recurring",
                                  "no" if stopped else "yes"])
    if not subscriptions:
        raise Incomplete("No supported subscriptions in the sandbox scope.")
    customers = [[row["id"], row.get("name") or row["id"]] for row in objects["customers"] if not row.get("deleted")]
    invoices = []
    for row in objects["invoices"]:
        if row["status"] in {"draft", "void"}:
            continue
        lines = row["lines"]
        if lines["has_more"] or not lines["data"]:
            raise Incomplete("Invoice lines require a complete source.")
        kinds = {"recurring" if line.get("type") == "subscription" else "one_time" for line in lines["data"]}
        if len(kinds) != 1 or row.get("paid_out_of_band") or row.get("starting_balance"):
            raise Incomplete("Mixed, balance-applied or off-platform invoice requires separate evidence.")
        issue = as_date(row["created"])
        invoices.append([row["id"], row["customer"], "", "", amount(row, "total"), currency(row), issue,
                         as_date(row["due_date"]) if row.get("due_date") else issue, kinds.pop()])
    included_invoices = {row[0] for row in invoices}
    if any(row["status"] == "succeeded" and row["captured"] and row.get("invoice") and
           row["invoice"] not in included_invoices for row in objects["charges"]):
        raise Incomplete("Captured payment references an invoice outside the supported evidence set.")
    payments = [[row["id"], row.get("invoice") or "", amount(row, "amount_captured"), currency(row), as_date(row["created"])]
                for row in objects["charges"] if row["status"] == "succeeded" and row["captured"]]
    receipts = {}
    for payment in payments:
        if payment[1]:
            receipts[payment[1]] = receipts.get(payment[1], Decimal(0)) + Decimal(payment[2])
    for row in objects["invoices"]:
        if (row["id"] in included_invoices and row.get("amount_paid", 0) > 0 and
                receipts.get(row["id"], Decimal(0)) != Decimal(amount(row, "amount_paid"))):
            raise Incomplete("Invoice payment linkage could not be independently established.")
    refunds = [[row["id"], row.get("charge") or "", amount(row, "amount"), currency(row), as_date(row["created"])]
               for row in objects["refunds"] if row["status"] == "succeeded"]
    credits = [[row["id"], row["invoice"], amount(row, "amount"), currency(row), as_date(row["created"])]
               for row in objects["credit_notes"] if row["status"] == "issued" and row["type"] == "pre_payment"]
    if any(row["status"] == "issued" and row["type"] != "pre_payment" for row in objects["credit_notes"]):
        raise Incomplete("Post-payment credit notes require separate refund and customer balance allocation.")
    payouts, memberships = [], []
    for payout in objects["payouts"]:
        if payout["status"] != "paid" or as_date(payout["created"]) < period.isoformat():
            continue
        payouts.append([payout["id"], amount(payout, "amount"), currency(payout), as_date(payout["created"]),
                        "yes" if payout["automatic"] else "no"])
        if payout["automatic"]:
            for row in collect(fetch, "balance_transactions", {"payout": payout["id"]}):
                if row["type"] != "payout":
                    memberships.append([payout["id"] + ":" + row["id"], payout["id"], row["id"]])
                    cache[row["id"]] = {key: row[key] for key in balance_fields}
    ledger = [[row["id"], amount(row, "amount"), amount(row, "fee"), amount(row, "net"), currency(row),
               as_date(row["created"])] for row in sorted(cache.values(), key=lambda item: item["id"])]
    sources = {kind: {"name": f"stripe-{kind}.csv", "csv": csv_text(SCHEMAS[kind].split(), rows)}
               for kind, rows in dict(customers=customers, invoices=invoices, payments=payments, refunds=refunds,
                                       credit_notes=credits, stripe_payouts=payouts, stripe_balance=ledger,
                                       stripe_payout_memberships=memberships).items()}
    if len({row[3] for row in subscriptions}) != 1:
        raise Incomplete("Subscriptions span multiple currencies.")
    payload = dict(workspace=workspace, name="stripe-subscriptions.csv", csv=csv_text(FIELDS, subscriptions),
                   as_of=as_of, period_start=period.isoformat(), period_end=end.isoformat(),
                   reported=reported, sources=sources)
    return payload, until, list(cache.values())
