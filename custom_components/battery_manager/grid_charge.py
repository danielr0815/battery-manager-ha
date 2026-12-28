"""One-shot grid orders have their own clock and survive a failed solar forecast."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    State,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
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
    CONF_LOAD_POWER_ENTITY,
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


def register(hass: HomeAssistant) -> None:
    """Paid consumption requires administrative authority, including on preview."""

    async def handle(call: ServiceCall) -> dict[str, Any] | None:
        from . import _service_coordinator

        _, c = _service_coordinator(hass, call)
        response = await c.grid_charge.action(call.service, dict(call.data))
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


class GridCharge:
    """Serialize order replacement, actuator handover and durable shutdown."""

    def __init__(self, c: BatteryManagerCoordinator) -> None:
        self.c = c
        self.cfg = c.raw_config
        self.control = ChargeControl(c)
        self.setpoint = GridSetpoint(self)
        self.store = Store[dict[str, Any]](
            c.hass, 1, f"{DOMAIN}.grid_charge.{c.entry.entry_id}"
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
        self.recovering = False
        self.previous: dict[str, Any] = {}
        self._callbacks: list[Any] = []
        self._journal_loaded = False
        self._last_save: datetime | None = None
        self._scheduled = False
        self._meter: dict[str, tuple[datetime, float]] = {}
        self.charged: dict[str, float] = {}
        self._starting: dict[str, datetime] = {}
        self._reserved: dict[str, float] = {}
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

    async def save(self) -> None:
        async with self._save_lock:
            await self._save()

    async def _save(self) -> None:
        setpoint = self.setpoint.snapshot()
        # A helper edit can arrive while a device service holds the main lock.
        # Exclude the revoked orders before publishing any other journal change.
        revoked = {
            key
            for key, order in self._manual_orders.items()
            if self.orders.get(key) is order
        }
        cancelled = self._manual_cancelled | revoked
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
        }
        if self.previous != payload:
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
            await self.store.async_save(payload)
            self._last_save = now
            self.previous = payload

    async def _restore_journal(self) -> dict[str, Any]:
        raw = await self.store.async_load() or {}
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
        self.block_discharge = bool(self.c.grid_storage.owned)
        self.block_export = (
            self.block_discharge or self.control.override or self.control.owns_import
        )
        if not self.configured and raw.get("orders"):
            # Keep outstanding stops, but never reactivate a purchase after
            # a restart with both permissions withdrawn.
            self.orders.clear()
            await self.save()
        self._journal_loaded = True
        return raw

    async def start(self) -> None:
        c = self.c
        async with self.lock:
            raw = await self._restore_journal()
            if self.enabled and self._matches_binding(raw.get("binding")):
                now = dt_util.utcnow()
                units = storages(c, now)
                self.last.update(raw.get("last", {}))
                self._manual_cancelled.update(raw.get("manual_cancelled", []))
                self.charged.update(raw.get("charged", {}))
                for item in raw.get("orders", []):
                    try:
                        key = item["storage_id"]
                        self.orders[key] = parse_order(
                            item, units[key].max_target_soc, now
                        )
                    except KeyError, ValueError, TypeError, ServiceValidationError:
                        _LOGGER.warning("Ignored expired or invalid grid charge order")
            if self._startup_input:
                self.manual_input(*self._startup_input)
                self._startup_input = None
                await self._cancel_manual_orders()
            elif self.configured and self.block_export:
                await self._release()
        await self.tick()
        if not self.configured and not self.block_export:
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
            str(s.data["soc_entity"])
            for s in c.entry.subentries.values()
            if s.data.get("soc_entity")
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
            self.c.hass.async_create_task(self.save())
        self.schedule_tick()

    async def _cancel_manual_orders(self) -> None:
        if not self._manual_pending:
            return
        for key, order in self._manual_orders.items():
            if self.orders.get(key) is order:
                del self.orders[key]
                self.last[key] = "cancelled"
                self._manual_cancelled.add(key)
        self._manual_orders.clear()
        self._manual_pending = False
        await self.save()
        await self._release()

    async def _timer(self, now: datetime) -> None:
        if not self.lock.locked() and (
            self.orders
            or self.block_export
            or self.setpoint.manual_owns(self.cfg.get(gs.ACTOR, ""))
            or self.cfg.get(gs.TAKEOVER)
            or now.second % 30 == 0
        ):
            await self.tick()

    async def close(self) -> bool:
        self.closed = True
        async with self.lock:
            await self._cancel_manual_orders()
            if not self.configured:
                if not self._journal_loaded:
                    await self._restore_journal()
                if not self.block_export:
                    return True
            if self.invalidated:
                self.last.update(dict.fromkeys(self.orders, "cancelled"))
                self.orders.clear()
            await self._release()
            await self.save()
            if self.block_export:
                self.closed = False
                return False
            self._unsubscribe()
            return True

    async def action(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        async with self.lock:
            if not data.get("preview"):
                await self._cancel_manual_orders()
            now = dt_util.utcnow()
            key = data["storage_id"]
            units = storages(self.c, now) if self.enabled else {}
            if (
                self.closed
                or self.invalidated
                or key not in units
                or (action == START) == (key in self.orders)
            ):
                raise ServiceValidationError(
                    "Unknown storage or conflicting grid charge order"
                )
            updated = dict(self.orders)
            if action == CANCEL:
                del updated[key]
            else:
                order = parse_order(data, units[key].max_target_soc, now)
                updated[key] = order
                if data.get("preview"):
                    plans = allocation(self.c, units, updated, now)
                    plan = plans[key]
                    issue = self.denied()
                    reached = (
                        units[key].soc is not None
                        and (units[key].soc or 0) >= order.target_soc
                    )
                    if not issue and not reached:
                        if key == gs.MAIN and not self._bms_allows():
                            issue = "protection"
                        elif units[key].soc is None:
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
                        **self._row(key, units[key]),
                        "status": "completed"
                        if reached
                        else "blocked"
                        if issue
                        else "scheduled",
                        "reason": None if reached else issue,
                        **describe(units[key], order, plan),
                        "prices": series(self.c, order, now),
                    }
            old = self.orders
            self.orders = updated
            self._manual_cancelled.discard(key)
            self.allowed.pop(key, None)
            self._starting.pop(key, None)
            if action == START:
                self.c.grid_storage.interrupted.discard(key)
                self.charged.pop(key, None)
                self._meter.pop(key, None)
            self.last[key] = "cancelled" if action == CANCEL else "scheduled"
            try:
                await self.save()
            except Exception:
                self.orders = old
                raise
            try:
                await self._cycle()
            except Exception:
                await self._release()
                await self.save()
                raise
            return self.view[key]

    def _row(self, key: str, unit: Storage) -> dict[str, Any]:
        return {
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

    def denied(self) -> str | None:
        c = self.c
        if (
            self.closed
            or self.invalidated
            or c.actuation_stopped()
            or c._reserve_grid_available() is not True
        ):
            return "grid"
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
        for key, power in self._reserved.items():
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
        return self.c._inverter_limit_confirmed(True)

    async def _release(self) -> bool:
        self.allowed.clear()
        self._starting.clear()

        async def stop_storage() -> None:
            await grid_storage.apply(self.c, {}, self.authorized)

        stopped = False

        async def stop_main() -> None:
            nonlocal stopped
            stopped = await self._stop_main()

        try:
            if self.c.grid_storage.owned:
                await await_independent_stops(stop_main(), stop_storage())
            else:
                await stop_main()
        finally:
            self.block_discharge = bool(self.c.grid_storage.owned)
            self.block_export = not stopped or self.block_discharge
            self.recovering = self.block_export
        return not self.block_export

    async def tick(self) -> None:
        async with self.lock:
            self._scheduled = False
            if self.closed:
                return
            try:
                if self.configured:
                    await self._cycle()
                elif self.block_export:
                    previous_block = self.block_discharge
                    stopped = await self._release()
                    await self.save()
                    if previous_block and not self.block_discharge:
                        self.c.hass.async_create_task(self.c.async_request_refresh())
                    if stopped:
                        self._unsubscribe()
            except Exception:
                _LOGGER.exception("Grid charging failed, withdrawing permission")
                stopped = await self._release()
                await self.save()
                if stopped and not self.configured:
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

    async def _cycle(self) -> None:
        c = self.c
        await self._cancel_manual_orders()
        now = dt_util.utcnow()
        await self.setpoint.reconcile(dt_util.as_local(now).date())
        self.control.observe(now)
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
        self.allowed.clear()
        for key, order in self.orders.items():
            row = rows[key]
            plan = plans[key]
            row.update(
                describe(units[key], order, plan), prices=series(c, order, now, rates)
            )
            first = next(iter(plan.intervals), None)
            if not first:
                row.update(status="waiting_limit", reason="limit")
            elif first.start > now:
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
        problem = "cleanup" if self.recovering else self.denied() if active else None
        if active and not problem:
            await self._dispatch(active, units, rows)
        else:
            await self._release()
            for key in active:
                rows[key].update(status="blocked", reason=problem)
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
        if previous_block and not self.block_discharge:
            c.hass.async_create_task(c.async_request_refresh())
        await self.save()
        if self.view != rows:
            self.view = rows
            c.async_update_listeners()

    async def _cancel_main_order(self) -> None:
        if self.orders.pop(gs.MAIN, None) is not None:
            self.allowed.pop(gs.MAIN, None)
            self.last[gs.MAIN] = "cancelled"
            await self.save()

    async def _manual_stop(self, row: dict[str, Any]) -> None:
        await self._cancel_main_order()
        row.update(status="cancelled", active=False, reason="manual")

    async def _stop_main(self) -> bool:
        return await self.control.stop(on_manual=self._cancel_main_order)

    async def _dispatch(
        self,
        active: dict[str, float],
        units: dict[str, Storage],
        rows: dict[str, dict[str, Any]],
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
        if (
            c._pending_feedin_stops()
            or c._feedin_write_pending
            or c._feedin_open_exports
            or (c._feedin_task is not None and not c._feedin_task.done())
        ):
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
            self.block_discharge = True
            async with c._switch_lock:
                if not c._inverter_limit_confirmed(True):
                    await c._confirm_inverter_limit(True, {})
        if targets or c.grid_storage.owned:
            await grid_storage.apply(
                c, targets if c._inverter_limit_confirmed(True) else {}, self.authorized
            )
        # Only an unconfirmed 0 W command or an owned path can retain the
        # house-wide block. A declined gate is not a supply restriction.
        self.block_discharge = bool(
            c.grid_storage.owned or targets and not c._inverter_limit_confirmed(True)
        )
        for key in targets:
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
