"""Version-2 journal envelope preserving each recording timezone."""

from __future__ import annotations

from bisect import bisect_right
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
from operator import itemgetter
from uuid import uuid4

from . import operation_history as journal
from .core.replay import decode
from .operation_history import OperationHistory

ARCHIVE_SCHEMA = 2


def _merge_reports(target: dict, delta: dict) -> None:
    """Keep aggregates when startup itself outlasts detailed retention."""
    for key, value in delta.items():
        if key not in target:
            target[key] = value
        elif isinstance(value, dict):
            _merge_reports(target[key], value)
        elif key == "soc_min_percent":
            target[key] = min(target[key], value)
        elif key == "soc_max_percent":
            target[key] = max(target[key], value)
        elif key != "day":
            target[key] += value


@dataclass(frozen=True, slots=True)
class _RecorderSnapshot:
    data: dict

    def export(self) -> dict:
        for segment in self.data["segments"]:
            segment["events"] = [row.as_dict() for row in segment["events"]]
        return self.data


class OperationArchive(OperationHistory):
    """Current journal plus immutable-timezone predecessors.

    A timezone change opens a new segment. Older daily attribution is never
    relabelled and an observation interval never bridges the change/restart.
    """

    def __init__(self, timezone: str = "UTC", *, recorder_owned: bool = False) -> None:
        super().__init__(timezone, recorder_owned=recorder_owned)
        self.retired_events = 0
        self.legacy_unexplained_missing = 0
        self._past: list[tuple[str, OperationHistory]] = []
        self.segment_id = uuid4().hex
        self._handoff_plans: dict | None = None

    def export(self) -> dict:
        segments = [
            {**history.export(), "segment_id": identity}
            for identity, history in self._past
        ]
        segments.append({**super().export(), "segment_id": self.segment_id})
        return {
            "schema_version": ARCHIVE_SCHEMA,
            "segments": segments,
            **self._retention_metadata(),
        }

    def _retention_metadata(self) -> dict[str, int]:
        return {
            key: value
            for key, value in (
                ("retired_events", self.retired_events),
                ("legacy_unexplained_missing", self.legacy_unexplained_missing),
            )
            if value
        }

    def snapshot(self) -> dict:
        return self._archive_snapshot(storage=False)

    def _storage_snapshot(self) -> dict | _RecorderSnapshot:
        if self._recorder_owned:
            return _RecorderSnapshot(self._archive_snapshot(storage=True))
        return self.snapshot()

    def _archive_snapshot(self, *, storage: bool) -> dict:
        histories = [*self._past, (self.segment_id, self)]
        return {
            "schema_version": ARCHIVE_SCHEMA,
            **self._retention_metadata(),
            "segments": [
                {
                    **history._snapshot(
                        list(history._events if storage else history.events)
                    ),
                    "segment_id": identity,
                }
                for identity, history in histories
            ],
        }

    def retention(self) -> dict:
        histories = [history for _, history in self._past] + [self]
        bounds = [
            history.event_time_bounds() for history in histories if history._events
        ]
        first = [oldest for oldest, _ in bounds if oldest is not None]
        last = [latest for _, latest in bounds if latest is not None]
        key = datetime.fromisoformat
        return {
            "earliest_at": min(first, key=key) if first else None,
            "latest_at": max(last, key=key) if last else None,
            "event_count": sum(len(history._events) for history in histories),
        }

    def restore(self, data: dict) -> None:
        if not isinstance(data, dict) or data.get("schema_version") not in (
            1,
            ARCHIVE_SCHEMA,
        ):
            raise ValueError("Invalid operation archive")
        journal.validate_archive_tree(
            {
                key: value
                for key, value in data.items()
                if key not in ("segments", "events", "plans")
            }
        )
        segments = (
            data.get("segments")
            if data.get("schema_version") == ARCHIVE_SCHEMA
            else [data]
        )
        if not isinstance(segments, list) or not segments:
            raise ValueError("Archive must contain ordered segments")
        retired = data.get("retired_events", 0)
        unexplained = data.get("legacy_unexplained_missing", 0)
        if (
            type(retired) is not int
            or retired < 0
            or type(unexplained) is not int
            or unexplained < 0
        ):
            raise ValueError("Invalid retired event count")
        restored = []
        identities: set[str] = set()
        for segment in segments:
            history = OperationHistory(
                segment["timezone"], recorder_owned=self._recorder_owned
            )
            history.restore(segment)
            identity = journal.segment_identity(segment)
            if not isinstance(identity, str) or identity in identities:
                raise ValueError("Invalid archive segment identity")
            identities.add(identity)
            # Old formats mixed prior retirement into the episode's counter.
            # Its surplus belongs to the archive, outside current sequences.
            missing = history.sequence - len(history._events)
            retired += max(0, history.dropped - missing)
            unexplained += max(0, missing - history.dropped)
            history.dropped = missing
            restored.append((identity, history))
        # Commit only after every segment has passed the legacy checksum and
        # structural validation. Matching zones continue the latest segment.
        if restored[-1][1].timezone == self.timezone:
            identity, current = restored.pop()
            # The isolated history was already fully validated. Re-validating
            # its exported copy doubled the expensive journal startup work.
            for name in (
                "_events",
                "plans",
                "daily",
                "sequence",
                "dropped",
                "_bytes",
                "_plan_refs",
                "_unordered_events",
                "_unordered_bounds",
            ):
                setattr(self, name, getattr(current, name))
            self._previous = self._record = self._plan_id = self._decoded = None
            self.segment_id = identity
        else:
            super().restore(OperationHistory(self.timezone).export())
            self.segment_id = uuid4().hex
        self._past = restored
        self.retired_events = retired
        self.legacy_unexplained_missing = unexplained

    @contextmanager
    def capture_handoff_plans(self):
        """Retain live plan references only while the worker appends startup."""
        self._handoff_plans = {}
        try:
            yield self._handoff_plans
        finally:
            self._handoff_plans = None

    def activate_plan(self, at, config, inputs, result, version):
        key = super().activate_plan(at, config, inputs, result, version)
        if self._handoff_plans is not None and key in self.plans:
            self._handoff_plans[key] = (self._record, self._decoded)
        return key

    def _release_plan(self, key):
        super()._release_plan(key)
        if self._handoff_plans and key not in self.plans:
            self._handoff_plans.pop(key, None)

    def startup_delta(self, consumed: int) -> dict:
        """Snapshot only the unprocessed suffix. Rows and samples never mutate."""
        first = bisect_right(self._events, consumed, key=itemgetter("sequence"))
        events = self._events[first:]
        gap = self.sequence - consumed - len(events)
        return {
            "events": events,
            "plans": dict(self.plans),
            "through": self.sequence,
            "daily": deepcopy(self.daily) if gap else None,
            "previous": self._previous,
        }

    def append_startup(self, startup: dict, offset: int, baseline: dict) -> None:
        """Replay only the new suffix on an isolated worker-owned journal.

        Applying intervals in their original order preserves exact daily replay
        (adding two floating-point daily totals can change the last bit).
        """
        self.append_delta(startup, offset, baseline, None)

    def append_delta(
        self, startup: dict, offset: int, baseline: dict, live_plans: dict | None
    ) -> None:
        """Use the live models for late events, without decoding on HA's loop."""
        for row in startup["events"]:
            self._skip_startup_gap(offset + row["sequence"] - 1)
            at = datetime.fromisoformat(row["at"])
            kind, data, key = row["kind"], row["data"], row["plan_id"]
            if key != self._plan_id:
                previous, self._plan_id = self._plan_id, key
                self._release_plan(previous)
                self._record = self._decoded = None
                if key is not None:
                    blob = startup["plans"][key]
                    if key not in self.plans:
                        self.plans[key] = blob
                        self._bytes += len(blob) + len(key) + 6
                    if live_plans is not None:
                        self._record, self._decoded = live_plans[key]
                    else:
                        record = journal.unpack_plan(blob)
                        self._record = record
                        self._decoded = tuple(
                            decode(record[name])
                            for name in ("inputs", "result", "config")
                        )
            if kind == "sample":
                self.sample(at, data["measurements"], data["actors"])
            elif kind == "observation_break":
                self.break_observation(at, data["reason"])
            else:
                if kind in ("command_result", "command_cancelled") and isinstance(
                    request := data.get("request"), int
                ):
                    data = {**data, "request": request + offset}
                self.event(at, kind, data)
        self._skip_startup_gap(offset + startup["through"])
        if startup["daily"] is not None:
            # The retained suffix cannot explain the entire day's totals.
            self._previous = startup["previous"]
            self.daily = deepcopy(baseline)
            _merge_reports(self.daily, startup["daily"])
            if startup["events"]:
                self._trim(datetime.fromisoformat(startup["events"][-1]["at"]))

    def _skip_startup_gap(self, through: int) -> None:
        if through > self.sequence:
            self.dropped += through - self.sequence
            self.sequence = through
            self._previous = None

    def _trim(self, now: datetime) -> None:
        super()._trim(now)
        for _, history in self._past:
            history._trim(now)
        # Detailed event/plan budgets are global, not multiplied by the number
        # of timezone changes. Evict oldest evidence first, keeping reports.
        histories = [history for _, history in self._past] + [self]
        while (
            sum(len(history._events) for history in histories) > journal.MAX_EVENTS
            or sum(history._bytes for history in histories) > journal.MAX_BYTES
        ):
            oldest = next((history for history in histories if history._events), None)
            if oldest is None:
                break
            oldest.drop_first_event()
        self.retired_events += sum(
            history.sequence
            for _, history in self._past
            if not history._events and not history.daily
        )
        self._past = [
            (identity, history)
            for identity, history in self._past
            if history._events or history.daily
        ]
        # Repeated timezone changes must not multiply the daily-report budget.
        # Retire whole oldest segments so retained events and reports keep their
        # replay/checksum relationship instead of pruning only half the evidence.
        while self._past and (
            len(self.daily) + sum(len(history.daily) for _, history in self._past)
            > journal.REPORT_DAYS
        ):
            _, retired = self._past.pop(0)
            self.retired_events += retired.sequence

    def reports(self) -> list[dict]:
        result: list[dict] = []
        for identity, history in [*self._past, (self.segment_id, self)]:
            result.extend(
                {**report, "segment_id": identity, "timezone": history.timezone}
                for report in history.daily.values()
            )
        return result[-journal.REPORT_DAYS :]

    @property
    def dropped_events(self) -> int:
        return (
            self.retired_events
            + self.dropped
            + sum(history.dropped for _, history in self._past)
        )
