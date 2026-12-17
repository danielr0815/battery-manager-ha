"""Ordered house-supply transitions and physical confirmation policy."""

from __future__ import annotations

from dataclasses import dataclass, replace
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
from .core.live_ac import LIVE_AC_PLAN_MAX_AGE_S
from .core.model import PlanInputs, SocCoordinateSnapshot
from .core.support import support_state
from .dc24_stability import HOLD_REASON, PV_REASON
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


def _record_expiry(inputs: PlanInputs) -> datetime:
    """Legacy source plans also end at their first slot or the freshness limit."""
    return min(
        dt_util.as_utc(inputs.now) + timedelta(seconds=LIVE_AC_PLAN_MAX_AGE_S),
        dt_util.as_utc(inputs.slots[0].start)
        + timedelta(hours=inputs.slots[0].duration)
        if inputs.slots
        else dt_util.as_utc(inputs.now),
    )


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
            if dt_util.as_utc(now) < _record_expiry(inputs):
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
        else _record_expiry(record[1])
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
    desired = dict(zip(("dc24", "dc48"), request.sources, strict=True))
    inverter = request.inverter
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
            forecast_valid = self.published_pv_authority_valid()
            expired_fallback = False
            if (
                not forecast_valid
                or request.plan_revision != self.live_ac.plan_revision
                or (request.expires is not None and dt_util.utcnow() >= request.expires)
                or (
                    request.initial_protection and not _awaiting_first_publication(self)
                )
            ):
                valid = (
                    forecast_valid
                    and envelope is not None
                    and dt_util.utcnow() < envelope.expires
                )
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
                    expired_fallback = dt_util.utcnow() >= envelope.expires
                expires = envelope.expires if envelope is not None and valid else None
                record = self._last_planner_recording
                if (
                    envelope is None
                    and record is not None
                    and not record[0].reserve.enabled
                ):
                    config, recorded_inputs, recorded_result = record
                    expires = _record_expiry(recorded_inputs)
                    valid = (
                        forecast_valid
                        and not self._actuation_shutdown
                        and dt_util.utcnow() < expires
                    )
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
                    envelope.market_dc24_target
                    if envelope is not None and valid
                    else None,
                    initial_protection=request.initial_protection
                    and _awaiting_first_publication(self),
                    protection_soc_missing=request.protection_soc_missing,
                )
            initial_protection = (
                request.initial_protection and _awaiting_first_publication(self)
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
                    desired[key] = protected or (
                        key not in changed_paths and desired[key]
                    )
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

            async def confirmed(entity: str, on: bool) -> bool:
                if self._entity_tristate(entity) is on:
                    return True
                if (
                    live_stability
                    and entity == psu48
                    and not on
                    and self._entity_tristate(entity) is None
                    and self._reserve_grid_available() is True
                ):
                    # The relay can become unknown while the inverter is
                    # being blocked, including during a recovery pass.
                    diag["reason"] = "awaiting_confirmation"
                    return False
                if not await self._switch_entity(entity, on, actor_owner=SUPPLY_OWNER):
                    diag["reason"] = "command_failed"
                    return False
                if self._entity_tristate(entity) is not on:
                    diag["reason"] = "awaiting_confirmation"
                    return False
                return True

            def inverter_blocked() -> bool:
                if self._inverter_limit_confirmed(True):
                    return True
                self._inverter_recommendation = False
                self._inverter_control["confirmed"] = False
                diag["reason"] = "inverter_block_unconfirmed"
                return False

            def pending_off(entity: str) -> bool:
                # An old ON report cannot authorize removing the other rail
                # source while our OFF request is still catching up.
                command = self._supply_actor_requests.get(entity)
                return bool(
                    command
                    and not command.desired
                    and command.state in ("pending", "service_failed")
                )

            def running_dc48() -> bool:
                return bool(
                    psu48
                    and self._entity_tristate(psu48) is True
                    and not pending_off(psu48)
                )

            def voltage_requires_dc48(current: SystemConfig) -> bool:
                return (
                    current.support.adaptive_voltage_gate
                    and self.voltage_gate.diagnostics.get("reason")
                    == "protection_readiness"
                )

            def waiting_for_dcdc_off() -> bool:
                if not dcdc or not (pending_off(dcdc) or self._unconfirmed_dcdc_off):
                    return False
                # A command to turn DC/DC back on would replace our pending
                # OFF request and could adopt the old ON as its confirmation.
                diag["reason"] = "awaiting_confirmation"
                self._schedule_replan()
                return True

            async def restore_dcdc_without_shedding() -> None:
                if dcdc and self._unconfirmed_dcdc_off and not pending_off(dcdc):
                    await confirmed(dcdc, True)

            def transfer_verified() -> bool:
                if not config.reserve.enabled or self.raw_config.get(
                    CONF_RESERVE_TRANSFER_VERIFIED
                ):
                    return True
                diag["dc24_block_reason"] = "transfer_unverified"
                return False

            def required_support(
                current: SystemConfig, *, keep_dc24: bool = False
            ) -> tuple[bool, bool]:
                soc = self._get_soc(dt_util.now())
                return support_state(
                    current,
                    soc if soc is not None else current.battery.soc_min_percent,
                    keep_dc24 and current.support.dc24_active,
                    False,
                    keep_dc24,
                )

            def initial_requirements(
                current: SystemConfig, *, honor_loss_report: bool = False
            ) -> tuple[bool, bool]:
                # The startup store may hold an old economic ON. Apply
                # protection hysteresis to the source actually supplying DC.
                psu24_active = bool(
                    psu24
                    and self._entity_tristate(psu24) is True
                    and (not dcdc or self._entity_tristate(dcdc) is False)
                    and not pending_off(psu24)
                )
                # The submitted loss authorizes proposing support. Guards
                # after an await must reevaluate physical permission.
                soc = (
                    None
                    if honor_loss_report and request.protection_soc_missing
                    else self._get_soc(dt_util.now())
                )
                return support_state(
                    current,
                    soc if soc is not None else current.battery.soc_min_percent,
                    psu24_active,
                    running_dc48(),
                    True,
                )

            if (
                psu24
                and dcdc
                and self._entity_tristate(psu24) is False
                and self._entity_tristate(dcdc) is False
                and (
                    not config.reserve.enabled or self._reserve_grid_available() is True
                )
                and not waiting_for_dcdc_off()
            ):
                # Handback may leave both sources off. Restoring the battery
                # path is safe before any inverter or grid-source transition.
                await confirmed(dcdc, True)

            if initial_protection:
                desired = dict(
                    zip(
                        ("dc24", "dc48"),
                        initial_requirements(config, honor_loss_report=True),
                        strict=True,
                    )
                )
                diag["desired"] = dict(desired)
            elif config.reserve.enabled:
                # Planning may have waited while SOC changed. The ownership
                # lock protects this final check of the latest measurement.
                soc = self._get_soc(dt_util.now())
                protect24, protect48 = support_state(
                    config,
                    soc if soc is not None else config.battery.soc_min_percent,
                    False,
                    False,
                    False,
                )
                desired = {
                    "dc24": desired["dc24"] or protect24,
                    "dc48": desired["dc48"] or protect48,
                }
                diag["desired"] = dict(desired)

            if inverter and not self._soc_permits_ac_release():
                inverter = False
                diag["reason"] = "soc_protection"

            planned_desired = dict(desired)
            diag["requested"] = dict(planned_desired)
            startup_parallel = False
            waiting_sources: set[str] = set()

            def phase_changed() -> bool:
                if (
                    initial_protection
                    or not config.reserve.enabled
                    or expired_fallback
                    or diag.get("pv_priority")
                ):
                    return False
                soc = self._get_soc(dt_util.now())
                protective = support_state(
                    config,
                    soc if soc is not None else config.battery.soc_min_percent,
                    False,
                    False,
                    False,
                )
                if any(protective):
                    return False  # A stale economic intent never delays protection.
                phases = self.source_phases.deadlines(dt_util.utcnow())
                captured = (
                    config.support.dc24_phase_until,
                    config.support.dc48_phase_until,
                )
                return any(
                    current > previous and desired[key] != self._support_state[key]
                    for key, current, previous in zip(
                        ("dc24", "dc48"),
                        phases,
                        captured,
                        strict=True,
                    )
                )

            if phase_changed():
                # A source was confirmed while this plan was computing.
                self._inverter_recommendation = False
                await self._confirm_inverter_limit(True, diag)
                diag["reason"] = "source_phase_changed"
                self._schedule_replan()
                return
            diag["source_phases"] = self.source_phases.diagnostic(dt_util.utcnow())
            held_sources = self.source_phases.handover_sources(dt_util.utcnow())
            held_sources = {
                key: on for key, on in held_sources.items() if not desired[key]
            }
            # Account for the expiring plan handover during voltage hysteresis.
            # Keep the actual no-write permission separate from the PSU targets.
            voltage_desired = {**planned_desired, **held_sources}
            coupled = bool(live_stability and psu48 and not initial_protection)
            power_plan = stability.power_plan if coupled else None
            battery_phase = bool(power_plan and power_plan.battery_phase)
            pv_priority = not power_plan and self.live_ac.pv_source_permission(config)
            guard48 = None
            if coupled and self._reserve_grid_available() is True:
                # Both the planner and direct PV priority propose economic
                # removals. Check these before voltage hysteresis, so a failed
                # proposal cannot reset the voltage gate's running dwell.
                valid_intent = bool(
                    request.expires is not None
                    and request.dc24_reason
                    and self.raw_config.get(CONF_RESERVE_TRANSFER_VERIFIED)
                    and not changed_paths
                )
                guard48 = stability.require48(allow_trial=valid_intent)
                deviation = stability.sustained_deficit(now.timestamp())
                if power_plan:
                    diag["dc_power_plan"] = {
                        "native_w": power_plan.native_w,
                        "converter_w": power_plan.converter_w,
                        "solar_w": power_plan.solar_w,
                        "battery_phase": battery_phase,
                        "battery_draw_w": power_plan.battery_draw_w,
                    }
                if (
                    power_plan
                    and valid_intent
                    and (not battery_phase or deviation)
                    and request.dc24_reason
                    not in (
                        "dc_support_protection",
                        "soc_coordinate_hold",
                    )
                ):
                    # A newly published holding plan and a brief load spike
                    # cannot undo a verified first stage. Reassess the rail
                    # first, then measure the remaining native demand anew.
                    if deviation:
                        voltage_desired["dc24"] = True
                    elif stability.solar24.ready(now.timestamp()):
                        voltage_desired["dc24"] = False
                    voltage_desired["dc48"] = bool(
                        guard48 or required_support(config)[1]
                    )
                else:
                    voltage_desired["dc48"] = bool(
                        guard48 or (voltage_desired["dc48"] and not pv_priority)
                    )
                diag["dc48_stability"] = guard48 or (
                    "pv_trial" if stability.trial_started is not None else "pv_ready"
                )
            preserve_dc48 = initial_protection and not planned_desired["dc48"]
            if preserve_dc48 and psu48:
                # Give a running source the normal upper voltage cutoff and
                # hold time. An unconfirmed or stopped source has no request.
                voltage_desired["dc48"] = running_dc48()
            desired = self.voltage_gate.apply(config, voltage_desired, now)
            if (
                coupled
                and guard48
                and psu48
                and self._entity_tristate(psu48) is None
                and (not desired["dc48"] or not planned_desired["dc48"])
                and not voltage_requires_dc48(config)
            ):
                # Unknown physical state supplies no switching edge in either
                # direction. Protection may still request readiness.
                psu48 = None
            preserve_dc48 = preserve_dc48 and not voltage_requires_dc48(config)
            if (
                preserve_dc48
                and psu48
                and (not voltage_desired["dc48"] or desired["dc48"])
            ):
                waiting_sources.add("dc48")
            held_sources = {key: on for key, on in held_sources.items() if desired[key]}
            if held_sources:
                diag["plan_handover"] = {
                    "until": self.source_phases.handover_deadline(),
                    "sources": list(held_sources),
                }
            diag["desired"] = dict(desired)
            diag["voltage_gate"] = dict(self.voltage_gate.diagnostics)

            def may_remove() -> bool:
                """Every await can revoke source permission, including rail overlap."""
                recorded_revision = getattr(
                    self, "_last_planner_recording_revision", None
                )
                changed = (
                    request.plan_revision != self.live_ac.plan_revision
                    or (
                        self.live_ac.envelope is None
                        and recorded_revision is not None
                        and recorded_revision != self.live_ac.plan_revision
                    )
                    or (initial_protection and not _awaiting_first_publication(self))
                )
                expired = (
                    request.expires is not None and dt_util.utcnow() >= request.expires
                )
                coordinate_valid = self.voltage_gate.coordinate_permission_valid(
                    request.soc_coordinate,
                    direct_pv_proven=bool(diag.get("pv_priority"))
                    and self.live_ac.pv_source_permission(config),
                )
                if not coordinate_valid:
                    diag["reason"] = "soc_coordinate_hold"
                    self._schedule_replan()
                elif changed or expired:
                    diag["reason"] = "plan_changed" if changed else "plan_expired"
                elif held_sources and (
                    held_sources.keys()
                    - self.source_phases.handover_sources(dt_util.utcnow()).keys()
                ):
                    diag["reason"] = "plan_handover_ended"
                elif (
                    not diag.get("pv_priority")
                    and not self.published_pv_authority_valid()
                ):
                    diag["reason"] = "pv_forecast_evidence_lost"
                    self._schedule_replan()
                elif phase_changed():
                    diag["reason"] = "source_phase_changed"
                    self._schedule_replan()
                elif diag.get("pv_priority") and not self.live_ac.pv_source_permission(
                    config
                ):
                    diag["reason"] = "pv_permission_expired"
                elif (
                    config.reserve.enabled
                    and self._reserve_grid_available() is not True
                ):
                    stability.reset_pair()
                    diag["reason"] = "grid_supply_changed"
                elif (
                    not diag.get("pv_priority")
                    and "dc48" not in waiting_sources
                    and self.voltage_gate.apply(config, voltage_desired, dt_util.now())[
                        "dc48"
                    ]
                    != desired["dc48"]
                ):
                    diag["reason"] = "voltage_gate_changed"
                elif config.reserve.enabled:
                    current_soc = self._get_soc(dt_util.now())
                    protect = support_state(
                        config,
                        current_soc
                        if current_soc is not None
                        else config.battery.soc_min_percent,
                        False,
                        False,
                        False,
                    )
                    if any(
                        required and not desired[key]
                        for key, required in zip(("dc24", "dc48"), protect, strict=True)
                    ):
                        diag["reason"] = "soc_protection"
                    else:
                        return True
                else:
                    return True
                if held_sources:
                    diag["plan_handover"] = None
                self.live_ac.pv_active = False
                self.live_ac._pv_restore_pending = True
                return False

            async def restore_required() -> None:
                """Restore through this owner before releasing its transition lock."""
                if diag["reason"] == "source_phase_changed":
                    # The old envelope cannot authorize undoing a source whose
                    # late confirmation invalidated this transition.
                    await self._confirm_inverter_limit(True, diag)
                    return
                if self._reserve_grid_available() is not True:
                    return
                current = self.live_ac.envelope
                still_initial = initial_protection and _awaiting_first_publication(self)
                diag["initial_protection"] = still_initial
                forecast_valid = self.published_pv_authority_valid()
                target = (
                    dict(planned_desired)
                    if forecast_valid
                    else {"dc24": False, "dc48": False}
                )
                if current is not None:
                    target = dict(
                        zip(
                            ("dc24", "dc48"),
                            current.dc_sources
                            if forecast_valid and dt_util.utcnow() < current.expires
                            else (False, False),
                            strict=True,
                        )
                    )
                restore_config = current.config if current is not None else config
                record = self._last_planner_recording
                if (
                    current is None
                    and record is not None
                    and not record[0].reserve.enabled
                ):
                    restore_config, recorded_inputs, recorded_result = record
                    valid = (
                        forecast_valid
                        and not self._actuation_shutdown
                        and dt_util.utcnow() < _record_expiry(recorded_inputs)
                    )
                    target = {
                        "dc24": valid and recorded_result.support_dc24_now,
                        "dc48": valid and requested_dc48(recorded_result),
                    }
                protect = (
                    initial_requirements(restore_config)
                    if still_initial
                    else required_support(restore_config)
                )
                target = {
                    key: not self.support_handed_over(key)
                    and (
                        required
                        or (
                            target[key]
                            and self._published_support_handover_revision
                            >= self._support_handover_changes[key]
                        )
                    )
                    for key, required in zip(("dc24", "dc48"), protect, strict=True)
                }
                if unknown_rail_origin:
                    target["dc24"] = protect[0] and not manual24
                    self._schedule_replan()
                elif (
                    restore_config.reserve.enabled
                    and self.dc24_stability.enabled
                    and not protect[0]
                ):
                    # The restore path may restore the source it just removed.
                    # It must not turn a rejected economic proposal into a write.
                    target["dc24"] = (
                        restore_prior_dc24
                        and not manual24
                        and "dc24" not in held_sources
                    )
                diag["requested"] = dict(target)
                diag["pv_priority"] = False
                if still_initial and running_dc48():
                    # Preserve the voltage dwell while recovering another source.
                    target["dc48"] = True
                if coupled and (running_dc48() or guard48):
                    # Recovery is never a new voluntary release authority.
                    target["dc48"] = True
                target = self.voltage_gate.apply(restore_config, target, dt_util.now())
                if diag["reason"] == "soc_coordinate_hold":
                    # A rejected optional removal cannot be retried via restore.
                    # Restore sources already removed before a late revocation.
                    target = {
                        key: target[key]
                        or (
                            key not in held_sources
                            and (
                                restore_prior_dc24
                                if key == "dc24"
                                else sources_before_transition[key]
                            )
                        )
                        for key in target
                    }
                if still_initial:
                    # Preserve a waiting rail, and never retry an optional
                    # 48 V edge through recovery after permission was lost.
                    if "dc24" in waiting_sources:
                        target["dc24"] = protect[0] and not manual24
                    target["dc48"] = (
                        protect[1] or voltage_requires_dc48(restore_config)
                    ) and not manual48
                diag["desired"] = target
                diag["voltage_gate"] = dict(self.voltage_gate.diagnostics)
                if any(target.values()):
                    self._inverter_recommendation = False
                    if not await self._confirm_inverter_limit(True, diag):
                        return
                if (
                    target["dc24"]
                    and psu24
                    and transfer_verified()
                    and self._reserve_grid_available() is True
                ):

                    def may_restore_rail() -> bool:
                        return (
                            self._reserve_grid_available() is True
                            and transfer_verified()
                            and inverter_blocked()
                            and psu24 is not None
                            and not pending_off(psu24)
                            and (
                                not unknown_rail_origin
                                or required_support(restore_config)[0]
                            )
                        )

                    if dcdc:
                        restored = await self._sequence_dc24(
                            True,
                            psu24,
                            may_start=may_restore_rail,
                            may_remove=may_restore_rail,
                            require_inverter_block=True,
                        )
                        if not restored or self._entity_tristate(dcdc) is not False:
                            return
                    elif not may_restore_rail() or not await confirmed(psu24, True):
                        return
                    self._support_state["dc24"] = True
                if (
                    psu48
                    and (not still_initial or target["dc48"])
                    and self._reserve_grid_available() is True
                    and ("dc48" not in held_sources or target["dc48"])
                    and (
                        not pending_off(psu48) and inverter_blocked()
                        if target["dc48"]
                        else may_remove()
                    )
                    and await confirmed(psu48, target["dc48"])
                ):
                    self._support_state["dc48"] = target["dc48"]

            def grid_unavailable() -> bool:
                return self._reserve_grid_available() is not True

            rail_off_requested = False

            def may_shed_rail() -> bool:
                nonlocal rail_off_requested
                if grid_unavailable():
                    rail_off_requested = True
                    return True
                return False

            async def shed_grid_sources() -> bool:
                """Stop using grid sources only while the outage still holds."""
                if waiting_for_dcdc_off():
                    await restore_dcdc_without_shedding()
                    return False
                if (
                    dcdc
                    and psu24
                    and (
                        self._entity_tristate(dcdc) is not True
                        or self._entity_tristate(psu24) is not False
                    )
                ):
                    if not await self._sequence_dc24(
                        False,
                        psu24,
                        may_start=grid_unavailable,
                        may_remove=may_shed_rail,
                    ):
                        return False
                    if self._entity_tristate(psu24) is not False:
                        diag["reason"] = "awaiting_confirmation"
                        return False
                elif dcdc and not await confirmed(dcdc, True):
                    return False
                if not grid_unavailable():
                    return False
                if psu24 and not dcdc and not await confirmed(psu24, False):
                    return False
                self._support_state["dc24"] = False
                if not grid_unavailable():
                    return False
                if dcdc and self._entity_tristate(dcdc) is not True:
                    return False
                if psu48 and not await confirmed(psu48, False):
                    return False
                self._support_state["dc48"] = False
                return grid_unavailable() and (
                    not dcdc or self._entity_tristate(dcdc) is True
                )

            def protection_after_grid_return(current: SystemConfig) -> dict[str, bool]:
                now = dt_util.now()
                required = required_support(current)
                target = dict(zip(("dc24", "dc48"), required, strict=True))
                # Before the outage sequence sends PSU24-OFF, the existing
                # source can still complete its authorized rail transfer.
                # Once OFF is requested, only current protection can restart it.
                if (
                    not target["dc24"]
                    and not rail_off_requested
                    and desired["dc24"]
                    and current.support.dc24_available
                    and restore_prior_dc24
                    and psu24
                    and self._entity_tristate(psu24) is True
                    and not pending_off(psu24)
                    and not self._actuation_shutdown
                    and (not config.support.dc24_forced_on)
                    and may_remove()
                ):
                    target["dc24"] = True
                    if diag["reason"] == "grid_supply_restored":
                        diag["reason"] = "grid_supply_changed"
                diag["requested"] = dict(target)
                target = self.voltage_gate.apply(current, target, now)
                diag["voltage_gate"] = dict(self.voltage_gate.diagnostics)
                return target

            async def restore_grid_protection() -> None:
                """Replace the interrupted outage sequence with current protection."""
                diag["reason"] = "grid_supply_restored"
                diag["pv_priority"] = False
                current = self.build_system_config()

                def may_restore(key: str) -> bool:
                    return (
                        not grid_unavailable()
                        and protection_after_grid_return(current)[key]
                        and inverter_blocked()
                    )

                def may_restore_rail() -> bool:
                    return (
                        transfer_verified()
                        and psu24 is not None
                        and not pending_off(psu24)
                        and may_restore("dc24")
                    )

                if (
                    psu24
                    and dcdc
                    and may_restore_rail()
                    and (
                        self._entity_tristate(psu24) is not True
                        or self._entity_tristate(dcdc) is not False
                    )
                ):
                    await self._sequence_dc24(
                        True,
                        psu24,
                        may_start=may_restore_rail,
                        may_remove=may_restore_rail,
                        require_inverter_block=True,
                    )
                if psu48 and not pending_off(psu48) and may_restore("dc48"):
                    await confirmed(psu48, True)
                if grid_unavailable():
                    return
                target = protection_after_grid_return(current)
                permitted = {
                    **target,
                    "dc24": target["dc24"] and transfer_verified(),
                }
                diag["desired"] = permitted
                for key, entity in (("dc24", psu24), ("dc48", psu48)):
                    self._support_state[key] = bool(
                        entity
                        and not pending_off(entity)
                        and self._entity_tristate(entity) is True
                        and (
                            key != "dc24"
                            or (dcdc and self._entity_tristate(dcdc) is False)
                        )
                    )
                pending = [
                    key
                    for key, needed in permitted.items()
                    if needed and not self._support_state[key]
                ]
                diag["grid_restore_pending"] = pending
                blocked = not any(permitted.values()) or inverter_blocked()
                if pending and diag["reason"] == "grid_supply_restored":
                    diag["reason"] = "grid_restore_pending"
                if pending or not blocked or unknown_rail_origin:
                    self._schedule_replan()

            if pv_priority and not (coupled and guard48):
                desired = {
                    "dc24": bool(live_stability and desired["dc24"]),
                    "dc48": desired["dc48"] if coupled else False,
                }
                diag["desired"] = dict(desired)
                diag["pv_priority"] = True

            if config.reserve.enabled and grid_unavailable():
                stability.reset_pair()
                self._inverter_recommendation = False
                diag["reason"] = "grid_supply_unavailable"
                shed = await shed_grid_sources()
                saw_grid_return = not grid_unavailable()
                # A full-power reserve permission also needs fresh protection
                # evidence. The final actuator guard can revoke an old proposal.
                blocked = (
                    not shed
                    or self._reserve_grid_available() is False
                    or not inverter
                    or not self._soc_permits_ac_release()
                )
                confirmed_limit = await self._confirm_inverter_limit(blocked, diag)
                if not grid_unavailable():
                    saw_grid_return = True
                    if not blocked:
                        await self._confirm_inverter_limit(True, diag)
                    if not grid_unavailable():
                        await restore_grid_protection()
                        if not grid_unavailable():
                            return
                if saw_grid_return:
                    # Renewed loss during takeover: prefer the battery rail
                    # again. Further flapping can settle in the normal retry.
                    diag["reason"] = "grid_supply_unavailable"
                    await shed_grid_sources()
                    await self._confirm_inverter_limit(True, diag)
                    self._schedule_replan()
                    return
                if not blocked and self._reserve_grid_available() is False:
                    await self._confirm_inverter_limit(True, diag)
                    return
                self._inverter_recommendation = bool(
                    not blocked
                    and confirmed_limit
                    and diag.get("discharge_limit_target_w", 0) > 0
                )
                if shed:
                    diag["reason"] = "grid_supply_unavailable"
                return

            verified_transfer = transfer_verified()
            if not verified_transfer:
                desired = {**desired, "dc24": False}
                diag["desired"] = dict(desired)

            guarded_reason: str | None = None
            startup_binding = stability.binding
            startup_plan = self.live_ac.envelope

            def startup_plan_valid() -> bool:
                now = dt_util.utcnow()
                return (
                    startup_plan is not None
                    and self.live_ac.envelope is startup_plan
                    and startup_plan.dc_sources[0]
                    and now < startup_plan.expires
                    and request.sources[0]
                    and request.expires is not None
                    and now < request.expires
                    and request.plan_revision == self.live_ac.plan_revision
                    and request.handover_revision
                    >= self._support_handover_changes["dc24"]
                    and not self.support_handed_over("dc24")
                    and not self._actuation_shutdown
                    and stability.binding == startup_binding
                )

            hold_unconfirmed_rail = False
            protective24 = False
            if live_stability:
                stability.observe()
                # Disabling the verified grid transfer supplies no authority
                # to shed a PSU whose previous exclusive source is unknown.
                hold_unconfirmed_rail = not verified_transfer and (
                    coupled
                    or (stability.completed is None and stability.restored is None)
                )
            if live_stability and verified_transfer:
                protective24, _ = (
                    initial_requirements(config, honor_loss_report=True)
                    if initial_protection
                    else required_support(config, keep_dc24=not unknown_rail_origin)
                )
                reason = request.dc24_reason
                current = stability.completed
                if protective24:
                    desired["dc24"] = True
                    diag["desired"] = dict(desired)
                    diag["dc24_stability"] = "protection_immediate"
                elif (
                    stability.states() == (True, True)
                    and current is None
                    and stability.restored
                ):
                    desired["dc24"] = stability.restored[0]
                    diag["desired"] = dict(desired)
                    diag["dc24_stability"] = "restore_previous_source"
                elif initial_protection:
                    waiting_sources.add("dc24")
                elif (
                    current is None
                    and stability.restored is None
                    and desired["dc24"]
                    and startup_plan_valid()
                    and psu24 is not None
                    and dcdc is not None
                    and psu24 != dcdc
                    and (self.rail_feedback.binding(psu24) or psu24)
                    != (self.rail_feedback.binding(dcdc) or dcdc)
                    and stability.states() == (True, True)
                    and not self._unconfirmed_dcdc_off
                    and all(
                        (command := self._supply_actor_requests.get(actor)) is None
                        or command.state == "confirmed"
                        for actor in (psu24, dcdc)
                    )
                ):
                    # The confirmed parallel state has no exclusive source or
                    # elapsed run time to restore. Finish the live PSU intent.
                    startup_parallel = True
                    diag["dc24_stability"] = "startup_parallel_recovery"
                elif current and current[0] != desired["dc24"]:
                    if coupled and not desired["dc24"]:
                        reason = (
                            "dc_market_supply"
                            if battery_phase
                            else PV_REASON
                            if reason
                            else None
                        )
                    elif power_plan and desired["dc24"]:
                        reason = HOLD_REASON if reason else None
                    elif (
                        reason == "pv_headroom_preparation"
                        and not desired["dc24"]
                        and inverter
                    ):
                        reason = "pv_headroom_preparation"
                    elif request.market_dc24_target is desired["dc24"]:
                        reason = "dc_market_supply"
                    else:
                        reason = (
                            (HOLD_REASON if desired["dc24"] else PV_REASON)
                            if reason
                            else None
                        )
                    stability_block = None
                    if reason is None or request.expires is None:
                        stability_block = "plan_evidence_missing"
                    elif coupled and not desired["dc24"] and guard48 == "pv_retry_hold":
                        # Voltage hysteresis may leave 48 V physically OFF.
                        # The failed takeover still binds both sources.
                        stability_block = guard48
                    elif reason != "pv_headroom_preparation":
                        stability_block = stability.block(
                            desired["dc24"], reason, request.plan_revision
                        )
                        if coupled and not desired["dc24"] and desired["dc48"]:
                            stability_block = stability_block or "48v_support_required"
                    if stability_block is None:
                        guarded_reason = (
                            reason if reason != "pv_headroom_preparation" else None
                        )
                    else:
                        stability.admitted = None
                        desired["dc24"] = current[0]
                        diag["desired"] = dict(desired)
                        diag["dc24_stability"] = stability_block
                elif current is None:
                    hold_unconfirmed_rail = True
            elif initial_protection and psu24 and not desired["dc24"]:
                waiting_sources.add("dc24")

            if hold_unconfirmed_rail:
                # An uncertain rail belongs to the existing recovery
                # paths. No optional transition may use it as evidence.
                diag["dc24_stability"] = "source_unconfirmed"
                desired["dc24"] = bool(psu24 and self._entity_tristate(psu24))
                diag["desired"] = dict(desired)
                inverter = False
                psu24 = dcdc = None

            diag["source_switch_reasons"] = {
                "dc24": (
                    "soc_protection"
                    if protective24
                    else "awaiting_first_plan"
                    if "dc24" in waiting_sources
                    else guarded_reason
                    or (
                        "plan_expired_protection"
                        if expired_fallback
                        else request.dc24_reason
                    )
                ),
                "dc48": (
                    "awaiting_first_plan"
                    if "dc48" in waiting_sources
                    else guard48
                    if guard48 and desired["dc48"]
                    else diag["voltage_gate"].get("reason")
                    if config.support.adaptive_voltage_gate
                    and diag["voltage_gate"].get("reason") != "no_request"
                    else "plan_expired_protection"
                    if expired_fallback
                    else "plan_dc48_target"
                ),
            }
            diag["startup_waiting_sources"] = sorted(waiting_sources)

            # Even an unexpected external PSU activation blocks AC immediately.
            # Release comes last, after all source confirmations below.
            physical_support = self.automatic_support_active_or_unknown()
            waiting_for_rail = (
                not manual24 and not desired["dc24"] and waiting_for_dcdc_off()
            )
            if (
                waiting_for_rail
                or not inverter
                or any(desired.values())
                or physical_support
            ):
                self._inverter_recommendation = False
                if not await self._confirm_inverter_limit(True, diag):
                    diag["reason"] = "inverter_block_unconfirmed"
                    return
            if waiting_for_rail:
                await restore_dcdc_without_shedding()
                return
            if preserve_dc48 and psu48 and not running_dc48():
                # Confirmation may have changed while AC was being blocked.
                waiting_sources.add("dc48")
                diag["startup_waiting_sources"] = sorted(waiting_sources)
            if held_sources and not may_remove():
                await restore_required()
                self._schedule_replan()
                return
            if (
                coupled
                and (stability.trial_started is not None or guard48 == "pv_retry_hold")
                and stability.pending48_off()
            ):
                # The original OFF still owns the feedback. Neither a stale
                # ON nor an unknown report authorizes another 48 V edge.
                # Independent 24 V protection must still be able to proceed.
                diag["reason"] = "awaiting_confirmation"
                if not protective24:
                    return
                psu48 = None
            if (
                psu48
                and "dc48" not in waiting_sources
                and not desired["dc48"]
                and self.hass.states.is_state(psu48, "off")
                and self._entity_tristate(psu48) is None
            ):
                # An optimistic/restored OFF is neither confirmation nor a
                # new switching edge. Do not start a minimum dwell on it.
                diag["reason"] = "awaiting_confirmation"
                return

            # Blocking/confirmation above may have consumed real time.
            now = dt_util.now()
            interval = timedelta(seconds=config.control.min_switch_interval_s)
            changes = any(
                key not in held_sources
                and key not in waiting_sources
                and entity
                and self._entity_tristate(entity) is not desired[key]
                for key, entity in (("dc24", psu24), ("dc48", psu48))
            )
            current_soc = (
                self._get_soc(dt_util.now()) if config.reserve.enabled else None
            )
            safety_restore = config.reserve.enabled and (
                current_soc is None
                or current_soc <= config.control.support_dc24_activate_soc
                or current_soc <= config.control.support_dc48_activate_soc
            )
            if (
                not safety_restore
                and changes
                and self._last_support_switch is not None
                and now - self._last_support_switch < interval
            ):
                diag["reason"] = "minimum_switch_interval"
                return
            if changes and not initial_protection:
                # The startup pass has no economic command interval to book.
                # Reconciliation records any physical source confirmation.
                self._last_support_switch = now

            # Remove 48 V support before returning the rail to the battery.
            if psu48 and not desired["dc48"] and "dc48" not in waiting_sources:
                if not may_remove():
                    await restore_required()
                    return
                if (
                    coupled
                    and not guard48
                    and not battery_phase
                    and self._entity_tristate(psu48) is not False
                ):
                    # The inverter command may have waited while PV collapsed.
                    # Only a qualified ON episode can start the bounded trial.
                    stability.observe()
                    if (
                        not stability.pre48.ready(dt_util.utcnow().timestamp())
                        or stability.qualification48 != "qualified"
                    ):
                        diag["dc48_stability"] = "precheck_revoked"
                        self._schedule_replan()
                        return
                    stability.trial_started = dt_util.utcnow().timestamp()
                    diag["dc48_stability"] = "pv_trial"
                    diag["source_switch_reasons"]["dc48"] = "pv_trial"
                if not await confirmed(psu48, False):
                    return
                self._support_state["dc48"] = False
                if coupled and stability.trial_started is not None:
                    stability.observe()
                if not may_remove():
                    await restore_required()
                    return
            if (
                psu24
                and dcdc
                and "dc24" not in held_sources
                and "dc24" not in waiting_sources
            ):
                target24 = desired["dc24"]
                if self._entity_tristate(
                    psu24
                ) is not target24 or self._entity_tristate(dcdc) is not (not target24):
                    dcdc_proof = (
                        self.rail_feedback.report(dcdc) if startup_parallel else None
                    )
                    previous_dcdc_request = self._supply_actor_requests.get(dcdc)

                    def startup_feedback_valid(actor: str = dcdc) -> bool:
                        report = self.rail_feedback.report(actor)
                        if report is None or dcdc_proof is None or not dcdc_proof[0]:
                            return False
                        if report[0]:
                            return report[2] == dcdc_proof[2]
                        # The common guard runs again after the OFF service.
                        # Only this attempt's confirmed OFF can finish it.
                        command = self._supply_actor_requests.get(actor)
                        return (
                            command is not None
                            and command is not previous_dcdc_request
                            and not command.desired
                            and command.state == "confirmed"
                            and report[1] >= command.requested_at
                        )

                    def stability_still_valid() -> bool:
                        if guarded_reason is None or stability.source() is target24:
                            return True
                        if stability.admitted == (
                            target24,
                            guarded_reason,
                            request.plan_revision,
                        ) and (stability.overlap(guarded_reason)):
                            return True
                        stability.admitted = None
                        diag["dc24_stability"] = "overlap_evidence_lost"
                        return False

                    def may_start_rail() -> bool:
                        if (
                            unknown_rail_origin
                            and protective24
                            and not (
                                initial_requirements(config)
                                if initial_protection
                                else required_support(config)
                            )[0]
                        ):
                            diag["reason"] = "soc_protection_recovered"
                            return False
                        allowed = (
                            may_remove()
                            and stability_still_valid()
                            and transfer_verified()
                            and inverter_blocked()
                            and not pending_off(psu24)
                        )
                        if startup_parallel and not (
                            allowed
                            and startup_plan_valid()
                            and self._entity_tristate(psu24) is True
                            and startup_feedback_valid()
                        ):
                            diag["dc24_stability"] = "startup_parallel_revoked"
                            return False
                        return allowed

                    def may_remove_rail() -> bool:
                        return may_remove() and stability_still_valid()

                    if not await self._sequence_dc24(
                        target24,
                        psu24,
                        may_start=may_start_rail
                        if target24
                        else (
                            may_remove_rail
                            if initial_protection
                            else stability_still_valid
                            if guarded_reason is not None
                            else None
                        ),
                        may_remove=may_start_rail if target24 else may_remove_rail,
                        require_inverter_block=target24,
                    ):
                        if startup_parallel:
                            stability.observe()
                            if stability.source() is True:
                                self._support_state["dc24"] = True
                            if (
                                diag["dc24_stability"] == "startup_parallel_revoked"
                                or not may_start_rail()
                            ):
                                self._schedule_replan()
                            if diag["reason"] == "settled":
                                diag["reason"] = (
                                    "awaiting_confirmation"
                                    if pending_off(dcdc)
                                    else "rail_transfer_failed"
                                )
                            return
                        if diag.get("dc24_stability") == "overlap_evidence_lost":
                            self._schedule_replan()
                            return
                        if diag["reason"] != "settled":
                            await restore_required()
                            return
                        diag["reason"] = "rail_transfer_failed"
                        return
                    if self._entity_tristate(
                        psu24
                    ) is not target24 or self._entity_tristate(dcdc) is not (
                        not target24
                    ):
                        diag["reason"] = "rail_transfer_unconfirmed"
                        return
                    if startup_parallel or power_plan is not None:
                        stability.observe()
                self._support_state["dc24"] = bool(target24)
                if not may_remove():
                    await restore_required()
                    return
            elif psu24 and not dcdc and "dc24" not in waiting_sources:
                # A hand-edited configuration must not turn off a rail's
                # only confirmed source. The config flow rejects this.
                await self._confirm_inverter_limit(True, diag)
                self._inverter_recommendation = False
                diag["reason"] = "missing_rail_transfer_actuator"
                return
            if (
                psu48
                and desired["dc48"]
                and "dc48" not in held_sources
                and "dc48" not in waiting_sources
            ):
                if not may_remove():
                    await restore_required()
                    return
                if pending_off(psu48) or not inverter_blocked():
                    return
                if not await confirmed(psu48, True):
                    return
                self._support_state["dc48"] = True
                if not may_remove():
                    await restore_required()
                    return
            if (
                inverter
                and not any(desired.values())
                and not self.automatic_support_active_or_unknown()
            ):
                if dcdc and not await confirmed(dcdc, True):
                    return
                if reason := self._ac_release_block_reason():
                    self._inverter_recommendation = False
                    if await self._confirm_inverter_limit(True, diag):
                        diag["reason"] = reason
                    return
                if not may_remove():
                    await restore_required()
                    return
                released = await self._confirm_inverter_limit(False, diag)
                # The shared limit guard already revoked a lost physical
                # permission. Only a change of plan or protection can justify
                # restoring sources here, bypassing normal switching dwell.
                plan_valid = may_remove()
                if not released or not plan_valid:
                    # A number-service confirmation can itself outlive the
                    # permission. Revoke physically before leaving this owner.
                    self._inverter_recommendation = False
                    await self._confirm_inverter_limit(True, diag)
                    if not plan_valid:
                        await restore_required()
                    return
                self._inverter_recommendation = bool(
                    diag.get("discharge_limit_target_w", 0) > 0
                )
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
