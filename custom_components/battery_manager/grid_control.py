"""One owner for the Victron charger inhibit and the positive ESS request."""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context
from homeassistant.util import dt as dt_util

from . import grid_settings as gs
from .const import ACTOR_CONFIRM_TIMEOUT_S
from .core.grid_charge import ChargeGuard
from .grid_inputs import fresh, watts
from .load_safety import POWER_MEASUREMENT_MAX_AGE_SECONDS

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


class ChargeControl:
    """Track ordinary hysteresis even while temporarily allowing grid charging."""

    def __init__(self, c: BatteryManagerCoordinator) -> None:
        self.c = c
        self.cfg = c.raw_config
        self.guard: ChargeGuard | None = None
        self.override = False
        self.request_w = 0.0
        self.helper: str | None = None
        self.readback: str | None = None
        self.pending_since: datetime | None = None
        self.previous_w = 0.0
        self.last_switch: tuple[bool, datetime] | None = None
        self.unseen_import = False
        self.unseen_release = False
        self.protective_context: str | None = None
        self._awaiting_ess = False
        self._counter: dict[str, tuple[Any, datetime | None]] = {}
        self._reports: dict[str, datetime] = {}
        self._last_observed_at: datetime | None = None

    @property
    def owns_import(self) -> bool:
        return self.helper is not None

    def snapshot(self) -> dict[str, Any]:
        return {
            "regular": self.guard.blocked if self.guard else None,
            "override": self.override,
            "helper": self.helper,
            "request_w": self.request_w,
            "switch": self.cfg.get(gs.SWITCH),
            **({"readback": self.readback} if self.helper else {}),
            **(
                {"protective_context": self.protective_context}
                if self.override and self.protective_context
                else {}
            ),
            **({"previous_w": self.previous_w} if self.previous_w else {}),
            **({"unseen_import": True} if self.unseen_import else {}),
            **(
                {"awaiting_ess": True}
                if self.helper
                and (
                    self._awaiting_ess
                    or self.pending_since
                    or self.readback in self._counter
                )
                else {}
            ),
            **({"unseen_release": True} if self.unseen_release else {}),
        }

    def restore(self, raw: dict[str, Any]) -> None:
        switch = self.cfg.get(gs.SWITCH)
        if switch and raw.get("switch") == switch:
            self.override = raw.get("override") is True
            self.unseen_release = self.override and raw.get("unseen_release") is True
            self.protective_context = (
                raw.get("protective_context") if self.override else None
            )
            if type(raw.get("regular")) is bool:
                self.guard = ChargeGuard(raw["regular"])
        if raw.get("helper") and raw["helper"] == self.cfg.get(gs.ACTOR):
            self.helper = raw["helper"]
            self.readback = raw.get("readback", self.cfg.get(gs.READBACK))
            self.request_w = float(raw["request_w"])
            self.previous_w = float(raw.get("previous_w", 0))
            self.unseen_import = raw.get("unseen_import") is True
            self._awaiting_ess = raw.get("awaiting_ess") is True
            if self._awaiting_ess and self.readback:
                # A cached zero can predate the positive write or its
                # countermand. Require a post-recovery ESS publication.
                self._witness(self.readback)

    def charge_blocked(self) -> bool | None:
        entity = self.cfg.get(gs.SWITCH)
        if entity and fresh(self.c, entity):
            return self.c._entity_tristate(entity)
        return None

    def observe(self, now: datetime) -> bool:
        """A missing observation breaks continuity, including during override."""
        if not self.cfg.get(gs.TAKEOVER):
            return False
        state = self.charge_blocked()
        if self.guard is None:
            self.guard = ChargeGuard(True if state is None else state)
        grid = gs.grid_meter(self.cfg)
        battery = self.cfg.get(gs.BATTERY)
        ac_output = self.cfg.get(gs.AC_OUT)
        meter = watts(self.c, grid)
        valid = (
            state is not None
            and meter is not None
            and watts(self.c, battery) is not None
            and watts(self.c, ac_output) is not None
        )
        if valid:
            reports = {
                entity: report.last_reported
                for entity in (self.cfg.get(gs.SWITCH), grid, battery, ac_output)
                if entity and (report := self.c.hass.states.get(entity)) is not None
            }
            gaps = [
                (stamp - self._reports[entity]).total_seconds()
                for entity, stamp in reports.items()
                if entity in self._reports
            ]
            valid = (
                self._last_observed_at is None or now >= self._last_observed_at
            ) and all(gap >= 0 for gap in gaps)
            if valid:
                # The next publication can arrive before a tick observes the
                # preceding report going stale. Its timestamp still proves a gap.
                if reports.keys() != self._reports.keys() or any(
                    gap > POWER_MEASUREMENT_MAX_AGE_SECONDS for gap in gaps
                ):
                    self.guard.update(now, None)
                self._reports = reports
                self._last_observed_at = now
        self.guard.update(now, meter if valid else None)
        return valid

    def _matching_readback(self) -> str | None:
        return self.readback if self.readback == self.cfg.get(gs.READBACK) else None

    def _retain_manual_block(self) -> bool:
        state = self.c.hass.states.get(self.cfg[gs.SWITCH])
        if (
            state is not None
            and state.state == "on"
            and (
                not self.protective_context
                or self.protective_context
                not in (state.context.id, state.context.parent_id)
            )
        ):
            self.guard = ChargeGuard(True)
            return True
        return False

    async def _report_manual_stop(
        self, on_manual: Callable[[], Awaitable[None]] | None
    ) -> None:
        if self.override and self._retain_manual_block() and on_manual:
            await on_manual()

    def _reported_since_counter(self, entity: str) -> bool:
        if entity not in self._counter:
            return False
        old, stamp = self._counter[entity]
        state = self.c.hass.states.get(entity)
        return bool(state and (state is not old or state.last_reported != stamp))

    def _witness(self, entity: str) -> None:
        state = self.c.hass.states.get(entity)
        self._counter[entity] = (state, state.last_reported if state else None)

    async def set_block(self, blocked: bool, *, restoring: bool = False) -> bool:
        switch = self.cfg[gs.SWITCH]
        if self.charge_blocked() is blocked and (
            not blocked
            or not self.unseen_release
            or self._reported_since_counter(switch)
        ):
            self.unseen_release = False
            self.last_switch = None
            return True
        now = dt_util.utcnow()
        if (
            self.last_switch
            and self.last_switch[0] == blocked
            and (now - self.last_switch[1]).total_seconds() < ACTOR_CONFIRM_TIMEOUT_S
        ):
            return False
        self.last_switch = (blocked, now)
        booked_release = self.override and not blocked and not restoring
        was_unseen = self.unseen_release
        if booked_release:
            self.unseen_release = True
            self._counter.pop(switch, None)
            await self.c.grid_charge.save()
        if blocked and self.unseen_release:
            self._witness(switch)
        context = None
        if blocked and restoring:
            context = Context()
            self.protective_context = context.id
            # Only a publication tied to this protective command may later be
            # distinguished from a manual block, including after a restart.
            await self.c.grid_charge.save()
            if self.charge_blocked() is True and not self.unseen_release:
                # Another controller blocked it while the journal was written.
                self.protective_context = None
                self._retain_manual_block()
                self.last_switch = None
                return True
        if not blocked:
            if restoring:
                self._retain_manual_block()
            if not (
                self.active_allowed_regular() if restoring else self.active_allowed()
            ):
                if booked_release:
                    self.unseen_release = was_unseen
                return False
        if self.cfg.get(gs.SWITCH) != switch:
            return False
        await self.c._switch_entity(
            switch,
            blocked,
            actor_owner="grid_charge",
            context=context,
            may_dispatch=lambda: (
                blocked
                or (
                    self.active_allowed_regular()
                    if restoring
                    else self.active_allowed()
                )
            ),
        )
        if self.charge_blocked() is not blocked or (
            blocked and self.unseen_release and not self._reported_since_counter(switch)
        ):
            return False
        self.unseen_release = False
        return True

    def active_allowed(self) -> bool:
        valid = self.observe(dt_util.utcnow())
        return valid and (
            self.c.grid_charge.authorized(gs.MAIN)
            if self.override
            else self.guard is not None and not self.guard.blocked
        )

    def effective(self, request: float) -> bool:
        """The external controller subtracts a separate measured AC correction."""
        value = watts(self.c, self.cfg.get(gs.CORRECTION))
        if value is None or not math.isfinite(value):
            # Use zero for the optional correction, still requiring ESS confirmation.
            value = 0.0
        entity = (
            self._matching_readback() if self.owns_import else self.cfg.get(gs.READBACK)
        )
        if not entity:
            return False
        actual = self.c._feedin_actual_power_w(self.c.hass.states.get(entity))
        return (
            actual is not None
            and fresh(self.c, entity, 65)
            and abs(-actual - (request - value)) <= 1.0
        )

    async def _withdraw(self, helper: str) -> bool:
        c = self.c
        if c._feedin_manual_owns(helper):
            return True
        actual = c._feedin_actual_power_w(c.hass.states.get(helper))
        if actual not in (0, -self.request_w, -self.previous_w):
            return False
        readback = self._matching_readback()
        if actual != 0:
            # Positive feedback became visible. A new zero command, followed
            # by both confirmations, is required even if we sent one earlier.
            self.unseen_import = False
            if readback and self.pending_since and self.effective(0):
                self._witness(readback)
            await c._set_number_value(helper, 0, actor_owner="feedin")
        elif self.unseen_import:
            # The old zero is no receipt for the cancellation of an in-flight
            # import. Snapshot both publications before countermanding it.
            if helper not in self._counter:
                self._witness(helper)
                if readback:
                    self._witness(readback)
                await c._set_number_value(helper, 0, actor_owner="feedin")
            if not readback or not all(
                self._reported_since_counter(e) for e in (helper, readback)
            ):
                return False
        if (
            not readback
            or (
                readback in self._counter and not self._reported_since_counter(readback)
            )
            or c._feedin_actual_power_w(c.hass.states.get(helper)) != 0
            or not self.effective(0)
        ):
            return False
        c._feedin_last_written_w = 0
        return True

    async def stop(
        self, on_manual: Callable[[], Awaitable[None]] | None = None
    ) -> bool:
        """Protect independently while waiting for the ESS to return to zero."""
        async with self.c._feedin_lock:
            if self.helper:
                await self._report_manual_stop(on_manual)
                withdrawn = await self._withdraw(self.helper)
                # Feedback may arrive while the ESS command is in flight.
                await self._report_manual_stop(on_manual)
                if not withdrawn:
                    if self.override:
                        await self.set_block(True, restoring=True)
                    return False
                self.helper = None
                self.readback = None
                self._awaiting_ess = False
                self.unseen_import = False
                self.request_w = self.previous_w = 0
                self.pending_since = None
            if self.override:
                self._retain_manual_block()
                if not await self.set_block(
                    not self.active_allowed_regular(), restoring=True
                ):
                    return False
                self.override = False
                self.protective_context = None
        return True

    def active_allowed_regular(self) -> bool:
        return (
            self.observe(dt_util.utcnow())
            and self.guard is not None
            and not self.guard.blocked
        )

    async def regular(self) -> None:
        if (
            self.cfg.get(gs.TAKEOVER)
            and not self.override
            and self.observe(dt_util.utcnow())
        ):
            await self.set_block(bool(self.guard and self.guard.blocked))

    async def drive(self, requested: float) -> str | None:
        c = self.c
        cfg = self.cfg
        helper = cfg[gs.ACTOR]
        async with c._feedin_lock:
            if c._feedin_manual_owns(helper):
                return "manual"
            value = c.hass.states.get(helper)
            actual = c._feedin_actual_power_w(value)
            if value is None or actual is None or c._pending_feedin_stops():
                return "setpoint"
            if self.owns_import and self._retain_manual_block():
                # The operator reinstated the inhibit. Retain the more
                # restrictive ordinary state until a new full export dwell.
                return "manual"
            if actual != -self.request_w:
                if self.unseen_import and actual == -self.previous_w:
                    return "starting"
                return "manual"
            self.unseen_import = False
            if not self.effective(self.request_w):
                if (
                    self.pending_since
                    and (dt_util.utcnow() - self.pending_since).total_seconds()
                    < ACTOR_CONFIRM_TIMEOUT_S
                ):
                    return "starting"
                return "setpoint"
            self.pending_since = None
            if not self.override:
                self.override = True
                await c.grid_charge.save()
            if not self.active_allowed():
                return "protection"
            if not await self.set_block(False):
                return "starting"
            scale = c._feedin_setpoint_factor(value) or 1
            ceiling = float(value.attributes.get("max", 0)) * scale
            step = float(value.attributes.get("step", 1 / scale)) * scale
            if not math.isfinite(step) or step <= 0 or not math.isfinite(ceiling):
                return "setpoint"
            demand = math.floor(min(requested, ceiling, cfg[gs.LIMIT]) / step) * step
            if demand <= 0:
                return "limit"
            if demand == self.request_w:
                return None
            # Until the new value is confirmed either the last or the new
            # request may be on the wire, including after a crash during save.
            self.previous_w = self.request_w
            self.helper = helper
            self.readback = cfg[gs.READBACK]
            self.request_w = demand
            self.pending_since = dt_util.utcnow()
            self.unseen_import = True
            self._counter.pop(helper, None)
            self._counter.pop(self.cfg[gs.READBACK], None)
            await c.grid_charge.save()
            if (
                not self.active_allowed()
                or self.charge_blocked() is not False
                or c._feedin_manual_owns(helper)
                or c._feedin_actual_power_w(c.hass.states.get(helper))
                != -self.previous_w
            ):
                self.unseen_import = False
                return "protection"
            if not await c._set_number_value(
                helper, demand / scale, actor_owner="feedin"
            ):
                return "setpoint"
            self.unseen_import = (
                c._feedin_actual_power_w(c.hass.states.get(helper)) != -demand
            )
            return "starting"
