"""Ordered house-supply transitions and physical confirmation policy."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .actor_ownership import SUPPLY_OWNER
from .const import (
    CONF_DCDC_SWITCH,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
)
from .core import SystemConfig
from .core.model import SocCoordinateSnapshot
from .core.support import support_state
from .dc24_stability import HOLD_REASON, PV_REASON, Dc24Stability, DcPowerPlan
from .planning import source_plan_expiry
from .voltage_gate import requested_dc48

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator
    from .live_ac import LiveACEnvelope


def reconcile_supply_feedback(
    self: BatteryManagerCoordinator, entity_id: str | None = None
) -> bool:
    """Adopt our confirmed edges; service completion is never physical proof."""
    changed = False
    dcdc_entity = self.raw_config.get(CONF_DCDC_SWITCH)
    if self._unconfirmed_dcdc_off and dcdc_entity and entity_id in (None, dcdc_entity):
        feedback = self.hass.states.get(dcdc_entity)
        if (
            feedback is not None
            and feedback.state == "off"
            and not feedback.attributes.get("assumed_state")
            and feedback.context.id in self._unconfirmed_dcdc_off
            and not self.rail_feedback.binding(dcdc_entity)
        ):
            self._unconfirmed_dcdc_off.remove(feedback.context.id)
            changed = True
    for entity, request in self._supply_actor_requests.items():
        # Even a failed service can have reached the relay. Only fresh
        # physical feedback settles a request and permits the next write.
        awaiting = request.state in ("pending", "service_failed", "on_unmet")
        if not awaiting or (entity_id is not None and entity != entity_id):
            continue
        report = None
        if self.rail_feedback.is_rail_actor(entity):
            report = self.rail_feedback.report(entity)
            if report is None or report[1] < request.requested_at:
                continue
            if report[0] != request.desired:
                if (
                    request.desired
                    and request.state != "on_unmet"
                    and self.rail_feedback.knx_dcdc_on_unmet(
                        entity, request.requested_at
                    )
                ):
                    # This is evidence of the current OFF, not completion of ON.
                    # Keep the old intent for a possible late edge or handover.
                    request.state = "on_unmet"
                    self._save_persistent_state()
                    changed = True
                continue
        else:
            state = self.hass.states.get(entity)
            if (
                state is None
                or state.attributes.get("assumed_state")
                or state.attributes.get("restored")
                or state.last_reported < request.requested_at
                or self._entity_tristate(entity) is not request.desired
            ):
                continue
        request.state = "confirmed"
        if request.knx_on_retried:
            if (
                not request.desired
                and request.sent
                and self.rail_feedback.is_coordinated_knx_dcdc(entity)
                and report is not None
                and report[2] > request.requested_at
            ):
                request.knx_on_retried = False
            self._save_persistent_state()
        self.source_phases.confirmed(entity, request.desired, dt_util.utcnow())
        changed = True
        if entity in (
            self.raw_config.get(CONF_SUPPORT_DC24_SWITCH),
            self.raw_config.get(CONF_SUPPORT_DC48_SWITCH),
        ):
            self._last_support_switch = dt_util.now()
    for key, conf_key in (
        ("dc24", CONF_SUPPORT_DC24_SWITCH),
        ("dc48", CONF_SUPPORT_DC48_SWITCH),
    ):
        psu_entity = self.raw_config.get(conf_key)
        psu_request = (
            self._supply_actor_requests.get(psu_entity) if psu_entity else None
        )
        if (
            psu_entity is None
            or psu_request is None
            or psu_request.state != "confirmed"
            or self._entity_tristate(psu_entity) is not psu_request.desired
        ):
            continue
        if (
            key == "dc24"
            and (dcdc := self.raw_config.get(CONF_DCDC_SWITCH))
            and self._entity_tristate(dcdc) is not (not psu_request.desired)
        ):
            continue
        self._support_state[key] = psu_request.desired
    if changed:
        self.source_phases.observe_handover()
    return changed


@dataclass(frozen=True)
class SupplyRequest:
    """A queued intent is valid only for the planner revision that issued it."""

    sources: tuple[bool, bool]
    inverter: bool
    plan_revision: int
    handover_revision: int
    expires: datetime | None
    soc_coordinate: SocCoordinateSnapshot | None = None
    dc24_reason: str | None = None
    market_dc24_target: bool | None = None
    initial_protection: bool = False
    protection_soc_missing: bool = False


def _awaiting_first_publication(self: BatteryManagerCoordinator) -> bool:
    return (
        self._last_planner_recording_revision is None
        and self._last_planner_recording is None
        and self.live_ac.envelope is None
    )


def _legacy_record_current(self: BatteryManagerCoordinator) -> bool:
    return self._last_planner_recording_revision in (None, self.live_ac.plan_revision)


def protection_targets(
    self: BatteryManagerCoordinator,
    config: SystemConfig,
    soc: float | None,
    now: datetime,
) -> dict[str, bool]:
    """AC protection preserves valid DC intent, including late actor feedback.

    The October rail chatter came from treating an unfinished confirmation as
    an economic OFF request. Expired plans, unknown SOC and grid loss still
    receive only physical protection, never an old economic permission.
    """
    protected = support_state(
        config,
        soc if soc is not None else config.battery.soc_min_percent,
        config.support.dc24_active,
        config.support.dc48_active,
        False,
    )
    planned = (False, False)
    if (
        soc is not None
        and self._reserve_grid_available() is True
        and self.published_pv_authority_valid()
    ):
        envelope = self.live_ac.envelope
        if envelope is not None:
            if dt_util.as_utc(now) < envelope.expires:
                planned = envelope.dc_sources
        elif (record := self._last_planner_recording) is not None:
            _, inputs, result = record
            if _legacy_record_current(self) and dt_util.as_utc(
                now
            ) < source_plan_expiry(inputs, result):
                planned = result.support_dc24_now, requested_dc48(result)
    return {
        key: safety or economic
        for key, safety, economic in zip(
            ("dc24", "dc48"), protected, planned, strict=True
        )
    }


def capture_supply_request(
    self: BatteryManagerCoordinator,
    desired: dict[str, bool],
    inverter: bool,
    now: datetime,
    *,
    protection_only: bool = False,
    protection_soc_missing: bool = False,
) -> SupplyRequest:
    """Freeze planner provenance synchronously, before creating a queued task."""
    envelope = self.live_ac.envelope
    record = self._last_planner_recording
    return SupplyRequest(
        (desired["dc24"], desired["dc48"]),
        inverter,
        self.live_ac.plan_revision,
        self._published_support_handover_revision
        if envelope is not None or record is not None
        else self._support_handover_revision,
        envelope.expires
        if envelope is not None
        else source_plan_expiry(record[1], record[2])
        if record is not None
        else None,
        soc_coordinate=envelope.soc_coordinate
        if envelope is not None
        else record[1].soc_coordinate
        if record is not None
        else None,
        dc24_reason=envelope.dc24_reason if envelope is not None else None,
        market_dc24_target=envelope.market_dc24_target
        if envelope is not None
        else None,
        initial_protection=protection_only and _awaiting_first_publication(self),
        protection_soc_missing=protection_soc_missing,
    )


async def execute_coordinated_support(
    self: BatteryManagerCoordinator,
    desired: dict[str, bool],
    inverter: bool,
    config: SystemConfig,
    now: datetime,
    *,
    request: SupplyRequest | None = None,
    expected_envelope: LiveACEnvelope | None = None,
) -> None:
    if request is None:
        request = capture_supply_request(self, desired, inverter, now)
    started = False
    try:
        async with self._switch_lock:
            envelope = self.live_ac.envelope
            if self._actuation_shutdown or (
                expected_envelope is not None
                and (
                    envelope is not expected_envelope
                    or request.plan_revision != self.live_ac.plan_revision
                )
            ):
                return
            started = True
            stability = self.dc24_stability
            previous_guards = (
                stability.trial_started,
                stability.retry_until,
                stability.grid_recovery,
            )
            reconcile_supply_feedback(self)
            config, request, expired_fallback = _refresh_request(
                self, config, request, envelope
            )
            transition = _bind_sources(
                self, config, request, expired_fallback, stability
            )
            await transition.run()
    finally:
        if started:
            self.source_phases.observe_handover()
            self._coordinated_support_diag["last_source_switch"] = dict(
                self.source_phases.last_switch
            )
            self._save_persistent_state()
            if self.data:
                self.data["inverter_recommendation"] = self._inverter_recommendation
                self.data["coordinated_support"] = {
                    **self.data.get("coordinated_support", {}),
                    **self._coordinated_support_diag,
                }
                self.data["support_dc24"] = self.support_active("dc24")
                self.data["support_dc48"] = self.support_active("dc48")
                self.async_update_listeners()
            if self._control_ready and previous_guards != (
                stability.trial_started,
                stability.retry_until,
                stability.grid_recovery,
            ):
                # Five-second live checks can indefinitely defer the regular
                # ten-second delayed save. Persist only guard transitions here.
                await self._store.async_save(self._persistent_payload())


def _refresh_request(
    self: BatteryManagerCoordinator,
    config: SystemConfig,
    request: SupplyRequest,
    envelope: LiveACEnvelope | None,
) -> tuple[SystemConfig, SupplyRequest, bool]:
    """Resolve stale queued intent under the lock against the latest published plan."""
    now = dt_util.utcnow()
    forecast_valid = self.published_pv_authority_valid() and (
        envelope is not None or _legacy_record_current(self)
    )
    expired_fallback = False
    if (
        not forecast_valid
        or request.plan_revision != self.live_ac.plan_revision
        or (request.expires is not None and now >= request.expires)
        or (request.initial_protection and not _awaiting_first_publication(self))
    ):
        valid = forecast_valid and envelope is not None and now < envelope.expires
        desired = dict(
            zip(
                ("dc24", "dc48"),
                envelope.dc_sources
                if envelope is not None and valid
                else (False, False),
                strict=True,
            )
        )
        inverter = bool(valid and self.live_ac.planned_limit() > 0)
        if envelope is not None:
            config = envelope.config if valid else self.build_system_config()
            expired_fallback = now >= envelope.expires
        expires = envelope.expires if envelope is not None and valid else None
        record = self._last_planner_recording
        if envelope is None and record is not None and not record[0].reserve.enabled:
            config, recorded_inputs, recorded_result = record
            expires = source_plan_expiry(recorded_inputs, recorded_result)
            valid = forecast_valid and not self._actuation_shutdown and now < expires
            expired_fallback = now >= expires
            desired = {
                "dc24": valid and recorded_result.support_dc24_now,
                "dc48": valid and requested_dc48(recorded_result),
            }
            inverter = valid and bool(
                getattr(
                    self,
                    "_coordinated_inverter_target",
                    recorded_result.inverter_on,
                )
            )
        if not valid:
            expired_fallback = expired_fallback or (
                request.expires is not None and now >= request.expires
            )
            config = self.build_system_config()
            soc = self._get_soc(dt_util.now())
            desired = dict(
                zip(
                    ("dc24", "dc48"),
                    support_state(
                        config,
                        soc if soc is not None else config.battery.soc_min_percent,
                        config.support.dc24_active,
                        config.support.dc48_active,
                        True,
                    ),
                    strict=True,
                )
            )
        request = SupplyRequest(
            (desired["dc24"], desired["dc48"]),
            inverter,
            self.live_ac.plan_revision,
            self._published_support_handover_revision
            if valid
            else request.handover_revision,
            expires if valid else None,
            envelope.soc_coordinate
            if envelope is not None
            else record[1].soc_coordinate
            if record is not None
            else None,
            envelope.dc24_reason if envelope is not None and valid else None,
            envelope.market_dc24_target if envelope is not None and valid else None,
            initial_protection=request.initial_protection
            and _awaiting_first_publication(self),
            protection_soc_missing=request.protection_soc_missing,
        )
    return config, request, expired_fallback


def _bind_sources(
    self: BatteryManagerCoordinator,
    config: SystemConfig,
    request: SupplyRequest,
    expired_fallback: bool,
    stability: Dc24Stability,
) -> _Transition:
    """Exclude handed-over actors and preserve the original source for recovery."""
    desired = dict(zip(("dc24", "dc48"), request.sources, strict=True))
    inverter = request.inverter
    initial_protection = request.initial_protection and _awaiting_first_publication(
        self
    )
    now = dt_util.now()
    manual24 = self.support_handed_over("dc24")
    manual48 = self.support_handed_over("dc48")
    # All automatic switching paths, including recovery, share these
    # actor IDs. Manual ownership also excludes the rail transfer.
    psu24 = None if manual24 else self.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
    psu48 = None if manual48 else self.raw_config.get(CONF_SUPPORT_DC48_SWITCH)
    dcdc = None if manual24 else self.raw_config.get(CONF_DCDC_SWITCH)
    changed_paths = {
        key
        for key, revision in self._support_handover_changes.items()
        if request.handover_revision < revision
    }
    if changed_paths:
        config = self.build_system_config()
        soc = self._get_soc(now)
        protected24, protected48 = support_state(
            config,
            soc if soc is not None else config.battery.soc_min_percent,
            config.support.dc24_active
            and psu24 is not None
            and self._entity_tristate(psu24) is not False,
            config.support.dc48_active
            and psu48 is not None
            and self._entity_tristate(psu48) is not False,
            False,
        )
        for key, protected in (("dc24", protected24), ("dc48", protected48)):
            desired[key] = protected or (key not in changed_paths and desired[key])
    if manual24 or manual48:
        desired = {
            "dc24": desired["dc24"] and not manual24,
            "dc48": desired["dc48"] and not manual48,
        }
        config = replace(
            config,
            support=replace(
                config.support,
                dc24_available=config.support.dc24_available and not manual24,
                dc48_available=config.support.dc48_available and not manual48,
            ),
        )
    diag: dict[str, Any] = {
        "mode": "coordinated",
        "reason": "settled",
        "desired": dict(desired),
        "grid_restore_pending": [],
        "dc_expired_fallback": expired_fallback,
        "plan_handover": None,
        "initial_protection": initial_protection,
        "startup_waiting_sources": [],
    }
    self._coordinated_support_diag = diag
    sources_before_transition = {
        "dc24": bool(psu24 and self._entity_tristate(psu24) is True),
        "dc48": bool(psu48 and self._entity_tristate(psu48) is True),
    }
    live_stability = bool(
        config.reserve.enabled and stability.enabled and psu24 and dcdc
    )
    # Keep the original provenance across failed protection and grid
    # return. The PSU being ON is no proof it was the sole source.
    rail_origin = stability.source() if live_stability else None
    known_rail = stability.completed or stability.restored
    if rail_origin is None and known_rail is not None:
        rail_origin = known_rail[0]
    unknown_rail_origin = live_stability and rail_origin is None
    restore_prior_dc24 = sources_before_transition["dc24"] and (
        not live_stability or rail_origin is True
    )
    return _Transition(
        owner=self,
        request=request,
        config=config,
        desired=desired,
        inverter=inverter,
        expired_fallback=expired_fallback,
        initial_protection=initial_protection,
        manual24=manual24,
        manual48=manual48,
        psu24=psu24,
        psu48=psu48,
        dcdc=dcdc,
        changed_paths=changed_paths,
        diag=diag,
        stability=stability,
        sources_before_transition=sources_before_transition,
        live_stability=live_stability,
        unknown_rail_origin=unknown_rail_origin,
        restore_prior_dc24=restore_prior_dc24,
        captured_at=now,
    )


@dataclass(slots=True, kw_only=True)
class _Transition:
    """One locked transfer with live guards and a bounded lifetime.

    A completed step only permits evaluating the next one. Every removal still
    checks live permission, including after a durable booking or a service call.
    """

    owner: BatteryManagerCoordinator
    request: SupplyRequest
    config: SystemConfig
    desired: dict[str, bool]
    inverter: bool
    expired_fallback: bool
    initial_protection: bool
    manual24: bool
    manual48: bool
    psu24: str | None
    psu48: str | None
    dcdc: str | None
    changed_paths: set[str]
    diag: dict[str, Any]
    stability: Dc24Stability
    sources_before_transition: dict[str, bool]
    live_stability: bool
    unknown_rail_origin: bool
    restore_prior_dc24: bool
    captured_at: datetime

    # Source targets evolve as voltage, startup and grid evidence is applied.
    planned_desired: dict[str, bool] = field(init=False)
    waiting_sources: set[str] = field(default_factory=set, init=False)
    held_sources: dict[str, bool] = field(init=False)
    voltage_desired: dict[str, bool] = field(init=False)
    coupled: bool = field(init=False)
    power_plan: DcPowerPlan | None = field(init=False)
    battery_phase: bool = field(init=False)
    guard48: str | None = field(init=False)
    preserve_dc48: bool = field(init=False)
    rail_off_requested: bool = field(default=False, init=False)
    guarded_reason: str | None = field(default=None, init=False)
    startup_binding: tuple[str, ...] = field(init=False)
    startup_plan: LiveACEnvelope | None = field(init=False)
    startup_parallel: bool = field(default=False, init=False)
    protective24: bool = field(default=False, init=False)

    async def run(self) -> None:
        await self._refresh_protection()
        if self.phase_changed():
            # A source was confirmed while this plan was computing.
            self.owner._inverter_recommendation = False
            await self.owner._confirm_inverter_limit(True, self.diag)
            self.diag["reason"] = "source_phase_changed"
            self.owner._schedule_replan()
            return
        self._apply_voltage_targets()
        if self.config.reserve.enabled and self.grid_unavailable():
            await self._handle_outage()
            return
        self._select_rail_target()
        self._describe_targets()
        if not await self._block_before_transfer():
            return
        if not self.source_evidence_allows_switch():
            await self.restore_required()
            return
        if not self._admit_switch_interval():
            return
        # The battery path must be confirmed before AC can be released.
        if not await self._remove_dc48():
            return
        if not await self._transfer_rail():
            return
        if not await self._start_dc48():
            return
        await self._release_inverter()

    async def _refresh_protection(self) -> None:
        if (
            self.psu24
            and self.dcdc
            and self.owner._entity_tristate(self.psu24) is False
            and self.owner._entity_tristate(self.dcdc) is False
            and (
                not self.config.reserve.enabled
                or self.owner._reserve_grid_available() is True
            )
            and not self.waiting_for_dcdc_off()
        ):
            # Handback may leave both sources off. Restoring the battery
            # path is safe before any inverter or grid-source transition.
            await self.confirmed(self.dcdc, True)
        if self.initial_protection:
            self.desired = dict(
                zip(
                    ("dc24", "dc48"),
                    self.initial_requirements(self.config, honor_loss_report=True),
                    strict=True,
                )
            )
            self.diag["desired"] = dict(self.desired)
        elif self.expired_fallback:
            # Recheck the protection targets after waiting for the rail lock.
            self.desired = dict(
                zip(
                    ("dc24", "dc48"),
                    self.initial_requirements(self.config),
                    strict=True,
                )
            )
            self.diag["desired"] = dict(self.desired)
        else:
            # Planning may have waited while SOC changed. The ownership
            # lock protects this final check of the latest measurement.
            protect24, protect48 = self.required_support(self.config)
            self.desired = {
                "dc24": self.desired["dc24"] or protect24,
                "dc48": self.desired["dc48"] or protect48,
            }
            self.diag["desired"] = dict(self.desired)
        if self.inverter and not self.owner._soc_permits_ac_release():
            self.inverter = False
            self.diag["reason"] = "soc_protection"
        self.planned_desired = dict(self.desired)
        self.diag["requested"] = dict(self.planned_desired)

    def _apply_voltage_targets(self) -> None:
        now = self.captured_at
        self.diag["source_phases"] = self.owner.source_phases.diagnostic(
            dt_util.utcnow()
        )
        self.held_sources = self.owner.source_phases.handover_sources(dt_util.utcnow())
        self.held_sources = {
            key: on for key, on in self.held_sources.items() if not self.desired[key]
        }
        # Account for the expiring plan handover during voltage hysteresis.
        # Keep the actual no-write permission separate from the PSU targets.
        self.voltage_desired = {**self.planned_desired, **self.held_sources}
        self.coupled = bool(
            self.live_stability and self.psu48 and not self.initial_protection
        )
        self.power_plan = self.stability.power_plan if self.coupled else None
        self.battery_phase = bool(self.power_plan and self.power_plan.battery_phase)
        pv_priority = not self.power_plan and self.owner.live_ac.pv_source_permission(
            self.config
        )
        self.guard48 = None
        if self.coupled and self.owner._reserve_grid_available() is True:
            # Both the planner and direct PV priority propose economic
            # removals. Check these before voltage hysteresis, so a failed
            # proposal cannot reset the voltage gate's running dwell.
            valid_intent = bool(
                self.request.expires is not None
                and self.request.dc24_reason
                and self.owner.raw_config.get(CONF_RESERVE_TRANSFER_VERIFIED)
                and not self.changed_paths
            )
            self.guard48 = self.stability.require48(allow_trial=valid_intent)
            deviation = self.stability.sustained_deficit(now.timestamp())
            if self.power_plan:
                self.diag["dc_power_plan"] = {
                    "native_w": self.power_plan.native_w,
                    "converter_w": self.power_plan.converter_w,
                    "solar_w": self.power_plan.solar_w,
                    "battery_phase": self.battery_phase,
                    "battery_draw_w": self.power_plan.battery_draw_w,
                }
            if (
                self.power_plan
                and valid_intent
                and (not self.battery_phase or deviation)
                and self.request.dc24_reason
                not in (
                    "dc_support_protection",
                    "soc_coordinate_hold",
                )
            ):
                # A newly published holding plan and a brief load spike
                # cannot undo a verified first stage. Reassess the rail
                # first, then measure the remaining native demand anew.
                if deviation:
                    self.voltage_desired["dc24"] = True
                elif self.stability.solar24_ready(
                    now.timestamp(), self.request.plan_revision
                ):
                    self.voltage_desired["dc24"] = False
                self.voltage_desired["dc48"] = bool(
                    self.guard48 or self.required_support(self.config)[1]
                )
            else:
                self.voltage_desired["dc48"] = bool(
                    self.guard48 or (self.voltage_desired["dc48"] and not pv_priority)
                )
            self.diag["dc48_stability"] = self.guard48 or (
                "pv_trial" if self.stability.trial_started is not None else "pv_ready"
            )
        self.preserve_dc48 = (
            self.initial_protection and not self.planned_desired["dc48"]
        )
        if self.preserve_dc48 and self.psu48:
            # Give a running source the normal upper voltage cutoff and
            # hold time. An unconfirmed or stopped source has no request.
            self.voltage_desired["dc48"] = self.running_dc48()
        self.desired = self.owner.voltage_gate.apply(
            self.config, self.voltage_desired, now
        )
        if (
            self.coupled
            and self.guard48
            and self.psu48
            and self.owner._entity_tristate(self.psu48) is None
            and (not self.desired["dc48"] or not self.planned_desired["dc48"])
            and not self.voltage_requires_dc48(self.config)
        ):
            # Unknown physical state supplies no switching edge in either
            # direction. Protection may still request readiness.
            self.psu48 = None
        self.preserve_dc48 = self.preserve_dc48 and not self.voltage_requires_dc48(
            self.config
        )
        if (
            self.preserve_dc48
            and self.psu48
            and (not self.voltage_desired["dc48"] or self.desired["dc48"])
        ):
            self.waiting_sources.add("dc48")
        self.held_sources = {
            key: on for key, on in self.held_sources.items() if self.desired[key]
        }
        if self.held_sources:
            self.diag["plan_handover"] = {
                "until": self.owner.source_phases.handover_deadline(),
                "sources": list(self.held_sources),
            }
        self.diag["desired"] = dict(self.desired)
        self.diag["voltage_gate"] = dict(self.owner.voltage_gate.diagnostics)
        if pv_priority and not (self.coupled and self.guard48):
            self.desired = {
                "dc24": bool(self.live_stability and self.desired["dc24"]),
                "dc48": self.desired["dc48"] if self.coupled else False,
            }
            self.diag["desired"] = dict(self.desired)
            self.diag["pv_priority"] = True

    async def _handle_outage(self) -> None:
        self.stability.reset_pair()
        self.owner._inverter_recommendation = False
        self.diag["reason"] = "grid_supply_unavailable"
        shed = await self.shed_grid_sources()
        saw_grid_return = not self.grid_unavailable()
        # A full-power reserve permission also needs fresh protection
        # evidence. The final actuator guard can revoke an old proposal.
        blocked = (
            not shed
            or self.owner._reserve_grid_available() is False
            or not self.inverter
            or not self.owner._soc_permits_ac_release()
        )
        confirmed_limit = await self.owner._confirm_inverter_limit(blocked, self.diag)
        if not self.grid_unavailable():
            saw_grid_return = True
            if not blocked:
                await self.owner._confirm_inverter_limit(True, self.diag)
            if not self.grid_unavailable():
                await self.restore_grid_protection()
                if not self.grid_unavailable():
                    return
        if saw_grid_return:
            # Renewed loss during takeover: prefer the battery rail
            # again. Further flapping can settle in the normal retry.
            self.diag["reason"] = "grid_supply_unavailable"
            await self.shed_grid_sources()
            await self.owner._confirm_inverter_limit(True, self.diag)
            self.owner._schedule_replan()
            return
        if not blocked and self.owner._reserve_grid_available() is False:
            await self.owner._confirm_inverter_limit(True, self.diag)
            return
        self.owner._inverter_recommendation = bool(
            not blocked
            and confirmed_limit
            and self.diag.get("discharge_limit_target_w", 0) > 0
        )
        if shed:
            self.diag["reason"] = "grid_supply_unavailable"

    def _select_rail_target(self) -> None:
        verified_transfer = self.transfer_verified()
        if not verified_transfer:
            self.desired = {**self.desired, "dc24": False}
            self.diag["desired"] = dict(self.desired)

        self.startup_binding = self.stability.binding
        self.startup_plan = self.owner.live_ac.envelope
        hold_unconfirmed_rail = False

        if self.live_stability:
            self.stability.observe()
            # Disabling the verified grid transfer supplies no authority
            # to shed a PSU whose previous exclusive source is unknown.
            hold_unconfirmed_rail = not verified_transfer and (
                self.coupled
                or (
                    self.stability.completed is None and self.stability.restored is None
                )
            )
        if self.live_stability and verified_transfer:
            self.protective24, _ = (
                self.initial_requirements(self.config, honor_loss_report=True)
                if self.initial_protection
                else self.required_support(
                    self.config, keep_dc24=not self.unknown_rail_origin
                )
            )
            reason = self.request.dc24_reason
            current = self.stability.completed
            if self.protective24:
                self.desired["dc24"] = True
                self.diag["desired"] = dict(self.desired)
                self.diag["dc24_stability"] = "protection_immediate"
            elif (
                self.stability.states() == (True, True)
                and current is None
                and self.stability.restored
            ):
                self.desired["dc24"] = self.stability.restored[0]
                self.diag["desired"] = dict(self.desired)
                self.diag["dc24_stability"] = "restore_previous_source"
            elif self.initial_protection:
                self.waiting_sources.add("dc24")
            elif (
                current is None
                and self.stability.restored is None
                and self.desired["dc24"]
                and self.startup_plan_valid()
                and self.psu24 is not None
                and self.dcdc is not None
                and self.psu24 != self.dcdc
                and (self.owner.rail_feedback.binding(self.psu24) or self.psu24)
                != (self.owner.rail_feedback.binding(self.dcdc) or self.dcdc)
                and self.stability.states() == (True, True)
                and not self.owner._unconfirmed_dcdc_off
                and all(
                    (command := self.owner._supply_actor_requests.get(actor)) is None
                    or command.state == "confirmed"
                    for actor in (self.psu24, self.dcdc)
                )
            ):
                # The confirmed parallel state has no exclusive source or
                # elapsed run time to restore. Finish the live PSU intent.
                self.startup_parallel = True
                self.diag["dc24_stability"] = "startup_parallel_recovery"
            elif current and current[0] != self.desired["dc24"]:
                if self.coupled and not self.desired["dc24"]:
                    reason = (
                        "dc_market_supply"
                        if self.battery_phase
                        else PV_REASON
                        if reason
                        else None
                    )
                elif self.power_plan and self.desired["dc24"]:
                    reason = HOLD_REASON if reason else None
                elif (
                    reason == "pv_headroom_preparation"
                    and not self.desired["dc24"]
                    and self.inverter
                ):
                    reason = "pv_headroom_preparation"
                elif self.request.market_dc24_target is self.desired["dc24"]:
                    reason = "dc_market_supply"
                else:
                    reason = (
                        (HOLD_REASON if self.desired["dc24"] else PV_REASON)
                        if reason
                        else None
                    )
                stability_block = None
                if reason is None or self.request.expires is None:
                    stability_block = "plan_evidence_missing"
                elif (
                    self.coupled
                    and not self.desired["dc24"]
                    and self.guard48 == "pv_retry_hold"
                ):
                    # Voltage hysteresis may leave 48 V physically OFF.
                    # The failed takeover still binds both sources.
                    stability_block = self.guard48
                elif reason != "pv_headroom_preparation":
                    stability_block = self.stability.block(
                        self.desired["dc24"], reason, self.request.plan_revision
                    )
                    if (
                        self.coupled
                        and not self.desired["dc24"]
                        and self.desired["dc48"]
                    ):
                        stability_block = stability_block or "48v_support_required"
                if stability_block is None:
                    self.guarded_reason = (
                        reason if reason != "pv_headroom_preparation" else None
                    )
                else:
                    self.stability.revoke_admission()
                    self.desired["dc24"] = current[0]
                    self.diag["desired"] = dict(self.desired)
                    self.diag["dc24_stability"] = stability_block
            elif current is None:
                hold_unconfirmed_rail = True
        elif self.initial_protection and self.psu24 and not self.desired["dc24"]:
            self.waiting_sources.add("dc24")
        if hold_unconfirmed_rail:
            # An uncertain rail belongs to the existing recovery
            # paths. No optional transition may use it as evidence.
            self.diag["dc24_stability"] = "source_unconfirmed"
            self.desired["dc24"] = bool(
                self.psu24 and self.owner._entity_tristate(self.psu24)
            )
            self.diag["desired"] = dict(self.desired)
            self.inverter = False
            self.psu24 = self.dcdc = None

    def _describe_targets(self) -> None:
        self.diag["source_switch_reasons"] = {
            "dc24": (
                "soc_protection"
                if self.protective24
                else "awaiting_first_plan"
                if "dc24" in self.waiting_sources
                else self.guarded_reason
                or (
                    "plan_expired_protection"
                    if self.expired_fallback
                    else self.request.dc24_reason
                )
            ),
            "dc48": (
                "awaiting_first_plan"
                if "dc48" in self.waiting_sources
                else self.guard48
                if self.guard48 and self.desired["dc48"]
                else self.diag["voltage_gate"].get("reason")
                if self.config.support.adaptive_voltage_gate
                and self.diag["voltage_gate"].get("reason") != "no_request"
                else "plan_expired_protection"
                if self.expired_fallback
                else "plan_dc48_target"
            ),
        }
        self.diag["startup_waiting_sources"] = sorted(self.waiting_sources)

    async def _block_before_transfer(self) -> bool:
        # Even an unexpected external PSU activation blocks AC immediately.
        # Release comes last, after all source confirmations below.
        physical_support = self.owner.automatic_support_active_or_unknown()
        waiting_for_rail = (
            not self.manual24
            and not self.desired["dc24"]
            and self.waiting_for_dcdc_off()
        )
        if (
            waiting_for_rail
            or not self.inverter
            or any(self.desired.values())
            or physical_support
        ):
            self.owner._inverter_recommendation = False
            if not await self.owner._confirm_inverter_limit(True, self.diag):
                self.diag["reason"] = "inverter_block_unconfirmed"
                return False
        if waiting_for_rail:
            await self.restore_dcdc_without_shedding()
            return False
        if self.preserve_dc48 and self.psu48 and not self.running_dc48():
            # Confirmation may have changed while AC was being blocked.
            self.waiting_sources.add("dc48")
            self.diag["startup_waiting_sources"] = sorted(self.waiting_sources)
        if self.held_sources and not self.may_remove():
            await self.restore_required()
            self.owner._schedule_replan()
            return False
        if (
            self.coupled
            and (
                self.stability.trial_started is not None
                or self.guard48 == "pv_retry_hold"
            )
            and self.stability.pending48_off()
        ):
            # The original OFF still owns the feedback. Neither a stale
            # ON nor an unknown report authorizes another 48 V edge.
            # Independent 24 V protection must still be able to proceed.
            self.diag["reason"] = "awaiting_confirmation"
            if not self.protective24:
                return False
            self.psu48 = None
        if (
            self.psu48
            and "dc48" not in self.waiting_sources
            and not self.desired["dc48"]
            and self.owner.hass.states.is_state(self.psu48, "off")
            and self.owner._entity_tristate(self.psu48) is None
        ):
            # An optimistic/restored OFF is neither confirmation nor a
            # new switching edge. Do not start a minimum dwell on it.
            self.diag["reason"] = "awaiting_confirmation"
            return False
        return True

    def _admit_switch_interval(self) -> bool:
        # Blocking/confirmation above may have consumed real time.
        now = dt_util.now()
        interval = timedelta(seconds=self.config.control.min_switch_interval_s)
        changes = any(
            key not in self.held_sources
            and key not in self.waiting_sources
            and entity
            and self.owner._entity_tristate(entity) is not self.desired[key]
            for key, entity in (("dc24", self.psu24), ("dc48", self.psu48))
        )
        physical_check = self.config.reserve.enabled or self.expired_fallback
        current_soc = self.owner._get_soc(dt_util.now()) if physical_check else None
        safety_restore = physical_check and (
            current_soc is None
            or current_soc <= self.config.control.support_dc24_activate_soc
            or current_soc <= self.config.control.support_dc48_activate_soc
        )
        if (
            not safety_restore
            and changes
            and self.owner._last_support_switch is not None
            and now - self.owner._last_support_switch < interval
        ):
            self.diag["reason"] = "minimum_switch_interval"
            return False
        if changes and not self.initial_protection:
            # The startup pass has no economic command interval to book.
            # Reconciliation records any physical source confirmation.
            self.owner._last_support_switch = now
        return True

    async def _remove_dc48(self) -> bool:
        # Remove 48 V support before returning the rail to the battery.
        if (
            self.psu48
            and not self.desired["dc48"]
            and "dc48" not in self.waiting_sources
        ):
            if not self.may_remove():
                await self.restore_required()
                return False
            started_trial = False
            previous = self.owner._supply_actor_requests.get(self.psu48)
            if (
                self.coupled
                and not self.guard48
                and not self.battery_phase
                and self.owner._entity_tristate(self.psu48) is not False
            ):
                # The inverter command may have waited while PV collapsed.
                # Only a qualified ON episode can start the bounded trial.
                self.stability.observe()
                if (
                    not self.stability.pre48.ready(dt_util.utcnow().timestamp())
                    or self.stability.qualification48 != "qualified"
                ):
                    self.diag["dc48_stability"] = "precheck_revoked"
                    self.owner._schedule_replan()
                    return False
                self.stability.start48_trial(self.psu48)
                started_trial = True
                self.diag["dc48_stability"] = "pv_trial"
                self.diag["source_switch_reasons"]["dc48"] = "pv_trial"
            stopped = await self.confirmed(
                self.psu48, False, may_dispatch=self.may_remove
            )
            if started_trial:
                self.stability.record48_trial_command(self.psu48, previous)
            if not stopped:
                return False
            self.owner._support_state["dc48"] = False
            if self.coupled and self.stability.trial_started is not None:
                self.stability.observe()
            if not self.may_remove():
                await self.restore_required()
                return False
        return True

    async def _transfer_rail(self) -> bool:
        if (
            self.psu24
            and self.dcdc
            and "dc24" not in self.held_sources
            and "dc24" not in self.waiting_sources
        ):
            target24 = self.desired["dc24"]
            if self.owner._entity_tristate(
                self.psu24
            ) is not target24 or self.owner._entity_tristate(self.dcdc) is not (
                not target24
            ):
                dcdc_proof = (
                    self.owner.rail_feedback.report(self.dcdc)
                    if self.startup_parallel
                    else None
                )
                previous_dcdc_request = self.owner._supply_actor_requests.get(self.dcdc)

                def startup_feedback_valid(actor: str = self.dcdc) -> bool:
                    report = self.owner.rail_feedback.report(actor)
                    if report is None or dcdc_proof is None or not dcdc_proof[0]:
                        return False
                    if report[0]:
                        return report[2] == dcdc_proof[2]
                    # The common guard runs again after the OFF service.
                    # Only this attempt's confirmed OFF can finish it.
                    command = self.owner._supply_actor_requests.get(actor)
                    return (
                        command is not None
                        and command is not previous_dcdc_request
                        and not command.desired
                        and command.state == "confirmed"
                        and report[1] >= command.requested_at
                    )

                def stability_still_valid() -> bool:
                    if (
                        self.guarded_reason is None
                        or self.stability.source() is target24
                    ):
                        return True
                    if self.stability.admitted == (
                        target24,
                        self.guarded_reason,
                        self.request.plan_revision,
                    ) and (self.stability.overlap(self.guarded_reason)):
                        return True
                    self.stability.revoke_admission()
                    self.diag["dc24_stability"] = "overlap_evidence_lost"
                    return False

                def may_start_rail(psu24: str = self.psu24) -> bool:
                    if (
                        self.expired_fallback
                        or (self.unknown_rail_origin and self.protective24)
                    ) and not (
                        self.initial_requirements(self.config)
                        if self.initial_protection or self.expired_fallback
                        else self.required_support(self.config)
                    )[0]:
                        self.diag["reason"] = "soc_protection_recovered"
                        return False
                    allowed = (
                        self.may_remove()
                        and stability_still_valid()
                        and self.transfer_verified()
                        and self.inverter_blocked()
                        and not self.pending_off(psu24)
                    )
                    if self.startup_parallel and not (
                        allowed
                        and self.startup_plan_valid()
                        and self.owner._entity_tristate(psu24) is True
                        and startup_feedback_valid()
                    ):
                        self.diag["dc24_stability"] = "startup_parallel_revoked"
                        return False
                    return allowed

                def may_remove_rail() -> bool:
                    return self.may_remove() and stability_still_valid()

                def may_start_battery() -> bool:
                    if self.initial_protection:
                        return may_remove_rail()
                    return self.source_evidence_allows_switch() and (
                        self.guarded_reason is None or stability_still_valid()
                    )

                if not await self.owner._sequence_dc24(
                    target24,
                    self.psu24,
                    may_start=may_start_rail if target24 else may_start_battery,
                    may_remove=may_start_rail if target24 else may_remove_rail,
                    require_inverter_block=target24,
                    expected_bindings=(self.psu24, self.dcdc),
                    command_context=(
                        self.stability.pv_transfer_context
                        if self.guarded_reason == PV_REASON
                        else None
                    ),
                ):
                    if self.startup_parallel:
                        self.stability.observe()
                        if self.stability.source() is True:
                            self.owner._support_state["dc24"] = True
                        if (
                            self.diag["dc24_stability"] == "startup_parallel_revoked"
                            or not may_start_rail()
                        ):
                            self.owner._schedule_replan()
                        if self.diag["reason"] == "settled":
                            self.diag["reason"] = (
                                "awaiting_confirmation"
                                if self.pending_off(self.dcdc)
                                else "rail_transfer_failed"
                            )
                        return False
                    if self.diag.get("dc24_stability") == "overlap_evidence_lost":
                        self.owner._schedule_replan()
                        return False
                    if self.diag["reason"] != "settled":
                        await self.restore_required()
                        return False
                    self.diag["reason"] = "rail_transfer_failed"
                    return False
                if self.owner._entity_tristate(
                    self.psu24
                ) is not target24 or self.owner._entity_tristate(self.dcdc) is not (
                    not target24
                ):
                    self.diag["reason"] = "rail_transfer_unconfirmed"
                    return False
                if self.startup_parallel or self.power_plan is not None:
                    self.stability.observe()
            self.owner._support_state["dc24"] = bool(target24)
            if not self.may_remove():
                await self.restore_required()
                return False
        elif self.psu24 and not self.dcdc and "dc24" not in self.waiting_sources:
            # A hand-edited configuration must not turn off a rail's
            # only confirmed source. The config flow rejects this.
            await self.owner._confirm_inverter_limit(True, self.diag)
            self.owner._inverter_recommendation = False
            self.diag["reason"] = "missing_rail_transfer_actuator"
            return False
        return True

    def permits_dc48_retry(self, entity: str, config: SystemConfig) -> bool:
        return (
            self.coupled
            and config.support.adaptive_voltage_gate
            and self.owner.raw_config.get(CONF_SUPPORT_DC48_SWITCH) == entity
            and not self.owner.support_handed_over("dc48")
            and self.owner._reserve_grid_available() is True
            and self.stability.permits48_retry(entity)
        )

    async def _start_dc48(self) -> bool:
        if (
            self.psu48
            and self.desired["dc48"]
            and "dc48" not in self.held_sources
            and "dc48" not in self.waiting_sources
        ):
            if not self.may_remove():
                await self.restore_required()
                return False

            def may_start_dc48(entity: str = self.psu48) -> bool:
                return (
                    self.owner.raw_config.get(CONF_SUPPORT_DC48_SWITCH) == entity
                    and not self.owner.support_handed_over("dc48")
                    and (
                        not self.expired_fallback
                        or self.initial_requirements(self.config)[1]
                        or self.permits_dc48_retry(entity, self.config)
                    )
                    and not self.pending_off(entity)
                    and self.inverter_blocked()
                    and self.may_remove()
                )

            if not await self.confirmed(self.psu48, True, may_dispatch=may_start_dc48):
                return False
            self.owner._support_state["dc48"] = True
            if not self.may_remove():
                await self.restore_required()
                return False
        return True

    async def _release_inverter(self) -> None:
        if (
            self.inverter
            and not any(self.desired.values())
            and not self.owner.automatic_support_active_or_unknown()
        ):
            if self.dcdc and not await self.confirmed(self.dcdc, True):
                return
            if reason := self.owner._ac_release_block_reason():
                self.owner._inverter_recommendation = False
                if await self.owner._confirm_inverter_limit(True, self.diag):
                    self.diag["reason"] = reason
                return
            if not self.may_remove():
                await self.restore_required()
                return
            released = await self.owner._confirm_inverter_limit(False, self.diag)
            # The shared limit guard already revoked a lost physical
            # permission. Only a change of plan or protection can justify
            # restoring sources here, bypassing normal switching dwell.
            plan_valid = self.may_remove()
            if not released or not plan_valid:
                # A number-service confirmation can itself outlive the
                # permission. Revoke physically before leaving this owner.
                self.owner._inverter_recommendation = False
                await self.owner._confirm_inverter_limit(True, self.diag)
                if not plan_valid:
                    await self.restore_required()
                return
            self.owner._inverter_recommendation = bool(
                self.diag.get("discharge_limit_target_w", 0) > 0
            )

    async def confirmed(
        self, entity: str, on: bool, *, may_dispatch: Callable[[], bool] | None = None
    ) -> bool:
        if may_dispatch is not None and not may_dispatch():
            return False
        if self.owner._entity_tristate(entity) is on:
            return True
        if (
            self.live_stability
            and entity == self.psu48
            and not on
            and self.owner._entity_tristate(entity) is None
            and self.owner._reserve_grid_available() is True
        ):
            # The relay can become unknown while the inverter is
            # being blocked, including during a recovery pass.
            self.diag["reason"] = "awaiting_confirmation"
            return False
        if not await self.owner._switch_entity(
            entity, on, actor_owner=SUPPLY_OWNER, may_dispatch=may_dispatch
        ):
            self.diag["reason"] = "command_failed"
            return False
        if self.owner._entity_tristate(entity) is not on:
            self.diag["reason"] = "awaiting_confirmation"
            return False
        return True

    def inverter_blocked(self) -> bool:
        if self.owner._inverter_limit_confirmed(True):
            return True
        self.owner._inverter_recommendation = False
        self.owner._inverter_control["confirmed"] = False
        self.diag["reason"] = "inverter_block_unconfirmed"
        return False

    def pending_off(self, entity: str) -> bool:
        # An old ON report cannot authorize removing the other rail
        # source while our OFF request is still catching up.
        command = self.owner._supply_actor_requests.get(entity)
        return bool(
            command
            and not command.desired
            and command.state in ("pending", "service_failed")
        )

    def running_dc48(self) -> bool:
        return bool(
            self.psu48
            and self.owner._entity_tristate(self.psu48) is True
            and not self.pending_off(self.psu48)
        )

    def voltage_requires_dc48(self, current: SystemConfig) -> bool:
        return (
            current.support.adaptive_voltage_gate
            and self.owner.voltage_gate.diagnostics.get("reason")
            == "protection_readiness"
        )

    def waiting_for_dcdc_off(self) -> bool:
        if not self.dcdc or not (
            self.pending_off(self.dcdc) or self.owner._unconfirmed_dcdc_off
        ):
            return False
        # A command to turn DC/DC back on would replace our pending
        # OFF request and could adopt the old ON as its confirmation.
        self.diag["reason"] = "awaiting_confirmation"
        self.owner._schedule_replan()
        return True

    async def restore_dcdc_without_shedding(self) -> None:
        if (
            self.dcdc
            and self.owner._unconfirmed_dcdc_off
            and not self.pending_off(self.dcdc)
        ):
            await self.confirmed(self.dcdc, True)

    def transfer_verified(self) -> bool:
        if not self.config.reserve.enabled or self.owner.raw_config.get(
            CONF_RESERVE_TRANSFER_VERIFIED
        ):
            return True
        self.diag["dc24_block_reason"] = "transfer_unverified"
        return False

    def required_support(
        self, current: SystemConfig, *, keep_dc24: bool = False
    ) -> tuple[bool, bool]:
        soc = self.owner._get_soc(dt_util.now())
        return support_state(
            current,
            soc if soc is not None else current.battery.soc_min_percent,
            keep_dc24 and current.support.dc24_active,
            False,
            keep_dc24,
        )

    def initial_requirements(
        self, current: SystemConfig, *, honor_loss_report: bool = False
    ) -> tuple[bool, bool]:
        # The startup store may hold an old economic ON. Apply
        # protection hysteresis to the source actually supplying DC.
        psu24_active = bool(
            self.psu24
            and self.owner._entity_tristate(self.psu24) is True
            and (not self.dcdc or self.owner._entity_tristate(self.dcdc) is False)
            and not self.pending_off(self.psu24)
        )
        # The submitted loss authorizes proposing support. Guards
        # after an await must reevaluate physical permission.
        soc = (
            None
            if honor_loss_report and self.request.protection_soc_missing
            else self.owner._get_soc(dt_util.now())
        )
        return support_state(
            current,
            soc if soc is not None else current.battery.soc_min_percent,
            psu24_active,
            self.running_dc48(),
            True,
        )

    def phase_changed(self) -> bool:
        if (
            self.initial_protection
            or not self.config.reserve.enabled
            or self.expired_fallback
            or self.diag.get("pv_priority")
        ):
            return False
        soc = self.owner._get_soc(dt_util.now())
        protective = support_state(
            self.config,
            soc if soc is not None else self.config.battery.soc_min_percent,
            False,
            False,
            False,
        )
        if any(protective):
            return False  # A stale economic intent never delays protection.
        phases = self.owner.source_phases.deadlines(dt_util.utcnow())
        captured = (
            self.config.support.dc24_phase_until,
            self.config.support.dc48_phase_until,
        )
        return any(
            current > previous and self.desired[key] != self.owner._support_state[key]
            for key, current, previous in zip(
                ("dc24", "dc48"),
                phases,
                captured,
                strict=True,
            )
        )

    def source_evidence_allows_switch(self) -> bool:
        if self.diag.get("pv_priority"):
            if self.owner.live_ac.pv_source_permission(self.config):
                return True
            self.diag["reason"] = "pv_permission_expired"
            self.owner.live_ac._pv_restore_pending = True
        elif (
            self.initial_protection
            or self.expired_fallback
            or not self.owner.plan_evidence_lost()
        ):
            return True
        else:
            self.diag["reason"] = "plan_changed"
        self.owner._schedule_replan()
        return False

    def may_remove(self) -> bool:
        """Every await can revoke source permission, including rail overlap."""
        changed = (
            self.request.plan_revision != self.owner.live_ac.plan_revision
            or (
                self.owner.live_ac.envelope is None
                and not _legacy_record_current(self.owner)
            )
            or (self.initial_protection and not _awaiting_first_publication(self.owner))
        )
        expired = (
            self.request.expires is not None
            and dt_util.utcnow() >= self.request.expires
        )
        coordinate_valid = self.owner.voltage_gate.coordinate_permission_valid(
            self.request.soc_coordinate,
            direct_pv_proven=bool(self.diag.get("pv_priority"))
            and self.owner.live_ac.pv_source_permission(self.config),
        )
        if not coordinate_valid:
            self.diag["reason"] = "soc_coordinate_hold"
            self.owner._schedule_replan()
        elif changed or expired:
            self.diag["reason"] = "plan_changed" if changed else "plan_expired"
        elif self.held_sources and (
            self.held_sources.keys()
            - self.owner.source_phases.handover_sources(dt_util.utcnow()).keys()
        ):
            self.diag["reason"] = "plan_handover_ended"
        elif (
            not self.diag.get("pv_priority")
            and not self.owner.published_pv_authority_valid()
        ):
            self.diag["reason"] = "pv_forecast_evidence_lost"
            self.owner._schedule_replan()
        elif self.phase_changed():
            self.diag["reason"] = "source_phase_changed"
            self.owner._schedule_replan()
        elif self.diag.get(
            "pv_priority"
        ) and not self.owner.live_ac.pv_source_permission(self.config):
            self.diag["reason"] = "pv_permission_expired"
        elif (
            self.config.reserve.enabled
            and self.owner._reserve_grid_available() is not True
        ):
            self.stability.reset_pair()
            self.diag["reason"] = "grid_supply_changed"
        elif (
            not self.diag.get("pv_priority")
            and "dc48" not in self.waiting_sources
            and self.owner.voltage_gate.apply(
                self.config, self.voltage_desired, dt_util.now()
            )["dc48"]
            != self.desired["dc48"]
        ):
            self.diag["reason"] = "voltage_gate_changed"
        elif any(
            required and not self.desired[key]
            for key, required in zip(
                ("dc24", "dc48"),
                self.initial_requirements(self.config)
                if self.expired_fallback
                else self.required_support(self.config),
                strict=True,
            )
        ):
            self.diag["reason"] = "soc_protection"
        elif self.diag.get("pv_priority") or self.source_evidence_allows_switch():
            return True
        if self.held_sources:
            self.diag["plan_handover"] = None
        self.owner.live_ac.pv_active = False
        self.owner.live_ac._pv_restore_pending = True
        return False

    async def restore_required(self) -> None:
        """Restore through this owner before releasing its transition lock."""
        if self.diag["reason"] == "source_phase_changed":
            # The old envelope cannot authorize undoing a source whose
            # late confirmation invalidated this transition.
            await self.owner._confirm_inverter_limit(True, self.diag)
            return
        if self.owner._reserve_grid_available() is not True:
            return
        target, _, _ = self._recovery_targets()
        if any(target.values()):
            self.owner._inverter_recommendation = False
            if not await self.owner._confirm_inverter_limit(True, self.diag):
                return
        if self.psu24:

            def may_restore_rail() -> bool:
                return (
                    self.owner._reserve_grid_available() is True
                    and self.owner.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
                    == self.psu24
                    and self.owner.raw_config.get(CONF_DCDC_SWITCH) == self.dcdc
                    and not self.owner.support_handed_over("dc24")
                    and self.transfer_verified()
                    and self._recovery_targets()[0]["dc24"]
                    and self.inverter_blocked()
                    and self.psu24 is not None
                    and not self.pending_off(self.psu24)
                )

            if may_restore_rail():
                if self.dcdc:
                    restored = await self.owner._sequence_dc24(
                        True,
                        self.psu24,
                        may_start=may_restore_rail,
                        may_remove=may_restore_rail,
                        require_inverter_block=True,
                        expected_bindings=(self.psu24, self.dcdc),
                    )
                    if (
                        not restored
                        or self.owner._entity_tristate(self.dcdc) is not False
                    ):
                        self.owner._schedule_replan()
                        return
                elif not await self.confirmed(
                    self.psu24, True, may_dispatch=may_restore_rail
                ):
                    return
                self.owner._support_state["dc24"] = True
                if not may_restore_rail():
                    self.owner._schedule_replan()
                    return
        if self.psu48:
            target, _, _ = self._recovery_targets()
            desired48 = target["dc48"]

            def may_restore_dc48() -> bool:
                current, still_initial, _ = self._recovery_targets()
                return (
                    self.owner._reserve_grid_available() is True
                    and self.owner.raw_config.get(CONF_SUPPORT_DC48_SWITCH)
                    == self.psu48
                    and not self.owner.support_handed_over("dc48")
                    and current["dc48"] is desired48
                    and (not still_initial or desired48)
                    and ("dc48" not in self.held_sources or desired48)
                    and self.psu48 is not None
                    and (
                        not self.pending_off(self.psu48) and self.inverter_blocked()
                        if desired48
                        else self.may_remove()
                    )
                )

            if await self.confirmed(
                self.psu48, desired48, may_dispatch=may_restore_dc48
            ):
                self.owner._support_state["dc48"] = desired48
                if not may_restore_dc48():
                    self.owner._schedule_replan()

    def _recovery_targets(self) -> tuple[dict[str, bool], bool, SystemConfig]:
        """Retain physical protection even when the economic plan was revoked."""
        now = dt_util.utcnow()
        current = self.owner.live_ac.envelope
        still_initial = self.initial_protection and _awaiting_first_publication(
            self.owner
        )
        self.diag["initial_protection"] = still_initial
        source_evidence_lost = self.owner.plan_evidence_lost()
        forecast_valid = (
            not source_evidence_lost
            and self.owner.published_pv_authority_valid()
            and (current is not None or _legacy_record_current(self.owner))
        )
        target = (
            dict(self.planned_desired)
            if forecast_valid
            and self.request.plan_revision == self.owner.live_ac.plan_revision
            and (self.request.expires is None or now < self.request.expires)
            else {"dc24": False, "dc48": False}
        )
        if current is not None:
            target = dict(
                zip(
                    ("dc24", "dc48"),
                    current.dc_sources
                    if forecast_valid and now < current.expires
                    else (False, False),
                    strict=True,
                )
            )
        restore_config = current.config if current is not None else self.config
        record = self.owner._last_planner_recording
        if current is None and record is not None and not record[0].reserve.enabled:
            restore_config, recorded_inputs, recorded_result = record
            valid = (
                forecast_valid
                and not self.owner._actuation_shutdown
                and now < source_plan_expiry(recorded_inputs, recorded_result)
            )
            target = {
                "dc24": valid and recorded_result.support_dc24_now,
                "dc48": valid and requested_dc48(recorded_result),
            }
        protect = (
            self.initial_requirements(restore_config)
            if still_initial
            else self.required_support(restore_config)
        )
        target = {
            key: not self.owner.support_handed_over(key)
            and (
                required
                or (
                    target[key]
                    and self.owner._published_support_handover_revision
                    >= self.owner._support_handover_changes[key]
                )
            )
            for key, required in zip(("dc24", "dc48"), protect, strict=True)
        }
        if self.unknown_rail_origin:
            target["dc24"] = protect[0] and not self.manual24
            self.owner._schedule_replan()
        elif (
            restore_config.reserve.enabled
            and self.owner.dc24_stability.enabled
            and not protect[0]
        ):
            # The restore path may restore the source it just removed.
            # It must not turn a rejected economic proposal into a write.
            target["dc24"] = (
                self.restore_prior_dc24
                and not self.manual24
                and "dc24" not in self.held_sources
            )
        self.diag["requested"] = dict(target)
        self.diag["pv_priority"] = False
        if still_initial and self.running_dc48():
            # Preserve the voltage dwell while recovering another source.
            target["dc48"] = True
        coordinate_hold = self.diag["reason"] == "soc_coordinate_hold"
        expiry = current.expires if current is not None else self.request.expires
        retry_proof_required = (
            coordinate_hold
            or self.expired_fallback
            or not forecast_valid
            or (expiry is not None and now >= expiry)
        )
        retry_proven = self.psu48 is not None and self.permits_dc48_retry(
            self.psu48, restore_config
        )
        if self.coupled and (
            self.running_dc48()
            or (self.guard48 and (not retry_proof_required or retry_proven))
        ):
            # A hold can retain running support, but is no proof of an OFF trial.
            target["dc48"] = True
        target = self.owner.voltage_gate.apply(restore_config, target, dt_util.now())
        if coordinate_hold or source_evidence_lost:
            # A rejected optional removal cannot be retried via restore.
            # Restore sources already removed before a late revocation.
            target = {
                key: target[key]
                or (
                    key not in self.held_sources
                    and (
                        self.restore_prior_dc24
                        if key == "dc24"
                        else self.sources_before_transition[key]
                    )
                )
                for key in target
            }
            if not (
                protect[1]
                or self.voltage_requires_dc48(restore_config)
                or self.running_dc48()
                or (
                    "dc48" not in self.held_sources
                    and self.sources_before_transition["dc48"]
                )
                or retry_proven
            ):
                target["dc48"] = False
        if still_initial:
            # Preserve a waiting rail, and never retry an optional
            # 48 V edge through recovery after permission was lost.
            if "dc24" in self.waiting_sources:
                target["dc24"] = protect[0] and not self.manual24
            target["dc48"] = (
                protect[1] or self.voltage_requires_dc48(restore_config)
            ) and not self.manual48
        self.diag["desired"] = target
        self.diag["voltage_gate"] = dict(self.owner.voltage_gate.diagnostics)
        return target, still_initial, restore_config

    def grid_unavailable(self) -> bool:
        return self.owner._reserve_grid_available() is not True

    def may_shed_rail(self) -> bool:

        if self.grid_unavailable():
            self.rail_off_requested = True
            return True
        return False

    async def shed_grid_sources(self) -> bool:
        """Stop using grid sources only while the outage still holds."""
        if self.waiting_for_dcdc_off():
            await self.restore_dcdc_without_shedding()
            return False
        if (
            self.dcdc
            and self.psu24
            and (
                self.owner._entity_tristate(self.dcdc) is not True
                or self.owner._entity_tristate(self.psu24) is not False
            )
        ):
            if not await self.owner._sequence_dc24(
                False,
                self.psu24,
                may_start=self.grid_unavailable,
                may_remove=self.may_shed_rail,
                expected_bindings=(self.psu24, self.dcdc),
            ):
                return False
            if self.owner._entity_tristate(self.psu24) is not False:
                self.diag["reason"] = "awaiting_confirmation"
                return False
        elif self.dcdc and not await self.confirmed(self.dcdc, True):
            return False
        if not self.grid_unavailable():
            return False
        if self.psu24 and not self.dcdc and not await self.confirmed(self.psu24, False):
            return False
        self.owner._support_state["dc24"] = False
        if not self.grid_unavailable():
            return False
        if self.dcdc and self.owner._entity_tristate(self.dcdc) is not True:
            return False
        if self.psu48 and not await self.confirmed(self.psu48, False):
            return False
        self.owner._support_state["dc48"] = False
        return self.grid_unavailable() and (
            not self.dcdc or self.owner._entity_tristate(self.dcdc) is True
        )

    def protection_after_grid_return(self, current: SystemConfig) -> dict[str, bool]:
        now = dt_util.now()
        required = self.required_support(current)
        target = dict(zip(("dc24", "dc48"), required, strict=True))
        # Before the outage sequence sends PSU24-OFF, the existing
        # source can still complete its authorized rail transfer.
        # Once OFF is requested, only current protection can restart it.
        if (
            not target["dc24"]
            and not self.rail_off_requested
            and self.desired["dc24"]
            and current.support.dc24_available
            and self.restore_prior_dc24
            and self.psu24
            and self.owner._entity_tristate(self.psu24) is True
            and not self.pending_off(self.psu24)
            and not self.owner._actuation_shutdown
            and (not self.config.support.dc24_forced_on)
            and self.may_remove()
        ):
            target["dc24"] = True
            if self.diag["reason"] == "grid_supply_restored":
                self.diag["reason"] = "grid_supply_changed"
        self.diag["requested"] = dict(target)
        target = self.owner.voltage_gate.apply(current, target, now)
        self.diag["voltage_gate"] = dict(self.owner.voltage_gate.diagnostics)
        return target

    async def restore_grid_protection(self) -> None:
        """Replace the interrupted outage sequence with current protection."""
        self.diag["reason"] = "grid_supply_restored"
        self.diag["pv_priority"] = False
        current = self.owner.build_system_config()

        def may_restore(key: str) -> bool:
            return (
                not self.grid_unavailable()
                and self.protection_after_grid_return(current)[key]
                and self.inverter_blocked()
            )

        def may_restore_rail() -> bool:
            return (
                self.transfer_verified()
                and self.psu24 is not None
                and not self.pending_off(self.psu24)
                and may_restore("dc24")
            )

        if (
            self.psu24
            and self.dcdc
            and may_restore_rail()
            and (
                self.owner._entity_tristate(self.psu24) is not True
                or self.owner._entity_tristate(self.dcdc) is not False
            )
        ):
            await self.owner._sequence_dc24(
                True,
                self.psu24,
                may_start=may_restore_rail,
                may_remove=may_restore_rail,
                require_inverter_block=True,
                expected_bindings=(self.psu24, self.dcdc),
            )
        if self.psu48 and not self.pending_off(self.psu48) and may_restore("dc48"):
            await self.confirmed(self.psu48, True)
        if self.grid_unavailable():
            return
        target = self.protection_after_grid_return(current)
        permitted = {
            **target,
            "dc24": target["dc24"] and self.transfer_verified(),
        }
        self.diag["desired"] = permitted
        for key, entity in (("dc24", self.psu24), ("dc48", self.psu48)):
            self.owner._support_state[key] = bool(
                entity
                and not self.pending_off(entity)
                and self.owner._entity_tristate(entity) is True
                and (
                    key != "dc24"
                    or (self.dcdc and self.owner._entity_tristate(self.dcdc) is False)
                )
            )
        pending = [
            key
            for key, needed in permitted.items()
            if needed and not self.owner._support_state[key]
        ]
        self.diag["grid_restore_pending"] = pending
        blocked = not any(permitted.values()) or self.inverter_blocked()
        if pending and self.diag["reason"] == "grid_supply_restored":
            self.diag["reason"] = "grid_restore_pending"
        if pending or not blocked or self.unknown_rail_origin:
            self.owner._schedule_replan()

    def startup_plan_valid(self) -> bool:
        now = dt_util.utcnow()
        return (
            self.startup_plan is not None
            and self.owner.live_ac.envelope is self.startup_plan
            and self.startup_plan.dc_sources[0]
            and now < self.startup_plan.expires
            and self.request.sources[0]
            and self.request.expires is not None
            and now < self.request.expires
            and self.request.plan_revision == self.owner.live_ac.plan_revision
            and self.request.handover_revision
            >= self.owner._support_handover_changes["dc24"]
            and not self.owner.support_handed_over("dc24")
            and not self.owner._actuation_shutdown
            and self.stability.binding == self.startup_binding
        )
