"""HA lifecycle and switch ownership for the optional presence detector."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import EntityStateAttribute
from homeassistant.core import Event, EventStateChangedData, State, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from .const import CONF_LEARNING_WINDOW_DAYS, DEFAULT_CONFIG
from .presence_model import (
    HANDOVER_REQUEST,
    evaluate,
    inherit_vacation,
    next_decision,
    sensor_evidence,
    valid_handover_request,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


def _observed_state(state: State | None) -> str:
    if (
        state is None
        or state.attributes.get(EntityStateAttribute.RESTORED)
        or state.attributes.get(EntityStateAttribute.ASSUMED_STATE)
    ):
        return "unknown"
    return state.state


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
        self._regular: set[str] = set()
        self._regular_at: float | None = None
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

    @property
    def manual_vacation(self) -> bool:
        return self.owner.learner.vacation_active and not self.data.get("owned")

    @property
    def handover_waiting(self) -> bool:
        return self.data.get("handover", {}).get("waiting") is True

    def _restore_handover(self, now: float) -> bool:
        request = self.config.get(HANDOVER_REQUEST)
        current = self.data.get("handover", {})
        eligible = self.mode == "auto" and self.manual_vacation
        if valid_handover_request(request) and request["id"] != current.get("id"):
            waiting = eligible and request["door"] == self.config.get("presence_door")
            self.data["handover"] = {**request, "waiting": waiting}
            if waiting:
                # The waiting period cannot establish a second, earlier departure.
                model = self.data.get("model", {})
                self._close(
                    now
                    if model.get("desired")
                    else self.data.get("observed_until", now)
                )
                self.data.pop("model", None)
            return True
        if self.handover_waiting and (
            not eligible
            or not valid_handover_request(request)
            or current["door"] != request["door"]
            or current["door"] != self.config.get("presence_door")
        ):
            current["waiting"] = False
            return True
        return False

    def _checkpoint_handover(self) -> None:
        learner = self.owner.learner
        learner.stage_presence()

        async def write() -> None:
            try:
                await learner.async_flush_presence()
            except OSError:
                _LOGGER.warning("Could not save the vacation handover", exc_info=True)

        self.owner.entry.async_create_task(
            self.owner.hass, write(), "presence_handover_checkpoint"
        )

    @callback
    def start(self) -> None:
        hass = self.owner.hass
        entry = self.owner.entry
        now = dt_util.utcnow().timestamp()
        handover_changed = self._restore_handover(now)
        if self.mode == "off":
            if self.data:
                self._close(now)
                self.data.pop("model", None)
                self.data.pop("blocked", None)
                self.data.pop("owned", None)
                self.owner.learner._save()
            if handover_changed:
                self._checkpoint_handover()
            return
        if self.data.get("mode") == "observe" and self.mode == "auto":
            # Never promote a simulated trip to a historical training label.
            self.data.pop("model", None)
        self.data["mode"] = self.mode
        ids = {self.config["presence_door"]}
        for level in ("high", "normal", "low", "support"):
            ids.update(self.config.get(f"presence_{level}", []))
        self.states = {
            key: _observed_state(hass.states.get(key)) for key in sorted(ids)
        }
        self._unsubscribe = [
            async_track_state_change_event(hass, ids, self._changed),
            async_track_time_interval(hass, self._tick, timedelta(seconds=15)),
        ]
        entry.async_on_unload(self.stop)
        self.update(now, restart=True)
        if handover_changed:
            self._checkpoint_handover()

    @callback
    def stop(self) -> None:
        """Quiesce queued callbacks before the last learner snapshot."""
        self._stopped = True
        while self._unsubscribe:
            self._unsubscribe.pop()()

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        if self._stopped:
            return
        key = event.data["entity_id"]
        value = _observed_state(event.data["new_state"])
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
            takeover = (
                key == self.config["presence_door"]
                and value == "on"
                and _observed_state(event.data["old_state"]) == "off"
                and self._takeover(now)
            )
            self.states[key] = value
            self.update(now)
            if takeover:
                self._checkpoint_handover()

    def _takeover(self, now: float) -> bool:
        entry = self.owner.entry
        if (
            not self.handover_waiting
            or not self.manual_vacation
            # A queued event from the old subscriptions cannot execute a command
            # cancelled or superseded by a saved options edit.
            or entry.options.get(HANDOVER_REQUEST) != self.config.get(HANDOVER_REQUEST)
            or entry.options.get("presence_door", entry.data.get("presence_door"))
            != self.config["presence_door"]
            or entry.options.get("presence_mode", entry.data.get("presence_mode"))
            != "auto"
        ):
            return False
        self.data["handover"]["waiting"] = False
        self.data["owned"] = True
        inherit_vacation(self.data.setdefault("model", {}), now, self._regular_at)
        return True

    @callback
    def _tick(self, now: datetime) -> None:
        self.update(now.timestamp())

    def _close(self, end: float) -> None:
        rows = self.data.get("intervals", [])
        if rows and rows[-1]["end"] is None:
            rows[-1]["end"] = max(rows[-1]["start"], end)

    def manual(self, active: bool) -> None:
        """A manual ON takes ownership even if the switch was already on."""
        data = self.data
        request = self.owner.entry.options.get(HANDOVER_REQUEST)
        current = data.get("handover", {})
        cancel = self.handover_waiting
        if valid_handover_request(request) and request["id"] != current.get("id"):
            current = request
            cancel = True
        if cancel:
            data["handover"] = {**current, "waiting": False}
        inherited = data.get("model", {}).get("inherited")
        if self.mode != "off":
            data["owned"] = False
            model = data.get("model", {})
            if not active or cancel or inherited:
                data["blocked"] = model.get("episode")
                self._close(dt_util.utcnow().timestamp())
        if cancel or inherited:
            self._checkpoint_handover()

    def _apply(self, model: dict[str, Any], now: float) -> None:
        data = self.data
        episode = model.get("episode")
        if episode is None or data.get("blocked") != episode:
            data.pop("blocked", None)
        if self.mode != "auto":
            self._close(now)
            data["owned"] = False
            return
        if self.handover_waiting:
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
        if self.handover_waiting:
            regular = {
                key
                for key in model["active"]
                if self._levels[key] in ("high", "normal")
            }
            if model["state"] == "unclear" or restart:
                self._regular_at = None
            elif regular - self._regular:
                self._regular_at = now
            self._regular = regular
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
            if quality := getattr(self.owner, "quality", None):
                quality.observe("presence", snapshot)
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
            if before.get("inherited"):
                self._checkpoint_handover()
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
            "handover": "waiting" if self.handover_waiting else None,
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
