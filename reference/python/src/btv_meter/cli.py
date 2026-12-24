"""Command line interface: validate-policy, evaluate and rollup."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, NoReturn

from pydantic import ValidationError

from btv_meter import __version__
from btv_meter.canonical import loads_strict
from btv_meter.engine import evaluate_quota, rollup_usage_events
from btv_meter.models import Decision, Policy, PolicyRule, UsageEvent

EXIT_OK = 0
EXIT_DENY = 1
EXIT_ERROR = 2

_UINT_RE = re.compile(r"[0-9]{1,18}")
_KNOWN_FIELDS = set().union(
    *(model.model_fields.keys() for model in (Policy, PolicyRule, UsageEvent, Decision))
)


class _CliError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(EXIT_ERROR, "btv-meter: error: invalid or missing arguments\n")


def _uint(text: str) -> int:
    if _UINT_RE.fullmatch(text) is None:
        raise argparse.ArgumentTypeError("expected a non-negative integer")
    return int(text)


def _read_text(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise _CliError("cannot read input file") from None


def _parse_json(text: str) -> Any:
    try:
        return loads_strict(text)
    except ValueError:
        raise _CliError("input is not valid JSON without float literals") from None


def _read_events(path: str) -> list[Any]:
    text = _read_text(path)
    if path.endswith(".jsonl"):
        return [_parse_json(line) for line in text.splitlines() if line.strip()]
    data = _parse_json(text)
    if not isinstance(data, list):
        raise _CliError("events file must hold a JSON array")
    return data


def _loc(loc: Sequence[Any]) -> str:
    parts = [str(p) if isinstance(p, int) or p in _KNOWN_FIELDS else "?" for p in loc]
    return ".".join(parts) or "input"


def _describe(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        places = sorted({_loc(err["loc"]) for err in exc.errors()})
        return "invalid input at: " + ", ".join(places[:10])
    if isinstance(exc, (_CliError, TypeError, ValueError)):
        return str(exc)
    return "unexpected error"


def _dump(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _load_policy(path: str) -> Policy:
    return Policy.model_validate(_parse_json(_read_text(path)))


def _cmd_validate_policy(args: argparse.Namespace) -> int:
    policy = _load_policy(args.policy)
    payload = {
        "valid": True,
        "policy_id": policy.policy_id,
        "policy_hash": policy.policy_hash(),
        "rules": len(policy.rules),
    }
    if args.json:
        print(_dump(payload))
    else:
        print(
            f"ok policy_id={payload['policy_id']} rules={payload['rules']} "
            f"policy_hash={payload['policy_hash']}"
        )
    return EXIT_OK


def _cmd_evaluate(args: argparse.Namespace) -> int:
    policy = _load_policy(args.policy)
    decision = evaluate_quota(
        policy,
        decision_id=args.decision_id,
        tenant_ref=args.tenant_ref,
        metric_name=args.metric,
        current_usage=args.current,
        requested_units=args.requested,
        current_cost_micros=args.current_cost_micros,
        requested_cost_micros=args.requested_cost_micros,
        observed_latency_ms=args.latency_ms,
        evaluated_at=args.as_of,
    )
    if args.json:
        print(_dump(decision.to_json_dict()))
    else:
        print(
            f"action={decision.action} projected_usage={decision.projected_usage} "
            f"remaining_units={decision.remaining_units} "
            f"budget_exceeded={str(decision.budget_exceeded).lower()} "
            f"sla_breached={str(decision.sla_breached).lower()} "
            f"hitl_signal={decision.hitl_signal or 'none'}"
        )
    return EXIT_OK if decision.action in ("allow", "warn") else EXIT_DENY


def _cmd_rollup(args: argparse.Namespace) -> int:
    rollups = rollup_usage_events(_read_events(args.events), window_kind=args.window)
    if args.json:
        print(_dump([item.to_json_dict() for item in rollups]))
    else:
        for item in rollups:
            print(
                f"{item.tenant_ref} {item.metric_name} {item.window_start} "
                f"quantity={item.quantity_total} cost_micros={item.cost_micros_total} "
                f"max_latency_ms={item.max_latency_ms} events={item.event_count} "
                f"duplicates_ignored={item.duplicates_ignored}"
            )
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="btv-meter",
        allow_abbrev=False,
        description="Integer-exact usage metering (BTV-METER-STD-001).",
    )
    parser.add_argument("--version", action="version", version=f"btv-meter {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    validate = sub.add_parser("validate-policy", allow_abbrev=False)
    validate.add_argument("--policy", required=True)
    validate.add_argument("--json", action="store_true")
    validate.set_defaults(func=_cmd_validate_policy)

    evaluate = sub.add_parser("evaluate", allow_abbrev=False)
    evaluate.add_argument("--policy", required=True)
    evaluate.add_argument("--decision-id", required=True)
    evaluate.add_argument("--tenant-ref", required=True)
    evaluate.add_argument("--metric", required=True)
    evaluate.add_argument("--current", required=True, type=_uint)
    evaluate.add_argument("--requested", required=True, type=_uint)
    evaluate.add_argument("--current-cost-micros", type=_uint, default=0)
    evaluate.add_argument("--requested-cost-micros", type=_uint, default=0)
    evaluate.add_argument("--latency-ms", type=_uint, default=None)
    evaluate.add_argument("--as-of", default=None)
    evaluate.add_argument("--json", action="store_true")
    evaluate.set_defaults(func=_cmd_evaluate)

    rollup = sub.add_parser("rollup", allow_abbrev=False)
    rollup.add_argument("--events", required=True)
    rollup.add_argument("--window", required=True, choices=["minute", "hour", "day", "month"])
    rollup.add_argument("--json", action="store_true")
    rollup.set_defaults(func=_cmd_rollup)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"btv-meter: error: {_describe(exc)}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
