"""Live evidence chain for the 24 V source overlap and final OFF permission."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import async_track_state_report_event

from .actor_ownership import SUPPLY_OWNER
from .const import (
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_RESERVE_GRID_ENTITY,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_ACTIVATE_SOC,
    CONF_SUPPORT_DC24_RECOVERY_SOC,
)
from .rail_feedback import RAIL_REPORT_MAX_AGE
from .source_health import soc_percent

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

GRID_REPORT_MAX_AGE = timedelta(seconds=30)


def grid_report_value(state: State | None) -> bool | None:
    if (
        state is None
        or state.attributes.get("assumed_state")
        or state.attributes.get("restored")
    ):
        return None
    value = state.state.lower()
    if value in ("on", "ac_input_1", "ac_input_2"):
        return True
    if value in ("off", "disconnected", "not_connected"):
        return False
    return None


def inverter_report_confirms(state: State | None, target: bool | float) -> bool:
    if (
        state is None
        or state.attributes.get("assumed_state")
        or state.attributes.get("restored")
    ):
        return False
    if isinstance(target, bool):
        return state.state == ("on" if target else "off")
    try:
        return abs(float(state.state) - target) < 0.1
    except ValueError:
        return False


@dataclass(slots=True)
class RailOverlap:
    """Continuous proofs for one make-before-break attempt.

    Registration is scoped to the interval between confirmed ON and the end
    of the OFF service. No later event can backfill a missing report.
    """

    owner: BatteryManagerCoordinator
    first_on: str
    grid_entity: str | None
    proof: tuple[bool, datetime, datetime]
    may_remove: Callable[[], bool] | None
    require_inverter_block: bool
    soc_entity: str | None = field(init=False)
    soc_limits: tuple[float, ...] = field(init=False)
    target_feedback: str | None = field(init=False)
    target_is_knx: bool = field(init=False)
    target_entity: str = field(init=False)
    guard_entities: set[str] = field(init=False)
    inverter_limit: str | None = field(init=False)
    inverter_switch: str | None = field(init=False)
    inverter_targets: dict[str, bool | float] = field(default_factory=dict, init=False)
    inverter_proofs: dict[str, State | None] = field(init=False)
    interrupted: bool = field(default=False, init=False)
    grid_interrupted: bool = field(default=False, init=False)
    inverter_block_interrupted: bool = field(default=False, init=False)
    feedback_interrupted: bool = field(default=False, init=False)
    last_target_report: datetime = field(init=False)
    last_target_state: State | None = field(init=False)
    grid_witness: State | None = field(init=False)
    last_grid_report: datetime | None = field(init=False)

    def prepare(self, activate: bool) -> bool:
        self.soc_entity = self.owner.raw_config.get(CONF_SOC_ENTITY)
        self.soc_limits = tuple(
            float(self.owner.raw_config[key])
            for key in (
                "battery_min_soc_percent",
                "inverter_min_soc_percent",
                CONF_SUPPORT_DC24_ACTIVATE_SOC,
                CONF_SUPPORT_DC24_RECOVERY_SOC,
            )
            if self.owner.raw_config.get(key) is not None
        )

        self.target_feedback = self.owner.rail_feedback.binding(self.first_on)
        self.target_is_knx = "@" in (self.target_feedback or "")
        self.target_entity = self.target_feedback or self.first_on
        self.guard_entities = {
            entity
            for entity in (
                self.target_entity,
                self.grid_entity,
                self.soc_entity,
            )
            if entity and "@" not in entity
        }
        self.guard_entities.add(self.first_on)
        self.inverter_limit = self.owner.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        self.inverter_switch = self.owner.raw_config.get(CONF_INVERTER_BLOCK_SWITCH)
        if self.require_inverter_block:
            if not self.inverter_limit:
                return False
            self.inverter_targets[self.inverter_limit] = 0.0
            if self.inverter_switch:
                self.inverter_targets[self.inverter_switch] = True
            self.guard_entities.update(self.inverter_targets)
        self.inverter_proofs = {
            entity: self.owner.hass.states.get(entity)
            for entity in self.inverter_targets
        }
        if any(
            not inverter_report_confirms(state, self.inverter_targets[entity])
            for entity, state in self.inverter_proofs.items()
        ):
            return False
        self.last_target_report = self.proof[1]
        self.last_target_state = (
            None
            if self.target_is_knx
            else self.owner.hass.states.get(self.target_entity)
        )
        # A report renewed after expiry cannot backfill a gap. Retain the
        # complete chain through the durable OFF booking, as for the target.
        self.grid_witness = (
            self.owner.hass.states.get(self.grid_entity)
            if self.grid_entity and self.owner._reserve_grid_available() is True
            else None
        )
        if activate and self.grid_entity and self.grid_witness is None:
            return False
        self.last_grid_report = (
            self.grid_witness.last_reported if self.grid_witness else None
        )
        return True

    def soc_region(self, state: State) -> tuple[bool, ...] | None:
        value = soc_percent(state)
        return (
            None
            if value is None
            else tuple(value <= bound for bound in self.soc_limits)
        )

    def observe_grid(
        self,
        old: State | None,
        new: State | None,
        previous: datetime | None,
        reported: datetime | None,
    ) -> None:
        if (
            old is None
            or new is None
            or old is not self.grid_witness
            or previous is None
            or reported is None
            or previous != self.last_grid_report
            or not timedelta(0) <= reported - previous <= GRID_REPORT_MAX_AGE
            or old.state != new.state
            or grid_report_value(new) is not True
        ):
            self.grid_interrupted = True
            return
        self.grid_witness, self.last_grid_report = new, reported

    @callback
    def observe_grid_report(self, event: Event[EventStateReportedData]) -> None:
        state = event.data["new_state"]
        self.observe_grid(
            state,
            state,
            event.data["old_last_reported"],
            event.data["last_reported"],
        )

    def observe_target(
        self,
        old: State,
        new: State,
        previous: datetime,
        reported: datetime,
    ) -> None:
        if (
            old is not self.last_target_state
            or previous != self.last_target_report
            or not timedelta(0) <= reported - previous <= RAIL_REPORT_MAX_AGE
            or new.state != "on"
            or new.attributes.get("assumed_state")
            or new.attributes.get("restored")
        ):
            self.feedback_interrupted = True
            return
        self.last_target_report = reported
        self.last_target_state = new

    @callback
    def observe_target_report(self, event: Event[EventStateReportedData]) -> None:
        # Repeated reports update HA's state object in place. The event
        # preserves the exact times of this link even if it is queued.
        state = event.data["new_state"]
        self.observe_target(
            state,
            state,
            event.data["old_last_reported"],
            event.data["last_reported"],
        )

    @callback
    def observe_guard(self, event: Event[EventStateChangedData]) -> None:
        old = event.data["old_state"]
        new = event.data["new_state"]
        entity = event.data["entity_id"]
        if entity == self.grid_entity and self.grid_witness is not None:
            self.observe_grid(
                old,
                new,
                old.last_reported if old is not None else None,
                new.last_updated if new is not None else None,
            )
        if entity in self.inverter_targets:
            if inverter_report_confirms(new, self.inverter_targets[entity]):
                self.inverter_proofs[entity] = new
            else:
                self.inverter_block_interrupted = True
            return
        if not self.target_is_knx and entity == self.target_entity:
            if old is None or new is None:
                self.feedback_interrupted = True
            else:
                self.observe_target(old, new, old.last_reported, new.last_updated)
            return
        if entity == self.first_on and self.target_is_knx:
            if new is None or new.state not in ("on", "off"):
                self.interrupted = True
                self.owner.rail_feedback.invalidate_connection(self.first_on)
            return
        if (
            event.data["entity_id"] == self.soc_entity
            and old is not None
            and new is not None
        ):
            self.interrupted |= self.soc_region(old) != self.soc_region(new) or (
                self.may_remove is not None and not self.may_remove()
            )
            return
        self.interrupted |= (
            old is None
            or new is None
            or old.state != new.state
            or bool(old.attributes.get("assumed_state"))
            != bool(new.attributes.get("assumed_state"))
            or bool(old.attributes.get("restored"))
            != bool(new.attributes.get("restored"))
        )

    def may_dispatch(self) -> bool:
        self.grid_interrupted |= (
            self.owner.raw_config.get(CONF_RESERVE_GRID_ENTITY) != self.grid_entity
        )
        if self.grid_entity and self.grid_witness is not None:
            self.grid_interrupted |= (
                self.owner.hass.states.get(self.grid_entity) is not self.grid_witness
                or self.grid_witness.last_reported != self.last_grid_report
                or self.owner._reserve_grid_available() is not True
            )
        # Identical reports preserve HA's state object. Any replacement
        # needs the matching event to prove validity and advance the proof.
        self.inverter_block_interrupted |= self.require_inverter_block and (
            self.owner.raw_config.get(CONF_INVERTER_LIMIT_ENTITY) != self.inverter_limit
            or self.owner.raw_config.get(CONF_INVERTER_BLOCK_SWITCH)
            != self.inverter_switch
            or any(
                self.owner.hass.states.get(entity) is not witness
                for entity, witness in self.inverter_proofs.items()
            )
        )
        current = self.owner.rail_feedback.report(self.first_on)
        # KNX records continuity on each telegram. For HA entities the
        # latest report must already be part of the observed chain.
        if (
            current is None
            or not current[0]
            or self.owner.rail_feedback.binding(self.first_on) != self.target_feedback
            or (
                current[2] != self.proof[2]
                if self.target_is_knx
                else (
                    current[1] != self.last_target_report
                    or self.owner.hass.states.get(self.target_entity)
                    is not self.last_target_state
                )
            )
        ):
            self.feedback_interrupted = True
            return False
        return (
            not self.interrupted
            and not self.grid_interrupted
            and not self.inverter_block_interrupted
            and not self.feedback_interrupted
            and self.owner._switch_entity_owned(self.first_on, True, SUPPLY_OWNER)
            and (self.may_remove is None or self.may_remove())
        )

    async def transfer(
        self,
        then_off: str,
        delay_s: float,
        listen: Callable[
            [HomeAssistant, set[str], Callable[[Event[EventStateChangedData]], None]],
            Callable[[], None],
        ],
        *,
        command_context: Context | None = None,
    ) -> bool:
        unsub = listen(self.owner.hass, self.guard_entities, self.observe_guard)
        unsub_report = (
            None
            if self.target_is_knx
            else async_track_state_report_event(
                self.owner.hass, self.target_entity, self.observe_target_report
            )
        )
        unsub_grid_report = (
            async_track_state_report_event(
                self.owner.hass, self.grid_entity, self.observe_grid_report
            )
            if self.grid_entity and self.grid_witness is not None
            else None
        )
        try:
            await asyncio.sleep(delay_s)
            if not self.may_dispatch():
                return False
            if not await self.owner._switch_entity(
                then_off,
                False,
                actor_owner=SUPPLY_OWNER,
                may_dispatch=self.may_dispatch,
                context=command_context,
            ):
                return False
        finally:
            unsub()
            if unsub_report is not None:
                unsub_report()
            if unsub_grid_report is not None:
                unsub_grid_report()
            if (
                self.grid_interrupted
                or self.inverter_block_interrupted
                or self.feedback_interrupted
            ):
                self.owner._schedule_replan()
        pending_off = self.owner._supply_actor_requests.get(then_off)
        return (
            self.owner._entity_tristate(self.first_on) is True
            and self.owner._entity_tristate(then_off) is False
            and (pending_off is None or pending_off.state in ("confirmed", "on_unmet"))
            and (self.may_remove is None or self.may_remove())
        )
