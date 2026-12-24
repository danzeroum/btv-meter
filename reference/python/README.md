# btv-meter (Python reference)

Pure Python reference implementation of `BTV-METER-STD-001` (pillar 10 of Build to Value). Version `0.1.0`.

- Runtime dependency: `pydantic>=2,<3` only.
- Integer-exact quantities, thresholds, `cost_micros` and `latency_ms`. `float` is rejected and `bool` is never an `int`.
- Deterministic UTC windows (`minute`, `hour`, `day`, `month`), idempotent rollups and closed quota decisions (`allow`, `warn`, `throttle`, `block`).
- No database, no network and no stored counters. The host keeps the counters.

## Install

```bash
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/btv-meter --version
```

For development use `pip install -e ".[dev]"`.

## CLI

```bash
btv-meter validate-policy --policy ../../examples/policy.synthetic_app.json --json

btv-meter evaluate --policy ../../examples/policy.synthetic_app.json \
  --decision-id decision.0001 --tenant-ref tenant.alpha \
  --metric outbound_messages --current 98 --requested 5 --json

btv-meter rollup --events events.json --window hour --json
```

`evaluate` exits `0` for `allow` and `warn`, `1` for `throttle` and `block`, and `2` on any error. Error messages never echo input values.

## Library

```python
from btv_meter import Policy, evaluate_quota, loads_strict

policy = Policy.model_validate(loads_strict(policy_json_text))
decision = evaluate_quota(
    policy,
    decision_id="decision.0001",
    tenant_ref="tenant.alpha",
    metric_name="outbound_messages",
    current_usage=10,
    requested_units=5,
    evaluated_at="2026-12-24T12:00:00Z",
)
```

See `docs/integration-playbook.md` at the repository root for the `ephemeral` and `app_hot` split, retries, `btv-hitl` and `btv-ledger`.
