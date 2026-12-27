"""One-shot grid charging through the existing load and cascade actor owners."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_ASSUMED_STATE, ATTR_RESTORED
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CASCADE_MEMBER_IDS,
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
    INPUT_OFF_POLICY_KEEP,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
    UPDATE_INTERVAL_SECONDS,
)
from .elapsed_time import elapsed
from .load_actuation import (
    LoadAction,
    confirmed_load_actor_on,
    coordinate_cleanup_pending,
    input_decision,
)
from .load_safety import (
    POWER_MEASUREMENT_MAX_AGE_SECONDS,
    availability_reported,
    await_independent_stops,
    effective_start_power_w,
    load_sources_available,
)
from .source_health import soc_unit_valid

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


@dataclass
class GridPath:
    members: tuple[str, ...]
    actors: tuple[str, ...]
    input_was_on: bool
    stopping: bool = False
    wake_until: datetime | None = None
    running: bool = False
    pending: dict[str, str] = field(default_factory=dict)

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
                )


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
    sub = c.entry.subentries.get(load_id)
    entity = sub.data.get(CONF_LOAD_SOC_ENTITY) if sub else None
    if (
        not entity
        or load_id in c._load_soc_stale
        or not _fresh(c, entity, UPDATE_INTERVAL_SECONDS)
    ):
        return None
    if not soc_unit_valid(c.hass.states.get(entity)):
        return None
    value = c._read_float(entity)
    return value if value is not None and 0 <= value <= 100 else None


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
    state = c.hass.states.get(sub.data[CONF_LOAD_SOC_ENTITY])
    return state is None or (
        state.state in ("unknown", "unavailable")
        and soc_unit_valid(state)
        and not state.attributes.get(ATTR_ASSUMED_STATE)
        and not state.attributes.get(ATTR_RESTORED)
    )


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
    c: BatteryManagerCoordinator, owner: str, actor: str, permitted: Callable[[], bool]
) -> bool:
    """Journal the unresolved edge before the service can outlive HA."""
    path = c.grid_storage.paths[owner]
    before = c.hass.states.get(actor)
    stamp = before.last_reported if before else None
    path.pending[actor] = dt_util.utcnow().isoformat()
    try:
        await c.grid_charge.save()
    except BaseException:
        path.pending.pop(actor, None)
        raise
    if (
        not permitted()
        or reported(c, actor) is not False
        or c.hass.states.get(actor) is not before
        or before is None
        or before.last_reported != stamp
    ):
        path.pending.pop(actor, None)
        return False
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


def can_start(c: BatteryManagerCoordinator, key: str, target: float) -> bool:
    """Check readiness without booking actors or requiring a discharge lock."""
    if not _eligible(c, key, target):
        return False
    if owner := _cascade_owners(c).get(key):
        return c.cascade_manager.grid_ready(owner)
    return _single_can_start(c, key, c.entry.subentries[key].data)


async def _single(
    c: BatteryManagerCoordinator,
    key: str,
    target: float | None,
    authorized: Callable[[str], bool],
) -> None:
    paths = c.grid_storage.paths
    path = paths.get(key)
    sub = c.entry.subentries.get(key)
    data = dict(sub.data) if sub else {}
    plug = data.get(CONF_LOAD_CONTROL_SWITCH)
    gate = data.get(CONF_LOAD_CHARGE_ENABLE)
    actors = tuple(a for a in (plug, gate) if a)
    if path:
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
            and not path.pending
            and all(reported(c, actor) is False for actor in path.actors)
        ):
            paths.pop(key)
        return
    if path is None:
        if target is None or not _single_can_start(c, key, data):
            return
        path = GridPath((key,), actors, reported(c, plug) is True)
        if soc(c, key) is None:
            path.wake_until = dt_util.utcnow() + timedelta(
                seconds=data.get(CONF_LOAD_WAKE_TIMEOUT_S, 60)
            )
        await book(c, key, path)
        if reported(c, gate or plug) is not False:
            # The input or charging gate changed hands during persistence.
            paths.pop(key)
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
    if soc(c, key) is not None:
        path.wake_until = None
    waking = path.wake_until is not None
    generation = c._load_control_generation.get(key, 0)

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
                    path.wake_until is not None
                    and dt_util.utcnow() < path.wake_until
                    and reported(c, gate) is False
                )
                if waking
                else soc(c, key) is not None
                and (not gate or reported(c, gate) is not None)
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
                    )
                ]
            )
        if permitted():
            if reported(c, plug) is True and (
                waking or reported(c, gate or plug) is True
            ):
                path.running = not waking
                return
            # A failed start may still produce late feedback. Finish the order
            # without releasing its booked stop until the hardware is known.
            c.grid_storage.interrupted.add(key)
    path.stopping = True
    if (
        reported(c, gate or plug) is True
        and not confirmed_load_actor_on(c, key, gate or plug)
        and (state := c.hass.states.get(gate or plug)) is not None
        and state.context.user_id is not None
    ):
        return
    await c._execute_load_switching(
        [
            LoadAction(
                key,
                data,
                False,
                c._entity_is_on(plug),
                reason="grid storage stop",
                grid_permission=permitted,
                report_only_changes=True,
            )
        ]
    )
    if reported(c, gate or plug) is not False or path.awaiting_feedback(c):
        return
    if reported(c, plug) is not False:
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
                )
            else:
                await _single(c, key, selected.get(key), authorized)

        await await_independent_stops(
            *(run(key) for key in control.paths.keys() | groups.keys())
        )
        return control.owned
