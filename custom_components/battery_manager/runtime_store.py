"""Durable actuator bookings and migration of the HA runtime Store."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from homeassistant.core import (
    Context,
    HomeAssistant,
)
from homeassistant.helpers.storage import Store

from .const import STORAGE_VERSION
from .load_actuation import CalibrationBinding

_LOGGER = logging.getLogger(__name__)


class RuntimeStore(Store):
    """Coordinator runtime store whose migration can never crash the entry
    setup.

    HA's default ``_async_migrate_func`` raises NotImplementedError for any
    envelope mismatch, which ``Store.async_load`` only swallows for a
    same-major minor diff — so bumping STORAGE_VERSION without a migration
    would kill the whole entry setup on the first load after the update
    (same incident class as the LEARNED_STORE_MAJOR pin, see
    history_profile._LearnedProfileStore). Everything in this store is a
    cache or a re-derivable latch (SOC cache, plug ownership, learned power,
    runtime counters), so any combination we do not explicitly migrate is
    discarded with a warning instead of raising.
    """

    _pending_booking: tuple[str, Callable[[dict[str, Any]], bool]] | None = None
    _written_booking: str | None = None

    def __init__(
        self, hass: HomeAssistant, version: int, key: str, *, atomic_writes: bool
    ) -> None:
        super().__init__(hass, version, key, atomic_writes=atomic_writes)
        self._booking_lock = asyncio.Lock()

    async def async_book_feedin(
        self, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Require a successful Store write with this export before dispatch."""
        return await self._async_book(
            context_id,
            payload,
            lambda payload: any(
                write["context_id"] == context_id
                for write in payload.get("feedin_stop", {}).get("open_exports", ())
            ),
        )

    async def async_book_rail_off(
        self, entity_id: str, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Require the same actuator and exact OFF command in the write."""

        def contains_command(payload: dict[str, Any]) -> bool:
            command = payload.get("support_commands_pending", {}).get(entity_id, {})
            return (
                command.get("context_id") == context_id
                and command.get("on") is False
                and command.get("state") == "pending"
            )

        def pending_payload() -> dict[str, Any]:
            data = payload()
            data["support_commands_pending"][entity_id]["state"] = "pending"
            return data

        return await self._async_book(context_id, pending_payload, contains_command)

    async def async_cancel_rail_off(
        self, entity_id: str, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Verify that an undispatched OFF is absent from the durable state."""

        def omits_command(payload: dict[str, Any]) -> bool:
            command = payload.get("support_commands_pending", {}).get(entity_id, {})
            return command.get("context_id") != context_id

        return await self._async_book(context_id, payload, omits_command)

    async def async_book_knx_on_retry(
        self, entity_id: str, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Persist the ambiguous older ON before another ON can be sent."""

        def contains_command(payload: dict[str, Any]) -> bool:
            command = payload.get("support_commands_pending", {}).get(entity_id, {})
            return (
                command.get("context_id") == context_id
                and command.get("on") is True
                and command.get("knx_on_retried") is True
            )

        return await self._async_book(context_id, payload, contains_command)

    async def async_book_handover(
        self,
        payload: Callable[[], dict[str, Any]],
        released: Callable[[dict[str, Any]], bool],
    ) -> bool:
        """Verify the actual write, including HA's internally logged failures."""
        return await self._async_book(Context().id, payload, released)

    async def async_book_load_calibration(
        self, binding: CalibrationBinding, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        snapshot = asdict(binding)
        return await self._async_book(
            Context().id,
            payload,
            lambda value: value.get("load_power_calibration_active") == snapshot,
        )

    async def async_book_terminal_test(
        self,
        cascade_id: str,
        snapshot: dict[str, Any],
        payload: Callable[[], dict[str, Any]],
    ) -> bool:
        return await self._async_book(
            Context().id,
            payload,
            lambda value: value.get("cascade_state", {}).get(cascade_id) == snapshot,
        )

    async def _async_book(
        self,
        context_id: str,
        payload: Callable[[], dict[str, Any]],
        contains_command: Callable[[dict[str, Any]], bool],
    ) -> bool:
        async with self._booking_lock:
            self._pending_booking = (context_id, contains_command)
            self._written_booking = None
            try:
                # Another checked write may have updated the runtime while
                # this one waited for the booking lock.
                write = asyncio.create_task(self.async_save(payload()))
                try:
                    await asyncio.shield(write)
                except asyncio.CancelledError:
                    # The executor write may outlive its awaiter. Drain it
                    # before releasing the lock to a compensating write.
                    while not write.done():
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await asyncio.shield(write)
                    if not write.cancelled():
                        with contextlib.suppress(Exception):
                            write.result()
                    raise
                return self._written_booking == context_id
            finally:
                self._pending_booking = None

    async def _async_write_data(self, data: dict) -> None:
        booking = self._pending_booking
        if booking is not None and "data_func" in data:
            data["data"] = data.pop("data_func")()
        await super()._async_write_data(data)
        if booking is not None:
            context_id, contains_command = booking
            if contains_command(data["data"]):
                self._written_booking = context_id

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: Any
    ) -> Any:
        if old_major_version in (1, STORAGE_VERSION):
            # Same envelope major: minor diffs are compatible — the payload
            # is a flat dict whose keys are each restored defensively
            # (.get + isinstance checks) in async_load_persistent_state.
            return old_data
        _LOGGER.warning(
            "Discarding persisted runtime state: unsupported store envelope "
            "version %s.%s (expected major %s); the cached values are "
            "re-derived at runtime",
            old_major_version,
            old_minor_version,
            STORAGE_VERSION,
        )
        return None
