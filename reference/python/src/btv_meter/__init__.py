"""btv-meter: integer-exact metering reference for BTV-METER-STD-001."""

__version__ = "0.1.0"

from btv_meter.canonical import canonical_json, loads_strict, sha256_hex
from btv_meter.engine import (
    InMemoryDecisionSink,
    InMemoryMeterStore,
    MeterError,
    MetricNotFoundError,
    align_window,
    evaluate_quota,
    rollup_usage_events,
)
from btv_meter.models import (
    Decision,
    Policy,
    PolicyRule,
    UsageEvent,
    WindowRollup,
    format_utc,
    parse_utc,
)
from btv_meter.protocols import DecisionSink, MeterStore

__all__ = [
    "Decision",
    "DecisionSink",
    "InMemoryDecisionSink",
    "InMemoryMeterStore",
    "MeterError",
    "MeterStore",
    "MetricNotFoundError",
    "Policy",
    "PolicyRule",
    "UsageEvent",
    "WindowRollup",
    "__version__",
    "align_window",
    "canonical_json",
    "evaluate_quota",
    "format_utc",
    "loads_strict",
    "parse_utc",
    "rollup_usage_events",
    "sha256_hex",
]
