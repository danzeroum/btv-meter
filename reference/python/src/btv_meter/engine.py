"""Pure, deterministic metering engine: windows, quota decisions and idempotent rollups."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from btv_meter.models import (
    Decision,
    Policy,
    UsageEvent,
    WindowRollup,
    format_utc,
    parse_utc,
)

WINDOW_KINDS = ("minute", "hour", "day", "month")

_Key = tuple[str, str, str]


class MeterError(ValueError):
    """Base error of the engine. Messages never echo input values."""


class MetricNotFoundError(MeterError):
    """Raised when a metric is missing from the policy (fail closed)."""


def _require_int(label: str, value: Any, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{label} must be an integer")
    if value < minimum:
        raise ValueError(f"{label} must be >= {minimum}")
    return value


def _to_utc(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return parse_utc(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            raise ValueError("datetime must be timezone-aware")
        return value.astimezone(UTC)
    raise TypeError("timestamp must be a datetime or an RFC 3339 UTC string")


def _check_window_kind(window_kind: str) -> None:
    if window_kind not in WINDOW_KINDS:
        raise ValueError("unsupported window_kind")


def align_window(occurred_at: datetime | str, window_kind: str) -> tuple[datetime, datetime]:
    """Return the UTC ``(window_start, window_end)`` with ``start <= occurred_at < end``."""
    _check_window_kind(window_kind)
    at = _to_utc(occurred_at)
    if window_kind == "minute":
        start = at.replace(second=0, microsecond=0)
        return start, start + timedelta(minutes=1)
    if window_kind == "hour":
        start = at.replace(minute=0, second=0, microsecond=0)
        return start, start + timedelta(hours=1)
    if window_kind == "day":
        start = at.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, start + timedelta(days=1)
    start = at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = datetime(start.year + 1, 1, 1, tzinfo=UTC)
    else:
        end = datetime(start.year, start.month + 1, 1, tzinfo=UTC)
    return start, end


def evaluate_quota(
    policy: Policy,
    *,
    decision_id: str,
    tenant_ref: str,
    metric_name: str,
    current_usage: int,
    requested_units: int,
    current_cost_micros: int = 0,
    requested_cost_micros: int = 0,
    observed_latency_ms: int | None = None,
    evaluated_at: datetime | str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> Decision:
    """Evaluate one quota request into a closed ``allow|warn|throttle|block`` decision."""
    rule = policy.rule_for(metric_name) if isinstance(metric_name, str) else None
    if rule is None:
        raise MetricNotFoundError("metric is not defined in the policy")
    current = _require_int("current_usage", current_usage)
    requested = _require_int("requested_units", requested_units)
    cost_now = _require_int("current_cost_micros", current_cost_micros)
    cost_req = _require_int("requested_cost_micros", requested_cost_micros)
    latency = None
    if observed_latency_ms is not None:
        latency = _require_int("observed_latency_ms", observed_latency_ms)

    projected = current + requested
    budget_exceeded = (
        rule.max_cost_micros is not None and cost_now + cost_req > rule.max_cost_micros
    )
    sla_breached = (
        rule.sla_max_latency_ms is not None
        and latency is not None
        and latency > rule.sla_max_latency_ms
    )
    if projected > rule.hard_limit or budget_exceeded:
        action = "block"
    elif projected >= rule.throttle_threshold:
        action = "throttle"
    elif projected >= rule.warn_threshold:
        action = "warn"
    else:
        action = "allow"

    at = datetime.now(UTC) if evaluated_at is None else _to_utc(evaluated_at)
    fields: dict[str, Any] = {
        "schema_version": "btv.meter.decision.v1",
        "decision_id": decision_id,
        "policy_id": policy.policy_id,
        "policy_hash": policy.policy_hash(),
        "tenant_ref": tenant_ref,
        "metric_name": metric_name,
        "current_usage": current,
        "requested_units": requested,
        "projected_usage": projected,
        "hard_limit": rule.hard_limit,
        "remaining_units": max(0, rule.hard_limit - current),
        "action": action,
        "budget_exceeded": budget_exceeded,
        "sla_breached": sla_breached,
        "evaluated_at": format_utc(at),
        "ledger_target": {
            "source_pillar": "host",
            "actor_kind": "system",
            "subsystem": "btv-meter",
        },
    }
    if sla_breached:
        fields["hitl_signal"] = "emergency_pause"
    elif action == "block":
        fields["hitl_signal"] = "policy_exception"
    if metadata is not None:
        fields["metadata"] = dict(metadata)
    return Decision.model_validate(fields)


def _event_key(event: UsageEvent) -> _Key:
    return (event.tenant_ref, event.metric_name, event.idempotency_key)


def _coerce(event: UsageEvent | Mapping[str, Any]) -> UsageEvent:
    if isinstance(event, UsageEvent):
        return event
    return UsageEvent.model_validate(event)


def _build_rollups(
    events: Iterable[UsageEvent], duplicates: Mapping[_Key, int], window_kind: str
) -> list[WindowRollup]:
    _check_window_kind(window_kind)
    groups: dict[tuple[str, str, datetime, datetime], list[int]] = {}
    for event in events:
        start, end = align_window(event.occurred_at, window_kind)
        totals = groups.setdefault((event.tenant_ref, event.metric_name, start, end), [0] * 5)
        totals[0] += event.quantity
        totals[1] += event.cost_micros
        totals[2] = max(totals[2], event.latency_ms or 0)
        totals[3] += 1
        totals[4] += duplicates.get(_event_key(event), 0)
    rollups = []
    for (tenant, metric, start, end), totals in sorted(
        groups.items(), key=lambda item: (item[0][0], item[0][1], item[0][2])
    ):
        rollups.append(
            WindowRollup(
                tenant_ref=tenant,
                metric_name=metric,
                window_kind=window_kind,  # type: ignore[arg-type]
                window_start=format_utc(start),
                window_end=format_utc(end),
                quantity_total=totals[0],
                cost_micros_total=totals[1],
                max_latency_ms=totals[2],
                event_count=totals[3],
                duplicates_ignored=totals[4],
            )
        )
    return rollups


def rollup_usage_events(
    events: Iterable[UsageEvent | Mapping[str, Any]], *, window_kind: str
) -> list[WindowRollup]:
    """Deduplicate by ``(tenant_ref, metric_name, idempotency_key)`` and roll up by UTC window.

    The first event seen wins. Later events with the same triple are ignored and counted.
    """
    _check_window_kind(window_kind)
    accepted: dict[_Key, UsageEvent] = {}
    duplicates: dict[_Key, int] = {}
    for raw in events:
        event = _coerce(raw)
        key = _event_key(event)
        if key in accepted:
            duplicates[key] = duplicates.get(key, 0) + 1
        else:
            accepted[key] = event
    return _build_rollups(accepted.values(), duplicates, window_kind)


class InMemoryMeterStore:
    """In-memory reference ``MeterStore``. It honors idempotency and is not persistent."""

    def __init__(self) -> None:
        self._accepted: dict[_Key, UsageEvent] = {}
        self._duplicates: dict[_Key, int] = {}

    @property
    def duplicates_ignored(self) -> int:
        return sum(self._duplicates.values())

    def record(self, event: UsageEvent) -> bool:
        key = _event_key(event)
        if key in self._accepted:
            self._duplicates[key] = self._duplicates.get(key, 0) + 1
            return False
        self._accepted[key] = event
        return True

    def usage_in_window(
        self, tenant_ref: str, metric_name: str, window_kind: str, at: datetime
    ) -> tuple[int, int]:
        start, end = align_window(at, window_kind)
        quantity = 0
        cost = 0
        for event in self._accepted.values():
            if event.tenant_ref != tenant_ref or event.metric_name != metric_name:
                continue
            if start <= parse_utc(event.occurred_at) < end:
                quantity += event.quantity
                cost += event.cost_micros
        return quantity, cost

    def rollup(self, window_kind: str) -> list[WindowRollup]:
        return _build_rollups(self._accepted.values(), self._duplicates, window_kind)


class InMemoryDecisionSink:
    """In-memory reference ``DecisionSink`` that keeps emitted decisions in order."""

    def __init__(self) -> None:
        self.decisions: list[Decision] = []

    def emit(self, decision: Decision) -> None:
        self.decisions.append(decision)
