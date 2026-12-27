"""A startup save cannot replace an archive not yet loaded and validated."""

import asyncio
from datetime import UTC, datetime, timedelta
from math import isfinite
from pathlib import Path
from threading import Event
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinator import ENTRY_DATA, _set_input_states
from test_operation_history import planned, sample
from test_operation_recorder import coordinator as coordinator

from custom_components.battery_manager import archive_storage, operation_history
from custom_components.battery_manager.archive_storage import ArchiveStorage
from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.battery_manager.operation_archive import OperationArchive
from custom_components.battery_manager.operation_history import replay_history
from custom_components.battery_manager.operation_recorder import OperationRecorder


@pytest.mark.parametrize("phase", ["read", "validation"])
async def test_entry_setup_and_first_plan_complete_during_archive_restore(
    hass, monkeypatch, phase
):
    """A stalled diagnostic archive must stay outside the HA startup barrier."""
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    store = ArchiveStorage(hass, entry.entry_id)
    history = OperationArchive(hass.config.time_zone)
    history.event(dt_util.utcnow(), "old_journal", {})
    await store.async_flush(history.snapshot())
    manifest = store.path / "manifest.json"
    before = manifest.read_bytes()
    entered, release_read = asyncio.Event(), asyncio.Event()
    release_validation = Event()
    load = ArchiveStorage.async_load
    restore = OperationArchive.restore
    loop = asyncio.get_running_loop()

    async def blocked_read(storage):
        entered.set()
        await release_read.wait()
        return await load(storage)

    def blocked_validation(archive, data):
        loop.call_soon_threadsafe(entered.set)
        assert release_validation.wait(timeout=10)
        return restore(archive, data)

    if phase == "read":
        monkeypatch.setattr(ArchiveStorage, "async_load", blocked_read)
    else:
        monkeypatch.setattr(OperationArchive, "restore", blocked_validation)
    setup = hass.async_create_task(
        hass.config_entries.async_setup(entry.entry_id), "battery_manager_test_setup"
    )
    try:
        try:
            # A watchdog detects a deadlock without waiting for any product timer.
            async with asyncio.timeout(5):
                await entered.wait()
                assert await asyncio.shield(setup)
                await hass.async_block_till_done()
                c = entry.runtime_data
                if c._initial_refresh_task is not None:
                    await asyncio.shield(c._initial_refresh_task)
                assert entry.state is ConfigEntryState.LOADED
                assert c.data["valid"]
                assert c.voltage_gate.ready
                rec = c.operation_recorder
                assert rec.summary()["restore_status"] == "pending"
                await assert_unready_save_preserves_archive(
                    rec, manifest, before, monkeypatch
                )
                dump = await async_get_config_entry_diagnostics(hass, entry)
                assert dump["operation_report"]["restore_status"] == "pending"
                assert dump["operation_history"] == {"restore_status": "pending"}
        finally:
            release_read.set()
            release_validation.set()
            await setup
        await rec.async_wait_restored()
        report = rec.summary()
        assert report["restore_status"] == "ready"
        assert report["persistence_ready"]
        assert report["restore_read_ms"] >= 0
        assert report["restore_validate_ms"] >= 0
        for timing in (
            "restore_queue_ms",
            "restore_io_ms",
            "restore_decode_ms",
            "restore_reconstruct_ms",
            "restore_verify_ms",
            "restore_cpu_ms",
        ):
            assert isinstance(report[timing], float)
            assert isfinite(report[timing]) and report[timing] >= 0
        assert [
            row["kind"]
            for row in rec.history.events
            if row["kind"] in {"old_journal", "plan"}
        ] == ["old_journal", "plan"]
    finally:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


async def seed_archive(coordinator):
    history = OperationArchive(coordinator.hass.config.time_zone)
    history.event(datetime(2026, 10, 8, tzinfo=UTC), "before_restart", {"value": 42})
    store = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    await store.async_flush(history.snapshot())
    return store.path / "manifest.json"


async def assert_unready_save_preserves_archive(rec, manifest, before, monkeypatch):
    timer = Mock()
    monkeypatch.setattr(archive_storage, "async_call_later", timer)
    rec.schedule_storage()
    await rec.async_flush()
    timer.assert_not_called()
    assert manifest.read_bytes() == before
    assert not rec.summary()["persistence_ready"]


async def test_save_before_restore_keeps_archive_then_appends_after_adoption(
    coordinator, monkeypatch
):
    rec = coordinator.operation_recorder
    manifest = await seed_archive(coordinator)
    before = manifest.read_bytes()
    await assert_unready_save_preserves_archive(rec, manifest, before, monkeypatch)
    await rec.async_restore(None)
    assert rec.summary()["persistence_ready"]
    rec.history.event(datetime(2026, 10, 8, 1, tzinfo=UTC), "after_restart", {})
    await rec.async_flush()
    stored = await ArchiveStorage(
        coordinator.hass, coordinator.entry.entry_id
    ).async_load()
    assert [e["kind"] for s in stored["segments"] for e in s["events"]] == [
        "before_restart",
        "after_restart",
    ]


@pytest.mark.parametrize("outcome", ["complete", "cancel", "shutdown"])
@pytest.mark.parametrize("phase", ["async_load", "async_mark_restored"])
async def test_pending_restore_cannot_publish_an_empty_archive(
    coordinator, monkeypatch, outcome, phase
):
    rec = coordinator.operation_recorder
    manifest = await seed_archive(coordinator)
    before = manifest.read_bytes()
    entered, release = asyncio.Event(), asyncio.Event()
    original = getattr(rec.storage, phase)

    async def delayed_load():
        entered.set()
        await release.wait()
        return await original()

    monkeypatch.setattr(rec.storage, phase, delayed_load)
    task = asyncio.create_task(rec.async_restore(None))
    try:
        await entered.wait()
        await assert_unready_save_preserves_archive(rec, manifest, before, monkeypatch)
        if outcome == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            coordinator._actuation_shutdown = outcome == "shutdown"
            release.set()
            await task
        if outcome == "complete":
            assert rec.summary()["persistence_ready"]
            assert rec.history.events[0]["kind"] == "before_restart"
        else:
            await assert_unready_save_preserves_archive(
                rec, manifest, before, monkeypatch
            )
    finally:
        release.set()
        if not task.done():
            await task


@pytest.mark.parametrize("failure", ["read", "validate"])
async def test_failed_restore_keeps_durable_archive(coordinator, monkeypatch, failure):
    rec = coordinator.operation_recorder
    manifest = await seed_archive(coordinator)
    before = manifest.read_bytes()
    if failure == "read":
        monkeypatch.setattr(rec.storage, "async_load", AsyncMock(side_effect=OSError))
        await rec.async_restore(None)
    else:
        monkeypatch.setattr(rec.storage, "async_load", AsyncMock(return_value=None))
        await rec.async_restore({"schema_version": -1})
    await assert_unready_save_preserves_archive(rec, manifest, before, monkeypatch)
    assert rec.summary()["last_error"] == (
        "OSError" if failure == "read" else "ValueError"
    )
    assert rec.summary()["restore_status"] == "failed"
    assert await rec.async_export() == {"restore_status": "failed"}


@pytest.mark.parametrize("old_timezone", ["Europe/Berlin", "UTC"])
async def test_early_command_and_plan_survive_archive_adoption(
    hass, coordinator, monkeypatch, old_timezone
):
    """Keep local-day accounting and correlate a service that is still running."""
    at = datetime(2026, 12, 26, 9, tzinfo=UTC)
    now = at
    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    await hass.config.async_set_time_zone("Europe/Berlin")
    rec = coordinator.operation_recorder = OperationRecorder(coordinator)
    old = OperationArchive(old_timezone)
    old_plan = old.activate_plan(at, *planned(at), "previous")
    old.sample(at, sample(at), {})
    old.event(at, "command_requested", {"entity_id": "switch.archive"})
    later = at + timedelta(minutes=5)
    old.sample(later, sample(later), {})
    await rec.storage.async_flush(old.snapshot())

    reading, adopt = asyncio.Event(), asyncio.Event()
    calling, complete = asyncio.Event(), asyncio.Event()
    appending = asyncio.Event()
    finish_append = Event()
    loop = asyncio.get_running_loop()
    load = rec.storage.async_load
    append = OperationArchive.append_startup

    async def blocked_read():
        reading.set()
        await adopt.wait()
        return await load()

    async def turn_on(call):
        if call.data["entity_id"] == "switch.cancel":
            raise asyncio.CancelledError
        if call.data["entity_id"] == "switch.early":
            calling.set()
            await complete.wait()

    def blocked_append(archive, *args):
        loop.call_soon_threadsafe(appending.set)
        assert finish_append.wait(timeout=10)
        append(archive, *args)

    monkeypatch.setattr(rec.storage, "async_load", blocked_read)
    monkeypatch.setattr(OperationArchive, "append_startup", blocked_append)
    hass.services.async_register("homeassistant", "turn_on", turn_on)
    now = at + timedelta(minutes=20)
    hass.states.async_set(
        "sensor.pv", "600", {"unit_of_measurement": "W"}, timestamp=now.timestamp()
    )
    rec.start_restore(None)
    command = None
    try:
        await reading.wait()
        rec.plan(*planned(at + timedelta(minutes=20)))
        early_plan = rec.history.events[-1]["plan_id"]
        assert await coordinator._switch_entity("switch.complete", True)
        with pytest.raises(asyncio.CancelledError):
            await coordinator._switch_entity("switch.cancel", True)
        command = asyncio.create_task(coordinator._switch_entity("switch.early", True))
        await calling.wait()
        now = at + timedelta(minutes=25)
        hass.states.async_set(
            "sensor.pv", "601", {"unit_of_measurement": "W"}, timestamp=now.timestamp()
        )
        await hass.async_block_till_done()
        rec.sample()
        assert rec.summary()["restore_status"] == "pending"

        adopt.set()
        async with asyncio.timeout(5):
            await appending.wait()
            rec.event("observation_during_append", {})
        finish_append.set()
        await rec.async_wait_restored()
        assert rec.summary()["restore_status"] == "ready"
        assert not command.done()
        now = at + timedelta(minutes=27)
        rec.sample()
        complete.set()
        assert await command
        await rec.async_flush()

        stored = await rec.storage.async_load()
        reports = rec.summary()["days"]
        current = stored["segments"][-1]
        assert current["timezone"] == "Europe/Berlin"
        assert early_plan in current["plans"]
        assert old_plan in stored["segments"][0]["plans"]
        rows = [
            e for e in current["events"] if e["data"].get("entity_id") == "switch.early"
        ]
        requested, result = rows
        assert [e["kind"] for e in rows] == ["command_requested", "command_result"]
        assert result["data"]["request"] == requested["sequence"]
        assert result["data"]["success"] is True
        assert {e["plan_id"] for e in rows} == {early_plan}
        for entity, kind in [
            ("switch.complete", "command_result"),
            ("switch.cancel", "command_cancelled"),
        ]:
            request, outcome = [
                e for e in current["events"] if e["data"].get("entity_id") == entity
            ]
            assert request["kind"] == "command_requested"
            assert outcome["kind"] == kind
            assert outcome["data"]["request"] == request["sequence"]
        assert (
            sum(e["kind"] == "observation_during_append" for e in current["events"])
            == 1
        )
        assert [e["sequence"] for e in current["events"]] == list(
            range(1, current["sequence"] + 1)
        )
        early_wh = 50 + 601 * 2 / 60
        if old_timezone == "Europe/Berlin":
            assert current["segment_id"] == old.segment_id
            assert len(stored["segments"]) == len(reports) == 1
            (report,) = reports
            assert report["switch_requests"] == 4
            assert report["metrics"]["pv"]["actual_wh"] == pytest.approx(100 + early_wh)
        else:
            assert [segment["timezone"] for segment in stored["segments"]] == [
                "UTC",
                "Europe/Berlin",
            ]
            historical, report = reports
            assert historical["segment_id"] == old.segment_id
            assert historical["switch_requests"] == 1
            assert report["switch_requests"] == 3
            assert historical["metrics"]["pv"]["actual_wh"] == 100
            assert report["metrics"]["pv"]["actual_wh"] == pytest.approx(early_wh)
        assert report["gap_hours"] == 0
        replay = replay_history(stored)
        assert replay["daily_matches"] and replay["complete_event_history"]
        assert replay["exact_plans"] == {old_plan: True, early_plan: True}
    finally:
        adopt.set()
        finish_append.set()
        complete.set()
        if command is not None:
            await command
        await rec.async_wait_restored()
        rec.stop()


async def test_fresh_start_allows_persistence_after_absent_archive(coordinator):
    rec = coordinator.operation_recorder
    assert not rec.storage.path.exists()
    await rec.async_restore(None)
    assert rec.summary()["persistence_ready"]
    rec.history.event(datetime(2026, 10, 8, tzinfo=UTC), "first_start", {})
    await rec.async_flush()
    stored = await rec.storage.async_load()
    assert stored["segments"][0]["events"][0]["kind"] == "first_start"


async def test_trimmed_startup_rows_keep_daily_aggregates(
    hass, coordinator, monkeypatch
):
    at = datetime(2026, 12, 26, 9, tzinfo=UTC)
    now = at
    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    rec = coordinator.operation_recorder
    old = OperationArchive(hass.config.time_zone)
    old.activate_plan(at, *planned(at), "previous")
    old.sample(at, sample(at), {})
    old.event(at, "command_requested", {"entity_id": "switch.previous"})
    old.sample(at + timedelta(minutes=5), sample(at), {})
    await rec.storage.async_flush(old.snapshot())

    read, adopt = asyncio.Event(), asyncio.Event()
    load = rec.storage.async_load

    async def blocked():
        read.set()
        await adopt.wait()
        return await load()

    monkeypatch.setattr(rec.storage, "async_load", blocked)
    monkeypatch.setattr(operation_history, "MAX_EVENTS", 3)
    now = at + timedelta(minutes=10)
    hass.states.async_set(
        "sensor.pv", "600", {"unit_of_measurement": "W"}, timestamp=now.timestamp()
    )
    hass.states.async_set(
        "sensor.soc", "60", {"unit_of_measurement": "%"}, timestamp=now.timestamp()
    )
    rec.start_restore(None)
    try:
        await read.wait()
        rec.plan(*planned(at + timedelta(minutes=10)))
        rec.event("command_requested", {"entity_id": "switch.early"})
        rec.event("command_result", {"success": False})
        now = at + timedelta(minutes=15)
        hass.states.async_set(
            "sensor.pv", "600", {"unit_of_measurement": "W"}, timestamp=now.timestamp()
        )
        hass.states.async_set(
            "sensor.soc", "90", {"unit_of_measurement": "%"}, timestamp=now.timestamp()
        )
        await hass.async_block_till_done()
        rec.sample()
        for value in range(3):
            rec.event("later_evidence", {"value": value})
        assert [row["kind"] for row in rec.history.events] == ["later_evidence"] * 3
        adopt.set()
        await rec.async_wait_restored()
        assert rec.summary()["restore_status"] == "ready"
        now = at + timedelta(minutes=16)
        rec.sample()
        await rec.async_flush()

        stored = await rec.storage.async_load()
        (segment,) = stored["segments"]
        (report,) = segment["daily"].values()
        assert report["metrics"]["load:load"]["actual_wh"] == 25
        assert report["metrics"]["pv"]["actual_wh"] == pytest.approx(160)
        assert report["observed_hours"] == pytest.approx(11 / 60)
        assert report["gap_hours"] == 0
        assert report["switch_requests"] == 2
        assert report["service_failures"] == 1
        assert report["soc_min_percent"] == 60
        assert report["soc_max_percent"] == 90
        assert segment["dropped_events"] == segment["sequence"] - len(segment["events"])
        assert not replay_history(stored)["complete_event_history"]
    finally:
        adopt.set()
        await rec.async_wait_restored()
        rec.stop()


async def test_corrupt_manifest_is_visible_after_successful_setup(hass, monkeypatch):
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    manifest = ArchiveStorage(hass, entry.entry_id).path / "manifest.json"
    manifest.parent.mkdir(parents=True)
    before = b'{"incomplete":'
    manifest.write_bytes(before)
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        c = entry.runtime_data
        await c.operation_recorder.async_wait_restored()
        report = await async_get_config_entry_diagnostics(hass, entry)
        assert report["operation_report"]["last_error"] == "manifest_recovery"
        assert report["operation_report"]["restore_status"] == "failed"
        assert report["operation_history"] == {"restore_status": "failed"}
        await assert_unready_save_preserves_archive(
            c.operation_recorder, manifest, before, monkeypatch
        )
    finally:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)
    assert manifest.read_bytes() == before


@pytest.mark.parametrize("exit_path", ["reload", "shutdown"])
async def test_exit_during_archive_read_preserves_existing_archive(
    hass, monkeypatch, exit_path
):
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    store = ArchiveStorage(hass, entry.entry_id)
    history = OperationArchive(hass.config.time_zone)
    history.event(dt_util.utcnow(), "old_journal", {})
    await store.async_flush(history.snapshot())
    manifest = store.path / "manifest.json"
    before = manifest.read_bytes()
    entered, release, cancelled = asyncio.Event(), asyncio.Event(), asyncio.Event()
    load = ArchiveStorage.async_load

    async def stalled_once(storage):
        if not entered.is_set():
            entered.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                cancelled.set()
                raise
        return await load(storage)

    monkeypatch.setattr(ArchiveStorage, "async_load", stalled_once)
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    try:
        async with asyncio.timeout(5):
            await entered.wait()
            assert await asyncio.shield(setup)
            c = entry.runtime_data
            rec = c.operation_recorder
            restore = rec._restore_task
            c._save_persistent_state()
            await c.async_flush_persistent_state()
            assert manifest.read_bytes() == before
            assert rec.storage._pending is None

            if exit_path == "shutdown":
                hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
                await hass.async_block_till_done()
                assert c.actuation_stopped()
                assert manifest.read_bytes() == before
            else:
                assert await hass.config_entries.async_reload(entry.entry_id)
                new = entry.runtime_data.operation_recorder
                assert new is not rec
                await new.async_wait_restored()
                assert new.summary()["persistence_ready"]
                assert (
                    sum(row["kind"] == "old_journal" for row in new.history.events) == 1
                )

            assert cancelled.is_set()
            assert restore.done()
            assert rec.summary()["restore_status"] == "cancelled"
            assert rec._cancel is None
            assert c._unsub_state_listener is None
            assert rec.storage._pending is None
            prior = rec.history.sequence
            hass.states.async_set("sensor.test_soc", "45")
            await hass.async_block_till_done()
            assert rec.history.sequence == prior
    finally:
        release.set()
        await setup
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


async def test_legacy_cleanup_error_keeps_validated_archive(coordinator, monkeypatch):
    await seed_archive(coordinator)
    recorder = coordinator.operation_recorder
    monkeypatch.setattr(
        recorder.storage,
        "async_mark_restored",
        AsyncMock(side_effect=PermissionError("read-only")),
    )
    await recorder.async_restore(None)
    assert recorder.summary()["persistence_ready"]
    assert recorder.summary()["last_error"] == "PermissionError"
    assert recorder.history.events[-1]["kind"] == "before_restart"


async def test_reload_waits_for_outstanding_backup_removal(hass, monkeypatch):
    """A cancelled restore must drain its write before the next owner loads."""
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    store = ArchiveStorage(hass, entry.entry_id)
    history = OperationArchive(hass.config.time_zone)
    history.event(dt_util.utcnow(), "old_journal", {})
    store.legacy_backup = history.export()
    await store.async_flush(history.snapshot())
    backup = store.path / "legacy.json.zlib"
    started, cancelled = asyncio.Event(), asyncio.Event()
    release = Event()
    loop = asyncio.get_running_loop()
    unlink = Path.unlink

    def blocked_unlink(path, *args, **kwargs):
        if path == backup and not release.is_set():
            loop.call_soon_threadsafe(started.set)
            assert release.wait(timeout=10)
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", blocked_unlink)
    reload = None
    try:
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await started.wait()
            old = entry.runtime_data.operation_recorder
            restore = old.restore_task
            cancel = restore.cancel

            def notify_cancel(*args, **kwargs):
                result = cancel(*args, **kwargs)
                cancelled.set()
                return result

            monkeypatch.setattr(restore, "cancel", notify_cancel)
            reload = asyncio.create_task(
                hass.config_entries.async_reload(entry.entry_id)
            )
            await cancelled.wait()
            assert restore.cancel()
            checkpoint = asyncio.Event()
            loop.call_soon(checkpoint.set)
            await checkpoint.wait()
            assert not restore.done()
            assert not reload.done()
            assert old.summary()["restore_status"] == "pending"
            assert backup.exists()
            release.set()
            assert await asyncio.shield(reload)
            assert restore.cancelled()
            assert not backup.exists()
            rec = entry.runtime_data.operation_recorder
            assert rec is not old
            await rec.async_wait_restored()
            assert sum(row["kind"] == "old_journal" for row in rec.history.events) == 1
    finally:
        release.set()
        if reload is not None:
            await reload
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


async def test_two_entry_restarts_retry_only_obsolete_backup_cleanup(hass, monkeypatch):
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    _set_input_states(hass)
    store = ArchiveStorage(hass, entry.entry_id)
    history = OperationArchive(hass.config.time_zone)
    history.event(dt_util.utcnow(), "old_journal", {})
    store.legacy_backup = history.export()
    await store.async_flush(history.snapshot())
    backup = store.path / "legacy.json.zlib"
    assert backup.exists()
    original = Path.unlink

    def protected(path, *args, **kwargs):
        if path == backup:
            raise PermissionError("locked")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(Path, "unlink", protected)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await entry.runtime_data.operation_recorder.async_wait_restored()
        assert backup.exists()
        assert hass.data[DOMAIN][entry.entry_id].operation_recorder.summary()[
            "persistence_ready"
        ]
    assert await hass.config_entries.async_reload(entry.entry_id)
    rec = hass.data[DOMAIN][entry.entry_id].operation_recorder
    await rec.async_wait_restored()
    assert not backup.exists()
    assert sum(row["kind"] == "old_journal" for row in rec.history.events) == 1
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("frozen_first", [False, True])
async def test_archive_adoption_replays_early_plan_across_clock_contexts(
    coordinator, frozen_first
):
    """The same plan remains valid across real and frozen datetime classes."""
    from copy import deepcopy

    from freezegun import freeze_time

    from custom_components.battery_manager.core import replay as planner_replay

    rec = coordinator.operation_recorder
    await seed_archive(coordinator)
    at = datetime(2026, 10, 8, 1, tzinfo=UTC)
    config, inputs, result = planned(at)
    record = planner_replay.recording(config, inputs, result)
    key = rec.history.activate_plan(at, config, inputs, result, "test")
    invalid = deepcopy(record)
    invalid_slot = invalid["inputs"]["fields"]["slots"]["tuple"][0]["fields"]
    invalid_slot["start"] = {"date": "2026-10-08"}

    def verify():
        assert planner_replay.replay(record) == (result, True)
        with pytest.raises(ValueError, match="Incorrect type for start"):
            planner_replay.replay(invalid)

    async def restore_and_check():
        await rec.async_restore(None)
        assert rec.summary()["restore_status"] == "ready"
        assert [row["kind"] for row in rec.history.events] == ["before_restart", "plan"]
        await rec.async_flush()
        cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
        stored = await cold.async_load()
        assert replay_history(stored)["exact_plans"][key]
        verify()

    planner_replay._hints.cache_clear()
    try:
        if frozen_first:
            with freeze_time(at):
                verify()
            await restore_and_check()
        else:
            verify()
            with freeze_time(at):
                await restore_and_check()
    finally:
        planner_replay._hints.cache_clear()
