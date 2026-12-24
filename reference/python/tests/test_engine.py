"""Engine tests: windows, decisions, rollups and the in-memory store."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from btv_meter import (
    DecisionSink,
    InMemoryDecisionSink,
    InMemoryMeterStore,
    MeterError,
    MeterStore,
    MetricNotFoundError,
    Policy,
    UsageEvent,
    align_window,
    evaluate_quota,
    rollup_usage_events,
)

AT = "2026-12-24T12:00:00Z"


@pytest.fixture
def policy() -> Policy:
    return Policy.model_validate(
        {
            "schema_version": "btv.meter.policy.v1",
            "policy_id": "policy.test",
            "rules": [
                {
                    "metric_name": "outbound_messages",
                    "unit": "outbound_messages",
                    "metric_kind": "effectiveness",
                    "window_kind": "hour",
                    "warn_threshold": 50,
                    "throttle_threshold": 80,
                    "hard_limit": 100,
                    "max_cost_micros": 1000,
                    "sla_max_latency_ms": 200,
                }
            ],
        }
    )


def _evaluate(policy: Policy, current: int, requested: int, **kw):
    return evaluate_quota(
        policy,
        decision_id="decision.1",
        tenant_ref="tenant.alpha",
        metric_name="outbound_messages",
        current_usage=current,
        requested_units=requested,
        evaluated_at=AT,
        **kw,
    )


def _at(policy: Policy, stamp):
    return evaluate_quota(
        policy,
        decision_id="decision.1",
        tenant_ref="tenant.alpha",
        metric_name="outbound_messages",
        current_usage=1,
        requested_units=1,
        evaluated_at=stamp,
    )


def _utc(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=UTC)


@pytest.mark.parametrize(
    ("current", "requested", "action"),
    [
        (10, 5, "allow"),
        (44, 5, "allow"),
        (45, 5, "warn"),
        (74, 5, "warn"),
        (75, 5, "throttle"),
        (96, 4, "throttle"),
        (98, 3, "block"),
        (100, 1, "block"),
    ],
)
def test_actions(policy: Policy, current: int, requested: int, action: str) -> None:
    decision = _evaluate(policy, current, requested)
    assert decision.action == action
    assert decision.projected_usage == current + requested
    assert decision.remaining_units == max(0, 100 - current)
    assert decision.policy_hash == policy.policy_hash()
    assert decision.ledger_target.subsystem == "btv-meter"
    assert decision.evaluated_at == AT


def test_block_by_hard_limit_signals_policy_exception(policy: Policy) -> None:
    decision = _evaluate(policy, 98, 5)
    assert decision.action == "block"
    assert decision.hitl_signal == "policy_exception"
    assert decision.budget_exceeded is False


def test_no_hitl_signal_for_non_block(policy: Policy) -> None:
    assert _evaluate(policy, 10, 5).hitl_signal is None
    assert _evaluate(policy, 80, 1).hitl_signal is None


def test_max_cost_micros_forces_block(policy: Policy) -> None:
    decision = _evaluate(policy, 1, 1, current_cost_micros=900, requested_cost_micros=101)
    assert decision.action == "block"
    assert decision.budget_exceeded is True
    assert decision.hitl_signal == "policy_exception"


def test_max_cost_micros_boundary_is_allowed(policy: Policy) -> None:
    decision = _evaluate(policy, 1, 1, current_cost_micros=900, requested_cost_micros=100)
    assert decision.budget_exceeded is False
    assert decision.action == "allow"


def test_sla_breach_signals_emergency_pause(policy: Policy) -> None:
    decision = _evaluate(policy, 1, 1, observed_latency_ms=201)
    assert decision.sla_breached is True
    assert decision.action == "allow"
    assert decision.hitl_signal == "emergency_pause"


def test_sla_boundary_is_not_a_breach(policy: Policy) -> None:
    decision = _evaluate(policy, 1, 1, observed_latency_ms=200)
    assert decision.sla_breached is False
    assert decision.hitl_signal is None


def test_sla_breach_wins_over_policy_exception(policy: Policy) -> None:
    decision = _evaluate(policy, 99, 5, observed_latency_ms=500)
    assert decision.action == "block"
    assert decision.hitl_signal == "emergency_pause"


def test_unknown_metric_fails_closed(policy: Policy) -> None:
    with pytest.raises(MetricNotFoundError) as info:
        evaluate_quota(
            policy,
            decision_id="decision.1",
            tenant_ref="tenant.alpha",
            metric_name="missing_metric",
            current_usage=0,
            requested_units=1,
            evaluated_at=AT,
        )
    assert isinstance(info.value, MeterError)
    assert "missing_metric" not in str(info.value)


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"current": 1, "requested": 1.0}, TypeError),
        ({"current": 1, "requested": True}, TypeError),
        ({"current": 2.5, "requested": 1}, TypeError),
        ({"current": -1, "requested": 1}, ValueError),
        ({"current": 1, "requested": 1, "current_cost_micros": 1.5}, TypeError),
        ({"current": 1, "requested": 1, "requested_cost_micros": False}, TypeError),
        ({"current": 1, "requested": 1, "observed_latency_ms": 1.0}, TypeError),
    ],
)
def test_float_bool_and_negative_inputs_are_rejected(
    policy: Policy, kwargs: dict, error: type[Exception]
) -> None:
    kwargs = dict(kwargs)
    current = kwargs.pop("current")
    requested = kwargs.pop("requested")
    with pytest.raises(error):
        _evaluate(policy, current, requested, **kwargs)


@pytest.mark.parametrize("stamp", ["2026-02-30T00:00:00Z", "2026-04-31T00:00:00Z"])
def test_impossible_dates_are_rejected(policy: Policy, stamp: str) -> None:
    with pytest.raises(ValueError):
        _at(policy, stamp)


def test_evaluated_at_accepts_explicit_utc_offset_and_aware_datetime(policy: Policy) -> None:
    local = datetime(2026, 12, 24, 9, 0, tzinfo=timezone(timedelta(hours=-3)))
    values = [
        _at(policy, AT).evaluated_at,
        _at(policy, "2026-12-24T12:00:00+00:00").evaluated_at,
        _at(policy, local).evaluated_at,
    ]
    assert values == [AT, AT, AT]


@pytest.mark.parametrize(
    "stamp",
    [datetime(2026, 12, 24, 12, 0), "2026-12-24T12:00:00", "2026-12-24T12:00:00-03:00"],
)
def test_naive_and_offset_timestamps_are_rejected(policy: Policy, stamp) -> None:
    with pytest.raises(ValueError):
        _at(policy, stamp)


def test_metadata_rules_are_enforced(policy: Policy) -> None:
    meta = {"window_kind": "hour", "rule_count": 1, "flag": True}
    assert _evaluate(policy, 1, 1, metadata=meta).metadata == meta
    for bad in ({"subsystem": "x"}, {"ratio": 1.5}, {"note": "x" * 257}):
        with pytest.raises(ValidationError):
            _evaluate(policy, 1, 1, metadata=bad)


def test_invalid_reference_is_rejected(policy: Policy) -> None:
    with pytest.raises(ValidationError):
        evaluate_quota(
            policy,
            decision_id="bad id with spaces",
            tenant_ref="tenant.alpha",
            metric_name="outbound_messages",
            current_usage=0,
            requested_units=1,
            evaluated_at=AT,
        )


def _rule_doc(warn, throttle, hard) -> dict:
    return {
        "schema_version": "btv.meter.policy.v1",
        "policy_id": "policy.bad",
        "rules": [
            {
                "metric_name": "m",
                "unit": "api_calls",
                "metric_kind": "efficiency",
                "window_kind": "day",
                "warn_threshold": warn,
                "throttle_threshold": throttle,
                "hard_limit": hard,
            }
        ],
    }


def test_policy_invariants_are_enforced() -> None:
    Policy.model_validate(_rule_doc(1, 2, 2))
    for args in ((2, 2, 3), (1, 5, 4), (0, 2, 3), (1.0, 2, 3), (True, 2, 3)):
        with pytest.raises(ValidationError):
            Policy.model_validate(_rule_doc(*args))


@pytest.mark.parametrize(
    ("stamp", "kind", "start", "end"),
    [
        (
            "2026-12-24T12:34:56.789Z",
            "minute",
            _utc(2026, 12, 24, 12, 34),
            _utc(2026, 12, 24, 12, 35),
        ),
        ("2026-12-24T12:59:59Z", "minute", _utc(2026, 12, 24, 12, 59), _utc(2026, 12, 24, 13, 0)),
        ("2026-12-24T12:34:56Z", "hour", _utc(2026, 12, 24, 12), _utc(2026, 12, 24, 13)),
        ("2026-12-24T23:59:59Z", "hour", _utc(2026, 12, 24, 23), _utc(2026, 12, 25)),
        ("2026-12-24T12:34:56Z", "day", _utc(2026, 12, 24), _utc(2026, 12, 25)),
        ("2026-12-31T23:59:59Z", "day", _utc(2026, 12, 31), _utc(2027, 1, 1)),
        ("2026-12-31T23:59:59Z", "month", _utc(2026, 12, 1), _utc(2027, 1, 1)),
        ("2026-01-31T23:59:59Z", "month", _utc(2026, 1, 1), _utc(2026, 2, 1)),
        ("2026-02-28T23:59:59Z", "month", _utc(2026, 2, 1), _utc(2026, 3, 1)),
        ("2026-02-28T23:59:59Z", "day", _utc(2026, 2, 28), _utc(2026, 3, 1)),
        ("2028-02-29T23:59:59.999999Z", "day", _utc(2028, 2, 29), _utc(2028, 3, 1)),
        ("2028-02-29T23:59:59.999999Z", "month", _utc(2028, 2, 1), _utc(2028, 3, 1)),
        ("2028-03-01T00:00:00Z", "month", _utc(2028, 3, 1), _utc(2028, 4, 1)),
    ],
)
def test_align_window(stamp: str, kind: str, start: datetime, end: datetime) -> None:
    assert align_window(stamp, kind) == (start, end)


def test_align_window_converts_aware_datetimes_to_utc() -> None:
    local = datetime(2026, 12, 24, 23, 0, tzinfo=timezone(timedelta(hours=-3)))
    assert align_window(local, "day") == (_utc(2026, 12, 25), _utc(2026, 12, 26))


def test_align_window_contains_the_event() -> None:
    at = datetime(2026, 12, 24, 12, 0, 0, 1, tzinfo=UTC)
    for kind in ("minute", "hour", "day", "month"):
        start, end = align_window(at, kind)
        assert start <= at < end


def test_align_window_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        align_window(datetime(2026, 12, 24), "day")
    with pytest.raises(ValueError):
        align_window(AT, "week")
    with pytest.raises(ValueError):
        align_window("2026-02-30T00:00:00Z", "day")


def _event(key, qty, cost=0, at=AT, latency=None, tenant="tenant.alpha", metric="tokens_in"):
    doc = {
        "schema_version": "btv.meter.usage.v1",
        "tenant_ref": tenant,
        "metric_name": metric,
        "unit": "tokens_in",
        "quantity": qty,
        "cost_micros": cost,
        "idempotency_key": key,
        "occurred_at": at,
    }
    if latency is not None:
        doc["latency_ms"] = latency
    return UsageEvent.model_validate(doc)


def test_rollup_deduplicates_first_event_wins() -> None:
    events = [
        _event("a", 10, 5, latency=30),
        _event("a", 999, 999, latency=999),
        _event("b", 20, 7, at="2026-12-24T12:59:59Z", latency=80),
        _event("a", 1, 1),
    ]
    (rollup,) = rollup_usage_events(events, window_kind="hour")
    assert rollup.quantity_total == 30
    assert rollup.cost_micros_total == 12
    assert rollup.max_latency_ms == 80
    assert rollup.event_count == 2
    assert rollup.duplicates_ignored == 2
    assert rollup.window_start == "2026-12-24T12:00:00Z"
    assert rollup.window_end == "2026-12-24T13:00:00Z"


def test_rollup_counts_duplicate_in_the_window_of_the_first_event() -> None:
    events = [
        _event("a", 1, at="2026-12-24T12:00:00Z"),
        _event("a", 1, at="2026-12-24T13:30:00Z"),
    ]
    (rollup,) = rollup_usage_events(events, window_kind="hour")
    assert (rollup.event_count, rollup.duplicates_ignored) == (1, 1)


def test_rollup_dedup_is_scoped_by_tenant_and_metric() -> None:
    events = [
        _event("a", 1),
        _event("a", 1, tenant="tenant.beta"),
        _event("a", 1, metric="api_calls"),
    ]
    rollups = rollup_usage_events(events, window_kind="day")
    assert sum(r.event_count for r in rollups) == 3
    assert sum(r.duplicates_ignored for r in rollups) == 0


def test_rollup_order_is_deterministic() -> None:
    events = [
        _event("a", 1, tenant="tenant.beta", at="2026-12-24T10:00:00Z"),
        _event("b", 1, at="2026-12-24T12:00:00Z", metric="tokens_in"),
        _event("c", 1, at="2026-12-24T09:00:00Z", metric="tokens_in"),
        _event("d", 1, at="2026-12-24T09:00:00Z", metric="api_calls"),
    ]
    forward = rollup_usage_events(events, window_kind="hour")
    backward = rollup_usage_events(list(reversed(events)), window_kind="hour")
    keys = [(r.tenant_ref, r.metric_name, r.window_start) for r in forward]
    assert keys == sorted(keys)
    assert keys[0] == ("tenant.alpha", "api_calls", "2026-12-24T09:00:00Z")
    assert [r.model_dump() for r in forward] == [r.model_dump() for r in backward]


def test_rollup_sums_are_exact_for_large_integers() -> None:
    events = [_event("a", 10**18, 10**18 + 1), _event("b", 10**18 + 2, 2)]
    (rollup,) = rollup_usage_events(events, window_kind="day")
    assert rollup.quantity_total == 2 * 10**18 + 2
    assert rollup.cost_micros_total == 10**18 + 3
    assert type(rollup.max_latency_ms) is int


def test_rollup_month_boundary_splits_windows() -> None:
    events = [
        _event("a", 1, at="2026-12-31T23:59:59Z"),
        _event("b", 1, at="2027-01-01T00:00:00Z"),
    ]
    rollups = rollup_usage_events(events, window_kind="month")
    assert [r.window_start for r in rollups] == ["2026-12-01T00:00:00Z", "2027-01-01T00:00:00Z"]


def test_rollup_accepts_mappings_and_validates_window() -> None:
    doc = _event("a", 1).to_json_dict()
    assert rollup_usage_events([doc], window_kind="minute")[0].quantity_total == 1
    assert rollup_usage_events([], window_kind="day") == []
    with pytest.raises(ValueError):
        rollup_usage_events([], window_kind="week")
    with pytest.raises(ValidationError):
        rollup_usage_events([{**doc, "cost_micros": 1.5}], window_kind="day")


def test_in_memory_store_respects_idempotency() -> None:
    store = InMemoryMeterStore()
    assert isinstance(store, MeterStore)
    assert store.record(_event("a", 10, 4)) is True
    assert store.record(_event("a", 500, 500)) is False
    assert store.record(_event("b", 5, 1, at="2026-12-24T13:00:00Z")) is True
    assert store.duplicates_ignored == 1
    hour = _utc(2026, 12, 24, 12, 30)
    day = _utc(2026, 12, 24, 1)
    assert store.usage_in_window("tenant.alpha", "tokens_in", "hour", hour) == (10, 4)
    assert store.usage_in_window("tenant.alpha", "tokens_in", "day", day) == (15, 5)
    assert store.usage_in_window("tenant.beta", "tokens_in", "day", day) == (0, 0)


def test_in_memory_store_rollup_matches_pure_rollup() -> None:
    events = [_event("a", 1), _event("a", 2), _event("b", 3, at="2026-12-25T00:00:00Z")]
    store = InMemoryMeterStore()
    for event in events:
        store.record(event)
    assert store.rollup("day") == rollup_usage_events(events, window_kind="day")


def test_decision_sink_protocol(policy: Policy) -> None:
    sink = InMemoryDecisionSink()
    assert isinstance(sink, DecisionSink)
    decision = _evaluate(policy, 10, 5)
    sink.emit(decision)
    assert sink.decisions == [decision]
