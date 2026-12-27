"""Tests for make-before-break switching of the 24 V rail supplies.

Requirement N1a (docs/REQUIREMENTS.md): the 24 V rail must never be left
without a supply. Activation: PSU on -> delay -> DC/DC off. Deactivation:
DC/DC on -> delay -> PSU off. An unconfirmed new supply aborts the sequence.
"""

import asyncio
from dataclasses import replace
from datetime import timedelta
from types import MappingProxyType, SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EVENT_CALL_SERVICE
from homeassistant.core import Context, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.battery_manager.const import (
    CONF_DCDC_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_POWER_W,
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_ACTIVATE_SOC,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    DEFAULT_CONFIG,
    DOMAIN,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.core import HourSlot, PlanInputs, plan
from custom_components.battery_manager.switch import SupportManualSwitch

DC48 = "switch.psu_48v"

PSU = "switch.psu_24v"
DCDC = "switch.dcdc_converter"

ENTRY_DATA = {
    CONF_SOC_ENTITY: "sensor.test_soc",
    CONF_PV_FORECAST_TODAY: "sensor.pv_today",
    CONF_PV_FORECAST_TOMORROW: "sensor.pv_tomorrow",
    CONF_PV_FORECAST_DAY_AFTER: "sensor.pv_day_after",
    CONF_SUPPORT_DC24_SWITCH: PSU,
    CONF_DCDC_SWITCH: DCDC,
    CONF_SUPPORT_SWITCH_DELAY_S: 1,
}


async def test_manual_switch_entity_delegates_mode_and_publishes_state():
    """The UI switch is the F-N2/R3 command boundary: both edges must reach the
    coordinator with the correct PSU key and publish their resulting state."""
    coordinator = SimpleNamespace(async_set_support_manual=AsyncMock())
    entity = SimpleNamespace(
        coordinator=coordinator,
        _psu_key="dc48",
        async_write_ha_state=Mock(),
    )

    await SupportManualSwitch.async_turn_on(entity)
    await SupportManualSwitch.async_turn_off(entity)

    assert coordinator.async_set_support_manual.await_args_list == [
        (("dc48", True),),
        (("dc48", False),),
    ]
    assert entity.async_write_ha_state.call_count == 2


def _register_switch_services(hass, call_log, *, dead_entities=()):
    """Mock both HA dispatch paths while leaving physical feedback independent.

    Ordinary switches use the generic services. Guarded, booked DCDC OFF
    uses the native service directly to avoid the generic forwarding step.
    """

    async def turn_on(call):
        entity_id = call.data["entity_id"]
        call_log.append(("turn_on", entity_id))
        if entity_id not in dead_entities:
            hass.states.async_set(entity_id, "on")

    async def turn_off(call):
        entity_id = call.data["entity_id"]
        call_log.append(("turn_off", entity_id))
        if entity_id not in dead_entities:
            hass.states.async_set(entity_id, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    hass.services.async_register("switch", "turn_off", turn_off)


async def _setup(hass, call_log, *, dead_entities=(), extra_data=None):
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set("sensor.pv_today", "10.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await async_setup_component(hass, "switch", {})
    _register_switch_services(hass, call_log, dead_entities=dead_entities)

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**ENTRY_DATA, **(extra_data or {})},
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id]


def _legacy_pv_inputs(now, soc):
    slots = tuple(
        HourSlot(i, now + timedelta(hours=i), 1, (now.hour + i) % 24, 550, 100, 100)
        for i in range(3)
    )
    return PlanInputs(now, soc, slots, pv_daily_credit=((now.date(), 10.0),))


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "loss_at", [None, "overlap", "psu_off", "soc_unit", "soc_at_booking"]
)
async def test_legacy_psu24_removal_rechecks_forecast(hass, freezer, loss_at):
    from homeassistant.helpers import entity_registry as er

    calls = []
    bindings = {}
    if loss_at == "soc_at_booking":
        for actor, key in [
            (PSU, "support_dc24_feedback"),
            (DCDC, "support_dcdc_feedback"),
        ]:
            er.async_get(hass).async_get_or_create(
                "switch", "mqtt", actor, suggested_object_id=actor.split(".")[1]
            )
            bindings[key] = actor
    c = await _setup(hass, calls, extra_data=bindings)
    c._unsub_state_listener()
    c._unsub_state_listener = None
    c._listeners_setup = False
    # Isolate a lost forecast from the independent live SOC protection.
    soc = float(c.raw_config[CONF_SUPPORT_DC24_ACTIVATE_SOC]) + 0.01
    hass.states.async_set("sensor.test_soc", str(soc))
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "off")
    c._support_state["dc24"] = True
    c._last_support_switch = None
    calls.clear()
    now = dt_util.now()
    config = c.build_system_config()
    inputs = _legacy_pv_inputs(now, soc)
    result = plan(config, inputs)
    assert not result.support_dc24_now
    assert plan(
        config,
        replace(inputs, slots=tuple(replace(slot, pv_wh=0) for slot in inputs.slots)),
    ).support_dc24_now
    c._last_planner_recording = config, inputs, result

    def revoke():
        freezer.tick(timedelta(seconds=1))
        hass.states.async_set("sensor.pv_today", "0")
        assert not c.pv_plan_evidence_valid(config, inputs)

    overlaps = []

    async def sleep(seconds):
        overlaps.append(seconds)
        assert hass.states.is_state(PSU, "on") and hass.states.is_state(DCDC, "on")
        if loss_at == "soc_unit" and len(overlaps) == 1:
            hass.states.async_set(
                "sensor.test_soc", str(soc), {"unit_of_measurement": "V"}
            )
        if loss_at == "overlap" and len(overlaps) == 1:
            revoke()

    async def turn_off(call):
        actor = call.data["entity_id"]
        calls.append(("turn_off", actor))
        hass.states.async_set(actor, "off")
        if loss_at == "psu_off" and actor == PSU:
            revoke()

    hass.services.async_register("homeassistant", "turn_off", turn_off)
    hass.services.async_register("switch", "turn_off", turn_off)
    book = c._store.async_book_rail_off

    async def hold_booking(entity, context, payload):
        durable = await book(entity, context, payload)
        if entity == PSU and loss_at == "soc_at_booking":
            hass.states.async_set(
                "sensor.test_soc", str(soc), {"unit_of_measurement": "V"}
            )
        return durable

    with (
        patch("custom_components.battery_manager.coordinator.asyncio.sleep", sleep),
        patch.object(c._store, "async_book_rail_off", side_effect=hold_booking),
    ):
        await c._apply_support_switching(result, config, now)
        await c._switch_task
    expected = [("turn_on", DCDC)]
    if loss_at not in ("overlap", "soc_unit", "soc_at_booking"):
        expected.append(("turn_off", PSU))
    if loss_at == "psu_off":
        expected.append(("turn_on", PSU))
    if loss_at is not None:
        expected.append(("turn_off", DCDC))
    assert calls == expected
    assert overlaps == ([1] if loss_at is None else [1, 1])
    assert hass.states.is_state(PSU, "off" if loss_at is None else "on")
    assert hass.states.is_state(DCDC, "on" if loss_at is None else "off")


@pytest.mark.freeze_time(real_asyncio=True)
async def test_legacy_protective_soc_overrides_pv_based_off(hass):
    calls = []
    c = await _setup(hass, calls)
    c._unsub_state_listener()
    c._unsub_state_listener = None
    c._listeners_setup = False
    hass.states.async_set("sensor.test_soc", "9")
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "off")
    c._support_state["dc24"] = True
    c._last_support_switch = None
    calls.clear()
    now = dt_util.now()
    config = c.build_system_config()
    inputs = _legacy_pv_inputs(now, 9)
    result = plan(config, inputs)
    assert not result.support_dc24_now
    assert c.pv_plan_evidence_valid(config, inputs)
    c._last_planner_recording = config, inputs, result

    await c._apply_support_switching(result, config, now)
    await c._switch_task

    assert calls == []
    assert c.pv_plan_evidence_valid(config, inputs)
    assert hass.states.is_state(PSU, "on")
    assert hass.states.is_state(DCDC, "off")


async def test_single_48v_entry_recommends_only_the_configured_supply(hass):
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(
        hass,
        calls,
        extra_data={
            CONF_SUPPORT_DC24_SWITCH: None,
            CONF_DCDC_SWITCH: None,
            CONF_SUPPORT_DC48_SWITCH: DC48,
        },
    )
    hass.states.async_set(DC48, "off")
    hass.states.async_set("sensor.test_soc", "5")
    for entity_id in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(entity_id, "0", {"unit_of_measurement": "kWh"})

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    config, inputs, result = coordinator._last_planner_recording
    assert not config.support.coordinated
    assert not config.support.dc24_available
    assert config.support.dc48_available
    assert inputs.start_soc_percent == 5.0
    assert not result.support_dc24_now
    assert result.support_dc48_now
    assert all(
        not flow.support_dc24 and flow.psu24_delivered_wh == 0.0
        for flow in result.trajectory.flows
    )
    assert result.trajectory.flows[0].psu48_delivered_wh > 0.0


async def test_activation_turns_psu_on_before_dcdc_off(hass):
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")
    calls.clear()

    with patch("asyncio.sleep", return_value=None) as delay:
        assert await coordinator._sequence_dc24(True, PSU) is True

    assert calls == [("turn_on", PSU), ("turn_off", DCDC)]
    assert sum(call.args == (1.0,) for call in delay.await_args_list) == 1


async def test_deactivation_turns_dcdc_on_before_psu_off(hass):
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "off")
    calls.clear()

    with patch("asyncio.sleep", return_value=None) as delay:
        assert await coordinator._sequence_dc24(False, PSU) is True

    assert calls == [("turn_on", DCDC), ("turn_off", PSU)]
    assert sum(call.args == (1.0,) for call in delay.await_args_list) == 1


async def test_unconfirmed_new_supply_aborts_switchover(hass):
    """A dead PSU must never lead to the DC/DC being switched off."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, dead_entities=(PSU,))
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")
    calls.clear()

    with patch("asyncio.sleep", return_value=None):
        assert await coordinator._sequence_dc24(True, PSU) is False

    assert calls == [("turn_on", PSU)]  # no turn_off — old supply stays on
    assert hass.states.get(DCDC).state == "on"


async def test_sync_heals_off_but_never_adopts_foreign_on(hass):
    """ON->OFF desyncs are healed by the idle sync; an OFF->ON transition
    is exclusively judged by _update_support_modes (manual vs late) — the
    sync must not adopt it (review finding: adopted ONs got reverted)."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)

    # OFF->ON: not adopted here.
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "off")
    coordinator._sync_support_state_from_entities()
    assert coordinator._support_state["dc24"] is False

    # ON->OFF: healed.
    coordinator._support_state["dc24"] = True
    hass.states.async_set(PSU, "off")
    coordinator._sync_support_state_from_entities()
    assert coordinator._support_state["dc24"] is False

    # 'unavailable' (e.g. right after a restart) must never be read as 'off'.
    coordinator._support_state["dc24"] = True
    hass.states.async_set(PSU, "unavailable")
    coordinator._sync_support_state_from_entities()
    assert coordinator._support_state["dc24"] is True


async def test_external_psu_on_enters_manual_mode(hass):
    """F-N2: a PSU switched on externally pauses the automatic control for
    that PSU — the integration must not switch it off again."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    hass.states.async_set(PSU, "on")  # winter operation, switched by hand
    hass.states.async_set(DCDC, "on")
    calls.clear()

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc24"] is True
    assert coordinator._support_state["dc24"] is True

    # The plan does not want support — but manual mode pins the PSU.
    result = SimpleNamespace(support_dc24_now=False, support_dc48_now=False)
    config = coordinator.build_system_config()
    await coordinator._apply_support_switching(result, config, dt_util.now())
    await hass.async_block_till_done()
    assert calls == []  # hands off
    assert hass.states.get(PSU).state == "on"

    # The simulation now runs with the path forced on.
    assert config.support.dc24_forced_on is True


async def test_manual_off_returns_to_auto_and_restores_dcdc(hass):
    """Switching the PSU off externally ends manual mode; a dead 24 V rail
    (DC/DC also off) is healed immediately."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    coordinator._support_manual["dc24"] = True
    coordinator._support_state["dc24"] = True
    hass.states.async_set(PSU, "off")  # manually switched off
    hass.states.async_set(DCDC, "off")  # user forgot the converter
    calls.clear()

    coordinator._update_support_modes()
    await hass.async_block_till_done()
    assert coordinator._support_manual["dc24"] is False
    assert coordinator._support_state["dc24"] is False
    assert ("turn_on", DCDC) in calls  # rail supply restored


async def test_late_confirming_device_is_not_manual(hass):
    """Within the grace window after an own ON command for THIS PSU, an
    unexpectedly-on PSU is a slow device, not a manual override."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    coordinator._last_support_cmd["dc24"] = (True, dt_util.now())
    hass.states.async_set(PSU, "on")

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc24"] is False
    assert coordinator._support_state["dc24"] is True  # adopted instead


async def test_on_after_bm_off_command_is_manual_not_reverted(hass):
    """Review finding: an operator ON right after a BM OFF command must
    enter manual mode immediately — the old global grace adopted it and
    the next plan reverted the operator's switch (oscillation)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    # BM just deactivated dc24 support (last command: OFF, seconds ago).
    coordinator._last_support_switch = dt_util.now()
    coordinator._last_support_cmd["dc24"] = (False, dt_util.now())
    coordinator._support_state["dc24"] = False
    hass.states.async_set(PSU, "on")  # operator re-enables for winter
    hass.states.async_set(DCDC, "on")
    calls.clear()

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc24"] is True  # NOT adopted

    # And no plan cycle may switch the operator's PSU off again.
    result = SimpleNamespace(support_dc24_now=False, support_dc48_now=False)
    config = coordinator.build_system_config()
    await coordinator._apply_support_switching(
        result, config, dt_util.now() + timedelta(seconds=120)
    )
    await hass.async_block_till_done()
    assert calls == []
    assert hass.states.get(PSU).state == "on"


async def test_cross_key_command_does_not_mask_manual_override(hass):
    """A fresh BM command for the 48 V PSU must not make an external 24 V
    ON look like a late confirmation (per-key grace)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    coordinator._last_support_switch = dt_util.now()
    coordinator._last_support_cmd["dc48"] = (True, dt_util.now())
    hass.states.async_set(PSU, "on")  # dc24, externally

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc24"] is True


async def test_pending_confirmation_adopts_late_on(hass):
    """The BM's own unconfirmed activation must not flip to manual when
    the device reports 'on' after the grace window (review finding:
    60 s grace vs 300 s poll)."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    coordinator._support_pending_confirm["dc24"] = True  # abort path armed
    hass.states.async_set(PSU, "on")  # late report, grace long expired

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc24"] is False
    assert coordinator._support_state["dc24"] is True
    assert coordinator._support_pending_confirm["dc24"] is False


async def test_rail_guard_is_level_triggered(hass):
    """PSU off + DC/DC off is always pathological: the guard restores the
    DC/DC on every cycle, not only on the manual->off edge."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "off")  # dead rail, no mode transition
    calls.clear()

    coordinator._update_support_modes()
    await hass.async_block_till_done()
    assert ("turn_on", DCDC) in calls


async def test_stale_flags_of_removed_switch_are_not_restored(hass):
    """Persisted manual/state flags of a PSU whose switch was removed from
    the config must be dropped on restore (they could never be cleared)."""
    from homeassistant.helpers.storage import Store

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    # The live entry has no dc48 switch configured -> dc48 flags must
    # fall back to defaults even if the store carries stale values.
    await coordinator._store.async_save(
        {
            "support_bindings": {"dc24": PSU, "dc48": DC48},
            "support_manual": {"dc24": True, "dc48": True},
            "support_state": {"dc24": True, "dc48": True},
        }
    )
    coordinator._support_manual = {"dc24": False, "dc48": False}
    coordinator._support_state = {"dc24": False, "dc48": False}
    coordinator._store = Store(hass, coordinator._store.version, coordinator._store.key)
    await coordinator.async_load_persistent_state()
    assert coordinator._support_manual["dc24"] is True  # switch configured
    assert coordinator._support_manual["dc48"] is False  # switch removed
    assert coordinator._support_state["dc48"] is False


async def test_upgrade_from_pre_ownership_store_adopts_on_psu(hass):
    """Pre-0.6.5 stores carry no support_state: an ON left over from the
    old version's own escalation must be adopted once, not flipped to
    manual on the upgrade restart."""
    from homeassistant.helpers.storage import Store

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    await coordinator._store.async_save({"load_soc": {}})  # old schema
    coordinator._store = Store(hass, coordinator._store.version, coordinator._store.key)
    await coordinator.async_load_persistent_state()
    assert coordinator._support_adopt_once is True

    hass.states.async_set(PSU, "on")
    coordinator._update_support_modes()
    assert coordinator._support_manual["dc24"] is False
    assert coordinator._support_state["dc24"] is True
    assert coordinator._support_adopt_once is False


async def test_manual_mode_persists_and_bm_state_disambiguates(hass):
    """Mode and the BM's own support state survive restarts: 'on, but not
    ours' stays distinguishable from 'on, because we switched it'."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    coordinator._support_manual["dc24"] = True
    coordinator._support_state["dc24"] = True

    captured: dict = {}
    coordinator._store.async_delay_save = lambda data_func, _delay: captured.update(
        data_func()
    )
    coordinator._save_persistent_state()
    assert captured["support_manual"]["dc24"] is True
    assert captured["support_state"]["dc24"] is True

    from homeassistant.helpers.storage import Store

    await coordinator._store.async_save(captured)
    coordinator._support_manual = {"dc24": False, "dc48": False}
    coordinator._support_state = {"dc24": False, "dc48": False}
    coordinator._store = Store(hass, coordinator._store.version, coordinator._store.key)
    await coordinator.async_load_persistent_state()
    assert coordinator._support_manual["dc24"] is True
    assert coordinator._support_state["dc24"] is True


async def test_bm_activated_psu_stays_auto_after_restart(hass):
    """Restart with a BM-activated PSU: the persisted support state marks
    it as ours — no false manual mode."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    # Restored state says: WE switched it on before the restart.
    coordinator._support_state["dc24"] = True
    hass.states.async_set(PSU, "on")

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc24"] is False  # stays automatic


# ---------------------------------------------------------------------------
# R3 manual-override switches (F-N3 §7, docs/DC_TOPOLOGY.md). The switch is
# the single entry point: it actuates the PSU and pins manual mode so the
# simulation forces the path on.
# ---------------------------------------------------------------------------


async def test_manual_switch_on_forces_and_actuates_dc48(hass):
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    coordinator._support_manual["dc48"] = False
    coordinator._support_state["dc48"] = False
    hass.states.async_set(DC48, "off")
    calls.clear()

    await coordinator.async_set_support_manual("dc48", True)
    await hass.async_block_till_done()
    assert ("turn_on", DC48) in calls
    assert coordinator.support_manual("dc48") is True
    # The simulation now treats the 48 V path as permanently on.
    assert coordinator.build_system_config().support.dc48_forced_on is True


async def test_manual_switch_off_restores_auto_dc48(hass):
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    coordinator._support_manual["dc48"] = True
    coordinator._support_state["dc48"] = True
    hass.states.async_set(DC48, "on")
    calls.clear()

    await coordinator.async_set_support_manual("dc48", False)
    await hass.async_block_till_done()
    assert ("turn_off", DC48) in calls
    assert coordinator.support_manual("dc48") is False
    assert coordinator.build_system_config().support.dc48_forced_on is False


async def test_manual_switch_dc24_uses_make_before_break(hass):
    """Entering 24 V manual mode must keep the rail sourced: PSU on before
    the DC/DC goes off; exiting reverses it.

    The lower-level sequence tests cover the configured delay. This integration
    test verifies routing, order and state and therefore must not spend two
    seconds waiting on the production wall clock.
    """
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)
    coordinator._support_manual["dc24"] = False
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")
    calls.clear()

    with patch("asyncio.sleep", return_value=None) as delay:
        await coordinator.async_set_support_manual("dc24", True)
        await hass.async_block_till_done()
        assert calls.index(("turn_on", PSU)) < calls.index(("turn_off", DCDC))
        assert coordinator.support_manual("dc24") is True
        assert coordinator.build_system_config().support.dc24_forced_on is True

        calls.clear()
        await coordinator.async_set_support_manual("dc24", False)
        await hass.async_block_till_done()
    # Restore: DC/DC on before the PSU goes off.
    assert calls.index(("turn_on", DCDC)) < calls.index(("turn_off", PSU))
    assert coordinator.support_manual("dc24") is False
    assert delay.await_count >= 2


async def test_manual_switch_is_idempotent(hass):
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    coordinator._support_manual["dc48"] = True
    hass.states.async_set(DC48, "on")
    calls.clear()

    await coordinator.async_set_support_manual("dc48", True)  # already manual
    await hass.async_block_till_done()
    assert calls == []


async def test_manual_switch_entity_reflects_state(hass):
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    state = hass.states.get("switch.battery_manager_48_v_support_manual")
    assert state is not None  # created because the dc48 switch is configured
    # Externally-detected manual mode (F-N2) is reflected by the switch too.
    coordinator._support_manual["dc48"] = True
    assert coordinator.support_manual("dc48") is True


async def test_manual_off_lag_does_not_reenter_manual(hass):
    """Review finding: after an operator OFF, a lagging switch still reading
    'on' must not be misread as an external override and bounced back to
    forced-on (symmetric OFF-side grace)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    # We just commanded dc48 OFF and have NOT yet observed it reach 'off';
    # the entity lags and still reports 'on'.
    coordinator._support_manual["dc48"] = False
    coordinator._support_state["dc48"] = False
    coordinator._last_support_cmd["dc48"] = (False, dt_util.now())
    coordinator._support_pending_off["dc48"] = True
    hass.states.async_set(DC48, "on")
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc48"] is False  # stayed auto

    # Once the device IS seen off, a later external ON must still enter
    # manual mode (operator re-enabling at the wall).
    hass.states.async_set(DC48, "off")
    coordinator._update_support_modes()  # observes off -> clears pending_off
    hass.states.async_set(DC48, "on")
    coordinator._update_support_modes()
    assert coordinator._support_manual["dc48"] is True


async def test_manual_off_lag_beyond_grace_still_stays_auto(hass):
    """Review #10: the OFF-lag escape is un-timed — a device slower than
    min_switch_interval_s that still reads 'on' after our OFF command (and
    emits no event) must NOT be misclassified as an external override once the
    grace window has expired."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    # BM commanded dc48 OFF a long time ago (well beyond min_switch_interval_s),
    # but the device has never been observed to reach 'off'.
    coordinator._support_manual["dc48"] = False
    coordinator._support_state["dc48"] = False
    coordinator._last_support_cmd["dc48"] = (
        False,
        dt_util.now() - timedelta(minutes=30),
    )
    coordinator._support_pending_off["dc48"] = True
    hass.states.async_set(DC48, "on")
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")

    coordinator._update_support_modes()
    assert coordinator._support_manual["dc48"] is False  # stays auto, not manual


async def test_unload_cancels_actuation_tasks_before_flush(hass):
    """Review #7: in-flight actuation tasks must be cancelled before the unload
    flush, so none can mutate the persisted state after the payload is captured."""
    import asyncio

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls)

    never_finishes = asyncio.Event()

    async def _slow() -> None:
        await never_finishes.wait()

    coordinator._switch_task = hass.async_create_task(_slow())
    coordinator._dc48_ctrl_task = hass.async_create_task(_slow())

    await coordinator.async_cancel_actuation_tasks()
    assert coordinator._switch_task.done()
    assert coordinator._dc48_ctrl_task.done()
    # The subsequent flush then persists a stable payload without raising.
    await coordinator.async_flush_persistent_state()


async def test_manual_dc24_off_failure_keeps_manual(hass):
    """Review finding: if the make-before-break restore aborts (DC/DC does
    not confirm), the PSU stays physically on, so manual mode must persist
    rather than desyncing the model."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, dead_entities=(DCDC,))
    coordinator._support_manual["dc24"] = True
    coordinator._support_state["dc24"] = True
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "off")

    with patch("asyncio.sleep", return_value=None):
        await coordinator.async_set_support_manual("dc24", False)
    # DC/DC restore failed -> stay in manual mode (PSU is still on).
    assert coordinator._support_manual["dc24"] is True


async def test_manual_dc24_on_failure_stays_auto(hass):
    """Symmetric to the OFF-failure case: if the PSU does not confirm 'on'
    during manual activation, the switchover aborts — manual mode is NOT
    entered and the model stays automatic (the DC/DC keeps feeding the
    rail). The pending-confirm latch still arms, so a late 'on' report is
    adopted as ours instead of misread as a foreign manual override (F-N2)."""
    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, dead_entities=(PSU,))
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")
    calls.clear()

    with patch("asyncio.sleep", return_value=None):
        await coordinator.async_set_support_manual("dc24", True)

    assert coordinator._support_manual["dc24"] is False
    assert coordinator._support_state["dc24"] is False
    assert coordinator._support_pending_confirm["dc24"] is True
    # The DC/DC was never told to turn off (the sequence aborted first).
    assert calls == [("turn_on", PSU)]


async def test_manual_dc48_on_service_error_stays_auto(hass):
    """48 V variant: a RAISING turn_on service call makes _switch_entity
    report failure — the activation aborts before manual mode is entered."""
    from homeassistant.exceptions import HomeAssistantError

    calls: list[tuple[str, str]] = []
    coordinator = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    hass.states.async_set(DC48, "off")

    async def failing_turn_on(call):
        if call.data["entity_id"] == DC48:
            raise HomeAssistantError("psu unreachable")
        calls.append(("turn_on", call.data["entity_id"]))
        hass.states.async_set(call.data["entity_id"], "on")

    hass.services.async_register("homeassistant", "turn_on", failing_turn_on)

    await coordinator.async_set_support_manual("dc48", True)

    assert coordinator._support_manual["dc48"] is False
    assert coordinator._support_state["dc48"] is False


@pytest.mark.parametrize("coordinated", [False, True])
@pytest.mark.parametrize("activate", [False, True])
async def test_dc24_waits_for_qualified_knx_status(hass, coordinated, activate):
    """D1/D2: no optimistic switch echo can complete either direction."""
    from asyncio import sleep as yield_loop

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            "support_dc24_feedback": "2/1/31@1.1.14",
            "support_dcdc_feedback": "2/1/32@1.1.14",
            **({CONF_INVERTER_LIMIT_ENTITY: "number.limit"} if coordinated else {}),
        },
    )
    entry.add_to_hass(hass)
    coordinator = BatteryManagerCoordinator(hass, entry)
    coordinator._save_persistent_state = Mock()
    coordinator._schedule_replan = Mock()
    coordinator.rail_feedback.start()
    calls = []
    _register_switch_services(hass, calls)
    target, old = (PSU, DCDC) if activate else (DCDC, PSU)
    service_events = async_capture_events(hass, EVENT_CALL_SERVICE)
    groups = {PSU: "2/1/31", DCDC: "2/1/32"}

    def status(actor, on, source="1.1.14", direction="Incoming"):
        async_dispatcher_send(
            hass,
            "knx_telegram",
            None,
            {
                "direction": direction,
                "source": source,
                "destination": groups[actor],
                "telegramtype": "GroupValueWrite",
                "payload": int(on),
            },
        )

    try:
        hass.states.async_set(target, "off")
        hass.states.async_set(old, "on")
        status(old, True)
        status(target, False)
        with patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            new=AsyncMock(),
        ) as delay:
            assert not await coordinator._sequence_dc24(activate, PSU)
            assert hass.states.is_state(target, "on")
            assert calls == [("turn_on", target)]
            status(target, True, source="1.1.99")
            status(target, True, direction="Outgoing")
            assert not await coordinator._sequence_dc24(activate, PSU)
            delay.assert_not_called()

            status(target, True)

            async def interrupted_overlap(_seconds):
                status(target, False)
                status(target, True)

            delay.side_effect = interrupted_overlap
            assert not await coordinator._sequence_dc24(activate, PSU)
            assert calls == [("turn_on", target)]

            async def bus_gap(_seconds):
                hass.states.async_set(target, "unavailable")
                hass.states.async_set(target, "on")
                await yield_loop(0)

            delay.side_effect = bus_gap
            assert not await coordinator._sequence_dc24(activate, PSU)
            assert coordinator.rail_feedback.report(target) is None
            assert coordinator.rail_feedback.report(old) is None
            assert calls == [("turn_on", target)]
            status(target, True)
            status(old, True)
            delay.side_effect = None

            assert not await coordinator._sequence_dc24(activate, PSU)
            assert calls == [("turn_on", target), ("turn_off", old)]
            assert hass.states.is_state(old, "off")
            assert coordinator._entity_tristate(old) is None
            status(old, False)
            assert await coordinator._sequence_dc24(activate, PSU)
            assert calls == [("turn_on", target), ("turn_off", old)]
            assert [
                (event.data["domain"], event.data["service"])
                for event in service_events
            ] == [
                ("homeassistant", "turn_on"),
                ("switch", "turn_off"),
            ]
    finally:
        await coordinator.async_cancel_actuation_tasks()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("knx", [False, True], ids=["independent-sensor", "knx"])
@pytest.mark.parametrize("activate", [True, False], ids=["to-psu", "to-dcdc"])
@pytest.mark.parametrize("boundary", ["overlap", "booking"])
@pytest.mark.parametrize(
    "report_offsets",
    [
        pytest.param((0.5,), id="fresh-renewal"),
        pytest.param((2,), id="expired"),
        pytest.param((0.5, 2), id="fresh-chain"),
        pytest.param((2, 2.5), id="expired-chain"),
    ],
)
async def test_dc24_identical_on_report_preserves_only_unbroken_freshness(
    hass, freezer, knx, activate, boundary, report_offsets
):
    """Identical target status cannot backfill a gap in its own freshness."""
    psu_witness = "binary_sensor.psu_status"
    dcdc_witness = "binary_sensor.dcdc_status"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_SUPPORT_SWITCH_DELAY_S: 3,
            "support_dc24_feedback": "2/1/31@1.1.14" if knx else psu_witness,
            "support_dcdc_feedback": "2/1/32@1.1.14" if knx else dcdc_witness,
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    c._schedule_replan = Mock()
    c.rail_feedback.start()
    calls = []
    _register_switch_services(hass, calls)
    target, old = (PSU, DCDC) if activate else (DCDC, PSU)

    def report(actor):
        if knx:
            async_dispatcher_send(
                hass,
                "knx_telegram",
                None,
                {
                    "direction": "Incoming",
                    "source": "1.1.14",
                    "destination": "2/1/31" if actor == PSU else "2/1/32",
                    "telegramtype": "GroupValueResponse",
                    "payload": 1,
                },
            )
        else:
            hass.states.async_set(psu_witness if actor == PSU else dcdc_witness, "on")

    def tick(seconds):
        freezer.tick(timedelta(seconds=seconds))

    expired = report_offsets[0] > 1
    renewed_at = None

    def renew():
        nonlocal renewed_at
        previous_offset = 0
        for offset in report_offsets:
            tick(offset - previous_offset)
            if expired and previous_offset == 0:
                assert c.rail_feedback.report(target) is None
            else:
                assert c.rail_feedback.report(target)[0] is True
            renewed_at = dt_util.utcnow()
            report(target)
            assert c.rail_feedback.report(target)[0] is True
            previous_offset = offset

    async def overlap(seconds):
        assert calls == []
        if boundary == "overlap":
            renew()
            tick(seconds - report_offsets[-1])
        else:
            tick(seconds)

    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        if boundary == "booking":
            renew()
        return durable

    try:
        hass.states.async_set(PSU, "on")
        hass.states.async_set(DCDC, "on")
        report(target)
        # The target proof expires one second into the selected boundary.
        tick(65 * 60 - (1 if boundary == "overlap" else 4))
        report(old)
        with (
            patch(
                "custom_components.battery_manager.coordinator.asyncio.sleep",
                side_effect=overlap,
            ) as first_delay,
            patch.object(c._store, "async_book_rail_off", side_effect=book),
        ):
            assert not await c._sequence_dc24(activate, PSU)
        first_delay.assert_awaited_once_with(3)

        assert renewed_at is not None
        if expired:
            assert calls == []
            saved = await c._store.async_load()
            assert old not in (saved or {}).get("support_commands_pending", {})

            async def new_overlap(seconds):
                assert calls == []
                tick(seconds)

            with patch(
                "custom_components.battery_manager.coordinator.asyncio.sleep",
                side_effect=new_overlap,
            ) as new_delay:
                # The optimistic command state is still awaiting qualified OFF.
                assert not await c._sequence_dc24(activate, PSU)
            new_delay.assert_awaited_once_with(3)
            assert dt_util.utcnow() - renewed_at >= timedelta(seconds=3)
        else:
            assert dt_util.utcnow() - renewed_at < timedelta(seconds=3)
        assert calls == [("turn_off", old)]
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "release_at_booking", [False, True], ids=["forwarder-gap", "revoked-at-booking"]
)
async def test_legacy_dc24_off_does_not_cross_generic_forwarding_gap(
    hass, release_at_booking
):
    """Legacy guarded OFF avoids yielding to the generic forwarding service."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert hass.services.has_service("homeassistant", "turn_off")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            "support_dc24_feedback": "binary_sensor.psu_status",
            "support_dcdc_feedback": "binary_sensor.dcdc_status",
        },
    )
    entry.add_to_hass(hass)
    legacy_load = ConfigSubentry(
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Legacy shared relay",
        unique_id=None,
        data=MappingProxyType({CONF_LOAD_CONTROL_SWITCH: DCDC, CONF_LOAD_POWER_W: 100}),
    )
    hass.config_entries.async_add_subentry(entry, legacy_load)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    c._schedule_replan = Mock()
    assert not c.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "on")
    hass.states.async_set("binary_sensor.psu_status", "on")
    hass.states.async_set("binary_sensor.dcdc_status", "on")
    domains = []
    relays = []

    def release():
        c.set_load_enabled(legacy_load.subentry_id, False)
        assert DCDC in c.released_load_actors()

    @callback
    def observe_dispatch(event):
        if event.data["service"] == "turn_off":
            domain = event.data["domain"]
            domains.append(domain)
            if domain == "homeassistant":
                # Real HA forwarding yields before the native service call.
                asyncio.get_running_loop().call_soon(release)

    hass.bus.async_listen(EVENT_CALL_SERVICE, observe_dispatch)

    async def switch_off(call):
        relays.append((call.context.id, DCDC in c.released_load_actors()))

    hass.services.async_register("switch", "turn_off", switch_off)
    real_book = c._store.async_book_rail_off

    async def book(entity, context, payload):
        durable = await real_book(entity, context, payload)
        assert durable
        if release_at_booking:
            release()
        return durable

    try:
        with (
            patch(
                "custom_components.battery_manager.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
            patch.object(c._store, "async_book_rail_off", side_effect=book) as booking,
        ):
            assert not await c._sequence_dc24(True, PSU)

        booking.assert_awaited_once()
        saved = await c._store.async_load()
        if release_at_booking:
            assert relays == domains == []
            assert DCDC not in saved["support_commands_pending"]
        else:
            command = saved["support_commands_pending"][DCDC]
            assert relays == [(command["context_id"], False)]
            assert domains == ["switch"]
            assert not command["on"]
    finally:
        await c.async_cancel_actuation_tasks()


async def test_dc24_does_not_confirm_undispatched_shutdown(hass):
    """A valid-looking OFF during persistence must not settle an unsent edge."""

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            "support_dcdc_feedback": "binary_sensor.dcdc",
            "support_dc24_feedback": "binary_sensor.psu",
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    c._schedule_replan = Mock()
    calls = []
    _register_switch_services(hass, calls)
    hass.states.async_set(PSU, "on")
    hass.states.async_set("binary_sensor.psu", "on")
    hass.states.async_set("binary_sensor.dcdc", "on")

    async def save(_entity, _context, _snapshot):
        hass.states.async_set("binary_sensor.dcdc", "off")
        c._rail_feedback_updated(DCDC, True)
        assert c._supply_actor_requests[DCDC].state == "booked"
        hass.states.async_set("binary_sensor.dcdc", "on")
        return True

    try:
        with (
            patch.object(c._store, "async_book_rail_off", side_effect=save),
            patch(
                "custom_components.battery_manager.coordinator.asyncio.sleep",
                new=AsyncMock(),
            ),
        ):
            assert not await c._sequence_dc24(True, PSU)
        assert calls == [("turn_off", DCDC)]
        assert c._supply_actor_requests[DCDC].state == "pending"
        assert c._entity_tristate(DCDC) is None
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.parametrize(
    ("binding", "valid"),
    [
        ("binary_sensor.dcdc", True),
        ("switch.dcdc", True),
        ("2/1/31@1.1.14", True),
        ("32/1/31@1.1.14", False),
        ("2/8/31@1.1.14", False),
        ("02/1/31@1.1.14", False),
        ("2/1/31@1.1.999", False),
        ("2/1/31", False),
        (32, False),
    ],
)
def test_rail_feedback_binding_format(binding, valid):
    from custom_components.battery_manager.rail_feedback import valid_binding

    assert valid_binding(binding) is valid


async def test_rail_feedback_requires_qualified_switch(hass, freezer):
    from homeassistant.helpers import entity_registry

    from custom_components.battery_manager.rail_feedback import RailFeedback

    registry = entity_registry.async_get(hass)
    entity = registry.async_get_or_create(
        "switch", "knx", "source", suggested_object_id="rail"
    )
    actor = entity.entity_id
    cfg = {CONF_DCDC_SWITCH: actor}
    feedback = RailFeedback(SimpleNamespace(hass=hass, raw_config=cfg))
    hass.states.async_set(actor, "on")
    assert feedback.report(actor) is None
    cfg["support_dcdc_feedback"] = actor
    assert feedback.report(actor) is None
    cfg["support_dcdc_feedback"] = "switch.other"
    assert feedback.report(actor) is None

    qualified = registry.async_get_or_create(
        "switch", "test", "target", suggested_object_id="target"
    )
    cfg[CONF_DCDC_SWITCH] = cfg["support_dcdc_feedback"] = qualified.entity_id
    hass.states.async_set(qualified.entity_id, "on")
    assert feedback.report(qualified.entity_id)[0] is True
    freezer.tick(timedelta(minutes=66))
    assert feedback.report(qualified.entity_id) is None


@pytest.mark.parametrize(
    ("binding", "duplicate"),
    [
        ("input_boolean.fake", False),
        ("32/1/32@1.1.14", False),
        ("binary_sensor.shared_rail", True),
        ("2/1/32@1.1.14", True),
    ],
)
async def test_invalid_or_shared_legacy_rail_witness_cannot_authorize_off(
    hass, binding, duplicate
):
    psu_witness = binding if duplicate else "binary_sensor.psu_status"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            "support_dcdc_feedback": binding,
            "support_dc24_feedback": psu_witness,
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    c._schedule_replan = Mock()
    c._debounced_fast_update = AsyncMock()
    c.rail_feedback.start()
    calls = []
    _register_switch_services(hass, calls)
    hass.states.async_set(DCDC, "on")
    hass.states.async_set(PSU, "on")
    if "@" in binding:
        group, device = binding.split("@")
        async_dispatcher_send(
            hass,
            "knx_telegram",
            None,
            {
                "direction": "Incoming",
                "source": device,
                "destination": group,
                "telegramtype": "GroupValueResponse",
                "payload": 1,
            },
        )
    else:
        hass.states.async_set(binding, "on")
    if not duplicate:
        hass.states.async_set(psu_witness, "on")

    try:
        with patch(
            "custom_components.battery_manager.rail_transfer.asyncio.sleep",
            new=AsyncMock(),
        ) as overlap:
            await c._sequence_dc24(False, PSU)
        assert ("turn_off", PSU) not in calls
        overlap.assert_not_awaited()
        assert c.rail_feedback.report(DCDC) is None
        assert c._entity_tristate(DCDC) is None
        by_role = {row["role"]: row for row in c.rail_feedback.diagnostics()}
        assert by_role["support_dcdc_feedback"]["status"] == "feedback_ineligible"
        if duplicate:
            assert c.rail_feedback.report(PSU) is None
            assert by_role["support_dc24_feedback"]["status"] == "feedback_ineligible"
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("interrupt", ["owner", "shutdown", "cancel", "successor"])
async def test_booked_knx_retry_withdrawn_before_dispatch(hass, freezer, interrupt):
    from custom_components.battery_manager.actor_ownership import SUPPLY_OWNER
    from custom_components.battery_manager.load_actuation import ActorRequest
    from custom_components.battery_manager.runtime_restore import supply

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_INVERTER_LIMIT_ENTITY: "number.limit",
            "support_dcdc_feedback": "2/1/32@1.1.14",
        },
    )
    entry.add_to_hass(hass)
    shared = ConfigSubentry(
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Legacy shared relay",
        unique_id=None,
        data=MappingProxyType({CONF_LOAD_CONTROL_SWITCH: DCDC, CONF_LOAD_POWER_W: 100}),
    )
    hass.config_entries.async_add_subentry(entry, shared)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    c._schedule_replan = Mock()
    c._debounced_fast_update = AsyncMock()
    c._start_planning_protection = Mock()
    c.rail_feedback.start()
    calls = []
    _register_switch_services(hass, calls, dead_entities=(DCDC,))
    hass.states.async_set(DCDC, "off")
    prior = ActorRequest(True, dt_util.utcnow(), context_id=Context().id)
    c._supply_actor_requests[DCDC] = prior
    freezer.tick(timedelta(seconds=35))
    async_dispatcher_send(
        hass,
        "knx_telegram",
        None,
        {
            "direction": "Incoming",
            "source": "1.1.14",
            "destination": "2/1/32",
            "telegramtype": "GroupValueResponse",
            "payload": 0,
        },
    )
    assert prior.state == "on_unmet"
    assert c._switch_entity_owned(DCDC, True, SUPPLY_OWNER)
    original = c._persistent_payload()["support_commands_pending"][DCDC]
    book = c._store.async_book_knx_on_retry
    booked_contexts = []
    successor = None
    expected_record = original

    async def book_then_interrupt(entity, context, payload):
        nonlocal expected_record, successor
        assert await book(entity, context, payload)
        saved = await c._store.async_load()
        assert saved["support_commands_pending"][DCDC]["context_id"] == context
        booked_contexts.append(context)
        if interrupt == "owner":
            c.set_load_enabled(shared.subentry_id, False)
            assert not c._switch_entity_owned(DCDC, True, SUPPLY_OWNER)
        elif interrupt == "shutdown":
            c._actuation_shutdown = True
        elif interrupt == "successor":
            # Recover another owner's newer command before the old booking
            # resumes. The actual Store and restore path carry its context.
            expected_record = {
                **original,
                "at": dt_util.utcnow().isoformat(),
                "context_id": Context().id,
                "state": "pending",
            }
            saved["support_commands_pending"][DCDC] = expected_record
            await c._store.async_save(saved)
            supply(c, await c._store.async_load())
            successor = c._supply_actor_requests[DCDC]
            assert successor.context_id == expected_record["context_id"]
        else:
            raise asyncio.CancelledError
        return True

    try:
        with patch.object(c._store, "async_book_knx_on_retry", book_then_interrupt):
            if interrupt == "cancel":
                with pytest.raises(asyncio.CancelledError):
                    await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
            else:
                assert not await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
        assert len(booked_contexts) == 1
        assert calls == []
        assert c._supply_actor_requests[DCDC] is (successor or prior)
        restored = await c._store.async_load()
        assert restored["support_commands_pending"][DCDC] == expected_record
        assert not c._store._booking_lock.locked()
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.parametrize(
    (
        "prior_target",
        "prior_state",
        "report_age",
        "qualified",
        "outcome",
        "continuity_loss",
    ),
    [
        (True, "pending", 31, True, "on_unmet", None),
        (True, "pending", 31, True, "on_unmet", "knx_disconnect"),
        (True, "service_failed", 31, True, "on_unmet", "restart"),
        (True, "dispatching_on", 31, True, "dispatching_on", None),
        (True, "pending", 10, True, "pending", None),
        (True, "pending", 301, True, "pending", None),
        (True, "pending", 31, False, "pending", None),
        (False, "pending", 31, True, "pending", None),
    ],
)
async def test_knx_dcdc_reports_off_after_unconfirmed_on(
    hass,
    freezer,
    prior_target,
    prior_state,
    report_age,
    qualified,
    outcome,
    continuity_loss,
):
    """An unmet ON allows policy recovery and still blocks manual handover."""
    from homeassistant.exceptions import HomeAssistantError, ServiceNotFound

    from custom_components.battery_manager.actor_ownership import SUPPLY_OWNER
    from custom_components.battery_manager.load_actuation import ActorRequest

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_INVERTER_LIMIT_ENTITY: "number.limit",
            "support_dc24_feedback": "2/1/31@1.1.14",
            "support_dcdc_feedback": "2/1/32@1.1.14",
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    c._schedule_replan = Mock()
    c.rail_feedback.start()
    calls = []
    _register_switch_services(hass, calls, dead_entities=(DCDC,))
    hass.states.async_set(DCDC, "off")
    hass.states.async_set(PSU, "on")
    prior = ActorRequest(prior_target, dt_util.utcnow(), prior_state)
    c._supply_actor_requests[DCDC] = prior

    def status(on, *, source="1.1.14", group="2/1/32"):
        async_dispatcher_send(
            hass,
            "knx_telegram",
            None,
            {
                "direction": "Incoming",
                "telegramtype": "GroupValueResponse",
                "source": source,
                "destination": group,
                "payload": int(on),
            },
        )

    try:
        freezer.tick(timedelta(seconds=1))
        status(not prior_target, source="1.1.14" if qualified else "1.1.99")
        freezer.tick(timedelta(seconds=report_age))
        c._rail_feedback_updated(DCDC, False)
        assert prior.state == outcome
        if outcome != "on_unmet":
            assert c._entity_tristate(DCDC) is None
            return
        assert c._entity_tristate(DCDC) is False
        assert (
            c._persistent_payload()["support_commands_pending"][DCDC]["state"]
            == "on_unmet"
        )
        with pytest.raises(HomeAssistantError):
            c._ensure_support_commands_settled([DCDC])

        # Current policy needs the grid source. Its overlap finishes without
        # inventing a fresh OFF at the converter or calling its service.
        status(True, group="2/1/31")
        with patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            new=AsyncMock(),
        ):
            assert await c._sequence_dc24(True, PSU) is True
        assert calls == []
        assert c._supply_actor_requests[DCDC] is prior

        assert c.rail_feedback.invalidate_connection(DCDC)
        assert not await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
        assert c._supply_actor_requests[DCDC] is prior

        freezer.tick(timedelta(seconds=1))
        status(False)

        for failure in (None, OSError("no receipt for retry")):
            with patch.object(
                c._store,
                "async_book_knx_on_retry",
                return_value=False,
                side_effect=failure,
            ):
                assert not await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
            assert calls == []
            assert c._supply_actor_requests[DCDC] is prior

        async def unavailable(_call):
            raise ServiceNotFound("homeassistant", "turn_on")

        hass.services.async_register("homeassistant", "turn_on", unavailable)
        assert not await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
        assert c._supply_actor_requests[DCDC] is prior
        _register_switch_services(hass, calls, dead_entities=(DCDC,))

        # If policy later needs the converter, an actual new ON can be sent.
        assert await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
        assert calls == [("turn_on", DCDC)]
        assert c._supply_actor_requests[DCDC] is not prior
        assert c._supply_actor_requests[DCDC].state == "pending"
        assert c._entity_tristate(DCDC) is None
        freezer.tick(timedelta(seconds=1))
        status(True)
        assert c._entity_tristate(DCDC) is True
        assert c._supply_actor_requests[DCDC].state == "confirmed"
        assert c._persistent_payload()["support_commands_pending"][DCDC][
            "knx_on_retried"
        ]
        with pytest.raises(HomeAssistantError):
            c._ensure_support_commands_settled([DCDC])
        assert not await c._switch_entity(DCDC, False, actor_owner=SUPPLY_OWNER)

        # A failed durable booking cannot replace the original confirmed ON
        # or allow the next OFF to skip the overlap.
        confirmed = c._supply_actor_requests[DCDC]
        with (
            patch.object(
                c._store, "async_book_rail_off", side_effect=OSError("disk full")
            ),
            patch.object(
                c._store,
                "async_cancel_rail_off",
                side_effect=OSError("no cancellation receipt"),
            ),
        ):
            c._save_persistent_state.reset_mock()
            assert not await c._switch_entity(
                DCDC, False, actor_owner=SUPPLY_OWNER, may_dispatch=lambda: True
            )
            assert calls == [("turn_on", DCDC)]
            assert c._supply_actor_requests[DCDC] is confirmed
            assert c._save_persistent_state.call_count >= 2
            assert c._persistent_payload()["support_commands_pending"][DCDC][
                "knx_on_retried"
            ]

        # Only the usual automatic rail sequence can resynchronize the
        # receiver after a repeated ON, and waits for a fresh KNX OFF.
        freezer.tick(timedelta(seconds=1))
        status(True, group="2/1/31")
        with patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            new=AsyncMock(),
        ):
            assert not await c._sequence_dc24(True, PSU)
        assert calls[-1] == ("turn_off", DCDC)
        with pytest.raises(HomeAssistantError):
            c._ensure_support_commands_settled([DCDC])
        if continuity_loss is not None:
            saved = c._persistent_payload()
            assert c.rail_feedback.invalidate_connection(DCDC)
            if continuity_loss == "restart":
                c._supply_actor_requests.clear()
                with patch.object(c._store, "async_load", return_value=saved):
                    await c.async_load_persistent_state()
            freezer.tick(timedelta(seconds=1))
            status(False)
            assert c._entity_tristate(DCDC) is False
            with pytest.raises(HomeAssistantError):
                c._ensure_support_commands_settled([DCDC])
            return
        freezer.tick(timedelta(seconds=1))
        status(False)
        c._ensure_support_commands_settled([DCDC])
        assert DCDC not in c._persistent_payload()["support_commands_pending"]
        assert hass.states.is_state(PSU, "on")
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("coordinated", [False, True])
@pytest.mark.parametrize(
    "renew_after",
    [1, 2, "target-removed", "owner-released"],
    ids=["on-limit", "after-limit", "target-removed", "owner-released"],
)
async def test_grid_freshness_remains_required_during_durable_rail_off(
    hass, freezer, coordinated, renew_after
):
    """Use the actual automatic owners, the production delay and durable OFF."""
    grid = "binary_sensor.grid"
    psu_witness = "binary_sensor.psu_status"
    dcdc_witness = "binary_sensor.dcdc_status"
    limit = "number.discharge_limit"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_SUPPORT_SWITCH_DELAY_S: DEFAULT_CONFIG[CONF_SUPPORT_SWITCH_DELAY_S],
            CONF_RESERVE_GRID_ENTITY: grid,
            CONF_RESERVE_MODE: "active",
            CONF_RESERVE_TRANSFER_VERIFIED: True,
            CONF_INVERTER_LIMIT_ENTITY: limit if coordinated else None,
            "support_dc24_feedback": psu_witness,
            "support_dcdc_feedback": dcdc_witness,
        },
    )
    entry.add_to_hass(hass)
    if renew_after == "owner-released":
        shared = ConfigSubentry(
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Legacy shared relay",
            unique_id=None,
            data=MappingProxyType(
                {CONF_LOAD_CONTROL_SWITCH: DCDC, CONF_LOAD_POWER_W: 100}
            ),
        )
        hass.config_entries.async_add_subentry(entry, shared)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    c._schedule_replan = Mock()
    c.rail_feedback.start()
    calls = []

    async def turn_off(call):
        assert call.data["entity_id"] == DCDC
        calls.append(("turn_off", DCDC))
        hass.states.async_set(DCDC, "off", context=call.context)
        hass.states.async_set(dcdc_witness, "off")

    async def turn_on(call):
        entity = call.data["entity_id"]
        calls.append(("turn_on", entity))
        hass.states.async_set(entity, "on", context=call.context)
        hass.states.async_set(psu_witness if entity == PSU else dcdc_witness, "on")

    async def set_limit(call):
        calls.append(("set_value", call.data["value"]))
        hass.states.async_set(limit, str(call.data["value"]), context=call.context)

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    hass.services.async_register("number", "set_value", set_limit)
    hass.states.async_set(limit, "2300")
    hass.states.async_set("sensor.test_soc", "80")
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")
    hass.states.async_set(psu_witness, "off")
    hass.states.async_set(dcdc_witness, "on")
    hass.states.async_set(grid, "on")
    delay = DEFAULT_CONFIG[CONF_SUPPORT_SWITCH_DELAY_S]
    freezer.tick(timedelta(seconds=29 - delay))

    real_sleep = asyncio.sleep

    async def overlap(seconds):
        if seconds != delay:
            await real_sleep(seconds)
            return
        assert hass.states.is_state(psu_witness, "on")
        assert hass.states.is_state(dcdc_witness, "on")
        freezer.tick(timedelta(seconds=seconds))
        if renew_after == "target-removed":
            hass.states.async_remove(psu_witness)

    persist = c._store._async_write_data
    bookings = []

    async def write(data):
        await persist(data)
        command = data.get("data", {}).get("support_commands_pending", {}).get(DCDC)
        if command is not None and command["state"] == "pending":
            bookings.append(command["context_id"])
            assert c._reserve_grid_available() is True
            assert hass.states.is_state(dcdc_witness, "on")
            if renew_after == "owner-released":
                c.set_load_enabled(shared.subentry_id, False)
                assert DCDC in c.released_load_actors()
                return
            freezer.tick(timedelta(seconds=renew_after))
            assert c._reserve_grid_available() is (True if renew_after == 1 else None)
            hass.states.async_set(grid, "on")
            assert c._reserve_grid_available() is True

    try:
        with (
            patch(
                "custom_components.battery_manager.coordinator.asyncio.sleep",
                side_effect=overlap,
            ) as sleep,
            patch.object(c._store, "_async_write_data", write),
        ):
            desired = {"dc24": True, "dc48": False}
            if coordinated:
                await c._execute_coordinated_support(
                    desired, False, c.build_system_config(), dt_util.now()
                )
            else:
                await c._async_execute_support_switching(desired, None, None)
        assert sum(call.args == (delay,) for call in sleep.await_args_list) == 1
        assert len(bookings) == (0 if renew_after == "target-removed" else 1)
        assert hass.states.is_state(PSU, "on")
        expected = [("turn_on", DCDC), ("set_value", 0)] if coordinated else []
        expected.append(("turn_on", PSU))
        if renew_after == 1:
            expected.append(("turn_off", DCDC))
            assert c._support_state["dc24"]
            assert hass.states.is_state(dcdc_witness, "off")
        else:
            request = c._supply_actor_requests.get(DCDC)
            assert request is None or (request.desired and request.state == "confirmed")
            assert hass.states.is_state(dcdc_witness, "on")
            saved = await c._store.async_load()
            saved_request = (saved or {}).get("support_commands_pending", {}).get(DCDC)
            assert saved_request is None or saved_request["on"] is True
        assert calls == expected
        assert not c._switch_lock.locked()
        assert not c._store._booking_lock.locked()
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.parametrize("measured", ["off", "on", "unavailable"])
async def test_unsettled_converter_stop_keeps_the_other_supply_on(hass, measured):
    """No second OFF, reverse handover or ON on an unconfirmed channel."""
    from custom_components.battery_manager.actor_ownership import SUPPLY_OWNER

    feedback = "binary_sensor.converter"
    entry = MockConfigEntry(
        domain=DOMAIN, data={**ENTRY_DATA, "support_dcdc_feedback": feedback}
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    calls = []
    _register_switch_services(hass, calls)
    hass.states.async_set(PSU, "on")
    hass.states.async_set(DCDC, "on")
    hass.states.async_set(feedback, measured)
    c._unconfirmed_dcdc_off.add("unreported-stop")
    try:
        assert not await c._switch_entity(PSU, False, actor_owner=SUPPLY_OWNER)
        assert not await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
        assert await c._switch_entity(DCDC, False, actor_owner=SUPPLY_OWNER) is (
            measured == "off"
        )
        assert c._unconfirmed_dcdc_off == {"unreported-stop"}
        assert not calls and hass.states.is_state(PSU, "on")
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.parametrize(
    ("lost_proof", "requires_inverter"),
    [("grid", False), ("missing_limit", True), ("lost_limit", True)],
)
async def test_prepare_rail_overlap_keeps_converter_on_without_proof(
    hass, freezer, lost_proof, requires_inverter
):
    """The rail sequence checks the actual proof after the new source reports."""
    grid = "binary_sensor.grid"
    limit = "number.discharge_limit"
    psu_witness = "binary_sensor.psu_status"
    dcdc_witness = "binary_sensor.dcdc_status"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_RESERVE_GRID_ENTITY: grid,
            CONF_INVERTER_LIMIT_ENTITY: None
            if lost_proof == "missing_limit"
            else limit,
            "support_dc24_feedback": psu_witness,
            "support_dcdc_feedback": dcdc_witness,
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    calls = []
    hass.states.async_set(PSU, "off")
    hass.states.async_set(DCDC, "on")
    hass.states.async_set(psu_witness, "off")
    hass.states.async_set(dcdc_witness, "on")
    hass.states.async_set(grid, "on")
    if lost_proof != "missing_limit":
        hass.states.async_set(limit, "0")

    async def turn_on(call):
        assert call.data["entity_id"] == PSU
        calls.append(("turn_on", PSU))
        if lost_proof == "grid":
            # The first grid report ages out while the PSU contactor closes.
            freezer.tick(timedelta(seconds=31))
            hass.states.async_set(dcdc_witness, "on")
        else:
            freezer.tick(timedelta(seconds=1))
            if lost_proof == "lost_limit":
                hass.states.async_set(limit, "unavailable")
        hass.states.async_set(PSU, "on", context=call.context)
        hass.states.async_set(psu_witness, "on")

    async def turn_off(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        hass.states.async_set(entity, "off", context=call.context)
        hass.states.async_set(dcdc_witness, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    try:
        assert c._reserve_grid_available() is True
        with patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            new=AsyncMock(),
        ) as overlap_wait:
            assert not await c._sequence_dc24(
                True, PSU, require_inverter_block=requires_inverter
            )
        overlap_wait.assert_not_awaited()
        assert c._supply_actor_requests[PSU].state == "confirmed"
        assert DCDC not in c._supply_actor_requests
        assert hass.states.is_state(psu_witness, "on")
        assert hass.states.is_state(dcdc_witness, "on")
        assert calls == [("turn_on", PSU)]
    finally:
        await c.async_cancel_actuation_tasks()


async def test_failed_converter_on_keeps_confirmed_knx_retry_in_journal(hass, freezer):
    """Registry rejection of a later ON does not erase the earlier retry proof."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.battery_manager.actor_ownership import SUPPLY_OWNER

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_INVERTER_LIMIT_ENTITY: "number.discharge_limit",
            "support_dc24_feedback": "2/1/31@1.1.14",
            "support_dcdc_feedback": "2/1/32@1.1.14",
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    c._schedule_replan = Mock()
    calls = []
    _register_switch_services(hass, calls, dead_entities=(DCDC,))
    hass.states.async_set(DCDC, "off")
    hass.states.async_set(PSU, "on")

    def status(group, on):
        async_dispatcher_send(
            hass,
            "knx_telegram",
            None,
            {
                "direction": "Incoming",
                "telegramtype": "GroupValueResponse",
                "source": "1.1.14",
                "destination": group,
                "payload": int(on),
            },
        )

    try:
        status("2/1/31", True)
        status("2/1/32", False)
        assert await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
        freezer.tick(timedelta(seconds=35))
        status("2/1/31", True)
        status("2/1/32", False)
        assert c._supply_actor_requests[DCDC].state == "on_unmet"
        assert await c._switch_entity(DCDC, True, actor_owner=SUPPLY_OWNER)
        freezer.tick(timedelta(seconds=1))
        status("2/1/32", True)
        previous = c._supply_actor_requests[DCDC]
        assert previous.state == "confirmed" and previous.knx_on_retried

        # A foreign converter stop makes the next handback need ON again.
        freezer.tick(timedelta(seconds=1))
        status("2/1/32", False)
        assert c._entity_tristate(DCDC) is False
        hass.services.async_remove("homeassistant", "turn_on")
        assert not await c._sequence_dc24(False, PSU)

        assert c._supply_actor_requests[DCDC] is previous
        retained = c._persistent_payload()["support_commands_pending"][DCDC]
        assert retained["context_id"] == previous.context_id
        assert retained["knx_on_retried"]
        with pytest.raises(HomeAssistantError, match="Wait for the previous"):
            c._ensure_support_commands_settled([DCDC])
        await c.async_flush_persistent_state()
        saved = await c._store.async_load()
        assert saved["support_commands_pending"][DCDC] == retained
        assert calls == [("turn_on", DCDC), ("turn_on", DCDC)]
        assert hass.states.is_state(PSU, "on")
    finally:
        await c.async_cancel_actuation_tasks()


async def test_psu_off_requires_both_converter_stop_contexts(hass, freezer):
    """A delayed OFF settles one command, and only the final receipt unlocks PSU."""
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.battery_manager.actor_ownership import SUPPLY_OWNER

    grid = "binary_sensor.grid"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**ENTRY_DATA, CONF_RESERVE_GRID_ENTITY: grid},
    )
    entry.add_to_hass(hass)
    # While restoring control, the dispatcher must reconcile physical reports
    # itself, since the operational state listeners have not yet started.
    c = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    hass.states.async_set(grid, "on")
    hass.states.async_set(DCDC, "on")
    hass.states.async_set(PSU, "on")
    stops = []

    async def turn_off(call):
        entity = call.data["entity_id"]
        stops.append((entity, call.context))
        if len(stops) == 1:
            raise HomeAssistantError("converter response timed out")
        if entity == PSU:
            hass.states.async_set(PSU, "off", context=call.context)

    hass.services.async_register("homeassistant", "turn_off", turn_off)
    try:
        assert not await c._switch_entity(DCDC, False, actor_owner=SUPPLY_OWNER)
        freezer.tick(timedelta(seconds=1))
        assert await c._switch_entity(DCDC, False, actor_owner=SUPPLY_OWNER)
        assert [entity for entity, _ in stops] == [DCDC, DCDC]
        first, retry = (context for _, context in stops)
        assert c._unconfirmed_dcdc_off == {first.id, retry.id}

        freezer.tick(timedelta(seconds=1))
        hass.states.async_set(DCDC, "off", context=first)
        assert not await c._switch_entity(PSU, False, actor_owner=SUPPLY_OWNER)
        assert c._unconfirmed_dcdc_off == {retry.id}
        assert hass.states.is_state(PSU, "on")
        assert [entity for entity, _ in stops] == [DCDC, DCDC]

        freezer.tick(timedelta(seconds=1))
        hass.states.async_set(DCDC, "off", {"device_report": 2}, context=retry)
        assert await c._switch_entity(PSU, False, actor_owner=SUPPLY_OWNER)
        assert not c._unconfirmed_dcdc_off
        assert hass.states.is_state(DCDC, "off")
        assert hass.states.is_state(PSU, "off")
        assert [entity for entity, _ in stops] == [DCDC, DCDC, PSU]
    finally:
        await c.async_cancel_actuation_tasks()


@pytest.mark.parametrize("binding", [DC48, "switch.previous_psu", None])
@pytest.mark.parametrize("feedback", ["on", "off", "unknown"])
async def test_legacy_ownership_requires_matching_psu_binding(hass, binding, feedback):
    """BM-ENER-005: never grant ownership by a voltage label alone."""
    from custom_components.battery_manager import runtime_restore

    calls = []
    c = await _setup(hass, calls, extra_data={CONF_SUPPORT_DC48_SWITCH: DC48})
    c._listeners_setup = False
    c._support_state["dc48"] = True
    c._support_manual["dc48"] = False
    saved = c._persistent_payload()
    assert saved["support_bindings"]["dc48"] == DC48
    if binding is None:
        saved.pop("support_bindings")
    else:
        saved["support_bindings"]["dc48"] = binding
    saved["dc48_ctrl_caused_off"] = True
    runtime_restore.supply(c, saved)
    assert c._support_state["dc48"] is (binding == DC48)
    assert not c._dc48_ctrl_caused_off
    hass.states.async_set(DC48, feedback)
    calls.clear()
    c._update_support_modes()
    assert c._support_manual["dc48"] is (feedback == "on" and binding != DC48)
    if feedback != "on" and binding != DC48:
        assert not c._support_state["dc48"]
        hass.states.async_set(DC48, "on")
        c._update_support_modes()
        assert c._support_manual["dc48"]
    assert ("turn_off", DC48) not in calls
