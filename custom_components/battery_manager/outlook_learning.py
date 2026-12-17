"""Short-lived, local evidence for the conditional display forecast only."""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from dataclasses import asdict, dataclass
from math import floor, isfinite
from typing import Any

from .core.model import OutlookSupportBand, SupportParams
from .core.psu_expectation import MIN_OBSERVED_SECONDS
from .gate_learning import SAMPLE_SECONDS, GateLearner, GateSample
from .soc_consistency import SocConsistencyMonitor

_MAX_AGE = 72 * 3600
_MAX_WINDOWS = int(_MAX_AGE / MIN_OBSERVED_SECONDS)
_MAX_VOLTAGE_SPREAD = 0.1
_MAX_DELIVERY_SPREAD_W = 5.0
_MAX_CHARGE_W = 15
# GateSample records the collection tick rather than the underlying report's
# timestamp. VoltageGateRuntime permits up to 30 s of age at that tick.
_MAX_REPORT_AGE = 30
_EPS = 1e-9


def _bucket(soc: float) -> int:
    return floor(soc + 0.5)


@dataclass(frozen=True)
class OnWindow:
    """One completed half hour. Positive and negative power never cancel."""

    start: float
    oldest: float
    soc: float
    low_v: float
    high_v: float
    draw_w: float
    charge_w: float
    ac_w: float

    def valid(self) -> bool:
        return (
            all(type(v) in (float, int) and isfinite(v) for v in asdict(self).values())
            and self.oldest >= 0
            and 0 <= self.start - self.oldest <= _MAX_REPORT_AGE
            and 0 <= self.soc <= 100
            and 40 <= self.low_v <= self.high_v <= 60
            and 0 <= self.draw_w <= 4.5
            and 0 <= self.charge_w <= _MAX_CHARGE_W
            and 0 < self.ac_w <= 100_000
        )


class OutlookLearning:
    """Keep only disjoint ON windows, separate from natural OFF observations."""

    def __init__(self) -> None:
        self.binding = ""
        self.windows: list[OnWindow] = []

    def export(self) -> dict[str, Any]:
        return {"binding": self.binding, "windows": [asdict(w) for w in self.windows]}

    def restore(self, data: Any) -> None:
        self.windows = []
        self.binding = ""
        try:
            binding = data["binding"]
            rows = data["windows"]
            if (
                not isinstance(binding, str)
                or len(binding) != 64
                or not isinstance(rows, list)
            ):
                return
            windows = [OnWindow(**row) for row in rows[-_MAX_WINDOWS:]]
            if any(not w.valid() for w in windows) or any(
                b.start - a.start < MIN_OBSERVED_SECONDS
                for a, b in zip(windows, windows[1:], strict=False)
            ):
                return
        except KeyError, TypeError, OverflowError:
            return
        self.windows = windows
        self.binding = binding

    def invalidate(self, soc: float | None) -> bool:
        before = len(self.windows)
        self.windows = [
            w
            for w in self.windows
            if soc is not None and _bucket(w.soc) != _bucket(soc)
        ]
        return before != len(self.windows)

    def update(
        self,
        now: float,
        sample: OnWindow | None,
        config: dict[str, Any],
        support: SupportParams,
        monitor: SocConsistencyMonitor,
    ) -> bool:
        # Never change the gate's binding or epoch for a display-only setting.
        identity = (
            config,
            support.native48_base_w,
            support.psu48_eta,
            support.psu48_max_power_w,
            monitor.epoch,
            monitor.generation,
            monitor.fingerprint,
        )
        binding = hashlib.sha256(
            json.dumps(identity, default=str, sort_keys=True).encode()
        ).hexdigest()
        before = len(self.windows)
        self.windows = [
            w
            for w in self.windows
            if binding == self.binding
            and now - w.start >= MIN_OBSERVED_SECONDS
            and now - w.oldest <= _MAX_AGE
        ]
        self.binding = binding
        if (
            sample is not None
            and sample.valid()
            and now - sample.start >= MIN_OBSERVED_SECONDS
            and now - sample.oldest <= _MAX_AGE
            and (
                not self.windows
                or sample.start - self.windows[-1].start >= MIN_OBSERVED_SECONDS
            )
        ):
            self.windows.append(sample)
            return True
        return before != len(self.windows)

    def bands(
        self,
        now: float,
        learner: GateLearner,
        monitor: SocConsistencyMonitor,
        support: SupportParams,
        threshold_v: float,
        *,
        gain_discharge: tuple[float, float] | None = None,
    ) -> tuple[OutlookSupportBand, ...]:
        if (
            monitor.phase != "tracking"
            or monitor.epoch != learner.epoch
            or not monitor.fingerprint
            or monitor.fingerprint != learner.fingerprint
        ):
            return ()
        native = support.native48_base_w
        # A charging or idle terminal cannot teach the return under load.
        off: dict[int, list[GateSample]] = defaultdict(list)
        for p in learner.samples:
            if gain_discharge and gain_discharge[0] <= p.at < gain_discharge[1]:
                continue
            if (
                0 <= now - p.at <= _MAX_AGE - _MAX_REPORT_AGE
                and 0 < native * 0.8 <= p.current * p.voltage <= native * 1.2
            ):
                off[_bucket(p.soc)].append(p)
        on: dict[int, list[OnWindow]] = defaultdict(list)
        for w in self.windows:
            on[_bucket(w.soc)].append(w)
        result = []
        for soc in sorted(off):
            for hours in (24, 48, 72):
                cutoff = now - hours * 3600
                natural = [p for p in off[soc] if p.at - _MAX_REPORT_AGE >= cutoff]
                measured = [w for w in on[soc] if w.oldest >= cutoff]
                if band := _qualify(
                    soc, natural, measured, support, threshold_v, hours
                ):
                    result.append(band)
        return tuple(result)


def _sufficient(points: list[GateSample]) -> bool:
    return (
        len({p.at for p in points}) >= 3
        and max(p.at for p in points) - min(p.at for p in points) >= 2 * SAMPLE_SECONDS
        and max(p.voltage for p in points) - min(p.voltage for p in points)
        <= _MAX_VOLTAGE_SPREAD + _EPS
    )


def _qualify(
    soc: int,
    off: list[GateSample],
    on: list[OnWindow],
    support: SupportParams,
    threshold_v: float,
    hours: int,
) -> OutlookSupportBand | None:
    # Repeated high natural voltage can only veto supply. Never let a
    # broader, older group restore credit in spite of these observations.
    high = [p for p in off if p.voltage > threshold_v]
    veto = _sufficient(high)
    if veto:
        off = high
    elif len(on) < 2 or not _sufficient(off):
        return None
    voltage = max(p.voltage for p in off)
    oldest = min(p.at for p in off) - _MAX_REPORT_AGE
    native = support.native48_base_w
    delivery = 0.0
    if not veto:
        low_v = min(w.low_v for w in on)
        high_v = max(w.high_v for w in on)
        cap = support.psu48_max_power_w or 0
        deliveries = [
            min(native - w.draw_w, w.ac_w * support.psu48_eta, cap) for w in on
        ]
        # Permit the meter resolution around zero, but never combine sustained
        # charging and sustained residual discharge into a fictitious direction.
        if (
            max(high_v, voltage) > threshold_v
            or high_v - low_v > _MAX_VOLTAGE_SPREAD + _EPS
            or voltage > low_v + 0.04 + _EPS
            or max(w.draw_w for w in on) > 1
            and max(w.charge_w for w in on) > 1
            or max(deliveries) - min(deliveries) > _MAX_DELIVERY_SPREAD_W + _EPS
            or min(deliveries) <= 0
            or any(
                w.ac_w * support.psu48_eta > cap + max(1.0, min(3.0, 0.05 * cap))
                for w in on
            )
        ):
            return None
        voltage = max(high_v, voltage)
        delivery = min(deliveries)
        oldest = min(oldest, min(w.oldest for w in on))
    # Intersection of the comparable loads, never the gap between clusters.
    loads = [native, *(p.current * p.voltage for p in off)]
    lower, upper = max(loads) * 0.8, min(loads) * 1.2
    if lower > upper:
        return None
    return OutlookSupportBand(
        max(0, soc - 0.5),
        min(100, soc + 0.5),
        lower,
        upper,
        voltage,
        delivery,
        hours,
        oldest + _MAX_AGE,
    )


@dataclass(frozen=True)
class ReferenceMatch:
    """Intersection of the live ranges of every contributing half hour."""

    delivery_w: float
    valid_until: float
    soc: int
    low_v: float
    high_v: float
    low_ac_w: float
    high_ac_w: float


class OutlookReferences(OutlookLearning):
    """Independent, PV-free half hours. Never import grid-only ON history."""

    def export(self) -> dict[str, Any]:
        return {"version": 1, **super().export()}

    def restore(self, data: Any) -> None:
        super().restore(
            data if isinstance(data, dict) and data.get("version") == 1 else None
        )

    def match(
        self, sample: OnWindow | None, ac_w: float, support: SupportParams
    ) -> ReferenceMatch | None:
        """Bound present delivery by the weakest comparable clean interval."""
        if sample is None:
            return None
        comparable = [
            w
            for w in self.windows
            if _bucket(w.soc) == _bucket(sample.soc)
            and max(w.high_v, sample.high_v) - min(w.low_v, sample.low_v)
            <= _MAX_VOLTAGE_SPREAD + _EPS
            and abs(w.ac_w - sample.ac_w) <= _MAX_DELIVERY_SPREAD_W
            and abs(w.ac_w - ac_w) <= _MAX_DELIVERY_SPREAD_W
        ]
        if not comparable:
            return None
        return ReferenceMatch(
            min(
                min(support.native48_base_w - w.draw_w, w.ac_w * support.psu48_eta)
                for w in comparable
            ),
            min(w.oldest for w in comparable) + _MAX_AGE,
            _bucket(sample.soc),
            max(w.high_v for w in comparable) - _MAX_VOLTAGE_SPREAD - _EPS,
            min(w.low_v for w in comparable) + _MAX_VOLTAGE_SPREAD + _EPS,
            max(w.ac_w for w in comparable) - _MAX_DELIVERY_SPREAD_W,
            min(w.ac_w for w in comparable) + _MAX_DELIVERY_SPREAD_W,
        )
