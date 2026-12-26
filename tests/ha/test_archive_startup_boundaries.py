"""Operating history is isolated from runtime durability and entry ownership."""

import asyncio
from datetime import UTC, datetime, timedelta
from threading import Event, get_ident

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import Context
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinator import ENTRY_DATA, _set_input_states
from test_operation_history import planned, sample
from test_operation_recorder import coordinator as coordinator

from custom_components.battery_manager import operation_history
from custom_components.battery_manager.archive_storage import ArchiveStorage
from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.load_actuation import CalibrationBinding
from custom_components.battery_manager.operation_archive import OperationArchive
from custom_components.battery_manager.operation_history import replay_history
from tests.ha.test_load_switching import ENABLE, PLUG, _setup


async def _entry_with_archive(hass):
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    store = ArchiveStorage(hass, entry.entry_id)
    history = OperationArchive(hass.config.time_zone)
    history.event(dt_util.utcnow(), "old_journal", {})
    await store.async_flush(history.snapshot())
    return entry


async def test_first_plan_persists_topology_while_archive_write_is_blocked(
    hass, monkeypatch
):
    entry = await _entry_with_archive(hass)
    recover = BatteryManagerCoordinator.async_recover_power_calibration
    written = asyncio.Event()
    release = Event()
    loop = asyncio.get_running_loop()
    write = ArchiveStorage._write
    archive_write = None

    def blocked_write(store, snapshot):
        loop.call_soon_threadsafe(written.set)
        assert release.wait(timeout=10)
        return write(store, snapshot)

    async def ready_before_first_plan(c):
        nonlocal archive_write
        await recover(c)
        rec = c.operation_recorder
        await rec.async_wait_restored()
        assert rec.summary()["persistence_ready"]
        c._cascade_state["retired"] = {"actor_topology": {"root": "switch.retired"}}
        archive_write = c.hass.async_create_background_task(
            rec.async_flush(), "test_blocked_operating_history_write"
        )
        await written.wait()

    monkeypatch.setattr(ArchiveStorage, "_write", blocked_write)
    monkeypatch.setattr(
        BatteryManagerCoordinator,
        "async_recover_power_calibration",
        ready_before_first_plan,
    )
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        c = entry.runtime_data
        async with asyncio.timeout(2):
            if c._initial_refresh_task is not None:
                await asyncio.shield(c._initial_refresh_task)
            assert c.data["valid"]
            payload = await c._store.async_load()
            assert "actor_topology" not in payload["cascade_state"]["retired"]
            assert not archive_write.done()
    finally:
        release.set()
        if archive_write is not None:
            await archive_write
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


async def test_entry_setup_recovers_calibration_while_archive_write_is_blocked(
    hass, monkeypatch
):
    calls = []
    c, load_id, _ = await _setup(hass, calls, min_off_min=60)
    entry = c.entry
    c._listeners_setup = False
    context = Context()
    c._load_power_calibration_binding = CalibrationBinding(
        load_id, 0, PLUG, ENABLE, True, plug_context=context.id
    )
    c._load_power_calibration_restored = load_id
    await c.operation_recorder.async_wait_restored()
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(PLUG, "on", context=context)
    hass.states.async_set("sensor.test_soc", "5")
    calls.clear()
    recover = BatteryManagerCoordinator.async_recover_power_calibration
    write = ArchiveStorage._write
    started = asyncio.Event()
    release = Event()
    loop = asyncio.get_running_loop()
    archive_write = None

    def blocked_write(store, snapshot):
        loop.call_soon_threadsafe(started.set)
        assert release.wait(timeout=10)
        return write(store, snapshot)

    async def hold_write_before_recovery(current):
        nonlocal archive_write
        assert current._load_power_calibration_restored == load_id
        rec = current.operation_recorder
        await rec.async_wait_restored()
        assert rec.summary()["persistence_ready"]
        archive_write = hass.async_create_background_task(
            rec.async_flush(), "test_archive_write_during_calibration_recovery"
        )
        await started.wait()
        await recover(current)

    monkeypatch.setattr(ArchiveStorage, "_write", blocked_write)
    monkeypatch.setattr(
        BatteryManagerCoordinator,
        "async_recover_power_calibration",
        hold_write_before_recovery,
    )
    setup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    try:
        async with asyncio.timeout(5):
            await started.wait()
            assert await asyncio.shield(setup)
        current = entry.runtime_data
        assert calls == [("turn_off", ENABLE), ("turn_off", PLUG)]
        assert current._load_power_calibration_restored is None
        assert not archive_write.done()
        stored = await current._store.async_load()
        assert stored["load_power_calibration_active"] is None
        assert load_id in stored["last_load_switch"]
    finally:
        release.set()
        await setup
        if archive_write is not None:
            await archive_write
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("exit_path", ["unload", "shutdown"])
@pytest.mark.parametrize("held_store", ["runtime", "archive"])
async def test_entry_exit_waits_for_both_store_commits(
    hass, monkeypatch, exit_path, held_store
):
    entry = await _entry_with_archive(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    c = entry.runtime_data
    if c._initial_refresh_task is not None:
        await c._initial_refresh_task
    rec = c.operation_recorder
    await rec.async_wait_restored()
    runtime_save = c._store.async_save
    runtime_release = asyncio.Event()
    archive_release = Event()
    held = asyncio.Event()
    loop = asyncio.get_running_loop()
    write = ArchiveStorage._write
    c._load_runtime_seconds["final"] = 17
    rec.event("final_archive_marker", {"value": 23})

    async def blocked_save(payload):
        held.set()
        await runtime_release.wait()
        await runtime_save(payload)

    def blocked_write(store, snapshot):
        loop.call_soon_threadsafe(held.set)
        assert archive_release.wait(timeout=10)
        return write(store, snapshot)

    if held_store == "runtime":
        monkeypatch.setattr(c._store, "async_save", blocked_save)
    else:
        monkeypatch.setattr(ArchiveStorage, "_write", blocked_write)

    async def exit_entry():
        if exit_path == "unload":
            assert await hass.config_entries.async_unload(entry.entry_id)
        else:
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
            await hass.async_block_till_done()

    closing = asyncio.create_task(exit_entry())
    try:
        async with asyncio.timeout(5):
            await held.wait()
            assert c.actuation_stopped()
            assert not closing.done()
            runtime_release.set()
            archive_release.set()
            await asyncio.shield(closing)
        stored_runtime = await c._store.async_load()
        assert stored_runtime["load_runtime_seconds"]["final"] == 17
        stored_archive = await ArchiveStorage(hass, entry.entry_id).async_load()
        assert [
            row["data"]["value"]
            for segment in stored_archive["segments"]
            for row in segment["events"]
            if row["kind"] == "final_archive_marker"
        ] == [23]
    finally:
        runtime_release.set()
        archive_release.set()
        await closing
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("phase", ["read", "validation", "merge"])
async def test_reload_drains_actual_archive_worker_before_starting_new_read(
    hass, monkeypatch, phase
):
    entry = await _entry_with_archive(hass)
    entered, competing, cancelled = [asyncio.Event() for _ in range(3)]
    release, finished = Event(), Event()
    loop = asyncio.get_running_loop()
    load = ArchiveStorage._load
    reads = 0

    def worker_gate(work, *args):
        if not finished.is_set():
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(timeout=10)
            try:
                return work(*args)
            finally:
                finished.set()
        return work(*args)

    def observed_read(storage):
        nonlocal reads
        reads += 1
        if reads > 1 and not finished.is_set():
            loop.call_soon_threadsafe(competing.set)
        if phase == "read":
            return worker_gate(load, storage)
        return load(storage)

    if phase != "read":
        name = "restore" if phase == "validation" else "append_startup"
        work = getattr(OperationArchive, name)
        monkeypatch.setattr(
            OperationArchive,
            name,
            lambda archive, *args: worker_gate(work, archive, *args),
        )

    monkeypatch.setattr(ArchiveStorage, "_load", observed_read)
    reload = None
    try:
        async with asyncio.timeout(5):
            assert await hass.config_entries.async_setup(entry.entry_id)
            await entered.wait()
            old = entry.runtime_data.operation_recorder
            restore = old.restore_task
            cancel = restore.cancel

            def notify_cancel(*args, **kwargs):
                result = cancel(*args, **kwargs)
                cancelled.set()
                return result

            monkeypatch.setattr(restore, "cancel", notify_cancel)
            reload = hass.async_create_background_task(
                hass.config_entries.async_reload(entry.entry_id),
                "test_archive_worker_reload",
            )
            await cancelled.wait()
            restore.cancel()
            # Run the next queued cancellation callback before checking the
            # old task and entry ownership while the worker is still blocked.
            checkpoint = asyncio.Event()
            loop.call_soon(checkpoint.set)
            await checkpoint.wait()
            assert not restore.done()
            assert not reload.done()
            assert not competing.is_set()
            assert entry.runtime_data.operation_recorder is old
            release.set()
            assert await asyncio.shield(reload)
            assert finished.is_set()
            assert restore.cancelled()
            rec = entry.runtime_data.operation_recorder
            assert rec is not old
            await rec.async_wait_restored()
            assert reads == 2
            assert old.summary()["restore_status"] == "cancelled"
            assert not competing.is_set()
            assert rec.summary()["restore_status"] == "ready"
    finally:
        release.set()
        if reload is not None:
            await reload
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_archive_adoption_finishes_with_events_during_every_merge(
    hass, coordinator, monkeypatch
):
    rec = coordinator.operation_recorder
    old = OperationArchive(hass.config.time_zone)
    at = datetime(2026, 12, 26, 9, tzinfo=UTC)
    old_plan = old.activate_plan(at, *planned(at), "previous")
    old.sample(at, sample(at), {})
    await rec.storage.async_flush(old.snapshot())
    append = OperationArchive.append_startup
    unpack = operation_history.unpack_plan
    loop = asyncio.get_running_loop()
    main_thread = get_ident()
    decode_threads = []
    merge_calls = 0
    now = at + timedelta(minutes=10)
    read, adopt = asyncio.Event(), asyncio.Event()
    load = rec.storage.async_load

    async def blocked_load():
        read.set()
        await adopt.wait()
        return await load()

    def trace_decode(blob):
        decode_threads.append(get_ident())
        return unpack(blob)

    async def receive_reports(report_no):
        nonlocal now
        rec.event("sensor_report_during_merge", {"report": report_no})
        now += timedelta(minutes=1)
        rec.plan(*planned(now, power=400))
        now += timedelta(minutes=1)
        rec.plan(*planned(now, power=500))
        hass.states.async_set(
            "sensor.pv", "600", {"unit_of_measurement": "W"}, timestamp=now.timestamp()
        )
        rec.sample()
        assert await coordinator._switch_entity("switch.merge", True)

    async def turn_on(call):
        hass.states.async_set(call.data["entity_id"], "on")

    def append_with_pending_reports(archive, *args):
        nonlocal merge_calls
        merge_calls += 1
        # A finite producer cap keeps teardown bounded on the broken version.
        if merge_calls <= 5:
            asyncio.run_coroutine_threadsafe(receive_reports(merge_calls), loop).result(
                timeout=5
            )
        return append(archive, *args)

    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    monkeypatch.setattr(rec.storage, "async_load", blocked_load)
    monkeypatch.setattr(OperationArchive, "append_startup", append_with_pending_reports)
    hass.services.async_register("homeassistant", "turn_on", turn_on)
    rec.start_restore(None)
    try:
        with monkeypatch.context() as m:
            m.setattr(operation_history, "unpack_plan", trace_decode)
            await read.wait()
            rec.plan(*planned(now))
            adopt.set()
            await rec.async_wait_restored()
        assert decode_threads
        assert main_thread not in decode_threads
        assert rec.summary()["restore_status"] == "ready"
        assert merge_calls == 1
        assert [
            row["data"]["report"]
            for row in rec.history.events
            if row["kind"] == "sensor_report_during_merge"
        ] == [1]
        plan_rows = [row for row in rec.history.events if row["kind"] == "plan"]
        assert len(plan_rows) == 4
        assert plan_rows[0]["plan_id"] == old_plan
        late_plan = plan_rows[-1]["plan_id"]
        request, response = [
            row
            for row in rec.history.events
            if row["data"].get("entity_id") == "switch.merge"
        ]
        assert response["data"]["request"] == request["sequence"]
        assert request["plan_id"] == response["plan_id"] == late_plan
        assert response["data"]["success"] is True
        (day,) = rec.summary()["days"]
        assert day["switch_requests"] == 1
        exported = await rec.async_export()
        replay = replay_history(exported)
        assert replay["daily_matches"]
        assert replay["exact_plans"] == {row["plan_id"]: True for row in plan_rows}
    finally:
        adopt.set()
        await rec.async_wait_restored()
        rec.stop()


async def test_startup_merge_retention_respects_local_midnight(
    hass, coordinator, monkeypatch
):
    await hass.config.async_set_time_zone("Europe/Berlin")
    rec = coordinator.operation_recorder
    history = rec.history = OperationArchive(hass.config.time_zone)
    at = datetime(2026, 12, 26, 22, 45, tzinfo=UTC)
    old_date = at - timedelta(days=1)
    history.event(old_date, "previous_day", {})
    history.activate_plan(at, *planned(at), "previous")
    history.sample(at, sample(at), {})
    end = at + timedelta(minutes=5)
    history.sample(end, sample(end), {})
    await rec.storage.async_flush(history.snapshot())
    rec.history = OperationArchive(hass.config.time_zone)
    await_read, adopt = asyncio.Event(), asyncio.Event()
    load = rec.storage.async_load

    async def blocked_load():
        await_read.set()
        await adopt.wait()
        return await load()

    monkeypatch.setattr(rec.storage, "async_load", blocked_load)
    monkeypatch.setattr(operation_history, "MAX_EVENTS", 3)
    monkeypatch.setattr(operation_history, "REPORT_DAYS", 2)
    now = datetime(2026, 12, 26, 22, 58, tzinfo=UTC)
    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    hass.states.async_set(
        "sensor.pv", "600", {"unit_of_measurement": "W"}, timestamp=now.timestamp()
    )
    rec.start_restore(None)
    try:
        await await_read.wait()
        rec.plan(*planned(now))
        rec.event("command_requested", {"entity_id": "switch.before_midnight"})
        now += timedelta(minutes=4)
        rec.sample()
        rec.event("command_requested", {"entity_id": "switch.after_midnight"})
        rec.event("post_midnight", {})
        assert rec.history.dropped > 0
        adopt.set()
        await rec.async_wait_restored()
        assert rec.summary()["restore_status"] == "ready"
        await rec.async_flush()

        payload = await rec.storage.async_load()
        (segment,) = payload["segments"]
        assert segment["segment_id"] == history.segment_id
        assert segment["timezone"] == "Europe/Berlin"
        assert len(segment["events"]) == 3
        assert segment["dropped_events"] == segment["sequence"] - len(segment["events"])
        assert set(segment["daily"]) == {"2026-12-26", "2026-12-27"}
        first = segment["daily"]["2026-12-26"]
        second = segment["daily"]["2026-12-27"]
        assert first["metrics"]["pv"]["actual_wh"] == pytest.approx(120)
        assert second["metrics"]["pv"]["actual_wh"] == pytest.approx(20)
        assert first["observed_hours"] == pytest.approx(7 / 60)
        assert second["observed_hours"] == pytest.approx(2 / 60)
        assert first["switch_requests"] == second["switch_requests"] == 1
        assert first["gap_hours"] == second["gap_hours"] == 0
        assert not replay_history(payload)["complete_event_history"]
    finally:
        adopt.set()
        await rec.async_wait_restored()
        rec.stop()
