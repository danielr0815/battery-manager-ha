"""The published operating plan uses qualified PSU supply without actuator credit."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from core.model import (
    ApplianceRun,
    HourSlot,
    OutlookBridge,
    OutlookReturnEvidence,
    OutlookSupportBand,
    PlanInputs,
    Psu48SupplyEvidence,
    ReserveParams,
    SocCoordinateSnapshot,
    SupplyEstimate,
    SupportParams,
    SystemConfig,
    VoltageGateBand,
)
from core.optimize import plan
from core.psu_supply import operating_supply
from core.replay import decode, encode, recording, replay
from core.reserve_energy import FLOW_EPSILON_WH
from core.series import build_slots
from core.simulate import simulate, step_hour

NOW = datetime(2026, 11, 20, 0, 42, 38, 419902, UTC)
AT = NOW.timestamp()


def plant(*, reserve=True, forced=True, **kwargs):
    return SystemConfig(
        reserve=ReserveParams(enabled=reserve),
        support=replace(
            SupportParams(
                configured=True,
                coordinated=True,
                adaptive_voltage_gate=True,
                dc24_active=True,
                dc48_active=True,
                dc24_forced_on=forced,
                dc48_forced_on=forced,
                native48_base_w=35,
                psu48_bus_voltage_v=49.49,
                psu48_live_until=AT + 300,
                psu48_max_power_w=49.56 * 1.15,
                psu48_eta=0.89,
            ),
            **kwargs,
        ),
    )


def evidence(**changes):
    return replace(
        Psu48SupplyEvidence(AT, 6 * 3600, AT + 5 * 3600, "night", 0.04275), **changes
    )


def test_solar_covered_native_load_releases_48v_while_24v_holds_reserve():
    now = NOW.replace(hour=11, minute=0, second=0, microsecond=0)
    inputs = PlanInputs(now, 19, (HourSlot(0, now, 1, 11, 185, 0, 149),))
    flows = []
    for previously_on in (False, True):
        config = plant(
            forced=False,
            dc48_active=previously_on,
            native48_base_w=43,
            dcdc_eta=0.93,
            psu24_eta=0.89,
            psu48_bus_voltage_v=49.4,
            psu48_live_until=now.timestamp() + 300,
        )
        result = plan(config, inputs)
        assert result.support_dc24_now
        assert not result.support_dc48_now
        flow = result.trajectory.flows[0]
        assert flow.support_dc48_requested is False
        assert flow.psu24_delivered_wh == pytest.approx(106)
        assert flow.psu48_delivered_wh == 0
        assert flow.battery_charge_wh > flow.battery_discharge_wh
        assert flow.unserved_dc_wh == 0
        flows.append(flow)

    before_off, before_on = flows
    assert before_off.grid_import_wh == pytest.approx(before_on.grid_import_wh)
    assert before_off.battery_charge_wh == pytest.approx(before_on.battery_charge_wh)
    assert before_off.battery_discharge_wh == pytest.approx(
        before_on.battery_discharge_wh
    )


def make_inputs(hours=3, *, soc=68, first_seconds=3600, supply=None):
    start = NOW
    slots = []
    for index in range(hours):
        elapsed = first_seconds if index == 0 else 3600
        duration = elapsed / 3600
        slots.append(
            HourSlot(
                index, start, duration, start.hour, 0.0, 200 * duration, 60 * duration
            )
        )
        start += timedelta(seconds=elapsed)
    return PlanInputs(NOW, soc, tuple(slots), psu48_supply=supply)


@pytest.mark.parametrize("reserve", [False, True])
@pytest.mark.parametrize("edge_offset", [-0.001, 0.0, 0.001])
def test_psu_milliseconds_at_five_minute_edge(reserve, edge_offset):
    seconds = 300 + edge_offset
    config = plant(reserve=reserve)
    before = make_inputs(first_seconds=1041.580098)
    boundary = (NOW + timedelta(seconds=seconds)).timestamp()
    after = replace(before, psu48_supply=evidence(valid_until=boundary))
    conservative = plan(config, before)
    result = plan(config, after)
    operating = result.operating_trajectory
    assert operating is not None
    assert result.trajectory == conservative.trajectory
    assert result.load_plans == conservative.load_plans
    assert result.inverter_on == conservative.inverter_on
    assert result.psu48_supply_stop_reason == "supply_evidence_ends"
    assert result.psu48_supply_until == boundary
    assert result.psu48_supply_end_soc == pytest.approx(
        68 - 0.04275 * seconds / 3600 / 0.97 / 50
    )
    assert operating.flows[0].psu48_delivered_wh == pytest.approx(
        (35 - 0.04275) * seconds / 3600, abs=1e-10
    )
    assert operating.flows[0].psu48_battery_charge_wh == 0
    elapsed = 0.0
    for hours, charged, drawn in operating.flows[0]._battery_segments:
        assert charged == 0
        expected = 0.04275 if elapsed + 1e-6 < seconds else 35
        assert drawn / hours == pytest.approx(expected / 0.97)
        elapsed += hours * 3600
    assert elapsed == pytest.approx(1041.580098)
    assert all(flow.psu48_delivered_wh == 0 for flow in operating.flows[1:])
    assert (
        operating.total_import_wh - result.trajectory.total_import_wh
        == pytest.approx((35 - 0.04275) * seconds / 3600 / 0.89)
    )


def test_multi_hour_dark_horizon_and_soc_coordinate_are_independent_of_delivery():
    config = plant(forced=False)
    inputs = make_inputs(hours=5, first_seconds=1041.580098, supply=evidence())
    base = plan(config, inputs)
    assert base.operating_trajectory is not None
    assert base.psu48_supply_stop_reason == "forecast_ends"
    assert base.psu48_supply_until == inputs.slots[-1].start.timestamp() + 3600
    for slot, guard, nominal in zip(
        inputs.slots,
        base.trajectory.flows,
        base.operating_trajectory.flows,
        strict=True,
    ):
        assert guard.battery_discharge_wh == pytest.approx(35 * slot.duration / 0.97)
        assert nominal.battery_discharge_wh == pytest.approx(
            0.04275 * slot.duration / 0.97
        )
        assert nominal.battery_charge_wh == 0
        assert nominal.psu48_delivered_wh == pytest.approx(
            (35 - 0.04275) * slot.duration
        )
        assert nominal.grid_import_wh - guard.grid_import_wh == pytest.approx(
            nominal.psu48_delivered_wh / 0.89
        )
        assert nominal.switching_schedule == guard.switching_schedule
    shifted = plan(config, replace(inputs, start_soc_percent=72))
    assert shifted.operating_trajectory is not None
    assert shifted.operating_trajectory.flows[0].psu48_delivered_wh == pytest.approx(
        base.operating_trajectory.flows[0].psu48_delivered_wh
    )
    assert not shifted.inverter_on
    held = plan(
        plant(),
        replace(inputs, soc_coordinate=SocCoordinateSnapshot(phase="reconciling")),
    )
    assert held.operating_trajectory is not None
    assert held.operating_trajectory.flows[0].psu48_delivered_wh == pytest.approx(
        base.operating_trajectory.flows[0].psu48_delivered_wh
    )
    assert not held.inverter_on
    assert simulate(
        config, inputs, 100, pv_scale=(0.8,) * len(inputs.slots)
    ) == simulate(
        config,
        replace(inputs, psu48_supply=None),
        100,
        pv_scale=(0.8,) * len(inputs.slots),
    )


def test_evidence_cannot_resume_after_relay_cycle():
    config = plant(
        forced=False,
        psu48_gate_bands=(
            VoltageGateBand(0.25, 1, 69.5, 69.5, 69.8, valid_until=AT + 3600 * 4),
        ),
    )
    result = plan(config, make_inputs(soc=70, supply=evidence()))
    assert result.operating_trajectory is not None
    assert result.psu48_supply_until == AT + 300
    assert result.psu48_supply_stop_reason == "topology_changed"
    assert result.trajectory.flows[1].support_dc48
    assert result.operating_trajectory.flows[1].psu48_delivered_wh == 0


def test_direct_evidence_is_capped_at_native_load_and_exact_at_battery_floor():
    seconds = 299.999
    boundary = NOW + timedelta(seconds=seconds)
    result = plan(
        plant(),
        make_inputs(
            soc=5,
            supply=evidence(
                kind="direct", power_w=45, valid_until=boundary.timestamp()
            ),
        ),
    )
    assert result.operating_trajectory is not None
    flow = result.operating_trajectory.flows[0]
    assert flow.unserved_dc_wh == pytest.approx(35 * (3600 - seconds) / 3600)
    assert flow.dc_deficit_intervals[0].start == boundary
    assert flow.psu48_delivered_wh == pytest.approx(35 * seconds / 3600)
    assert flow.battery_charge_wh == flow.battery_discharge_wh == 0


@pytest.mark.parametrize("kind", ["night", "grid_import"])
def test_indirect_positive_residual_needs_stored_energy_at_plan_start(kind):
    supply = evidence(kind=kind, power_w=10, grid_import_w=200, grid_setpoint_w=0)
    result = plan(plant(), make_inputs(soc=5, supply=supply))
    assert result.operating_trajectory is None
    assert result.psu48_supply_until is None
    assert result.psu48_supply_stop_reason == "net_storage_limit"


def test_indirect_prefix_ends_at_floor_within_partial_slot_and_cannot_restart():
    first_seconds = 1980
    floor_seconds = 5 * 0.97 / 10 * 3600
    inputs = make_inputs(
        soc=5.1, first_seconds=first_seconds, supply=evidence(power_w=10)
    )
    first, second, third = inputs.slots
    result = plan(
        plant(), replace(inputs, slots=(first, replace(second, pv_wh=650), third))
    )
    assert result.operating_trajectory is not None
    boundary = NOW + timedelta(seconds=floor_seconds)
    assert result.psu48_supply_until == boundary.timestamp()
    assert result.psu48_supply_end_soc == pytest.approx(5)
    assert result.psu48_supply_stop_reason == "net_storage_limit"
    floor, recharge, after = result.operating_trajectory.flows
    assert floor.psu48_delivered_wh == pytest.approx(25 * floor_seconds / 3600)
    assert floor.battery_discharge_wh == pytest.approx(5)
    assert floor.unserved_dc_wh == pytest.approx(
        35 * (first_seconds - floor_seconds) / 3600
    )
    first_unserved = next(
        interval.start
        for interval in floor.dc_deficit_intervals
        if interval.unserved_dc_wh > FLOW_EPSILON_WH
    )
    assert first_unserved == boundary
    assert recharge.soc_end_percent > 5
    assert after.psu48_delivered_wh == 0


@pytest.mark.parametrize("kind,power,delivery", [("night", 0, 35), ("direct", 25, 25)])
def test_independent_dc_coverage_can_continue_at_floor(kind, power, delivery):
    result = plan(
        plant(), make_inputs(hours=1, soc=5, supply=evidence(kind=kind, power_w=power))
    )
    assert result.operating_trajectory is not None
    assert result.psu48_supply_until == AT + 3600
    assert result.psu48_supply_stop_reason == "forecast_ends"
    (flow,) = result.operating_trajectory.flows
    assert flow.psu48_delivered_wh == pytest.approx(delivery)
    assert flow.unserved_dc_wh == pytest.approx(35 - delivery)
    assert flow.battery_discharge_wh == flow.battery_charge_wh == 0


def test_grid_import_uses_upper_pv_and_is_bounded_by_observation_capture():
    supply = evidence(
        kind="grid_import", grid_import_w=230, grid_setpoint_w=40, captured_at=AT - 10
    )
    inputs = make_inputs(first_seconds=1800, supply=supply)
    first, second, *later = inputs.slots
    first = replace(first, pv_wh=20, pv_p90_wh=45)
    second = replace(second, pv_wh=20, pv_p90_wh=115)
    qualified = plan(plant(), replace(inputs, slots=(first, second, *later)))
    assert qualified.operating_trajectory is not None
    assert qualified.psu48_supply_until == AT + 1800
    assert qualified.psu48_supply_stop_reason == "net_grid_plan_margin_not_met"
    middle_clear = plan(plant(), inputs)
    assert middle_clear.operating_trajectory is not None
    assert middle_clear.psu48_supply_until == AT + 3590
    assert middle_clear.psu48_supply_stop_reason == "supply_evidence_ends"


@pytest.mark.parametrize("base_w", [0, 75])
def test_grid_import_forecast_margin_excludes_short_running_appliance(base_w):
    now = NOW.replace(hour=23, minute=0, second=0, microsecond=0)
    config = plant()
    inputs = build_slots(
        config,
        now,
        68,
        [0],
        ac_load_w=(base_w,),
        dc_load_w=(60,),
        appliance_runs=(ApplianceRun("washer", 100, 0.1),),
    )
    assert inputs.slots[0].ac_wh == base_w + 100
    supply = evidence(
        kind="grid_import",
        captured_at=now.timestamp(),
        valid_until=now.timestamp() + 3600,
        grid_import_w=200,
        grid_setpoint_w=0,
    )
    result = plan(config, replace(inputs, psu48_supply=supply))
    if not base_w:
        assert result.operating_trajectory is None
        assert result.psu48_supply_stop_reason == "net_grid_plan_margin_not_met"
    else:
        assert result.operating_trajectory is not None
        assert result.psu48_supply_until == now.timestamp() + 3600
        assert result.operating_trajectory.total_import_wh == pytest.approx(
            base_w + 100 + 25 + (35 - supply.power_w) / 0.89
        )


@pytest.mark.parametrize(
    "updates,reason",
    [
        ({"captured_at": AT - 31}, "supply_evidence_stale"),
        ({"captured_at": AT + 0.1}, "supply_evidence_stale"),
        ({"observed_seconds": 1799}, "supply_evidence_short"),
        ({"valid_until": AT}, "supply_evidence_ends"),
        ({"power_w": 35}, "no_positive_delivery"),
        ({"power_w": 36}, "supply_power_implausible"),
        ({"kind": "direct", "power_w": 70}, "supply_power_implausible"),
        ({"kind": "grid_import"}, "net_grid_plan_margin_not_met"),
        (
            {"kind": "grid_import", "grid_import_w": 50, "grid_setpoint_w": 0},
            "net_grid_plan_margin_not_met",
        ),
    ],
)
def test_evidence_ineligible_at_plan_start(updates, reason):
    result = plan(plant(), make_inputs(supply=evidence(**updates)))
    assert result.operating_trajectory is None
    assert result.psu48_supply_until is None
    assert result.psu48_supply_stop_reason == reason


def test_dwell_load_and_source_availability_prevent_start():
    inputs = make_inputs(supply=evidence())
    result = plan(plant(), replace(inputs, recharge_required_ac_wh=(15, 0, 0)))
    assert result.operating_trajectory is None
    assert result.psu48_supply_stop_reason == "additional_load"
    result = plan(plant(dc48_active=False), inputs)
    assert result.psu48_supply_stop_reason == "no_matching_plan_window"
    result = plan(plant(psu24_max_power_w=20), inputs)
    assert result.psu48_supply_stop_reason == "topology_changed"


def test_night_credit_stops_at_native_load_or_solar_change_and_settles_later_clip():
    inputs = make_inputs(soc=94, supply=evidence())
    first, second, third = inputs.slots
    config = plant()
    dropped = plan(
        config, replace(inputs, slots=(first, replace(second, dc_wh=30), third))
    )
    assert dropped.psu48_supply_stop_reason == "native_load_changed"
    sun = plan(
        config,
        replace(
            inputs, slots=(first, replace(second, pv_wh=700, pv_p90_wh=800), third)
        ),
    )
    assert sun.operating_trajectory is not None
    assert sun.psu48_supply_stop_reason == "pv_window"
    assert sun.psu48_supply_until == second.start.timestamp()
    assert sun.operating_trajectory.flows[2].psu48_delivered_wh == 0
    assert sun.operating_trajectory.end_soc_percent == pytest.approx(
        sun.trajectory.end_soc_percent
    )
    assert (
        sun.operating_trajectory.total_export_wh - sun.trajectory.total_export_wh
        == pytest.approx(
            (35 - 0.04275) / 0.97 / config.battery.eta_charge / config.charger.eta
        )
    )


def test_legacy_defaults_and_evidence_roundtrip():
    config, inputs = plant(), make_inputs(supply=evidence())
    encoded = recording(config, inputs, plan(config, inputs))
    recomputed, matches = replay(encoded)
    assert recomputed.operating_trajectory is not None
    assert matches
    payload = encode(inputs)
    del payload["fields"]["psu48_supply"]
    assert decode(payload).psu48_supply is None


@pytest.mark.parametrize(
    "change",
    ["inverter_limit", "inverter_floor", "additional_load", "gap", "pv_charge"],
)
def test_fixed_dispatch_after_exact_fragment_keeps_commanded_power(change):
    config = plant()
    floor_limited = change == "inverter_floor"
    inputs = make_inputs(hours=1, soc=20.1 if floor_limited else 68, supply=evidence())
    (slot,) = inputs.slots
    # A dispatch split outside the normal five-minute control grid retains
    # the actual requested power and bus states on each side of its edge.
    hours = 14 / 60
    edge = NOW + timedelta(minutes=14)
    first = replace(
        slot, duration=hours, ac_wh=slot.ac_wh * hours, dc_wh=slot.dc_wh * hours
    )
    before = step_hour(
        config,
        inputs.start_soc_percent,
        first,
        100,
        dc24_from_grid=True,
        dc48_support=True,
    )
    tail = replace(
        slot,
        start=edge,
        duration=1 - hours,
        ac_wh=slot.ac_wh * (1 - hours),
        dc_wh=slot.dc_wh * (1 - hours),
    )
    if change == "gap":
        tail = replace(tail, start=edge + timedelta(milliseconds=1))
    if change == "pv_charge":
        tail = replace(tail, pv_wh=400)
    on = change in ("inverter_limit", "inverter_floor")
    limit = 20.0 if on else 0.0
    after = step_hour(
        config,
        before.soc_end_percent,
        tail,
        0 if on else 100,
        extra_ac_wh=3.0 if change in ("inverter_limit", "additional_load") else 0.0,
        dc24_from_grid=not on,
        dc48_support=not on,
        feedin_wh=7.0 if change == "pv_charge" else 0.0,
        inverter_limit_w=limit,
    )
    plain = plan(config, replace(inputs, psu48_supply=None))
    trajectory = replace(
        plain.trajectory, _dispatch=(((first, before, 0.0), (tail, after, limit)),)
    )
    result = operating_supply(config, inputs, replace(plain, trajectory=trajectory))
    assert result.operating_trajectory is not None
    assert not result.trajectory._dispatch
    assert result.psu48_supply_until == edge.timestamp()
    assert (
        result.psu48_supply_stop_reason
        == {
            "inverter_limit": "topology_changed",
            "inverter_floor": "topology_changed",
            "additional_load": "additional_load",
            "gap": "no_matching_plan_window",
            "pv_charge": "pv_window",
        }[change]
    )
    (flow,) = result.operating_trajectory.flows
    assert flow.inverter_output_wh == pytest.approx(after.inverter_output_wh)
    if floor_limited:
        assert result.psu48_supply_end_soc > config.control.inverter_min_soc_percent
        assert flow.inverter_output_wh == 0
    elif on:
        assert flow.inverter_output_wh == pytest.approx(20 * (1 - hours))
    assert flow.extra_ac_wh == after.extra_ac_wh
    assert flow.feedin_wh == after.feedin_wh


@pytest.mark.parametrize(
    "change", [{"kind": "unknown"}, {"power_w": -1}, {"valid_until": AT - 1}]
)
def test_invalid_evidence_contract(change):
    with pytest.raises(ValueError):
        evidence(**change)
    with pytest.raises(ValueError):
        make_inputs(supply=True)


@pytest.mark.parametrize("reserve", [True, False])
def test_estimated_supply_is_separate_and_replays_the_same_dispatch(reserve):
    config = plant(reserve=reserve)
    before = make_inputs(hours=5, first_seconds=1200)
    estimate = SupplyEstimate(AT, 1800, AT + 7200, 2.5, AT - 1800, 180, 0)
    with pytest.raises(ValueError, match="conditional PSU"):
        replace(before, supply_estimate=evidence())
    original = plan(config, before)
    current = plan(config, replace(before, supply_estimate=estimate))
    assert current.trajectory == original.trajectory
    assert current.load_plans == original.load_plans
    assert current.operating_trajectory is None
    assert current.estimate_until == AT + 7200
    assert current.estimate_end_soc == pytest.approx(68 - 5 / 48.5)
    assert (
        current.estimated_trajectory.end_soc_percent
        - original.trajectory.end_soc_percent
        == pytest.approx(65 / 48.5)
    )
    assert (
        current.estimated_trajectory.total_import_wh
        - original.trajectory.total_import_wh
        == pytest.approx(65 / 0.89)
    )
    assert current.hours_to_max_soc == pytest.approx(1 / 3, abs=1e-6)
    assert decode(encode(estimate)) == estimate
    real = plan(
        config, replace(before, supply_estimate=estimate, psu48_supply=evidence())
    )
    assert real.operating_trajectory and real.estimated_trajectory is not None
    direct = plan(
        config,
        replace(
            before,
            supply_estimate=estimate,
            psu48_supply=evidence(kind="direct", power_w=35),
        ),
    )
    assert direct.operating_trajectory and direct.estimated_trajectory is None
    with pytest.raises(ValueError):
        replace(estimate, power_w=-1)


@pytest.mark.parametrize("residual_w", [0, 2.5])
def test_estimated_supply_continues_at_low_soc_beyond_two_days(residual_w):
    config = plant()
    qualified = evidence(kind="grid_import", grid_import_w=200, grid_setpoint_w=0)
    inputs = make_inputs(hours=50, soc=22, first_seconds=1200, supply=qualified)
    hours = 49 + 1 / 3
    end = AT + hours * 3600
    estimate = SupplyEstimate(AT, 1800, end, residual_w, AT - 1800, 200, 0)
    before = plan(config, inputs)
    after = plan(config, replace(inputs, supply_estimate=estimate))
    assert (
        replace(
            after,
            estimated_trajectory=None,
            estimate_until=None,
            estimate_end_soc=None,
            estimate_stop=None,
        )
        == before
    )
    assert before.psu48_supply_until == AT + 3600
    assert before.trajectory.end_soc_percent == 5
    assert after.estimate_until == end
    assert after.estimate_stop == "forecast_ends"
    assert after.estimate_end_soc == pytest.approx(22 - residual_w * hours / 48.5)
    scenario = after.estimated_trajectory
    assert scenario is not None
    assert scenario.end_soc_percent == after.estimate_end_soc
    assert (
        scenario.total_import_wh - before.trajectory.total_import_wh
        == pytest.approx((35 - residual_w) * hours / 0.89)
    )
    for slot, fixed, settled in zip(
        inputs.slots, before.trajectory.flows, scenario.flows, strict=True
    ):
        assert settled.switching_schedule == fixed.switching_schedule
        assert settled.psu48_delivered_wh == pytest.approx(
            (35 - residual_w) * slot.duration
        )


@pytest.mark.parametrize("limit", ["explicit_validity", "soc_floor"])
def test_estimated_supply_can_end_inside_a_slot_after_24_hours(limit):
    config = plant()
    inputs = make_inputs(hours=50, soc=22, first_seconds=1200)
    valid_until = AT + 49 * 3600 + 1200
    if limit == "explicit_validity":
        residual_w = 2.5
        seconds = 31 * 3600 + 780
        valid_until = AT + seconds
        expected_reason = "supply_evidence_ends"
    else:
        residual_w = 20
        seconds = 17 * 48.5 / residual_w * 3600
        expected_reason = "net_storage_limit"
    estimate = SupplyEstimate(AT, 1800, valid_until, residual_w, AT - 1800, 200, 0)
    result = plan(config, replace(inputs, supply_estimate=estimate))
    assert result.estimate_until == AT + seconds
    assert result.estimate_stop == expected_reason
    assert result.estimate_end_soc == pytest.approx(
        22 - residual_w * seconds / 3600 / 48.5
    )
    scenario = result.estimated_trajectory
    assert scenario is not None
    for slot, flow in zip(inputs.slots, scenario.flows, strict=True):
        supplied_hours = min(
            slot.duration, max(0, (AT + seconds - slot.start.timestamp()) / 3600)
        )
        assert flow.psu48_delivered_wh == pytest.approx(
            (35 - residual_w) * supplied_hours
        )


@pytest.mark.parametrize("start_soc", [11, 22])
@pytest.mark.parametrize(
    "change,reason",
    [
        ("native", "native_load_changed"),
        ("rail", "topology_changed"),
        ("recharge", "additional_load"),
    ],
)
def test_late_change_ends_estimate_and_replays_later_dispatch(
    change, reason, start_soc
):
    config = plant(psu24_max_power_w=45)
    inputs = make_inputs(hours=50, soc=start_soc, first_seconds=1200)
    index = 37
    slots = list(inputs.slots)
    recharge = ()
    if change == "recharge":
        recharge = (0,) * index + (25,) + (0,) * (len(slots) - index - 1)
    else:
        slots[index] = replace(slots[index], dc_wh=30 if change == "native" else 95)
    # A solar peak after the interruption can still charge from the SOC
    # preserved earlier in the estimate, and export the charger surplus.
    slots[index + 1] = replace(slots[index + 1], pv_wh=8000, pv_p90_wh=8000)
    inputs = replace(inputs, slots=tuple(slots), recharge_required_ac_wh=recharge)
    estimate = SupplyEstimate(AT, 1800, AT + 49 * 3600 + 1200, 0, AT - 1800, 200, 0)
    guard = plan(config, inputs)
    result = plan(config, replace(inputs, supply_estimate=estimate))
    scenario = result.estimated_trajectory
    assert scenario is not None
    assert result.estimate_until == slots[index].start.timestamp()
    assert result.estimate_stop == reason
    assert result.estimate_end_soc == start_soc
    assert scenario.flows[index].soc_start_percent == start_soc
    assert scenario.flows[index - 1].psu48_delivered_wh == pytest.approx(35)
    assert all(f.psu48_delivered_wh == 0 for f in scenario.flows[index:])
    assert [f.switching_schedule for f in scenario.flows] == [
        f.switching_schedule for f in guard.trajectory.flows
    ]
    assert scenario.flows[index + 1].battery_charge_wh > 0
    assert scenario.flows[index + 1].grid_export_wh > 0


@pytest.mark.parametrize("month,pv", [(12, 0.5), (4, 5.5), (7, 13), (10, 4)])
@pytest.mark.parametrize(("start_soc", "residual_w"), [(11, 0), (22, 2.5)])
def test_seasonal_outlook_keeps_accepted_commands_and_budget(
    month, pv, start_soc, residual_w
):
    import json
    from pathlib import Path
    from zoneinfo import ZoneInfo

    raw = json.loads(
        (Path(__file__).parent / "fixtures/reserve_oct05_evening.json").read_text()
    )
    original = decode(raw["config"])
    now = datetime(2026, month, 1, 18, tzinfo=ZoneInfo("Europe/Berlin"))
    at = now.timestamp()
    cfg = replace(
        original,
        support=replace(
            original.support,
            adaptive_voltage_gate=True,
            dc24_active=True,
            dc48_active=True,
            psu48_bus_voltage_v=49.45,
            psu48_live_until=at + 300,
        ),
    )
    before = build_slots(cfg, now, start_soc, [0, pv, pv])
    guard = plan(cfg, before)
    last_slot = before.slots[-1]
    end = last_slot.start.timestamp() + last_slot.duration * 3600
    estimate = SupplyEstimate(at, 1800, end, residual_w, at - 1800, 200, 0)
    after = plan(cfg, replace(before, supply_estimate=estimate))
    # Compare against the same physical scenario at insufficient grid margin.
    # In spring/summer this also exercises a relay change at plan start.
    referenced = plan(cfg, reference_inputs(before, power_w=residual_w))
    assert referenced == after
    assert (
        replace(
            after,
            estimated_trajectory=None,
            estimate_stop=None,
            estimate_until=None,
            estimate_end_soc=None,
        )
        == guard
    )
    assert after.operating_trajectory is None
    if month in (4, 7) and residual_w > 0:
        assert (
            after.estimated_trajectory is None
            and after.estimate_stop == "topology_changed"
        )
    else:
        scenario = after.estimated_trajectory
        assert scenario is not None
        assert all(
            5 <= f.soc_end_percent <= 95 and f.psu48_battery_charge_wh == 0
            for f in scenario.flows
        )
        assert [f.switching_schedule for f in scenario.flows] == [
            f.switching_schedule for f in guard.trajectory.flows
        ]
        if month == 12:
            assert guard.trajectory.end_soc_percent == 5
            assert end == at + 54 * 3600
            assert after.estimate_until == end
            assert after.estimate_stop == "forecast_ends"
            assert scenario.end_soc_percent == pytest.approx(
                start_soc - 54 * residual_w / 48.5
            )
            if residual_w == 0:
                assert all(f.soc_end_percent == start_soc for f in scenario.flows)
        else:
            covered_minutes = (
                {4: 815, 7: 795, 10: 835}[month] if not residual_w else 780
            )
            assert after.estimate_until == at + covered_minutes * 60
            assert after.estimate_stop == "topology_changed"
            first_change = next(
                window.start
                for flow in guard.trajectory.flows
                for window in flow.switching_schedule
                if window.inverter_on
                or not (window.support_dc24 and window.support_dc48)
            )
            assert after.estimate_until == first_change.timestamp()
            assert all(f.psu48_delivered_wh == 0 for f in scenario.flows[13:])
            if residual_w == 0:
                assert after.estimate_end_soc > start_soc
                assert all(f.soc_end_percent == start_soc for f in scenario.flows[:13])
                assert scenario.flows[13].battery_charge_wh > 0
                if month in (4, 7):
                    assert scenario.total_export_wh > 0
            else:
                assert after.estimate_end_soc == pytest.approx(
                    start_soc - 13 * residual_w / 48.5
                )


def conditional_inputs(
    inputs, *, residual_w=0, setpoint_w=0, import_w=240, bands=(), return_evidence=None
):
    at = inputs.now.timestamp()
    end = inputs.slots[-1].start.timestamp() + inputs.slots[-1].duration * 3600
    return replace(
        inputs,
        supply_estimate=SupplyEstimate(
            at,
            1800,
            end,
            residual_w,
            at - 1800,
            import_w,
            setpoint_w,
            support_bands=bands,
            return_evidence=return_evidence,
        ),
    )


def test_weak_winter_pv_reduces_grid_use_without_changing_soc():
    config = plant(psu24_eta=0.8)
    base = make_inputs(hours=24, soc=11)
    slots = list(base.slots)
    # Rounded load/forecast values retain the three winter thresholds:
    # upper PV crosses house load, but nominal PV never powers both PSUs.
    winter_hours = ((140, 270), (270, 315), (250, 300))
    for index, (pv, upper) in enumerate(winter_hours, start=10):
        slots[index] = replace(slots[index], ac_wh=210, pv_wh=pv, pv_p90_wh=upper)
    inputs = replace(base, slots=tuple(slots))
    guard = plan(config, inputs)
    result = plan(config, conditional_inputs(inputs))
    scenario = result.estimated_trajectory
    assert scenario is not None
    assert result.estimate_until == AT + 24 * 3600
    assert result.estimate_stop == "forecast_ends"
    assert result.estimate_end_soc == scenario.end_soc_percent == 11
    assert guard.trajectory.end_soc_percent == 5
    assert result.trajectory == guard.trajectory

    for slot, fixed, settled in zip(
        inputs.slots, guard.trajectory.flows, scenario.flows, strict=True
    ):
        assert settled.switching_schedule == fixed.switching_schedule
        assert settled.support_dc24 and settled.support_dc48 and not settled.inverter_on
        assert settled.gate_open
        assert settled.psu24_delivered_wh == pytest.approx(25)
        assert settled.psu48_delivered_wh == pytest.approx(35)
        assert settled.battery_discharge_wh == settled.battery_charge_wh == 0
        assert settled.psu48_battery_charge_wh == settled.unserved_dc_wh == 0
        assert settled.soc_end_percent == 11
        psu_ac = 25 / 0.8 + 35 / 0.89
        assert settled.grid_import_wh == pytest.approx(slot.ac_wh + psu_ac - slot.pv_wh)
        assert settled.psu_grid_import_wh == pytest.approx(
            psu_ac - max(0, slot.pv_wh - slot.ac_wh)
        )
        assert settled.grid_export_wh == 0


@pytest.mark.parametrize(
    "pv_after_rail_w",
    [
        pytest.param(28, id="winter"),
        pytest.param(80, id="spring"),
        pytest.param(140, id="summer"),
        pytest.param(45, id="autumn"),
    ],
)
@pytest.mark.parametrize("residual_w", [0, 10])
def test_seasonal_pv_while_both_psu_commands_remain_on(pv_after_rail_w, residual_w):
    config = plant(psu24_eta=0.8)
    config = replace(
        config,
        charger=replace(config.charger, max_power_w=100, eta=0.8, standby_power_w=5),
    )
    inputs = make_inputs(soc=11, first_seconds=1800)
    morning, peak, evening = inputs.slots
    house_and_rail = 200 + 25 / 0.8
    peak = replace(peak, pv_wh=house_and_rail + pv_after_rail_w)
    inputs = replace(inputs, slots=(morning, peak, evening))
    guard = plan(config, inputs)
    result = plan(
        config,
        conditional_inputs(inputs, residual_w=residual_w, setpoint_w=210, import_w=275),
    )
    referenced = plan(config, reference_inputs(inputs, power_w=residual_w))
    assert referenced == result
    scenario = result.estimated_trajectory
    assert scenario is not None
    assert result.estimate_until == AT + 2.5 * 3600
    assert result.estimate_stop == "forecast_ends"
    assert (
        replace(
            result,
            estimated_trajectory=None,
            estimate_until=None,
            estimate_end_soc=None,
            estimate_stop=None,
        )
        == guard
    )

    before, sunlight, after = scenario.flows
    # No historical voltage evidence. A PV peak that actually stored energy
    # breaks the extrapolation, even though both relays remain on.
    evening_w = 35 if pv_after_rail_w in (80, 140) else residual_w
    for dark, duration, draw_w in ((before, 0.5, residual_w), (after, 1, evening_w)):
        assert dark.psu48_delivered_wh == pytest.approx((35 - draw_w) * duration)
        assert dark.battery_discharge_wh == pytest.approx(draw_w * duration / 0.97)
        assert dark.battery_charge_wh == dark.grid_export_wh == 0
        assert dark.grid_import_wh == pytest.approx(
            (house_and_rail + (35 - draw_w) / 0.89) * duration
        )
        assert dark.gate_open == (draw_w < 35)
    assert all(
        f.support_dc24
        and f.support_dc48
        and not f.inverter_on
        and f.psu48_battery_charge_wh == f.unserved_dc_wh == 0
        for f in scenario.flows
    )
    if pv_after_rail_w in (80, 140):
        # The 5 Wh overhead is paid once, and the 35 Wh native load
        # bypasses storage losses. Any energy above the rating exports.
        used_for_native = 35 / 0.8 + 5
        charge = (min(100, pv_after_rail_w) - used_for_native) * 0.8 * 0.97
        assert sunlight.battery_charge_wh == pytest.approx(charge)
        assert sunlight.psu48_delivered_wh == sunlight.battery_discharge_wh == 0
        assert sunlight.grid_import_wh == sunlight.psu_grid_import_wh == 0
        assert sunlight.grid_export_wh == pytest.approx(max(0, pv_after_rail_w - 100))
        assert not sunlight.gate_open
    else:
        ac48 = (35 - residual_w) / 0.89
        residual_pv = pv_after_rail_w - ac48
        if residual_w == 0 or pv_after_rail_w == 28:
            covered_dc = 0
        else:
            # The autumn peak at 10 W residual covers some, but not all, of it.
            covered_dc = (residual_pv - 5) * 0.8
        assert sunlight.battery_discharge_wh == pytest.approx(
            (residual_w - covered_dc) / 0.97
        )
        assert sunlight.battery_charge_wh == 0
        assert sunlight.psu48_delivered_wh == pytest.approx(35 - residual_w)
        assert sunlight.grid_import_wh == pytest.approx(max(0, -residual_pv))
        assert sunlight.psu_grid_import_wh == sunlight.grid_import_wh
        assert sunlight.grid_export_wh == pytest.approx(
            max(0, residual_pv) - (covered_dc / 0.8 + 5 if covered_dc else 0)
        )
        assert sunlight.gate_open

    stored_delta = sum(
        f.battery_charge_wh - f.battery_discharge_wh for f in scenario.flows
    )
    assert result.estimate_end_soc == pytest.approx(11 + stored_delta / 50)
    assert scenario.end_soc_percent == result.estimate_end_soc


@pytest.mark.parametrize("pv_w", [220, 280])
def test_estimated_supply_at_floor_depends_on_actual_uncovered_load(pv_w):
    inputs = make_inputs(hours=1, soc=5)
    (slot,) = inputs.slots
    inputs = replace(inputs, slots=(replace(slot, pv_wh=pv_w),))
    result = plan(plant(), conditional_inputs(inputs, residual_w=10))
    if pv_w == 220:
        assert result.estimate_stop == "net_storage_limit"
        assert (
            result.estimated_trajectory
            is result.estimate_until
            is result.estimate_end_soc
            is None
        )
    else:
        assert result.estimate_stop == "forecast_ends"
        assert result.estimate_until == AT + 3600
        assert result.estimated_trajectory is not None
        (flow,) = result.estimated_trajectory.flows
        assert flow.psu48_delivered_wh == flow.battery_discharge_wh == 0
        assert flow.battery_charge_wh == pytest.approx((45 * 0.92 - 35) * 0.97)
        assert result.estimate_end_soc == pytest.approx(5 + flow.battery_charge_wh / 50)


@pytest.mark.parametrize("pv_w,expected_start", [(260, 5), (290, 5.291)])
def test_floor_after_pv_uses_the_soc_reached_during_the_earlier_interval(
    pv_w, expected_start
):
    config = plant()
    config = replace(config, charger=replace(config.charger, eta=1, standby_power_w=0))
    inputs = make_inputs(hours=3, soc=5, first_seconds=1800)
    first, dark, later = inputs.slots
    inputs = replace(
        inputs, slots=(replace(first, pv_wh=pv_w / 2), dark, replace(later, pv_wh=625))
    )
    result = plan(config, conditional_inputs(inputs, residual_w=20))
    scenario = result.estimated_trajectory
    assert scenario is not None
    assert result.estimate_stop == "net_storage_limit"
    assert result.estimate_end_soc == pytest.approx(5)
    first_flow, dark_flow, later_flow = scenario.flows
    assert first_flow.soc_end_percent == pytest.approx(expected_start)
    earned_wh = (expected_start - 5) * 50
    supplied_h = earned_wh * 0.97 / 35
    boundary = dark.start + timedelta(hours=supplied_h)
    assert result.estimate_until == boundary.timestamp()
    assert dark_flow.battery_discharge_wh == pytest.approx(earned_wh)
    assert dark_flow.psu48_delivered_wh == 0
    assert dark_flow.dc_deficit_intervals[0].start == boundary
    assert later_flow.battery_charge_wh > 0
    assert later_flow.psu48_delivered_wh == 0


@pytest.mark.parametrize(
    "change,reason",
    [
        ("native", "native_load_changed"),
        ("rail", "topology_changed"),
        ("dc24", "topology_changed"),
        ("dc48", "topology_changed"),
        ("inverter", "topology_changed"),
        ("additional_ac", "additional_load"),
        ("gap", "no_matching_plan_window"),
    ],
)
def test_estimated_supply_stops_at_the_actual_dispatch_change(change, reason):
    config = plant(psu24_max_power_w=45)
    inverter = change == "inverter"
    soc = 22 if inverter else 12
    inputs = make_inputs(hours=2, soc=soc)
    slot, evening = inputs.slots
    first = replace(slot, duration=0.25, pv_wh=150, ac_wh=50, dc_wh=15)
    edge = NOW + timedelta(minutes=15)
    rest = replace(slot, start=edge, duration=0.75, ac_wh=150, dc_wh=45)
    if change == "native":
        rest = replace(rest, dc_wh=22.5)
    elif change == "rail":
        rest = replace(rest, dc_wh=75)
    elif change == "gap":
        rest = replace(rest, start=edge + timedelta(milliseconds=1))
    first_command = step_hour(
        config, soc, first, 100, dc24_from_grid=True, dc48_support=True
    )
    limit_w = 20 if inverter else 0
    rest_command = step_hour(
        config,
        first_command.soc_end_percent,
        rest,
        0 if inverter else 100,
        dc24_from_grid=change not in ("dc24", "inverter"),
        dc48_support=change not in ("dc48", "inverter"),
        extra_ac_wh=4 if change == "additional_ac" else 0,
        inverter_limit_w=limit_w,
    )
    evening_command = step_hour(
        config,
        rest_command.soc_end_percent,
        evening,
        100,
        dc24_from_grid=True,
        dc48_support=True,
    )
    plain = plan(config, inputs)
    trajectory = replace(
        plain.trajectory,
        _dispatch=(
            ((first, first_command, 0), (rest, rest_command, limit_w)),
            ((evening, evening_command, 0),),
        ),
    )
    result = operating_supply(
        config, conditional_inputs(inputs), replace(plain, trajectory=trajectory)
    )
    referenced = operating_supply(
        config, reference_inputs(inputs), replace(plain, trajectory=trajectory)
    )
    assert referenced == result
    assert result.estimate_stop == reason
    assert result.estimate_until == edge.timestamp()
    assert result.estimated_trajectory is not None
    peak, night = result.estimated_trajectory.flows
    earned = ((150 - 50 - (25 + 10) / 4) * config.charger.eta - 35 / 4) * 0.97
    assert result.estimate_end_soc == pytest.approx(soc + earned / 50)
    assert peak.battery_charge_wh == pytest.approx(earned)
    assert peak.extra_ac_wh == rest_command.extra_ac_wh
    assert peak.inverter_output_wh == rest_command.inverter_output_wh
    assert night.psu48_delivered_wh == 0
    assert night.battery_discharge_wh == pytest.approx(35 / 0.97)
    assert night.soc_start_percent == peak.soc_end_percent


@pytest.mark.parametrize(
    "soc,booked_wh,stored_wh,export_wh,feedin_wh",
    [(94, 20, 50, 37.5, 20), (94, 200, 0, 100, 100), (95, 10, 0, 100, 10)],
)
def test_pv_charge_respects_feed_in_and_battery_headroom(
    soc, booked_wh, stored_wh, export_wh, feedin_wh
):
    config = plant()
    config = replace(
        config,
        charger=replace(config.charger, max_power_w=160, eta=0.8, standby_power_w=5),
        battery=replace(config.battery, eta_charge=1),
    )
    inputs = make_inputs(hours=1, soc=soc)
    slot = replace(
        inputs.slots[0], pv_wh=373.75
    )  # 225 house/rail + 48.75 direct + 100 spare.
    inputs = replace(inputs, slots=(slot,))
    accepted = step_hour(config, soc, slot, 100, dc24_from_grid=True, dc48_support=True)
    guard = plan(config, inputs)
    trajectory = replace(
        guard.trajectory,
        _dispatch=(((slot, replace(accepted, feedin_wh=booked_wh), 0),),),
    )
    result = operating_supply(
        config, conditional_inputs(inputs), replace(guard, trajectory=trajectory)
    )
    referenced = operating_supply(
        config, reference_inputs(inputs), replace(guard, trajectory=trajectory)
    )
    assert referenced == result
    assert result.estimate_stop == "forecast_ends"
    assert result.estimated_trajectory is not None
    (flow,) = result.estimated_trajectory.flows
    assert flow.feedin_wh == pytest.approx(feedin_wh)
    assert flow.battery_charge_wh == pytest.approx(stored_wh)
    assert flow.grid_export_wh == pytest.approx(export_wh)
    assert flow.grid_import_wh == flow.psu_grid_import_wh == 0
    assert flow.psu48_delivered_wh == flow.battery_discharge_wh == 0
    assert flow.psu48_battery_charge_wh == 0
    assert flow.soc_end_percent == pytest.approx(soc + stored_wh / 50)


def test_pv_cannot_displace_the_psu_when_charger_cannot_supply_native_load():
    config = plant()
    config = replace(
        config,
        charger=replace(config.charger, max_power_w=30, eta=0.8, standby_power_w=5),
    )
    inputs = make_inputs(hours=1, soc=11)
    slot = replace(inputs.slots[0], pv_wh=400)
    result = plan(
        config, conditional_inputs(replace(inputs, slots=(slot,)), residual_w=10)
    )
    assert result.estimated_trajectory is not None
    (flow,) = result.estimated_trajectory.flows
    assert flow.psu48_delivered_wh == pytest.approx(25)
    assert (
        flow.psu48_battery_charge_wh
        == flow.battery_discharge_wh
        == flow.battery_charge_wh
        == 0
    )
    assert flow.grid_import_wh == 0
    assert flow.grid_export_wh == pytest.approx(400 - 225 - 25 / 0.89 - (5 + 10 / 0.8))
    assert result.estimate_end_soc == 11


@pytest.mark.parametrize("import_w", [60, 59.9])
def test_conditional_estimate_requires_strictly_more_than_live_import_margin(import_w):
    inputs = conditional_inputs(make_inputs(), setpoint_w=10, import_w=import_w)
    result = plan(plant(), inputs)
    assert result.estimated_trajectory is None
    assert result.estimate_stop == "net_grid_plan_margin_not_met"


def test_floor_exactly_at_dispatch_end_prevents_support_after_recharge():
    config = plant()
    config = replace(config, battery=replace(config.battery, eta_discharge=1))
    inputs = make_inputs(hours=3, soc=5.2)
    dark, sun, evening = inputs.slots
    inputs = replace(inputs, slots=(dark, replace(sun, pv_wh=625), evening))
    result = plan(config, conditional_inputs(inputs, residual_w=10))
    referenced = plan(config, reference_inputs(inputs, reference_w=25))
    assert referenced == result
    assert result.estimate_stop == "net_storage_limit"
    assert result.estimate_until == sun.start.timestamp()
    assert result.estimate_end_soc == pytest.approx(5)
    assert result.estimated_trajectory is not None
    drained, recharged, after = result.estimated_trajectory.flows
    assert drained.battery_discharge_wh == pytest.approx(10)
    assert drained.psu48_delivered_wh == pytest.approx(25)
    assert drained.dc_deficit_intervals == ()
    assert recharged.battery_charge_wh > 0
    assert after.soc_start_percent == recharged.soc_end_percent
    assert after.battery_discharge_wh == pytest.approx(35)
    assert recharged.psu48_delivered_wh == after.psu48_delivered_wh == 0


@pytest.mark.parametrize(
    "rail_w,reason",
    [(10, "forecast_ends"), (10.01, "topology_changed")],
)
def test_conditional_rail_limit_for_a_seven_minute_slot(rail_w, reason):
    config = plant(psu24_max_power_w=10)
    inputs = make_inputs(hours=1, first_seconds=420, soc=11)
    (slot,) = inputs.slots
    # Subtracting the native 35 W in energy units rounds the nominal 10 W
    # rail load a few ulps above the scaled capacity in this partial slot.
    inputs = replace(
        inputs, slots=(replace(slot, dc_wh=(35 + rail_w) * slot.duration),)
    )
    result = plan(config, conditional_inputs(inputs))
    assert result.estimate_stop == reason
    if rail_w > 10:
        assert result.estimated_trajectory is result.estimate_until is None
    else:
        assert result.estimate_until == AT + 420
        assert result.estimate_end_soc == 11
        assert result.estimated_trajectory is not None
        (flow,) = result.estimated_trajectory.flows
        assert flow.psu24_delivered_wh == pytest.approx(10 * slot.duration)
        assert flow.psu48_delivered_wh == pytest.approx(35 * slot.duration)
        assert flow.battery_discharge_wh == flow.unserved_dc_wh == 0


def support_band(**changes):
    return replace(
        OutlookSupportBand(10, 13, 34, 36, 49.49, 15, 24, AT + 72 * 3600),
        **changes,
    )


def solar_cycle(*pv_wh):
    """35 W native, 225 W house and rail, 50 Wh per percentage point."""
    config = plant()
    config = replace(
        config,
        charger=replace(config.charger, eta=1, standby_power_w=0),
        battery=replace(config.battery, eta_charge=1, eta_discharge=1),
    )
    inputs = make_inputs(hours=len(pv_wh), soc=11)
    slots = tuple(
        replace(slot, pv_wh=pv) for slot, pv in zip(inputs.slots, pv_wh, strict=True)
    )
    return config, replace(inputs, slots=slots)


@pytest.mark.parametrize(
    "change",
    [
        {"soc_min": -1},
        {"soc_max": 101},
        {"soc_min": 14},
        {"discharge_min_w": 0},
        {"discharge_max_w": 33},
        {"voltage_v": 0},
        {"delivery_w": -1},
        {"valid_until": -1},
        {"window_hours": 36},
        {"delivery_w": float("inf")},
    ],
)
def test_invalid_outlook_band(change):
    with pytest.raises(ValueError):
        support_band(**change)


def test_support_band_recordings_preserve_legacy_default_and_immutable_values():
    inputs = conditional_inputs(make_inputs(), bands=(support_band(),))
    assert decode(encode(inputs)) == inputs
    payload = encode(inputs.supply_estimate)
    del payload["fields"]["support_bands"]
    assert decode(payload).support_bands == ()
    for invalid in ([support_band()], (evidence(),)):
        with pytest.raises(ValueError, match="Invalid supply estimate"):
            conditional_inputs(make_inputs(), bands=invalid)


def test_solar_storage_requires_local_support_each_time_and_preserves_dispatch():
    config, inputs = solar_cycle(310, 0, 310, 0)
    # A full hour of sun stores 50 Wh. It takes half an hour at 35 W
    # to enter this local band, then the battery supplies only 20 W.
    band = support_band(soc_max=11.67)
    guard = plan(config, inputs)
    observed = conditional_inputs(inputs, bands=(band,))
    result = plan(config, observed)
    assert (
        replace(
            result,
            estimated_trajectory=None,
            estimate_until=None,
            estimate_end_soc=None,
            estimate_stop=None,
        )
        == guard
    )
    assert replay(recording(config, observed, result)) == (result, True)
    assert result.estimate_stop == "forecast_ends"
    assert result.estimate_until == AT + 4 * 3600
    sun, return_to_band, second_sun, no_return = result.estimated_trajectory.flows
    assert sun.battery_charge_wh == second_sun.battery_charge_wh == pytest.approx(50)
    assert sun.psu48_delivered_wh == second_sun.psu48_delivered_wh == 0
    assert return_to_band.psu48_delivered_wh == pytest.approx(7.5)
    assert return_to_band.battery_discharge_wh == pytest.approx(27.5)
    assert return_to_band.soc_end_percent == pytest.approx(11.45)
    assert no_return.psu48_delivered_wh == 0
    assert no_return.battery_discharge_wh == pytest.approx(35)
    assert result.estimate_end_soc == pytest.approx(11.75)


@pytest.mark.parametrize(
    "change",
    [
        {"voltage_v": 49.561},
        {"delivery_w": 0},
        {"discharge_max_w": 34.9},
        {"discharge_min_w": 35.1},
        {"valid_until": AT + 49 * 3600},
        {"valid_until": AT + 72 * 3600 + 1},
        {"soc_min": 11.99},  # Even one supported five-minute step would leave it.
        {"soc_max": 10.1},
    ],
)
def test_no_return_for_incompatible_band_or_return_to_original_soc_alone(change):
    config, raw = solar_cycle(310, 0, 0)
    inputs = conditional_inputs(raw, bands=(support_band(**change),))
    result = plan(config, inputs)
    _, dark, later = result.estimated_trajectory.flows
    assert dark.psu48_delivered_wh == later.psu48_delivered_wh == 0
    assert dark.battery_discharge_wh == later.battery_discharge_wh == pytest.approx(35)
    assert later.soc_end_percent == pytest.approx(10.6)
    assert result.estimate_stop == "forecast_ends"


def test_shortest_still_valid_window_and_lowest_overlapping_delivery_win():
    config, raw = solar_cycle(310, 0)
    bands = (
        support_band(window_hours=72, delivery_w=10, valid_until=AT + 1.75 * 3600),
        support_band(window_hours=48, delivery_w=20, valid_until=AT + 25.5 * 3600),
        support_band(delivery_w=33, valid_until=AT + 49.25 * 3600),
        support_band(delivery_w=30, valid_until=AT + 49.25 * 3600),
    )
    result = plan(config, conditional_inputs(raw, bands=bands))
    _, dark = result.estimated_trajectory.flows
    # The final quarter-hour has no remaining evidence in any window.
    assert dark.psu48_delivered_wh == pytest.approx((30 + 20 + 10 + 0) / 4)
    assert dark.battery_discharge_wh == pytest.approx(20)
    assert dark.grid_import_wh == pytest.approx(225 + 15 / 0.89)
    assert result.estimate_end_soc == pytest.approx(11.6)


@pytest.mark.parametrize("measured_w, expected_w", [(35, 25), (10, 10), (0, 0)])
def test_taper_only_reduces_the_qualified_supply_before_and_after_charge(
    measured_w, expected_w
):
    config, raw = solar_cycle(0, 310, 0)
    band = support_band(delivery_w=measured_w)
    inputs = conditional_inputs(raw, residual_w=10, bands=(band,))
    before, sun, after = plan(config, inputs).estimated_trajectory.flows
    assert sun.battery_charge_wh == pytest.approx(50)
    for flow in (before, after):
        assert flow.psu48_delivered_wh == pytest.approx(expected_w)
        assert flow.battery_discharge_wh == pytest.approx(35 - expected_w)


@pytest.mark.parametrize(
    "bands, expected_w",
    [
        ((), 0),
        ((support_band(),), 0),  # A 35 W observation is incompatible with 19 W.
        ((support_band(discharge_min_w=18, discharge_max_w=20),), 15),
        ((support_band(discharge_min_w=18, discharge_max_w=20, delivery_w=25),), 19),
    ],
)
def test_partial_pv_after_charge_serves_bus_once_before_any_verified_support(
    bands, expected_w
):
    config, raw = solar_cycle(336.25, 250)
    config = replace(
        config, charger=replace(config.charger, eta=0.8, standby_power_w=5)
    )
    result = plan(config, conditional_inputs(raw, bands=bands))
    sun, mixed = result.estimated_trajectory.flows
    assert sun.battery_charge_wh == pytest.approx(50)
    # 25 Wh AC after rail, less 5 Wh standby, yields 16 Wh on the DC bus.
    for flow in (sun, mixed):
        assert sum(t for t, _, _ in flow._battery_segments) == pytest.approx(1)
        assert sum(c for _, c, _ in flow._battery_segments) == pytest.approx(
            flow.battery_charge_wh
        )
        assert sum(d for _, _, d in flow._battery_segments) == pytest.approx(
            flow.battery_discharge_wh
        )
    # No PV remains for the PSU. Its whole AC intake must appear as import.
    assert mixed.psu48_delivered_wh == pytest.approx(expected_w)
    assert mixed.grid_import_wh == pytest.approx(expected_w / 0.89)
    assert mixed.psu_grid_import_wh == pytest.approx(mixed.grid_import_wh)
    assert mixed.grid_export_wh == pytest.approx(0)
    assert mixed.battery_discharge_wh == pytest.approx(19 - expected_w)
    assert mixed.battery_charge_wh == mixed.psu48_battery_charge_wh == 0
    assert mixed.unserved_dc_wh == 0


def test_direct_solar_service_without_storage_gain_does_not_break_support():
    config, raw = solar_cycle(260, 0)
    result = plan(config, conditional_inputs(raw))
    direct, dark = result.estimated_trajectory.flows
    assert direct.battery_charge_wh == direct.psu48_delivered_wh == 0
    assert dark.psu48_delivered_wh == pytest.approx(35)
    assert result.estimate_end_soc == 11


def reference_inputs(inputs, **changes):
    at = inputs.now.timestamp()
    end = inputs.slots[-1].start.timestamp() + inputs.slots[-1].duration * 3600
    observation = SupplyEstimate(
        at, 1800, end, 0, at - 1800, 38, 0, kind="reference", reference_w=35
    )
    return replace(inputs, supply_estimate=replace(observation, **changes))


def assert_display_only(before, after):
    """All dispatch, reserve and strict operating results must be identical."""
    assert not after.trajectory._dispatch
    assert (
        replace(
            after,
            estimated_trajectory=None,
            estimate_until=None,
            estimate_end_soc=None,
            estimate_stop=None,
        )
        == before
    )
    if after.estimated_trajectory is not None:
        assert [f.switching_schedule for f in after.estimated_trajectory.flows] == [
            f.switching_schedule for f in before.trajectory.flows
        ]


@pytest.mark.parametrize(
    "change",
    [
        {"reference_w": None},
        {"reference_w": -0.01},
        {"reference_w": float("inf")},
        {"reference_w": True},
        {"kind": "estimate"},
        {"kind": "unknown", "reference_w": None},
        {"power_w": False},
        {"episode_start": None},
        {"observed_seconds": 1801},
        {"episode_start": AT + 1},
        {"grid_import_w": None},
        {"grid_setpoint_w": float("nan")},
        {"valid_until": AT - 1},
        {"power_w": -1},
        {"support_bands": (evidence(),)},
        {"provisional": True},
        {"provisional": 1},
    ],
)
def test_invalid_reference_evidence(change):
    with pytest.raises(ValueError):
        reference_inputs(make_inputs(), **change)


def test_reference_and_legacy_recordings_keep_their_own_grid_contract():
    config = plant()
    inputs = make_inputs()
    observed = reference_inputs(inputs, support_bands=(support_band(),))
    result = plan(config, observed)
    assert result.estimate_end_soc is not None
    assert replay(recording(config, observed, result)) == (result, True)
    old_inputs = conditional_inputs(inputs, import_w=38)
    old_result = plan(config, old_inputs)
    assert old_result.estimated_trajectory is None
    assert old_result.estimate_stop == "net_grid_plan_margin_not_met"
    legacy = recording(config, old_inputs, old_result)
    del legacy["inputs"]["fields"]["supply_estimate"]["fields"]["reference_w"]
    del legacy["inputs"]["fields"]["supply_estimate"]["fields"]["provisional"]
    assert replay(legacy) == (old_result, True)


@pytest.mark.parametrize("reserve", [True, False])
def test_reference_support_with_no_grid_margin_keeps_full_winter_day_at_18(reserve):
    config = plant(reserve=reserve)
    before = make_inputs(hours=24, soc=18)
    guard = plan(config, before)
    result = plan(config, reference_inputs(before))
    assert_display_only(guard, result)
    assert result.estimate_until == AT + 24 * 3600
    assert result.estimate_stop == "forecast_ends"
    assert result.estimate_end_soc == 18
    assert guard.trajectory.end_soc_percent == 5
    for flow in result.estimated_trajectory.flows:
        assert flow.soc_end_percent == 18
        assert flow.battery_charge_wh == flow.battery_discharge_wh == 0
        assert flow.psu48_delivered_wh == pytest.approx(35)
        assert flow.grid_import_wh == pytest.approx(225 + 35 / 0.89)


@pytest.mark.parametrize(
    "reference_w, residual_w, cap_w",
    [(20, 0, 55), (35, 15, None), (35, 0, 20)],
)
def test_reference_transfers_smallest_limit_without_relaxing_either_grid_check(
    reference_w, residual_w, cap_w
):
    config = plant(psu48_max_power_w=cap_w)
    strict = evidence(
        kind="grid_import", power_w=15, grid_import_w=50, grid_setpoint_w=0
    )
    before = make_inputs(hours=2, soc=18, supply=strict)
    old = plan(config, conditional_inputs(before, import_w=50, residual_w=15))
    assert old.estimate_stop == "net_grid_plan_margin_not_met"
    result = plan(
        config,
        reference_inputs(
            before, reference_w=reference_w, power_w=residual_w, grid_import_w=50
        ),
    )
    assert_display_only(plan(config, before), result)
    assert result.psu48_supply_stop_reason == "net_grid_plan_margin_not_met"
    assert result.operating_trajectory is None
    assert result.estimate_end_soc == pytest.approx(18 - 30 / 0.97 / 50)
    for flow in result.estimated_trajectory.flows:
        assert flow.psu48_delivered_wh == pytest.approx(20)
        assert flow.battery_discharge_wh == pytest.approx(15 / 0.97)
        assert flow.grid_import_wh == pytest.approx(225 + 20 / 0.89)


@pytest.mark.parametrize("kind", ["direct", "night"])
def test_reference_respects_direct_priority_and_strict_operating_proof(kind):
    config = plant()
    before = make_inputs(supply=evidence(kind=kind, power_w=10))
    result = plan(config, reference_inputs(before, reference_w=20))
    assert_display_only(plan(config, before), result)
    assert result.operating_trajectory is not None
    if kind == "direct":
        assert result.estimated_trajectory is result.estimate_stop is None
        assert result.operating_trajectory.flows[0].psu48_delivered_wh == pytest.approx(
            10
        )
    else:
        assert result.operating_trajectory.flows[0].psu48_delivered_wh == pytest.approx(
            25
        )
        assert result.estimated_trajectory.flows[0].psu48_delivered_wh == pytest.approx(
            20
        )


@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"reference_w": 0}, "no_positive_delivery"),
        ({"observed_seconds": 1799.99}, "supply_evidence_short"),
        ({"captured_at": AT - 31, "episode_start": AT - 1900}, "supply_evidence_stale"),
        ({"valid_until": AT}, "supply_evidence_ends"),
        ({"power_w": 36}, "supply_power_implausible"),
    ],
)
def test_ineligible_reference_preserves_safety_plan(changes, reason):
    config = plant()
    before = make_inputs()
    result = plan(config, reference_inputs(before, **changes))
    assert_display_only(plan(config, before), result)
    assert result.estimate_stop == reason
    assert (
        result.estimate_until
        is result.estimate_end_soc
        is result.estimated_trajectory
        is None
    )


def test_reference_requires_dispatch_and_stops_before_recharge():
    config = plant()
    inputs = replace(make_inputs(), recharge_required_ac_wh=(0, 25, 0))
    guard = plan(config, inputs)
    observed = reference_inputs(inputs)
    missing = operating_supply(config, observed, guard)
    assert_display_only(guard, missing)
    assert missing.estimate_stop == "no_matching_plan_window"
    assert missing.estimated_trajectory is None
    result = plan(config, observed)
    assert_display_only(guard, result)
    assert result.estimate_stop == "additional_load"
    assert result.estimate_until == AT + 3600
    assert [
        f.psu48_delivered_wh for f in result.estimated_trajectory.flows
    ] == pytest.approx([35, 0, 0])


@pytest.mark.parametrize("month, day, hours", [(3, 29, (1, 3, 4)), (10, 25, (1, 2, 2))])
def test_reference_expires_inside_elapsed_interval_across_dst(month, day, hours):
    from zoneinfo import ZoneInfo

    from core.series import slot_starts

    now = datetime(2026, month, day, 1, 30, tzinfo=ZoneInfo("Europe/Berlin"))
    at = now.timestamp()
    config = plant(psu48_live_until=at + 300)
    template = make_inputs(hours=3, first_seconds=1800, soc=18)
    starts = slot_starts(now, 1)[:3]
    assert tuple(start.hour for start in starts) == hours
    inputs = replace(
        template,
        now=now,
        slots=tuple(
            replace(slot, start=start, hour_of_day=start.hour)
            for slot, start in zip(template.slots, starts, strict=True)
        ),
    )
    elapsed = 2 * 3600 + 73
    result = plan(
        config, reference_inputs(inputs, reference_w=20, valid_until=at + elapsed)
    )
    assert_display_only(plan(config, inputs), result)
    assert result.estimate_stop == "supply_evidence_ends"
    assert result.estimate_until == at + elapsed
    assert result.estimate_end_soc == pytest.approx(18 - 15 * elapsed / 3600 / 48.5)
    assert result.estimated_trajectory.end_soc_percent == pytest.approx(
        18 - (35 * 2.5 - 20 * elapsed / 3600) / 48.5
    )
    assert result.estimated_trajectory.flows[-1].psu48_delivered_wh == pytest.approx(
        20 * (0.5 + 73 / 3600)
    )


def test_reference_needs_valid_local_band_after_solar_gain_and_respects_reference():
    config, inputs = solar_cycle(310, 0, 0)
    # The 24-hour observation expires halfway through the second hour.
    band = support_band(delivery_w=32, valid_until=AT + 49.5 * 3600)
    result = plan(
        config, reference_inputs(inputs, reference_w=20, support_bands=(band,))
    )
    assert_display_only(plan(config, inputs), result)
    sun, clouds, night = result.estimated_trajectory.flows
    assert sun.battery_charge_wh == pytest.approx(50)
    assert sun.psu48_delivered_wh == 0
    assert clouds.psu48_delivered_wh == pytest.approx(10)
    assert clouds.battery_discharge_wh == pytest.approx(25)
    assert night.psu48_delivered_wh == 0
    assert night.battery_discharge_wh == pytest.approx(35)
    assert result.estimate_end_soc == pytest.approx(11 + (50 - 25 - 35) / 50)


def return_evidence(**changes):
    return replace(OutlookReturnEvidence(11, 49.5, 35, AT - 1800), **changes)


@pytest.mark.parametrize(
    "change",
    [
        {"soc_percent": -0.01},
        {"soc_percent": 100.01},
        {"soc_percent": True},
        {"voltage_v": 39.99},
        {"voltage_v": 60.01},
        {"voltage_v": "49.5"},
        {"voltage_v": float("inf")},
        {"delivery_w": 0},
        {"delivery_w": float("nan")},
        {"oldest": -1},
        {"oldest": None},
    ],
)
def test_invalid_outlook_return_evidence(change):
    with pytest.raises(ValueError):
        return_evidence(**change)


def test_outlook_return_evidence_round_trips_and_legacy_recordings_keep_default():
    config, raw = solar_cycle(280, 0)
    observed = reference_inputs(raw, return_evidence=return_evidence())
    assert decode(encode(observed)) == observed
    result = plan(config, observed)
    assert replay(recording(config, observed, result)) == (result, True)

    before = reference_inputs(raw)
    legacy_result = plan(config, before)
    legacy = recording(config, before, legacy_result)
    del legacy["inputs"]["fields"]["supply_estimate"]["fields"]["return_evidence"]
    assert replay(legacy) == (legacy_result, True)
    with pytest.raises(ValueError):
        reference_inputs(raw, return_evidence=support_band())


@pytest.mark.parametrize("bands", [(), (support_band(soc_min=12),)])
def test_contiguous_pv_gain_at_half_percent_releases_only_after_whole_gain_is_drawn(
    bands,
):
    config, raw = solar_cycle(272.5, 272.5, 0, 0)
    observed = conditional_inputs(raw, bands=bands, return_evidence=return_evidence())
    result = plan(config, observed)
    assert_display_only(plan(config, raw), result)
    assert result.estimated_trajectory.return_support_used
    first, second, dark, later = result.estimated_trajectory.flows
    assert first.battery_charge_wh == second.battery_charge_wh == pytest.approx(12.5)
    assert first.psu48_delivered_wh == second.psu48_delivered_wh == 0
    assert dark.battery_discharge_wh == pytest.approx(25)
    assert dark.psu48_delivered_wh == pytest.approx(10)
    assert dark.grid_import_wh == pytest.approx(225 + 10 / 0.89)
    assert dark.soc_end_percent == pytest.approx(11)
    assert later.psu48_delivered_wh == pytest.approx(35)
    assert later.battery_discharge_wh == 0


@pytest.mark.parametrize(
    "mixed_pv_wh, residual_w, measured_w, qualified_w",
    [(230, 31, 35, 35), (230, 31, 30, 35), (230, 31, 35, 29), (233.75, 28, 35, 35)],
)
def test_small_pv_gain_accounts_for_efficiencies_pv_priority_and_remaining_load(
    mixed_pv_wh, residual_w, measured_w, qualified_w
):
    config, raw = solar_cycle(300, mixed_pv_wh)
    config = replace(
        config,
        charger=replace(config.charger, eta=0.8),
        battery=replace(config.battery, eta_charge=0.8, eta_discharge=0.8),
    )
    raw = replace(raw, psu48_supply=evidence())
    result = plan(
        config,
        reference_inputs(
            raw,
            reference_w=qualified_w,
            return_evidence=return_evidence(delivery_w=measured_w),
        ),
    )
    assert_display_only(plan(config, raw), result)
    sun, mixed = result.estimated_trajectory.flows
    # 75 Wh AC becomes 60 Wh DC. After 35 Wh native use, the remaining
    # 25 Wh charges the battery, yielding 20 Wh of stored energy.
    assert sun.battery_charge_wh == pytest.approx(20)
    assert sun.grid_import_wh == pytest.approx(0)
    assert sun.grid_export_wh == pytest.approx(0)
    assert sun.psu48_delivered_wh == 0
    # In the next hour, PV contributes 4 or 7 Wh. The battery first serves
    # the shortfall using the 20 stored Wh at 80% discharge efficiency.
    hours_after_draw = 1 - 20 * 0.8 / residual_w
    psu_wh = min(residual_w, measured_w, qualified_w) * hours_after_draw
    battery_wh = (residual_w - psu_wh) / 0.8
    assert mixed.psu48_delivered_wh == pytest.approx(psu_wh)
    assert mixed.battery_discharge_wh == pytest.approx(battery_wh)
    assert mixed.grid_import_wh == pytest.approx(psu_wh / 0.89)
    assert mixed.psu_grid_import_wh == pytest.approx(mixed.grid_import_wh)
    assert mixed.grid_export_wh == pytest.approx(0)
    assert mixed.battery_charge_wh == mixed.psu48_battery_charge_wh == 0
    assert mixed.unserved_dc_wh == 0
    assert result.estimate_end_soc == pytest.approx(11 + (20 - battery_wh) / 50)


@pytest.mark.parametrize(
    "pv_wh, change",
    [
        ((280, 233, 233), {}),  # 27 W shortfall falls below 80% of 35 W.
        ((280, 0, 0), {"soc_percent": 12}),
        ((280, 0, 0), {"voltage_v": 49.561}),
        ((280, 0, 0), {"oldest": AT - 1799}),
    ],
)
def test_unsuitable_return_evidence_leaves_estimate_unchanged(pv_wh, change):
    config, raw = solar_cycle(*pv_wh)
    result = plan(
        config, reference_inputs(raw, return_evidence=return_evidence(**change))
    )
    assert result == plan(config, reference_inputs(raw))


def test_return_requires_a_stable_soc_coordinate():
    config, raw = solar_cycle(280, 0)
    raw = replace(raw, soc_coordinate=SocCoordinateSnapshot(phase="reconciling"))
    assert plan(
        config, reference_inputs(raw, return_evidence=return_evidence())
    ) == plan(config, reference_inputs(raw))


def test_second_pv_gain_revokes_return_even_after_first_gain_was_drawn():
    config, raw = solar_cycle(270, 0, 270, 0)
    result = plan(config, reference_inputs(raw, return_evidence=return_evidence()))
    first, dark, second, later = result.estimated_trajectory.flows
    assert first.battery_charge_wh == second.battery_charge_wh == pytest.approx(10)
    assert dark.battery_discharge_wh == pytest.approx(10)
    assert dark.psu48_delivered_wh == pytest.approx(25)
    assert later.psu48_delivered_wh == 0
    assert later.battery_discharge_wh == pytest.approx(35)


@pytest.mark.parametrize("change", [{}, {"delivery_w": 0}, {"voltage_v": 49.57}])
def test_local_history_takes_precedence_over_the_small_gain_fallback(change):
    config, raw = solar_cycle(280, 0, 0)
    band = support_band(**change)
    result = plan(
        config,
        reference_inputs(raw, support_bands=(band,), return_evidence=return_evidence()),
    )
    assert result == plan(config, reference_inputs(raw, support_bands=(band,)))
    assert not result.estimated_trajectory.return_support_used
    assert result.estimated_trajectory.flows[1].psu48_delivered_wh == pytest.approx(
        0 if change else 15
    )


def test_local_history_can_veto_at_the_exact_return_within_a_step():
    config, raw = solar_cycle(280, 0, 0)
    band = support_band(soc_max=11.0001, delivery_w=0)
    result = plan(
        config,
        reference_inputs(raw, support_bands=(band,), return_evidence=return_evidence()),
    )
    assert result == plan(config, reference_inputs(raw, support_bands=(band,)))
    assert not result.estimated_trajectory.return_support_used
    assert result.estimated_trajectory.flows[1].psu48_delivered_wh == 0


@pytest.mark.parametrize("soc_max", [13, 11.0001])
def test_return_respects_voltage_veto_at_rounded_load_boundary(soc_max):
    config, raw = solar_cycle(300, 233.75, 233.75)
    config = replace(
        config,
        charger=replace(config.charger, eta=0.8),
        battery=replace(config.battery, eta_charge=0.8, eta_discharge=0.8),
    )
    # Scaling (35 - 8.75 * 0.8) W to a five-minute step and back gives
    # 27.999999999999996 W. The same 28 W boundary applies to the veto.
    band = support_band(
        soc_max=soc_max,
        discharge_min_w=28,
        discharge_max_w=42,
        delivery_w=0,
        voltage_v=49.57,
    )
    result = plan(
        config,
        reference_inputs(raw, support_bands=(band,), return_evidence=return_evidence()),
    )
    assert result == plan(config, reference_inputs(raw, support_bands=(band,)))
    assert not result.estimated_trajectory.return_support_used
    assert [f.psu48_delivered_wh for f in result.estimated_trajectory.flows] == [
        0,
        0,
        0,
    ]


@pytest.mark.parametrize("stored_wh", [17.5, 18.5])
def test_return_cannot_support_a_step_that_would_leave_the_rounded_soc_class(stored_wh):
    config, raw = solar_cycle(260 + stored_wh, 0, 0, 0)
    result = plan(
        config, reference_inputs(raw, return_evidence=return_evidence(delivery_w=20))
    )
    _, first, second, last = result.estimated_trajectory.flows
    assert first.psu48_delivered_wh == pytest.approx(20 * (1 - stored_wh / 35))
    assert second.psu48_delivered_wh == pytest.approx(20)
    assert last.psu48_delivered_wh == pytest.approx(20 * 10 / 60)
    assert last.soc_end_percent == pytest.approx(
        11
        + (
            stored_wh
            - 3 * 35
            + sum(flow.psu48_delivered_wh for flow in (first, second, last))
        )
        / 50
    )


@pytest.mark.parametrize("veto", [False, True])
def test_return_at_exact_lower_soc_boundary_keeps_class_and_veto(veto):
    config, raw = solar_cycle(280, 0, 0)
    raw = replace(raw, start_soc_percent=18.5)
    bands = (support_band(soc_min=18.5, soc_max=18.5, voltage_v=49.57),) if veto else ()
    result = plan(
        config,
        reference_inputs(
            raw,
            return_evidence=return_evidence(soc_percent=18.5),
            support_bands=bands,
        ),
    )
    trajectory = result.estimated_trajectory
    assert trajectory.return_support_used is not veto
    assert [f.psu48_delivered_wh for f in trajectory.flows] == pytest.approx(
        [0, 0, 0] if veto else [0, 15, 35]
    )
    assert trajectory.end_soc_percent == pytest.approx(17.5 if veto else 18.5)


def test_return_respects_age_from_oldest_contributing_measurement():
    config, raw = solar_cycle(280, *((0,) * 72))
    result = plan(config, reference_inputs(raw, return_evidence=return_evidence()))
    trajectory = result.estimated_trajectory
    assert trajectory.flows[70].psu48_delivered_wh == pytest.approx(35)
    assert trajectory.flows[71].psu48_delivered_wh == pytest.approx(17.5)
    assert trajectory.flows[72].psu48_delivered_wh == 0


def test_gain_drawn_exactly_at_expiry_does_not_mark_a_return():
    config, raw = solar_cycle(260 + 35 * 600 / 3600, 0)
    observed = reference_inputs(raw, valid_until=AT + 3600 + 600)
    result = plan(
        config,
        reference_inputs(
            raw, return_evidence=return_evidence(), valid_until=AT + 3600 + 600
        ),
    )
    assert result == plan(config, observed)
    assert not result.estimated_trajectory.return_support_used
    assert result.estimated_trajectory.flows[1].psu48_delivered_wh == 0


def test_earlier_estimate_expiry_limits_return_inside_a_dispatch_step():
    config, raw = solar_cycle(280, 0, 0)
    seconds = 43 * 60 + 19
    result = plan(
        config,
        reference_inputs(
            raw, return_evidence=return_evidence(), valid_until=AT + 3600 + seconds
        ),
    )
    assert result.estimate_stop == "supply_evidence_ends"
    assert result.estimate_until == AT + 3600 + seconds
    assert result.estimate_end_soc == pytest.approx(11)
    assert result.estimated_trajectory.flows[1].psu48_delivered_wh == pytest.approx(
        35 * seconds / 3600 - 20
    )
    assert result.estimated_trajectory.flows[2].psu48_delivered_wh == 0


def test_earlier_dispatch_stop_prevents_return():
    config, raw = solar_cycle(280, 0, 0)
    raw = replace(raw, recharge_required_ac_wh=(0, 25, 0))
    result = plan(config, reference_inputs(raw, return_evidence=return_evidence()))
    assert result == plan(config, reference_inputs(raw))
    assert result.estimate_stop == "additional_load"
    assert result.estimate_until == AT + 3600
    assert all(
        flow.psu48_delivered_wh == 0 for flow in result.estimated_trajectory.flows
    )


def _transfer_plan(config, inputs, sources):
    """Settle a given dispatch, independent of the optimizer's choice of relays."""
    base = plan(config, replace(inputs, supply_estimate=None))
    fixed = replace(
        config, support=replace(config.support, adaptive_voltage_gate=False)
    )
    dispatch = tuple(
        (
            (
                slot,
                step_hour(
                    fixed,
                    inputs.start_soc_percent,
                    slot,
                    100,
                    dc24_from_grid=on24,
                    dc48_support=on48,
                ),
                0,
            ),
        )
        for slot, (on24, on48) in zip(inputs.slots, sources, strict=True)
    )
    accepted = replace(base, trajectory=replace(base.trajectory, _dispatch=dispatch))
    result = operating_supply(config, inputs, accepted)
    assert_display_only(base, result)
    return result


_BOTH = (True, True)
_RAIL = (True, False)
_NEITHER = (False, False)


@pytest.mark.parametrize("rail_on", [True, False])
def test_solar_transfer_balances_each_source_and_preserves_the_accepted_dispatch(
    rail_on,
):
    config, raw = solar_cycle(0, 285, 230, 0)
    config = replace(config, support=replace(config.support, dcdc_eta=0.8))
    inputs = conditional_inputs(raw, return_evidence=return_evidence())
    result = _transfer_plan(config, inputs, [_BOTH, (rail_on, False), _RAIL, _BOTH])
    scenario = result.estimated_trajectory
    assert result.estimate_stop == "forecast_ends"
    assert scenario.return_support_used and scenario.bridge_start == AT + 3600
    before, peak, weak, night = scenario.flows
    assert before.psu48_delivered_wh == night.psu48_delivered_wh == 35
    assert peak.psu48_delivered_wh == weak.psu48_delivered_wh == 0
    assert not peak.gate_open and not weak.gate_open
    assert peak.psu24_delivered_wh == (25 if rail_on else 0)
    assert peak.dcdc_input_wh == (0 if rail_on else 31.25)
    assert peak.dcdc_loss_wh == (0 if rail_on else 6.25)
    assert peak.grid_import_wh == peak.grid_export_wh == 0
    assert peak.psu_grid_import_wh == weak.psu_grid_import_wh == 0
    assert peak.battery_charge_wh == (25 if rail_on else 18.75)
    assert weak.psu24_delivered_wh == 25
    assert weak.battery_discharge_wh == 30
    assert scenario.end_soc_percent == pytest.approx(
        11 + (peak.battery_charge_wh - 30) / 50
    )


def test_solar_transfer_releases_only_after_discharge_including_converter_losses():
    config, raw = solar_cycle(282, 0)
    config = replace(
        config,
        battery=replace(config.battery, eta_charge=0.9, eta_discharge=0.8),
        charger=replace(config.charger, standby_power_w=2, eta=0.8),
    )
    inputs = reference_inputs(raw, return_evidence=return_evidence())
    result = _transfer_plan(config, inputs, [_RAIL, _BOTH])
    peak, night = result.estimated_trajectory.flows
    stored = ((282 - 225 - 2) * 0.8 - 35) * 0.9
    assert peak.battery_charge_wh == pytest.approx(stored)
    assert night.battery_discharge_wh == pytest.approx(stored)
    assert night.psu48_delivered_wh == pytest.approx(35 - stored * 0.8)
    assert result.estimate_end_soc == pytest.approx(11)


@pytest.mark.parametrize(
    "first, change, sources",
    [
        (200, {}, [_RAIL, _BOTH]),
        (280, {}, [(False, True), _BOTH]),
        (280, {}, [_RAIL, _RAIL]),
        (280, {}, [_RAIL] * 4 + [_BOTH]),
        (280, {"dcdc_max_power_w": 24.9}, [_NEITHER, _BOTH]),
    ],
)
def test_unqualified_transfer_never_starts_an_estimate(first, change, sources):
    config, raw = solar_cycle(first, *([0] * (len(sources) - 1)))
    config = replace(config, support=replace(config.support, **change))
    inputs = reference_inputs(raw, return_evidence=return_evidence())
    result = _transfer_plan(config, inputs, sources)
    assert result.estimated_trajectory is None
    assert result.estimate_stop == "topology_changed"


@pytest.mark.parametrize(
    "first, bands, age",
    [
        (305, (), 1800),  # Gain cannot be exhausted in the remaining hour.
        (280, (support_band(voltage_v=49.57),), 1800),
        (280, (support_band(delivery_w=0),), 1800),
        (280, (), 70 * 3600 + 1),
    ],
)
def test_solar_transfer_cannot_bypass_gain_age_or_local_veto(first, bands, age):
    config, raw = solar_cycle(first, 0)
    inputs = reference_inputs(
        raw, return_evidence=return_evidence(oldest=AT - age), support_bands=bands
    )
    scenario = _transfer_plan(config, inputs, [_RAIL, _BOTH]).estimated_trajectory
    assert not scenario.return_support_used
    assert scenario.bridge_start is None
    assert scenario.flows[-1].psu48_delivered_wh == 0
    assert scenario.flows[-1].battery_discharge_wh == 35


def _bridge_inputs(raw, **changes):
    bridge = replace(OutlookBridge(AT - 3600, 19, 19, True, 19, 11), **changes)
    return reference_inputs(
        raw, return_evidence=return_evidence(oldest=AT - 5 * 3600), bridge=bridge
    )


@pytest.mark.parametrize(
    "change",
    [
        {"stored_wh": -1},
        {"remaining_wh": 19.01},
        {"remaining_wh": -1},
        {"charging": 1},
        {"began_at": AT + 1},
        {"delta_wh": 19.1},
        {"start_soc_percent": True},
        {"drain_started_at": True},
        {"drain_started_at": AT - 3601},
        {"drain_started_at": AT + 1},
    ],
)
def test_invalid_metered_transfer_input_is_rejected(change):
    with pytest.raises(ValueError):
        _bridge_inputs(make_inputs(), **change)


@pytest.mark.parametrize(
    "change",
    [
        {"began_at": AT - 3 * 3600 - 1},
        {"stored_wh": 50, "delta_wh": 50, "remaining_wh": 50},
        {"stored_wh": 4200, "charging": False},  # The earlier peak reached 95%.
        {"start_soc_percent": 10.49},
        {"delta_wh": -26},
        {"drain_started_at": AT - 1},  # Still charging.
        {"drain_started_at": AT - 1, "charging": False, "began_at": AT - 10802},
        {"drain_started_at": AT - 10801, "charging": False, "began_at": AT - 12000},
    ],
)
def test_outdated_or_inconsistent_bridge_never_grants_delivery(change):
    config, raw = solar_cycle(0, 0)
    result = plan(config, _bridge_inputs(raw, **change))
    assert result.estimated_trajectory is None
    assert result.estimate_stop == "no_matching_plan_window"


def test_replanning_during_transfer_preserves_metered_energy_and_relay_delay():
    config, raw = solar_cycle(230, 0)
    config = replace(
        config, support=replace(config.support, dc24_active=False, dc48_active=False)
    )
    inputs = _bridge_inputs(raw)
    assert decode(encode(inputs)) == inputs
    result = _transfer_plan(config, inputs, [_RAIL, _BOTH])
    scenario = result.estimated_trajectory
    assert scenario.return_support_used and scenario.bridge_start is None
    weak, night = scenario.flows
    assert weak.soc_start_percent == pytest.approx(11.38)
    assert weak.psu48_delivered_wh == 0
    assert weak.battery_discharge_wh == 30
    assert weak.soc_end_percent == pytest.approx(10.78)
    assert night.psu48_delivered_wh == 35

    inputs = _bridge_inputs(
        raw, stored_wh=19, remaining_wh=0, charging=False, delta_wh=-11
    )
    result = _transfer_plan(config, inputs, [_BOTH, _BOTH])
    weak, night = result.estimated_trajectory.flows
    assert weak.soc_start_percent == pytest.approx(10.78)
    assert weak.battery_discharge_wh == pytest.approx(30 / 12)
    assert weak.psu48_delivered_wh == pytest.approx(30 * 11 / 12)
    assert night.psu48_delivered_wh == 35
    assert result.estimate_end_soc == pytest.approx(10.73)


def test_second_charge_after_metered_discharge_prevents_return():
    config, raw = solar_cycle(265, 0)
    inputs = _bridge_inputs(raw, charging=False, remaining_wh=10, delta_wh=10)
    result = plan(config, inputs)
    assert_display_only(plan(config, raw), result)
    assert not result.estimated_trajectory.return_support_used
    peak, night = result.estimated_trajectory.flows
    assert peak.battery_charge_wh == pytest.approx(5)
    assert night.psu48_delivered_wh == 0


def test_measured_bridge_does_not_restore_strict_evidence_while_relay_is_off():
    config, raw = solar_cycle(0, 0)
    config = replace(config, support=replace(config.support, dc48_active=False))
    raw = replace(raw, psu48_supply=evidence())
    inputs = _bridge_inputs(
        raw, stored_wh=19, remaining_wh=0, charging=False, delta_wh=-11
    )
    result = plan(config, inputs)
    assert_display_only(plan(config, raw), result)
    assert result.operating_trajectory is None
    assert result.psu48_supply_stop_reason == "no_matching_plan_window"
    first, later = result.estimated_trajectory.flows
    assert first.battery_discharge_wh == pytest.approx(35 / 12)
    assert first.psu48_delivered_wh == pytest.approx(35 * 11 / 12)
    assert later.psu48_delivered_wh == pytest.approx(35)


def test_second_outage_cannot_reuse_first_transfer():
    config, raw = solar_cycle(265, 0, 265, 0)
    inputs = reference_inputs(raw, return_evidence=return_evidence())
    result = _transfer_plan(config, inputs, [_RAIL, _BOTH, _RAIL, _BOTH])
    assert result.estimate_stop == "topology_changed"
    assert result.estimate_until == AT + 2 * 3600
    peak, night, second, later = result.estimated_trajectory.flows
    assert peak.battery_charge_wh == 5
    assert night.psu48_delivered_wh == pytest.approx(30)
    assert second.psu48_delivered_wh == later.psu48_delivered_wh == 0


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"observed_seconds": 599.99}, "supply_evidence_short"),
        ({"provisional": False}, "supply_evidence_short"),
        ({"grid_import_w": 50}, "net_grid_plan_margin_not_met"),
        (
            {"return_evidence": return_evidence(soc_percent=12)},
            "no_matching_plan_window",
        ),
        (
            {"return_evidence": return_evidence(oldest=AT - 1799)},
            "no_matching_plan_window",
        ),
        (
            {"return_evidence": return_evidence(oldest=AT - 72 * 3600)},
            "supply_evidence_ends",
        ),
    ],
)
def test_startup_needs_ten_minutes_grid_margin_and_a_valid_reference(change, reason):
    config, raw = solar_cycle(0)
    observed = reference_inputs(
        raw,
        provisional=True,
        observed_seconds=600,
        grid_import_w=51,
        return_evidence=return_evidence(),
    )
    result = plan(
        config,
        replace(observed, supply_estimate=replace(observed.supply_estimate, **change)),
    )
    assert_display_only(plan(config, raw), result)
    assert result.estimated_trajectory is None
    assert result.estimate_stop == reason


def test_provisional_power_and_expiry_follow_the_older_observation():
    config, raw = solar_cycle(0, 0)
    inputs = reference_inputs(
        raw,
        provisional=True,
        observed_seconds=600,
        grid_import_w=51,
        return_evidence=return_evidence(delivery_w=28, oldest=AT - 71 * 3600),
    )
    assert decode(encode(inputs)) == inputs
    result = plan(config, inputs)
    assert_display_only(plan(config, raw), result)
    assert result.estimate_stop == "supply_evidence_ends"
    assert result.estimate_until == AT + 3600
    before, after = result.estimated_trajectory.flows
    assert before.psu48_delivered_wh == pytest.approx(28)
    assert before.battery_discharge_wh == pytest.approx(7)
    assert after.psu48_delivered_wh == 0
    assert after.battery_discharge_wh == pytest.approx(35)


@pytest.mark.parametrize("stored_wh", [24.99, 25, 25.01, 45.76, 80, 320])
def test_one_gain_returns_after_actual_storage_drain_across_soc_classes(stored_wh):
    dark_hours = int(stored_wh // 35) + 2
    config, raw = solar_cycle(260 + stored_wh, *([0] * dark_hours))
    inputs = reference_inputs(raw, return_evidence=return_evidence())
    result = _transfer_plan(config, inputs, [_RAIL] + [_BOTH] * dark_hours)
    projected = result.estimated_trajectory
    assert projected.return_support_used
    sun, *dark = projected.flows
    assert sun.battery_charge_wh == pytest.approx(stored_wh)
    assert sun.psu48_delivered_wh == 0
    assert sun.soc_end_percent == pytest.approx(11 + stored_wh / 50)
    for index, flow in enumerate(dark):
        drawn = max(0, min(35, stored_wh - index * 35))
        assert flow.battery_discharge_wh == pytest.approx(drawn)
        assert flow.psu48_delivered_wh == pytest.approx(35 - drawn)
        assert flow.soc_end_percent == pytest.approx(
            11 + max(0, stored_wh - (index + 1) * 35) / 50
        )


@pytest.mark.parametrize("capacity, maximum", [(5000, 95), (4608, 95), (5120, 94)])
def test_saturation_loses_the_return_even_if_the_gain_is_later_drawn(capacity, maximum):
    config, raw = solar_cycle(400, 0, 0, 0)
    config = replace(
        config,
        battery=replace(config.battery, capacity_wh=capacity, soc_max_percent=maximum),
    )
    inputs = reference_inputs(
        replace(raw, start_soc_percent=maximum - 1),
        return_evidence=return_evidence(soc_percent=maximum - 1),
    )
    scenario = _transfer_plan(
        config, inputs, [_RAIL, _BOTH, _BOTH, _BOTH]
    ).estimated_trajectory
    assert scenario.flows[0].soc_end_percent == pytest.approx(maximum)
    assert scenario.flows[0].battery_charge_wh == pytest.approx(capacity / 100)
    assert not scenario.return_support_used
    assert all(f.psu48_delivered_wh == 0 for f in scenario.flows)
    assert scenario.end_soc_percent == pytest.approx(maximum - 105 * 100 / capacity)


@pytest.mark.parametrize("headroom_wh, saturated", [(1e-12, True), (0.001, False)])
def test_metered_bridge_checks_the_earlier_peak_with_roundoff(headroom_wh, saturated):
    config, raw = solar_cycle(0, 0)
    config = replace(config, battery=replace(config.battery, soc_max_percent=12))
    inputs = _bridge_inputs(raw, stored_wh=50 - headroom_wh, charging=False)
    result = _transfer_plan(config, inputs, [_BOTH, _BOTH])
    if saturated:
        assert result.estimated_trajectory is None
        assert result.estimate_stop == "no_matching_plan_window"
    else:
        assert result.estimated_trajectory.return_support_used
        assert result.estimated_trajectory.flows[0].psu48_delivered_wh == pytest.approx(
            16
        )


@pytest.mark.parametrize("measured_soc", [11, 12])
def test_rounded_bridge_uses_the_metered_energy_only_once(measured_soc):
    config, raw = solar_cycle(0, 0)
    inputs = _bridge_inputs(
        replace(raw, start_soc_percent=measured_soc),
        stored_wh=45,
        remaining_wh=45,
        delta_wh=45,
    )
    legacy = encode(inputs)
    del legacy["fields"]["supply_estimate"]["fields"]["bridge"]["fields"][
        "drain_started_at"
    ]
    assert decode(legacy) == inputs
    scenario = _transfer_plan(config, inputs, [_BOTH, _BOTH]).estimated_trajectory
    early, late = scenario.flows
    assert early.soc_start_percent == pytest.approx(11.9)
    assert early.psu48_delivered_wh == 0
    assert early.battery_discharge_wh == pytest.approx(35)
    assert late.psu48_delivered_wh == pytest.approx(25)
    assert late.battery_discharge_wh == pytest.approx(10)
    assert scenario.end_soc_percent == pytest.approx(11)


@pytest.mark.parametrize(
    "rail,elapsed,success",
    [(_RAIL, 7200, True), (_RAIL, 7201, False), (_NEITHER, 7200, False)],
)
def test_only_measured_rail_return_and_drain_can_extend_a_transfer(
    rail, elapsed, success
):
    config, raw = solar_cycle(0, 0)
    config = replace(config, support=replace(config.support, dc48_active=False))
    inputs = _bridge_inputs(
        raw,
        began_at=AT - 4 * 3600,
        charging=False,
        drain_started_at=AT - elapsed,
        stored_wh=55,
        remaining_wh=20,
        delta_wh=20,
    )
    # The observed grid margin no longer holds while the relay is OFF.
    inputs = replace(
        inputs,
        supply_estimate=replace(
            inputs.supply_estimate, provisional=True, observed_seconds=600
        ),
    )
    assert decode(encode(inputs)) == inputs
    result = _transfer_plan(config, inputs, [rail, _BOTH])
    if not success:
        assert result.estimated_trajectory is None
        assert result.estimate_stop == "topology_changed"
        return
    first, last = result.estimated_trajectory.flows
    assert first.battery_discharge_wh == pytest.approx(35)
    assert first.psu48_delivered_wh == 0
    assert last.psu48_delivered_wh == pytest.approx(35)
    assert last.soc_end_percent == pytest.approx(10.7)
