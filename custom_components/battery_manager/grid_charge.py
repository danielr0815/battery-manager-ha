"""One-shot grid orders have their own clock and survive a failed solar forecast."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextlib import suppress
from contextvars import ContextVar
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import (
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    ServiceCall,
    State,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ConfigEntryNotReady, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import grid_settings as gs
from . import grid_storage
from .const import (
    ACTOR_CONFIRM_TIMEOUT_S,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_SOC_ENTITY,
    DOMAIN,
)
from .grid_control import ChargeControl
from .grid_inputs import (
    MAIN_MAX_TARGET_SOC,
    Order,
    Storage,
    allocation,
    describe,
    fresh,
    main_soc,
    parse_order,
    price_series,
    route_loads,
    series,
    site_base,
    storages,
    watts,
)
from .grid_setpoint import GridSetpoint, OperatorValue
from .load_safety import await_independent_stops
from .schema_compat import vol

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)
START = "start_grid_charge"
UPDATE = "update_grid_charge"
CANCEL = "cancel_grid_charge"
REFRESH_SOC = "refresh_storage_soc"

_STOPPING_MAIN: ContextVar[asyncio.Task[Any] | None] = ContextVar(
    "grid_charge_stopping_main", default=None
)


class _GridChargeStore(Store[dict[str, Any]]):
    """Confirm the exact write that permits a managed load to start."""

    _written: dict[str, Any] | None = None

    async def async_save_confirmed(self, payload: dict[str, Any]) -> bool:
        self._written = None
        # A cancelled caller must let the executor finish before another
        # journal write can replace the pending actuator obligation.
        write = self.hass.async_create_task(self.async_save(payload), eager_start=True)
        try:
            await asyncio.shield(write)
        except asyncio.CancelledError:
            while not write.done():
                with suppress(asyncio.CancelledError, Exception):
                    await asyncio.shield(write)
            if not write.cancelled():
                with suppress(Exception):
                    write.result()
            raise
        return self._written is payload

    async def _async_write_data(self, data: dict) -> None:
        await super()._async_write_data(data)
        self._written = data.get("data")


def register(hass: HomeAssistant) -> None:
    """Paid consumption requires administrative authority, including on preview."""

    async def handle(call: ServiceCall) -> dict[str, Any] | None:
        from . import _service_coordinator

        _, c = _service_coordinator(hass, call)
        response = await c.grid_charge.action(call.service, dict(call.data))
        return response if call.return_response else None

    async def refresh_soc(call: ServiceCall) -> dict[str, Any] | None:
        from . import _service_coordinator

        _, c = _service_coordinator(hass, call)
        response = await c.grid_charge.refresh_storage_soc(call.data["storage_id"])
        return response if call.return_response else None

    common = {vol.Optional("entry_id"): str, vol.Required("storage_id"): cv.string}
    order = {
        **common,
        vol.Required("target_soc"): vol.All(
            vol.Coerce(float), vol.Range(min=0, max=MAIN_MAX_TARGET_SOC)
        ),
        vol.Optional("start"): cv.datetime,
        vol.Optional("end"): cv.datetime,
        vol.Optional("optimize", default=False): bool,
        vol.Optional("preview", default=False): bool,
    }
    for action in (START, UPDATE, CANCEL):
        if not hass.services.has_service(DOMAIN, action):
            async_register_admin_service(
                hass,
                DOMAIN,
                action,
                handle,
                schema=vol.Schema(common if action == CANCEL else order),
                supports_response=SupportsResponse.OPTIONAL,
            )
    if not hass.services.has_service(DOMAIN, REFRESH_SOC):
        async_register_admin_service(
            hass,
            DOMAIN,
            REFRESH_SOC,
            refresh_soc,
            schema=vol.Schema(
                {
                    vol.Required("entry_id"): vol.All(cv.string, vol.Length(min=1)),
                    vol.Required("storage_id"): vol.All(cv.string, vol.Length(min=1)),
                }
            ),
            supports_response=SupportsResponse.OPTIONAL,
        )


class GridCharge:
    """Serialize order replacement, actuator handover and durable shutdown."""

    def __init__(self, c: BatteryManagerCoordinator) -> None:
        self.c = c
        self.cfg = c.raw_config
        self.control = ChargeControl(c)
        self.setpoint = GridSetpoint(self)
        self.store = _GridChargeStore(
            c.hass, 1, f"{DOMAIN}.grid_charge.{c.entry.entry_id}", atomic_writes=True
        )
        self.orders: dict[str, Order] = {}
        self.last: dict[str, str] = {}
        self.view: dict[str, dict[str, Any]] = {}
        self.allowed: dict[str, datetime] = {}
        self.block_export = False
        self.block_discharge = False
        self.lock = asyncio.Lock()
        self._save_lock = asyncio.Lock()
        self.closed = False
        self.invalidated = False
        self.retired = False
        self._retirement_finished: Callable[[], Awaitable[None]] | None = None
        self._retirement_exports: set[str] = set()
        self.recovering = False
        self.previous: dict[str, Any] = {}
        self._callbacks: list[Any] = []
        self._journal_loaded = False
        self._startup_journal: dict[str, Any] | None = None
        self._last_save: datetime | None = None
        self._scheduled = False
        self._meter: dict[str, tuple[datetime, float]] = {}
        self.charged: dict[str, float] = {}
        self._starting: dict[str, datetime] = {}
        self._reserved: dict[str, float] = {}
        self._probe: tuple[str, datetime] | None = None
        self._probe_attempted: set[str] = set()
        self._soc_refresh: tuple[str, datetime] | None = None
        self._manual_pending = False
        self._manual_orders: dict[str, Order] = {}
        self._manual_cancelled: set[str] = set()
        self._startup_input: tuple[str, State, OperatorValue, bool] | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.get(gs.ENABLE))

    @property
    def configured(self) -> bool:
        return self.enabled or bool(self.cfg.get(gs.TAKEOVER))

    def binding(self) -> dict[str, Any]:
        """Do not transfer an old purchase to a newly assigned physical battery."""
        cfg = self.cfg
        return {
            "actors": [
                cfg.get(k)
                for k in (
                    gs.ACTOR,
                    gs.SWITCH,
                    gs.READBACK,
                    "soc_entity",
                    "inverter_discharge_limit_entity",
                    gs.CORRECTION,
                    gs.BATTERY,
                    gs.BMS,
                    gs.ENABLE,
                    gs.TAKEOVER,
                    gs.TARIFF,
                    "reserve_grid_available_entity",
                    "live_ac_grid_power_entity",
                    "soc_expectation_grid_power_entity",
                )
            ],
            "loads": {
                k: [
                    sub.data.get(a)
                    for a in (
                        "control_switch_entity",
                        "charge_enable_entity",
                        "soc_entity",
                        "output_switch_entity",
                        "member_load_ids",
                        "charging_feedback_entity",
                    )
                ]
                for k, sub in self.c.entry.subentries.items()
            },
            "additional": {
                "ac_output": cfg.get(gs.AC_OUT),
                "loads": {
                    k: [
                        sub.data.get(CONF_LOAD_POWER_ENTITY),
                        sub.data.get(CONF_CASCADE_TERMINAL_LOAD_ID),
                    ]
                    for k, sub in self.c.entry.subentries.items()
                },
            },
            **(
                {gs.BASELINE: value}
                if (value := gs.baseline(cfg)) > 0 and value.is_integer()
                else {}
            ),
        }

    def _matches_binding(self, stored: Any) -> bool:
        current = self.binding()
        if isinstance(stored, dict) and "additional" not in stored:
            actors = stored.get("actors")
            # The original Store v1 schema included an administrative role
            # at index 6. Every remaining role must still match exactly.
            if isinstance(actors, list) and len(actors) == 15:
                stored = {**stored, "actors": actors[:6] + actors[7:]}
                del current["additional"]
        return stored == current

    async def save(self, *, require_write: bool = True) -> None:
        async with self._save_lock:
            await self._save(require_write=require_write)

    async def _save(self, *, require_write: bool) -> None:
        stopping = self.c.hass.state is CoreState.stopping
        best_effort = (
            not require_write or _STOPPING_MAIN.get() is asyncio.current_task()
        )
        if stopping and not best_effort:
            # A rejected booking must not be queued for a later FINAL_WRITE.
            raise OSError("Grid charge journal was not written")
        setpoint = self.setpoint.snapshot()
        # A helper edit can arrive while a device service holds the main lock.
        # Exclude the revoked orders before publishing any other journal change.
        revoked = {
            key
            for key, order in self._manual_orders.items()
            if self.orders.get(key) is order
        }
        cancelled = self._manual_cancelled | revoked
        probe_attempted = self._probe_attempted & (self.orders.keys() - revoked)
        payload = {
            "orders": [
                order.dump() for key, order in self.orders.items() if key not in revoked
            ],
            "last": self.last | dict.fromkeys(revoked, "cancelled"),
            "binding": self.binding(),
            "control": self.control.snapshot(),
            "storage": self.c.grid_storage.snapshot(),
            "charged": dict(self.charged),
            **({"setpoint": setpoint} if setpoint else {}),
            **({"manual_cancelled": sorted(cancelled)} if cancelled else {}),
            **({"probe_attempted": sorted(probe_attempted)} if probe_attempted else {}),
        }
        # During STOP, HA keeps only the last payload for FINAL_WRITE. Queue
        # the latest shutdown state even when it matches the last disk write.
        if self.previous != payload or (self.closed and stopping):
            # Intent, actuator obligations and terminal transitions are durable
            # immediately. Meter integration alone needs at most one write per
            # reconciliation interval.
            now = dt_util.utcnow()
            if (
                not self.closed
                and self._last_save is not None
                and (now - self._last_save).total_seconds() < 30
                and self.previous | {"charged": payload["charged"]} == payload
            ):
                return
            try:
                written = await self.store.async_save_confirmed(payload)
            except OSError:
                if not best_effort:
                    raise
                _LOGGER.exception("Failed to write the grid charge journal")
                return
            if not written:
                # HA can log a Store error or skip the write altogether
                # and return normally. No new ON may rely on that journal.
                if not best_effort:
                    raise OSError("Grid charge journal was not written")
                return
            self._last_save = now
            self.previous = payload

    async def prepare_soc_refresh_startup(self, runtime: dict[str, Any] | None) -> None:
        """Restore measurement ownership before feedback listeners can see edges."""
        async with self.lock:
            if self.closed or self._journal_loaded or self._startup_journal is not None:
                return
            raw = await self.store.async_load() or {}
            storage = grid_storage.StorageControl()
            storage.restore(raw.get("storage"))
            if runtime is not None:
                await self._migrate_soc_refresh_requests(runtime, storage)
            self.c.grid_storage.paths.update(
                (key, path) for key, path in storage.paths.items() if path.soc_refresh
            )
            self._startup_journal = raw

    async def _migrate_soc_refresh_requests(
        self, runtime: dict[str, Any], storage: grid_storage.StorageControl
    ) -> None:
        c = self.c
        duplicates = {}
        for key, path in storage.paths.items():
            plug = path.actors[0]
            request = c._load_actor_requests.get(plug)
            if (
                request is not None
                and request.command is None
                and path.matches_soc_refresh_start(key, plug, request)
            ):
                duplicates[plug] = request
        if not duplicates:
            return

        # The coordinator has only restored part of this Store. Keep the
        # original envelope's other sections, including legacy history.
        requests = runtime["load_actor_requests"]
        payload = {
            **runtime,
            "load_actor_requests": {
                plug: request
                for plug, request in requests.items()
                if plug not in duplicates
            },
        }

        def omitted(payload: dict[str, Any]) -> bool:
            return all(
                payload["load_actor_requests"].get(plug, {}).get("context_id")
                != request.context_id
                for plug, request in duplicates.items()
            )

        if not await c._store.async_book_handover(lambda: payload, omitted):
            raise ConfigEntryNotReady("Could not migrate storage SoC wake requests")
        for plug, request in duplicates.items():
            if c._load_actor_requests.get(plug) is request:
                c._load_actor_requests.pop(plug)

    async def _restore_journal(self) -> dict[str, Any]:
        raw = self._startup_journal
        early_paths = dict(self.c.grid_storage.paths) if raw is not None else {}
        if raw is None:
            raw = await self.store.async_load() or {}
        self._startup_journal = None
        control = raw.get("control") or {}
        binding = raw.get("binding")
        # Older control records kept the ESS sensor only in the order binding.
        if "readback" not in control and isinstance(binding, dict):
            actors = binding.get("actors")
            if isinstance(actors, list) and len(actors) in (14, 15):
                control = {**control, "readback": actors[2]}
        self.control.restore(control)
        self.setpoint.restore(raw.get("setpoint"))
        self.c.grid_storage.restore(raw.get("storage"))
        # A linked ON or a handover may arrive between listener setup and here.
        self.c.grid_storage.paths.update(early_paths)
        load_bindings = binding.get("loads") if isinstance(binding, dict) else None
        for key, path in self.c.grid_storage.paths.items():
            if not path.soc_refresh:
                continue
            if path.actors[0] in self.c.released_load_actors(key):
                self.c.grid_storage.release_probe_input(key)
            elif path.soc_refresh_binding is None and isinstance(load_bindings, dict):
                # Older journals saved the wiring, but not the input-off policy.
                match load_bindings.get(key):
                    case [plug, gate, _, output, _, feedback] if (
                        plug,
                        gate,
                    ) == path.actors and all(
                        x is None or isinstance(x, str) for x in (output, feedback)
                    ):
                        path.soc_refresh_binding = (output, feedback, None)
        self.block_discharge = bool(self.c.grid_storage.owned)
        self.block_export = (
            self.block_discharge or self.control.override or self.control.owns_import
        )
        if not self.configured and raw.get("orders"):
            # Keep outstanding stops, but never reactivate a purchase after
            # a restart with both permissions withdrawn. A journal failure
            # must not prevent restoring the physical stop obligations.
            self.orders.clear()
            await self.save(require_write=False)
        self._journal_loaded = True
        return raw

    def _restore_orders(self, raw: dict[str, Any]) -> None:
        c = self.c

        if self.enabled and self._matches_binding(raw.get("binding")):
            now = dt_util.utcnow()
            units = storages(c, now)
            self.last.update(raw.get("last", {}))
            self._manual_cancelled.update(raw.get("manual_cancelled", []))
            self.charged.update(raw.get("charged", {}))
            for item in raw.get("orders", []):
                try:
                    key = item["storage_id"]
                    self.orders[key] = parse_order(item, units[key].max_target_soc, now)
                except KeyError, ValueError, TypeError, ServiceValidationError:
                    _LOGGER.warning("Ignored expired or invalid grid charge order")
            if isinstance(attempted := raw.get("probe_attempted"), list):
                self._probe_attempted.update(
                    key
                    for key in attempted
                    if isinstance(key, str) and key in self.orders
                )

    async def start(self) -> None:
        c = self.c
        async with self.lock:
            if self.closed:
                return
            raw = await self._restore_journal()
            self._restore_orders(raw)
            if self._startup_input:
                self.manual_input(*self._startup_input)
                self._startup_input = None
                await self._cancel_manual_orders()
            elif self.configured and self.block_export:
                await self._release()
        await self.tick()
        if not self.configured and not self.block_export and not c.grid_storage.paths:
            return
        watch = {
            v
            for v in (
                gs.grid_meter(self.cfg),
                self.cfg.get("reserve_grid_available_entity"),
                self.cfg.get("soc_entity"),
                self.cfg.get(gs.BMS),
                self.cfg.get(gs.SWITCH),
                self.cfg.get(gs.ACTOR),
                self.cfg.get(gs.TARIFF),
                self.cfg.get(gs.READBACK),
                self.cfg.get(gs.BATTERY),
                self.cfg.get(gs.AC_OUT),
            )
            if v
        }
        watch.update(
            entity
            for sub in c.entry.subentries.values()
            for key in (
                CONF_LOAD_SOC_ENTITY,
                CONF_LOAD_CHARGE_ENABLE,
                CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
            )
            if (entity := sub.data.get(key))
        )
        self._callbacks = [
            async_track_time_interval(c.hass, self._timer, timedelta(seconds=1)),
            async_track_state_change_event(c.hass, list(watch), self._changed),
        ]

    def _unsubscribe(self) -> None:
        for remove in self._callbacks:
            remove()
        self._callbacks.clear()

    @callback
    def _changed(self, event: Any) -> None:
        # Capture even a brief return to the deadband while awaiting an actuator.
        self.control.observe(dt_util.utcnow())
        if not self.closed and grid_storage.unsafe_soc_refresh_cleanup(self.c):
            self._request_soc_refresh_protection()
            self.schedule_tick()
        if (
            self.setpoint.observe(
                event.data["entity_id"],
                event.data["new_state"],
                event.data.get("old_state"),
            )
            or not self.lock.locked()
        ):
            self.schedule_tick()

    def schedule_tick(self) -> None:
        if self._journal_loaded and not self.closed and not self._scheduled:
            self._scheduled = True
            self.c.hass.async_create_task(self.tick())

    def manual_input(
        self, entity: str, state: State, operator: OperatorValue, valid: bool
    ) -> None:
        if self.retired:
            return
        if not self._journal_loaded:
            self._startup_input = (entity, state, operator, valid)
        self.control.manual_input(entity, operator, valid)
        self._manual_pending = True
        self._manual_orders.update(
            (key, order)
            for key, order in self.orders.items()
            if order.start <= state.last_updated
        )
        self.allowed.clear()
        if self._journal_loaded and self.lock.locked():
            self.c.hass.async_create_task(self.save(require_write=False))
        self.schedule_tick()

    async def _cancel_manual_orders(self, *, require_write: bool = True) -> None:
        if not self._manual_pending:
            return
        for key, order in self._manual_orders.items():
            if self.orders.get(key) is order:
                del self.orders[key]
                self.last[key] = "cancelled"
                self._manual_cancelled.add(key)
        self._manual_orders.clear()
        self._manual_pending = False
        try:
            await self.save(require_write=require_write)
        finally:
            await self._release()

    async def _timer(self, now: datetime) -> None:
        if not self.lock.locked() and (
            self.orders
            or self.block_export
            or self.c.grid_storage.paths
            or self.retired
            or self.setpoint.manual_owns(self.cfg.get(gs.ACTOR, ""))
            or self.cfg.get(gs.TAKEOVER)
            or now.second % 30 == 0
        ):
            await self.tick()

    async def prepare_retirement(self) -> None:
        """Stop the normal Grid cycle before HA detaches the removed entry."""
        self.invalidated = self.retired = True
        self.block_export = True
        self._capture_retirement_exports()
        c = self.c
        actors = {
            actor for path in c.grid_storage.paths.values() for actor in path.actors
        } | self._retirement_exports
        if helper := self.cfg.get(gs.ACTOR):
            actors.add(helper)

        @callback
        def actor_changed(event: Event[EventStateChangedData]) -> None:
            if (state := event.data["new_state"]) is not None:
                c.grid_storage.observe_retired_probe_input(state)
            if self._retirement_finished is not None:
                self.schedule_tick()

        # Install the remaining observer before either set of normal
        # listeners is detached. OFF followed by foreign ON transfers input.
        old_callbacks = self._callbacks
        self._callbacks = (
            [async_track_state_change_event(c.hass, actors, actor_changed)]
            if actors
            else []
        )
        for remove in old_callbacks:
            remove()
        async with self.lock:
            self.orders.clear()
            self.allowed.clear()

    def _capture_retirement_exports(self) -> None:
        c = self.c
        if c._feedin_owned_entity:
            self._retirement_exports.add(c._feedin_owned_entity)
        self._retirement_exports.update(
            export.entity_id
            for context, export in c._feedin_open_exports.items()
            if context != c._feedin_booked_context
        )

    def resume_retirement(self, finished: Callable[[], Awaitable[None]]) -> None:
        """Keep only the callbacks that can settle already journaled stops."""
        c = self.c
        self._retirement_finished = finished
        self._capture_retirement_exports()

        async def shutdown(_event: Event) -> None:
            await self.close()

        self._callbacks.extend(
            [
                async_track_time_interval(c.hass, self._timer, timedelta(seconds=1)),
                c.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, shutdown),
            ]
        )

    async def _stop_retirement_exports(self) -> None:
        """Return only automatic exports still proven by their command context."""
        c = self.c
        async with c._feedin_lock:
            if self.control.owns_import:
                return
            for entity in tuple(self._retirement_exports):
                state = c.hass.states.get(entity)
                actual = c._feedin_actual_power_w(state)
                if actual is None or state is None:
                    continue
                late_report = (
                    actual > 0
                    and state.context.user_id is None
                    and not c._feedin_manual_owns(entity)
                    and sum(
                        write.entity_id == entity
                        and key != c._feedin_booked_context
                        and abs(write.power_w - actual) <= 0.5
                        for key, write in c._feedin_open_exports.items()
                    )
                    == 1
                )
                if late_report:
                    c._observe_feedin_feedback(entity, state)
                receipt = c._feedin_confirmed_export
                own_export = (
                    actual > 0
                    and state.context.user_id is None
                    and (
                        receipt is not None
                        and receipt[0] is state
                        and receipt[1] == state.last_reported
                        or any(
                            key is not None
                            and (write := c._feedin_export_history.get(key)) is not None
                            and write.entity_id == entity
                            and abs(write.power_w - actual) <= 0.5
                            for key in (state.context.id, state.context.parent_id)
                        )
                    )
                )
                if not c._feedin_manual_owns(entity):
                    if own_export:
                        if not late_report:
                            c._observe_feedin_feedback(entity, state)
                        c._latch_feedin_stop(entity, "battery manager entry removed")
                    stop = c._feedin_stops.get(entity)
                    if stop is not None and (own_export or actual == 0):
                        if actual == 0:
                            c._observe_feedin_feedback(entity, state)
                        await c._settle_feedin_helper(stop)
                        if entity in c._feedin_stops:
                            continue
                if not c._feedin_entity_export_open(entity):
                    self._retirement_exports.discard(entity)

    async def _tick_retirement(self) -> None:
        finished = self._retirement_finished
        if finished is None:
            return
        stopped = False

        async def release_storage() -> None:
            nonlocal stopped
            stopped = await self._release()

        await await_independent_stops(
            release_storage(), self._stop_retirement_exports()
        )
        if not stopped or self.c.grid_storage.paths or self._retirement_exports:
            await self.save(require_write=False)
            return
        await self.c.async_flush_persistent_state()
        self.c.operation_recorder.storage.stop_scheduling()
        await self.save()
        await finished()
        self.closed = True
        self._unsubscribe()
        self._retirement_finished = None

    async def close(self) -> bool:
        self.closed = True
        async with self.lock:
            self.closed = True
            completed = False
            try:
                # HA defers writes during STOP. A live unload still needs a
                # receipt, but shutdown can let HA flush the final payload.
                require_write = self.c.hass.state is not CoreState.stopping
                if not self._journal_loaded and not self.c._control_ready:
                    # The runtime ownership and handovers are still loading.
                    # Leave the durable obligations for the next setup.
                    self._unsubscribe()
                    completed = True
                    return True
                # Only replay a configured entry during the actual setup gap.
                # A running controller may already have queued an intermediate
                # STOP payload that its latest in-memory state must supersede.
                if not self._journal_loaded and (
                    self._startup_journal is not None or not self.configured
                ):
                    raw = await self._restore_journal()
                    self._restore_orders(raw)
                    if self._startup_input:
                        self.manual_input(*self._startup_input)
                        self._startup_input = None
                manual_pending = self._manual_pending
                await self._cancel_manual_orders(require_write=require_write)
                if (
                    self.configured
                    or self.block_export
                    or self.c.grid_storage.paths
                    or manual_pending
                ):
                    if self.invalidated:
                        self.last.update(dict.fromkeys(self.orders, "cancelled"))
                        self.orders.clear()
                    await self._release()
                    await self.save(require_write=require_write)
                if require_write and (self.block_export or self.c.grid_storage.paths):
                    return False
                self._unsubscribe()
                completed = True
                return True
            finally:
                self.closed = completed

    async def action(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        async with self.lock:
            if not data.get("preview"):
                await self._cancel_manual_orders()
            now = dt_util.utcnow()
            key = data["storage_id"]
            units = storages(self.c, now) if self.enabled else {}
            path = self.c.grid_storage.paths.get(key)
            if (
                self.closed
                or self.invalidated
                or not data.get("preview")
                and (
                    self._soc_refresh is not None
                    or action == START
                    and path is not None
                    and path.soc_refresh
                )
                or key not in units
                or (action == START) == (key in self.orders)
            ):
                raise ServiceValidationError(
                    "Unknown storage or conflicting grid charge order"
                )
            if (
                action != CANCEL
                and key != gs.MAIN
                and grid_storage.manual_control_pending(self.c, key)
            ):
                raise ServiceValidationError(
                    "Return the device to automatic control first"
                )
            updated = dict(self.orders)
            if action == CANCEL:
                del updated[key]
            else:
                order = parse_order(data, units[key].max_target_soc, now)
                updated[key] = order
                if data.get("preview"):
                    unit = units[key]
                    plans = allocation(self.c, units, updated, now)
                    plan = plans[key]
                    issue = self.denied()
                    reached = unit.soc is not None and unit.soc >= order.target_soc
                    estimated_reached = (
                        unit.cached_soc is not None
                        and unit.cached_soc >= order.target_soc
                    )
                    if not issue and not reached and not estimated_reached:
                        if key == gs.MAIN and not self._bms_allows():
                            issue = "protection"
                        elif unit.planning_soc is None:
                            issue = "measurements"
                        elif not plan.intervals:
                            issue = "limit"
                        elif plan.intervals[0].start <= now:
                            active = {
                                k: intervals[0].power_w
                                for k, planned in plans.items()
                                if (intervals := planned.intervals)
                                and intervals[0].start <= now
                            }
                            if key not in self._live_allocation(active, units, updated):
                                issue = "limit"
                    return {
                        **self._row(key, unit),
                        "status": "completed"
                        if reached
                        else "blocked"
                        if issue
                        else "waiting_device"
                        if estimated_reached
                        else "scheduled",
                        "reason": None
                        if reached
                        else issue or ("device" if estimated_reached else None),
                        **describe(unit, order, plan),
                        "prices": series(self.c, order, now),
                    }
            old = self.orders
            self.orders = updated
            self._manual_cancelled.discard(key)
            self.allowed.pop(key, None)
            self._starting.pop(key, None)
            if action == START:
                self._probe_attempted.discard(key)
                self.c.grid_storage.interrupted.discard(key)
                self.charged.pop(key, None)
                self._meter.pop(key, None)
            self.last[key] = "cancelled" if action == CANCEL else "scheduled"
            try:
                await self.save()
            except Exception:
                if action == CANCEL:
                    # The error reports missing persistence. In this process,
                    # a revoked order must still lose its physical permission.
                    await self._release()
                else:
                    self.orders = old
                raise
            try:
                await self._cycle()
            except Exception:
                await self._release()
                await self.save(require_write=False)
                raise
            return self.view[key]

    def _feedin_busy(self) -> bool:
        c = self.c
        return bool(
            c._pending_feedin_stops()
            or c._feedin_write_pending
            or c._feedin_open_exports
            or c._feedin_task is not None
            and not c._feedin_task.done()
        )

    def _soc_refresh_feedin_idle(self) -> bool:
        helper = self.cfg.get(gs.ACTOR)
        return not self._feedin_busy() and (
            not helper
            or self.control.baseline_problem(
                self.c.hass.states.get(helper), self.setpoint.baseline_w
            )
            is None
        )

    def _soc_refresh_readiness(
        self, key: str, unit: Storage | None
    ) -> tuple[int | None, str | None]:
        if (
            unit is None
            or key == gs.MAIN
            or key in self.c.cascade_manager.managed_load_ids()
        ):
            return None, "unsupported"
        if self.recovering or self.c.grid_storage.owned:
            return None, "cleanup"
        if (
            self.orders
            or self.block_export
            or self.control.owns_import
            or self.control.override
        ):
            return None, "conflict"
        seconds = grid_storage.single_refresh_timeout(self.c, key)
        if seconds is None:
            return None, "device"
        if (
            self.denied()
            or not self._soc_refresh_feedin_idle()
            or not self._headroom_for({key: unit.power})
        ):
            return None, "protection"
        return seconds, None

    def _soc_refresh_authorized(self, key: str) -> bool:
        refresh = self._soc_refresh
        return bool(
            refresh is not None
            and refresh[0] == key
            and dt_util.utcnow() < refresh[1]
            and self.enabled
            and not self.denied()
            and self._soc_refresh_feedin_idle()
            and self._headroom()
            and self.c._inverter_limit_confirmed(True)
            and grid_storage.single_refresh_safe(self.c, key)
        )

    async def refresh_storage_soc(self, key: str) -> dict[str, Any]:
        """Book one measurement wake under the existing grid protections."""
        c = self.c
        async with self.lock:
            now = dt_util.utcnow()
            unit = (
                storages(c, now).get(key)
                if self.enabled and self._journal_loaded
                else None
            )
            seconds, reason = self._soc_refresh_readiness(key, unit)
            if seconds is None or unit is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="soc_refresh_unavailable",
                    translation_placeholders={"reason": reason or "device"},
                )
            self._soc_refresh = key, now + timedelta(seconds=seconds)
            self._reserved = {key: unit.power}
            self.block_export = True
            try:
                c._request_feedin_stop("storage SoC refresh")
                if self._soc_refresh_feedin_idle():
                    with suppress(TimeoutError):
                        async with asyncio.timeout(seconds):
                            await self._confirm_storage_discharge()
                            if self._soc_refresh_authorized(key):
                                # The ceiling checks eligibility only. The
                                # probe path never commands the charge gate.
                                await grid_storage.apply(
                                    c,
                                    {key: 100},
                                    self._soc_refresh_authorized,
                                    probe=True,
                                    soc_refresh=True,
                                )
                await self._cycle()
            except BaseException:
                await self._release()
                await self.save(require_write=False)
                raise
            row = self.view.get(key)
            if row is None or row["soc"] is None and not row["soc_refresh_pending"]:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="soc_refresh_unavailable",
                    translation_placeholders={"reason": "protection"},
                )
            return row

    def _row(self, key: str, unit: Storage) -> dict[str, Any]:
        row = {
            "entry_id": self.c.entry.entry_id,
            "storage_id": key,
            "name": unit.name,
            "kind": "main"
            if key == gs.MAIN
            else "cascade"
            if key in self.c.cascade_manager.managed_load_ids()
            else "load",
            "max_soc": unit.max_soc,
            "max_target_soc": unit.max_target_soc,
            "soc": unit.soc,
            "power_w": unit.measured_w,
            "status": self.last.get(key, "idle"),
            "reason": "manual" if key in self._manual_cancelled else None,
            "active": key in self.orders,
            "charged_wh": self.charged.get(key),
            "tariff": "tariff" if self.cfg.get(gs.TARIFF) else "spot",
            "limit_w": self.cfg[gs.LIMIT],
        }
        if unit.cached_soc is not None:
            row["cached_soc"] = unit.cached_soc
            row["cached_soc_at"] = (
                unit.cached_soc_at.isoformat()
                if unit.cached_soc_at is not None
                else None
            )
        return row

    def denied(self) -> str | None:
        c = self.c
        if (
            self.closed
            or self.invalidated
            or c.actuation_stopped()
            or c._reserve_grid_available() is not True
        ):
            return "grid"
        if grid_storage.unsafe_soc_refresh_cleanup(c):
            return "cleanup"
        if c._load_power_calibration_id:
            return "conflict"
        if self._manual_pending:
            return "manual"
        if (
            main_soc(c) is None
            or watts(c, gs.grid_meter(self.cfg)) is None
            or watts(c, self.cfg.get(gs.BATTERY)) is None
        ):
            return "measurements"
        helper = self.cfg.get(gs.ACTOR)
        if helper and c._feedin_manual_owns(helper):
            return "manual"
        if (correction := self.cfg.get(gs.CORRECTION)) and correction == self.cfg.get(
            gs.READBACK
        ):
            return "setpoint"
        if not self.control.owns_import:
            baseline = self.setpoint.baseline_w
            if baseline:
                return self.control.baseline_problem(
                    c.hass.states.get(helper) if helper else None, baseline
                )
            if helper and (c._feedin_read_power_w() or 0) < 0:
                return "manual"
        return None

    def _bms_allows(self) -> bool:
        bms = self.cfg.get(gs.BMS)
        return not bms or (
            fresh(self.c, bms) and self.c.hass.states.is_state(bms, "on")
        )

    def _live_allocation(
        self,
        active: dict[str, float],
        units: dict[str, Storage],
        orders: dict[str, Order],
    ) -> dict[str, tuple[float, float]]:
        """Fit current plans into live headroom in the scheduler's priority order."""
        base = site_base(self.c, units)
        if base is None:
            return {}
        available = self.cfg[gs.LIMIT] - max(0.0, base)
        selected = {}
        booked_outputs: set[str] = set()
        for key in sorted(
            (key for key in units if key in active), key=lambda key: orders[key].end
        ):
            outputs = route_loads(self.c, key)
            overhead = sum(
                power for output, power in outputs if output not in booked_outputs
            )
            power = min(active[key], available - overhead)
            if power <= 0 or (key != gs.MAIN and power < active[key]):
                continue
            reserved = power + overhead
            booked_outputs.update(output for output, _ in outputs)
            selected[key] = (power, reserved)
            available -= reserved
        return selected

    def _headroom(self) -> bool:
        return self._headroom_for(self._reserved)

    def _headroom_for(self, reserved: dict[str, float]) -> bool:
        """Recheck the WHOLE vector, including gates still awaiting a reply.

        The live meter may change while HA is waiting for the discharge lock,
        the journal or an upstream relay. Credit only proven active demand.
        """
        c = self.c
        grid = watts(c, gs.grid_meter(self.cfg))
        battery = watts(c, self.cfg[gs.BATTERY])
        if grid is None or battery is None or grid > self.cfg[gs.LIMIT]:
            return False
        required = grid + max(0.0, -battery)
        for key, power in reserved.items():
            if key == gs.MAIN:
                measured = max(0.0, battery) if self.control.owns_import else 0
            else:
                measured = grid_storage.power(c, key) or 0
            required += max(0.0, power - measured)
        return required <= self.cfg[gs.LIMIT] + 1e-6

    def authorized(self, key: str) -> bool:
        now = dt_util.utcnow()
        order = self.orders.get(key)
        if (
            not order
            or key not in self.allowed
            or not order.start <= now < min(order.end, self.allowed[key])
            or self.denied()
            or not self._headroom()
        ):
            return False
        if key == gs.MAIN:
            return self._bms_allows() and (main_soc(self.c) or 0) < order.target_soc
        return self.c._inverter_limit_confirmed(True) and (
            self._probe is None
            or key == self._probe[0]
            and grid_storage.probe_sleeping(self.c, key, now)
        )

    async def _release(self) -> bool:
        c = self.c
        self.allowed.clear()
        self._probe = None
        self._soc_refresh = None
        self._starting.clear()

        for path in c.grid_storage.paths.values():
            if path.soc_refresh:
                path.stopping = True
        protect = grid_storage.unsafe_soc_refresh_cleanup(c)
        if protect:
            self._request_soc_refresh_protection()

        async def stop_storage() -> None:
            await grid_storage.apply(c, {}, self.authorized)

        stopped = False

        async def stop_main() -> None:
            nonlocal stopped
            stopped = await self._stop_main()

        try:
            if protect:
                await await_independent_stops(
                    stop_main(), stop_storage(), self._confirm_storage_discharge()
                )
            elif c.grid_storage.owned:
                await await_independent_stops(stop_main(), stop_storage())
            else:
                await stop_main()
            if grid_storage.unsafe_soc_refresh_cleanup(c):
                # The gate may have changed while stopping another path,
                # and the feed-in stop can proceed once ESS releases import.
                self._request_soc_refresh_protection()
                if not protect:
                    await self._confirm_storage_discharge()
        finally:
            self.block_discharge = grid_storage.discharge_locked(c)
            self.block_export = not stopped or self.block_discharge
            self.recovering = self.block_export
        return not self.block_export

    def _request_soc_refresh_protection(self) -> None:
        self.block_export = self.block_discharge = True
        if not self.retired:
            self.c._request_feedin_stop("storage SoC refresh cleanup")

    async def tick(self) -> None:
        async with self.lock:
            self._scheduled = False
            if self.closed:
                return
            if self.retired:
                try:
                    await self._tick_retirement()
                except Exception:
                    _LOGGER.exception("Pending grid rollback after entry removal")
                return
            try:
                if self.configured:
                    await self._cycle()
                elif self.block_export or self.c.grid_storage.paths:
                    previous_block = self.block_discharge
                    stopped = await self._release()
                    await self.save(require_write=False)
                    if previous_block and not self.block_discharge:
                        self.c.hass.async_create_task(self.c.async_request_refresh())
                    if stopped and not self.c.grid_storage.paths and not self.retired:
                        self._unsubscribe()
            except Exception:
                _LOGGER.exception("Grid charging failed, withdrawing permission")
                stopped = await self._release()
                await self.save(require_write=False)
                if (
                    stopped
                    and not self.configured
                    and not self.c.grid_storage.paths
                    and not self.retired
                ):
                    self._unsubscribe()

    def _measure(self, key: str, unit: Storage, now: datetime) -> None:
        # Integrate only contiguous positive readings from the selected battery.
        previous = self._meter.pop(key, None)
        power = unit.measured_w
        if power is None or power <= 0:
            return
        if previous:
            elapsed = (now - previous[0]).total_seconds()
            if 0 < elapsed <= 30:
                self.charged[key] = (
                    self.charged.get(key, 0) + (power + previous[1]) * elapsed / 7200
                )
        self._meter[key] = (now, power)

    async def _cycle(self, *, allow_probe: bool = True) -> None:
        c = self.c
        await self._cancel_manual_orders()
        now = dt_util.utcnow()
        await self.setpoint.reconcile(dt_util.as_local(now).date())
        self.control.observe(now)
        if self.enabled:
            grid_storage.remember_live_soc(c, now)
        refresh = self._soc_refresh
        if (
            refresh is not None
            and grid_storage.soc_reading(c, refresh[0], now) is not None
        ):
            # A requested confirmation also records a same-day publication
            # when the actual percentage did not change.
            c._save_persistent_state()
        units = storages(c, now) if self.enabled else {}
        for key, o in list(self.orders.items()):
            unit = units[key]
            if key in self.allowed:
                self._measure(key, unit, now)
            else:
                self._meter.pop(key, None)
            if unit.soc is not None and unit.soc >= o.target_soc:
                self.last[key] = "completed"
            elif now >= o.end:
                self.last[key] = "expired"
            else:
                continue
            del self.orders[key]
            await self.save()
        rows = {k: self._row(k, u) for k, u in units.items()}
        rates = price_series(c, now) if self.orders else ()
        plans = allocation(c, units, self.orders, now, rates) if self.orders else {}
        active = {}
        future: dict[str, datetime] = {}
        self.allowed.clear()
        for key, order in self.orders.items():
            row = rows[key]
            plan = plans[key]
            row.update(
                describe(units[key], order, plan), prices=series(c, order, now, rates)
            )
            first = next(iter(plan.intervals), None)
            cached_soc = units[key].cached_soc
            if cached_soc is not None and cached_soc >= order.target_soc:
                row.update(status="waiting_device", reason="device")
            elif not first:
                row.update(status="waiting_limit", reason="limit")
            elif first.start > now:
                future[key] = first.start
                row.update(
                    status="scheduled"
                    if now < order.start
                    else "waiting_price"
                    if order.optimize
                    else "waiting_limit",
                    reason="limit"
                    if now >= order.start and not order.optimize
                    else None,
                )
            else:
                active[key] = first.power_w
                self.allowed[key] = first.end
        previous_block = self.block_discharge
        if (
            self.control.owns_import
            and gs.MAIN in self.orders
            and self.c._feedin_manual_owns(self.cfg[gs.ACTOR])
        ):
            await self._manual_stop(rows[gs.MAIN])
            active.pop(gs.MAIN, None)
        probe = self._probe
        if probe is not None and (
            active or probe[0] not in future or self.orders[probe[0]].start > now
        ):
            await self._release()
            self.allowed.update({key: plans[key].intervals[0].end for key in active})
        problem = (
            "cleanup"
            if self.recovering
            else self.denied()
            if active or future
            else None
        )
        if refresh is not None:
            path = c.grid_storage.paths.get(refresh[0])
            if (
                path is None
                or path.stopping
                or grid_storage.reported(c, path.actors[0]) is not True
                or not self._soc_refresh_authorized(refresh[0])
            ):
                await self._release()
        elif active and not problem:
            await self._dispatch(active, units, rows)
        elif (
            allow_probe
            and not problem
            and not active
            and (probe_key := self._select_probe(now, future, units)) is not None
        ):
            await self._dispatch(
                {probe_key: units[probe_key].power}, units, rows, probe=True
            )
            if probe_key not in c.grid_storage.owned or not self.authorized(probe_key):
                await self._release()
                if grid_storage.soc(c, probe_key) is not None:
                    await self._cycle(allow_probe=False)
                    return
            else:
                active[probe_key] = units[probe_key].power
                rows[probe_key].update(status="waiting_device", reason="device")
        else:
            await self._release()
            for key in active:
                rows[key].update(status="blocked", reason=problem)
        if not self.retired:
            await self.control.regular()
        main = rows.get(gs.MAIN)
        if (
            main
            and main["active"]
            and gs.MAIN not in self.orders
            and self.last.get(gs.MAIN) == "cancelled"
        ):
            main.update(status="cancelled", active=False, reason="manual")
        if self.block_export:
            for key in (
                c.grid_storage.owned | ({gs.MAIN} if self.control.override else set())
            ) - active.keys():
                if key in rows:
                    rows[key].update(status="stopping", reason="cleanup")
        for key, row in rows.items():
            path = c.grid_storage.paths.get(key)
            pending = self._soc_refresh is not None and self._soc_refresh[0] == key
            cleanup = path is not None and path.soc_refresh and not pending
            seconds, reason = (
                (None, None)
                if pending
                else (None, "cleanup")
                if cleanup
                else self._soc_refresh_readiness(key, units[key])
            )
            row.update(
                soc_refresh_available=seconds is not None,
                soc_refresh_pending=pending or cleanup,
                soc_refresh_reason=reason,
                soc_refresh_timeout_s=seconds,
                soc_refresh_min_runtime_min=None,
            )
            if pending:
                row.update(status="waiting_device", reason="device")
            elif cleanup:
                row.update(status="stopping", reason="cleanup")
        if previous_block and not self.block_discharge:
            c.hass.async_create_task(c.async_request_refresh())
        await self.save(require_write=False)
        if self.view != rows:
            self.view = rows
            c.async_update_listeners()

    def _select_probe(
        self, now: datetime, future: dict[str, datetime], units: dict[str, Storage]
    ) -> str | None:
        first = min(future.values(), default=now)
        if self._probe is not None:
            key, deadline = self._probe
            deadline = min(deadline, first - grid_storage.probe_off_dwell(self.c, key))
            if now < deadline and grid_storage.probe_sleeping(self.c, key, now):
                self._probe = key, deadline
                self.allowed[key] = deadline
                return key
            return None
        if self.block_export or self.control.owns_import or self.control.override:
            return None
        for key in sorted(future, key=lambda key: self.orders[key].end):
            order = self.orders[key]
            unit = units[key]
            if (
                key == gs.MAIN
                or key in self._probe_attempted
                or not order.start <= now
                or unit.planning_soc is not None
                or unit.not_before is not None
                and now < unit.not_before
                or not grid_storage.probe_sleeping(self.c, key, now)
                or not self._live_allocation({key: unit.power}, units, self.orders)
            ):
                continue
            seconds = grid_storage.probe_timeout(self.c, key, order.target_soc)
            if seconds is not None:
                dwell = grid_storage.probe_off_dwell(self.c, key)
                end = now + timedelta(seconds=seconds)
                if dwell and end + dwell > first:
                    continue
                deadline = min(order.end, first, end)
                self._probe = key, deadline
                self.allowed[key] = deadline
                return key
        return None

    async def _cancel_main_order(self) -> None:
        if self.orders.pop(gs.MAIN, None) is not None:
            self.allowed.pop(gs.MAIN, None)
            self.last[gs.MAIN] = "cancelled"
            await self.save()

    async def _manual_stop(self, row: dict[str, Any]) -> None:
        await self._cancel_main_order()
        row.update(status="cancelled", active=False, reason="manual")

    async def _stop_main(self) -> bool:
        # An existing protective stop takes priority over recording its
        # latest progress when the journal fails.
        token = _STOPPING_MAIN.set(asyncio.current_task())
        try:
            return await self.control.stop(on_manual=self._cancel_main_order)
        finally:
            _STOPPING_MAIN.reset(token)

    async def _apply_probe(self, targets: dict[str, float]) -> None:
        assert self._probe is not None
        key, deadline = self._probe
        if not self.authorized(key):
            return
        if key not in self._probe_attempted:
            self._probe_attempted.add(key)
            await self.save()
        if not self.authorized(key):
            return
        try:
            async with asyncio.timeout((deadline - dt_util.utcnow()).total_seconds()):
                await grid_storage.apply(self.c, targets, self.authorized, probe=True)
        except TimeoutError:
            await self._release()

    async def _confirm_storage_discharge(self) -> None:
        c = self.c
        self.block_discharge = True
        async with c._switch_lock:
            if not c._inverter_limit_confirmed(True):
                await c._confirm_inverter_limit(True, {})

    async def _dispatch(
        self,
        active: dict[str, float],
        units: dict[str, Storage],
        rows: dict[str, dict[str, Any]],
        *,
        probe: bool = False,
    ) -> None:
        c = self.c
        targets = {}
        for key in active:
            if key == gs.MAIN:
                continue
            target = self.orders[key].target_soc
            if key in c.grid_storage.owned or grid_storage.can_start(c, key, target):
                targets[key] = target
            else:
                self.allowed.pop(key, None)
                rows[key].update(status="waiting_device", reason="device")
        candidates = {
            key: power
            for key, power in active.items()
            if key == gs.MAIN or key in targets
        }
        selected = self._live_allocation(candidates, units, self.orders)
        for key in candidates.keys() - selected.keys():
            active.pop(key)
            self.allowed.pop(key, None)
            targets.pop(key, None)
            rows[key].update(status="waiting_limit", reason="limit")
        active.update({key: power for key, (power, _) in selected.items()})
        if not targets and gs.MAIN not in active:
            await self._release()
            return
        self._reserved = {key: reserved for key, (_, reserved) in selected.items()}
        self.block_export = True
        if not self.control.owns_import:
            c._request_feedin_stop("grid charge")
        if self._feedin_busy():
            await self._release()
            for key in active:
                rows[key].update(status="blocked", reason="setpoint")
            return
        if (self.control.override or self.control.owns_import) and (
            gs.MAIN not in active or not self.authorized(gs.MAIN)
        ):
            # A waiting downstream relay must not defer an ESS withdrawal.
            self.recovering = not await self._stop_main()
            if self.recovering:
                await self._release()
                for key in active:
                    rows[key].update(status="blocked", reason="cleanup")
                return
        if targets:
            await self._confirm_storage_discharge()
        if targets or c.grid_storage.owned:
            if probe and targets and c._inverter_limit_confirmed(True):
                await self._apply_probe(targets)
            else:
                await grid_storage.apply(
                    c,
                    targets if c._inverter_limit_confirmed(True) else {},
                    self.authorized,
                )
        # Only an unconfirmed 0 W command or an owned path can retain the
        # house-wide block. A declined gate is not a supply restriction.
        self.block_discharge = bool(
            grid_storage.discharge_locked(c)
            or targets
            and not c._inverter_limit_confirmed(True)
        )
        for key in targets if not probe else ():
            power = units[key].measured_w
            rows[key].update(
                status="charging"
                if key in c.grid_storage.owned and power and power > 0
                else "waiting_device",
                reason=None if key in c.grid_storage.owned else "device",
            )
        for key in c.grid_storage.interrupted & self.orders.keys():
            self.orders.pop(key)
            self.allowed.pop(key, None)
            self.last[key] = "fault"
            rows[key].update(status="fault", reason="device", active=False)
            c.grid_storage.interrupted.discard(key)
        if gs.MAIN not in active:
            self._starting.clear()
            self.recovering = not await self._stop_main()
            self.block_export = self.block_discharge or self.recovering
            return
        row = rows[gs.MAIN]
        base = site_base(c, units)
        problem: str | None
        if base is None or not self.authorized(gs.MAIN):
            problem = "protection"
        else:
            demand = (
                base
                + active[gs.MAIN]
                + sum(active[k] for k in targets if k in c.grid_storage.owned)
            )
            was_importing = self.control.owns_import
            problem = await self.control.drive(demand)
            if problem == "manual" and was_importing:
                await self._manual_stop(row)
                self.recovering = not await self._stop_main()
                return
            # Modulating a live, proven charge is not a fresh startup. Keep
            # the watchdog for initial enable and absent physical progress.
            if (
                problem == "starting"
                and was_importing
                and self.control.previous_w
                and not self.control.unseen_import
                and (units[gs.MAIN].measured_w or 0) > 0
            ):
                problem = None
        if problem and problem != "starting":
            self._starting.clear()
            self.recovering = not await self._stop_main()
            row.update(status="blocked", reason=problem)
        elif problem or (units[gs.MAIN].measured_w or 0) <= 0:
            row.update(status="starting")
            since = self._starting.setdefault(gs.MAIN, dt_util.utcnow())
            if (dt_util.utcnow() - since).total_seconds() >= ACTOR_CONFIRM_TIMEOUT_S:
                self.orders.pop(gs.MAIN)
                self.last[gs.MAIN] = "fault"
                row.update(status="fault", active=False, reason="timeout")
                self.recovering = not await self._stop_main()
        else:
            self._starting.clear()
            row.update(status="charging")
