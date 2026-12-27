"""Published DC energy deficits of the selected trajectory."""

from collections.abc import Iterable
from datetime import UTC, datetime
from math import fsum
from typing import TypedDict

from .core.model import HourSlot, Trajectory


class DeficitRow(TypedDict):
    start: str
    end: str
    unserved_dc_wh: float
    basis: str
    reason: str
    resolution: str


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def deficit_diagnostics(
    slots: tuple[HourSlot, ...],
    trajectory: Trajectory,
    floor_percent: float,
    *,
    basis: str,
    window_end: datetime | None = None,
    stop_reason: str | None = None,
) -> tuple[list[DeficitRow], float]:
    """Keep simulated energy at its physical resolution and publish UTC edges."""
    rows: list[DeficitRow] = []
    for slot, flow in zip(slots, trajectory.flows, strict=True):
        if not flow.unserved_dc_wh:
            continue
        intervals: Iterable[tuple[datetime, datetime, float]]
        if flow.dc_deficit_intervals:
            intervals = (
                (_utc(item.start), _utc(item.end), item.unserved_dc_wh)
                for item in flow.dc_deficit_intervals
            )
            resolution = "simulation_interval"
        else:
            # An old recording can carry a slot total without the actual
            # placement. Its UTC bounds and average are all we can recover.
            intervals = (
                (_utc(slot.instant), _utc(slot.end_instant), flow.unserved_dc_wh),
            )
            resolution = "slot"
        reason = (
            "dc_shortfall_at_storage_floor"
            if max(flow.soc_start_percent, flow.soc_end_percent) <= floor_percent
            else "dc_shortfall"
        )
        for start, end, energy in intervals:
            segments: tuple[tuple[datetime, datetime, float], ...]
            if window_end is not None and start < window_end < end:
                # The interval carries energy, so use its average if we have
                # no finer edge. Assign the remainder to preserve the total.
                ratio = (window_end - start) / (end - start)
                before_wh = energy * ratio
                segments = (
                    (start, window_end, before_wh),
                    (window_end, end, energy - before_wh),
                )
            else:
                segments = ((start, end, energy),)
            for left, right, watts_hours in segments:
                if not watts_hours:
                    continue
                window_ended = window_end is not None and left >= window_end
                segment_reason = reason
                if window_ended:
                    segment_reason = stop_reason or "supply_window_ended"
                elif window_end is None and stop_reason:
                    segment_reason = stop_reason
                rows.append(
                    {
                        "start": left.isoformat(),
                        "end": right.isoformat(),
                        "unserved_dc_wh": watts_hours,
                        "basis": "conservative" if window_ended else basis,
                        "reason": segment_reason,
                        "resolution": resolution,
                    }
                )
    return rows, fsum(row["unserved_dc_wh"] for row in rows)
