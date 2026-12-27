"""Single-writer, atomically published diagnostic chunks, separate from runtime."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import zlib
from collections import defaultdict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter, thread_time
from typing import TYPE_CHECKING, Any, cast

from homeassistant.core import HassJob, callback
from homeassistant.helpers.event import async_call_later

from .archive_codec import (
    MAX_CHUNK_FILE_BYTES,
    ChunkEncoder,
    RestoreTiming,
    compact,
)
from .operation_archive import OperationArchive, _RecorderSnapshot
from .operation_history import (
    SCHEMA,
    _DecodedPlans,
    _RecordedEvent,
    _validate_archive_metadata,
    archived_event_at,
    unpack_plan,
    validate_archive_tree,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

DISK_BUDGET_BYTES = 64 * 1024 * 1024
# One transaction can retain the previous active chunk until its manifest
# commits. Reserve space explicitly instead of deleting valid evidence early.
RETAINED_BUDGET_BYTES = 48 * 1024 * 1024
EVENT_BUDGET = 100_000
CHUNK_EVENTS = 512
SAVE_DELAY_S = 10
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
MAX_LEGACY_BYTES = 64 * 1024 * 1024


class _InvalidManifest(ValueError):
    """The generation itself contradicts its referenced journal."""


@dataclass(frozen=True)
class _Save:
    snapshot: dict | _RecorderSnapshot
    on_commit: Callable[[dict], None] | None
    on_error: Callable[[], None] | None


type _ChunkCache = dict[tuple, tuple[dict, tuple[int, ...], bytes]]
type _DecodedChunk = tuple[list[dict], _DecodedPlans, int]


@dataclass(frozen=True)
class _Generation:
    snapshot: dict
    generation: int
    cache: _ChunkCache
    complete: bool
    primary: bytes | None
    redundant: bool
    reported_loss: dict[str, int]
    archived_retired: int
    separate_loss: bool
    valid_receipt: bool
    manifest: dict
    conflicting_segments: set[str]


def _event_content(events: list[dict]) -> bytes:
    try:
        return hashlib.sha256(compact(events)).digest()
    except RecursionError as err:
        raise ValueError("Archive nesting exceeds bound") from err


def _recorded_events(group: tuple[_RecordedEvent, ...]) -> list[dict]:
    events = []
    preceding = 0
    for row in group:
        event = row.as_dict()
        at = archived_event_at(event, preceding)
        if (
            event["sequence"] != row.sequence
            or event["at"] != row.at
            or at.astimezone(UTC).isoformat()[:13] != row.hour
            or event["plan_id"] != row.plan_id
        ):
            raise ValueError("Recorder snapshot does not match its event")
        preceding = row.sequence
        events.append(event)
    return events


def _recorded_content(group: tuple[_RecordedEvent, ...]) -> bytes:
    receipt = hashlib.sha256(b"[")
    for index, row in enumerate(group):
        if index:
            receipt.update(b",")
        receipt.update(row.raw.encode())
    receipt.update(b"]")
    return receipt.digest()


async def async_finish_job[T](job: asyncio.Future[T]) -> T:
    """Keep the entry's ownership until even a repeatedly cancelled job exits.

    Cancelling an asyncio waiter cannot stop an executor thread. Letting it
    outlive unload can race filesystem mutations or double peak restore RAM.
    """
    try:
        return await asyncio.shield(job)
    except asyncio.CancelledError:
        while not job.done():
            with suppress(asyncio.CancelledError, Exception):
                await asyncio.shield(job)
        if not job.cancelled():
            job.exception()
        raise


def archive_directory(hass: HomeAssistant, entry_id: str) -> Path:
    identity = hashlib.sha256(entry_id.encode()).hexdigest()[:32]
    return Path(hass.config.path(".storage", f"battery_manager.archive.{identity}"))


def _atomic(path: Path, payload: bytes) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def _name(value: Any) -> str:
    if (
        not isinstance(value, str)
        or len(value) != 69
        or not value.endswith(".bmar")
        or any(char not in "0123456789abcdef" for char in value[:64])
    ):
        raise ValueError("Invalid archive chunk filename")
    return value


def _utc_hour(timestamp: str) -> str:
    return datetime.fromisoformat(timestamp).astimezone(UTC).isoformat()[:13]


def _manifest(raw: bytes) -> dict:
    if len(raw) > MAX_MANIFEST_BYTES:
        raise ValueError("Oversized archive manifest")
    return _validate_manifest(json.loads(raw))


def _loss_receipt(manifest: dict) -> str:
    data = {key: value for key, value in manifest.items() if key != "loss_receipt"}
    return hashlib.sha256(
        json.dumps(
            data, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _validate_manifest(data: Any) -> dict:
    if (
        not isinstance(data, dict)
        or data.get("schema_version") != 3
        or type(data.get("generation")) is not int
        or data["generation"] < 0
        or not isinstance(data.get("segments"), list)
        or not data["segments"]
        or type(data.get("retired_events", 0)) is not int
        or data.get("retired_events", 0) < 0
        or type(data.get("legacy_unexplained_missing", 0)) is not int
        or data.get("legacy_unexplained_missing", 0) < 0
    ):
        raise ValueError("Unsupported archive manifest")
    if "loss_receipt" in data:
        receipt = data["loss_receipt"]
        if (
            not isinstance(receipt, str)
            or len(receipt) != 64
            or any(char not in "0123456789abcdef" for char in receipt)
        ):
            raise ValueError("Invalid archive loss receipt")
    validate_archive_tree(
        {key: value for key, value in data.items() if key != "segments"}
    )
    segment_ids: set[str] = set()
    for segment in data["segments"]:
        if (
            not isinstance(segment, dict)
            or segment.get("schema_version") != SCHEMA
            or not isinstance(segment.get("segment_id"), str)
            or not isinstance(segment.get("timezone"), str)
            or not isinstance(segment.get("daily"), dict)
            or not isinstance(segment.get("chunks"), list)
            or "events" in segment
            or "plans" in segment
            or type(segment.get("sequence")) is not int
            or type(segment.get("dropped_events")) is not int
            or segment["dropped_events"] < 0
            or segment["sequence"] < 0
            or segment["segment_id"] in segment_ids
        ):
            raise ValueError("Invalid archive segment metadata")
        _validate_archive_metadata(
            {key: value for key, value in segment.items() if key != "chunks"}
        )
        for chunk in segment["chunks"]:
            validate_archive_tree([chunk])
        segment_ids.add(segment["segment_id"])
    return data


def _declared_sequences(segment: dict) -> int:
    """Estimate the intended row count only for legacy counter normalization."""
    references = {}
    for chunk in segment["chunks"]:
        try:
            name = _name(chunk["name"])
            first, last, count = (chunk[key] for key in ("first", "last", "count"))
        except KeyError, TypeError, ValueError:
            continue
        if (
            all(type(value) is int for value in (first, last, count))
            and 0 < first <= last
            and 0 < count <= min(CHUNK_EVENTS, last - first + 1)
        ):
            if last > segment["sequence"]:
                raise _InvalidManifest("Chunk range exceeds archive sequence")
            references[name] = count
    return min(sum(references.values()), segment["sequence"])


def _legacy_data(payload: bytes) -> dict:
    decoder = zlib.decompressobj()
    raw = decoder.decompress(payload, MAX_LEGACY_BYTES + 1)
    if len(raw) > MAX_LEGACY_BYTES or not decoder.eof or decoder.unused_data:
        raise ValueError("Invalid migration backup")
    return json.loads(raw)


class ArchiveStorage:
    """The pending slot coalesces snapshots, never individual event records.

    Every snapshot owns its row list. A newer snapshot includes all retained
    previous rows, so a single pending slot bounds memory without silently
    dropping intervening commands. Only the worker owns codec/cache/files.
    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self.path = archive_directory(hass, entry_id)
        self.generation = 0
        self.restore_timing = RestoreTiming()
        self.last_error: str | None = None
        self._pending: _Save | None = None
        self._task: asyncio.Task | None = None
        self._cancel: Callable[[], None] | None = None
        self._closed = False
        self._cache: _ChunkCache = {}
        self._recorded_groups: dict[tuple, tuple[_RecordedEvent, ...]] = {}
        self._builders: dict[tuple, ChunkEncoder] = {}
        self._verified_plans: dict[str, str] = {}
        self._protect_previous = False
        self.legacy_backup: dict | None = None
        self._verified_primary: bytes | None = None
        self._restore_warning: str | None = None

    def schedule(
        self, snapshot: dict | _RecorderSnapshot, on_commit=None, on_error=None
    ) -> None:
        if self._closed:
            return
        self._pending = _Save(snapshot, on_commit, on_error)
        if self._cancel is None and (self._task is None or self._task.done()):
            self._cancel = async_call_later(
                self.hass,
                SAVE_DELAY_S,
                HassJob(self._start, cancel_on_shutdown=True),
            )

    @callback
    def _start(self, _now=None) -> None:
        self._cancel = None
        if not self._closed and self._pending is not None:
            self._task = self.hass.async_create_background_task(
                self._drain(), "battery_manager_archive_writer"
            )

    async def _drain(self) -> None:
        while self._pending is not None:
            save, self._pending = self._pending, None
            job = self.hass.async_add_executor_job(self._write, save.snapshot)
            try:
                result = await async_finish_job(job)
            except asyncio.CancelledError:
                # async_finish_job waited for the executor even on shutdown.
                # An already-visible commit still owns its retention result.
                if not job.cancelled():
                    if err := job.exception():
                        self._write_failed(save, type(err).__name__)
                    else:
                        self._acknowledge(save, job.result())
                raise
            except Exception as err:
                self._write_failed(save, type(err).__name__)
            else:
                self._acknowledge(save, result)

    def _write_failed(self, save: _Save, reason: str) -> None:
        self.last_error = reason
        self._builders.clear()
        if save.on_error is not None:
            save.on_error()

    def _acknowledge(self, save: _Save, result: dict) -> None:
        if self._pending is not None:
            evicted = result["evicted_sequences"]
            pending = self._pending.snapshot
            data = pending.data if isinstance(pending, _RecorderSnapshot) else pending
            for segment in data["segments"]:
                if dropped := evicted.get(segment["segment_id"]):
                    count = len(segment["events"])
                    segment["events"] = [
                        row
                        for row in segment["events"]
                        if row["sequence"] not in dropped
                    ]
                    segment["dropped_events"] += count - len(segment["events"])
        if save.on_commit is not None:
            save.on_commit(result)
        if error := result.get("write_error"):
            self._write_failed(save, error)
        else:
            self.last_error = self._restore_warning

    async def async_flush(
        self, snapshot: dict | _RecorderSnapshot, on_commit=None, on_error=None
    ) -> None:
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        self._pending = _Save(snapshot, on_commit, on_error)
        if self._task is None or self._task.done():
            self._task = self.hass.async_create_background_task(
                self._drain(), "battery_manager_archive_flush"
            )
        await async_finish_job(self._task)

    def stop_scheduling(self) -> None:
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        self._closed = True

    async def async_restore_job[T](self, action: Callable[[], T]) -> T:
        """Measure actual thread admission independently of loop resumption."""
        timing = self.restore_timing
        queued = perf_counter()

        def run() -> T:
            timing.queue_ms += (perf_counter() - queued) * 1000
            started = thread_time()
            try:
                return action()
            finally:
                timing.cpu_ms += (thread_time() - started) * 1000

        return await async_finish_job(self.hass.async_add_executor_job(run))

    async def async_load(self) -> dict | None:
        self.restore_timing = RestoreTiming()
        return await self.async_restore_job(self._load)

    def _warn_restore(self, warning: str) -> None:
        self._restore_warning = self._restore_warning or warning
        self.last_error = self._restore_warning

    def _load(self) -> dict | None:
        try:
            return self._load_archive()
        except OSError as err:
            # An unreadable archive may be newer than every fallback.
            self.last_error = type(err).__name__
            return None

    def _load_archive(self) -> dict | None:
        self._verified_primary = None
        self._protect_previous = False
        partial = None
        current = None
        chunks: dict[str, _DecodedChunk] = {}
        for name in ("manifest.json", "manifest.previous.json"):
            path = self.path / name
            try:
                with self.restore_timing.measure("io_ms"):
                    if path.stat().st_size > MAX_MANIFEST_BYTES:
                        raise ValueError("Oversized archive manifest")
                    with path.open("rb") as stream:
                        raw = stream.read(MAX_MANIFEST_BYTES + 1)
                with self.restore_timing.measure("decode_ms"):
                    manifest = _manifest(raw)
                decoded = self._decode_manifest(
                    manifest, raw if name == "manifest.json" else None, chunks
                )
            except FileNotFoundError:
                continue
            except ValueError, KeyError, TypeError, RecursionError:
                self._warn_restore("manifest_recovery")
            else:
                if decoded.complete:
                    if (
                        name == "manifest.json"
                        and not decoded.separate_loss
                        and any(
                            segment["dropped_events"]
                            for segment in decoded.snapshot["segments"]
                        )
                    ):
                        current = decoded
                        continue
                    if name != "manifest.json" and current is not None:
                        decoded = self._reconcile_generations(current, decoded)
                    if decoded.redundant:
                        self._warn_restore("chunk_recovery")
                    return self._adopt(decoded)
                self._warn_restore(
                    "manifest_recovery"
                    if decoded.conflicting_segments
                    or decoded.separate_loss
                    and any(
                        decoded.reported_loss[segment["segment_id"]]
                        > segment["dropped_events"]
                        for segment in decoded.snapshot["segments"]
                    )
                    else "chunk_recovery"
                )
                if name == "manifest.json":
                    current = decoded
                if partial is None:
                    partial = decoded

        if current is not None and current.complete:
            if current.redundant:
                self._warn_restore("chunk_recovery")
            return self._adopt(current)

        try:
            data = self._load_legacy()
            if data is not None:
                if partial is not None:
                    # Prefer the intact migration generation only when its
                    # full validation succeeds against the same contracts.
                    OperationArchive().restore(data)
                self._warn_restore("migration_recovery")
                return data
        except ValueError, KeyError, TypeError, RecursionError, zlib.error:
            if partial is None:
                raise
        return self._adopt(partial) if partial is not None else None

    def _adopt(self, decoded: _Generation) -> dict:
        self.generation = decoded.generation
        self._cache = decoded.cache
        self._recorded_groups.clear()
        if decoded.conflicting_segments or (
            not decoded.complete
            and any(
                not segment["events"]
                and decoded.reported_loss[segment["segment_id"]]
                < segment["dropped_events"]
                and not reference["chunks"]
                for segment, reference in zip(
                    decoded.snapshot["segments"],
                    decoded.manifest["segments"],
                    strict=True,
                )
            )
        ):
            self._protect_previous = True
        self._verified_plans = {
            key: blob
            for segment in decoded.snapshot["segments"]
            for key, blob in segment["plans"].items()
        }
        if (
            decoded.complete
            and not decoded.redundant
            and (
                decoded.separate_loss
                or not any(
                    segment["dropped_events"]
                    for segment in decoded.snapshot["segments"]
                )
            )
        ):
            self._verified_primary = decoded.primary
        return decoded.snapshot

    def _restore_recorded(self, archive: OperationArchive, data: dict) -> None:
        """Bind verified chunk contents to the Recorder's newly owned rows."""
        archive.restore(data)
        histories = dict(archive._past)
        histories[archive.segment_id] = archive
        rows_by_segment = {
            identity: {
                row.sequence: row
                for row in history._events
                if type(row) is _RecordedEvent
            }
            for identity, history in histories.items()
        }
        receipts = {}
        for identity, (_, sequences, content) in self._cache.items():
            rows = rows_by_segment.get(identity[0], {})
            group = tuple(rows[seq] for seq in sequences if seq in rows)
            if (
                len(group) == len(sequences)
                and all(row.hour == identity[1] for row in group)
                and _recorded_content(group) == content
            ):
                receipts[identity] = group
        self._recorded_groups = receipts

    def _load_legacy(self) -> dict | None:
        backup = self.path / "legacy.json.zlib"
        with self.restore_timing.measure("io_ms"):
            try:
                # The compressed backup and its decoded payload are bounded.
                if backup.stat().st_size > MAX_LEGACY_BYTES:
                    raise ValueError("Oversized migration backup")
                with backup.open("rb") as stream:
                    compressed = stream.read(MAX_LEGACY_BYTES + 1)
            except FileNotFoundError:
                return None
        with self.restore_timing.measure("decode_ms"):
            if len(compressed) > MAX_LEGACY_BYTES:
                raise ValueError("Oversized migration backup")
            return _legacy_data(compressed)

    def _decode_manifest(
        self, manifest: dict, primary: bytes | None, chunks: dict[str, _DecodedChunk]
    ) -> _Generation:
        segments = []
        cache = {}
        separate_loss = "loss_receipt" in manifest
        valid_receipt = separate_loss and manifest["loss_receipt"] == _loss_receipt(
            manifest
        )
        clean = not separate_loss or valid_receipt
        redundant = False
        retired = manifest.get("retired_events", 0)
        reported_loss = {}
        conflicting_segments: set[str] = set()
        for segment in manifest["segments"]:
            segment_id = segment["segment_id"]
            history = {key: value for key, value in segment.items() if key != "chunks"}
            verified_plans = _DecodedPlans()
            history["events"], history["plans"] = [], verified_plans
            segment_cache: _ChunkCache = {}
            segment_clean = True
            by_sequence: dict[int, dict] = {}
            try:
                declared = _declared_sequences(segment)
                for chunk in segment["chunks"]:
                    try:
                        name = _name(chunk["name"])
                        if name not in chunks:
                            chunks[name] = self._decode_archive_chunk(name)
                        events, plans, blob_bytes = chunks[name]
                        event_sequences = tuple(row["sequence"] for row in events)
                        if (
                            event_sequences
                            and event_sequences[-1] > segment["sequence"]
                        ):
                            raise _InvalidManifest(
                                "Event sequence exceeds archive sequence"
                            )
                        count = chunk["count"]
                        if (
                            type(count) is not int
                            or count != len(events)
                            or not 0 < count <= CHUNK_EVENTS
                        ):
                            raise ValueError("Archive event count mismatch")
                        hour = chunk["hour"]
                        first, last = chunk["first"], chunk["last"]
                        if (
                            type(first) is not int
                            or type(last) is not int
                            or first != event_sequences[0]
                            or last != event_sequences[-1]
                            or any(_utc_hour(row["at"]) != hour for row in events)
                        ):
                            raise ValueError("Archive chunk metadata mismatch")
                        identity = (segment_id, hour, first)
                        if by_sequence.keys().isdisjoint(event_sequences):
                            segment_cache[identity] = (
                                {**chunk, "bytes": blob_bytes},
                                event_sequences,
                                _event_content(events),
                            )
                        else:
                            redundant = True
                            segment_clean = False
                            for row in events:
                                if (
                                    earlier := by_sequence.get(row["sequence"])
                                ) is not None and json.dumps(
                                    earlier, sort_keys=True, allow_nan=False
                                ) != json.dumps(row, sort_keys=True, allow_nan=False):
                                    raise _InvalidManifest(
                                        "Conflicting archived event sequence"
                                    )
                            events = [
                                row
                                for row in events
                                if row["sequence"] not in by_sequence
                            ]
                        if events:
                            verified_plans.extend_verified(plans)
                            history["events"].extend(events)
                        by_sequence.update((row["sequence"], row) for row in events)
                    except _InvalidManifest:
                        raise
                    except (
                        FileNotFoundError,
                        ValueError,
                        KeyError,
                        TypeError,
                        IndexError,
                        OverflowError,
                        RecursionError,
                        zlib.error,
                    ):
                        segment_clean = False
                if segment["chunks"] and not by_sequence and not declared:
                    raise _InvalidManifest("No usable chunk references")
            except _InvalidManifest:
                if len(manifest["segments"]) == 1:
                    raise
                conflicting_segments.add(segment_id)
                segment_clean = False
                history["events"] = []
                history["plans"] = _DecodedPlans()
                by_sequence.clear()
            else:
                cache.update(segment_cache)
            lost = segment["sequence"] - len(by_sequence)
            reported_lost = segment["dropped_events"]
            reported_loss[segment_id] = reported_lost
            if reported_lost > lost:
                if valid_receipt:
                    raise _InvalidManifest("Invalid local loss count")
                if separate_loss:
                    redundant = True
                else:
                    # The old counter mixes in losses from prior segments.
                    redundant |= bool(lost)
                    retired += reported_lost - lost
                    reported_lost = lost
            clean &= segment_clean and lost == reported_lost
            history["dropped_events"] = lost
            history["events"].sort(key=lambda row: row["sequence"])
            segments.append(history)
        snapshot = {
            "schema_version": 2,
            "segments": segments,
            **(
                {"retired_events": retired}
                if retired or "retired_events" in manifest
                else {}
            ),
        }
        if "legacy_unexplained_missing" in manifest:
            snapshot["legacy_unexplained_missing"] = manifest[
                "legacy_unexplained_missing"
            ]
        return _Generation(
            snapshot,
            manifest["generation"],
            cache,
            clean,
            primary,
            redundant,
            reported_loss,
            manifest.get("retired_events", 0),
            separate_loss,
            valid_receipt,
            manifest,
            conflicting_segments,
        )

    def _decode_archive_chunk(self, name: str) -> _DecodedChunk:
        with self.restore_timing.measure("io_ms"):
            path = self.path / name
            if path.stat().st_size > MAX_CHUNK_FILE_BYTES:
                raise ValueError("Oversized archive file")
            with path.open("rb") as stream:
                blob = stream.read(MAX_CHUNK_FILE_BYTES + 1)
            if len(blob) > MAX_CHUNK_FILE_BYTES:
                raise ValueError("Oversized archive file")
        with self.restore_timing.measure("verify_ms"):
            if hashlib.sha256(blob).hexdigest() != name[:64]:
                raise ValueError("Archive file checksum mismatch")
        events, plans = _DecodedPlans.from_chunk(blob, timing=self.restore_timing)
        return events, plans, len(blob)

    def _reconcile_generations(
        self, current: _Generation, previous: _Generation
    ) -> _Generation:
        current_segments = current.snapshot["segments"]
        previous_segments = {
            segment["segment_id"]: segment for segment in previous.snapshot["segments"]
        }
        common = {
            segment["segment_id"]
            for segment in current_segments
            if segment["segment_id"] in previous_segments
        }
        if current.generation <= previous.generation:
            return previous
        uncertain = [
            segment["segment_id"]
            for segment in current_segments
            if segment["segment_id"] in common
        ] != [identity for identity in previous_segments if identity in common]
        proven = (
            self._restore_loss_receipt(current, previous)
            if current.separate_loss and not current.valid_receipt
            else None
        )
        segments = []
        repaired = False
        conflicting = False
        has_newer_rows = False
        retired = current.archived_retired
        for segment in current_segments:
            identity = segment["segment_id"]
            missing = segment["dropped_events"]
            reported = current.reported_loss[identity]
            historical = max(0, reported - missing) if not current.separate_loss else 0
            earlier = previous_segments.get(identity)
            if earlier is not None:
                events = {row["sequence"]: row for row in segment["events"]}
                candidates, conflict = self._compare_segment(segment, earlier, events)
                if conflict or identity in current.conflicting_segments:
                    segments.append(earlier)
                    uncertain = conflicting = True
                    if not previous.separate_loss:
                        retired += max(
                            0,
                            previous.reported_loss[identity]
                            - earlier["dropped_events"],
                        )
                    continue
                need = None
                if proven is not None:
                    need = missing - reported
                    expected = proven.get(identity, set())
                    candidates = [
                        row for row in candidates if row["sequence"] in expected
                    ]
                elif current.valid_receipt and missing == reported:
                    need = 0
                elif not current.separate_loss and not previous.separate_loss:
                    previous_local = earlier["dropped_events"]
                    historical = max(
                        0, previous.reported_loss[identity] - previous_local
                    )
                    local = reported - historical
                    if missing == local:
                        need = 0
                    elif local == previous_local:
                        # No newly retired sequence can account for a missing
                        # predecessor row while the local counter is unchanged.
                        need = missing - local
                if need and 0 < need == len(candidates) and need <= missing:
                    repaired = True
                    events.update((row["sequence"], row) for row in candidates)
                    plans = _DecodedPlans()
                    plans.extend_verified(segment["plans"])
                    plans.extend_verified(
                        earlier["plans"],
                        {
                            row["plan_id"]
                            for row in candidates
                            if row["plan_id"] is not None
                        },
                    )
                    segment = {
                        **segment,
                        "plans": plans,
                        "events": [events[key] for key in sorted(events)],
                        "dropped_events": missing - need,
                    }
                elif candidates and need != 0:
                    uncertain = True
            if segment["events"] and segment["events"][-1]["sequence"] > (
                earlier["sequence"] if earlier is not None else 0
            ):
                has_newer_rows = True
            if not current.separate_loss:
                retired += historical
            segments.append(segment)
        if (
            (not current.complete or conflicting)
            and not has_newer_rows
            and not repaired
        ):
            return previous
        if uncertain:
            # There is verified evidence on disk that cannot be assigned
            # uniquely. Keep it through subsequent writes and cold restarts.
            self._protect_previous = True
        if (
            not repaired
            and not uncertain
            and retired == current.snapshot.get("retired_events", 0)
        ):
            return current
        self._warn_restore(
            "manifest_recovery" if current.redundant else "chunk_recovery"
        )
        snapshot = {**current.snapshot, "segments": segments}
        if retired or "retired_events" in snapshot:
            snapshot["retired_events"] = retired
        return replace(current, snapshot=snapshot, primary=None, redundant=True)

    @staticmethod
    def _compare_segment(
        current: dict, previous: dict, events: dict[int, dict]
    ) -> tuple[list[dict], bool]:
        if (
            previous["timezone"] != current["timezone"]
            or previous["sequence"] > current["sequence"]
        ):
            return [], True
        missing = []
        for row in previous["events"]:
            retained = events.get(row["sequence"])
            if retained is None:
                missing.append(row)
            elif retained is not row and json.dumps(
                retained, sort_keys=True, allow_nan=False
            ) != json.dumps(row, sort_keys=True, allow_nan=False):
                return [], True
        return missing, False

    @staticmethod
    def _restore_loss_receipt(
        current: _Generation, previous: _Generation
    ) -> dict[str, set[int]] | None:
        """Return the sequence IDs bound to the exact restored inventory."""
        segments = []
        recovered: dict[str, set[int]] = {}
        prior = {
            (identity[0], chunk["name"]): sequences
            for identity, (chunk, sequences, _) in previous.cache.items()
        }
        prev_refs = {
            segment["segment_id"]: segment["chunks"]
            for segment in previous.manifest["segments"]
        }
        current_rows = {
            segment["segment_id"]: {row["sequence"] for row in segment["events"]}
            for segment in current.snapshot["segments"]
        }
        for segment in current.manifest["segments"]:
            identity = segment["segment_id"]
            chunks = segment["chunks"]
            combined = chunks.copy()
            try:
                missing = (
                    segment["sequence"]
                    - segment["dropped_events"]
                    - _declared_sequences(segment)
                )
                if missing < 0:
                    return None
                if missing == 0:
                    segments.append(segment)
                    continue
                present = {chunk["name"] for chunk in chunks}
                for ref in prev_refs.get(identity, ()):
                    name = ref["name"]
                    sequences = prior.get((identity, name))
                    if (
                        sequences is not None
                        and name not in present
                        and current_rows[identity].isdisjoint(sequences)
                    ):
                        combined.append(ref)
                        recovered.setdefault(identity, set()).update(sequences)
                if len(recovered.get(identity, set())) != missing:
                    return None
                first_by_hour: dict[str, int] = {}
                for ref in combined:
                    first_by_hour[ref["hour"]] = min(
                        first_by_hour.get(ref["hour"], ref["first"]), ref["first"]
                    )
                combined.sort(
                    key=lambda ref: (first_by_hour[ref["hour"]], ref["first"])
                )
            except KeyError, TypeError, _InvalidManifest:
                return None
            segments.append({**segment, "chunks": combined})
        candidate = {**current.manifest, "segments": segments}
        return (
            recovered if candidate["loss_receipt"] == _loss_receipt(candidate) else None
        )

    def _write(self, source: dict | _RecorderSnapshot) -> dict:
        recorded = type(source) is _RecorderSnapshot
        snapshot = source.data if isinstance(source, _RecorderSnapshot) else source
        if self._protect_previous:
            raise ValueError("Unresolved predecessor archive evidence")
        validate_archive_tree(
            {key: value for key, value in snapshot.items() if key != "segments"}
        )
        self.path.mkdir(parents=True, exist_ok=True)
        previous = self.path / "manifest.json"
        verified: dict[str, int | None] = {}
        legacy = None
        if (
            self.legacy_backup is not None
            and not (self.path / "legacy.json.zlib").exists()
        ):
            OperationArchive().restore(self.legacy_backup)
            raw_legacy = compact(self.legacy_backup)
            if len(raw_legacy) > MAX_LEGACY_BYTES:
                raise ValueError("Oversized legacy archive")
            legacy = zlib.compress(raw_legacy)
            if len(legacy) > MAX_LEGACY_BYTES:
                raise ValueError("Oversized migration backup")
        segments, active = [], set()
        staged_cache: _ChunkCache = {}
        staged_groups: dict[tuple, tuple[_RecordedEvent, ...]] = {}
        pending_files: dict[str, bytes] = {}
        chunk_sequences: dict[str, tuple[int, ...]] = {}
        staged_plans: dict[str, str] = {}
        for segment in snapshot["segments"]:
            groups: dict[str, list[dict | _RecordedEvent]] = defaultdict(list)
            events = segment["events"]
            upper = segment["sequence"]
            if (
                type(upper) is not int
                or not isinstance(events, list)
                or type(segment["dropped_events"]) is not int
                or segment["dropped_events"] != upper - len(events)
            ):
                raise ValueError("Invalid archive snapshot counters")
            preceding = 0
            for event in events:
                if recorded:
                    if type(event) is not _RecordedEvent or event.sequence <= preceding:
                        raise ValueError("Invalid Recorder snapshot sequence")
                    hour = event.hour
                else:
                    event_at = archived_event_at(event, preceding)
                    hour = event_at.astimezone(UTC).isoformat()[:13]
                preceding = event["sequence"]
                if preceding > upper:
                    raise ValueError("Invalid archive snapshot sequence")
                if (key := event["plan_id"]) is not None:
                    blob = segment["plans"][key]
                    if not isinstance(blob, str):
                        raise ValueError("Invalid archive plan blob")
                    checked = staged_plans.get(key, self._verified_plans.get(key))
                    if checked is not blob and checked != blob:
                        plan = unpack_plan(blob)
                        if hashlib.sha256(compact(plan)).hexdigest() != key:
                            raise ValueError("Plan checksum mismatch")
                    staged_plans[key] = blob
                groups[hour].append(event)
            metadata = {
                key: value
                for key, value in segment.items()
                if key not in ("events", "plans")
            }
            metadata["chunks"] = []
            for hour, rows in groups.items():
                for offset in range(0, len(rows), CHUNK_EVENTS):
                    group = rows[offset : offset + CHUNK_EVENTS]
                    owned = tuple(cast(list[_RecordedEvent], group)) if recorded else ()
                    event_sequences = (
                        tuple(row.sequence for row in owned)
                        if owned
                        else tuple(row["sequence"] for row in cast(list[dict], group))
                    )
                    identity = (segment["segment_id"], hour, event_sequences[0])
                    cached, previous_sequences, previous_content = self._cache.get(
                        identity, (None, (), b"")
                    )
                    if (
                        owned
                        and owned == self._recorded_groups.get(identity)
                        and cached is not None
                        and self._verify_chunk_file(cached["name"], verified)
                        is not None
                    ):
                        content = previous_content
                    else:
                        events = (
                            _recorded_events(owned)
                            if owned
                            else cast(list[dict], group)
                        )
                        content = _event_content(events)
                        if (
                            cached is None
                            or previous_sequences != event_sequences
                            or previous_content != content
                            or self._verify_chunk_file(cached["name"], verified) is None
                        ):
                            if (
                                event_sequences[: len(previous_sequences)]
                                != previous_sequences
                                or previous_sequences
                                and previous_content
                                != _event_content(events[: len(previous_sequences)])
                            ):
                                self._builders.pop(identity, None)
                            encoder = self._builders.setdefault(
                                identity, ChunkEncoder()
                            )
                            for event in events:
                                if event["plan_id"] is not None:
                                    key = event["plan_id"]
                                    encoder.append(key, segment["plans"][key])
                            blob = encoder.finish(events)
                            name = hashlib.sha256(blob).hexdigest() + ".bmar"
                            if self._verify_chunk_file(name, verified) is None:
                                pending_files[name] = blob
                            cached = {
                                "name": name,
                                "bytes": len(blob),
                                "hour": hour,
                                "first": events[0]["sequence"],
                                "last": events[-1]["sequence"],
                                "count": len(events),
                            }
                    staged_cache[identity] = cached, event_sequences, content
                    if owned:
                        staged_groups[identity] = owned
                    metadata["chunks"].append(dict(cached))
                    chunk_sequences[cached["name"]] = event_sequences
                    if offset + CHUNK_EVENTS >= len(rows) and hour == max(groups):
                        active.add(identity)
            segments.append(metadata)
        chunks = sorted(
            ((segment, chunk) for segment in segments for chunk in segment["chunks"]),
            key=lambda pair: (pair[1]["hour"], pair[1]["first"]),
        )
        total_bytes = sum(chunk["bytes"] for _, chunk in chunks)
        total_events = sum(chunk["count"] for _, chunk in chunks)
        evicted: dict[str, set[int]] = defaultdict(set)
        while chunks and (
            total_bytes > RETAINED_BUDGET_BYTES or total_events > EVENT_BUDGET
        ):
            segment, chunk = chunks.pop(0)
            segment["chunks"].remove(chunk)
            segment["dropped_events"] += chunk["count"]
            evicted[segment["segment_id"]].update(chunk_sequences[chunk["name"]])
            total_bytes -= chunk["bytes"]
            total_events -= chunk["count"]
        manifest: dict[str, Any] = {
            "schema_version": 3,
            "generation": self.generation + 1,
            "segments": segments,
        }
        for key in ("retired_events", "legacy_unexplained_missing"):
            if key in snapshot:
                manifest[key] = snapshot[key]
        _validate_manifest(manifest)
        manifest["loss_receipt"] = _loss_receipt(manifest)
        raw = compact(manifest)
        if len(raw) > MAX_MANIFEST_BYTES:
            raise ValueError("Archive metadata exceeds bound")
        retained_names = {
            chunk["name"] for segment in segments for chunk in segment["chunks"]
        }
        unchanged = False
        had_primary = False
        with suppress(FileNotFoundError):
            size = previous.stat().st_size
            with previous.open("rb") as stream:
                had_primary = True
                unchanged = (
                    self._verified_primary is not None
                    and size == len(self._verified_primary) <= MAX_MANIFEST_BYTES
                    and stream.read(MAX_MANIFEST_BYTES + 1) == self._verified_primary
                )
        if unchanged and self._verified_primary is not None:
            unchanged = all(
                self._verify_chunk_file(chunk["name"], verified) is not None
                for segment in json.loads(self._verified_primary)["segments"]
                for chunk in segment["chunks"]
            )
        # A rejected snapshot must leave both stored generations and their
        # referenced chunks in place. Rotation and cleanup start after preflight.
        if unchanged and self._verified_primary is not None:
            self._bounded_atomic(
                self.path / "manifest.previous.json", self._verified_primary
            )
        if unchanged or not had_primary:
            self._reclaim_unreferenced(set(retained_names))
        if legacy is not None:
            self._bounded_atomic(self.path / "legacy.json.zlib", legacy)
        for name, blob in pending_files.items():
            if name in retained_names:
                self._bounded_atomic(self.path / name, blob)
        # A failed transaction keeps the old manifest authoritative. Temporary
        # files and unreferenced chunks are harmless and reclaimed after commit.
        disk_bytes = sum(
            path.stat().st_size for path in self.path.iterdir() if path.is_file()
        )
        if disk_bytes + len(raw) > DISK_BUDGET_BYTES:
            raise ValueError("Archive transaction exceeds disk budget")
        self._bounded_atomic(previous, raw)
        self.generation = manifest["generation"]
        self._verified_primary = None
        self.legacy_backup = None
        self._cache = staged_cache
        self._recorded_groups.clear()
        self._verified_plans = staged_plans
        self._builders = {
            key: value for key, value in self._builders.items() if key in active
        }
        error = None
        try:
            directory = os.open(self.path, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            self._verified_primary = raw
            self._collect_unreferenced()
            self._recorded_groups = {
                identity: group
                for identity, group in staged_groups.items()
                if staged_cache[identity][0]["name"] in retained_names
            }
        except OSError as err:
            # The rename is already visible. Confirm the committed retention
            # even if durability or unreferenced-file cleanup needs attention.
            error = type(err).__name__
        # This acknowledgement is local to the writer/Recorder. The on-disk
        # manifest keeps its established format and chunk boundaries.
        return {
            **manifest,
            "evicted_sequences": dict(evicted),
            "write_error": error,
        }

    def _verify_chunk_file(
        self, name: str, verified: dict[str, int | None]
    ) -> int | None:
        if name not in verified:
            verified[name] = None
            try:
                with (self.path / _name(name)).open("rb") as stream:
                    blob = stream.read(MAX_CHUNK_FILE_BYTES + 1)
            except FileNotFoundError:
                return None
            if (
                len(blob) <= MAX_CHUNK_FILE_BYTES
                and hashlib.sha256(blob).hexdigest() == name[:64]
            ):
                verified[name] = len(blob)
        return verified[name]

    def _bounded_atomic(self, path: Path, payload: bytes) -> None:
        # Include the temporary file before writing. Failure must retain the
        # current evidence without growing an unbounded orphan collection.
        size = sum(
            file.stat().st_size for file in self.path.iterdir() if file.is_file()
        )
        if size + len(payload) > DISK_BUDGET_BYTES:
            raise ValueError("Archive transaction exceeds disk budget")
        _atomic(path, payload)

    def _collect_unreferenced(self) -> None:
        self._reclaim_unreferenced(set())

    def _reclaim_unreferenced(self, protected: set[str]) -> None:
        for name in ("manifest.json", "manifest.previous.json"):
            path = self.path / name
            try:
                if path.stat().st_size > MAX_MANIFEST_BYTES:
                    continue
                with path.open("rb") as stream:
                    raw = stream.read(MAX_MANIFEST_BYTES + 1)
                if len(raw) > MAX_MANIFEST_BYTES:
                    continue
                segments = json.loads(raw)["segments"]
            except FileNotFoundError, ValueError, KeyError, TypeError, RecursionError:
                continue
            if not isinstance(segments, list):
                continue
            for segment in segments:
                chunks = segment.get("chunks") if isinstance(segment, dict) else None
                if isinstance(chunks, list):
                    for chunk in chunks:
                        with suppress(ValueError, KeyError, TypeError):
                            protected.add(_name(chunk["name"]))
        for path in self.path.iterdir():
            if path.suffix == ".tmp" or (
                path.suffix == ".bmar" and path.name not in protected
            ):
                path.unlink()

    async def async_mark_restored(self) -> None:
        """Retire migration backup only after a verified successful reload."""

        def cleanup() -> None:
            with self.restore_timing.measure("io_ms"):
                (self.path / "legacy.json.zlib").unlink(missing_ok=True)

        await self.async_restore_job(cleanup)

    async def async_remove(self) -> None:
        self.stop_scheduling()
        if self._task is not None:
            await asyncio.shield(self._task)
        await self.hass.async_add_executor_job(shutil.rmtree, self.path, True)
