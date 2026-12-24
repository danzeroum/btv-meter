# BTV-METER-STD-001

Status: Draft `0.1.0`

Build to Value (BTV) standard for integer-exact usage metering, idempotent accounting, deterministic UTC rollups, closed quota and budget decisions, and Zero-PII decision envelopes.

All examples are synthetic. This document makes technical claims only for the scope it defines.

## Scope

`btv-meter` defines three JSON contracts and a deterministic engine:

- `btv.meter.policy.v1`: quota, budget and SLA rules keyed by `metric_name`.
- `btv.meter.usage.v1`: one idempotent usage event.
- `btv.meter.decision.v1`: a Zero-PII decision envelope, ready for `btv-ledger`.

The engine is pure Python. It never connects to a database, never opens a network connection and never stores counters. A host keeps the counters and applies the decisions.

The bridge to `btv-data@v0.1.0` (`metric_kind`, `okr_ref` of `btv.data.metric.v1`), to `btv-hitl` (`reason_code` of `btv.hitl.override.v1`) and to `btv-ledger@v0.1.1` is plain JSON. No pillar imports code from another pillar.

## What `btv-meter` is NOT

- It is not a payment gateway, a billing system or an invoicing engine.
- It is not a replacement for Prometheus, Grafana or any observability stack.
- It does not use `float` for costs, quotas, thresholds, latencies or canonicalization.
- It is not a financial, tax or accounting certification of any kind.
- It does not decide prices. The host converts a price into `cost_micros`.
- It does not store counters and does not guarantee that a host honors a decision.
- It does not read business rows and never stores personal data.

## Conventions

- `metric_name` matches `^[a-z][a-z0-9_]{0,63}$`.
- Opaque references (`tenant_ref`, `policy_id`, `decision_id`, `idempotency_key`) match `^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$`.
- `okr_ref` matches `^[a-z][a-z0-9_.:/-]{0,95}$`, the same pattern as `btv.data.metric.v1`.
- Timestamps are RFC 3339 UTC and end in `Z`, with up to six fractional digits. They must be real calendar instants: impossible dates such as `2026-02-30T00:00:00Z` are rejected, and validators also accept the explicit offset `+00:00` as UTC.
- `metadata` keys match `^[a-z][a-z0-9_]{0,63}$` (at most 64 characters). Values are a `string` of at most 256 characters, an `integer` or a `boolean`. The length limit applies to strings only.
- `float` is forbidden everywhere. `bool` is never accepted where `integer` is required.
- Canonical JSON uses recursively sorted keys, Unicode NFC, compact separators and UTF-8.
- Every closed vocabulary below is mirrored by the JSON Schemas. A change to one is a change to the others in the same pull request.

### M1. Integer-Exact Accounting

All quantities are integers.

| Field | Type | Constraint |
| --- | --- | --- |
| `quantity` | integer | `>= 0` |
| `cost_micros` | integer | required in `btv.meter.usage.v1`, `>= 0`; use `0` when the event has no direct monetary cost; 1,000,000 micros equal one currency unit |
| `latency_ms` | integer | optional, `>= 0` |
| `unit` | enum | see M1.1 |

#### M1.1 Units

| Value | Meaning |
| --- | --- |
| `tokens_in` | Input tokens of a model call. |
| `tokens_out` | Output tokens of a model call. |
| `llm_turns` | Conversation turns sent to a model. |
| `outbound_messages` | Messages sent to an end user. |
| `api_calls` | Calls to an external API. |
| `storage_bytes` | Bytes held in storage. |
| `cost_micros` | Cost expressed in micros of a currency unit. |
| `custom_units` | A host-defined countable unit. |

### M2. Idempotent Event Ingestion

A `btv.meter.usage.v1` event requires:

- a non-empty `idempotency_key`, unique per `(tenant_ref, metric_name)`;
- `occurred_at` in RFC 3339 UTC;
- an opaque `tenant_ref`.

Replays and worker retries must not change a total. The first event seen for a `(tenant_ref, metric_name, idempotency_key)` triple wins. Later events with the same triple are ignored and counted, even when their payload differs.

### M3. Deterministic UTC Windows and Temperature Split

#### M3.1 Window kinds

| Value | Meaning |
| --- | --- |
| `minute` | From the start of a UTC minute to the start of the next one. |
| `hour` | From the start of a UTC hour to the start of the next one. |
| `day` | From 00:00:00 UTC to 00:00:00 UTC of the next day. |
| `month` | From the first day of a UTC month to the first day of the next month. |

`align_window(occurred_at, window_kind)` returns `(window_start, window_end)` with `window_start <= occurred_at < window_end`. Month and year boundaries, including leap years, follow the UTC calendar.

A rollup aggregates deduplicated events by `(tenant_ref, metric_name, window_start, window_end)`. It reports the exact integer sums of `quantity` and `cost_micros`, the integer `max_latency_ms`, the number of counted events and the number of ignored duplicates. Rollups are ordered by `(tenant_ref, metric_name, window_start)`.

Hosts split storage by temperature: fast counters live in `ephemeral` storage, and the persisted rollup lives in `app_hot` storage. The standard does not mandate a product for either layer.

### M4. Closed Quota and Budget Decisions

Each rule of `btv.meter.policy.v1` defines integer thresholds with the strict invariant `0 < warn_threshold < throttle_threshold <= hard_limit`, plus an optional `max_cost_micros` (`>= 1`).

The engine computes `projected_usage = current_usage + requested_units` and applies the first matching row.

#### M4.1 Actions

| Value | Condition |
| --- | --- |
| `block` | `projected_usage > hard_limit`, or `budget_exceeded` is true. |
| `throttle` | `projected_usage >= throttle_threshold`. |
| `warn` | `projected_usage >= warn_threshold`. |
| `allow` | Otherwise. |

- `remaining_units = max(0, hard_limit - current_usage)`.
- `budget_exceeded` is true when `max_cost_micros` is set and `current_cost_micros + requested_cost_micros > max_cost_micros`.
- A `metric_name` missing from the policy fails closed: the engine raises an error and never returns `allow`.

### M5. Effectiveness vs. Efficiency and SLA/HITL Signals

Each rule declares a `metric_kind`, an optional `okr_ref` and an optional `sla_max_latency_ms` (`>= 1`).

#### M5.1 Metric kinds

| Value | Meaning |
| --- | --- |
| `efficiency` | Resources consumed to deliver an outcome. |
| `effectiveness` | Degree to which an outcome is reached. |

`sla_breached` is true when `sla_max_latency_ms` is set and the observed `latency_ms` is greater than it.

When `action` is `block` or `sla_breached` is true, the decision envelope may carry a `hitl_signal`. It is a hint for `btv-hitl`; `btv-meter` never opens a human review itself.

#### M5.2 HITL signals

| Value | Condition |
| --- | --- |
| `policy_exception` | `action` is `block` and `sla_breached` is false. |
| `emergency_pause` | `sla_breached` is true. |

### M6. Zero-PII Decision Envelopes

A `btv.meter.decision.v1` envelope carries only:

- opaque identifiers: `decision_id`, `policy_id`, `policy_hash` (64 lowercase hex characters, SHA-256 of the canonical policy), `tenant_ref`, `metric_name`;
- integer counters: `current_usage`, `requested_units`, `projected_usage`, `hard_limit`, `remaining_units`;
- `action`, `budget_exceeded`, `sla_breached` and the optional `hitl_signal`;
- `evaluated_at` in UTC;
- `ledger_target`: `source_pillar="host"`, `actor_kind="system"`, `subsystem="btv-meter"`;
- `metadata`: at most 31 scalar keys (string up to 256 characters, integer or boolean), no `float`, and never the key `subsystem`, so the `btv-ledger` limit of 32 keys holds after injection.

An envelope never contains names, e-mail addresses, document numbers or free text.
