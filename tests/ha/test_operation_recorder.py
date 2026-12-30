"""HA observation boundary, configured sources, commands and persistence."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.operation_recorder import OperationRecorder


async def test_storage_retention_updates_memory_without_losing_runtime(
    coordinator, monkeypatch
):
    from custom_components.battery_manager import archive_storage

    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    at = datetime(2026, 10, 2, tzinfo=UTC)
    rec.history.event(at, "test", {})
    rec.history.event(at + timedelta(minutes=1), "test", {})
    rec.history.event(at + timedelta(hours=1), "test", {})
    coordinator._load_plug_owned["b1"] = True
    monkeypatch.setattr(archive_storage, "EVENT_BUDGET", 1)
    await rec.async_flush()
    assert len(rec.history.events) == 1
    assert rec.history.events[0]["sequence"] == 3
    assert rec.summary()["retention"]["event_count"] == 1
    assert coordinator._load_plug_owned["b1"]
    rec.apply_storage_retention(
        {"segments": [{"segment_id": "retired", "chunks": [], "sequence": 3}]}
    )


async def test_disk_load_failure_retains_legacy_until_commit(coordinator):
    from unittest.mock import AsyncMock

    rec = coordinator.operation_recorder
    data = rec.export()
    rec.storage.async_load = AsyncMock(side_effect=OSError)
    await rec.async_restore(data)
    assert rec.storage.last_error == "OSError"
    assert rec.legacy_backup == data
    assert not rec.summary()["persistence_ready"]
    assert rec.export() == {"restore_status": "failed"}


@pytest.fixture
def coordinator(hass, request):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={"soc_entity": "sensor.soc", "operation_pv_power_entity": "sensor.pv"},
        title="Recorder",
    )
    entry.add_to_hass(hass)
    entry.subentries = {
        "b1": ConfigSubentry(
            unique_id=None,
            subentry_type="surplus_load",
            title="Storage",
            data={
                "control_switch": "switch.root",
                "charge_enable_entity": "input_boolean.charge",
                "output_switch": "switch.output",
                "power_entity": "sensor.charge",
            },
            subentry_id="b1",
        ),
        "leaf": ConfigSubentry(
            unique_id=None,
            subentry_type="surplus_load",
            title="Terminal",
            data={"power_entity": "sensor.terminal"},
            subentry_id="leaf",
        ),
        "chain": ConfigSubentry(
            unique_id=None,
            subentry_type="cascade",
            title="Chain",
            data={"member_load_ids": ["b1"], "terminal_load_id": "leaf"},
            subentry_id="chain",
        ),
    }
    c = BatteryManagerCoordinator(hass, entry)
    c._save_persistent_state = Mock()
    request.addfinalizer(c.cleanup)
    return c


async def test_power_fallback_keeps_raw_sample_and_admin_only_evidence(
    hass, coordinator, monkeypatch
):
    rec = coordinator.operation_recorder
    start = datetime(2026, 12, 30, 12, tzinfo=UTC)
    now = start
    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    hass.states.async_set(
        "sensor.pv",
        "unavailable",
        {"unit_of_measurement": "W"},
        timestamp=start.timestamp(),
    )
    hass.states.async_set("sensor.soc", "unavailable", timestamp=start.timestamp())
    hass.states.async_set("sensor.charge", "unknown", timestamp=start.timestamp())
    hass.states.async_set(
        "sensor.terminal",
        "unknown",
        {"unit_of_measurement": "kWh"},
        timestamp=start.timestamp(),
    )
    rec.sample()
    measurements = rec.history.events[-1]["data"]["measurements"]
    assert measurements["pv"]["state"] == "unavailable"
    assert (
        measurements["pv"]["power_zero_after"]
        == (start + timedelta(minutes=3)).isoformat()
    )
    assert "power_zero_after" not in measurements["soc"]
    assert "power_zero_after" not in measurements["grid_import"]
    assert "power_zero_after" not in measurements["load:leaf"]
    assert (
        measurements["cascade_input:b1"]["power_zero_after"]
        == measurements["pv"]["power_zero_after"]
    )

    now += timedelta(minutes=4)
    rec.sample()
    assert "power_zero_fallback" not in rec.summary()["days"][-1]
    admin = rec.summary(include_power_zero_fallback=True)["days"][-1]
    assert admin["power_zero_fallback"]["pv"]["hours"] == pytest.approx(1 / 60)
    archive = await rec.async_export()
    day = archive["segments"][-1]["daily"][start.date().isoformat()]
    assert day["power_zero_fallback"] == admin["power_zero_fallback"]
    assert "pv" not in day["metrics"]


async def test_sources_capture_values_and_passive_edges_without_replan(
    hass, coordinator, monkeypatch
):
    from custom_components.battery_manager.const import (
        CONF_LOAD_CHARGE_ENABLE,
        CONF_LOAD_CONTROL_SWITCH,
        CONF_LOAD_OUTPUT_SWITCH,
        SUBENTRY_TYPE_CASCADE,
        SUBENTRY_TYPE_LOAD,
    )

    # Use the integration's actual keys; no assumptions about user-facing labels.
    coordinator.entry.subentries["b1"].data.update(
        {
            CONF_LOAD_CONTROL_SWITCH: "switch.root",
            CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge",
            CONF_LOAD_OUTPUT_SWITCH: "switch.output",
        }
    )
    assert coordinator.entry.subentries["b1"].subentry_type == SUBENTRY_TYPE_LOAD
    assert coordinator.entry.subentries["chain"].subentry_type == SUBENTRY_TYPE_CASCADE
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    hass.states.async_set(
        "sensor.pv", "0.5", {"unit_of_measurement": "kW", "secret": "never archive"}
    )
    hass.states.async_set("switch.root", "on")
    hass.states.async_set("input_boolean.charge", "on")
    hass.states.async_set("switch.output", "off")
    rec = coordinator.operation_recorder
    rec.start()
    assert rec.history.events[-1]["data"]["measurements"]["pv"]["unit"] == "kW"
    assert rec.history.events[-1]["data"]["actors"]["load:leaf"] is False
    assert "secret" not in str(rec.export())
    hass.states.async_set("switch.output", "on")
    await hass.async_block_till_done()
    changes = [row for row in rec.history.events if row["kind"] == "state_changed"]
    assert changes[-1]["data"]["new"] == "on"
    assert rec.history.events[-1]["data"]["actors"]["load:leaf"] is True
    hass.states.async_remove("switch.output")
    await hass.async_block_till_done()
    assert rec.history.events[-1]["data"]["actors"]["load:leaf"] is None
    assert coordinator._save_persistent_state.call_count == 1
    now += timedelta(seconds=61)
    rec.sample()
    assert coordinator._save_persistent_state.call_count == 2
    rec.stop()
    count = len(rec.history.events)
    hass.states.async_set("switch.output", "off")
    await hass.async_block_till_done()
    assert len(rec.history.events) == count
    assert "days" in rec.summary()


async def test_corrupt_archive_is_isolated_and_persistent_payload_roundtrips(
    coordinator,
):
    rec = coordinator.operation_recorder
    rec.restore({"schema_version": 99})
    assert rec.last_error == "ValueError"
    rec.event("test", {"value": 1})
    payload = coordinator._persistent_payload()
    restored = OperationRecorder(coordinator)
    assert "operation_history" not in payload
    assert payload["operation_archive"]["schema_version"] == 3
    restored.restore(rec.export())
    assert restored.export() == rec.export()
    rec.restore(None)
    assert rec.export()["segments"][-1]["sequence"] > 0


async def test_switch_command_results_are_correlated_and_not_confirmation(
    hass, coordinator
):
    async def success(call):
        return None

    hass.services.async_register("homeassistant", "turn_on", success)
    assert await coordinator._switch_entity("switch.free", True)
    rows = coordinator.operation_recorder.history.events
    request, result = rows[-2:]
    assert request["kind"] == "command_requested"
    assert result["data"]["request"] == request["sequence"]
    assert result["data"]["success"] is True
    assert hass.states.get("switch.free") is None

    async def failure(call):
        raise HomeAssistantError("failure")

    hass.services.async_register("homeassistant", "turn_off", failure)
    assert not await coordinator._switch_entity("switch.free", False)
    assert rows[-1]["data"]["success"] is False
    hass.services.async_register("input_number", "set_value", success)
    assert await coordinator._set_number_value("input_number.limit", 100)
    assert rows[-2]["data"]["value"] == 100
    hass.services.async_register("input_number", "set_value", failure)
    assert not await coordinator._set_number_value("input_number.limit", 0)


async def test_listener_removal_creation_and_missing_roles(hass, coordinator):
    rec = coordinator.operation_recorder
    rec.start()
    hass.states.async_set("sensor.pv", "100", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    assert any(
        row["data"].get("old") is None
        for row in rec.history.events
        if row["kind"] == "state_changed"
    )
    rec.stop()
    coordinator.entry.subentries.clear()
    rec.sample()
    assert rec.history.events[-1]["data"]["actors"] == {}


async def test_successful_plan_opens_journal_and_uses_cascade_input_boundary(
    coordinator,
):
    from custom_components.battery_manager.const import CONF_LOAD_SOC_ENTITY
    from tests.ha.test_operation_history import planned

    coordinator.entry.subentries["b1"].data[CONF_LOAD_SOC_ENTITY] = "sensor.storage_soc"
    rec = coordinator.operation_recorder
    rec.plan(*planned())
    assert rec.history.events[-1]["kind"] == "plan"
    assert rec.history.events[-1]["data"]["version"] == coordinator.integration_version
    assert "cascade_input:b1" in rec.summary()["sources"]
    assert "load:b1" not in rec.summary()["sources"]
    assert rec.summary()["sources"]["soc:b1"] == "sensor.storage_soc"


@pytest.mark.freeze_time(real_asyncio=True)
async def test_recorder_closes_interval_with_previous_plan_on_activation(
    hass, coordinator, freezer
):
    from tests.ha.test_operation_history import NOW, planned

    freezer.move_to(NOW)
    hass.states.async_set("sensor.pv", "1200", {"unit_of_measurement": "W"})
    rec = coordinator.operation_recorder
    rec.plan(*planned())
    original_plan = rec.history.events[-1]["plan_id"]
    assert original_plan is not None

    later = NOW + timedelta(minutes=5)
    freezer.move_to(later)
    hass.states.async_set("sensor.pv", "600", {"unit_of_measurement": "W"})
    rec.plan(*planned(later, 600))
    closed, activation = rec.history.events[-2:]
    assert rec.summary()["measured_until"] == later.isoformat()
    assert closed["kind"] == "sample"
    assert closed["at"] == activation["at"] == later.isoformat()
    assert closed["plan_id"] == original_plan
    assert activation["kind"] == "plan"
    replacement_plan = activation["plan_id"]
    assert replacement_plan is not None and replacement_plan != original_plan
    pv = rec.history.daily["2026-09-08"]["metrics"]["pv"]
    assert (pv["actual_wh"], pv["planned_wh"]) == (100, 100)

    freezer.move_to(later + timedelta(minutes=5))
    rec.sample()
    assert rec.history.events[-1]["plan_id"] == replacement_plan
    assert (pv["actual_wh"], pv["planned_wh"]) == (150, 200)
    assert rec.summary()["measured_until"] == (later + timedelta(minutes=5)).isoformat()
    rec.history.break_observation(later + timedelta(minutes=5), "stopped")
    assert rec.summary()["measured_until"] is None


@pytest.mark.parametrize("number", [False, True])
async def test_cancelled_services_leave_correlated_evidence(hass, coordinator, number):
    import asyncio

    async def cancel(call):
        raise asyncio.CancelledError

    domain, service = (
        ("input_number", "set_value") if number else ("homeassistant", "turn_on")
    )
    hass.services.async_register(domain, service, cancel)
    with pytest.raises(asyncio.CancelledError):
        if number:
            await coordinator._set_number_value("input_number.limit", 10)
        else:
            await coordinator._switch_entity("switch.free", True)
    request, cancelled = coordinator.operation_recorder.history.events[-2:]
    assert cancelled["kind"] == "command_cancelled"
    assert cancelled["data"]["request"] == request["sequence"]


async def test_recording_and_save_failures_do_not_block_switching(
    hass, coordinator, monkeypatch
):
    from tests.ha.test_operation_history import planned

    rec = coordinator.operation_recorder
    rec.start()
    rec.plan(*planned())
    monkeypatch.setattr(
        rec.history, "activate_plan", Mock(side_effect=ValueError("oversized"))
    )
    rec.plan(*planned())
    assert rec.history.events[-1]["kind"] == "observation_break"
    assert rec.history.events[-1]["data"]["reason"] == "plan_recording_failed"
    assert rec.history._record is None
    rec._saved_at = None
    coordinator._save_persistent_state.side_effect = OSError("store unavailable")

    async def switch(call):
        hass.states.async_set("switch.free", "on")

    hass.services.async_register("homeassistant", "turn_on", switch)
    assert await coordinator._switch_entity("switch.free", True)
    assert hass.states.get("switch.free").state == "on"
    assert rec.last_error == "OSError"


async def test_downstream_charge_needs_upstream_output_and_summary_is_defensive(
    hass, coordinator
):
    from dataclasses import replace

    from custom_components.battery_manager.const import CONF_LOAD_OUTPUT_SWITCH

    entries = coordinator.entry.subentries
    entries["b1"].data[CONF_LOAD_OUTPUT_SWITCH] = "switch.output"
    entries["b2"] = replace(
        entries["b1"],
        subentry_id="b2",
        title="B2",
        data={"charge_enable_entity": "switch.b2_gate"},
    )
    entries["chain"].data["member_load_ids"] = ["b1", "b2"]
    hass.states.async_set("switch.b2_gate", "on")
    hass.states.async_set("switch.output", "off")
    rec = coordinator.operation_recorder
    rec.sample()
    assert rec.history.events[-1]["data"]["actors"]["load:b2"] is False
    hass.states.async_set("switch.output", "on")
    rec.sample()
    assert rec.history.events[-1]["data"]["actors"]["load:b2"] is True
    summary = rec.summary()
    summary["days"][0]["switch_requests"] = 5000
    assert rec.summary()["days"][0]["switch_requests"] == 0


async def test_operation_export_excludes_unassigned_simultaneous_measurement(
    hass, coordinator
):
    """The exported change records contain only configured operating sources."""
    rec = coordinator.operation_recorder
    hass.states.async_set("sensor.pv", "100", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.unassigned", "100", {"unit_of_measurement": "W"})
    rec.start()
    try:
        hass.states.async_set("sensor.pv", "234", {"unit_of_measurement": "W"})
        hass.states.async_set("sensor.unassigned", "987", {"unit_of_measurement": "W"})
        await hass.async_block_till_done()
        exported = await rec.async_export()
    finally:
        rec.stop()

    events = [row for segment in exported["segments"] for row in segment["events"]]
    changes = [row["data"] for row in events if row["kind"] == "state_changed"]
    assert [(change["entity_id"], change["new"]) for change in changes] == [
        ("sensor.pv", "234")
    ]
    snapshots = [
        row["data"]["measurements"] for row in events if row["kind"] == "sample"
    ]
    assert snapshots[-1]["pv"]["state"] == "234"
    assert all(
        measurement["entity_id"] != "sensor.unassigned"
        for snapshot in snapshots
        for measurement in snapshot.values()
    )


async def test_runtime_flush_writes_disk_while_archive_restore_is_blocked(
    hass, coordinator, monkeypatch, tmp_path, freezer
):
    import asyncio
    import json
    from pathlib import Path

    from test_archive_startup import seed_archive

    freezer.move_to(datetime(2026, 10, 8, 1, tzinfo=UTC))
    rec = coordinator.operation_recorder
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    manifest = await seed_archive(coordinator)
    monkeypatch.setattr(rec.storage, "path", manifest.parent)
    before = await hass.async_add_executor_job(manifest.read_bytes)
    entered, release = asyncio.Event(), asyncio.Event()
    original_load = rec.storage.async_load

    async def blocked_load():
        entered.set()
        await release.wait()
        return await original_load()

    async def write_runtime_to_disk(payload):
        await hass.async_add_executor_job(coordinator._store._write_data, payload)

    # Scope the real HA Store write to this entry only. The HA test fixture
    # redirects other stores to an in-memory dictionary.
    monkeypatch.setattr(coordinator._store, "_async_write_data", write_runtime_to_disk)
    monkeypatch.setattr(rec.storage, "async_load", blocked_load)
    loading_runtime = asyncio.create_task(coordinator.async_load_persistent_state())
    try:
        await entered.wait()
        await loading_runtime
        assert not rec.summary()["persistence_ready"]
        coordinator._load_runtime_seconds["b1"] = 123.0
        await coordinator.async_flush_persistent_state()
        assert not rec.restore_task.done()
        assert await hass.async_add_executor_job(manifest.read_bytes) == before
        saved = await hass.async_add_executor_job(
            Path(coordinator._store.path).read_text
        )
        assert json.loads(saved)["data"]["load_runtime_seconds"]["b1"] == 123.0
    finally:
        release.set()
        await loading_runtime
        await rec.async_wait_restored()
    assert rec.summary()["persistence_ready"]
    assert rec.history.events[0]["kind"] == "before_restart"
