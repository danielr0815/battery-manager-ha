"""Lossless deltas, atomic persistence, corruption isolation and worker ownership."""

import asyncio
import base64
import hashlib
import json
import struct
import threading
import zlib
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from test_operation_recorder import coordinator as coordinator

from custom_components.battery_manager import archive_codec, archive_storage
from custom_components.battery_manager.archive_codec import ChunkEncoder, decode_chunk
from custom_components.battery_manager.archive_storage import ArchiveStorage
from custom_components.battery_manager.operation_archive import OperationArchive
from custom_components.battery_manager.operation_history import (
    _DecodedPlans,
    replay_history,
    unpack_plan,
)


def _blob(record):
    raw = json.dumps(record, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest(), base64.b64encode(
        zlib.compress(raw)
    ).decode()


def _event(sequence, key=None, at=None):
    return {
        "sequence": sequence,
        "at": (at or datetime(2026, 10, 2, 10, tzinfo=UTC)).isoformat(),
        "kind": "test",
        "plan_id": key,
        "data": {"observed": sequence},
    }


def test_exact_delta_types_order_signed_zero_and_checkpoint():
    encoder = ChunkEncoder()
    events, expected = [], {}
    for i in range(70):
        record = {"version": i, "nested": [{"value": i / 3}, 0.0]}
        if i == 1:
            record["nested"][1] = -0.0
        elif i == 2:
            record["nested"][1] = 0
        elif i == 3:
            record["nested"].append("new")
        elif i == 4:
            record = {"nested": record["nested"], "version": i}
        key, blob = _blob(record)
        expected[key] = record
        encoder.append(key, blob)
        encoder.append(key, blob)  # repeated references share one exact plan
        events.append(_event(i + 1, key))
    first = encoder.finish(events[:3])
    payload = encoder.finish(events)
    decoded_events, decoded_plans = decode_chunk(payload)
    assert decoded_events == events
    for key, record in expected.items():
        assert json.dumps(unpack_plan(decoded_plans[key])) == json.dumps(record)
    assert decode_chunk(first)[0] == events[:3]


@pytest.mark.parametrize(
    "payload",
    [b"invalid", archive_codec.MAGIC, b"BMAR3\x00\x00\x00\x00\x10\x00\x00\x00\x01x"],
)
def test_truncated_or_unsupported_chunk(payload):
    with pytest.raises((ValueError, struct.error)):
        decode_chunk(payload)


def test_plan_checksum_and_resource_bounds(monkeypatch):
    key, blob = _blob({"n": 1})
    encoder = ChunkEncoder()
    with pytest.raises(ValueError, match="checksum"):
        encoder.append("wrong", blob)
    monkeypatch.setattr(archive_codec, "MAX_CHUNK_RAW_BYTES", 1)
    with pytest.raises(ValueError, match="decoded bound"):
        encoder.append(key, blob)
    with pytest.raises(ValueError, match="decoded bound"):
        encoder.finish([_event(1)])
    monkeypatch.setattr(archive_codec, "MAX_CHUNK_RAW_BYTES", 1000)
    encoder.append(key, blob)
    monkeypatch.setattr(archive_codec, "MAX_CHUNK_FILE_BYTES", 1)
    with pytest.raises(ValueError, match="disk bound"):
        encoder.finish([_event(1, key)])


def _encoded_envelopes(envelopes, events, *, allow_nan=False):
    plans = zlib.compress(b"\n".join(archive_codec.compact(row) for row in envelopes))
    observations = zlib.compress(
        json.dumps(events, separators=(",", ":"), allow_nan=allow_nan).encode()
    )
    return (
        archive_codec.MAGIC
        + struct.pack(">II", len(plans), len(observations))
        + plans
        + observations
    )


@pytest.mark.parametrize(
    "envelopes,events,error",
    [
        ([{"hash": "bad", "base": "missing", "replace": []}], [], "checkpoint"),
        ([{"hash": "bad", "checkpoint": {"n": 1}}], [], "checksum"),
        ([], [_event(1, "missing")], "Missing event plan"),
        ([], {}, "Invalid archived events"),
    ],
)
def test_invalid_plan_dependencies_or_event_shape(envelopes, events, error):
    with pytest.raises(ValueError, match=error):
        decode_chunk(_encoded_envelopes(envelopes, events))


def _history(timezone="UTC"):
    history = OperationArchive(timezone)
    at = datetime(2026, 10, 2, 10, tzinfo=UTC)
    history.event(at, "command_requested", {"entity_id": "switch.test"})
    history.event(at + timedelta(hours=1), "command_result", {"success": True})
    return history


async def test_separate_store_roundtrip_incremental_chunks_and_removal(hass):
    history = _history()
    store = ArchiveStorage(hass, "exact")
    await store.async_flush(history.snapshot())
    assert store.last_error is None
    assert store.generation == 1
    assert await store.async_load() == history.export()
    sealed = json.loads((store.path / "manifest.json").read_text())["segments"][0][
        "chunks"
    ][0]["name"]
    history.event(datetime(2026, 10, 2, 11, 1, tzinfo=UTC), "test", {})
    await store.async_flush(history.snapshot())
    assert sealed in {path.name for path in store.path.glob("*.bmar")}
    assert await store.async_load() == history.export()
    await store.async_remove()
    assert not store.path.exists()


async def test_one_corrupt_chunk_preserves_other_hour_and_reports(hass):
    history = _history()
    store = ArchiveStorage(hass, "corrupt")
    await store.async_flush(history.snapshot())
    manifest = json.loads((store.path / "manifest.json").read_text())
    name = manifest["segments"][0]["chunks"][0]["name"]
    (store.path / name).write_bytes(b"truncated")
    restored = await store.async_load()
    assert restored["segments"][0]["events"] == history.events[1:]
    assert restored["segments"][0]["daily"] == history.daily
    assert restored["segments"][0]["dropped_events"] == 1
    assert store.last_error == "chunk_recovery"


async def test_atomic_commit_failure_keeps_previous_manifest_authoritative(
    hass, monkeypatch
):
    history = _history()
    store = ArchiveStorage(hass, "crash")
    await store.async_flush(history.snapshot())
    original = deepcopy(history.export())
    real = archive_storage._atomic

    def crash(path, payload):
        if path.name == "manifest.json":
            raise OSError("crash before commit")
        real(path, payload)

    monkeypatch.setattr(archive_storage, "_atomic", crash)
    history.event(datetime(2026, 10, 2, 11, 1, tzinfo=UTC), "test", {})
    await store.async_flush(history.snapshot())
    assert store.last_error == "OSError"
    assert await store.async_load() == original
    monkeypatch.setattr(archive_storage, "_atomic", real)
    await store.async_flush(history.snapshot())
    assert await store.async_load() == history.export()


async def test_backup_manifest_recovers_invalid_primary(hass):
    history = _history()
    store = ArchiveStorage(hass, "backup")
    await store.async_flush(history.snapshot())
    original = history.export()
    history.event(datetime(2026, 10, 2, 11, 1, tzinfo=UTC), "test", {})
    await store.async_flush(history.snapshot())
    (store.path / "manifest.json").write_text("broken")
    assert await store.async_load() == original
    assert store.last_error == "manifest_recovery"


async def test_migration_backup_survives_until_successful_verified_reload(hass):
    history = _history()
    store = ArchiveStorage(hass, "migration")
    store.legacy_backup = history.export()
    await store.async_flush(history.snapshot())
    assert (store.path / "legacy.json.zlib").exists()
    assert await store.async_load() == history.export()
    await store.async_mark_restored()
    assert not (store.path / "legacy.json.zlib").exists()


async def test_event_budget_retires_whole_old_chunk(hass, monkeypatch):
    monkeypatch.setattr(archive_storage, "EVENT_BUDGET", 1)
    history = _history()
    store = ArchiveStorage(hass, "retention")
    await store.async_flush(history.snapshot())
    restored = await store.async_load()
    assert restored["segments"][0]["events"] == history.events[1:]
    assert restored["segments"][0]["dropped_events"] == 1
    assert restored["segments"][0]["daily"] == history.daily


async def test_worker_io_does_not_block_eventloop_and_pending_snapshot_keeps_all_rows(
    hass, monkeypatch
):
    store = ArchiveStorage(hass, "worker")
    entered, release = threading.Event(), threading.Event()
    real_write = store._write

    def controlled(snapshot):
        entered.set()
        assert release.wait(5), "test did not release the worker"
        return real_write(snapshot)

    monkeypatch.setattr(store, "_write", controlled)
    cancel = Mock()
    monkeypatch.setattr(archive_storage, "async_call_later", Mock(return_value=cancel))
    history = _history()
    store.schedule(history.snapshot())
    call = archive_storage.async_call_later.call_args
    assert call.args[:2] == (hass, 10)
    assert call.args[2].target == store._start
    assert call.args[2].cancel_on_shutdown
    store._start()
    while not entered.is_set():
        await asyncio.sleep(0)
    heartbeat = asyncio.Event()
    hass.loop.call_soon(heartbeat.set)
    await heartbeat.wait()
    for i in range(10):
        history.event(datetime(2026, 10, 2, 11, 2, tzinfo=UTC), "test", {"i": i})
        store.schedule(history.snapshot())
    release.set()
    await store._task
    assert await store.async_load() == history.export()
    store.stop_scheduling()
    store.schedule(history.snapshot())
    assert store._pending is None


@pytest.mark.parametrize("path", ["invalid", [0] * 129, ["absent"], ["nested", -1]])
def test_corrupt_delta_cannot_create_keys_or_address_negative_indexes(path):
    key, _ = _blob({"nested": [1]})
    payload = _encoded_envelopes(
        [
            {"hash": key, "checkpoint": {"nested": [1]}},
            {"hash": "invalid", "base": key, "replace": [[path, 2]]},
        ],
        [],
    )
    with pytest.raises(ValueError, match="patch"):
        decode_chunk(payload)


def test_replaced_root_duplicate_and_invalid_compression():
    old_key, _ = _blob({"n": 1})
    new_key, _ = _blob({"different": True})
    envelopes = [
        {"hash": old_key, "checkpoint": {"n": 1}},
        {"hash": new_key, "base": old_key, "replace": [[[], {"different": True}]]},
    ]
    assert unpack_plan(decode_chunk(_encoded_envelopes(envelopes, []))[1][new_key]) == {
        "different": True
    }
    with pytest.raises(ValueError, match="Duplicate"):
        decode_chunk(_encoded_envelopes(envelopes + [envelopes[0]], []))
    with pytest.raises(ValueError, match="patches"):
        archive_codec._apply({}, None)
    for compressed in (
        b"broken",
        zlib.compress(b"[]") + b"trailing",
        zlib.compress(b"[]")[:-1],
    ):
        with pytest.raises(ValueError, match="archive"):
            archive_codec._inflate(compressed)


def test_deep_delta_and_decoding_resource_caps(monkeypatch):
    before, after = 1, 2
    for _ in range(130):
        before, after = {"n": before}, {"n": after}
    with pytest.raises(ValueError, match="nesting"):
        archive_codec._changes(before, after, [])
    key, _ = _blob({"n": 1})
    payload = _encoded_envelopes([{"hash": key, "checkpoint": {"n": 1}}], [])
    monkeypatch.setattr(archive_codec, "MAX_CHUNK_RAW_BYTES", 1)
    with pytest.raises(ValueError, match="oversized"):
        decode_chunk(payload)
    monkeypatch.setattr(archive_codec, "MAX_CHUNK_RAW_BYTES", 1000)
    monkeypatch.setattr(archive_codec, "MAX_PLAN_BYTES", 1)
    with pytest.raises(ValueError, match="checksum"):
        decode_chunk(payload)


async def test_cancelled_writer_is_drained_before_replacement(hass, monkeypatch):
    store = ArchiveStorage(hass, "cancel")
    entered, release = threading.Event(), threading.Event()
    original = store._write

    def controlled(snapshot):
        entered.set()
        assert release.wait(5)
        return original(snapshot)

    monkeypatch.setattr(store, "_write", controlled)
    flush = asyncio.create_task(store.async_flush(_history().snapshot()))
    while not entered.is_set():
        await asyncio.sleep(0)
    store._task.cancel()
    await asyncio.sleep(0)
    assert not store._task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await flush
    assert await store.async_load() == _history().export() or store.generation == 1
    store.stop_scheduling()


@pytest.mark.parametrize("budget", ["DISK_BUDGET_BYTES", "MAX_MANIFEST_BYTES"])
async def test_capacity_failure_retains_committed_evidence(hass, monkeypatch, budget):
    history = _history()
    store = ArchiveStorage(hass, "budget")
    await store.async_flush(history.snapshot())
    committed = (store.path / "manifest.json").read_bytes()
    history.event(datetime(2026, 10, 2, 11, 1, tzinfo=UTC), "test", {})
    monkeypatch.setattr(archive_storage, budget, 1)
    await store.async_flush(history.snapshot())
    assert store.last_error == "ValueError"
    assert (store.path / "manifest.json").read_bytes() == committed


async def test_recovery_warning_survives_new_commit_and_backup_is_preserved(hass):
    history = _history()
    store = ArchiveStorage(hass, "backup-preserve")
    await store.async_flush(history.snapshot())
    await store.async_flush(history.snapshot())
    previous = (store.path / "manifest.previous.json").read_bytes()
    (store.path / "manifest.json").write_bytes(b"broken")
    await store.async_load()
    await store.async_flush(history.snapshot())
    assert store.last_error == "manifest_recovery"
    assert (store.path / "manifest.previous.json").read_bytes() == previous


@pytest.mark.parametrize(
    "damage", ["filename", "oversized_chunk", "oversized_manifest", "count"]
)
async def test_invalid_metadata_and_file_bounds_are_isolated(hass, monkeypatch, damage):
    history = _history()
    store = ArchiveStorage(hass, "bounds")
    await store.async_flush(history.snapshot())
    path = store.path / "manifest.json"
    manifest = json.loads(path.read_bytes())
    chunk = manifest["segments"][0]["chunks"][0]
    if damage == "filename":
        chunk["name"] = "../outside.bmar"
    elif damage == "count":
        chunk["count"] = 99
    elif damage == "oversized_chunk":
        monkeypatch.setattr(archive_storage, "MAX_CHUNK_FILE_BYTES", 1)
    else:
        monkeypatch.setattr(archive_storage, "MAX_MANIFEST_BYTES", 1)
    path.write_text(json.dumps(manifest))
    restored = await store.async_load()
    if damage == "oversized_manifest":
        assert restored is None and store.last_error == "manifest_recovery"
    else:
        assert store.last_error == "chunk_recovery"
        assert restored["segments"][0]["daily"] == history.daily


async def test_legacy_backup_recovery_without_a_committed_manifest(hass):
    store = ArchiveStorage(hass, "legacy-recovery")
    store.path.mkdir(parents=True)
    history = _history()
    backup = store.path / "legacy.json.zlib"
    backup.write_bytes(zlib.compress(archive_codec.compact(history.export())))
    assert await store.async_load() == history.export()
    assert store.last_error == "migration_recovery"
    backup.write_bytes(zlib.compress(b"{}")[:-1])
    with pytest.raises(ValueError, match="migration"):
        await store.async_load()


@pytest.mark.parametrize("invalid", [b"null", b"[]", b"2", b"[" * 1100 + b"]" * 1100])
async def test_malformed_manifest_shape_and_nesting_recover_previous_generation(
    hass, invalid
):
    history = _history()
    store = ArchiveStorage(hass, "manifest-shape")
    await store.async_flush(history.snapshot())
    await store.async_flush(history.snapshot())
    (store.path / "manifest.json").write_bytes(invalid)
    assert await store.async_load() == history.export()
    assert store.last_error == "manifest_recovery"
    await store.async_flush(history.snapshot())
    assert await store.async_load() == history.export()


async def test_disk_bound_is_checked_before_creating_transaction_files(
    hass, monkeypatch
):
    history = _history()
    store = ArchiveStorage(hass, "absolute-budget")
    await store.async_flush(history.snapshot())
    initial = sum(file.stat().st_size for file in store.path.iterdir())
    monkeypatch.setattr(archive_storage, "DISK_BUDGET_BYTES", initial + 1)
    committed = (store.path / "manifest.json").read_bytes()
    history.event(datetime(2026, 10, 2, 11, 1, tzinfo=UTC), "test", {})
    await store.async_flush(history.snapshot())
    assert store.last_error == "ValueError"
    assert sum(file.stat().st_size for file in store.path.iterdir()) <= initial + 1
    assert (store.path / "manifest.json").read_bytes() == committed


async def test_retained_byte_limit_evicts_only_the_oldest_chunk(hass, monkeypatch):
    assert archive_storage.RETAINED_BUDGET_BYTES == 48 * 1024 * 1024
    history = _history()
    store = ArchiveStorage(hass, "byte-retention")
    await store.async_flush(history.snapshot())
    manifest = json.loads((store.path / "manifest.json").read_bytes())
    chunks = manifest["segments"][0]["chunks"]
    assert len(chunks) == 2
    total = sum(chunk["bytes"] for chunk in chunks)
    monkeypatch.setattr(archive_storage, "RETAINED_BUDGET_BYTES", total)
    await store.async_flush(history.snapshot())
    assert await store.async_load() == history.export()
    monkeypatch.setattr(archive_storage, "RETAINED_BUDGET_BYTES", total - 1)
    await store.async_flush(history.snapshot())
    restored = await store.async_load()
    assert restored["segments"][0]["events"] == history.events[1:]
    assert restored["segments"][0]["dropped_events"] == 1
    assert restored["segments"][0]["daily"] == history.daily


async def test_only_exact_decoded_plan_blobs_reuse_checksum(hass, monkeypatch):
    """External JSON and a replaced blob must both cross the full decoder."""
    from custom_components.battery_manager import operation_history

    store = ArchiveStorage(hass, "proof")
    history = _history()
    key, blob = _blob({"n": 1})
    history.plans[key] = blob
    history.events[0]["plan_id"] = key
    await store.async_flush(history.snapshot())
    loaded = await store.async_load()
    restored = OperationArchive()
    decode = Mock(wraps=operation_history.unpack_plan)
    monkeypatch.setattr(operation_history, "unpack_plan", decode)
    restored.restore(loaded)
    assert restored.export() == history.export()
    decode.assert_not_called()
    segment = loaded["segments"][0]
    for location in (segment, segment["events"][0]["data"]):
        location["extra"] = float("nan")
        with pytest.raises(ValueError, match="JSON"):
            restored.restore(loaded)
        del location["extra"]
        assert restored.export() == history.export()
    external = json.loads(json.dumps(loaded))
    restored.restore(external)
    decode.assert_called_once_with(blob)
    assert type(restored.export()["segments"][0]["plans"]) is dict
    other_key, other_blob = _blob({"n": 2})
    for candidate in (loaded, external):
        segment = candidate["segments"][0]
        segment["plans"][key] = other_blob
        with pytest.raises(ValueError, match="Plan checksum"):
            restored.restore(candidate)
        del segment["plans"][key]
        segment["plans"][other_key] = blob
        segment["events"][0]["plan_id"] = other_key
        with pytest.raises(ValueError, match="Plan checksum"):
            restored.restore(candidate)
        assert restored.export() == history.export()
    external["segments"][0]["plans"] = []
    external["segments"][0]["events"][0]["plan_id"] = None
    with pytest.raises(ValueError, match="Invalid archive plans"):
        restored.restore(external)


async def test_migration_backup_cannot_claim_plan_verification(hass):
    store = ArchiveStorage(hass, "legacy-proof")
    store.path.mkdir(parents=True, exist_ok=True)
    history = _history().export()["segments"][0]
    key, _ = _blob({"n": 1})
    _, different = _blob({"n": 2})
    history["plans"] = {key: different}
    history["events"][0]["plan_id"] = key
    history["_verified"] = history["plans"]
    backup = store.path / "legacy.json.zlib"
    backup.write_bytes(zlib.compress(archive_codec.compact(history)))
    with pytest.raises(ValueError, match="Plan checksum"):
        OperationArchive().restore(await store.async_load())
    assert backup.exists()


def test_chunk_measurements_attribute_cost_to_correct_phase(monkeypatch):
    """A virtual clock separates two inflates, one patch and two hash inputs."""
    codec = archive_codec
    encoder = ChunkEncoder()
    for value in (1, 2):
        encoder.append(*_blob({"n": value}))
    payload = encoder.finish([])
    now = 0.0
    monkeypatch.setattr(codec, "perf_counter", lambda: now)

    def charge(original, duration):
        def measured(*args):
            nonlocal now
            now += duration
            return original(*args)

        return measured

    monkeypatch.setattr(codec, "_inflate", charge(codec._inflate, 0.125))
    monkeypatch.setattr(codec, "_apply", charge(codec._apply, 0.5))
    monkeypatch.setattr(codec, "compact", charge(codec.compact, 1))
    timing = codec.RestoreTiming()
    _, plans = decode_chunk(payload, timing=timing)
    assert len(plans) == 2
    assert timing.decode_ms == 250
    assert timing.reconstruct_ms == 500
    assert timing.verify_ms == 2000


async def test_restore_separates_executor_queue_cpu_and_io(hass, monkeypatch):
    store = ArchiveStorage(hass, "timing")
    wall = iter((1.0, 1.25))
    cpu = iter((2.0, 2.0625))
    monkeypatch.setattr(archive_storage, "perf_counter", lambda: next(wall))
    monkeypatch.setattr(archive_storage, "thread_time", lambda: next(cpu))
    # A missing archive checks the two manifests and the legacy backup.
    io = iter((3.0, 3.125, 4.0, 4.125, 5.0, 5.125))
    monkeypatch.setattr(archive_codec, "perf_counter", lambda: next(io))
    assert await store.async_load() is None
    assert store.restore_timing.queue_ms == 250
    assert store.restore_timing.cpu_ms == 62.5
    assert store.restore_timing.io_ms == 375


@pytest.mark.parametrize("blocked_file", ["primary_stat", "legacy_read", "chunk_read"])
async def test_archive_access_error_keeps_recorder_read_only_after_access_returns(
    coordinator, monkeypatch, blocked_file
):
    """The failed startup must preserve committed evidence and inherited backups."""
    rec = coordinator.operation_recorder
    store = rec.storage
    original = _history()
    manifest = store.path / "manifest.json"
    backup = store.path / "legacy.json.zlib"
    if blocked_file == "legacy_read":
        store.path.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(zlib.compress(archive_codec.compact(original.export())))
        blocked = backup
    else:
        await store.async_flush(original.snapshot())
        original.event(datetime(2026, 10, 2, 11, 5, tzinfo=UTC), "latest", {})
        await store.async_flush(original.snapshot())
        assert (store.path / "manifest.previous.json").is_file()
        if blocked_file == "primary_stat":
            blocked = manifest
        else:
            name = json.loads(manifest.read_bytes())["segments"][0]["chunks"][0]["name"]
            blocked = store.path / name
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    method = "stat" if blocked_file == "primary_stat" else "open"
    original_method = getattr(Path, method)

    def access(path, *args, **kwargs):
        if path == blocked:
            raise PermissionError("test archive access denied")
        return original_method(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, method, access)
        await rec.async_restore(_history().export())
        assert rec.summary()["restore_status"] == "failed"
        assert store.last_error == "PermissionError"

    rec.history.event(datetime(2026, 10, 2, 11, 30, tzinfo=UTC), "new_session", {})
    rec.schedule_storage()
    await rec.async_flush()
    assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before


async def test_claimed_chunk_bytes_cannot_evict_valid_history_on_next_commit(hass):
    store = ArchiveStorage(hass, "incorrect-chunk-size")
    original = _history()
    await store.async_flush(original.snapshot())
    manifest_path = store.path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    chunk = manifest["segments"][0]["chunks"][0]
    expected_bytes = (store.path / chunk["name"]).stat().st_size
    chunk["bytes"] = archive_storage.RETAINED_BUDGET_BYTES + 1
    manifest_path.write_bytes(archive_codec.compact(manifest))

    restored = OperationArchive()
    restored.restore(await store.async_load())
    assert restored.export() == original.export()
    await store.async_flush(restored.snapshot())
    committed = json.loads(manifest_path.read_bytes())
    assert committed["segments"][0]["chunks"][0]["bytes"] == expected_bytes
    assert await store.async_load() == original.export()


@pytest.mark.parametrize(
    "damage",
    [
        "null_row",
        "missing_sequence",
        "missing_hour",
        "wrong_boundary",
        "bad_plan",
        "nan",
    ],
)
async def test_chunk_validation_keeps_only_the_intact_neighbor(hass, damage):
    store = ArchiveStorage(hass, "invalid-chunk-structure")
    original = _history()
    await store.async_flush(original.snapshot())
    manifest_path = store.path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    chunk, neighbor = manifest["segments"][0]["chunks"]
    if damage == "missing_hour":
        del chunk["hour"]
    elif damage == "wrong_boundary":
        chunk["last"] += 1
    else:
        row = dict(original.events[0])
        if damage == "null_row":
            row = None
        elif damage == "missing_sequence":
            del row["sequence"]
        elif damage == "bad_plan":
            row["plan_id"] = []
        else:
            row["data"] = {"bad": float("nan")}
        blob = _encoded_envelopes([], [row], allow_nan=damage == "nan")
        chunk["name"] = hashlib.sha256(blob).hexdigest() + ".bmar"
        (store.path / chunk["name"]).write_bytes(blob)
    manifest_path.write_bytes(archive_codec.compact(manifest))

    restored = OperationArchive()
    restored.restore(await store.async_load())
    expected_events = original.events[1:]
    assert store.last_error == "chunk_recovery"
    assert restored.events == expected_events
    assert restored.dropped == 1
    assert restored.daily == original.daily
    await store.async_flush(restored.snapshot())
    reloaded = await store.async_load()
    assert reloaded["segments"][0]["events"] == expected_events
    kept = json.loads(manifest_path.read_bytes())["segments"][0]["chunks"]
    assert kept == [neighbor]


async def test_bad_chunk_name_does_not_unprotect_later_references(hass, monkeypatch):
    store = ArchiveStorage(hass, "invalid-chunk-reference")
    original = _history()
    await store.async_flush(original.snapshot())
    manifest_path = store.path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    damaged, neighbor = manifest["segments"][0]["chunks"]
    damaged["name"] = "broken.bmar"
    manifest_path.write_bytes(archive_codec.compact(manifest))
    neighbor_path = store.path / neighbor["name"]
    original_neighbor = neighbor_path.read_bytes()

    def failed_commit(path, payload):
        if path == manifest_path:
            raise OSError("test interruption after unreferenced files were cleaned")
        real_atomic(path, payload)

    real_atomic = archive_storage._atomic
    monkeypatch.setattr(archive_storage, "_atomic", failed_commit)
    restored = OperationArchive()
    restored.restore(await store.async_load())
    await store.async_flush(restored.snapshot())
    assert store.last_error == "OSError"
    assert neighbor_path.read_bytes() == original_neighbor
    assert (await store.async_load())["segments"][0]["events"] == original.events[1:]


def test_forged_decoded_plans_must_pass_external_checksum_verification():
    original = _history().export()
    segment = original["segments"][0]
    key, _ = _blob({"n": 1})
    _, different_blob = _blob({"n": 2})
    with pytest.raises(TypeError):
        _DecodedPlans({key: different_blob})

    claimed = _DecodedPlans()
    claimed[key] = different_blob
    segment["plans"] = claimed
    segment["events"][0]["plan_id"] = key
    with pytest.raises(ValueError, match="Plan checksum"):
        OperationArchive().restore(original)

    with pytest.raises(ValueError, match="Unverified"):
        _DecodedPlans().extend_verified(claimed)


@pytest.mark.parametrize(
    "damage",
    [
        "wrong_container",
        "oversized_primary",
        "wrong_ceiling",
        "empty_ref",
        "ambiguous_empty_legacy",
        "invalid_timezone",
        "invalid_daily",
        "invalid_retired",
    ],
)
async def test_bad_primary_structure_cannot_replace_verified_fallback(
    coordinator, monkeypatch, damage
):
    rec = coordinator.operation_recorder
    store = rec.storage
    original = _history(rec.history.timezone)
    await store.async_flush(original.snapshot())
    manifest_path = store.path / "manifest.json"
    backup_path = store.path / "manifest.previous.json"
    original_raw = manifest_path.read_bytes()
    # Establish a checked fallback. Its content must survive a failed commit.
    await store.async_flush(original.snapshot())
    assert backup_path.read_bytes() == original_raw
    broken = json.loads(manifest_path.read_bytes())
    segment = broken["segments"][0]
    if damage == "wrong_container":
        segment["chunks"] = {}
    elif damage == "wrong_ceiling":
        segment["sequence"] = 1
    elif damage == "empty_ref":
        segment["chunks"] = [{}]
    elif damage == "ambiguous_empty_legacy":
        segment["chunks"] = []
        segment["dropped_events"] = 20
    elif damage == "invalid_timezone":
        segment["timezone"] = "Example/Invalid"
    elif damage == "invalid_daily":
        segment["daily"] = {"2030-01-03": {"day": "2030-01-03"}}
    elif damage == "invalid_retired":
        broken["retired_events"] = -1
    else:
        bound = 2048
        monkeypatch.setattr(archive_storage, "MAX_MANIFEST_BYTES", bound)
        broken["padding"] = "x" * bound
    manifest_path.write_bytes(archive_codec.compact(broken))

    cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    rec.storage = cold
    await rec.async_restore(None)
    assert rec.summary()["persistence_ready"]
    assert cold.last_error == "manifest_recovery"
    assert rec.history.export() == original.export()
    assert {row["sequence"] for row in rec.history.events} == {1, 2}
    assert rec.history.dropped == 0

    original_atomic = archive_storage._atomic
    with monkeypatch.context() as patch:

        def fail_commit(path, payload):
            if path == manifest_path:
                raise OSError("test interrupted archive commit")
            original_atomic(path, payload)

        patch.setattr(archive_storage, "_atomic", fail_commit)
        await rec.async_flush()
        assert cold.last_error == "OSError"
        assert backup_path.read_bytes() == original_raw

    reader = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    assert await reader.async_load() == original.export()
    assert reader.last_error == "manifest_recovery"
    await rec.async_flush()
    assert await reader.async_load() == original.export()


@pytest.mark.parametrize("damage", ["container", "ceiling", "empty_ref"])
async def test_invalid_chunk_container_without_backup_keeps_archive_read_only(
    coordinator, damage
):
    rec = coordinator.operation_recorder
    store = rec.storage
    await store.async_flush(_history().snapshot())
    manifest_path = store.path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    segment = manifest["segments"][0]
    if damage == "container":
        segment["chunks"] = {}
    elif damage == "ceiling":
        segment["sequence"] = 1
    else:
        segment["chunks"] = [{}]
    manifest_path.write_bytes(archive_codec.compact(manifest))
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    await rec.async_restore(None)
    assert rec.summary()["restore_status"] == "failed"
    assert store.last_error == "manifest_recovery"
    await rec.async_flush()
    assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before


def _replace_test_chunk(store, metadata, rows, *, first=None, last=None):
    """Build a different, content-addressed DC journal chunk."""
    payload = _encoded_envelopes([], rows)
    name = hashlib.sha256(payload).hexdigest() + ".bmar"
    (store.path / name).write_bytes(payload)
    return {
        **metadata,
        "name": name,
        "bytes": len(payload),
        "count": len(rows),
        "first": rows[0]["sequence"] if first is None else first,
        "last": rows[-1]["sequence"] if last is None else last,
    }


async def test_interleaved_same_hour_chunks_rewrite_the_complete_sequence(hass):
    store = ArchiveStorage(hass, "interleaved-sequences")
    original = OperationArchive()
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    for offset in range(3):
        original.event(at + timedelta(seconds=offset), "test", {"offset": offset})
    await store.async_flush(original.snapshot())
    path = store.path / "manifest.json"
    manifest = json.loads(path.read_bytes())
    segment = manifest["segments"][0]
    (metadata,) = segment["chunks"]
    one, two, three = original.events
    segment["chunks"] = [
        _replace_test_chunk(store, metadata, [one, three]),
        _replace_test_chunk(store, metadata, [two]),
    ]
    path.write_bytes(archive_codec.compact(manifest))

    restored = OperationArchive()
    restored.restore(await store.async_load())
    assert restored.export() == original.export()
    await store.async_flush(restored.snapshot())
    assert (
        await ArchiveStorage(hass, "interleaved-sequences").async_load()
        == original.export()
    )


async def test_duplicate_chunk_reference_never_counts_a_retained_event_as_lost(hass):
    store = ArchiveStorage(hass, "duplicate-reference")
    original = _history()
    await store.async_flush(original.snapshot())
    path = store.path / "manifest.json"
    manifest = json.loads(path.read_bytes())
    chunks = manifest["segments"][0]["chunks"]
    chunks.append(chunks[0].copy())
    path.write_bytes(archive_codec.compact(manifest))

    restored = OperationArchive()
    restored.restore(await store.async_load())
    assert store.last_error == "chunk_recovery"
    assert restored.export() == original.export()
    await store.async_flush(restored.snapshot())
    reloaded = ArchiveStorage(hass, "duplicate-reference")
    assert await reloaded.async_load() == original.export()
    assert reloaded.last_error is None


def _nested_event():
    result = {}
    for _ in range(300):
        result = {"nested": [result]}
    return result


@pytest.mark.parametrize(
    ("kind", "at", "data"),
    [
        ("test", "0001-01-01T00:00:00+01:00", {}),
        ("test", "0001-01-01T00:00:00+00:00", {}),
        ("test", "9999-12-31T23:00:00+00:00", {}),
        ("sample", "2026-10-02T10:00:00+00:00", {}),
        (
            "sample",
            "2026-10-02T10:00:00+00:00",
            {"measurements": {"soc": {"state": 10**400}}, "actors": {}},
        ),
        ("test", "2026-10-02T10:00:00+00:00", _nested_event()),
        ("deep_extra", "2026-10-02T10:00:00+00:00", {}),
    ],
)
async def test_unreplayable_chunk_isolated_before_followup_write(hass, kind, at, data):
    store = ArchiveStorage(hass, "unreplayable-event")
    original = _history()
    await store.async_flush(original.snapshot())
    path = store.path / "manifest.json"
    manifest = json.loads(path.read_bytes())
    chunks = manifest["segments"][0]["chunks"]
    bad = {**original.events[0], "kind": kind, "at": at, "data": data}
    if kind == "deep_extra":
        bad["future_extra"] = _nested_event()
    chunks[0] = _replace_test_chunk(store, chunks[0], [bad])
    path.write_bytes(archive_codec.compact(manifest))

    restored = OperationArchive()
    restored.restore(await store.async_load())
    assert store.last_error == "chunk_recovery"
    assert restored.events == original.events[1:]
    assert restored.dropped == 1
    await store.async_flush(restored.snapshot())
    reloaded = await ArchiveStorage(hass, "unreplayable-event").async_load()
    assert reloaded == restored.export()
    assert replay_history(reloaded)["segments"][0]["counter_consistent"]


async def test_retention_retires_middle_sequence_but_keeps_later_live_reports(
    coordinator, monkeypatch
):
    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    first = datetime(2032, 1, 4, 13, tzinfo=UTC)
    rec.history.event(first, "test", {"position": 1})
    rec.history.event(first - timedelta(hours=1), "test", {"position": 2})
    rec.history.event(first + timedelta(seconds=1), "test", {"position": 3})
    monkeypatch.setattr(archive_storage, "EVENT_BUDGET", 2)
    original_write = rec.storage._write
    reported = threading.Event()

    def report() -> None:
        rec.history.event(first + timedelta(seconds=2), "test", {"position": 4})
        reported.set()

    def write_and_report(snapshot):
        committed = original_write(snapshot)
        coordinator.hass.loop.call_soon_threadsafe(report)
        assert reported.wait(5), (
            "the new live report must precede commit acknowledgement"
        )
        return committed

    with monkeypatch.context() as patch:
        patch.setattr(rec.storage, "_write", write_and_report)
        await rec.async_flush()
    assert [row["sequence"] for row in rec.history.events] == [1, 3, 4]
    assert rec.history.dropped == 1
    assert rec.coordinator.quality.snapshot()["windows"]["24"]["released_events"] == 1
    reloaded = OperationArchive(rec.history.timezone)
    reloaded.restore(await rec.storage.async_load())
    assert [row["sequence"] for row in reloaded.events] == [1, 3]
    assert reloaded.dropped == 1
    assert rec.history._plan_refs[None] == 3
    assert rec.history._bytes == sum(
        len(json.dumps(row, separators=(",", ":"))) + 1 for row in rec.history.events
    )

    monkeypatch.setattr(archive_storage, "EVENT_BUDGET", 3)
    await rec.async_flush()
    assert await rec.storage.async_load() == rec.history.export()


@pytest.mark.parametrize("version", [1, 2, 3])
async def test_legacy_loss_surplus_survives_two_new_commits(coordinator, version):
    rec = coordinator.operation_recorder
    store = rec.storage
    original = _history(rec.history.timezone)
    data = original.export()
    data["segments"][0]["dropped_events"] = 20
    if version == 1:
        data = data["segments"][0]
    elif version == 3:
        await store.async_flush(original.snapshot())
        path = store.path / "manifest.json"
        manifest = json.loads(path.read_bytes())
        manifest.pop("loss_receipt")
        manifest["segments"][0]["dropped_events"] = 20
        path.write_bytes(archive_codec.compact(manifest))
        data = None
    await rec.async_restore(data)
    assert rec.summary()["persistence_ready"]
    assert rec.history.retired_events == 20
    assert rec.history.dropped == 0
    assert len(rec.history.events) == 2

    for offset in range(2):
        rec.history.event(
            datetime(2026, 10, 2, 12, 0, offset, tzinfo=UTC), "added", {"i": offset}
        )
        await rec.async_flush()
        cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
        stored = await cold.async_load()
        assert stored == rec.history.export()
        assert stored["retired_events"] == 20
        assert stored["segments"][0]["dropped_events"] == 0
        assert len(stored["segments"][0]["events"]) == 3 + offset


async def test_invalid_legacy_output_cannot_be_committed(hass, monkeypatch):
    store = ArchiveStorage(hass, "oversize-new-legacy")
    history = _history()
    monkeypatch.setattr(archive_storage, "MAX_LEGACY_BYTES", 100)
    store.legacy_backup = history.export()
    await store.async_flush(history.snapshot())
    assert store.last_error == "ValueError"
    assert store.legacy_backup == history.export()
    assert not (store.path / "legacy.json.zlib").exists()
    assert not (store.path / "manifest.json").exists()


async def test_warm_chunk_corruption_is_repaired_without_replacing_intact_backup(
    hass, monkeypatch
):
    store = ArchiveStorage(hass, "warm-corruption")
    original = _history()
    await store.async_flush(original.snapshot())
    older = original.export()
    original.event(datetime(2026, 10, 2, 12, tzinfo=UTC), "original_recent", {})
    await store.async_flush(original.snapshot())
    current = original.export()
    manifest_path = store.path / "manifest.json"
    backup_path = store.path / "manifest.previous.json"
    backup_before = backup_path.read_bytes()
    restored = OperationArchive()
    restored.restore(await store.async_load())
    latest = json.loads(manifest_path.read_bytes())["segments"][0]["chunks"][-1]
    latest_path = store.path / latest["name"]
    data = bytearray(latest_path.read_bytes())
    data[-1] ^= 0x01
    latest_path.write_bytes(data)
    assert latest_path.stat().st_size == latest["bytes"]
    restored.event(datetime(2026, 10, 2, 13, tzinfo=UTC), "proposed", {})

    original_atomic = archive_storage._atomic
    with monkeypatch.context() as patch:

        def fail_commit(path, content):
            if path == manifest_path:
                raise OSError("test interrupted archive commit")
            original_atomic(path, content)

        patch.setattr(archive_storage, "_atomic", fail_commit)
        await store.async_flush(restored.snapshot())
        assert store.last_error == "OSError"
        assert backup_path.read_bytes() == backup_before
        cold = ArchiveStorage(hass, "warm-corruption")
        assert await cold.async_load() == current
        # Independently exercise the unchanged secondary generation.
        manifest_path.unlink()
        assert await cold.async_load() == older

    await store.async_flush(restored.snapshot())
    assert (
        await ArchiveStorage(hass, "warm-corruption").async_load() == restored.export()
    )


@pytest.mark.parametrize("recorder_snapshot", [False, True])
async def test_pending_snapshot_cannot_resurrect_evicted_middle_row(
    coordinator, monkeypatch, recorder_snapshot
):
    from custom_components.battery_manager import operation_history

    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    store = rec.storage
    snapshot = (
        rec.history._storage_snapshot if recorder_snapshot else rec.history.snapshot
    )
    monkeypatch.setattr(archive_storage, "EVENT_BUDGET", 2)
    monkeypatch.setattr(operation_history, "MAX_EVENTS", 3)
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    for position, time in enumerate((at, at - timedelta(hours=1), at), 1):
        rec.history.event(time, "test", {"pos": position})

    entered = asyncio.Event()
    release = threading.Event()
    writer = store._write
    observed = []

    def delayed(data):
        coordinator.hass.loop.call_soon_threadsafe(entered.set)
        assert release.wait(5)
        return writer(data)

    def committed(label):
        def acknowledge(ack):
            observed.append(label)
            rec.apply_storage_retention(ack)

        return acknowledge

    monkeypatch.setattr(store, "_write", delayed)
    flushing = coordinator.hass.async_create_task(
        store.async_flush(snapshot(), committed("first"))
    )
    try:
        await asyncio.wait_for(entered.wait(), 5)
        rec.history.event(at + timedelta(seconds=1), "test", {"pos": 4})
        assert [row["sequence"] for row in rec.history.events] == [2, 3, 4]
        store.schedule(snapshot(), committed("coalesced"))
        store.schedule(snapshot(), committed("second"))
    finally:
        release.set()
    await flushing
    assert observed == ["first", "second"]
    assert [row["sequence"] for row in rec.history.events] == [3, 4]
    assert rec.history.dropped == 2
    assert rec.history._plan_refs[None] == 2
    assert rec.history._bytes == sum(
        len(json.dumps(row, separators=(",", ":"))) + 1 for row in rec.history.events
    )
    cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    assert await cold.async_load() == rec.history.export()


@pytest.mark.parametrize("interruption", ["cancel", "cleanup", "durability"])
async def test_visible_commit_acknowledges_retention_once(
    coordinator, monkeypatch, interruption
):
    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    store = rec.storage
    observed = []
    observe = rec._observe

    def remember(kind, *args):
        observed.append(kind)
        observe(kind, *args)

    monkeypatch.setattr(rec, "_observe", remember)
    monkeypatch.setattr(archive_storage, "EVENT_BUDGET", 2)
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    for position, time in enumerate((at, at - timedelta(hours=1), at), 1):
        rec.history.event(time, "test", {"pos": position})

    entered = asyncio.Event()
    release = threading.Event()
    writer = store._write
    cleanup = store._collect_unreferenced
    fsync = archive_storage.os.fsync

    def delayed(snapshot):
        committed = writer(snapshot)
        coordinator.hass.loop.call_soon_threadsafe(entered.set)
        assert release.wait(5)
        return committed

    def failing_cleanup():
        if store.generation > 0:
            raise OSError("test cleanup after commit")
        cleanup()

    def failing_durability(fd):
        if store.generation > 0:
            raise OSError("test durability after commit")
        fsync(fd)

    with monkeypatch.context() as patch:
        if interruption == "cancel":
            patch.setattr(store, "_write", delayed)
            flushing = coordinator.hass.async_create_task(rec.async_flush())
            try:
                await asyncio.wait_for(entered.wait(), 5)
                store._task.cancel()
            finally:
                release.set()
            with pytest.raises(asyncio.CancelledError):
                await flushing
        else:
            if interruption == "cleanup":
                patch.setattr(store, "_collect_unreferenced", failing_cleanup)
            else:
                patch.setattr(archive_storage.os, "fsync", failing_durability)
            await rec.async_flush()
            assert store.last_error == "OSError"
    assert [row["sequence"] for row in rec.history.events] == [1, 3]
    assert rec.history.dropped == 1
    assert rec.coordinator.quality.snapshot()["windows"]["24"]["released_events"] == 1
    assert observed.count("archive_write_error") == (interruption != "cancel")
    cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    assert await cold.async_load() == rec.history.export()


async def test_age_retention_and_startup_preserve_actual_middle_gap(hass, monkeypatch):
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    startup = OperationArchive()
    startup.event(at, "test", {"pos": 1})
    startup.event(at - timedelta(hours=1), "test", {"pos": 2})
    startup.event(at, "test", {"pos": 3})
    assert startup.retention()["earliest_at"] == (at - timedelta(hours=1)).isoformat()
    assert startup.retention()["latest_at"] == at.isoformat()
    startup.event(at + timedelta(days=7, minutes=-10), "test", {"pos": 4})
    assert [row["sequence"] for row in startup.events] == [1, 3, 4]
    assert startup.retention()["earliest_at"] == at.isoformat()

    restored = OperationArchive()
    restored.event(at, "existing", {})
    restored.append_startup(startup.startup_delta(0), 1, deepcopy(restored.daily))
    assert [row["sequence"] for row in restored.events] == [1, 2, 4, 5]
    assert restored.dropped == 1
    store = ArchiveStorage(hass, "middle-gap-startup")
    await store.async_flush(restored.snapshot())
    cold = ArchiveStorage(hass, "middle-gap-startup")
    assert await cold.async_load() == restored.export()


async def test_recovery_warning_survives_later_write_retry(hass, monkeypatch):
    store = ArchiveStorage(hass, "recover-then-retry")
    history = _history()
    await store.async_flush(history.snapshot())
    await store.async_flush(history.snapshot())
    path = store.path / "manifest.json"
    path.write_text("invalid data")
    assert await store.async_load() == history.export()
    assert store.last_error == "manifest_recovery"

    original = archive_storage._atomic
    with monkeypatch.context() as patch:

        def fail(path, content):
            if path.name == "manifest.json":
                raise OSError("test write error while recovering")
            original(path, content)

        patch.setattr(archive_storage, "_atomic", fail)
        await store.async_flush(history.snapshot())
    assert store.last_error == "OSError"
    await store.async_flush(history.snapshot())
    assert store.last_error == "manifest_recovery"
    assert (
        await ArchiveStorage(hass, "recover-then-retry").async_load()
        == history.export()
    )


async def test_partial_primary_does_not_displace_intact_previous_generation(hass):
    store = ArchiveStorage(hass, "keep-last-intact")
    history = _history()
    await store.async_flush(history.snapshot())
    verified = history.export()
    history.event(datetime(2026, 10, 2, 12, tzinfo=UTC), "extra", {})
    await store.async_flush(history.snapshot())
    path = store.path / "manifest.json"
    latest = json.loads(path.read_bytes())["segments"][0]["chunks"][-1]
    (store.path / latest["name"]).write_bytes(b"invalid")
    cold = ArchiveStorage(hass, "keep-last-intact")
    assert await cold.async_load() == verified
    assert cold.last_error == "chunk_recovery"
    restored = OperationArchive()
    restored.restore(verified)
    await cold.async_flush(restored.snapshot())
    final = ArchiveStorage(hass, "keep-last-intact")
    assert await final.async_load() == verified


@pytest.mark.parametrize(
    "damage", ["identical_ref", "conflicting_sequence", "deep_field"]
)
async def test_current_verified_rows_and_backup_survive_interrupted_followup(
    hass, monkeypatch, damage
):
    store = ArchiveStorage(hass, "mixed-generation-evidence")
    history = _history()
    await store.async_flush(history.snapshot())
    prior = history.export()
    history.event(datetime(2026, 10, 2, 12, tzinfo=UTC), "third", {})
    await store.async_flush(history.snapshot())
    newest = history.export()
    path = store.path / "manifest.json"
    backup_path = store.path / "manifest.previous.json"
    verified_backup = backup_path.read_bytes()
    manifest = json.loads(path.read_bytes())
    chunks = manifest["segments"][0]["chunks"]
    latest = chunks[-1]
    expected = prior
    if damage == "identical_ref":
        chunks.append(latest.copy())
        expected = newest
    elif damage == "conflicting_sequence":
        other = {**history.events[-1], "data": {"different": 1}}
        chunks.append(_replace_test_chunk(store, latest, [other]))
    else:
        invalid = {**history.events[-1], "future_extra": _nested_event()}
        chunks[-1] = _replace_test_chunk(store, latest, [invalid])
    path.write_bytes(archive_codec.compact(manifest))

    cold = ArchiveStorage(hass, "mixed-generation-evidence")
    loaded = await cold.async_load()
    assert loaded == expected
    assert cold.last_error in {"manifest_recovery", "chunk_recovery"}
    restored = OperationArchive()
    restored.restore(loaded)
    restored.event(datetime(2026, 10, 2, 13, tzinfo=UTC), "followup", {})
    files_before = {file.name: file.read_bytes() for file in store.path.glob("*.bmar")}

    atomic = archive_storage._atomic
    with monkeypatch.context() as patch:

        def stop_before_commit(target, payload):
            if target == path:
                raise OSError("test interrupted follow-up")
            atomic(target, payload)

        patch.setattr(archive_storage, "_atomic", stop_before_commit)
        await cold.async_flush(restored.snapshot())
        assert cold.last_error == "OSError"
        assert backup_path.read_bytes() == verified_backup
        assert all(
            (store.path / name).read_bytes() == payload
            for name, payload in files_before.items()
        )
        assert (
            await ArchiveStorage(hass, "mixed-generation-evidence").async_load()
            == expected
        )

    await cold.async_flush(restored.snapshot())
    assert (
        await ArchiveStorage(hass, "mixed-generation-evidence").async_load()
        == restored.export()
    )


@pytest.mark.parametrize("version", [1, 2])
async def test_legacy_with_unexplained_gap_is_warned_and_new_events_reload(
    coordinator, caplog, version
):
    rec = coordinator.operation_recorder
    original = _history(rec.history.timezone).export()
    segment = original["segments"][0]
    segment["events"] = segment["events"][1:]
    assert segment["sequence"] == 2
    assert segment["dropped_events"] == 0
    data = segment if version == 1 else original
    offline = replay_history(data)
    if version == 2:
        offline = offline["segments"][0]
    assert offline["unexplained_missing"] == 1

    await rec.async_restore(data)
    assert rec.summary()["persistence_ready"]
    assert rec.summary()["legacy_unexplained_missing"] == 1
    assert "1 unexplained legacy event gaps" in caplog.text
    for extra in range(2):
        rec.history.event(
            datetime(2026, 10, 2, 12, 0, extra, tzinfo=UTC), "added", {"i": extra}
        )
        await rec.async_flush()
        cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
        stored = await cold.async_load()
        assert stored == rec.history.export()
        assert stored["legacy_unexplained_missing"] == 1
        assert stored["segments"][0]["dropped_events"] == 1
        assert [row["sequence"] for row in stored["segments"][0]["events"]] == list(
            range(2, 4 + extra)
        )

    backup = rec.storage.path / "manifest.previous.json"
    assert json.loads(backup.read_bytes())["legacy_unexplained_missing"] == 1


@pytest.mark.parametrize("damage", ["missing_legacy_reference", "deep_day_extension"])
async def test_ambiguous_generation_never_replaces_intact_backup(
    coordinator, monkeypatch, damage
):
    rec = coordinator.operation_recorder
    store = rec.storage
    original = _history(rec.history.timezone)
    await store.async_flush(original.snapshot())
    await store.async_flush(original.snapshot())
    primary = store.path / "manifest.json"
    backup = store.path / "manifest.previous.json"
    verified = backup.read_bytes()
    damaged = json.loads(primary.read_bytes())
    segment = damaged["segments"][0]
    if damage == "missing_legacy_reference":
        segment["chunks"].pop(0)
        segment["dropped_events"] = 20
    else:
        report = next(iter(segment["daily"].values()))
        report["future_metadata"] = _nested_event()
    primary.write_bytes(archive_codec.compact(damaged))
    stored_chunks = {p.name: p.read_bytes() for p in store.path.glob("*.bmar")}

    rec.storage = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    await rec.async_restore(None)
    assert rec.summary()["persistence_ready"]
    assert rec.storage.last_error == "manifest_recovery"
    assert rec.history.export() == original.export()
    real_atomic = archive_storage._atomic
    with monkeypatch.context() as patch:

        def abort(target, payload):
            if target == primary:
                raise OSError("test interrupted follow-up")
            real_atomic(target, payload)

        patch.setattr(archive_storage, "_atomic", abort)
        await rec.async_flush()
    assert rec.storage.last_error == "OSError"
    assert backup.read_bytes() == verified
    assert {p.name: p.read_bytes() for p in store.path.glob("*.bmar")} == stored_chunks
    cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    assert await cold.async_load() == original.export()
    await rec.async_flush()
    assert await cold.async_load() == original.export()


def _nested_lists(depth):
    value = []
    for _ in range(depth - 1):
        value = [value]
    return value


async def test_recorder_refuses_overdeep_extra_without_consuming_sequence_or_signature(
    coordinator, hass, freezer
):
    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    freezer.move_to("2032-01-04T13:00:00Z")
    rec.history.event(datetime(2032, 1, 4, 13, tzinfo=UTC), "survives", {})
    await rec.async_flush()
    before = rec.history.export()

    rec.decision("dc48", {"reason": "first_decision", "extra": _nested_lists(129)})
    assert rec.history.export() == before
    assert "dc48" not in rec._decisions
    rec.decision("dc48", {"reason": "first_decision", "extra": _nested_lists(128)})
    assert [row["sequence"] for row in rec.history.events] == [1, 2]
    assert rec._decisions["dc48"][0] == "first_decision"
    await rec.async_flush()
    cold = ArchiveStorage(hass, coordinator.entry.entry_id)
    assert await cold.async_load() == rec.history.export()


@pytest.mark.parametrize(
    "damage",
    ["extra_event_data", "day_metadata", "manifest_extension", "snapshot_extension"],
)
async def test_writer_preflight_keeps_committed_files_when_external_input_is_invalid(
    hass, damage
):
    store = ArchiveStorage(hass, "writer-preflight")
    original = _history()
    await store.async_flush(original.snapshot())
    await store.async_flush(original.snapshot())
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    invalid = deepcopy(original.snapshot())
    segment = invalid["segments"][0]
    if damage == "extra_event_data":
        last = segment["events"][-1]
        segment["sequence"] += 1
        segment["events"].append(
            {**last, "sequence": segment["sequence"], "extra": _nested_lists(129)}
        )
    elif damage == "snapshot_extension":
        invalid["future_metadata"] = _nested_event()
    else:
        target = (
            next(iter(segment["daily"].values()))
            if damage == "day_metadata"
            else segment
        )
        target["future_metadata"] = _nested_event()
    await store.async_flush(invalid)
    assert store.last_error == "ValueError"
    assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before
    cold = ArchiveStorage(hass, "writer-preflight")
    assert await cold.async_load() == original.export()


async def test_previous_rows_expose_missing_reference_even_when_counter_matches(
    hass, monkeypatch
):
    """The old writer carried retired count through both v3 generations."""
    store = ArchiveStorage(hass, "matched-but-incomplete")
    original = _history()
    await store.async_flush(original.snapshot())
    await store.async_flush(original.snapshot())
    primary = store.path / "manifest.json"
    previous = store.path / "manifest.previous.json"
    older = json.loads(previous.read_bytes())
    older.pop("loss_receipt")
    older["segments"][0]["dropped_events"] = 1
    verified = archive_codec.compact(older)
    previous.write_bytes(verified)
    current = json.loads(primary.read_bytes())
    current.pop("loss_receipt")
    current["segments"][0]["dropped_events"] = 1
    current["segments"][0]["chunks"].pop(0)
    primary.write_bytes(archive_codec.compact(current))

    cold = ArchiveStorage(hass, "matched-but-incomplete")
    imported = OperationArchive()
    imported.restore(await cold.async_load())
    assert imported.events == original.events
    assert imported.retired_events == 1
    assert imported.dropped == 0
    assert cold.last_error == "chunk_recovery"
    real_atomic = archive_storage._atomic
    with monkeypatch.context() as patch:

        def abort(target, payload):
            if target == primary:
                raise OSError("test interrupted follow-up")
            real_atomic(target, payload)

        patch.setattr(archive_storage, "_atomic", abort)
        await cold.async_flush(imported.snapshot())
    assert cold.last_error == "OSError"
    assert previous.read_bytes() == verified
    assert (
        await ArchiveStorage(hass, "matched-but-incomplete").async_load()
        == imported.export()
    )
    await cold.async_flush(imported.snapshot())
    assert (
        await ArchiveStorage(hass, "matched-but-incomplete").async_load()
        == imported.export()
    )


@pytest.mark.parametrize("later_commit", [False, True])
async def test_old_writer_retirement_and_local_age_loss_preserve_newer_rows(
    hass, later_commit
):
    """Legacy BMAR3 kept historical retirement in its per-segment counter."""
    entry_id = "old-archive-local-and-retired"
    store = ArchiveStorage(hass, entry_id)
    history = OperationArchive()
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    history.event(at, "first", {})
    history.event(at + timedelta(days=3), "second", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=8), "third", {})
    await store.async_flush(history.snapshot())
    if later_commit:
        history.event(at + timedelta(days=9), "fourth", {})
        await store.async_flush(history.snapshot())
    for name in ("manifest.json", "manifest.previous.json"):
        path = store.path / name
        raw = json.loads(path.read_bytes())
        raw.pop("loss_receipt")
        raw["segments"][0]["dropped_events"] += 20
        path.write_bytes(archive_codec.compact(raw))
    previous = store.path / "manifest.previous.json"
    backup = previous.read_bytes()

    cold = ArchiveStorage(hass, entry_id)
    restored = OperationArchive()
    restored.restore(await cold.async_load())
    assert restored.events == history.events
    assert restored.retired_events == 20
    assert restored.dropped == 1
    assert previous.read_bytes() == backup
    await cold.async_flush(restored.snapshot())
    assert previous.read_bytes() == backup
    assert await ArchiveStorage(hass, entry_id).async_load() == restored.export()


@pytest.mark.parametrize("change_receipt", [False, True])
async def test_loss_receipt_cannot_certify_changed_chunk_inventory(
    hass, monkeypatch, change_receipt
):
    entry_id = "unverified-retention-receipt"
    store = ArchiveStorage(hass, entry_id)
    original = _history()
    await store.async_flush(original.snapshot())
    await store.async_flush(original.snapshot())
    primary = store.path / "manifest.json"
    previous = store.path / "manifest.previous.json"
    backup = previous.read_bytes()
    damaged = json.loads(primary.read_bytes())
    segment = damaged["segments"][0]
    segment["chunks"].pop(0)
    segment["dropped_events"] = 1
    if change_receipt:
        damaged["loss_receipt"] = True
    primary.write_bytes(archive_codec.compact(damaged))

    cold = ArchiveStorage(hass, entry_id)
    assert await cold.async_load() == original.export()
    assert cold.last_error in {"manifest_recovery", "chunk_recovery"}
    real_atomic = archive_storage._atomic

    def abort(path, payload):
        if path == primary:
            raise OSError("test interrupted follow-up")
        real_atomic(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(archive_storage, "_atomic", abort)
        await cold.async_flush(original.snapshot())
    assert previous.read_bytes() == backup
    assert await ArchiveStorage(hass, entry_id).async_load() == original.export()
    await cold.async_flush(original.snapshot())
    assert await ArchiveStorage(hass, entry_id).async_load() == original.export()


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("depth", [124, 128])
async def test_valid_legacy_depth_is_preserved_in_backup_and_bmar(hass, version, depth):
    store = ArchiveStorage(hass, "legacy-depth")
    legacy = _history().export()
    segment = legacy["segments"][0]
    segment["events"][0]["data"]["extra"] = _nested_lists(depth)
    if version == 1:
        legacy = segment
    restored = OperationArchive()
    restored.restore(legacy)
    store.legacy_backup = legacy

    for offset in range(2):
        restored.event(datetime(2026, 10, 2, 12, 0, offset, tzinfo=UTC), "added", {})
        await store.async_flush(restored.snapshot())
        assert store.last_error is None
        assert (
            await ArchiveStorage(hass, "legacy-depth").async_load() == restored.export()
        )
    backup = store.path / "legacy.json.zlib"
    assert json.loads(zlib.decompress(backup.read_bytes())) == legacy


async def test_same_sequence_and_hour_still_reject_untrusted_cache_content(hass):
    store = ArchiveStorage(hass, "invalid-cached-event")
    original = _history()
    await store.async_flush(original.snapshot())
    await store.async_flush(original.snapshot())
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    invalid = deepcopy(original.snapshot())
    invalid["segments"][0]["events"][0]["data"]["extra"] = _nested_lists(129)
    await store.async_flush(invalid)
    assert store.last_error == "ValueError"
    assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before
    assert (
        await ArchiveStorage(hass, "invalid-cached-event").async_load()
        == original.export()
    )


@pytest.mark.parametrize("old_writer", [False, True])
async def test_recovered_reference_survives_clock_rollback_and_followup_abort(
    hass, monkeypatch, old_writer
):
    entry = "rollback-reference"
    store = ArchiveStorage(hass, entry)
    history = OperationArchive()
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    history.event(at + timedelta(days=9), "first", {})
    history.event(at, "second", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=1), "third", {})
    await store.async_flush(history.snapshot())
    primary = store.path / "manifest.json"
    previous = store.path / "manifest.previous.json"
    if old_writer:
        for path in (primary, previous):
            manifest = json.loads(path.read_bytes())
            manifest.pop("loss_receipt")
            manifest["segments"][0]["dropped_events"] = 1
            path.write_bytes(archive_codec.compact(manifest))
    backup = previous.read_bytes()
    damaged = json.loads(primary.read_bytes())
    del damaged["segments"][0]["chunks"][1]
    primary.write_bytes(archive_codec.compact(damaged))

    atomic = archive_storage._atomic

    def abort(path, payload):
        if path == primary:
            raise OSError("test interrupted follow-up")
        atomic(path, payload)

    restored = OperationArchive()
    cold = ArchiveStorage(hass, entry)
    restored.restore(await cold.async_load())
    assert restored.events == history.events
    assert restored.retired_events == int(old_writer)
    assert restored.dropped == 0
    with monkeypatch.context() as patch:
        patch.setattr(archive_storage, "_atomic", abort)
        await cold.async_flush(restored.snapshot())
    assert previous.read_bytes() == backup
    assert await ArchiveStorage(hass, entry).async_load() == restored.export()
    await cold.async_flush(restored.snapshot())
    reader = ArchiveStorage(hass, entry)
    assert await reader.async_load() == restored.export()
    with monkeypatch.context() as patch:
        patch.setattr(archive_storage, "_atomic", abort)
        await reader.async_flush(restored.snapshot())
    assert await ArchiveStorage(hass, entry).async_load() == restored.export()


@pytest.mark.parametrize("later_commit", [False, True])
async def test_empty_legacy_segment_keeps_historical_loss_and_newer_timezone(
    hass, later_commit
):
    entry = "old-empty-segment"
    store = ArchiveStorage(hass, entry)
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    original = OperationArchive()
    original.event(at, "utc", {})
    history = OperationArchive("Europe/Berlin")
    history.restore(original.export())
    history.event(at + timedelta(days=3), "local", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=8), "late", {})
    await store.async_flush(history.snapshot())
    if later_commit:
        history.event(at + timedelta(days=9), "latest", {})
        await store.async_flush(history.snapshot())
    for name in ("manifest.json", "manifest.previous.json"):
        path = store.path / name
        raw = json.loads(path.read_bytes())
        raw.pop("loss_receipt")
        raw["segments"][0]["dropped_events"] += 20
        path.write_bytes(archive_codec.compact(raw))
    reader = ArchiveStorage(hass, entry)
    loaded = await reader.async_load()
    assert [segment["events"] for segment in loaded["segments"]] == [[], history.events]
    assert (
        loaded["segments"][0]["sequence"]
        == loaded["segments"][0]["dropped_events"]
        == 1
    )
    assert loaded["segments"][0]["daily"]
    assert loaded["retired_events"] == 20
    restored = OperationArchive("Europe/Berlin")
    restored.restore(loaded)
    await reader.async_flush(restored.snapshot())
    assert await ArchiveStorage(hass, entry).async_load() == restored.export()


@pytest.mark.parametrize("old_writer", [False, True])
async def test_prefix_budget_eviction_does_not_restore_deliberately_removed_row(
    hass, monkeypatch, old_writer
):
    from custom_components.battery_manager import operation_history

    monkeypatch.setattr(operation_history, "MAX_EVENTS", 12)
    entry = "prefix-budget"
    store = ArchiveStorage(hass, entry)
    history = OperationArchive()
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    for offset in range(12):
        history.event(at + timedelta(seconds=offset), "kept", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(seconds=12), "added", {})
    await store.async_flush(history.snapshot())
    if old_writer:
        for name in ("manifest.json", "manifest.previous.json"):
            path = store.path / name
            manifest = json.loads(path.read_bytes())
            manifest.pop("loss_receipt")
            path.write_bytes(archive_codec.compact(manifest))
    reader = ArchiveStorage(hass, entry)
    assert await reader.async_load() == history.export()
    assert [row["sequence"] for row in history.events] == list(range(2, 14))


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("depth", [125, 126])
async def test_legacy_daily_metadata_uses_same_depth_at_write_and_reload(
    hass, version, depth
):
    entry = "legacy-daily-depth"
    store = ArchiveStorage(hass, entry)
    legacy = _history().export()
    segment = legacy["segments"][0]
    next(iter(segment["daily"].values()))["extra"] = _nested_lists(depth)
    if version == 1:
        legacy = segment
    history = OperationArchive()
    history.restore(legacy)
    store.legacy_backup = legacy
    for _ in range(2):
        history.event(datetime(2026, 10, 2, 12, tzinfo=UTC), "added", {})
        await store.async_flush(history.snapshot())
        assert store.last_error is None
        assert await ArchiveStorage(hass, entry).async_load() == history.export()
    assert (
        json.loads(zlib.decompress((store.path / "legacy.json.zlib").read_bytes()))
        == legacy
    )


@pytest.mark.parametrize(
    "damage", ["json_key_alias", "changed_plan", "changed_builder_plan"]
)
async def test_cached_chunk_preflight_rejects_json_alias_and_unverified_blobs(
    hass, damage
):
    entry = "cache-input-binding"
    store = ArchiveStorage(hass, entry)
    snapshot = _history().snapshot()
    segment = snapshot["segments"][0]
    key, blob = _blob({"n": 1})
    segment["events"][0]["data"]["1"] = "numeric looking key"
    segment["events"][0]["plan_id"] = key
    segment["plans"][key] = blob
    await store.async_flush(snapshot)
    await store.async_flush(snapshot)
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    invalid = deepcopy(snapshot)
    changed = invalid["segments"][0]
    if damage == "json_key_alias":
        data = changed["events"][0]["data"]
        data[1] = data.pop("1")
        assert archive_codec.compact(invalid) == archive_codec.compact(snapshot)
    else:
        _, changed["plans"][key] = _blob({"n": 2})
        if damage == "changed_builder_plan":
            changed["sequence"] += 1
            last = changed["events"][-1]
            changed["events"].append(
                _event(changed["sequence"], key, datetime.fromisoformat(last["at"]))
            )
    await store.async_flush(invalid)
    assert store.last_error == "ValueError"
    assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before
    assert (await ArchiveStorage(hass, entry).async_load())["segments"] == snapshot[
        "segments"
    ]


async def test_unresolved_legacy_candidates_protect_previous_through_two_retries(hass):
    entry = "ambiguous-legacy-loss"
    store = ArchiveStorage(hass, entry)
    history = _history()
    await store.async_flush(history.snapshot())
    at = datetime(2026, 10, 2, 12, tzinfo=UTC)
    history.event(at, "third", {})
    history.event(at + timedelta(hours=1), "fourth", {})
    await store.async_flush(history.snapshot())
    primary = store.path / "manifest.json"
    previous = store.path / "manifest.previous.json"
    for path in (primary, previous):
        raw = json.loads(path.read_bytes())
        raw.pop("loss_receipt")
        segment = raw["segments"][0]
        segment["dropped_events"] = 1
        if path == primary:
            del segment["chunks"][:2]
            segment["dropped_events"] = 2
        path.write_bytes(archive_codec.compact(raw))
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    for _ in range(2):
        reader = ArchiveStorage(hass, entry)
        restored = OperationArchive()
        loaded = await reader.async_load()
        restored.restore(loaded)
        assert [row["sequence"] for row in restored.events] == [3, 4]
        assert reader.last_error == "chunk_recovery"
        restored.event(at + timedelta(hours=2), "another", {})
        await reader.async_flush(restored.snapshot())
        assert reader.last_error == "ValueError"
        assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before


async def test_tampered_modern_loss_counter_keeps_verified_newer_rows(hass):
    entry = "unverified-counter-with-newer-records"
    store = ArchiveStorage(hass, entry)
    history = _history()
    await store.async_flush(history.snapshot())
    at = datetime(2026, 10, 2, 12, tzinfo=UTC)
    history.event(at, "third", {})
    await store.async_flush(history.snapshot())
    primary = store.path / "manifest.json"
    damaged = json.loads(primary.read_bytes())
    segment = damaged["segments"][0]
    segment["dropped_events"] = 20
    del segment["chunks"][0]
    primary.write_bytes(archive_codec.compact(damaged))
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    for _ in range(2):
        reader = ArchiveStorage(hass, entry)
        restored = OperationArchive()
        restored.restore(await reader.async_load())
        assert restored.events == history.events[1:]
        assert restored.dropped == 1
        assert restored.retired_events == 0
        assert reader.last_error == "manifest_recovery"
        restored.event(at + timedelta(hours=1), "would-overwrite", {})
        await reader.async_flush(restored.snapshot())
        assert reader.last_error == "ValueError"
        assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before


@pytest.mark.parametrize("old_writer", [False, True])
async def test_last_reference_in_old_timezone_is_restored_without_losing_newer_events(
    hass, monkeypatch, old_writer
):
    entry = "missing-last-timezone-reference"
    store = ArchiveStorage(hass, entry)
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    original = OperationArchive()
    original.event(at, "utc", {})
    history = OperationArchive("Europe/Berlin")
    history.restore(original.export())
    history.event(at + timedelta(days=3), "local", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=4), "newest", {})
    await store.async_flush(history.snapshot())

    primary = store.path / "manifest.json"
    previous = store.path / "manifest.previous.json"
    if old_writer:
        for path in (primary, previous):
            manifest = json.loads(path.read_bytes())
            manifest.pop("loss_receipt")
            path.write_bytes(archive_codec.compact(manifest))
    backup = previous.read_bytes()
    damaged = json.loads(primary.read_bytes())
    damaged["segments"][0]["chunks"].clear()
    primary.write_bytes(archive_codec.compact(damaged))

    reader = ArchiveStorage(hass, entry)
    assert await reader.async_load() == history.export()
    atomic = archive_storage._atomic

    def abort(path, payload):
        if path == primary:
            raise OSError("test interrupted follow-up")
        atomic(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(archive_storage, "_atomic", abort)
        await reader.async_flush(history.snapshot())
    assert previous.read_bytes() == backup
    assert await ArchiveStorage(hass, entry).async_load() == history.export()
    await reader.async_flush(history.snapshot())
    assert await ArchiveStorage(hass, entry).async_load() == history.export()


async def test_reconstructs_missing_reference_without_readding_partial_hour_prefix(
    hass,
):
    entry = "missing-reference-beside-replaced-chunk"
    store = ArchiveStorage(hass, entry)
    history = OperationArchive()
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    history.event(at + timedelta(days=9), "first", {})
    history.event(at, "second", {})
    history.event(at + timedelta(days=1), "third", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=1, minutes=1), "fourth", {})
    await store.async_flush(history.snapshot())

    primary = store.path / "manifest.json"
    damaged = json.loads(primary.read_bytes())
    segment = damaged["segments"][0]
    assert set((chunk["first"], chunk["last"]) for chunk in segment["chunks"]) == {
        (1, 1),
        (2, 2),
        (3, 4),
    }
    del segment["chunks"][1]
    primary.write_bytes(archive_codec.compact(damaged))

    reader = ArchiveStorage(hass, entry)
    assert await reader.async_load() == history.export()
    await reader.async_flush(history.snapshot())
    assert reader.last_error == "chunk_recovery"
    assert await ArchiveStorage(hass, entry).async_load() == history.export()


@pytest.mark.parametrize(
    "old_writer,missing_reference", [(False, False), (True, False), (True, True)]
)
async def test_aged_predecessor_cannot_substitute_corrupt_recent_event(
    hass, old_writer, missing_reference
):
    entry = "different-event-with-same-loss-count"
    store = ArchiveStorage(hass, entry)
    history = OperationArchive()
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    history.event(at, "first", {})
    history.event(at + timedelta(days=3), "second", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=8), "third", {})
    history.event(at + timedelta(days=9), "fourth", {})
    await store.async_flush(history.snapshot())

    primary = store.path / "manifest.json"
    previous = store.path / "manifest.previous.json"
    if old_writer:
        for path in (primary, previous):
            manifest = json.loads(path.read_bytes())
            manifest.pop("loss_receipt")
            manifest["segments"][0]["dropped_events"] += 20
            path.write_bytes(archive_codec.compact(manifest))
    damaged = json.loads(primary.read_bytes())
    segment = damaged["segments"][0]
    corrupt = next(chunk for chunk in segment["chunks"] if chunk["first"] == 3)
    if missing_reference:
        segment["chunks"].remove(corrupt)
        primary.write_bytes(archive_codec.compact(damaged))
    else:
        (store.path / corrupt["name"]).write_bytes(b"corrupt")
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    for _ in range(2):
        reader = ArchiveStorage(hass, entry)
        restored = OperationArchive()
        restored.restore(await reader.async_load())
        assert [row["sequence"] for row in restored.events] == [2, 4]
        assert restored.retired_events == (20 if old_writer else 0)
        assert restored.dropped == 2
        restored.event(at + timedelta(days=10), "later", {})
        await reader.async_flush(restored.snapshot())
        assert reader.last_error == "ValueError"
        assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before


@pytest.mark.parametrize("conflict", ["overlapping_reference", "matching_sequence"])
async def test_conflicting_episode_preserves_independent_verified_newer_episode(
    hass, conflict
):
    entry = "conflicting-episode"
    store = ArchiveStorage(hass, entry)
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    original = OperationArchive()
    original.event(at, "utc", {})
    history = OperationArchive("Europe/Berlin")
    history.restore(original.export())
    history.event(at + timedelta(days=3), "local", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=4), "newest", {})
    await store.async_flush(history.snapshot())

    primary = store.path / "manifest.json"
    damaged = json.loads(primary.read_bytes())
    chunks = damaged["segments"][0]["chunks"]
    conflicting_row = {**original.events[0], "data": {"changed": 1}}
    reference = _replace_test_chunk(store, chunks[0], [conflicting_row])
    if conflict == "overlapping_reference":
        chunks.append(reference)
    else:
        chunks[0] = reference
    primary.write_bytes(archive_codec.compact(damaged))
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    for _ in range(2):
        reader = ArchiveStorage(hass, entry)
        assert await reader.async_load() == history.export()
        await reader.async_flush(history.snapshot())
        assert reader.last_error == "ValueError"
        assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before


async def test_last_reference_without_verified_predecessor_cannot_be_resealed(hass):
    entry = "confirm-last-reference-before-rotation"
    store = ArchiveStorage(hass, entry)
    original = OperationArchive()
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    original.event(at, "first", {})
    await store.async_flush(original.snapshot())
    primary = store.path / "manifest.json"
    damaged = json.loads(primary.read_bytes())
    damaged["segments"][0]["chunks"].clear()
    primary.write_bytes(archive_codec.compact(damaged))
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    for _ in range(2):
        reader = ArchiveStorage(hass, entry)
        restored = OperationArchive()
        restored.restore(await reader.async_load())
        assert restored.events == []
        assert reader.last_error == "chunk_recovery"
        restored.event(at + timedelta(hours=1), "second", {})
        await reader.async_flush(restored.snapshot())
        assert reader.last_error == "ValueError"
        assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before


@pytest.mark.parametrize("old_writer", [False, True])
async def test_complete_retired_episode_does_not_block_repair_of_newer_episode(
    hass, monkeypatch, old_writer
):
    entry = "complete-retired-episode"
    store = ArchiveStorage(hass, entry)
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    original = OperationArchive()
    original.event(at, "UTC", {})
    history = OperationArchive("Europe/Berlin")
    history.restore(original.export())
    history.event(at + timedelta(days=3), "Berlin 1", {})
    await store.async_flush(history.snapshot())
    history.event(at + timedelta(days=8), "Berlin 2", {})
    await store.async_flush(history.snapshot())
    assert [
        [event["sequence"] for event in segment["events"]]
        for segment in history.snapshot()["segments"]
    ] == [[], [1, 2]]

    primary = store.path / "manifest.json"
    previous = store.path / "manifest.previous.json"
    if old_writer:
        for path in (primary, previous):
            manifest = json.loads(path.read_bytes())
            manifest.pop("loss_receipt")
            path.write_bytes(archive_codec.compact(manifest))
    backup = previous.read_bytes()
    damaged = json.loads(primary.read_bytes())
    del damaged["segments"][1]["chunks"][0]
    primary.write_bytes(archive_codec.compact(damaged))

    reader = ArchiveStorage(hass, entry)
    assert await reader.async_load() == history.export()
    atomic = archive_storage._atomic

    def abort(path, payload):
        if path == primary:
            raise OSError("test interrupted follow-up")
        atomic(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(archive_storage, "_atomic", abort)
        await reader.async_flush(history.snapshot())
    assert previous.read_bytes() == backup
    assert await ArchiveStorage(hass, entry).async_load() == history.export()
    await reader.async_flush(history.snapshot())
    assert await ArchiveStorage(hass, entry).async_load() == history.export()


async def test_recorder_reuses_confirmed_groups_on_schedule_and_flush(
    coordinator, monkeypatch
):
    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    store = rec.storage
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    source = {"1": ["original"]}
    rec.history.event(at, "first", source)
    source["1"].append("caller mutation")
    rec.history.event(at + timedelta(hours=1), "second", {})
    await rec.async_flush()

    plain = rec.history.snapshot()
    external = plain["segments"][0]["events"][0]["data"]
    assert external == {"1": ["original"]}
    external[1] = external.pop("1")
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}
    await store.async_flush(plain)
    assert store.last_error == "ValueError"
    assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before

    checked = []
    verify_events = archive_storage._recorded_events

    def track(group):
        checked.append([row.sequence for row in group])
        return verify_events(group)

    monkeypatch.setattr(archive_storage, "_recorded_events", track)
    await rec.async_flush()
    rec.schedule_storage()
    assert store._cancel is not None
    store._cancel()
    store._start()
    await store._task
    assert checked == []

    rec.history.event(at + timedelta(hours=1, minutes=1), "third", {})
    await rec.async_flush()
    assert checked == [[2, 3]]
    assert (await rec.async_export()) == rec.history.export()

    primary = json.loads((store.path / "manifest.json").read_bytes())
    chunk = store.path / primary["segments"][0]["chunks"][0]["name"]
    chunk.write_bytes(b"damage")
    await rec.async_flush()
    assert checked == [[2, 3], [1]]
    assert (
        await ArchiveStorage(coordinator.hass, coordinator.entry.entry_id).async_load()
        == rec.history.export()
    )


async def test_failed_recorder_write_does_not_issue_new_group_proof(
    coordinator, monkeypatch
):
    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    store = rec.storage
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    rec.history.event(at, "before", {})
    await rec.async_flush()
    before = store._recorded_groups.copy()
    rec.history.event(at + timedelta(minutes=1), "new", {"key": [1, 2]})

    checked = []
    original = archive_storage._recorded_events

    def track(rows):
        checked.append(tuple(row.sequence for row in rows))
        return original(rows)

    monkeypatch.setattr(archive_storage, "_recorded_events", track)
    atomic = archive_storage._atomic

    def abort(path, payload):
        if path.name == "manifest.json":
            raise OSError("test interrupted follow-up")
        atomic(path, payload)

    with monkeypatch.context() as patch:
        patch.setattr(archive_storage, "_atomic", abort)
        await rec.async_flush()
    assert store.last_error == "OSError"
    assert checked == [(1, 2)]
    assert store._recorded_groups == before

    await rec.async_flush()
    assert checked == [(1, 2), (1, 2)]
    await rec.async_flush()
    assert checked == [(1, 2), (1, 2)]
    assert (
        await ArchiveStorage(coordinator.hass, coordinator.entry.entry_id).async_load()
        == rec.history.export()
    )


async def test_warm_recorder_groups_do_not_bypass_plan_validation(coordinator):
    rec = coordinator.operation_recorder
    await rec.async_restore(None)
    store = rec.storage
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    key, blob = _blob({"n": 1})
    rec.history.plans[key] = blob
    rec.history._plan_id = key
    rec.history.event(at, "row with plan", {})
    await rec.async_flush()
    before = {path.name: path.read_bytes() for path in store.path.iterdir()}

    _, rec.history.plans[key] = _blob({"n": 2})
    await rec.async_flush()
    assert store.last_error == "ValueError"
    assert {path.name: path.read_bytes() for path in store.path.iterdir()} == before
    rec.history.plans[key] = blob
    await rec.async_flush()
    assert store.last_error is None


@pytest.mark.parametrize(
    ("scheduled", "early", "abort_first"),
    [
        (True, False, False),
        (False, False, False),
        (True, True, False),
        (False, True, True),
    ],
)
async def test_first_recorder_save_reuses_verified_disk_groups_after_restore(
    coordinator, monkeypatch, scheduled, early, abort_first
):
    from custom_components.battery_manager.operation_recorder import OperationRecorder

    rec = coordinator.operation_recorder
    store = rec.storage
    zone = rec.history.timezone
    previous = OperationArchive("Europe/Berlin" if zone == "UTC" else "UTC")
    at = datetime(2032, 1, 4, 13, tzinfo=UTC)
    previous.event(at - timedelta(days=1), "prior timezone", {})
    original = OperationArchive(zone)
    original.restore(previous.export())
    original.event(at, "first", {})
    original.event(at + timedelta(minutes=1), "second", {})
    original.event(at + timedelta(hours=1), "third", {})
    await store.async_flush(original.snapshot())

    restarted = OperationRecorder(coordinator)
    loaded, resume = asyncio.Event(), asyncio.Event()
    real_load = restarted.storage.async_load

    async def hold_load():
        result = await real_load()
        loaded.set()
        await resume.wait()
        return result

    monkeypatch.setattr(restarted.storage, "async_load", hold_load)
    task = asyncio.create_task(restarted.async_restore(None))
    try:
        await asyncio.wait_for(loaded.wait(), 5)
        if early:
            restarted.history.event(at + timedelta(hours=1, minutes=1), "early", {})
    finally:
        resume.set()
        await task
    assert restarted.summary()["restore_status"] == "ready"
    assert len(restarted.storage._recorded_groups) == 3

    checked = []
    verify_events = archive_storage._recorded_events

    def track(group):
        checked.append([row.sequence for row in group])
        return verify_events(group)

    monkeypatch.setattr(archive_storage, "_recorded_events", track)
    if abort_first:
        atomic = archive_storage._atomic
        before = restarted.storage._recorded_groups.copy()

        def abort(target, payload):
            if target.name == "manifest.json":
                raise OSError("test interrupted first Recorder write")
            atomic(target, payload)

        with monkeypatch.context() as patch:
            patch.setattr(archive_storage, "_atomic", abort)
            await restarted.async_flush()
        assert restarted.storage.last_error == "OSError"
        assert restarted.storage._recorded_groups == before
        assert (
            await ArchiveStorage(
                coordinator.hass, coordinator.entry.entry_id
            ).async_load()
            == original.export()
        )

    if scheduled:
        restarted.schedule_storage()
        assert restarted.storage._cancel is not None
        restarted.storage._cancel()
        restarted.storage._start()
        await restarted.storage._task
    else:
        await restarted.async_flush()

    assert checked == ([[3, 4]] * (2 if abort_first else 1) if early else [])
    assert restarted.storage.last_error is None
    data = restarted.history.export()
    cold = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
    assert await cold.async_load() == data
    assert [row["kind"] for row in data["segments"][-1]["events"]] == (
        ["first", "second", "third", "early"] if early else ["first", "second", "third"]
    )


async def test_recorder_restore_binds_only_the_exact_verified_contents(hass):
    store = ArchiveStorage(hass, "different-restored-content")
    original = _history()
    await store.async_flush(original.snapshot())
    loaded = await store.async_load()
    loaded["segments"][0]["events"][0]["data"]["entity_id"] = "switch.modified"
    recorder_history = OperationArchive(recorder_owned=True)
    store._restore_recorded(recorder_history, loaded)
    assert [
        [row.sequence for row in group] for group in store._recorded_groups.values()
    ] == [[2]]
    await store.async_flush(recorder_history._storage_snapshot())
    assert await ArchiveStorage(hass, "different-restored-content").async_load() == (
        recorder_history.export()
    )


@pytest.mark.parametrize("damage", ["metrics", "loads", "pv", "soc", "bool"])
def test_corrupt_daily_generation_recovers_writable_report(tmp_path, damage):
    from types import SimpleNamespace

    from test_operation_history import NOW, planned, sample

    hass = SimpleNamespace(config=SimpleNamespace(path=tmp_path.joinpath))
    history = OperationArchive()
    history.sample(NOW, sample(), {})
    store = ArchiveStorage(hass, "daily")
    store._write(history.snapshot())
    store._write(history.snapshot())
    path = store.path / "manifest.json"
    manifest = json.loads(path.read_bytes())
    day = manifest["segments"][0]["daily"]["2026-09-08"]
    if damage in ("metrics", "loads"):
        del day[damage]
    elif damage == "pv":
        day["metrics"]["pv"] = {}
    elif damage == "bool":
        day["observed_hours"] = True
    else:
        day["soc_min_percent"] = "bad"
    path.write_bytes(archive_codec.compact(manifest))
    reader = ArchiveStorage(hass, "daily")
    restored = OperationArchive()
    restored.restore(reader._load())
    assert reader.generation == 1
    assert reader.last_error == "manifest_recovery"
    restored.activate_plan(NOW, *planned(), "test")
    restored.sample(NOW, sample(), {})
    later = NOW + timedelta(minutes=1)
    restored.sample(later, sample(later), {})
    reader._write(restored.snapshot())
    cold = ArchiveStorage(hass, "daily")
    checked = OperationArchive()
    checked.restore(cold._load())
    assert cold.last_error is None
    assert checked.daily["2026-09-08"]["metrics"]["pv"]["actual_wh"] == 20
