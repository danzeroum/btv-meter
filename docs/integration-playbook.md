# Integration playbook

How a host wires `btv-meter` (`BTV-METER-STD-001`, `0.1.0`) into a service. The engine is pure Python: it never opens a database or a network connection and never stores counters. The host owns storage and applies decisions. All identifiers below are synthetic.

## Temperature split

The standard separates fast counters from persisted rollups (M3). It does not mandate a product for either layer.

| Layer | Role | Typical backing | Lifetime | Source of truth |
| --- | --- | --- | --- | --- |
| `ephemeral` | Live counters read on every quota check, plus idempotency markers | In-memory store such as Redis | One window plus a small grace period | No. It can be rebuilt from events. |
| `app_hot` | Deduplicated rollups by `(tenant_ref, metric_name, window_start)` | SQL table owned by the host | Retention chosen by the host | Yes, for accounting totals |

Rules of thumb:

- Read `current_usage` and `current_cost_micros` from `ephemeral` and pass them to `evaluate_quota`.
- Write the same event to `app_hot` through the idempotent rollup, so a lost counter can be recomputed.
- Expire `ephemeral` keys after `window_end` plus a grace period; never expire `app_hot` rows without a retention decision.
- Keep every value an integer. Store `cost_micros` as a 64-bit integer column and never as a decimal or float.

## Event flow

1. The producer builds a `btv.meter.usage.v1` event with a stable `idempotency_key`, integer `quantity`, required integer `cost_micros` (`0` when there is no direct cost) and a UTC `occurred_at`.
2. The worker records the event through a `MeterStore`. A first-seen event returns `True`; a duplicate returns `False` and is counted as ignored.
3. Only first-seen events increment `ephemeral` counters.
4. A scheduled job calls `rollup_usage_events` for closed windows and upserts the result into `app_hot`.
5. Before an expensive action, the host calls `evaluate_quota` and obeys the returned `action`.
6. The host emits the `btv.meter.decision.v1` envelope to a `DecisionSink`.

## Idempotency and worker retries

The first event for `(tenant_ref, metric_name, idempotency_key)` wins. Later events with the same triple are ignored and counted, even when the payload differs (D3).

- Derive `idempotency_key` from the business operation, never from the attempt. A retry must reuse the same key.
- With Redis, claim the key atomically before incrementing, for example `SET <scoped-key> 1 NX EX <window seconds plus grace>`. Increment the counter only when the claim succeeds.
- If the worker crashes between the claim and the increment, the rollup from `app_hot` is the repair path: recompute the counter from deduplicated events.
- In SQL, enforce the same triple with a unique constraint and use an insert that ignores conflicts. Count the conflicts as `duplicates_ignored`.
- Rollups are deterministic and ordered by `(tenant_ref, metric_name, window_start)`, so re-running a rollup yields identical rows and is safe to repeat.

## Contract bridges

The pillars interoperate through JSON only. `btv-meter` imports no code from another pillar.

| Pillar | Contract | What crosses the boundary |
| --- | --- | --- |
| `btv-data@v0.1.0` | `btv.data.metric.v1` | `metric_kind` (`efficiency`, `effectiveness`) and the `okr_ref` pattern are mirrored by the policy rule. The host maps a rollup to a metric record; the mapping is by contract, not by import. |
| `btv-hitl` | `btv.hitl.override.v1` | `hitl_signal` carries a `reason_code` hint: `policy_exception` for a `block`, `emergency_pause` when the SLA is breached (D8). `btv-meter` never opens a review. |
| `btv-ledger@v0.1.1` | ledger envelope | `ledger_target` is `host`, `system`, `btv-meter`. `metadata` keeps at most 31 keys and never uses `subsystem`, so the ledger limit of 32 keys holds after injection. |

Decisions carry only opaque references and integer unit counters (D10). Do not add names, e-mail addresses, document numbers or free text to `metadata`.

## Failure behavior

- A metric missing from the policy raises `MetricNotFoundError`. Treat it as a deny, never as `allow` (D7).
- A cost overrun (`budget_exceeded`) forces `block` regardless of unit counters (D6).
- If the host cannot read a counter, do not guess a value. Fail closed or fall back to the `app_hot` rollup.
- `btv-meter` does not guarantee that a host honors a decision, and it is not a billing, payment or tax system.
