"""Live admission and unconditional priority of existing 24 V protection."""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from types import MappingProxyType
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import callback
from homeassistant.helpers import entity_registry
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48, execute
from test_coordinated_actuation import rig as rig

from custom_components.battery_manager.const import (
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_POWER_W,
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.coordinated_supply import (
    SupplyRequest,
    execute_coordinated_support,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.core.model import HourSlot, PlanInputs
from custom_components.battery_manager.core.optimize import plan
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
OVERLAP_SECONDS = 7
KNX_RAIL_GROUPS = {PSU24: "2/1/31", DCDC: "2/1/32"}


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
async def test_market_does_not_replace_pv_proof_for_both_power_supplies(
    rig, hass, freezer
):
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
    assert c._coordinated_support_diag["dc24_stability"] == "missing_measurement"
    assert not any(actor in (DCDC, PSU24) for actor, _ in calls)
    assert hass.states.is_state(PSU24, "on")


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


@pytest.fixture
def cold_parallel_rail(rig, hass):
    c, calls, dead, _ = rig
    configure(c, hass, psu=False)
    c.dc24_stability.reset()
    c.raw_config.update(
        {
            "support_dc24_feedback": f"{KNX_RAIL_GROUPS[PSU24]}@1.1.14",
            "support_dcdc_feedback": f"{KNX_RAIL_GROUPS[DCDC]}@1.1.14",
            CONF_SUPPORT_SWITCH_DELAY_S: OVERLAP_SECONDS,
        }
    )
    c.raw_config.pop(CONF_SUPPORT_DC48_SWITCH)
    c._schedule_replan = Mock()
    c.async_request_refresh = AsyncMock()
    c._switch_entity = BatteryManagerCoordinator._switch_entity.__get__(c)
    c.rail_feedback.start()
    hass.states.async_set(PSU24, "on")

    async def switch(call):
        actor = call.data["entity_id"]
        on = call.service == "turn_on"
        calls.append((actor, on))
        # HA's state reflects the command immediately. The KNX witness does not.
        hass.states.async_set(actor, "on" if on else "off")

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("homeassistant", service, switch)
    hass.services.async_register("switch", "turn_off", switch)

    def report(actor, on, *, source="1.1.14"):
        async_dispatcher_send(
            hass,
            "knx_telegram",
            None,
            {
                "direction": "Incoming",
                "source": source,
                "destination": KNX_RAIL_GROUPS[actor],
                "telegramtype": "GroupValueResponse",
                "payload": int(on),
            },
        )

    return c, calls, dead, report


def publish_rail_plan(c, *, grid_target=True):
    now = dt_util.utcnow()
    inputs = PlanInputs(
        now,
        c._get_soc(now),
        tuple(
            HourSlot(
                index,
                now + timedelta(hours=index),
                1,
                (now.hour + index) % 24,
                0 if grid_target else 500,
                0,
                100,
            )
            for index in range(2)
        ),
    )
    config = c.build_system_config()
    result = plan(config, inputs)
    assert result.support_dc24_now is grid_target
    c._last_planner_recording = (config, inputs, result)
    c._published_support_handover_revision = c._support_handover_revision
    c.live_ac.set_plan(config, inputs, result)
    c._last_planner_recording_revision = c.live_ac.plan_revision


async def apply_rail_plan(c):
    config, _, result = c._last_planner_recording
    await c._apply_coordinated_support(result, config, dt_util.utcnow())
    await c._switch_task


@pytest.mark.freeze_time(real_asyncio=True)
async def test_cold_parallel_grid_plan_waits_for_new_overlap_and_delayed_off(
    cold_parallel_rail, hass, freezer
):
    """BM-ENER-344: act on published authority and book only a confirmed path."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    tick(freezer, 60)
    hass.states.async_set(GRID, "on")
    assert c.dc24_stability.export() == {}
    publish_rail_plan(c)
    off_domains = []

    @callback
    def observe_dispatch(event):
        if (
            event.data["service"] == "turn_off"
            and event.data["service_data"]["entity_id"] == DCDC
        ):
            off_domains.append(event.data["domain"])

    hass.bus.async_listen(EVENT_CALL_SERVICE, observe_dispatch)

    async def overlap(seconds):
        assert calls == [(LIMIT, 0)]
        assert hass.states.is_state(BLOCK, "on")
        tick(freezer, seconds)
        hass.states.async_set(BLOCK, "on")
        hass.states.async_set(LIMIT, "0.0")

    real_book = c._store.async_book_rail_off

    async def unchanged_permission(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        tick(freezer, 1)
        hass.states.async_set(BLOCK, "on")
        hass.states.async_set(LIMIT, "0.0")
        # A fresh qualified publication with an unrelated attribute does not
        # interrupt the confirmed inverter block, even at the dispatch edge.
        hass.states.async_set(BLOCK, "on", {"friendly_name": "Inverter block"})
        return durable

    with (
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ) as delay,
        patch.object(c._store, "async_book_rail_off", side_effect=unchanged_permission),
    ):
        await apply_rail_plan(c)
        assert calls == [(LIMIT, 0), (DCDC, False)]
        assert off_domains == ["switch"]
        delay.assert_awaited_once_with(OVERLAP_SECONDS)
        assert hass.states.is_state(DCDC, "off")
        assert not c.support_active("dc24")
        assert c.dc24_stability.export() == {}
        assert c._coordinated_support_diag["reason"] == "awaiting_confirmation"

        # Replanning and reports from an unrelated device cannot confirm OFF.
        publish_rail_plan(c)
        tick(freezer, 1)
        report(DCDC, False, source="1.1.99")
        await apply_rail_plan(c)
        assert not c.support_active("dc24")
        assert c.dc24_stability.export() == {}
        assert calls == [(LIMIT, 0), (DCDC, False)]

        tick(freezer, 2)
        confirmed_at = dt_util.utcnow()
        report(DCDC, False)
        await apply_rail_plan(c)
        assert c.support_active("dc24")
        assert c.dc24_stability.completed == (True, confirmed_at.timestamp())
        await c.async_flush_persistent_state()
        saved = await c._store.async_load()
        assert saved["dc24_stability"] == c.dc24_stability.export()

        tick(freezer, 1)
        publish_rail_plan(c)
        await apply_rail_plan(c)
        assert c.dc24_stability.completed == (True, confirmed_at.timestamp())
        assert calls == [(LIMIT, 0), (DCDC, False)]
        delay.assert_awaited_once_with(OVERLAP_SECONDS)


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "barrier",
    [
        "missing",
        "stale",
        "wrong_source",
        "unavailable_actor",
        "pending_psu_off",
        "failed_dcdc_off",
        "manual",
        "unverified",
        "unconfirmed_block",
        "unpublished_request",
        "dcdc_target",
    ],
)
async def test_cold_parallel_declines_unproven_grid_transfer(
    cold_parallel_rail, hass, freezer, barrier
):
    """BM-ENER-344: apparent parallel operation alone grants no switch authority."""
    c, calls, dead, report = cold_parallel_rail
    report(PSU24, True)
    if barrier != "missing":
        report(DCDC, True, source="1.1.99" if barrier == "wrong_source" else "1.1.14")
    if barrier == "stale":
        tick(freezer, 66 * 60)
        report(PSU24, True)
    elif barrier == "unavailable_actor":
        hass.states.async_set(DCDC, "unavailable")
    elif barrier in ("pending_psu_off", "failed_dcdc_off"):
        tick(freezer, 1)
        c._supply_actor_requests[PSU24 if barrier == "pending_psu_off" else DCDC] = (
            ActorRequest(
                False,
                dt_util.utcnow(),
                "pending" if barrier == "pending_psu_off" else "service_failed",
            )
        )
    hass.states.async_set(GRID, "on")
    if barrier != "unpublished_request":
        publish_rail_plan(c, grid_target=barrier != "dcdc_target")
    if barrier == "manual":
        await c.async_set_support_manual("dc24", True)
        assert c.support_handed_over("dc24")
    elif barrier == "unverified":
        c.raw_config[CONF_RESERVE_TRANSFER_VERIFIED] = False
    elif barrier == "unconfirmed_block":
        dead.add(BLOCK)

    with patch(
        "custom_components.battery_manager.coordinator.asyncio.sleep", new=AsyncMock()
    ) as delay:
        if barrier == "unpublished_request":
            await propose(c, True, HOLD_REASON)
        else:
            await apply_rail_plan(c)

    assert calls == [(LIMIT, 0)]
    assert not c._inverter_recommendation
    assert c.dc24_stability.export() == {}
    delay.assert_not_awaited()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("flag", ["assumed_state", "restored"])
async def test_cold_parallel_overlap_does_not_start_with_unqualified_block(
    cold_parallel_rail, hass, flag
):
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    hass.states.async_set(LIMIT, "0.0")
    hass.states.async_set(BLOCK, "on", {flag: True})
    publish_rail_plan(c)

    with patch(
        "custom_components.battery_manager.coordinator.asyncio.sleep", new=AsyncMock()
    ) as delay:
        await apply_rail_plan(c)

    assert calls == []
    assert c._coordinated_support_diag["reason"] == "inverter_block_unconfirmed"
    delay.assert_not_awaited()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    ("boundary", "revocation"),
    [
        ("overlap", "new_grid_plan"),
        ("overlap", "expired"),
        ("overlap", "grid_lost"),
        ("overlap", "connection_lost"),
        ("overlap", BLOCK),
        ("overlap", LIMIT),
        ("booking", "new_dcdc_plan"),
        ("booking", "new_grid_plan"),
        ("booking", "expired"),
        ("booking", "grid_lost"),
        ("booking", "dcdc_evidence_flapped"),
        ("booking", "psu_evidence_lost"),
        ("booking", BLOCK),
        ("booking", LIMIT),
        ("booking", "queued_block_flap"),
        ("booking", "queued_limit_flap"),
        ("booking", "assumed_block"),
        ("booking", "assumed_limit"),
        ("booking", "assumed_block_flap"),
        ("booking", "assumed_limit_flap"),
    ],
)
async def test_cold_parallel_revocation_requires_fresh_overlap(
    cold_parallel_rail, hass, freezer, boundary, revocation
):
    """BM-ENER-344: a durable but revoked OFF intent cannot reach the relay."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)

    async def revoke():
        if revocation in ("new_grid_plan", "new_dcdc_plan"):
            publish_rail_plan(c, grid_target=revocation == "new_grid_plan")
        elif revocation == "expired":
            expires = c.live_ac.envelope.expires
            freezer.tick(expires - dt_util.utcnow())
            hass.states.async_set(GRID, "on")
        elif revocation == "grid_lost":
            hass.states.async_set(GRID, "off")
        elif revocation == "connection_lost":
            assert c.rail_feedback.invalidate_connection(DCDC)
            tick(freezer, 1)
            report(DCDC, True)
            report(PSU24, True)
        elif revocation == "dcdc_evidence_flapped":
            report(DCDC, False)
            tick(freezer, 1)
            report(DCDC, True)
        elif revocation == "queued_block_flap":
            hass.states.async_set(BLOCK, "off")
            hass.states.async_set(BLOCK, "on")
        elif revocation == "queued_limit_flap":
            hass.states.async_set(LIMIT, "2300")
            hass.states.async_set(LIMIT, "0")
        elif revocation.startswith("assumed_"):
            actor, reading = (BLOCK, "on") if "block" in revocation else (LIMIT, "0")
            hass.states.async_set(actor, reading, {"assumed_state": True})
            if revocation.endswith("_flap"):
                hass.states.async_set(actor, reading)
        elif revocation in (BLOCK, LIMIT):
            # The final readings once again show blocked. The intervening
            # publication must still invalidate the current overlap.
            unblocked, blocked = ("off", "on") if revocation == BLOCK else ("2300", "0")
            hass.states.async_set(revocation, unblocked)
            hass.states.async_set(revocation, blocked)
            # Let the real HA listeners consume both queued publications.
            loop = asyncio.get_running_loop()
            published = loop.create_future()
            loop.call_soon(published.set_result, None)
            await published
        else:
            assert revocation == "psu_evidence_lost"
            hass.states.async_set(PSU24, "unavailable")

    async def overlap(seconds):
        assert calls == [(LIMIT, 0)]
        tick(freezer, seconds)
        if boundary == "overlap":
            await revoke()

    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        assert calls == [(LIMIT, 0)]
        assert entity == DCDC
        durable = await real_book(entity, context, payload)
        assert durable
        saved = await c._store.async_load()
        command = saved["support_commands_pending"][entity]
        assert command["context_id"] == context and command["on"] is False
        await revoke()
        return durable

    with (
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ) as first_delay,
        patch.object(c._store, "async_book_rail_off", side_effect=book) as booking,
    ):
        await apply_rail_plan(c)
    first_delay.assert_awaited_once_with(OVERLAP_SECONDS)
    assert booking.await_count == (1 if boundary == "booking" else 0)
    assert calls == [(LIMIT, 0)]
    assert DCDC not in c._supply_actor_requests
    assert c.dc24_stability.export() == {}

    hass.states.async_set(GRID, "on")
    hass.states.async_set(PSU24, "on")
    if revocation == "assumed_block":
        hass.states.async_set(BLOCK, "on")
    elif revocation == "assumed_limit":
        hass.states.async_set(LIMIT, "0")
    report(PSU24, True)
    report(DCDC, True)
    if revocation == "new_dcdc_plan":
        await apply_rail_plan(c)
        assert calls == [(LIMIT, 0)]
    publish_rail_plan(c)

    async def restart_overlap(seconds):
        assert calls == [(LIMIT, 0)]
        tick(freezer, seconds)

    with patch(
        "custom_components.battery_manager.coordinator.asyncio.sleep",
        side_effect=restart_overlap,
    ) as new_delay:
        await apply_rail_plan(c)

    new_delay.assert_awaited_once_with(OVERLAP_SECONDS)
    assert calls == [(LIMIT, 0), (DCDC, False)]
    assert c.dc24_stability.export() == {}


@pytest.mark.freeze_time(real_asyncio=True)
async def test_cold_parallel_restore_does_not_replace_revoked_protection(
    cold_parallel_rail, hass, freezer
):
    """A recovered SOC and a replacement plan remove the old protection intent."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    # A new synchronous SOC read can precede the corresponding HA event.
    # Exercise the restore path after plan validation notices that change.
    c._get_soc = Mock(return_value=5.0)
    publish_rail_plan(c)

    async def overlap(seconds):
        assert calls == [(LIMIT, 0)]
        tick(freezer, seconds)

    real_book = c._store.async_book_rail_off

    async def recover_soc(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        if c._get_soc.return_value == 5:
            assert (
                c._coordinated_support_diag["dc24_stability"] == "protection_immediate"
            )
            c._get_soc.return_value = 64.0
            publish_rail_plan(c, grid_target=False)
        return durable

    with (
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ) as delay,
        patch.object(
            c._store, "async_book_rail_off", side_effect=recover_soc
        ) as booking,
    ):
        await apply_rail_plan(c)

    assert calls == [(LIMIT, 0)]
    delay.assert_awaited_once_with(OVERLAP_SECONDS)
    booking.assert_awaited_once()
    assert c._coordinated_support_diag["reason"] == "soc_protection_recovered"
    assert c.dc24_stability.export() == {}
    await apply_rail_plan(c)
    assert calls == [(LIMIT, 0)]


@pytest.mark.freeze_time(real_asyncio=True)
async def test_cold_parallel_grid_return_cannot_reuse_initial_psu_on(
    cold_parallel_rail, hass, freezer
):
    """Grid returning before PSU-OFF gives no new authority to shed DC/DC."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)
    hass.states.async_set(GRID, "off")

    async def return_grid(seconds):
        tick(freezer, seconds)
        hass.states.async_set(GRID, "on")

    real_book = c._store.async_book_rail_off

    async def lose_dcdc_evidence(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        if entity == DCDC:
            hass.states.async_set(DCDC, "unavailable")
        return durable

    with (
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=return_grid,
        ) as delay,
        patch.object(
            c._store, "async_book_rail_off", side_effect=lose_dcdc_evidence
        ) as booking,
    ):
        await apply_rail_plan(c)

    assert calls == [(LIMIT, 0)]
    assert hass.states.is_state(GRID, "on")
    delay.assert_awaited_once_with(OVERLAP_SECONDS)
    booking.assert_not_awaited()
    assert c.dc24_stability.export() == {}

    with patch(
        "custom_components.battery_manager.coordinator.asyncio.sleep", new=AsyncMock()
    ) as fresh_overlap:
        await apply_rail_plan(c)
    assert calls == [(LIMIT, 0), (DCDC, False)]
    fresh_overlap.assert_awaited_once_with(OVERLAP_SECONDS)


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("revoked", [True, False], ids=["revoked", "sent"])
async def test_cold_parallel_restart_recovers_only_a_cancelled_booking(
    cold_parallel_rail, hass, freezer, revoked
):
    """A hard restart distinguishes a durable cancel from an unconfirmed send."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)

    async def overlap(seconds):
        tick(freezer, seconds)

    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        saved = await c._store.async_load()
        assert saved["support_commands_pending"][DCDC]["context_id"] == context
        if revoked:
            publish_rail_plan(c, grid_target=False)
        return durable

    with (
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ),
        patch.object(c._store, "async_book_rail_off", side_effect=book) as booking,
    ):
        await apply_rail_plan(c)
    booking.assert_awaited_once()
    assert calls == ([(LIMIT, 0)] if revoked else [(LIMIT, 0), (DCDC, False)])
    saved = await c._store.async_load()
    assert (DCDC in saved["support_commands_pending"]) is not revoked

    # Do not flush the old coordinator. Read the actual saved state before
    # its normal debounced persistence could run.
    await c.async_cancel_actuation_tasks()
    async with load_parallel_rail(c, hass, freezer, report) as restarted:
        calls.clear()
        with patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ) as delay:
            await apply_rail_plan(restarted)
        if revoked:
            delay.assert_awaited_once_with(OVERLAP_SECONDS)
            assert calls == [(DCDC, False)]
        else:
            delay.assert_not_awaited()
            assert calls == []
            assert restarted._supply_actor_requests[DCDC].state == "pending"


@asynccontextmanager
async def load_parallel_rail(c, hass, freezer, report):
    restarted = BatteryManagerCoordinator(hass, c.entry)
    restarted.raw_config = dict(c.raw_config)
    restarted._save_persistent_state = Mock()
    restarted._schedule_replan = Mock()
    restarted.data = {"valid": True}
    try:
        await restarted.async_load_persistent_state()
        restarted.rail_feedback.start()
        hass.states.async_set(DCDC, "on")
        tick(freezer, 1)
        report(PSU24, True)
        report(DCDC, True)
        publish_rail_plan(restarted)
        yield restarted
    finally:
        await restarted.async_cancel_actuation_tasks()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "dispatched", [False, True], ids=["during-booking", "inside-relay-service"]
)
async def test_cold_parallel_reload_cancels_only_undispatched_off(
    cold_parallel_rail, hass, freezer, dispatched
):
    """Reload cancels at the controlled boundary and restores the actual Store."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)
    checkpoint = asyncio.Event()
    cancelled_here = asyncio.Event()
    continue_waiting = asyncio.Event()
    native_contexts = []

    async def block_until_cancelled():
        checkpoint.set()
        try:
            await continue_waiting.wait()
        except asyncio.CancelledError:
            cancelled_here.set()
            raise

    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        if not dispatched:
            await block_until_cancelled()
        return durable

    async def switch_off(call):
        assert call.data["entity_id"] == DCDC
        assert call.domain == "switch"
        calls.append((DCDC, False))
        native_contexts.append(call.context.id)
        if dispatched:
            await block_until_cancelled()

    async def overlap(seconds):
        tick(freezer, seconds)

    hass.services.async_register("switch", "turn_off", switch_off)
    config, _, result = c._last_planner_recording
    with (
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ),
        patch.object(c._store, "async_book_rail_off", side_effect=book),
    ):
        try:
            await c._apply_coordinated_support(result, config, dt_util.utcnow())
            async with asyncio.timeout(5):
                await checkpoint.wait()
            command = c._supply_actor_requests[DCDC]
            assert command.state == ("pending" if dispatched else "booked")
            saved = await c._store.async_load()
            assert saved["support_commands_pending"][DCDC]["context_id"] == (
                command.context_id
            )
            expected_calls = [(LIMIT, 0), (DCDC, False)] if dispatched else [(LIMIT, 0)]
            assert calls == expected_calls
            assert native_contexts == ([command.context_id] if dispatched else [])

            # Use the same cancellation and flush sequence as entry unload.
            await c.async_cancel_actuation_tasks()
            assert cancelled_here.is_set()
            assert calls == expected_calls
            saved = await c._store.async_load()
            assert (DCDC in saved["support_commands_pending"]) is dispatched
            await c.async_flush_persistent_state()
        finally:
            continue_waiting.set()

    async with load_parallel_rail(c, hass, freezer, report) as restarted:
        calls.clear()
        with patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ) as delay:
            await apply_rail_plan(restarted)
        if dispatched:
            delay.assert_not_awaited()
            assert calls == []
            persisted = restarted._supply_actor_requests[DCDC]
            assert persisted.context_id == command.context_id
            assert not persisted.desired
            assert persisted.state in ("pending", "service_failed")
        else:
            delay.assert_awaited_once_with(OVERLAP_SECONDS)
            assert calls == [(DCDC, False)]


@pytest.mark.freeze_time(real_asyncio=True)
async def test_cold_parallel_booking_cannot_dispatch_a_released_load_actor(
    cold_parallel_rail, hass
):
    """An old double binding does not let a booked command overrule release."""
    c, calls, _, report = cold_parallel_rail
    legacy_load = ConfigSubentry(
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Legacy shared relay",
        unique_id=None,
        data=MappingProxyType({CONF_LOAD_CONTROL_SWITCH: DCDC, CONF_LOAD_POWER_W: 100}),
    )
    hass.config_entries.async_add_subentry(c.entry, legacy_load)
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)

    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        assert entity == DCDC
        assert not c.released_load_actors()
        durable = await real_book(entity, context, payload)
        assert durable
        c.set_load_enabled(legacy_load.subentry_id, False)
        assert DCDC in c.released_load_actors()
        return durable

    with patch.object(c._store, "async_book_rail_off", side_effect=book) as booking:
        await apply_rail_plan(c)

    booking.assert_awaited_once()
    assert calls == [(LIMIT, 0)]
    saved = await c._store.async_load()
    assert DCDC not in saved["support_commands_pending"]


@pytest.mark.freeze_time(real_asyncio=True)
async def test_cold_parallel_booking_rejects_unprocessed_block_edges(
    cold_parallel_rail, hass
):
    """The actual HA states advance while the transition listener is delayed."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)
    pending = []

    def track(hass, entities, observe):
        @callback
        def intercept(event):
            if event.data["entity_id"] == BLOCK:
                pending.append((observe, event))
            else:
                observe(event)

        return async_track_state_change_event(hass, entities, intercept)

    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        hass.states.async_set(BLOCK, "off")
        hass.states.async_set(BLOCK, "on")
        return durable

    with (
        patch(
            "custom_components.battery_manager.coordinator.async_track_state_change_event",
            side_effect=track,
        ),
        patch.object(c._store, "async_book_rail_off", side_effect=book) as booking,
    ):
        await apply_rail_plan(c)

    booking.assert_awaited_once()
    assert [event.data["new_state"].state for _, event in pending] == ["off", "on"]
    assert calls == [(LIMIT, 0)]
    saved = await c._store.async_load()
    assert DCDC not in saved["support_commands_pending"]


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("off_actor", [DCDC, PSU24])
async def test_cold_parallel_confirmed_off_records_the_exclusive_source(
    cold_parallel_rail, hass, freezer, off_actor
):
    """A qualified OFF conveys a source state even during a revoked attempt."""
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)

    async def overlap(seconds):
        tick(freezer, seconds)
        if off_actor == DCDC:
            report(DCDC, False)

    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        if off_actor == PSU24:
            report(PSU24, False)
        return durable

    with (
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            side_effect=overlap,
        ) as delay,
        patch.object(c._store, "async_book_rail_off", side_effect=book),
    ):
        await apply_rail_plan(c)
        assert calls == [(LIMIT, 0)]
        completed = (off_actor == DCDC, dt_util.utcnow().timestamp())
        assert c.dc24_stability.completed == completed

        # A new valid plan may adopt the exclusive PSU immediately, or
        # must observe the DCDC minimum runtime before an economic change.
        publish_rail_plan(c)
        await apply_rail_plan(c)
        assert calls == [(LIMIT, 0)]
        assert c.dc24_stability.completed == completed
        delay.assert_awaited_once_with(OVERLAP_SECONDS)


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


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    ("psu", "pv", "battery", "admitted"),
    [
        (True, 99, 180, False),
        (True, 100, 180, True),
        (False, 200, -49, False),
        (False, 200, -50, True),
    ],
)
async def test_unplanned_rail_window_exact_power_thresholds(
    rig, hass, freezer, psu, pv, battery, admitted
):
    """BM-ENER-328/330: isolate one watt across a complete simple window."""
    c, calls, _, _ = rig
    configure(c, hass, psu=psu)
    c._get_soc = lambda _: 64
    tick(freezer, MIN_RUN)
    for second in (0, 60, 60, 60, 60, 60):
        tick(freezer, second)
        hass.states.async_set(GRID, "on")
        powers(hass, pv=pv, battery=battery)
        c.dc24_stability.observe()
    assert c.dc24_stability.enabled and c.dc24_stability.power_plan is None
    await propose(c, not psu, PV_REASON if psu else HOLD_REASON)
    expected = [(DCDC, True), (PSU24, False)] if psu else [(PSU24, True), (DCDC, False)]
    assert [call for call in calls if call[0] in (PSU24, DCDC)] == (
        expected if admitted else []
    )
    assert c._support_state["dc24"] is (not psu if admitted else psu)


@pytest.mark.parametrize("extra_w", [0, 151, 152])
async def test_ess_import_reduces_effective_converter_headroom(rig, hass, extra_w):
    """BM-ENER-341: 260 W charge less 9 W import leaves 151 W above 100 W."""
    c, *_ = rig
    ess_config(c, hass)
    ess_power(hass, ac_in=-250, ac_out=-500, grid=9)
    c.raw_config[RAIL_UPPER_W] = 100 + extra_w
    stability = c.dc24_stability
    assert stability.power_plan is None
    valid = stability.pv_valid_until(dt_util.utcnow().timestamp())
    assert (valid is not None) is (extra_w <= 151)
    assert stability.qualification == (
        "qualified" if extra_w <= 151 else "battery_margin"
    )


@pytest.mark.freeze_time(real_asyncio=True)
async def test_unmetered_economic_request_survives_migration_but_not_signal_loss(
    rig, hass, freezer
):
    """BM-ENER-333/331: only absent configuration retains legacy admission."""
    from custom_components.battery_manager import async_migrate_entry

    original, calls, _, _ = rig
    entry = original.entry
    hass.config_entries.async_update_entry(
        entry,
        options={
            CONF_RESERVE_MODE: "active",
            CONF_RESERVE_GRID_ENTITY: GRID,
            CONF_RESERVE_TRANSFER_VERIFIED: True,
            CONF_SOC_ENTITY: SOC,
        },
    )

    async def switch(call):
        actor = call.data["entity_id"]
        on = call.service == "turn_on"
        calls.append((actor, on))
        hass.states.async_set(actor, "on" if on else "off")

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("homeassistant", service, switch)
    hass.services.async_register("switch", "turn_off", switch)

    async def transfer(*, measured=False):
        for entity, state in (
            (PSU24, "on"),
            (DCDC, "off"),
            (GRID, "on"),
            (SOC, "64"),
            (BLOCK, "on"),
            (LIMIT, "0"),
        ):
            hass.states.async_set(entity, state)
        c = BatteryManagerCoordinator(hass, entry)
        c._support_state["dc24"] = True
        c.data = {"valid": True}
        calls.clear()
        try:
            assert c.dc24_stability.enabled is measured
            assert c.dc24_stability.power_plan is None
            if measured:
                c.dc24_stability.observe()
                tick(freezer, MIN_RUN)
                for second in (0, 60, 60, 60, 60, 60):
                    tick(freezer, second)
                    hass.states.async_set(GRID, "on")
                    powers(hass, pv=200, battery=180)
                    c.dc24_stability.observe()
                assert (
                    c.dc24_stability.block(False, PV_REASON, c.live_ac.plan_revision)
                    is None
                )
                hass.states.async_set(PV, "unavailable")
                c.dc24_stability.observe()
            await propose(c, False, PV_REASON)
            if measured:
                assert c.dc24_stability.qualification == "missing_measurement"
                assert hass.states.is_state(PSU24, "on")
                assert hass.states.is_state(DCDC, "off")
            return [call for call in calls if call[0] in (PSU24, DCDC)]
        finally:
            await c.async_cancel_actuation_tasks()

    before = await transfer()
    assert before == [(DCDC, True), (PSU24, False)]
    assert entry.version == 1
    assert await async_migrate_entry(hass, entry)
    assert (entry.version, entry.minor_version) == (2, 5)
    assert await transfer() == before
    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            PV_ENTITY: PV,
            BATTERY_ENTITY: BATTERY,
            IMPORT_ENTITY: IMPORT,
            RAIL_UPPER_W: 100,
        },
    )
    assert await transfer(measured=True) == []
