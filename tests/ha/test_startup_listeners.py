"""Startup restores actor ownership before allowing protection and planning."""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigEntries
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48
from test_coordinator import ENTRY_DATA, _set_input_states

from custom_components.battery_manager.appliance_runtime import ApplianceRuntime
from custom_components.battery_manager.archive_storage import ArchiveStorage
from custom_components.battery_manager.cascade_manager import CascadeManager
from custom_components.battery_manager.const import (
    CONF_DCDC_SWITCH,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    DOMAIN,
)
from custom_components.battery_manager.coordinator import (
    BatteryManagerCoordinator,
    _RuntimeStore,
)
from custom_components.battery_manager.operation_archive import OperationArchive
from custom_components.battery_manager.operation_recorder import OperationRecorder


def record_switches(hass, calls):
    async def switch(call):
        on = call.service == "turn_on"
        entity = call.data["entity_id"]
        calls.append((entity, on))
        hass.states.async_set(entity, "on" if on else "off")

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("homeassistant", service, switch)


def hold_platform_setup(monkeypatch, release):
    """Keep these protection scenarios ahead of the first economic plan."""
    forward = ConfigEntries.async_forward_entry_setups

    async def blocked(manager, entry, platforms):
        await release.wait()
        return await forward(manager, entry, platforms)

    monkeypatch.setattr(ConfigEntries, "async_forward_entry_setups", blocked)


async def test_boot_protects_only_after_handover_while_archive_loads(hass, monkeypatch):
    _set_input_states(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_RESERVE_MODE: "off",
            CONF_INVERTER_LIMIT_ENTITY: LIMIT,
            CONF_INVERTER_BLOCK_SWITCH: BLOCK,
            CONF_SUPPORT_DC24_SWITCH: PSU24,
            CONF_SUPPORT_DC48_SWITCH: PSU48,
            "support_dc24_feedback": "2/1/1@1.1.1",
        },
        version=2,
    )
    entry.add_to_hass(hass)
    hass.states.async_set(PSU48, "off")
    hass.states.async_set(PSU24, "on")
    hass.states.async_set(LIMIT, "2300")
    hass.states.async_set(BLOCK, "off")
    calls = []

    async def set_limit(call):
        target = call.data["value"]
        calls.append((LIMIT, target))
        hass.states.async_set(LIMIT, str(target))
        hass.states.async_set(BLOCK, "on" if target == 0 else "off")

    hass.services.async_register("number", "set_value", set_limit)
    record_switches(hass, calls)
    in_runtime, release_runtime = asyncio.Event(), asyncio.Event()
    in_handover, release_handover = asyncio.Event(), asyncio.Event()
    in_archive, release_archive = asyncio.Event(), asyncio.Event()
    legacy = OperationArchive(hass.config.time_zone).snapshot()
    request_at = dt_util.utcnow().isoformat()
    original_load = Store.async_load

    async def load(store):
        c = getattr(entry, "runtime_data", None)
        if c is not None and store is c._support_handover_store:
            in_handover.set()
            await release_handover.wait()
            return {"dc48": [PSU48, None]}
        if c is not None and store is c._store:
            in_runtime.set()
            await release_runtime.wait()
            return {
                "operation_history": legacy,
                "support_commands_pending": {PSU24: {"on": True, "at": request_at}},
            }
        return await original_load(store)

    async def load_archive(_storage):
        in_archive.set()
        await release_archive.wait()
        return None

    plan = AsyncMock(return_value={"valid": True})
    save = Mock()
    monkeypatch.setattr(Store, "async_load", load)
    monkeypatch.setattr(_RuntimeStore, "async_delay_save", save)
    monkeypatch.setattr(ArchiveStorage, "async_load", load_archive)
    monkeypatch.setattr(BatteryManagerCoordinator, "_async_update_data_serial", plan)
    hold_platform_setup(monkeypatch, release_archive)
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    try:
        await in_runtime.wait()
        await _export_must_be_unavailable(hass)
        c = entry.runtime_data
        hass.states.async_set("sensor.test_soc", "6")
        await hass.async_block_till_done()
        assert calls == []
        assert c._planning_protection_task is None
        save.assert_not_called()
        release_runtime.set()

        await in_handover.wait()
        async_dispatcher_send(
            hass,
            "knx_telegram",
            None,
            {
                "direction": "Incoming",
                "telegramtype": "GroupValueResponse",
                "source": "1.1.1",
                "destination": "2/1/1",
                "payload": 1,
            },
        )
        hass.states.async_set("sensor.test_soc", "5")
        hass.states.async_set("sensor.pv_today", "2")
        await hass.async_block_till_done()
        assert calls == []
        assert c._planning_protection_task is None
        assert not c.voltage_gate.ready
        assert c.rail_feedback.report(PSU24)[0] is True
        assert c._supply_actor_requests[PSU24].state == "pending"
        save.assert_not_called()
        plan.assert_not_awaited()

        release_handover.set()
        await in_archive.wait()
        assert c.support_handed_over("dc48")
        assert c._supply_actor_requests[PSU24].state == "confirmed"
        assert c.voltage_gate.ready
        await c._planning_protection_task
        assert (LIMIT, 0) in calls
        assert not any(entity == PSU48 for entity, _ in calls)
        c._save_persistent_state()
        payload, _ = save.call_args.args
        assert payload()["operation_history"] == legacy

        hass.states.async_set("sensor.test_soc", "4")
        hass.states.async_set("sensor.pv_today", "3")
        await hass.async_block_till_done()
        await c._planning_protection_task
        assert not any(entity == PSU48 for entity, _ in calls)
        assert c._debounce_task is None
        await c.async_request_refresh()
        await c.async_refresh()
        plan.assert_not_awaited()
    finally:
        release_runtime.set()
        release_handover.set()
        release_archive.set()
        assert await setup

    await c._initial_refresh_task
    plan.assert_awaited_once()
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    "event",
    [
        "grid_loss",
        "grid_loss_during_protection",
        "rail_loss",
        "rail_loss_grid_stale",
        "rail_dark_at_start",
    ],
)
async def test_rail_protection_while_archive_loads(hass, monkeypatch, freezer, event):
    _set_input_states(hass)
    hass.states.async_set("sensor.test_soc", "80")
    grid = "binary_sensor.grid"
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_RESERVE_MODE: "active",
            CONF_RESERVE_GRID_ENTITY: grid,
            CONF_RESERVE_TRANSFER_VERIFIED: True,
            CONF_INVERTER_LIMIT_ENTITY: LIMIT,
            CONF_INVERTER_BLOCK_SWITCH: BLOCK,
            CONF_SUPPORT_DC24_SWITCH: PSU24,
            CONF_DCDC_SWITCH: DCDC,
            CONF_SUPPORT_SWITCH_DELAY_S: 0,
        },
        version=2,
    )
    entry.add_to_hass(hass)
    hass.states.async_set(grid, "on")
    hass.states.async_set(PSU24, "off" if event == "rail_dark_at_start" else "on")
    hass.states.async_set(DCDC, "off")
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")
    in_archive, release_archive = asyncio.Event(), asyncio.Event()
    initial_checked, release_initial = asyncio.Event(), asyncio.Event()
    calls = []
    record_switches(hass, calls)

    async def load_archive(_storage):
        in_archive.set()
        await release_archive.wait()
        return None

    if event == "grid_loss_during_protection":
        protection = BatteryManagerCoordinator._async_planning_protection

        async def hold_initial_protection(c):
            await protection(c)
            initial_checked.set()
            await release_initial.wait()

        monkeypatch.setattr(
            BatteryManagerCoordinator,
            "_async_planning_protection",
            hold_initial_protection,
        )

    plan = AsyncMock(return_value={"valid": True})
    monkeypatch.setattr(ArchiveStorage, "async_load", load_archive)
    monkeypatch.setattr(BatteryManagerCoordinator, "_async_update_data_serial", plan)
    hold_platform_setup(monkeypatch, release_archive)
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    try:
        await in_archive.wait()
        c = entry.runtime_data
        initial = c._planning_protection_task
        if event == "grid_loss_during_protection":
            await initial_checked.wait()
        else:
            await initial

        if event == "rail_loss_grid_stale":
            freezer.tick(timedelta(seconds=31))
            assert c._reserve_grid_available() is None
        if event != "rail_dark_at_start":
            assert calls == []
            hass.states.async_set(
                grid if event.startswith("grid_loss") else PSU24, "off"
            )
            await hass.async_block_till_done()
            if event == "grid_loss_during_protection":
                assert c._planning_protection_task is initial
                assert calls == []
                release_initial.set()
            else:
                assert c._planning_protection_task is not initial
        await c._planning_protection_task
        assert c._switch_task is not None
        await c._switch_task

        assert calls[0] == (DCDC, True)
        assert hass.states.is_state(DCDC, "on")
        if not event.startswith("grid_loss"):
            assert calls == [(DCDC, True)]
            assert hass.states.is_state(PSU24, "off")
        if event == "rail_loss_grid_stale":
            assert c._coordinated_support_diag["reason"] == "grid_supply_unavailable"
        assert c._debounce_task is None
        plan.assert_not_awaited()
    finally:
        release_initial.set()
        release_archive.set()
        assert await setup

    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("owner", "method", "restored"),
    [
        pytest.param(_RuntimeStore, "async_load", False, id="runtime"),
        pytest.param(
            BatteryManagerCoordinator,
            "async_recover_power_calibration",
            True,
            id="calibration",
        ),
        pytest.param(
            CascadeManager, "async_recover_terminal_tests", True, id="cascade"
        ),
        pytest.param(ConfigEntries, "async_forward_entry_setups", True, id="platforms"),
    ],
)
async def test_stop_during_startup_aborts_setup(
    hass, monkeypatch, owner, method, restored
):
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    entered, release = asyncio.Event(), asyncio.Event()
    appliances, recorder, learning = Mock(), Mock(), Mock()
    monkeypatch.setattr(ApplianceRuntime, "start", appliances)
    monkeypatch.setattr(OperationRecorder, "start", recorder)
    monkeypatch.setattr(BatteryManagerCoordinator, "async_setup_learning", learning)

    async def wait(_owner, *_args):
        entered.set()
        await release.wait()
        return None

    monkeypatch.setattr(owner, method, wait)
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    try:
        await entered.wait()
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert entry.runtime_data._actuation_shutdown
    finally:
        release.set()
        assert not await setup

    c = entry.runtime_data
    assert c._unsub_state_listener is None
    assert c.live_ac._cancel is None
    assert c._initial_refresh_task is None
    if restored:
        appliances.assert_called_once()
        recorder.assert_called_once()
    else:
        appliances.assert_not_called()
        recorder.assert_not_called()
    learning.assert_not_called()


async def test_setup_failure_unsubscribes_after_control_started(hass, monkeypatch):
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)

    async def fail(c):
        assert c.voltage_gate.ready
        assert c._listeners_setup
        raise ValueError("setup failed after control was restored")

    monkeypatch.setattr(
        BatteryManagerCoordinator, "async_recover_power_calibration", fail
    )
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.entry_id not in hass.data.get(DOMAIN, {})
    await _export_must_be_unavailable(hass)
    c = entry.runtime_data
    assert c._unsub_state_listener is None
    assert c.live_ac._cancel is None
    assert c._initial_refresh_task is None
    protect = Mock()
    monkeypatch.setattr(c, "_start_planning_protection", protect)
    hass.states.async_set("sensor.test_soc", "5")
    await hass.async_block_till_done()
    protect.assert_not_called()


async def _export_must_be_unavailable(hass):
    from homeassistant.exceptions import ServiceValidationError

    from custom_components.battery_manager.const import SERVICE_EXPORT_HOURLY_DETAILS

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, {}, blocking=True
        )
    assert err.value.translation_key == "entry_not_setup"


async def test_duplicate_cannot_take_over_during_disable(hass, monkeypatch):
    from homeassistant.config_entries import ConfigEntryDisabler

    _set_input_states(hass)
    owner = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    duplicate = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    owner.add_to_hass(hass)
    assert await hass.config_entries.async_setup(owner.entry_id)
    await hass.async_block_till_done()
    duplicate.add_to_hass(hass)
    entered, finish = asyncio.Event(), asyncio.Event()
    unload = ConfigEntries.async_unload_platforms

    async def hold(manager, entry, platforms):
        entered.set()
        await finish.wait()
        return await unload(manager, entry, platforms)

    monkeypatch.setattr(ConfigEntries, "async_unload_platforms", hold)
    disabling = asyncio.create_task(
        hass.config_entries.async_set_disabled_by(
            owner.entry_id, ConfigEntryDisabler.USER
        )
    )
    try:
        await entered.wait()
        await _export_must_be_unavailable(hass)
        assert not await hass.config_entries.async_setup(duplicate.entry_id)
    finally:
        finish.set()
        await disabling
        if duplicate.entry_id in hass.data.get(DOMAIN, {}):
            await hass.config_entries.async_unload(duplicate.entry_id)
    assert await hass.config_entries.async_reload(duplicate.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(duplicate.entry_id)


async def test_failed_platform_unload_keeps_original_owner(hass, monkeypatch):
    from custom_components.battery_manager import async_unload_entry
    from custom_components.battery_manager.const import SERVICE_EXPORT_HOURLY_DETAILS

    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    c = entry.runtime_data
    with monkeypatch.context() as m:
        m.setattr(
            ConfigEntries, "async_unload_platforms", AsyncMock(return_value=False)
        )
        assert not await async_unload_entry(hass, entry)
    assert hass.data[DOMAIN] == {entry.entry_id: c}
    assert not c.actuation_stopped()
    write = AsyncMock()
    monkeypatch.setattr("custom_components.battery_manager._async_write_export", write)
    c.data = {"hourly_details": [{"soc_percent": 55}]}
    await hass.services.async_call(
        DOMAIN, SERVICE_EXPORT_HOURLY_DETAILS, {"as_table": False}, blocking=True
    )
    write.assert_awaited_once()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_notification_only_changes_skip_archive_and_recovery(hass, monkeypatch):
    from custom_components.battery_manager.const import (
        CONF_WARNING_NOTIFY_ON_RESOLVE,
        CONF_WARNING_NOTIFY_TARGETS,
    )

    entry = MockConfigEntry(domain=DOMAIN, version=2, data=ENTRY_DATA)
    entry.add_to_hass(hass)
    _set_input_states(hass)
    from time import perf_counter

    timings = {}
    calls = []
    archive_ready_at = None
    restore = OperationRecorder.async_restore

    async def measured_restore(recorder, data):
        nonlocal archive_ready_at
        await restore(recorder, data)
        finished_at = perf_counter()
        if recorder.summary()["restore_status"] == "ready":
            archive_ready_at = finished_at

    def record(target, name):
        run = getattr(target, name)

        async def measured(*args, **kwargs):
            calls.append(name)
            start = perf_counter()
            result = await run(*args, **kwargs)
            timings[name] = (perf_counter() - start) * 1000
            return result

        monkeypatch.setattr(target, name, measured)

    record(ArchiveStorage, "async_load")
    record(BatteryManagerCoordinator, "async_load_persistent_state")
    record(BatteryManagerCoordinator, "async_recover_power_calibration")
    record(CascadeManager, "async_recover_terminal_tests")
    record(ConfigEntries, "async_forward_entry_setups")
    monkeypatch.setattr(OperationRecorder, "async_restore", measured_restore)
    start = perf_counter()
    assert await hass.config_entries.async_setup(entry.entry_id)
    startup_ms = (perf_counter() - start) * 1000
    c = entry.runtime_data
    await c.operation_recorder.async_wait_restored()
    assert archive_ready_at is not None
    print(
        "startup_ms",
        round(startup_ms, 3),
        "archive_ready_ms",
        round((archive_ready_at - start) * 1000, 3),
        {k: round(v, 3) for k, v in timings.items()},
    )
    assert calls.count("async_load") == 1
    assert [name for name in timings if name != "async_load"] == [
        "async_load_persistent_state",
        "async_recover_power_calibration",
        "async_recover_terminal_tests",
        "async_forward_entry_setups",
    ]
    await hass.async_block_till_done()
    recovery = AsyncMock(side_effect=AssertionError("unexpected recovery"))
    monkeypatch.setattr(CascadeManager, "async_recover_terminal_tests", recovery)
    archive = AsyncMock(side_effect=AssertionError("unexpected archive read"))
    monkeypatch.setattr(
        BatteryManagerCoordinator, "async_load_persistent_state", archive
    )
    options = {
        CONF_WARNING_NOTIFY_TARGETS: ["mobile_app_test"],
        CONF_WARNING_NOTIFY_ON_RESOLVE: False,
    }
    hass.config_entries.async_update_entry(entry, options=options)
    await hass.async_block_till_done()
    assert entry.runtime_data is c
    assert c.raw_config[CONF_WARNING_NOTIFY_TARGETS] == ["mobile_app_test"]
    assert c.raw_config[CONF_WARNING_NOTIFY_ON_RESOLVE] is False
    hass.config_entries.async_update_entry(entry, options={})
    await hass.async_block_till_done()
    assert not c.raw_config.get(CONF_WARNING_NOTIFY_TARGETS)
    assert c.raw_config.get(CONF_WARNING_NOTIFY_ON_RESOLVE, True)
    recovery.assert_not_awaited()
    archive.assert_not_awaited()
    assert calls.count("async_load") == 1
    reload_entry = AsyncMock(return_value=True)
    monkeypatch.setattr(hass.config_entries, "async_reload", reload_entry)
    hass.config_entries.async_update_entry(
        entry, options={**options, "battery_capacity_wh": 25000}
    )
    await hass.async_block_till_done()
    reload_entry.assert_awaited_once_with(entry.entry_id)


@pytest.mark.parametrize(
    "binding", [32, 0, "input_boolean.fake", "binary_sensor.bad state"]
)
@pytest.mark.parametrize("direct", [True, False])
async def test_bad_legacy_rail_channel_does_not_disable_other_listeners(
    hass, monkeypatch, binding, direct
):
    """Reject the evidence without dropping unrelated event-driven protection."""
    from custom_components.battery_manager.const import (
        CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY,
    )
    from custom_components.battery_manager.net_discharge import (
        BATTERY_COORDINATE_KEYS,
        _Topology,
    )
    from custom_components.battery_manager.psu_observation import _OnTopology

    _set_input_states(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_DCDC_SWITCH: DCDC,
            CONF_INVERTER_LIMIT_ENTITY: LIMIT,
            CONF_SUPPORT_DC24_SWITCH: PSU24,
            CONF_SUPPORT_DC48_SWITCH: PSU48,
            CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY: "sensor.dc_output"
            if direct
            else None,
            "support_dcdc_feedback": binding,
            "support_dc24_feedback": "binary_sensor.psu_status",
            **{
                key: f"sensor.coordinate_{i}"
                for i, key in enumerate(BATTERY_COORDINATE_KEYS)
            },
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    from homeassistant.core import callback

    received = []

    @callback
    def listen(event):
        received.append(event.data["entity_id"])

    monkeypatch.setattr(c, "_handle_entity_change", listen)
    try:
        c._setup_entity_listeners()
        assert c._listeners_setup
        assert c.rail_feedback.report(DCDC) is None
        row = next(
            item
            for item in c.rail_feedback.diagnostics()
            if item["role"] == "support_dcdc_feedback"
        )
        assert row["status"] == "feedback_ineligible"
        hass.states.async_set(c.raw_config["soc_entity"], "44")
        hass.states.async_set("binary_sensor.psu_status", "off")
        await hass.async_block_till_done()
        assert {c.raw_config["soc_entity"], "binary_sensor.psu_status"} <= set(received)
        if direct:
            assert _OnTopology.from_owner(c) == "invalid_dc_topology"
        else:
            assert _Topology.from_owner(c) == "net_topology_unavailable"
    finally:
        await c.async_cancel_actuation_tasks()
