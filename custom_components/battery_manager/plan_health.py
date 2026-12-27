"""Plan publication health, independent of forecast availability and authority."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from time import perf_counter
from typing import Any, Literal
from weakref import WeakValueDictionary

from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from .core.model import PlanInputs, SocCoordinateSnapshot

PlanStatus = Literal["valid", "recalculating", "waiting", "expired", "error"]


class RejectedPlan(UpdateFailed):
    """Preserve the reason at the rejecting guard, before protection can yield."""

    def __init__(
        self,
        message: str,
        reason: str,
        source: str,
        *,
        boundary: datetime | None = None,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.source = source
        self.boundary = boundary
        self.at = dt_util.utcnow()

    @property
    def status(self) -> PlanStatus:
        if self.reason in ("soc_missing", "pv_missing"):
            return "waiting"
        if self.reason in ("time_boundary", "price_boundary", "plan_expired"):
            return "expired"
        return "recalculating"


class PlanHealth:
    """Track complete attempts, including the first failure in a continuous gap."""

    def __init__(self) -> None:
        self.phase = "startup"
        self.status: PlanStatus = "waiting"
        self.captured_at: str | None = None
        self.last_valid_at: str | None = None
        self.last_rejection: dict[str, Any] | None = None
        self._lost: datetime | None = None
        self.recovered_at: str | None = None
        self.recovery_s: float | None = None
        self.duration_ms: float | None = None
        self.rejections = 0
        self.retries = 0
        self.attempts = 0
        self._started = 0.0
        self._listeners: set[Callable[[], None]] = set()

    def subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    def start(self, retry: bool) -> None:
        self._started = perf_counter()
        self.captured_at = None
        self.phase = "capture"
        self.attempts += 1
        self.retries += retry

    def reject(self, error: RejectedPlan | None = None) -> None:
        stamp = error.at if error else dt_util.utcnow()
        self._lost = self._lost or stamp
        self.status = error.status if error else "error"
        self.rejections += 1
        self.last_rejection = {
            "reason": error.reason if error else "unexpected",
            "input": error.source if error else None,
            "phase": self.phase,
            "captured_at": self.captured_at,
            "rejected_at": stamp.isoformat(),
            "boundary": error.boundary.isoformat()
            if error and error.boundary
            else None,
        }

    def accept(self, metadata: dict[str, str]) -> None:
        now = dt_util.utcnow()
        if self._lost:
            self.recovered_at = now.isoformat()
            self.recovery_s = max(0, (now - self._lost).total_seconds())
            self._lost = None
        self.last_valid_at = metadata.get("activated_at") or now.isoformat()
        self.status = "valid"
        self.phase = "published"

    def finish(self) -> None:
        self.duration_ms = round((perf_counter() - self._started) * 1000, 3)

    def notify(self) -> None:
        # HA suppresses coordinator notifications for consecutive failures.
        # Only the independent diagnostics need those transitions.
        for listener in tuple(self._listeners):
            try:
                listener()
            except Exception:
                logging.getLogger(__name__).exception(
                    "Plan diagnostic subscriber failed"
                )

    def snapshot(self) -> dict[str, Any]:
        last = self.last_rejection or {}
        return {
            "status": self.status,
            "phase": self.phase,
            "reason": last.get("reason") if self.status != "valid" else None,
            "input": last.get("input") if self.status != "valid" else None,
            "captured_at": self.captured_at,
            "rejected_at": last.get("rejected_at"),
            "last_rejection": self.last_rejection,
            "last_valid_at": self.last_valid_at,
            "duration_ms": self.duration_ms,
            "attempts": self.attempts,
            "retries": self.retries,
            "rejections": self.rejections,
            "recovered_at": self.recovered_at,
            "recovery_s": self.recovery_s,
        }


type Capture = SocCoordinateSnapshot | PlanInputs


class PlanAuthority:
    """Capture identity follows all interval copies, without retaining old plans."""

    def __init__(self) -> None:
        self._current: PlanInputs | None = None
        self._deadline: datetime | None = None
        self._load_evidence_valid: Callable[[bool], bool] | None = None
        self._revoked: WeakValueDictionary[int, Capture] = WeakValueDictionary()
        self._export: Capture | None = None

    @staticmethod
    def _capture(inputs: PlanInputs) -> Capture:
        # HA creates this immutable object once per acquisition. A trimmed
        # feed-in interval shares it even after replacing the first slot.
        return inputs.soc_coordinate or inputs

    def install(
        self,
        inputs: PlanInputs,
        deadline: datetime | None,
        *,
        load_evidence_valid: Callable[[bool], bool] | None = None,
    ) -> None:
        if self._current is not None and self._capture(
            self._current
        ) is not self._capture(inputs):
            # A queued reduction may still need the old, independently
            # proven day limit until the replacement confirms its setpoint.
            previous = self._capture(self._current)
            self.revoke(self._current, self._export is previous)
        self._current = inputs
        self._deadline = deadline
        self._load_evidence_valid = load_evidence_valid

    def load_evidence_lost(
        self, inputs: PlanInputs, *, profile_only: bool = False
    ) -> bool:
        return (
            self._current is not None
            and self._capture(inputs) is self._capture(self._current)
            and self._load_evidence_valid is not None
            and not self._load_evidence_valid(profile_only)
        )

    def expired(self, inputs: PlanInputs) -> bool:
        return bool(
            self._current is not None
            and self._deadline is not None
            and self._capture(inputs) is self._capture(self._current)
            and dt_util.utcnow() >= self._deadline
        )

    def revoke(self, inputs: PlanInputs, keep_today: bool = False) -> None:
        token = self._capture(inputs)
        self._revoked[id(token)] = token
        if keep_today:
            self._export = token
        else:
            self._export = None

    def pending_reduction(self, inputs: PlanInputs) -> bool:
        return bool(
            self._current is not None
            and self._export is self._capture(inputs)
            and self._export is not self._capture(self._current)
        )

    def revoked(self, inputs: PlanInputs, *, today_only: bool = False) -> bool:
        token = self._capture(inputs)
        return self._revoked.get(id(token)) is token and not (
            today_only and token is self._export
        )
