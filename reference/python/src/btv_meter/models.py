"""Pydantic v2 mirror of the btv-meter JSON contracts (BTV-METER-STD-001)."""

import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

OPAQUE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$"
METRIC_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
OKR_PATTERN = r"^[a-z][a-z0-9_.:/-]{0,95}$"
METADATA_MAX_KEYS = 31
METADATA_MAX_KEY_LENGTH = 64
METADATA_MAX_STRING = 256

Unit = Literal[
    "tokens_in",
    "tokens_out",
    "llm_turns",
    "outbound_messages",
    "api_calls",
    "storage_bytes",
    "cost_micros",
    "custom_units",
]
WindowKind = Literal["minute", "hour", "day", "month"]
MetricKind = Literal["efficiency", "effectiveness"]
Action = Literal["allow", "warn", "throttle", "block"]
HitlSignal = Literal["policy_exception", "emergency_pause"]

OpaqueRef = Annotated[str, Field(pattern=OPAQUE_PATTERN)]
MetricName = Annotated[str, Field(pattern=METRIC_PATTERN)]
Count = Annotated[int, Field(strict=True, ge=0)]
Positive = Annotated[int, Field(strict=True, ge=1)]

_TS_RE = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|\+00:00)",
    re.ASCII,
)
_KEY_RE = re.compile(METRIC_PATTERN)


def parse_utc(value: str) -> datetime:
    """Parse an RFC 3339 UTC timestamp (``Z`` or ``+00:00``) as a real calendar instant."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    match = _TS_RE.fullmatch(value)
    if match is None:
        raise ValueError("timestamp must be RFC 3339 UTC")
    year, month, day, hour, minute, second = (int(match.group(i)) for i in range(1, 7))
    fraction = match.group(7)
    micro = int(fraction.ljust(6, "0")) if fraction else 0
    try:
        return datetime(year, month, day, hour, minute, second, micro, tzinfo=UTC)
    except ValueError:
        raise ValueError("timestamp is not a real calendar instant") from None


def format_utc(value: datetime) -> str:
    """Format an aware datetime as RFC 3339 UTC ending in ``Z``."""
    if value.tzinfo is None:
        raise ValueError("datetime must be timezone-aware")
    v = value.astimezone(UTC)
    text = f"{v.year:04d}-{v.month:02d}-{v.day:02d}T{v.hour:02d}:{v.minute:02d}:{v.second:02d}"
    if v.microsecond:
        text += f".{v.microsecond:06d}"
    return text + "Z"


def _check_utc_z(value: str) -> str:
    if not value.endswith("Z"):
        raise ValueError("timestamp must end in Z")
    parse_utc(value)
    return value


def _check_metadata(value: dict[str, str | int | bool]) -> dict[str, str | int | bool]:
    if len(value) > METADATA_MAX_KEYS:
        raise ValueError("metadata allows at most 31 keys")
    for key, item in value.items():
        if len(key) > METADATA_MAX_KEY_LENGTH or _KEY_RE.fullmatch(key) is None:
            raise ValueError("invalid metadata key")
        if key == "subsystem":
            raise ValueError("metadata key subsystem is reserved")
        if isinstance(item, str) and len(item) > METADATA_MAX_STRING:
            raise ValueError("metadata string is too long")
    return value


UtcTimestamp = Annotated[str, AfterValidator(_check_utc_z)]
Metadata = Annotated[dict[str, StrictStr | StrictInt | StrictBool], AfterValidator(_check_metadata)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    @model_validator(mode="before")
    @classmethod
    def _reject_null(cls, data: Any) -> Any:
        if isinstance(data, dict) and any(item is None for item in data.values()):
            raise ValueError("null values are not allowed")
        return data

    def to_json_dict(self) -> dict[str, Any]:
        """Return the JSON-compatible dict of this model without absent optionals."""
        return self.model_dump(mode="json", exclude_none=True)


class PolicyRule(_Model):
    metric_name: MetricName
    unit: Unit
    metric_kind: MetricKind
    okr_ref: Annotated[str, Field(pattern=OKR_PATTERN)] | None = None
    window_kind: WindowKind
    warn_threshold: Positive
    throttle_threshold: Positive
    hard_limit: Positive
    max_cost_micros: Positive | None = None
    sla_max_latency_ms: Positive | None = None

    @model_validator(mode="after")
    def _check_thresholds(self) -> "PolicyRule":
        if not 0 < self.warn_threshold < self.throttle_threshold <= self.hard_limit:
            raise ValueError("thresholds must satisfy 0 < warn < throttle <= hard_limit")
        return self


class Policy(_Model):
    schema_version: Literal["btv.meter.policy.v1"]
    policy_id: OpaqueRef
    rules: Annotated[tuple[PolicyRule, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def _check_unique(self) -> "Policy":
        names = [rule.metric_name for rule in self.rules]
        if len(names) != len(set(names)):
            raise ValueError("metric_name values must be unique")
        return self

    def rule_for(self, metric_name: str) -> PolicyRule | None:
        for rule in self.rules:
            if rule.metric_name == metric_name:
                return rule
        return None

    def policy_hash(self) -> str:
        from btv_meter.canonical import canonical_json, sha256_hex

        return sha256_hex(canonical_json(self.to_json_dict()))


class UsageEvent(_Model):
    schema_version: Literal["btv.meter.usage.v1"]
    tenant_ref: OpaqueRef
    metric_name: MetricName
    unit: Unit
    quantity: Count
    cost_micros: Count
    latency_ms: Count | None = None
    idempotency_key: OpaqueRef
    occurred_at: UtcTimestamp
    metadata: Metadata | None = None


class LedgerTarget(_Model):
    source_pillar: Literal["host"]
    actor_kind: Literal["system"]
    subsystem: Literal["btv-meter"]


class Decision(_Model):
    schema_version: Literal["btv.meter.decision.v1"]
    decision_id: OpaqueRef
    policy_id: OpaqueRef
    policy_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    tenant_ref: OpaqueRef
    metric_name: MetricName
    current_usage: Count
    requested_units: Count
    projected_usage: Count
    hard_limit: Positive
    remaining_units: Count
    action: Action
    budget_exceeded: StrictBool
    sla_breached: StrictBool
    hitl_signal: HitlSignal | None = None
    evaluated_at: UtcTimestamp
    ledger_target: LedgerTarget
    metadata: Metadata | None = None

    @model_validator(mode="after")
    def _check_consistency(self) -> "Decision":
        if self.projected_usage != self.current_usage + self.requested_units:
            raise ValueError("projected_usage must equal current_usage + requested_units")
        if self.remaining_units != max(0, self.hard_limit - self.current_usage):
            raise ValueError("remaining_units must equal max(0, hard_limit - current_usage)")
        over = self.projected_usage > self.hard_limit
        if over and self.action != "block":
            raise ValueError("projected_usage above hard_limit requires action block")
        if self.action == "block" and not over and not self.budget_exceeded:
            raise ValueError("block requires projected_usage above hard_limit or budget_exceeded")
        if self.budget_exceeded and self.action != "block":
            raise ValueError("budget_exceeded requires action block")
        if self.hitl_signal == "policy_exception" and (self.action != "block" or self.sla_breached):
            raise ValueError("policy_exception requires block without sla_breached")
        if self.hitl_signal == "emergency_pause" and not self.sla_breached:
            raise ValueError("emergency_pause requires sla_breached")
        return self


class WindowRollup(_Model):
    tenant_ref: OpaqueRef
    metric_name: MetricName
    window_kind: WindowKind
    window_start: UtcTimestamp
    window_end: UtcTimestamp
    quantity_total: Count
    cost_micros_total: Count
    max_latency_ms: Count
    event_count: Count
    duplicates_ignored: Count
