"""Pure planner contract for F-CASCADE-STORAGE."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from core import (
    CascadeMember,
    CascadeRuntimeState,
    FeedInParams,
    HourSlot,
    LoadCascade,
    PlanInputs,
    SurplusLoad,
    SurplusLoadState,
    SystemConfig,
    plan,
    simulate,
)
from core import cascade as cascade_core
from core import optimize as optimize_core
from core.model import LoadPlan

NOW = datetime(2026, 8, 23, 6)


def _slots(*pv: float) -> tuple[HourSlot, ...]:
    return tuple(
        HourSlot(i, NOW + timedelta(hours=i), 1.0, 6 + i, value, 0.0, 0.0)
        for i, value in enumerate(pv)
    )


def _assert_storage_blocks_respect_start_minima(config, inputs, plans):
    """Short residual extensions must belong to an already contiguous action."""
    loads = {load.load_id: load for load in config.loads}
    states = {state.load_id: state for state in inputs.load_states}
    for load_plan in plans:
        load = loads[load_plan.load_id]
        blocks = []
        hours = 0.0
        end = None
        for slot, run in zip(inputs.slots, load_plan.run_hours, strict=True):
            if run <= 1e-6:
                if hours:
                    blocks.append(hours)
                hours, end = 0.0, None
                continue
            if hours and slot.start != end:
                blocks.append(hours)
                hours = 0.0
            hours += run
            end = slot.start + timedelta(hours=run)
        if hours:
            blocks.append(hours)
        power = states[load_plan.load_id].planning_power_w(load)
        assert all(
            hours + 1e-6 >= max(15, load.min_runtime_min) / 60 for hours in blocks
        )
        assert all(power * hours + 1e-6 >= 50 for hours in blocks)


def _system(
    *,
    members: int = 1,
    socs: tuple[float, ...] | None = None,
    cache: bool = False,
    caps: bool = False,
) -> tuple[SystemConfig, PlanInputs]:
    loads = tuple(
        SurplusLoad(
            f"b{i}",
            f"B{i}",
            300.0,
            0.0,
            30,
            30,
            True,
            2000.0,
            90.0,
            True,
        )
        for i in range(1, members + 1)
    ) + (SurplusLoad("leaf", "Leaf", 300.0, 0.0, 30, 30, False),)
    cascade_members = tuple(
        CascadeMember(
            f"b{i}",
            20.0,
            50.0,
            eta_charge=0.9 if caps else 1.0,
            eta_discharge=0.8 if caps else 1.0,
            max_charge_power_w=250.0 if caps else None,
            max_output_power_w=500.0 if caps else None,
            max_passthrough_power_w=500.0 if caps else None,
            output_overhead_w=5.0 if caps else 0.0,
        )
        for i in range(1, members + 1)
    )
    config = SystemConfig(
        loads=loads,
        cascades=(LoadCascade("chain", cascade_members, "leaf"),),
    )
    socs = socs or tuple(90.0 for _ in range(members))
    source = "cache" if cache else "live"
    states = tuple(
        SurplusLoadState(
            f"b{i}",
            soc_percent=socs[i - 1],
            soc_source=source,
            soc_observed_at=NOW - timedelta(days=1) if cache else NOW,
        )
        for i in range(1, members + 1)
    ) + (SurplusLoadState("leaf"),)
    return config, PlanInputs(NOW, 5.0, _slots(0, 1000, 1000, 1000, 1000, 1000), states)


@pytest.mark.parametrize("cache", [False, True])
@pytest.mark.parametrize("charge_day_offset", [0, 1])
def test_forecast_spends_only_prior_charging_across_days(charge_day_offset, cache):
    """Forecast charging must fund later Aux, including tomorrow's afternoon."""
    config, inputs = _system(socs=(50.0,))
    now = datetime(2026, 9, 5, 6)
    slots = tuple(
        HourSlot(i, now + timedelta(hours=i), 1, (6 + i) % 24, 0, 0, 0)
        for i in range(60)
    )
    inputs = replace(
        inputs,
        now=now,
        slots=slots,
        load_states=tuple(
            replace(s, soc_source="cache" if cache else "live", soc_observed_at=now)
            if s.load_id == "b1"
            else s
            for s in inputs.load_states
        ),
    )
    start = 4 + 24 * charge_day_offset
    charge = tuple(i in (start, start + 1) for i in range(len(slots)))
    base = plan(replace(config, cascades=()), inputs)
    base = replace(
        base,
        load_plans=(
            LoadPlan("b1", charge, 600, run_hours=tuple(float(x) for x in charge)),
            LoadPlan("leaf", (False,) * len(slots), 0, run_hours=(0.0,) * len(slots)),
        ),
    )
    preview = cascade_core._extend_aux_forecast(
        config.cascades[0], config, inputs, base, (), False, None
    )
    assert preview.planned_aux_energy_wh == pytest.approx(600)
    assert preview.provisional_live_soc_required is cache
    assert all(f.aux_terminal_wh == 0 for f in preview.flows[: start + 2])
    assert sum(f.member_flows[0].battery_charge_wh for f in preview.flows) == 600
    assert sum(
        f.member_flows[0].battery_discharge_wh for f in preview.flows
    ) == pytest.approx(600)
    assert preview.flows[-1].member_flows[0].soc_end_percent == pytest.approx(50)
    for flow in preview.flows:
        member = flow.member_flows[0]
        assert member.soc_end_percent >= 50 - 1e-6
        assert not (flow.root_input_wh > 0 and flow.aux_terminal_wh > 0)
        assert (
            member.soc_end_percent - member.soc_start_percent
        ) * 20 == pytest.approx(member.battery_charge_wh - member.battery_discharge_wh)


def test_forecast_preserves_energy_reserved_for_existing_later_aux():
    """An earlier free window must not spend a later episode's reserved SOC."""
    config, inputs = _system(socs=(90.0,))
    base = plan(replace(config, cascades=()), inputs)
    base = replace(
        base,
        load_plans=(
            LoadPlan("b1", (False,) * 6, 0),
            LoadPlan("leaf", (True, False, True, False, False, False), 600),
        ),
    )
    reserved = (cascade_core.CascadeSourceSegment(5, 0, 1, "aux", "b1", False, 300),)
    preview = cascade_core._extend_aux_forecast(
        config.cascades[0], config, inputs, base, reserved, False, None
    )
    assert preview.flows[5].aux_terminal_wh == 300
    assert preview.planned_aux_energy_wh <= 800 + 1e-6
    assert min(f.member_flows[0].soc_end_percent for f in preview.flows) >= 50 - 1e-6


def _aux_segments(cascade) -> list[tuple[int, cascade_core.CascadeSourceSegment]]:
    return [
        (index, segment)
        for index, flow in enumerate(cascade.flows)
        for segment in flow.segments
        if segment.source == "aux"
    ]


def test_one_storage_aux_episode_starts_latest_and_targets_without_recovery() -> None:
    config, inputs = _system()
    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    aux = _aux_segments(cascade)

    assert cascade.planned_aux_energy_wh == 800.0
    assert aux[0][0] == 3
    assert aux[0][1].source_load_id == "b1"
    assert not cascade.schedule[0]
    assert min(flow.member_flows[0].soc_end_percent for flow in cascade.flows) == 50.0
    assert all(
        not (
            any(segment.source == "aux" for segment in flow.segments)
            and flow.member_flows[0].battery_charge_wh > 0
        )
        for flow in cascade.flows
    )
    assert cascade.recovery_deadline is None
    assert cascade.proposed_runtime == CascadeRuntimeState(cascade_id="chain")
    assert all(item.managed_by_cascade for item in result.load_plans)
    assert result.trajectory.flows[0].extra_ac_wh == 0.0


@pytest.mark.parametrize("overhead_w", [0.0, 5.0])
def test_zero_watt_cascade_terminal_does_not_start_aux(overhead_w):
    config, inputs = _system()
    chain = config.cascades[0]
    config = replace(
        config,
        cascades=(
            replace(
                chain,
                members=(replace(chain.members[0], output_overhead_w=overhead_w),),
            ),
        ),
    )
    member, terminal = inputs.load_states
    slots = _slots(0, 0)
    saturated = replace(
        inputs,
        slots=slots,
        load_states=(member, replace(terminal, saturated_power_w=0)),
    )

    result = plan(config, saturated)
    cascade = result.cascade_plans[0]
    assert len(result.trajectory.flows) == len(cascade.flows) == len(slots)
    assert cascade.schedule == (False, False)
    assert cascade.planned_aux_energy_wh == cascade.planned_root_energy_wh == 0.0
    assert cascade.proposed_runtime.active_source_id is None
    assert not _aux_segments(cascade)
    for flow in cascade.flows:
        assert flow.aux_terminal_wh == flow.terminal_served_wh == 0.0
        assert flow.member_flows[0].battery_discharge_wh == 0.0
        assert flow.member_flows[0].soc_end_percent == 90.0

    resumed_slots = _slots(0, 0, 0)[1:]
    resumed = plan(
        config,
        replace(
            saturated,
            now=resumed_slots[0].start,
            slots=resumed_slots,
            load_states=(member, terminal),
        ),
    ).cascade_plans[0]
    assert resumed.planned_aux_energy_wh == pytest.approx(600.0)
    assert all(segment.source_load_id == "b1" for _, segment in _aux_segments(resumed))


def test_zero_watt_cascade_terminal_keeps_charging_passthrough_and_independent_load():
    config, inputs = _system(members=2, socs=(90.0, 40.0))
    chain = config.cascades[0]
    config = replace(
        config,
        loads=(*config.loads, SurplusLoad("independent", "Independent", 240.0)),
        cascades=(
            replace(
                chain,
                members=(
                    replace(chain.members[0], output_overhead_w=5.0),
                    chain.members[1],
                ),
            ),
        ),
    )
    upstream, downstream, terminal = inputs.load_states
    inputs = replace(
        inputs,
        start_soc_percent=95,
        slots=_slots(1000, 0),
        load_states=(
            upstream,
            replace(downstream, on=True, minimum_run_until=NOW + timedelta(hours=1)),
            replace(terminal, saturated_power_w=0.0),
            SurplusLoadState("independent"),
        ),
    )

    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    first = cascade.flows[0]
    assert cascade.planned_aux_energy_wh == first.terminal_served_wh == 0.0
    assert not any(cascade.schedule)
    assert first.member_flows[0].battery_charge_wh == 0.0
    assert first.member_flows[1].battery_charge_wh == pytest.approx(300.0)
    assert first.root_input_wh == pytest.approx(305.0)
    independent = next(p for p in result.load_plans if p.load_id == "independent")
    assert independent.active_now
    assert independent.planned_energy_wh == pytest.approx(240.0)
    assert result.trajectory.flows[0].extra_ac_wh == pytest.approx(545.0)


def test_two_storage_skip_caps_efficiency_and_cache() -> None:
    config, inputs = _system(members=2, socs=(20.0, 90.0), cache=True, caps=True)
    config = replace(
        config, loads=(replace(config.loads[0], capacity_wh=500), *config.loads[1:])
    )
    config = replace(
        config,
        cascades=(
            replace(
                config.cascades[0],
                members=(
                    replace(config.cascades[0].members[0], recovery_soc_percent=40),
                    config.cascades[0].members[1],
                ),
            ),
        ),
    )
    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    aux = _aux_segments(cascade)

    assert cascade.planned_aux_energy_wh == pytest.approx(629.5081967213115)
    assert aux[0][0] == 3
    assert aux[0][1].source_load_id == "b2"
    assert cascade.aggregate_soc_percent == pytest.approx(76.0)
    assert cascade.aggregate_soc_stale
    assert cascade.provisional_live_soc_required
    assert (
        sum(flow.member_flows[1].battery_discharge_wh for flow in cascade.flows) > 150.0
    )


@pytest.mark.parametrize(
    ("state", "expected_aux"),
    [
        (SurplusLoadState("b1", soc_percent=None, soc_source="missing"), 0.0),
        (
            SurplusLoadState(
                "b1",
                soc_percent=90,
                soc_source="cache",
                soc_observed_at=NOW - timedelta(days=8),
            ),
            0.0,
        ),
        (SurplusLoadState("b1", available=False, soc_percent=90), 0.0),
    ],
)
def test_missing_stale_or_unavailable_source_is_not_started(
    state: SurplusLoadState, expected_aux: float
) -> None:
    config, inputs = _system()
    inputs = replace(inputs, load_states=(state, SurplusLoadState("leaf")))
    assert plan(config, inputs).cascade_plans[0].planned_aux_energy_wh == expected_aux


def test_no_pv_is_required_and_completed_episode_allows_fresh_proven_aux() -> None:
    config, inputs = _system()
    no_pv = replace(inputs, slots=_slots(0, 0))
    cascade = plan(config, no_pv).cascade_plans[0]
    assert cascade.planned_aux_energy_wh == 600
    assert cascade.flows[-1].member_flows[0].soc_end_percent == 60

    complete = replace(
        inputs,
        cascade_runtime_states=(CascadeRuntimeState("chain", NOW.date(), "complete"),),
    )
    assert plan(config, complete).cascade_plans[0].planned_aux_energy_wh == 800


def test_root_service_is_reported_without_aux_double_counting() -> None:
    config, inputs = _system()
    root = replace(inputs, start_soc_percent=50.0)
    result = plan(config, root)
    cascade = result.cascade_plans[0]

    assert cascade.planned_aux_energy_wh == 0
    assert cascade.planned_root_energy_wh > 0
    assert any(
        segment.source in ("direct_pv", "house_battery")
        for flow in cascade.flows
        for segment in flow.segments
    )
    assert sum(flow.extra_ac_wh for flow in result.trajectory.flows) == pytest.approx(
        cascade.planned_root_energy_wh
    )


def test_terminal_direct_use_precedes_additional_member_charging() -> None:
    """Contested Root surplus serves the useful terminal before storage loss."""
    config, inputs = _system(socs=(50.0,))
    inputs = replace(
        inputs,
        start_soc_percent=95.0,
        slots=_slots(300.0, 300.0),
        load_states=(
            SurplusLoadState("b1", soc_percent=50.0),
            SurplusLoadState("leaf"),
        ),
    )

    result = plan(config, inputs)
    plans = {item.load_id: item for item in result.load_plans}

    # The planner may use a private priority order, but its public tuple keeps
    # SystemConfig order for Coordinator consumers that zip both contracts.
    assert [item.load_id for item in result.load_plans] == ["b1", "leaf"]
    assert plans["leaf"].planned_energy_wh == 600.0
    # Bridging both partial terminal bookings consumes the residual PV instead
    # of leaving two short terminal runs and allocating a storage detour.
    assert plans["b1"].planned_energy_wh == 0.0
    assert plans["leaf"].planned_energy_wh > plans["b1"].planned_energy_wh
    assert (
        sum(
            segment.terminal_energy_wh
            for flow in result.cascade_plans[0].flows
            for segment in flow.segments
            if segment.source == "direct_pv"
        )
        == 600.0
    )


def test_cascade_member_charging_never_uses_house_battery_tolerance() -> None:
    """The ordinary load tolerance must not leak into storage charging."""
    config, inputs = _system(socs=(50.0,))
    config = replace(
        config,
        loads=(replace(config.loads[0], battery_tolerance=1.0), config.loads[1]),
    )
    inputs = replace(
        inputs,
        start_soc_percent=95.0,
        slots=_slots(100.0, 100.0, 100.0),
        load_states=(
            SurplusLoadState("b1", soc_percent=50.0),
            SurplusLoadState("leaf", available=False),
        ),
    )

    legacy = plan(replace(config, cascades=()), inputs)
    cascade = plan(config, inputs)

    assert legacy.load_plans[0].planned_energy_wh > 0.0
    assert cascade.load_plans[0].planned_energy_wh == 0.0
    assert all(
        flow.member_flows[0].soc_end_percent == 50.0
        for flow in cascade.cascade_plans[0].flows
    )


def test_cascade_member_charges_when_same_slot_export_covers_full_run() -> None:
    """PV-only is a source rule, not a blanket charging prohibition."""
    config, inputs = _system(socs=(50.0,))
    inputs = replace(
        inputs,
        start_soc_percent=95.0,
        slots=_slots(315.0),
        load_states=(
            SurplusLoadState("b1", soc_percent=50.0),
            SurplusLoadState("leaf", available=False),
        ),
    )

    result = plan(config, inputs)

    assert result.load_plans[0].planned_energy_wh == 300.0
    assert result.trajectory.flows[0].grid_export_wh == 0.0
    assert result.trajectory.flows[0].soc_end_percent == 95.0
    assert result.cascade_plans[0].flows[0].member_flows[0].soc_end_percent == 65.0


@pytest.mark.parametrize(
    "kwargs",
    [
        {"eta_charge": 0},
        {"eta_discharge": 1.1},
        {"max_output_power_w": -1},
        {"output_overhead_w": -1},
    ],
)
def test_member_physics_validation(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        CascadeMember("b1", 20, 50, **kwargs)


def test_topology_validation() -> None:
    member = CascadeMember("b1", 20, 50)
    with pytest.raises(ValueError, match="must not be empty"):
        LoadCascade("chain", (), "leaf")
    with pytest.raises(ValueError, match="unique"):
        LoadCascade("chain", (member, member), "leaf")
    with pytest.raises(ValueError, match="terminal"):
        LoadCascade("chain", (member,), "b1")

    continuous = SurplusLoad("b1", "not storage", 100)
    leaf = SurplusLoad("leaf", "leaf", 100)
    with pytest.raises(ValueError, match="energy-limited"):
        SystemConfig(
            loads=(continuous, leaf),
            cascades=(LoadCascade("chain", (member,), "leaf"),),
        )


def test_legacy_result_remains_without_cascade_payload() -> None:
    config, inputs = _system()
    legacy = plan(replace(config, cascades=()), inputs)
    assert legacy.cascade_plans == ()
    assert not any(item.managed_by_cascade for item in legacy.load_plans)


def test_idle_slot_has_no_phantom_root_overhead() -> None:
    """No active cascade path means zero Root energy even with two outputs."""
    config, inputs = _system(members=2, socs=(50.0, 50.0), caps=True)

    result = plan(config, inputs)

    assert all(not load_plan.schedule[0] for load_plan in result.load_plans)
    assert result.cascade_plans[0].flows[0].root_input_wh == 0.0
    assert result.cascade_plans[0].flows[0].segments == ()


def test_cascade_rejection_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    config, inputs = _system()
    legacy_config = replace(config, cascades=())
    base = plan(legacy_config, inputs)
    cascade = config.cascades[0]

    assert (
        cascade_core._allocate_aux_now(cascade, config, replace(inputs, slots=()), base)
        is None
    )
    assert (
        cascade_core.augment_cascade_plans(
            legacy_config, inputs, base, lambda _inputs, _segments: base
        )
        is base
    )

    allocation = (
        (cascade_core.CascadeSourceSegment(0, 0.0, 0.5, "aux", "b1", False, 150.0),),
        {"b1": 82.5},
        False,
    )
    # Root becoming available in the replan rejects auxiliary service.
    root_inputs = replace(inputs, start_soc_percent=50.0)
    root_result = plan(legacy_config, root_inputs)
    allocations = iter((allocation, None))
    monkeypatch.setattr(
        cascade_core,
        "_allocate_aux_now",
        lambda *_args, **_kwargs: next(allocations),
    )
    rejected = cascade_core.augment_cascade_plans(
        config, inputs, base, lambda _inputs, _segments: root_result
    )
    assert rejected.cascade_plans[0].planned_aux_energy_wh == 0

    monkeypatch.setattr(
        cascade_core, "_allocate_aux_now", lambda *_args, **_kwargs: allocation
    )
    still_rejected = cascade_core.augment_cascade_plans(
        config, inputs, base, lambda _inputs, _segments: root_result
    )
    assert still_rejected.cascade_plans[0].planned_aux_energy_wh == 0


def test_aux_moves_to_next_member_and_finishes_at_target() -> None:
    config, inputs = _system(members=2, socs=(50.0, 90.0))
    no_pv = replace(inputs, slots=_slots(0, 0))

    result = plan(config, no_pv).cascade_plans[0]

    assert result.flows[0].segments[0].source_load_id == "b2"
    assert result.flows[0].member_flows[0].soc_end_percent == 50.0

    target_config, target_inputs = _system(members=2, socs=(50.0, 50.0))
    assert (
        plan(target_config, target_inputs).cascade_plans[0].planned_aux_energy_wh == 0
    )

    # A new episode may not start for a sub-dwell residual, but a running one
    # consumes the tail instead of abandoning the configured 50 % target.
    tail_config, tail_inputs = _system(socs=(54.0,))
    tail_inputs = replace(tail_inputs, slots=_slots(0, 0))
    assert plan(tail_config, tail_inputs).cascade_plans[0].planned_aux_energy_wh == 0
    tail_inputs = replace(
        tail_inputs,
        cascade_runtime_states=(
            CascadeRuntimeState("chain", NOW.date(), "running", active_source_id="b1"),
        ),
    )
    soc = 54.0
    for _ in range(20):
        rolling = replace(
            tail_inputs,
            load_states=(
                SurplusLoadState("b1", soc_percent=soc),
                SurplusLoadState("leaf"),
            ),
        )
        tail = plan(tail_config, rolling).cascade_plans[0]
        if tail.planned_aux_energy_wh == 0:
            break
        soc = tail.flows[0].member_flows[0].soc_end_percent

    assert soc == pytest.approx(50.0)
    assert tail.planned_aux_energy_wh == 0


def test_aux_headroom_is_used_before_avoidable_early_feedin() -> None:
    """Recharge demand for the 50 % targets outranks early grid feed-in."""
    config, inputs = _system(members=2)
    config = replace(
        config,
        feedin=FeedInParams(
            enabled=True,
            max_w=2000.0,
            min_soc_percent=20.0,
            deadline_hour=20,
        ),
    )
    inputs = replace(
        inputs,
        slots=_slots(0, 0, 0, 0, 0, 0, 1300, 1300, 1300, 1300, 1300),
    )

    without_cascade = plan(replace(config, cascades=()), inputs)
    result = plan(config, inputs)
    cascade = result.cascade_plans[0]

    # The daylight terminal still has gaps: no additional deep cycle is allowed.
    assert cascade.planned_aux_energy_wh == pytest.approx(1600)
    assert min(
        cascade.flows[-1].member_flows[index].soc_end_percent for index in range(2)
    ) == pytest.approx(50.0)
    cascade_feedin = sum(flow.feedin_wh for flow in result.trajectory.flows)
    baseline_feedin = sum(flow.feedin_wh for flow in without_cascade.trajectory.flows)
    assert baseline_feedin > 0
    assert cascade_feedin < baseline_feedin
    assert cascade_feedin < 100


def test_preexisting_recovery_debt_outranks_member_topup_and_early_feedin() -> None:
    """Scarce Root surplus restores every 50 % target before any top-up.

    This is the live Bad-cascade shape from 2026-09-02: both Fossibots start
    near 20 %, the terminal remains the first consumer, and the remaining PV
    can restore both members to 50 %. The old load-outer allocator filled B1
    to 80 %, left B2 at 20 %, and then classified the residual export as
    eligible for early feed-in.
    """
    config, inputs = _system(members=2, socs=(20.0, 20.0))
    config = replace(
        config,
        feedin=FeedInParams(
            enabled=True,
            max_w=2000.0,
            min_soc_percent=20.0,
            deadline_hour=12,
        ),
    )
    inputs = replace(
        inputs,
        start_soc_percent=90.0,
        slots=_slots(400, 600, 800, 800, 800, 800),
    )

    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    final_soc = [flow.soc_end_percent for flow in cascade.flows[-1].member_flows]

    assert result.load_plans[-1].load_id == "leaf"
    assert result.load_plans[-1].planned_energy_wh == 1500.0
    assert min(final_soc) >= 50.0
    # Operator 2026-09-07: recovery alone does not authorize feed-in while
    # the terminal still has a gap before the house battery fills.
    assert sum(flow.feedin_wh for flow in result.trajectory.flows) == 0.0


@pytest.mark.parametrize("watts, parallel", [(1500, False), (1515, True)])
def test_recovery_uses_parallel_direct_pv_before_early_feedin(watts, parallel) -> None:
    """Terminal-created headroom is offered to recovery before feed-in.

    The house battery is still charging in the first slots, so the old
    grid-export-only member gate scheduled almost no Fossibot charging.  The
    terminal's later pass-3 block then created refill headroom, but only the
    still-later feed-in pass could see it and exported roughly 0.9 kWh while
    B1/B2 ended at 45/20 %.  Two 500 W inputs plus the terminal need another 15 W for standby;
    the full-day proof still refills the house battery from later clipping.
    """
    config, inputs = _system(members=2, socs=(20.0, 20.0))
    config = replace(
        config,
        loads=tuple(replace(load, nominal_power_w=500.0) for load in config.loads),
        feedin=FeedInParams(
            enabled=True,
            max_w=2000.0,
            min_soc_percent=20.0,
            deadline_hour=12,
        ),
    )
    inputs = replace(
        inputs,
        start_soc_percent=50.0,
        slots=_slots(watts, watts, watts, 700, 700, 700, 700),
    )

    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    b1, b2 = result.load_plans[:2]

    # Global config order gives B1 the first complete recovery opportunity.
    # Its short final increment is a contiguous extension, not a new action;
    # useful terminal service still runs before either storage task.
    assert [flow.soc_end_percent for flow in cascade.flows[-1].member_flows] == (
        pytest.approx([50.0, 45.0])
    )
    assert b1.planned_energy_wh + b2.planned_energy_wh == pytest.approx(1100)
    _assert_storage_blocks_respect_start_minima(config, inputs, (b1, b2))
    assert (
        any(on1 and on2 for on1, on2 in zip(b1.schedule, b2.schedule, strict=True))
        is parallel
    )
    assert sum(flow.feedin_wh for flow in result.trajectory.flows) < 200.0
    assert result.grid_import_kwh == 0.0


def test_sunny_following_day_does_not_mask_bad_cascade_recovery_today() -> None:
    """Full-plan regression for the live Bad cascade's cross-day subtraction."""
    config, inputs = _system(members=2, socs=(20.0, 20.0))
    config = replace(
        config,
        loads=tuple(replace(load, nominal_power_w=500.0) for load in config.loads),
        feedin=FeedInParams(
            enabled=True,
            max_w=2000.0,
            min_soc_percent=20.0,
            deadline_hour=12,
        ),
    )
    today_pv = (1500, 1500, 1500, 700, 700, 700, 700)
    today_slots = tuple(
        HourSlot(i, NOW + timedelta(hours=i), 1.0, 6 + i, pv, 0.0, 0.0)
        for i, pv in enumerate(today_pv)
    )
    tomorrow = NOW + timedelta(days=1)
    tomorrow_slots = tuple(
        HourSlot(
            len(today_slots) + i,
            tomorrow + timedelta(hours=i),
            1.0,
            6 + i,
            1800.0,
            0.0,
            0.0,
        )
        for i in range(6)
    )
    inputs = replace(
        inputs,
        start_soc_percent=50.0,
        slots=(*today_slots, *tomorrow_slots),
    )

    result = plan(config, inputs)
    today_end = result.cascade_plans[0].flows[len(today_slots) - 1]
    today_feedin = sum(
        flow.feedin_wh
        for slot, flow in zip(inputs.slots, result.trajectory.flows, strict=True)
        if slot.start.date() == NOW.date()
    )

    assert [flow.soc_end_percent for flow in today_end.member_flows] == (
        pytest.approx([50.0, 45.0])
    )
    # Tomorrow cannot mask today's physical debt. The same 1100 Wh charge
    # is now distributed in configured order, including safe continuations.
    assert sum(
        sum(item.run_hours[: len(today_slots)]) * 500 for item in result.load_plans[:2]
    ) == pytest.approx(1100)
    _assert_storage_blocks_respect_start_minima(config, inputs, result.load_plans[:2])
    assert today_feedin < 200.0
    assert result.grid_import_kwh == 0.0


def test_plan_can_contain_two_aux_episodes_separated_by_root_slots() -> None:
    """A Root interval separates, but no longer forbids, another Aux episode."""
    config, inputs = _system(members=3, socs=(90.0, 90.0, 20.0))
    inputs = replace(
        inputs,
        start_soc_percent=5.0,
        slots=_slots(0.0, 0.0, 3000.0, 3000.0, 3000.0, 0.0),
    )

    cascade = plan(config, inputs).cascade_plans[0]
    aux_slots = [index for index, _segment in _aux_segments(cascade)]
    episode_starts = [
        slot
        for index, slot in enumerate(aux_slots)
        if index == 0 or slot > aux_slots[index - 1] + 1
    ]

    assert len(episode_starts) == 2
    assert all(cascade.flows[index].root_input_wh > 0 for index in (3, 4))
    assert episode_starts[0] < 3 < episode_starts[1]


def test_aux_predrains_before_solar_without_booking_future_headroom_early() -> None:
    """Only already-created headroom may absorb the later solar surplus."""
    config, inputs = _system(socs=(90.0,))
    inputs = replace(
        inputs,
        start_soc_percent=95.0,
        slots=_slots(0.0, 0.0, 2000.0, 2000.0, 0.0, 0.0),
    )

    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    member = result.load_plans[0]

    assert sum(
        segment.terminal_energy_wh
        for flow in cascade.flows[:2]
        for segment in flow.segments
        if segment.source == "aux"
    ) == pytest.approx(600.0)
    assert member.run_hours[:2] == (0.0, 0.0)
    assert member.run_hours[2:4] == (1.0, 1.0)
    assert member.planned_energy_wh == pytest.approx(600.0)
    assert all(
        flow.member_flows[0].input_wh
        == pytest.approx(flow.member_flows[0].battery_charge_wh)
        for flow in cascade.flows
    )
    assert cascade.flows[-1].member_flows[0].soc_end_percent >= 50.0
    assert result.trajectory.total_export_wh == pytest.approx(2800.0)


def test_fragmented_aux_capacity_keeps_feasible_minimum_runtime_episodes() -> None:
    """An unusable third fragment must not discard two valid Aux episodes."""
    config, inputs = _system(socs=(68.0,))
    pv = (0.0, 3000.0, 0.0, 3000.0, 0.0)
    slots = tuple(
        HourSlot(
            index,
            NOW + timedelta(hours=0.5 * index),
            0.5,
            6 + index // 2,
            value,
            0.0,
            0.0,
        )
        for index, value in enumerate(pv)
    )
    inputs = replace(inputs, start_soc_percent=95.0, slots=slots)

    cascade = plan(config, inputs).cascade_plans[0]
    aux_slots = [index for index, _segment in _aux_segments(cascade)]

    assert cascade.planned_aux_energy_wh == pytest.approx(300.0)
    assert aux_slots == [2, 4]
    assert cascade.flows[-1].member_flows[0].soc_end_percent >= 50.0


def test_new_aux_episode_reserves_transition_before_useful_energy() -> None:
    """Wake/actor/proof time occupies the slot without phantom service Wh."""
    config, inputs = _system(socs=(90.0,))
    config = replace(
        config,
        cascades=(replace(config.cascades[0], startup_transition_s=600.0),),
    )
    inputs = replace(inputs, slots=_slots(0.0))

    cascade = plan(config, inputs).cascade_plans[0]
    segments = cascade.flows[0].segments

    assert sum(segment.transition_hours for segment in segments) == pytest.approx(
        10.0 / 60.0
    )
    assert cascade.planned_aux_energy_wh == pytest.approx(250.0)
    assert sum(segment.run_hours for segment in segments) == pytest.approx(1.0)
    assert cascade.flows[0].terminal_served_wh == pytest.approx(250.0)


def test_transition_plus_minimum_runtime_must_fit_episode_window() -> None:
    """A short forecast tail cannot start an actor path it cannot complete."""
    config, inputs = _system(socs=(90.0,))
    config = replace(
        config,
        cascades=(replace(config.cascades[0], startup_transition_s=600.0),),
    )
    inputs = replace(
        inputs,
        slots=(HourSlot(0, NOW, 0.6, 6, 0.0, 0.0, 0.0),),
    )

    assert plan(config, inputs).cascade_plans[0].planned_aux_energy_wh == 0.0


def test_recovery_does_not_postpone_house_charge_without_same_day_export() -> None:
    """Direct PV recovery is not a free pre-charge without later clipping."""
    config, inputs = _system(socs=(20.0,))
    inputs = replace(inputs, start_soc_percent=50.0, slots=_slots(1000))

    result = plan(config, inputs)

    assert result.load_plans[0].planned_energy_wh == 0.0
    assert result.trajectory.total_export_wh == 0.0


def test_recovery_catchup_keeps_unavailable_and_zero_power_members_off() -> None:
    """The post-terminal retry retains availability and measured-power gates."""
    config, inputs = _system(members=2, socs=(20.0, 20.0))
    config = replace(
        config,
        loads=tuple(replace(load, nominal_power_w=500.0) for load in config.loads),
    )
    inputs = replace(
        inputs,
        start_soc_percent=50.0,
        slots=_slots(1500, 1500, 1500, 700, 700, 700, 700),
        load_states=(
            replace(inputs.load_states[0], available=False),
            replace(inputs.load_states[1], saturated_power_w=0.0),
            inputs.load_states[2],
        ),
    )

    result = plan(config, inputs)

    assert result.load_plans[0].planned_energy_wh == 0.0
    assert result.load_plans[1].planned_energy_wh == 0.0


def test_empty_horizon_and_unrelated_global_load_keep_cascade_contract() -> None:
    """The wrapper keeps ordinary loads and the empty-horizon fast return."""
    config, inputs = _system()
    ordinary = SurplusLoad("ordinary", "Ordinary", 200.0)
    config = replace(config, loads=(ordinary, *config.loads))
    inputs = replace(
        inputs,
        slots=(),
        load_states=(SurplusLoadState("ordinary"), *inputs.load_states),
    )

    result = plan(config, inputs)

    assert [load_plan.load_id for load_plan in result.load_plans] == [
        "ordinary",
        "b1",
        "leaf",
    ]
    assert result.cascade_plans[0].flows == ()


def test_recovery_catchup_skips_existing_and_spilling_member_bookings() -> None:
    """Catch-up fills free PV only; it never overlaps an accepted Root run."""
    config, inputs = _system(socs=(20.0,))
    durations = (0.25, 0.25, 1.0, 1.0)
    slots = tuple(
        HourSlot(
            index,
            NOW + timedelta(hours=sum(durations[:index])),
            duration,
            6 + index,
            500.0 * duration,
            0.0,
            0.0,
        )
        for index, duration in enumerate(durations)
    )
    inputs = replace(inputs, start_soc_percent=95.0, slots=slots)
    schedule = (True, False, True, False)
    run_hours = (0.25, 0.0, 1.0, 0.0)
    extra = (75.0, 0.0, 300.0, 0.0)
    member_plan = LoadPlan(
        "b1",
        schedule,
        375.0,
        run_hours=run_hours,
    )
    trajectory = simulate(config, inputs, 20.0, extra_ac_wh=extra)

    plans, _extra, _trajectory = (
        optimize_core._allocate_recovery_after_continuous_loads(
            config,
            inputs,
            20.0,
            [member_plan],
            extra,
            trajectory,
            {"b1": 975.0},
        )
    )

    # Slot 0 is already booked. A dwell start in the 15-minute slot 1 would
    # spill into booked slot 2, so the only safe catch-up is slot 3.
    assert plans[0].schedule == (True, False, True, True)


def test_recovery_catchup_rejects_added_import_and_protected_soc_dip() -> None:
    """The full-day opportunity never weakens the import or SOC hard gates."""
    config, inputs = _system(socs=(20.0,))
    member_plan = LoadPlan("b1", (False,), 0.0, run_hours=(0.0,))

    import_inputs = replace(
        inputs,
        start_soc_percent=config.battery.soc_min_percent,
        slots=(HourSlot(0, NOW, 1.0, 6, 300.0, 0.0, 400.0),),
    )
    import_trajectory = simulate(config, import_inputs, 20.0)
    import_plans, *_ = optimize_core._allocate_recovery_after_continuous_loads(
        config,
        import_inputs,
        20.0,
        [member_plan],
        (0.0,),
        import_trajectory,
        {"b1": 600.0},
    )
    assert import_plans[0].planned_energy_wh == 0.0

    dip_config = replace(
        config,
        control=replace(config.control, inverter_min_soc_percent=5.0),
    )
    dip_slots = (
        HourSlot(0, NOW, 1.0, 6, 300.0, 0.0, 0.0),
        HourSlot(1, NOW + timedelta(hours=1), 1.0, 7, 0.0, 200.0, 0.0),
        HourSlot(2, NOW + timedelta(hours=2), 1.0, 8, 6000.0, 0.0, 0.0),
    )
    dip_inputs = replace(inputs, start_soc_percent=11.0, slots=dip_slots)
    dip_plan = replace(member_plan, schedule=(False,) * 3, run_hours=(0.0,) * 3)
    dip_trajectory = simulate(dip_config, dip_inputs, 5.0)
    dip_plans, *_ = optimize_core._allocate_recovery_after_continuous_loads(
        dip_config,
        dip_inputs,
        5.0,
        [dip_plan],
        (0.0,) * 3,
        dip_trajectory,
        {"b1": 300.0},
    )
    assert not dip_plans[0].schedule[0]


def test_recovery_final_dwell_may_cross_50_to_avoid_export() -> None:
    """A minimum dwell closes a sub-quantum debt after strict recovery.

    This freezes the last edge from the 2026-09-02 live replay: B1 was left at
    49.46 % and energy was fed in because its remaining recovery debt was
    smaller than a five-minute activation. The slight overshoot is allowed
    only in the post-recovery rounding pass and remains export-backed.
    """
    config, inputs = _system(socs=(49.4,))
    config = replace(
        config,
        loads=(
            replace(config.loads[0], nominal_power_w=300.0, min_runtime_min=5),
            config.loads[1],
        ),
    )
    inputs = replace(
        inputs,
        start_soc_percent=95.0,
        slots=_slots(1000.0),
        load_states=(
            replace(inputs.load_states[0], learned_power_w=250.0),
            inputs.load_states[1],
        ),
    )
    member_plan = LoadPlan("b1", (False,), 0.0, run_hours=(0.0,))
    trajectory = simulate(config, inputs, 20.0)

    plans, _extra, updated = optimize_core._allocate_recovery_after_continuous_loads(
        config,
        inputs,
        20.0,
        [member_plan],
        (0.0,),
        trajectory,
        {"b1": 12.0},
    )

    # New storage actions obey the shared 15-minute / 50-Wh AC minimum,
    # even when the configured device dwell is only five minutes.
    assert plans[0].planned_energy_wh == pytest.approx(250.0 * 15.0 / 60.0)
    assert trajectory.total_export_wh - updated.total_export_wh == pytest.approx(
        plans[0].planned_energy_wh
    )


def test_post_terminal_retry_uses_residual_export_for_member_topup() -> None:
    """After all recovery attempts, visible export still serves normal top-up."""
    config, inputs = _system(socs=(60.0,))
    inputs = replace(inputs, start_soc_percent=95.0, slots=_slots(1000.0, 1000.0))
    member_plan = LoadPlan("b1", (False, False), 0.0, run_hours=(0.0, 0.0))
    trajectory = simulate(config, inputs, 20.0)

    plans, _extra, updated = optimize_core._allocate_recovery_after_continuous_loads(
        config,
        inputs,
        20.0,
        [member_plan],
        (0.0, 0.0),
        trajectory,
        {"b1": 600.0},
        visible_export_only=True,
        today_only=False,
        repeat_final_rounding=False,
        phase_name="top-up",
    )

    assert plans[0].planned_energy_wh == pytest.approx(600.0)
    assert trajectory.total_export_wh - updated.total_export_wh == pytest.approx(600.0)
    assert any("top-up after terminal plan" in reason for reason in plans[0].reasons)


def test_tomorrows_export_cannot_back_today_below_target_predrain() -> None:
    """The protected reserve needs export and recovery on this local day."""
    # B1 has unconditional energy above 50 %, while B2 starts below target.
    # All export and recovery opportunity is tomorrow. The old horizon-wide
    # contract discharged B1 below 50 % this evening and promised recovery on
    # the following export day; today's contract must stop at 50 %.
    config, inputs = _system(members=2, socs=(84.9, 48.0))
    now = datetime(2026, 8, 23, 18)
    slots = tuple(
        HourSlot(
            index,
            now + timedelta(hours=index),
            1.0,
            (18 + index) % 24,
            1200.0 if 16 <= index <= 21 else 0.0,
            0.0,
            0.0,
        )
        for index in range(30)
    )
    inputs = replace(inputs, now=now, start_soc_percent=95.0, slots=slots)

    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    b1_soc = [flow.member_flows[0].soc_end_percent for flow in cascade.flows]

    assert min(b1_soc) == pytest.approx(50.0)
    assert cascade.recovery_deadline is None
    # Tomorrow's substantial surplus still permits top-up, followed by Aux to 50 %.
    assert [
        flow.soc_end_percent for flow in cascade.flows[-1].member_flows
    ] == pytest.approx([50, 50])
    reached = dict(cascade.recovery_reached_at)
    assert reached["b1"] is not None
    assert reached["b1"].date() == date(2026, 8, 23)
    assert reached["b2"] is not None
    assert reached["b2"].date() == date(2026, 8, 24)
    assert cascade.proposed_runtime is not None
    assert cascade.proposed_runtime == CascadeRuntimeState(cascade_id="chain")


def test_tomorrow_member_booking_does_not_mask_today_recovery_retry() -> None:
    """A future plan cannot satisfy the subtraction for today's 50 % debt."""
    config, inputs = _system(socs=(20.0,))
    slots = (
        HourSlot(0, NOW, 1.0, 6, 1000.0, 0.0, 0.0),
        HourSlot(1, NOW + timedelta(days=1), 1.0, 6, 1000.0, 0.0, 0.0),
    )
    inputs = replace(inputs, start_soc_percent=95.0, slots=slots)
    member_plan = LoadPlan("b1", (False, True), 300.0, run_hours=(0.0, 1.0))
    trajectory = simulate(config, inputs, 20.0, extra_ac_wh=(0.0, 300.0))

    plans, _extra, updated = optimize_core._allocate_recovery_after_continuous_loads(
        config,
        inputs,
        20.0,
        [member_plan],
        (0.0, 300.0),
        trajectory,
        {"b1": 300.0},
    )

    assert plans[0].schedule == (True, True)
    assert trajectory.flows[0].grid_export_wh - updated.flows[0].grid_export_wh == (
        pytest.approx(300.0)
    )


def test_today_recovery_dwell_may_not_spill_past_local_midnight() -> None:
    """The same-day 50 % promise rejects a dwell completed tomorrow."""
    config, inputs = _system(socs=(20.0,))
    now = datetime(2026, 8, 23, 23, 45)
    slots = (
        HourSlot(0, now, 0.25, 23, 250.0, 0.0, 0.0),
        HourSlot(1, now + timedelta(minutes=15), 1.0, 0, 1000.0, 0.0, 0.0),
    )
    inputs = replace(inputs, now=now, start_soc_percent=95.0, slots=slots)
    member_plan = LoadPlan("b1", (False, False), 0.0, run_hours=(0.0, 0.0))
    trajectory = simulate(config, inputs, 20.0)

    plans, _extra, _updated = optimize_core._allocate_recovery_after_continuous_loads(
        config,
        inputs,
        20.0,
        [member_plan],
        (0.0, 0.0),
        trajectory,
        {"b1": 150.0},
    )

    assert plans[0].schedule == (False, False)


def test_effective_power_is_identical_in_allocator_root_and_member_soc() -> None:
    """Learned/capped power has one value across every energy boundary."""
    config, inputs = _system(socs=(50.0,), caps=True)
    inputs = replace(
        inputs,
        start_soc_percent=95.0,
        slots=_slots(1000.0),
        load_states=(
            replace(inputs.load_states[0], learned_power_w=400.0),
            replace(inputs.load_states[1], learned_power_w=425.0, available=False),
        ),
    )

    result = plan(config, inputs)
    member_plan = result.load_plans[0]
    flow = result.cascade_plans[0].flows[0]

    assert member_plan.planned_energy_wh == pytest.approx(250.0)
    assert flow.member_flows[0].input_wh == pytest.approx(250.0)
    assert flow.root_input_wh == pytest.approx(250.0)
    assert result.trajectory.flows[0].extra_ac_wh == pytest.approx(250.0)


def test_below_target_aux_is_not_used_when_terminal_already_prevents_export() -> None:
    """Protected reserve is not spent when the direct terminal removes export."""
    config, inputs = _system(socs=(48.0,))
    now = datetime(2026, 8, 23, 18)
    slots = tuple(
        HourSlot(
            index,
            now + timedelta(hours=index),
            1.0,
            (18 + index) % 24,
            1200.0 if 3 <= index <= 5 else 0.0,
            0.0,
            0.0,
        )
        for index in range(30)
    )
    inputs = replace(inputs, now=now, start_soc_percent=95.0, slots=slots)

    cascade = plan(config, inputs).cascade_plans[0]

    # No reserve may be spent before charging. Tomorrow can now use the
    # subsequently stored energy above 50%, without a pre-drain promise.
    assert all(flow.aux_terminal_wh == 0 for flow in cascade.flows[:6])
    # The complete direct terminal plan leaves less energy for storage cycling.
    assert cascade.planned_aux_energy_wh == pytest.approx(560)
    assert min(flow.member_flows[0].soc_end_percent for flow in cascade.flows) == 48.0
    assert cascade.flows[-1].member_flows[0].soc_end_percent == pytest.approx(50.0)


@pytest.mark.parametrize(
    "pv",
    [
        (0, 1000, 1000, 1000, 1000, 1000),
        (0, 0, 0, 1000, 1000, 1000),
        (0, 0, 500, 1500, 500, 0),
    ],
)
def test_aux_discharge_never_overlaps_member_charge(
    pv: tuple[float, ...],
) -> None:
    config, inputs = _system(members=2)
    cascade = plan(config, replace(inputs, slots=_slots(*pv))).cascade_plans[0]

    for flow in cascade.flows:
        aux_source_ids = {
            segment.source_load_id
            for segment in flow.segments
            if segment.source == "aux"
        }
        if aux_source_ids:
            assert flow.root_input_wh == 0
        assert all(
            member_flow.own_charge_input_wh == 0
            for member_flow in flow.member_flows
            if aux_source_ids
        )


def test_proving_episode_keeps_rolling_tail_instead_of_restarting_dwell() -> None:
    """The proof minute already belongs to the active terminal episode."""
    config, inputs = _system(socs=(54.0,))
    no_pv = replace(inputs, slots=_slots(0, 0))
    assert plan(config, no_pv).cascade_plans[0].planned_aux_energy_wh == 0

    proving = replace(
        no_pv,
        cascade_runtime_states=(
            CascadeRuntimeState("chain", None, "proving", active_source_id="b1"),
        ),
    )

    assert plan(config, proving).cascade_plans[0].planned_aux_energy_wh > 0


def test_source_caps_and_too_short_tail_are_skipped() -> None:
    config, inputs = _system(members=2, socs=(90, 90), caps=True)
    base = plan(replace(config, cascades=()), inputs)
    too_small_output = replace(
        config,
        cascades=(
            replace(
                config.cascades[0],
                members=(
                    replace(config.cascades[0].members[0], max_output_power_w=100),
                    config.cascades[0].members[1],
                ),
            ),
        ),
    )
    allocation = cascade_core._allocate_aux_now(
        too_small_output.cascades[0], too_small_output, inputs, base
    )
    assert allocation is not None
    assert allocation[0][0].source_load_id == "b2"


def test_aux_episode_stops_at_midnight_and_skips_sub_proof_capacity() -> None:
    config, inputs = _system(members=2, socs=(64.925, 90.0))
    one_slot = replace(inputs, slots=_slots(0))
    base = plan(replace(config, cascades=()), one_slot)

    allocation = cascade_core._allocate_aux_now(
        config.cascades[0], config, one_slot, base
    )

    assert allocation is not None
    assert {segment.source_load_id for segment in allocation[0]} == {"b1"}

    today_slot = _slots(0)[0]
    tomorrow_slot = replace(
        today_slot,
        index=1,
        start=NOW + timedelta(days=1),
    )
    across_midnight = replace(inputs, slots=(today_slot, tomorrow_slot))
    across_base = plan(replace(config, cascades=()), across_midnight)
    midnight_allocation = cascade_core._allocate_aux_now(
        config.cascades[0], config, across_midnight, across_base
    )
    assert midnight_allocation is not None
    assert {segment.slot_index for segment in midnight_allocation[0]} == {0}

    tomorrow_only = replace(inputs, slots=(tomorrow_slot,))
    tomorrow_base = plan(replace(config, cascades=()), tomorrow_only)
    assert (
        cascade_core._allocate_aux_now(
            config.cascades[0], config, tomorrow_only, tomorrow_base
        )
        is None
    )


def test_cascade_golden_snapshot() -> None:
    """Freeze direct PV, B1→B2, skip, recovery, return and Root boundary."""
    config, inputs = _system(members=2)
    aux = plan(config, inputs).cascade_plans[0]
    root_result = plan(config, replace(inputs, start_soc_percent=50.0))
    root = root_result.cascade_plans[0]

    skip_config, skip_inputs = _system(
        members=2, socs=(20.0, 90.0), cache=True, caps=True
    )
    skip_config = replace(
        skip_config,
        loads=(replace(skip_config.loads[0], capacity_wh=500), *skip_config.loads[1:]),
        cascades=(
            replace(
                skip_config.cascades[0],
                members=(
                    replace(
                        skip_config.cascades[0].members[0], recovery_soc_percent=40
                    ),
                    skip_config.cascades[0].members[1],
                ),
            ),
        ),
    )
    skip = plan(skip_config, skip_inputs).cascade_plans[0]
    snapshot = {
        "b1_to_b2": {
            "aux_wh": aux.planned_aux_energy_wh,
            "first_source": _aux_segments(aux)[0][1].source_load_id,
            "first_slot": _aux_segments(aux)[0][0],
            "root_wh": aux.planned_root_energy_wh,
        },
        "direct_pv": {
            "aux_wh": root.planned_aux_energy_wh,
            "direct_pv_segments": sum(
                segment.source == "direct_pv"
                for flow in root.flows
                for segment in flow.segments
            ),
        },
        "house_battery_return": {
            "first_source": root.flows[0].segments[0].source,
            "root_wh": root.planned_root_energy_wh,
        },
        "recovery": {
            "deadline": aux.recovery_deadline,
            "members_reached": sum(
                value is not None for _, value in aux.recovery_reached_at
            ),
        },
        "root_balance": {
            "extra_ac_wh": sum(
                flow.extra_ac_wh for flow in root_result.trajectory.flows
            ),
            "root_wh": root.planned_root_energy_wh,
        },
        "skip": {
            "aggregate_soc": skip.aggregate_soc_percent,
            "aux_wh": skip.planned_aux_energy_wh,
            "first_source": _aux_segments(skip)[0][1].source_load_id,
            "first_slot": _aux_segments(skip)[0][0],
            "root_wh": skip.planned_root_energy_wh,
            "stale": skip.aggregate_soc_stale,
        },
    }
    golden = json.loads(Path(__file__).with_name("golden_cascade.json").read_text())
    assert snapshot == golden

    # B1 can supply only 0.49 h, but the full target episode continues with B2.
    tail_config, short_tail_inputs = _system(members=2, socs=(59.49375, 90), caps=True)
    tail_base = plan(replace(tail_config, cascades=()), short_tail_inputs)
    allocation = cascade_core._allocate_aux_now(
        tail_config.cascades[0], tail_config, short_tail_inputs, tail_base
    )
    assert allocation is not None
    assert [segment.source_load_id for segment in allocation[0]][:2] == ["b1", "b2"]

    blocked_passthrough = replace(
        tail_config,
        cascades=(
            replace(
                tail_config.cascades[0],
                members=(
                    tail_config.cascades[0].members[0],
                    replace(
                        tail_config.cascades[0].members[1],
                        max_passthrough_power_w=100,
                    ),
                ),
            ),
        ),
    )
    allocation = cascade_core._allocate_aux_now(
        blocked_passthrough.cascades[0],
        blocked_passthrough,
        short_tail_inputs,
        tail_base,
    )
    assert allocation is not None
    assert allocation[0][0].source_load_id == "b2"


@pytest.mark.parametrize("initial", [10.0, 100.0])
def test_idle_soc_is_conserved_outside_dispatch_targets(initial):
    """Targets restrict new flows; they never add or erase stored energy."""
    config, inputs = _system(socs=(initial,))
    inputs = replace(
        inputs,
        slots=_slots(0, 0, 0),
        load_states=tuple(
            replace(state, available=False) for state in inputs.load_states
        ),
    )
    result = plan(config, inputs)
    for slot in result.cascade_plans[0].flows:
        member = slot.member_flows[0]
        assert member.soc_start_percent == pytest.approx(initial)
        assert member.soc_end_percent == pytest.approx(initial)
        assert member.battery_charge_wh == member.battery_discharge_wh == 0.0


def test_missing_soc_remains_unknown_in_core_flow():
    config, inputs = _system()
    inputs = replace(
        inputs,
        load_states=tuple(
            replace(state, soc_percent=None, soc_source="missing", available=False)
            for state in inputs.load_states
        ),
    )
    cascade = plan(config, inputs).cascade_plans[0]
    assert cascade.aggregate_soc_percent is None
    assert all(not flow.member_flows[0].soc_known for flow in cascade.flows)


@pytest.mark.parametrize("cap", [100.0, 300.0, 500.0, 600.0])
def test_root_passthrough_caps_bound_simultaneous_power(cap):
    """Two 300 W consumers cannot share a 500 W path, even at short duty cycles."""
    config, inputs = _system(members=2, socs=(90.0, 20.0))
    chain = config.cascades[0]
    config = replace(
        config,
        cascades=(
            replace(
                chain,
                members=(
                    replace(chain.members[0], max_passthrough_power_w=cap),
                    chain.members[1],
                ),
            ),
        ),
    )
    inputs = replace(inputs, start_soc_percent=95, slots=_slots(2000, 2000, 2000))
    result = plan(config, inputs)
    downstream = [item for item in result.load_plans if item.load_id in ("b2", "leaf")]
    for index in range(len(inputs.slots)):
        watts = sum(300 for item in downstream if item.schedule[index])
        assert watts <= cap
    if cap < 300:
        assert all(not any(item.schedule) for item in downstream)
    else:
        assert any(any(item.schedule) for item in downstream)
    for flow in result.cascade_plans[0].flows:
        for member in flow.member_flows:
            delta = 2000 * (member.soc_end_percent - member.soc_start_percent) / 100
            assert delta == pytest.approx(
                member.battery_charge_wh - member.battery_discharge_wh
            )


@pytest.mark.parametrize(
    "pv, profile, hours",
    [(165.0, (), 0.0), (165.0, ((0.5, 315), (1, 15)), 0.5), (315.0, (), 1.0)],
)
def test_charge_timeline_retains_planned_duration(pv, profile, hours):
    config, inputs = _system(socs=(50.0,))
    inputs = replace(
        inputs,
        start_soc_percent=95.0,
        slots=(replace(_slots(pv)[0], pv_segments=profile),),
        load_states=(
            SurplusLoadState("b1", soc_percent=50.0),
            SurplusLoadState("leaf", available=False),
        ),
    )
    result = plan(config, inputs)
    flow = result.cascade_plans[0].flows[0].member_flows[0]
    assert flow.charge_hours == hours
    assert flow.own_charge_input_wh == hours * 300.0


@pytest.mark.parametrize("socs", [(90.0, 90.0), (30.0, 40.0)])
def test_root_output_losses_match_house_trajectory_in_every_slot(socs):
    """The house pays root supply once; isolated Aux must not drain it."""
    config, inputs = _system(members=2, socs=socs, caps=True)
    inputs = replace(
        inputs, start_soc_percent=95.0, slots=_slots(1000, 1000, 1000, 0, 0, 0)
    )
    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    assert cascade.planned_root_energy_wh > 0
    for house, flow in zip(result.trajectory.flows, cascade.flows, strict=True):
        assert house.extra_ac_wh == pytest.approx(flow.root_input_wh)
    loads = {item.load_id: item for item in result.load_plans}
    for i, flow in enumerate(cascade.flows):
        # B1 output feeds B2 and leaf; B2 output feeds only leaf. Parallel
        # consumers share an output, so standby energy follows their union.
        expected = sum(
            (250.0 if key.startswith("b") else 300.0) * item.run_hours[i]
            for key, item in loads.items()
        )
        expected += 5 * max(loads["b2"].run_hours[i], loads["leaf"].run_hours[i])
        expected += 5 * loads["leaf"].run_hours[i]
        assert flow.root_input_wh == pytest.approx(expected)


def test_output_loss_increment_is_shared_and_ignores_other_paths():
    trial = [150.0, 150.0]
    optimize_core._add_path_overheads(
        trial,
        "leaf",
        [(0, 0.5), (1, 0.5)],
        {"leaf": (0.0, 0.25), "b2": (1.0, 0.0), "other": (0.0, 0.0)},
        ((("b2", "leaf"), 20.0), (("other",), 50.0)),
    )
    assert trial == [150.0, 160.0]


@pytest.mark.parametrize("soc", [48.9, 49.9, 50.0, 50.1])
def test_small_target_deviation_does_not_create_storage_micro_actions(soc):
    """A 22 Wh deficit and a five-minute PV fragment do not warrant cycling."""
    config, inputs = _system(socs=(soc,))
    config = replace(
        config,
        loads=tuple(
            replace(load, min_runtime_min=5) if load.energy_limited else load
            for load in config.loads
        ),
    )
    inputs = replace(
        inputs,
        start_soc_percent=95,
        slots=_slots(325, 325, 325, 0),
        load_states=(
            replace(inputs.load_states[0], soc_percent=soc),
            inputs.load_states[1],
        ),
    )
    result = plan(config, inputs)
    storage, terminal = result.load_plans
    assert not any(storage.schedule)
    assert result.cascade_plans[0].planned_aux_energy_wh == 0
    assert result.grid_import_kwh == 0
    assert all(terminal.run_hours[i] == 1 for i in range(3))


@pytest.mark.parametrize(
    "pv",
    [
        (800, 1400, 1400, 800, 600, 300, 0),
        (500, 1600, 1000, 700, 600, 100, 0),
        (1400, 1400, 1400, 1000, 800, 0, 0),
    ],
)
def test_storage_never_displaces_complete_terminal_plan_or_books_its_gaps(pv):
    """Storage only takes capacity left after the full direct terminal plan."""
    config, inputs = _system(members=2, socs=(48.9, 52.3), caps=True)
    config = replace(
        config,
        loads=tuple(
            replace(load, min_runtime_min=5)
            if load.energy_limited
            else replace(
                load, nominal_power_w=447, battery_tolerance=0.15, min_runtime_min=15
            )
            for load in config.loads
        ),
    )
    inputs = replace(inputs, start_soc_percent=77, slots=_slots(*pv))
    terminal_only = plan(
        config,
        replace(
            inputs,
            load_states=tuple(
                replace(state, available=False) if state.load_id != "leaf" else state
                for state in inputs.load_states
            ),
        ),
    )
    result = plan(config, inputs)
    terminal = result.load_plans[-1]
    assert terminal.run_hours == terminal_only.load_plans[-1].run_hours
    assert result.grid_import_kwh <= terminal_only.grid_import_kwh
    for storage in result.load_plans[:-1]:
        for i, hours in enumerate(storage.run_hours):
            if hours:
                assert terminal.run_hours[i] == inputs.slots[i].duration
                assert hours >= 0.25  # all new starts in these hourly scenarios
    assert result.cascade_plans[0].recovery_deadline is None


def test_small_aux_source_is_skipped_instead_of_creating_a_short_handover():
    config, inputs = _system(members=2, socs=(90, 52.3))
    result = plan(config, replace(inputs, slots=_slots(0, 0, 0, 0)))
    segments = [
        segment
        for flow in result.cascade_plans[0].flows
        for segment in flow.segments
        if segment.source == "aux"
    ]
    assert segments
    assert all(segment.source_load_id == "b1" for segment in segments)
    assert result.cascade_plans[0].flows[-1].member_flows[1].soc_end_percent == 52.3


@pytest.mark.parametrize(
    "power,buffer,confidence,dwell,start,pv,ac,expected",
    [
        (500, 15, 0.2, 90, 23, (1000, 3000, 200, 500), 0, (1, 0.5, 0, 0)),
        (300, 30, 0, 15, 6, (500, 0, 3000, 0), 200, (0.75, 0, 1, 0)),
    ],
)
def test_continuous_bridge_preserves_cross_midnight_dwell_and_reserve(
    power,
    buffer,
    confidence,
    dwell,
    start,
    pv,
    ac,
    expected,
):
    config, inputs = _system(socs=(50.0,))
    config = replace(
        config,
        cascades=(),
        battery=replace(config.battery, capacity_wh=1000),
        control=replace(
            config.control, soc_buffer_percent=buffer, predrain_pv_confidence=confidence
        ),
        loads=(
            config.loads[0],
            replace(config.loads[1], nominal_power_w=power, min_runtime_min=dwell),
        ),
    )
    now = NOW.replace(hour=start)
    inputs = replace(
        inputs,
        now=now,
        start_soc_percent=95.0,
        slots=tuple(
            HourSlot(i, now + timedelta(hours=i), 1.0, (start + i) % 24, value, ac, 0.0)
            for i, value in enumerate(pv)
        ),
    )
    plans, _, trajectory = optimize_core.allocate_loads(
        config,
        inputs,
        20.0,
        simulate(config, inputs, 20.0),
        direct_surplus_only_load_ids=frozenset({"b1"}),
    )
    assert plans[-1].run_hours == expected
    assert trajectory.total_import_wh == 0


@pytest.mark.parametrize("duration,soc", [(1 / 12, 95), (1, 20)])
def test_recovery_rejects_truncated_start_and_inverter_cutoff(duration, soc):
    config, inputs = _system(socs=(20.0,))
    config = replace(
        config,
        loads=(
            replace(config.loads[0], min_runtime_min=15, gate_stop_capable=False),
            config.loads[1],
        ),
    )
    inputs = replace(
        inputs,
        start_soc_percent=soc,
        slots=(HourSlot(0, NOW, duration, 6, 1000 * duration, 0, 0),),
    )
    initial = LoadPlan("b1", (False,), 0.0, run_hours=(0.0,))
    trajectory = simulate(config, inputs, 20.0)
    plans, _, updated = optimize_core._allocate_recovery_after_continuous_loads(
        config,
        inputs,
        20.0,
        [initial],
        (0.0,),
        trajectory,
        {"b1": 600.0},
        priority_terminals={},
    )
    assert plans[0].schedule == initial.schedule
    assert plans[0].planned_energy_wh == 0
    assert plans[0].rejected_candidates == (
        (0, "storage_action_too_small" if duration < 0.25 else "slot_not_serviceable"),
    )
    assert updated == trajectory


def test_aux_window_trimming_must_not_create_short_source_handover():
    config, inputs = _system(members=2, socs=(62.0, 90.0))
    inputs = replace(inputs, slots=_slots(0.0, 0.0, 0.0))
    base = plan(replace(config, cascades=()), inputs)
    base = replace(
        base,
        load_plans=tuple(
            replace(
                item,
                schedule=(False, True, False),
                run_hours=(0.0, 1.0, 0.0),
                planned_energy_wh=300.0,
            )
            if item.load_id == "leaf"
            else item
            for item in base.load_plans
        ),
    )
    # Two separate one-hour windows: B1 supplies 48 minutes, so packing a
    # full first window would hand over to B2 for just 12 minutes.
    allocation = cascade_core._allocate_aux_now(
        config.cascades[0], config, inputs, base
    )
    assert allocation is not None
    segments, end_soc, _ = allocation
    assert [(s.slot_index, s.source_load_id, s.run_hours) for s in segments] == [
        (0, "b1", 0.8),
        (2, "b2", 1.0),
    ]
    assert end_soc == pytest.approx({"b1": 50.0, "b2": 75.0})
    assert sum(s.terminal_energy_wh for s in segments) == pytest.approx(540.0)


def test_aux_replan_must_preserve_existing_direct_terminal_service():
    config, inputs = _system(socs=(90.0,))
    inputs = replace(inputs, slots=_slots(0.0, 1000.0))
    base = plan(replace(config, cascades=()), inputs)
    base = replace(
        base,
        load_plans=tuple(
            replace(
                item,
                schedule=(False, True),
                run_hours=(0.0, 1.0),
                planned_energy_wh=300.0,
            )
            if item.load_id == "leaf"
            else item
            for item in base.load_plans
        ),
    )
    degraded = replace(
        base,
        load_plans=tuple(
            replace(
                item,
                schedule=(False, True),
                run_hours=(0.0, 0.5),
                planned_energy_wh=150.0,
            )
            if item.load_id == "leaf"
            else item
            for item in base.load_plans
        ),
    )
    assert (
        cascade_core._replan_candidate(
            config.cascades[0],
            config,
            inputs,
            base,
            lambda _inputs, _segments: degraded,
        )
        is None
    )


@pytest.mark.parametrize(
    "socs,expected", [((66.5, 90.0), (1.0, 0.9)), ((56.0, 56.0), None)]
)
def test_aux_packing_skips_source_remainder_and_preserves_episode_dwell(socs, expected):
    config, inputs = _system(members=2, socs=socs)
    inputs = replace(inputs, slots=_slots(0.0, 0.0, 0.0))
    if expected is None:
        inputs = replace(
            inputs,
            slots=tuple(
                replace(slot, duration=0.5, start=NOW + timedelta(hours=i * 0.5))
                for i, slot in enumerate(inputs.slots)
            ),
        )
    base = plan(replace(config, cascades=()), inputs)
    base = replace(
        base,
        load_plans=tuple(
            replace(
                item,
                schedule=(False, True, False),
                run_hours=(0.0, 1.0, 0.0),
                planned_energy_wh=300.0,
            )
            if item.load_id == "leaf"
            else item
            for item in base.load_plans
        ),
    )
    allocation = cascade_core._allocate_aux_now(
        config.cascades[0], config, inputs, base
    )
    if expected is None:
        assert allocation is None
    else:
        assert allocation is not None
        segments, end_soc, _ = allocation
        assert tuple(s.run_hours for s in segments) == pytest.approx(expected)
        assert end_soc == pytest.approx({"b1": 51.5, "b2": 76.5})


def test_continuous_bridge_keeps_reason_aligned_with_merged_allocation():
    config, inputs = _system(socs=(50.0,))
    result = plan(
        config, replace(inputs, start_soc_percent=95.0, slots=_slots(300.0, 300.0))
    )
    terminal = result.load_plans[-1]
    assert terminal.allocations == ((0, 2, 3, 600.0),)
    assert len(terminal.reasons) == 1
    assert "gaps closed" in terminal.reasons[0]


def test_aux_waits_until_terminal_runtime_release():
    config, inputs = _system()
    release = NOW + timedelta(hours=1)
    inputs = replace(
        inputs,
        slots=_slots(0, 0, 0),
        load_states=tuple(
            replace(s, not_before=release) if s.load_id == "leaf" else s
            for s in inputs.load_states
        ),
    )
    result = plan(config, inputs)
    segments = [
        segment for flow in result.cascade_plans[0].flows for segment in flow.segments
    ]
    assert segments
    assert all(inputs.slots[s.slot_index].start >= release for s in segments)


def test_recovery_cannot_bypass_known_runtime_release():
    config, inputs = _system(socs=(20.0,))
    inputs = replace(
        inputs,
        start_soc_percent=95,
        slots=_slots(1000, 1000),
        load_states=tuple(
            replace(s, not_before=NOW + timedelta(hours=1)) if s.load_id == "b1" else s
            for s in inputs.load_states
        ),
    )
    initial = LoadPlan("b1", (False, False), 0, run_hours=(0, 0))
    trajectory = simulate(config, inputs, 20)
    plans, _, _ = optimize_core._allocate_recovery_after_continuous_loads(
        config,
        inputs,
        20,
        [initial],
        (0, 0),
        trajectory,
        {"b1": 300},
        priority_terminals={},
    )
    assert plans[0].schedule == (False, True)
    assert dict(plans[0].rejected_candidates)[0] == "waiting for runtime release"


@pytest.mark.parametrize(
    "phase,path,active_now",
    [
        ("proving", (), True),
        ("running", (), True),
        ("running", (NOW + timedelta(hours=1),), False),
        ("running", None, False),
        ("idle", (), False),
        ("complete", (), False),
    ],
)
def test_aux_continuation_uses_output_path_not_root_pause(phase, path, active_now):
    """Bad 2026-09-08: turning Root OFF must not revoke proven battery service.

    A real output pause still blocks service; new starts and old recordings
    without a path projection retain the full Root startup constraints.
    """
    config, inputs = _system(members=2, socs=(84.4, 86.0))
    inputs = replace(
        inputs,
        slots=_slots(0, 0, 0, 0, 0, 0),
        load_states=tuple(
            replace(s, not_before=NOW + timedelta(hours=1)) for s in inputs.load_states
        ),
        cascade_runtime_states=(
            CascadeRuntimeState(
                "chain",
                NOW.date(),
                phase,
                active_source_id="b1",
                aux_path_releases=path,
            ),
        ),
    )
    result = plan(config, inputs)
    cascade = result.cascade_plans[0]
    assert bool(cascade.flows[0].aux_terminal_wh) is active_now
    assert cascade.flows[0].root_input_wh == 0
    assert result.grid_import_kwh == 0
    assert cascade.planned_aux_energy_wh > 0
    for member in cascade.flows[-1].member_flows:
        assert member.soc_end_percent == pytest.approx(50)


def test_reserve_cascade_allocation_preserves_strict_surplus_contract():
    from core import ReserveParams, SupportParams

    config, inputs = _system(socs=(50.0,))
    config = replace(
        config,
        reserve=ReserveParams(True),
        support=SupportParams(
            configured=True,
            coordinated=True,
            psu48_bus_voltage_v=52,
        ),
    )
    inputs = replace(inputs, start_soc_percent=90)
    baseline = plan(
        replace(config, cascades=(), loads=()), replace(inputs, load_states=())
    )
    allocated = plan(config, inputs)
    assert allocated.grid_import_kwh <= baseline.grid_import_kwh + 1e-6
    assert sum(p.planned_energy_wh for p in allocated.load_plans) > 0
    assert allocated.grid_export_kwh < baseline.grid_export_kwh
    assert allocated.trajectory.min_soc_percent >= config.battery.soc_min_percent


@pytest.mark.parametrize("phase", ["idle", "running"])
def test_unavailable_cascade_terminal_cannot_claim_aux_service(phase):
    config, inputs = _system()
    storage, terminal = inputs.load_states
    inputs = replace(
        inputs,
        slots=_slots(0, 0),
        load_states=(storage, replace(terminal, available=False)),
        cascade_runtime_states=(
            CascadeRuntimeState(
                "chain", NOW.date(), phase, active_source_id="b1", aux_path_releases=()
            ),
        ),
    )
    unavailable = plan(config, inputs).cascade_plans[0]
    assert unavailable.planned_aux_energy_wh == 0
    assert unavailable.flows[-1].member_flows[0].soc_end_percent == 90

    restored = plan(config, replace(inputs, load_states=(storage, terminal)))
    assert restored.cascade_plans[0].planned_aux_energy_wh == pytest.approx(600)


def test_unavailable_cascade_terminal_keeps_independent_member_recovery():
    config, inputs = _system(socs=(20,))
    inputs = replace(
        inputs,
        start_soc_percent=50,
        slots=_slots(0, 1500, 1500, 1500, 700, 700, 700, 700),
        load_states=(
            inputs.load_states[0],
            replace(inputs.load_states[1], available=False),
        ),
    )
    result = plan(config, inputs)
    assert result.cascade_plans[0].planned_aux_energy_wh == 0
    assert result.load_plans[0].planned_energy_wh > 0
    assert result.load_plans[1].planned_energy_wh == 0


@pytest.mark.parametrize("initial", [35, 50])
@pytest.mark.parametrize("first, expected", [(300, 0), (800, 300)])
def test_cascade_charge_requires_simultaneous_pv(initial, first, expected):
    cfg, inputs = _system(socs=(initial,))
    slot = replace(
        inputs.slots[0], pv_wh=800, pv_segments=((0.5, first), (1, 1600 - first))
    )
    result = plan(cfg, replace(inputs, start_soc_percent=95, slots=(slot,)))
    assert result.load_plans[0].planned_energy_wh == pytest.approx(expected)
    assert result.load_plans[-1].planned_energy_wh == pytest.approx(300)


@pytest.mark.parametrize("cap,expected", [(310, 0), (320, 300), (620, 600)])
def test_root_limit_includes_only_active_downstream_losses(cap, expected):
    cfg, inputs = _system(members=2, socs=(90, 35))
    chain = cfg.cascades[0]
    cfg = replace(
        cfg,
        cascades=(
            replace(
                chain,
                members=(
                    replace(
                        chain.members[0],
                        max_passthrough_power_w=cap,
                        output_overhead_w=15,
                    ),
                    replace(chain.members[1], output_overhead_w=20),
                ),
            ),
        ),
    )
    result = plan(cfg, replace(inputs, start_soc_percent=95, slots=_slots(1200)))
    assert sum(p.planned_energy_wh for p in result.load_plans[1:]) == pytest.approx(
        expected
    )
    assert result.load_plans[-1].planned_energy_wh == (300 if cap >= 320 else 0)


@pytest.mark.parametrize("gap", [0, 60])
def test_aux_dwell_uses_contiguous_instants_across_fold(gap):
    from datetime import UTC
    from zoneinfo import ZoneInfo

    cfg, inputs = _system()
    zone = ZoneInfo("Europe/Berlin")
    start = datetime(2026, 10, 25, 0, 40, tzinfo=UTC)
    times = (
        start.astimezone(zone),
        (start + timedelta(minutes=20 + gap)).astimezone(zone),
    )
    slots = tuple(HourSlot(i, t, 1 / 3, t.hour, 0, 0, 0) for i, t in enumerate(times))
    inputs = replace(
        inputs,
        now=times[0],
        slots=slots,
        load_states=(
            replace(inputs.load_states[0], soc_observed_at=times[0]),
            inputs.load_states[1],
        ),
    )
    result = plan(cfg, inputs)
    assert result.cascade_plans[0].planned_aux_energy_wh == pytest.approx(
        0 if gap else 200
    )


def test_unknown_member_soc_preserves_physical_charge_identity():
    cfg, inputs = _system()
    inputs = replace(
        inputs,
        load_states=(
            replace(inputs.load_states[0], soc_percent=None, soc_source="missing"),
            inputs.load_states[1],
        ),
        start_soc_percent=95,
        slots=_slots(*([1200] * 9), 0),
    )
    result = plan(cfg, inputs)
    storage = result.load_plans[0].storage
    assert storage.initial_deficit_wh == storage.recovery_planned_wh == 1000
    assert storage.topup_planned_wh == 800
    assert storage.day_end_energy_wh == ((NOW.date(), 1800),)
    chain = result.cascade_plans[0]
    assert chain.planned_aux_energy_wh == 0
    assert all(not f.member_flows[0].soc_known for f in chain.flows)
    assert chain.flows[-1].member_flows[0].soc_end_percent == pytest.approx(90)


@pytest.mark.parametrize("soc,expected", [(53, 0), (60, 200)])
def test_interrupted_aux_must_pay_new_start_and_dwell(soc, expected):
    cfg, inputs = _system(socs=(soc,))
    cfg = replace(cfg, cascades=(replace(cfg.cascades[0], startup_transition_s=600),))
    inputs = replace(
        inputs,
        slots=_slots(0, 0),
        cascade_runtime_states=(
            CascadeRuntimeState(
                "chain",
                NOW.date(),
                "running",
                active_source_id="b1",
                aux_path_releases=(NOW + timedelta(hours=1),),
            ),
        ),
    )
    result = plan(cfg, inputs)
    chain = result.cascade_plans[0]
    assert chain.planned_aux_energy_wh == pytest.approx(expected)
    assert sum(s.transition_hours for s in chain.flows[1].segments) == pytest.approx(
        1 / 6 if expected else 0
    )


@pytest.mark.parametrize("cap,expected", [(319, 0), (320, 300)])
def test_aux_passthrough_excludes_own_and_upstream_losses(cap, expected):
    cfg, inputs = _system(members=3, socs=(90, 50, 50))
    chain = cfg.cascades[0]
    cfg = replace(
        cfg,
        cascades=(
            replace(
                chain,
                members=(
                    replace(chain.members[0], output_overhead_w=5),
                    replace(
                        chain.members[1],
                        output_overhead_w=10,
                        max_passthrough_power_w=cap,
                    ),
                    replace(chain.members[2], output_overhead_w=20),
                ),
            ),
        ),
    )
    result = plan(cfg, replace(inputs, slots=_slots(0)))
    assert result.cascade_plans[0].planned_aux_energy_wh == pytest.approx(expected)


@pytest.mark.parametrize("fixed", [False, True])
def test_aux_and_load_release_wait_until_second_autumn_hour(fixed):
    from datetime import UTC
    from zoneinfo import ZoneInfo

    from core.series import fixed_local_time

    zone = ZoneInfo("Europe/Berlin")
    start = datetime(2026, 10, 25, 0, 45, tzinfo=UTC)

    def local(minutes):
        value = (start + timedelta(minutes=minutes)).astimezone(zone)
        return fixed_local_time(value) if fixed else value

    cfg, inputs = _system()
    now, release = local(0), local(30)
    slots = tuple(HourSlot(i, local(15 * i), 0.25, 2, 0, 0, 0) for i in range(4))
    state = replace(inputs.load_states[0], soc_observed_at=now, not_before=release)
    assert [state.can_start_at(slot.start) for slot in slots] == [
        False,
        False,
        True,
        True,
    ]
    inputs = replace(
        inputs,
        now=now,
        slots=slots,
        load_states=(state, inputs.load_states[1]),
        cascade_runtime_states=(
            CascadeRuntimeState(
                "chain",
                now.date(),
                "running",
                active_source_id="b1",
                aux_path_releases=(release,),
            ),
        ),
    )
    result = plan(cfg, inputs)
    assert [f.aux_terminal_wh for f in result.cascade_plans[0].flows] == pytest.approx(
        [0, 0, 75, 75]
    )


@pytest.mark.parametrize("age_hours,usable", [(168, True), (168.5, False)])
def test_cached_aux_soc_expires_after_elapsed_week_across_fold(age_hours, usable):
    from datetime import UTC
    from zoneinfo import ZoneInfo

    zone = ZoneInfo("Europe/Berlin")
    now = datetime(2026, 10, 25, 1, 15, tzinfo=UTC)
    observed = (now - timedelta(hours=age_hours)).astimezone(zone)
    state = SurplusLoadState(
        "b1", soc_percent=90, soc_source="cache", soc_observed_at=observed
    )
    assert cascade_core._usable_soc(state, now.astimezone(zone)) == (
        (90, True) if usable else (None, False)
    )
