"""Durable export bookings, unit-safe dispatch and attributable feedback."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.core import (
    Context,
    State,
)
from homeassistant.util import dt as dt_util

from .actor_ownership import (
    actor_claims,
    command_allowed,
)
from .const import (
    CONF_FEEDIN_SETPOINT_ENTITY,
    FEEDIN_SETPOINT_EXPORT_SIGN,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass
class FeedInWrite:
    entity_id: str
    power_w: float
    context_id: str
    watts_per_unit: float | None = None


@dataclass
class FeedInStop:
    entity_id: str
    reason: str
    needs_zero_report: bool = False


def _discard_unsent(coordinator: BatteryManagerCoordinator, context_id: str) -> None:
    coordinator._feedin_open_exports.pop(context_id, None)
    coordinator._feedin_export_history.pop(context_id, None)
    coordinator._feedin_revoked_exports.pop(context_id, None)
    coordinator._save_persistent_state()


async def _book(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    watts: float,
    authorized: Callable[[], bool] | None,
) -> tuple[Context, FeedInWrite] | None:
    factor = coordinator._feedin_setpoint_factor(coordinator.hass.states.get(entity_id))
    while factor is not None:
        context = Context()
        request = FeedInWrite(entity_id, watts, context.id, factor)
        coordinator._feedin_booked_context = context.id
        coordinator._feedin_open_exports[context.id] = request
        coordinator._feedin_export_history[context.id] = request
        try:
            coordinator._feedin_booking_generation += 1
            durable = await coordinator._feedin_booking_store.async_book_feedin(
                context.id, coordinator._persistent_feedin_state
            )
        except asyncio.CancelledError:
            _discard_unsent(coordinator, context.id)
            raise
        if (
            not durable
            or coordinator._actuation_shutdown
            or entity_id in coordinator.released_load_actors()
            or not command_allowed(
                actor_claims(coordinator.raw_config, coordinator.entry.subentries),
                entity_id,
                True,
                "feedin",
            )
            or coordinator._feedin_manual_owns(entity_id)
            or coordinator._feedin_import_protected(
                coordinator._feedin_actual_power_w(
                    coordinator.hass.states.get(entity_id)
                )
            )
            or coordinator._pending_feedin_stops()
            or (authorized is not None and not authorized())
        ):
            _discard_unsent(coordinator, context.id)
            return None
        current_factor = coordinator._feedin_setpoint_factor(
            coordinator.hass.states.get(entity_id)
        )
        if current_factor == factor:
            return context, request
        _discard_unsent(coordinator, context.id)
        factor = current_factor
    return None


async def write(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    desired_w: float,
    reason: str,
    *,
    positive_authorized: Callable[[], bool] | None = None,
) -> bool:
    """True only for an attributable acknowledgement in the original unit."""
    # A service may publish before async_create_background_task returns.
    # Task identity alone cannot distinguish that own write.
    if (
        entity_id in coordinator.released_load_actors()
        or coordinator._feedin_import_protected(
            coordinator._feedin_actual_power_w(coordinator.hass.states.get(entity_id))
        )
        or not command_allowed(
            actor_claims(coordinator.raw_config, coordinator.entry.subentries),
            entity_id,
            desired_w > 0.0,
            "feedin",
        )
    ):
        return False
    context = Context()
    signed_watts = round(FEEDIN_SETPOINT_EXPORT_SIGN * desired_w, 1)
    coordinator._feedin_write_pending = True
    try:
        if desired_w > 0.0:
            booked = await _book(
                coordinator, entity_id, abs(signed_watts), positive_authorized
            )
            if booked is None:
                return False
            context, request = booked
            factor = request.watts_per_unit or 1.0
            coordinator._feedin_last_export = request
            coordinator._feedin_owned_entity = entity_id
            coordinator._feedin_booked_context = None
        else:
            factor = 1.0  # Zero is invariant across all supported units.
            coordinator._feedin_zero_contexts[entity_id] = context.id
            coordinator._feedin_zero_history.add(context.id)
        before = coordinator.hass.states.get(entity_id)
        reported_before = before.last_reported if before is not None else None
        try:
            written = await coordinator._set_number_value(
                entity_id,
                signed_watts / factor,
                actor_owner="feedin",
                context=context,
            )
        except asyncio.CancelledError:
            if desired_w > 0.0:
                coordinator._latch_feedin_stop(entity_id, "export service interrupted")
            raise
    finally:
        coordinator._feedin_write_pending = False
        coordinator._feedin_booked_context = None
    return _settle_write(
        coordinator,
        entity_id,
        desired_w,
        reason,
        context,
        factor,
        signed_watts,
        before,
        reported_before,
        written,
    )


def _settle_write(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    desired_w: float,
    reason: str,
    context: Context,
    factor: float,
    signed_watts: float,
    before: State | None,
    reported_before: datetime | None,
    written: bool,
) -> bool:
    state = coordinator.hass.states.get(entity_id)
    reported_factor = coordinator._feedin_setpoint_factor(state)
    unit_changed = desired_w > 0.0 and reported_factor != factor
    if unit_changed:
        coordinator._latch_feedin_stop(
            entity_id, "feed-in setpoint unit changed after dispatch"
        )
    actual = coordinator._feedin_actual_power_w(state)
    own_context = state is not None and context.id in (
        state.context.id,
        state.context.parent_id,
    )
    unambiguous_report = (
        state is not None
        and state.context.user_id is None
        and not _known_context(coordinator, state.context)
        and (state is not before or state.last_reported != reported_before)
        and not _revoked_matches(coordinator, entity_id, desired_w, context.id)
    )
    confirmed = (
        (own_context or unambiguous_report)
        and actual is not None
        and abs(actual - desired_w) <= 0.5
    )
    if (
        desired_w > 0.0
        and not confirmed
        and actual is not None
        and abs(actual - desired_w) <= 0.5
        and _revoked_matches(coordinator, entity_id, desired_w, context.id)
    ):
        coordinator._latch_feedin_stop(entity_id, "obsolete export order unclear")
    unit_changed_acknowledged = (
        unit_changed
        and own_context
        and reported_factor is not None
        and actual is not None
        and abs(actual - abs(signed_watts) / factor * reported_factor) <= 0.5
    )
    if desired_w > 0.0 and (confirmed or unit_changed_acknowledged):
        coordinator._feedin_open_exports.pop(context.id, None)
        if state is not None:
            coordinator._feedin_confirmed_export = state, state.last_reported
    if (
        desired_w <= 0.0
        and (stop := coordinator._feedin_stops.get(entity_id)) is not None
    ):
        stop.needs_zero_report = (
            not confirmed or coordinator._feedin_entity_export_open(entity_id)
        )
    if not written and not confirmed:
        if desired_w > 0.0:
            coordinator._latch_feedin_stop(
                entity_id, "unconfirmed export service failure"
            )
        return False
    if coordinator.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY) == entity_id and (
        desired_w > 0.0 or confirmed
    ):
        coordinator._feedin_prev_written_w = coordinator._feedin_last_written_w
        coordinator._feedin_last_written_w = desired_w
        coordinator._feedin_last_write_at = dt_util.now()
    _LOGGER.info("Feed-in setpoint -> %.0f W (%s)", desired_w, reason)
    coordinator._save_persistent_state()
    return confirmed and not unit_changed


def _known_context(coordinator: BatteryManagerCoordinator, context: Context) -> bool:
    return any(
        key is not None
        and (
            key in coordinator._feedin_export_history
            or key in coordinator._feedin_zero_history
        )
        for key in (context.id, context.parent_id)
    )


def _revoked_matches(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    power_w: float,
    exclude_context: str,
) -> bool:
    return any(
        write.entity_id == entity_id
        and write.context_id != exclude_context
        and abs(write.power_w - power_w) <= 0.5
        for write in coordinator._feedin_revoked_exports.values()
    )


def visible_revoked_export(
    coordinator: BatteryManagerCoordinator, entity_id: str
) -> bool:
    """Prove the current value is a revoked export before overriding import ownership."""
    state = coordinator.hass.states.get(entity_id)
    if state is None or state.context.user_id is not None:
        return False
    actual = coordinator._feedin_actual_power_w(state)
    if actual is None or actual <= 0.0:
        return False
    return any(
        key is not None
        and (write := coordinator._feedin_revoked_exports.get(key)) is not None
        and write.entity_id == entity_id
        and abs(write.power_w - actual) <= 0.5
        for key in (state.context.id, state.context.parent_id)
    )


def revoke_on_unit_change(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    state: State | None,
    actual: float,
    previous: State | None = None,
) -> bool:
    factor = coordinator._feedin_setpoint_factor(state)
    if (
        state is None
        or factor is None
        or actual <= 0.0
        or coordinator._feedin_manual_owns(entity_id)
    ):
        return False
    context = state.context
    command = coordinator._feedin_export_history.get(context.id) or (
        coordinator._feedin_export_history.get(context.parent_id)
        if context.parent_id is not None
        else None
    )
    raw = coordinator._read_float(entity_id)
    previous_raw = None
    if previous is not None:
        with contextlib.suppress(ValueError):
            previous_raw = float(previous.state)
    unit_only = (
        previous is not None
        and raw is not None
        and previous_raw == raw
        and coordinator._feedin_setpoint_factor(previous) != factor
    )
    if command is None and (
        entity_id != coordinator._feedin_owned_entity
        or (context.user_id is not None and not unit_only)
    ):
        return False
    write = command or coordinator._feedin_last_export
    if (
        write is None
        or write.entity_id != entity_id
        or write.watts_per_unit is None
        or write.watts_per_unit == factor
        or raw is None
        or (
            not math.isclose(abs(raw), write.power_w / write.watts_per_unit)
            and not math.isclose(abs(raw), write.power_w / factor)
        )
    ):
        return False
    # A current echo with its command context proves ordering even if it
    # interpreted the raw value using a different unit. A contextless
    # echo still requires the normal independent zero/order evidence.
    if command is not None:
        coordinator._feedin_open_exports.pop(command.context_id, None)
    coordinator._latch_feedin_stop(
        entity_id, "feed-in setpoint unit changed after dispatch"
    )
    coordinator._feedin_stops[entity_id].needs_zero_report = True
    coordinator._save_persistent_state()
    coordinator._queue_feedin_stop()
    return True


def observe(
    coordinator: BatteryManagerCoordinator,
    entity_id: str,
    state: State | None,
    previous: State | None = None,
) -> None:
    """Apply only current, attributable setpoint feedback to the stop."""
    if state is not coordinator.hass.states.get(entity_id):
        return  # A newer report already replaced this queued event.
    setpoint = coordinator.grid_charge.setpoint
    direct = setpoint.observe(entity_id, state, previous)
    stop = coordinator._feedin_stops.get(entity_id)
    configured = entity_id == coordinator.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY)
    watched = (
        configured
        or (stop is not None and stop.entity_id == entity_id)
        or any(
            w.entity_id == entity_id
            for w in coordinator._feedin_revoked_exports.values()
        )
    )
    if not watched:
        return
    actual = coordinator._feedin_actual_power_w(state)
    if state is None or actual is None:
        return
    if revoke_on_unit_change(coordinator, entity_id, state, actual, previous):
        return
    context = state.context
    if direct and configured:
        # A newer direct edit replaces an earlier override at this binding.
        if coordinator._feedin_manual_entity in (None, entity_id):
            coordinator._feedin_manual_until = None
            coordinator._feedin_manual_entity = None
        coordinator._feedin_other_manual.pop(entity_id, None)
        if not setpoint.manual_owns(entity_id):
            coordinator._feedin_adopted = True
            coordinator._feedin_last_written_w = actual
            coordinator._feedin_last_write_at = None
            if actual < 0.0 and (
                coordinator._feedin_owned_entity == entity_id
                or coordinator._feedin_entity_export_open(entity_id)
            ):
                # Preserve the new import target and retain evidence of any
                # export that could still report after this operator edit.
                coordinator._latch_feedin_stop(entity_id, "operator import setpoint")
        coordinator._save_persistent_state()
    idle_baseline = (
        configured
        and not coordinator.grid_charge.control.owns_import
        and coordinator._feedin_matches_baseline(actual)
    )
    if (
        not direct
        and context.user_id is not None
        and not idle_baseline
        and not coordinator._feedin_manual_owns(entity_id)
    ):
        now = dt_util.now()
        if configured:
            coordinator._feedin_enter_manual(
                now, f"setpoint externally set to {actual:.0f} W"
            )
        else:
            coordinator._feedin_other_manual[entity_id] = now.date() + timedelta(days=1)
            coordinator._save_persistent_state()
        return
    if (
        coordinator._feedin_startup_recovery
        and entity_id == coordinator._feedin_owned_entity
    ):
        coordinator._recover_feedin_startup_binding(dt_util.now())
    old = coordinator._feedin_revoked_exports.get(context.id) or (
        coordinator._feedin_revoked_exports.get(context.parent_id)
        if context.parent_id is not None
        else None
    )
    reported = coordinator._feedin_open_exports.get(context.id) or (
        coordinator._feedin_open_exports.get(context.parent_id)
        if context.parent_id is not None
        else None
    )
    if (
        reported is None
        and old is None
        and context.user_id is None
        and not _known_context(coordinator, context)
    ):
        candidates = [
            write
            for write in coordinator._feedin_open_exports.values()
            if write.entity_id == entity_id
            and write.context_id != coordinator._feedin_booked_context
            and abs(write.power_w - actual) <= 0.5
        ]
        if len(candidates) == 1 and not _revoked_matches(
            coordinator, entity_id, actual, candidates[0].context_id
        ):
            reported = candidates[0]
            old = coordinator._feedin_revoked_exports.get(reported.context_id)
        elif candidates:
            old = next(
                (
                    write
                    for write in coordinator._feedin_revoked_exports.values()
                    if write.entity_id == entity_id
                    and abs(write.power_w - actual) <= 0.5
                ),
                None,
            )
    if (
        old is None
        and reported is None
        and actual > 0.0
        and not coordinator._feedin_manual_owns(entity_id)
        and not _known_context(coordinator, context)
    ):
        # Some number providers publish without the initiating context.
        # Their current value can identify an old write only if it does
        # not match the current intent.
        last = coordinator._feedin_last_export
        if (
            stop is not None
            or last is None
            or last.entity_id != entity_id
            or abs(last.power_w - actual) > 0.5
        ):
            candidates = [
                write
                for write in coordinator._feedin_revoked_exports.values()
                if write.entity_id == entity_id and abs(write.power_w - actual) <= 0.5
            ]
            if candidates:
                old = candidates[0]
    if (
        reported is not None
        and reported.entity_id == entity_id
        and abs(reported.power_w - actual) <= 0.5
    ):
        coordinator._feedin_open_exports.pop(reported.context_id, None)
        coordinator._feedin_confirmed_export = state, state.last_reported
        coordinator._save_persistent_state()
    if (
        old is not None
        and old.entity_id == entity_id
        and abs(old.power_w - actual) <= 0.5
    ):
        coordinator._latch_feedin_stop(entity_id, "obsolete export setpoint reported")
        if (stop := coordinator._feedin_stops.get(entity_id)) is not None:
            stop.needs_zero_report = True
            coordinator._save_persistent_state()
    elif (
        stop is not None
        and stop.entity_id == entity_id
        and abs(actual) <= 0.5
        and coordinator._feedin_zero_contexts.get(entity_id)
        in (context.id, context.parent_id)
        and entity_id in coordinator._feedin_zero_contexts
        and not coordinator._feedin_entity_export_open(entity_id)
    ):
        stop.needs_zero_report = False
        if not coordinator._feedin_write_pending:
            coordinator._complete_feedin_stop(stop)
    coordinator._queue_feedin_stop()
