"""Feed-in proposal, stability brake and validation under the export lock."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.util import dt as dt_util

from .const import (
    FEEDIN_REANCHOR_DEADBAND_W,
    FEEDIN_REANCHOR_MIN_INTERVAL_S,
    FEEDIN_STABLE_SPREAD_W,
    FEEDIN_STABLE_WINDOW_S,
    FEEDIN_TRIM_DEADBAND_W,
    FEEDIN_UPWARD_MIN_INTERVAL_S,
)
from .core import (
    PlanInputs,
    PlanResult,
    SystemConfig,
)
from .planning import feedin_inputs, planning_boundary

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)

type FeedInPermission = tuple[SystemConfig, PlanInputs, float | None]


@dataclass(frozen=True, slots=True)
class FeedInOrder:
    """The booked setpoint and its original PV evidence travel together."""

    desired_w: float
    reason: str
    plan: tuple[SystemConfig, PlanInputs] | None
    independent_limit_w: float | None
    booked_entity: str | None
    # A smaller proposal cannot extend the authority of the current output.
    reducing_from: PlanInputs | None = None


@dataclass(frozen=True, slots=True)
class Trim:
    desired: float
    reason: str
    trimmed: bool
    last_upward_at: datetime | None


def trim_target(
    result: PlanResult,
    base_w: float,
    maximum_w: float,
    current: float | None,
    battery_power_w: float | None,
    now: datetime,
    last_up: datetime | None,
    *,
    trim: bool,
) -> Trim:
    """Compute a bounded trim without consuming a write or re-anchor interval."""
    reason = "plan slot"
    desired = base_w
    trimmed = False
    if trim and base_w > 0.0 and battery_power_w is not None:
        cur = current if current is not None else 0.0
        if battery_power_w < -FEEDIN_TRIM_DEADBAND_W:
            # Downward trim (requirement 10): the battery is DISCHARGING —
            # the feed-in is eating into the battery (e.g. a kettle the
            # forecast never saw). Cut the setpoint by the discharge amount
            # IMMEDIATELY and unthrottled: seconds of unwanted discharge,
            # not minutes; an internal input_number tolerates the write
            # rate. Trim writes carry no deadband.
            desired = max(0.0, cur + battery_power_w)
            trimmed = True
            reason = f"trim down (battery {battery_power_w:.0f} W)"
        elif battery_power_w > FEEDIN_TRIM_DEADBAND_W:
            # Upward trim: surplus the plan booked as export is charging
            # the battery instead. Raise the setpoint by the charge amount
            # (hold the battery at ~0 W, work the day's target off faster)
            # — throttled to one raise per 60 s (anti-hunting against the
            # external controller) and capped at min(max_w, remaining
            # target as a rate) so the trim can never overshoot the booked
            # energy.
            if last_up is None or now - last_up >= timedelta(
                seconds=FEEDIN_UPWARD_MIN_INTERVAL_S
            ):
                today = now.date().isoformat()
                # `feedin_by_day_wh` is booked over `inputs.slots`, which
                # START at the current slot — it is ALREADY the remaining
                # amount for today. Subtracting the energy delivered
                # earlier today double-counted it and drove the cap to 0
                # for the rest of the day, silently disabling the upward
                # trim exactly when the plan still wanted export (review
                # 2026-08-03).
                remaining_wh = result.feedin_by_day_wh.get(today, 0.0)
                midnight = (now + timedelta(days=1)).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                hours_left = max((midnight - now).total_seconds() / 3600.0, 1.0 / 60.0)
                rate_cap = min(maximum_w, remaining_wh / hours_left)
                raised = min(cur + battery_power_w, rate_cap)
                if raised > cur:
                    desired = raised
                    trimmed = True
                    last_up = now
                    reason = f"trim up (battery +{battery_power_w:.0f} W)"
    if not trim:
        desired = min(base_w, current or 0.0)
        trimmed = True  # A safety cap takes effect without re-anchor dwell.
    return Trim(desired, reason, trimmed, last_up)


def write_needed(
    desired: float,
    current: float | None,
    trimmed: bool,
    now: datetime,
    last_written: float | None,
    last_anchor: datetime | None,
) -> tuple[bool, bool]:
    """Whether to send, and whether that send consumes a re-anchor interval."""
    reanchored = False
    if current is None:
        write = desired != (last_written or 0.0)
    elif trimmed:
        # Trim writes carry no deadband (requirement 10) — but an UNCHANGED
        # value must never be rewritten: a sustained discharge clamps the
        # trim at 0 and re-wrote that same 0 on every pass, one INFO line
        # and one service call per event for the whole episode (review
        # 2026-08-03).
        write = abs(desired - current) > 0.5
    elif (desired > 0.0) != (current > 0.0):
        write = True  # 0 <-> >0 transitions always write
    else:
        # Re-anchor: pull the setpoint back to the plan slot value once the
        # trim increments drifted beyond the re-anchor deadband — the ONLY
        # place the 25 W deadband applies. Throttled to the PLANNING
        # interval: this pass also runs on every debounced battery-power
        # event, so an ungated re-anchor undid each throttled upward trim
        # seconds later and the setpoint oscillated against the external
        # controller for the whole window (review 2026-08-03).
        write = abs(desired - current) > FEEDIN_REANCHOR_DEADBAND_W and (
            last_anchor is None
            or now - last_anchor >= timedelta(seconds=FEEDIN_REANCHOR_MIN_INTERVAL_S)
        )
        reanchored = write
    return write, reanchored


def forecast_allows_feedin(
    self: BatteryManagerCoordinator,
    config: SystemConfig,
    inputs: PlanInputs,
    *,
    today_only: bool = False,
) -> bool:
    return self.pv_plan_evidence_valid(config, inputs, today_only=today_only) and (
        today_only or not self.plan_evidence_lost(inputs, profile_only=True)
    )


def _observe_plan(
    self: BatteryManagerCoordinator, now: datetime, plan_w: float
) -> float:
    # R16 stability trace: one sample of the plan's slot-0 value per pass,
    # pruned to the sliding window (cadence-free: debounced battery-power
    # events and the 5-min poll both just append).
    self._feedin_plan_trace.append((now, plan_w))
    trace_cutoff = now - timedelta(seconds=FEEDIN_STABLE_WINDOW_S)
    while self._feedin_plan_trace and self._feedin_plan_trace[0][0] < trace_cutoff:
        self._feedin_plan_trace.popleft()
    trace_values = [v for _, v in self._feedin_plan_trace]
    plan_spread = max(trace_values) - min(trace_values) if trace_values else 0.0
    if plan_spread <= FEEDIN_STABLE_SPREAD_W and self._feedin_brake_engaged:
        self._feedin_brake_engaged = False
        _LOGGER.info(
            "Feed-in plan value stable again (spread %.0f W over %d s) — "
            "setpoint brake released (F-FEEDIN R16)",
            plan_spread,
            FEEDIN_STABLE_WINDOW_S,
        )
    return plan_spread


async def apply(
    self: BatteryManagerCoordinator,
    result: PlanResult,
    config: SystemConfig,
    soc: float,
    now: datetime,
    *,
    inputs: PlanInputs | None = None,
    trim: bool = True,
) -> None:
    """Decision phase of the feed-in executor (F-FEEDIN R9/R10; two-phase
    like _apply_load_switching).

    desired base = the plan's slot-0 feed-in power, gated on: feature
    enabled, runtime switch on and live SOC above `min_soc` (manual mode
    returns earlier and never reaches a write). The G4 floor guard and the
    D-A8 stale shed force 0 dwell-exempt — an unsupervised export must not
    keep running (same argument as the load force-off).

    On top of the plan value the EVENT-DRIVEN trim runs: this pass fires
    on every tracked battery-power update (debounced fast update), not just on
    the 5-min poll. Battery-power convention: positive = charging
    (requirement 1).
    """
    entities = self._feedin_entities()
    if entities is None:
        return
    if self._recover_feedin_startup_binding(now):
        return
    if self.feedin_manual():
        return  # R7: the operator owns the setpoint — never write
    plan_w = result.feedin_schedule_w[0] if result.feedin_schedule_w else 0.0
    if inputs is not None:
        inputs = feedin_inputs(inputs, result)
        if plan_w > 0.0 and inputs.slots and inputs.slots[0].feedin_segments:
            # The public W curve is the delivered slot average, not permission
            # to export before PV arrives. A trimmed zero remains a hard stop.
            plan_w = inputs.slots[0].feedin_segments[0][1]
    if inputs is not None and self._feedin_plan_expired(inputs):
        await self._feedin_force_zero("feed-in plan expired")
        return
    today_only = inputs is not None and result.feedin_current_day_proven
    if inputs is not None and not forecast_allows_feedin(
        self, config, inputs, today_only=today_only
    ):
        await self._feedin_force_zero("PV forecast evidence lost before feed-in")
        return
    params = config.feedin
    if reason := self._feedin_protection_reason(soc):
        await self._feedin_force_zero(reason)
        return
    if self._pending_feedin_stops():
        self._queue_feedin_stop()
        return
    if plan_w <= 0.0 and (
        self._feedin_open_exports
        or (self._feedin_task is not None and not self._feedin_task.done())
    ):
        await self._feedin_force_zero("plan slot")
        return
    if self._feedin_entity_export_open(entities[0]):
        return
    if self._feedin_task is not None and not self._feedin_task.done():
        return
    current = self._feedin_read_power_w()
    if self._feedin_import_protected(current):
        # Retire any previous export permission while preserving the import
        # target. A pending export report can still require a later stop.
        self._request_feedin_stop("protected import setpoint")
        return
    if current is None:
        # Entity dropout: steer against the last value we wrote.
        current = self._feedin_last_written_w
    # Advance the delivered-energy integral (the realized accounting and
    # sensor 7 read it). Its value is deliberately NOT used as a trim cap —
    # see the upward-trim branch.
    self._feedin_tick(now)
    plan_spread = _observe_plan(self, now, plan_w)
    base_w = min(plan_w, params.max_w)
    battery_power = self._read_power_w(entities[1])
    report = None
    if trim and battery_power is not None and battery_power < -FEEDIN_TRIM_DEADBAND_W:
        state = self.hass.states.get(entities[1])
        if state is not None:
            previous_report = self._feedin_negative_reports.get(entities)
            # HA updates last_reported in place for an unchanged reading.
            if (
                previous_report is not None
                and previous_report[0] is state
                and (previous_report[1] == state.last_reported)
            ):
                trim = False
            else:
                report = state, state.last_reported
    proposal = trim_target(
        result,
        base_w,
        params.max_w,
        current,
        battery_power,
        now,
        self._feedin_last_upward_at,
        trim=trim,
    )
    self._feedin_last_upward_at = proposal.last_upward_at
    desired, reason, trimmed = proposal.desired, proposal.reason, proposal.trimmed
    if (
        inputs is not None
        and today_only
        and max(desired, current or 0.0) > base_w
        and not forecast_allows_feedin(self, config, inputs)
    ):
        desired = min(desired, base_w)
        trimmed = True
        reason = "cap at independently proven feed-in"
    write, reanchored = write_needed(
        desired,
        current,
        trimmed,
        now,
        self._feedin_last_written_w,
        self._feedin_last_reanchor_at,
    )
    reducing_from = None
    if inputs is not None and desired > 0 and (current or 0.0) > desired + 0.5:
        # Keep the existing expiry through a throttled re-anchor, booking,
        # service call and feedback. A lower plan does not cover the old W.
        previous = self._feedin_permission
        if previous is None or self._feedin_plan_expired(previous[1]):
            await self._feedin_force_zero("previous export permission unavailable")
            return
        reducing_from = previous[1]
    if not write:
        if (
            inputs is not None
            and reducing_from is None
            and desired > 0.0
            and current is not None
            and current > 0.0
        ):
            self._feedin_permission = (
                config,
                inputs,
                base_w if today_only else None,
            )
        return
    if desired <= 0.0:
        if report is not None:
            self._feedin_negative_reports[entities] = report
        await self._feedin_force_zero(reason)
        return
    # R16 stability brake: an UPWARD write (plan slot, 0->>0 transition,
    # upward trim or re-anchor — any source) follows the plan anchor only
    # once the plan held within FEEDIN_STABLE_SPREAD_W across the sliding
    # window; downward writes (incl. ->0 and every fail-safe) are never
    # braked — in doubt the battery charges, not the grid. A braked write
    # returns BEFORE the re-anchor stamp: the write never happened, so no
    # throttle cursor may be consumed by it.
    current_eff = (
        current if current is not None else (self._feedin_last_written_w or 0.0)
    )
    if desired > current_eff and plan_spread > FEEDIN_STABLE_SPREAD_W:
        if not self._feedin_brake_engaged:
            self._feedin_brake_engaged = True
            _LOGGER.info(
                "Feed-in setpoint held at %.0f W — the plan value is "
                "unstable (spread %.0f W over %d s, F-FEEDIN R16)",
                current_eff,
                plan_spread,
                FEEDIN_STABLE_WINDOW_S,
            )
        return
    if reanchored:
        self._feedin_last_reanchor_at = now
    if inputs is not None and reducing_from is None:
        self._feedin_permission = (config, inputs, base_w if today_only else None)
    if report is not None:
        self._feedin_negative_reports[entities] = report
    queue_order(
        self,
        FeedInOrder(
            desired,
            reason,
            (config, inputs) if inputs is not None else None,
            base_w if today_only else None,
            entities[0],
            reducing_from,
        ),
    )


def queue_order(self: BatteryManagerCoordinator, order: FeedInOrder) -> None:
    task = self.entry.async_create_background_task(
        self.hass,
        self._execute_feedin(
            order.desired_w,
            order.reason,
            plan=order.plan,
            independent_limit_w=order.independent_limit_w,
            booked_entity=order.booked_entity,
            reducing_from=order.reducing_from,
        ),
        name="battery_manager_feedin",
        eager_start=False,
    )
    self._feedin_task = task
    self._feedin_task_order = task, order


async def execute(self: BatteryManagerCoordinator, order: FeedInOrder) -> None:
    desired_w, reason = order.desired_w, order.reason
    booked_entity, plan, independent_limit_w = (
        order.booked_entity,
        order.plan,
        order.independent_limit_w,
    )

    def previous_expired() -> bool:
        return order.reducing_from is not None and self._feedin_plan_expired(
            order.reducing_from
        )

    async with self._feedin_lock:
        if await self._settle_feedin_stop() or self.grid_charge.control.owns_import:
            return
        entities = self._feedin_entities()
        if entities is None or booked_entity not in (None, entities[0]):
            return
        entity_id = entities[0]
        if self._feedin_manual_owns(entity_id):
            return
        while True:
            if previous_expired():
                self._latch_feedin_stop(entity_id, "previous export permission expired")
                await self._settle_feedin_stop()
                return
            if protection := self._feedin_actuation_protection(plan):
                desired_w, reason = 0.0, protection
            permitted, permission = self._effective_feedin_permission(
                desired_w, plan, independent_limit_w
            )
            if permitted <= 0.0:
                self._latch_feedin_stop(
                    entity_id,
                    reason
                    if desired_w <= 0.0
                    else ("PV forecast evidence lost before feed-in write"),
                )
                await self._settle_feedin_stop()
                return

            reduction = order.reducing_from is not None or (
                permission is not None
                and plan is not None
                and permission[1] is not plan[1]
            )

            def authorized(
                requested: float = permitted,
                evidence: FeedInPermission | None = permission,
                reducing: bool = reduction,
            ) -> bool:
                if (
                    self._feedin_entities() != entities
                    or self._feedin_manual_owns(entity_id)
                    or previous_expired()
                    or (evidence is not None and self._feedin_plan_expired(evidence[1]))
                    or self._feedin_actuation_protection(plan) is not None
                ):
                    return False
                allowed, current = self._effective_feedin_permission(
                    requested, plan, independent_limit_w
                )
                if allowed != requested:
                    return False
                if reducing or (
                    current is not None
                    and plan is not None
                    and current[1] is not plan[1]
                ):
                    actual = self._feedin_read_power_w()
                    if actual is None or round(requested, 1) > actual:
                        return False
                    # Durable booking can outlive a publication. Keep the
                    # earliest deadline of every permission used for this write.
                    deadline = min(
                        (
                            edge
                            for capture in (
                                order.reducing_from,
                                plan[1] if plan is not None else None,
                                evidence[1] if evidence is not None else None,
                                current[1] if current is not None else None,
                            )
                            if capture is not None
                            and (edge := planning_boundary(capture)) is not None
                        ),
                        default=None,
                    )
                    pending = self._feedin_reduction_deadline
                    if deadline is not None and (
                        pending is None or deadline < pending[1]
                    ):
                        self._feedin_reduction_deadline = entity_id, deadline
                        self._arm_exact_plan_boundary(
                            self._next_plan_boundary(dt_util.utcnow())
                        )
                return True

            if not authorized():
                self._latch_feedin_stop(
                    entity_id, "feed-in authority lost before dispatch"
                )
                await self._settle_feedin_stop()
                return
            try:
                confirmed = await self._write_feedin_setpoint(
                    entity_id, permitted, reason, positive_authorized=authorized
                )
            finally:
                pending = self._feedin_reduction_deadline
                if pending is not None:
                    self._feedin_reduction_deadline = None
                    if not self._actuation_shutdown:
                        self._arm_exact_plan_boundary(
                            self._next_plan_boundary(dt_util.utcnow())
                        )
            if self._feedin_manual_owns(entity_id):
                return
            next_w, next_permission = self._effective_feedin_permission(
                permitted, plan, independent_limit_w
            )
            reduction = (
                reduction
                or pending is not None
                or (
                    next_permission is not None
                    and plan is not None
                    and next_permission[1] is not plan[1]
                )
            )
            if reduction and (
                not confirmed
                or previous_expired()
                or (pending is not None and dt_util.utcnow() >= pending[1])
                or (permission is not None and self._feedin_plan_expired(permission[1]))
            ):
                self._latch_feedin_stop(
                    entity_id, "export reduction not confirmed in time"
                )
            elif protection := self._feedin_actuation_protection(plan):
                self._latch_feedin_stop(entity_id, protection)
            elif self._feedin_entities() != entities:
                self._latch_feedin_stop(entity_id, "setpoint no longer wired")
            elif next_w <= 0.0:
                self._latch_feedin_stop(
                    entity_id, "PV forecast evidence lost during feed-in write"
                )
            if await self._settle_feedin_stop():
                return
            if next_w == permitted:
                if reduction and next_permission is not None:
                    # All ownership, expiry and stop checks above passed. Only
                    # this acknowledgement transfers the smaller permission.
                    self._feedin_permission = next_permission
                    # A further publication may have replaced the timer while
                    # the write was waiting. Keep the acknowledged expiry too.
                    self._arm_exact_plan_boundary(
                        self._next_plan_boundary(dt_util.utcnow())
                    )
                return
            desired_w = next_w
            reason = "PV forecast evidence lost during feed-in write"
