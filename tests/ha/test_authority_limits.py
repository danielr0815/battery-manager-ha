"""F-080 Nachtrag A: the earliest authority limit survives queued work."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_feedin import BATT_POWER, SETPOINT
from test_plan_health import CAPTURE
from test_plan_health import setup as setup
from test_planner_pause import _constant_export
from test_pv_actuation_evidence import _export, _lose_tomorrow
from test_reserve_policy import configure

from custom_components.battery_manager.const import (
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_DCDC_SWITCH,
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_RESERVE_MODE,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
)
from custom_components.battery_manager.coordinated_supply import (
    _bind_sources,
    _refresh_request,
    capture_supply_request,
    execute_coordinated_support,
)
from custom_components.battery_manager.coordinator import PvPlanningEvidenceLost
from custom_components.battery_manager.core.model import MarketPrice
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.core.support import support_state
from custom_components.battery_manager.fast_updates import async_fast_update
from custom_components.battery_manager.plan_health import RejectedPlan
from custom_components.battery_manager.planning import feedin_inputs, planning_boundary
from custom_components.battery_manager.voltage_gate import (
    OFF_DWELL_SECONDS,
    requested_dc48,
)

pytestmark = pytest.mark.freeze_time(real_asyncio=True)


def _publish(c, config, inputs, result):
    view = feedin_inputs(inputs, result)
    c._authority.install(inputs, planning_boundary(view))
    c._last_planner_recording = config, inputs, result
    c._last_planner_recording_revision = c.live_ac.plan_revision
    return view


def _priced_source_capture(c, hass, now, edge, soc):
    """A real planner capture with coordinated wiring but legacy reserve policy."""
    configure(c, hass, soc, sun=8)
    c.raw_config[CONF_RESERVE_MODE] = "off"
    config = c.build_system_config()
    _, inputs, _ = _constant_export(now)
    inputs = replace(
        inputs,
        start_soc_percent=soc,
        market_prices=(MarketPrice(now, edge, 100),),
        soc_coordinate=c.voltage_gate.coordinate_snapshot(now),
    )
    assert config.support.coordinated and not config.reserve.enabled
    return config, inputs


def _record_switch_services(c, hass, calls, monkeypatch, feedback):
    """Keep actuator dispatch and receipt real while simulating relay reports."""
    monkeypatch.delattr(c, "_switch_entity")

    async def set_switch(call):
        entity = call.data["entity_id"]
        on = call.service == "turn_on"
        calls.append((entity, on))
        hass.states.async_set(
            entity, "on" if on else "off", context=call.context, force_update=True
        )
        feedback(entity, on)

    for domain in ("switch", "homeassistant"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, set_switch)


@pytest.mark.parametrize(
    "change",
    ["waiting", "overlap_24", "confirmation_48", "unknown", "rewired", "unchanged"],
)
async def test_legacy_off_rechecks_physical_support_and_wiring(
    rig, hass, freezer, monkeypatch, change
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    edge = now + timedelta(seconds=15)
    freezer.move_to(now)
    _, inputs = _priced_source_capture(c, hass, now, edge, 10.01)
    for key in (CONF_INVERTER_LIMIT_ENTITY, CONF_INVERTER_BLOCK_SWITCH):
        c.raw_config.pop(key, None)
    for entity, state in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
        hass.states.async_set(entity, state, force_update=True)
    # Isolate the 24 V overlap from any physical 48 V outage.
    dc48_active = change != "overlap_24"
    if not dc48_active:
        hass.states.async_set(PSU48, "off", force_update=True)
    c._support_state.update(dc24=True, dc48=dc48_active)
    config = c.build_system_config()
    result = plan(config, inputs)
    assert not config.support.coordinated
    assert not result.support_dc24_now and not requested_dc48(result)
    c.live_ac.set_plan(config, inputs, result)
    _publish(c, config, inputs, result)
    c.voltage_gate.published_coordinate = inputs.soc_coordinate
    new24, new48 = "switch.replacement_psu24", "switch.replacement_psu48"

    def feedback(entity, on):
        if change == "confirmation_48" and (entity, on) == (PSU48, False):
            hass.states.async_set("sensor.test_soc", "6")

    async def advance_overlap(delay):
        freezer.tick(timedelta(seconds=delay))
        if change == "overlap_24":
            hass.states.async_set("sensor.test_soc", "9")

    _record_switch_services(c, hass, calls, monkeypatch, feedback)
    monkeypatch.setattr(asyncio.sleep, "side_effect", advance_overlap)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    async with c._switch_lock:
        await c._apply_support_switching(result, config, now)
        assert c._switch_task is not None
        freezer.tick(timedelta(seconds=1))
        if change == "waiting":
            hass.states.async_set("sensor.test_soc", "6")
        elif change == "unknown":
            hass.states.async_set("sensor.test_soc", "unavailable")
        elif change == "rewired":
            hass.states.async_set(new24, "on")
            hass.states.async_set(new48, "on")
            c.raw_config.update(
                {CONF_SUPPORT_DC24_SWITCH: new24, CONF_SUPPORT_DC48_SWITCH: new48}
            )
    await c._switch_task

    if change == "unchanged":
        assert calls == [(PSU48, False), (DCDC, True), (PSU24, False)]
        assert hass.states.get(PSU24).state == hass.states.get(PSU48).state == "off"
        return
    if change == "confirmation_48":
        assert calls == [(PSU48, False), (PSU48, True)]
    elif change == "overlap_24":
        assert calls[0] == (DCDC, True)
        assert (PSU24, False) not in calls
    else:
        assert calls == []
    assert hass.states.get(PSU24).state == "on"
    assert hass.states.get(PSU48).state == ("on" if dc48_active else "off")


@pytest.mark.parametrize("binding", [CONF_SUPPORT_DC24_SWITCH, CONF_DCDC_SWITCH])
async def test_coordinated_transfer_does_not_dispatch_old_binding_after_overlap(
    rig, hass, freezer, monkeypatch, binding
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    config, inputs = _priced_source_capture(
        c, hass, now, now + timedelta(seconds=15), 6
    )
    result = plan(config, inputs)
    c.live_ac.set_plan(config, inputs, result)
    _publish(c, config, inputs, result)
    desired = {"dc24": result.support_dc24_now, "dc48": requested_dc48(result)}
    assert all(desired.values())
    replacement = "switch.replacement_rail_actor"
    _record_switch_services(c, hass, calls, monkeypatch, lambda entity, on: None)
    monkeypatch.setattr(c, "_schedule_replan", Mock())

    async def rewire_after_confirmation(delay):
        assert hass.states.get(PSU24).state == "on"
        freezer.tick(timedelta(seconds=delay))
        c.raw_config[binding] = replacement
        hass.states.async_set(replacement, "on")

    monkeypatch.setattr(asyncio.sleep, "side_effect", rewire_after_confirmation)
    await execute_coordinated_support(c, desired, False, config, now)

    assert (PSU24, True) in calls
    assert (DCDC, False) not in calls
    assert (replacement, False) not in calls
    assert hass.states.get(DCDC).state == "on"


@pytest.mark.parametrize("already_on", [True, False])
async def test_expired_price_plan_keeps_both_required_legacy_sources_on(
    rig, hass, freezer, already_on
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    edge = now + timedelta(seconds=15)
    freezer.move_to(now)
    config, inputs = _priced_source_capture(c, hass, now, edge, 6)
    for entity, state in (
        (PSU24, already_on),
        (PSU48, already_on),
        (DCDC, not already_on),
    ):
        hass.states.async_set(entity, "on" if state else "off", force_update=True)
    c._support_state.update(dc24=already_on, dc48=already_on)

    result = plan(config, inputs)
    c.live_ac.set_plan(config, inputs, result)
    _publish(c, config, inputs, result)
    assert c.live_ac.envelope is None
    assert support_state(config, 6, False, False, False) == (True, True)
    desired = {"dc24": result.support_dc24_now, "dc48": requested_dc48(result)}
    assert all(desired.values())
    request = capture_supply_request(c, desired, False, now)
    assert request.expires == edge

    freezer.move_to(edge)
    await execute_coordinated_support(c, desired, False, config, edge, request=request)

    assert (PSU24, False) not in calls
    assert (PSU48, False) not in calls
    if not already_on:
        assert (PSU24, True) in calls
        assert (PSU48, True) in calls
    assert hass.states.get(PSU24).state == "on"
    assert hass.states.get(PSU48).state == "on"


@pytest.mark.parametrize("interruption", ["expiry", "rewired"])
async def test_source_recovery_rechecks_economic_permission_after_overlap(
    rig, hass, freezer, monkeypatch, interruption
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    edge = now + timedelta(seconds=15)
    freezer.move_to(now)
    config, inputs = _priced_source_capture(c, hass, now, edge, 10.01)
    assert support_state(config, 10.01, False, False, False) == (False, False)
    before = plan(config, inputs)
    replacement = replace(
        inputs,
        slots=tuple(replace(slot, pv_wh=0, dc_wh=200) for slot in inputs.slots),
        soc_coordinate=replace(inputs.soc_coordinate),
    )
    after = plan(config, replacement)
    assert not before.support_dc24_now and after.support_dc24_now
    c.live_ac.set_plan(config, inputs, before)
    _publish(c, config, inputs, before)
    desired = {"dc24": False, "dc48": False}
    request = capture_supply_request(c, desired, False, now)
    block = c._confirm_inverter_limit
    switch = c._switch_entity
    switched_on_at = []
    started_at = edge - (
        timedelta(milliseconds=100)
        if interruption == "expiry"
        else timedelta(seconds=5)
    )
    rewired = "switch.replacement_converter"

    async def publish_during_block(*args):
        result = await block(*args)
        if c.live_ac.plan_revision == request.plan_revision:
            c.live_ac.set_plan(config, replacement, after)
            _publish(c, config, replacement, after)
        return result

    async def confirm_source(entity, on, **kwargs):
        if (entity, on) == (PSU24, True):
            freezer.move_to(started_at)
            switched_on_at.append(dt_util.utcnow())
        return await switch(entity, on, **kwargs)

    async def advance_overlap(delay):
        freezer.tick(timedelta(seconds=delay))
        if interruption == "rewired":
            hass.states.async_set(rewired, "on")
            c.raw_config[CONF_DCDC_SWITCH] = rewired

    monkeypatch.setattr(c, "_confirm_inverter_limit", publish_during_block)
    monkeypatch.setattr(c, "_switch_entity", confirm_source)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    monkeypatch.setattr(asyncio.sleep, "side_effect", advance_overlap)
    await execute_coordinated_support(c, desired, False, config, now, request=request)

    assert switched_on_at == [started_at]
    if interruption == "expiry":
        assert dt_util.utcnow() >= edge
    else:
        assert dt_util.utcnow() < edge
        assert hass.states.get(rewired).state == "on"
        assert (rewired, False) not in calls
    assert (DCDC, False) not in calls
    assert hass.states.get(DCDC).state == "on"


async def test_empty_source_capture_expires_immediately(rig, hass, freezer):
    c, *_ = rig
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    config, inputs = _priced_source_capture(
        c, hass, now, now + timedelta(seconds=15), 80
    )
    empty = replace(inputs, slots=())
    result = plan(config, empty)
    c.live_ac.set_plan(config, empty, result)
    _publish(c, config, empty, result)
    desired = {"dc24": True, "dc48": True}
    request = capture_supply_request(c, desired, True, now)
    assert request.expires == now
    _, checked, _ = _refresh_request(c, config, request, c.live_ac.envelope)
    assert checked.sources == (False, False)
    assert not checked.inverter


@pytest.mark.parametrize("change", ["soc", "voltage", "unchanged"])
async def test_live_voltage_protection_blocks_queued_source_removal(
    rig, hass, freezer, monkeypatch, change
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    edge = now + timedelta(seconds=15)
    voltage = "sensor.test_battery_bus"
    volts = {"unit_of_measurement": "V"}
    c.raw_config[CONF_BATTERY_VOLTAGE_ENTITY] = voltage
    desired = {"dc24": False, "dc48": change != "soc"}
    if desired["dc48"]:
        # A requested, running PSU may be removed at the upper cutoff
        # only after the voltage gate's normal off dwell.
        started = now - timedelta(seconds=OFF_DWELL_SECONDS)
        freezer.move_to(started)
        configure(c, hass, 80, sun=8)
        hass.states.async_set(PSU48, "on")
        hass.states.async_set(voltage, "50", volts)
        assert c.voltage_gate.apply(c.build_system_config(), desired, started)["dc48"]
        assert c.voltage_gate.diagnostics["reason"] == "waiting_off_voltage"

    freezer.move_to(now)
    hass.states.async_set(voltage, "50", volts, force_update=True)
    config, inputs = _priced_source_capture(c, hass, now, edge, 80)
    assert config.support.adaptive_voltage_gate
    hass.states.async_set(PSU48, "on", force_update=True)
    c._support_state["dc48"] = True
    result = plan(config, inputs)
    c.live_ac.set_plan(config, inputs, result)
    _publish(c, config, inputs, result)
    request = capture_supply_request(c, desired, False, now)
    block = c._confirm_inverter_limit
    observed_confirmation = False

    async def confirm_block_then_change_measurement(blocked, diag):
        nonlocal observed_confirmation
        answer = await block(blocked, diag)
        if not observed_confirmation:
            assert blocked and answer
            assert float(hass.states.get(LIMIT).state) == 0
            assert hass.states.is_state(BLOCK, "on")
            assert hass.states.is_state(PSU48, "on")
            assert c._get_soc(dt_util.now()) == 80
            assert c.voltage_gate.voltage() == 50
            observed_confirmation = True
            if change == "soc":
                hass.states.async_set("sensor.test_soc", "6")
            elif change == "voltage":
                hass.states.async_set(voltage, "48.95", volts)
        return answer

    monkeypatch.setattr(
        c, "_confirm_inverter_limit", confirm_block_then_change_measurement
    )
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    await execute_coordinated_support(c, desired, False, config, now, request=request)

    assert observed_confirmation
    assert hass.states.is_state(BLOCK, "on")
    if change == "unchanged":
        assert (PSU48, False) in calls
        assert hass.states.is_state(PSU48, "off")
        return

    assert hass.states.is_state(PSU48, "on")
    assert (PSU48, False) not in calls
    if change == "soc":
        assert c.voltage_gate.diagnostics["reason"] == "protection_readiness"
    else:
        assert c._get_soc(dt_util.now()) == 80
        assert c.voltage_gate.diagnostics["voltage_v"] == 48.95
        assert c.voltage_gate.diagnostics["reason"] == "below_on_voltage"
    assert c._coordinated_support_diag["reason"] == "voltage_gate_changed"


async def test_source_recovery_rechecks_dc48_after_confirmation(
    rig, hass, freezer, monkeypatch
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    edge = now + timedelta(seconds=15)
    freezer.move_to(now)
    c.raw_config.pop(CONF_SUPPORT_DC24_SWITCH)
    config, inputs = _priced_source_capture(c, hass, now, edge, 10.01)
    assert support_state(config, 10.01, False, False, False) == (False, False)
    proposed = replace(
        inputs,
        slots=tuple(replace(slot, pv_wh=0, dc_wh=2000) for slot in inputs.slots),
        soc_coordinate=replace(inputs.soc_coordinate),
    )
    before, after = plan(config, inputs), plan(config, proposed)
    assert not requested_dc48(before) and requested_dc48(after)
    c.live_ac.set_plan(config, inputs, before)
    _publish(c, config, inputs, before)
    desired = {"dc24": False, "dc48": False}
    request = capture_supply_request(c, desired, False, now)
    block = c._confirm_inverter_limit
    switch = c._switch_entity

    async def publish_during_block(*args):
        answer = await block(*args)
        if c.live_ac.plan_revision == request.plan_revision:
            c.live_ac.set_plan(config, proposed, after)
            _publish(c, config, proposed, after)
        return answer

    async def confirm_over_boundary(entity, on, **kwargs):
        answer = await switch(entity, on, **kwargs)
        if (entity, on) == (PSU48, True):
            freezer.move_to(edge)
        return answer

    monkeypatch.setattr(c, "_confirm_inverter_limit", publish_during_block)
    monkeypatch.setattr(c, "_switch_entity", confirm_over_boundary)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    await execute_coordinated_support(c, desired, False, config, now, request=request)

    assert dt_util.utcnow() == edge
    assert (PSU48, True) in calls
    assert (PSU48, False) not in calls
    assert c._support_state["dc48"]
    c._schedule_replan.assert_called_once()


@pytest.mark.parametrize("reserve", [False, True])
async def test_source_transfer_cannot_cross_real_load_end(rig, hass, freezer, reserve):
    c, *_ = rig
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    configure(c, hass, 80, sun=8)
    base, inputs, _ = _constant_export(now, with_storage=True)
    config = replace(
        base,
        loads=(replace(base.loads[0], gate_stop_capable=True),),
        support=replace(base.support, configured=True, coordinated=True),
        reserve=replace(base.reserve, enabled=reserve),
    )
    inputs = replace(
        inputs,
        load_states=(
            replace(inputs.load_states[0], soc_percent=100 - 100 / 240, on=True),
        ),
        soc_coordinate=c.voltage_gate.coordinate_snapshot(now),
    )
    result = plan(config, inputs)
    assert bool(result.trajectory.reserve_decision) is reserve
    assert result.trajectory.flows[0].load_prefixes[0][0] == pytest.approx(15 / 3600)

    c.live_ac.set_plan(config, inputs, result)
    view = _publish(c, config, inputs, result)
    edge = now + timedelta(seconds=15)
    assert planning_boundary(view) == edge
    envelope = c.live_ac.envelope
    desired = {"dc24": False, "dc48": False}
    request = capture_supply_request(c, desired, True, now)
    transition = _bind_sources(c, config, request, False, c.dc24_stability)
    transition.voltage_desired = desired
    transition.held_sources = {}

    freezer.move_to(edge - timedelta(microseconds=1))
    assert transition.may_remove()
    assert c._legacy_support_permitted(
        "dc48", False, inputs.soc_coordinate, (config, inputs)
    )
    freezer.move_to(edge)
    assert c.authority_revoked(inputs)
    assert c.published_pv_authority_valid()
    assert not transition.may_remove()
    assert not c._legacy_support_permitted(
        "dc48", False, inputs.soc_coordinate, (config, inputs)
    )
    assert request.expires == edge
    if envelope is not None:
        assert envelope.expires == edge
    _, refreshed, _ = _refresh_request(c, config, request, envelope)
    assert not refreshed.inverter


@pytest.mark.parametrize("boundary", ["feedin", "price"])
@pytest.mark.parametrize(
    ("publication", "late_confirmation"),
    [
        ("before_booking", False),
        ("before_booking", True),
        ("during_booking", False),
        ("during_booking", True),
        ("during_confirmation", False),
        ("during_confirmation", True),
        ("successive_replacements", True),
    ],
)
async def test_confirmed_handover_reduction_keeps_new_expiry(
    hass, freezer, monkeypatch, boundary, late_confirmation, publication
):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    config, old_inputs, old_result = c._last_planner_recording
    old_view = feedin_inputs(old_inputs, old_result)
    await c._execute_feedin(
        power + 100,
        "previous live adjustment",
        plan=(config, old_view),
        independent_limit_w=power,
    )
    assert c._feedin_read_power_w() == pytest.approx(power + 100)
    calls.clear()

    now = dt_util.utcnow()
    edge = now + timedelta(seconds=15)
    assert planning_boundary(old_view) > edge
    new_limit = power - 50
    new_inputs = replace(old_inputs, soc_coordinate=replace(old_inputs.soc_coordinate))
    first, *rest = old_result.trajectory.flows
    segments = ((15 / 3600, new_limit), (1, 0)) if boundary == "feedin" else ()
    if boundary == "price":
        new_inputs = replace(new_inputs, market_prices=(MarketPrice(now, edge, 100),))
    replacement = replace(
        old_result,
        feedin_schedule_w=(new_limit, *old_result.feedin_schedule_w[1:]),
        trajectory=replace(
            old_result.trajectory,
            flows=(replace(first, feedin_segments=segments, load_prefixes=()), *rest),
        ),
    )
    c._authority.revoke(old_inputs, True)

    def publish_replacement():
        view = _publish(c, config, new_inputs, replacement)
        assert planning_boundary(view) == edge
        c._arm_plan_boundary(new_inputs, replacement)

    if publication == "during_booking":
        book = c._feedin_booking_store.async_book_feedin

        async def book_after_publication(*args):
            publish_replacement()
            return await book(*args)

        monkeypatch.setattr(
            c._feedin_booking_store, "async_book_feedin", book_after_publication
        )
    elif publication == "before_booking":
        publish_replacement()
    monkeypatch.setattr(c, "async_refresh", AsyncMock())
    started, confirm = asyncio.Event(), asyncio.Event()

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if value < 0:
            started.set()
            await confirm.wait()
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    reduction = asyncio.create_task(
        c._execute_feedin(
            power if publication == "before_booking" else new_limit,
            "queued handover reduction",
            plan=(config, old_view),
            independent_limit_w=power,
            reducing_from=old_view,
        )
    )
    try:
        await asyncio.wait_for(started.wait(), timeout=5)
        assert calls == [(SETPOINT, pytest.approx(-new_limit))]
        assert c._feedin_read_power_w() == pytest.approx(power + 100)
        if publication in ("during_confirmation", "successive_replacements"):
            publish_replacement()
        if publication == "successive_replacements":
            later = replace(
                old_inputs, soc_coordinate=replace(old_inputs.soc_coordinate)
            )
            view = _publish(c, config, later, old_result)
            assert planning_boundary(view) > edge
            c._arm_plan_boundary(later, old_result)
            assert c._plan_boundary_at == edge
        if late_confirmation:
            freezer.move_to(edge)
            async_fire_time_changed(hass, edge)
            await hass.async_block_till_done(wait_background_tasks=False)
            c.async_refresh.assert_awaited_once()
            assert [stop.entity_id for stop in c._pending_feedin_stops()] == [SETPOINT]
            assert c._feedin_read_power_w() == pytest.approx(power + 100)
    finally:
        confirm.set()
        await reduction
    if not late_confirmation:
        assert c._feedin_read_power_w() == pytest.approx(new_limit)
        assert planning_boundary(c._feedin_permission[1]) == edge
        freezer.move_to(edge)
        async_fire_time_changed(hass, edge)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, pytest.approx(-new_limit)), (SETPOINT, 0)]
    assert c._feedin_read_power_w() == 0


@pytest.mark.parametrize("trigger", ["entity_event", "late_revocation", "both"])
async def test_pv_loss_immediately_reduces_running_export(
    hass, freezer, monkeypatch, trigger
):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    config, inputs, _ = c._last_planner_recording
    await c._execute_feedin(
        power + 100,
        "previous live adjustment",
        plan=(config, inputs),
        independent_limit_w=power,
    )
    assert c._feedin_read_power_w() == pytest.approx(power + 100)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    if trigger != "late_revocation":
        c._listeners_setup = True
    # A late plan rejection can arrive while the event's reduction is still
    # waiting for the same actuator. Both paths must preserve that reduction.
    async with c._feedin_lock:
        _lose_tomorrow(hass, freezer)
        if trigger != "entity_event":
            assert not await c._withdraw_invalid_pv_authority(dt_util.now())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c.pv_plan_evidence_valid(config, inputs, today_only=True)
    assert calls == [
        (SETPOINT, pytest.approx(-(power + 100))),
        (SETPOINT, pytest.approx(-power)),
    ]
    assert c._feedin_read_power_w() == pytest.approx(power)


@pytest.mark.parametrize(
    "feedback",
    ["unchanged", "lower", "zero", "unavailable", "manual", "rewired"],
)
async def test_pv_reduction_stays_below_confirmed_export_during_booking(
    hass, freezer, monkeypatch, feedback
):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    config, inputs, _ = c._last_planner_recording
    await c._execute_feedin(
        power + 100,
        "previous live adjustment",
        plan=(config, inputs),
        independent_limit_w=power,
    )
    assert c._feedin_read_power_w() == pytest.approx(power + 100)
    calls.clear()
    before_book = c._feedin_booking_store.async_book_feedin
    entered, finish = asyncio.Event(), asyncio.Event()

    async def hold_booking(*args):
        entered.set()
        await finish.wait()
        return await before_book(*args)

    monkeypatch.setattr(c._feedin_booking_store, "async_book_feedin", hold_booking)
    _lose_tomorrow(hass, freezer)
    assert not await c._withdraw_invalid_pv_authority(dt_util.now())
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert calls == []
        if feedback == "lower":
            hass.states.async_set(SETPOINT, "-250")
        elif feedback == "zero":
            hass.states.async_set(SETPOINT, "0")
        elif feedback == "unavailable":
            hass.states.async_set(SETPOINT, "unavailable")
        elif feedback == "manual":
            c._feedin_enter_manual(dt_util.now(), "manual control during booking")
        elif feedback == "rewired":
            replacement = "input_number.replacement_feed_in"
            hass.states.async_set(replacement, "-250")
            c.raw_config[CONF_FEEDIN_SETPOINT_ENTITY] = replacement
    finally:
        finish.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    if feedback == "unchanged":
        assert calls == [(SETPOINT, pytest.approx(-power))]
    elif feedback == "lower":
        assert all(-value <= 250 for _, value in calls)
        assert c._feedin_read_power_w() <= 250
    else:
        assert all(value == 0 for _, value in calls)
        if feedback == "zero":
            assert c._feedin_read_power_w() == 0
        elif feedback == "unavailable":
            assert c._feedin_read_power_w() is None
        elif feedback == "manual":
            assert calls == []
            assert c._feedin_read_power_w() == pytest.approx(power + 100)
        elif feedback == "rewired":
            assert all(entity == SETPOINT for entity, _ in calls)
            assert hass.states.get(replacement).state == "-250"


async def test_pv_revocation_does_not_transfer_export_authority_between_helpers(
    hass, freezer, monkeypatch
):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    assert c._feedin_owned_entity == SETPOINT
    replacement = "input_number.replacement_feed_in"
    hass.states.async_set(replacement, str(-(power + 100)))
    monkeypatch.setitem(c.raw_config, CONF_FEEDIN_SETPOINT_ENTITY, replacement)
    assert c._feedin_read_power_w() == pytest.approx(power + 100)

    _lose_tomorrow(hass, freezer)
    assert not await c._withdraw_invalid_pv_authority(dt_util.now())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert all(entity == SETPOINT and watts == 0 for entity, watts in calls)
    assert c._feedin_read_power_w() == pytest.approx(power + 100)

    await c._feedin_release_orphan()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, 0)]
    assert c._feedin_read_power_w() == pytest.approx(power + 100)
    assert float(hass.states.get(SETPOINT).state) == 0


async def test_pv_reduction_rechecks_feedback_before_starting_a_booking(
    hass, freezer, monkeypatch
):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    config, inputs, _ = c._last_planner_recording
    await c._execute_feedin(
        power + 100,
        "previous live adjustment",
        plan=(config, inputs),
        independent_limit_w=power,
    )
    assert c._feedin_read_power_w() == pytest.approx(power + 100)
    calls.clear()
    booking = AsyncMock(side_effect=c._feedin_booking_store.async_book_feedin)
    monkeypatch.setattr(c._feedin_booking_store, "async_book_feedin", booking)

    async with c._feedin_lock:
        _lose_tomorrow(hass, freezer)
        assert not await c._withdraw_invalid_pv_authority(dt_util.now())
        assert c._feedin_task is not None
        hass.states.async_set(SETPOINT, "-250")
    await hass.async_block_till_done(wait_background_tasks=True)

    booking.assert_not_awaited()
    assert all(-watts <= 250 for _, watts in calls)


async def test_new_lower_cap_cancels_booked_export_before_dispatch(
    hass, freezer, monkeypatch
):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    config, inputs, result = c._last_planner_recording
    active = feedin_inputs(inputs, result)
    await c._execute_feedin(
        power + 100,
        "previous live adjustment",
        plan=(config, active),
        independent_limit_w=power,
    )
    calls.clear()
    c._authority.revoke(inputs, True)
    new_inputs = replace(inputs, soc_coordinate=replace(inputs.soc_coordinate))
    first, *rest = result.trajectory.flows
    lower = replace(
        result,
        feedin_schedule_w=(power - 50, *result.feedin_schedule_w[1:]),
        trajectory=replace(
            result.trajectory,
            flows=(replace(first, feedin_segments=(), load_prefixes=()), *rest),
        ),
    )
    book = c._feedin_booking_store.async_book_feedin

    async def publish_during_booking(*args):
        persisted = await book(*args)
        _publish(c, config, new_inputs, lower)
        return persisted

    monkeypatch.setattr(
        c._feedin_booking_store, "async_book_feedin", publish_during_booking
    )
    await c._execute_feedin(
        power,
        "queued handover reduction",
        plan=(config, active),
        independent_limit_w=power,
        reducing_from=active,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, 0)]
    assert c._feedin_read_power_w() == 0


@pytest.mark.parametrize("entry_point", ["async_refresh", "async_request_refresh"])
@pytest.mark.parametrize(
    "boundary_order", ["before_retry", "during_retry", "after_retry", "later_input"]
)
async def test_rejected_retry_and_boundary_share_one_followup(
    setup, hass, freezer, monkeypatch, entry_point, boundary_order
):
    capture = CAPTURE.replace(minute=59, second=50)
    edge = capture + timedelta(seconds=10)
    c = await setup(capture)
    assert c._plan_boundary_at == edge
    before = c.plan_health.snapshot()
    primary, followup = asyncio.Event(), asyncio.Event()
    queued, finish_first, finish_next = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )
    captures = []
    boundary_first = boundary_order == "before_retry"
    boundary_late = boundary_order == "after_retry"
    later_input = boundary_order == "later_input"
    first_error = RejectedPlan(
        "crossed the slot", "time_boundary", "slot", boundary=edge
    )
    next_error = RejectedPlan("rejected again", "soc_drift", "soc")
    refresh = c.async_refresh
    planner = c._async_plan

    async def calculate(phase, config, inputs):
        captures.append(inputs.now)
        if len(captures) == 1:
            primary.set()
            await finish_first.wait()
            raise next_error if later_input else first_error
        if later_input and len(captures) == 3:
            return await planner(phase, config, inputs)
        if len(captures) == 2:
            followup.set()
            await finish_next.wait()
        raise next_error

    async def observe_boundary_refresh():
        if asyncio.current_task().get_name() == "battery_manager_plan_boundary":
            queued.set()
        await refresh()

    monkeypatch.setattr(c, "_async_plan", calculate)
    entry = getattr(c, entry_point)
    monkeypatch.setattr(c, "async_refresh", observe_boundary_refresh)
    task = asyncio.create_task(entry())
    try:
        await asyncio.wait_for(primary.wait(), timeout=5)
        if not later_input:
            freezer.move_to(edge)
        if boundary_first:
            async_fire_time_changed(hass, edge)
            await asyncio.wait_for(queued.wait(), timeout=5)
        finish_first.set()
        await asyncio.wait_for(followup.wait(), timeout=5)
        if not boundary_first:
            if boundary_late:
                finish_next.set()
                await hass.async_block_till_done(wait_background_tasks=True)
                assert c._retry_plan_task.done()
                assert not c.last_update_success
            freezer.move_to(edge)
            async_fire_time_changed(hass, edge)
            await asyncio.wait_for(queued.wait(), timeout=5)
    finally:
        finish_first.set()
        finish_next.set()
        await task
        await hass.async_block_till_done(wait_background_tasks=True)

    if later_input:
        # A boundary after the retry's input capture still needs its own plan.
        assert captures == [capture, capture, edge]
        assert c.last_update_success
        assert c.data["plan_metadata"]["captured_at"] == edge.isoformat()
    else:
        assert captures == [capture, edge]
        assert not c.last_update_success
        assert c.last_exception is next_error
    after = c.plan_health.snapshot()
    assert after["rejections"] - before["rejections"] == 2
    assert after["retries"] - before["retries"] == (0 if boundary_first else 1)


async def test_negative_report_is_trimmed_once_across_fast_pass_and_retry(
    hass, freezer, monkeypatch
):
    c, calls, power = await _export(hass, freezer, hourly=True)
    planner = c._async_plan
    retry_started, resume = asyncio.Event(), asyncio.Event()
    attempts = 0

    async def calculate(phase, config, inputs):
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            retry_started.set()
            await resume.wait()
        result = await planner(phase, config, inputs)
        if attempts == 1:
            _lose_tomorrow(hass, freezer)
        return result

    monkeypatch.setattr(c, "_async_plan", calculate)
    await c.async_refresh()
    assert isinstance(c.last_exception, PvPlanningEvidenceLost)
    try:
        await asyncio.wait_for(retry_started.wait(), timeout=5)
        hass.states.async_set(BATT_POWER, "-200")
        await async_fast_update(c)
        await c._feedin_task
        assert calls == [(SETPOINT, pytest.approx(-(power - 200)))]
    finally:
        resume.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert c.last_update_success
    assert attempts == 2
    assert calls == [(SETPOINT, pytest.approx(-(power - 200)))]

    # HA records an unchanged sensor value as a fresh report on the same State.
    previous = hass.states.get(BATT_POWER).last_reported
    freezer.tick(timedelta(seconds=1))
    hass.states.async_set(BATT_POWER, "-200")
    assert hass.states.get(BATT_POWER).last_reported > previous
    await async_fast_update(c)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [
        (SETPOINT, pytest.approx(-(power - 200))),
        (SETPOINT, pytest.approx(-(power - 400))),
    ]
