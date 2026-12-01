# Financial methodology

- ARR sums active recurring subscription prices at the selected date. Monthly amounts annualize by multiplying by 12. Annual amounts enter at face value. Effective dates include the start and exclude the end. The seller's active flag is used for exception checks.
- MRR equals aggregate ARR divided by 12. Displayed money uses two decimal places with half-even rounding.
- Each snapshot uses one currency. Duplicate subscription IDs withhold ARR, MRR and concentration until corrected.
- The ARR claim fails at an absolute discrepancy of at least one cent. A missing claim creates an insufficient-evidence outcome.
- Concentration is the largest customer ARR divided by total ARR. The calculation compares the unrounded percentage with the configured limit using a strict greater-than comparison.
- Scenario value equals ARR × (1 − ARR loss) × multiple. The reverse calculation returns the ARR loss that puts valuation at the selected floor. Values below that floor occur at greater losses, subject to displayed rounding.

## Reporting dates and customer movement

The reporting interval is start-inclusive and end-exclusive. Dated financial transactions are visible through the inclusive as-of date. Revenue movement compares the day before reporting start with the as-of date. The opening calculation uses the latest snapshot at that exact opening date in the same currency when available and otherwise uses the effective-dated terms in the current file. Preserve expired terms to calculate historical movements. Cohorts and reactivation reflect only the available subscription history.

For every customer, JENNY sums annualized active recurring prices before dividing by 12. It attributes movements at the customer level.

| Metric | Formula |
| --- | --- |
| New MRR | Closing MRR for customers with zero opening MRR and no earlier paid term |
| Reactivation MRR | Closing MRR for customers with zero opening MRR and an earlier paid term |
| Expansion MRR | Positive closing minus opening MRR among retained customers |
| Contraction MRR | Positive opening minus closing MRR among retained customers |
| Churned MRR | Opening MRR for customers with zero closing MRR |
| Customer churn | Customers lost ÷ opening active customers |
| Revenue churn | (Churned MRR + contraction MRR) ÷ opening MRR |
| NRR | Closing MRR from opening customers ÷ opening MRR |
| GRR | (Opening MRR − churned MRR − contraction MRR) ÷ opening MRR |
| Cohort retention | Active customers at cutoff ÷ customers first observed on a paid term in that cohort month |
| Invoiced revenue mix | Gross invoice amounts by recurring or one-time flag in the period through cutoff |
| Cash collection | Gross payments applied through cutoff to period invoices ÷ gross period invoice face value |
| Outstanding receivables | Sum of positive invoice balances through cutoff after linked payments and credits |

Retention and churn are undefined with a zero opening denominator. The bridge ignores within-period changes that cancel out by cutoff. Money is rounded only for display. Cash collection is an invoice-cohort measure before refunds and credits, and may exceed 100% with overpayment. Invoiced revenue is distinct from recognized revenue. The consolidated ledger metrics use the subscription currency. Cross-source comparisons do not convert currencies.

## Matching, review, and timing

Only explicit, unique counterpart IDs are matched. Contract-to-subscription checks compare active terms by subscription ID. Full recurring invoices are compared with the contract amount as one billing term. Proration, taxes, tiered billing, bundles and annual invoice schedules require additional inputs. Billing after termination uses the exclusive contract end.

Invoice balances incorporate unique linked payments and credit notes with dates on or after issue. Unapplied items remain visible via their linkage checks. An open balance with a due date on or after cutoff is timing. A bank payment without a match within three calendar days is timing. An unmatched or ambiguous bank row after that window is insufficient evidence. Refund checks enforce the cumulative limit on the original payment. An unbilled active subscription is an evidence gap unless an invoice is found. Annual and newly started terms are marked as timing when no billing schedule is supplied.

Tests retain their version, method, expectation, observed exception count, materiality, and source references. Each measurable cross-source exception retains its own exposure. Totals are omitted where multiple exceptions can describe the same financial exposure. A timing item is visible underneath the suite outcome and does not trigger a discrepancy alert. No outcome infers fraud.

## Explicit allocations and service-cycle pricing

Payment allocation rows replace the direct invoice link for that payment. Multiple payments may contribute to an invoice, and one payment may cover several invoices. Allocations must reference unique, same-currency counterparts and be dated no earlier than either underlying record. An unapplied remainder is a partial match. Over-applied or conflicting allocations withhold the affected invoice balance. Credit notes continue to offset receivables; refunds are evaluated against their original payment separately.

Deposit allocations record one gross amount and explicit processor fee per payment in a deposit batch. The net bank amount is the sum of gross amounts minus those fees, held to the monetary tolerance. A payment in multiple allocations or contradictory direct and allocated links remain ambiguous. Batch-level variance is stated once; linked payment exceptions can overlap. Settlement timing uses a configured number of calendar days after payment when a bank reference is missing. Presence of an ID establishes a source reference; the financial check establishes whether amounts, currencies and dates reconcile.

With no service dates the price check uses the full contract term. With an explicit cycle, calendar-day proration sums each non-overlapping effective term price multiplied by covered days divided by cycle days, with final cent rounding. Monthly windows are limited to 28–31 days and annual windows to 365–366 days. Amendments use effective-dated contract rows sharing a subscription ID. Overlapping terms and interior gaps are flagged. The model assumes a single currency and matching term frequencies. Automatic invoice schedule generation, discounts embedded in invoice lines, and processor payout adjustments beyond fees require richer source data.

Extended checks include the historical comparison checks, which compare the same reporting period, cutoff and currency. The default ARR revision threshold is 100 currency units and concentration threshold is one percentage point. Missing or inapplicable inputs use explicit statuses. Thesis thresholds operate over persisted results, version an approval at its selected baseline, and compare future snapshots to that baseline. Gross margin requires a cost-of-revenue source and is unavailable.
## Guided import normalization

ISO date strings, explicitly selected day-first or month-first strings, and
native spreadsheet dates normalize to calendar dates. Monetary amounts
use an explicit decimal and grouping convention and a currency code, with
supported currency symbols checked against that code. Decimal precision
is capped at cents. Refunds, credits and adjustments can explicitly import
debit-style negatives as positive magnitudes. Source blanks are skipped only
when the entire row is blank. Invalid required values block the import.
Duplicate IDs remain in evidence and are evaluated by existing financial
checks. Invoice mix is withheld when the reporting period includes a
nonunique invoice ID in the reporting currency.
## Stripe-connected verification

The connector projects fixed-rate recurring Stripe subscription items into
the existing subscription schema. It multiplies unit price by licensed
quantity, uses the explicit monthly or annual interval, and converts the six
supported two-decimal currencies from minor units. Reconstruction uses the
current known subscription price as of the UTC polling date. Legacy Stripe
item history is not reconstructed, so Stripe retention is withheld.

Paid automatic Stripe payouts are checked against the signed net balance
transactions returned for that payout. This verifies Stripe's payout
composition and does not assert bank-cleared settlement. Invoice receipts
require a documented charge-to-invoice link that agrees with Stripe's paid
amount. Pre-payment credits reduce invoice balances; unsupported mixed,
off-platform, or post-payment cases withhold publication.

An approved identity decision maps the evidenced alias to a canonical
customer for the applicable workspace. Financial regrouping runs in full and
publishes a new snapshot. Original identifiers remain in normalized rows as
source identifiers. A historical snapshot retains the method and decision
state with which it was originally published.
## Studio rule semantics

Studio evaluates persisted ARR, MRR, or largest-customer concentration using
Decimal thresholds. Operators describe what to flag. Greater-than and
less-than use strict boundaries adjusted by materiality. Equality flags
within materiality. Between flags inside inclusive bounds expanded by
materiality. Percentage change compares the immediately preceding comparable
snapshot with a nonzero baseline and flags increases above the threshold.

Source-row evidence is mandatory. A missing metric, reporting period, or
evidenced comparison baseline yields insufficient evidence. Currency or
calendar-period mismatches yield not applicable. Approved zero-value
exclusions apply only to known values. Backtests judge freshness at each
historical snapshot date and scheduled execution uses the current date.
## Phase 7 Studio evidence

Studio reads existing NRR, GRR, customer and revenue churn calculations,
cash collection rate, and overdue receivables. It uses the opening and
closing subscription inputs when those rows are available within the
snapshot, and invoice, payment, allocation and credit-note inputs for
receivables. Historical versions without these references, or calculations
requiring a separate opening snapshot, abstain with insufficient evidence.
