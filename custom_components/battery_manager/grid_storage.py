"""One-shot grid charging through the existing load and cascade actor owners."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_ASSUMED_STATE, ATTR_RESTORED
from homeassistant.core import State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_INPUT_OFF_POLICY,
    CONF_LOAD_MAX_CHARGE_POWER_W,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_WAKE_TIMEOUT_S,
    INPUT_OFF_POLICY_ALWAYS,
    INPUT_OFF_POLICY_AUTO,
    INPUT_OFF_POLICY_KEEP,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
    UPDATE_INTERVAL_SECONDS,
)
from .elapsed_time import elapsed
from .load_actuation import (
    ActorRequest,
    LoadAction,
    confirmed_load_actor_on,
    coordinate_cleanup_pending,
    input_decision,
    input_off_allowed,
)
from .load_safety import (
    POWER_MEASUREMENT_MAX_AGE_SECONDS,
    availability_reported,
    await_independent_stops,
    effective_start_power_w,
    load_sources_available,
)
from .source_health import soc_percent, soc_source_sleeping

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


def _past_timestamp(value: Any) -> datetime | None:
    if isinstance(value, str):
        with suppress(ValueError):
            stamp = datetime.fromisoformat(value)
            if stamp.utcoffset() is not None and stamp <= dt_util.utcnow():
                return stamp
    return None


@dataclass
class GridPath:
    members: tuple[str, ...]
    actors: tuple[str, ...]
    input_was_on: bool
    stopping: bool = False
    wake_until: datetime | None = None
    wake_after: datetime | None = None
    running: bool = False
    pending: dict[str, str] = field(default_factory=dict)
    probe: bool = False
    soc_refresh: bool = False
    soc_refresh_binding: tuple[str | None, ...] | None = None
    probe_context: str | None = None
    probe_requested_at: datetime | None = None
    probe_confirmed_at: datetime | None = None
    probe_released: bool = False
    # One read per unresolved wake on this loaded entry, never a new ON.
    interview_requested: bool = False
    probe_actor_contexts: dict[str, str] = field(default_factory=dict)
    probe_actor_confirmed_at: dict[str, datetime] = field(default_factory=dict)

    def awaiting_feedback(self, c: BatteryManagerCoordinator) -> bool:
        """A pre-command OFF cannot discharge a rejected or timed-out ON."""
        for actor, stamp in tuple(self.pending.items()):
            state = c.hass.states.get(actor)
            if state is not None and (
                reported(c, actor) is True
                or reported(c, actor) is False
                and state.last_reported.isoformat() > stamp
            ):
                del self.pending[actor]
        return bool(self.pending)

    def matches_soc_refresh_start(
        self, key: str, plug: str, request: ActorRequest
    ) -> bool:
        """Correlate the runtime request with this single, journaled wake."""
        stamp = (
            self.probe_requested_at
            or _past_timestamp(self.pending.get(plug))
            or self.probe_confirmed_at
        )
        return (
            self.soc_refresh
            and self.probe
            and self.members == (key,)
            and len(self.actors) == 2
            and self.actors[0] == plug
            and self.probe_context is not None
            and request.context_id == self.probe_context
            and request.owner == "load:" + key
            and request.desired
            and (
                request.requested_at == self.probe_requested_at
                if self.probe_requested_at is not None
                else stamp is None or request.requested_at <= stamp
            )
        )


class StorageControl:
    """An outstanding physical stop survives restart. Permission never does."""

    def __init__(self) -> None:
        self.paths: dict[str, GridPath] = {}
        self.interrupted: set[str] = set()
        self.lock = asyncio.Lock()

    @property
    def owned(self) -> set[str]:
        return {member for path in self.paths.values() for member in path.members}

    def snapshot(self) -> dict[str, Any]:
        return {
            key: {
                "members": list(path.members),
                "actors": list(path.actors),
                "input_was_on": path.input_was_on,
                "pending": dict(path.pending),
                **({"probe": True} if path.probe else {}),
                **({"soc_refresh": True} if path.soc_refresh else {}),
                **(
                    {"soc_refresh_binding": list(path.soc_refresh_binding)}
                    if path.soc_refresh_binding is not None
                    else {}
                ),
                **(
                    {"probe_actor_contexts": dict(path.probe_actor_contexts)}
                    if path.probe_actor_contexts
                    else {}
                ),
                **(
                    {
                        "probe_actor_confirmed_at": {
                            actor: stamp.isoformat()
                            for actor, stamp in path.probe_actor_confirmed_at.items()
                        }
                    }
                    if path.probe_actor_confirmed_at
                    else {}
                ),
                **({"probe_context": path.probe_context} if path.probe_context else {}),
                **(
                    {"probe_requested_at": path.probe_requested_at.isoformat()}
                    if path.probe_requested_at is not None
                    else {}
                ),
                **(
                    {"probe_confirmed_at": path.probe_confirmed_at.isoformat()}
                    if path.probe_confirmed_at is not None
                    else {}
                ),
                **({"probe_released": True} if path.probe_released else {}),
            }
            for key, path in self.paths.items()
        }

    def restore(self, raw: Any) -> None:
        self.paths.clear()
        self.interrupted.clear()
        if not isinstance(raw, dict):
            return
        for key, item in raw.items():
            if (
                isinstance(key, str)
                and isinstance(item, dict)
                and isinstance(item.get("input_was_on"), bool)
                and all(
                    isinstance(values := item.get(field), list)
                    and values
                    and all(isinstance(v, str) and v for v in values)
                    for field in ("members", "actors")
                )
            ):
                self.paths[key] = GridPath(
                    tuple(item["members"]),
                    tuple(item["actors"]),
                    item["input_was_on"],
                    stopping=True,
                    pending={
                        actor: stamp
                        for actor, stamp in item.get("pending", {}).items()
                        if actor in item["actors"] and isinstance(stamp, str)
                    }
                    if isinstance(item.get("pending"), dict)
                    else {},
                    probe=item.get("probe") is True,
                    soc_refresh=item.get("soc_refresh") is True
                    and item.get("probe") is True,
                    soc_refresh_binding=tuple(binding)
                    if isinstance(binding := item.get("soc_refresh_binding"), list)
                    and len(binding) == 3
                    and all(v is None or isinstance(v, str) for v in binding)
                    else None,
                    probe_context=item["probe_context"]
                    if isinstance(item.get("probe_context"), str)
                    else None,
                    probe_requested_at=_past_timestamp(item.get("probe_requested_at")),
                    probe_confirmed_at=_past_timestamp(item.get("probe_confirmed_at")),
                    probe_released=item.get("probe_released") is True,
                    probe_actor_contexts={
                        actor: context
                        for actor, context in item["probe_actor_contexts"].items()
                        if actor in item["actors"]
                        and isinstance(context, str)
                        and context
                    }
                    if isinstance(item.get("probe_actor_contexts"), dict)
                    else {},
                    probe_actor_confirmed_at={
                        actor: stamp
                        for actor, value in item["probe_actor_confirmed_at"].items()
                        if actor in item["actors"]
                        and (stamp := _past_timestamp(value)) is not None
                    }
                    if isinstance(item.get("probe_actor_confirmed_at"), dict)
                    else {},
                )

    def release_probe_input(self, key: str) -> bool:
        path = self.paths.get(key)
        if path is None or not (path.probe or path.probe_context):
            return False
        path.probe_released = True
        path.stopping = True
        return True

    def observe_probe_input_off(self, state: State) -> bool:
        """A newer OFF ends a confirmed claim before a foreign neutral ON."""
        if state.attributes.get(ATTR_ASSUMED_STATE) or state.attributes.get(
            ATTR_RESTORED
        ):
            return False
        changed = False
        for key, path in self.paths.items():
            if (
                stamp := path.probe_actor_confirmed_at.get(state.entity_id)
            ) is not None and stamp <= state.last_changed:
                path.probe_actor_confirmed_at.pop(state.entity_id, None)
                path.probe_actor_contexts.pop(state.entity_id, None)
                path.stopping = True
                changed = True
            if (
                path.actors[0] == state.entity_id
                and not path.probe_released
                and path.probe_confirmed_at is not None
                and path.probe_confirmed_at <= state.last_changed
            ):
                return self.release_probe_input(key)
        return changed

    def observe_soc_refresh_input_on(self, state: State) -> bool:
        """Retain the linked edge before a neutral attribute report replaces it."""
        for path in self.paths.values():
            if (
                path.soc_refresh
                and not path.probe_released
                and not path.input_was_on
                and path.actors[0] == state.entity_id
                and path.probe_context is not None
                and path.probe_confirmed_at is None
                and state.state == "on"
                and not state.attributes.get(ATTR_ASSUMED_STATE)
                and not state.attributes.get(ATTR_RESTORED)
                and state.context.user_id is None
                and path.probe_context in (state.context.id, state.context.parent_id)
            ):
                path.probe_confirmed_at = state.last_changed
                return True
        return False

    def observe_retired_probe_input(self, state: State) -> None:
        if state.state == "off":
            self.observe_probe_input_off(state)
            return
        if (
            state.state != "on"
            or state.attributes.get(ATTR_ASSUMED_STATE)
            or state.attributes.get(ATTR_RESTORED)
        ):
            return
        self.observe_soc_refresh_input_on(state)
        for key, path in self.paths.items():
            if (
                path.actors[0] == state.entity_id
                and (path.probe or path.probe_context)
                and _foreign_probe_report(path, state)
            ):
                self.release_probe_input(key)


def reported(c: BatteryManagerCoordinator, actor: str | None) -> bool | None:
    """An assumed or restored switch position cannot prove a safe charge path."""
    state = c.hass.states.get(actor) if actor else None
    if (
        state is None
        or state.attributes.get(ATTR_ASSUMED_STATE)
        or state.attributes.get(ATTR_RESTORED)
        or state.state not in ("on", "off")
    ):
        return None
    return state.state == "on"


def _fresh(c: BatteryManagerCoordinator, entity: str | None, seconds: int) -> bool:
    state = c.hass.states.get(entity) if entity else None
    return bool(
        state is not None
        and availability_reported(state)
        and 0 <= (dt_util.utcnow() - state.last_reported).total_seconds() <= seconds
    )


def soc(c: BatteryManagerCoordinator, load_id: str) -> float | None:
    """Only live device publications may start or complete a grid order."""
    reading = soc_reading(c, load_id, dt_util.utcnow())
    return reading[0] if reading is not None else None


def soc_reading(
    c: BatteryManagerCoordinator, load_id: str, now: datetime
) -> tuple[float, datetime] | None:
    sub = c.entry.subentries.get(load_id)
    entity = sub.data.get(CONF_LOAD_SOC_ENTITY) if sub else None
    state = c.hass.states.get(entity) if entity else None
    if (
        state is None
        or load_id in c._load_soc_stale
        or load_id in c._load_freeze_stale
        or not availability_reported(state)
        or not 0
        <= (now - state.last_reported).total_seconds()
        <= UPDATE_INTERVAL_SECONDS
    ):
        return None
    value = soc_percent(state)
    return (value, state.last_reported) if value is not None else None


def cached_soc(
    c: BatteryManagerCoordinator, load_id: str, now: datetime
) -> tuple[float, datetime | None] | None:
    sub = c.entry.subentries.get(load_id)
    entity = sub.data.get(CONF_LOAD_SOC_ENTITY) if sub else None
    if (
        not entity
        or load_id in c._load_soc_stale
        or load_id in c._load_freeze_stale
        or not soc_source_sleeping(c.hass.states.get(entity))
        or (cached := c._cached_load_soc(load_id, entity, now)) is None
    ):
        return None
    return cached[0], cached[2]


def probe_sleeping(c: BatteryManagerCoordinator, key: str, now: datetime) -> bool:
    """Validate sleep and the absence of an estimate at every ON boundary."""
    sub = c.entry.subentries.get(key)
    entity = sub.data.get(CONF_LOAD_SOC_ENTITY) if sub else None
    return bool(
        entity
        and soc_source_sleeping(c.hass.states.get(entity))
        and cached_soc(c, key, now) is None
    )


def single_refresh_safe(c: BatteryManagerCoordinator, key: str) -> bool:
    """Keep the separate charge gate and the input return path available."""
    sub = c.entry.subentries.get(key)
    if (
        sub is None
        or key in c.cascade_manager.managed_load_ids()
        or not _eligible(c, key, 100)
    ):
        return False
    data = sub.data
    plug = data.get(CONF_LOAD_CONTROL_SWITCH)
    gate = data.get(CONF_LOAD_CHARGE_ENABLE)
    output = data.get(CONF_LOAD_OUTPUT_SWITCH)
    feedback = data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY)
    policy = data.get(CONF_LOAD_INPUT_OFF_POLICY)
    return bool(
        plug
        and gate
        and plug != gate
        and output not in (plug, gate)
        and reported(c, plug) is not None
        and reported(c, gate) is False
        and reported(c, feedback) is not True
        and policy != INPUT_OFF_POLICY_KEEP
        and _probe_output_clear(c, output)
        and soc_source_sleeping(c.hass.states.get(data[CONF_LOAD_SOC_ENTITY]))
        and not _actor_request_pending(c, gate, output)
    )


def _actor_request_pending(c: BatteryManagerCoordinator, *actors: str | None) -> bool:
    return any(
        actor is not None
        and (request := c._load_actor_requests.get(actor)) is not None
        and request.state != "confirmed"
        for actor in actors
    )


def _soc_refresh_binding(data: Mapping[str, Any]) -> tuple[str | None, ...]:
    # Input and gate are already stored as the two actors in the journal.
    return (
        data.get(CONF_LOAD_OUTPUT_SWITCH),
        data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY),
        data.get(CONF_LOAD_INPUT_OFF_POLICY) or INPUT_OFF_POLICY_AUTO,
    )


def _previous_soc_refresh_binding_clear(
    c: BatteryManagerCoordinator, path: GridPath, data: Mapping[str, Any]
) -> bool:
    binding = path.soc_refresh_binding
    if binding is None or binding == _soc_refresh_binding(data):
        return True
    output, feedback, policy = binding
    return (
        not output
        or policy not in (None, INPUT_OFF_POLICY_AUTO)
        or reported(c, output) is False
        and not _actor_request_pending(c, output)
    ) and (not feedback or reported(c, feedback) is False)


def _passive_soc_refresh(
    c: BatteryManagerCoordinator, key: str, path: GridPath
) -> bool:
    """Keep the input claim without claiming that the device is charging."""
    if not path.soc_refresh or not path.stopping or path.pending:
        return False
    sub = c.entry.subentries.get(key)
    if sub is None or key in c.cascade_manager.managed_load_ids():
        return False
    data = sub.data
    plug = data.get(CONF_LOAD_CONTROL_SWITCH)
    gate = data.get(CONF_LOAD_CHARGE_ENABLE)
    feedback = data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY)
    return bool(
        plug
        and gate
        and plug != gate
        and path.members == (key,)
        and path.actors == (plug, gate)
        and reported(c, gate) is False
        and not _actor_request_pending(c, gate)
        and (not feedback or reported(c, feedback) is False)
        and _previous_soc_refresh_binding_clear(c, path, data)
    )


def discharge_locked(c: BatteryManagerCoordinator) -> bool:
    return any(
        not _passive_soc_refresh(c, key, path)
        for key, path in c.grid_storage.paths.items()
    )


def unsafe_soc_refresh_cleanup(c: BatteryManagerCoordinator) -> bool:
    """Recheck the safety evidence before any unrelated order starts."""
    return any(
        path.soc_refresh and path.stopping and not _passive_soc_refresh(c, key, path)
        for key, path in c.grid_storage.paths.items()
    )


def single_refresh_timeout(c: BatteryManagerCoordinator, key: str) -> int | None:
    if not single_refresh_safe(c, key):
        return None
    data = c.entry.subentries[key].data
    plug = data[CONF_LOAD_CONTROL_SWITCH]
    if not _single_can_start(c, key, data) or _actor_request_pending(c, plug):
        return None
    seconds = min(int(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60)), 120)
    return seconds if seconds > 0 else None


def remember_live_soc(c: BatteryManagerCoordinator, now: datetime) -> None:
    for key, sub in c.entry.subentries.items():
        if (
            sub.subentry_type == SUBENTRY_TYPE_LOAD
            and sub.data.get(CONF_LOAD_ENERGY_LIMITED)
            and (entity := sub.data.get(CONF_LOAD_SOC_ENTITY))
            and (reading := soc_reading(c, key, now)) is not None
        ):
            c._remember_load_soc(key, entity, *reading)


def power(c: BatteryManagerCoordinator, load_id: str) -> float | None:
    """Total input cannot be attributed to charging during passthrough."""
    sub = c.entry.subentries.get(load_id)
    data = sub.data if sub else {}
    output = data.get(CONF_LOAD_OUTPUT_SWITCH)
    feedback = data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY)
    entity = data.get(CONF_LOAD_POWER_ENTITY)
    if (
        not entity
        or not _fresh(c, entity, POWER_MEASUREMENT_MAX_AGE_SECONDS)
        or output
        and reported(c, output) is not False
        or feedback
        and reported(c, feedback) is not True
        or load_id not in c.grid_storage.owned
        or not c._bm_load_active(load_id)
        or reported(
            c, data.get(CONF_LOAD_CHARGE_ENABLE) or data.get(CONF_LOAD_CONTROL_SWITCH)
        )
        is not True
    ):
        return None
    watts = c._read_power_w(entity)
    return watts if watts is not None and isfinite(watts) and watts >= 0 else None


def _within_charge_limit(
    c: BatteryManagerCoordinator, load_id: str, data: Mapping[str, Any]
) -> bool:
    limit = data.get(CONF_LOAD_MAX_CHARGE_POWER_W)
    if limit is None:
        return True
    estimate = effective_start_power_w(c, load_id, data)
    return bool(
        estimate is not None
        and isinstance(limit, int | float)
        and not isinstance(limit, bool)
        and isfinite(limit)
        and 0 < max(estimate, power(c, load_id) or 0) <= limit
    )


def _eligible(c: BatteryManagerCoordinator, load_id: str, target: float) -> bool:
    sub = c.entry.subentries.get(load_id)
    if (
        sub is None
        or sub.subentry_type != SUBENTRY_TYPE_LOAD
        or not sub.data.get(CONF_LOAD_ENERGY_LIMITED)
        or not sub.data.get(CONF_LOAD_SOC_ENTITY)
        or not 0 < target <= 100
        or not c.load_bm_enabled(load_id)
        or load_id in c._load_soc_stale
        or load_id in c._load_freeze_stale
        or load_id in (c._load_power_calibration_id, c._load_power_calibration_restored)
        or load_id in c._load_power_calibration_release
        or c._actuation_shutdown
        or not load_sources_available(c, sub.data)
        or load_id in c.grid_storage.interrupted
        or not _within_charge_limit(c, load_id, sub.data)
    ):
        return False
    value = soc(c, load_id)
    if value is not None:
        return value < target
    # Sleeping devices can be woken with a closed charging gate. A bad
    # numeric value, stale publication or restored reading is not sleep.
    return soc_source_sleeping(c.hass.states.get(sub.data[CONF_LOAD_SOC_ENTITY]))


async def book(c: BatteryManagerCoordinator, key: str, path: GridPath) -> None:
    paths = c.grid_storage.paths
    previous = paths.get(key)
    paths[key] = path
    try:
        await c.grid_charge.save()
    except BaseException:
        if previous is None:
            del paths[key]
        else:
            paths[key] = previous
        raise


async def prepare_start(
    c: BatteryManagerCoordinator,
    owner: str,
    actor: str,
    permitted: Callable[[], bool],
    *,
    context_id: str | None = None,
) -> bool:
    """Journal the unresolved edge before the service can outlive HA."""
    path = c.grid_storage.paths[owner]
    before = c.hass.states.get(actor)
    stamp = before.last_reported if before else None
    if path.probe and (request := c._load_actor_requests.get(actor)) is not None:
        path.probe_context = request.context_id
        if path.soc_refresh:
            path.probe_requested_at = dt_util.as_utc(request.requested_at)
    if path.probe and context_id is not None:
        path.probe_actor_contexts[actor] = context_id
    path.pending[actor] = dt_util.utcnow().isoformat()
    try:
        await c.grid_charge.save()
    except BaseException:
        path.pending.pop(actor, None)
        path.probe_actor_contexts.pop(actor, None)
        raise
    if (
        not permitted()
        or reported(c, actor) is not False
        or c.hass.states.get(actor) is not before
        or before is None
        or before.last_reported != stamp
    ):
        path.pending.pop(actor, None)
        path.probe_actor_contexts.pop(actor, None)
        return False
    if path.wake_until is not None and actor == path.actors[0]:
        path.wake_after = dt_util.utcnow()
    return True


def _paused(c: BatteryManagerCoordinator, key: str, data: Mapping[str, Any]) -> bool:
    last = c._last_load_switch.get(key)
    minutes = data.get(CONF_LOAD_MIN_OFF_MIN, data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30))
    return last is not None and elapsed(dt_util.now(), last) < timedelta(
        minutes=minutes
    )


def _single_can_start(
    c: BatteryManagerCoordinator, key: str, data: Mapping[str, Any]
) -> bool:
    plug = data.get(CONF_LOAD_CONTROL_SWITCH)
    gate = data.get(CONF_LOAD_CHARGE_ENABLE)
    input_state = reported(c, plug)
    return bool(
        plug
        and input_state is not None
        and reported(c, gate or plug) is False
        and not _paused(c, key, data)
        and not coordinate_cleanup_pending(c, key)
        and (
            (gate or data.get(CONF_LOAD_INPUT_OFF_POLICY) != INPUT_OFF_POLICY_KEEP)
            if soc(c, key) is not None
            else gate and not input_state
        )
    )


def _cascade_owners(c: BatteryManagerCoordinator) -> dict[str, str]:
    return {
        load_id: key
        for key, sub in c.entry.subentries.items()
        if sub.subentry_type == SUBENTRY_TYPE_CASCADE
        for load_id in sub.data.get(CONF_CASCADE_MEMBER_IDS, ())
    }


def manual_control_pending(c: BatteryManagerCoordinator, key: str) -> bool:
    """A pending takeover must exclude a new order even before HA reports OFF."""
    ids = {key}
    if owner := _cascade_owners(c).get(key):
        data = c.entry.subentries[owner].data
        ids.update(data[CONF_CASCADE_MEMBER_IDS])
        if terminal := data.get(CONF_CASCADE_TERMINAL_LOAD_ID):
            ids.add(terminal)
    return any(
        item in c._device_control_pending
        or item in c._unconfirmed_releases
        or not c.load_bm_enabled(item)
        for item in ids
    )


def can_start(c: BatteryManagerCoordinator, key: str, target: float) -> bool:
    """Check readiness without booking actors or requiring a discharge lock."""
    if not _eligible(c, key, target):
        return False
    if owner := _cascade_owners(c).get(key):
        return c.cascade_manager.grid_ready(owner)
    return _single_can_start(c, key, c.entry.subentries[key].data)


def probe_timeout(c: BatteryManagerCoordinator, key: str, target: float) -> int | None:
    """An early wake must have a separate, safely reversible input path."""
    if not can_start(c, key, target):
        return None
    data = c.entry.subentries[key].data
    if key not in _cascade_owners(c):
        policy = data.get(CONF_LOAD_INPUT_OFF_POLICY)
        output = data.get(CONF_LOAD_OUTPUT_SWITCH)
        if (
            policy == INPUT_OFF_POLICY_KEEP
            or not _probe_output_clear(c, output)
            or output
            and policy != INPUT_OFF_POLICY_ALWAYS
            and data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30) > 0
        ):
            return None
    return int(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60))


def probe_off_dwell(c: BatteryManagerCoordinator, key: str) -> timedelta:
    """Only a cascade records measurement supply edges as device OFF dwell."""
    owner = _cascade_owners(c).get(key)
    if owner is None:
        return timedelta()
    return c.cascade_manager.grid_probe_off_dwell(owner, key)


def _probe_output_clear(c: BatteryManagerCoordinator, output: str | None) -> bool:
    if output is None or reported(c, output) is False:
        return True
    state = c.hass.states.get(output)
    return bool(
        state
        and state.state in ("unknown", "unavailable")
        and not state.attributes.get(ATTR_ASSUMED_STATE)
        and not state.attributes.get(ATTR_RESTORED)
    )


def _foreign_probe_input(
    c: BatteryManagerCoordinator, path: GridPath, plug: str
) -> bool:
    state = c.hass.states.get(plug)
    return bool(
        reported(c, plug) is True
        and state is not None
        and _foreign_probe_report(path, state)
    )


def _foreign_probe_report(path: GridPath, state: State) -> bool:
    return (
        state.context.user_id is not None
        or state.context.parent_id is not None
        and path.probe_context not in (state.context.id, state.context.parent_id)
    )


def _owned_probe_report(
    c: BatteryManagerCoordinator, path: GridPath, plug: str
) -> State | None:
    """Prove that the current ON belongs to a journaled probe command."""
    state = c.hass.states.get(plug)
    if (
        path.probe_context
        and not path.input_was_on
        and reported(c, plug) is True
        and state is not None
        and state.context.user_id is None
        and (
            path.probe_context in (state.context.id, state.context.parent_id)
            or path.probe_confirmed_at == state.last_changed
            and state.context.parent_id is None
        )
    ):
        return state
    return None


def _probe_actor_taken(
    c: BatteryManagerCoordinator, key: str, path: GridPath, plug: str, gate: str | None
) -> bool:
    if path.probe_released:
        c.grid_storage.paths.pop(key)
        return True
    if not (path.probe or path.probe_context):
        return False
    if _foreign_probe_input(c, path, plug):
        # A foreign ON transfers the input even if it matches the position
        # reported for the earlier probe.
        c._load_plug_owned.pop(key, None)
        c._load_plug_owned_entities.pop(key, None)
        c._load_input_on_since.pop(key, None)
        c.grid_storage.paths.pop(key)
        return True
    if reported(c, gate) is True:
        # A measuring path never acquired the gate.
        path.stopping = True
        return True
    return False


def _discard_refresh_start(
    c: BatteryManagerCoordinator, key: str, path: GridPath, plug: str
) -> None:
    request = c._load_actor_requests.get(plug)
    if request is not None and path.matches_soc_refresh_start(key, plug, request):
        c.discard_soc_refresh_start(key, plug, request)


def _check_quiet_input(
    c: BatteryManagerCoordinator, path: GridPath, plug: str, data: Mapping[str, Any]
) -> None:
    """Request a device report when a failed wake left only the old OFF."""
    if not path.soc_refresh or path.interview_requested or not path.probe_context:
        return
    sent = _past_timestamp(path.pending.get(plug))
    timeout = min(int(data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60)), 120)
    if sent is None or dt_util.utcnow() - sent < timedelta(seconds=timeout):
        return
    entry = er.async_get(c.hass).async_get(plug)
    if not entry or entry.platform != "matter" or not entry.device_id:
        return
    if "matter" not in c.hass.config.components or c.grid_charge.retired:
        return
    path.interview_requested = True
    c.entry.async_create_background_task(
        c.hass, _read_matter_input(c, entry.device_id), "battery_manager_read_input"
    )


async def _read_matter_input(c: BatteryManagerCoordinator, device_id: str) -> None:
    """Like HA's Matter interview, read the node without toggling its relay."""
    try:
        # Optional integration, imported only once HA has loaded Matter.
        # update_entity alone can just republish the cached switch value.
        from homeassistant.components.matter.helpers import (
            get_matter,
            node_from_ha_device_id,
        )

        node = node_from_ha_device_id(c.hass, device_id)
        if node is not None:
            async with asyncio.timeout(30):
                await get_matter(c.hass).matter_client.interview_node(
                    node_id=node.node_id
                )
    except Exception:
        # Optional device API and transport errors must never resolve the
        # journal. The normal tick still waits for qualified switch feedback.
        logging.getLogger(__name__).warning(
            "Could not read the Matter input after a storage wake", exc_info=True
        )


async def _single(
    c: BatteryManagerCoordinator,
    key: str,
    target: float | None,
    authorized: Callable[[str], bool],
    *,
    probe: bool,
    soc_refresh: bool,
) -> None:
    paths = c.grid_storage.paths
    path = paths.get(key)
    sub = c.entry.subentries.get(key)
    data = dict(sub.data) if sub else {}
    plug = data.get(CONF_LOAD_CONTROL_SWITCH)
    gate = data.get(CONF_LOAD_CHARGE_ENABLE)
    actors = tuple(a for a in (plug, gate) if a)
    if path and path.soc_refresh:
        old_plug = path.actors[0]
        state = c.hass.states.get(old_plug)
        stamp = _past_timestamp(path.pending.get(old_plug)) or path.probe_confirmed_at
        if (
            state is not None
            and reported(c, old_plug) is False
            and stamp is not None
            and state.last_reported > stamp
        ):
            _discard_refresh_start(c, key, path, old_plug)
            path.pending.pop(old_plug, None)
        if state is not None and c.grid_storage.observe_soc_refresh_input_on(state):
            await c.grid_charge.save(require_write=False)
    if path and path.soc_refresh and path.probe_released:
        _discard_refresh_start(c, key, path, path.actors[0])
        paths.pop(key)
        return
    if path and (not path.soc_refresh or reported(c, plug) is True):
        path.awaiting_feedback(c)
    if (
        not plug
        or key in c.cascade_manager.managed_load_ids()
        or not c.load_bm_enabled(key)
        or path is not None
        and path.actors != actors
    ):
        # A reconfigured or released actor must never be driven using old intent.
        if (
            path
            and not path.awaiting_feedback(c)
            and all(reported(c, actor) is False for actor in path.actors)
        ):
            paths.pop(key)
        return
    if path:
        if path.soc_refresh and _foreign_probe_input(c, path, plug):
            _discard_refresh_start(c, key, path, plug)
        if _probe_actor_taken(c, key, path, plug, gate):
            return
    if path is not None and probe and reported(c, plug) is not True:
        path.stopping = True
    if path is None:
        if target is None or not _single_can_start(c, key, data):
            return
        path = GridPath(
            (key,),
            actors,
            reported(c, plug) is True,
            probe=probe,
            soc_refresh=soc_refresh,
            soc_refresh_binding=_soc_refresh_binding(data) if soc_refresh else None,
        )
        if not probe and soc(c, key) is None:
            path.wake_until = dt_util.utcnow() + timedelta(
                seconds=data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60)
            )
        await book(c, key, path)
        if reported(c, gate or plug) is not False or (
            probe and reported(c, plug) is not False
        ):
            # The input or charging gate changed hands during persistence.
            paths.pop(key)
            if not probe:
                c.grid_storage.interrupted.add(key)
            return
    if not path.stopping and (
        path.running
        and (reported(c, plug) is not True or reported(c, gate or plug) is not True)
        or path.wake_until is not None
        and dt_util.utcnow() >= path.wake_until
        or not _within_charge_limit(c, key, data)
    ):
        path.stopping = True
        c.grid_storage.interrupted.add(key)

    def charge_ready() -> bool:
        reading = soc_reading(c, key, dt_util.utcnow())
        return reading is not None and (
            path.wake_until is None
            and path.wake_after is None
            or path.wake_after is not None
            and reading[1] > path.wake_after
        )

    if charge_ready():
        path.wake_until = None
    waking = probe or path.wake_until is not None
    generation = c._load_control_generation.get(key, 0)

    def probe_stop_allowed() -> bool:
        if (
            path.probe_released
            or reported(c, gate) is not False
            or _owned_probe_report(c, path, plug) is None
        ):
            return False
        if not path.soc_refresh:
            return True
        output = data.get(CONF_LOAD_OUTPUT_SWITCH)
        policy = data.get(CONF_LOAD_INPUT_OFF_POLICY, INPUT_OFF_POLICY_AUTO)
        current = c.entry.subentries.get(key)
        input_request = c._load_actor_requests.get(plug)
        return (
            paths.get(key) is path
            and path.stopping
            and path.probe
            and path.members == (key,)
            and path.actors == (plug, gate)
            and current is not None
            and dict(current.data) == data
            and c.load_bm_enabled(key)
            and c._load_control_generation.get(key, 0) == generation
            and (
                input_request is None
                or not input_request.desired
                or path.matches_soc_refresh_start(key, plug, input_request)
            )
            and not _actor_request_pending(c, gate)
            and _previous_soc_refresh_binding_clear(c, path, data)
            and (
                not output
                or policy != INPUT_OFF_POLICY_AUTO
                or reported(c, output) is False
            )
        )

    def soc_refresh_input_return() -> bool:
        feedback = data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY)
        output = data.get(CONF_LOAD_OUTPUT_SWITCH)
        return (
            path.soc_refresh_binding == _soc_refresh_binding(data)
            and not path.running
            and not path.pending
            and c._load_plug_owned_entities.get(key) == plug
            and not _actor_request_pending(c, output)
            and (not feedback or reported(c, feedback) is False)
        )

    def permitted() -> bool:
        return bool(
            target is not None
            and not path.stopping
            and paths.get(key) is path
            and c._load_control_generation.get(key, 0) == generation
            and _eligible(c, key, target)
            and authorized(key)
            and dict(c.entry.subentries[key].data) == data
            and reported(c, plug) is not None
            and (
                (
                    (
                        probe
                        and _probe_output_clear(c, data.get(CONF_LOAD_OUTPUT_SWITCH))
                        or path.wake_until is not None
                        and dt_util.utcnow() < path.wake_until
                    )
                    and reported(c, gate) is False
                )
                if waking
                else charge_ready() and (not gate or reported(c, gate) is not None)
            )
        )

    if permitted():
        if reported(c, plug) is not True or (
            not waking and gate and not reported(c, gate)
        ):
            await c._execute_load_switching(
                [
                    LoadAction(
                        key,
                        data,
                        True,
                        c._entity_is_on(plug),
                        reason="grid storage wake" if waking else "grid storage charge",
                        grid_permission=permitted,
                        grid_wake=waking,
                        grid_probe_stop_allowed=probe_stop_allowed if probe else None,
                        soc_refresh_start=path.soc_refresh,
                    )
                ]
            )
        if _probe_actor_taken(c, key, path, plug, gate):
            return
        if permitted():
            if reported(c, plug) is True and (
                waking or reported(c, gate or plug) is True
            ):
                path.running = not waking
                if (
                    probe
                    and path.probe_context
                    and path.probe_confirmed_at is None
                    and c._load_plug_owned_entities.get(key) == plug
                    and confirmed_load_actor_on(c, key, plug)
                    and (state := c.hass.states.get(plug)) is not None
                ):
                    path.probe_confirmed_at = state.last_changed
                    await c.grid_charge.save()
                return
            # A failed start may still produce late feedback. Finish the order
            # without releasing its booked stop until the hardware is known.
            if not probe:
                c.grid_storage.interrupted.add(key)
    path.stopping = True
    if (
        reported(c, gate or plug) is True
        and not confirmed_load_actor_on(c, key, gate or plug)
        and (state := c.hass.states.get(gate or plug)) is not None
        and state.context.user_id is not None
    ):
        return
    if path.probe or path.probe_context:
        plug_state = reported(c, plug)
        if plug_state is not True:
            if plug_state is False and plug in path.pending:
                _check_quiet_input(c, path, plug, data)
            if (
                plug_state is False
                and reported(c, gate) is False
                and not path.awaiting_feedback(c)
            ):
                paths.pop(key)
            # A booking can predate the ON command. Neither an OFF report
            # nor an unknown position authorizes another actuator command.
            return
        state = _owned_probe_report(c, path, plug)
        if state is None:
            # A neutral ON alone cannot acquire ownership after an unresolved
            # command. Even the unconditional input policy needs a proven edge.
            _discard_refresh_start(c, key, path, plug)
            paths.pop(key)
            return
        # A restart or withdrawn permission can precede normal ownership
        # bookkeeping. The exact linked publication can restore that claim.
        c._load_plug_owned[key] = True
        c._load_plug_owned_entities[key] = plug
        c._load_input_on_since[key] = state.last_changed
    stop = LoadAction(
        key,
        data,
        False,
        c._entity_is_on(plug),
        reason="grid storage stop",
        grid_permission=permitted,
        grid_probe_stop_allowed=(
            probe_stop_allowed if path.probe or path.probe_context else None
        ),
        soc_refresh_input_return=(
            soc_refresh_input_return if path.soc_refresh else None
        ),
        report_only_changes=True,
    )
    if path.soc_refresh and not input_off_allowed(c, key, command=stop):
        return
    await c._execute_load_switching([stop])
    if reported(c, gate or plug) is not False or path.awaiting_feedback(c):
        return
    if reported(c, plug) is not False:
        if path.soc_refresh:
            return
        feedback = data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY)
        if (
            not gate
            or feedback
            and reported(c, feedback) is not False
            or input_decision(c, key) == "pending_off"
        ):
            return
    paths.pop(key)


async def apply(
    c: BatteryManagerCoordinator,
    targets: dict[str, float],
    authorized: Callable[[str], bool],
    *,
    probe: bool = False,
    soc_refresh: bool = False,
) -> set[str]:
    """Renew the selected paths, then report every outstanding discharge lock."""
    control = c.grid_storage
    async with control.lock:
        groups: dict[str, dict[str, float]] = {}
        owners = _cascade_owners(c)
        for load_id, target in targets.items():
            if _eligible(c, load_id, target) and authorized(load_id):
                groups.setdefault(owners.get(load_id, load_id), {})[load_id] = target

        async def run(key: str) -> None:
            selected = groups.get(key, {})
            sub = c.entry.subentries.get(key)
            if sub is not None and sub.subentry_type == SUBENTRY_TYPE_CASCADE:
                await c.cascade_manager.async_grid_charge(
                    key,
                    selected,
                    lambda load_id: (
                        _eligible(c, load_id, selected[load_id]) and authorized(load_id)
                    ),
                    probe=probe,
                )
            else:
                await _single(
                    c,
                    key,
                    selected.get(key),
                    authorized,
                    probe=probe,
                    soc_refresh=soc_refresh,
                )

        await await_independent_stops(
            *(run(key) for key in control.paths.keys() | groups.keys())
        )
        return control.owned
