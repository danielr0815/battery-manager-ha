"""HA plan diagnostics, per-load allocations, supply outlook and measured projections."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .const import (
    SUPPORT_MODE_AUTO,
    SUPPORT_MODE_MANUAL,
)
from .consumption_projection import project_consumption, projected_grid
from .core.model import HourFlows, HourSlot, LoadPlan, Trajectory
from .core.optimize import elapsed_to_max
from .core.series import fixed_local_time
from .core.simulation_steps import switching_schedule
from .core.uncertainty import quantile_band_slots
from .load_actuation import input_diagnostics
from .load_safety import (
    grid_guard_diagnostic,
    load_sources_available,
)
from .planning_cycle import ControlDecision, CyclePlan
from .supply_diagnostics import deficit_diagnostics
from .supply_forecast import published_supply_forecast

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


def profile_sources(predictions: Sequence[Mapping[str, Any]]) -> dict[datetime, str]:
    """The original local hour and offset survive splits and the autumn fold."""
    return {
        datetime.fromisoformat(item["start"]).replace(
            minute=0, second=0, microsecond=0
        ): "/".join(
            "L" if item[path]["source"] == "learned" else "S" for path in ("ac", "dc")
        )
        for item in predictions
    }


def _allocation_slots(
    load_plan: LoadPlan,
) -> tuple[dict[int, int], dict[int, str], dict[int, float]]:
    pass_by_slot: dict[int, int] = {}
    for start, count, pass_no, _wh in load_plan.allocations:
        for j in range(start, start + count):
            pass_by_slot[j] = pass_no
    # Explain-plan (F-PLANNER-HONESTY R14): the acceptance reason per
    # covered slot. zip is deliberately non-strict — a legacy plan
    # without reasons renders its schedule without the `why` key.
    why_by_slot: dict[int, str] = {}
    for (start, count, _p, _wh2), why in zip(
        load_plan.allocations, load_plan.reasons, strict=False
    ):
        for j in range(start, start + count):
            why_by_slot[j] = why
    # Booked energy per SLOT (operator ask 2026-08-03: the card's hover
    # readout shows the energy of the hovered hour per lane). The
    # allocation carries the energy of the whole booking, so it is
    # split across its slots by the run hours actually committed there
    # — F-SUBHOUR: a slot may run only a fraction of its duration, so
    # an equal split would misreport the last hour of a run.
    wh_by_slot: dict[int, float] = {}
    for start, count, _p3, booked_wh in load_plan.allocations:
        covered = range(start, start + count)
        hours = [
            (
                load_plan.run_hours[j]
                if load_plan.run_hours and j < len(load_plan.run_hours)
                else 1.0
            )
            for j in covered
        ]
        total_h = sum(hours)
        for j, h in zip(covered, hours, strict=True):
            wh_by_slot[j] = (
                booked_wh * h / total_h if total_h > 0 else booked_wh / count
            )
    return pass_by_slot, why_by_slot, wh_by_slot


def _load_plans(
    coordinator: BatteryManagerCoordinator, plan: CyclePlan
) -> dict[str, dict[str, Any]]:
    config, inputs, result = plan.config, plan.inputs, plan.result
    capture = plan.snapshot
    now, load_states = capture.now, capture.load_states
    soc_observations, execution_by_id = (
        capture.soc_observations,
        capture.execution_by_id,
    )
    load_plans: dict[str, dict[str, Any]] = {}
    load_states_by_id = {state.load_id: state for state in load_states}
    # Anchor for the per-load today/tomorrow split: the plan's slot-0 day
    # (same convention as the aggregate _daily_surplus_breakdown / the
    # sensor's _per_day_attrs) — NOT each load's own first booking day, so a
    # load that only runs tomorrow correctly reads today=0.0.
    day_anchor = inputs.slots[0].start.date() if inputs.slots else None
    for load_plan, load in zip(result.load_plans, config.loads, strict=True):
        load_state = load_states_by_id[load_plan.load_id]
        planning_power_w = load_state.planning_power_w(load)
        if load_state.power_unavailable_estimate:
            planning_power_source = "sensor_absence"
        elif load_state.saturated_power_w is not None:
            planning_power_source = "saturated"
        elif load_state.measured_power_w is not None and (
            load_state.measured_power_w > 0
        ):
            planning_power_source = "live"
        elif load_state.learned_power_w is not None and (
            load_state.learned_power_w > 0
        ):
            planning_power_source = "learned"
        else:
            planning_power_source = "configured"
        pass_by_slot, why_by_slot, wh_by_slot = _allocation_slots(load_plan)
        if load_plan.allocations:
            _LOGGER.debug(
                "Load %s planned: %s",
                load.name,
                "; ".join(
                    f"pass {p} from slot {s} ({c} slot(s), {wh:.0f} Wh)"
                    for s, c, p, wh in load_plan.allocations
                ),
            )
        diag = coordinator._load_warning_diag.get(load_plan.load_id, {})
        since = diag.get("since")
        device_disabled = coordinator.load_device_disabled(load_plan.load_id)
        sources_available = load_sources_available(
            coordinator, coordinator.entry.subentries[load_plan.load_id].data
        )
        load_plans[load_plan.load_id] = {
            "name": load.name,
            "storage": asdict(load_plan.storage)
            if load_plan.storage is not None
            else None,
            **input_diagnostics(coordinator, load_plan.load_id),
            **({"device_disabled": True} if device_disabled else {}),
            # Planning availability includes ownership. A handover alone is
            # not evidence of a disconnected device.
            "available": load_state.available and sources_available,
            "sources_available": sources_available,
            "manual_control": (
                not device_disabled
                and not coordinator.load_bm_enabled(load_plan.load_id)
                and load_plan.load_id not in coordinator._unconfirmed_releases
            ),
            "soc_percent": load_state.soc_percent,
            "soc_observation": soc_observations.get(load_plan.load_id),
            "target_soc_percent": load.target_soc_percent
            if load.energy_limited
            else None,
            "observed_power_w": load_state.measured_power_w,
            "not_before": next(
                (
                    state.not_before.isoformat()
                    for state in inputs.load_states
                    if state.load_id == load.load_id and state.not_before is not None
                ),
                None,
            ),
            "execution": execution_by_id[load_plan.load_id],
            "feedin_waiting_for_confirmation": (
                config.feedin.enabled
                and config.feedin.automatic_enabled
                and not load.energy_limited
                and execution_by_id[load_plan.load_id]["confirmation_pending"]
            ),
            # Effective active: whole-slot active_now capped by the frozen
            # sub-hour deadline (F-SUBHOUR R8/R12), so the binary sensor an
            # operator's automation follows flips off at the run's end.
            "active": coordinator._effective_load_active(load_plan, now),
            # F-PREDRAIN-BLOCK: the load's pass-3 block window + the
            # stability-gate progress (None when the plan books none).
            "predrain_block": coordinator._predrain_block_attr(load_plan, inputs),
            "rejected_candidates": [
                {"start": inputs.slots[index].start.isoformat(), "reason": reason}
                for index, reason in load_plan.rejected_candidates
            ],
            "planned_hours": sum(load_plan.schedule),
            "planned_energy_kwh": round(load_plan.planned_energy_wh / 1000.0, 3),
            # Per-load today/tomorrow planned energy (analogous to the
            # aggregate loads_today/tomorrow_kwh) so the card can show a
            # per-load heute/morgen split; `daily` sums to
            # planned_energy_kwh (rounding aside).
            **coordinator._load_per_day_kwh(load_plan, inputs, day_anchor),
            "charging_active": coordinator._load_charging_active.get(load_plan.load_id),
            "power_warning": not device_disabled
            and coordinator._load_power_warning.get(load_plan.load_id, False),
            "expected_power_w": diag.get("expected_w"),
            "measured_power_w": diag.get("measured_w"),
            # F-PLANNER-HONESTY R5: the run-max learned planning power an
            # OFF load is evaluated with (None until the first learned run).
            "learned_power_w": coordinator._load_learned_power_w.get(load_plan.load_id),
            # The exact scalar consumed by this planning run, not merely
            # the persisted learned fallback. During a run the robust live
            # estimate wins; F5 may temporarily supply saturated (~0 W).
            "planning_power_w": round(planning_power_w, 1),
            "planning_power_source": planning_power_source,
            # F-EXECUTOR-GUARDS R8: True while a stale guard holds the load
            # unavailable — the G2 stale-SOC latch (frozen reading during
            # active charging) OR the F4 telemetry-freeze watchdog (SOC and
            # power frozen for hours despite an active recommendation).
            "soc_stale": (
                load_plan.load_id in coordinator._load_soc_stale
                or load_plan.load_id in coordinator._load_freeze_stale
            ),
            "deviating_since": since.isoformat() if since else None,
            "schedule": [
                {
                    "start": slot.start.isoformat(),
                    "end": (
                        slot.start
                        + timedelta(
                            hours=(
                                load_plan.run_hours[slot.index]
                                if load_plan.run_hours
                                else slot.duration
                            )
                        )
                    ).isoformat(),
                    # 1 = direct surplus, 2 = preemptive ("zielbasiert")
                    "pass": pass_by_slot.get(slot.index),
                    # Booked energy of THIS slot (Wh) — the card's hover
                    # readout renders it per lane.
                    "wh": round(wh_by_slot.get(slot.index, 0.0), 1),
                    # Acceptance reason (R14); absent for legacy plans.
                    **(
                        {"why": why_by_slot[slot.index]}
                        if slot.index in why_by_slot
                        else {}
                    ),
                }
                for slot, on in zip(inputs.slots, load_plan.schedule, strict=True)
                if on
            ],
            "managed_by_cascade": (
                next(
                    (
                        cascade.cascade_id
                        for cascade in config.cascades
                        if load_plan.load_id
                        in (
                            *(member.load_id for member in cascade.members),
                            cascade.terminal_load_id,
                        )
                    ),
                    None,
                )
                if load_plan.managed_by_cascade
                else None
            ),
        }
    return load_plans


def _battery_power(slot: HourSlot, flow: HourFlows) -> list[dict[str, Any]]:
    """Keep actual supply edges and both directions, including battery losses."""
    origin = start = fixed_local_time(slot.start)
    segments = flow._battery_segments or (
        (slot.duration, flow.battery_charge_wh, flow.battery_discharge_wh),
    )
    rows: list[dict[str, Any]] = []
    elapsed = charged = drawn = 0.0
    row_hours = 0.0
    for i, (hours, stored, withdrawn) in enumerate(segments):
        elapsed += hours
        charged += stored
        drawn += withdrawn
        end = origin + timedelta(
            hours=elapsed if i + 1 < len(segments) else slot.duration
        )
        # A boundary rounded to the previous microsecond has no width.
        # Carry its energy to the next visible interval.
        if end <= start and (i + 1 < len(segments) or not rows):
            continue
        duration = (end - start).total_seconds() / 3600
        charge, discharge = (
            (charged / duration, drawn / duration) if duration else (0.0, 0.0)
        )
        if rows and (
            not duration
            or (
                abs(rows[-1]["charge_w"] - charge) < 1e-8
                and abs(rows[-1]["discharge_w"] - discharge) < 1e-8
            )
        ):
            last = rows[-1]
            last["end"] = end.isoformat()
            last["charge_w"] = (last["charge_w"] * row_hours + charged) / (
                row_hours + duration
            )
            last["discharge_w"] = (last["discharge_w"] * row_hours + drawn) / (
                row_hours + duration
            )
            row_hours += duration
        else:
            row_hours = duration
            rows.append(
                dict(
                    start=start.isoformat(),
                    end=end.isoformat(),
                    charge_w=charge,
                    discharge_w=discharge,
                )
            )
        start = end
        charged = drawn = 0.0
    return rows


def _forecast_fields(
    coordinator: BatteryManagerCoordinator,
    plan: CyclePlan,
    local_now: datetime,
    trajectory: Trajectory,
    expectation: dict[str, Any] | None,
) -> dict[str, Any]:
    """Project a single accepted dispatch consistently across HA entities."""
    config, inputs, result = plan.config, plan.inputs, plan.result
    capture = plan.snapshot
    soc, profile_diag, forecast_predictions = (
        capture.soc,
        capture.profile_diag,
        capture.forecast_predictions,
    )
    flows = result.trajectory.flows
    soc_forecast = [{"t": local_now.isoformat(), "soc": round(soc, 1)}]
    operating = trajectory is not result.trajectory
    if operating:
        soc_forecast[0]["safety_soc"] = round(soc, 1)
    # F-FEEDIN: the per-slot planned feed-in power rides on each forecast
    # point (only when the schedule is populated — the card renders its
    # lane purely on attribute presence, keeping old backends compatible).
    feedin_schedule = result.feedin_schedule_w
    for i, (slot, flow) in enumerate(zip(inputs.slots, trajectory.flows, strict=True)):
        point = {
            "t": (slot.start + timedelta(hours=slot.duration)).isoformat(),
            "soc": round(flow.soc_end_percent, 1),
        }
        if operating:
            point["safety_soc"] = round(result.trajectory.flows[i].soc_end_percent, 1)
        if config.support.coordinated:
            point["support_mode"] = flow.support_mode
            point["psu24_wh"] = round(flow.psu24_delivered_wh, 2)
            point["psu48_wh"] = round(flow.psu48_delivered_wh, 2)
            point["unserved_dc_wh"] = round(flow.unserved_dc_wh, 2)
        # Grid-support flags for the slot ending at this point, so the card
        # can render a 24 V / 48 V support lane. Only emitted when active,
        # to keep the forecast attribute compact.
        if flow.support_dc24:
            point["dc24"] = True
        if flow.support_dc48:
            point["dc48"] = True
        if feedin_schedule:
            point["feedin"] = round(feedin_schedule[i], 1)
        soc_forecast.append(point)
    sources = profile_sources(forecast_predictions)

    def source_at(start: datetime) -> str:
        return sources.get(
            fixed_local_time(start).replace(minute=0, second=0, microsecond=0),
            "S/S",
        )

    hourly_details = [
        {
            "hour": slot.index,
            "datetime": slot.start.isoformat(),
            "duration_minutes": int(slot.duration * 60),
            "initial_soc_percent": flow.soc_start_percent,
            "final_soc_percent": flow.soc_end_percent,
            "pv_production_wh": slot.pv_wh,
            "ac_consumption_wh": slot.ac_wh + flow.extra_ac_wh,
            "dc_consumption_wh": slot.dc_wh,
            "surplus_load_wh": flow.extra_ac_wh,
            "grid_import_wh": flow.grid_import_wh,
            "grid_export_wh": flow.grid_export_wh,
            "battery_charge_wh": flow.battery_charge_wh,
            "battery_discharge_wh": flow.battery_discharge_wh,
            "inverter_enabled": flow.inverter_on,
            "support_dc24": flow.support_dc24,
            "support_dc48": flow.support_dc48,
            # F-N3 two-bus diagnostics (docs/DC_TOPOLOGY.md).
            "psu48_delivered_wh": flow.psu48_delivered_wh,
            "psu24_delivered_wh": flow.psu24_delivered_wh,
            "psu_grid_import_wh": flow.psu_grid_import_wh,
            "dcdc_input_wh": flow.dcdc_input_wh,
            "dcdc_loss_wh": flow.dcdc_loss_wh,
            "unserved_dc_wh": flow.unserved_dc_wh,
            "gate_open": flow.gate_open,
            "support_mode": flow.support_mode,
            "profile_sources": source_at(slot.start),
        }
        for slot, flow in zip(inputs.slots, trajectory.flows, strict=True)
    ]
    # Consumption forecast for the bundled consumption card (operator
    # request 2026-08-08): per slot the planned consumption in W, split
    # by voltage level. ac_w = base profile + appliance runs (slot.ac_wh);
    # the planned surplus loads ride as their OWN layer (extra_ac_wh).
    # The DC total splits into 24 V rail / native 48 V exactly like the
    # kernel (fixed native48 base first, then dc24_share of the
    # remainder) — an approximation, there is no separate 24 V
    # measurement. src carries the L(earned)/S(tatic) origin per path so
    # the card can tint fallback slots.
    consumption_forecast = []
    for slot, flow, band in zip(
        inputs.slots, trajectory.flows, quantile_band_slots(inputs.slots), strict=True
    ):
        dc_w = slot.dc_wh / slot.duration
        native48_base_w = min(dc_w, config.support.native48_base_w)
        rail_w = (dc_w - native48_base_w) * config.support.dc24_share
        consumption_forecast.append(
            {
                "t": slot.start.isoformat(),
                "duration_h": slot.duration,
                # Preserve actual partial-slot energy. Collapsed or missing
                # bands must not appear as evidence of a certain prediction.
                "pv_wh": slot.pv_wh,
                "pv_p10_wh": slot.pv_p10_wh if band else None,
                "pv_p90_wh": slot.pv_p90_wh if band else None,
                # Stored and withdrawn energy at the battery boundary. The
                # display-only PSU correction below changes neither quantity.
                "battery_charge_wh": flow.battery_charge_wh,
                "battery_discharge_wh": flow.battery_discharge_wh,
                "feedin_wh": flow.feedin_wh,
                "ac_w": round(slot.ac_wh / slot.duration, 1),
                "loads_w": round(flow.extra_ac_wh / slot.duration, 1),
                **project_consumption(slot, flow, config.support, profile_diag),
                "dc24_w": round(rail_w, 1),
                "dc48_w": round(dc_w - rail_w, 1),
                "src": source_at(slot.start),
            }
        )
    grid_forecast = projected_grid(trajectory, consumption_forecast)
    for details, interval, flow, simulated in zip(
        hourly_details,
        consumption_forecast,
        grid_forecast.flows,
        trajectory.flows,
        strict=True,
    ):
        interval["grid_import_wh"] = flow.grid_import_wh
        interval["grid_export_wh"] = flow.grid_export_wh
        interval["grid_export_adjustment_wh"] = (
            flow.grid_export_wh - simulated.grid_export_wh
        )
        details["grid_import_wh"] = flow.grid_import_wh
        details["grid_export_wh"] = flow.grid_export_wh
        details["psu_grid_import_wh"] = flow.psu_grid_import_wh
    daily_surplus = coordinator._daily_surplus_breakdown(inputs, result, grid_forecast)
    estimated = trajectory is result.estimated_trajectory
    window_end = result.estimate_until if estimated else result.psu48_supply_until
    reason = (
        (expectation or {}).get("stop_reason")
        if operating
        else (expectation or {}).get("reason")
    )
    deficits, deficit_total = deficit_diagnostics(
        inputs.slots,
        trajectory,
        config.battery.soc_min_percent,
        basis="conditional"
        if estimated
        else "operating"
        if operating
        else "conservative",
        window_end=datetime.fromtimestamp(window_end, UTC)
        if operating and window_end is not None
        else None,
        stop_reason=reason,
    )
    return {
        "soc_forecast": soc_forecast,
        "soc_expectation": expectation,
        "hourly_details": hourly_details,
        "consumption_forecast": consumption_forecast,
        "battery_power_forecast": [
            row
            for slot, flow in zip(inputs.slots, trajectory.flows, strict=True)
            for row in _battery_power(slot, flow)
        ],
        "market_prices": [
            {
                "start": price.start.isoformat(),
                "end": price.end.isoformat(),
                "eur_per_mwh": price.eur_per_mwh,
            }
            for price in inputs.market_prices
        ],
        "min_soc_forecast_percent": trajectory.min_soc_percent,
        "max_soc_forecast_percent": trajectory.max_soc_percent,
        "hours_to_max_soc": elapsed_to_max(inputs, trajectory)
        if operating
        else result.hours_to_max_soc,
        "grid_import_kwh": round(grid_forecast.total_import_wh / 1000, 3),
        "grid_export_kwh": round(grid_forecast.total_export_wh / 1000, 3),
        "lost_surplus_kwh": round(grid_forecast.total_export_wh / 1000, 3),
        # F-PERDAY-SURPLUS R1: per-calendar-day lost-surplus / import split
        # (single source for the today/tomorrow sensor attributes and the
        # dashboard cards); the sums equal the totals above (rounding aside).
        "daily_surplus": daily_surplus,
        "coordinated_support": {
            **getattr(coordinator, "_coordinated_support_diag", {}),
            "enabled": config.support.coordinated,
            "forecast_mode": flows[0].support_mode if flows else "unknown",
            "forecast_unserved_dc_wh": round(
                sum(f.unserved_dc_wh for f in trajectory.flows), 2
            ),
            "deficit_intervals": deficits,
            "deficit_total_wh": deficit_total,
            "psu48_power_source": (
                "estimate"
                if estimated
                else inputs.psu48_supply.kind
                if operating and inputs.psu48_supply
                else "unknown"
            ),
            "manual_requests": dict(coordinator._support_manual),
            "migration": dict(coordinator._support_migration),
        },
    }


def publish(
    coordinator: BatteryManagerCoordinator, plan: CyclePlan, decision: ControlDecision
) -> dict[str, Any]:
    """Publish diagnostics only after actuator processing and evidence revalidation."""
    config, inputs, result = plan.config, plan.inputs, plan.result
    capture = plan.snapshot
    now = capture.now
    floor_guard = decision.floor_guard
    appliance_signature, feedin_delivered_at_capture = (
        capture.appliance_signature,
        capture.feedin_delivered_wh,
    )
    load_plans = _load_plans(coordinator, plan)
    trajectory = result.trajectory
    soc_expectation = None
    if config.support.adaptive_voltage_gate:
        trajectory, soc_expectation = published_supply_forecast(
            coordinator, inputs, result, dt_util.now()
        )
    outlook = (
        coordinator.voltage_gate.outlook.publish(
            inputs, result, config.support, dt_util.now()
        )
        if config.support.adaptive_voltage_gate
        else None
    )
    local_now = fixed_local_time(now)
    if (
        outlook is not None
        and outlook["status"] == "estimated"
        and result.estimated_trajectory is not None
    ):
        # The measurement may be revoked between plan publications.
        # Keep a matching conservative projection with no evidence credit.
        fallback = _forecast_fields(
            coordinator,
            plan,
            local_now,
            result.trajectory,
            {
                "status": "unqualified",
                "reason": "supply_evidence_changed",
            },
        )
        projection = _forecast_fields(
            coordinator,
            plan,
            local_now,
            result.estimated_trajectory,
            {
                "status": "available",
                "basis": "conditional",
                "operating_forecast": True,
                "end_at": dt_util.as_local(
                    datetime.fromtimestamp(outlook["end_at"], UTC)
                ).isoformat(),
                "end_soc": outlook["end_soc"],
                "stop_reason": outlook["reason"],
            },
        )
        projection["_outlook_fallback"] = fallback
        for key in ("grid_import_kwh", "grid_export_kwh"):
            outlook[key] = projection[key]
    else:
        projection = _forecast_fields(
            coordinator, plan, local_now, trajectory, soc_expectation
        )
    projection["coordinated_support"].update(
        coordinator.dc24_stability.supply_diagnostics(dt_util.utcnow().timestamp())
    )
    # F-REALIZED-SURPLUS: advance the measured day counters (export meter,
    # per-load energy counters, feed-in integral) against the fresh
    # per-day forecast, so the `realized` block below can mix Ist +
    # Restprognose. Runs every successful cycle; None without an export
    # meter (the key then stays absent — backend-compat).
    # Telemetry may already have booked newer meter readings while the
    # CPU worker ran. Account live readings at publication, not capture.
    published_at = dt_util.now()
    realized = coordinator._update_realized_surplus(
        published_at, projection["daily_surplus"]
    )
    coordinator._planned_feedin_delivered_wh = feedin_delivered_at_capture
    coordinator._planned_appliance_signature = appliance_signature
    coordinator.appliances.plan_updated(
        result, inputs, floor_guard, config, appliance_signature
    )
    scores = coordinator.voltage_gate.outlook.scores
    if outlook is not None and outlook["status"] == "estimated":
        scores.record(
            projection["soc_forecast"],
            outlook,
            dt_util.utcnow().timestamp(),
            config.battery.capacity_wh,
        )
    return _payload(
        coordinator,
        plan,
        decision,
        load_plans,
        local_now,
        outlook,
        scores.report(),
        projection,
        realized,
    )


def _payload(
    coordinator: BatteryManagerCoordinator,
    plan: CyclePlan,
    decision: ControlDecision,
    load_plans: dict[str, dict[str, Any]],
    local_now: datetime,
    outlook: dict[str, Any] | None,
    validation: dict[str, Any],
    projection: dict[str, Any],
    realized: dict[str, Any] | None,
) -> dict[str, Any]:
    config, inputs, result = plan.config, plan.inputs, plan.result
    capture = plan.snapshot
    now, soc, forecasts, market_diag = (
        capture.now,
        capture.soc,
        capture.forecasts,
        capture.market_diag,
    )
    appliance_runs, profile_diag = capture.appliance_runs, capture.profile_diag
    threshold, recommendation, floor_guard = (
        decision.threshold,
        decision.recommendation,
        decision.floor_guard,
    )
    return {
        "valid": True,
        "last_update": now,
        "outlook_validation": validation,
        "plan_metadata": dict(coordinator._plan_metadata),
        "inverter_control": coordinator.inverter_control_snapshot(),
        # Publications can arrive during CPU work. Their age is measured
        # at publication of the result, not at the older plan-input time.
        "source_health": coordinator.source_health_snapshot(
            dt_util.utcnow(), market_diag
        ),
        "input_soc_percent": soc,
        "input_forecasts_kwh": forecasts,
        "soc_threshold_percent": threshold,
        "inverter_recommendation": recommendation,
        # G4 floor guard: surfaced for diagnostics and operator automations.
        "floor_guard_active": floor_guard,
        **projection,
        # F-REALIZED-SURPLUS: measured day counters + Ist/forecast mixes
        # (only with an export meter configured — see above).
        **({"realized": realized} if realized is not None else {}),
        # F-PREDRAIN diagnostics (docs/F-PREDRAIN.md §3.5) for the SOC-forecast
        # sensor (WP4): per-day PV source, the traded import, the stressed
        # reserve and the derived per-day PV-window end hours.
        "pv_source": dict(coordinator._pv_source_by_day),
        # F-QUANTILE-BANDS R7: per-day band coverage of daylight slots, so
        # the maturing P10/P90 evidence is observable from the sensor.
        "quantile_coverage": coordinator._quantile_coverage(inputs),
        "import_trade_used_wh": round(result.import_trade_used_wh, 1),
        "stressed_min_soc": (
            round(result.stressed_min_soc_percent, 2)
            if result.stressed_min_soc_percent is not None
            else None
        ),
        # F-NIGHT-RESCUE R7: end of the merge-bounded T* horizon (null =
        # full-horizon scan) — makes 04:13-class threshold jumps explicable.
        "threshold_horizon_end": (
            result.threshold_horizon_end.isoformat()
            if result.threshold_horizon_end is not None
            else None
        ),
        # Full-episode stressed export behind the T* terminal-credit ramp.
        # Unlike the horizon end this remains informative below 250 Wh.
        "threshold_merge_margin_wh": round(result.threshold_merge_margin_wh, 1),
        "pv_window_ends": dict(result.pv_window_ends),
        "feedin_decisions": [
            {"start": inputs.slots[i].start.isoformat(), "reason": reason}
            for i, reason in result.feedin_decisions
        ],
        "load_plans": load_plans,
        "cascade_plans": coordinator.cascade_manager.payload(
            result, config, inputs.slots
        ),
        # Detected appliance runs (washer, dishwasher, …) for the forecast
        # card: they already shape the AC consumption forecast but were
        # invisible on the card (operator request 2026-08-08). One block
        # per run: now -> now + remaining_hours, carrying the remaining
        # energy like a load slot's `wh`.
        "appliance_plans": [
            {
                "appliance_id": run.appliance_id,
                "name": coordinator.entry.subentries[run.appliance_id].title,
                "active": True,
                "schedule": [
                    {
                        "start": local_now.isoformat(),
                        "end": (
                            local_now + timedelta(hours=run.remaining_hours)
                        ).isoformat(),
                        "wh": round(run.remaining_energy_wh, 1),
                    }
                ],
            }
            for run in appliance_runs
            if run.appliance_id in coordinator.entry.subentries
        ],
        "soc_outlook": outlook,
        "switching_schedule": [
            {
                "start": interval.start.isoformat(),
                "end": interval.end.isoformat(),
                "inverter_on": interval.inverter_on,
                "dc24_on": interval.support_dc24,
                "dc48_on": interval.support_dc48,
            }
            for interval in switching_schedule(inputs.slots, result.trajectory.flows)
        ],
        # Static planning context for the bundled forecast card
        "plan_params": {
            "battery_min_soc_percent": config.battery.soc_min_percent,
            "battery_max_soc_percent": config.battery.soc_max_percent,
            "inverter_min_soc_percent": config.control.inverter_min_soc_percent,
            "soc_buffer_percent": config.control.soc_buffer_percent,
        },
        # G4: while the floor guard is active an appliance start would run
        # grid-fed too — the advisory must not invite one.
        "appliance_windows": {
            k: (bool(v) and not floor_guard)
            for k, v in result.appliance_windows.items()
        },
        "support_dc24": coordinator.support_active("dc24"),
        "support_dc48": coordinator.support_active("dc48"),
        "support_dc24_mode": "manual"
        if coordinator._support_manual["dc24"]
        else "auto",
        "support_dc48_mode": "manual"
        if coordinator._support_manual["dc48"]
        else "auto",
        # F-FEEDIN R7: executor mode for the feed-in mode sensor (mirrors
        # the support mode keys above).
        "feedin_mode": (
            SUPPORT_MODE_MANUAL if coordinator.feedin_manual() else SUPPORT_MODE_AUTO
        ),
        "support_dc48_controller": dict(coordinator._dc48_ctrl_diag),
        "reserve": dict(coordinator._reserve_diag),
        "live_ac": dict(coordinator.live_ac.diagnostics),
        "load_grid_guard": grid_guard_diagnostic(coordinator),
        "consumption_profile": profile_diag,
        "gate_calibration": coordinator._gate_calibration_diag(config),
    }
