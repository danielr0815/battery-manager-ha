"""Startup protection owns sources before the first planner publication."""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_plan_handover import real_service, report_grid, voltage
from test_reserve_policy import configure, update

from custom_components.battery_manager.const import CONF_SUPPORT_DC24_RECOVERY_SOC
from custom_components.battery_manager.dc24_stability import (
    BATTERY_ENTITY,
    IMPORT_ENTITY,
    PV_ENTITY,
    RAIL_UPPER_W,
)
from custom_components.battery_manager.live_ac import LiveACEnvelope
from custom_components.battery_manager.voltage_gate import (
    MEASUREMENT_MAX_AGE_SECONDS,
    OFF_DWELL_SECONDS,
)

SOC = "sensor.test_soc"
GRID = "binary_sensor.grid"


@pytest.fixture
def startup(rig, hass, freezer):
    freezer.move_to("2026-09-27T12:00:00+00:00")
    c, calls, *_ = rig
    c.async_request_refresh = AsyncMock()
    configure(c, hass, 11, sun=10)
    c.raw_config.update(
        {
            CONF_SUPPORT_DC24_RECOVERY_SOC: 12,
            "native48_base_w": 35,
            "dc_base_load_w": 80,
        }
    )
    c._reserve_runtime.policy_version = 2
    real_service(c, hass, calls)
    voltage(c, hass)
    for actor, state in ((PSU24, "on"), (DCDC, "off"), (PSU48, "on")):
        hass.states.async_set(actor, state)
    c._support_state.update(dc24=True, dc48=True)
    return c, calls


@pytest.fixture
def hold_ac_block(startup, hass):
    _, calls = startup
    requested_block = asyncio.Event()
    confirm_block = asyncio.Event()

    async def set_limit(call):
        target = call.data["value"]
        calls.append((LIMIT, target))
        requested_block.set()
        await confirm_block.wait()
        hass.states.async_set(LIMIT, str(target))
        hass.states.async_set(BLOCK, "on" if target == 0 else "off")

    hass.services.async_register("number", "set_value", set_limit)
    return requested_block, confirm_block


async def protect(c):
    await c._async_planning_protection()
    assert c._switch_task is not None
    await c._switch_task


async def test_protection_preserves_running_sources_until_real_first_plan(
    startup, hass
):
    c, calls = startup
    last_switch = dt_util.now() - timedelta(minutes=5)
    c._last_support_switch = last_switch
    for _ in range(2):
        await protect(c)
        assert c._last_planner_recording_revision is None
        assert c._coordinated_support_diag["startup_waiting_sources"] == ["dc48"]
        assert c.source_phases.last_switch == {}
        assert c._last_support_switch == last_switch
        assert not c._inverter_recommendation
        assert hass.states.is_state(PSU48, "on")
    assert calls == [(LIMIT, 0)]

    await update(c)
    assert c._last_planner_recording_revision == c.live_ac.plan_revision
    assert c.live_ac.envelope is not None
    assert c.live_ac.envelope.dc_sources[1] is False
    assert calls == [(LIMIT, 0), (PSU48, False)]
    assert c.source_phases.diagnostic(dt_util.utcnow())["dc48"]["enabled"] is False
    assert hass.states.is_state(BLOCK, "on")


@pytest.mark.parametrize("state", ["unknown", "off"])
async def test_startup_never_turns_stale_stored_on_into_a_write(startup, hass, state):
    c, calls = startup
    hass.states.async_set(PSU48, state)
    await protect(c)
    assert c._coordinated_support_diag["startup_waiting_sources"] == ["dc48"]
    assert calls == [(LIMIT, 0)]
    # A late ON report is fresh physical evidence for evaluating voltage.
    hass.states.async_set(PSU48, "on")
    await protect(c)
    assert calls == [(LIMIT, 0)]
    assert c.source_phases.last_switch == {}


async def test_waiting_48v_does_not_prevent_battery_rail_rescue(startup, hass):
    c, calls = startup
    for actor, state in ((PSU24, "off"), (DCDC, "off"), (PSU48, "unknown")):
        hass.states.async_set(actor, state)
    await protect(c)
    assert (DCDC, True) in calls
    assert c._coordinated_support_diag["startup_waiting_sources"] == ["dc24", "dc48"]
    assert calls == [(DCDC, True), (LIMIT, 0)]
    assert hass.states.is_state(DCDC, "on")


async def test_low_soc_authorizes_both_grid_sources_before_first_plan(startup, hass):
    c, calls = startup
    hass.states.async_set(SOC, "5")
    for actor, state in ((PSU24, "off"), (DCDC, "on"), (PSU48, "off")):
        hass.states.async_set(actor, state)
    await protect(c)
    assert calls == [(LIMIT, 0), (PSU24, True), (DCDC, False), (PSU48, True)]
    assert c.source_phases.export()["sources"] == {}


@pytest.mark.parametrize("grid", ["off", "unknown"])
async def test_grid_fallback_retains_priority_and_respects_manual_psu(
    startup, hass, grid
):
    c, calls = startup
    c._support_manual["dc48"] = True
    hass.states.async_set(GRID, grid)
    await protect(c)
    assert calls == [(DCDC, True), (PSU24, False), (LIMIT, 0)]
    assert hass.states.is_state(PSU48, "on")
    assert c._coordinated_support_diag["reason"] == "grid_supply_unavailable"
    assert c.source_phases.export()["sources"] == {}


async def test_voltage_cutoff_keeps_its_dwell_and_creates_no_economic_phase(
    startup, hass, freezer
):
    c, calls = startup
    voltage(c, hass, 50)
    await protect(c)
    assert (
        c._coordinated_support_diag["voltage_gate"]["reason"] == "waiting_off_voltage"
    )
    freezer.tick(timedelta(seconds=OFF_DWELL_SECONDS - 1))
    report_grid(hass)
    hass.states.async_set(SOC, "11", force_update=True)
    voltage(c, hass, 50)
    await protect(c)
    assert calls == [(LIMIT, 0)]
    freezer.tick(timedelta(seconds=1))
    await protect(c)
    assert calls == [(LIMIT, 0), (PSU48, False)]
    assert c.source_phases.last_switch["dc48"]["reason"] == "above_off_voltage"
    assert c.source_phases.diagnostic(dt_util.utcnow()) == {}


async def test_first_publication_supersedes_a_protection_request_queued_on_lock(
    startup, hass
):
    c, calls = startup
    async with c._switch_lock:
        await c._coordinated_data_loss(11, dt_util.now())
        c.live_ac.plan_revision += 1
        c.live_ac.envelope = LiveACEnvelope(
            c.build_system_config(),
            dt_util.utcnow() + timedelta(seconds=30),
            0,
            False,
            dc_sources=(True, False),
        )
        c._last_planner_recording_revision = c.live_ac.plan_revision
    await c._switch_task
    assert calls == [(LIMIT, 0), (PSU48, False)]
    assert c._coordinated_support_diag["startup_waiting_sources"] == []
    assert hass.states.is_state(BLOCK, "on")


async def test_real_first_publication_runs_after_inflight_startup_ac_block(
    startup, hass, hold_ac_block
):
    c, calls = startup
    requested_block, confirm_block = hold_ac_block
    await c._async_planning_protection()
    startup_task = c._switch_task
    await requested_block.wait()
    try:
        c.data = await c._async_update_data()
        assert c._last_planner_recording_revision == c.live_ac.plan_revision
        assert c.live_ac.envelope is not None
        assert c.live_ac.envelope.dc_sources[1] is False
        assert c._switch_task is startup_task
        assert calls == [(LIMIT, 0)]
    finally:
        confirm_block.set()
    await startup_task
    assert calls == [(LIMIT, 0), (PSU48, False)]
    assert hass.states.is_state(BLOCK, "on")


@pytest.mark.parametrize("grid_lost", [False, True])
async def test_protection_reevaluates_after_inflight_startup_ac_block(
    startup, hass, hold_ac_block, grid_lost
):
    c, calls = startup
    requested_block, confirm_block = hold_ac_block
    if not grid_lost:
        for actor, state in ((PSU24, "off"), (DCDC, "on"), (PSU48, "off")):
            hass.states.async_set(actor, state)
    await c._async_planning_protection()
    startup_task = c._switch_task
    await requested_block.wait()
    try:
        if grid_lost:
            hass.states.async_set(GRID, "off")
        else:
            hass.states.async_set(SOC, "5")
        await c._async_planning_protection()
        assert c._switch_task is startup_task
        assert calls == [(LIMIT, 0)]
    finally:
        confirm_block.set()
    await startup_task
    if grid_lost:
        assert calls == [(LIMIT, 0), (DCDC, True), (PSU24, False), (PSU48, False)]
    else:
        assert calls == [(LIMIT, 0), (PSU24, True), (DCDC, False), (PSU48, True)]
    assert hass.states.is_state(BLOCK, "on")


async def test_recovered_soc_revokes_cold_parallel_takeover_before_overlap(
    startup, hass, hold_ac_block
):
    c, calls = startup
    requested_block, confirm_block = hold_ac_block
    c.raw_config.update(
        {
            PV_ENTITY: "sensor.rail_pv",
            BATTERY_ENTITY: "sensor.rail_battery",
            IMPORT_ENTITY: "sensor.rail_import",
            RAIL_UPPER_W: 100,
        }
    )
    hass.states.async_set(DCDC, "on")
    hass.states.async_set(SOC, "unknown")
    await c._coordinated_data_loss(None, dt_util.now())
    startup_task = c._switch_task
    await requested_block.wait()
    try:
        assert c._coordinated_support_diag["dc24_stability"] == "protection_immediate"
        hass.states.async_set(SOC, "80")
    finally:
        confirm_block.set()
    await startup_task
    assert calls == [(LIMIT, 0)]
    assert c._coordinated_support_diag["reason"] == "soc_protection_recovered"
    assert hass.states.is_state(DCDC, "on")


async def test_voltage_cutoff_revoked_during_ac_block_keeps_switch_interval(
    startup, hass, freezer, hold_ac_block
):
    c, calls = startup
    requested_block, confirm_block = hold_ac_block
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")
    voltage(c, hass, 50)
    await protect(c)
    freezer.tick(timedelta(seconds=OFF_DWELL_SECONDS))
    report_grid(hass)
    hass.states.async_set(SOC, "11", force_update=True)
    voltage(c, hass, 50)
    hass.states.async_set(LIMIT, "2300")
    hass.states.async_set(BLOCK, "off")
    await c._async_planning_protection()
    startup_task = c._switch_task
    await requested_block.wait()
    try:
        voltage(c, hass)
    finally:
        confirm_block.set()
    await startup_task
    assert calls == [(LIMIT, 0)]
    assert c._coordinated_support_diag["reason"] == "voltage_gate_changed"
    assert c._last_support_switch is None
    assert c.source_phases.last_switch == {}


async def test_protection_keeps_existing_phase_deadline(startup):
    c, calls = startup
    c.source_phases.restore(
        {
            "schema_version": 1,
            "sources": {
                "dc48": {
                    "enabled": True,
                    "confirmed_at": (
                        dt_util.utcnow() - timedelta(minutes=5)
                    ).isoformat(),
                    "binding": [PSU48, None],
                }
            },
        },
        dt_util.utcnow(),
    )
    phases = c.source_phases.diagnostic(dt_util.utcnow())
    assert phases["dc48"]["economic_until"] is not None
    await protect(c)
    assert c.source_phases.diagnostic(dt_util.utcnow()) == phases
    assert calls == [(LIMIT, 0)]


async def test_plan_revocation_does_not_restore_initial_protection(startup):
    c, calls = startup
    c._last_planner_recording_revision = c.live_ac.plan_revision
    c.live_ac.plan_revision += 1
    await protect(c)
    assert c._coordinated_support_diag["startup_waiting_sources"] == []
    assert c._coordinated_support_diag["reason"] == "plan_changed"
    assert calls == [(LIMIT, 0)]


async def test_voltage_gate_protects_48v_when_soc_report_is_too_old(
    startup, hass, freezer
):
    c, calls = startup
    hass.states.async_set(PSU48, "off")
    freezer.tick(timedelta(seconds=MEASUREMENT_MAX_AGE_SECONDS + 1))
    report_grid(hass)
    await protect(c)
    assert (
        c._coordinated_support_diag["voltage_gate"]["reason"] == "protection_readiness"
    )
    assert calls == [(LIMIT, 0), (PSU48, True)]
