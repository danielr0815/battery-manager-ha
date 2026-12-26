"""Version-2 journal envelope preserving each recording timezone."""

from __future__ import annotations

import json
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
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


class OperationArchive(OperationHistory):
    """Current journal plus immutable-timezone predecessors.

    A timezone change opens a new segment. Older daily attribution is never
    relabelled and an observation interval never bridges the change/restart.
    """

    def __init__(self, timezone: str = "UTC") -> None:
        super().__init__(timezone)
        self.retired_events = 0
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
        return {"retired_events": self.retired_events} if self.retired_events else {}

    def snapshot(self) -> dict:
        """Stable rows for a worker without copying each full plan or event."""
        return {
            "schema_version": ARCHIVE_SCHEMA,
            **self._retention_metadata(),
            "segments": [
                {**history.snapshot(), "segment_id": identity}
                for identity, history in self._past
            ]
            + [{**super().snapshot(), "segment_id": self.segment_id}],
        }

    def retention(self) -> dict:
        histories = [history for _, history in self._past] + [self]
        first = [history.events[0]["at"] for history in histories if history.events]
        last = [history.events[-1]["at"] for history in histories if history.events]
        key = datetime.fromisoformat
        return {
            "earliest_at": min(first, key=key) if first else None,
            "latest_at": max(last, key=key) if last else None,
            "event_count": sum(len(history.events) for history in histories),
        }

    def restore(self, data: dict) -> None:
        if not isinstance(data, dict) or data.get("schema_version") not in (
            1,
            ARCHIVE_SCHEMA,
        ):
            raise ValueError("Invalid operation archive")
        segments = (
            data.get("segments")
            if data.get("schema_version") == ARCHIVE_SCHEMA
            else [data]
        )
        if not isinstance(segments, list) or not segments:
            raise ValueError("Archive must contain ordered segments")
        retired = data.get("retired_events", 0)
        if type(retired) is not int or retired < 0:
            raise ValueError("Invalid retired event count")
        restored = []
        identities: set[str] = set()
        for segment in segments:
            history = OperationHistory(segment["timezone"])
            history.restore(segment)
            identity = journal.segment_identity(segment)
            if not isinstance(identity, str) or identity in identities:
                raise ValueError("Invalid archive segment identity")
            identities.add(identity)
            restored.append((identity, history))
        # Commit only after every segment has passed the legacy checksum and
        # structural validation. Matching zones continue the latest segment.
        if restored[-1][1].timezone == self.timezone:
            identity, current = restored.pop()
            # The isolated history was already fully validated. Re-validating
            # its exported copy doubled the expensive journal startup work.
            for name in (
                "events",
                "plans",
                "daily",
                "sequence",
                "dropped",
                "_bytes",
                "_plan_refs",
            ):
                setattr(self, name, getattr(current, name))
            self._previous = self._record = self._plan_id = self._decoded = None
            self.segment_id = identity
        else:
            super().restore(OperationHistory(self.timezone).export())
            self.segment_id = uuid4().hex
        self._past = restored
        self.retired_events = retired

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
        return {
            "events": self.events[consumed - self.sequence :],
            "plans": dict(self.plans),
            "gap": max(0, self.dropped - consumed),
            "daily": deepcopy(self.daily) if self.dropped > consumed else None,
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
        gap = startup["gap"]
        self.sequence += gap
        self.dropped += gap
        if gap:
            self._previous = None
        for row in startup["events"]:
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
        if gap:
            # The retained suffix cannot explain the entire day's totals.
            self._previous = startup["previous"]
            self.daily = deepcopy(baseline)
            _merge_reports(self.daily, startup["daily"])
            if startup["events"]:
                self._trim(datetime.fromisoformat(startup["events"][-1]["at"]))

    def _trim(self, now: datetime) -> None:
        super()._trim(now)
        for _, history in self._past:
            history._trim(now)
        # Detailed event/plan budgets are global, not multiplied by the number
        # of timezone changes. Evict oldest evidence first, keeping reports.
        histories = [history for _, history in self._past] + [self]
        while (
            sum(len(history.events) for history in histories) > journal.MAX_EVENTS
            or sum(history._bytes for history in histories) > journal.MAX_BYTES
        ):
            oldest = next((history for history in histories if history.events), None)
            if oldest is None:
                break
            row = oldest.events.pop(0)
            oldest._bytes -= len(json.dumps(row, separators=(",", ":"))) + 1
            oldest.dropped += 1
            oldest._plan_refs[row["plan_id"]] -= 1
            oldest._release_plan(row["plan_id"])
        self.retired_events += sum(
            history.sequence
            for _, history in self._past
            if not history.events and not history.daily
        )
        self._past = [
            (identity, history)
            for identity, history in self._past
            if history.events or history.daily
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
