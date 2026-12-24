# btv-meter

Build to Value (BTV) pillar 10: integer-exact usage metering, idempotent accounting, quota and budget guardrails, and deterministic UTC rollups.

Standard: `BTV-METER-STD-001` (Draft `0.1.0`), rules M1-M6. See [spec/BTV-METER-STD-001.md](spec/BTV-METER-STD-001.md).

## What it does

- Accepts idempotent usage events with integer quantities and `cost_micros`.
- Aligns events to deterministic UTC windows (`minute`, `hour`, `day`, `month`) and rolls them up without double counting.
- Evaluates quota and budget rules into a closed decision: `allow`, `warn`, `throttle` or `block`.
- Fails closed when a metric is missing from the policy.
- Emits Zero-PII decision envelopes that `btv-ledger` can store, with optional `btv-hitl` signals.

The engine is pure Python. It never connects to a database or a network and never stores counters. A host keeps the counters and applies the decisions.

## What `btv-meter` is NOT

- Not a payment gateway, billing system or invoicing engine.
- Not a replacement for Prometheus, Grafana or any observability stack.
- Not a user of `float` for costs, quotas, thresholds or latencies.
- Not a financial, tax or accounting certification.
- Not a price list: the host converts prices into `cost_micros`.
- Not coupled to other pillars: the bridge to `btv-data@v0.1.0`, `btv-hitl` and `btv-ledger@v0.1.1` is plain JSON.

## Contracts

| Contract | Purpose |
| --- | --- |
| `btv.meter.policy.v1` | Quota, budget and SLA rules keyed by `metric_name`. |
| `btv.meter.usage.v1` | One idempotent usage event. |
| `btv.meter.decision.v1` | Zero-PII decision envelope for `btv-ledger`. |

## Repository layout

- `spec/`: the standard and the host operations checklist.
- `schemas/`, `examples/`, `scripts/`: JSON Schemas, synthetic examples and validators.
- `reference/python/`: pure Python reference implementation and CLI.
- `docs/integration-playbook.md`: how to split `ephemeral` counters from `app_hot` rollups and wire retries, `btv-hitl` and `btv-ledger`.
- `llms.txt` and `AGENTS.md`: guidance for tools and agents.

## Status

The repository is private. Content is 100% synthetic. Stages ship as stacked pull requests up to `v0.1.0`.

## License

Apache-2.0. See `LICENSE`.
