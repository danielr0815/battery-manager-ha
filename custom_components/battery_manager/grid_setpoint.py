"""Direct operator input for the shared, signed grid setpoint."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.core import Context, State
from homeassistant.util import dt as dt_util

from . import grid_settings as gs
from .const import ACTOR_CONFIRM_TIMEOUT_S

if TYPE_CHECKING:
    from .grid_charge import GridCharge

HA_PROCESS_ID = uuid4().hex


def signed_watts(state: State | None, scale: float | None) -> float | None:
    if (
        state is None
        or scale is None
        or state.attributes.get("assumed_state")
        or state.attributes.get("restored")
    ):
        return None
    try:
        watts = float(state.state) * scale
    except ValueError:
        return None
    return watts if math.isfinite(watts) else None


def journal_timestamp(raw: Any) -> datetime | None:
    if not isinstance(raw, str):
        return None
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else None


@dataclass(frozen=True)
class OperatorValue:
    watts: float
    scale: float
    context: str

    def matches(self, state: State | None, scale: float | None) -> bool:
        value = signed_watts(state, scale)
        return (
            state is not None
            and state.context.id == self.context
            and scale == self.scale
            and value is not None
            and math.isclose(value, self.watts, rel_tol=0, abs_tol=1e-9)
        )

    @classmethod
    def load(cls, raw: Any) -> OperatorValue | None:
        if not isinstance(raw, dict):
            return None
        watts, scale, context = (raw.get(key) for key in ("watts", "scale", "context"))
        if (
            isinstance(watts, (float, int))
            and not isinstance(watts, bool)
            and math.isfinite(watts)
            and scale in (1, 1000)
            and isinstance(context, str)
            and context
        ):
            return cls(watts, scale, context)
        return None


class GridSetpoint:
    def __init__(self, grid: GridCharge) -> None:
        self.grid = grid
        self.c = grid.c
        self.cfg = grid.cfg
        self._baseline_scope = self._baseline_binding()
        self._manual_scope = self._manual_binding()
        self._learned: OperatorValue | None = None
        self._manual: OperatorValue | None = None
        self._until: date | None = None
        self._return_command: OperatorValue | None = None
        self._return_replacement: OperatorValue | None = None
        self._return_revoked = False
        self._return_arrived = False
        self._return_finishes_manual = False
        self._return_process: str | None = None
        self._return_source: OperatorValue | None = None
        self._return_failed_at: datetime | None = None
        self._return_allowed = False
        self._last_input: State | None = None
        self._startup_reports: list[State | None] = []

    def applies(self, entity: str) -> bool:
        return (
            self.grid.configured
            and not self.grid.invalidated
            and self.cfg.get(gs.ACTOR) == entity
            and entity.startswith("input_number.")
            and self._baseline_scope == self._baseline_binding()
        )

    def _baseline_binding(self) -> dict[str, Any]:
        return {gs.ACTOR: self.cfg.get(gs.ACTOR), gs.BASELINE: gs.baseline(self.cfg)}

    def _manual_binding(self) -> dict[str, Any]:
        return {
            **self._baseline_binding(),
            **{key: self.cfg.get(key) for key in (gs.ENABLE, gs.TAKEOVER, gs.LIMIT)},
        }

    @property
    def baseline_w(self) -> float:
        entity = self.cfg.get(gs.ACTOR)
        if entity and self.applies(entity) and (learned := self._learned):
            state = self.c.hass.states.get(entity)
            if state is None or self.c._feedin_setpoint_factor(state) == learned.scale:
                return learned.watts
        return gs.baseline(self.cfg)

    def supports(self, watts: float, state: State | None) -> bool:
        return gs.whole_watt_target(watts, state) and (
            not self.grid.enabled or watts < self.cfg.get(gs.LIMIT, 0)
        )

    def manual_owns(self, entity: str) -> bool:
        return (
            self.applies(entity)
            and (self._manual is not None or self._return_command is not None)
            and self._manual_scope == self._manual_binding()
        )

    def snapshot(self) -> dict[str, Any]:
        if (
            self._learned is None
            and self._manual is None
            and self._return_command is None
        ):
            return {}
        result: dict[str, Any] = {"baseline_binding": self._baseline_scope}
        if self._learned:
            result["learned"] = asdict(self._learned)
        if self._manual and self._until:
            result["manual_binding"] = self._manual_scope
            result["manual"] = asdict(self._manual)
            result["until"] = self._until.isoformat()
            result["return_allowed"] = self._return_allowed
        if self._return_command:
            result["manual_binding"] = self._manual_scope
            result["return_command"] = asdict(self._return_command)
            result["return_process"] = self._return_process
            result["return_revoked"] = self._return_revoked
            result["return_arrived"] = self._return_arrived
            result["return_finishes_manual"] = self._return_finishes_manual
            if self._return_source:
                result["return_source"] = asdict(self._return_source)
            if self._return_failed_at:
                result["return_failed_at"] = self._return_failed_at.isoformat()
            if self._return_replacement:
                result["return_replacement"] = asdict(self._return_replacement)
        return result

    def restore(self, raw: Any) -> None:
        reports = self._startup_reports
        self._startup_reports = []
        entity = self.cfg.get(gs.ACTOR)
        if (
            not entity
            or not entity.startswith("input_number.")
            or not isinstance(raw, dict)
            or raw.get("baseline_binding") != self._baseline_binding()
        ):
            return
        if (
            self._learned is None
            and (learned := OperatorValue.load(raw.get("learned")))
            and learned.watts >= 0
            and float(learned.watts).is_integer()
        ):
            self._learned = learned
        if (
            not self.applies(entity)
            or raw.get("manual_binding") != self._manual_binding()
        ):
            return
        self._return_command = OperatorValue.load(raw.get("return_command"))
        self._return_replacement = OperatorValue.load(raw.get("return_replacement"))
        self._return_revoked = raw.get("return_revoked") is True
        self._return_arrived = raw.get("return_arrived") is True
        self._return_finishes_manual = raw.get("return_finishes_manual") is True
        process = raw.get("return_process")
        self._return_process = process if isinstance(process, str) else None
        self._return_source = OperatorValue.load(raw.get("return_source"))
        self._return_failed_at = journal_timestamp(raw.get("return_failed_at"))
        if self._last_input is not None:
            if self._return_command:
                self._restore_pending_after_startup_input(
                    entity, self._last_input, reports
                )
            return
        if manual := OperatorValue.load(raw.get("manual")):
            try:
                self._until = date.fromisoformat(raw["until"])
            except KeyError, TypeError, ValueError:
                return
            self._manual = manual
            self._return_allowed = (
                manual.watts < 0 and raw.get("return_allowed") is True
            )

    def _restore_pending_after_startup_input(
        self, entity: str, latest: State, reports: list[State | None]
    ) -> None:
        def own(report: State | None) -> bool:
            return self._return_report(report, self.c._feedin_setpoint_factor(report))

        # A listener can receive both the earlier receipt and newer edits
        # before this coordinator opens the journal during a reload.
        index = next(
            (i for i, report in enumerate(reports) if report is latest), len(reports)
        )
        if any(own(report) for report in reports[:index]):
            self._clear_return()
            return
        following = reports[index + 1 :]
        self._return_revoked = True
        self._return_arrived |= any(own(report) for report in following)
        current = self.c.hass.states.get(entity)
        scale = self.c._feedin_setpoint_factor(current)
        learned = self._learned
        self._return_replacement = (
            learned
            if learned
            and learned.matches(latest, scale)
            and learned.matches(current, scale)
            and all(
                own(report) or learned.matches(report, scale) for report in following
            )
            else None
        )

    def observe(self, entity: str, state: State | None, previous: State | None) -> bool:
        if not self.applies(entity) or self.c.actuation_stopped():
            return False
        if state is not None and state is self._last_input:
            return True
        if not self.grid._journal_loaded:
            if not self._startup_reports and previous is not None:
                self._startup_reports.append(previous)
            self._startup_reports.append(state)
        scale = self.c._feedin_setpoint_factor(state)
        value = signed_watts(state, scale)
        old = signed_watts(previous, scale)
        if (
            state is not None
            and scale is not None
            and value is not None
            and old is not None
            and old != value
            and self.c._feedin_setpoint_factor(previous) == scale
            and state.context.user_id is not None
            and state.context.parent_id is None
        ):
            self._last_input = state
            rounded = float(round(value))
            valid = (
                value >= 0
                and math.isclose(value, rounded, rel_tol=0, abs_tol=1e-9)
                and self.supports(rounded, state)
            )
            operator = OperatorValue(
                rounded if valid else value, scale, state.context.id
            )
            if self._return_command:
                if self._return_report(previous, scale):
                    self._clear_return()
                else:
                    self._return_revoked = True
                    self._return_replacement = operator if valid else None
            if valid:
                self._learned = operator
                self._clear_manual()
            else:
                self._manual = operator
                self._manual_scope = self._manual_binding()
                self._until = dt_util.as_local(state.last_updated).date() + timedelta(
                    days=1
                )
                self._return_allowed = value < 0
            self.grid.manual_input(entity, state, operator, valid)
            return True
        self.grid.control.observe_operator_feedback(entity, state)
        own_return = self._return_report(state, scale)
        if own_return:
            self._return_arrived = True
            self.grid.schedule_tick()
        elif (
            self._return_command
            and not (self._manual and self._manual.matches(state, scale))
            and not (
                self._return_replacement
                and self._return_replacement.matches(state, scale)
            )
        ):
            self._return_revoked = True
            self._return_replacement = None
            self.grid.schedule_tick()
        if (
            self._manual
            and self._return_allowed
            and not self._manual.matches(state, scale)
            and not own_return
        ):
            # A foreign observation also revokes permission if the old number
            # later reappears. A restart can only tighten this check.
            self._return_allowed = False
            self.grid.schedule_tick()
        return False

    def end_manual(self) -> None:
        if self._manual is not None:
            self._until = dt_util.now().date()
            self.grid.schedule_tick()

    def _clear_manual(self) -> None:
        self._manual = None
        self._until = None
        self._return_allowed = False

    def _clear_return(self) -> None:
        self._return_command = None
        self._return_replacement = None
        self._return_revoked = False
        self._return_arrived = False
        self._return_finishes_manual = False
        self._return_process = None
        self._return_source = None
        self._return_failed_at = None

    def _return_report(self, state: State | None, scale: float | None) -> bool:
        command = self._return_command
        value = signed_watts(state, scale)
        return (
            command is not None
            and state is not None
            and command.context in (state.context.id, state.context.parent_id)
            and scale == command.scale
            and value is not None
            and math.isclose(value, command.watts, rel_tol=0, abs_tol=1e-9)
        )

    async def reconcile(self, now: date) -> None:
        due = self._until is not None and now >= self._until
        if not due and self._return_command is None:
            return
        entity = self.cfg.get(gs.ACTOR)
        if not entity or not self.manual_owns(entity):
            self._clear_manual()
            self._clear_return()
            return
        async with self.c._feedin_lock:
            if not self.manual_owns(entity):
                return
            state = self.c.hass.states.get(entity)
            scale = self.c._feedin_setpoint_factor(state)
            if self._return_command:
                await self._settle_return(entity, state, scale)
                return
            manual = self._manual
            if manual is None or self._until is None or now < self._until:
                return
            baseline = self.baseline_w
            if (
                not self._return_allowed
                or not manual.matches(state, scale)
                or not self.supports(baseline, state)
            ):
                self._clear_manual()
                return
            if self._may_write(entity):
                await self._send_return(
                    entity, state, baseline, manual.scale, finishes_manual=True
                )

    def _may_write(self, entity: str) -> bool:
        return (
            self.manual_owns(entity)
            and not self.c.actuation_stopped()
            and not self.grid.closed
            and not self.grid.control.owns_import
            and not self.c._feedin_entity_export_open(entity)
        )

    async def _settle_return(
        self, entity: str, state: State | None, scale: float | None
    ) -> None:
        command = self._return_command
        assert command is not None
        if not self._return_report(state, scale):
            if (
                self._return_arrived
                or self._return_process is not None
                and self._return_process != HA_PROCESS_ID
            ) and signed_watts(state, scale) is not None:
                self._clear_return()
            elif (
                not self._return_revoked
                and self._return_failed_at is not None
                and (dt_util.utcnow() - self._return_failed_at).total_seconds()
                >= ACTOR_CONFIRM_TIMEOUT_S
                and self._return_source is not None
                and self._return_source.matches(state, scale)
                and self._may_write(entity)
            ):
                await self._write_return(entity, state, command)
            return
        if not self._return_revoked:
            self._complete_return(command.watts)
            return
        if not self._may_write(entity):
            return
        replacement = self._return_replacement
        target = (
            replacement.watts
            if replacement
            and replacement.scale == scale
            and self.supports(replacement.watts, state)
            else 0.0
        )
        if math.isclose(command.watts, target, rel_tol=0, abs_tol=1e-9):
            self._complete_return(target)
        elif self.supports(target, state):
            await self._send_return(
                entity, state, target, command.scale, finishes_manual=False
            )

    async def _send_return(
        self,
        entity: str,
        source: State | None,
        target: float,
        scale: float,
        *,
        finishes_manual: bool,
    ) -> None:
        context = Context()
        command = OperatorValue(target, scale, context.id)
        value = signed_watts(source, scale)
        if source is None or value is None:
            return
        manual = self._manual
        self._clear_return()
        self._return_command = command
        self._return_process = HA_PROCESS_ID
        self._return_source = OperatorValue(value, scale, source.context.id)
        self._return_finishes_manual = finishes_manual
        dispatched = await self._write_return(entity, source, command)
        if (
            not dispatched
            and finishes_manual
            and self._manual is manual
            and not self._return_allowed
        ):
            self._clear_manual()

    async def _write_return(
        self, entity: str, source: State | None, command: OperatorValue
    ) -> bool:
        failed_at = self._return_failed_at
        self._return_failed_at = None
        await self.grid.save()
        current = self.c.hass.states.get(entity)
        if self._return_command is not command:
            return False
        if (
            self._return_revoked
            or not self._may_write(entity)
            or current is not source
            or (self._return_finishes_manual and not self._return_allowed)
            or not self.supports(command.watts, current)
        ):
            if failed_at is None:
                self._clear_return()
            else:
                self._return_failed_at = failed_at
            return False
        written = await self.c._set_number_value(
            entity,
            command.watts / command.scale,
            actor_owner="feedin",
            context=Context(id=command.context),
        )
        current = self.c.hass.states.get(entity)
        if self._return_command is not command:
            return True
        if self._return_report(current, self.c._feedin_setpoint_factor(current)):
            self._received_return(command)
        elif not written:
            self._return_failed_at = dt_util.utcnow()
        return True

    def _received_return(self, command: OperatorValue) -> None:
        self._return_arrived = True
        if self._return_revoked:
            self.grid.schedule_tick()
        else:
            self._complete_return(command.watts)

    def _complete_return(self, baseline: float) -> None:
        self.c._feedin_last_written_w = -baseline
        self.c._feedin_last_write_at = None
        self.c._feedin_adopted = True
        self.c._save_persistent_state()
        if self._return_finishes_manual and not self._return_revoked:
            self._clear_manual()
        self._clear_return()
