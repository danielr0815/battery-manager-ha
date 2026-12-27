"""Time-weighted, bounded operating history. No Home Assistant or control paths."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from heapq import heappop, heappush
from typing import Any

from .core.model import MAX_MEASURED_POWER_W

WINDOWS = (24, 72, 168)
_RETENTION_MINUTES = WINDOWS[-1] * 60
_ROUNDING_TOLERANCE = 1e-8
_MEASUREMENT_METRICS = frozenset(
    [
        "observed_s",
        "unavailable_s",
        "soc_samples",
        "soc_error",
        "soc_absolute",
        "ac_s",
        "ac_wh",
        "ac_abs_wh",
        "grid_s",
        "grid_wh",
        "grid_abs_wh",
    ]
)
_METRICS = _MEASUREMENT_METRICS | frozenset(
    [
        "attempts",
        "planning_ms",
        "rejections",
        "retries",
        "interruptions",
        "recoveries",
        "recovery_s",
        "requests",
        "failures",
        "switches",
        "cancellations",
        "supply_samples",
        "measurements_valid",
        "source_confirmed",
        "estimates",
        "estimate_w",
        "deficit_wh",
        "deficits",
        "absences",
        "visits",
        "returns",
        "ignored",
        "archive_loads",
        "archive_ms",
        "validations",
        "validate_ms",
        "released_events",
        "archive_errors",
        "archive_write_errors",
    ]
)


def _ratio(total: float | None, count: float, scale: float = 1) -> float | None:
    return round(scale * total / count, 3) if count and total is not None else None


def comparison_value(key: str, value: float) -> bool:
    """Use the same physical bounds for live values and stored comparisons."""
    return 0 <= value <= (100 if key == "soc" else MAX_MEASURED_POWER_W)


def _window(totals: Counter[str]) -> dict[str, Any]:
    row: dict[str, Any] = {key: round(value, 3) for key, value in totals.items()}
    for key in (
        "attempts",
        "rejections",
        "retries",
        "interruptions",
        "recoveries",
        "requests",
        "failures",
        "switches",
        "cancellations",
        "absences",
        "visits",
        "returns",
        "ignored",
        "archive_errors",
        "archive_write_errors",
        "validations",
        "released_events",
        "observed_s",
        "unavailable_s",
        "soc_samples",
        "ac_s",
        "grid_s",
    ):
        row.setdefault(key, 0)
    row["availability_pct"] = _ratio(
        totals["observed_s"] - totals["unavailable_s"], totals["observed_s"], 100
    )
    for target, key, denominator, scale in (
        ("planning_avg_ms", "planning_ms", "attempts", 1),
        ("recovery_avg_s", "recovery_s", "recoveries", 1),
        ("soc_mae_pp", "soc_absolute", "soc_samples", 1),
        ("soc_bias_pp", "soc_error", "soc_samples", 1),
        ("measurement_pct", "measurements_valid", "supply_samples", 100),
        ("confirmation_pct", "source_confirmed", "supply_samples", 100),
        ("estimate_avg_w", "estimate_w", "estimates", 1),
        ("deficit_avg_wh", "deficit_wh", "deficits", 1),
        ("restore_avg_ms", "archive_ms", "archive_loads", 1),
        ("validation_avg_ms", "validate_ms", "validations", 1),
    ):
        row[target] = _ratio(totals.get(key), totals[denominator], scale)
    for name in ("ac", "grid"):
        observed = totals[name + "_s"]
        row[name + "_mae_w"] = _ratio(totals.get(name + "_abs_wh"), observed, 3600)
        row[name + "_bias_w"] = _ratio(totals.get(name + "_wh"), observed, 3600)
        row[name + "_coverage_pct"] = _ratio(observed, totals["observed_s"], 100)
    return row


class QualityWindow:
    """Retain minute totals, using an hourly index for fast rolling queries."""

    def __init__(self) -> None:
        self.minutes: dict[int, Counter[str]] = {}
        self.hours: dict[int, Counter[str]] = {}
        self._ordered_minutes: list[int] = []
        self._upper_minute: int | None = None
        self._saved_rows: dict[int, tuple[str, dict[str, float]]] = {}

    def add(self, at: float, **metrics: float) -> None:
        minute = int(at // 60)
        candidate = Counter(self.minutes.get(minute, {}))
        candidate.update(metrics)
        _validate_minute(candidate)
        cutoff = self._trim(minute)
        if minute < cutoff:
            return
        if minute not in self.minutes:
            heappush(self._ordered_minutes, minute)
        self._saved_rows.pop(minute, None)
        self.minutes[minute] = candidate
        self.hours.setdefault(minute // 60, Counter()).update(metrics)

    def _trim(self, now: int) -> int:
        if self._upper_minute is None or now > self._upper_minute:
            self._upper_minute = now
        cutoff = self._upper_minute - _RETENTION_MINUTES
        while self._ordered_minutes and self._ordered_minutes[0] < cutoff:
            first = heappop(self._ordered_minutes)
            row = self.minutes.pop(first)
            self._saved_rows.pop(first, None)
            hour = first // 60
            if hour < cutoff // 60:
                self.hours.pop(hour, None)
            else:
                self.hours[hour].subtract(row)
        return cutoff

    def dump(self) -> dict[str, dict[str, float]]:
        # Saving owns this outer mapping. Never edit a row already handed to
        # a pending save, and avoid rebuilding unchanged rows on every save.
        for minute, value in self.minutes.items():
            if minute not in self._saved_rows:
                self._saved_rows[minute] = (str(minute), dict(value))
        return dict(self._saved_rows.values())

    def restored_until(self) -> float | None:
        # Saved rows contain counts and totals, not the last second observed.
        # On restart the remainder of an already observed minute is unknown.
        latest = max(
            (
                minute
                for minute, row in self.minutes.items()
                if row["observed_s"] or row["soc_samples"]
            ),
            default=None,
        )
        return (latest + 1) * 60 if latest is not None else None

    def include_startup(
        self, startup: QualityWindow, observed_until: float | None
    ) -> None:
        """Add startup totals without reusing previously observed minutes."""
        for minute, row in startup.minutes.items():
            at = minute * 60
            metrics = row
            if observed_until is not None and at < observed_until:
                # Stored durations and errors lack sub-minute timestamps.
                # The event counts remain independent of measurement coverage.
                metrics = Counter(
                    {
                        key: value
                        for key, value in row.items()
                        if key not in _MEASUREMENT_METRICS
                    }
                )
            if metrics:
                self.add(at, **metrics)

    @classmethod
    def load(cls, stored: Any, now: float) -> QualityWindow:
        result = cls()
        if not isinstance(stored, dict) or len(stored) > 1 + _RETENTION_MINUTES:
            raise ValueError("Invalid quality window")
        for key in sorted(stored, key=int):
            minute, row = int(key), stored[key]
            if str(minute) != key or not isinstance(row, dict):
                raise ValueError("Invalid minute")
            _validate_metrics(row)
            row = _stored_minute(row)
            # A local clock correction may temporarily put valid saved data
            # ahead of the current time. Keep that bounded range, but never
            # treat a remote date as a watermark for today's measurements.
            if abs(minute - now // 60) <= _RETENTION_MINUTES:
                result.add(minute * 60, **row)
        return result

    def snapshot(self, at: float) -> dict[str, dict[str, Any]]:
        last = int(at // 60)
        self._trim(last)
        windows = {}
        total: Counter[str] = Counter()
        cursor = last
        for hours in WINDOWS:
            first = last - hours * 60 + 1
            while cursor >= first:
                if cursor % 60 == 59 and cursor - 59 >= first:
                    if block := self.hours.get(cursor // 60):
                        total.update(block)
                    cursor -= 60
                else:
                    if row := self.minutes.get(cursor):
                        total.update(row)
                    cursor -= 1
            windows[str(hours)] = _window(total)
        return windows


def _stored_minute(row: dict[str, float]) -> dict[str, float]:
    if ("validate_ms" in row) != ("validations" in row):
        # Without a matched pair the historical validation duration is
        # unknown. Keep the separately counted restores and other evidence.
        return {
            key: value
            for key, value in row.items()
            if key not in ("validations", "validate_ms")
        }
    return row


def _validate_metrics(row: Mapping[str, float]) -> None:
    for metric, value in row.items():
        if (
            metric not in _METRICS
            or type(value) not in (int, float)
            or not -1e15 < value < 1e15
            or (metric not in ("soc_error", "ac_wh", "grid_wh") and value < 0)
        ):
            raise ValueError("Invalid metric")


def _validate_minute(row: Mapping[str, float]) -> None:
    _validate_metrics(row)
    observed = row.get("observed_s", 0)
    unavailable = row.get("unavailable_s", 0)
    if (
        observed > 60 + _ROUNDING_TOLERANCE
        or observed > 0
        and "unavailable_s" not in row
        or unavailable > observed + _ROUNDING_TOLERANCE
        or any(
            row.get(key, 0) > observed - unavailable + _ROUNDING_TOLERANCE
            for key in ("ac_s", "grid_s")
        )
    ):
        raise ValueError("Invalid observed duration")
    for metric, denominator in (
        ("retries", "attempts"),
        ("rejections", "attempts"),
        ("interruptions", "rejections"),
        ("recoveries", "attempts"),
        ("measurements_valid", "supply_samples"),
        ("source_confirmed", "supply_samples"),
        ("validations", "archive_loads"),
    ):
        if row.get(metric, 0) > row.get(denominator, 0):
            raise ValueError("Inconsistent quality counts")
    for total, count in (
        ("planning_ms", "attempts"),
        ("recovery_s", "recoveries"),
        ("estimate_w", "estimates"),
        ("deficit_wh", "deficits"),
        ("archive_ms", "archive_loads"),
        ("validate_ms", "validations"),
        ("measurements_valid", "supply_samples"),
        ("source_confirmed", "supply_samples"),
    ):
        if (row.get(count, 0) > 0 and total not in row) or (
            row.get(total, 0) > 0 and not row.get(count, 0)
        ):
            raise ValueError("Missing quality sum or denominator")
    for total, absolute, duration, maximum in (
        ("soc_error", "soc_absolute", "soc_samples", 100),
        ("ac_wh", "ac_abs_wh", "ac_s", MAX_MEASURED_POWER_W / 3600),
        ("grid_wh", "grid_abs_wh", "grid_s", MAX_MEASURED_POWER_W / 3600),
    ):
        subtotal, total_absolute = row.get(total, 0), row.get(absolute, 0)
        length = row.get(duration, 0)
        if (
            length > 0
            and (total not in row or absolute not in row)
            or abs(subtotal) > total_absolute + _ROUNDING_TOLERANCE
            or total_absolute > maximum * length + _ROUNDING_TOLERANCE
        ):
            raise ValueError("Invalid comparison total")


def _stamp(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


def soc_curve(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Use the qualified expectation endpoint only for SOC interpolation."""
    curve = data.get("soc_forecast") or []
    expectation = data.get("soc_expectation") or {}
    end_at, end_soc = expectation.get("end_at"), expectation.get("end_soc")
    if not expectation.get("operating_forecast") or not end_at or end_soc is None:
        return curve
    endpoint = _stamp(end_at)
    for index, (left, right) in enumerate(zip(curve, curve[1:], strict=False), 1):
        if _stamp(left["t"]) < endpoint < _stamp(right["t"]):
            return [*curve[:index], {"t": end_at, "soc": end_soc}, *curve[index:]]
    return curve


def interpolated_soc(curve: list[dict[str, Any]], at: float) -> float | None:
    for left, right in zip(curve, curve[1:], strict=False):
        start, end = _stamp(left["t"]), _stamp(right["t"])
        if start <= at <= end and end > start:
            fraction = (at - start) / (end - start)
            return left["soc"] + (right["soc"] - left["soc"]) * fraction
    return None


class ForecastComparison:
    """Integrate only observations made against an already published forecast."""

    def __init__(self, history: QualityWindow, max_gap_s: float) -> None:
        self.history = history
        self.max_gap_s = max_gap_s
        self._last: float | None = None
        self._upper_time = history.restored_until()
        self._published: float | None = None
        self._soc_report: float | None = None
        self._measurements: dict[str, tuple[float, float]] = {}
        self._signed_grid_max_age: float | None = None
        self._curve: list[dict] = []
        self._soc_curve: list[dict] = []
        self._slots: list[dict] = []

    def adopt_restored(self, stored: QualityWindow) -> None:
        """Adopt both histories and keep the active forecast and meter reports."""
        observed_until = stored.restored_until()
        stored.include_startup(self.history, observed_until)
        self.history = stored
        if observed_until is not None and (
            self._upper_time is None or observed_until > self._upper_time
        ):
            self._upper_time = observed_until

    def publish(self, now: float, data: dict | None) -> None:
        self.advance(now)
        self._published = now if data else None
        self._curve = (data or {}).get("soc_forecast", [])
        self._soc_curve = soc_curve(data or {})
        self._slots = (data or {}).get("hourly_details", [])

    def signed_grid(
        self, now: float, report: tuple[float, float] | None, max_age: float
    ) -> None:
        """Close the old reading, preserving all independently sampled channels."""
        self.advance(now)
        self._signed_grid_max_age = max_age
        if report is None or not comparison_value("grid", report[0]):
            self._measurements.pop("grid", None)
        else:
            self._measurements["grid"] = report

    def sample(self, now: float, values: dict[str, tuple[float, float]]) -> None:
        self.advance(now)
        values = {
            key: sample
            for key, sample in values.items()
            if comparison_value(key, sample[0])
        }
        if self._signed_grid_max_age is not None and "grid" in self._measurements:
            values = {**values, "grid": self._measurements["grid"]}
        self._measurements = values
        if not (sample := values.get("soc")):
            return
        value, report = sample
        if (
            self._published is None
            or self._upper_time is not None
            and now < self._upper_time
            or report <= self._published
            or report > now
            or self._soc_report is not None
            and report <= self._soc_report
        ):
            return
        self._soc_report = report
        expected = interpolated_soc(self._soc_curve, report)
        if expected is not None and comparison_value("soc", expected):
            error = expected - value
            self.history.add(
                now, soc_samples=1, soc_error=error, soc_absolute=abs(error)
            )

    def advance(self, now: float) -> None:
        start, self._last = self._last, now
        if start == now:
            return
        previous_upper = self._upper_time
        if previous_upper is None or now > previous_upper:
            self._upper_time = now
        if start is None or not 0 < now - start <= self.max_gap_s:
            self._measurements = {}
            return
        if previous_upper is not None:
            start = max(start, previous_upper)
        while start < now:
            end = min(now, (math.floor(start / 60) + 1) * 60)
            elapsed = end - start
            self.history.add(
                start,
                observed_s=elapsed,
                unavailable_s=elapsed if self._published is None else 0,
            )
            if self._slots and self._measurements:
                self._compare_power(start, end)
            start = end

    def _compare_power(self, start: float, end: float) -> None:
        # Curve endpoints retain fractional minutes and UTC offsets. The
        # display-only duration_minutes is intentionally rounded down.
        for slot, left, right in zip(
            self._slots, self._curve, self._curve[1:], strict=False
        ):
            a, b = _stamp(left["t"]), _stamp(right["t"])
            if a >= end:
                break
            if b <= start or b <= a:
                continue
            for key, field in (("ac", "ac_consumption_wh"), ("grid", "grid_import_wh")):
                if (measurement := self._measurements.get(key)) is None:
                    continue
                actual, reported = measurement
                max_age = (
                    self._signed_grid_max_age
                    if key == "grid" and self._signed_grid_max_age is not None
                    else self.max_gap_s
                )
                seconds = min(end, b, reported + max_age) - max(start, a, reported)
                if seconds > 0:
                    # The apartment meter excludes controllable loads, just
                    # like the journal's expected_interval AC boundary.
                    expected = slot.get(field)
                    if expected is None:
                        continue
                    if key == "ac":
                        expected -= slot.get("surplus_load_wh", 0)
                    predicted = expected * 3600 / (b - a)
                    if not comparison_value(key, predicted):
                        continue
                    error_wh = (predicted - actual) * seconds / 3600
                    self.history.add(
                        start,
                        **{
                            key + "_s": seconds,
                            key + "_wh": error_wh,
                            key + "_abs_wh": abs(error_wh),
                        },
                    )
            if end <= b:
                break
