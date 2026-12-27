"""One plan may reuse immutable physics but never skip a probe or proof."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from core import reserve
from core.allocation_candidates import MAX_CACHED_PREFIX_SLOTS, LoadProfiles
from core.model import HourSlot, PlanInputs, SurplusLoad, SurplusLoadState, SystemConfig
from core.optimize import plan
from core.planning_control import PlanningCancelled, cancellation_scope
from core.replay import encode
from core.simulate import simulate

NOW = datetime(2026, 10, 25, 8, tzinfo=UTC)
CONFIG = SystemConfig(
    loads=(
        SurplusLoad("x", "x", 400, min_runtime_min=15),
        SurplusLoad("y", "y", 250, min_runtime_min=15),
    )
)


def horizon(pv):
    return PlanInputs(
        NOW,
        95,
        tuple(
            HourSlot(i, NOW + timedelta(hours=i), 1, (8 + i) % 24, wh, 50, 10)
            for i, wh in enumerate(pv)
        ),
    )


def test_physics_hits_keep_every_probe_replay_and_new_worker_independent(monkeypatch):
    inputs = horizon((250, 300, 450, 700, 400, 0, 500, 0))
    requested = []
    executed = 0
    original = reserve.step_hour
    cached = reserve._step_hour

    def counted(*args, **kwargs):
        nonlocal executed
        executed += 1
        return original(*args, **kwargs)

    def run(step):
        def probe(*args, **kwargs):
            requested.append((args, kwargs))
            return step(*args, **kwargs)

        monkeypatch.setattr(reserve, "_step_hour", probe)
        requested.clear()
        result = plan(CONFIG, inputs)
        assert reserve._reserve_cache.get() is None
        return result, list(requested)

    monkeypatch.setattr(reserve, "step_hour", counted)
    reference, expected = run(original)
    assert reference.load_plans[0].run_hours[0] == 0.25
    assert reference.load_plans[1].run_hours[0] == 0.25
    actual, probes = run(cached)
    assert actual == reference and encode(actual) == encode(reference)
    assert probes == expected
    assert 0 < executed < len(probes)
    first_calls = executed
    assert run(cached) == (reference, expected)
    assert executed == 2 * first_calls


def test_hourly_plan_cache_is_bounded_and_aborts_even_on_a_hit():
    inputs = horizon([0] * (reserve.MAX_CACHED_HOURLY_FLOWS + 1))
    first = replace(inputs, slots=inputs.slots[:1])
    cancelled = False
    with (
        pytest.raises(PlanningCancelled),
        reserve.reserve_planning_scope(CONFIG, inputs),
        cancellation_scope(lambda: cancelled),
    ):
        original = simulate(CONFIG, first, 20).flows[0]
        all_flows = simulate(CONFIG, inputs, 20).flows
        assert all_flows[0] is original
        repeated = simulate(CONFIG, first, 20).flows[0]
        assert repeated == original and repeated is not original
        assert simulate(CONFIG, first, 20).flows[0] is repeated
        cancelled = True
        simulate(CONFIG, first, 20)
    assert reserve._reserve_cache.get() is None


def test_partial_slots_preserve_fold_changed_commitments_and_shared_losses():
    early = datetime(2026, 10, 25, 2, tzinfo=ZoneInfo("Europe/Berlin"))
    first = HourSlot(0, early, 1, 2, 0, 0, 100)
    second = replace(first, start=early.replace(fold=1))
    inputs = PlanInputs(
        early,
        5,
        (first, second),
        load_states=(SurplusLoadState("x", measured_power_w=390),),
    )
    config = replace(CONFIG, support=replace(CONFIG.support, dcdc_max_power_w=0))
    profiles = LoadProfiles(inputs, config, {"y": 180}, ((("x", "y"), 15),))
    runs = {"x": (0.25, 0.25), "y": (0.5, 0.5)}
    a = profiles.build(runs)
    b = profiles.build(runs, "y", [(1, 0.25)])
    assert b.slots[0] is a.slots[0]
    assert b.slots[1] is not a.slots[1]
    assert a.slots[1].load_prefixes == ((0.25, 390), (0.5, 180), (0.5, 15))
    assert b.slots[1].load_prefixes == ((0.25, 390), (0.75, 180), (0.75, 15))
    assert profiles.build(runs) == a
    assert profiles.build({"x": (1, 1), "y": (0, 0)}) is inputs
    with reserve.reserve_planning_scope(config, a):
        flows = simulate(config, a, 20, (195, 195)).flows
        starts = [flow.dc_deficit_intervals[0].start.astimezone(UTC) for flow in flows]
        assert starts[1] - starts[0] == timedelta(hours=1)


def test_partial_slot_eviction_rebuilds_an_identical_physical_request():
    count = MAX_CACHED_PREFIX_SLOTS + 1
    inputs = horizon([200] * count)
    profiles = LoadProfiles(inputs, CONFIG, None, ())
    first = profiles.build({"x": (0.25,)}).slots[0]
    all_slots = profiles.build({"x": (0.25,) * count}).slots
    assert all_slots[0] is first
    rebuilt = profiles.build({"x": (0.25,)}).slots[0]
    assert rebuilt == first and rebuilt is not first
    assert rebuilt.load_prefixes == ((0.25, 400),)


def test_partial_hour_aggregate_is_reused_only_for_identical_plan_inputs():
    first = replace(
        horizon([160]).slots[0],
        pv_segments=((0.5, 0), (1, 320)),
        load_prefixes=((0.25, 400),),
    )
    inputs = replace(horizon([160]), slots=(first,))
    requests = (
        (inputs, (100,)),
        (inputs, (140,)),
        (replace(inputs, start_soc_percent=70), (100,)),
        (replace(inputs, slots=(replace(first, ac_wh=30),)), (100,)),
    )
    expected = [simulate(CONFIG, variant, 20, extra) for variant, extra in requests]
    actual = []
    with reserve.reserve_planning_scope(CONFIG, inputs):
        for variant, extra in requests:
            result = simulate(CONFIG, variant, 20, extra)
            actual.append(result)
            assert simulate(CONFIG, variant, 20, extra).flows[0] is result.flows[0]
        assert actual == expected
        assert all(result.flows[0] != actual[0].flows[0] for result in actual[1:])
    with reserve.reserve_planning_scope(CONFIG, inputs):
        new_plan = simulate(CONFIG, inputs, 20, (100,))
        assert new_plan == actual[0]
        assert new_plan.flows[0] is not actual[0].flows[0]


def test_partial_hour_aggregate_keeps_both_utc_intervals_on_dst_fold():
    local = datetime(2026, 10, 25, 2, tzinfo=ZoneInfo("Europe/Berlin"))
    first = HourSlot(0, local, 0.5, 2, 0, 0, 100, load_prefixes=((0.25, 400),))
    second = replace(first, start=local.replace(fold=1))
    inputs = PlanInputs(local, 5, (first,))
    other = replace(inputs, slots=(second,))
    config = replace(CONFIG, support=replace(CONFIG.support, dcdc_max_power_w=0))
    with reserve.reserve_planning_scope(config, inputs):
        early = simulate(config, inputs, 20, (100,)).flows[0]
        late = simulate(config, other, 20, (100,)).flows[0]
        assert early.unserved_dc_wh == late.unserved_dc_wh == 100
        assert late.dc_deficit_intervals[0].start.astimezone(
            UTC
        ) - early.dc_deficit_intervals[0].start.astimezone(UTC) == timedelta(hours=1)
        assert simulate(config, other, 20, (100,)).flows[0] is late
        assert simulate(config, inputs, 20, (100,)).flows[0] is early


def test_hourly_aggregate_eviction_preserves_reconstructed_flow():
    limit = reserve.MAX_CACHED_HOURLY_AGGREGATES
    horizon_inputs = horizon([0] * (limit + 1))
    inputs = [
        replace(
            horizon_inputs,
            now=slot.start,
            slots=(replace(slot, load_prefixes=((0.25, 400),)),),
        )
        for slot in horizon_inputs.slots
    ]
    with reserve.reserve_planning_scope(CONFIG, horizon_inputs):
        first = simulate(CONFIG, inputs[0], 20, (100,)).flows[0]
        for variant in inputs[1:-1]:
            simulate(CONFIG, variant, 20, (100,))
        assert simulate(CONFIG, inputs[0], 20, (100,)).flows[0] is first
        simulate(CONFIG, inputs[-1], 20, (100,))
        rebuilt = simulate(CONFIG, inputs[0], 20, (100,)).flows[0]
        assert rebuilt == first and rebuilt is not first
        assert simulate(CONFIG, inputs[0], 20, (100,)).flows[0] is rebuilt


def test_joint_proof_budget_is_identical_with_and_without_flow_hits(monkeypatch):
    from test_joint_dispatch import forecast, plant

    config = plant()
    inputs = forecast([(0, 0, 100), (0, 100, 0), (100, 0, 0)], [0, 300, 0])

    def run():
        with reserve.reserve_planning_scope(config, inputs):
            result = plan(config, inputs)
            return result, reserve._reserve_cache.get().validation_budget.used

    actual, used = run()
    monkeypatch.setattr(reserve, "_step_hour", reserve.step_hour)
    reference, uncached = run()
    assert (
        used == uncached == actual.trajectory.reserve_decision.joint.joint_validations
    )
    assert used > 0
    assert actual == reference and encode(actual) == encode(reference)
