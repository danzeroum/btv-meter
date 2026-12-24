# Host operations checklist

Companion to `BTV-METER-STD-001`. These items belong to the host application, not to `btv-meter`. The checklist is a technical aid and is not a payment, billing, financial or accounting certification.

## Before the first decision

- [ ] Every `metric_name` the host meters has a rule in the policy; a missing metric blocks the call.
- [ ] Each `warn_threshold`, `throttle_threshold`, `hard_limit` and `max_cost_micros` was chosen and approved by the owner of the budget.
- [ ] Prices are converted to `cost_micros` with integer arithmetic only.
- [ ] Each `metric_kind` and `okr_ref` matches the metric catalog of `btv-data`.

## Counters and storage

- [ ] Fast counters live in `ephemeral` storage and rollups live in `app_hot` storage.
- [ ] Counters are keyed by `(tenant_ref, metric_name, window_start)` and use UTC windows only.
- [ ] A lost `ephemeral` counter can be rebuilt from persisted usage events.

## Idempotency

- [ ] Every worker retry reuses the same `idempotency_key` for the same logical event.
- [ ] Keys are unique per `(tenant_ref, metric_name)` and never contain personal data.
- [ ] The host stores or counts ignored duplicates and alerts on conflicting payloads.

## Decisions

- [ ] The host reads `current_usage` and `current_cost_micros` for the same window it evaluates.
- [ ] `throttle` and `block` are enforced by the host; `btv-meter` does not enforce them.
- [ ] A `block` or an SLA breach may be forwarded to `btv-hitl` as `policy_exception` or `emergency_pause`.

## Decision envelopes

- [ ] Every decision that is stored produces one `btv.meter.decision.v1` envelope.
- [ ] Envelopes are sent to `btv-ledger` with `ledger_target` unchanged.
- [ ] `metadata` stays at 31 scalar keys or fewer and omits `subsystem`.
- [ ] Dashboards and alerts stay in the observability stack of the host. `btv-meter` does not replace it.
