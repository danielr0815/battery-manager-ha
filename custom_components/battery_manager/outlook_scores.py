"""Prospective paired validation of the experimental SOC scenario only."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from heapq import heappop, heappush
from math import isfinite
from typing import Any


@dataclass(frozen=True, order=True)
class Target:
    at: float
    horizon: int
    published: float
    estimate: float
    guard: float
    initial: float
    start_wh: float
    capacity: float
    generation: int


class OutlookScores:
    """Bounded local forecasts. A telemetry gap cannot be filled retrospectively."""

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        self.binding = hashlib.sha256(
            json.dumps(config or {}, sort_keys=True, default=str).encode()
        ).hexdigest()
        self.targets: list[Target] = []
        self.totals: dict[str, defaultdict[str, float]] = {}
        self.generation = 0
        self.wh = 0.0
        self.last: tuple[float, float] | None = None
        self.soc: tuple[float, float] | None = None
        self.anchor: tuple[float, float] | None = None

    def gap(self) -> None:
        for target in self.targets:
            self._bucket(
                target.horizon,
                "stable" if target.generation == self.generation else "transition",
            )["missing"] += 1
        self.targets.clear()
        self.last = self.anchor = self.soc = None

    def _bucket(self, horizon: int, phase: str) -> defaultdict[str, float]:
        return self.totals.setdefault(f"{horizon}h_{phase}", defaultdict(float))

    def sample(self, at: float, watts: float, charge: float, discharge: float) -> None:
        if self.last and not 0 <= at - self.last[0] <= 30:
            self.gap()
        if self.last:
            start, rate = self.last
            while self.targets and self.targets[0].at <= at:
                target = heappop(self.targets)
                phase = (
                    "stable" if target.generation == self.generation else "transition"
                )
                row = self._bucket(target.horizon, phase)
                row["n"] += 1
                actual_wh = (
                    self.wh + rate * (target.at - start) / 3600 - target.start_wh
                )
                row["energy_abs_wh"] += abs(
                    (target.estimate - target.initial) * target.capacity / 100
                    - actual_wh
                )
                if self.soc and abs(self.soc[0] - target.at) <= 30:
                    error = target.estimate - self.soc[1]
                    row["soc_n"] += 1
                    row["absolute"] += abs(error)
                    row["bias"] += error
                    row["high"] += int(error > 0)
                    row["guard_absolute"] += abs(target.guard - self.soc[1])
            self.wh += rate * (at - start) / 3600
        self.last = at, watts * charge if watts >= 0 else watts / discharge

    def mark(self, at: float) -> None:
        if self.last and 0 <= at - self.last[0] <= 30:
            self.anchor = at, self.wh + (at - self.last[0]) * self.last[1] / 3600

    def record(
        self,
        curve: list[dict[str, Any]],
        outlook: dict[str, Any],
        published: float,
        capacity: float,
    ) -> None:
        from datetime import datetime

        if self.anchor is None:
            return
        start, wh = self.anchor
        self.anchor = None
        times = [datetime.fromisoformat(p["t"]).timestamp() for p in curve]
        if start != times[0]:
            return
        for hours in (1, 6, 12, 24):
            at = start + 3600 * hours
            if at > times[-1] or at <= published:
                continue
            index = next(i for i, t in enumerate(times) if t >= at)
            left, right = times[index - 1], times[index]
            guard = curve[index - 1].get("safety_soc", curve[index - 1]["soc"]) + (
                curve[index].get("safety_soc", curve[index]["soc"])
                - curve[index - 1].get("safety_soc", curve[index - 1]["soc"])
            ) * (at - left) / (right - left)
            a, b = outlook["soc"][index - 1 : index + 1]
            if left < outlook["end_at"] < right:
                if at <= outlook["end_at"]:
                    right, b = outlook["end_at"], outlook["end_soc"]
                else:
                    left, a = outlook["end_at"], outlook["end_soc"]
            estimate = a + (b - a) * (at - left) / (right - left)
            if len(self.targets) >= 4096:
                self._bucket(hours, "stable")["missing"] += 1
                continue
            heappush(
                self.targets,
                Target(
                    at,
                    hours,
                    published,
                    estimate,
                    guard,
                    curve[0]["soc"],
                    wh,
                    capacity,
                    self.generation,
                ),
            )

    def report(self) -> dict[str, Any]:
        rows: dict[str, dict[str, float]] = {}
        for key, row in self.totals.items():
            n = row["soc_n"]
            total = row["n"] + row["missing"]
            rows[key] = {
                "n": row["n"],
                "missing": row["missing"],
                "abort_fraction": round(row["missing"] / total, 3),
            }
            if "energy_abs_wh" in row and row["n"]:
                rows[key]["mae_wh"] = round(row["energy_abs_wh"] / row["n"], 2)
            if n:
                rows[key].update(
                    soc_n=n,
                    mae_pp=round(row["absolute"] / n, 3),
                    guard_mae_pp=round(row["guard_absolute"] / n, 3),
                    bias_pp=round(row["bias"] / n, 3),
                    over_fraction=round(row["high"] / n, 3),
                )
        return {
            "pending": dict(Counter(str(t.horizon) for t in self.targets)),
            "completed": rows,
        }

    def export(self) -> dict[str, Any]:
        return {
            "binding": self.binding,
            "generation": self.generation,
            "rows": {k: dict(v) for k, v in self.totals.items()},
            "pending": [asdict(t) for t in self.targets],
        }

    def restore(self, data: Any) -> None:
        # Keep completed measurements. Never assume continuous coverage through restart.
        if not isinstance(data, dict) or data.get("binding") != self.binding:
            return
        rows = data.get("rows")
        if isinstance(rows, dict):
            for key in (
                f"{h}h_{p}" for h in (1, 6, 12, 24) for p in ("stable", "transition")
            ):
                row = rows.get(key)
                if (
                    isinstance(row, dict)
                    and all(
                        type(v) in (float, int) and abs(v) < 1e15 and isfinite(v)
                        for v in row.values()
                    )
                    and row.get("n", 0) + row.get("missing", 0) >= 1
                    and row.get("missing", 0) >= 0
                    and 0 <= row.get("soc_n", 0) <= row.get("n", 0)
                ):
                    self.totals[key] = defaultdict(float, row)
        pending = data.get("pending")
        if isinstance(pending, list):
            for entry in pending[:4096]:
                if isinstance(entry, dict) and entry.get("horizon") in (1, 6, 12, 24):
                    self._bucket(
                        entry["horizon"],
                        "stable"
                        if entry.get("generation") == data.get("generation")
                        else "transition",
                    )["missing"] += 1
