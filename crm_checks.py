"""Cross-platform checks without using CRM opportunity values in financial metrics."""

from collections import defaultdict
from datetime import date
from decimal import Decimal


def run(rows, check, get, start, cutoff, tolerance):
    if "crm_records" not in rows:
        return
    records = rows["crm_records"]
    accounts = {(row["provider"], row["account_id"]): row for row in records if row["object_kind"] == "account"}
    groups = defaultdict(list)
    for account in accounts.values():
        if account["customer"]:
            groups[(account["provider"], account["customer"])].append(account)
    deals = [row for row in records if row["object_kind"] == "deal" and row["stage"] == "won"]
    deals_by_sub = defaultdict(list)
    for deal in deals:
        if deal["subscription_id"]:
            deals_by_sub[deal["subscription_id"]].append(deal)

    def status(code, reason, refs=(), exposure=None):
        return code, reason, list(refs), exposure

    def link(deal):
        account = accounts.get((deal["provider"], deal["account_id"]))
        if not account or not account["customer"]:
            return None, []
        refs = [("crm_records", account)]
        if len(groups[(deal["provider"], account["customer"])]) != 1:
            return None, refs
        return account["customer"], refs

    def compare(deal):
        customer, refs = link(deal)
        if not customer:
            return status("INSUFFICIENT_EVIDENCE", "No unique explicit billing customer link.", refs)
        if deal["agreement_status"] != "confirmed":
            return status("INSUFFICIENT_EVIDENCE", "A closed-won opportunity does not establish an approved agreement.", refs)
        if not deal["effective_date"]:
            return status("INSUFFICIENT_EVIDENCE", "Agreement effective date is missing.", refs)
        if deal["effective_date"] > cutoff:
            return status("NOT_APPLICABLE", "Commercial effective date is after the billing cutoff.", refs)
        if not deal["subscription_id"]:
            return status("INSUFFICIENT_EVIDENCE", "Agreement has no explicit subscription ID.", refs)
        competing = [item for item in deals_by_sub[deal["subscription_id"]] if item is not deal and
                     item["provider"] == deal["provider"] and item["agreement_status"] == "confirmed" and
                     item["effective_date"] and item["effective_date"] <= cutoff]
        if competing:
            return status("INSUFFICIENT_EVIDENCE", "Multiple effective agreements reference this subscription.", refs +
                          [("crm_records", item) for item in competing])
        sub = get("subscriptions", deal["subscription_id"])
        if not sub:
            candidates = [("subscriptions", row) for row in rows["subscriptions"] if row["id"] == deal["subscription_id"]]
            if candidates:
                return status("INSUFFICIENT_EVIDENCE", "Subscription identifier is ambiguous.", refs + candidates)
            return status("FAIL", "Confirmed effective agreement references a missing billing subscription.", refs)
        refs.append(("subscriptions", sub))
        if customer != sub["customer"]:
            return status("FAIL", "CRM account and subscription billing customer IDs disagree.", refs)
        if deal["amendment_status"] not in {"", "none"}:
            return status("INSUFFICIENT_EVIDENCE", "Amendment needs separately verified effective terms.", refs)
        if sub["end"] and sub["end"] <= cutoff:
            return status("INSUFFICIENT_EVIDENCE", "CRM agreement remains confirmed after billing ended; verify renewal or termination terms.", refs)
        if sub["start"] > cutoff:
            return status("NOT_APPLICABLE", "Subscription starts after the cutoff.", refs)
        if sub["kind"] != "recurring":
            return status("FAIL", "A confirmed recurring agreement points to a nonrecurring billing record.", refs)
        if deal["interval"] != sub["interval"] or deal["currency"].upper() != sub["currency"]:
            return status("INSUFFICIENT_EVIDENCE", "Contract currency or billing interval is not comparable.", refs)
        price = deal["discounted_price"] or deal["recurring_price"]
        if not price:
            return status("INSUFFICIENT_EVIDENCE", "Verified recurring terms are missing.", refs)
        if deal["discounted_price"] and (not deal["recurring_price"] or
                                         Decimal(deal["discounted_price"]) > Decimal(deal["recurring_price"])):
            return status("INSUFFICIENT_EVIDENCE", "Discounted terms require a comparable undiscounted price.", refs)
        difference = abs(Decimal(price) - Decimal(sub["amount"]))
        if difference > tolerance:
            return status("FAIL", "Agreed recurring price differs from billed subscription price.", refs, difference)
        return status("PASS", "Confirmed recurring terms agree with billing.", refs)

    def orphan(sub):
        if sub["kind"] != "recurring" or sub["start"] > cutoff or sub["end"] and sub["end"] <= cutoff:
            return status("NOT_APPLICABLE", "No active recurring subscription at cutoff.")
        matches = deals_by_sub[sub["id"]]
        if any(deal["agreement_status"] == "confirmed" and link(deal)[0] == sub["customer"] for deal in matches):
            return status("PASS", "Confirmed CRM agreement exists.")
        return status("INSUFFICIENT_EVIDENCE", "No linked confirmed customer agreement in the synchronized CRM scope.",
                      [("crm_records", row) for row in matches])

    def no_invoice(deal):
        result = compare(deal)
        if result[0] != "PASS":
            return status("INSUFFICIENT_EVIDENCE", "Comparable billing agreement not established.", result[2])
        if deal["interval"] != "monthly" or deal["effective_date"] > start or (date.fromisoformat(cutoff) - date.fromisoformat(start)).days < 21:
            return status("NOT_APPLICABLE", "No mature monthly billing window to assess.", result[2])
        if deal["subscription_id"] in invoiced_subscriptions:
            return status("PASS", "Linked invoice was found.", result[2])
        return status("INSUFFICIENT_EVIDENCE", "Potential unbilled service; no linked invoice in the period, verify billing scope.", result[2])

    def duplicate(account):
        group = groups[(account["provider"], account["customer"])]
        if not account["customer"]:
            return status("INSUFFICIENT_EVIDENCE", "Explicit billing customer link not recorded.")
        if len(group) > 1:
            return status("INSUFFICIENT_EVIDENCE", "Several CRM accounts share one billing ID; review identities.",
                          [("crm_records", item) for item in group if item is not account])
        return status("PASS", "CRM billing identifier is unique in this provider.")

    invoiced_subscriptions = {row["subscription_id"] for row in rows.get("invoices", [])
                              if start <= row["date"] <= cutoff and row["kind"] == "recurring"}
    check("CRM-001", "CRM agreement compared with billing", "Confirmed effective terms and exact provider links only.",
          ["crm_records", "subscriptions"], [("crm_records", item) for item in deals], compare)
    check("CRM-002", "Billing agreement coverage", "Search for a linked confirmed CRM agreement.",
          ["crm_records", "subscriptions"], [("subscriptions", item) for item in rows["subscriptions"]], orphan)
    check("CRM-003", "CRM customer identity conflicts", "Repeated explicit billing IDs are flagged for review.",
          ["crm_records"], [("crm_records", item) for item in accounts.values()], duplicate)
    check("CRM-004", "Potential unbilled CRM services", "Check mature monthly agreements against linked recurring invoices.",
          ["crm_records", "subscriptions", "invoices"], [("crm_records", item) for item in deals], no_invoice)
    customers = defaultdict(Decimal)
    matched_ids = set()
    for deal in deals:
        if deal["subscription_id"] in matched_ids:
            continue
        if compare(deal)[0] == "PASS":
            sub = get("subscriptions", deal["subscription_id"])
            matched_ids.add(sub["id"])
            customers[sub["customer"]] += Decimal(sub["amount"]) * (12 if sub["interval"] == "monthly" else 1)
    total = sum(customers.values(), Decimal(0))
    # Mixed currency snapshots are already rejected by the subscription engine.
    return {"linked_subscriptions": len(matched_ids), "linked_customers": len(customers),
            "linked_top_customer_share": str((max(customers.values()) * 100 / total).quantize(Decimal("0.01"))) if total else None}
