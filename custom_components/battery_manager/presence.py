"""HA lifecycle and switch ownership for the optional presence detector."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, EventStateChangedData, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import CONF_LEARNING_WINDOW_DAYS, DEFAULT_CONFIG
from .presence_model import evaluate, next_decision, sensor_evidence

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


class PresenceController:
    """Keep automatic decisions separate from manual switch requests."""

    def __init__(self, coordinator: BatteryManagerCoordinator) -> None:
        self.owner = coordinator
        entry = coordinator.entry
        self.config = {**entry.data, **entry.options}
        self.mode = self.config.get("presence_mode", "off")
        self.states: dict[str, str] = {}
        self._last: dict[str, Any] = {}
        self._unsubscribe: list[Callable[[], None]] = []
        self._stopped = False
        self._stable_rows: dict[str, dict[str, Any]] = {}
        self._publishing: dict[str, Any] | None = None
        self._diagnostics: dict[str, set[Callable[[], None]]] = {}
        self._levels = {
            key: level
            for level in ("high", "normal", "low", "support")
            for key in self.config.get(f"presence_{level}", ())
        }
        if door := self.config.get("presence_door"):
            self._levels[door] = "door"

    def subscribe(self, key: str, listener: Callable[[], None]) -> Callable[[], None]:
        listeners = self._diagnostics.setdefault(key, set())
        listeners.add(listener)
        return lambda: listeners.discard(listener)

    @property
    def data(self) -> dict[str, Any]:
        # Learning commits a new working copy. Never cache the outer store.
        return self.owner.learner.data["presence"]

    @callback
    def start(self) -> None:
        hass = self.owner.hass
        entry = self.owner.entry
        if self.mode == "off":
            if self.data:
                self._close(dt_util.utcnow().timestamp())
                self.data.pop("model", None)
                self.data.pop("blocked", None)
                self.data.pop("owned", None)
                self.owner.learner._save()
            return
        if self.data.get("mode") == "observe" and self.mode == "auto":
            # Never promote a simulated trip to a historical training label.
            self.data.pop("model", None)
        self.data["mode"] = self.mode
        ids = {self.config["presence_door"]}
        for level in ("high", "normal", "low", "support"):
            ids.update(self.config.get(f"presence_{level}", []))
        self.states = {
            key: state.state if (state := hass.states.get(key)) else "unknown"
            for key in sorted(ids)
        }
        self._unsubscribe = [
            async_track_state_change_event(hass, ids, self._changed),
            async_track_time_interval(hass, self._tick, timedelta(seconds=15)),
        ]
        entry.async_on_unload(self.stop)
        self.update(dt_util.utcnow().timestamp(), restart=True)

    @callback
    def stop(self) -> None:
        """Quiesce queued callbacks before the last learner snapshot."""
        self._stopped = True
        while self._unsubscribe:
            self._unsubscribe.pop()()

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        state = event.data["new_state"]
        key = event.data["entity_id"]
        value = state.state if state else "unknown"
        # A rename may be the only change in this report.
        self._stable_rows.pop(key, None)
        if self.states[key] != value:
            # Read the event, not the latest snapshot. Both door edges may
            # already be queued when the first callback executes.
            now = event.time_fired.timestamp()
            if (
                value == "off"
                and self.states[key] == "on"
                and key != self.config["presence_door"]
            ):
                # An impulse can cross its threshold between periodic ticks.
                # Evaluate its full duration before losing the rising edge.
                self.update(now)
            self.states[key] = value
            self.update(now)

    @callback
    def _tick(self, now: datetime) -> None:
        self.update(now.timestamp())

    def _close(self, end: float) -> None:
        rows = self.data.get("intervals", [])
        if rows and rows[-1]["end"] is None:
            rows[-1]["end"] = max(rows[-1]["start"], end)

    def manual(self, active: bool) -> None:
        """A manual ON takes ownership even if the switch was already on."""
        if self.mode == "off":
            return
        self.data["owned"] = False
        if not active:
            self.data["blocked"] = self.data.get("model", {}).get("episode")
            self._close(dt_util.utcnow().timestamp())

    def _apply(self, model: dict[str, Any], now: float) -> None:
        data = self.data
        episode = model.get("episode")
        if episode is None or data.get("blocked") != episode:
            data.pop("blocked", None)
        if self.mode != "auto":
            self._close(now)
            data["owned"] = False
            return
        learner = self.owner.learner
        if model["state"] == "unclear":
            if not model["desired"]:
                self._close(now)
            return
        if episode is None:
            self._close(model.get("return_at") or now)
        elif model["state"] != "departing" and not data.get("blocked"):
            rows = data.setdefault("intervals", [])
            if not rows or rows[-1]["end"] is not None:
                window = self.config.get(
                    CONF_LEARNING_WINDOW_DAYS, DEFAULT_CONFIG[CONF_LEARNING_WINDOW_DAYS]
                )
                rows[:] = [row for row in rows if row["end"] >= now - window * 86400]
                rows.append({"start": model["since"], "end": None, "kind": "short"})
            if model["desired"]:
                rows[-1]["kind"] = "vacation"

        # Publish state and ownership atomically before requesting a refresh.
        if model["desired"] and not data.get("blocked") and not learner.vacation_active:
            data["owned"] = True
            learner.data["vacation_mode_active"] = True
        elif not model["desired"] and data.get("owned"):
            data["owned"] = False
            learner.data["vacation_mode_active"] = False

    @callback
    def update(self, now: float, *, restart: bool = False) -> None:
        if self._stopped:
            return
        data = self.data
        # The model replaces sensor collections atomically. No need to
        # traverse closed trips or the profile history for every edge.
        before = data.get("model", {}).copy()
        ownership = data.get("owned")
        learner = self.owner.learner
        was_active = learner.vacation_active
        model = data.setdefault("model", {})
        if restart and not model.get("desired"):
            self._close(data.get("observed_until", model.get("since") or now))
        evaluate(model, self.config, self.states, now, restart=restart)
        self._apply(model, now)
        changed = before != model or ownership != data.get("owned") or restart
        if model["state"] in ("away", "visit") and not model["desired"]:
            # The normal unload flush captures the latest observation. Bound
            # lost time on abrupt power loss without writing on every tick.
            if now - data.get("checkpoint", 0) >= 300:
                data["checkpoint"] = now
                changed = True
            data["observed_until"] = now
        if changed:
            learner.stage_presence()
        snapshot = self.snapshot(now)
        if snapshot != self._last:
            if snapshot["state"] != self._last.get("state"):
                _LOGGER.info(
                    "Presence (%s): %s (%s)",
                    self.mode,
                    snapshot["state"],
                    snapshot["reason"],
                )
            old, self._last = self._last, snapshot
            if was_active != learner.vacation_active:
                self.owner.async_update_listeners()
            else:
                # Each HA state write reads both value and attributes. Share this
                # single coherent observation across all affected diagnostics.
                self._publishing = snapshot
                try:
                    for key, listeners in self._diagnostics.items():
                        if key == "state" or old.get(key) != snapshot[key]:
                            for notify in tuple(listeners):
                                notify()
                finally:
                    self._publishing = None
        if was_active != learner.vacation_active:
            self.owner.entry.async_create_task(
                self.owner.hass, self.owner.async_request_refresh(), "presence_refresh"
            )

    def _explain(self, model: dict[str, Any], now: float) -> list[dict[str, Any]]:
        result = []
        active = set(model.get("active", []))
        for key, state in self.states.items():
            level = self._levels.get(key, "support")
            cached = self._stable_rows.get(key)
            if cached is not None and cached["state"] == state:
                result.append(cached)
                continue
            reason, remaining = sensor_evidence(model, level, key, state, now)
            current = self.owner.hass.states.get(key)
            result.append(
                {
                    "entity_id": key,
                    "name": current.name if current else key,
                    "level": level,
                    "state": state,
                    "reason": reason,
                    "remaining_s": remaining,
                    "counts": key in active,
                }
            )
            if level == "support" or state == "off":
                self._stable_rows[key] = result[-1]
        return result

    def snapshot(self, now: float | None = None) -> dict[str, Any]:
        if now is None and self._publishing is not None:
            return self._publishing
        model = self.data.get("model", {})
        since = model.get("since")
        if now is None:
            now = dt_util.utcnow().timestamp()
        source = "off"
        if self.owner.learner.vacation_active:
            source = "automatic" if self.data.get("owned") else "manual"

        def iso(stamp: float | None) -> str | None:
            return (
                datetime.fromtimestamp(stamp, UTC).isoformat()
                if stamp is not None
                else None
            )

        action, deadline = next_decision(model, self.config)
        return {
            "mode": self.mode,
            "profile": "vacation" if self.owner.learner.vacation_active else "regular",
            "blocked": self.data.get("blocked") is not None,
            "automatic_desired": bool(model.get("desired")),
            "next_action": action,
            "next_at": iso(deadline),
            "visit_at": iso(model.get("visit_at")),
            "sensors": self._explain(model, now),
            "state": model.get("state", "unclear"),
            "source": source,
            "reason": model.get("reason", "missing"),
            "active": model.get("active", []),
            "ignored": model.get("ignored", []),
            "since": iso(since),
            "duration": max(0, int((now - since) / 60)) if since is not None else 0,
        }
