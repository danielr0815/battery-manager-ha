"""Bounded reuse of immutable five-minute slots across candidate simulations."""

from collections.abc import Iterable
from dataclasses import fields, replace
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from .model import HourFlows, HourSlot, PlanInputs, SwitchingInterval, Trajectory

SUPPORT_STEP_HOURS = 1 / 12
# Below half a datetime tick there is no new timestamp to represent. Keep
# every representable remainder while ignoring floating-point step drift.
HALF_MICROSECOND_HOURS = 0.5 / 3_600_000_000
# Eight three-day hourly horizons allow baseline, reserve and appliance probes
# to share their validated grid. Cache keys contain all physical slot inputs.
STEP_CACHE_SLOTS = 8 * 3 * 24


def split_slot(
    slot: HourSlot, *, coordinated: bool = True
) -> tuple[tuple[HourSlot, float], ...]:
    """Include UTC offset in the key: datetime equality ignores DST fold."""
    return _split_slot(slot, slot.start.isoformat(), coordinated)


def _prefix_energy(
    total: float,
    prefixes: tuple[tuple[float, float], ...],
    elapsed: float,
    duration: float,
    ratio: float,
) -> float:
    """Full-slot energy is uniform, shorter runs draw at actual power."""
    steady = total - sum(hours * power for hours, power in prefixes)
    return max(0.0, steady) * ratio + duration * sum(
        power for hours, power in prefixes if hours > elapsed + HALF_MICROSECOND_HOURS
    )


def step_extra(slot: HourSlot, small: HourSlot, extra: float, ratio: float) -> float:
    if not slot.load_prefixes:
        return extra * ratio
    elapsed = (small.instant - slot.instant).total_seconds() / 3600
    return _prefix_energy(extra, slot.load_prefixes, elapsed, small.duration, ratio)


def with_served_feedin(
    inputs: PlanInputs, reference: Trajectory, feedin: tuple[float, ...] | None
) -> PlanInputs:
    """Replay delivered energy at its original time, never as a new flat request."""
    if not feedin:
        return inputs
    slots = list(inputs.slots)
    changed = False
    for i, (slot, flow, wh) in enumerate(
        zip(inputs.slots, reference.flows, feedin, strict=True)
    ):
        profile = flow.feedin_segments if abs(wh - flow.feedin_wh) < 1e-6 else ()
        if slot.feedin_segments != profile:
            slots[i] = replace(slot, feedin_segments=profile)
            changed = True
    return replace(inputs, slots=tuple(slots)) if changed else inputs


def step_feedin(slot: HourSlot, small: HourSlot, requested: float) -> float:
    """Distribute a newly requested rate or keep an already served profile."""
    if requested <= 0 or not slot.feedin_segments:
        return requested * small.duration / slot.duration
    elapsed = (small.instant - slot.instant).total_seconds() / 3600
    return small.duration * next(
        watts
        for end, watts in slot.feedin_segments
        if end > elapsed + HALF_MICROSECOND_HOURS
    )


@lru_cache(maxsize=STEP_CACHE_SLOTS)
def _split_slot(
    slot: HourSlot, start_iso: str, coordinated: bool
) -> tuple[tuple[HourSlot, float], ...]:
    """Keep the original five-minute boundaries when a run ends between them."""
    steps = []
    elapsed = 0.0
    next_tick = SUPPORT_STEP_HOURS if coordinated else slot.duration
    cuts = sorted(
        {
            h
            for h, _ in slot.load_prefixes
            + slot.appliance_prefixes
            + slot.pv_segments
            + slot.feedin_segments
        },
        reverse=True,
    )
    while elapsed < slot.duration - HALF_MICROSECOND_HOURS:
        duration = (
            min(SUPPORT_STEP_HOURS, slot.duration - elapsed)
            if coordinated
            else slot.duration - elapsed
        )
        if (
            slot.load_prefixes
            or slot.appliance_prefixes
            or slot.pv_segments
            or slot.feedin_segments
        ):
            while cuts and cuts[-1] <= elapsed + HALF_MICROSECOND_HOURS:
                cuts.pop()
            if coordinated and next_tick <= elapsed + HALF_MICROSECOND_HOURS:
                next_tick += SUPPORT_STEP_HOURS
            duration = (
                min(slot.duration, next_tick, cuts[-1] if cuts else slot.duration)
                - elapsed
            )
        ratio = duration / slot.duration
        pv_wh = (
            next(
                w
                for end, w in slot.pv_segments
                if end > elapsed + HALF_MICROSECOND_HOURS
            )
            * duration
            if slot.pv_segments
            else slot.pv_wh * ratio
        )
        pv_fraction = pv_wh / slot.pv_wh if slot.pv_wh else ratio
        small = replace(
            slot,
            start=(slot.start.astimezone(UTC) + timedelta(hours=elapsed)).astimezone(
                slot.start.tzinfo
            )
            if slot.start.tzinfo is not None
            else slot.start + timedelta(hours=elapsed),
            duration=duration,
            pv_wh=pv_wh,
            pv_p10_wh=slot.pv_p10_wh * pv_fraction
            if slot.pv_p10_wh is not None
            else None,
            pv_p90_wh=slot.pv_p90_wh * pv_fraction
            if slot.pv_p90_wh is not None
            else None,
            pv_segments=(),
            feedin_segments=(),
            ac_wh=_prefix_energy(
                slot.ac_wh, slot.appliance_prefixes, elapsed, duration, ratio
            )
            if slot.appliance_prefixes
            else slot.ac_wh * ratio,
            dc_wh=slot.dc_wh * ratio,
            load_prefixes=(),
            appliance_prefixes=(),
        )
        steps.append((small, ratio))
        elapsed += duration
    return tuple(steps)


_ENERGY_FIELDS = tuple(f.name for f in fields(HourFlows) if f.name.endswith("_wh"))


def aggregate_flows(
    slot: HourSlot,
    parts: list[HourFlows],
    steps: tuple[tuple[HourSlot, float], ...],
    *,
    coordinated: bool = True,
) -> HourFlows:
    """Aggregate physical intervals without erasing a failed booked prefix."""
    first = parts[0]
    energies: dict[str, Any] = {
        name: sum(float(getattr(part, name) or 0.0) for part in parts)
        for name in _ENERGY_FIELDS
    }
    profiled = bool(
        slot.load_prefixes
        or slot.appliance_prefixes
        or slot.pv_segments
        or slot.feedin_segments
    )
    peak = max(parts, key=lambda flow: flow.soc_end_percent) if profiled else None
    peak_after = None
    segments: list[tuple[float, float]] = []
    grid = []
    battery = []
    elapsed = 0.0
    for (small, _), part in zip(steps, parts, strict=True):
        elapsed += small.duration
        battery.append(
            (small.duration, part.battery_charge_wh, part.battery_discharge_wh)
        )
        grid.append(
            (
                elapsed,
                part.grid_import_wh / small.duration,
                part.grid_export_wh / small.duration,
                part.inverter_on,
            )
        )
        if peak is not None or energies["feedin_wh"] > 0:
            if part is peak and peak_after is None:
                peak_after = elapsed
            if energies["feedin_wh"] > 0:
                watts = part.feedin_wh / small.duration
                if segments and abs(segments[-1][1] - watts) < 1e-9:
                    segments[-1] = (elapsed, watts)
                else:
                    segments.append((elapsed, watts))
    return replace(
        first,
        **energies,
        soc_end_percent=parts[-1].soc_end_percent,
        interior_min_soc=min(part.soc_end_percent for part in parts)
        if profiled
        else None,
        load_prefixes=slot.load_prefixes,
        interior_max_soc=peak.soc_end_percent if peak else None,
        peak_after_hours=peak_after,
        feedin_segments=tuple(segments) if len(segments) > 1 else (),
        load_grid_deficit=any(part.load_grid_deficit for part in parts),
        grid_segments=tuple(grid),
        _battery_segments=tuple(battery),
        inverter_on=all(part.inverter_on for part in parts)
        if coordinated
        else first.inverter_on,
        switching_schedule=switching_schedule((small for small, _ in steps), parts),
        dc_deficit_intervals=tuple(
            interval for part in parts for interval in part.dc_deficit_intervals or ()
        ),
        support_dc24=any(part.support_dc24 for part in parts),
        support_dc48=any(part.support_dc48 for part in parts),
        gate_open=any(part.gate_open for part in parts),
    )


def switching_schedule(
    slots: Iterable[HourSlot], flows: Iterable[HourFlows]
) -> tuple[SwitchingInterval, ...]:
    """Compress equal adjacent states without inferring edges from hourly flags.

    Coordinated/reserve flows already carry five-minute decisions. Legacy
    simulation has only slot resolution. UTC arithmetic preserves DST folds.
    """
    result: list[SwitchingInterval] = []
    pending: tuple[datetime, datetime, bool, bool, bool] | None = None
    for slot, flow in zip(slots, flows, strict=True):
        intervals: Iterable[tuple[datetime, datetime, bool, bool, bool]]
        if flow.switching_schedule:
            intervals = (
                (
                    interval.start,
                    interval.end,
                    interval.inverter_on,
                    interval.support_dc24,
                    interval.support_dc48,
                )
                for interval in flow.switching_schedule
            )
        else:
            start = slot.start
            end = (
                (start.astimezone(UTC) + timedelta(hours=slot.duration)).astimezone(
                    start.tzinfo
                )
                if start.tzinfo is not None
                else start + timedelta(hours=slot.duration)
            )
            intervals = (
                (start, end, flow.inverter_on, flow.support_dc24, flow.support_dc48),
            )
        for interval in intervals:
            if (
                pending is not None
                and (pending[1].astimezone(UTC) if pending[1].tzinfo else pending[1])
                == (interval[0].astimezone(UTC) if interval[0].tzinfo else interval[0])
                and pending[2:] == interval[2:]
            ):
                pending = (
                    pending[0],
                    interval[1],
                    interval[2],
                    interval[3],
                    interval[4],
                )
            else:
                if pending is not None:
                    result.append(SwitchingInterval(*pending))
                pending = interval
    # Construct only completed runs. Replacing a frozen interval for every
    # equal five-minute step created millions of discarded objects in probes.
    if pending is not None:
        result.append(SwitchingInterval(*pending))
    return tuple(result)
