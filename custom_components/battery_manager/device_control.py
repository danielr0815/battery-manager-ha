"""Admission and acknowledgement for individually configured panel controls."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.core import (
    Event,
    EventStateChangedData,
    EventStateReportedData,
    callback,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util

from . import grid_settings
from .actor_ownership import LOAD_ACTOR_KEYS, actor_claims, blocked_load_ids
from .appliance_learning import appliance_source, confirmed_state, measurement
from .const import (
    ACTOR_MODE_EXCLUSIVE,
    ACTOR_MODES,
    CONF_APPLIANCE_DETECTION_ENTITY,
    CONF_APPLIANCE_OFF_THRESHOLD_W,
    CONF_APPLIANCE_POWER_THRESHOLD_W,
    CONF_APPLIANCE_PROGRAM_ENTITY,
    CONF_APPLIANCE_REMAINING_TIME_ENTITY,
    CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY,
    CONF_APPLIANCE_SUPPLY_SWITCH,
    CONF_APPLIANCE_TOTAL_TIME_ENTITY,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_GATE_ACTOR_MODE,
    CONF_LOAD_INPUT_ACTOR_MODE,
    CONF_LOAD_OUTPUT_ACTOR_MODE,
    CONF_LOAD_OUTPUT_SWITCH,
    DOMAIN,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from .grid_storage import reported

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import Any

    from homeassistant.auth.models import User
    from homeassistant.core import Context, State

    from .coordinator import BatteryManagerCoordinator
    from .panel_inventory import Device

_LOGGER = logging.getLogger(__name__)
FEEDBACK_TIMEOUT_S = 15
OUTPUT_SERVICE_TIMEOUT_S = 60
_BINARY_DOMAINS = {"switch", "input_boolean"}
_PROGRAM_DOMAINS = {"select", "input_select"}
_LOAD_ROLES = ("automation", "input", "output")
_PROGRAM_ROLE = "selected_program"
ROLES = (*_LOAD_ROLES, _PROGRAM_ROLE)
_IDLE_PHASES = {
    "off",
    "end",
    "finished",
    "power_off",
    "sleep",
    "standby",
    "ready",
    "inactive",
    "idle",
    "initial",
}
_ACTOR_MODE_KEYS = (
    CONF_LOAD_INPUT_ACTOR_MODE,
    CONF_LOAD_GATE_ACTOR_MODE,
    CONF_LOAD_OUTPUT_ACTOR_MODE,
)


class Rejected(Exception):
    """Stable panel error code without internal entity or service details."""


@dataclass(slots=True)
class PendingOutput:
    binding: str
    user_id: str
    registry_id: str
    value: str
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    finished: asyncio.Event = field(default_factory=asyncio.Event)
    service: asyncio.Task[None] | None = None
    request_finished: bool = False
    acknowledged: bool = False
    superseded: bool = False
    service_finished: bool = False


def owned_entity(
    c: BatteryManagerCoordinator, device: Device, role: str
) -> er.RegistryEntry | None:
    domain, key = device.roles[role]
    entry_id = c.entry.entry_id
    registry = er.async_get(c.hass)
    entity_id = registry.async_get_entity_id(domain, DOMAIN, f"{entry_id}_{key}")
    row = registry.async_get(entity_id) if entity_id else None
    if (
        row is None
        or row.disabled
        or row.config_entry_id != entry_id
        or row.config_subentry_id != (None if device.kind == "main" else device.id)
    ):
        return None
    return row


def physical_entity(
    c: BatteryManagerCoordinator, device: Device, role: str
) -> er.RegistryEntry | None:
    """Control stays on the loaded ID and immutable registry identity."""
    registry_id = device.registry_ids.get(role)
    row = er.async_get(c.hass).async_get(registry_id) if registry_id else None
    if row is None or row.disabled or row.entity_id != device.sources.get(role):
        return None
    registry_device = (
        dr.async_get(c.hass).async_get(row.device_id) if row.device_id else None
    )
    if registry_device is not None and registry_device.disabled:
        return None
    return row


def _target(
    c: BatteryManagerCoordinator, device: Device, role: str
) -> er.RegistryEntry | None:
    if role == "automation":
        return owned_entity(c, device, role)
    row = physical_entity(c, device, role)
    domains = _PROGRAM_DOMAINS if role == _PROGRAM_ROLE else _BINARY_DOMAINS
    if row is None or row.domain not in domains or row.platform == DOMAIN:
        return None
    return row


def _roles(device: Device) -> tuple[str, ...]:
    if device.kind in ("load", "storage"):
        return _LOAD_ROLES
    if device.kind == "appliance":
        return (_PROGRAM_ROLE,)
    return ()


def _can_control(user: User, entity_id: str) -> bool:
    return user.permissions.check_entity(
        entity_id, POLICY_READ
    ) and user.permissions.check_entity(entity_id, POLICY_CONTROL)


def _cascade_members(data: Mapping[str, Any]) -> tuple[str, ...]:
    return (
        *data.get(CONF_CASCADE_MEMBER_IDS, ()),
        data.get(CONF_CASCADE_TERMINAL_LOAD_ID, ""),
    )


def _cascade_reservation(
    c: BatteryManagerCoordinator, key: str, actors: set[str]
) -> tuple[str | None, str | None]:
    manager = c.cascade_manager
    ids = {
        cid
        for cid, sub in c.entry.subentries.items()
        if sub.subentry_type == SUBENTRY_TYPE_CASCADE
        and key in _cascade_members(sub.data)
    }
    owners = {owner for actor in actors if (owner := manager.actor_owner(actor))}
    if not ids and not owners:
        return None, None
    if len(ids) != 1 or owners.difference(ids):
        return None, "cascade_managed"
    cid = next(iter(ids))
    state = c._cascade_state.get(cid, {})
    if (
        state.get("enabled")
        or state.get("claims")
        and any(state["claims"].values())
        or state.get("phase", "idle") not in {"idle", "fault"}
        or state.get("fault")
        and not state.get("fault_safe_off_complete")
        or any(
            state.get(flag)
            for flag in (
                "restart_reconcile_pending",
                "restart_safe_off_pending",
                "terminal_test_cleanup_pending",
                "terminal_test_safety_pending",
                "terminal_handover_save_pending",
                "terminal_test_restore",
            )
        )
        or cid in manager._unconfirmed_disables
        or any(owner == cid for owner, _ in manager._actor_starts)
        or manager._topology(cid) is None
    ):
        return None, "cascade_managed"
    if (lock := manager._locks.get(cid)) is not None and lock.locked():
        return None, "busy"
    return cid, None


def _shared_load(
    c: BatteryManagerCoordinator,
    key: str,
    data: Mapping[str, Any],
    actors: list[str],
) -> bool:
    claims = actor_claims(c.raw_config, c.entry.subentries)
    if (
        len(actors) != len(set(actors))
        or any(
            data.get(mode, ACTOR_MODE_EXCLUSIVE) not in ACTOR_MODES
            for mode in _ACTOR_MODE_KEYS
        )
        or key in blocked_load_ids(claims, c.entry.subentries)
        or c.raw_config.get(grid_settings.SWITCH) in actors
        or any(
            actor in c.support_handover_binding(rail)
            for rail in c._support_manual
            for actor in actors
        )
        or any(
            actor in released
            for owner, released in c._load_released_actors.items()
            if owner != key
            for actor in actors
        )
    ):
        return True
    # Actor claims coalesce all members under one cascade owner. Disambiguate
    # same-chain duplicates, including terminal loads and appliance supply.
    for owner, sub in c.entry.subentries.items():
        if owner == key:
            continue
        keys = (
            LOAD_ACTOR_KEYS
            if sub.subentry_type == SUBENTRY_TYPE_LOAD
            else (CONF_APPLIANCE_SUPPLY_SWITCH,)
        )
        if any(sub.data.get(name) in actors for name in keys):
            return True
    return False


def _grid_busy(
    c: BatteryManagerCoordinator, key: str, cascade_id: str | None, actors: list[str]
) -> bool:
    grid = c.grid_charge
    affected = {key}
    if cascade_id is not None:
        affected.add(cascade_id)
        affected.update(_cascade_members(c.entry.subentries[cascade_id].data))
    return (
        any(
            affected.intersection(path.members)
            or path_key in affected
            or any(actor in path.actors for actor in actors)
            for path_key, path in c.grid_storage.paths.items()
        )
        or grid._soc_refresh is not None
        and grid._soc_refresh[0] in affected
        or any(
            candidate in grid.orders
            or candidate in grid._starting
            or grid.view.get(candidate, {}).get("status") in {"starting", "charging"}
            for candidate in affected
        )
    )


@dataclass(frozen=True, slots=True)
class Admission:
    blocked: str | None
    cascade_id: str | None = None


def _load_admission(
    c: BatteryManagerCoordinator,
    device: Device,
    role: str,
    user: User,
    value: str | None,
) -> Admission:
    key = device.id
    data = c.entry.subentries[key].data
    actors = [actor for name in LOAD_ACTOR_KEYS if (actor := data.get(name))]
    cascade_id, blocked = _cascade_reservation(c, key, set(actors))
    if blocked:
        return Admission(blocked)
    if _shared_load(c, key, data, actors):
        return Admission("shared_binding")
    if _grid_busy(c, key, cascade_id, actors):
        return Admission("grid_charging")
    if (
        not c._control_ready
        or c.load_device_disabled(key)
        or key in c._load_device_reenable_pending
    ):
        return Admission("not_available")
    if (
        key in c._load_safety_tasks
        and not c._load_safety_tasks[key].done()
        or key in (c._load_power_calibration_id, c._load_power_calibration_restored)
        or key in c._load_power_calibration_release
        or any(
            (request := c._load_actor_requests.get(actor)) is not None
            and request.state == "pending"
            for actor in actors
        )
    ):
        return Admission("busy")
    if role == "automation":
        if value == "on" and key in c._unconfirmed_releases:
            return Admission("automation_required")
        return Admission(None, cascade_id)
    automation = owned_entity(c, device, "automation")
    if (
        automation is None
        or not user.permissions.check_entity(automation.entity_id, POLICY_READ)
        or reported(c, automation.entity_id) is None
    ):
        return Admission("automation_required")
    if (
        c._load_bm_enabled.get(key) is not False
        or reported(c, automation.entity_id) is not False
        or key in c._unconfirmed_releases
        or device.sources[role] not in c._load_released_actors.get(key, ())
    ):
        return Admission("manual_required")
    return Admission(None, cascade_id)


def _appliance_idle(
    c: BatteryManagerCoordinator, device: Device, user: User, data: Mapping[str, Any]
) -> bool:
    for role, config_key in (
        ("detection", CONF_APPLIANCE_DETECTION_ENTITY),
        ("supply_switch", CONF_APPLIANCE_SUPPLY_SWITCH),
    ):
        if role == "supply_switch" and not data.get(config_key):
            continue
        entity_id = device.sources.get(role)
        if (
            entity_id is None
            or not user.permissions.check_entity(entity_id, POLICY_READ)
            or role in device.registry_ids
            and physical_entity(c, device, role) is None
            or role == "supply_switch"
            and reported(c, entity_id) is not True
        ):
            return False
    if device.id in c._appliance_started:
        return False
    detection = appliance_source(c.hass, data, CONF_APPLIANCE_DETECTION_ENTITY)
    state = confirmed_state(detection)
    if (
        detection is None
        or state is None
        or detection.attributes.get("device_class") in ("duration", "timestamp")
        or detection.entity_id
        in (
            data.get(CONF_APPLIANCE_REMAINING_TIME_ENTITY),
            data.get(CONF_APPLIANCE_TOTAL_TIME_ENTITY),
            data.get(CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY),
        )
    ):
        return False
    if state.lower() in _IDLE_PHASES:
        return True
    power = measurement(detection, "power", now=dt_util.utcnow())
    return power is not None and (power == 0 or power < _idle_watts(data))


def _idle_watts(data: Mapping[str, Any]) -> float:
    on = float(data.get(CONF_APPLIANCE_POWER_THRESHOLD_W, 10.0))
    off = float(data.get(CONF_APPLIANCE_OFF_THRESHOLD_W, on))
    return min(on, off)


def _admission(
    c: BatteryManagerCoordinator,
    device: Device,
    role: str,
    user: User,
    value: str | None = None,
    *,
    confirmed: bool = False,
) -> Admission:
    sub = c.entry.subentries.get(device.id)
    if sub is None or device.control_config != sub.data:
        return Admission("not_available")
    if device.id in c._device_control_pending:
        return Admission("busy")
    entity_id = _target(c, device, role)
    assert entity_id is not None
    state = c.hass.states.get(entity_id.entity_id)
    if role == _PROGRAM_ROLE:
        if confirmed_state(state) is None:
            return Admission("not_available")
        if not _appliance_idle(c, device, user, sub.data):
            return Admission("appliance_not_idle")
        if any(
            other.data.get(CONF_APPLIANCE_PROGRAM_ENTITY) == entity_id.entity_id
            or (
                other_key != device.id
                and other.data.get(CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY)
                == entity_id.entity_id
            )
            for other_key, other in c.entry.subentries.items()
        ):
            return Admission("shared_binding")
        options = state.attributes.get("options") if state is not None else None
        if not isinstance(options, (list, tuple)) or not options:
            return Admission("not_available")
        return Admission(
            "invalid_option" if value is not None and value not in options else None
        )
    if value is not None and value not in ("on", "off"):
        return Admission("invalid_option")
    allowed = _load_admission(c, device, role, user, value)
    if allowed.blocked:
        return allowed
    if role == "automation":
        if reported(c, entity_id.entity_id) is None:
            return Admission("not_available")
        return allowed
    if reported(c, entity_id.entity_id) is None:
        return Admission("not_available")
    if role == "input" and value == "off" and sub.data.get(CONF_LOAD_OUTPUT_SWITCH):
        ac_on = _output_position(c, device, user)
        if ac_on is None:
            return Admission("output_unknown")
        if ac_on and not confirmed:
            return Admission("confirmation_required")
    return allowed


def _output_position(
    c: BatteryManagerCoordinator, device: Device, user: User
) -> bool | None:
    output = physical_entity(c, device, "output")
    if output is None or not user.permissions.check_entity(
        output.entity_id, POLICY_READ
    ):
        return None
    return reported(c, output.entity_id)


def _retry_release(
    c: BatteryManagerCoordinator, device: Device, entity_id: str
) -> bool:
    return (
        device.id in c._unconfirmed_full_releases
        and c._load_bm_enabled.get(device.id) is False
        and reported(c, entity_id) is False
    )


def _can_reverse_output(
    c: BatteryManagerCoordinator,
    device: Device,
    row: er.RegistryEntry,
    user: User,
    previous: PendingOutput,
) -> bool:
    return (
        not previous.superseded
        and previous.binding == device.control_binding
        and previous.user_id == user.id
        and previous.registry_id == row.id
        and (
            not previous.request_finished
            or previous.acknowledged
            and confirmed_state(c.hass.states.get(row.entity_id)) == previous.value
        )
    )


def capabilities(
    c: BatteryManagerCoordinator, device: Device, user: User
) -> dict[str, dict[str, str | bool | float | None]]:
    result: dict[str, dict[str, str | bool | float | None]] = {}
    for role in _roles(device):
        if (row := _target(c, device, role)) and _can_control(user, row.entity_id):
            blocked = _admission(c, device, role, user).blocked
            capability = result[role] = {"blocked": blocked}
            if (
                role == "output"
                and blocked == "busy"
                and (previous := c._device_control_outputs.get(device.id)) is not None
                and previous.acknowledged
                and previous.service is not None
                and not previous.service.done()
                and _can_reverse_output(c, device, row, user, previous)
            ):
                capability["reverse_value"] = "off" if previous.value == "on" else "on"
            if (
                role == "automation"
                and blocked is None
                and _retry_release(c, device, row.entity_id)
            ):
                capability["retry_release"] = True
            if (
                role == _PROGRAM_ROLE
                and device.control_config is not None
                and (detection := device.sources.get("detection"))
                and user.permissions.check_entity(detection, POLICY_READ)
            ):
                capability["idle_watts"] = _idle_watts(device.control_config)
            if (
                role == "input"
                and blocked is None
                and device.control_config is not None
                and device.control_config.get(CONF_LOAD_OUTPUT_SWITCH)
                and _output_position(c, device, user) is None
            ):
                capability["off_blocked"] = "output_unknown"
    return result


async def _dispatch(
    c: BatteryManagerCoordinator,
    device: Device,
    row: er.RegistryEntry,
    role: str,
    value: str,
    context: Context,
) -> None:
    entity_id = row.entity_id
    hass = c.hass

    def position() -> str | None:
        return confirmed_state(hass.states.get(entity_id))

    if position() == value and not (
        role == "automation" and _retry_release(c, device, entity_id)
    ):
        return

    changed = asyncio.Event()

    @callback
    def feedback(event: Event[EventStateChangedData]) -> None:
        if confirmed_state(event.data["new_state"]) == value:
            changed.set()

    unsubscribe = async_track_state_change_event(hass, entity_id, feedback)
    try:
        try:
            async with asyncio.timeout(FEEDBACK_TIMEOUT_S):
                service_data = {"entity_id": entity_id}
                if role == _PROGRAM_ROLE:
                    service = "select_option"
                    service_data["option"] = value
                else:
                    service = "turn_on" if value == "on" else "turn_off"
                await hass.services.async_call(
                    row.domain, service, service_data, blocking=True, context=context
                )
                while position() != value:
                    changed.clear()
                    await changed.wait()
        except TimeoutError:
            raise Rejected("feedback_timeout") from None
        except Exception:
            _LOGGER.debug(
                "Panel device control service failed for %s", entity_id, exc_info=True
            )
            raise Rejected("service_failed") from None
    finally:
        unsubscribe()


async def _dispatch_output(
    c: BatteryManagerCoordinator,
    row: er.RegistryEntry,
    value: str,
    context: Context,
    output: PendingOutput,
    validate: Callable[[User | None], None],
    complete: Callable[[], None],
    *,
    force: bool,
) -> str:
    hass = c.hass
    entity_id = row.entity_id
    if not force and confirmed_state(hass.states.get(entity_id)) == value:
        validate(await hass.auth.async_get_user(output.user_id))
        state = hass.states.get(entity_id)
        if state is not None and confirmed_state(state) == value:
            return state.last_reported.isoformat()

    started = False
    latest: State | None = None

    @callback
    def feedback(
        event: Event[EventStateChangedData] | Event[EventStateReportedData],
    ) -> None:
        nonlocal latest
        if started:
            latest = event.data["new_state"]
            output.changed.set()

    async def call_service() -> None:
        nonlocal started
        async with asyncio.timeout(OUTPUT_SERVICE_TIMEOUT_S) as deadline:
            # A report queued before the actual call cannot acknowledge it.
            started = True
            await hass.services.async_call(
                row.domain,
                "turn_on" if value == "on" else "turn_off",
                {"entity_id": entity_id},
                blocking=True,
                context=context,
            )
        if deadline.expired():
            raise TimeoutError
        task = asyncio.current_task()
        assert task is not None
        output.service_finished = task.cancelling() == 0

    @callback
    def service_done(task: asyncio.Task[None]) -> None:
        error = None if task.cancelled() else task.exception()
        if error is not None:
            _LOGGER.log(
                logging.WARNING if output.request_finished else logging.DEBUG,
                "Panel AC output service failed for %s",
                entity_id,
                exc_info=error,
            )
        output.changed.set()
        complete()

    def matching_report() -> State | None:
        if output.superseded:
            raise Rejected("superseded")
        if service.done() and not output.service_finished:
            raise Rejected("service_failed")
        # A once-matching report may already have been replaced or removed.
        if latest is hass.states.get(entity_id) and confirmed_state(latest) == value:
            return latest
        return None

    unsubscribe = async_track_state_change_event(hass, entity_id, feedback)
    unsubscribe_reports = async_track_state_report_event(hass, entity_id, feedback)
    try:
        async with asyncio.timeout(FEEDBACK_TIMEOUT_S):
            service = output.service = c.entry.async_create_background_task(
                hass, call_service(), "panel AC output"
            )
            service.add_done_callback(service_done)
            while True:
                if matching_report() is not None:
                    current_user = await hass.auth.async_get_user(output.user_id)
                    if (state := matching_report()) is not None:
                        validate(current_user)
                        return state.last_reported.isoformat()
                output.changed.clear()
                await output.changed.wait()
    except TimeoutError:
        raise Rejected("feedback_timeout") from None
    finally:
        unsubscribe_reports()
        unsubscribe()


def _authorized_target(
    c: BatteryManagerCoordinator,
    device: Device,
    role: str,
    user: User,
) -> er.RegistryEntry:
    if not user.is_active or not any(
        (row := owned_entity(c, device, key))
        and user.permissions.check_entity(row.entity_id, POLICY_READ)
        for key in device.roles
    ):
        raise Rejected("unauthorized")
    if role not in _roles(device) or (row := _target(c, device, role)) is None:
        raise Rejected("not_available")
    if not _can_control(user, row.entity_id):
        raise Rejected("unauthorized")
    return row


def _release(c: BatteryManagerCoordinator, key: str) -> None:
    c._device_control_outputs.pop(key, None)
    c._device_control_pending.discard(key)
    c._device_control_physical.discard(key)


async def execute(
    c: BatteryManagerCoordinator,
    device: Device,
    role: str,
    value: str,
    confirmed: bool,
    user: User,
    context: Context,
    still_loaded: Callable[[], bool],
    on_finished: Callable[[], None],
) -> str | None:
    key = device.id
    if not still_loaded():
        raise Rejected("not_loaded")
    row = _authorized_target(c, device, role, user)
    previous = c._device_control_outputs.get(key)
    replace = (
        role == "output"
        and previous is not None
        and value in ("on", "off")
        and previous.value != value
        and _can_reverse_output(c, device, row, user, previous)
    )
    if replace:
        assert previous is not None
        previous.superseded = True
        previous.changed.set()
        try:
            await previous.finished.wait()
            current_user = await c.hass.auth.async_get_user(user.id)
        finally:
            if previous.finished.is_set():
                _release(c, key)
                on_finished()
            else:
                previous.superseded = False
        if not still_loaded():
            raise Rejected("not_loaded")
        if current_user is None:
            raise Rejected("unauthorized")
        user = current_user
        current_row = _authorized_target(c, device, role, user)
        if current_row.id != row.id or current_row.entity_id != row.entity_id:
            raise Rejected("not_available")
        # A timed-out service handler may still finish outside this task, for
        # example in HA's executor. Its replacement must not race that write.
        if not previous.service_finished:
            raise Rejected("service_failed")
        row = current_row

    admission = _admission(c, device, role, user, value, confirmed=confirmed)
    if admission.blocked:
        raise Rejected(admission.blocked)

    physical = role in ("input", "output")
    lock = None
    if physical and admission.cascade_id is not None:
        lock = c.cascade_manager._locks.setdefault(admission.cascade_id, asyncio.Lock())
        # A previous holder may already have woken a queued cascade operation.
        # If acquisition would suspend, leave that operation its turn.
        try:
            async with asyncio.timeout(0):
                await lock.acquire()
        except TimeoutError:
            raise Rejected("busy") from None

    output = (
        PendingOutput(device.control_binding, user.id, row.id, value)
        if role == "output"
        else None
    )
    c._device_control_pending.add(key)
    if output is not None:
        c._device_control_outputs[key] = output
    if physical:
        c._device_control_physical.add(key)

    def complete_output() -> None:
        assert output is not None
        # The request and the service can each finish first. A queued reversal
        # retains the device guard through reauthorization and fresh admission.
        if (
            output.finished.is_set()
            or not output.request_finished
            or output.service is not None
            and not output.service.done()
        ):
            return
        if lock is not None:
            lock.release()
        output.finished.set()
        if not output.superseded:
            _release(c, key)
            on_finished()

    def check_completion() -> None:
        if not still_loaded():
            raise Rejected("not_loaded")
        if output is not None and output.superseded:
            raise Rejected("superseded")
        sub = c.entry.subentries.get(key)
        if (
            sub is None
            or sub.data != device.control_config
            or _target(c, device, role) != row
        ):
            raise Rejected("not_available")

    def validate_output(current_user: User | None) -> None:
        check_completion()
        if current_user is None:
            raise Rejected("unauthorized")
        _authorized_target(c, device, role, current_user)

    try:
        if not still_loaded():
            raise Rejected("not_loaded")
        try:
            if output is not None:
                report = await _dispatch_output(
                    c,
                    row,
                    value,
                    context,
                    output,
                    validate_output,
                    complete_output,
                    force=replace,
                )
                output.acknowledged = True
                return report
            await _dispatch(c, device, row, role, value, context)
        except Rejected:
            if not still_loaded():
                raise Rejected("not_loaded") from None
            if output is not None and output.superseded:
                raise Rejected("superseded") from None
            raise
        check_completion()
        if not user.is_active or not _can_control(user, row.entity_id):
            raise Rejected("unauthorized")
        return None
    finally:
        if output is not None:
            output.request_finished = True
            complete_output()
        else:
            if lock is not None:
                lock.release()
            _release(c, key)
            on_finished()
