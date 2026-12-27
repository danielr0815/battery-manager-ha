"""Measured, cancellable executor work with independent protection checks."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Event
from time import monotonic
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .core.live_ac import LIVE_AC_PLAN_MAX_AGE_S, LIVE_AC_REPLAN_LEAD_S
from .core.model import PlanInputs, PlanResult, SystemConfig
from .core.planning_control import cancellation_scope

# Check protection during expensive plans even when no sensor changes arrive.
# This is not a delay before planning; a completed worker returns immediately.
PLANNING_PROTECTION_INTERVAL_S = 5.0
# One percentage point accommodates sensor resolution; thresholds still invalidate.
PLANNING_SOC_TOLERANCE_PERCENT = 1.0
# Leave 25% scheduling slack beyond the preceding complete calculation.
PLANNING_LEAD_FACTOR = 1.25
PLANNING_PUBLICATION_MARGIN_S = 5.0
# Keep at least a minute between input capture and the next scheduled capture.
PLANNING_MIN_REPLAN_SPACING_S = 60.0
PLANNING_LATE_RETRY_S = 5.0
PLANNING_MIN_DC_HANDOVER_S = 30.0
PLANNING_MAX_DC_HANDOVER_S = 60.0


def feedin_inputs(inputs: PlanInputs, result: PlanResult) -> PlanInputs:
    """Bind the plan timer and the actuator to the same physical first period."""
    trajectory = getattr(result, "trajectory", None)
    if inputs.slots and trajectory and trajectory.flows:
        flow = trajectory.flows[0]
        # A constant export can span the end of a shorter storage run.
        # Its compressed rate alone then contains no evidence of that edge.
        if flow.feedin_segments or flow.load_prefixes:
            first = replace(
                inputs.slots[0],
                feedin_segments=flow.feedin_segments,
                load_prefixes=flow.load_prefixes,
            )
            return replace(inputs, slots=(first, *inputs.slots[1:]))
    return inputs


def planning_boundary(inputs: PlanInputs) -> datetime | None:
    """Return the first absolute loss of slot or market authority."""
    captured = dt_util.as_utc(inputs.now)
    boundaries = [
        dt_util.as_utc(slot.start)
        for slot in inputs.slots
        if dt_util.as_utc(slot.start) > captured
    ]
    if inputs.slots:
        first = inputs.slots[0]
        # A slot-average export does not authorize an actuator across a
        # physical PV, consumption or delivered feed-in transition.
        periods = (
            first.pv_segments
            + first.appliance_prefixes
            + first.load_prefixes
            + first.feedin_segments
        )
        end = min((hours for hours, _ in periods), default=first.duration)
        boundaries.append(dt_util.as_utc(first.start) + timedelta(hours=end))
    boundaries.extend(
        dt_util.as_utc(at)
        for price in inputs.market_prices
        for at in (price.start, price.end)
        if dt_util.as_utc(at) > captured
    )
    return min(boundaries, default=None)


def source_plan_expiry(inputs: PlanInputs, result: PlanResult) -> datetime:
    """Source economics end at the first physical or market edge."""
    captured = dt_util.as_utc(inputs.now)
    if not inputs.slots:
        return captured
    age_limit = captured + timedelta(seconds=LIVE_AC_PLAN_MAX_AGE_S)
    boundary = planning_boundary(feedin_inputs(inputs, result))
    return min(age_limit, boundary) if boundary is not None else age_limit


class PlanningRunner:
    """One coordinator owns this runner; cancellation also stops CPU work."""

    def __init__(self) -> None:
        self.phase: str | None = None
        self.started: float | None = None
        self.durations: dict[str, float] = {}
        self.publication_seconds: float | None = None
        self.status = "idle"

    def _time_with_margin(self) -> float:
        seconds = self.publication_seconds
        if seconds is None:
            seconds = sum(
                self.durations.get(phase, 0.0) for phase in ("baseline", "reserve")
            )
        return seconds * PLANNING_LEAD_FACTOR + PLANNING_PUBLICATION_MARGIN_S

    def lead_seconds(self) -> float:
        return min(
            LIVE_AC_PLAN_MAX_AGE_S - PLANNING_MIN_REPLAN_SPACING_S,
            max(LIVE_AC_REPLAN_LEAD_S, self._time_with_margin()),
        )

    def continuation_seconds(self) -> float:
        return min(
            PLANNING_MAX_DC_HANDOVER_S,
            max(PLANNING_MIN_DC_HANDOVER_S, self._time_with_margin()),
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "status": self.status,
            "elapsed_seconds": monotonic() - self.started
            if self.started is not None
            else None,
            "last_phase_seconds": dict(self.durations),
            "last_publication_seconds": self.publication_seconds,
        }

    async def async_run(
        self,
        hass: HomeAssistant,
        planner: Callable[[SystemConfig, PlanInputs], PlanResult],
        phase: str,
        config: SystemConfig,
        inputs: PlanInputs,
        protect: Callable[[], Awaitable[None]],
    ) -> PlanResult:
        cancel = Event()
        self.phase, self.started, self.status = phase, monotonic(), "running"

        def calculate() -> PlanResult:
            with cancellation_scope(cancel.is_set):
                return planner(config, inputs)

        worker = hass.async_add_executor_job(calculate)
        try:
            while True:
                done, _ = await asyncio.wait(
                    {worker}, timeout=PLANNING_PROTECTION_INTERVAL_S
                )
                if done:
                    result = worker.result()
                    self.status = "complete"
                    return result
                await protect()
        except BaseException:
            task = asyncio.current_task()
            self.status = (
                "cancelled" if task is not None and task.cancelling() else "failed"
            )
            cancel.set()
            # Cancelling an asyncio waiter alone does not stop its CPU thread.
            # Drain the cooperatively cancelled worker before entry teardown.
            with suppress(Exception):
                await asyncio.shield(worker)
            raise
        finally:
            self.durations[phase] = monotonic() - self.started
            self.phase, self.started = None, None
