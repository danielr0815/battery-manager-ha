"""Construct physical load commitments before any economic gate is evaluated."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, timedelta

from .model import HourSlot, PlanInputs, SurplusLoad, SurplusLoadState, SystemConfig
from .planning_rules import (
    _EPS,
    _add_path_overheads,
    _effective_load_power_w,
    _seamless_spill,
    _spread_energy,
)


def physical_inputs(
    inputs: PlanInputs,
    config: SystemConfig,
    runs: Mapping[str, Sequence[float]],
    caps: dict[str, float] | None,
    overheads: tuple[tuple[tuple[str, ...], float], ...],
    candidate: str | None = None,
    covered: Sequence[tuple[int, float]] = (),
) -> PlanInputs:
    """Build a single probe outside a repeated allocation search."""
    return LoadProfiles(inputs, config, caps, overheads).build(runs, candidate, covered)


# The 64-slot allocation benchmark needs 11 distinct partial slots. Keep at
# most one version per original index and cap retention for long horizons.
MAX_CACHED_PREFIX_SLOTS = 32


class LoadProfiles:
    """Bind immutable input slots and planning powers to one allocation search."""

    def __init__(
        self,
        inputs: PlanInputs,
        config: SystemConfig,
        caps: dict[str, float] | None,
        overheads: tuple[tuple[tuple[str, ...], float], ...],
    ) -> None:
        self._inputs = inputs
        self._overheads = overheads
        states = {state.load_id: state for state in inputs.load_states}
        self._powers: dict[str, float] = {}
        for load in config.loads:
            if load.load_id not in states:
                states[load.load_id] = SurplusLoadState(load.load_id)
            self._powers[load.load_id] = _effective_load_power_w(
                load, states[load.load_id], caps
            )
        self.states: Mapping[str, SurplusLoadState] = states
        self._profiled: dict[int, HourSlot] = {}

    def _slot(self, index: int, prefixes: tuple[tuple[float, float], ...]) -> HourSlot:
        # The index belongs to this input horizon only. Datetime equality
        # alone would conflate the two occurrences of an autumn clock hour.
        previous = self._profiled.get(index)
        if previous is not None and previous.load_prefixes == prefixes:
            return previous
        slot = replace(self._inputs.slots[index], load_prefixes=prefixes)
        if previous is None and len(self._profiled) >= MAX_CACHED_PREFIX_SLOTS:
            del self._profiled[next(iter(self._profiled))]
        self._profiled[index] = slot
        return slot

    def build(
        self,
        runs: Mapping[str, Sequence[float]],
        candidate: str | None = None,
        covered: Sequence[tuple[int, float]] = (),
    ) -> PlanInputs:
        """Recompute all accepted and tentative runs, including shared path losses."""
        augmented = dict(runs)
        if candidate is not None:
            trial = list(runs[candidate])
            for i, take in covered:
                trial[i] += take
            augmented[candidate] = trial
        profiles: dict[int, list[tuple[float, float]]] = {}
        for load_id, power in self._powers.items():
            for i, h in enumerate(augmented.get(load_id, ())):
                if _EPS < h < self._inputs.slots[i].duration - 1e-10 and power > 0:
                    profiles.setdefault(i, []).append((h, power))
        if not profiles:
            return self._inputs
        slots = list(self._inputs.slots)
        for i, parts in profiles.items():
            for path, watts in self._overheads:
                duration = max(augmented[key][i] for key in path)
                if _EPS < duration < slots[i].duration - 1e-10 and watts > 0:
                    parts.append((duration, watts))
            slots[i] = self._slot(i, tuple(parts))
        return replace(self._inputs, slots=tuple(slots))


def run_timing_allowed(
    inputs: PlanInputs,
    load: SurplusLoad,
    existing: Sequence[float],
    covered: Sequence[tuple[int, float]],
) -> bool:
    """Check both sides of a candidate, including latest-first bookings.

    A prefix occupies [slot start, start + runtime). Only physically adjacent
    prefixes form a continuous run. Gaps in forecast evidence cannot be used to
    bridge a minimum runtime, even when the nominal slot indices are adjacent.
    """
    first, last = covered[0][0], covered[-1][0]
    slots = inputs.slots
    if any(slots[i].end_instant != slots[i + 1].instant for i in range(first, last)):
        return False
    start = slots[first].instant
    end = slots[last].instant + timedelta(hours=existing[last] + covered[-1][1])
    proposed_end = end
    pause = timedelta(minutes=load.min_off_min)
    for i in range(first - 1, -1, -1):
        if existing[i] > _EPS:
            stop = slots[i].instant + timedelta(hours=existing[i])
            if start == slots[first].instant and stop < start < stop + pause:
                return False
            if stop == start:
                start = slots[i].instant
                continue
            break
    # If the load is physically ON now without a remaining commitment,
    # leaving the first slot idle is itself an OFF edge. A later first
    # booking must respect that pause. An uninterrupted run has no such edge.
    if not any(existing[:first]) and any(
        state.load_id == load.load_id and state.on for state in inputs.load_states
    ):
        now = inputs.now.astimezone(UTC) if inputs.now.tzinfo else inputs.now
        if now < start < now + pause:
            return False
    for i in range(last + 1, len(slots)):
        if existing[i] > _EPS:
            next_start = slots[i].instant
            if end == proposed_end and end < next_start < end + pause:
                return False
            if next_start == end:
                end = next_start + timedelta(hours=existing[i])
                continue
            break
    # Storage has its own continuation and observed gate-stop exceptions.
    return load.energy_limited or end - start >= timedelta(minutes=load.min_runtime_min)


@dataclass(frozen=True)
class AllocationCandidate:
    trial: list[float]
    covered: list[tuple[int, float]]
    commit_h: float
    seamless: bool


@dataclass(frozen=True)
class AllocationContext:
    """Current accepted bookings; candidate construction never mutates them."""

    inputs: PlanInputs
    extra: list[float]
    schedules: dict[str, list[bool]]
    run_h: dict[str, list[float]]
    path_overheads: tuple[tuple[tuple[str, ...], float], ...]

    def candidate(
        self, load_id: str, index: int, commit_h: float, power_w: float
    ) -> AllocationCandidate | None:
        """Trim a seamless raster-edge continuation; reject real double booking."""
        trial, covered = _spread_energy(
            self.extra, self.inputs.slots, index, power_w, commit_h
        )
        seamless = False
        if any(self.schedules[load_id][j] for j, _ in covered):
            trimmed = _seamless_spill(
                covered,
                self.inputs.slots,
                index,
                power_w,
                self.extra,
                self.schedules[load_id],
            )
            if trimmed is None:
                return None
            trial, covered = trimmed
            commit_h = self.inputs.slots[index].duration
            seamless = True
        _add_path_overheads(trial, load_id, covered, self.run_h, self.path_overheads)
        return AllocationCandidate(trial, covered, commit_h, seamless)
