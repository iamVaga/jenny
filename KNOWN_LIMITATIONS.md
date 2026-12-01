# Known limitations

- Stripe HTTP and adapter behavior is exercised against deterministic fixtures.
  Live Stripe sandbox connectivity and live OpenAI/Anthropic requests remain
  unverified. Sandbox keys and compatible provider models must be supplied by
  the operator.
- The Stripe financial subset covers fixed-rate recurring monthly and annual
  subscriptions in selected two-decimal currencies, supported invoice
  allocations and automatic payout membership. Usage-based plans, discounts,
  unsupported statuses, multiple currencies, and post-payment credit notes
  can yield a partial run. No historical ARR reconstruction from current Stripe
  prices or claim of bank-cleared payout settlement is made.
- Scheduled polling is local to the running application. No webhook or
  real-time guarantee exists. Mutable Stripe collections are reread and
  balance records use an overlapping checkpoint.
- Identity mappings are one-hop approved aliases within a workspace. They
  require existing source candidates and a reviewer reason.
- Accounts and exact workspace grants are operator-provisioned. Organization
  provisioning, invitations, organization tenancy, automatic financial
  retention, production TLS deployment and independent security review remain
  open.
- All benchmark data are synthetic. Fixture investigation text is generated
  locally, and the external model path validates citations and shape without
  independently verifying substantive prose.
