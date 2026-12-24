"""Structural protocols that a host implements to connect the engine to storage."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from btv_meter.models import Decision, UsageEvent, WindowRollup


@runtime_checkable
class MeterStore(Protocol):
    """Counter storage owned by the host (``ephemeral`` counters, ``app_hot`` rollups)."""

    def record(self, event: UsageEvent) -> bool:
        """Store ``event``; return ``False`` when it is an ignored duplicate."""
        ...

    def usage_in_window(
        self, tenant_ref: str, metric_name: str, window_kind: str, at: datetime
    ) -> tuple[int, int]:
        """Return ``(quantity_total, cost_micros_total)`` of the window containing ``at``."""
        ...

    def rollup(self, window_kind: str) -> list[WindowRollup]:
        """Return deterministic rollups of every stored event."""
        ...


@runtime_checkable
class DecisionSink(Protocol):
    """Receiver of decision envelopes, for example a ``btv-ledger`` writer."""

    def emit(self, decision: Decision) -> None:
        """Deliver one decision."""
        ...
