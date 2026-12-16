"""Confirmed PSU phases shared by rolling plans, diagnostics and restoration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, TypedDict

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DCDC_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator
    from .live_ac import LiveACEnvelope

# October 18: market replanning reversed confirmed sources after 2:19/2:22 min.
# This binds economic placement, not protection/PV or a device retry timeout.
ECONOMIC_PHASE_SECONDS = 30 * 60
_SOURCES = (("dc24", CONF_SUPPORT_DC24_SWITCH), ("dc48", CONF_SUPPORT_DC48_SWITCH))


class _PhasePayload(TypedDict):
    enabled: bool
    confirmed_at: str
    binding: list[str | None]


class _StorePayload(TypedDict):
    schema_version: int
    sources: dict[str, _PhasePayload]


class _PhaseDiagnostic(TypedDict):
    confirmed_at: str
    enabled: bool
    economic_until: str | None


@dataclass(frozen=True)
class _Phase:
    enabled: bool
    confirmed_at: datetime
    binding: tuple[str | None, str | None]


@dataclass(frozen=True)
class _ConfirmedActor:
    entity: str
    feedback: str | None
    since: datetime


@dataclass
class _PlanHandover:
    envelope: LiveACEnvelope
    revision: int
    until: datetime
    sources: dict[str, tuple[_ConfirmedActor, ...]]
    cancel_timer: Callable[[], None] | None = None


class _SwitchDiagnostic(TypedDict):
    enabled: bool
    confirmed_at: str
    reason: str


class SourcePhases:
    def __init__(self, owner: BatteryManagerCoordinator) -> None:
        self.owner = owner
        self._phases: dict[str, _Phase] = {}
        self._pending: dict[str, tuple[bool, str]] = {}
        self.last_switch: dict[str, _SwitchDiagnostic] = {}
        self._handover: _PlanHandover | None = None
        self.handover_tasks: set[asyncio.Task[None]] = set()

    def publish_handover(self, envelope: LiveACEnvelope | None, seconds: float) -> None:
        """Bind the absolute deadline to this publication and its DC requests."""
        if (
            self._handover is not None
            and envelope is self._handover.envelope
            and self._handover_current(self._handover)
        ):
            return
        self.cancel_handover()
        if (
            envelope is None
            or not envelope.config.support.coordinated
            or not any(envelope.dc_sources)
            or envelope.expires <= dt_util.utcnow()
            or seconds <= 0
        ):
            return
        self._handover = _PlanHandover(
            envelope,
            self.owner.live_ac.plan_revision,
            envelope.expires + timedelta(seconds=min(seconds, 60)),
            {},
        )
        self.observe_handover()

    def cancel_handover(self) -> None:
        handover, self._handover = self._handover, None
        if handover is not None and handover.cancel_timer is not None:
            handover.cancel_timer()

    def _handover_current(self, handover: _PlanHandover) -> bool:
        c = self.owner
        return (
            self._handover is handover
            and not c._actuation_shutdown
            and c.raw_config.get(CONF_RESERVE_MODE) == "active"
            and bool(c.raw_config.get(CONF_INVERTER_LIMIT_ENTITY))
            and c.live_ac.envelope is handover.envelope
            and c.live_ac.plan_revision == handover.revision
        )

    def _actor_proof(self, entity: str | None, on: bool) -> _ConfirmedActor | None:
        c = self.owner
        if not entity or c._entity_tristate(entity) is not on:
            return None
        command = c._supply_actor_requests.get(entity)
        if command is not None and (
            command.state != "confirmed" or command.desired is not on
        ):
            return None
        binding = c.rail_feedback.binding(entity)
        if c.rail_feedback.is_rail_actor(entity):
            report = c.rail_feedback.report(entity)
            return _ConfirmedActor(entity, binding, report[2]) if report else None
        state = c.hass.states.get(entity)
        return _ConfirmedActor(entity, binding, state.last_changed) if state else None

    def _source_proof(self, key: str, conf: str) -> tuple[_ConfirmedActor, ...] | None:
        c = self.owner
        if (
            c.support_handed_over(key)
            or c._support_handover_changes[key] > c._published_support_handover_revision
            or not c._support_state[key]
            or (psu := self._actor_proof(c.raw_config.get(conf), True)) is None
        ):
            return None
        if key == "dc48":
            return (psu,)
        if (
            not c.raw_config.get(CONF_RESERVE_TRANSFER_VERIFIED)
            or c._unconfirmed_dcdc_off
            or (
                converter := self._actor_proof(
                    c.raw_config.get(CONF_DCDC_SWITCH), False
                )
            )
            is None
            or (psu.feedback or psu.entity) == (converter.feedback or converter.entity)
        ):
            return None
        return (psu, converter)

    def observe_handover(self) -> None:
        """Include confirmations completed while this plan still has authority."""
        handover = self._handover
        if (
            handover is None
            or not self._handover_current(handover)
            or dt_util.utcnow() >= handover.envelope.expires
        ):
            return
        handover.sources = {
            key: proof
            for (key, conf), wanted in zip(
                _SOURCES, handover.envelope.dc_sources, strict=True
            )
            if wanted and (proof := self._source_proof(key, conf)) is not None
        }
        if handover.sources and handover.cancel_timer is None:
            self._arm_handover_timer(handover)

    def _arm_handover_timer(self, handover: _PlanHandover) -> None:
        @callback
        def ended(_now: datetime) -> None:
            handover.cancel_timer = None
            if self._handover_current(handover):
                c = self.owner
                task = c.entry.async_create_background_task(
                    c.hass,
                    self._reevaluate_handover(handover),
                    name="battery_manager_dc_plan_handover_end",
                )
                self.handover_tasks.add(task)
                task.add_done_callback(self.handover_tasks.discard)

        handover.cancel_timer = async_track_point_in_utc_time(
            self.owner.hass, ended, handover.until
        )

    async def _reevaluate_handover(self, handover: _PlanHandover) -> None:
        from .coordinated_supply import execute_coordinated_support, protection_targets

        if not self._handover_current(handover):
            return
        c = self.owner
        now = dt_util.now()
        config = c.build_system_config()
        desired = protection_targets(c, config, c._get_soc(now), now)
        await execute_coordinated_support(
            c, desired, False, config, now, expected_envelope=handover.envelope
        )

    def handover_sources(self, now: datetime) -> dict[str, bool]:
        handover = self._handover
        c = self.owner
        if (
            handover is None
            or not self._handover_current(handover)
            or not handover.envelope.expires <= now < handover.until
        ):
            return {}
        soc = c.hass.states.get(c.raw_config[CONF_SOC_ENTITY])
        if (
            c._reserve_grid_available() is not True
            or soc is None
            or soc.attributes.get("assumed_state")
            or soc.attributes.get("restored")
            or c.voltage_gate._soc(now) is None
            or not c.published_pv_authority_valid()
            or not c.voltage_gate.coordinate_permission_valid(
                handover.envelope.soc_coordinate
            )
        ):
            handover.sources.clear()
            return {}
        for key, conf in _SOURCES:
            if (
                key in handover.sources
                and self._source_proof(key, conf) != handover.sources[key]
            ):
                del handover.sources[key]
        return dict.fromkeys(handover.sources, True)

    def handover_deadline(self) -> str | None:
        handover = self._handover
        return handover.until.isoformat() if handover is not None else None

    def _binding(self, key: str, conf: str) -> tuple[str | None, str | None]:
        cfg = self.owner.raw_config
        return cfg.get(conf), cfg.get(CONF_DCDC_SWITCH) if key == "dc24" else None

    def requested(self, entity: str, target: bool) -> None:
        if self.owner._entity_tristate(entity) is not target:
            diag = self.owner._coordinated_support_diag
            key = next(
                (
                    key
                    for key, conf in _SOURCES
                    if self.owner.raw_config.get(conf) == entity
                ),
                None,
            )
            # Voltage/PV can release hardware while its economic request stays
            # ON. Before the first plan, actions also have only protection
            # authority, so their confirmations cannot establish economic dwell.
            economic = bool(
                key is not None
                and not self.owner._support_manual[key]
                and not diag.get("pv_priority")
                and not diag.get("dc_expired_fallback")
                and not diag.get("initial_protection")
                and diag.get("requested", {}).get(key, target) is target
            )
            reason = diag.get("reason")
            if not reason or reason == "settled":
                reason = (
                    diag.get("source_switch_reasons", {}).get(key or "dc24")
                    or "source_request"
                )
            self._pending[entity] = economic, reason
            if not target and key is not None and self._handover is not None:
                self._handover.sources.pop(key, None)
        else:
            self._pending.pop(entity, None)

    def clear(self, key: str, entity: str) -> None:
        """Retire the previous owner's dwell and confirmation evidence."""
        self._phases.pop(key, None)
        self.last_switch.pop(key, None)
        if self._handover is not None:
            self._handover.sources.pop(key, None)
        self.cancel_request(entity)

    def cancel_request(self, entity: str) -> None:
        self._pending.pop(entity, None)

    def confirmed(self, entity: str, target: bool, now: datetime) -> bool:
        if entity not in self._pending:
            return False
        economic, reason = self._pending.pop(entity)
        confirmed_at = dt_util.as_utc(now)
        if entity == self.owner.raw_config.get(CONF_DCDC_SWITCH):
            self.last_switch["dcdc"] = {
                "enabled": target,
                "confirmed_at": confirmed_at.isoformat(),
                "reason": reason,
            }
            self.owner._coordinated_support_diag["last_source_switch"] = dict(
                self.last_switch
            )
        for key, conf in _SOURCES:
            if self.owner.raw_config.get(conf) == entity:
                self.last_switch[key] = {
                    "enabled": target,
                    "confirmed_at": confirmed_at.isoformat(),
                    "reason": reason,
                }
                self.owner._coordinated_support_diag["last_source_switch"] = dict(
                    self.last_switch
                )
                if not economic:
                    self._phases.pop(key, None)
                    self.owner._save_persistent_state()
                    return True
                self._phases[key] = _Phase(
                    target, confirmed_at, self._binding(key, conf)
                )
                self.owner._save_persistent_state()
                return True
        return False

    def deadlines(self, now: datetime) -> tuple[float, float]:
        result = []
        for key, conf in _SOURCES:
            phase = self._phases.get(key)
            entity = self.owner.raw_config.get(conf)
            valid = (
                phase is not None
                and entity is not None
                and phase.binding == self._binding(key, conf)
                and not self.owner._support_manual[key]
                and self.owner._entity_tristate(entity) is phase.enabled
                and self.owner._support_state[key] is phase.enabled
            )
            until = (
                phase.confirmed_at + timedelta(seconds=ECONOMIC_PHASE_SECONDS)
                if phase is not None
                else now
            )
            result.append(until.timestamp() if valid and now < until else 0.0)
        return result[0], result[1]

    def export(self) -> _StorePayload:
        return {
            "schema_version": 1,
            "sources": {
                key: {
                    "enabled": phase.enabled,
                    "confirmed_at": phase.confirmed_at.isoformat(),
                    "binding": list(phase.binding),
                }
                for key, phase in self._phases.items()
            },
        }

    def restore(self, value: object, now: datetime) -> None:
        self._phases.clear()
        if not isinstance(value, dict) or value.get("schema_version") != 1:
            return
        sources = value.get("sources")
        if not isinstance(sources, dict):
            return
        for key, conf in _SOURCES:
            source = sources.get(key)
            if not isinstance(source, dict):
                continue
            raw = source.get("confirmed_at")
            at = dt_util.parse_datetime(raw) if isinstance(raw, str) else None
            if (
                at is None
                or at.tzinfo is None
                or not isinstance(source.get("enabled"), bool)
                or source.get("binding") != list(self._binding(key, conf))
                or not 0 <= (now - at).total_seconds() < ECONOMIC_PHASE_SECONDS
            ):
                continue
            self._phases[key] = _Phase(
                source["enabled"], dt_util.as_utc(at), self._binding(key, conf)
            )

    def diagnostic(self, now: datetime) -> dict[str, _PhaseDiagnostic]:
        deadlines = self.deadlines(now)
        return {
            key: {
                "confirmed_at": phase.confirmed_at.isoformat(),
                "enabled": phase.enabled,
                "economic_until": datetime.fromtimestamp(until, dt_util.UTC).isoformat()
                if until
                else None,
            }
            for (key, _), until in zip(_SOURCES, deadlines, strict=True)
            if (phase := self._phases.get(key)) is not None
        }
