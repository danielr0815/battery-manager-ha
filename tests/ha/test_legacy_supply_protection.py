"""F-080 confirmed legacy source recovery, telemetry and parallel wiring."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.core import Context, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util
from test_plan_health import CAPTURE
from test_support_switching import DC48, DCDC, PSU, _legacy_pv_inputs, _setup

from custom_components.battery_manager.config_flow import _validate_support_entities
from custom_components.battery_manager.const import (
    CONF_DCDC_SWITCH,
    CONF_RESERVE_GRID_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_ACTIVATE_SOC,
    CONF_SUPPORT_DC48_SWITCH,
)
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.rail_feedback import RAIL_REPORT_MAX_AGE

pytestmark = pytest.mark.freeze_time(real_asyncio=True)


def _legacy_pv_plan(c, now, soc):
    config = c.build_system_config()
    inputs = replace(
        _legacy_pv_inputs(now, soc),
        soc_coordinate=c.voltage_gate.coordinate_snapshot(now),
    )
    result = plan(config, inputs)
    c.live_ac.set_plan(config, inputs, result)
    c._last_planner_recording = config, inputs, result
    c._last_planner_recording_revision = c.live_ac.plan_revision
    c.voltage_gate.published_coordinate = inputs.soc_coordinate
    assert c.pv_plan_evidence_valid(config, inputs)
    return config, result


async def _publish_switch_report(
    hass, feedback, entity, state, context, attributes=None, *, feedback_first=False
):
    entities = (entity, feedback[entity]) if entity in feedback else (entity,)
    if feedback_first:
        entities = tuple(reversed(entities))
    delivered = asyncio.Event()
    waiting = set(entities)

    @callback
    def observed(event):
        if event.context.id == context.id:
            waiting.discard(event.data["entity_id"])
            if not waiting:
                delivered.set()

    unsub = async_track_state_change_event(hass, entities, observed)
    unsub_report = async_track_state_report_event(hass, entities, observed)
    try:
        for witness in entities:
            hass.states.async_set(witness, state, attributes, context=context)
        await asyncio.wait_for(delivered.wait(), timeout=5)
    finally:
        unsub()
        unsub_report()


async def _apply_economic_dc48_plan(c, hass, capture):
    config = c.build_system_config()
    inputs = _legacy_pv_inputs(capture, 10.01)
    inputs = replace(
        inputs,
        slots=tuple(replace(slot, pv_wh=0, dc_wh=2000) for slot in inputs.slots),
        pv_daily_credit=(),
        soc_coordinate=c.voltage_gate.coordinate_snapshot(capture),
    )
    result = plan(config, inputs)
    assert result.support_dc48_now
    assert inputs.start_soc_percent > config.control.support_dc48_activate_soc
    c._last_planner_recording = config, inputs, result
    c.voltage_gate.published_coordinate = inputs.soc_coordinate
    await c._apply_support_switching(result, config, capture)
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.parametrize(
    ("source", "low_soc", "response"),
    [
        ("dc24", False, "confirmed"),
        ("dc48", False, "confirmed"),
        ("dc24", True, "confirmed"),
        ("dc24", True, "grid_loss"),
        ("dc24", True, "manual_off"),
        ("dc48", True, "confirmed"),
        ("dc48", True, "unconfirmed"),
        ("dc48", True, "failure"),
        ("dc48", True, "manual_off"),
    ],
)
async def test_late_off_recovers_only_a_physically_needed_source(
    hass, freezer, monkeypatch, source, low_soc, response
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    calls = []
    feedback = {}
    grid = "binary_sensor.legacy_grid"
    if source == "dc24":
        relay = PSU
        feedback = {PSU: "binary_sensor.psu24_ready", DCDC: "binary_sensor.dcdc_ready"}
        options = {
            "support_dc24_feedback": feedback[PSU],
            "support_dcdc_feedback": feedback[DCDC],
        }
        if response == "grid_loss":
            options[CONF_RESERVE_GRID_ENTITY] = grid
            hass.states.async_set(grid, "on")
    else:
        relay = DC48
        options = {
            CONF_SUPPORT_DC24_SWITCH: None,
            CONF_DCDC_SWITCH: None,
            CONF_SUPPORT_DC48_SWITCH: DC48,
            CONF_SUPPORT_DC48_ACTIVATE_SOC: 7,
        }
    c = await _setup(hass, calls, extra_data=options)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    c._support_state[source] = True
    hass.states.async_set(relay, "on")
    if feedback:
        hass.states.async_set(DCDC, "off")
        hass.states.async_set(feedback[PSU], "on")
        hass.states.async_set(feedback[DCDC], "off")
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()
    config, result = _legacy_pv_plan(c, now, 10.01)
    assert not result.support_dc24_now and not result.support_dc48_now
    delays = []
    pending_context = None

    async def dispatch(call):
        nonlocal pending_context
        entity = call.data["entity_id"]
        calls.append((call.service, entity))
        if entity == relay and call.service == "turn_off":
            pending_context = call.context
            if low_soc:
                hass.states.async_set(
                    "sensor.test_soc", "9" if source == "dc24" else "6"
                )
            return
        if (entity, call.service) == (relay, "turn_on"):
            if response == "failure":
                raise HomeAssistantError("test relay did not receive the command")
            if response == "unconfirmed":
                return
        state = "on" if call.service == "turn_on" else "off"
        if entity in feedback:
            # Deliver both independent reports before the simulated service
            # acknowledges. A queued pre-overlap event cannot prove continuity.
            waiting = {entity, feedback[entity]}
            delivered = asyncio.Event()

            @callback
            def observe(event):
                if event.data["new_state"].context.id == call.context.id:
                    waiting.discard(event.data["entity_id"])
                    if not waiting:
                        delivered.set()

            unsubscribe = async_track_state_change_event(hass, tuple(waiting), observe)
            try:
                hass.states.async_set(entity, state, context=call.context)
                hass.states.async_set(feedback[entity], state, context=call.context)
                await asyncio.wait_for(delivered.wait(), timeout=5)
            finally:
                unsubscribe()
        else:
            hass.states.async_set(entity, state, context=call.context)

    async def advance_overlap(seconds):
        delays.append(seconds)
        freezer.tick(timedelta(seconds=seconds))
        if response == "grid_loss" and delays.count(1) == 2:
            hass.states.async_set(grid, "off")

    for domain in ("homeassistant", "switch"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, dispatch)
    monkeypatch.setattr(asyncio, "sleep", advance_overlap)
    await c._apply_support_switching(result, config, now)
    await c._switch_task
    assert pending_context is not None
    assert hass.states.get(relay).state == "on"
    assert ("turn_on", relay) not in calls
    if feedback:
        assert c._supply_actor_requests[relay].state == "pending"
    freezer.tick(timedelta(seconds=1))
    if response == "manual_off":
        pending_context = Context(user_id="test-operator")
    hass.states.async_set(relay, "off", context=pending_context)
    if feedback:
        hass.states.async_set(feedback[relay], "off", context=pending_context)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert dt_util.now() - now < timedelta(seconds=config.control.min_switch_interval_s)
    if response == "grid_loss":
        assert calls == [("turn_on", DCDC), ("turn_off", relay), ("turn_on", relay)]
        assert hass.states.get(DCDC).state == "on"
    elif response in ("unconfirmed", "failure"):
        assert hass.states.get(relay).state == "off"
        assert calls.count(("turn_on", relay)) == 1
    elif low_soc and response == "confirmed":
        assert hass.states.get(relay).state == "on"
        assert ("turn_on", relay) in calls
        if feedback:
            assert calls == [
                ("turn_on", DCDC),
                ("turn_off", relay),
                ("turn_on", relay),
                ("turn_off", DCDC),
            ]
            assert delays.count(1) == 2
            assert hass.states.get(DCDC).state == "off"
    else:
        assert hass.states.get(relay).state == "off"
        assert ("turn_on", relay) not in calls


@pytest.mark.parametrize("attribute", ["assumed_state", "restored"])
async def test_unreliable_soc_after_lock_wait_does_not_authorize_psu_off(
    hass, freezer, monkeypatch, attribute
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    calls = []
    c = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    c._support_state.update(dc24=True, dc48=True)
    for entity, state in ((PSU, "on"), (DC48, "on"), (DCDC, "off")):
        hass.states.async_set(entity, state)
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()
    config, result = _legacy_pv_plan(c, now, 10.01)
    assert not result.support_dc24_now and not result.support_dc48_now

    async def advance_overlap(seconds):
        freezer.tick(timedelta(seconds=seconds))

    monkeypatch.setattr(asyncio, "sleep", advance_overlap)
    async with c._switch_lock:
        await c._apply_support_switching(result, config, now)
        assert c._switch_task is not None
        freezer.tick(timedelta(seconds=1))
        hass.states.async_set("sensor.test_soc", "10.01", {attribute: True})
    await c._switch_task

    assert calls == []
    assert hass.states.get(PSU).state == "on"
    assert hass.states.get(DC48).state == "on"
    assert hass.states.get(DCDC).state == "off"


async def test_reloaded_parallel_legacy_source_keeps_its_physical_soc_protection(
    hass, freezer
):
    freezer.move_to(CAPTURE.replace(minute=0))
    calls = []
    original = await _setup(hass, calls, extra_data={CONF_DCDC_SWITCH: None})
    entry = original.entry
    original._support_state["dc24"] = True
    hass.states.async_set(PSU, "on")
    await original.async_flush_persistent_state()
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_set("sensor.test_soc", "6")
    calls.clear()
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    reloaded = entry.runtime_data
    assert _validate_support_entities(reloaded.raw_config, hass) is None
    assert not reloaded.build_system_config().support.dc24_available
    assert not reloaded.support_manual("dc24")
    assert ("turn_off", PSU) not in calls
    assert hass.states.get(PSU).state == "on"


async def test_economic_legacy_start_still_observes_switch_interval(
    hass, freezer, monkeypatch
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    calls = []
    c = await _setup(
        hass,
        calls,
        extra_data={
            CONF_SUPPORT_DC24_SWITCH: None,
            CONF_DCDC_SWITCH: None,
            CONF_SUPPORT_DC48_SWITCH: DC48,
            CONF_SUPPORT_DC48_ACTIVATE_SOC: 7,
        },
    )
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    hass.states.async_set(DC48, "off")
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()
    c._last_support_switch = now

    freezer.tick(timedelta(seconds=1))
    await _apply_economic_dc48_plan(c, hass, dt_util.now())
    assert calls == []

    freezer.tick(
        timedelta(seconds=c.build_system_config().control.min_switch_interval_s)
    )
    hass.states.async_set("sensor.test_soc", "10.01")
    await _apply_economic_dc48_plan(c, hass, dt_util.now())
    assert calls == [("turn_on", DC48)]


@pytest.mark.parametrize("old_off", ["rejected", "superseded", "rewired"])
async def test_stale_native_off_does_not_authorize_protection_for_foreign_feedback(
    hass, freezer, monkeypatch, old_off
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    calls = []
    c = await _setup(
        hass,
        calls,
        extra_data={
            CONF_SUPPORT_DC24_SWITCH: None,
            CONF_DCDC_SWITCH: None,
            CONF_SUPPORT_DC48_SWITCH: DC48,
            CONF_SUPPORT_DC48_ACTIVATE_SOC: 7,
        },
    )
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    c._support_state["dc48"] = True
    hass.states.async_set(DC48, "on")
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()
    config, result = _legacy_pv_plan(c, now, 10.01)
    assert not result.support_dc48_now
    if old_off == "rejected":
        # A source temporarily handed to the release owner cannot be sent.
        with monkeypatch.context() as patch:
            patch.setattr(c, "released_load_actors", lambda: {DC48})
            await c._apply_support_switching(result, config, now)
            await c._switch_task
        assert calls == []
    else:
        await c._apply_support_switching(result, config, now)
        await c._switch_task
        assert calls == [("turn_off", DC48)]

    feedback_entity = DC48
    if old_off == "superseded":
        freezer.tick(timedelta(seconds=config.control.min_switch_interval_s + 1))
        hass.states.async_set("sensor.test_soc", "10.01")
        await _apply_economic_dc48_plan(c, hass, dt_util.now())
        assert calls == [("turn_off", DC48), ("turn_on", DC48)]
    elif old_off == "rewired":
        feedback_entity = "switch.replacement_psu_48v"
        c.raw_config[CONF_SUPPORT_DC48_SWITCH] = feedback_entity
        hass.states.async_set(feedback_entity, "on")
    calls.clear()

    freezer.tick(timedelta(seconds=1))
    hass.states.async_set("sensor.test_soc", "6")
    hass.states.async_set(feedback_entity, "off")
    await hass.async_block_till_done(wait_background_tasks=True)

    assert calls == []
    assert hass.states.get(feedback_entity).state == "off"


@pytest.mark.parametrize(
    "wiring",
    [
        "parallel24",
        "parallel24_feedback",
        "native48",
        "native48_with_converter",
        "transfer24",
    ],
)
@pytest.mark.parametrize(
    ("first_reply", "feedback_first"),
    [
        ("unavailable", False),
        ("unavailable", True),
        ("assumed_state", False),
        ("restored", True),
        ("manual", False),
        ("manual_repeat", True),
    ],
)
async def test_off_reply_must_be_qualified_and_preserve_manual_precedence(
    hass, freezer, monkeypatch, wiring, first_reply, feedback_first
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    key, relay, low_soc = (
        ("dc48", DC48, "6") if wiring.startswith("native48") else ("dc24", PSU, "9")
    )
    converters = wiring == "transfer24"
    feedback = {}
    if converters or wiring == "parallel24_feedback":
        feedback[PSU] = "binary_sensor.recovery_psu"
    if converters:
        feedback[DCDC] = "binary_sensor.recovery_dcdc"
    options = {
        CONF_SUPPORT_DC24_SWITCH: PSU if relay == PSU else None,
        CONF_DCDC_SWITCH: DCDC
        if converters or wiring == "native48_with_converter"
        else None,
        CONF_SUPPORT_DC48_SWITCH: DC48 if relay == DC48 else None,
        CONF_SUPPORT_DC48_ACTIVATE_SOC: 7,
    }
    if feedback:
        options["support_dc24_feedback"] = feedback[PSU]
    if converters:
        options["support_dcdc_feedback"] = feedback[DCDC]
    calls = []
    c = await _setup(hass, calls, extra_data=options)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    monkeypatch.setattr(c, "_debounced_fast_update", AsyncMock())
    c._support_state[key] = True
    hass.states.async_set(relay, "on")
    if feedback:
        hass.states.async_set(feedback[relay], "on")
    if converters:
        hass.states.async_set(DCDC, "off")
        hass.states.async_set(feedback[DCDC], "off")
    elif wiring == "native48_with_converter":
        hass.states.async_set(DCDC, "on")
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()
    config, result = _legacy_pv_plan(c, now, 10.01)
    assert not result.support_dc24_now and not result.support_dc48_now

    pending = None

    async def publish(entity, state, context, attributes=None):
        await _publish_switch_report(
            hass,
            feedback,
            entity,
            state,
            context,
            attributes,
            feedback_first=feedback_first,
        )

    async def dispatch(call):
        nonlocal pending
        entity = call.data["entity_id"]
        calls.append((call.service, entity))
        if (call.service, entity) == ("turn_off", relay):
            pending = call.context
            freezer.tick(timedelta(seconds=1))
            if first_reply == "manual":
                await publish(relay, "off", Context(user_id="test-operator"))
                freezer.tick(timedelta(seconds=1))
                await publish(relay, "off", call.context, {"device_report": True})
            elif first_reply == "manual_repeat":
                await publish(relay, "off", call.context)
                freezer.tick(timedelta(seconds=1))
                await publish(relay, "off", Context(user_id="test-operator"))
                assert hass.states.get(relay).context.id == call.context.id
                assert c._legacy_manual_off[relay] == dt_util.utcnow()
            elif first_reply == "unavailable":
                await publish(relay, "unavailable", call.context)
            else:
                await publish(relay, "off", call.context, {first_reply: True})
            hass.states.async_set("sensor.test_soc", low_soc)
            return
        state = "on" if call.service == "turn_on" else "off"
        await publish(entity, state, call.context)

    async def advance_overlap(seconds):
        freezer.tick(timedelta(seconds=seconds))

    for domain in ("homeassistant", "switch"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, dispatch)
    monkeypatch.setattr(
        "custom_components.battery_manager.rail_transfer.asyncio",
        SimpleNamespace(sleep=advance_overlap),
    )
    await c._apply_support_switching(result, config, now)
    await c._switch_task
    assert pending is not None
    assert ("turn_on", relay) not in calls
    assert ("turn_off", DCDC) not in calls

    if wiring == "native48" and first_reply == "assumed_state":
        freezer.tick(timedelta(seconds=config.control.min_switch_interval_s + 1))
        hass.states.async_set("sensor.test_soc", low_soc)
        await _apply_economic_dc48_plan(c, hass, dt_util.now())
        assert calls == [("turn_off", relay)]

    freezer.tick(timedelta(seconds=1))
    await publish(relay, "off", pending, {"device_report": "later"})
    await hass.async_block_till_done(wait_background_tasks=True)

    if first_reply in ("manual", "manual_repeat"):
        assert relay in c._legacy_manual_off
        assert hass.states.get(feedback.get(relay, relay)).state == "off"
        assert ("turn_on", relay) not in calls
        assert ("turn_off", DCDC) not in calls
    else:
        assert hass.states.get(feedback.get(relay, relay)).state == "on", (
            calls,
            c._supply_actor_requests,
            c._legacy_manual_off,
            c._legacy_protection_targets(c.build_system_config()),
            c.rail_feedback.report(relay),
        )
        assert calls.count(("turn_on", relay)) == 1
        assert calls.count(("turn_off", DCDC)) == int(converters)


@pytest.mark.parametrize(
    "change",
    ["unchanged", "converter", "feedback", "overlap", "removed", "old_store", "manual"],
)
async def test_reloaded_off_permission_is_bound_to_original_converter(
    hass, freezer, monkeypatch, change
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    calls = []
    feedback = {PSU: "binary_sensor.saved_psu", DCDC: "binary_sensor.saved_dcdc"}
    options = {
        "support_dc24_feedback": feedback[PSU],
        "support_dcdc_feedback": feedback[DCDC],
    }
    original = await _setup(hass, calls, extra_data=options)
    entry = original.entry
    monkeypatch.setattr(type(original), "_schedule_replan", Mock())
    monkeypatch.setattr(type(original), "_debounced_fast_update", AsyncMock())
    original._support_state["dc24"] = True
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "off")
    hass.states.async_set(feedback[PSU], "on")
    hass.states.async_set(feedback[DCDC], "off")
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()
    config, result = _legacy_pv_plan(original, now, 10.01)
    assert not result.support_dc24_now

    pending = None

    async def dispatch(call):
        nonlocal pending
        entity = call.data["entity_id"]
        calls.append((call.service, entity))
        if (call.service, entity) == ("turn_off", PSU):
            pending = call.context
            if change == "manual":
                freezer.tick(timedelta(seconds=1))
                await _publish_switch_report(
                    hass, {}, PSU, "off", Context(user_id="test-operator")
                )
                # A nonqualifying report leaves the automatic booking open.
                await _publish_switch_report(
                    hass, feedback, PSU, "unavailable", pending
                )
            return
        state = "on" if call.service == "turn_on" else "off"
        await _publish_switch_report(hass, feedback, entity, state, call.context)

    async def advance_overlap(seconds):
        freezer.tick(timedelta(seconds=seconds))
        if change == "overlap" and ("turn_on", PSU) in calls:
            feedback[DCDC] = "binary_sensor.changed_during_overlap"
            hass.states.async_set(feedback[DCDC], "on")
            entry.runtime_data.raw_config["support_dcdc_feedback"] = feedback[DCDC]

    for domain in ("homeassistant", "switch"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, dispatch)
    with monkeypatch.context() as patch:
        patch.setattr(
            "custom_components.battery_manager.rail_transfer.asyncio",
            SimpleNamespace(sleep=advance_overlap),
        )
        await original._apply_support_switching(result, config, now)
        await original._switch_task
    assert pending is not None
    assert calls == [("turn_on", DCDC), ("turn_off", PSU)]

    # Read the actual durable OFF booking, then restart with the same entry.
    payload = await original._store.async_load()
    command = payload["support_commands_pending"][PSU]
    assert command["context_id"] == pending.id
    assert command["legacy_dc24_transfer"] == [DCDC, feedback[PSU], feedback[DCDC]]
    assert await hass.config_entries.async_unload(entry.entry_id)
    dcdc = DCDC
    if change == "converter":
        dcdc = "switch.replacement_dcdc"
        feedback[dcdc] = "binary_sensor.replacement_dcdc"
        options.update(
            {CONF_DCDC_SWITCH: dcdc, "support_dcdc_feedback": feedback[dcdc]}
        )
    elif change == "feedback":
        feedback[dcdc] = "binary_sensor.new_dcdc_report"
        options["support_dcdc_feedback"] = feedback[dcdc]
    elif change == "removed":
        dcdc = None
        options.update({CONF_DCDC_SWITCH: None, "support_dcdc_feedback": None})
    elif change == "old_store":
        payload = await original._store.async_load()
        del payload["support_commands_pending"][PSU]["legacy_dc24_transfer"]
        await original._store.async_save(payload)
    if dcdc:
        hass.states.async_set(dcdc, "on")
        hass.states.async_set(feedback[dcdc], "on")
    hass.config_entries.async_update_entry(entry, data={**entry.data, **options})
    hass.states.async_set("sensor.test_soc", "9")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    reloaded = entry.runtime_data
    assert _validate_support_entities(reloaded.raw_config, hass) is None
    assert reloaded._supply_actor_requests[PSU].state == "pending"
    assert calls == [("turn_on", DCDC), ("turn_off", PSU)]

    freezer.tick(timedelta(seconds=1))
    with monkeypatch.context() as patch:
        patch.setattr(
            "custom_components.battery_manager.rail_transfer.asyncio",
            SimpleNamespace(sleep=advance_overlap),
        )
        await _publish_switch_report(
            hass, feedback, PSU, "off", pending, {"device_report": "after_reload"}
        )
        await hass.async_block_till_done(wait_background_tasks=True)

    if change == "manual":
        assert PSU in reloaded._legacy_manual_off
        assert hass.states.get(feedback[PSU]).state == "off"
        assert ("turn_on", PSU) not in calls
    else:
        assert hass.states.get(feedback[PSU]).state == "on"
        assert calls.count(("turn_on", PSU)) == 1
    converter_off = [
        entity for service, entity in calls if service == "turn_off" and entity != PSU
    ]
    assert converter_off == ([DCDC] if change == "unchanged" else [])
    if dcdc is not None:
        assert hass.states.get(feedback[dcdc]).state == (
            "off" if change == "unchanged" else "on"
        )


@pytest.mark.parametrize(
    ("channel", "dcdc"),
    [
        ("missing", None),
        ("self", None),
        ("independent", None),
        ("unavailable", None),
        ("assumed", None),
        ("restored", None),
        ("stale", None),
        ("lost", None),
        pytest.param("missing", "", id="missing-empty-dcdc"),
        pytest.param("self", "", id="self-empty-dcdc"),
    ],
)
async def test_registered_parallel_psu24_requires_qualified_feedback_before_economic_off(
    hass, freezer, monkeypatch, channel, dcdc
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    actor = er.async_get(hass).async_get_or_create(
        "switch", "mqtt", PSU, suggested_object_id=PSU.partition(".")[2]
    )
    assert actor.entity_id == PSU
    witness = PSU if channel == "self" else "binary_sensor.parallel_psu24_feedback"
    options = {
        CONF_DCDC_SWITCH: dcdc,
        "support_dc24_feedback": None if channel == "missing" else witness,
    }
    calls = []
    c = await _setup(hass, calls, extra_data=options)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    monkeypatch.setattr(c, "_debounced_fast_update", AsyncMock())
    assert _validate_support_entities(c.raw_config, hass) is None
    c._support_state["dc24"] = True
    hass.states.async_set(PSU, "on")
    if channel != "missing" and witness != PSU:
        attributes = {
            "assumed": {"assumed_state": True},
            "restored": {"restored": True},
        }.get(channel)
        if channel == "stale":
            freezer.move_to(now - RAIL_REPORT_MAX_AGE - timedelta(seconds=1))
        hass.states.async_set(
            witness, "unavailable" if channel == "unavailable" else "on", attributes
        )
        freezer.move_to(now)
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()
    c._last_support_switch = None
    config, result = _legacy_pv_plan(c, now, 10.01)
    assert not result.support_dc24_now
    assert not config.support.dc24_available
    assert (c.rail_feedback.report(PSU) is not None) == (
        channel in ("self", "independent", "lost")
    )

    pending = None
    feedback = {PSU: witness} if witness != PSU else {}

    async def dispatch(call):
        nonlocal pending
        calls.append((call.service, call.data["entity_id"]))
        if call.service == "turn_off":
            pending = call.context
            freezer.tick(timedelta(seconds=1))
            await _publish_switch_report(hass, feedback, PSU, "unavailable", pending)
            hass.states.async_set("sensor.test_soc", "9")
        else:
            await _publish_switch_report(hass, feedback, PSU, "on", call.context)

    if channel == "lost":
        tristate = c._entity_tristate

        def lose_after_preflight(entity):
            state = tristate(entity)
            if entity == PSU and c._switch_lock.locked() and state is True:
                hass.states.async_set(witness, "unavailable")
            return state

        monkeypatch.setattr(c, "_entity_tristate", lose_after_preflight)
    for domain in ("homeassistant", "switch"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, dispatch)

    previous_task = c._switch_task
    await c._apply_support_switching(result, config, now)
    if c._switch_task is not previous_task:
        await c._switch_task

    if channel not in ("self", "independent"):
        assert calls == []
        assert "dc24" not in c._legacy_native_off
        assert hass.states.get(PSU).state == "on"
        if channel == "lost":
            assert hass.states.get(witness).state == "unavailable"
        else:
            assert c._switch_task is previous_task
            assert c._last_support_switch is None
        return

    assert calls == [("turn_off", PSU)]
    assert pending is not None
    freezer.tick(timedelta(seconds=1))
    await _publish_switch_report(hass, feedback, PSU, "off", pending)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [("turn_off", PSU), ("turn_on", PSU)]
    assert hass.states.get(witness).state == "on"


@pytest.mark.parametrize(
    "outcome",
    [
        "lost_while_queued",
        "lost_before_dispatch",
        "ownership_released",
        "manual_override",
        "concurrent_dc48",
        "dispatched_unconfirmed",
        "service_error",
        "prior_interval",
    ],
)
async def test_parallel_dc24_off_books_only_dispatched_switches(
    hass, freezer, monkeypatch, outcome
):
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    witness = "binary_sensor.parallel_psu24_dispatch"
    interval = timedelta(seconds=300)
    calls = []
    booked_during_service = []
    c = await _setup(
        hass,
        calls,
        extra_data={
            CONF_DCDC_SWITCH: None,
            CONF_SUPPORT_DC48_SWITCH: DC48,
            CONF_SUPPORT_DC48_ACTIVATE_SOC: 7,
            "support_dc24_feedback": witness,
            "min_switch_interval_s": interval.total_seconds(),
        },
    )
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    monkeypatch.setattr(c, "_debounced_fast_update", AsyncMock())
    dc48_initially_on = outcome == "concurrent_dc48"
    c._support_state.update(dc24=True, dc48=dc48_initially_on)
    hass.states.async_set(PSU, "on")
    hass.states.async_set(witness, "on")
    hass.states.async_set(DC48, "on" if dc48_initially_on else "off")
    hass.states.async_set("sensor.test_soc", "10.01")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls.clear()

    original_interval = now - (
        timedelta(seconds=1) if outcome == "prior_interval" else interval * 2
    )
    original_cmd = True, original_interval
    c._last_support_switch = original_interval
    c._last_support_cmd["dc24"] = original_cmd
    c._support_pending_confirm["dc24"] = True
    c._support_pending_off["dc24"] = False
    config, result = _legacy_pv_plan(c, now, 10.01)
    assert config.control.min_switch_interval_s == 300
    assert not result.support_dc24_now and not result.support_dc48_now

    async def dispatch(call):
        entity = call.data["entity_id"]
        calls.append((call.service, entity))
        if (call.service, entity) == ("turn_off", PSU):
            booked_during_service.append(
                (
                    c._last_support_switch,
                    c._last_support_cmd["dc24"],
                    c._support_pending_confirm["dc24"],
                    c._support_pending_off["dc24"],
                )
            )
            freezer.tick(timedelta(seconds=1))
            hass.states.async_set(witness, "unavailable")
            if outcome == "service_error":
                raise HomeAssistantError("test transport failure after dispatch")
            return
        state = "on" if call.service == "turn_on" else "off"
        hass.states.async_set(entity, state, context=call.context)

    if outcome in ("lost_before_dispatch", "concurrent_dc48"):
        tristate = c._entity_tristate

        def lose_after_preflight(entity):
            state = tristate(entity)
            if entity == PSU and c._switch_lock.locked() and state is True:
                hass.states.async_set(witness, "unavailable")
            return state

        monkeypatch.setattr(c, "_entity_tristate", lose_after_preflight)
    for domain in ("homeassistant", "switch"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, dispatch)

    previous_task = c._switch_task
    async with c._switch_lock:
        await c._apply_support_switching(result, config, now)
        if outcome == "lost_while_queued":
            hass.states.async_set(witness, "unavailable")
        elif outcome == "ownership_released":
            monkeypatch.setattr(c, "released_load_actors", lambda: {PSU})
        elif outcome == "manual_override":
            c._support_manual["dc24"] = True
    if c._switch_task is not previous_task:
        await c._switch_task

    attempted_off = outcome in ("dispatched_unconfirmed", "service_error")
    real_switch = attempted_off or dc48_initially_on
    expected_calls = [("turn_off", PSU)] if attempted_off else []
    if dc48_initially_on:
        expected_calls.append(("turn_off", DC48))
    assert calls == expected_calls
    assert c._last_support_switch == (now if real_switch else original_interval)
    assert c._last_support_cmd["dc24"] == (
        (False, now) if attempted_off else original_cmd
    )
    assert c._support_pending_confirm["dc24"] is not attempted_off
    assert c._support_pending_off["dc24"] is attempted_off
    assert ("dc24" in c._legacy_native_off) == (outcome == "dispatched_unconfirmed")
    assert booked_during_service == (
        [(now, (False, now), False, True)] if attempted_off else []
    )

    # A subsequent plan can independently require 48 V while this PSU holds.
    hass.states.async_set(witness, "unavailable")
    freezer.tick(timedelta(seconds=1))
    await _apply_economic_dc48_plan(c, hass, dt_util.now())

    if real_switch or outcome == "prior_interval":
        assert calls == expected_calls
        freezer.move_to((now if real_switch else original_interval) + interval)
        hass.states.async_set("sensor.test_soc", "10.01")
        await _apply_economic_dc48_plan(c, hass, dt_util.now())
    assert calls == [*expected_calls, ("turn_on", DC48)]
