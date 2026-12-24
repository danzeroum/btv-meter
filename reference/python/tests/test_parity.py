"""Parity between the JSON Schemas, the examples and the Pydantic models."""

import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from btv_meter import Decision, Policy, UsageEvent, loads_strict

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "examples"
INVALID = EXAMPLES / "invalid"
MODELS = {"policy": Policy, "usage": UsageEvent, "decision": Decision}
SCHEMAS = {
    name: json.loads(
        (ROOT / "schemas" / f"btv.meter.{name}.v1.schema.json").read_text(encoding="utf-8")
    )
    for name in MODELS
}
VALID = sorted(EXAMPLES.glob("*.json"))
REJECTED = sorted(INVALID.glob("*.json"))


def _kind(path: Path) -> str:
    return path.name.split(".")[0]


def _schema_errors(kind: str, doc) -> list:
    return list(Draft202012Validator(SCHEMAS[kind]).iter_errors(doc))


def test_example_sets_are_not_empty() -> None:
    assert len(VALID) == 8
    assert len(REJECTED) == 15


@pytest.mark.parametrize("path", VALID, ids=lambda p: p.name)
def test_valid_example_matches_schema_and_model(path: Path) -> None:
    kind = _kind(path)
    doc = loads_strict(path.read_text(encoding="utf-8"))
    assert _schema_errors(kind, doc) == []
    assert MODELS[kind].model_validate(doc).to_json_dict() == doc


@pytest.mark.parametrize("path", REJECTED, ids=lambda p: p.name)
def test_invalid_example_is_rejected(path: Path) -> None:
    kind = _kind(path)
    text = path.read_text(encoding="utf-8")
    if "float" in path.name:
        with pytest.raises(ValueError):
            loads_strict(text)
        return
    doc = loads_strict(text)
    if path.stem.endswith("-semantic"):
        assert _schema_errors(kind, doc) == []
    else:
        assert _schema_errors(kind, doc) != []
    with pytest.raises(ValidationError):
        MODELS[kind].model_validate(doc)


@pytest.mark.parametrize(
    "name",
    [
        "usage.missing_cost_micros.json",
        "usage.metadata_long_string.json",
        "usage.metadata_float.json",
        "usage.impossible_date-semantic.json",
    ],
)
def test_stage2_fix_examples_exist(name: str) -> None:
    assert (INVALID / name).is_file()


def test_impossible_date_passes_schema_but_fails_model() -> None:
    doc = loads_strict((INVALID / "usage.impossible_date-semantic.json").read_text("utf-8"))
    assert doc["occurred_at"] == "2026-02-30T00:00:00Z"
    assert _schema_errors("usage", doc) == []
    with pytest.raises(ValidationError):
        UsageEvent.model_validate(doc)


def test_usage_schema_requires_cost_micros() -> None:
    assert "cost_micros" in SCHEMAS["usage"]["required"]


@pytest.mark.parametrize("name", ["usage", "decision"])
def test_metadata_max_length_is_scoped_to_strings(name: str) -> None:
    meta = SCHEMAS[name]["$defs"]["metadata"]
    extra = meta["additionalProperties"]
    assert "maxLength" not in extra
    branches = {branch["type"]: branch for branch in extra["oneOf"]}
    assert set(branches) == {"string", "integer", "boolean"}
    assert branches["string"]["maxLength"] == 256
    assert "maxLength" not in branches["integer"]
    assert "maxLength" not in branches["boolean"]
    assert meta["maxProperties"] == 31
    assert meta["propertyNames"]["maxLength"] == 64
    assert meta["propertyNames"]["not"] == {"const": "subsystem"}


def test_decision_policy_hash_matches_policy_example() -> None:
    policy = Policy.model_validate(
        loads_strict((EXAMPLES / "policy.synthetic_app.json").read_text(encoding="utf-8"))
    )
    for path in EXAMPLES.glob("decision.*.json"):
        doc = loads_strict(path.read_text(encoding="utf-8"))
        assert doc["policy_hash"] == policy.policy_hash()


def _usage(**over):
    doc = {
        "schema_version": "btv.meter.usage.v1",
        "tenant_ref": "tenant.alpha",
        "metric_name": "tokens_in",
        "unit": "tokens_in",
        "quantity": 1,
        "cost_micros": 0,
        "idempotency_key": "evt.1",
        "occurred_at": "2026-12-24T12:00:00Z",
    }
    doc.update(over)
    return doc


@pytest.mark.parametrize(
    "over",
    [
        {"quantity": True},
        {"quantity": 1.0},
        {"cost_micros": 1.5},
        {"cost_micros": False},
        {"latency_ms": True},
        {"quantity": -1},
        {"occurred_at": "2026-04-31T00:00:00Z"},
        {"occurred_at": "2026-12-24T12:00:00+00:00"},
        {"occurred_at": "2026-12-24T12:00:00-03:00"},
        {"metadata": {"ratio": 1.5}},
        {"metadata": {"flag": None}},
        {"metadata": {"note": "x" * 257}},
    ],
)
def test_usage_model_rejects(over: dict) -> None:
    with pytest.raises(ValidationError):
        UsageEvent.model_validate(_usage(**over))


def test_usage_model_accepts_boundaries() -> None:
    event = UsageEvent.model_validate(
        _usage(
            occurred_at="2028-02-29T23:59:59.999999Z",
            metadata={"note": "x" * 256, "count": 3, "flag": True},
        )
    )
    assert event.metadata is not None and event.metadata["flag"] is True


def test_usage_model_metadata_key_limit() -> None:
    ok = {f"k{i:02d}": i for i in range(31)}
    UsageEvent.model_validate(_usage(metadata=ok))
    with pytest.raises(ValidationError):
        UsageEvent.model_validate(_usage(metadata={**ok, "k31": 31}))
