"""Independent, named financial cases. Values and expected outcomes are fixed fixtures."""

BANK_CASES = [
    ("direct exact", "2026-10-15", "100", "USD", "2026-10-12", 3, "PASS"),
    ("cent boundary", "2026-10-15", "100.01", "USD", "2026-10-12", 3, "PASS"),
    ("two cent discrepancy", "2026-10-15", "100.02", "USD", "2026-10-12", 3, "FAIL"),
    ("short deposit", "2026-10-15", "91", "USD", "2026-10-12", 3, "FAIL"),
    ("over deposit", "2026-10-15", "109", "USD", "2026-10-12", 3, "FAIL"),
    ("other currency", "2026-10-15", "100", "EUR", "2026-10-12", 3, "FAIL"),
    ("premature deposit", "2026-10-15", "100", "USD", "2026-10-09", 3, "FAIL"),
    ("same day deposit", "2026-10-15", "100", "USD", "2026-10-10", 3, "PASS"),
    ("pending at boundary", "2026-10-13", None, "USD", "", 3, "TIMING"),
    ("pending inside window", "2026-10-12", None, "USD", "", 3, "TIMING"),
    ("missing after window", "2026-10-14", None, "USD", "", 3, "INSUFFICIENT_EVIDENCE"),
    ("long window", "2026-10-18", None, "USD", "", 8, "TIMING"),
    ("short window", "2026-10-12", None, "USD", "", 1, "INSUFFICIENT_EVIDENCE"),
    ("future deposit pending", "2026-10-12", "100", "USD", "2026-10-15", 3, "TIMING"),
    ("future deposit overdue", "2026-10-14", "100", "USD", "2026-10-15", 3, "INSUFFICIENT_EVIDENCE"),
    ("zero deposit", "2026-10-15", "0", "USD", "2026-10-12", 3, "FAIL"),
    ("ambiguous deposit IDs", "2026-10-15", "duplicate", "USD", "2026-10-12", 3, "AMBIGUOUS_MATCH"),
]

INVOICE_CASES = [
    ("fully paid", "100", "0", "2026-10-14", "2026-10-15", "PASS"),
    ("installment pending", "25", "0", "2026-10-16", "2026-10-15", "TIMING"),
    ("installment overdue", "25", "0", "2026-10-14", "2026-10-15", "FAIL"),
    ("overpayment", "120", "0", "2026-10-14", "2026-10-15", "FAIL"),
    ("credit offsets remainder", "75", "25", "2026-10-14", "2026-10-15", "PASS"),
    ("full credit", "0", "100", "2026-10-14", "2026-10-15", "PASS"),
    ("excess credit", "0", "110", "2026-10-14", "2026-10-15", "FAIL"),
    ("payment due today", "0", "0", "2026-10-15", "2026-10-15", "TIMING"),
    ("insufficient credit ledger", "0", None, "2026-10-14", "2026-10-15", "INSUFFICIENT_EVIDENCE"),
    ("one cent residual", "99.99", "0", "2026-10-14", "2026-10-15", "PASS"),
    ("two cent residual", "99.98", "0", "2026-10-14", "2026-10-15", "FAIL"),
    ("paid and credited twice", "100", "100", "2026-10-14", "2026-10-15", "FAIL"),
    ("credit without payment, pending", "0", "50", "2026-10-17", "2026-10-15", "TIMING"),
]
