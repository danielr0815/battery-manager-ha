"""One owner for the Victron charger inhibit and the positive ESS request."""

from __future__ import annotations

import math
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context, State
from homeassistant.util import dt as dt_util

from . import grid_setpoint
from . import grid_settings as gs
from .const import ACTOR_CONFIRM_TIMEOUT_S
from .core.grid_charge import ChargeGuard
from .grid_inputs import fresh, watts
from .grid_setpoint import OperatorValue, journal_timestamp, signed_watts
from .load_safety import POWER_MEASUREMENT_MAX_AGE_SECONDS

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


def _matches_helper(actual: float | None, request: float, baseline: float) -> bool:
    if not baseline:
        return actual == -request
    # Conversion from kW can introduce rounding even for an exact helper step.
    return actual is not None and math.isclose(
        actual, -request, rel_tol=0, abs_tol=1e-9
    )


class ChargeControl:
    """Track ordinary hysteresis even while temporarily allowing grid charging."""

    def __init__(self, c: BatteryManagerCoordinator) -> None:
        self.c = c
        self.cfg = c.raw_config
        self.guard: ChargeGuard | None = None
        self.override = False
        self.request_w = 0.0
        self.baseline_w = 0.0
        self.baseline_scale = 1.0
        self.helper: str | None = None
        self.readback: str | None = None
        self.pending_since: datetime | None = None
        self.previous_w = 0.0
        self.last_switch: tuple[bool, datetime] | None = None
        self.unseen_import = False
        self.unseen_release = False
        self.protective_context: str | None = None
        self._awaiting_ess = False
        self._request_context: str | None = None
        self._withdraw_context: str | None = None
        self._withdraw_w = 0.0
        self._withdraw_pending = False
        self._withdraw_failed_at: datetime | None = None
        self._withdraw_owner: str | None = None
        self._operator: OperatorValue | None = None
        self._operator_valid = False
        self._restoring_operator = False
        self._operator_process: str | None = None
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
                {"baseline_w": self.baseline_w, "baseline_scale": self.baseline_scale}
                if self.helper
                and (
                    self.baseline_w
                    or self._request_context
                    and self.baseline_scale != 1
                )
                else {}
            ),
            **(
                {"protective_context": self.protective_context}
                if self.override and self.protective_context
                else {}
            ),
            **({"previous_w": self.previous_w} if self.previous_w else {}),
            **({"unseen_import": True} if self.unseen_import else {}),
            **(
                {"request_context": self._request_context}
                if self._request_context
                else {}
            ),
            **(
                {
                    "withdraw_context": self._withdraw_context,
                    "withdraw_w": self._withdraw_w,
                    "withdraw_pending": self._withdraw_pending,
                    "withdraw_owner": self._withdraw_owner,
                    "withdraw_failed_at": self._withdraw_failed_at.isoformat()
                    if self._withdraw_failed_at
                    else None,
                }
                if self._withdraw_context
                else {}
            ),
            **(
                {
                    "operator": {
                        "watts": operator.watts,
                        "scale": operator.scale,
                        "context": operator.context,
                    },
                    "operator_valid": self._operator_valid,
                    "operator_process": self._operator_process,
                }
                if (operator := self._operator)
                else {}
            ),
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
            self.baseline_w = float(raw.get("baseline_w", 0))
            self.baseline_scale = float(raw.get("baseline_scale", 1))
            self.unseen_import = raw.get("unseen_import") is True
            self._request_context = raw.get("request_context")
            self._withdraw_context = raw.get("withdraw_context")
            self._withdraw_w = float(raw.get("withdraw_w", 0))
            self._withdraw_pending = raw.get("withdraw_pending") is True
            self._withdraw_owner = raw.get("withdraw_owner")
            self._withdraw_failed_at = journal_timestamp(raw.get("withdraw_failed_at"))
            self._operator = OperatorValue.load(raw.get("operator"))
            self._operator_valid = raw.get("operator_valid") is True
            self._restoring_operator = self._operator is not None
            process = raw.get("operator_process")
            self._operator_process = process if isinstance(process, str) else None
            self._awaiting_ess = (
                self._restoring_operator or raw.get("awaiting_ess") is True
            )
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

    def baseline_problem(self, state: State | None, baseline: float) -> str | None:
        """Only the currently configured helper can attest the idle setting."""
        actual = self.c._feedin_actual_power_w(state)
        if (
            actual is not None
            and actual < 0
            and not _matches_helper(actual, baseline, baseline)
        ):
            return "manual"
        if (
            not _matches_helper(actual, baseline, baseline)
            or not gs.baseline_supported({gs.BASELINE: baseline}, state)
            or (
                baseline
                and self.c.grid_charge.enabled
                and baseline >= self.cfg[gs.LIMIT]
            )
        ):
            return "setpoint"
        return None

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

    async def set_block(
        self,
        blocked: bool,
        *,
        restoring: bool = False,
        may_release: Callable[[], bool] | None = None,
    ) -> bool:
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
            allowed = self.active_allowed_regular if restoring else self.active_allowed
            if not allowed() or (may_release and not may_release()):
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
                    (
                        self.active_allowed_regular()
                        if restoring
                        else self.active_allowed()
                    )
                    and (may_release is None or may_release())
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
        if not valid:
            return False
        if not self.override:
            return self.guard is not None and not self.guard.blocked
        if not self.c.grid_charge.authorized(gs.MAIN):
            return False
        baseline = self.c.grid_charge.setpoint.baseline_w
        if baseline and not self.owns_import:
            helper = self.cfg[gs.ACTOR]
            return self.baseline_problem(
                self.c.hass.states.get(helper), baseline
            ) is None and self.effective(baseline)
        return True

    def effective(self, request: float) -> bool:
        """The external controller subtracts a separate measured AC correction."""
        value = watts(self.c, self.cfg.get(gs.CORRECTION))
        if value is None or not math.isfinite(value):
            # Use zero for the optional correction, still requiring ESS confirmation.
            value = 0.0
        entity = (
            self._matching_readback() if self.owns_import else self.cfg.get(gs.READBACK)
        )
        if not entity or entity in (
            self.cfg.get(gs.ACTOR),
            self.cfg.get(gs.CORRECTION),
        ):
            return False
        actual = self.c._feedin_actual_power_w(self.c.hass.states.get(entity))
        return (
            actual is not None
            and fresh(self.c, entity, 65)
            and abs(-actual - (request - value)) <= 1.0
        )

    def manual_input(self, entity: str, operator: OperatorValue, valid: bool) -> None:
        if entity == self.helper:
            self._operator = operator
            self._operator_process = grid_setpoint.HA_PROCESS_ID
            self._operator_valid = valid
            self._restoring_operator = False
            if self.readback:
                self._witness(self.readback)

    def _own_report(
        self, state: State | None, context: str | None, watts: float
    ) -> bool:
        scale = self.c._feedin_setpoint_factor(state)
        value = signed_watts(state, scale)
        return (
            state is not None
            and context is not None
            and context in (state.context.id, state.context.parent_id)
            and scale == self.baseline_scale
            and value is not None
            and math.isclose(value, watts, rel_tol=0, abs_tol=1e-9)
        )

    def observe_operator_feedback(self, entity: str, state: State | None) -> None:
        if entity != self.helper:
            return
        own_request, own_withdraw = self._observe_own_commands(state)
        if (
            self._operator
            and not own_request
            and not own_withdraw
            and not self._operator.matches(state, self.c._feedin_setpoint_factor(state))
        ):
            self._operator_valid = False

    def _observe_own_commands(self, state: State | None) -> tuple[bool, bool]:
        request = self._own_report(state, self._request_context, self.request_w)
        withdraw = self._own_report(state, self._withdraw_context, self._withdraw_w)
        if request:
            self.unseen_import = False
        if withdraw:
            self._withdraw_pending = False
            self._withdraw_failed_at = None
        return request, withdraw

    async def _withdraw_operator(self, helper: str, operator: OperatorValue) -> bool:
        """A newer operator command supersedes the captured idle value."""
        c = self.c
        state = c.hass.states.get(helper)
        scale = c._feedin_setpoint_factor(state)
        own_request, own_withdraw = self._observe_own_commands(state)
        allowed = (
            self._operator_valid
            and c.grid_charge.setpoint.applies(helper)
            and not c.actuation_stopped()
            and not c.grid_charge.closed
            and c.grid_charge.setpoint.supports(operator.watts, state)
        )
        current = signed_watts(state, scale)
        target = operator.watts if allowed else 0.0
        retry = (
            self._withdraw_failed_at is not None
            and math.isclose(self._withdraw_w, target, rel_tol=0, abs_tol=1e-9)
            and (dt_util.utcnow() - self._withdraw_failed_at).total_seconds()
            >= ACTOR_CONFIRM_TIMEOUT_S
        )
        if (
            (own_request or own_withdraw)
            and not self.unseen_import
            and (not self._withdraw_pending or retry)
            and self.cfg.get(gs.ACTOR) == helper
            and scale == operator.scale
            and current is not None
            and not math.isclose(current, target, rel_tol=0, abs_tol=1e-9)
            and gs.whole_watt_target(target, state)
        ):
            readback = self._matching_readback()
            if readback:
                self._witness(readback)
            await self._withdraw_write(helper, target / operator.scale, state, operator)
            state = c.hass.states.get(helper)
            scale = c._feedin_setpoint_factor(state)
        current = signed_watts(state, scale)
        readback = self._matching_readback()
        if (
            self._operator is not operator
            or current is None
            or readback is None
            or not self._reported_since_counter(readback)
        ):
            return False
        if (
            self._restoring_operator
            and (
                self._operator_process is not None
                and self._operator_process != grid_setpoint.HA_PROCESS_ID
                or not self.unseen_import
                and not self._withdraw_pending
            )
            and (
                current == 0
                or scale == operator.scale
                and math.isclose(current, operator.watts, rel_tol=0, abs_tol=1e-9)
            )
        ):
            # A new ESS report can confirm a stable handoff after HA lost the
            # helper's context. A process restart also ends local service calls.
            return self.effective(current)
        _, own_withdraw = self._observe_own_commands(state)
        return (
            not self.unseen_import
            and not self._withdraw_pending
            and (
                operator.matches(state, scale)
                or own_withdraw
                and (self._withdraw_owner == operator.context or current == 0)
            )
            and self.effective(current)
        )

    async def _withdraw_write(
        self,
        helper: str,
        value: float,
        state: State | None,
        operator: OperatorValue | None = None,
    ) -> None:
        c = self.c
        if operator is None and not c.grid_charge.setpoint.applies(helper):
            await c._set_number_value(helper, value, actor_owner="feedin")
            return
        watts = value * self.baseline_scale
        if self._withdraw_pending and not math.isclose(
            self._withdraw_w, watts, rel_tol=0, abs_tol=1e-9
        ):
            return
        pending = self._withdraw_pending
        failed_at = self._withdraw_failed_at
        context = Context(id=self._withdraw_context if pending else None)
        self._withdraw_context = context.id
        self._withdraw_w = watts
        self._withdraw_pending = True
        self._withdraw_failed_at = None
        self._withdraw_owner = operator.context if operator else None
        await c.grid_charge.save()
        if (
            self._operator is operator
            and self.cfg.get(gs.ACTOR) == helper
            and state is c.hass.states.get(helper)
            and (
                operator is None
                or value == 0
                or self._operator_valid
                and c.grid_charge.setpoint.applies(helper)
                and not c.grid_charge.closed
                and not c.actuation_stopped()
            )
        ):
            if not await c._set_number_value(
                helper, value, actor_owner="feedin", context=context
            ):
                self._withdraw_failed_at = dt_util.utcnow()
        else:
            self._withdraw_pending = pending and self._withdraw_pending
            if self._withdraw_pending:
                self._withdraw_failed_at = failed_at
        self._observe_own_commands(c.hass.states.get(helper))

    async def _withdraw(self, helper: str) -> bool:
        c = self.c
        if self._operator:
            return await self._withdraw_operator(helper, self._operator)
        if c._feedin_manual_owns(helper):
            return True
        state = c.hass.states.get(helper)
        actual = c._feedin_actual_power_w(state)
        baseline = self.baseline_w
        readback = self._matching_readback()
        if baseline and self.cfg.get(gs.ACTOR) != helper:
            return False
        if baseline and actual == 0:
            # A separate stop can already have removed the request. Do not
            # raise the helper, even if the acquired idle value was positive.
            if self.unseen_import and helper not in self._counter:
                self._witness(helper)
                if readback:
                    self._witness(readback)
                await self._withdraw_write(helper, 0, state)
            withdrawn = bool(
                self._operator is None
                and readback
                and not self._withdraw_pending
                and (not self.unseen_import or self._reported_since_counter(helper))
                and (
                    readback not in self._counter
                    or self._reported_since_counter(readback)
                )
                and c._feedin_actual_power_w(c.hass.states.get(helper)) == 0
                and self.effective(0)
            )
            if withdrawn:
                c._feedin_last_written_w = 0
            return withdrawn
        at_baseline = _matches_helper(actual, baseline, baseline)
        at_request = _matches_helper(actual, self.request_w, baseline)
        if not at_baseline and not (
            at_request
            or (
                _matches_helper(actual, self.previous_w or baseline, baseline)
                and (
                    not baseline
                    or self.unseen_import
                    and not self.effective(self.request_w)
                )
            )
        ):
            return False
        value = 0.0
        if baseline:
            if (
                c._feedin_setpoint_factor(state) != self.baseline_scale
                or not gs.baseline_supported({gs.BASELINE: baseline}, state)
                or actual is None
                or (not at_baseline and -actual <= baseline)
            ):
                return False
            value = baseline / self.baseline_scale
        if not at_baseline:
            # Positive feedback became visible. A new withdrawal, followed
            # by both confirmations, is required even if we sent one earlier.
            self.unseen_import = bool(
                baseline and self.unseen_import and not at_request
            )
            if self.unseen_import:
                # The earlier request is still visible. The newer write may
                # follow the countermand, so both publications must advance.
                self._witness(helper)
            if readback and (
                baseline or self.pending_since and self.effective(baseline)
            ):
                self._witness(readback)
            await self._withdraw_write(helper, value, state)
        elif self.unseen_import:
            # The old idle value is no receipt for cancellation of an in-flight
            # import. Snapshot both publications before countermanding it.
            if helper not in self._counter:
                self._witness(helper)
                if readback:
                    self._witness(readback)
                await self._withdraw_write(helper, value, state)
            if not readback or not all(
                self._reported_since_counter(e) for e in (helper, readback)
            ):
                return False
        if (
            self._operator is not None
            or self._withdraw_pending
            or not readback
            or (
                readback in self._counter and not self._reported_since_counter(readback)
            )
            or not _matches_helper(
                c._feedin_actual_power_w(c.hass.states.get(helper)), baseline, baseline
            )
            or not self.effective(baseline)
        ):
            return False
        c._feedin_last_written_w = -baseline
        return True

    async def stop(
        self, on_manual: Callable[[], Awaitable[None]] | None = None
    ) -> bool:
        """Protect independently while waiting for ESS to confirm withdrawal."""
        async with self.c._feedin_lock:
            if self.helper:
                await self._report_manual_stop(on_manual)
                withdrawn = await self._withdraw(self.helper)
                operator = self._operator
                # Feedback may arrive while the ESS command is in flight.
                await self._report_manual_stop(on_manual)
                if not withdrawn or operator is not self._operator:
                    if self.override:
                        await self.set_block(True, restoring=True)
                    return False
                self.helper = None
                self.readback = None
                self._awaiting_ess = False
                self.unseen_import = False
                self._request_context = None
                self._withdraw_context = None
                self._operator = None
                self._operator_process = None
                self._operator_valid = False
                self._withdraw_pending = False
                self._withdraw_failed_at = None
                self._withdraw_owner = None
                self._restoring_operator = False
                self.request_w = self.previous_w = self.baseline_w = 0
                self.baseline_scale = 1.0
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

    def _demand(
        self, state: State, scale: float, requested: float, baseline: float
    ) -> float | None:
        try:
            ceiling = float(state.attributes.get("max", 0)) * scale
            step = float(state.attributes.get("step", 1 / scale)) * scale
        except TypeError, ValueError, OverflowError:
            return None
        if not math.isfinite(step) or step <= 0 or not math.isfinite(ceiling):
            return None
        # The idle value lies on the helper step grid, including a shifted minimum.
        maximum = min(requested, ceiling, self.cfg[gs.LIMIT])
        steps = (maximum - baseline) / step
        return baseline + math.floor(steps) * step if math.isfinite(steps) else None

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
            baseline = (
                self.baseline_w
                if self.owns_import
                else c.grid_charge.setpoint.baseline_w
            )
            scale = c._feedin_setpoint_factor(value) or 1
            if baseline:
                if self.owns_import:
                    if scale != self.baseline_scale:
                        return "setpoint"
                elif problem := self.baseline_problem(value, baseline):
                    return problem
            if self.owns_import and self._retain_manual_block():
                # The operator reinstated the inhibit. Retain the more
                # restrictive ordinary state until a new full export dwell.
                return "manual"
            expected = self.request_w if self.owns_import else baseline
            if not _matches_helper(actual, expected, baseline):
                if self.unseen_import and _matches_helper(
                    actual, self.previous_w or baseline, baseline
                ):
                    return "starting"
                return "manual"
            self.unseen_import = False
            if not self.effective(expected):
                if (
                    self.pending_since
                    and (dt_util.utcnow() - self.pending_since).total_seconds()
                    < ACTOR_CONFIRM_TIMEOUT_S
                ):
                    return "starting"
                return "setpoint"
            demand = self._demand(value, scale, requested, baseline)
            if demand is None:
                return "setpoint"
            if demand <= baseline or _matches_helper(-demand, baseline, baseline):
                return "limit"

            def ready() -> bool:
                current = c.hass.states.get(helper)
                return (
                    cfg.get(gs.ACTOR) == helper
                    and not c._feedin_manual_owns(helper)
                    and not c._pending_feedin_stops()
                    and _matches_helper(
                        c._feedin_actual_power_w(current), expected, baseline
                    )
                    and (
                        not baseline
                        or (
                            current is not None
                            and c._feedin_setpoint_factor(current) == scale
                            and gs.baseline_supported({gs.BASELINE: baseline}, current)
                            and self._demand(current, scale, requested, baseline)
                            == demand
                            and self.effective(expected)
                        )
                    )
                )

            self.pending_since = None
            if not self.override:
                self.override = True
                await c.grid_charge.save()
            if not self.active_allowed() or not ready():
                return "protection"
            if not await self.set_block(False, may_release=ready):
                return "starting"
            if not ready():
                return "protection"
            if demand == self.request_w:
                return None
            # Until the new value is confirmed either the last or the new
            # request may be on the wire, including after a crash during save.
            self.previous_w = self.request_w
            self.helper = helper
            self.readback = cfg[gs.READBACK]
            self.baseline_w = baseline
            self.baseline_scale = scale
            self.request_w = demand
            self.pending_since = dt_util.utcnow()
            self.unseen_import = True
            context = Context() if c.grid_charge.setpoint.applies(helper) else None
            previous_context = self._request_context
            self._request_context = context.id if context else None
            self._counter.pop(helper, None)
            self._counter.pop(self.cfg[gs.READBACK], None)
            await c.grid_charge.save()
            if (
                not self.active_allowed()
                or self.charge_blocked() is not False
                or not ready()
            ):
                self.unseen_import = False
                if baseline or context:
                    # The reservation did not reach the service. In particular,
                    # a coincident operator write must not become ours to undo.
                    self.request_w, self.previous_w = self.previous_w, 0
                    self._request_context = previous_context
                    self.pending_since = None
                    if not self.request_w:
                        self.helper = self.readback = None
                        self._operator = None
                        self._operator_process = None
                        self._operator_valid = False
                        self._restoring_operator = False
                return "protection"
            context_arg = {"context": context} if context else {}
            if not await c._set_number_value(
                helper, demand / scale, actor_owner="feedin", **context_arg
            ):
                return "setpoint"
            current = c.hass.states.get(helper)
            if context:
                self._observe_own_commands(current)
            else:
                self.unseen_import = not _matches_helper(
                    c._feedin_actual_power_w(current), demand, baseline
                )
            return "starting"
