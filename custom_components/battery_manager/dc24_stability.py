"""Live admission of optional 24 V source changes (BM-ENER-327–336)."""

from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.core import State, callback
from homeassistant.helpers import entity_registry
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DCDC_SWITCH,
    CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    LIVE_AC_POWER_KEYS,
)
from .rail_feedback import RAIL_FEEDBACK_KEYS, valid_binding

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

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
MAX_AGE = 60
MAX_48_STATUS_AGE = 900
WINDOW = 300
MIN_RUN = 1800
PV_REASON = "dc_pv_supply"
HOLD_REASON = "dc_reserve_holding"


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
    ac_in: float, ac_out: float, target: float, override: float
) -> str | None:
    if target > 0 or override > 0:
        return "ess_import_target"
    if ac_in > 0 or ac_out >= 0 or ac_in <= ac_out:
        return "ess_solar_path_unproven"
    return None


class Dc24Stability:
    def __init__(self, owner: BatteryManagerCoordinator) -> None:
        self.owner = owner
        self.completed: tuple[bool, float] | None = None
        self.restored: tuple[bool, float] | None = None
        self.pv = EvidenceWindow()
        self.discharge = EvidenceWindow()
        self.listeners: list[Callable[[], None]] = []
        self.samples: dict[str, tuple[float, float] | None] = {}
        self.knx48: tuple[bool, float] | None = None
        self.admitted: tuple[bool, str, int] | None = None
        self.admission_until: float | None = None
        self.qualification = "missing_measurement"
        self.ready = (False, False)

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

    def start(self) -> None:
        if self.enabled and not self.listeners:
            cfg = self.owner.raw_config
            keys = self._power_keys()
            ids = {cfg[key] for key in keys if cfg.get(key)}
            binding48 = self._status48_binding() if self.ess_mode else ""
            if self.ess_mode and (psu := cfg.get(CONF_SUPPORT_DC48_SWITCH)):
                ids.add(psu)
                if binding48.startswith("binary_sensor."):
                    ids.add(binding48)
            now = dt_util.utcnow().timestamp()
            self.samples = {key: self._power(key, now) for key in keys}
            self.listeners = [
                async_track_state_change_event(self.owner.hass, ids, self._changed),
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

    @callback
    def _changed(self, event) -> None:
        now = dt_util.utcnow().timestamp()
        entity_id, state = event.data["entity_id"], event.data["new_state"]
        cfg = self.owner.raw_config
        for key in self._power_keys():
            if cfg.get(key) == entity_id:
                self.samples[key] = self._power(key, now, (key, state))
        if entity_id == cfg.get(CONF_SUPPORT_DC48_SWITCH) and (
            state is None or state.state != "off"
        ):
            self.knx48 = None
        self._refresh_evidence(
            unsafe_48_event=(
                self.ess_mode
                and entity_id
                in (cfg.get(CONF_SUPPORT_DC48_SWITCH), self._status48_binding())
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
        if self.admitted and (
            (unsafe_48_event and self.admitted[1] == PV_REASON)
            or not self.overlap(self.admitted[1])
        ):
            self.admitted = None
            self.owner._schedule_replan()
        current = (self.pv.ready(now), self.discharge.ready(now))
        if current != self.ready:
            self.ready = current
            self.owner._schedule_replan()

    def reset(self) -> None:
        self.completed = self.restored = self.admitted = None
        self.pv = EvidenceWindow()
        self.discharge = EvidenceWindow()
        self.ready = (False, False)

    def _power(
        self, key: str, now: float, report: tuple[str, State | None] | None = None
    ) -> tuple[float, float] | None:
        state = (
            report[1]
            if report is not None and key == report[0]
            else self.owner.hass.states.get(self.owner.raw_config.get(key) or "")
        )
        if (
            state is None
            or state.attributes.get("assumed_state")
            or state.attributes.get("restored")
        ):
            return None
        age = now - state.last_reported.timestamp()
        try:
            value = float(state.state)
        except ValueError:
            return None
        unit = state.attributes.get("unit_of_measurement")
        if unit is None and key == ESS_SETPOINT:
            registered = entity_registry.async_get(self.owner.hass).async_get(
                state.entity_id
            )
            if (
                registered is not None
                and registered.platform == "victron"
                and state.domain == "number"
            ):
                unit = "W"
        if unit not in ("W", "kW"):
            return None
        value *= 1000 if unit == "kW" else 1
        if value is None or not isfinite(value) or not 0 <= age <= MAX_AGE:
            return None
        return value, state.last_reported.timestamp() + MAX_AGE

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
            self.pv = EvidenceWindow()
            self.discharge = EvidenceWindow()
            self.admitted = None
            self.owner._save_persistent_state()
        if source is None:
            self.pv.observe(now, None)
            self.discharge.observe(now, None)
            return
        pv_until = self.pv_valid_until(now)
        self.pv.observe(now, pv_until if source else None)
        battery = self._measurement(BATTERY_ENTITY, now)
        self.discharge.observe(
            now, battery[1] if not source and battery and battery[0] <= -50 else None
        )

    def pv_valid_until(self, now: float) -> float | None:
        pv, battery, imported = (self._measurement(key, now) for key in POWER_KEYS)
        rail_upper = self._rail_upper()
        if pv is None or battery is None or imported is None or rail_upper is None:
            self.qualification = "missing_measurement"
        elif pv[0] < 100:
            self.qualification = "pv_below_threshold"
        elif battery[0] - max(0, imported[0]) < rail_upper:
            self.qualification = "battery_margin"
        else:
            until = min(pv[1], battery[1], imported[1])
            if self.ess_mode:
                return self._ess_valid_until(now, until)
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

    def _ess_valid_until(self, now: float, until: float) -> float | None:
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
        if ac_in is None or ac_out is None or target is None or override is None:
            self.qualification = "ess_measurement_missing"
        elif reason := ess_path_block(ac_in[0], ac_out[0], target[0], override[0]):
            self.qualification = reason
        elif (off_until := self._psu48_off_until(now)) is None:
            self.qualification = "ess_48v_off_unproven"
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
        if result is None:
            self.admitted = target, reason, revision
            self.admission_until = (
                self.discharge.valid_until
                if reason == HOLD_REASON
                else self.pv.valid_until
                if reason == PV_REASON
                else None
            )
        return result

    def overlap(self, reason: str) -> bool:
        now = dt_util.utcnow().timestamp()
        if self.admission_until is not None and now > self.admission_until:
            self.qualification = "measurement_gap"
            return False
        if reason == PV_REASON:
            self.admission_until = self.pv_valid_until(now)
            return self.admission_until is not None
        if reason == HOLD_REASON:
            battery = self._measurement(BATTERY_ENTITY, now)
            if battery is None:
                self.qualification = "missing_measurement"
                return False
            if self.source() is False and battery[0] > -50:
                self.qualification = "source_recovered"
                return False
            if self.pv_valid_until(now) is not None:
                self.qualification = "source_recovered"
                return False
            self.admission_until = battery[1]
        return True
