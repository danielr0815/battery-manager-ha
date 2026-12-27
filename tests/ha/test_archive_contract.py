"""Production archive limits and an isolated, unmodified storage round trip."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from custom_components.battery_manager import archive_storage, operation_history
from custom_components.battery_manager.archive_storage import (
    ArchiveStorage,
    archive_directory,
)
from custom_components.battery_manager.operation_archive import OperationArchive

MIB = 1024**2


def test_production_archive_budgets():
    """Reduced test limits must not hide a change to the production contract."""
    assert operation_history.MAX_EVENTS == archive_storage.EVENT_BUDGET == 100_000
    assert archive_storage.DISK_BUDGET_BYTES == 64 * MIB
    assert archive_storage.RETAINED_BUDGET_BYTES == 48 * MIB
    assert operation_history.MAX_BYTES == 256 * MIB
    assert operation_history.RETENTION_DAYS == 7
    assert operation_history.REPORT_DAYS == 30


async def test_transaction_accepts_exact_disk_limit_but_refuses_one_byte_more(
    hass, tmp_path
):
    store = ArchiveStorage(hass, "transaction-boundary")
    store.path = tmp_path

    def check_boundary():
        # A sparse file supplies the logical length counted by the writer.
        # Neither the production budget nor the write operation is mocked.
        with (tmp_path / "existing.bmar").open("wb") as file:
            file.truncate(64 * MIB - 1)
        manifest = tmp_path / "manifest.json"
        store._bounded_atomic(manifest, b"1")
        assert manifest.read_bytes() == b"1"
        with pytest.raises(ValueError, match="disk budget"):
            store._bounded_atomic(manifest, b"2")
        assert manifest.read_bytes() == b"1"
        assert not (tmp_path / "manifest.json.tmp").exists()

    await hass.async_add_executor_job(check_boundary)


async def test_archive_roundtrip_evicts_disordered_old_event_and_preserves_gap(
    hass, monkeypatch, tmp_path
):
    """Time can go backwards between updates. Identity must survive a restart."""
    # Exercise the production directory resolver under a private HA root
    # instead of the usual per-test replacement from conftest.
    monkeypatch.setattr(hass.config, "config_dir", str(tmp_path))
    monkeypatch.setattr(archive_storage, "archive_directory", archive_directory)
    at = datetime(2026, 12, 10, 12, tzinfo=UTC)
    history = OperationArchive("UTC")
    store = ArchiveStorage(hass, "weekly-retention")
    history.event(at, "state_changed", {"value": 1})
    history.event(at - timedelta(days=7, seconds=1), "state_changed", {"value": 2})
    await store.async_flush(history.snapshot())
    assert store.last_error is None
    assert await store.async_load() == history.export()
    history.event(at + timedelta(seconds=1), "state_changed", {"value": 3})
    assert [row["sequence"] for row in history.events] == [1, 3]
    await store.async_flush(history.snapshot())
    assert store.generation == 2 and store.last_error is None

    # Ordinary operation uses a private, entry-specific archive. A new
    # installation on the same HA instance must not see the previous entry.
    assert store.path.parent == Path(hass.config.path(".storage"))
    other = ArchiveStorage(hass, "another-entry")
    assert other.path != store.path
    assert not await other.async_load()
    assert other.last_error is None
    reader = ArchiveStorage(hass, "weekly-retention")
    saved = await reader.async_load()
    assert reader.last_error is None and reader.generation == 2
    assert saved == history.export()
    segment = saved["segments"][0]
    assert [row["sequence"] for row in segment["events"]] == [1, 3]
    assert segment["dropped_events"] == 1
    assert segment["daily"] == history.daily
