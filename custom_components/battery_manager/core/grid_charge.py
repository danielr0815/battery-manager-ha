"""One-shot AC charging plans and the independent regular charge interlock."""

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from math import ceil, fsum, isclose, isfinite

from .model import MarketPrice, _finite_fields, _require

# The regular interlock continues to observe the meter during a manual order.
BLOCK_ABOVE_W = 70
BLOCK_AFTER_S = 10
RELEASE_AFTER_S = 5


def _utc(at: datetime) -> datetime:
    _require(at.utcoffset() is not None, "Charging times must be timezone-aware")
    return at.astimezone(UTC)


@dataclass
class ChargeGuard:
    """Remember the regular decision only. HA checks live safety independently."""

    blocked: bool
    _since: datetime | None = field(default=None, init=False)
    _last: datetime | None = field(default=None, init=False)

    def update(self, now: datetime, grid_w: float | None) -> bool:
        """A missing or interrupted observation cannot complete either dwell."""
        now = _utc(now)
        changing = (
            grid_w is not None
            and isfinite(grid_w)
            and (grid_w < 0 if self.blocked else grid_w > BLOCK_ABOVE_W)
        )
        if not changing:
            self._since = None
        elif self._since is None or (self._last is not None and now < self._last):
            self._since = now
        elif (now - self._since).total_seconds() >= (
            RELEASE_AFTER_S if self.blocked else BLOCK_AFTER_S
        ):
            self.blocked = not self.blocked
            self._since = None
        self._last = now
        return self.blocked


@dataclass(frozen=True)
class ChargeRequest:
    """One battery target. Power is charger AC input, efficiency AC to storage.

    Any additional load needed to keep the route open reserves headroom but
    does not raise this battery's SOC. Shared loads have a consistent power per
    output ID across requests. The caller supplies the earliest permitted
    switch-on in not_before.
    """

    storage_id: str
    target_soc: float
    soc: float
    capacity_wh: float
    power_w: float
    efficiency: float
    start: datetime
    end: datetime
    optimize: bool
    adjustable: bool = False
    min_on_s: float = 0
    min_off_s: float = 0
    not_before: datetime | None = None
    passthrough_w: float = 0
    shared_loads: tuple[tuple[str, float], ...] = ()

    def __post_init__(self) -> None:
        _finite_fields(self)
        _require(0 <= self.soc <= 100 and 0 <= self.target_soc <= 100, "Invalid SOC")
        _require(self.capacity_wh > 0 and self.power_w > 0, "Invalid charger size")
        _require(0 < self.efficiency <= 1, "Invalid charging efficiency")
        _require(
            min(self.min_on_s, self.min_off_s, self.passthrough_w) >= 0,
            "Negative charging limit",
        )
        outputs = {output for output, _ in self.shared_loads}
        _require(
            len(outputs) == len(self.shared_loads) and "" not in outputs,
            "Shared load outputs require unique IDs",
        )
        _require(
            all(isfinite(power) and power >= 0 for _, power in self.shared_loads),
            "Invalid shared load power",
        )
        _require(_utc(self.start) < _utc(self.end), "Invalid charging window")
        if self.not_before is not None:
            _utc(self.not_before)


@dataclass(frozen=True)
class ChargeInterval:
    """Half-open UTC interval at constant AC power and optional price."""

    start: datetime
    end: datetime
    power_w: float
    eur_per_mwh: float | None

    @property
    def energy_wh(self) -> float:
        return self.power_w * (self.end - self.start).total_seconds() / 3600


@dataclass(frozen=True)
class ChargePlan:
    """Charger AC energy, including conversion losses, and its market cost."""

    storage_id: str
    need_wh: float
    intervals: tuple[ChargeInterval, ...]
    remaining_wh: float
    cost_eur: float | None


@dataclass(frozen=True)
class _Reservation:
    interval: ChargeInterval
    shared_loads: tuple[tuple[str, float], ...]


def _opportunities(
    request: ChargeRequest,
    now: datetime,
    prices: list[MarketPrice],
    reservations: list[_Reservation],
    available_w: float,
    house_load: tuple[ChargeInterval, ...],
    import_limit_w: float,
) -> list[ChargeInterval]:
    """Split at price, house load and reservation edges."""
    start = max(now, _utc(request.start), _utc(request.not_before or request.start))
    end = _utc(request.end)
    if start >= end:
        return []
    booking_edges = {start, end}
    for market in prices:
        booking_edges.update(
            at for at in (market.start, market.end) if start < at < end
        )
    begins: dict[datetime, list[tuple[int, _Reservation]]] = defaultdict(list)
    ends: dict[datetime, list[int]] = defaultdict(list)
    for index, reservation in enumerate(reservations):
        left = max(start, reservation.interval.start)
        right = min(end, reservation.interval.end)
        if left < right:
            begins[left].append((index, reservation))
            ends[right].append(index)
    booking_edges.update(begins)
    booking_edges.update(ends)
    edges = booking_edges.copy()
    for demand in house_load:
        edges.update(at for at in (demand.start, demand.end) if start < at < end)
    slots: list[ChargeInterval] = []
    active: dict[int, _Reservation] = {}
    price_index = load_index = 0
    for left, right in pairwise(sorted(edges)):
        for index in ends.get(left, ()):
            del active[index]
        active.update(begins.get(left, ()))
        while load_index < len(house_load) and house_load[load_index].end <= left:
            load_index += 1
        headroom = available_w
        if load_index < len(house_load) and house_load[load_index].start <= left:
            headroom = import_limit_w - house_load[load_index].power_w
        shared = dict(request.shared_loads)
        for reservation in active.values():
            shared.update(reservation.shared_loads)
        reserved = fsum(reservation.interval.power_w for reservation in active.values())
        power = min(
            request.power_w,
            headroom - reserved - request.passthrough_w - fsum(shared.values()),
        )
        if power <= 0 or (not request.adjustable and power < request.power_w):
            continue
        while price_index < len(prices) and prices[price_index].end <= left:
            price_index += 1
        price = (
            prices[price_index].eur_per_mwh
            if price_index < len(prices) and prices[price_index].start <= left
            else None
        )
        # A forecast edge that leaves charging power unchanged must not make
        # equal-length tariff slots ineligible for the fixed-power dwell search.
        if (
            left not in booking_edges
            and slots
            and slots[-1].end == left
            and slots[-1].power_w == power
        ):
            slots[-1] = replace(slots[-1], end=right)
        else:
            slots.append(ChargeInterval(left, right, power, price))
    return slots


def _take(slot: ChargeInterval, need_wh: float, late: bool) -> ChargeInterval:
    if slot.energy_wh <= need_wh:
        return slot
    duration = timedelta(seconds=need_wh * 3600 / slot.power_w)
    return (
        replace(slot, start=slot.end - duration)
        if late
        else replace(slot, end=slot.start + duration)
    )


def _fill(
    slots: list[ChargeInterval],
    need_wh: float,
    optimize: bool,
    *,
    enforce: ChargeRequest | None = None,
    backwards: bool = False,
) -> list[ChargeInterval]:
    """Use known prices cheapest first. Defer only the uncovered remainder."""
    if optimize:
        priced = [part for part in slots if part.eur_per_mwh is not None]
        priced.sort(key=lambda part: part.eur_per_mwh or 0)
        slots = priced + [part for part in reversed(slots) if part.eur_per_mwh is None]
    result: list[ChargeInterval] = []
    for slot in slots:
        part = _take(
            slot, need_wh, backwards or (optimize and slot.eur_per_mwh is None)
        )
        if enforce and not _legal(
            enforce, sorted([*result, part], key=lambda item: item.start)
        ):
            continue
        if part.end > part.start:
            result.append(part)
        if slot.energy_wh >= need_wh:
            break
        need_wh -= slot.energy_wh
    return sorted(result, key=lambda part: part.start)


def _runs(slots: list[ChargeInterval]) -> list[list[ChargeInterval]]:
    """Price changes and power modulation do not start a new physical run."""
    runs: list[list[ChargeInterval]] = []
    for slot in slots:
        if not runs or runs[-1][-1].end < slot.start:
            runs.append([])
        runs[-1].append(slot)
    return runs


def _legal(request: ChargeRequest, parts: list[ChargeInterval]) -> bool:
    runs = _runs(parts)
    return all(
        (run[-1].end - run[0].start).total_seconds() >= request.min_on_s for run in runs
    ) and all(
        (after[0].start - before[-1].end).total_seconds() >= request.min_off_s
        for before, after in pairwise(runs)
    )


def _run_rank(run: list[ChargeInterval]) -> tuple[float, float, float, float]:
    """Prefer a reachable target, then known energy, price and late gaps."""
    energy = fsum(part.energy_wh for part in run)
    unknown = fsum(part.energy_wh for part in run if part.eur_per_mwh is None)
    cost = fsum(
        part.energy_wh * part.eur_per_mwh
        for part in run
        if part.eur_per_mwh is not None
    )
    at = run[0].start.timestamp() if run else 0
    return (-round(energy, 6), unknown, cost, -at if unknown else at)


def _with_dwell(
    request: ChargeRequest, slots: list[ChargeInterval], need_wh: float
) -> list[ChargeInterval]:
    """Repair a fragmented selection without shortening a physical dwell.

    Within each continuous power window consider both leading and trailing
    partial prices. A run can start or finish at a price boundary. Retain the
    first safe opportunity for immediate orders, even at a higher price.
    """
    result: list[ChargeInterval] = []
    for window in _runs(slots):
        earliest = (
            result[-1].end + timedelta(seconds=request.min_off_s)
            if result
            else window[0].start
        )
        window = [
            replace(part, start=max(earliest, part.start))
            for part in window
            if part.end > earliest
        ]
        best: list[ChargeInterval] = []
        for late in (False, True) if request.optimize else (False,):
            ordered = list(reversed(window)) if late else window
            for index in range(len(ordered)):
                candidate = _fill(ordered[index:], need_wh, False, backwards=late)
                if (
                    candidate
                    and _legal(request, candidate)
                    and (not best or _run_rank(candidate) < _run_rank(best))
                ):
                    best = candidate
                if not request.optimize:
                    break
        result.extend(best)
        need_wh -= fsum(part.energy_wh for part in best)
        if need_wh <= 0:
            break
    return result


def _uniform_runs(
    request: ChargeRequest, slots: list[ChargeInterval], need_wh: float
) -> list[ChargeInterval]:
    """Optimal fixed-power runs for a contiguous stream of equal price slots.

    Each prefix stores the cheapest selection of exactly k slots, plus
    the cheapest one ending in a legal ON run. Extend a run or append a
    minimum run after its required rest. Keep the chosen slots as a bit mask
    so the number of score computations is quadratic, not exponential.
    """
    step = (slots[0].end - slots[0].start).total_seconds()
    count = need_wh / slots[0].energy_wh
    if not isclose(count, round(count), abs_tol=1e-9) or any(
        a.end != b.start or (b.end - b.start).total_seconds() != step
        for a, b in pairwise(slots)
    ):
        return []
    length = max(1, ceil(request.min_on_s / step))
    gap = ceil(request.min_off_s / step)
    # Unknown prices are never treated as free. At equal price, known
    # energy goes first and unpriced charging is postponed to the deadline.
    scores = [
        (
            int(part.eur_per_mwh is None),
            part.eur_per_mwh or 0,
            -i if part.eur_per_mwh is None else i,
            1 << i,
        )
        for i, part in enumerate(slots)
    ]
    type Score = tuple[int, float, int, int]

    def plus(left: Score, right: Score) -> Score:
        return (
            left[0] + right[0],
            left[1] + right[1],
            left[2] + right[2],
            left[3] | right[3],
        )

    best: list[dict[int, Score]] = [{0: (0, 0, 0, 0)}]
    ending: dict[int, Score] = {}
    target = round(count)
    for end, score in enumerate(scores, 1):
        ending = {k + 1: plus(rank, score) for k, rank in ending.items() if k < target}
        if end >= length:
            block: Score = (0, 0, 0, 0)
            for item in scores[end - length : end]:
                block = plus(block, item)
            for k, rank in best[max(0, end - length - gap)].items():
                if k + length <= target:
                    candidate = plus(rank, block)
                    ending[k + length] = min(
                        ending.get(k + length, candidate), candidate
                    )
        current = best[-1].copy()
        for k, rank in ending.items():
            current[k] = min(current.get(k, rank), rank)
        best.append(current)
    mask = best[-1][max(best[-1])][-1]
    return [slot for i, slot in enumerate(slots) if mask & (1 << i)]


def _minimum_blocks(
    request: ChargeRequest, slots: list[ChargeInterval], need_wh: float
) -> list[ChargeInterval]:
    """Consider multiple disjoint cheap minimum runs on a fixed-power charger.

    A single cheap quarter-hour need not be feasible. Its neighbour can
    make it part of the best half-hour. Rank complete runs before booking
    any of their constituent prices. Compare against the continuous and
    individual-price alternatives, including any fractional remainder.
    """
    if request.min_on_s <= 0 or request.adjustable:
        return []
    if optimal := _uniform_runs(request, slots, need_wh):
        return optimal
    quantum = request.power_w * request.min_on_s / 3600
    # The energy target need not be a multiple of the minimum run. Book
    # one extended block first so a fractional tail never starts on its own.
    # A continuous window remains a candidate in _with_dwell.
    durations = [quantum]
    remainder = need_wh % quantum
    if remainder and need_wh > quantum:
        durations.insert(0, quantum + remainder)
    chosen: list[ChargeInterval] = []
    for amount in durations:
        candidates = []
        for window in _runs(slots):
            for i in range(len(window)):
                block = _fill(window[i:], amount, False)
                if (
                    _legal(request, block)
                    and fsum(p.energy_wh for p in block) >= amount - 1e-6
                ):
                    candidates.append(block)
        for block in sorted(candidates, key=_run_rank):
            if need_wh < amount - 1e-6:
                break
            trial = sorted(chosen + block, key=lambda x: x.start)
            if all(a.end <= b.start for a, b in pairwise(trial)) and _legal(
                request, trial
            ):
                chosen = trial
                need_wh -= amount
                if amount > quantum:
                    break
    return chosen


def schedule(
    now: datetime,
    requests: tuple[ChargeRequest, ...],
    prices: tuple[MarketPrice, ...],
    available_w: float,
    house_load: tuple[ChargeInterval, ...] = (),
    import_limit_w: float | None = None,
) -> tuple[ChargePlan, ...]:
    """Allocate headroom after house demand, by deadline then input priority.

    Forecast intervals are sorted, disjoint UTC spans of nonnegative AC demand.
    When the import limit is available, forecast demand reduces that limit.
    Available power supplies the residual budget for uncovered spans.
    """
    now = _utc(now)
    market = sorted(
        (replace(p, start=_utc(p.start), end=_utc(p.end)) for p in prices),
        key=lambda p: p.start,
    )
    _require(
        all(a.end <= b.start for a, b in pairwise(market)),
        "Market price intervals must not overlap",
    )
    if not isfinite(available_w):
        available_w = 0.0
    if import_limit_w is None or not isfinite(import_limit_w):
        import_limit_w = 0.0
        house_load = ()
    reservations: list[_Reservation] = []
    plans = {}
    for index in sorted(range(len(requests)), key=lambda i: _utc(requests[i].end)):
        request = requests[index]
        need = max(0.0, request.target_soc - request.soc) / 100 * request.capacity_wh
        need /= request.efficiency
        parts: list[ChargeInterval] = []
        if need > 0 and (available_w > 0 or house_load):
            slots = _opportunities(
                request,
                now,
                market,
                reservations,
                available_w,
                house_load,
                import_limit_w,
            )
            parts = _fill(slots, need, request.optimize)
            if not _legal(request, parts):
                parts = _with_dwell(request, slots, need)
                if request.optimize:
                    # A second, separate affordable run can beat bridging a
                    # short pause through an expensive or unpriced interval.
                    separate = _fill(slots, need, True, enforce=request)
                    parts = min(
                        parts,
                        separate,
                        _minimum_blocks(request, slots, need),
                        key=_run_rank,
                    )
        reservations.extend(
            _Reservation(
                replace(part, power_w=part.power_w + request.passthrough_w),
                request.shared_loads,
            )
            for part in parts
        )
        cost = (
            None
            if any(part.eur_per_mwh is None for part in parts)
            else fsum(
                part.energy_wh * part.eur_per_mwh
                for part in parts
                if part.eur_per_mwh is not None
            )
            / 1_000_000
        )
        # A partial booking rounds to the nearest representable datetime.
        # The resulting fraction of a microsecond is not an unmet target.
        remaining = need - fsum(part.energy_wh for part in parts)
        if (
            parts
            and remaining
            <= request.power_w * timedelta.resolution.total_seconds() / 3600
        ):
            remaining = 0.0
        plans[index] = ChargePlan(
            request.storage_id, need, tuple(parts), remaining, cost
        )
    return tuple(plans[i] for i in range(len(requests)))
