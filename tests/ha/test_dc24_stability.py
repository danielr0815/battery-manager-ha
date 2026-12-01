"""Live admission and unconditional priority of existing 24 V protection."""

from datetime import timedelta
from unittest.mock import Mock

import pytest
from homeassistant.core import callback
from homeassistant.helpers import entity_registry
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import DCDC, LIMIT, PSU24, PSU48, execute
from test_coordinated_actuation import rig as rig

from custom_components.battery_manager.const import (
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC48_SWITCH,
)
from custom_components.battery_manager.coordinated_supply import (
    SupplyRequest,
    execute_coordinated_support,
)
from custom_components.battery_manager.dc24_stability import (
    AC_IN,
    AC_OUT,
    BATTERY_ENTITY,
    ESS_MODE,
    ESS_OVERRIDE,
    ESS_SETPOINT,
    HOLD_REASON,
    IMPORT_ENTITY,
    MIN_RUN,
    PSU48_FEEDBACK,
    PV_ENTITY,
    PV_REASON,
    RAIL_UPPER_W,
    EvidenceWindow,
    economic_block,
)
from custom_components.battery_manager.load_actuation import ActorRequest

PV, BATTERY, IMPORT = "sensor.stability_pv", "sensor.stability_battery", "sensor.import"
GRID, SOC = "binary_sensor.stability_grid", "sensor.stability_soc"


def configure(c, hass, *, psu, soc=64, grid=True):
    c.raw_config.update(
        {
            PV_ENTITY: PV,
            BATTERY_ENTITY: BATTERY,
            IMPORT_ENTITY: IMPORT,
            RAIL_UPPER_W: 100,
            CONF_SOC_ENTITY: SOC,
            CONF_RESERVE_MODE: "active",
            CONF_RESERVE_GRID_ENTITY: GRID,
            CONF_RESERVE_TRANSFER_VERIFIED: True,
        }
    )
    hass.states.async_set(PSU24, "on" if psu else "off")
    hass.states.async_set(DCDC, "off" if psu else "on")
    hass.states.async_set(GRID, "on" if grid else "off")
    hass.states.async_set(SOC, str(soc))
    c._support_state["dc24"] = psu
    c.dc24_stability.observe()


def powers(hass, *, pv=200, battery=150, imported=0):
    for entity, value in ((PV, pv), (BATTERY, battery), (IMPORT, imported)):
        hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})


def tick(freezer, seconds):
    freezer.tick(timedelta(seconds=seconds))


async def propose(c, enabled, reason, market_target=None):
    now = dt_util.utcnow()
    request = SupplyRequest(
        (enabled, False),
        False,
        c.live_ac.plan_revision,
        c._support_handover_revision,
        now + timedelta(minutes=5),
        dc24_reason=reason,
        market_dc24_target=market_target,
    )
    await execute_coordinated_support(
        c,
        {"dc24": enabled, "dc48": False},
        False,
        c.build_system_config(),
        now,
        request=request,
    )


def test_continuous_window_boundaries_and_discontinuity():
    window = EvidenceWindow()
    window.observe(0, 60)
    window.observe(60, 120)
    assert not window.ready(120)
    window.observe(121, 500)
    assert not window.ready(420)
    assert window.ready(421)
    window.observe(421, 480)
    window.observe(410, 550)
    assert not window.ready(421)
    window.observe(422, None)
    assert not window.ready(800)
    established = EvidenceWindow(0, 1800)
    assert economic_block(1799, 0, PV_REASON, established) == "minimum_runtime"
    assert economic_block(1800, 0, PV_REASON, established) is None


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("psu", [False, True])
async def test_live_window_blocks_then_admits_the_planned_transfer(
    rig, hass, freezer, psu
):
    c, calls, _, _ = rig
    configure(c, hass, psu=psu)
    c._get_soc = lambda _: 64
    tick(freezer, MIN_RUN)
    reason = PV_REASON if psu else HOLD_REASON
    candidate = not psu

    def observe(**kwargs):
        hass.states.async_set(GRID, "on")
        powers(hass, **kwargs)
        c.dc24_stability.observe()

    observe(battery=80 if psu else 60)
    await propose(c, candidate, reason)
    assert not any(actor in (PSU24, DCDC) for actor, _ in calls)
    assert c._coordinated_support_diag["dc24_stability"] in (
        "battery_margin",
        "live_window",
    )
    observe(battery=180 if psu else -75)
    for _ in range(5):
        tick(freezer, 60)
        observe(battery=180 if psu else -75)
    await propose(c, candidate, reason)
    assert [a for a in calls if a[0] in (PSU24, DCDC)] == (
        [(DCDC, True), (PSU24, False)] if psu else [(PSU24, True), (DCDC, False)]
    )
    assert c._support_state["dc24"] is candidate


@pytest.mark.freeze_time(real_asyncio=True)
async def test_overlap_losing_live_pv_keeps_the_previous_source(
    rig, hass, freezer, monkeypatch
):
    c, calls, _, _ = rig
    configure(c, hass, psu=True)
    c._get_soc = lambda _: 64
    tick(freezer, MIN_RUN)
    for index in range(6):
        if index:
            tick(freezer, 60)
        powers(hass)
        c.dc24_stability.observe()
    hass.states.async_set(GRID, "on")
    previous_switch = c._switch_entity.side_effect

    async def switch_and_drop_live_pv(entity, on, **kwargs):
        result = await previous_switch(entity, on, **kwargs)
        if entity == DCDC:
            powers(hass, pv=0)
        return result

    c._switch_entity.side_effect = switch_and_drop_live_pv
    c._schedule_replan = lambda: None
    await propose(c, False, PV_REASON)
    assert (DCDC, True) in calls
    assert (PSU24, False) not in calls
    assert c._coordinated_support_diag["dc24_stability"] == "overlap_evidence_lost"


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("grid", [False, True])
async def test_protection_ignores_the_live_window_and_minimum_run(
    rig, hass, freezer, grid
):
    c, calls, dead, _ = rig
    configure(c, hass, psu=not grid, soc=9 if grid else 64, grid=grid)
    c._get_soc = lambda _: 9 if grid else 64
    tick(freezer, 1)
    assert c.dc24_stability.enabled
    await execute(c, dc24=not grid)
    expected = (
        [(PSU24, True), (DCDC, False)] if grid else [(DCDC, True), (PSU24, False)]
    )
    assert [a for a in calls if a[0] in (PSU24, DCDC)] == expected


@pytest.mark.freeze_time(real_asyncio=True)
async def test_reload_uses_original_deadline_after_matching_report(rig, hass, freezer):
    c, *_ = rig
    configure(c, hass, psu=True)
    original = c.dc24_stability.export()
    tick(freezer, 120)
    c.dc24_stability.reset()
    c.dc24_stability.restore(original)
    assert c.dc24_stability.completed is None
    c.dc24_stability.observe()
    assert c.dc24_stability.export() == original
    c.dc24_stability.reset()
    c.dc24_stability.restore(original)
    hass.states.async_set(PSU24, "off")
    hass.states.async_set(DCDC, "on")
    c.dc24_stability.observe()
    assert c.dc24_stability.completed == (False, dt_util.utcnow().timestamp())


@pytest.mark.freeze_time(real_asyncio=True)
async def test_measurement_listener_observes_reports_and_unloads(rig, hass, freezer):
    c, *_ = rig
    configure(c, hass, psu=True)
    c._schedule_replan = Mock()
    stability = c.dc24_stability
    stability.start()
    stability.start()
    assert len(stability.listeners) == 2
    powers(hass)
    await hass.async_block_till_done()
    assert stability.pv.since is not None
    tick(freezer, 1)
    powers(hass)
    await hass.async_block_till_done()
    assert stability.pv.valid_until == dt_util.utcnow().timestamp() + 60
    powers(hass, imported=100)
    await hass.async_block_till_done()
    assert stability.pv.since is None
    stability.stop()
    assert not stability.listeners


@pytest.mark.freeze_time(real_asyncio=True)
async def test_live_dropout_latches_for_the_inflight_plan(rig, hass, freezer):
    c, *_ = rig
    configure(c, hass, psu=True)
    c._schedule_replan = Mock()
    stability = c.dc24_stability
    stability.start()
    tick(freezer, MIN_RUN)
    for index in range(6):
        if index:
            tick(freezer, 60)
        powers(hass)
        await hass.async_block_till_done()
    assert stability.block(False, PV_REASON, 1) is None
    hass.states.async_set(DCDC, "on")
    powers(hass, pv=0)
    powers(hass)
    await hass.async_block_till_done()
    assert stability.admitted is None
    assert stability.block(False, PV_REASON, 1) == "source_unconfirmed"
    assert c._schedule_replan.called
    stability.stop()


@pytest.mark.parametrize(
    ("reading", "unit", "flags", "expected"),
    [
        ("0", "W", {}, 0),
        ("0.3", "kW", {}, 300),
        ("100", "W", {"assumed_state": True}, None),
        ("100", "W", {"restored": True}, None),
        ("100", "Wh", {}, None),
        ("unavailable", "W", {}, None),
        ("inf", "W", {}, None),
    ],
)
async def test_only_qualified_power_enters_the_window(
    rig, hass, reading, unit, flags, expected
):
    c, *_ = rig
    configure(c, hass, psu=True)
    hass.states.async_set(BATTERY, reading, {"unit_of_measurement": unit, **flags})
    result = c.dc24_stability._power(BATTERY_ENTITY, dt_util.utcnow().timestamp())
    assert (result[0] if result else None) == expected


async def test_unrelated_global_48v_reason_cannot_bypass_dc24_gate(rig, hass):
    c, calls, _, _ = rig
    configure(c, hass, psu=True)
    c._get_soc = lambda _: 64
    await propose(c, False, "dc_support_protection")
    assert c._coordinated_support_diag["dc24_stability"] == "minimum_runtime"
    assert not any(actor in (PSU24, DCDC) for actor, _ in calls)


@pytest.mark.freeze_time(real_asyncio=True)
async def test_market_requires_own_24v_proof_and_minimum_runtime(rig, hass, freezer):
    c, calls, _, _ = rig
    configure(c, hass, psu=True)
    c._get_soc = lambda _: 64
    await propose(c, False, "dc_market_supply", market_target=False)
    assert c._coordinated_support_diag["dc24_stability"] == "minimum_runtime"
    tick(freezer, MIN_RUN)
    hass.states.async_set(GRID, "on")
    await propose(c, False, "dc_market_supply")
    assert c._coordinated_support_diag["dc24_stability"] == "missing_measurement"
    await propose(c, False, "dc_market_supply", market_target=False)
    assert [(actor, on) for actor, on in calls if actor in (DCDC, PSU24)] == [
        (DCDC, True),
        (PSU24, False),
    ]


async def test_restart_in_overlap_safely_restores_the_original_source(rig, hass):
    c, calls, _, _ = rig
    configure(c, hass, psu=True)
    c._get_soc = lambda _: 64
    stability = c.dc24_stability
    previous = stability.export()
    stability.reset()
    stability.restore(previous)
    hass.states.async_set(DCDC, "on")
    assert stability.export() == previous
    await propose(c, False, PV_REASON)
    assert (DCDC, False) in calls
    assert (PSU24, False) not in calls


async def test_unconfirmed_rail_keeps_the_inverter_blocked(rig, hass):
    c, calls, _, _ = rig
    configure(c, hass, psu=False)
    c.dc24_stability.reset()
    c._get_soc = lambda _: 64
    hass.states.async_set(DCDC, "unavailable")
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 0)]
    assert not c.data["inverter_recommendation"]
    assert c._coordinated_support_diag["dc24_stability"] == "source_unconfirmed"


@pytest.mark.freeze_time(real_asyncio=True)
async def test_overlapping_reports_do_not_hide_a_temporary_margin_loss(
    rig, hass, freezer
):
    c, *_ = rig
    configure(c, hass, psu=True)
    c._schedule_replan = Mock()
    stability = c.dc24_stability
    stability.start()
    tick(freezer, MIN_RUN)
    for index in range(6):
        if index:
            tick(freezer, 60)
        powers(hass, battery=300, imported=200)
    assert stability.block(False, PV_REASON, 1) is None
    hass.states.async_set(DCDC, "on")

    @callback
    def publish_both(_event):
        hass.states.async_set(IMPORT, "300", {"unit_of_measurement": "W"})
        hass.states.async_set(BATTERY, "400", {"unit_of_measurement": "W"})

    hass.bus.async_listen_once("test_meter_burst", publish_both)
    hass.bus.async_fire("test_meter_burst")
    await hass.async_block_till_done()
    assert stability.admitted is None
    stability.stop()


@pytest.mark.freeze_time(real_asyncio=True)
async def test_overlap_freezes_an_unproven_reserve_release(rig, hass, freezer):
    c, *_ = rig
    configure(c, hass, psu=False)
    stability = c.dc24_stability
    assert not stability.overlap(HOLD_REASON)
    powers(hass, battery=10)
    assert not stability.overlap(HOLD_REASON)
    hass.states.async_set(PSU24, "on")
    powers(hass, battery=170)
    assert not stability.overlap(HOLD_REASON)
    powers(hass, battery=10)
    assert stability.overlap(HOLD_REASON)
    tick(freezer, 61)
    powers(hass, battery=10)
    assert not stability.overlap(HOLD_REASON)
    assert stability.qualification == "measurement_gap"


async def test_disabled_and_manual_states_do_not_offer_an_economic_window(rig, hass):
    c, *_ = rig
    stability = c.dc24_stability
    assert stability.export() == {}
    stability.restore(None)
    stability.observe()
    configure(c, hass, psu=True)
    c._support_manual["dc24"] = True
    assert stability.block(False, PV_REASON, 1) == "source_unconfirmed"


IN, OUT = "sensor.ess_input", "sensor.ess_output"
TARGET, OVERRIDE = "number.ess_target", "sensor.ess_override"
STATUS48 = "binary_sensor.psu48_status"
KNX48 = "2/1/2@1.1.14"


def ess_config(c, hass, *, feedback=STATUS48):
    configure(c, hass, psu=True)
    c.raw_config.update(
        {
            ESS_MODE: True,
            AC_IN: IN,
            AC_OUT: OUT,
            ESS_SETPOINT: TARGET,
            ESS_OVERRIDE: OVERRIDE,
            PSU48_FEEDBACK: feedback,
        }
    )
    hass.states.async_set(STATUS48, "off")


def ess_power(hass, *, ac_in=-250, ac_out=-500, target=0, override=0, grid=9):
    powers(hass, pv=500, battery=260, imported=grid)
    for entity, value in (
        (IN, ac_in),
        (OUT, ac_out),
        (TARGET, target),
        (OVERRIDE, override),
    ):
        hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})


@pytest.mark.parametrize(
    ("inputs", "reason"),
    [
        ({}, "qualified"),
        ({"ac_in": 15, "grid": 0}, "ess_solar_path_unproven"),
        ({"ac_out": 0}, "ess_solar_path_unproven"),
        ({"ac_out": -150}, "ess_solar_path_unproven"),
        ({"target": 150}, "ess_import_target"),
        ({"override": 150}, "ess_import_target"),
        ({"ac_in": "unavailable"}, "ess_measurement_missing"),
        ({"grid": 180}, "battery_margin"),
    ],
)
async def test_ess_evidence_requires_a_solar_charge_path(rig, hass, inputs, reason):
    c, *_ = rig
    ess_config(c, hass)
    ess_power(hass, **inputs)
    stability = c.dc24_stability
    valid = stability.pv_valid_until(dt_util.utcnow().timestamp())
    assert stability.qualification == reason
    assert (valid is not None) == (reason == "qualified")


async def test_victron_target_units_and_ess_topology_without_alternate_psu(rig, hass):
    c, *_ = rig
    ess_config(c, hass)
    c.raw_config[CONF_SUPPORT_DC48_SWITCH] = None
    c.raw_config[ESS_OVERRIDE] = None
    reg = entity_registry.async_get(hass).async_get_or_create(
        "number", "victron", "ess_setpoint", suggested_object_id="ess_target"
    )
    c.raw_config[ESS_SETPOINT] = reg.entity_id
    ess_power(hass)
    hass.states.async_set(reg.entity_id, "0")
    stability = c.dc24_stability
    assert stability.pv_valid_until(dt_util.utcnow().timestamp()) is not None
    c.raw_config[AC_IN] = c.raw_config[AC_OUT]
    assert stability.pv_valid_until(dt_util.utcnow().timestamp()) is None
    assert stability.qualification == "ess_measurement_binding"


@pytest.mark.freeze_time(real_asyncio=True)
async def test_ess_explicit_but_incomplete_configuration_fails_closed(
    rig, hass, freezer
):
    c, calls, _, _ = rig
    ess_config(c, hass)
    c.raw_config.update(
        {AC_IN: None, AC_OUT: None, ESS_SETPOINT: None, RAIL_UPPER_W: None}
    )
    c._get_soc = lambda _: 64
    c.dc24_stability.start()
    tick(freezer, MIN_RUN)
    hass.states.async_set(GRID, "on")
    await propose(c, False, PV_REASON)
    assert c._coordinated_support_diag["dc24_stability"] == "missing_measurement"
    assert not any(actor in (PSU24, DCDC) for actor, _ in calls)
    hass.states.async_set(GRID, "off")
    await execute(c, dc24=True)
    assert [(actor, on) for actor, on in calls if actor in (PSU24, DCDC)] == [
        (DCDC, True),
        (PSU24, False),
    ]
    c.dc24_stability.stop()


@pytest.mark.freeze_time(real_asyncio=True)
async def test_ess_independent_48v_witness_must_follow_actor_and_command(
    rig, hass, freezer
):
    c, *_ = rig
    ess_config(c, hass)
    stability = c.dc24_stability

    def now():
        return dt_util.utcnow().timestamp()

    assert stability._psu48_off_until(now()) is not None
    tick(freezer, 1)
    hass.states.async_set(PSU48, "on")
    tick(freezer, 1)
    hass.states.async_set(PSU48, "off")
    assert stability._psu48_off_until(now()) is None
    hass.states.async_set(STATUS48, "off", {"restored": True})
    assert stability._psu48_off_until(now()) is None
    hass.states.async_set(STATUS48, "off")
    assert stability._psu48_off_until(now()) is not None
    tick(freezer, 1)
    c._supply_actor_requests[PSU48] = ActorRequest(False, dt_util.utcnow(), "pending")
    assert stability._psu48_off_until(now()) is None
    c._supply_actor_requests[PSU48].state = "confirmed"
    assert stability._psu48_off_until(now()) is None
    hass.states.async_set(STATUS48, "off")
    assert stability._psu48_off_until(now()) is not None
    tick(freezer, 901)
    assert stability._psu48_off_until(now()) is None


@pytest.mark.freeze_time(real_asyncio=True)
async def test_ess_knx_true_off_qualifies_and_on_revokes_inflight_admission(
    rig, hass, freezer
):
    c, *_ = rig
    ess_config(c, hass, feedback=KNX48)
    c._schedule_replan = Mock()
    stability = c.dc24_stability
    stability.start()
    tick(freezer, MIN_RUN)
    ess_power(hass)

    def telegram(payload, **changes):
        data = {
            "direction": "Incoming",
            "telegramtype": "GroupValueWrite",
            "source": "1.1.14",
            "destination": "2/1/2",
            "payload": payload,
        }
        async_dispatcher_send(hass, "knx_telegram", object(), data | changes)

    for changes in (
        {"source": "1.1.15"},
        {"direction": "Outgoing"},
        {"destination": "2/0/2"},
        {"telegramtype": "GroupValueRead"},
    ):
        telegram(0, **changes)
        assert stability.knx48 is None
    telegram(0)
    assert stability.pv_valid_until(dt_util.utcnow().timestamp()) is not None
    for _ in range(5):
        tick(freezer, 60)
        ess_power(hass)
    assert stability.block(False, PV_REASON, 1) is None
    hass.states.async_set(DCDC, "on")
    telegram(1)
    assert stability.admitted is None
    assert stability.qualification == "ess_48v_off_unproven"
    hass.states.async_set(PSU48, "unavailable")
    assert stability.knx48 is None
    stability.stop()
