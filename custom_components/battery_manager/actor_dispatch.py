"""Physical switch and number services with ownership, durable booking and command traces."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from homeassistant.core import Context
from homeassistant.exceptions import ServiceNotFound
from homeassistant.util import dt as dt_util

from .actor_ownership import (
    COLLISION_OWNER,
    SUPPLY_OWNER,
    actor_claims,
    command_allowed,
)
from .const import (
    CONF_DCDC_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_SUPPORT_DC24_SWITCH,
    SUBENTRY_TYPE_CASCADE,
)
from .coordinated_supply import reconcile_supply_feedback
from .load_actuation import (
    ActorRequest,
    current_soc_refresh_stop,
    input_off_allowed,
)
from .load_safety import (
    GridStopEvidence,
    record_grid_stop,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SwitchCommand:
    """One physical destination, owner and live dispatch guard."""

    entity_id: str
    turn_on: bool
    actor_owner: str | None
    context: Context | None
    grid_stop: GridStopEvidence | None
    may_dispatch: Callable[[], bool] | None


@dataclass(frozen=True, slots=True)
class _Booking:
    context: Context
    request: ActorRequest
    previous: ActorRequest | None
    retry_unmet: ActorRequest | None


def owned(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    turn_on: bool,
    actor_owner: str | None,
) -> bool:
    # F-CASCADE-STORAGE final physical boundary (live 2026-09-01): the
    # normal load-ID guards correctly exclude cascade members, yet the
    # live Root still received a generic OFF every ~10 s while the cascade
    # remained in waking_members.  Entity ownership is the invariant that
    # matters physically.  Re-resolve it immediately before every service
    # call, and require CascadeManager to present the owning cascade ID.
    # This also fail-closes support/calibration/stale detached paths if a
    # future refactor accidentally points them at a cascade actor.
    if any(
        coordinator.support_handed_over(key)
        and entity_id in coordinator.support_handover_binding(key)
        for key in coordinator._support_manual
    ):
        return False
    if entity_id in coordinator.released_load_actors():
        return False
    if (
        actor_owner
        and coordinator.cascade_manager.member_control_released(actor_owner)
        and turn_on
    ):
        return False
    claims = actor_claims(coordinator.raw_config, coordinator.entry.subentries)
    normalized_owner = (
        "cascade:" + actor_owner
        if actor_owner is not None
        and actor_owner in coordinator.entry.subentries
        and coordinator.entry.subentries[actor_owner].subentry_type
        == SUBENTRY_TYPE_CASCADE
        else actor_owner
    )
    if not command_allowed(claims, entity_id, turn_on, normalized_owner):
        _LOGGER.warning(
            "Blocked actor request for %s (owner=%s)", entity_id, actor_owner
        )
        return False
    reserved_by = coordinator.cascade_manager.actor_owner(entity_id)
    if (
        reserved_by is not None
        and actor_owner not in (reserved_by, COLLISION_OWNER)
        and not (
            actor_owner == SUPPLY_OWNER and SUPPLY_OWNER in claims.get(entity_id, ())
        )
    ):
        warning_key = (entity_id, actor_owner, turn_on)
        if warning_key not in coordinator._cascade_actor_block_warned:
            coordinator._cascade_actor_block_warned.add(warning_key)
            _LOGGER.warning(
                "Blocked non-owner switch request for cascade actor %s"
                " (owner=%s, caller=%s, requested=%s)",
                entity_id,
                reserved_by,
                actor_owner or "generic",
                "ON" if turn_on else "OFF",
            )
        else:
            _LOGGER.debug(
                "Repeated non-owner request remains blocked for cascade actor %s",
                entity_id,
            )
        return False
    if not turn_on and actor_owner and actor_owner.startswith("load:"):
        load_id = actor_owner.removeprefix("load:")
        sub = coordinator.entry.subentries.get(load_id)
        if sub is None:
            return False
        command = current_soc_refresh_stop(load_id, entity_id)
        if command is not None:
            # A changed configuration or replacement request can revoke
            # the exact input OFF authorized by this manual probe stop.
            request = coordinator._load_actor_requests.get(entity_id)
            return bool(
                request is not None
                and request.command is command
                and request.owner == actor_owner
                and not request.desired
                and request.sent
                and request.state == "pending"
                and request.action_generation
                == coordinator._load_action_generation.get(load_id, 0)
                and input_off_allowed(coordinator, load_id, command=command)
            )
        if sub.data.get(CONF_LOAD_CONTROL_SWITCH) == entity_id:
            if input_off_allowed(coordinator, load_id):
                return True
            binding = coordinator._load_power_calibration_binding
            if not (
                binding is not None
                and coordinator._load_power_calibration_restored == load_id
                and binding.load_id == load_id
                and binding.control_generation
                == coordinator._load_control_generation.get(load_id, 0)
                and binding.plug == entity_id
                and input_off_allowed(coordinator, load_id, calibration=binding)
            ):
                return False
    return True


async def _cancel_unsent_rail_booking(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    context_id: str,
    previous: ActorRequest | None,
    *,
    cancel_phase: bool = True,
) -> None:
    current = coordinator._supply_actor_requests.get(entity_id)
    if current is not None and current.context_id == context_id:
        if previous is not None:
            coordinator._supply_actor_requests[entity_id] = previous
        else:
            coordinator._supply_actor_requests.pop(entity_id, None)
        if cancel_phase:
            coordinator.source_phases.cancel_request(entity_id)
    # Confirm that the discarded context is absent from the durable state.
    # The Store's existing cancellation receipt is independent of direction.
    try:
        cancelled = await coordinator._store.async_cancel_rail_off(
            entity_id, context_id, coordinator._persistent_payload
        )
    except Exception:
        _LOGGER.exception("Could not cancel the pending 24 V command")
        cancelled = False
    if not cancelled:
        _LOGGER.error("24 V command cancellation is not durable for %s", entity_id)
        coordinator._save_persistent_state()


async def switch(
    coordinator: BatteryManagerCoordinator, command: SwitchCommand
) -> bool:
    """Only newly admitted commands proceed to the physical service."""
    entity_id, turn_on, actor_owner = (
        command.entity_id,
        command.turn_on,
        command.actor_owner,
    )
    context, grid_stop, may_dispatch = (
        command.context,
        command.grid_stop,
        command.may_dispatch,
    )
    if not coordinator._switch_entity_owned(entity_id, turn_on, actor_owner):
        return False
    service = "turn_on" if turn_on else "turn_off"
    service_domain = "homeassistant"
    supply_request = None
    previous = None
    retry_unmet = None
    rail_actor = (
        actor_owner == SUPPLY_OWNER
        and coordinator.rail_feedback.is_rail_actor(entity_id)
    )
    native_domain = entity_id.partition(".")[0]
    native_rail_off = (
        rail_actor
        and not turn_on
        and may_dispatch is not None
        and (
            coordinator.rail_feedback.binding(entity_id) is not None
            or coordinator.hass.services.has_service(native_domain, service)
        )
    )
    if native_rail_off:
        # The generic forwarder yields before the actual actor accepts OFF.
        service_domain = native_domain
    if actor_owner == SUPPLY_OWNER and (
        coordinator.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        or (
            rail_actor
            and coordinator.raw_config.get(CONF_DCDC_SWITCH)
            and coordinator.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
        )
    ):
        booking = await _book_supply(
            coordinator, command, native_rail_off, rail_actor, service_domain, service
        )
        if isinstance(booking, bool):
            return booking
        context, supply_request = booking.context, booking.request
        previous, retry_unmet = booking.previous, booking.retry_unmet
    recorder = getattr(coordinator, "operation_recorder", None)
    request = (
        recorder.event(
            "command_requested",
            {
                "entity_id": entity_id,
                "service": service,
                "owner": actor_owner,
                **recorder.command_context(),
            },
        )
        if recorder
        else None
    )
    if (
        grid_stop is not None
        and not turn_on
        and actor_owner is not None
        and actor_owner.startswith("load:")
    ):
        record_grid_stop(coordinator, grid_stop, actor_owner.removeprefix("load:"))
    try:
        await coordinator.hass.services.async_call(
            service_domain,
            service,
            {"entity_id": entity_id},
            blocking=True,
            context=context,
        )
    except Exception as err:
        _LOGGER.error("%s failed for %s: %s", service, entity_id, err)
        if supply_request is not None and supply_request.state in (
            "pending",
            "dispatching_on",
        ):
            if isinstance(err, ServiceNotFound) and not native_rail_off:
                # The service registry rejected the dispatch before a
                # relay could receive it. A later cycle may try again.
                if retry_unmet is not None and supply_request.context_id is not None:
                    await _cancel_unsent_rail_booking(
                        coordinator, entity_id, supply_request.context_id, retry_unmet
                    )
                elif previous is not None and (previous.knx_on_retried):
                    coordinator._supply_actor_requests[entity_id] = previous
                    coordinator._save_persistent_state()
                else:
                    coordinator._supply_actor_requests.pop(entity_id, None)
                if supply_request.context_id:
                    coordinator._unconfirmed_dcdc_off.discard(supply_request.context_id)
                coordinator.source_phases.cancel_request(entity_id)
            else:
                supply_request.state = "service_failed"
        if recorder:
            recorder.event(
                "command_result",
                {
                    "request": request,
                    "entity_id": entity_id,
                    "success": False,
                    "error": type(err).__name__,
                },
            )
        return False
    except asyncio.CancelledError:
        if supply_request is not None and supply_request.state in (
            "pending",
            "dispatching_on",
        ):
            supply_request.state = "service_failed"
        if recorder:
            recorder.event(
                "command_cancelled", {"request": request, "entity_id": entity_id}
            )
        raise
    if recorder:
        recorder.event(
            "command_result",
            {"request": request, "entity_id": entity_id, "success": True},
        )
    if supply_request is not None:
        if supply_request.state == "dispatching_on":
            supply_request.state = "pending"
        reconcile_supply_feedback(coordinator)
    return True


async def _book_supply(
    coordinator: BatteryManagerCoordinator,
    command: SwitchCommand,
    native_rail_off: bool,
    rail_actor: bool,
    service_domain: str,
    service: str,
) -> _Booking | bool:
    """Return a terminal verdict or the exact durable request ready to send."""
    entity_id, turn_on = command.entity_id, command.turn_on
    context, may_dispatch = command.context, command.may_dispatch
    if (
        not turn_on
        and entity_id == coordinator.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
        and coordinator._unconfirmed_dcdc_off
    ):
        reconcile_supply_feedback(
            coordinator, coordinator.raw_config.get(CONF_DCDC_SWITCH)
        )
        if coordinator._unconfirmed_dcdc_off:
            return False
    reconcile_supply_feedback(coordinator, entity_id)
    if (
        not turn_on
        and entity_id == coordinator.raw_config.get(CONF_DCDC_SWITCH)
        and coordinator._unconfirmed_dcdc_off
    ):
        return coordinator._entity_tristate(entity_id) is False
    if (
        turn_on
        and entity_id == coordinator.raw_config.get(CONF_DCDC_SWITCH)
        and coordinator._unconfirmed_dcdc_off
        and coordinator.rail_feedback.binding(entity_id)
    ):
        return False
    previous = coordinator._supply_actor_requests.get(entity_id)
    if (
        previous is not None
        and previous.knx_on_retried
        and not turn_on
        and may_dispatch is None
    ):
        return False
    retry_unmet = (
        previous if previous is not None and previous.state == "on_unmet" else None
    )
    if retry_unmet is not None:
        if not turn_on:
            # Current policy can use an observed OFF without a new
            # command that could later interrupt a handback.
            return coordinator._entity_tristate(entity_id) is False
        if not coordinator.rail_feedback.knx_dcdc_on_unmet(
            entity_id, retry_unmet.requested_at
        ):
            return False
    retry_dcdc_off = False
    if previous is not None and previous.state not in ("confirmed", "on_unmet"):
        # An accepted request can reach a relay after HA returns.
        # Never let one confirmation discharge two issued commands.
        if not (
            previous.state == "service_failed"
            and not previous.desired
            and not turn_on
            and entity_id == coordinator.raw_config.get(CONF_DCDC_SWITCH)
            and coordinator._reserve_grid_available() is True
            and not coordinator._unconfirmed_dcdc_off
            and not coordinator.rail_feedback.binding(entity_id)
        ):
            return previous.state == "pending" and previous.desired is turn_on
        # The verified grid-return path can retry a failed DC/DC OFF
        # with the PSU still supplying the rail. A later handover
        # still requires separate feedback for both attempts.
        coordinator._unconfirmed_dcdc_off.add(previous.context_id or "")
        retry_dcdc_off = True
    state = coordinator.hass.states.get(entity_id)
    if (
        state is not None
        and not state.attributes.get("assumed_state")
        and coordinator._entity_tristate(entity_id) is turn_on
    ):
        return True
    context = context or Context()
    if retry_dcdc_off:
        coordinator._unconfirmed_dcdc_off.add(context.id)
    supply_request = ActorRequest(
        turn_on,
        dt_util.now(),
        context_id=context.id,
        knx_on_retried=retry_unmet is not None
        or bool(previous and previous.knx_on_retried),
    )
    if not turn_on and not coordinator.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
        psu, _ = coordinator._source_binding("dc24")
        if entity_id == psu:
            supply_request.legacy_dc24_transfer = coordinator._legacy_dc24_transfer()
    if turn_on and coordinator.rail_feedback.is_coordinated_knx_dcdc(entity_id):
        supply_request.state = "dispatching_on"
    coordinator._supply_actor_requests[entity_id] = supply_request
    coordinator._save_persistent_state()
    if retry_unmet is not None:
        retry_binding = coordinator.rail_feedback.binding(entity_id)
        try:
            durable = await coordinator._store.async_book_knx_on_retry(
                entity_id, context.id, coordinator._persistent_payload
            )
        except asyncio.CancelledError:
            await _cancel_unsent_rail_booking(
                coordinator, entity_id, context.id, retry_unmet, cancel_phase=False
            )
            raise
        except Exception:
            _LOGGER.exception("Could not persist the repeated KNX ON")
            durable = False
        if (
            not durable
            or coordinator._actuation_shutdown
            or coordinator._supply_actor_requests.get(entity_id) is not supply_request
            or not coordinator._switch_entity_owned(
                entity_id, turn_on, command.actor_owner
            )
            or coordinator.rail_feedback.binding(entity_id) != retry_binding
            or not coordinator.rail_feedback.knx_dcdc_on_unmet(
                entity_id, retry_unmet.requested_at
            )
            or (may_dispatch is not None and not may_dispatch())
        ):
            await _cancel_unsent_rail_booking(
                coordinator, entity_id, context.id, retry_unmet, cancel_phase=False
            )
            return False
        supply_request.requested_at = dt_util.now()
    coordinator.source_phases.requested(entity_id, turn_on)
    if (
        not turn_on
        and rail_actor
        and coordinator.rail_feedback.binding(entity_id)
        and not await _book_rail_off(
            coordinator,
            command,
            supply_request,
            previous,
            context,
            native_rail_off,
            service_domain,
            service,
        )
    ):
        return False
    return _Booking(context, supply_request, previous, retry_unmet)


async def _book_rail_off(
    coordinator: BatteryManagerCoordinator,
    command: SwitchCommand,
    supply_request: ActorRequest,
    previous: ActorRequest | None,
    context: Context,
    native_rail_off: bool,
    service_domain: str,
    service: str,
) -> bool:
    entity_id, turn_on, actor_owner = (
        command.entity_id,
        command.turn_on,
        command.actor_owner,
    )
    may_dispatch = command.may_dispatch
    restore = previous if previous is not None and previous.knx_on_retried else None
    supply_request.state = "booked"
    # Book OFF durably before dispatch. Otherwise a hard restart
    # could reuse an ON report while the old OFF is still in transit.
    try:
        durable = await coordinator._store.async_book_rail_off(
            entity_id, context.id, coordinator._persistent_payload
        )
    except asyncio.CancelledError:
        await _cancel_unsent_rail_booking(coordinator, entity_id, context.id, restore)
        raise
    except Exception:
        _LOGGER.exception("Could not persist the pending 24 V OFF")
        durable = False
    report = (
        coordinator.rail_feedback.report(entity_id)
        if supply_request.knx_on_retried
        else None
    )
    can_send = not supply_request.knx_on_retried or (report is not None and report[0])
    if (
        not durable
        or not can_send
        or coordinator._actuation_shutdown
        or (
            native_rail_off
            and not coordinator.hass.services.has_service(service_domain, service)
        )
        or not coordinator._switch_entity_owned(entity_id, turn_on, actor_owner)
        or (may_dispatch is not None and not may_dispatch())
    ):
        await _cancel_unsent_rail_booking(coordinator, entity_id, context.id, restore)
        return False
    supply_request.state = "pending"
    supply_request.requested_at = dt_util.now()
    # A restored request never has this same-process ON witness.
    supply_request.sent = supply_request.knx_on_retried
    return True


async def set_number(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    value: float,
    *,
    actor_owner: str | None = None,
    context: Context | None = None,
) -> bool:
    """Write a setpoint only after rechecking its current owner."""
    if entity_id in coordinator.released_load_actors():
        return False
    if not command_allowed(
        actor_claims(coordinator.raw_config, coordinator.entry.subentries),
        entity_id,
        value != 0,
        actor_owner,
    ):
        _LOGGER.warning("Rejected conflicting setpoint command for %s", entity_id)
        return False
    recorder = getattr(coordinator, "operation_recorder", None)
    request = (
        recorder.event(
            "command_requested",
            {
                "entity_id": entity_id,
                "service": "set_value",
                "value": value,
                **recorder.command_context(),
            },
        )
        if recorder
        else None
    )
    try:
        await coordinator.hass.services.async_call(
            entity_id.partition(".")[0],
            "set_value",
            {"entity_id": entity_id, "value": value},
            blocking=True,
            context=context,
        )
    except Exception as err:
        _LOGGER.error("set_value failed for %s: %s", entity_id, err)
        if recorder:
            recorder.event(
                "command_result",
                {
                    "request": request,
                    "entity_id": entity_id,
                    "success": False,
                    "error": type(err).__name__,
                },
            )
        return False
    except asyncio.CancelledError:
        if recorder:
            recorder.event(
                "command_cancelled", {"request": request, "entity_id": entity_id}
            )
        raise
    if recorder:
        recorder.event(
            "command_result",
            {"request": request, "entity_id": entity_id, "success": True},
        )
    return True
