"""Additional financial checks using explicit management claims and approval sources."""

from collections import Counter
from decimal import Decimal

from engine import money
from intelligence import active_arr

CLAIMS = {"mrr": ("FIN-002", "Reported MRR"), "customer_churn": ("FIN-009", "Customer churn"),
          "revenue_churn": ("FIN-010", "Revenue churn"), "nrr": ("FIN-011", "Net revenue retention"),
          "grr": ("FIN-012", "Gross revenue retention")}


def additional_checks(sources, report, options, prior, prior_options):
    checks = []
    cutoff = options["as_of"]
    tolerance = Decimal(options["materiality"])
    rows = sources["subscriptions"]["rows"]
    claims = sources.get("financial_claims", {}).get("rows", [])
    metrics = report.get("revenue_intelligence") or {}
    currency = report["currency"]

    def reference(kind, row):
        source = sources[kind]
        return dict(source=kind, file=source["name"], sha256=source["sha256"], line=row["line"], record_id=row["id"])

    def add(code, title, status, expected, observed, refs, method, exposure=None, limit=None):
        checks.append(dict(code=code, title=title, version=1, status=status, expected=expected, observed=observed,
                           evidence=[], evidence_refs=refs, methodology=method,
                           materiality=str(tolerance if limit is None else limit), exposure=exposure))

    def metric_claim(metric, code, title, observed, percent=False):
        matching = [row for row in claims if row["metric"] == metric and row["subject"] == "workspace"]
        refs = [reference("financial_claims", row) for row in matching]
        limit = Decimal("0.01") if percent else tolerance
        expected = matching[0]["value"] if len(matching) == 1 else None
        observed = observed if observed is not None else None
        status, exposure = "INSUFFICIENT_EVIDENCE", None
        if expected is not None and observed is not None:
            try:
                claim = Decimal(expected)
                if not claim.is_finite() or abs(claim) > 10**16:
                    raise ValueError
                delta = abs(claim - Decimal(observed))
                status = "FAIL" if delta > limit else "PASS"
                exposure = money(delta) if status == "FAIL" and not percent else None
            except (ValueError, ArithmeticError):
                status = "ERROR"
        add(code, title, status, expected, observed, refs,
            f"Compare the unique workspace {metric} claim to the reconstructed reporting-period metric.",
            exposure, limit)

    for metric, (code, title) in CLAIMS.items():
        metric_claim(metric, code, title, report["mrr"] if metric == "mrr" else metrics.get(metric),
                     percent=metric != "mrr")

    def check_rows(code, title, source, candidates, flags, method, expected="0"):
        status = "INSUFFICIENT_EVIDENCE" if source not in sources else (
            "FAIL" if flags else "PASS" if candidates else "NOT_APPLICABLE")
        add(code, title, status, expected, str(len(flags)) if source in sources else None,
            [reference(source, row) for row in flags], method)

    annual = [row for row in claims if row["metric"] == "annualized_subscription"]
    subscriptions = {row["id"]: row for row in rows}
    ids = Counter(row["id"] for row in rows)
    invalid = []
    missing = []
    for claim in annual:
        sub = subscriptions.get(claim["subject"])
        if not sub or ids[sub["id"]] != 1 or sub["kind"] != "recurring":
            missing.append(claim)
            continue
        try:
            value = Decimal(claim["value"])
            if not value.is_finite():
                raise ValueError
        except (ArithmeticError, ValueError):
            missing.append(claim)
            continue
        if abs(value - Decimal(sub["amount"]) * (12 if sub["interval"] == "monthly" else 1)) > tolerance:
            invalid.append(claim)
    check_rows("FIN-006", "Annualization consistency", "financial_claims", annual, invalid,
               "Compare per-subscription annualized claims against the billing interval and price.")
    if missing and not invalid:
        checks[-1].update(status="INSUFFICIENT_EVIDENCE", evidence_refs=[reference("financial_claims", row) for row in missing])
    invoices = [row for row in sources.get("invoices", {}).get("rows", [])
                if options["period_start"] <= row["date"] <= cutoff and row["kind"] == "recurring"]
    check_rows("FIN-007", "Explicit billing periods", "invoices", invoices,
               [row for row in invoices if not row.get("service_start") or not row.get("service_end")],
               "Recurring invoices in the reporting window require explicit service-cycle dates for verification.")
    active_claims = [row for row in claims if row["metric"] == "customer_active" and row["value"] == "yes"]
    active_customers = active_arr(rows, cutoff)
    check_rows("FIN-015", "Inactive customers classified active", "financial_claims", active_claims,
               [row for row in active_claims if row["subject"] not in active_customers],
               "Compare management active-customer flags to positive recurring subscription amounts at cutoff.")
    if report["arr"] is None and active_claims:
        checks[-1].update(status="INSUFFICIENT_EVIDENCE")

    adjustments = [row for row in sources.get("adjustments", {}).get("rows", [])
                   if options["period_start"] <= row["date"] <= cutoff and row["currency"] == currency]
    approvals = sources.get("adjustment_approvals", {}).get("rows", [])
    valid_approvals = Counter((row["adjustment_id"], row["amount"], row["currency"])
                              for row in approvals if row["date"] <= cutoff)
    for code, title, discounts in (("FIN-008", "Unsupported revenue adjustments", False),
                                   ("FIN-027", "Unsupported discounts", True)):
        relevant = [row for row in adjustments if (row["kind"] == "discount") == discounts]
        check_rows(code, title, "adjustments", relevant,
                   [row for row in relevant if valid_approvals[row["id"], row["amount"], currency] != 1],
                   "Require a unique, exact amount and currency approval reference through the reporting cutoff.")
        if relevant and "adjustment_approvals" not in sources:
            checks[-1].update(status="INSUFFICIENT_EVIDENCE")

    same_period = bool(prior and prior["currency"] == currency and all(
        prior_options.get(field) == options[field] for field in ("period_start", "period_end", "as_of")
    ))
    for code, metric, label, limit in (
        ("FIN-028", "arr", "Historical ARR revision", Decimal(options.get("revision_materiality", "100"))),
        ("FIN-029", "concentration", "Historical concentration revision", Decimal("1")),
    ):
        old, new = prior.get(metric) if same_period else None, report.get(metric)
        available = old is not None and new is not None
        delta = abs(Decimal(new) - Decimal(old)) if available else None
        add(code, label, "NOT_APPLICABLE" if not same_period else "INSUFFICIENT_EVIDENCE" if not available else
            "FAIL" if delta > limit else "PASS", old, new, [],
            "Compare a revision with the preceding snapshot of the same currency, period and cutoff.",
            money(delta) if available and metric == "arr" and delta > limit else None, limit)
    old_claim = prior_options.get("reported") if same_period else None
    current_arr_check = next(test for test in report["tests"] if test["code"] == "FIN-001")
    was_supported = bool(old_claim is not None and prior_options.get("reported") == options.get("reported") and
                         prior["tests"][0]["status"] == "PASS")
    add("FIN-030", "Previously supported claim became unsupported",
        "NOT_APPLICABLE" if not was_supported else "PASS" if current_arr_check["status"] == "PASS" else "FAIL",
        old_claim, report["arr"], current_arr_check["evidence_refs"],
        "Compare the unchanged ARR claim against the preceding supported version of the same period and cutoff.")
    return checks
