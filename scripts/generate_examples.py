"""Generate the synthetic examples of btv-meter."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from btv_canon import canonical, sha256_hex  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
INVALID = EXAMPLES / "invalid"

POLICY = {
    "schema_version": "btv.meter.policy.v1",
    "policy_id": "policy.synthetic_app",
    "rules": [
        {
            "metric_name": "tokens_in",
            "unit": "tokens_in",
            "metric_kind": "efficiency",
            "okr_ref": "okr.synthetic.cost_per_answer",
            "window_kind": "day",
            "warn_threshold": 800000,
            "throttle_threshold": 900000,
            "hard_limit": 1000000,
            "max_cost_micros": 5000000,
            "sla_max_latency_ms": 2000,
        },
        {
            "metric_name": "outbound_messages",
            "unit": "outbound_messages",
            "metric_kind": "effectiveness",
            "okr_ref": "okr.synthetic.reply_rate",
            "window_kind": "hour",
            "warn_threshold": 50,
            "throttle_threshold": 80,
            "hard_limit": 100,
        },
        {
            "metric_name": "cost_micros",
            "unit": "cost_micros",
            "metric_kind": "efficiency",
            "window_kind": "month",
            "warn_threshold": 8000000,
            "throttle_threshold": 9000000,
            "hard_limit": 10000000,
            "max_cost_micros": 10000000,
        },
    ],
}
POLICY_HASH = sha256_hex(canonical(POLICY))
TENANT = "tenant.alpha"
LEDGER_TARGET = {"source_pillar": "host", "actor_kind": "system", "subsystem": "btv-meter"}


def dump(doc) -> str:
    return json.dumps(doc, indent=2) + "\n"


def usage(**over):
    doc = {
        "schema_version": "btv.meter.usage.v1",
        "tenant_ref": TENANT,
        "metric_name": "outbound_messages",
        "unit": "outbound_messages",
        "quantity": 1,
        "cost_micros": 0,
        "idempotency_key": "evt.0002",
        "occurred_at": "2026-12-24T12:01:10.250000Z",
    }
    doc.update(over)
    return doc


def without(doc, key):
    doc = dict(doc)
    del doc[key]
    return doc


def mini_policy(warn=50, throttle=80, hard=100):
    return {
        "schema_version": "btv.meter.policy.v1",
        "policy_id": "policy.mini",
        "rules": [
            {
                "metric_name": "outbound_messages",
                "unit": "outbound_messages",
                "metric_kind": "effectiveness",
                "window_kind": "hour",
                "warn_threshold": warn,
                "throttle_threshold": throttle,
                "hard_limit": hard,
            }
        ],
    }


def decision(number, current, requested, action, hitl=None, **over):
    hard = 100
    doc = {
        "schema_version": "btv.meter.decision.v1",
        "decision_id": f"decision.{number:04d}",
        "policy_id": POLICY["policy_id"],
        "policy_hash": POLICY_HASH,
        "tenant_ref": TENANT,
        "metric_name": "outbound_messages",
        "current_usage": current,
        "requested_units": requested,
        "projected_usage": current + requested,
        "hard_limit": hard,
        "remaining_units": max(0, hard - current),
        "action": action,
        "budget_exceeded": False,
        "sla_breached": False,
        "evaluated_at": "2026-12-24T12:00:00Z",
        "ledger_target": dict(LEDGER_TARGET),
        "metadata": {"window_kind": "hour", "rule_count": 3},
    }
    if hitl:
        doc["hitl_signal"] = hitl
    doc.update(over)
    return doc


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def raw_replace(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise SystemExit(f"expected exactly one {old!r}")
    return text.replace(old, new)


def main() -> int:
    valid = {
        "policy.synthetic_app.json": POLICY,
        "usage.tokens_in.json": usage(
            metric_name="tokens_in",
            unit="tokens_in",
            quantity=1200,
            cost_micros=1800,
            latency_ms=850,
            idempotency_key="evt.0001",
            occurred_at="2026-12-24T12:00:03Z",
        ),
        "usage.outbound_messages.json": usage(),
        "usage.cost_micros.json": usage(
            metric_name="cost_micros",
            unit="cost_micros",
            quantity=2500000,
            cost_micros=2500000,
            idempotency_key="evt.0003",
            occurred_at="2026-12-24T12:02:00Z",
            metadata={"source": "batch_job", "attempt": 1},
        ),
        "decision.allow.json": decision(1, 10, 5, "allow"),
        "decision.warn.json": decision(2, 55, 5, "warn"),
        "decision.throttle.json": decision(3, 80, 5, "throttle"),
        "decision.block.json": decision(4, 98, 5, "block", hitl="policy_exception"),
    }
    for name, doc in valid.items():
        write(EXAMPLES / name, dump(doc))

    invalid = {
        "policy.warn_ge_throttle-semantic.json": mini_policy(warn=80, throttle=80, hard=100),
        "policy.throttle_gt_hard-semantic.json": mini_policy(warn=50, throttle=120, hard=100),
        "usage.empty_idempotency_key.json": usage(idempotency_key=""),
        "usage.metadata_subsystem.json": usage(metadata={"subsystem": "x"}),
        "usage.metadata_32_keys.json": usage(metadata={f"k{i:02d}": i for i in range(1, 33)}),
        "usage.naive_timestamp.json": usage(occurred_at="2026-12-24T12:00:00"),
        "usage.quantity_bool.json": usage(quantity=True),
        "usage.missing_cost_micros.json": without(usage(), "cost_micros"),
        "usage.metadata_long_string.json": usage(metadata={"note": "x" * 257}),
        "usage.impossible_date-semantic.json": usage(occurred_at="2026-02-30T00:00:00Z"),
        "decision.projected_mismatch-semantic.json": decision(5, 10, 5, "allow", projected_usage=16),
        "decision.extra_property.json": decision(6, 10, 5, "allow", surprise=1),
    }
    for name, doc in invalid.items():
        write(INVALID / name, dump(doc))

    write(
        INVALID / "policy.float_hard_limit.json",
        raw_replace(dump(mini_policy()), '"hard_limit": 100', '"hard_limit": 100.0'),
    )
    write(
        INVALID / "usage.metadata_float.json",
        raw_replace(dump(usage(metadata={"ratio": 1})), '"ratio": 1', '"ratio": 1.5'),
    )
    write(
        INVALID / "usage.float_cost_micros.json",
        raw_replace(dump(usage(cost_micros=1500)), '"cost_micros": 1500', '"cost_micros": 1.5'),
    )
    print(f"wrote {len(valid)} valid and {len(invalid) + 3} invalid examples")
    return 0


if __name__ == "__main__":
    sys.exit(main())
