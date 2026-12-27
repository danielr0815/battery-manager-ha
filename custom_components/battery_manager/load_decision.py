"""Load ownership, operating targets and dwell checks before asynchronous dispatch."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigSubentry
from homeassistant.util import dt as dt_util

from . import power_calibration
from .const import (
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_TARGET_SOC,
    SUBENTRY_TYPE_LOAD,
)
from .core import (
    PlanInputs,
    PlanResult,
    SystemConfig,
)
from .core.model import LoadPlan
from .elapsed_time import elapsed, instant
from .load_actuation import (
    LoadAction,
    end_interrupted_load_run,
)
from .load_safety import (
    GridStopEvidence,
    grid_guard_diagnostic,
    grid_owned,
    load_sources_available,
    queue_unavailable_load_stop,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class LoadWindow:
    """One plan and its live protection observations for the whole command list."""

    now: datetime
    slot_durations: tuple[float, ...] | None
    pv_power_w: float
    shadow_active: dict[str, bool]
    pv_plan: tuple[SystemConfig, PlanInputs] | None
    floor_guard: bool
    force_off: bool
    grid_stop: GridStopEvidence | None


@dataclass(frozen=True, slots=True)
class _Candidate:
    load_id: str
    subentry: ConfigSubentry
    plan: LoadPlan | None
    current: bool
    calibration_release: bool


@dataclass(frozen=True, slots=True)
class _Target:
    desired: bool
    reason: str


def collect(
    coordinator: BatteryManagerCoordinator,
    result: PlanResult,
    now: datetime,
    slot_durations: tuple[float, ...] | None,
    pv_power_w: float,
    shadow_active: dict[str, bool],
    pv_plan: tuple[SystemConfig, PlanInputs] | None,
) -> list[LoadAction]:
    """Collect at most one action per load, in the original subentry order."""
    floor_guard = bool(coordinator._floor_guard_active)
    # D-A8 stage 2: while the stale-data shed latch is active, every
    # controlled load is forced OFF dwell-exempt and nothing switches ON
    # (the G4 semantics). Normally unreachable — a successful update
    # releases the latch BEFORE this runs — but a latch restored from
    # persistence or set after this cycle's data was read must never see
    # a re-ON without valid data.
    decided_at = dt_util.utcnow()
    grid_observation = grid_guard_diagnostic(coordinator, checked_at=decided_at)
    grid_guard = grid_observation["active"]
    grid_stop = (
        GridStopEvidence(decided_at, "plan", grid_observation) if grid_guard else None
    )
    force_off = floor_guard or coordinator._stale_shed_active or grid_guard
    plans_by_id = {lp.load_id: lp for lp in result.load_plans}
    cascade_managed = coordinator.cascade_manager.managed_load_ids()
    actions: list[LoadAction] = []
    window = LoadWindow(
        now,
        slot_durations,
        pv_power_w,
        shadow_active,
        pv_plan,
        floor_guard,
        force_off,
        grid_stop,
    )
    for subentry_id, subentry in coordinator.entry.subentries.items():
        if (
            subentry.subentry_type != SUBENTRY_TYPE_LOAD
            or not coordinator.load_bm_enabled(subentry_id)
            or grid_owned(coordinator, subentry_id)
        ):
            continue
        candidate = _candidate(
            coordinator,
            window,
            subentry_id,
            subentry,
            plans_by_id.get(subentry_id),
            cascade_managed,
        )
        if candidate is None:
            continue
        target = _target(coordinator, window, candidate)
        if target is None:
            continue
        if target.desired == candidate.current:
            action = _settle_unchanged(coordinator, window, candidate)
        else:
            action = _apply_dwell(coordinator, window, candidate, target)
        if action is not None:
            actions.append(action)
    return actions


def _candidate(
    coordinator: BatteryManagerCoordinator,
    window: LoadWindow,
    subentry_id: str,
    subentry: ConfigSubentry,
    plan: LoadPlan | None,
    cascade_managed: set[str],
) -> _Candidate | None:
    """Reconcile ownership, missing telemetry and recommendation-only deadlines."""
    now, slot_durations, force_off = window.now, window.slot_durations, window.force_off
    data = subentry.data
    safety = coordinator._load_safety_tasks.get(subentry_id)
    if safety is not None and not safety.done():
        return None
    if subentry_id in cascade_managed or (
        plan is not None and getattr(plan, "managed_by_cascade", False)
    ):
        # F-CASCADE-STORAGE: the central manager is the sole actor
        # owner. Compatibility recommendation entities remain present
        # but publish OFF with a managed_by_cascade marker.
        coordinator._load_charging_active[subentry_id] = False
        coordinator._load_run_deadline.pop(subentry_id, None)
        coordinator._cancel_off_timer(subentry_id)
        return None
    binding = coordinator._load_power_calibration_binding
    if (
        binding is not None
        and binding.load_id == subentry_id
        and not binding.matches(data)
    ):
        # A previous binding can confirm its stop after startup. Let that
        # marker settle without applying this cycle's plan to the replacement.
        power_calibration.complete_reported_off(coordinator, binding, data)
        return None
    if not data.get(CONF_LOAD_CONTROL_SWITCH):
        # Recommendation-only load: no switch to drive, but F-SUBHOUR R12
        # still needs a sub-hour cap so the published `active` (which the
        # operator's own automation follows) flips off at the deadline.
        coordinator._maintain_recommendation_deadline(
            subentry_id,
            data,
            plan if load_sources_available(coordinator, data) else None,
            now,
            slot_durations,
        )
        return None
    if end_interrupted_load_run(coordinator, subentry_id, data):
        coordinator._save_persistent_state()
    current = coordinator._charging_is_active(data)
    if current is None:
        # Entity dropout: keep the last known charging state.
        current = coordinator._load_charging_active.get(subentry_id, False)
    coordinator._load_charging_active[subentry_id] = current
    if coordinator._load_power_calibration_id == subentry_id:
        # Explicit operator ownership: the bounded task below samples
        # this load outside the plan (and may knowingly buy grid power).
        # Every other load continues through the normal executor.
        coordinator._load_run_deadline.pop(subentry_id, None)
        coordinator._cancel_off_timer(subentry_id)
        return None
    if not force_off and not load_sources_available(coordinator, data):
        queue_unavailable_load_stop(coordinator, subentry_id, data)
        return None
    calibration_release = subentry_id in coordinator._load_power_calibration_release
    if not current and coordinator._load_power_calibration_restored == subentry_id:
        if (
            binding is None
            or binding.load_id != subentry_id
            or not power_calibration.all_required_reported_off(coordinator, binding)
        ):
            return None
        if calibration_release:
            power_calibration.record_reported_off(
                coordinator, subentry_id, (binding.plug, binding.gate)
            )
        elif not power_calibration.complete_reported_off(coordinator, binding, data):
            # Setup could not finish an interrupted probe. A later plan may
            # settle it only if the expected binding still owns the stop.
            return None
    return _Candidate(subentry_id, subentry, plan, current, calibration_release)


def _target(
    coordinator: BatteryManagerCoordinator, window: LoadWindow, load: _Candidate
) -> _Target | None:
    """A renewed continuous run needs no relay edge or new dwell timestamp."""
    subentry_id, subentry, plan, current = (
        load.load_id,
        load.subentry,
        load.plan,
        load.current,
    )
    data = subentry.data
    now, slot_durations, force_off = window.now, window.slot_durations, window.force_off
    pv_power_w, shadow_active, floor_guard = (
        window.pv_power_w,
        window.shadow_active,
        window.floor_guard,
    )
    active_now = bool(plan and plan.active_now)
    # F-PREDRAIN-BLOCK stability gate (R7): a pass-3 slot-0 only
    # starts an OFF load after the block held stable (plans + time
    # floor, see _update_predrain_block_evidence); a RUNNING load
    # keeps its plan flag — the gate never cuts a run mid-block, the
    # plan itself retracts the recommendation when the block vanishes.
    slot0_pass = (
        next(
            (
                pass_no
                for start, _count, pass_no, _wh in getattr(plan, "allocations", ())
                if start == 0
            ),
            None,
        )
        if plan
        else None
    )
    if active_now and not current and slot0_pass == 3:
        active_now = subentry_id in coordinator._predrain_block_stable
    # F-SUBHOUR (approach A) + F-RESIDUAL-TOPUP R7: once a load's frozen
    # sub-hour run deadline passes, force it OFF even if the plan still
    # wants it on — the booked partial-hour energy has been delivered.
    # Energy-limited loads are included as an UPPER CAP over their primary
    # level-driven target-SOC stop (R8): the fossibot integration serves
    # stale cached SOC with fresh timestamps, which would else hold the
    # plan active for the whole slot hour and deliver real_power × 1 h
    # against ~150 Wh of validated energy. The min_off dwell then blocks
    # an immediate re-on (duty-cycling).
    deadline = coordinator._load_run_deadline.get(subentry_id)
    # V9a: the switch-action reason, derived from the anlass at the
    # decision point (the one INFO line the executor logs per confirmed
    # switch). Refined below for target-SOC / flicker-continuation.
    # F10 latch opportunistic hold: a latched load (F5 books 0 W, so the
    # plan never asks for it) is held ON while the surplus gates hold —
    # precedence over the deadline/quantum logic (but never over the G4
    # floor guard). A stale sub-hour deadline from an earlier normal run
    # (that then latched) is cleared so the held run is not force-offed;
    # the run ends only on a gate loss or the latch release.
    hold = coordinator._latch_hold_ok(subentry_id, data, pv_power_w, shadow_active)
    if force_off:
        # G4 / stale-data shed: unsupervised operation is forbidden
        # — force OFF, block ON.
        desired = False
        reason = (
            "G4 floor guard"
            if floor_guard
            else "stale-data load shed"
            if coordinator._stale_shed_active
            else "measured grid import"
        )
    elif hold:
        desired = True
        reason = "latch hold"
        coordinator._load_latch_hold.add(subentry_id)
        if subentry_id in coordinator._load_run_deadline:
            coordinator._load_run_deadline.pop(subentry_id, None)
            coordinator._cancel_off_timer(subentry_id)
    elif (
        current
        and not load.calibration_release
        and deadline is not None
        and instant(now) >= instant(deadline)
    ):
        # F-SEAMLESS-RUNS: THIS refresh's plan was recomputed with
        # fresh remaining/SOC data BEFORE switching runs. If it
        # re-booked a contiguous run starting now and the load is
        # extension-eligible, continue seamlessly — no OFF/ON relay
        # cycle, no compressor restart, no min_off pause. min_off is
        # thereby armed only by DELIBERATE deactivations (plan-off,
        # target stop, floor guard, deadline without re-booking) —
        # the operator's min_off semantics (2026-07-18).
        run_h = plan.active_run_hours(slot_durations) if plan else 0.0
        if (
            active_now
            and run_h > 0.0
            and coordinator._seamless_extension_ok(subentry_id, data)
        ):
            off_at = instant(now) + timedelta(minutes=max(1, round(run_h * 60.0)))
            coordinator._load_run_deadline[subentry_id] = off_at
            coordinator._arm_off_timer(subentry_id, off_at)
            # Persist the extended deadline in THIS cycle so a
            # restart right after the boundary restores it.
            coordinator._save_persistent_state()
            _LOGGER.info(
                "Load %s: plan re-booked %.2f h at the run deadline —"
                " extending seamlessly to %s",
                subentry.title,
                run_h,
                off_at,
            )
            return None  # no OFF, no dwell stamp
        desired = False
        reason = "quantum end"
    else:
        desired = active_now
        reason = "plan slot" if active_now else "plan off"
    return _Target(desired, reason)


def _settle_unchanged(
    coordinator: BatteryManagerCoordinator, window: LoadWindow, load: _Candidate
) -> LoadAction | None:
    """A matching ON/OFF state may still require a handover or orphan cleanup."""
    subentry_id, data, plan = load.load_id, load.subentry.data, load.plan
    desired, calibration_release = load.current, load.calibration_release
    now, slot_durations = window.now, window.slot_durations
    # A helper OFF is not proof that our input stop completed.
    # Retained ownership makes this cleanup safe for passthrough.
    plug = data[CONF_LOAD_CONTROL_SWITCH]
    if (
        not desired
        and data.get(CONF_LOAD_CHARGE_ENABLE)
        and coordinator._load_plug_owned.get(subentry_id, False)
        and coordinator._entity_tristate(plug) is True
    ):
        return LoadAction(
            subentry_id,
            dict(data),
            False,
            True,
            reason="unfinished input stop",
        )
    if calibration_release:
        binding = coordinator._load_power_calibration_binding
        if binding is None or binding.load_id != subentry_id:
            return None
        if desired and not power_calibration.complete_reported_on(
            coordinator, binding, data
        ):
            return None
        if desired and plan is not None:
            # The fresh plan keeps the already-running probe load:
            # take it over seamlessly and restore the usual frozen
            # run deadline that the calibration ON deliberately did
            # not create.
            run_h = plan.active_run_hours(slot_durations)
            if run_h > 0.0:
                off_min = max(
                    int(data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30)),
                    round(run_h * 60.0),
                )
                off_at = instant(now) + timedelta(minutes=off_min)
                coordinator._load_run_deadline[subentry_id] = off_at
                coordinator._arm_off_timer(subentry_id, off_at)
        if not desired:
            power_calibration.complete_reported_off(coordinator, binding, data)
    # Orphan sweep (7-day live audit 2026-08-04): a gate left ON
    # while the load is NOT charging and shall not charge is
    # unreachable for every other path (desired == current here),
    # so without this sweep it would stay on forever — the live
    # gate sat orphaned for 3.4 days. The ON-path rollback in
    # _execute_load_switching prevents NEW orphans; this heals a
    # pre-existing one (and a failed rollback) within a cycle.
    # LOAD_CONTROL.md §3: the gate may only be on while charging,
    # so the OFF is always safe — and dwell-exempt like G1 (the
    # gate switches no load-current path worth protecting). A
    # failing OFF simply re-queues next cycle (bounded log via
    # _switch_entity's ERROR, and the state IS broken then).
    enable_entity = data.get(CONF_LOAD_CHARGE_ENABLE)
    if not desired and enable_entity and coordinator._entity_is_on(enable_entity):
        return LoadAction(
            subentry_id,
            dict(data),
            False,
            coordinator._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH]),
            0.0,
            False,  # a safety cleanup never seeds a flicker window
            "orphaned enable cleanup",
        )
    return None


def _apply_dwell(
    coordinator: BatteryManagerCoordinator,
    window: LoadWindow,
    load: _Candidate,
    target_state: _Target,
) -> LoadAction | None:
    """Select the dwell for this direction. Actual confirmation stamps it later."""
    subentry_id, data, plan = load.load_id, load.subentry.data, load.plan
    current, calibration_release = load.current, load.calibration_release
    desired, reason = target_state.desired, target_state.reason
    now, slot_durations, force_off = window.now, window.slot_durations, window.force_off
    grid_stop, pv_plan = window.grid_stop, window.pv_plan
    # Split dwell (R14): ON->OFF is gated by the minimum ON time
    # (min_runtime), OFF->ON by the minimum OFF time (min_off) — the
    # latter protects compressor loads from short-cycling.
    if current:  # pending switch OFF
        dwell_min = int(data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30))
        # F8: only a RECOMMENDATION-driven stop (the plan flickered /
        # the deadline expired without a re-booking) is a flicker
        # continuation candidate. A G4 floor-guard or G1 target-SOC
        # stop is deliberate — it keeps the full min_off, and the
        # continuation window must NOT undercut it (a G4 stop resuming
        # within 5 min would else re-run the load grid-fed).
        flicker_eligible = True
        if force_off:
            # G4 / stale-data shed: the safety OFF is dwell-EXEMPT —
            # every dwell minute runs the load grid-fed/unsupervised
            # (the 06:21 incident lost ~10 min × 432 W exactly to
            # this hold). The confirmed switch still stamps the dwell
            # timestamp, so min_off fully gates the later re-on
            # (compressor protection).
            dwell_min = 0
            flicker_eligible = False
        elif calibration_release:
            # Releasing a bounded manual probe is not a plan flicker;
            # its short duration must not be amplified to min_runtime.
            dwell_min = 0
            flicker_eligible = False
            reason = "power calibration complete"
        elif subentry_id in coordinator._load_latch_hold:
            # F10: a gate-loss stop that ends a latch hold is NOT a
            # recommendation-driven flap — it must not seed an F8
            # flicker continuation (which would waive min_off for a
            # following ON). Full min_runtime still gates this OFF, and
            # a later re-hold is normally min_off-gated.
            flicker_eligible = False
        # F-EXECUTOR-GUARDS G1 (R1-R3): a target-SOC stop of an
        # energy-limited load with a charge-enable gate is dwell-
        # EXEMPT. min_runtime protects relays/compressors from short
        # cycling, but the enable gate switches no load current path
        # mechanically worth protecting (the plug — if switched at
        # all — switches currentless in the ordered OFF branch), while
        # every dwell minute overshoots the target at real power
        # (~250 Wh in 30 min at ~505 W, landing at ~95 % for a 90 %
        # target). Plug-only loads keep the full dwell (the plug relay
        # is exactly what min_runtime protects); an absent SOC reading
        # keeps it too (conservative). The confirmed switch still
        # stamps the dwell timestamp, so min_off fully gates a re-on:
        # a SOC hovering at the target cannot flap the switch (R2).
        if data.get(CONF_LOAD_ENERGY_LIMITED) and data.get(CONF_LOAD_CHARGE_ENABLE):
            soc = (
                coordinator._read_float(data[CONF_LOAD_SOC_ENTITY])
                if data.get(CONF_LOAD_SOC_ENTITY)
                else None
            )
            target = float(data.get(CONF_LOAD_TARGET_SOC, 100.0))
            if soc is not None and soc >= target:
                dwell_min = 0
                flicker_eligible = False
                if reason == "plan off":
                    reason = "target SOC reached"
    else:  # pending switch ON
        flicker_eligible = False
        dwell_min = int(
            data.get(
                CONF_LOAD_MIN_OFF_MIN,
                data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30),
            )
        )
        if calibration_release:
            reason = "power calibration plan takeover"
        # F8 flicker continuation: a short plan flicker at a slot/
        # quantum boundary (the recommendation drops for seconds-to-
        # minutes and returns) would else be amplified into a full
        # min_off pause. If the last stop was a recommendation-driven
        # off (flicker_eligible, tracked in _load_last_off) and the
        # recommendation returned within REC_FLICKER_CONTINUATION_MIN,
        # treat this ON as a continuation of the same run and waive
        # min_off — subject to a ping-pong cap so min_off still guards
        # a genuinely flapping plan from short-cycling a compressor.
        off_info = coordinator._load_last_off.get(subentry_id)
        if (
            not calibration_release
            and off_info is not None
            and off_info[1]
            and coordinator._flicker_continuation_ok(subentry_id, now, off_info[0])
        ):
            dwell_min = 0
            reason = f"{reason} (flicker continuation)"
    last = coordinator._last_load_switch.get(subentry_id)
    if last is not None and elapsed(now, last) < timedelta(minutes=dwell_min):
        return None
    # The dwell timestamp is stamped only on a CONFIRMED switch inside
    # the executor — not here — so a failed actuation does not consume
    # the dwell window and block an immediate retry (review #11).
    plug_was_on = coordinator._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH])
    # The planned contiguous run (h) lets the ON path freeze a deadline.
    run_h = plan.active_run_hours(slot_durations) if plan else 0.0
    return LoadAction(
        subentry_id,
        dict(data),
        desired,
        plug_was_on,
        run_h,
        flicker_eligible,
        reason,
        pv_plan=pv_plan if desired else None,
        grid_stop=grid_stop if reason == "measured grid import" else None,
    )
