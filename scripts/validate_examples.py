"""Validate schemas, examples and spec/schema parity for btv-meter."""

from __future__ import annotations

import collections
import datetime as dt
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator

sys.path.insert(0, str(Path(__file__).resolve().parent))

from btv_canon import canonical, sha256_hex  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = {
    "policy": ROOT / "schemas" / "btv.meter.policy.v1.schema.json",
    "usage": ROOT / "schemas" / "btv.meter.usage.v1.schema.json",
    "decision": ROOT / "schemas" / "btv.meter.decision.v1.schema.json",
}
SPEC = ROOT / "spec" / "BTV-METER-STD-001.md"
POLICY_EXAMPLE = ROOT / "examples" / "policy.synthetic_app.json"


def _no_float(text: str):
    raise ValueError("float literal rejected")


def _no_constant(text: str):
    raise ValueError("non-finite constant rejected")


def load(path: Path):
    return json.loads(
        path.read_text(encoding="utf-8"),
        parse_float=_no_float,
        parse_constant=_no_constant,
    )


def walk(node, path="$"):
    if isinstance(node, dict):
        if node.get("type") == "number":
            yield f"{path}: type number is forbidden"
        if "properties" in node and node.get("type") == "object" and node.get("additionalProperties") is not False:
            yield f"{path}: object with properties must set additionalProperties false"
        for key, value in node.items():
            yield from walk(value, f"{path}/{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from walk(value, f"{path}/{index}")


TS_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|\+00:00)$"
)
TS_FIELDS = ("occurred_at", "evaluated_at")


def valid_utc_timestamp(value) -> bool:
    if not isinstance(value, str):
        return False
    match = TS_RE.match(value)
    if not match:
        return False
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    try:
        dt.datetime(year, month, day, hour, minute, second, tzinfo=dt.timezone.utc)
    except ValueError:
        return False
    return True


def semantic(kind: str, doc) -> list[str]:
    errors: list[str] = []
    if kind in ("usage", "decision"):
        for field in TS_FIELDS:
            if field in doc and not valid_utc_timestamp(doc[field]):
                errors.append(f"{field} must be a real RFC 3339 UTC calendar timestamp")
    if kind == "policy":
        names = [rule["metric_name"] for rule in doc["rules"]]
        if len(names) != len(set(names)):
            errors.append("metric_name values must be unique")
        for rule in doc["rules"]:
            if not 0 < rule["warn_threshold"] < rule["throttle_threshold"] <= rule["hard_limit"]:
                errors.append("thresholds must satisfy 0 < warn < throttle <= hard_limit")
    if kind == "decision":
        if doc["projected_usage"] != doc["current_usage"] + doc["requested_units"]:
            errors.append("projected_usage must equal current_usage + requested_units")
        if doc["remaining_units"] != max(0, doc["hard_limit"] - doc["current_usage"]):
            errors.append("remaining_units must equal max(0, hard_limit - current_usage)")
        over = doc["projected_usage"] > doc["hard_limit"]
        if over and doc["action"] != "block":
            errors.append("projected_usage above hard_limit requires action block")
        if doc["action"] == "block" and not over and not doc["budget_exceeded"]:
            errors.append("block requires projected_usage above hard_limit or budget_exceeded")
        if doc["budget_exceeded"] and doc["action"] != "block":
            errors.append("budget_exceeded requires action block")
        signal = doc.get("hitl_signal")
        if signal == "policy_exception" and (doc["action"] != "block" or doc["sla_breached"]):
            errors.append("policy_exception requires block without sla_breached")
        if signal == "emergency_pause" and not doc["sla_breached"]:
            errors.append("emergency_pause requires sla_breached")
        if POLICY_EXAMPLE.exists():
            policy = load(POLICY_EXAMPLE)
            if doc["policy_id"] == policy["policy_id"] and doc["policy_hash"] != sha256_hex(canonical(policy)):
                errors.append("policy_hash differs from the canonical hash of the policy")
    return errors


def section(text: str, heading: str) -> str:
    start = text.index(heading)
    rest = text[start + len(heading):]
    match = re.search(r"^#", rest, re.M)
    return rest[: match.start()] if match else rest


def spec_enum(text: str, heading: str) -> set[str]:
    values = set(re.findall(r"^\| `([A-Za-z0-9_]+)` \|", section(text, heading), re.M))
    if not values:
        raise ValueError(f"no enum rows under {heading}")
    return values


def parity(schemas: dict) -> list[str]:
    errors: list[str] = []
    text = SPEC.read_text(encoding="utf-8")
    rule = schemas["policy"]["$defs"]["rule"]["properties"]
    usage = schemas["usage"]["properties"]
    decision = schemas["decision"]["properties"]
    checks = {
        "M1.1 units": (
            spec_enum(text, "#### M1.1"),
            {"policy.unit": rule["unit"]["enum"], "usage.unit": usage["unit"]["enum"]},
        ),
        "M3.1 window kinds": (spec_enum(text, "#### M3.1"), {"policy.window_kind": rule["window_kind"]["enum"]}),
        "M4.1 actions": (spec_enum(text, "#### M4.1"), {"decision.action": decision["action"]["enum"]}),
        "M5.1 metric kinds": (spec_enum(text, "#### M5.1"), {"policy.metric_kind": rule["metric_kind"]["enum"]}),
        "M5.2 hitl signals": (spec_enum(text, "#### M5.2"), {"decision.hitl_signal": decision["hitl_signal"]["enum"]}),
    }
    for label, (expected, found) in checks.items():
        for name, values in found.items():
            if set(values) != expected:
                errors.append(f"{label} mismatch in {name}: {sorted(set(values) ^ expected)}")
    for name in ("usage", "decision"):
        meta = schemas[name]["$defs"]["metadata"]
        if meta["maxProperties"] != 31:
            errors.append(f"{name} metadata maxProperties must be 31")
        if meta["propertyNames"]["not"]["const"] != "subsystem":
            errors.append(f"{name} metadata must forbid the key subsystem")
    if "cost_micros" not in schemas["usage"]["required"]:
        errors.append("usage cost_micros must be required")
    for name in ("usage", "decision"):
        extra = schemas[name]["$defs"]["metadata"]["additionalProperties"]
        branches = extra.get("oneOf", [])
        if sorted(b.get("type") for b in branches) != ["boolean", "integer", "string"]:
            errors.append(f"{name} metadata values must be oneOf string, integer, boolean")
        if "maxLength" in extra or any("maxLength" in b for b in branches if b.get("type") != "string"):
            errors.append(f"{name} metadata maxLength must be scoped to string")
        if not any(b.get("maxLength") == 256 for b in branches if b.get("type") == "string"):
            errors.append(f"{name} metadata string maxLength must be 256")
    target = decision["ledger_target"]["properties"]
    constants = (target["source_pillar"]["const"], target["actor_kind"]["const"], target["subsystem"]["const"])
    if constants != ("host", "system", "btv-meter"):
        errors.append("ledger_target constants differ from the spec")
    return errors


def main() -> int:
    failures: list[str] = []
    schemas = {name: load(path) for name, path in SCHEMAS.items()}
    for name, schema in schemas.items():
        Draft202012Validator.check_schema(schema)
        failures += [f"{name}: {m}" for m in walk(schema)]
    validators = {n: Draft202012Validator(s) for n, s in schemas.items()}

    valid_ok = 0
    for path in sorted((ROOT / "examples").glob("*.json")):
        kind = path.name.split(".")[0]
        try:
            doc = load(path)
            errs = [e.message for e in validators[kind].iter_errors(doc)]
            errs += semantic(kind, doc) if not errs else []
        except ValueError as exc:
            errs = [str(exc)]
        if errs:
            failures.append(f"valid example rejected: {path.name}: {errs[0]}")
        else:
            valid_ok += 1

    rejected = collections.Counter()
    for path in sorted((ROOT / "examples" / "invalid").glob("*.json")):
        kind = path.name.split(".")[0]
        try:
            doc = load(path)
        except ValueError:
            rejected["loader"] += 1
            continue
        if list(validators[kind].iter_errors(doc)):
            if path.stem.endswith("-semantic"):
                failures.append(f"semantic example failed schema: {path.name}")
            rejected["schema"] += 1
        elif semantic(kind, doc):
            if not path.stem.endswith("-semantic"):
                failures.append(f"schema example only failed semantically: {path.name}")
            rejected["semantic"] += 1
        else:
            failures.append(f"invalid example accepted: {path.name}")

    parity_errors = parity(schemas)
    failures += parity_errors
    print(f"schemas checked: {len(schemas)}")
    print(f"valid examples accepted: {valid_ok}")
    print(
        f"invalid examples rejected: {sum(rejected.values())} "
        f"(schema={rejected['schema']}, semantic={rejected['semantic']}, loader={rejected['loader']})"
    )
    print(f"spec/schema parity: {'OK' if not parity_errors else 'FAIL'}")
    for line in failures:
        print(f"FAIL {line}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
