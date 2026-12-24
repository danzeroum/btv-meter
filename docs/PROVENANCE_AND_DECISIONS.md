# Provenance and decisions

Design record for `BTV-METER-STD-001` (Draft `0.1.0`). All content is synthetic. No real client, tenant, person or price is used.

## Provenance

- The closed `metric_kind` vocabulary (`efficiency`, `effectiveness`) and the `okr_ref` pattern mirror `btv.data.metric.v1` of `btv-data@v0.1.0`. They were read, not imported.
- The `hitl_signal` values (`policy_exception`, `emergency_pause`) are `reason_code` values of `btv.hitl.override.v1` of `btv-hitl`. They were read, not imported.
- The `ledger_target` shape and the 31-key `metadata` ceiling follow the contract of `btv-ledger@v0.1.1`, which allows 32 keys after its own injection.
- The validator pattern (strict `parse_float`, spec/schema parity, semantic checks) follows the most recent sibling pillar, `btv-retention`.

## Closed decisions

| Id | Decision |
| --- | --- |
| D1 | Money is an integer count of micros: 1,000,000 micros equal one currency unit. The standard never stores a currency code or a price. |
| D2 | `float`, `NaN` and `Inf` are rejected at load time by the validators and at model level by the reference package. `bool` is never an `integer`. |
| D3 | The first event for `(tenant_ref, metric_name, idempotency_key)` wins. Later events with the same triple are ignored and counted, even when the payload differs. |
| D4 | Windows are `minute`, `hour`, `day` and `month`, aligned in UTC. `week` is excluded because its start day is a locale choice. |
| D5 | The action order is `block`, `throttle`, `warn`, `allow`. `projected_usage` above `hard_limit` blocks; reaching `throttle_threshold` throttles. |
| D6 | A cost overrun (`budget_exceeded`) forces `block`, independent of the unit counters. |
| D7 | A metric missing from the policy fails closed with an error. It is never treated as `allow`. |
| D8 | `hitl_signal` is `emergency_pause` when the SLA is breached, otherwise `policy_exception` for a `block`. The signal is a hint; `btv-meter` never opens a human review. |
| D9 | `policy_hash` is the SHA-256 of the canonical policy, so a decision can be tied to the exact policy that produced it. |
| D10 | Decision envelopes carry no free text, no names and no cost counters, only opaque references and integer unit counters. |
| D11 | `cost_micros` is required in `btv.meter.usage.v1` (integer `>= 0`). Use `0` when an event has no direct monetary cost, so rollups never guess a missing cost. |
| D12 | `metadata` values are one of `string` (`maxLength` 256), `integer` or `boolean`, expressed with `oneOf` so `maxLength` applies to strings only. Keys match the name pattern, have at most 64 characters, are at most 31 and never equal `subsystem`. |
| D13 | Timestamps are parsed as real UTC calendar instants by `scripts/validate_examples.py` and by the reference package. Impossible dates such as `2026-02-30T00:00:00Z` or `2026-04-31T00:00:00Z` are rejected; UTC is explicit as `Z` or `+00:00`. |

## Open questions

| Id | Question |
| --- | --- |
| O1 | Should a later version add `week` windows with an explicit, configurable start day? |
| O2 | Should decisions carry projected cost counters next to the unit counters, once hosts report which cost fields they need in the ledger? |
| O3 | Should a policy support per-tenant overrides, or should hosts publish one policy per tenant? |
