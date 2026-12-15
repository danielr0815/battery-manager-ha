"""Published DC continuity uses physical feedback and a bounded deadline."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_live_ac_runtime import fresh
from test_live_ac_runtime import live as live
from test_live_dc_pv import solar as solar
from test_reserve_policy import configure, update

from custom_components.battery_manager.actor_ownership import SUPPLY_OWNER
from custom_components.battery_manager.coordinated_supply import (
    protection_targets,
    reconcile_supply_feedback,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.live_ac import LiveACEnvelope
from custom_components.battery_manager.load_actuation import ActorRequest
from custom_components.battery_manager.voltage_gate import (
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_PSU48_OFF_VOLTAGE_V,
    CONF_PSU48_ON_VOLTAGE_V,
)


def real_service(c, hass, calls):
    c._switch_entity = BatteryManagerCoordinator._switch_entity.__get__(c)

    async def switch(call):
        on = call.service == "turn_on"
        entity = call.data["entity_id"]
        calls.append((entity, on))
        hass.states.async_set(entity, "on" if on else "off")

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("homeassistant", service, switch)


def voltage(c, hass, value=48.95):
    c.raw_config.update(
        {
            CONF_BATTERY_VOLTAGE_ENTITY: "sensor.bus_voltage",
            CONF_PSU48_ON_VOLTAGE_V: 49.56,
            CONF_PSU48_OFF_VOLTAGE_V: 49.8,
        }
    )
    hass.states.async_set(
        "sensor.bus_voltage", str(value), {"unit_of_measurement": "V"}
    )


def publish(c, *, delay=2):
    envelope = replace(
        c.live_ac.envelope,
        expires=dt_util.utcnow() + timedelta(seconds=delay),
        config=c.build_system_config(),
    )
    c.live_ac.plan_revision += 1
    c.live_ac.envelope = envelope
    c.source_phases.publish_handover(envelope, 30)
    return envelope


def report_grid(hass):
    hass.states.async_set("binary_sensor.grid", "on", force_update=True)


def protection(c):
    now = dt_util.now()
    config = c.build_system_config()
    return c._execute_coordinated_support(
        protection_targets(c, config, c._get_soc(now), now), False, config, now
    )


@pytest.mark.parametrize(
    ("soc", "successor"), [(13, False), (20, False), (21, False), (13, True)]
)
async def test_real_publication_and_low_voltage_stay_on_until_deadline(
    rig, hass, freezer, soc, successor
):
    freezer.move_to("2026-09-27T11:59:55+00:00")
    c, calls, *_ = rig
    configure(c, hass, soc)
    c.async_request_refresh = AsyncMock()
    c.raw_config.update(native48_base_w=35, dc_base_load_w=80)
    real_service(c, hass, calls)
    voltage(c, hass)
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")

    # Prepare the low-voltage operating state and publish through the real
    # planner. Both initial conditions and subsequent writes use real feedback.
    for entity, state in ((PSU24, "on"), (DCDC, "off"), (PSU48, "on")):
        hass.states.async_set(entity, state)
    c._support_state.update(dc24=True, dc48=True)
    c.live_ac.envelope = LiveACEnvelope(
        c.build_system_config(),
        dt_util.utcnow() + timedelta(seconds=5),
        50,
        True,
        dc_sources=(True, True),
    )
    await update(c)
    envelope = c.live_ac.envelope
    assert envelope.dc_sources == (True, True)
    expires = envelope.expires
    assert expires == dt_util.utcnow() + timedelta(seconds=5)
    calls.clear()
    await protection(c)
    assert c._coordinated_support_diag["plan_handover"] is None
    assert hass.states.is_state(PSU48, "on")

    freezer.move_to(expires)
    if soc <= 20:
        await c._async_planning_protection()
        await c._switch_task
    else:
        await protection(c)
    assert calls == []
    assert hass.states.is_state(PSU48, "on")
    handover = c._coordinated_support_diag["plan_handover"]
    assert "dc48" in handover["sources"]
    deadline = dt_util.parse_datetime(handover["until"])
    assert expires < deadline <= expires + timedelta(seconds=60)
    assert c.live_ac.refresh() == 0

    if successor:
        freezer.tick(timedelta(seconds=10))
        await update(c)
        assert c.live_ac.envelope is not envelope
        assert c._coordinated_support_diag["plan_handover"] is None
        assert calls == []

    freezer.move_to(deadline)
    report_grid(hass)
    hass.states.async_set("sensor.test_soc", str(soc), force_update=True)
    voltage(c, hass)
    async_fire_time_changed_exact(hass, deadline)
    await hass.async_block_till_done(wait_background_tasks=True)
    if successor:
        assert calls == []
        assert hass.states.is_state(PSU48, "on")
        return
    assert calls == [(PSU48, False), (DCDC, True), (PSU24, False)]
    assert c._coordinated_support_diag["plan_handover"] is None
    assert not c.source_phases.deadlines(deadline)[1]
    assert not c._inverter_recommendation
    reason = c._coordinated_support_diag["last_source_switch"]["dc48"]
    assert reason == {
        "enabled": False,
        "confirmed_at": deadline.isoformat(),
        "reason": "plan_expired_protection",
    }
    await protection(c)
    assert c._coordinated_support_diag["last_source_switch"]["dc48"] == reason


@pytest.mark.parametrize(
    "condition", ["off", "pending_off", "manual", "ambiguous_rail"]
)
async def test_handover_requires_an_eligible_physical_source(
    solar, hass, freezer, condition
):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    c._support_state.update(dc24=True, dc48=True)
    if condition == "ambiguous_rail":
        hass.states.async_set(DCDC, "on")
    envelope = publish(c)
    freezer.move_to(envelope.expires)
    if condition == "off":
        hass.states.async_set(PSU48, "off")
    elif condition == "pending_off":
        c._supply_actor_requests[PSU48] = ActorRequest(False, dt_util.utcnow())
    elif condition == "manual":
        c._support_manual["dc48"] = True
    sources = c.source_phases.handover_sources(dt_util.utcnow())
    assert sources == (
        {"dc48": True} if condition == "ambiguous_rail" else {"dc24": True}
    )
    await protection(c)
    assert (PSU48, True) not in calls
    assert (DCDC, False) not in calls


@pytest.mark.parametrize("successor", [False, True])
async def test_queued_owner_rechecks_publication_at_lock(
    solar, hass, freezer, successor
):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    c._support_state.update(dc24=True, dc48=True)
    envelope = publish(c)
    async with c._switch_lock:
        task = asyncio.create_task(protection(c))
        freezer.move_to(envelope.expires)
        if successor:
            c.live_ac.envelope = replace(envelope, dc_sources=(True, False))
            c.live_ac.envelope = publish(c)
    await task
    if successor:
        assert calls == [(PSU48, False)]
        assert c._coordinated_support_diag["plan_handover"] is None
    else:
        assert calls == []
        assert c._coordinated_support_diag["plan_handover"]["sources"] == [
            "dc24",
            "dc48",
        ]


async def test_grid_protection_overrides_handover(solar, hass, freezer):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    c._support_state.update(dc24=True, dc48=True)
    envelope = publish(c)
    freezer.move_to(envelope.expires)
    hass.states.async_set("binary_sensor.grid", "off")
    await protection(c)
    assert calls == [(DCDC, True), (PSU24, False), (PSU48, False)]
    assert c._coordinated_support_diag["plan_handover"] is None
    assert c._coordinated_support_diag["last_source_switch"]["dc48"]["reason"] == (
        "grid_supply_unavailable"
    )


async def test_voltage_shutdown_is_not_delayed_by_handover(solar, hass, freezer):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    c._support_state.update(dc24=True, dc48=True)
    voltage(c, hass, 50)
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    envelope = publish(c, delay=301)
    await protection(c)
    assert calls == []
    freezer.move_to(envelope.expires)
    fresh(hass)
    voltage(c, hass, 50)
    await protection(c)
    assert calls == [(PSU48, False)]
    assert "dc48" not in c._coordinated_support_diag["plan_handover"]["sources"]


@pytest.mark.parametrize("invalid", ["withdraw", "forecast_evidence", "unload"])
async def test_cancelled_or_invalid_handover_cannot_expire_into_old_permission(
    solar, hass, freezer, invalid
):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    c._support_state.update(dc24=True, dc48=True)
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    envelope = publish(c)
    if invalid == "withdraw":
        c.live_ac.plan_revision += 1
        c.live_ac.envelope = None
    elif invalid == "forecast_evidence":
        c.published_pv_authority_valid = Mock(return_value=False)
    else:
        await c.async_cancel_actuation_tasks()
    deadline = envelope.expires + timedelta(seconds=30)
    freezer.move_to(deadline)
    report_grid(hass)
    async_fire_time_changed_exact(hass, deadline)
    await hass.async_block_till_done(wait_background_tasks=True)
    if invalid == "forecast_evidence":
        assert c._coordinated_support_diag["plan_handover"] is None
        assert c._coordinated_support_diag["reason"] == "pv_forecast_evidence_lost"
    assert calls == []


async def test_late_physical_confirmation_is_eligible_for_same_publication(
    solar, hass, freezer
):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    hass.states.async_set(PSU48, "off")
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    envelope = publish(c)
    deadline = c.source_phases.handover_deadline()

    async def delayed(_call):
        pass

    hass.services.async_register("homeassistant", "turn_on", delayed)
    await c._switch_entity(PSU48, True, actor_owner=SUPPLY_OWNER)
    assert not c.source_phases.handover_tasks
    freezer.tick(timedelta(seconds=1))
    hass.states.async_set(PSU48, "on")
    assert reconcile_supply_feedback(c, PSU48)
    c.source_phases.publish_handover(envelope, 60)
    assert c.source_phases.handover_deadline() == deadline

    freezer.move_to(envelope.expires)
    assert c.source_phases.handover_sources(dt_util.utcnow()) == {"dc48": True}
    await protection(c)
    assert hass.states.is_state(PSU48, "on")


@pytest.mark.parametrize(
    ("source", "withdraw"),
    [(PSU48, False), (PSU48, True), (PSU24, True)],
)
async def test_readback_loss_while_blocking_never_restarts_held_psu(
    solar, hass, freezer, source, withdraw
):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    c._support_state.update(dc24=True, dc48=True)
    c._schedule_replan = Mock()
    hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    envelope = publish(c)
    freezer.move_to(envelope.expires)
    hass.states.async_set(LIMIT, "2300")
    hass.states.async_set(BLOCK, "off")

    async def block(call):
        hass.states.async_set(LIMIT, str(call.data["value"]))
        hass.states.async_set(BLOCK, "on")
        hass.states.async_set(source, "off")
        if source == PSU24:
            hass.states.async_set(DCDC, "on")
        if withdraw:
            c._last_planner_recording = None
            c.live_ac.envelope = None
            c.live_ac.plan_revision += 1
            c.source_phases.cancel_handover()

    hass.services.async_register("number", "set_value", block)
    await protection(c)
    assert (source, True) not in calls
    assert c._coordinated_support_diag["plan_handover"] is None
    assert c._coordinated_support_diag["reason"] == (
        "plan_changed" if withdraw else "plan_handover_ended"
    )


async def test_unload_drains_expiry_task_waiting_for_owner(solar, hass, freezer):
    c, calls, *_ = solar
    c._support_state.update(dc24=True, dc48=True)
    envelope = publish(c)
    deadline = envelope.expires + timedelta(seconds=30)
    async with c._switch_lock:
        freezer.move_to(deadline)
        async_fire_time_changed_exact(hass, deadline)
        await hass.async_block_till_done()
        (expiry_task,) = c.source_phases.handover_tasks
        await c.async_cancel_actuation_tasks()
        assert expiry_task.cancelled()
        assert not c.source_phases.handover_tasks
    assert calls == []


async def test_confirmed_summer_pv_release_is_never_reversed_by_handover(
    solar, hass, freezer
):
    c, calls, *_ = solar
    real_service(c, hass, calls)
    c._support_state.update(dc24=True, dc48=True)
    envelope = publish(c)
    await c.live_ac.run()
    assert calls == [(PSU48, False), (DCDC, True), (PSU24, False)]
    assert hass.states.is_state(PSU48, "off")
    assert hass.states.is_state(PSU24, "off")
    assert float(hass.states.get(LIMIT).state) == 0
    calls.clear()

    freezer.move_to(envelope.expires)
    await protection(c)
    assert not c.source_phases.handover_sources(dt_util.utcnow())
    deadline = envelope.expires + timedelta(seconds=30)
    freezer.move_to(deadline)
    fresh(hass)
    async_fire_time_changed_exact(hass, deadline)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == []
    assert c._coordinated_support_diag["plan_handover"] is None
    assert not c.live_ac.pv_source_permission(envelope.config)
    assert not c._inverter_recommendation
