"""F-080 guard boundaries during recovery, timer delivery and teardown."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from test_authority_limits import (
    _priced_source_capture,
    _publish,
    _record_switch_services,
)
from test_coordinated_actuation import DCDC, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_fast_updates import unload as unload
from test_feedin import BATT_POWER, SETPOINT
from test_plan_health import CAPTURE
from test_plan_health import setup as setup
from test_pv_actuation_evidence import _export

from custom_components.battery_manager import coordinator as coordinator_module
from custom_components.battery_manager.const import (
    CONF_DCDC_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_RESERVE_GRID_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
)
from custom_components.battery_manager.coordinated_supply import (
    capture_supply_request,
    execute_coordinated_support,
)
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.fast_updates import async_fast_update
from custom_components.battery_manager.plan_health import RejectedPlan
from custom_components.battery_manager.voltage_gate import MEASUREMENT_MAX_AGE_SECONDS

pytestmark = pytest.mark.freeze_time(real_asyncio=True)


@pytest.mark.parametrize("reply", ["confirmed", "unconfirmed", "rewired"])
async def test_coordinate_recovery_with_only_the_psu_rechecks_report(
    rig, hass, freezer, monkeypatch, reply
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    edge = now + timedelta(seconds=15)
    freezer.move_to(now)
    c.raw_config.pop(CONF_DCDC_SWITCH)
    config, inputs = _priced_source_capture(c, hass, now, edge, 80)
    assert not config.support.dc24_available
    hass.states.async_set(PSU24, "on")
    result = plan(config, inputs)
    c.live_ac.set_plan(config, inputs, result)
    _publish(c, config, inputs, result)
    desired = {"dc24": False, "dc48": False}
    request = capture_supply_request(c, desired, False, now)
    older = replace(inputs.soc_coordinate, epoch=inputs.soc_coordinate.epoch + 1)
    request = replace(request, soc_coordinate=older)
    assert not c.voltage_gate.coordinate_permission_valid(older)
    block = c._confirm_inverter_limit
    block_calls = 0
    replacement = "switch.replacement_psu24"

    async def lose_psu_while_blocking(*args):
        nonlocal block_calls
        answer = await block(*args)
        block_calls += 1
        if block_calls == 1:
            hass.states.async_set(PSU24, "off")
        return answer

    async def send(call):
        assert call.data["entity_id"] == PSU24
        assert call.service == "turn_on"
        calls.append((PSU24, True))
        if reply != "unconfirmed":
            hass.states.async_set(PSU24, "on", context=call.context)
        if reply == "rewired":
            hass.states.async_set(replacement, "off")
            c.raw_config[CONF_SUPPORT_DC24_SWITCH] = replacement

    monkeypatch.setattr(c, "_confirm_inverter_limit", lose_psu_while_blocking)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    monkeypatch.delattr(c, "_switch_entity")
    hass.services.async_register("homeassistant", "turn_on", send)
    await execute_coordinated_support(c, desired, False, config, now, request=request)

    assert [call for call in calls if call[0] in (PSU24, PSU48, DCDC, replacement)] == [
        (PSU24, True)
    ]
    assert block_calls == 2
    assert c._support_state["dc24"] is (reply != "unconfirmed")
    if reply == "unconfirmed":
        assert c._coordinated_support_diag["reason"] == "awaiting_confirmation"
        assert hass.states.get(PSU24).state == "off"
    else:
        assert hass.states.get(PSU24).state == "on"
    if reply == "rewired":
        assert hass.states.get(replacement).state == "off"
        assert c._schedule_replan.call_count == 2


@pytest.mark.parametrize("rewire", [False, True])
async def test_waiting_manual_parallel_psu_toggle_uses_its_bound_relay(
    rig, hass, freezer, monkeypatch, rewire
):
    c, calls, *_ = rig
    freezer.move_to(CAPTURE)
    c.raw_config.pop(CONF_INVERTER_LIMIT_ENTITY)
    c.raw_config.pop(CONF_DCDC_SWITCH)
    _record_switch_services(c, hass, calls, monkeypatch, lambda entity, on: None)
    refresh = AsyncMock()
    monkeypatch.setattr(c, "async_request_refresh", refresh)
    lock = c._switch_lock
    waiting = asyncio.Event()
    acquire = lock.acquire
    replacement = "switch.replacement_psu24"

    async def observe_acquire():
        waiting.set()
        return await acquire()

    async with lock:
        monkeypatch.setattr(lock, "acquire", observe_acquire)
        manual = asyncio.create_task(c.async_set_support_manual("dc24", True))
        await asyncio.wait_for(waiting.wait(), timeout=5)
        if rewire:
            hass.states.async_set(replacement, "off")
            c.raw_config[CONF_SUPPORT_DC24_SWITCH] = replacement
    await manual

    assert calls == ([] if rewire else [(PSU24, True)])
    assert c.support_manual("dc24") is not rewire
    assert refresh.await_count == (0 if rewire else 1)
    if rewire:
        assert hass.states.get(replacement).state == "off"
        assert hass.states.get(PSU24).state == "off"
    else:
        assert hass.states.get(PSU24).state == "on"


async def test_successful_refresh_already_covers_queued_boundary(
    setup, hass, freezer, monkeypatch
):
    captured = CAPTURE.replace(minute=59, second=50)
    edge = captured + timedelta(seconds=10)
    c = await setup(captured)
    assert c._plan_boundary_at == edge
    freezer.move_to(edge)
    blocked, queued, confirm = asyncio.Event(), asyncio.Event(), asyncio.Event()
    captures = []
    planner = c._async_plan
    refresh = c.async_refresh

    async def calculate(phase, config, inputs):
        captures.append(inputs.now)
        blocked.set()
        await confirm.wait()
        return await planner(phase, config, inputs)

    async def observe_refresh():
        if asyncio.current_task().get_name() == "battery_manager_plan_boundary":
            queued.set()
        await refresh()

    monkeypatch.setattr(c, "_async_plan", calculate)
    monkeypatch.setattr(c, "async_refresh", observe_refresh)
    primary = asyncio.create_task(refresh())
    try:
        await asyncio.wait_for(blocked.wait(), timeout=5)
        async_fire_time_changed(hass, edge)
        await asyncio.wait_for(queued.wait(), timeout=5)
    finally:
        confirm.set()
        await primary
        await hass.async_block_till_done(wait_background_tasks=True)

    assert captures == [edge]
    assert c.last_update_success
    assert c.plan_health.last_valid_at == edge.isoformat()


async def test_shutdown_inside_actuation_does_not_accept_plan_health(
    setup, freezer, monkeypatch
):
    c = await setup()
    before = c.plan_health.snapshot()
    actuate = c._actuate_plan
    freezer.tick(timedelta(seconds=1))

    async def finish_then_stop(plan, decision):
        await actuate(plan, decision)
        # Shutdown can run in the current HA task. It drains every other
        # owner while this final result resumes under the coordinator lock.
        await c.async_cancel_actuation_tasks()

    monkeypatch.setattr(c, "_actuate_plan", finish_then_stop)
    await c.async_refresh()

    after = c.plan_health.snapshot()
    assert c._actuation_shutdown
    assert after["attempts"] == before["attempts"] + 1
    assert after["last_valid_at"] == before["last_valid_at"]
    assert c._plan_boundary_at is None


async def test_retry_already_covers_the_armed_sensor_debounce(setup, hass, monkeypatch):
    c = await setup()
    entered, release = asyncio.Event(), asyncio.Event()
    delay = 7
    sleep = asyncio.sleep
    actual_plan = c._async_plan
    attempts = 0

    async def hold_debounce(seconds):
        if seconds == delay:
            entered.set()
            await release.wait()
        else:
            await sleep(seconds)

    async def reject_once(phase, config, inputs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RejectedPlan("SOC changed", "soc_drift", "soc")
        return await actual_plan(phase, config, inputs)

    monkeypatch.setattr(coordinator_module, "DEBOUNCE_SECONDS", delay)
    monkeypatch.setattr(asyncio, "sleep", hold_debounce)
    monkeypatch.setattr(c, "_async_plan", reject_once)
    c._schedule_replan()
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        await c.async_refresh()
        await c._retry_plan_task
        assert c.last_update_success
        assert not c._debounce_due
    finally:
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert attempts == 2


@pytest.mark.parametrize("reply", ["cancelled", "unconfirmed_during_shutdown"])
async def test_unload_keeps_stop_obligation_without_rearming_reduction_deadline(
    hass, freezer, monkeypatch, reply
):
    c, calls, power = await _export(hass, freezer, hourly=True)
    entered, release = asyncio.Event(), asyncio.Event()
    shutdown_started, continue_shutdown = asyncio.Event(), asyncio.Event()
    actual_shutdown = c.cascade_manager.async_shutdown

    async def hold_shutdown_after_flag():
        shutdown_started.set()
        await continue_shutdown.wait()
        await actual_shutdown()

    async def hold_export_feedback(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if value < 0:
            entered.set()
            await release.wait()
            if reply == "unconfirmed_during_shutdown":
                hass.states.async_set(SETPOINT, "unavailable")
                return
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", hold_export_feedback)
    hass.states.async_set(BATT_POWER, "-200")
    await async_fast_update(c)
    unloading = None
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert c._feedin_reduction_deadline is not None
        reduction = c._feedin_task
        if reply == "unconfirmed_during_shutdown":
            # Teardown has set the shutdown flag. Its cascade owner may
            # still be draining while this service releases its wait.
            monkeypatch.setattr(
                c.cascade_manager, "async_shutdown", hold_shutdown_after_flag
            )
            unloading = asyncio.create_task(
                hass.config_entries.async_unload(c.entry.entry_id)
            )
            await asyncio.wait_for(shutdown_started.wait(), timeout=5)
            assert c._actuation_shutdown
            release.set()
            await reduction
        else:
            assert await hass.config_entries.async_unload(c.entry.entry_id)
            assert reduction.cancelled()
        assert c._feedin_reduction_deadline is None
        assert c._plan_boundary_at is None
        (stop,) = c._pending_feedin_stops()
        assert stop.entity_id == SETPOINT and stop.needs_zero_report
        if reply == "cancelled":
            assert c._feedin_read_power_w() == pytest.approx(power)
        else:
            assert c._feedin_read_power_w() is None
    finally:
        release.set()
        continue_shutdown.set()
        if unloading is not None:
            assert await unloading
        await hass.async_block_till_done(wait_background_tasks=True)

    assert calls == [(SETPOINT, pytest.approx(-(power - 200)))]


async def test_empty_plan_can_only_release_existing_export(hass, freezer):
    c, calls, _ = await _export(hass, freezer, hourly=True)
    config, inputs, _ = c._last_planner_recording
    empty = replace(inputs, slots=(), market_prices=())
    result = plan(config, empty)
    assert not result.feedin_schedule_w
    await c._apply_feedin(
        result, config, empty.start_soc_percent, dt_util.now(), inputs=empty
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, 0)]
    assert c._feedin_permission is None


async def _guarded_legacy_off(rig, hass, freezer, monkeypatch, source):
    """Use a real accepted OFF request as the witness to be invalidated."""
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    _, inputs = _priced_source_capture(c, hass, now, now + timedelta(minutes=5), 80)
    c.raw_config.pop(CONF_INVERTER_LIMIT_ENTITY)
    relay = PSU24 if source == "dc24" else PSU48
    c._support_state[source] = True
    hass.states.async_set(relay, "on")
    if source == "dc24":
        hass.states.async_set(DCDC, "off")
    _record_switch_services(c, hass, calls, monkeypatch, lambda entity, on: None)

    async def advance_overlap(seconds):
        freezer.tick(timedelta(seconds=seconds))

    monkeypatch.setattr(asyncio.sleep, "side_effect", advance_overlap)
    config = c.build_system_config()
    result = plan(config, inputs)
    _publish(c, config, inputs, result)
    c.voltage_gate.published_coordinate = inputs.soc_coordinate
    await c._apply_support_switching(result, config, now)
    await c._switch_task
    assert (relay, False) in calls
    assert hass.states.get(relay).state == "off"
    if source == "dc24":
        assert c._supply_actor_requests[relay].state == "confirmed"
    calls.clear()
    return c, calls, relay


@pytest.mark.parametrize("source", ["dc24", "dc48"])
@pytest.mark.parametrize("feedback", ["on", "missing", "assumed_state", "restored"])
async def test_protection_requires_a_confirmed_off_report(
    rig, hass, freezer, monkeypatch, source, feedback
):
    c, calls, relay = await _guarded_legacy_off(rig, hass, freezer, monkeypatch, source)
    freezer.tick(timedelta(seconds=1))
    hass.states.async_set("sensor.test_soc", "6")
    if feedback == "missing":
        hass.states.async_remove(relay)
    elif feedback == "on":
        hass.states.async_set(relay, "on")
    else:
        hass.states.async_set(relay, "off", {feedback: True})
    await c._async_planning_protection()

    assert calls == []
    assert relay not in (
        binding[0]
        for binding in c._legacy_protection_targets(c.build_system_config()).values()
    )


@pytest.mark.parametrize("change", ["feedback", "soc", "ownership", "grid"])
async def test_legacy_recovery_checks_report_need_and_owner_after_lock_wait(
    rig, hass, freezer, monkeypatch, change
):
    c, calls, relay = await _guarded_legacy_off(rig, hass, freezer, monkeypatch, "dc48")
    freezer.tick(timedelta(seconds=1))
    hass.states.async_set("sensor.test_soc", "6")
    config = c.build_system_config()
    binding = (relay, None)
    assert c._legacy_protection_targets(config) == {"dc48": binding}
    lock = c._switch_lock
    waiting = asyncio.Event()
    acquire = lock.acquire
    other = "switch.replacement_psu_48v"

    async def watch_lock():
        waiting.set()
        return await acquire()

    async with lock:
        monkeypatch.setattr(lock, "acquire", watch_lock)
        repair = asyncio.create_task(c._async_planning_protection())
        await asyncio.wait_for(waiting.wait(), timeout=5)
        if change == "feedback":
            hass.states.async_set(relay, "off", {"assumed_state": True})
        elif change == "soc":
            hass.states.async_set("sensor.test_soc", "80")
        elif change == "ownership":
            hass.states.async_set(other, "off")
            c.raw_config[CONF_SUPPORT_DC48_SWITCH] = other
        else:
            grid = c.raw_config[CONF_RESERVE_GRID_ENTITY]
            hass.states.async_set(grid, "off")
    await repair
    await hass.async_block_till_done(wait_background_tasks=True)

    assert calls == []
    assert not c._legacy_recovery_attempted
    if change == "ownership":
        assert hass.states.get(other).state == "off"


async def test_parallel_psu_rechecks_fresh_soc_immediately_before_off_dispatch(
    rig, hass, freezer, monkeypatch
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    _, inputs = _priced_source_capture(c, hass, now, now + timedelta(minutes=5), 80)
    for key in (CONF_INVERTER_LIMIT_ENTITY, CONF_SUPPORT_DC24_SWITCH, CONF_DCDC_SWITCH):
        c.raw_config.pop(key)
    c._support_state["dc48"] = True
    hass.states.async_set(PSU48, "on")
    config = c.build_system_config()
    result = plan(config, inputs)
    _publish(c, config, inputs, result)
    c.voltage_gate.published_coordinate = inputs.soc_coordinate
    _record_switch_services(c, hass, calls, monkeypatch, lambda entity, on: None)
    read = c._entity_tristate
    sampled = []

    def advance_after_read(entity):
        value = read(entity)
        if entity == PSU48 and not sampled:
            sampled.append(dt_util.utcnow())
            freezer.tick(timedelta(microseconds=1))
        return value

    edge = now + timedelta(seconds=MEASUREMENT_MAX_AGE_SECONDS)
    freezer.move_to(edge)
    assert c._legacy_support_permitted(
        "dc48", False, inputs.soc_coordinate, (config, inputs)
    )
    monkeypatch.setattr(c, "_entity_tristate", advance_after_read)
    await c._apply_support_switching(result, config, edge)
    await c._switch_task

    assert sampled == [edge]
    assert c._legacy_live_soc() is None
    assert calls == []
    assert hass.states.get(PSU48).state == "on"
    assert not c._legacy_native_off
