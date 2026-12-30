"""Bounded event journal and interval-aligned daily observations, without HA."""

from __future__ import annotations

import base64
import hashlib
import json
import math
import zlib
from collections import Counter
from collections.abc import Sequence
from copy import deepcopy
from datetime import UTC, date, datetime, timedelta
from sys import float_info
from typing import TYPE_CHECKING, Any, NamedTuple, cast, overload
from zoneinfo import ZoneInfo

from .core.accounting import expected_interval as expected_interval
from .core.replay import recording, replay
from .source_health import is_percent_unit, power_unit_valid

if TYPE_CHECKING:
    from .archive_codec import RestoreTiming

SCHEMA = 1
MAX_EVENTS = 100_000
# Individual in-memory replay blobs repeat forecasts; disk chunks use exact
# deltas and a separate 64-MiB transaction bound. Keep RAM explicitly bounded
# while allowing the measured seven-day recording rate (~254 MB legacy JSON).
MAX_BYTES = 256 * 1024 * 1024
RETENTION_DAYS = 7
REPORT_DAYS = 30
MAX_SAMPLE_S = 300
MAX_PLAN_BYTES = 8 * 1024 * 1024
MAX_EVENT_DEPTH = 128
# Replay crosses local day boundaries and subtracts the retention horizons.
_FIRST_EVENT = datetime.min.replace(tzinfo=UTC) + timedelta(days=REPORT_DAYS + 1)
_LAST_EVENT = datetime.max.replace(tzinfo=UTC) - timedelta(days=2)


class _DecodedPlans(dict[str, str]):
    """Keep receipts for freshly verified BMAR blobs outside the JSON data."""

    __slots__ = ("__verified",)

    def __init__(self) -> None:
        super().__init__()
        self.__verified: dict[str, str] = {}

    @classmethod
    def from_chunk(
        cls, blob: bytes, *, timing: RestoreTiming
    ) -> tuple[list[dict], _DecodedPlans]:
        from .archive_codec import decode_chunk

        events, verified = decode_chunk(blob, timing=timing)
        plans = cls()
        plans.update(verified)
        plans.__verified.update(verified)
        return events, plans

    def extend_verified(
        self, chunk: _DecodedPlans, keys: set[str] | None = None
    ) -> None:
        """Only unchanged decoder output can add receipts to this segment."""
        if type(chunk) is not _DecodedPlans or not chunk.matches(chunk):
            raise ValueError("Unverified archive chunk plans")
        verified = (
            chunk.__verified
            if keys is None
            else {key: chunk.__verified[key] for key in keys}
        )
        self.update(verified)
        self.__verified.update(verified)

    def matches(self, plans: dict[str, str]) -> bool:
        return len(plans) == len(self.__verified) and all(
            plans.get(key) is blob for key, blob in self.__verified.items()
        )


def validate_archive_tree(data: Any, depth: int = 0) -> None:
    """Bound JSON structure before serialization or recursive copying."""
    pending = [(data, depth)]
    while pending:
        container, level = pending.pop()
        if level > MAX_EVENT_DEPTH:
            raise ValueError("Archive nesting exceeds bound")
        if isinstance(container, dict):
            if any(not isinstance(key, str) for key in container):
                raise ValueError("Invalid archive object key")
            children = container.values()
        else:
            children = container
        for value in children:
            if isinstance(value, (dict, list, tuple)):
                pending.append((value, level + 1))
            elif isinstance(value, float):
                if not math.isfinite(value):
                    raise ValueError("Nonfinite archive JSON value")
            elif value is not None and not isinstance(value, (int, str)):
                raise ValueError("Invalid archive value")


def archived_event_at(row: Any, previous_sequence: int) -> datetime:
    """Validate a journal row before any sequence or plan lookup relies on it."""
    if not isinstance(row, dict):
        raise ValueError("Invalid archived event")
    timestamp = row.get("at")
    sequence = row.get("sequence")
    if not isinstance(timestamp, str) or type(sequence) is not int:
        raise ValueError("Invalid event order or timestamp")
    at = datetime.fromisoformat(timestamp)
    if at.utcoffset() is None or sequence <= previous_sequence:
        raise ValueError("Invalid event order or timestamp")
    try:
        utc = at.astimezone(UTC)
    except OverflowError as err:
        raise ValueError("Invalid event UTC timestamp") from err
    if not _FIRST_EVENT <= utc <= _LAST_EVENT:
        raise ValueError("Event timestamp outside replay range")
    data, kind = row.get("data"), row.get("kind")
    if not isinstance(data, dict) or not isinstance(kind, str):
        raise ValueError("Invalid event payload")
    validate_archive_tree({key: value for key, value in row.items() if key != "data"})
    validate_archive_tree(data)
    if "plan_id" not in row or (
        row["plan_id"] is not None and not isinstance(row["plan_id"], str)
    ):
        raise ValueError("Invalid event plan reference")
    if kind == "plan" and row["plan_id"] is None:
        raise ValueError("Missing recorded plan reference")
    if kind == "observation_break" and "reason" not in data:
        raise ValueError("Missing observation break reason")
    if kind == "sample":
        measurements, actors = data.get("measurements"), data.get("actors")
        if (
            not isinstance(measurements, dict)
            or not isinstance(actors, dict)
            or any(
                not isinstance(key, str)
                or (
                    value is not None
                    and (
                        not isinstance(value, dict)
                        or value.get("unit") is not None
                        and not isinstance(value["unit"], str)
                        or isinstance(state := value.get("state"), int)
                        and not -float_info.max <= state <= float_info.max
                    )
                )
                for key, value in measurements.items()
            )
            or any(not isinstance(key, str) for key in actors)
        ):
            raise ValueError("Invalid observation sample")
        for key, sample in measurements.items():
            if sample and "power_zero_after" in sample:
                _validate_power_zero_boundary(key, sample)
    return at


def _validate_power_zero_boundary(key: str, sample: dict) -> None:
    threshold = sample["power_zero_after"]
    entity = sample.get("entity_id")
    if (
        key == "soc"
        or key.startswith("soc:")
        or sample.get("state") not in ("unknown", "unavailable")
        or not isinstance(entity, str)
        or not entity.startswith("sensor.")
        or not power_unit_valid(sample.get("unit"))
        or not isinstance(threshold, str)
    ):
        raise ValueError("Invalid power fallback provenance")
    at = datetime.fromisoformat(threshold)
    if at.utcoffset() is None or not _FIRST_EVENT <= at <= _LAST_EVENT:
        raise ValueError("Invalid power fallback deadline")


def _validate_archive_metadata(data: dict) -> None:
    try:
        ZoneInfo(data["timezone"])
    except (TypeError, KeyError) as err:
        raise ValueError("Invalid archive timezone") from err
    if not isinstance(data.get("daily"), dict):
        raise ValueError("Invalid daily reports")
    validate_archive_tree(
        {key: value for key, value in data.items() if key not in ("events", "plans")}
    )
    for day, report in data["daily"].items():
        date.fromisoformat(day)
        if not isinstance(report, dict) or report.get("day") != day:
            raise ValueError("Invalid daily report")
        for key in (
            "observed_hours",
            "gap_hours",
            "switch_requests",
            "state_changes",
            "service_failures",
        ):
            value = report.get(key)
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not -float_info.max <= value <= float_info.max
                or value < 0
            ):
                raise ValueError("Invalid daily counter")
        for key in ("soc_min_percent", "soc_max_percent"):
            if key in report and (
                type(report[key]) not in (int, float) or not 0 <= report[key] <= 100
            ):
                raise ValueError("Invalid daily SOC")
        for section in ("metrics", "loads", "storage_soc", "power_zero_fallback"):
            if section in ("metrics", "loads") and section not in report:
                raise ValueError("Missing daily measurements")
            entries = report.get(section, {})
            if not isinstance(entries, dict):
                raise ValueError("Invalid daily measurements")
            for values in entries.values():
                if not isinstance(values, dict) or any(
                    type(value) not in (int, float)
                    or not -float_info.max <= value <= float_info.max
                    for value in values.values()
                ):
                    raise ValueError("Invalid daily measurement values")
                if section == "metrics" and (
                    not {"actual_wh", "planned_wh", "coverage_hours"} <= values.keys()
                    or not 0
                    <= values.get("grid_estimated_h", 0)
                    <= values["coverage_hours"] + 1e-8
                ):
                    raise ValueError("Invalid daily metric")
                if section == "power_zero_fallback" and (
                    not 0
                    <= values.get("comparison_hours", 0)
                    <= values.get("hours", -1)
                    <= report["observed_hours"] + 1e-8
                    or ("comparison_hours" in values) != ("planned_wh" in values)
                ):
                    raise ValueError("Invalid daily power fallback")


def unpack_plan(blob: str) -> dict:
    """Decode bounded JSON; archive inputs cannot execute code or inflate forever."""
    decoder = zlib.decompressobj()
    data = decoder.decompress(base64.b64decode(blob, validate=True), MAX_PLAN_BYTES + 1)
    if len(data) > MAX_PLAN_BYTES or not decoder.eof:
        raise ValueError("Invalid or oversized plan recording")
    return json.loads(data)


def measured_value(sample: dict | None, at: datetime, *, power: bool = True):
    if not sample:
        return None
    try:
        age = (at - datetime.fromisoformat(sample["reported_at"])).total_seconds()
        value = float(sample["state"])
    except ValueError, TypeError, KeyError, OverflowError:
        return None
    if not math.isfinite(value) or not 0 <= age <= MAX_SAMPLE_S:
        return None
    if not power:
        return (
            value if is_percent_unit(sample.get("unit")) and 0 <= value <= 100 else None
        )
    factor = {"W": 1, "kW": 1000}.get(sample.get("unit") or "")
    watts = value * factor if factor is not None and value >= 0 else None
    return watts if watts is not None and math.isfinite(watts) else None


class _RecordedEvent(NamedTuple):
    """Owned immutable row used only by the Recorder's storage handoff."""

    sequence: int
    at: str
    hour: str
    plan_id: str | None
    raw: str

    @classmethod
    def from_row(cls, row: dict, at: datetime, raw: str) -> _RecordedEvent:
        return cls(
            row["sequence"],
            row["at"],
            at.astimezone(UTC).isoformat()[:13],
            row["plan_id"],
            raw,
        )

    def as_dict(self) -> dict:
        return json.loads(self.raw)

    def __getitem__(self, key: Any) -> Any:
        if not isinstance(key, str):
            return tuple.__getitem__(self, key)
        if key in ("sequence", "at", "plan_id"):
            return getattr(self, key)
        return self.as_dict()[key]


def _event_timestamp(row: dict | _RecordedEvent) -> str:
    return row.at if isinstance(row, _RecordedEvent) else row["at"]


class _RecordedEventsView(Sequence[dict]):
    """Keep live inspection semantics without leaking mutable storage rows."""

    def __init__(self, rows: list[_RecordedEvent]) -> None:
        self._rows = rows

    def __len__(self) -> int:
        return len(self._rows)

    @overload
    def __getitem__(self, index: int) -> dict: ...

    @overload
    def __getitem__(self, index: slice) -> list[dict]: ...

    def __getitem__(self, index: int | slice) -> dict | list[dict]:
        if isinstance(index, slice):
            return [row.as_dict() for row in self._rows[index]]
        return self._rows[index].as_dict()


class OperationHistory:
    """Event-sourced daily accounting, with bounded detailed evidence."""

    def __init__(self, timezone: str = "UTC", *, recorder_owned: bool = False):
        self.timezone = timezone
        self._recorder_owned = recorder_owned
        self._events: list[dict | _RecordedEvent] = []
        self.plans: dict[str, str] = {}
        self.daily: dict[str, dict] = {}
        self.sequence = 0
        self.dropped = 0
        self._previous: tuple[datetime, dict, dict] | None = None
        self._plan_id: str | None = None
        self._record: dict | None = None
        self._decoded: tuple[Any, ...] | None = None
        self._bytes = 0
        self._plan_refs: Counter[str | None] = Counter()
        self._unordered_events = False
        self._unordered_bounds: tuple[str, str] | None = None

    def _day(self, at):
        return at.astimezone(ZoneInfo(self.timezone)).date().isoformat()

    def _report(self, day):
        return self.daily.setdefault(
            day,
            {
                "day": day,
                "metrics": {},
                "loads": {},
                "observed_hours": 0.0,
                "gap_hours": 0.0,
                "switch_requests": 0,
                "state_changes": 0,
                "service_failures": 0,
            },
        )

    def event(self, at: datetime, kind: str, data: dict) -> int:
        row, raw = self._prepare_event(at, kind, data, self._plan_id)
        return self._record_event(at, row, raw)

    def _prepare_event(
        self, at: datetime, kind: str, data: dict, plan_id: str | None
    ) -> tuple[dict, str]:
        row = {
            "sequence": self.sequence + 1,
            "at": at.isoformat(),
            "kind": kind,
            "plan_id": plan_id,
            "data": data,
        }
        archived_event_at(row, self.sequence)
        raw = json.dumps(row, separators=(",", ":"), allow_nan=False)
        row["data"] = deepcopy(data)
        return row, raw

    def _record_event(self, at: datetime, row: dict, raw: str) -> int:
        if self._events and at < datetime.fromisoformat(
            _event_timestamp(self._events[-1])
        ):
            self._unordered_events = True
        if self._unordered_bounds is not None:
            first, last = self._unordered_bounds
            self._unordered_bounds = (
                at.isoformat() if at < datetime.fromisoformat(first) else first,
                at.isoformat() if at > datetime.fromisoformat(last) else last,
            )
        self.sequence = row["sequence"]
        self._events.append(
            _RecordedEvent.from_row(row, at, raw) if self._recorder_owned else row
        )
        self._plan_refs[row["plan_id"]] += 1
        self._bytes += len(raw) + 1
        day = self._report(self._day(at))
        kind, data = row["kind"], row["data"]
        if kind == "command_requested":
            day["switch_requests"] += 1
        if kind == "command_result" and data.get("success") is False:
            day["service_failures"] += 1
        if (
            kind == "state_changed"
            and data.get("old") in ("on", "off")
            and data.get("new") in ("on", "off")
            and data["old"] != data["new"]
        ):
            day["state_changes"] += 1
        self._trim(at)
        return self.sequence

    def _trim(self, now):
        cutoff = now - timedelta(days=RETENTION_DAYS)
        if self._unordered_events and self._events:
            oldest, _ = self.event_time_bounds()
            if oldest is not None and datetime.fromisoformat(oldest) < cutoff:
                self.drop_events(
                    {
                        row["sequence"]
                        for row in self._events
                        if datetime.fromisoformat(_event_timestamp(row)) < cutoff
                    }
                )
        while self._events and (
            len(self._events) > MAX_EVENTS
            or self._bytes > MAX_BYTES
            or datetime.fromisoformat(_event_timestamp(self._events[0])) < cutoff
        ):
            self.drop_first_event()
        # A single active recording cannot exceed the overall byte budget.
        if not self._events and self._bytes > MAX_BYTES:
            self._record = self._decoded = self._plan_id = None
            for key in list(self.plans):
                self._release_plan(key)
        report_cutoff = date.fromisoformat(self._day(now)) - timedelta(
            days=REPORT_DAYS - 1
        )
        for day in list(self.daily):
            if date.fromisoformat(day) < report_cutoff:
                del self.daily[day]

    def event_time_bounds(self) -> tuple[str | None, str | None]:
        if not self._events:
            return None, None
        if not self._unordered_events:
            return _event_timestamp(self._events[0]), _event_timestamp(self._events[-1])
        if self._unordered_bounds is None:
            times = [
                (datetime.fromisoformat(at), at)
                for at in map(_event_timestamp, self._events)
            ]
            self._unordered_bounds = min(times)[1], max(times)[1]
        return self._unordered_bounds

    def _account_dropped(self, row: dict | _RecordedEvent) -> None:
        raw = (
            row.raw
            if isinstance(row, _RecordedEvent)
            else json.dumps(row, separators=(",", ":"))
        )
        self._bytes -= len(raw) + 1
        self.dropped += 1
        key = row.plan_id if isinstance(row, _RecordedEvent) else row["plan_id"]
        self._plan_refs[key] -= 1
        self._release_plan(key)
        if (
            self._unordered_bounds is not None
            and _event_timestamp(row) in self._unordered_bounds
        ):
            self._unordered_bounds = None

    def drop_first_event(self) -> None:
        self._account_dropped(self._events.pop(0))

    def drop_events(self, sequences: set[int]) -> int:
        if not sequences:
            return 0
        retained = []
        released = 0
        for row in self._events:
            if row["sequence"] in sequences:
                self._account_dropped(row)
                released += 1
            else:
                retained.append(row)
        self._events = retained
        return released

    def _release_plan(self, key):
        if not self._plan_refs[key] and key != self._plan_id:
            self._plan_refs.pop(key, None)
            if key in self.plans:
                self._bytes -= len(self.plans.pop(key)) + len(key) + 6

    def activate_plan(self, at, config, inputs, result, version):
        record = recording(config, inputs, result)
        raw = json.dumps(record, separators=(",", ":"), allow_nan=False).encode()
        if len(raw) > MAX_PLAN_BYTES:
            raise ValueError("Plan recording exceeds limit")
        key = hashlib.sha256(raw).hexdigest()
        row, raw_event = self._prepare_event(at, "plan", {"version": version}, key)
        if key not in self.plans:
            blob = base64.b64encode(zlib.compress(raw)).decode()
            self.plans[key] = blob
            self._bytes += len(blob) + len(key) + 6
        previous_id = self._plan_id
        self._record, self._plan_id = record, key
        self._release_plan(previous_id)
        self._decoded = (inputs, result, config)
        self._record_event(at, row, raw_event)
        return key

    @property
    def measured_until(self) -> str | None:
        """Return the sample boundary, never the later report read time."""
        return self._previous[0].isoformat() if self._previous is not None else None

    def sample(self, at: datetime, measurements: dict, actors: dict):
        row, raw = self._prepare_event(
            at,
            "sample",
            {"measurements": measurements, "actors": actors},
            self._plan_id,
        )
        if self._previous is not None:
            start, previous, previous_actors = self._previous
            if at < start:
                # A backwards clock correction must not integrate time twice.
                self.event(at, "clock_regression", {})
                return
            if at > start:
                self._interval(
                    start, at, previous, previous_actors, following=measurements
                )
        for key, sample in measurements.items():
            if key == "soc" or key.startswith("soc:"):
                value = measured_value(sample, at, power=False)
                if value is not None:
                    day = self._report(self._day(at))
                    target = (
                        day
                        if key == "soc"
                        else day.setdefault("storage_soc", {}).setdefault(key[4:], {})
                    )
                    target["soc_min_percent"] = min(
                        target.get("soc_min_percent", value), value
                    )
                    target["soc_max_percent"] = max(
                        target.get("soc_max_percent", value), value
                    )
        self._previous = (at, row["data"]["measurements"], row["data"]["actors"])
        self._record_event(at, row, raw)

    def _add_grid_estimate(self, day: dict, key: str, hours: float) -> None:
        metric = day["metrics"][key]
        metric["grid_estimated_h"] = metric.get("grid_estimated_h", 0) + hours

    def _account_power_zero(
        self, day, key, sample, cursor, valid_stop, following, has_gap
    ) -> None:
        if not sample or "power_zero_after" not in sample:
            return
        threshold = sample["power_zero_after"]
        if has_gap and (
            not following
            or following.get("power_zero_after") != threshold
            or following.get("entity_id") != sample["entity_id"]
        ):
            # A quiet archive cannot corroborate the old outage at a recovery.
            return
        replace_from = max(cursor, datetime.fromisoformat(threshold))
        if replace_from >= valid_stop:
            return
        duration = (valid_stop - replace_from).total_seconds() / 3600
        channel = day.setdefault("power_zero_fallback", {}).setdefault(key, {})
        channel["hours"] = channel.get("hours", 0) + duration
        expected = expected_interval(
            self._record, replace_from, valid_stop, self._decoded
        )
        if key in expected and abs(expected.get("coverage_h", 0) - duration) <= 1e-8:
            channel["comparison_hours"] = channel.get("comparison_hours", 0) + duration
            channel["planned_wh"] = channel.get("planned_wh", 0) + expected[key]

    def _interval(self, start, end, samples, actors, *, following=None, gap=False):
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        observed_end = (
            start if gap else min(end, start + timedelta(seconds=MAX_SAMPLE_S))
        )
        cursor = start
        while cursor < end:
            local = cursor.astimezone(ZoneInfo(self.timezone))
            midnight = (local + timedelta(days=1)).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            stop = min(end, midnight.astimezone(UTC))
            day = self._report(local.date().isoformat())
            valid_stop = max(cursor, min(stop, observed_end))
            duration = (valid_stop - cursor).total_seconds() / 3600
            day["observed_hours"] += duration
            day["gap_hours"] += (stop - cursor).total_seconds() / 3600 - duration
            if gap:
                cursor = stop
                continue
            expected = expected_interval(
                self._record, cursor, valid_stop, self._decoded
            )
            covered = expected.get("coverage_h", 0)
            for key, sample in samples.items():
                if key == "soc" or key.startswith("soc:"):
                    continue
                value = measured_value(sample, cursor)
                if duration <= 0:
                    continue
                if value is None:
                    self._account_power_zero(
                        day,
                        key,
                        sample,
                        cursor,
                        valid_stop,
                        (following or {}).get(key),
                        end > observed_end,
                    )
                    continue
                fresh_end = min(
                    valid_stop,
                    datetime.fromisoformat(sample["reported_at"])
                    + timedelta(seconds=MAX_SAMPLE_S),
                )
                measured_h = (fresh_end - cursor).total_seconds() / 3600
                channel_expected = (
                    expected
                    if fresh_end == valid_stop
                    else expected_interval(
                        self._record, cursor, fresh_end, self._decoded
                    )
                )
                if (
                    measured_h <= 0
                    or abs(channel_expected.get("coverage_h", 0) - measured_h) > 1e-8
                    or key not in channel_expected
                ):
                    continue
                metric = day["metrics"].setdefault(
                    key, {"actual_wh": 0.0, "planned_wh": 0.0, "coverage_hours": 0.0}
                )
                metric["actual_wh"] += value * measured_h
                metric["planned_wh"] += channel_expected[key]
                metric["coverage_hours"] += measured_h
                if key in ("grid_import", "grid_export") and channel_expected.get(
                    "grid_estimated_h"
                ):
                    self._add_grid_estimate(
                        day, key, channel_expected["grid_estimated_h"]
                    )
                metric["error_wh"] = metric["actual_wh"] - metric["planned_wh"]
                if key.startswith("load:") and actors.get(key) in (True, False):
                    load = day["loads"].setdefault(key[5:], {})
                    actual_h = measured_h if actors[key] else 0.0
                    power = channel_expected.get(key + ":power_h", 0) / measured_h
                    load["execution_error_wh"] = (
                        load.get("execution_error_wh", 0)
                        + power * actual_h
                        - channel_expected[key]
                    )
                    load["power_error_wh"] = (
                        load.get("power_error_wh", 0)
                        + value * measured_h
                        - power * actual_h
                    )
                    load["coverage_hours"] = load.get("coverage_hours", 0) + measured_h
            if duration > 0 and abs(covered - duration) < 1e-8:
                for key, on in actors.items():
                    if on not in (True, False) or key + ":run_h" not in expected:
                        continue
                    load = day["loads"].setdefault(key[5:], {})
                    load["actual_run_hours"] = load.get("actual_run_hours", 0) + (
                        duration if on else 0
                    )
                    load["planned_run_hours"] = (
                        load.get("planned_run_hours", 0) + expected[key + ":run_h"]
                    )
                    load["runtime_coverage_hours"] = (
                        load.get("runtime_coverage_hours", 0) + duration
                    )
            cursor = stop

    def break_observation(self, at, reason):
        row, raw = self._prepare_event(
            at, "observation_break", {"reason": reason}, None
        )
        self._previous = None
        self._record = None
        self._decoded = None
        previous_id = self._plan_id
        self._plan_id = None
        self._release_plan(previous_id)
        self._record_event(at, row, raw)

    @property
    def events(self) -> Sequence[dict]:
        if self._recorder_owned:
            return _RecordedEventsView(cast(list[_RecordedEvent], self._events))
        return cast(list[dict], self._events)

    def export(self):
        if self._recorder_owned:
            return self._snapshot(list(self.events))
        return deepcopy(
            {
                "schema_version": SCHEMA,
                "timezone": self.timezone,
                "events": self.events,
                "plans": self.plans,
                "daily": self.daily,
                "sequence": self.sequence,
                "dropped_events": self.dropped,
            }
        )

    def snapshot(self) -> dict:
        return self._snapshot(list(self.events))

    def _snapshot(self, rows: list) -> dict:
        return {
            "schema_version": SCHEMA,
            "timezone": self.timezone,
            "events": rows,
            "plans": dict(self.plans),
            "daily": deepcopy(self.daily),
            "sequence": self.sequence,
            "dropped_events": self.dropped,
        }

    def restore(self, data):
        if not isinstance(data, dict) or data.get("schema_version") != SCHEMA:
            raise ValueError("Unsupported operation history schema")
        # Validate atomically: a broken store must not poison subsequent recording.
        if not isinstance(data["events"], list):
            raise ValueError("Invalid archive events")
        previous_sequence = 0
        previous_at = None
        unordered = False
        for row in data["events"]:
            at = archived_event_at(row, previous_sequence)
            if row["plan_id"] is not None and row["plan_id"] not in data["plans"]:
                raise ValueError("Missing referenced plan")
            previous_sequence = row["sequence"]
            unordered |= previous_at is not None and at < previous_at
            previous_at = at
        if (
            type(data["sequence"]) is not int
            or type(data["dropped_events"]) is not int
            or data["sequence"] < previous_sequence
            or data["dropped_events"] < 0
        ):
            raise ValueError("Invalid archive counters")
        _validate_archive_metadata(data)
        source = data["plans"]
        if not isinstance(source, dict):
            raise ValueError("Invalid archive plans")
        plans = dict(source)
        if type(source) is _DecodedPlans and source.matches(plans):
            # Events are checked individually below. Avoid a second archive-sized
            # JSON string while still rejecting nonfinite values in metadata.
            json.dumps(
                {k: v for k, v in data.items() if k not in ("plans", "events")},
                allow_nan=False,
            )
        else:
            json.dumps(data, allow_nan=False)
            for key, blob in plans.items():
                raw = unpack_plan(blob)
                if (
                    hashlib.sha256(
                        json.dumps(raw, separators=(",", ":"), allow_nan=False).encode()
                    ).hexdigest()
                    != key
                ):
                    raise ValueError("Plan checksum mismatch")
        if self._recorder_owned:
            recorded = [
                _RecordedEvent.from_row(
                    row,
                    datetime.fromisoformat(row["at"]),
                    json.dumps(row, separators=(",", ":"), allow_nan=False),
                )
                for row in data["events"]
            ]
            self._events = list(recorded)
            event_bytes = sum(len(row.raw) + 1 for row in recorded)
        else:
            event_bytes = sum(
                len(json.dumps(row, separators=(",", ":"), allow_nan=False)) + 1
                for row in data["events"]
            )
            self._events = deepcopy(data["events"])
        self.plans = plans
        self.daily = deepcopy(data["daily"])
        self.sequence = int(data["sequence"])
        self.dropped = int(data["dropped_events"])
        self._bytes = event_bytes + sum(
            len(key) + len(blob) + 6 for key, blob in self.plans.items()
        )
        self._previous = self._record = self._plan_id = self._decoded = None
        self._plan_refs = Counter(row["plan_id"] for row in self._events)
        self._unordered_events = unordered
        self._unordered_bounds = None


def segment_identity(segment: dict) -> str:
    """Use exactly the migration identity when comparing pre-segment archives."""
    return (
        segment.get("segment_id")
        or hashlib.sha256(json.dumps(segment, sort_keys=True).encode()).hexdigest()[:32]
    )


class _ReplayHistory(OperationHistory):
    """Keep provenance of estimated time separate from the recomputed report."""

    def __init__(self, timezone: str):
        super().__init__(timezone)
        self._legacy_only: dict[tuple[str, str], bool] = {}
        self._legacy_plans: dict[str | None, bool] = {}

    def _add_grid_estimate(self, day: dict, key: str, hours: float) -> None:
        super()._add_grid_estimate(day, key, hours)
        # Inspect only plans that actually contribute estimated grid time.
        # Observation-only replay need not decode unrelated recordings.
        if self._plan_id not in self._legacy_plans:
            assert self._record is not None
            flows = self._record["result"]["fields"]["trajectory"]["fields"]["flows"][
                "tuple"
            ]
            self._legacy_plans[self._plan_id] = all(
                "grid_segments" not in flow["fields"] for flow in flows
            )
        channel = (day["day"], key)
        self._legacy_only[channel] = (
            self._legacy_only.get(channel, True) and self._legacy_plans[self._plan_id]
        )

    def matches(self, saved: dict) -> bool:
        if self.daily == saved:
            return True
        # Older plans lacked the field entirely. A modern exact continuation
        # adds energy but no estimated duration. Never hide a recorded duration
        # or an estimate contributed by a modern plan with an explicit null.
        compared = deepcopy(self.daily)
        for (day, key), legacy in self._legacy_only.items():
            stored = saved.get(day, {}).get("metrics", {}).get(key, {})
            if legacy and "grid_estimated_h" not in stored and day in compared:
                compared[day]["metrics"][key].pop("grid_estimated_h", None)
        return compared == saved


def replay_history(data: dict, *, check_plans: bool = True) -> dict:
    """Replay observations in order; never silently promise a complete truncated day."""
    if data.get("schema_version") == 2:
        from .operation_archive import OperationArchive

        validated = OperationArchive()
        validated.restore(data)
        results = [
            replay_history(segment, check_plans=check_plans)
            for segment in data["segments"]
        ]
        return {
            "schema_version": 2,
            "retired_events": validated.retired_events,
            "segments": [
                {
                    "segment_id": segment.get("segment_id"),
                    "timezone": segment["timezone"],
                    **result,
                }
                for segment, result in zip(data["segments"], results, strict=True)
            ],
            "daily_matches": all(result["daily_matches"] for result in results),
            "complete_event_history": all(
                result["complete_event_history"] for result in results
            ),
            "exact_plans": {
                key: value
                for result in results
                for key, value in result["exact_plans"].items()
            },
        }
    if data.get("schema_version") != SCHEMA:
        raise ValueError("Unsupported operation history schema")
    OperationHistory(data["timezone"]).restore(data)
    exact = {}
    records = {key: unpack_plan(blob) for key, blob in data["plans"].items()}
    history = _ReplayHistory(data["timezone"])
    if check_plans:
        exact = {key: replay(record)[1] for key, record in records.items()}
    missing = data["sequence"] - len(data["events"])
    gap_start = None
    previous_sequence = None
    for row in data["events"]:
        if previous_sequence is not None and row["sequence"] != previous_sequence + 1:
            # A recovered missing chunk must never integrate its unseen gap.
            if history._previous is not None:
                gap_start = history._previous[0]
            history._previous = None
        previous_sequence = row["sequence"]
        at = datetime.fromisoformat(row["at"])
        if gap_start is not None and row["kind"] in {"sample", "observation_break"}:
            history._interval(gap_start, at, {}, {}, gap=True)
            gap_start = None
        if row["kind"] == "plan":
            history._record = records[row["plan_id"]]
            history._plan_id = row["plan_id"]
            history.event(at, "plan", row["data"])
        elif row["kind"] == "sample":
            history._record = records.get(row["plan_id"])
            history._plan_id = row["plan_id"]
            history.sample(at, row["data"]["measurements"], row["data"]["actors"])
        elif row["kind"] == "observation_break":
            history.break_observation(at, row["data"]["reason"])
        else:
            history.event(at, row["kind"], row["data"])
    return {
        "schema_version": SCHEMA,
        "daily": history.daily,
        "exact_plans": exact,
        # Legacy archives also credited whole retired timezones to this
        # counter. Such a counter cannot excuse drift in an intact sequence.
        "complete_event_history": not missing,
        "counter_consistent": data["dropped_events"] == missing,
        "unexplained_missing": max(0, missing - data["dropped_events"]),
        "missing_events": missing,
        "unknown_boundary_duration": bool(
            missing
            and (
                not data["events"]
                or data["events"][0]["sequence"] != 1
                or previous_sequence != data["sequence"]
                or gap_start is not None
            )
        ),
        "daily_matches": history.matches(data["daily"]),
    }
