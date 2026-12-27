"""0.79 regressions for physical time, input identity and source evidence."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from core.model import (
    Appliance,
    ApplianceRun,
    BatteryParams,
    CascadeRuntimeState,
    ConverterParams,
    HourSlot,
    LoadProfile,
    PlanInputs,
    PVParams,
    ReserveParams,
    SupportParams,
    SurplusLoad,
    SurplusLoadState,
    SystemConfig,
)
from core.optimize import plan
from core.reserve_energy import BatteryStep
from core.series import build_slots
from core.simulate import simulate, step_hour
from core.uncertainty import effective_uncertainty, reserve_preparation_scales

NOW = datetime(2026, 9, 10, 10, tzinfo=UTC)
IDEAL = SystemConfig(
    battery=BatteryParams(1000, 5, 95, 1, 1),
    inverter=ConverterParams(1000, 1, 0),
    charger=ConverterParams(1000, 1, 0),
    ac_profile=LoadProfile(0, 0),
    dc_profile=LoadProfile(0, 0),
)


def horizon(*pv):
    return PlanInputs(
        NOW,
        95,
        tuple(
            HourSlot(i, NOW + timedelta(hours=i), 1, 10 + i, wh, 0, 0)
            for i, wh in enumerate(pv)
        ),
    )


@pytest.mark.parametrize(
    ("zone", "month", "day", "hours"),
    [
        ("Europe/Berlin", 3, 29, 23),
        ("Europe/Berlin", 10, 25, 25),
        ("Australia/Lord_Howe", 4, 5, 24.5),
        ("Australia/Lord_Howe", 10, 4, 23.5),
    ],
)
def test_synthetic_pv_uses_complete_local_calendar_days(zone, month, day, hours):
    now = datetime(2026, month, day, tzinfo=ZoneInfo(zone))
    config = replace(IDEAL, pv=PVParams(10000, 1, 6, 12, 0.8))
    whole = build_slots(config, now, 50, [4, 3])
    first = [s for s in whole.slots if s.start.date() == now.date()]
    assert sum(s.duration for s in first) == pytest.approx(hours)
    assert sum(s.pv_wh for s in first if s.hour_of_day < 6) == pytest.approx(3200)
    assert sum(s.pv_wh for s in whole.slots) == pytest.approx(7000)
    last = whole.slots[-1]
    assert last.start + timedelta(hours=last.duration) == now + timedelta(days=2)
    partial = build_slots(config, now.replace(hour=6, minute=30), 50, [4])
    assert sum(s.pv_wh for s in partial.slots) == pytest.approx(800 * 5.5 / 6)


@pytest.mark.parametrize("minute", [0, 30])
def test_hour_band_survives_release_and_partial_horizon(minute):
    inputs = build_slots(
        IDEAL,
        NOW.replace(minute=minute),
        95,
        [0],
        load_states=(SurplusLoadState("unknown", not_before=NOW.replace(minute=30)),),
        pv_hourly={NOW: 40},
        pv_hourly_p10={NOW: 4},
        pv_hourly_p90={NOW: 80},
    )
    stress, _, bands = effective_uncertainty(inputs, 0.5, 1.2)
    reserve = reserve_preparation_scales(IDEAL, inputs)
    assert all(b for s, b in zip(inputs.slots, bands, strict=True) if s.pv_wh)
    share = 1 - minute / 60
    assert sum(
        s.pv_wh * f for s, f in zip(inputs.slots, stress, strict=True)
    ) == pytest.approx(4 * share)
    assert sum(
        s.pv_wh * f for s, f in zip(inputs.slots, reserve, strict=True)
    ) == pytest.approx(50 * share)


@pytest.mark.parametrize(
    "forced24,forced48,cap",
    [
        (True, False, 180),
        (True, False, 100),
        (False, True, 180),
        (True, True, 180),
        (False, True, 100),
        (True, True, 100),
    ],
)
def test_preparation_accounts_for_actual_rail_source(forced24, forced48, cap):
    support = SupportParams(
        configured=True,
        coordinated=True,
        dc24_forced_on=forced24,
        dc48_forced_on=forced48,
        psu24_eta=0.9,
        psu24_max_power_w=cap,
    )
    config = replace(
        IDEAL, support=support, reserve=ReserveParams(enabled=True, upper_pv_factor=1)
    )
    slot = replace(horizon(200).slots[0], dc_wh=180)
    projected = BatteryStep.build(config, slot, 0, 1).project(950)
    flow = step_hour(
        config,
        95,
        slot,
        100,
        dc24_from_grid=(forced24 or forced48) and cap >= 180,
        dc48_support=forced48,
    )
    assert projected == pytest.approx((flow.soc_end_percent * 10, flow.grid_export_wh))
    run = simulate(config, PlanInputs(NOW, 95, (slot,)), 20)
    assert run.reserve_decision.unavoidable_export_wh == pytest.approx(
        run.total_export_wh
    )
    assert run.total_export_wh == pytest.approx(0 if cap >= 180 else 20)
    assert (run.end_soc_percent * 10, run.total_export_wh) == pytest.approx(projected)


def test_overlaps_rejected_and_gaps_block_only_affected_runs():
    inputs = horizon(500, 500)
    first, second = inputs.slots
    with pytest.raises(ValueError, match="overlap"):
        replace(inputs, slots=(first, replace(second, start=NOW.replace(minute=30))))
    config = replace(
        IDEAL,
        appliances=(
            Appliance("long", "test", 1000, 2, True),
            Appliance("short", "test", 500, 1, True),
        ),
    )
    gap = replace(
        inputs, slots=(first, replace(second, start=NOW + timedelta(hours=2)))
    )
    result = plan(config, gap)
    assert result.appliance_windows == {"long": False, "short": True}
    assert "forecast_horizon_short" in result.appliance_advisories["long"].reasons
    assert plan(config, inputs).appliance_windows["long"]


@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_ids_rejected_even_without_matching_configuration(reverse):
    states = (SurplusLoadState("x"), SurplusLoadState("x", available=False))
    run = ApplianceRun("x", 100, 1)
    cascade = CascadeRuntimeState("x")
    with pytest.raises(ValueError, match="duplicate"):
        build_slots(
            IDEAL, NOW, 50, [1], load_states=states[::-1] if reverse else states
        )
    with pytest.raises(ValueError, match="duplicate"):
        build_slots(IDEAL, NOW, 50, [1], appliance_runs=(run, run))
    with pytest.raises(ValueError, match="duplicate"):
        replace(horizon(0), cascade_runtime_states=(cascade, cascade))
    inputs = build_slots(
        IDEAL, NOW, 50, [1], load_states=states[:1], appliance_runs=(run,)
    )
    assert inputs.slots[0].ac_wh == 100
    assert not plan(IDEAL, inputs).load_plans


def test_zero_power_storage_does_not_block_another_load():
    zero = SurplusLoad(
        "zero", "zero", 0, energy_limited=True, capacity_wh=1000, gate_stop_capable=True
    )
    working = SurplusLoad(
        "x", "x", 200, energy_limited=True, capacity_wh=100, eta_charge=0.5
    )
    result = plan(
        replace(IDEAL, loads=(zero, working)),
        replace(horizon(600), load_states=(SurplusLoadState("zero", soc_percent=50),)),
    )
    assert [item.planned_energy_wh for item in result.load_plans] == [0, 200]


@pytest.mark.parametrize("days", [1, 2])
def test_short_horizon_never_funds_a_truncated_start(days):
    config = replace(
        IDEAL, loads=(SurplusLoad("x", "x", 600),), inverter=ConverterParams(0, 1, 0)
    )
    now = NOW.replace(hour=23, minute=55)
    inputs = build_slots(
        config, now, 95, [0] * days, pv_hourly={now.replace(minute=0): 720}
    )
    assert plan(config, inputs).load_plans[0].planned_energy_wh == 0
    confirmed = replace(
        inputs,
        load_states=(
            SurplusLoadState(
                "x", on=True, minimum_run_until=now + timedelta(minutes=5)
            ),
        ),
    )
    result = plan(config, confirmed).load_plans[0]
    assert result.planned_energy_wh == pytest.approx(50)
    assert result.allocations[0][2] == 0


@pytest.mark.parametrize("pause,expected", [(60, 1), (120, 0)])
def test_minimum_pause_applies_between_planned_blocks(pause, expected):
    config = replace(
        IDEAL,
        loads=(SurplusLoad("x", "x", 500, min_off_min=pause),),
        inverter=ConverterParams(0, 1, 0),
    )
    assert plan(config, horizon(600, 0, 600)).load_plans[0].run_hours == (
        1,
        0,
        expected,
    )


@pytest.mark.parametrize(
    "inverter_w,import_wh", [(0, 250), (100, 200), (450, 25), (1000, 0)]
)
@pytest.mark.parametrize("coordinated", [False, True])
def test_half_hour_run_matches_minute_grid_and_protects_the_allocator(
    inverter_w, import_wh, coordinated
):
    from core.allocation_candidates import physical_inputs
    from core.optimize import allocate_loads

    config = replace(
        IDEAL,
        inverter=ConverterParams(inverter_w, 1, 0),
        loads=(SurplusLoad("x", "x", 1000, battery_tolerance=0),),
        support=SupportParams(configured=coordinated, coordinated=coordinated),
    )
    inputs = horizon(500)
    physical = physical_inputs(inputs, config, {"x": (0.5,)}, None, ())
    trial = simulate(config, physical, 20, (500,))
    reference = replace(
        inputs,
        slots=tuple(
            HourSlot(i, NOW + timedelta(minutes=i), 1 / 60, 10, 500 / 60, 0, 0)
            for i in range(60)
        ),
    )
    fine = simulate(
        config, reference, 20, tuple(1000 / 60 if i < 30 else 0 for i in range(60))
    )
    assert trial.total_import_wh == pytest.approx(import_wh)
    assert trial.total_export_wh == pytest.approx(import_wh)
    assert trial.total_import_wh == pytest.approx(fine.total_import_wh)
    assert trial.total_export_wh == pytest.approx(fine.total_export_wh)
    assert trial.end_soc_percent == pytest.approx(fine.end_soc_percent)
    assert trial.min_soc_percent == pytest.approx(fine.min_soc_percent)
    assert trial.flows[0].extra_ac_wh == pytest.approx(500)
    booked, _, actual = allocate_loads(config, inputs, 20, simulate(config, inputs, 20))
    assert booked[0].run_hours == ((0.5,) if inverter_w >= 500 else (0,))
    assert actual.total_import_wh == pytest.approx(0)


def test_pv_periods_follow_the_selected_publication_and_survive_replay():
    from core.forecast_hours import HourlyForecast, aggregate_hours
    from core.replay import recording, replay
    from core.series import insert_appliance_run

    cfg = replace(
        IDEAL,
        inverter=ConverterParams(0, 1, 0),
        appliances=(Appliance("x", "x", 500, 0.5, True),),
    )
    original = aggregate_hours(((NOW, 500), (NOW.replace(minute=30), 0)))
    later = aggregate_hours(((NOW, 0), (NOW.replace(minute=30), 500)))
    selected = HourlyForecast()
    selected.select(NOW, original)
    early = build_slots(cfg, NOW, 95, [0], pv_hourly=selected)
    assert plan(cfg, early).appliance_windows["x"]
    selected.select(NOW, later)
    late = build_slots(cfg, NOW, 95, [0], pv_hourly=selected)
    actual = plan(cfg, late)
    assert not actual.appliance_windows["x"]
    assert replay(recording(cfg, late, actual))[1]
    run = insert_appliance_run(late, 500, 0.5)
    flow = simulate(cfg, run, 20).flows[0]
    assert flow.grid_import_wh == flow.grid_export_wh == 500
    remaining = build_slots(
        cfg,
        NOW.replace(minute=15),
        95,
        [0],
        pv_hourly=selected,
        pv_hourly_p10={NOW: 100},
        pv_hourly_p90={NOW: 600},
        load_states=(SurplusLoadState("x", not_before=NOW.replace(minute=45)),),
    )
    assert [s.pv_wh for s in remaining.slots[:2]] == pytest.approx([250, 250])
    assert [s.pv_p10_wh for s in remaining.slots[:2]] == pytest.approx([50, 50])
    assert [s.pv_p90_wh for s in remaining.slots[:2]] == pytest.approx([300, 300])
    selected.select(NOW, {NOW: 500})
    assert not build_slots(cfg, NOW, 95, [0], pv_hourly=selected).slots[0].pv_segments


def test_non_raster_ends_share_path_loss_and_stay_aligned_in_reserve():
    from core.allocation_candidates import physical_inputs
    from core.reserve import _steps

    config = replace(
        IDEAL,
        loads=(SurplusLoad("x", "x", 100), SurplusLoad("y", "y", 200)),
        reserve=ReserveParams(enabled=True, upper_pv_factor=1),
        support=SupportParams(configured=True, coordinated=True),
    )
    inputs = physical_inputs(
        horizon(600),
        config,
        {"x": (17 / 60,), "y": (23 / 60,)},
        None,
        ((("x", "y"), 20),),
    )
    energy = (100 * 17 + 220 * 23) / 60
    steps = _steps(config, inputs, (energy,))
    assert [s.start.minute for _, s, _, _ in steps][:7] == [0, 5, 10, 15, 17, 20, 23]
    assert [extra / s.duration for _, s, extra, _ in steps][:7] == pytest.approx(
        [320] * 4 + [220] * 2 + [0]
    )
    result = simulate(config, inputs, 20, (energy,))
    assert result.flows[0].extra_ac_wh == pytest.approx(energy)
    assert result.total_export_wh == pytest.approx(600 - energy)


def test_legacy_gap_does_not_allow_a_contiguous_dwell_or_too_early_restart():
    from core.allocation_candidates import run_timing_allowed

    load = SurplusLoad("x", "x", 100, min_runtime_min=90, min_off_min=120)
    inputs = horizon(100, 100, 100)
    assert not run_timing_allowed(inputs, load, (0, 0, 1), [(0, 1), (1, 0.5)])
    assert run_timing_allowed(inputs, load, (0, 0, 1), [(0, 1), (1, 1)])
    gap = replace(inputs, slots=(inputs.slots[0], inputs.slots[-1]))
    assert not run_timing_allowed(gap, load, (0, 0), [(0, 1), (1, 0.5)])


def test_repeated_autumn_hour_is_contiguous_and_can_complete_a_run():
    now = datetime(2026, 10, 25, 2, tzinfo=ZoneInfo("Europe/Berlin"))
    first = HourSlot(0, now, 1, 2, 500, 0, 0)
    inputs = PlanInputs(
        now, 95, (first, replace(first, index=1, start=now.replace(fold=1)))
    )
    assert inputs.covers_run(2)
    assert not inputs.covers_run(2 + 1 / 3600)
    assert not replace(inputs, now=now.replace(minute=1)).covers_run(0.5)


def test_release_cannot_change_insurance_on_a_partially_clipped_pv_hour():
    from core.forecast_hours import aggregate_hours
    from core.reserve import _steps

    cfg = replace(
        IDEAL,
        pv=PVParams(1000),
        reserve=ReserveParams(True, 1),
        support=SupportParams(configured=True, coordinated=True),
    )
    published = aggregate_hours(((NOW, 500), (NOW.replace(minute=30), 100)))
    for minute in (0, 15, 30, 45):
        inputs = build_slots(
            cfg,
            NOW,
            95,
            [0],
            pv_hourly=published,
            pv_hourly_p10={NOW: 300},
            pv_hourly_p90={NOW: 1200},
            load_states=(SurplusLoadState("x", not_before=NOW.replace(minute=minute)),),
        )
        stress, _, _ = effective_uncertainty(inputs, 0.1, 1)
        insurance = reserve_preparation_scales(cfg, inputs)
        assert sum(
            slot.pv_wh * f for slot, f in zip(inputs.slots, stress, strict=True)
        ) == pytest.approx(300)
        # 500 Wh already at the physical ceiling + 100 Wh with a 25 Wh margin.
        assert sum(
            slot.pv_wh * f for slot, f in zip(inputs.slots, insurance, strict=True)
        ) == pytest.approx(625)
        assert sum(
            slot.pv_wh * f for _, slot, _, f in _steps(cfg, inputs, None)
        ) == pytest.approx(625)


def test_release_instants_in_both_autumn_hours_survive_deduplication():
    now = datetime(2026, 10, 25, 2, tzinfo=ZoneInfo("Europe/Berlin"))
    first = now.replace(minute=30)
    second = first.replace(fold=1)
    inputs = build_slots(
        IDEAL,
        now,
        95,
        [0],
        load_states=(
            SurplusLoadState("first", not_before=first),
            SurplusLoadState("second", not_before=second),
        ),
    )
    assert [s.duration for s in inputs.slots[:4]] == [0.5] * 4
    assert inputs.slots[1].instant == first.astimezone(UTC)
    assert inputs.slots[3].instant == second.astimezone(UTC)


def test_joint_dispatch_and_advisor_replay_the_same_physical_export():
    from core.model import FeedInParams
    from core.reserve import simulate_fixed_dispatch

    config = replace(
        IDEAL,
        feedin=FeedInParams(True, 200, manual_w=200),
        reserve=ReserveParams(True, 1),
        support=SupportParams(configured=True, coordinated=True),
    )
    slot = replace(horizon(300).slots[0], pv_segments=((0.5, 0), (1, 600)))
    inputs = PlanInputs(NOW, 50, (slot,))
    result = plan(config, inputs)
    assert result.feedin_by_day_wh[NOW.date().isoformat()] == pytest.approx(100)
    assert result.feedin_schedule_w == pytest.approx((100,))
    assert result.trajectory.end_soc_percent == pytest.approx(70)
    for scale in (1, 0.5):
        replay = simulate_fixed_dispatch(
            config, inputs, (0,), result.trajectory, (100,), pv_scale=scale
        )
        assert replay.flows[0].feedin_wh == pytest.approx(100)
        assert replay.end_soc_percent == pytest.approx(50 + (300 * scale - 100) / 10)


def test_daily_maximum_in_first_half_hour_cannot_be_spent_by_candidate():
    from core.optimize import allocate_loads, elapsed_to_max

    config = replace(IDEAL, loads=(SurplusLoad("x", "x", 500, battery_tolerance=0.25),))
    slot = replace(horizon(450).slots[0], ac_wh=100, pv_segments=((0.5, 900), (1, 0)))
    inputs = PlanInputs(NOW, 75, (slot,))
    base = simulate(config, inputs, 20)
    assert base.end_soc_percent == pytest.approx(90)
    assert base.max_soc_percent == pytest.approx(95)
    assert elapsed_to_max(inputs, base) == pytest.approx(0.5)
    loads, _, accepted = allocate_loads(config, inputs, 20, base)
    assert loads[0].planned_energy_wh == 0
    assert accepted.max_soc_percent == pytest.approx(95)


@pytest.mark.parametrize("rail", [24, 48])
def test_legacy_protection_sees_pre_recovery_dip(rail):
    from core.optimize import support_escalation

    config = replace(
        IDEAL,
        support=SupportParams(
            configured=True, dc24_available=rail == 24, dc48_available=rail == 48
        ),
    )
    slot = replace(horizon(300).slots[0], dc_wh=200, pv_segments=((0.5, 0), (1, 600)))
    inputs = PlanInputs(NOW, 12, (slot,))
    base = simulate(config, inputs, 20)
    assert base.min_soc_percent == pytest.approx(5)
    assert base.end_soc_percent == pytest.approx(25)
    dc24, dc48, protected = support_escalation(config, inputs, 20, (0,), base)
    assert (dc24[0], dc48[0]) == (rail == 24, rail == 48)
    assert (
        protected.flows[0].support_dc24
        if rail == 24
        else protected.flows[0].support_dc48
    )


def test_completely_skipped_weighted_morning_transfers_energy_to_existing_window():
    zone = ZoneInfo("Europe/Berlin")
    now = datetime(2026, 3, 29, tzinfo=zone)
    config = replace(IDEAL, pv=PVParams(10000, 2, 3, 12, 1))
    inputs = build_slots(config, now, 50, [4])
    assert sum(s.pv_wh for s in inputs.slots) == pytest.approx(4000)
    assert all(3 <= s.hour_of_day < 12 for s in inputs.slots if s.pv_wh)
    tail = build_slots(config, now.replace(hour=9), 50, [4])
    assert sum(s.pv_wh for s in tail.slots) == pytest.approx(4000 / 3)


@pytest.mark.parametrize("pause,expected", [(60, 1), (120, 0)])
def test_running_load_with_no_remaining_commitment_starts_pause_now(pause, expected):
    config = replace(
        IDEAL,
        loads=(SurplusLoad("x", "x", 500, min_off_min=pause),),
        inverter=ConverterParams(0, 1, 0),
    )
    inputs = replace(horizon(0, 600), load_states=(SurplusLoadState("x", on=True),))
    assert plan(config, inputs).load_plans[0].run_hours == (0, expected)
    continuation = replace(horizon(600, 600), load_states=inputs.load_states)
    assert plan(config, continuation).load_plans[0].run_hours == (1, 1)


def test_automatic_export_brake_sees_stressed_dip_before_slot_end():
    from core.model import ControlParams, FeedInParams
    from core.optimize import plan_feedin

    cfg = replace(
        IDEAL,
        control=ControlParams(predrain_pv_confidence=0.5),
        feedin=FeedInParams(True, 200, deadline_hour=11),
    )
    first, second, third = horizon(200, 800, 2000).slots
    second = replace(second, dc_wh=270, pv_segments=((0.5, 0), (1, 1600)))
    inputs = PlanInputs(NOW, 31, (first, second, third))
    base = simulate(cfg, inputs, 20)
    stressed = simulate(cfg, inputs, 20, feedin_wh=(200, 0, 0), pv_scale=0.5)
    assert stressed.flows[1].minimum_soc < 20 < stressed.flows[1].soc_end_percent
    decisions = []
    booked, _ = plan_feedin(cfg, inputs, 20, (0, 0, 0), base, decisions=decisions)
    assert booked[0] == 0
    assert decisions[0] == (0, "stress_reserve")


def test_invalid_physical_and_time_inputs_stop_before_dispatch():
    inputs = horizon(500, 300)
    first, second = inputs.slots
    for invalid in (float("nan"), float("inf"), -1):
        with pytest.raises(ValueError):
            replace(inputs, start_soc_percent=invalid)
        with pytest.raises(ValueError):
            replace(first, pv_wh=invalid)
        with pytest.raises(ValueError):
            replace(first, duration=invalid)
    with pytest.raises(ValueError):
        replace(first, duration=0)
    with pytest.raises(ValueError):
        replace(inputs, slots=(second, first))


@pytest.mark.parametrize("coordinated", [False, True])
@pytest.mark.parametrize("split", [False, True])
@pytest.mark.parametrize(
    "watts, standby, allowed",
    [(540, 0, False), (600, 0, True), (570, 15, False), (585, 15, True)],
)
def test_full_slot_respects_delivered_inverter_power(
    coordinated, split, watts, standby, allowed
):
    cfg = SystemConfig(
        battery=BatteryParams(1000, 5, 95, 1, 1),
        inverter=ConverterParams(30, 1, standby),
        charger=ConverterParams(1000, 1, 0),
        loads=(SurplusLoad("x", "x", 600),),
        support=SupportParams(configured=coordinated, coordinated=coordinated),
    )
    profile = ((0.5, watts), (1, watts)) if split else ()
    inputs = PlanInputs(
        NOW,
        95,
        (
            HourSlot(0, NOW, 1, 10, watts, 0, 0, pv_segments=profile),
            HourSlot(1, NOW + timedelta(hours=1), 1, 11, 1000, 0, 0),
        ),
    )
    result = plan(cfg, inputs)
    assert result.load_plans[0].schedule == (allowed, True)
    assert result.trajectory.total_import_wh == pytest.approx(0)


def test_inverter_standby_does_not_attribute_psu_import_to_served_load():
    cfg = SystemConfig(
        inverter=ConverterParams(30, 1, 15),
        support=SupportParams(configured=True, psu24_eta=1, psu24_max_power_w=200),
    )
    slot = HourSlot(0, NOW, 1, 10, 615, 0, 100)
    flow = step_hour(cfg, 95, slot, 20, extra_ac_wh=600, dc24_from_grid=True)
    assert flow.inverter_on
    assert flow.grid_import_wh == flow.psu_grid_import_wh == pytest.approx(100)
    assert not flow.load_grid_deficit
