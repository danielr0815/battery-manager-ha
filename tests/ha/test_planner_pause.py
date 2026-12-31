"""Physical planner intervals agree with the HA actuator and displayed evidence."""

from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util
from test_load_switching import ENABLE, PLUG, _detach_listener, _setup

from custom_components.battery_manager.core.model import (
    ConverterParams,
    HourSlot,
    PlanInputs,
    SurplusLoad,
    SurplusLoadState,
    SystemConfig,
)
from custom_components.battery_manager.core.optimize import plan


@pytest.mark.parametrize("pause,can_restart", [(60, True), (120, False)])
async def test_planned_restart_matches_confirmed_off_dwell(
    hass, freezer, pause, can_restart
):
    calls = []
    coordinator, load_id, data = await _setup(
        hass,
        calls,
        power_w=500,
        energy_limited=False,
        min_runtime_min=30,
        min_off_min=pause,
    )
    _detach_listener(coordinator)
    # Virtual time jumps can trigger automatic polling alongside explicit actuation.
    coordinator.update_interval = None
    coordinator._async_unsub_refresh()
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    start = dt_util.utcnow()
    config = SystemConfig(
        inverter=ConverterParams(0, 1, 0),
        loads=(
            SurplusLoad(load_id, "Test", 500, min_runtime_min=30, min_off_min=pause),
        ),
    )

    def forecast(now, *pv):
        slots = tuple(
            HourSlot(i, at, 1, at.hour, wh, 0, 0)
            for i, wh in enumerate(pv)
            for at in (now + timedelta(hours=i),)
        )
        state = SurplusLoadState(
            load_id, on=coordinator._charging_is_active(data) is True
        )
        return plan(config, PlanInputs(now, 95, slots, (state,)))

    async def apply(now, result):
        freezer.move_to(now)
        calls.clear()
        await coordinator._apply_load_switching(
            result, now, (1.0,) * len(result.trajectory.flows)
        )
        await hass.async_block_till_done()

    preview = forecast(start, 600, 0, 600)
    assert preview.load_plans[0].schedule == (True, False, can_restart)
    await apply(start, preview)
    assert ("turn_on", PLUG) in calls and ("turn_on", ENABLE) in calls
    stopped = start + timedelta(hours=1)
    stopping = forecast(stopped, 0, 600)
    assert stopping.load_plans[0].schedule == (False, can_restart)
    await apply(stopped, stopping)
    assert ("turn_off", PLUG) in calls and ("turn_off", ENABLE) in calls
    assert coordinator._last_load_switch[load_id] == stopped

    # Deliberately omit the new dwell in the fresh proposal. Only the real
    # executor's own confirmed switch history can veto this proposed start.
    restart = stopped + timedelta(hours=1)
    fresh = forecast(restart, 600)
    assert fresh.load_plans[0].active_now
    await apply(restart, fresh)
    if can_restart:
        assert ("turn_on", PLUG) in calls and ("turn_on", ENABLE) in calls
    else:
        assert calls == []
        release = stopped + timedelta(minutes=pause)
        assert coordinator._load_not_before(load_id, data, restart) == release
        await apply(release, forecast(release, 600))
        assert ("turn_on", PLUG) in calls and ("turn_on", ENABLE) in calls
    coordinator._cancel_off_timer(load_id)


async def test_release_in_dark_half_of_banded_hour_preserves_coverage(hass):
    from custom_components.battery_manager.core.forecast_hours import aggregate_hours
    from custom_components.battery_manager.core.series import build_slots

    c, _, _ = await _setup(hass, [])
    now = dt_util.utcnow().replace(hour=10, minute=0, second=0, microsecond=0)
    middle = now + timedelta(minutes=30)
    pv = aggregate_hours(((now, 0), (middle, 40), (now + timedelta(hours=1), 40)))
    for states in ((), (SurplusLoadState("x", not_before=middle),)):
        inputs = build_slots(
            SystemConfig(),
            now,
            55,
            [0],
            load_states=states,
            pv_hourly=pv,
            pv_hourly_p10={now: 4},
            pv_hourly_p90={now: 80},
        )
        assert c._quantile_coverage(inputs)[now.date().isoformat()] == {
            "coverage": 0.5,
            "source": "mixed",
        }


@pytest.mark.parametrize("first_w", [0, 600])
async def test_automatic_export_uses_only_current_pv_period(hass, freezer, first_w):
    from dataclasses import replace

    from test_feedin import MORNING, SETPOINT, _setup_feedin

    from custom_components.battery_manager.core.model import BatteryParams, FeedInParams
    from custom_components.battery_manager.planning import planning_boundary

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    now = dt_util.now()
    first = HourSlot(
        0, now, 1, now.hour, 300, 0, 0, pv_segments=((0.5, first_w), (1, 600 - first_w))
    )
    second = HourSlot(1, now + timedelta(hours=1), 1, now.hour + 1, 2000, 0, 0)
    inputs = PlanInputs(now, 55, (first, second))
    cfg = replace(
        c.build_system_config(),
        battery=BatteryParams(1000, 5, 95, 1, 1),
        inverter=ConverterParams(1000, 1, 0),
        charger=ConverterParams(1000, 1, 0),
        feedin=FeedInParams(True, 200, deadline_hour=now.hour + 1),
    )
    result = plan(cfg, inputs)
    assert result.feedin_schedule_w[0] == pytest.approx(100)
    c._arm_plan_boundary(inputs, result)
    assert c._plan_boundary_at <= dt_util.as_utc(now) + timedelta(minutes=30)
    await c._apply_feedin(result, cfg, 55, now, inputs=inputs)
    if c._feedin_task is not None:
        await c._feedin_task
    assert calls == ([(SETPOINT, -200)] if first_w else [])
    assert planning_boundary(inputs) == dt_util.as_utc(now) + timedelta(minutes=30)
    freezer.tick(timedelta(minutes=30))
    assert c._feedin_plan_expired(inputs)
    if first_w:
        assert c._withdraw_expired_feedin_permission()
        await hass.async_block_till_done(wait_background_tasks=True)
        assert calls == [(SETPOINT, -200), (SETPOINT, 0)]


def _constant_export(now, *, duration=1, with_storage=False):
    from custom_components.battery_manager.core.model import BatteryParams, FeedInParams

    load = SurplusLoad("storage", "Storage", 200, energy_limited=True, capacity_wh=200)
    config = SystemConfig(
        battery=BatteryParams(1000, 5, 95, 1, 1),
        inverter=ConverterParams(1000, 1, 0),
        charger=ConverterParams(1000, 1, 0),
        feedin=FeedInParams(True, 200, deadline_hour=now.hour + 1),
        loads=(load,) if with_storage else (),
    )
    next_slot = now + timedelta(hours=duration)
    inputs = PlanInputs(
        now,
        55,
        (
            HourSlot(0, now, duration, now.hour, 600 * duration, 0, 0),
            HourSlot(1, next_slot, 1, next_slot.hour, 2000, 0, 0),
        ),
        (SurplusLoadState("storage", soc_percent=50),) if with_storage else (),
    )
    result = plan(config, inputs)
    assert result.feedin_schedule_w[0] == pytest.approx(200)
    return config, inputs, result


async def test_constant_export_expires_at_the_actual_storage_run_end(hass, freezer):
    from test_feedin import MORNING, SETPOINT, _setup_feedin

    from custom_components.battery_manager.planning import (
        feedin_inputs,
        planning_boundary,
    )

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    now = dt_util.now()
    config, inputs, result = _constant_export(now, with_storage=True)
    flow = result.trajectory.flows[0]
    assert flow.feedin_segments == ()
    assert flow.load_prefixes == ((0.5, 200),)
    assert inputs.slots[0].load_prefixes == ()
    c._arm_plan_boundary(inputs, result)
    await c._apply_feedin(result, config, 55, now, inputs=inputs)
    await c._feedin_task
    assert calls == [(SETPOINT, -200)]
    expiry = dt_util.as_utc(now) + timedelta(minutes=30)
    assert planning_boundary(feedin_inputs(inputs, result)) == expiry
    assert planning_boundary(c._feedin_permission[1]) == expiry
    assert c._plan_boundary_at == expiry
    freezer.move_to(expiry)
    assert c._withdraw_expired_feedin_permission()
    await c._feedin_task
    assert calls == [(SETPOINT, -200), (SETPOINT, 0)]


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("handover", ["blocked", "accepted"])
async def test_new_publication_preserves_live_export_deadline_until_handover(
    hass, freezer, monkeypatch, handover
):
    import asyncio
    from types import SimpleNamespace

    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    from test_feedin import MORNING, SETPOINT, _setup_feedin

    from custom_components.battery_manager.planning import planning_boundary

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    now = dt_util.now()
    expiry = dt_util.as_utc(now) + timedelta(seconds=1)
    old_cfg, old_inputs, old_result = _constant_export(
        expiry - timedelta(minutes=30), duration=0.5
    )
    c._arm_plan_boundary(old_inputs, old_result)
    await c._apply_feedin(old_result, old_cfg, 55, now, inputs=old_inputs)
    await c._feedin_task
    assert calls == [(SETPOINT, -200)]
    assert planning_boundary(c._feedin_permission[1]) == expiry

    # Publication precedes several awaits in _actuate_plan. The timer must
    # continue to protect the old output while that path has not reached
    # _apply_feedin, even when the new plan itself permits a longer export.
    cfg, inputs, result = _constant_export(now)
    later = planning_boundary(inputs)
    c._arm_plan_boundary(inputs, result)
    assert c._plan_boundary_at == expiry
    entered, refreshed, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def blocked_shadow(*_):
        entered.set()
        await release.wait()

    async def blocked_refresh():
        refreshed.set()
        await release.wait()

    monkeypatch.setattr(c, "async_refresh", blocked_refresh)
    task = None
    try:
        if handover == "blocked":
            monkeypatch.setattr(c, "_latch_shadow_active", blocked_shadow)
            capture = SimpleNamespace(
                now=now, soc=55, load_states=(), handover_revision=0
            )
            published = SimpleNamespace(
                config=cfg, inputs=inputs, result=result, snapshot=capture
            )
            decision = SimpleNamespace(pv_power_w=600, floor_guard=False)
            task = asyncio.create_task(c._actuate_plan(published, decision))
            await asyncio.wait_for(entered.wait(), 5)
            assert c._plan_boundary_at == expiry
        else:
            await c._apply_feedin(result, cfg, 55, now, inputs=inputs)
            assert planning_boundary(c._feedin_permission[1]) == later
        freezer.move_to(expiry)
        async_fire_time_changed(hass, expiry)
        await hass.async_block_till_done()
        assert refreshed.is_set()
        assert not release.is_set()
        assert c._plan_boundary_at == later
        if task is not None:
            await c._feedin_task
            assert not task.done()
            assert calls == [(SETPOINT, -200), (SETPOINT, 0)]
            assert c._feedin_permission is None
        else:
            assert calls == [(SETPOINT, -200)]
            assert c._feedin_read_power_w() == 200
    finally:
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        release.set()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "stage",
    [
        "rejected",
        "booking",
        "service",
        "unreported",
        "confirmed",
        "throttled",
        "expired",
        "late_lock",
        "late_booking",
        "late_service",
    ],
)
async def test_lower_export_requires_confirmation_before_renewal(
    hass, freezer, monkeypatch, stage
):
    """The old 200 W cannot inherit an hour's authority from a 50 W proposal."""
    import asyncio
    from dataclasses import replace
    from unittest.mock import AsyncMock

    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    from test_feedin import MORNING, SETPOINT, _setup_feedin

    from custom_components.battery_manager.planning import planning_boundary

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    now = dt_util.now()
    expiry = dt_util.as_utc(now) + timedelta(seconds=1)
    old_cfg, old_inputs, old_result = _constant_export(
        expiry - timedelta(minutes=30), duration=0.5
    )
    c._arm_plan_boundary(old_inputs, old_result)
    await c._apply_feedin(old_result, old_cfg, 55, now, inputs=old_inputs)
    await c._feedin_task
    assert calls == [(SETPOINT, -200)]
    previous = c._feedin_permission
    assert planning_boundary(previous[1]) == expiry

    cfg, inputs, _ = _constant_export(now)
    cfg = replace(cfg, feedin=replace(cfg.feedin, max_w=50))
    result = plan(cfg, inputs)
    assert result.feedin_schedule_w[0] == pytest.approx(50)
    c._arm_plan_boundary(inputs, result)
    assert c._plan_boundary_at == expiry
    entered, release = asyncio.Event(), asyncio.Event()
    persist = c._feedin_booking_store.async_book_feedin

    async def book(context_id, payload):
        if stage == "rejected":
            return False
        if stage in ("booking", "late_booking"):
            entered.set()
            await release.wait()
        return await persist(context_id, payload)

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if value < 0:
            if stage in ("service", "late_service"):
                entered.set()
                await release.wait()
            if stage == "unreported":
                return
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    monkeypatch.setattr(c._feedin_booking_store, "async_book_feedin", book)
    monkeypatch.setattr(c, "async_refresh", AsyncMock())
    hass.services.async_register("input_number", "set_value", set_value)
    if stage == "throttled":
        c._feedin_last_reanchor_at = now
    if stage == "expired":
        freezer.move_to(expiry)
    if stage == "late_lock":
        await c._feedin_lock.acquire()
    await c._apply_feedin(result, cfg, 55, now, inputs=inputs)
    task = c._feedin_task
    try:
        if stage == "late_lock":
            assert not task.done()
            assert c._feedin_permission is previous
        elif stage in ("booking", "service", "late_booking", "late_service"):
            await asyncio.wait_for(entered.wait(), 5)
            assert not task.done()
            assert c._feedin_read_power_w() == 200
            assert c._feedin_permission is previous
        else:
            await task
            if stage == "confirmed":
                assert planning_boundary(c._feedin_permission[1]) == planning_boundary(
                    inputs
                )
                assert c._feedin_read_power_w() == 50
            else:
                assert c._feedin_permission is previous or c._feedin_permission is None
        freezer.move_to(expiry)
        # A delayed timer cannot be the only defence. Independently recheck
        # elapsed authority at the lock, after persistence and on service return.
        if not stage.startswith("late_"):
            async_fire_time_changed(hass, expiry)
            await hass.async_block_till_done()
        if stage in ("booking", "service"):
            assert c._pending_feedin_stops()
            assert not task.done()
    finally:
        if stage == "late_lock":
            c._feedin_lock.release()
        release.set()
        await task
    await hass.async_block_till_done(wait_background_tasks=True)
    if stage == "confirmed":
        assert calls == [(SETPOINT, -200), (SETPOINT, -50)]
        assert not c._pending_feedin_stops()
        assert c._feedin_read_power_w() == 50
        return
    assert calls == (
        [(SETPOINT, -200), (SETPOINT, -50), (SETPOINT, 0)]
        if stage in ("service", "late_service", "unreported")
        else [(SETPOINT, -200), (SETPOINT, 0)]
    )
    assert c._feedin_read_power_w() == 0
    if stage == "unreported":
        assert c._feedin_open_exports and c._pending_feedin_stops()
        assert c._feedin_permission is previous or c._feedin_permission is None
    else:
        assert not c._feedin_open_exports
        assert not c._pending_feedin_stops()
        assert c._feedin_permission is None


@pytest.mark.freeze_time(real_asyncio=True)
async def test_delayed_lower_export_rearms_expiry_after_a_third_publication(
    hass, freezer, monkeypatch
):
    """The latest publication cannot extend a shorter, still pending command."""
    import asyncio
    from dataclasses import replace
    from unittest.mock import AsyncMock

    from pytest_homeassistant_custom_component.common import async_fire_time_changed
    from test_feedin import MORNING, SETPOINT, _setup_feedin

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    now = dt_util.now()
    cfg, inputs, result = _constant_export(now)
    c._arm_plan_boundary(inputs, result)
    await c._apply_feedin(result, cfg, 55, now, inputs=inputs)
    await c._feedin_task
    assert calls == [(SETPOINT, -200)]
    entered, release = asyncio.Event(), asyncio.Event()

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if value == -50:
            entered.set()
            await release.wait()
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    monkeypatch.setattr(c, "async_refresh", AsyncMock())
    smaller, brief, _ = _constant_export(now, duration=0.25)
    smaller = replace(smaller, feedin=replace(smaller.feedin, max_w=50))
    reduction = plan(smaller, brief)
    c._arm_plan_boundary(brief, reduction)
    expiry = dt_util.as_utc(now) + timedelta(minutes=15)
    assert c._plan_boundary_at == expiry
    await c._apply_feedin(reduction, smaller, 55, now, inputs=brief)
    task = c._feedin_task
    try:
        await asyncio.wait_for(entered.wait(), 5)
        c._arm_plan_boundary(inputs, result)
        await c._apply_feedin(result, cfg, 55, now, inputs=inputs)
        assert c._feedin_task is task
    finally:
        release.set()
        await task
    assert c._feedin_read_power_w() == 50
    assert c._plan_boundary_at == expiry
    freezer.move_to(expiry)
    async_fire_time_changed(hass, expiry)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, -200), (SETPOINT, -50), (SETPOINT, 0)]
    assert c._feedin_permission is None
