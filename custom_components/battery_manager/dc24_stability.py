"""Live admission of optional 24 V source changes (BM-ENER-327–336)."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util

from . import grid_settings
from .const import (
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_DC24_MEASURE_EFFICIENCY,
    CONF_DCDC_SWITCH,
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    LIVE_AC_POWER_KEYS,
)
from .core.model import PlanInputs, PlanResult, SystemConfig
from .core.reserve_energy import dc_loads
from .dc24_efficiency import EFFICIENCY_METER_KEYS, Dc24Efficiency, EfficiencyComparison
from .rail_feedback import RAIL_FEEDBACK_KEYS, valid_binding
from .rail_transfer import grid_report_value

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator
    from .load_actuation import ActorRequest

PV_ENTITY = "dc24_live_pv_entity"
BATTERY_ENTITY = "dc24_live_battery_entity"
IMPORT_ENTITY = "dc24_live_qualified_import_entity"
RAIL_UPPER_W = "dc24_live_rail_upper_w"
ESS_MODE = "dc24_live_ess_path"
ESS_OVERRIDE = "dc24_live_ess_override_entity"
PSU48_FEEDBACK = "dc24_live_48v_feedback"
_, AC_IN, AC_OUT = LIVE_AC_POWER_KEYS
ESS_SETPOINT = CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY
ESS_MEASUREMENTS = (AC_IN, AC_OUT, ESS_SETPOINT)
POWER_KEYS = (PV_ENTITY, BATTERY_ENTITY, IMPORT_ENTITY)
POWER_ROLES = {
    PV_ENTITY: ("pv", "pv_generation"),
    BATTERY_ENTITY: ("battery", "battery_terminal_charge_positive"),
    IMPORT_ENTITY: ("grid_import", "qualified_grid_import_positive"),
    AC_IN: ("ac_in", "multiplus_ac_in_l1_import_positive"),
    AC_OUT: ("ac_out", "multiplus_ac_out_l1_load_positive"),
    ESS_SETPOINT: ("grid_setpoint", "ess_grid_import_target"),
    ESS_OVERRIDE: ("ess_override", "ess_grid_import_override"),
}
MAX_AGE = 60
MAX_48_STATUS_AGE = 900
# A single unsolicited OFF expires before a full window plus overlap.
# Leave room for a second read if the first response is lost.
KNX_REFRESH_LEAD = 180
KNX_READ_INTERVAL = 120
WINDOW = 300
MIN_RUN = 1800
# A full second window, plus time for physical feedback and reconciliation.
PLAN_WINDOW = 900
TRIAL_TIMEOUT = PLAN_WINDOW + 2 * MAX_AGE
# Keep a few watts of meter scatter out of a sustained plan deviation.
DRAW_TOLERANCE_W = 5.0
LIVE_PLAN_RESERVE_W = 50.0
HIGH_SOC_PERCENT = 80.0
HIGH_SOC_RESERVE_W = 200.0
PV_REASON = "dc_pv_supply"
HOLD_REASON = "dc_reserve_holding"


@dataclass(frozen=True)
class DcPowerPlan:
    """Expected watts on the battery bus, before removing either supply."""

    native_w: float
    converter_w: float
    solar_w: float
    battery_phase: bool
    battery_draw_w: float
    converter_available: bool
    psu24_available: bool
    grid_with_psu24_w: float
    psu48_input_w: float

    def overdrawn(self, battery_w: float) -> bool:
        return -battery_w > self.battery_draw_w + DRAW_TOLERANCE_W

    def grid_matches(self, imported_w: float, psu48: bool) -> bool:
        expected = self.grid_with_psu24_w + (self.psu48_input_w if psu48 else 0)
        return imported_w <= expected + DRAW_TOLERANCE_W

    @classmethod
    def from_plan(
        cls, config: SystemConfig, inputs: PlanInputs, result: PlanResult
    ) -> DcPowerPlan:
        slot = inputs.slots[0]
        native, rail = dc_loads(config, slot)
        flow = result.trajectory.flows[0]
        charger = config.charger
        available = (
            slot.pv_wh - slot.ac_wh - flow.extra_ac_wh - flow.feedin_wh
        ) / slot.duration
        solar = (
            max(0.0, min(available, charger.max_power_w) - charger.standby_power_w)
            * charger.eta
        )
        decision = result.trajectory.reserve_decision
        battery_phase = bool(
            decision
            and decision.reason
            not in (
                PV_REASON,
                HOLD_REASON,
                "dc_support_protection",
                "soc_coordinate_hold",
            )
            and flow.battery_discharge_wh > flow.battery_charge_wh
            and not result.support_dc24_now
        )
        # Core energy is on the stored side. The live meter is on the
        # battery terminals and includes planned AC delivery as well as DC.
        draw = (
            flow.battery_discharge_wh * config.battery.eta_discharge
            - flow.battery_charge_wh / config.battery.eta_charge
        ) / slot.duration
        converter = config.support.dcdc_max_power_w
        psu = config.support.psu24_max_power_w
        return cls(
            native / slot.duration,
            rail / slot.duration / config.support.dcdc_eta,
            solar,
            battery_phase,
            max(0.0, draw) if battery_phase else 0.0,
            converter is None or rail <= converter * slot.duration,
            psu is None or rail <= psu * slot.duration,
            (slot.ac_wh + flow.extra_ac_wh + rail / config.support.psu24_eta)
            / slot.duration,
            native / slot.duration / config.support.psu48_eta,
        )


@dataclass(frozen=True)
class PowerSample:
    reported: float | None = None
    unit: str | None = None
    watts: float | None = None
    reason: str | None = None

    def issue(self, now: float) -> str | None:
        if self.reason is not None or self.reported is None:
            return self.reason
        if now < self.reported:
            return "future_report"
        if now - self.reported > MAX_AGE:
            return "stale_report"
        return None


@dataclass(frozen=True)
class _PvTransfer:
    context: Context
    binding: tuple[str, ...]
    psu_on_since: datetime
    initial_psu_request: ActorRequest | None


class BalanceWindow:
    """Elapsed agreement with a proposal. Extra HA reports carry no weight."""

    def __init__(self) -> None:
        self.changes: deque[tuple[float, bool]] = deque()
        self.valid_until = 0.0
        self.observed_at = 0.0
        self.since: float | None = None

    def observe(
        self, now: float, valid_until: float | None, matches: bool = True
    ) -> None:
        if valid_until is None or now > self.valid_until or now < self.observed_at:
            self.changes.clear()
            self.since = None
        if valid_until is None:
            return
        self.valid_until = valid_until
        self.observed_at = now
        if (
            self.since is not None
            and not matches
            and self.changes[-1][1]
            and now - self.since <= WINDOW
        ):
            # A brief kettle run followed by recovery must not move the
            # start of a later evening deficit into the afternoon.
            self.since = None
        if not self.changes or self.changes[-1][1] != matches:
            self.changes.append((now, matches))
        while len(self.changes) > 1 and self.changes[1][0] <= now - PLAN_WINDOW:
            self.changes.popleft()
        if self.since is None and matches:
            self.since = now
        elif not matches and now - self.changes[-1][0] > WINDOW:
            self.since = None

    def ready(self, now: float, *, deviation: bool = False) -> bool:
        start = now - PLAN_WINDOW
        if (
            not self.changes
            or self.changes[0][0] > start
            or now > self.valid_until
            or (
                deviation
                and (
                    self.since is None or self.since > start or not self.changes[-1][1]
                )
            )
        ):
            return False
        end = now
        agreed = 0.0
        for at, matches in reversed(self.changes):
            if matches:
                agreed += end - max(start, at)
            end = at
        return agreed >= PLAN_WINDOW - WINDOW


@dataclass
class EvidenceWindow:
    since: float | None = None
    valid_until: float = 0
    observed_at: float | None = None

    def observe(self, now: float, valid_until: float | None) -> None:
        regressed = self.observed_at is not None and now < self.observed_at
        self.observed_at = now
        if valid_until is None:
            self.since = None
            return
        if self.since is None or now > self.valid_until or regressed:
            self.since = now
        self.valid_until = valid_until

    def ready(self, now: float) -> bool:
        return (
            self.since is not None
            and now <= self.valid_until
            and now - self.since >= WINDOW
        )


def economic_block(
    now: float, completed: float, reason: str, evidence: EvidenceWindow
) -> str | None:
    if now < completed + MIN_RUN:
        return "minimum_runtime"
    if reason in (PV_REASON, HOLD_REASON) and not evidence.ready(now):
        return "live_window"
    return None


def ess_path_block(
    ac_in: float,
    ac_out: float,
    target: float,
    override: float,
    *,
    baseline: float,
    charging: bool,
) -> str | None:
    if charging or override > 0 or (target > 0 and target != baseline):
        return "ess_import_target"
    if ac_in > 0 or ac_out >= 0 or ac_in <= ac_out:
        return "ess_solar_path_unproven"
    return None


class Dc24Stability:
    def __init__(self, owner: BatteryManagerCoordinator) -> None:
        self.owner = owner
        self.completed: tuple[bool, float] | None = None
        self.restored: tuple[bool, float] | None = None
        self.discharge = EvidenceWindow()
        self.listeners: list[Callable[[], None]] = []
        self.samples: dict[str, tuple[float, float] | None] = {}
        self.efficiency = Dc24Efficiency()
        self.comparison: EfficiencyComparison | None = None
        self.live_margin_w: float | None = None
        self.live_overrides_plan = False
        self.live_pv_priority = False
        self._solar_ready = False
        self.knx48: tuple[bool, float] | None = None
        self._knx_reads: dict[str, float] = {}
        self.qualification = "missing_measurement"
        self.ready = (False, False)
        self.reset_pair()

    def reset_pair(self) -> None:
        self._reset_pair_evidence()
        self.trial_started: float | None = None
        self.retry_until: float | None = None
        self._trial48: tuple[tuple[str, ...], ActorRequest | None] | None = None
        self._retry48: tuple[tuple[str, ...], ActorRequest | None] | None = None
        self.grid_recovery = False

    def _reset_pair_evidence(self) -> None:
        # A new owner or grid episode cannot inherit the admission used
        # for the actual 24 V OFF, even when both relays look unchanged.
        self.pv = EvidenceWindow()
        self.admitted: tuple[bool, str, int] | None = None
        self._admitted_comparison: EfficiencyComparison | None = None
        self._pv_transfer: _PvTransfer | None = None
        self.admission_until: float | None = None
        self.ready = (False, self.ready[1])
        self.pre48 = BalanceWindow()
        self.post48 = BalanceWindow()
        self.deficit = BalanceWindow()
        self.grid_clear = BalanceWindow()
        self._last48: bool | None = None
        self._battery_phase = False
        self.solar24 = BalanceWindow()
        self._solar_ready = False
        self._clear_live_evidence()
        self.qualification = "source_unconfirmed"
        self.qualification48 = "missing_measurement"

    def _clear_live_evidence(self) -> None:
        self.comparison = None
        self.live_margin_w = None
        self.live_overrides_plan = self.live_pv_priority = False

    @property
    def binding(self) -> tuple[str, ...]:
        cfg = self.owner.raw_config
        keys = (
            CONF_SUPPORT_DC24_SWITCH,
            CONF_DCDC_SWITCH,
            *RAIL_FEEDBACK_KEYS.values(),
            *POWER_KEYS,
            RAIL_UPPER_W,
        )
        if self.ess_mode:
            keys += (
                ESS_MODE,
                *ESS_MEASUREMENTS,
                ESS_OVERRIDE,
                CONF_SUPPORT_DC48_SWITCH,
                PSU48_FEEDBACK,
            )
        return tuple(str(cfg.get(key) or "") for key in keys)

    @property
    def ess_mode(self) -> bool:
        return self.owner.raw_config.get(ESS_MODE) is True

    def _power_keys(self) -> tuple[str, ...]:
        if not self.ess_mode:
            return POWER_KEYS
        cfg = self.owner.raw_config
        return (
            *POWER_KEYS,
            *ESS_MEASUREMENTS,
            *((ESS_OVERRIDE,) if cfg.get(ESS_OVERRIDE) else ()),
        )

    def _status48_binding(self) -> str:
        value = self.owner.raw_config.get(PSU48_FEEDBACK)
        if (
            isinstance(value, str)
            and valid_binding(value)
            and ("@" in value or value.startswith("binary_sensor."))
            and all(
                value != self.owner.raw_config.get(key)
                for key in RAIL_FEEDBACK_KEYS.values()
            )
        ):
            return value
        return ""

    @property
    def enabled(self) -> bool:
        cfg = self.owner.raw_config
        return bool(
            cfg.get(CONF_SUPPORT_DC24_SWITCH)
            and cfg.get(CONF_DCDC_SWITCH)
            and (
                self.ess_mode
                or (
                    all(cfg.get(key) for key in POWER_KEYS)
                    and len({cfg[key] for key in POWER_KEYS}) == len(POWER_KEYS)
                    and self._rail_upper() is not None
                )
            )
        )

    def _rail_upper(self) -> float | None:
        value = self.owner.raw_config.get(RAIL_UPPER_W)
        if (
            isinstance(value, (float, int))
            and not isinstance(value, bool)
            and isfinite(value)
            and value > 0
        ):
            return float(value)
        return None

    def export(self) -> dict:
        retained = self.completed or self.restored
        if not self.enabled or retained is None:
            return {}
        return {
            "binding": list(self.binding),
            "psu": retained[0],
            "at": retained[1],
            **(
                {
                    "pair": self.owner.raw_config.get(CONF_SUPPORT_DC48_SWITCH),
                    "retry_until": self.retry_until,
                    "trial_started": self.trial_started,
                    **({"grid_recovery": True} if self.grid_recovery else {}),
                }
                if self.retry_until is not None
                or self.trial_started is not None
                or self.grid_recovery
                else {}
            ),
        }

    def restore(self, value: object) -> None:
        if not self.enabled or not isinstance(value, dict):
            return
        at = value.get("at")
        psu = value.get("psu")
        if (
            value.get("binding") == list(self.binding)
            and isinstance(psu, bool)
            and isinstance(at, (int, float))
            and not isinstance(at, bool)
            and 0 < at <= dt_util.utcnow().timestamp()
        ):
            self.restored = psu, float(at)
            if value.get("pair") == self.owner.raw_config.get(CONF_SUPPORT_DC48_SWITCH):
                self.grid_recovery = psu and value.get("grid_recovery") is True
                now = dt_util.utcnow().timestamp()
                retry = value.get("retry_until")
                if isinstance(retry, (float, int)) and now < retry <= now + MIN_RUN:
                    self.retry_until = float(retry)
                # Restart loses continuous evidence during an unfinished trial.
                started = value.get("trial_started")
                if (
                    isinstance(started, (float, int))
                    and not isinstance(started, bool)
                    and 0 < started <= now
                    and now < started + MIN_RUN
                ):
                    self.retry_until = now + MIN_RUN

    def start(self) -> None:
        if self.enabled and not self.listeners:
            cfg = self.owner.raw_config
            keys = self._power_keys()
            ids = {cfg[key] for key in keys if cfg.get(key)}
            if self.ess_mode:
                meter_keys = (
                    EFFICIENCY_METER_KEYS
                    if cfg.get(CONF_DC24_MEASURE_EFFICIENCY) is True
                    else EFFICIENCY_METER_KEYS[:2]
                )
                ids.update(cfg[key] for key in meter_keys if cfg.get(key))
            binding48 = self._status48_binding() if self.ess_mode else ""
            if psu := cfg.get(CONF_SUPPORT_DC48_SWITCH):
                ids.add(psu)
                if binding48.startswith("binary_sensor."):
                    ids.add(binding48)
            now = dt_util.utcnow().timestamp()
            self.samples = {key: self._power(key, now) for key in keys}
            grid = cfg.get(CONF_RESERVE_GRID_ENTITY)
            self.listeners = [
                async_track_state_change_event(
                    self.owner.hass, ids | {grid} if grid else ids, self._changed
                ),
                async_track_state_report_event(self.owner.hass, ids, self._changed),
            ]
            if "@" in binding48:
                self.listeners.append(
                    async_dispatcher_connect(
                        self.owner.hass, "knx_telegram", self._telegram
                    )
                )
            self.observe()

    def stop(self) -> None:
        for unsub in self.listeners:
            unsub()
        self.listeners.clear()
        self.samples.clear()
        self.knx48 = None

    async def async_refresh_48_feedback(self) -> None:
        """Ask for the status object. Only an incoming telegram is evidence."""
        c = self.owner
        binding = self._status48_binding()
        if not (self.ess_mode and self.listeners and "@" in binding):
            return
        cfg = c.raw_config
        envelope = c.live_ac.envelope
        plan = self.power_plan
        now = dt_util.utcnow()
        if (
            c._actuation_shutdown
            or not c._control_ready
            or cfg.get(CONF_RESERVE_MODE) != "active"
            or not cfg.get(CONF_RESERVE_TRANSFER_VERIFIED)
            or c.support_handed_over("dc24")
            or c._published_support_handover_revision != c._support_handover_revision
            or envelope is None
            or now >= envelope.expires
            or not c.published_pv_authority_valid()
            or envelope.dc24_reason in ("dc_support_protection", "soc_coordinate_hold")
            or plan is None
            or plan.battery_phase
            or not plan.converter_available
            or self.retry_until is not None
            or c._reserve_grid_available() is not True
            or self.source() is not True
            or not (actor := cfg.get(CONF_SUPPORT_DC48_SWITCH))
            or c._entity_tristate(actor) is not False
            or (
                (command := c._supply_actor_requests.get(actor)) is not None
                and (command.desired or command.state != "confirmed")
            )
        ):
            return
        at = now.timestamp()
        expiry = self._psu48_off_until(at)
        address = binding.partition("@")[0]
        if (
            (expiry is not None and expiry - at > KNX_REFRESH_LEAD)
            or at < self._knx_reads.get(address, 0) + KNX_READ_INTERVAL
            or not c.hass.services.has_service("knx", "read")
        ):
            return
        self._knx_reads[address] = at
        try:
            await c.hass.services.async_call("knx", "read", {"address": address})
        except HomeAssistantError:
            # Unloading KNX between the service check and dispatch leaves
            # the previous evidence deadline unchanged.
            return

    @callback
    def _changed(self, event) -> None:
        now = dt_util.utcnow().timestamp()
        entity_id, state = event.data["entity_id"], event.data["new_state"]
        cfg = self.owner.raw_config
        if entity_id == cfg.get(CONF_RESERVE_GRID_ENTITY):
            old = event.data.get("old_state")
            if old is None or state is None or old.state != state.state:
                self._reset_pair_evidence()
            if grid_report_value(state) is not True:
                self._trial48 = self._retry48 = None
            return
        for key in self._power_keys():
            if cfg.get(key) == entity_id:
                self.samples[key] = self._power(key, now, (key, state))
        if entity_id == cfg.get(CONF_SUPPORT_DC48_SWITCH):
            if state is None or state.state != "off":
                self.knx48 = None
            if (
                state is None
                or state.state != "on"
                or state.attributes.get("assumed_state")
                or state.attributes.get("restored")
            ):
                self.pre48.observe(now, None)
        self._refresh_evidence(
            unsafe_48_event=(
                (
                    entity_id == cfg.get(CONF_SUPPORT_DC48_SWITCH)
                    or (self.ess_mode and entity_id == self._status48_binding())
                )
                and (
                    state is None
                    or state.state != "off"
                    or state.attributes.get("assumed_state")
                    or state.attributes.get("restored")
                )
            )
        )

    @callback
    def _telegram(self, _telegram: object, data: dict[str, Any]) -> None:
        if (
            data.get("direction") != "Incoming"
            or data.get("telegramtype") not in {"GroupValueWrite", "GroupValueResponse"}
            or type(data.get("payload")) not in (int, bool)
            or data.get("payload") not in (0, 1)
            or f"{data.get('destination')}@{data.get('source')}"
            != self._status48_binding()
        ):
            return
        self.knx48 = bool(data["payload"]), dt_util.utcnow().timestamp()
        self._refresh_evidence()

    def _refresh_evidence(self, *, unsafe_48_event: bool = False) -> None:
        if not self.owner._control_ready:
            return
        self.observe()
        now = dt_util.utcnow().timestamp()
        if unsafe_48_event:
            self.pv.observe(now, None)
            self.post48.observe(now, None)
            self.solar24.observe(now, None)
        if self.admitted and (
            (unsafe_48_event and self.admitted[1] == PV_REASON)
            or not self.overlap(self.admitted[1])
        ):
            self.revoke_admission()
            self.owner._schedule_replan()
        current = (self.pv.ready(now), self.discharge.ready(now))
        if current != self.ready:
            self.ready = current
            self.owner._schedule_replan()
        solar_ready = self.solar24_ready(now)
        if self.ess_mode and solar_ready != self._solar_ready:
            self._solar_ready = solar_ready
            self.owner._schedule_replan()

    def reset(self) -> None:
        self.reset_pair()
        self.completed = self.restored = None
        self.discharge = EvidenceWindow()
        self.ready = (False, False)

    def _power(
        self, key: str, now: float, report: tuple[str, State | None] | None = None
    ) -> tuple[float, float] | None:
        sample = self._read_power(key, report)
        if (
            sample.watts is None
            or sample.reported is None
            or sample.issue(now) is not None
        ):
            return None
        return sample.watts, sample.reported + MAX_AGE

    def _read_power(
        self, key: str, report: tuple[str, State | None] | None = None
    ) -> PowerSample:
        entity = self.owner.raw_config.get(key)
        if not entity:
            return PowerSample(reason="not_configured")
        state = (
            report[1]
            if report is not None and key == report[0]
            else self.owner.hass.states.get(entity)
        )
        if state is None:
            return PowerSample(reason="state_missing")
        reported = state.last_reported.timestamp()
        raw_unit = state.attributes.get("unit_of_measurement")
        unit = raw_unit if isinstance(raw_unit, str) else None
        if state.attributes.get("assumed_state"):
            return PowerSample(reported, unit, reason="assumed_state")
        if state.attributes.get("restored"):
            return PowerSample(reported, unit, reason="restored")
        if state.state in ("unknown", "unavailable"):
            return PowerSample(reported, unit, reason=state.state)
        try:
            value = float(state.state)
        except ValueError:
            return PowerSample(reported, unit, reason="not_numeric")
        if unit is None and key == ESS_SETPOINT:
            registered = entity_registry.async_get(self.owner.hass).async_get(
                state.entity_id
            )
            if (
                raw_unit is None
                and registered is not None
                and registered.platform == "victron"
                and state.domain == "number"
            ):
                unit = "W"
        if unit not in ("W", "kW"):
            return PowerSample(
                reported,
                unit,
                reason="unit_missing" if raw_unit is None else "invalid_unit",
            )
        value *= 1000 if unit == "kW" else 1
        if not isfinite(value):
            return PowerSample(reported, unit, reason="nonfinite")
        return PowerSample(reported, unit, value)

    def measurement_diagnostics(self, now: float) -> dict[str, dict[str, Any]]:
        cfg = self.owner.raw_config
        keys = self._power_keys()
        bindings = [cfg.get(key) for key in keys]
        rows = {}
        for key in keys:
            name, role = POWER_ROLES[key]
            entity = cfg.get(key)
            sample = self._read_power(key)
            reason = sample.issue(now)
            if entity and bindings.count(entity) > 1:
                status, reason = "contradictory", "shared_binding"
            elif reason == "stale_report":
                status = "stale"
            elif reason == "future_report":
                status = "contradictory"
            elif reason in (
                "not_configured",
                "state_missing",
                "unknown",
                "unavailable",
            ):
                status = "missing"
            elif reason:
                status = "invalid"
            elif key == PV_ENTITY and sample.watts is not None and sample.watts < 0:
                status, reason = "contradictory", "negative_generation"
            elif self.listeners and self._measurement(key, now) is None:
                status, reason = "missing", "no_accepted_report"
            else:
                status = "valid"
            rows[name] = {
                "entity_id": entity,
                "role": role,
                "status": status,
                "reason": reason,
                "unit": sample.unit,
                "power_w": sample.watts,
                "reported_at": sample.reported,
                "age_seconds": now - sample.reported
                if sample.reported is not None
                else None,
            }
        return rows

    def supply_diagnostics(self, now: float) -> dict[str, Any]:
        """Snapshot measurements and physical reports without observing a new window."""
        return {
            "measurements": self.measurement_diagnostics(now),
            "feedback": self.feedback_diagnostics(now),
            "stability": {
                "enabled": self.enabled,
                "pv_qualification": self.qualification,
                "psu48_qualification": self.qualification48,
                "conversion": self.comparison.diagnostic() if self.comparison else None,
                "qualified_margin_w": self.live_margin_w,
                "live_overrides_plan": self.live_overrides_plan,
                "live_pv_priority": self.live_pv_priority,
            },
        }

    def _measurement(self, key: str, now: float) -> tuple[float, float] | None:
        if not self.listeners:
            return self._power(key, now)
        sample = self.samples.get(key)
        return (
            sample if sample is not None and 0 <= sample[1] - now <= MAX_AGE else None
        )

    def states(self) -> tuple[bool, bool] | None:
        psu, dcdc = (
            self.owner.rail_feedback.report(entity) for entity in self.binding[:2]
        )
        if psu is None or dcdc is None:
            return None
        if any(
            self.owner._entity_tristate(entity) is not status
            for entity, status in zip(self.binding[:2], (psu[0], dcdc[0]), strict=True)
        ):
            return None
        return psu[0], dcdc[0]

    def source(self) -> bool | None:
        pair = self.states()
        return pair[0] if pair is not None and pair[0] != pair[1] else None

    def feedback_diagnostics(self, now: float) -> dict[str, dict[str, Any]]:
        cfg = self.owner.raw_config
        rail = self.owner.rail_feedback
        status_by_role = {row["role"]: row["status"] for row in rail.diagnostics()}
        rows = {}
        for name, key in (
            ("psu24", CONF_SUPPORT_DC24_SWITCH),
            ("dcdc", CONF_DCDC_SWITCH),
        ):
            actor = cfg.get(key)
            binding = rail.binding(actor) if actor else None
            report = rail.report(actor) if actor else None
            state, reported = (
                (report[0], report[1].timestamp()) if report else (None, None)
            )
            reason = None
            if not report:
                reason = status_by_role.get(RAIL_FEEDBACK_KEYS[key], "not_configured")
            elif actor and self.owner._entity_tristate(actor) is not state:
                reason = "command_unconfirmed"
            rows[name] = self._feedback_row(
                actor, binding, state, reported, now, reason
            )
        rows["psu48"] = self._feedback48(now)
        return rows

    @staticmethod
    def _feedback_row(
        actor: str | None,
        binding: str | None,
        state: bool | None,
        reported: float | None,
        now: float,
        reason: str | None,
    ) -> dict[str, Any]:
        statuses = {
            "stale_report": "stale",
            "future_report": "contradictory",
            "actor_disagrees": "contradictory",
        }
        return {
            "entity_id": actor,
            "binding": binding,
            "state": state,
            "reported_at": reported,
            "age_seconds": now - reported if reported is not None else None,
            "status": statuses.get(reason, "unconfirmed") if reason else "confirmed",
            "reason": reason,
        }

    def _feedback48(self, now: float) -> dict[str, Any]:
        cfg = self.owner.raw_config
        actor = cfg.get(CONF_SUPPORT_DC48_SWITCH)
        binding = self._status48_binding()
        configured = cfg.get(PSU48_FEEDBACK)
        state, reported, reason = None, None, None
        if not actor:
            reason = "not_configured"
        elif configured and not binding:
            reason = "feedback_ineligible"
        elif self.ess_mode and not binding:
            reason = "feedback_not_configured"
        else:
            actor_state = self.owner.hass.states.get(actor)
            if binding and "@" in binding:
                if self.knx48 is not None:
                    state, reported = self.knx48
                else:
                    reason = "feedback_unconfirmed"
            else:
                witness = (
                    self.owner.hass.states.get(binding) if binding else actor_state
                )
                if witness is None:
                    reason = "feedback_unconfirmed"
                else:
                    reported = witness.last_reported.timestamp()
                    if witness.attributes.get("assumed_state"):
                        reason = "assumed_state"
                    elif witness.attributes.get("restored"):
                        reason = "restored"
                    elif witness.state not in ("on", "off"):
                        reason = "feedback_unconfirmed"
                    else:
                        state = witness.state == "on"
            if reason is None and reported is not None:
                request = self.owner._supply_actor_requests.get(actor)
                actor_value = self.owner._entity_tristate(actor)
                if now < reported:
                    reason = "future_report"
                elif now - reported > MAX_48_STATUS_AGE:
                    reason = "stale_report"
                elif actor_value is None or actor_state is None:
                    reason = "actor_unconfirmed"
                elif state is not actor_value:
                    reason = "actor_disagrees"
                elif request and (
                    request.state != "confirmed" or request.desired is not state
                ):
                    reason = "command_unconfirmed"
                elif binding and (
                    reported < actor_state.last_changed.timestamp()
                    or (request and reported < request.requested_at.timestamp())
                ):
                    reason = "report_predates_transition"
        return self._feedback_row(actor, configured, state, reported, now, reason)

    def observe(self) -> None:
        if not self.enabled or not self.owner._control_ready:
            return
        if self.owner.support_handed_over("dc24"):
            self.reset()
            return
        now = dt_util.utcnow().timestamp()
        source = self.source()
        if source is not None and (
            self.completed is None or source != self.completed[0]
        ):
            restored, self.restored = self.restored, None
            self.completed = (
                restored if restored and restored[0] == source else (source, now)
            )
            # Blocking the inverter can move an overload to the mains. The
            # now lower battery current alone cannot prove it has gone away.
            self.grid_recovery = bool(
                source
                and (
                    (restored and restored[0] and self.grid_recovery)
                    or (
                        self.admitted
                        and self.admitted[1] == HOLD_REASON
                        and (plan := self.power_plan)
                        and plan.battery_phase
                    )
                )
            )
            self._reset_pair_evidence()
            self.discharge = EvidenceWindow()
            self.owner._save_persistent_state()
        if source is None:
            self._clear_live_evidence()
            self.qualification = "source_unconfirmed"
            self.qualification48 = "source_unconfirmed"
            self.pv.observe(now, None)
            self.discharge.observe(now, None)
            self.pre48.observe(now, None)
            self.post48.observe(now, None)
            self.solar24.observe(now, None)
            self.deficit.observe(now, None)
            self.grid_clear.observe(now, None)
            return
        battery = self._measurement(BATTERY_ENTITY, now)
        if self.owner.raw_config.get(
            CONF_SUPPORT_DC48_SWITCH
        ) and not self.owner.support_handed_over("dc48"):
            self._observe_pair(now, source, battery)
        pv_until = self.pv_valid_until(now)
        self.pv.observe(now, pv_until if source else None)
        if (plan := self.power_plan) is not None or self.ess_mode:
            self.solar24.observe(
                now,
                self._balance_expiry(now, pv_until, rail_transfer=True)
                if plan and source and not (self.ess_mode and plan.battery_phase)
                else None,
                pv_until is not None,
            )
        self.discharge.observe(
            now, battery[1] if not source and battery and battery[0] <= -50 else None
        )

    def solar24_ready(self, now: float, revision: int | None = None) -> bool:
        if (
            revision is not None
            and self._pv_transfer is not None
            and self.admitted == (False, PV_REASON, revision)
        ):
            if self.overlap(PV_REASON):
                return True
            self.revoke_admission()
        return self.solar24.ready(now) and (
            not self.ess_mode or self.qualification == "qualified"
        )

    def revoke_admission(self) -> None:
        if self.admitted is not None and self.admitted[1] == PV_REASON:
            now = dt_util.utcnow().timestamp()
            self.solar24.observe(now, None)
            self.pv.observe(now, None)
        self.admitted = None
        self.admission_until = None
        self._admitted_comparison = None
        self._pv_transfer = None

    @property
    def pv_transfer_context(self) -> Context | None:
        return self._pv_transfer.context if self._pv_transfer is not None else None

    def _pv_transfer_feedback(self) -> bool:
        transfer = self._pv_transfer
        if (
            transfer is None
            or transfer.binding != self.binding
            or self.admitted != (False, PV_REASON, self.owner.live_ac.plan_revision)
        ):
            return False
        psu, dcdc = transfer.binding[:2]
        psu_report = self.owner.rail_feedback.report(psu)
        dcdc_report = self.owner.rail_feedback.report(dcdc)
        psu_command, dcdc_command = (
            self.owner._supply_actor_requests.get(actor) for actor in (psu, dcdc)
        )
        return (
            psu_report is not None
            and psu_report[0]
            and psu_report[2] == transfer.psu_on_since
            and dcdc_report is not None
            and dcdc_command is not None
            and dcdc_command.context_id == transfer.context.id
            and dcdc_command.desired
            and (
                dcdc_command.state in ("pending", "dispatching_on")
                or (
                    dcdc_command.state == "confirmed"
                    and dcdc_report[0]
                    and dcdc_report[1] >= dcdc_command.requested_at
                )
            )
            and (
                psu_command is transfer.initial_psu_request
                or (
                    psu_command is not None
                    and psu_command.context_id == transfer.context.id
                    and not psu_command.desired
                    and psu_command.state in ("booked", "pending")
                    and dcdc_command.state == "confirmed"
                )
            )
        )

    @property
    def power_plan(self) -> DcPowerPlan | None:
        envelope = self.owner.live_ac.envelope
        if (
            envelope is not None
            and self.owner.raw_config.get(CONF_SUPPORT_DC48_SWITCH)
            and not self.owner.support_handed_over("dc48")
        ):
            return envelope.dc_plan
        return None

    def _balance_expiry(
        self, now: float, until: float | None, *, rail_transfer: bool = False
    ) -> float | None:
        # A kettle is a valid adverse observation. A missing meter,
        # contradictory relay or requested grid charge is a break in proof.
        if until is None and self.qualification in (
            "pv_below_threshold",
            "battery_margin",
            "ess_solar_path_unproven",
            "live_plan_margin",
            "conversion_efficiency",
        ):
            samples = [self._measurement(key, now) for key in self._power_keys()]
            expiry = min((sample[1] if sample else 0) for sample in samples)
            if rail_transfer and self.ess_mode:
                # The tolerated time belongs only to a power deviation.
                # It cannot bridge a missing independent 48 V OFF report.
                expiry = min(expiry, self._psu48_off_until(now) or 0)
            return expiry or None
        return until

    def _confirmed_48_state(self) -> bool | None:
        actor = self.owner.raw_config[CONF_SUPPORT_DC48_SWITCH]
        state = self.owner._entity_tristate(actor)
        command = self.owner._supply_actor_requests.get(actor)
        if command and (command.state != "confirmed" or command.desired is not state):
            return None
        return state

    def _observe_pair(
        self, now: float, source: bool, battery: tuple[float, float] | None
    ) -> None:
        state = self._confirmed_48_state()
        plan = self.power_plan
        before = after = None
        match = False
        if plan is None:
            self.qualification48 = "plan_evidence_missing"
        elif state is True and self.ess_mode and not self._status48_binding():
            self.qualification48 = "ess_48v_off_unproven"
        elif state is not None:
            # The running DC/DC is already reflected at the battery terminals.
            # Only replace the expected native demand when shedding 48 V.
            until = self._solar_until(
                now,
                plan.native_w if state else 0.0,
                before48=state,
                rail_transfer=False,
            )
            self.qualification48 = self.qualification
            match = until is not None
            if state:
                before = self._balance_expiry(now, until)
            else:
                after = self._balance_expiry(now, until)
        else:
            self.qualification48 = "source_unconfirmed"
        self.pre48.observe(now, before, match)
        self.post48.observe(now, after, match)
        # Compare actual net draw only on stable sources. An open OFF is
        # neither evidence of success nor a reason to issue a counter-command.
        battery_phase = bool(plan and plan.battery_phase)
        if self._last48 is not state or self._battery_phase != battery_phase:
            self._last48 = state
            self._battery_phase = battery_phase
            self.deficit = BalanceWindow()
            self.grid_clear = BalanceWindow()
        if self.grid_recovery and source and plan and battery_phase:
            imported = (
                self._measurement(IMPORT_ENTITY, now)
                if state is not None and self.owner._inverter_limit_confirmed(True)
                else None
            )
            self.grid_clear.observe(
                now,
                imported[1] if imported else None,
                bool(
                    imported
                    and state is not None
                    and plan.grid_matches(imported[0], state)
                ),
            )
        self.deficit.observe(
            now,
            battery[1] if battery and state is not None and plan else None,
            bool(battery and plan and plan.overdrawn(battery[0])),
        )

    def sustained_deficit(self, now: float) -> bool:
        return self.deficit.ready(now, deviation=True)

    def pending48_off(self) -> bool:
        actor = self.owner.raw_config[CONF_SUPPORT_DC48_SWITCH]
        command = self.owner._supply_actor_requests.get(actor)
        return bool(command and not command.desired and command.state == "pending")

    def _trial48_binding(self, actor: str) -> tuple[str, ...]:
        return (
            *self.binding,
            actor,
            str(self.owner.raw_config.get(CONF_BATTERY_VOLTAGE_ENTITY) or ""),
            str(self.owner.raw_config.get(CONF_RESERVE_GRID_ENTITY) or ""),
            str(self.owner._support_handover_revision),
        )

    def start48_trial(self, actor: str) -> None:
        self.trial_started = dt_util.utcnow().timestamp()
        self._trial48 = self._trial48_binding(actor), None

    def record48_trial_command(self, actor: str, previous: ActorRequest | None) -> None:
        command = self.owner._supply_actor_requests.get(actor)
        if (
            self._trial48 is not None
            and command is not None
            and command is not previous
            and not command.desired
            and self._trial48[0] == self._trial48_binding(actor)
        ):
            self._trial48 = self._trial48[0], command

    def permits48_retry(self, actor: str) -> bool:
        now = dt_util.utcnow().timestamp()
        if self._retry48 is None or self.retry_until is None or now >= self.retry_until:
            return False
        binding, command = self._retry48
        return (
            binding == self._trial48_binding(actor)
            and command is not None
            and 0 <= now - command.requested_at.timestamp() < MIN_RUN
            and self.owner._supply_actor_requests.get(actor) is command
            and self._confirmed_48_state() is False
            and self.source() is not None
            and (not self.ess_mode or self._psu48_off_until(now) is not None)
        )

    def require48(self, *, allow_trial: bool) -> str | None:
        """Return a reason to request support through the voltage gate."""
        self.observe()
        now = dt_util.utcnow().timestamp()
        source = self.source()
        actor = self.owner.raw_config[CONF_SUPPORT_DC48_SWITCH]
        active = self.owner._entity_tristate(actor)
        plan = self.power_plan
        if self.retry_until is not None:
            if now < self.retry_until:
                return "pv_retry_hold"
            self.retry_until = None
            self._retry48 = None
        if self.trial_started is not None and now >= self.trial_started + MIN_RUN:
            # A delayed poll cannot turn an old trial into a new recovery.
            self.trial_started = None
            self._trial48 = None
        if self.trial_started is not None:
            if (
                self.post48.ready(now) and now <= self.trial_started + TRIAL_TIMEOUT
            ) or (
                allow_trial
                and plan
                and plan.battery_phase
                and active is False
                and not self.pending48_off()
            ):
                self.trial_started = None
                self._trial48 = None
            elif (
                (active is False or self.pending48_off())
                and now < self.trial_started + TRIAL_TIMEOUT
                and not self.sustained_deficit(now)
            ):
                return None
            else:
                self.trial_started = None
                self.retry_until = now + MIN_RUN
                self._retry48, self._trial48 = self._trial48, None
                return "pv_retry_hold"
        if active is not False:
            if active is None or source is None:
                return "source_unconfirmed"
            if not allow_trial or plan is None:
                return "plan_evidence_missing"
            if plan.battery_phase:
                return "battery_margin" if self.sustained_deficit(now) else None
            if self.qualification48 != "qualified" or not self.pre48.ready(now):
                return (
                    self.qualification48
                    if self.qualification48 != "qualified"
                    else "live_window"
                )
        elif (
            allow_trial
            and plan
            and (source or not plan.psu24_available)
            and self.sustained_deficit(now)
        ):
            self.retry_until = now + MIN_RUN
            return "pv_retry_hold"
        return None

    def pv_valid_until(self, now: float, *, takeover: bool = True) -> float | None:
        plan = self.power_plan
        required = self._rail_upper()
        comparison = None
        if takeover:
            self.live_margin_w = None
            self.live_overrides_plan = self.live_pv_priority = False
            if not (plan and self.ess_mode):
                self.comparison = None
        if plan is not None:
            envelope = self.owner.live_ac.envelope
            assert envelope is not None
            source = self.source()
            if takeover and self.ess_mode:
                # Sample the running path during exclusive operation, even
                # when the converter already supplies the rail.
                if source is not None:
                    self.comparison = self.efficiency.evaluate(
                        self.owner, envelope.config, now, source, plan.converter_w
                    )
                if source is not False and not plan.battery_phase:
                    if (
                        now >= envelope.expires.timestamp()
                        or self.owner._published_support_handover_revision
                        != self.owner._support_handover_revision
                        or envelope.dc24_reason
                        in ("dc_support_protection", "soc_coordinate_hold")
                        or not self.owner.published_pv_authority_valid()
                    ):
                        self.qualification = "plan_evidence_missing"
                        return None
                    comparison = (
                        self.comparison
                        if source is True
                        else self._admitted_comparison
                        if self._pv_transfer_feedback()
                        else None
                    )
                    if comparison is None:
                        self.qualification = "source_unconfirmed"
                        return None
                    if self._admitted_comparison is not None and self.admitted == (
                        False,
                        PV_REASON,
                        self.owner.live_ac.plan_revision,
                    ):
                        comparison = self._conservative_pv_load(
                            now, envelope.config, comparison
                        )
            required_w = (
                max(plan.converter_w, comparison.required_w)
                if comparison
                else plan.converter_w
            )
            converter_limit = envelope.config.support.dcdc_max_power_w
            if (
                not plan.converter_available
                or required is None
                or required_w > required
                or (
                    comparison is not None
                    and converter_limit is not None
                    and comparison.load_w > converter_limit
                )
            ):
                self.qualification = "converter_capacity"
                return None
            required = required_w
        return self._solar_until(now, required, comparison=comparison)

    def _conservative_pv_load(
        self, now: float, config: SystemConfig, comparison: EfficiencyComparison
    ) -> EfficiencyComparison:
        # Either running source can supply only part of the load during
        # overlap. Preserve the earlier requirement and only raise it.
        admitted = self._admitted_comparison
        assert admitted is not None
        required_w = max(admitted.required_w, comparison.required_w)
        load_w = max(admitted.load_w, comparison.load_w)
        if admitted.comparison_load_w > comparison.comparison_load_w:
            comparison = admitted
        floor = self.efficiency.output_floor(self.owner, now, psu=True)
        if floor is not None and floor > comparison.comparison_load_w:
            # The higher physical load can enter a less efficient range
            # even if it is still below the planned rail load.
            comparison = self.efficiency.evaluate(
                self.owner, config, now, None, floor / config.support.dcdc_eta
            )
        comparison = replace(
            comparison,
            required_w=max(required_w, comparison.required_w),
            load_w=max(load_w, comparison.load_w, floor or 0.0),
        )
        self._admitted_comparison = comparison
        return comparison

    def _solar_until(
        self,
        now: float,
        rail_upper: float | None,
        *,
        before48: bool = False,
        rail_transfer: bool = True,
        comparison: EfficiencyComparison | None = None,
    ) -> float | None:
        pv, battery, imported = (self._measurement(key, now) for key in POWER_KEYS)
        if pv is None or battery is None or imported is None or rail_upper is None:
            self.qualification = "missing_measurement"
            return None
        plan = self.power_plan
        until = min(pv[1], battery[1], imported[1])
        margin = battery[0] - max(0, imported[0])
        exporting = False
        soc = None
        if plan is not None:
            envelope = self.owner.live_ac.envelope
            assert envelope is not None
            config = envelope.config
            charger = config.charger
            soc = self.owner.voltage_gate.forecast_soc(dt_util.utcnow())
            if (
                soc is not None
                and soc >= config.battery.soc_max_percent
                and imported[0] < 0
                and battery[0] >= 0
            ):
                # A full battery may curtail charging. Only count real export
                # once, at the AC input limit and with conversion losses.
                export = min(-imported[0], pv[0], charger.max_power_w)
                usable = max(0.0, export - charger.standby_power_w) * charger.eta
                exporting = usable >= rail_upper and usable > 0
                margin = max(margin, usable)
        if self.ess_mode:
            proof = self._ess_valid_until(
                now,
                until,
                before48=before48,
                exporting=exporting,
                rail_transfer=rail_transfer,
            )
            if proof is None:
                return None
            until = proof
        elif (
            not before48
            and (actor := self.owner.raw_config.get(CONF_SUPPORT_DC48_SWITCH))
            and (
                self.owner._entity_tristate(actor) is not False
                or (
                    (request := self.owner._supply_actor_requests.get(actor))
                    is not None
                    and (request.desired or request.state != "confirmed")
                )
            )
        ):
            self.qualification = "48v_off_unproven"
            return None
        plan_short = plan is not None and (
            plan.solar_w < (plan.native_w if before48 else plan.native_w + rail_upper)
            or (before48 and plan.solar_w <= 0)
        )
        if comparison is not None:
            self.live_margin_w = margin - rail_upper
            self.live_overrides_plan = plan_short and (
                exporting or self.live_margin_w >= LIVE_PLAN_RESERVE_W
            )
            self.live_pv_priority = exporting or (
                soc is not None
                and soc >= HIGH_SOC_PERCENT
                and self.live_margin_w >= HIGH_SOC_RESERVE_W
            )
        if pv[0] <= 0 or ((plan is None or comparison is not None) and pv[0] < 100):
            self.qualification = "pv_below_threshold"
        elif plan_short and not (comparison and self.live_overrides_plan):
            self.qualification = "live_plan_margin" if comparison else "plan_margin"
        elif margin < rail_upper or (before48 and margin <= 0):
            self.qualification = "battery_margin"
        elif comparison is not None and not (
            comparison.allow_converter or self.live_pv_priority
        ):
            self.qualification = "conversion_efficiency"
        else:
            self.qualification = "qualified"
            return until
        return None

    def _psu48_off_until(self, now: float) -> float | None:
        cfg = self.owner.raw_config
        if not (actor := cfg.get(CONF_SUPPORT_DC48_SWITCH)):
            return now + MAX_AGE
        actor_state = self.owner.hass.states.get(actor)
        if actor_state is None or self.owner._entity_tristate(actor) is not False:
            return None
        earliest = actor_state.last_changed.timestamp()
        request = self.owner._supply_actor_requests.get(actor)
        if request is not None:
            if request.desired or request.state != "confirmed":
                return None
            earliest = max(earliest, request.requested_at.timestamp())
        binding = self._status48_binding()
        if "@" in binding:
            if self.knx48 is None:
                return None
            on, reported = self.knx48
        else:
            witness = self.owner.hass.states.get(binding)
            if (
                witness is None
                or witness.attributes.get("assumed_state")
                or witness.attributes.get("restored")
            ):
                return None
            on, reported = witness.state != "off", witness.last_reported.timestamp()
        if on or reported < earliest or not 0 <= now - reported <= MAX_48_STATUS_AGE:
            return None
        return reported + MAX_48_STATUS_AGE

    def _ess_valid_until(
        self,
        now: float,
        until: float,
        *,
        before48: bool,
        exporting: bool,
        rail_transfer: bool,
    ) -> float | None:
        cfg = self.owner.raw_config
        keys = self._power_keys()
        if len({cfg.get(key) for key in keys}) != len(keys):
            self.qualification = "ess_measurement_binding"
            return None
        ac_in, ac_out, target = (
            self._measurement(key, now) for key in ESS_MEASUREMENTS
        )
        override_configured = bool(cfg.get(ESS_OVERRIDE))
        override = (
            self._measurement(ESS_OVERRIDE, now)
            if override_configured
            else (0.0, until)
        )
        grid = self.owner.grid_charge
        baseline = grid.setpoint.baseline_w
        if not (isfinite(baseline) and baseline > 0 and float(baseline).is_integer()):
            baseline = 0.0
        charging = (
            grid.block_export
            or grid.control.owns_import
            or grid.control.override
            or grid.authorized(grid_settings.MAIN)
        )
        if ac_in is None or ac_out is None or target is None or override is None:
            self.qualification = "ess_measurement_missing"
        elif (
            off_until := self._psu48_off_until(now) if rail_transfer else until
        ) is None:
            self.qualification = "ess_48v_off_unproven"
        elif (
            reason := ess_path_block(
                ac_in[0],
                ac_out[0],
                target[0],
                override[0],
                baseline=baseline,
                charging=charging,
            )
        ) and not (
            exporting
            and reason == "ess_solar_path_unproven"
            and ac_in[0] == ac_out[0] < 0
        ):
            self.qualification = reason
        elif (
            before48
            and not exporting
            and (envelope := self.owner.live_ac.envelope)
            and envelope.dc_plan
            and (
                (ac_in[0] - ac_out[0] - envelope.config.charger.standby_power_w)
                * envelope.config.charger.eta
                < envelope.dc_plan.native_w
            )
        ):
            self.qualification = "ess_solar_path_unproven"
        else:
            self.qualification = "qualified"
            return min(until, ac_in[1], ac_out[1], target[1], override[1], off_until)
        return None

    def block(self, target: bool, reason: str, revision: int) -> str | None:
        self.observe()
        now = dt_util.utcnow().timestamp()
        if self.completed is None:
            return "source_unconfirmed"
        source = self.source()
        if source is None and self.admitted == (target, reason, revision):
            return None if self.overlap(reason) else self.qualification
        if source is None:
            return "source_unconfirmed"
        plan = self.power_plan
        planned = plan is not None
        if plan:
            if target and not self._psu24_fits(now, plan):
                return "psu24_capacity"
            if not target and (
                not plan.converter_available
                or plan.converter_w > (self._rail_upper() or 0)
            ):
                return "converter_capacity"
        if planned and reason in (PV_REASON, HOLD_REASON):
            if now < self.completed[1] + MIN_RUN:
                return "minimum_runtime"
            ready = self.sustained_deficit(now) if target else self.solar24_ready(now)
            result = None if ready else "live_window"
        else:
            result = economic_block(
                now, self.completed[1], reason, self.discharge if target else self.pv
            )
        if result == "live_window":
            return (
                self.qualification
                if reason == PV_REASON and self.qualification != "qualified"
                else (
                    "missing_measurement"
                    if reason == HOLD_REASON
                    and self._measurement(BATTERY_ENTITY, now) is None
                    else result
                )
            )
        if result is None and not target:
            if (
                self.grid_recovery
                and plan
                and plan.battery_phase
                and not self.grid_clear.ready(now, deviation=True)
            ):
                return "grid_load_deviation"
            if reason == PV_REASON and not self._witness_covers_overlap(now):
                return "ess_48v_off_unproven"
        if result is None:
            admission = target, reason, revision
            if self.admitted != admission or self._pv_transfer is None:
                self._pv_transfer = None
                self._admitted_comparison = None
                if planned and self.ess_mode and reason == PV_REASON:
                    psu, dcdc = self.binding[:2]
                    requests = self.owner._supply_actor_requests
                    report = self.owner.rail_feedback.report(psu)
                    psu_command, dcdc_command = requests.get(psu), requests.get(dcdc)
                    if (
                        report is None
                        or (
                            psu_command is not None and psu_command.state != "confirmed"
                        )
                        or not self._dcdc_pv_start_allowed(dcdc, dcdc_command)
                    ):
                        return "source_unconfirmed"
                    self._pv_transfer = _PvTransfer(
                        Context(), self.binding, report[2], psu_command
                    )
                    self._admitted_comparison = self.comparison
            self.admitted = admission
            self.admission_until = (
                (self.deficit if planned else self.discharge).valid_until
                if reason == HOLD_REASON
                else (self.solar24 if planned else self.pv).valid_until
                if reason == PV_REASON
                else self.grid_clear.valid_until
                if self.grid_recovery and plan and plan.battery_phase and not target
                else None
            )
        return result

    def _dcdc_pv_start_allowed(self, actor: str, request: ActorRequest | None) -> bool:
        return (
            request is None
            or request.state == "confirmed"
            or (
                request.state == "on_unmet"
                and request.desired
                and self.owner.rail_feedback.knx_dcdc_on_unmet(
                    actor, request.requested_at
                )
            )
        )

    def _psu24_fits(self, now: float, plan: DcPowerPlan) -> bool:
        if not plan.psu24_available:
            return False
        envelope = self.owner.live_ac.envelope
        assert envelope is not None
        limit = envelope.config.support.psu24_max_power_w
        if self.ess_mode and limit is not None:
            if self.source() is False:
                comparison = self.efficiency.evaluate(
                    self.owner, envelope.config, now, False, plan.converter_w
                )
                return comparison.load_w <= limit
            floor = self.efficiency.output_floor(self.owner, now, psu=False)
            return floor is None or floor <= limit
        return True

    def _witness_covers_overlap(self, now: float) -> bool:
        if not self.ess_mode:
            return True
        delay = float(self.owner.raw_config.get(CONF_SUPPORT_SWITCH_DELAY_S, 3))
        until = self._psu48_off_until(now)
        return until is not None and until > now + delay

    def overlap(self, reason: str) -> bool:
        now = dt_util.utcnow().timestamp()
        if self.admission_until is not None and now > self.admission_until:
            self.qualification = "measurement_gap"
            return False
        if reason == PV_REASON:
            if self._admitted_comparison is not None and (
                (plan := self.power_plan) is None or plan.battery_phase
            ):
                self.qualification = "plan_evidence_missing"
                return False
            if self.source() is True and not self._witness_covers_overlap(now):
                self.qualification = "ess_48v_off_unproven"
                return False
            self.admission_until = self.pv_valid_until(now)
            return self.admission_until is not None
        plan = self.power_plan
        if reason == "dc_market_supply" and self.admission_until is not None:
            imported = self._measurement(IMPORT_ENTITY, now)
            if imported is None:
                self.qualification = "missing_measurement"
                return False
            if self.source() is True and (
                not plan
                or not self.owner._inverter_limit_confirmed(True)
                or (state := self._confirmed_48_state()) is None
                or not plan.grid_matches(imported[0], state)
            ):
                self.qualification = "grid_load_deviation"
                return False
            self.admission_until = imported[1]
        if reason == HOLD_REASON:
            if plan and not self._psu24_fits(now, plan):
                self.qualification = "psu24_capacity"
                return False
            battery = self._measurement(BATTERY_ENTITY, now)
            if battery is None:
                self.qualification = "missing_measurement"
                return False
            # Recheck the overload until the PSU joins the rail. Its own
            # contribution will then reduce the measured draw as intended.
            if self.source() is False and (
                not plan.overdrawn(battery[0]) if plan else battery[0] > -50
            ):
                self.qualification = "source_recovered"
                return False
            if self.pv_valid_until(now, takeover=False) is not None:
                self.qualification = "source_recovered"
                return False
            self.admission_until = battery[1]
        return True
