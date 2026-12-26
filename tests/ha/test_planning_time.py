"""Exact runtime releases and event-driven replanning, without real delays."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinated_actuation import rig as rig
from test_reserve_policy import configure

from custom_components.battery_manager import coordinator as coordinator_module
from custom_components.battery_manager.const import (
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_MIN_OFF_MIN,
    DOMAIN,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.core import (
    CascadeSlotFlow,
    CascadeSourceSegment,
    HourSlot,
    PlanInputs,
)
from custom_components.battery_manager.core.model import LoadPlan, MarketPrice


@pytest.fixture
def coordinator(hass, request):
    entry = MockConfigEntry(domain=DOMAIN, data={}, title="Timing")
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    request.addfinalizer(c.cleanup)
    return c


@pytest.mark.parametrize("minute", [15, 30, 45])
async def test_confirmed_minimum_off_projects_exact_release(hass, coordinator, minute):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    hass.states.async_set("switch.load", "off")
    data = {CONF_LOAD_CONTROL_SWITCH: "switch.load", CONF_LOAD_MIN_OFF_MIN: minute}
    coordinator._last_load_switch["load"] = now
    assert coordinator._load_not_before("load", data, now) == now + timedelta(
        minutes=minute
    )
    assert (
        coordinator._load_not_before("load", data, now + timedelta(minutes=minute))
        is None
    )
    hass.states.async_set("switch.load", "on")
    assert coordinator._load_not_before("load", data, now) is None
    assert coordinator._load_not_before("missing", data, now) is None


async def test_planning_does_not_spend_flicker_continuation_budget(hass, coordinator):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    hass.states.async_set("switch.load", "off")
    data = {CONF_LOAD_CONTROL_SWITCH: "switch.load", CONF_LOAD_MIN_OFF_MIN: 15}
    off = now - timedelta(seconds=5)
    coordinator._last_load_switch["load"] = off
    coordinator._load_last_off["load"] = (off, True)
    assert coordinator._load_not_before("load", data, now) is None
    assert coordinator._load_not_before("load", data, now) is None
    assert coordinator._load_flicker_hist == {}
    assert coordinator._flicker_continuation_ok("load", now, off)
    assert coordinator._load_flicker_hist == {"load": [off]}


@pytest.mark.parametrize("kind", ["release", "run_end", "aux_start", "aux_end"])
async def test_exact_plan_boundary_requests_fresh_plan(
    hass, coordinator, monkeypatch, freezer, kind
):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    freezer.move_to(now)
    slot = HourSlot(0, now, 1, 9, 1000, 0, 0)
    slots = (
        (
            HourSlot(0, now, 0.75, 9, 750, 0, 0),
            HourSlot(1, now + timedelta(minutes=45), 0.25, 9, 250, 0, 0),
        )
        if kind == "release"
        else (slot,)
    )
    inputs = PlanInputs(now, 80, slots)
    segment = CascadeSourceSegment(
        0, 0.25 if kind == "aux_start" else 0, 0.5, "aux", "b1", False, 150
    )
    result = SimpleNamespace(
        load_plans=(LoadPlan("load", (True,), 150, run_hours=(0.5,)),)
        if kind == "run_end"
        else (),
        cascade_plans=(SimpleNamespace(flows=(CascadeSlotFlow(segments=(segment,)),)),)
        if kind.startswith("aux")
        else (),
    )
    timer = Mock(return_value=Mock())
    monkeypatch.setattr(coordinator_module, "async_track_point_in_time", timer)
    coordinator.async_request_refresh = AsyncMock()
    coordinator.async_refresh = AsyncMock()
    coordinator._arm_plan_boundary(inputs, result)
    expected = {"release": 45, "run_end": 30, "aux_start": 15, "aux_end": 30}[kind]
    assert timer.call_args.args[2] == now + timedelta(minutes=expected)
    timer.call_args.args[1](now + timedelta(minutes=expected))
    await hass.async_block_till_done(wait_background_tasks=True)
    if kind == "release":
        coordinator.async_refresh.assert_awaited_once()
        assert coordinator._plan_boundary_cancel is None
    else:
        coordinator.async_request_refresh.assert_awaited_once()
        assert coordinator._plan_boundary_at == now + timedelta(hours=1)
        assert coordinator._plan_refresh_cancel is None


async def test_replan_replaces_timer_and_shutdown_cancels_it(
    hass, coordinator, monkeypatch, freezer
):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    freezer.move_to(now)
    inputs = PlanInputs(
        now,
        80,
        (
            HourSlot(0, now, 1, 9, 1000, 0, 0),
            HourSlot(1, now + timedelta(hours=1), 1, 10, 1000, 0, 0),
        ),
    )
    result = SimpleNamespace(load_plans=(), cascade_plans=())
    cancels = [Mock(), Mock()]
    timer = Mock(side_effect=cancels)
    monkeypatch.setattr(coordinator_module, "async_track_point_in_time", timer)
    coordinator.async_refresh = AsyncMock()
    coordinator._arm_plan_boundary(inputs, result)
    coordinator._arm_plan_boundary(inputs, result)
    assert timer.call_count == 1
    coordinator._arm_plan_boundary(
        PlanInputs(now, 80, (HourSlot(0, now, 0.5, 9, 1000, 0, 0),)), result
    )
    cancels[0].assert_called_once()
    timer.call_args_list[0].args[1](now)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator.async_refresh.assert_not_awaited()
    await coordinator.async_cancel_actuation_tasks()
    cancels[1].assert_called_once()
    coordinator._arm_plan_boundary(inputs, result)
    assert timer.call_count == 2
    timer.call_args.args[1](now)
    assert coordinator._plan_boundary_cancel is None
    coordinator.async_refresh.assert_not_awaited()


async def test_empty_horizon_has_no_timer(coordinator, monkeypatch):
    timer = Mock()
    monkeypatch.setattr(coordinator_module, "async_track_point_in_time", timer)
    coordinator._arm_plan_boundary(
        PlanInputs(datetime(2026, 9, 8, 9, tzinfo=UTC), 80, ()),
        SimpleNamespace(load_plans=(), cascade_plans=()),
    )
    timer.assert_not_called()


@pytest.mark.parametrize("seconds,lead", [(0, 60), (80, 105), (300, 240)])
async def test_psu_only_plan_replans_before_expiry_using_worker_time(
    coordinator, monkeypatch, seconds, lead
):
    now = datetime(2026, 10, 11, 9, tzinfo=UTC)
    monkeypatch.setattr(coordinator_module.dt_util, "utcnow", lambda: now)
    coordinator._planning.durations = (
        {"baseline": 5, "reserve": max(0, seconds - 5)} if seconds else {}
    )
    coordinator.live_ac.envelope = SimpleNamespace(expires=now + timedelta(seconds=300))
    assert not coordinator.live_ac.sources_configured()
    inputs = PlanInputs(now, 80, (HourSlot(0, now, 1, 9, 0, 100, 60),))
    timer = Mock(return_value=Mock())
    monkeypatch.setattr(coordinator_module, "async_track_point_in_time", timer)
    coordinator._arm_plan_boundary(
        inputs, SimpleNamespace(load_plans=(), cascade_plans=())
    )
    assert timer.call_args_list[0].args[2] == now + timedelta(seconds=300)
    assert timer.call_args.args[2] == now + timedelta(seconds=300 - lead)


@pytest.mark.parametrize(
    "seconds,lead,hold", [(0, 60, 30), (80, 105, 60), (300, 240, 60)]
)
async def test_successful_capture_time_takes_precedence_over_worker_phases(
    coordinator, seconds, lead, hold
):
    coordinator._planning.publication_seconds = seconds
    coordinator._planning.durations = {"baseline": 1000, "reserve": 2000}
    assert coordinator._planning.lead_seconds() == lead
    assert coordinator._planning.continuation_seconds() == hold


async def test_same_price_boundary_preflight_runs_once(
    hass, coordinator, monkeypatch, freezer
):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    freezer.move_to(now)
    boundary = now + timedelta(seconds=30)
    coordinator.live_ac.envelope = SimpleNamespace(expires=boundary)
    coordinator.async_refresh = AsyncMock()
    coordinator.async_request_refresh = AsyncMock()
    timer = Mock(side_effect=lambda *_: Mock())
    monkeypatch.setattr(coordinator_module, "async_track_point_in_time", timer)
    result = SimpleNamespace(load_plans=(), cascade_plans=())

    def publish(capture):
        inputs = PlanInputs(
            capture,
            80,
            (HourSlot(0, capture, 1, 9, 0, 100, 60),),
            market_prices=(MarketPrice(now, boundary, 100),),
        )
        coordinator._arm_plan_boundary(inputs, result)

    publish(now)
    _, exact, exact_at = timer.call_args_list[0].args
    _, preflight, preflight_at = timer.call_args_list[1].args
    assert exact_at == boundary
    assert preflight_at == now + timedelta(seconds=5)
    freezer.move_to(preflight_at)
    preflight(preflight_at)
    await hass.async_block_till_done()
    coordinator.async_request_refresh.assert_awaited_once()
    publish(preflight_at)
    assert timer.call_count == 2
    freezer.move_to(exact_at)
    exact(exact_at)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator.async_refresh.assert_awaited_once()


@pytest.mark.parametrize("overlap", [False, True])
async def test_exact_refresh_survives_failed_preflight(
    hass, coordinator, monkeypatch, freezer, overlap
):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    freezer.move_to(now)
    boundary = now + timedelta(minutes=2)
    inputs = PlanInputs(now, 80, (HourSlot(0, now, 1 / 30, 9, 0, 100, 60),))
    coordinator.live_ac.envelope = SimpleNamespace(expires=boundary)
    timer = Mock(side_effect=lambda *_: Mock())
    monkeypatch.setattr(coordinator_module, "async_track_point_in_time", timer)
    entered, finish, exact_started, successor = (asyncio.Event() for _ in range(4))
    captures = []
    refresh = coordinator.async_refresh

    async def work():
        captures.append(dt_util.utcnow())
        if len(captures) == 1:
            entered.set()
            await finish.wait()
            raise UpdateFailed("synthetic preflight failure")
        successor.set()
        return {"valid": True}

    async def exact_refresh():
        exact_started.set()
        await refresh()

    coordinator._async_update_data_serial = work
    coordinator.async_refresh = exact_refresh
    coordinator._arm_plan_boundary(
        inputs, SimpleNamespace(load_plans=(), cascade_plans=())
    )
    _, exact, exact_at = timer.call_args_list[0].args
    _, preflight, preflight_at = timer.call_args_list[1].args
    assert exact_at == boundary
    assert preflight_at == boundary - timedelta(minutes=1)
    freezer.move_to(preflight_at)
    preflight(preflight_at)
    await entered.wait()
    if not overlap:
        finish.set()
        await hass.async_block_till_done()
    freezer.move_to(exact_at)
    exact(exact_at)
    await exact_started.wait()
    if overlap:
        assert captures == [preflight_at]
        finish.set()
    await successor.wait()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert captures == [preflight_at, exact_at]


async def test_shutdown_cancels_exact_refresh_queued_behind_ha_lock(
    hass, coordinator, monkeypatch, freezer
):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    freezer.move_to(now)
    boundary = now + timedelta(hours=1)
    inputs = PlanInputs(now, 80, (HourSlot(0, now, 1, 9, 0, 100, 60),))
    timer = Mock(return_value=Mock())
    monkeypatch.setattr(coordinator_module, "async_track_point_in_time", timer)
    coordinator._async_update_data_serial = AsyncMock()
    coordinator._arm_plan_boundary(
        inputs, SimpleNamespace(load_plans=(), cascade_plans=())
    )
    async with coordinator._debounced_refresh.async_lock():
        freezer.move_to(boundary)
        timer.call_args.args[1](boundary)
        (queued,) = coordinator._plan_boundary_tasks
        assert not queued.done()
        await coordinator.async_cancel_actuation_tasks()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert queued.cancelled()
    assert not coordinator._plan_boundary_tasks
    coordinator._async_update_data_serial.assert_not_awaited()


@pytest.mark.parametrize(
    ("expiry_seconds", "error"),
    [(30, "inputs changed"), (300, "inputs expired")],
)
async def test_reserve_plan_finishing_at_expiry_is_never_published(
    rig, hass, monkeypatch, freezer, expiry_seconds, error
):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    freezer.move_to(now)
    coordinator, *_ = rig
    configure(coordinator, hass, 80)
    previous_diagnostic = {"mode": "active", "publication": "previous"}
    coordinator._reserve_diag = previous_diagnostic
    coordinator._reserve_inverter_limit_w = 123
    coordinator._reserve_preparing = True
    expired = now + timedelta(seconds=expiry_seconds)
    if expiry_seconds < 300:
        read_prices = coordinator_module.read_prices

        def prices(*args):
            _, diagnostic = read_prices(*args)
            return (MarketPrice(now, expired, 100),), diagnostic

        monkeypatch.setattr(coordinator_module, "read_prices", prices)
    calculate = coordinator._async_plan

    async def finish_at_expiry(phase, *args):
        result = await calculate(phase, *args)
        if phase == "reserve":
            assert result.trajectory.reserve_decision is not None
            freezer.move_to(expired)
        return result

    coordinator._async_plan = finish_at_expiry
    with pytest.raises(UpdateFailed, match=error):
        await coordinator._async_update_data()
    assert coordinator.live_ac.envelope is None
    assert coordinator._last_planner_recording is None
    assert coordinator._planning.publication_seconds is None
    assert coordinator._reserve_diag is previous_diagnostic
    assert coordinator._reserve_inverter_limit_w == 123
    assert coordinator._reserve_preparing


async def test_split_slots_keep_original_hour_uncertainty(coordinator):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    config = coordinator.build_system_config()
    source = (now, now + timedelta(hours=1))
    slots = (
        HourSlot(0, now, 0.75, 9, 0, 100, 0),
        HourSlot(1, now + timedelta(minutes=45), 0.25, 9, 0, 100, 0),
        HourSlot(2, source[1], 1, 10, 0, 100, 0),
    )
    _, diag = coordinator._dynamic_buffer(
        config, slots, {"ac": [20, 100], "dc": [0, 0]}, source_starts=source
    )
    assert diag["buffer_uncertainty_wh"] == round(
        120 / (config.battery.eta_discharge * config.inverter.eta)
    )
    assert diag["buffer_window_hours"] == 2
