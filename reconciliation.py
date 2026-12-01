"""Canonical CSV sources and deterministic reconciliation."""

import csv
import hashlib
import io
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal

from engine import money
from crm_checks import run as crm_verification

SCHEMAS = {
    "customers": "id name",
    "contracts": "id customer subscription_id amount currency interval start end",
    "invoices": "id customer subscription_id contract_id amount currency date due_date kind",
    "payments": "id invoice_id amount currency date",
    "refunds": "id payment_id amount currency date",
    "credit_notes": "id invoice_id amount currency date",
    "bank_transactions": "id payment_id amount currency date",
    "payment_allocations": "id payment_id invoice_id amount currency date",
    "deposit_allocations": "id deposit_id payment_id amount fee currency date",
    "financial_claims": "id metric subject value",
    "adjustments": "id invoice_id kind amount currency date",
    "adjustment_approvals": "id adjustment_id amount currency date",
    "stripe_payouts": "id amount currency date automatic",
    "stripe_balance": "id gross fee_value net currency date",
    "stripe_payout_memberships": "id payout_id balance_id",
    "crm_records": "id provider object_kind provider_id account_id customer modified version stage currency subscription_id contract_id agreement_status recurring_price discounted_price interval effective_date amendment_status",
}
OPTIONAL = {"end", "subscription_id", "contract_id", "invoice_id", "payment_id"}
EXTRA_FIELDS = {"invoices": ("service_start", "service_end"), "customers": ("email",)}
ZERO = Decimal(0)


def parse_source(kind, raw, name):
    fields = SCHEMAS[kind].split()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    headers = reader.fieldnames or []
    if len(set(headers)) != len(headers) or not set(fields) <= set(headers):
        raise ValueError(f"{kind} requires distinct columns: {', '.join(fields)}")
    extras = [field for field in EXTRA_FIELDS.get(kind, ()) if field in headers]
    rows = []
    for record in reader:
        try:
            if None in record or any(record[column] is None for column in headers):
                raise ValueError("Wrong column count")
            row = {key: record[key].strip() for key in fields}
            required = {"id", "provider", "object_kind", "provider_id", "modified", "version"} if kind == "crm_records" else set(fields) - OPTIONAL
            if any(not row[key] for key in required):
                raise ValueError("Required field is empty")
            if kind == "crm_records":
                if row["provider"] not in {"hubspot", "salesforce"} or row["object_kind"] not in {"account", "deal"}:
                    raise ValueError("Invalid CRM provider or object type")
                if row["effective_date"]:
                    row["effective_date"] = date.fromisoformat(row["effective_date"]).isoformat()
                for field in ("recurring_price", "discounted_price"):
                    if row[field]:
                        value = Decimal(row[field])
                        if not value.is_finite() or not ZERO <= value <= 10**14 or value.as_tuple().exponent < -2:
                            raise ValueError("Invalid agreement price")
            row.update({key: record[key].strip() for key in extras})
            if "amount" in row:
                amount = Decimal(row["amount"])
                if not amount.is_finite() or not ZERO <= amount <= 10**14 or amount.as_tuple().exponent < -2:
                    raise ValueError("Amount must be nonnegative with at most two decimals")
                currency = row["currency"]
                if len(currency) != 3 or not currency.isascii() or not currency.isalpha():
                    raise ValueError("Invalid currency")
                row.update(amount=money(amount), currency=currency.upper())
                if "fee" in row:
                    fee = Decimal(row["fee"])
                    if not fee.is_finite() or not ZERO <= fee <= amount or fee.as_tuple().exponent < -2:
                        raise ValueError("Invalid settlement fee")
                    row["fee"] = money(fee)
            if kind.endswith("_allocations") and (not row["payment_id"] or
                    not row.get("invoice_id", row.get("deposit_id"))):
                raise ValueError("Allocation is missing a counterpart identifier")
            for key in {"start", "end", "date", "due_date", "service_start", "service_end"} & row.keys():
                if row[key]:
                    row[key] = date.fromisoformat(row[key]).isoformat()
            if kind == "contracts" and (row["interval"] not in {"annual", "monthly"} or
                                        row["end"] and row["end"] <= row["start"]):
                raise ValueError("Invalid contract term")
            if kind == "invoices" and (row["kind"] not in {"recurring", "one_time"} or
                                       row["due_date"] < row["date"]):
                raise ValueError("Invalid invoice kind or due date")
            if row.get("service_start") or row.get("service_end"):
                if not row.get("service_start") or not row.get("service_end") or row["service_end"] <= row["service_start"]:
                    raise ValueError("Service cycle requires increasing start and end dates")
            rows.append(dict(row, line=reader.line_num))
        except (ValueError, ArithmeticError) as exc:
            raise ValueError(f"{kind}, line {reader.line_num}: {exc}") from exc
    return {"name": name, "sha256": hashlib.sha256(raw).hexdigest(), "rows": rows}


def reconcile(sources, start, end, cutoff, currency, tolerance=Decimal("0.01"), settlement_days=3):
    rows = {kind: [row for row in source["rows"] if row.get("date", "") <= cutoff]
            for kind, source in sources.items()}
    indices = {}
    for kind, records in rows.items():
        index = defaultdict(list)
        for row in records:
            index[row["id"]].append(row)
        indices[kind] = index

    def get(kind, key):
        candidates = indices.get(kind, {}).get(key, [])
        return candidates[0] if len(candidates) == 1 else None

    def ref(kind, row):
        return dict(source=kind, file=sources[kind]["name"], sha256=sources[kind]["sha256"],
                    line=row["line"], record_id=row["id"])

    def amount(row):
        return Decimal(row["amount"])

    def in_period(kind):
        return [row for row in rows.get(kind, []) if start <= row["date"] < end]

    tests = []

    def check(code, title, methodology, required, subjects, evaluate):
        exceptions = []
        checked = 0
        passed = []
        missing = any(kind not in sources for kind in required)
        if not missing:
            seen = set()
            for kind, row in subjects:
                if (kind, row["id"]) in seen:
                    continue
                seen.add((kind, row["id"]))
                checked += 1
                identity = finding_id(code, kind, row["id"])
                try:
                    status, reason, matches, exposure = evaluate(row)
                except ArithmeticError:
                    status, reason, matches, exposure = "ERROR", "Arithmetic error", [], None
                if status == "PASS":
                    passed.append(identity)
                if status != "PASS":
                    evidence = [ref(kind, row)] + [ref(other, match) for other, match in matches]
                    exceptions.append(dict(id=identity, status=status, reason=reason, evidence=evidence,
                                           exposure=money(exposure) if exposure is not None else None))
        statuses = {item["status"] for item in exceptions}
        status = next((item for item in ("ERROR", "FAIL", "INSUFFICIENT_EVIDENCE") if item in statuses),
                      "INSUFFICIENT_EVIDENCE" if missing else "PASS" if checked else "NOT_APPLICABLE")
        if status == "PASS" and "AMBIGUOUS_MATCH" in statuses:
            status = "INSUFFICIENT_EVIDENCE"
        if code.startswith("CRM-") and status == "PASS" and not passed:
            status = "NOT_APPLICABLE"
        version = 2 if code in {"FIN-018", "FIN-019", "FIN-020", "FIN-022", "FIN-024"} else 1
        tests.append(dict(code=code, title=title, status=status, methodology=methodology, version=version,
                          expected=0, observed=len(exceptions) if not missing else None, evidence=[],
                          evidence_refs=[e for item in exceptions for e in item["evidence"]],
                          exposure=None, materiality=str(tolerance), checked=checked, exceptions=exceptions,
                          passed=passed))

    def subjects(kind, records):
        return [(kind, row) for row in records]

    def source_missing(reason):
        return "INSUFFICIENT_EVIDENCE", reason, [], None

    def outcome(fail, reason, matches=(), exposure=None):
        return ("FAIL" if fail else "PASS"), reason, matches, exposure

    for kind, code in (("invoices", "FIN-016"), ("payments", "FIN-017")):
        groups = indices.get(kind, {})
        check(code, f"Duplicate {kind}", "Count exact repeated source IDs with a record in the reporting period.",
              [kind], subjects(kind, [group[0] for group in groups.values()
                                      if any(start <= row["date"] < end for row in group)]),
              lambda row: outcome(len(groups[row["id"]]) > 1, "Repeated source ID",
                                  [(kind, match) for match in groups[row["id"]][1:]]))

    def linked(row, kind, field, verify):
        match = get(kind, row[field])
        if match is None:
            return source_missing(f"Missing or ambiguous {kind} reference")
        if row["currency"] != match["currency"]:
            return "FAIL", "Linked records use different currencies", [(kind, match)], None
        return verify(match, [(kind, match)])

    active = [row for row in rows.get("subscriptions", []) if row["kind"] == "recurring"
              and row["start"] <= cutoff and (not row["end"] or cutoff < row["end"])]
    contracts = defaultdict(list)
    for contract in rows.get("contracts", []):
        if contract["start"] <= cutoff and (not contract["end"] or cutoff < contract["end"]):
            contracts[contract["subscription_id"]].append(contract)

    def contract_terms(row):
        matches = contracts[row["id"]]
        if (len(matches) != 1 or get("subscriptions", row["id"]) is None or
                get("contracts", matches[0]["id"]) is None):
            return source_missing("No unique active contract and subscription pair")
        contract = matches[0]
        same_terms = all(row[field] == contract[field] for field in ("customer", "currency", "interval"))
        delta = abs(amount(contract) - amount(row))
        return outcome(not same_terms or delta > tolerance, "Contract and subscription terms differ",
                       [("contracts", contract)], delta if same_terms else None)

    check("FIN-031", "Contract-to-subscription terms", "Compare active terms by explicit subscription ID at cutoff.",
          ["subscriptions", "contracts"], subjects("subscriptions", active), contract_terms)
    invoices = in_period("invoices")
    recurring = [row for row in invoices if row["kind"] == "recurring"]
    terms = defaultdict(list)
    for contract in rows.get("contracts", []):
        terms[contract["subscription_id"]].append(contract)

    def invoice_price(row, contract, refs):
        if contract["customer"] != row["customer"] or contract["subscription_id"] != row["subscription_id"]:
            return outcome(True, "Invoice and contract parties differ", refs)
        expected = amount(contract)
        if row.get("service_start"):
            first, last = row["service_start"], row["service_end"]
            cycle_days = (date.fromisoformat(last) - date.fromisoformat(first)).days
            interval_bounds = (28, 31) if contract["interval"] == "monthly" else (365, 366)
            if not interval_bounds[0] <= cycle_days <= interval_bounds[1]:
                return "INSUFFICIENT_EVIDENCE", "Service cycle does not fit the contract interval", refs, None
            segments = []
            for term in terms[contract["subscription_id"]]:
                left, right = max(first, term["start"]), min(last, term["end"] or last)
                if left < right:
                    segments.append((left, right, term))
            segments.sort(key=lambda segment: (segment[0], segment[1], segment[2]["id"]))
            if not any(term is contract for _, _, term in segments):
                return "FAIL", "Invoice contract does not cover any service days", refs, None
            expected = ZERO
            previous_end = first
            for left, right, term in segments:
                term_refs = refs + [("contracts", term)]
                if (left < previous_end or get("contracts", term["id"]) is None or
                        any(term[field] != contract[field] for field in ("customer", "currency", "interval"))):
                    return "AMBIGUOUS_MATCH", "Overlapping or conflicting contract terms", term_refs, None
                if left > previous_end and previous_end != first:
                    return "INSUFFICIENT_EVIDENCE", "Gap between contract terms", term_refs, None
                expected += amount(term) * (date.fromisoformat(right) - date.fromisoformat(left)).days / cycle_days
                previous_end = right
                if term is not contract:
                    refs.append(("contracts", term))
            expected = Decimal(money(expected))
        delta = abs(expected - amount(row))
        return outcome(delta > tolerance, f"Invoice differs from expected contract amount {money(expected)}", refs, delta)

    check("FIN-024", "Invoice price versus contract", "Compare a full term or prorate effective terms over an explicit service cycle.",
          ["invoices", "contracts"], subjects("invoices", recurring),
          lambda row: linked(row, "contracts", "contract_id", lambda contract, refs: invoice_price(row, contract, refs)))
    check("FIN-025", "Billing after contract termination", "Compare invoice date to exclusive contract end.",
          ["invoices", "contracts"], subjects("invoices", invoices),
          lambda row: linked(row, "contracts", "contract_id", lambda contract, refs: outcome(
              bool(contract["end"] and row["date"] >= contract["end"]), "Billed after contract end", refs, amount(row))))

    by_invoice = defaultdict(list)
    allocations = defaultdict(list)
    for item in rows.get("payment_allocations", []):
        allocations[item["payment_id"]].append(item)
        by_invoice[item["invoice_id"]].append(("payment_allocations", item))

    def allocated_payment(payment):
        items = allocations[payment["id"]]
        refs = [("payment_allocations", item) for item in items]
        if get("payments", payment["id"]) is None:
            return "AMBIGUOUS_MATCH", "Duplicate payment reference", refs, None
        for item in items:
            invoice = get("invoices", item["invoice_id"])
            if invoice is None or get("payment_allocations", item["id"]) is None:
                return "INSUFFICIENT_EVIDENCE", "Missing or nonunique allocation counterpart", refs, None
            refs.append(("invoices", invoice))
            if (item["currency"] != payment["currency"] or item["currency"] != invoice["currency"] or
                    item["date"] < max(payment["date"], invoice["date"]) or
                    payment["invoice_id"] and payment["invoice_id"] != invoice["id"]):
                return "FAIL", "Allocation conflicts with invoice, currency or date", refs, None
        residual = amount(payment) - sum((amount(item) for item in items), ZERO)
        if residual > tolerance:
            return "PARTIAL_MATCH", "Payment has an unapplied remainder", refs, residual
        return outcome(residual < -tolerance, "Allocations exceed payment", refs, abs(residual))

    allocation_results = {key: allocated_payment(payment) for key in allocations
                          if (payment := get("payments", key)) is not None}
    for kind in ("payments", "credit_notes"):
        for row in rows.get(kind, []):
            if kind == "payments" and row["id"] in allocations:
                if row["invoice_id"] and all(item["invoice_id"] != row["invoice_id"]
                                             for item in allocations[row["id"]]):
                    by_invoice[row["invoice_id"]].append((kind, row))
                continue
            by_invoice[row["invoice_id"]].append((kind, row))

    def balance(row):
        refs = by_invoice[row["id"]]
        for kind, item in refs:
            if kind == "payment_allocations" and allocation_results.get(item["payment_id"], ("ERROR",))[0] not in {
                "PASS", "PARTIAL_MATCH"
            } or kind == "payments" and item["id"] in allocations:
                return None, ZERO, refs
        if get("invoices", row["id"]) is None or any(get(kind, item["id"]) is None for kind, item in refs):
            return None, ZERO, refs
        if any(row["currency"] != item["currency"] or item["date"] < row["date"] for _, item in refs):
            return None, ZERO, refs
        paid = sum((amount(item) for kind, item in refs if kind in {"payments", "payment_allocations"}), ZERO)
        net = amount(row) - sum((amount(item) for _, item in refs), ZERO)
        return net, paid, refs

    def invoice_balance(row):
        net, _, refs = balance(row)
        if net is None:
            return "INSUFFICIENT_EVIDENCE", "Duplicate, currency or date conflict", refs, None
        if net > tolerance and row["due_date"] >= cutoff:
            return "TIMING", "Open balance within payment terms", refs, net
        return outcome(abs(net) > tolerance, "Overdue or overapplied invoice balance", refs, abs(net))

    check("FIN-018", "Invoice settlement", "Compare invoice value to payments and credit notes through cutoff.",
          ["invoices", "payments", "credit_notes"], subjects("invoices", invoices), invoice_balance)
    check("FIN-020", "Overdue receivables", "Check unpaid positive invoice balances after due date.",
          ["invoices", "payments", "credit_notes"],
          subjects("invoices", [row for row in rows.get("invoices", []) if row["due_date"] < cutoff]),
          lambda row: invoice_balance(row) if balance(row)[0] is None or balance(row)[0] > ZERO
          else outcome(False, "No positive overdue balance"))
    check("FIN-019", "Payment invoice linkage", "Require a unique invoice ID and payment date on or after invoice.",
          ["payments", "invoices"], subjects("payments", in_period("payments")),
          lambda row: allocated_payment(row) if row["id"] in allocations else
          linked(row, "invoices", "invoice_id", lambda invoice, refs: outcome(
              row["date"] < invoice["date"], "Payment predates invoice", refs)))
    check("FIN-023", "Credit note invoice linkage", "Require a unique invoice in the same currency.",
          ["credit_notes", "invoices"], subjects("credit_notes", in_period("credit_notes")),
          lambda row: linked(row, "invoices", "invoice_id", lambda invoice, refs: outcome(
              row["date"] < invoice["date"] or amount(row) > amount(invoice),
              "Credit predates or exceeds original invoice", refs)))
    banks = defaultdict(list)
    refunds = defaultdict(list)
    for row in rows.get("bank_transactions", []):
        banks[row["payment_id"]].append(row)
    for row in rows.get("refunds", []):
        refunds[row["payment_id"]].append(row)

    deposits = defaultdict(list)
    memberships = defaultdict(list)
    for item in rows.get("deposit_allocations", []):
        deposits[item["deposit_id"]].append(item)
        memberships[item["payment_id"]].append(item)

    def batch_bank(row):
        membership = memberships[row["id"]]
        if len(membership) != 1:
            return "AMBIGUOUS_MATCH", "Payment appears in multiple settlement allocations", [
                ("deposit_allocations", item) for item in membership], None
        selected = membership[0]
        group = deposits[selected["deposit_id"]]
        refs = [("deposit_allocations", item) for item in group]
        bank = get("bank_transactions", selected["deposit_id"])
        if bank is None:
            return "INSUFFICIENT_EVIDENCE", "No unique deposit", refs, None
        refs.append(("bank_transactions", bank))
        for item in group:
            payment = get("payments", item["payment_id"])
            if payment is None or get("deposit_allocations", item["id"]) is None:
                return "INSUFFICIENT_EVIDENCE", "No unique payment or allocation", refs, None
            if len(memberships[payment["id"]]) != 1 or (
                bank["payment_id"] and bank["payment_id"] != payment["id"]
            ) or any(other["id"] != bank["id"] for other in banks[payment["id"]]):
                return "AMBIGUOUS_MATCH", "Conflicting settlement references", refs, None
            if (item["currency"] != bank["currency"] or payment["currency"] != bank["currency"] or
                    not payment["date"] <= item["date"] <= bank["date"] or
                    abs(amount(item) - amount(payment)) > tolerance):
                return "FAIL", "Gross amount, currency or settlement dates disagree", refs + [("payments", payment)], None
        net = sum((amount(item) - Decimal(item["fee"]) for item in group), ZERO)
        delta = abs(amount(bank) - net)
        return outcome(delta > tolerance, "Deposit differs from gross payments less fees", refs,
                       delta if selected is group[0] else None)

    def bank_match(row):
        if row["id"] in memberships:
            return batch_bank(row)
        candidates = banks[row["id"]]
        if len(candidates) > 1:
            return "AMBIGUOUS_MATCH", "Multiple deposits cite this payment", [
                ("bank_transactions", bank) for bank in candidates], None
        if not candidates and (date.fromisoformat(cutoff) - date.fromisoformat(row["date"])).days <= settlement_days:
            return "TIMING", "Within configured settlement window", [], None
        if len(candidates) != 1 or get("bank_transactions", candidates[0]["id"]) is None or get("payments", row["id"]) is None:
            return source_missing("No unique explicit bank settlement")
        bank = candidates[0]
        delta = abs(amount(row) - amount(bank))
        return outcome(bank["currency"] != row["currency"] or bank["date"] < row["date"] or delta > tolerance,
                       "Bank settlement amount, currency or date differs", [("bank_transactions", bank)],
                       delta if bank["currency"] == row["currency"] else None)

    check("FIN-022", "Payment-to-bank settlement", "Exact payment ID, one bank row, same currency and amount.",
          ["payments", "bank_transactions"], subjects("payments", in_period("payments")), bank_match)

    def refund_match(row, payment, refs):
        siblings = refunds[payment["id"]]
        if any(get("refunds", item["id"]) is None or item["currency"] != payment["currency"] for item in siblings):
            return "INSUFFICIENT_EVIDENCE", "Conflicting refund records", refs, None
        total = sum((amount(item) for item in siblings), ZERO)
        return outcome(row["date"] < payment["date"] or total - amount(payment) > tolerance,
                       "Refund predates payment or cumulative refunds exceed payment",
                       refs + [("refunds", item) for item in siblings if item is not row],
                       max(ZERO, total - amount(payment)))

    check("FIN-021", "Refund linkage and limit", "Compare cumulative refunds to the referenced original payment.",
          ["refunds", "payments"], subjects("refunds", in_period("refunds")),
          lambda row: linked(row, "payments", "payment_id", lambda payment, refs: refund_match(row, payment, refs)))
    billed = {row["subscription_id"] for row in recurring}

    def billing(row):
        if row["id"] in billed:
            return outcome(False, "Recurring invoice found")
        if row["interval"] != "monthly" or row["start"] >= start:
            return "TIMING", "Annual or newly started subscription needs a billing schedule", [], None
        return source_missing("No recurring invoice in supplied billing window")

    check("FIN-032", "Unbilled active subscriptions", "Look for an explicit recurring invoice in the reporting window.",
          ["subscriptions", "invoices"], subjects("subscriptions", active), billing)
    check("FIN-033", "Subscription customer references", "Require an exact, unique customer ID in the master.",
          ["subscriptions", "customers"], subjects("subscriptions", active),
          lambda row: outcome(False, "Customer ID matched") if get("customers", row["customer"]) else
          source_missing("Customer ID unavailable or ambiguous"))
    check("FIN-026", "Contract evidence for invoicing", "Require an exact contract ID for recurring invoices.",
          ["invoices", "contracts"], subjects("invoices", recurring),
          lambda row: outcome(False, "Contract ID matched") if get("contracts", row["contract_id"]) else
          source_missing("Contract ID unavailable or ambiguous"))

    def duplicate_customer(row):
        matches = names[row["name"].casefold()]
        if len({item.get("approved_identity", item["id"]) for item in matches}) > 1:
            return "INSUFFICIENT_EVIDENCE", "Customer IDs share a normalized name", [
                ("customers", item) for item in matches if item is not row][:20], None
        return outcome(False, "No shared customer name")

    names = defaultdict(list)
    for customer in rows.get("customers", []):
        names[customer["name"].casefold()].append(customer)
    check("FIN-014", "Potential duplicate customer identities", "Compare case-insensitive names across distinct IDs.",
          ["customers"], subjects("customers", rows.get("customers", [])), duplicate_customer)

    if "stripe_payouts" in sources:
        membership = defaultdict(list)
        assigned = defaultdict(set)
        for item in rows.get("stripe_payout_memberships", []):
            membership[item["payout_id"]].append(item)
            assigned[item["balance_id"]].add(item["payout_id"])

        def payout_total(payout):
            members = membership[payout["id"]]
            if payout["automatic"] != "yes" or not members:
                return source_missing("No automatic payout membership evidence")
            total, refs, balance_ids = ZERO, [], set()
            for item in members:
                balance_row = get("stripe_balance", item["balance_id"])
                refs.append(("stripe_payout_memberships", item))
                if (balance_row is None or balance_row["currency"] != payout["currency"] or
                        len(assigned[item["balance_id"]]) != 1 or item["balance_id"] in balance_ids):
                    return "INSUFFICIENT_EVIDENCE", "Missing or conflicting payout membership", refs, None
                refs.append(("stripe_balance", balance_row))
                gross, fee, net = (Decimal(balance_row[field]) for field in ("gross", "fee_value", "net"))
                if not all(value.is_finite() and abs(value) <= 10**14 for value in (gross, fee, net)):
                    return "INSUFFICIENT_EVIDENCE", "Invalid balance transaction amount", refs, None
                if gross - fee != net:
                    return outcome(True, "Stripe balance transaction net does not equal gross less fees", refs)
                total += net
                balance_ids.add(item["balance_id"])
            delta = abs(total - amount(payout))
            return outcome(delta > tolerance, "Automatic Stripe payout differs from the balance transaction net sum",
                           refs, delta)

        check("STRIPE-001", "Stripe automatic payout net", "Sum the signed balance transaction nets grouped by Stripe payout ID.",
              ["stripe_payouts", "stripe_balance", "stripe_payout_memberships"],
              subjects("stripe_payouts", in_period("stripe_payouts")), payout_total)

    ledger_ready = all(kind in sources for kind in ("invoices", "payments", "credit_notes"))
    balances = [balance(row)[0] for row in rows.get("invoices", []) if row["currency"] == currency] if ledger_ready else []
    period_invoices = [row for row in invoices if row["currency"] == currency]
    invoice_mix_valid = "invoices" in sources and all(get("invoices", row["id"]) is not None
                                                      for row in period_invoices)
    invoice_total = sum((amount(row) for row in period_invoices), ZERO)
    collected = sum((balance(row)[1] for row in period_invoices), ZERO) if ledger_ready else ZERO
    complete = ledger_ready and None not in balances
    overdue = [balance(row)[0] for row in rows.get("invoices", [])
               if row["currency"] == currency and row["due_date"] < cutoff] if complete else []
    crm_summary = crm_verification(rows, check, get, start, cutoff, tolerance)
    return dict(tests=tests,
                crm_summary=crm_summary,
                overdue_receivables=money(sum((max(ZERO, net) for net in overdue), ZERO)) if complete else None,
                outstanding=money(sum((max(ZERO, net) for net in balances), ZERO)) if complete else None,
                collection_rate=money(collected * 100 / invoice_total) if complete and invoice_total else None,
                invoiced={kind: money(sum((amount(row) for row in period_invoices if row["kind"] == kind), ZERO))
                          for kind in ("recurring", "one_time")} if invoice_mix_valid else None)


def finding_id(code, kind, record_id):
    return hashlib.sha256(json.dumps([code, kind, record_id], separators=(",", ":")).encode()).hexdigest()
