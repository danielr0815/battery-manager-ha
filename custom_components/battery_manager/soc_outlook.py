"""Conditional forecast continuation of measured battery residual demand."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from datetime import date, datetime
from math import ceil, floor
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, callback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY_VOLTAGE_ENTITY as VOLTAGE,
)
from .const import (
    CONF_FEEDIN_BATTERY_POWER_ENTITY as BATTERY,
)
from .const import (
    CONF_RESERVE_GRID_ENTITY as GRID,
)
from .const import CONF_SOC_ENTITY
from .const import (
    CONF_SUPPORT_DC48_POWER_ENTITY as AC,
)
from .core.model import (
    OutlookReturnEvidence,
    PlanInputs,
    PlanResult,
    SupplyEstimate,
    SupportParams,
)
from .core.psu_expectation import GRID_IMPORT_MARGIN_W, MIN_OBSERVED_SECONDS
from .net_discharge import (
    _GRID_POWER,
    _GRID_SETPOINT,
    _GRID_SETPOINT_MAX_AGE,
    _NIGHT_DEPRESSION,
    _PV_POWER,
    NetDischargeCapture,
    _certified_dark_until,
    _dark_margin,
    _GridTopology,
    _Reading,
    _reading,
    _Site,
    _solar_speed,
    _Topology,
)
from .outlook_learning import (
    _MAX_AGE as _HISTORY_SECONDS,
)
from .outlook_learning import (
    _MAX_CHARGE_W,
    OnWindow,
    OutlookReferences,
    _bucket,
)
from .outlook_scores import OutlookScores
from .psu_observation import (
    _BALANCE_KEYS,
    _MAX_AGE,
    _ON_EXCLUSIVE_METER_ROLES,
    _load_meter_entities,
    actor_generation,
)
from .support_meter import compatible_meter

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

# Measurement qualification limits. These do not modify the strict supply monitor.
_WINDOW = MIN_OBSERVED_SECONDS
_MAX_EXCESS_WH = 0.25
_MAX_PULSE_SECONDS = 30
_MAX_SAMPLES = 8192
# For a brief, explicit meter outage require much closer agreement than
# for a normal AC load step. Exclude the whole unclosed AC interval.
_GAP_LIMIT = 2
_GAP_BUDGET = 5
_GAP_TOLERANCE = {
    AC: 1.0,
    BATTERY: 1.0,
    VOLTAGE: 0.04,
    CONF_SOC_ENTITY: 0.0,
    _PV_POWER: 0.0,
}
_STANDBY_W = 5


def _age_limit(key: str) -> int:
    return _GRID_SETPOINT_MAX_AGE if key == _GRID_SETPOINT else _MAX_AGE


def _below_twilight(site: _Site, start: float, end: float) -> bool:
    """Bound the entire measurement, including polar twilight and late reports.

    This display-only check additionally requires continuous grid margin
    and full measured AC coverage. Keep the existing stricter night proof
    for learning and dispatch. Retain its horizon and refraction corrections.
    """
    left, right = floor(start), ceil(end)
    speed = _solar_speed(site)
    while left < right:
        stop = min(left + 300, right)
        margin = min(_dark_margin(site, left), _dark_margin(site, stop))
        if margin + _NIGHT_DEPRESSION - 6 <= speed * (stop - left) / 2:
            return False
        left = stop
    return True


class ResidualWindow:
    """Integrate previous samples only over intervals closed by both meters."""

    def __init__(self) -> None:
        self.samples: dict[str, deque[_Reading]] = {BATTERY: deque(), AC: deque()}
        self.pulse: float | None = None
        self.charge_w = 0.0
        # Probe retention is independent of the current episode. If a probe
        # overflows, the live outlook can still qualify without learning.
        self.probes: dict[str, deque[_Reading]] = {
            key: deque(maxlen=_MAX_SAMPLES) for key in (VOLTAGE, CONF_SOC_ENTITY)
        }

    def learned_window(self, end: float, draw: float, intake: float) -> OnWindow | None:
        start = end - _WINDOW
        for probes in self.probes.values():
            while len(probes) > 1 and probes[1].at <= start:
                probes.popleft()
            if not probes or probes[0].at > start:
                return None
        soc = self.probes[CONF_SOC_ENTITY][0].value
        if any(_bucket(v.value) != _bucket(soc) for v in self.probes[CONF_SOC_ENTITY]):
            return None
        volts = [v.value for v in self.probes[VOLTAGE]]
        # The left-hand value covering the start may have arrived earlier.
        oldest = min(
            series[0].at for series in (*self.probes.values(), *self.samples.values())
        )
        return OnWindow(
            start, oldest, soc, min(volts), max(volts), draw, self.charge_w, intake
        )

    def add(self, key: str, reading: _Reading) -> str | None:
        values = self.samples[key]
        if len(values) >= _MAX_SAMPLES:
            return "overflow"
        if key == BATTERY:
            if reading.value > _MAX_CHARGE_W:
                return "charging"
            if self.pulse is not None and reading.at - self.pulse > _MAX_PULSE_SECONDS:
                return "sustained_draw"
            if reading.value < -4:
                if self.pulse is None:
                    self.pulse = reading.at
            else:
                self.pulse = None
        elif reading.value <= 0 or (
            values and abs(reading.value - values[-1].value) > 25
        ):
            return "ac_change"
        values.append(reading)
        return None

    def average(
        self, end: float, gaps: tuple[tuple[float, float], ...] = ()
    ) -> tuple[float, float, float]:
        # Never carry readings across the missing part of the window.
        start = end - _WINDOW
        for left_at, right_at in reversed(gaps):
            if right_at > start:
                start -= right_at - left_at
        draw = intake = excess = charge = 0.0
        for key, values in self.samples.items():
            while len(values) > 1 and values[1].at <= start:
                values.popleft()
            for left, right in zip(values, list(values)[1:], strict=False):
                seconds = max(0.0, min(end, right.at) - max(start, left.at))
                for gap_start, gap_end in gaps:
                    seconds -= max(
                        0.0,
                        min(end, right.at, gap_end) - max(start, left.at, gap_start),
                    )
                if key == AC:
                    intake += left.value * seconds
                else:
                    draw += max(0.0, -left.value) * seconds
                    charge += max(0.0, left.value) * seconds
                    excess += max(0.0, -left.value - 4) * seconds
        self.charge_w = charge / _WINDOW
        return draw / _WINDOW, intake / _WINDOW, excess / 3600


class SocOutlook:
    """Independent sampling and publication. Never writes to an actuator."""

    def __init__(self, owner: BatteryManagerCoordinator) -> None:
        self.owner = owner
        self.pv: _Reading | None = None
        self.pv_entity: str | None = None
        self.grid_since: float | None = None
        self.pv_free_since: float | None = None
        self.paused: float | None = None
        self.before_gap: dict[str, _Reading] = {}
        self.gaps: deque[tuple[float, float, float]] = deque()
        self.last_channel: str | None = None
        self.last_issue: str | None = None
        self.age_seconds: float | None = None
        self.events: deque[dict[str, Any]] = deque(maxlen=16)
        self.scores = OutlookScores(owner.raw_config)
        self.learning = OutlookReferences()
        self._cancel_expiry: Callable[[], None] | None = None
        self.unsub: list[Callable[[], None]] = []
        self.topology: _Topology | None = None
        self.channels: dict[str, str] = {}
        self.readings: dict[str, _Reading] = {}
        self.generation: tuple[float, ...] | None = None
        self.window = ResidualWindow()
        self.start_at: float | None = None
        self.reason = "unavailable"
        self.last_stop: str | None = None
        self.last_stop_at: float | None = None
        self.detail: dict[str, Any] = {}

    def _oldest(self) -> str:
        return min(self.readings, key=lambda k: self.readings[k].at + _age_limit(k))

    def _deadline(self) -> float:
        key = self._oldest()
        deadline = self.readings[key].at + _age_limit(key)
        if self.pv is not None:
            deadline = min(deadline, self.pv.at + _MAX_AGE)
        if self.paused is not None:
            deadline = min(deadline, self.paused + _GAP_LIMIT)
        return deadline

    def _expired(self, at: float) -> bool:
        if not self.readings or at <= self._deadline():
            return False
        key = self._oldest()
        if BATTERY in self.readings and at - self.readings[BATTERY].at > _MAX_AGE:
            self.scores.gap()
        if at - self.readings[key].at > _age_limit(key):
            self.reset("telemetry", at, key, "timeout")
        elif self.paused is not None and at - self.paused > _GAP_LIMIT:
            self.reset("telemetry", at, AC, "gap_limit")
        else:
            self._lose_pv(at, "timeout")
            return not self.readings
        return True

    @callback
    def _expire(self, now: datetime) -> None:
        self._cancel_expiry = None
        at = now.timestamp()
        if self.start_at is not None and not self._expired(at):
            self._cancel_expiry = async_call_later(
                self.owner.hass, self._deadline() - at + 0.001, self._expire
            )

    def reset(
        self, reason: str, at: float, key: str | None = None, issue: str | None = None
    ) -> None:
        if self._cancel_expiry is not None:
            self._cancel_expiry()
            self._cancel_expiry = None
        if self.start_at is not None:
            self._withdraw(reason, at, key, issue)
        self.grid_since = self.pv_free_since = self.paused = None
        self.pv = None
        self.before_gap.clear()
        self.gaps.clear()
        self.start_at = None
        self.generation = None
        self.readings.clear()
        self.window = ResidualWindow()
        self.reason = reason
        self.detail = {}

    def _diagnostic(self) -> dict[str, Any]:
        return {
            "last_stop": self.last_stop,
            "last_stop_at": self.last_stop_at,
            "last_channel": self.last_channel,
            "last_issue": self.last_issue,
            "age_seconds": self.age_seconds,
        }

    def _withdraw(
        self, reason: str, at: float, key: str | None = None, issue: str | None = None
    ) -> None:
        self.last_stop, self.last_stop_at = reason, at
        self.last_channel = next(
            (e for e, role in self.channels.items() if role == key), None
        )
        self.last_issue = issue
        previous = (
            self.pv if key == _PV_POWER else self.readings.get(key) if key else None
        )
        self.age_seconds = round(at - previous.at, 3) if previous else None
        if self.events and all(
            self.events[-1][k] == v
            for k, v in (
                ("last_stop", reason),
                ("last_channel", self.last_channel),
                ("last_issue", issue),
            )
        ):
            self.events[-1].update(
                self._diagnostic(), count=self.events[-1]["count"] + 1
            )
        else:
            self.events.append({**self._diagnostic(), "count": 1})
        self.scores.generation += 1
        published = getattr(self.owner, "data", None)
        if (
            at
            and published
            and (published.get("soc_outlook") or {}).get("status") == "estimated"
        ):
            # Invalidate the display without changing or rescheduling the plan.
            # Withdraw all derived readings together, including the +1 h
            # sensor, day totals and extrema. Never revive stale evidence.
            if fallback := published.pop("_outlook_fallback", None):
                # Fast telemetry and the actuator can have published fresher
                # counters and diagnostics since this plan was calculated.
                support = fallback["coordinated_support"]
                fallback["coordinated_support"] = {
                    **published["coordinated_support"],
                    **{
                        key: support[key]
                        for key in (
                            "forecast_mode",
                            "forecast_unserved_dc_wh",
                            "psu48_power_source",
                        )
                    },
                }
                if published.get("realized"):
                    fallback["realized"] = self.owner._realized_forecast(
                        date.fromisoformat(self.owner._realized["date"]),
                        fallback["daily_surplus"],
                    )
                published.update(fallback)
            published["soc_outlook"] = {
                "status": "unavailable",
                "reason": reason,
                **self._diagnostic(),
            }
            self.owner.async_update_listeners()

    def stop(self) -> None:
        for cancel in self.unsub:
            cancel()
        self.unsub.clear()
        self.topology = None
        self.scores.gap()
        self.reset("unavailable", 0)

    def start(self) -> None:
        cfg = self.owner.raw_config
        meter = cfg.get(AC) or ""
        topology = _Topology.from_owner(self.owner) if meter else None
        if not isinstance(topology, _Topology) or not isinstance(
            topology.grid, _GridTopology
        ):
            self.stop()
            return
        meter = meter.lower()
        grid = topology.grid
        channels = {entity: key for key, entity in grid.shared_inputs}
        channels.update({grid.power: _GRID_POWER, grid.setpoint: _GRID_SETPOINT})
        if (
            meter in channels
            or meter in _load_meter_entities(self.owner)
            or any(
                (cfg.get(key) or "").lower() == meter
                for key in _ON_EXCLUSIVE_METER_ROLES
                if key != AC
            )
            or any(
                meter in [s.lower() for s in cfg.get(key) or ()]
                for key in _BALANCE_KEYS
            )
        ):
            self.stop()
            return
        channels[meter] = AC
        for key, entity in topology.inputs:
            if key == _PV_POWER:
                channels[entity] = key
        if self.topology == topology and self.channels == channels:
            return
        self.stop()
        self.topology = topology
        self.pv_entity = next(
            (e for e, role in channels.items() if role == _PV_POWER), None
        )
        self.channels = channels
        entities = tuple(channels) + tuple(e for e, _ in topology.actors)
        self.unsub = [
            async_track_state_change_event(self.owner.hass, entities, self.observe),
            async_track_state_report_event(
                self.owner.hass, tuple(channels), self.observe
            ),
        ]

    def _contradiction(self, at: float) -> None:
        state = self.owner.hass.states.get(self.owner.raw_config[CONF_SOC_ENTITY])
        soc = (
            _reading(CONF_SOC_ENTITY, state, state.last_reported.timestamp())
            if state
            else None
        )
        valid_soc = soc.value if soc and 0 <= at - soc.at <= _MAX_AGE else None
        if self.learning.invalidate(valid_soc):
            self.owner._save_persistent_state()

    def _lose_pv(self, at: float, issue: str) -> None:
        if _PV_POWER in self.before_gap:
            self.reset("telemetry", at, _PV_POWER, issue)
            return
        # A solar meter is optional for the legacy grid-import proof. Never
        # attribute another meter's outage to an unrelated PV publication.
        published = (getattr(self.owner, "data", None) or {}).get("soc_outlook") or {}
        if published.get("status") == "estimated" and (
            published.get("basis") == "measured_zero_pv"
            or published.get("return_basis") == "measured_zero_pv"
        ):
            self._withdraw("telemetry", at, _PV_POWER, issue)
        self.pv = None
        self.pv_free_since = None

    def _solar(self, reading: _Reading | None, at: float, event: Event[Any]) -> None:
        if reading is None:
            state = event.data["new_state"]
            self._lose_pv(
                at,
                "unavailable"
                if state is None or state.state in ("unavailable", "unknown")
                else "unit",
            )
            return
        if self.pv and (
            at < self.pv.at or at == self.pv.at and reading.value != self.pv.value
        ):
            self._lose_pv(at, "conflict")
            return
        if not self._resume(_PV_POWER, reading):
            return
        if reading.value != 0 and self.pv_free_since is not None:
            self._lose_pv(at, "pv_change")
        elif reading.value == 0 and self.pv_free_since is None:
            self.pv_free_since = at
        self.pv = reading

    def _invalid(self, key: str, event: Event[Any], at: float) -> None:
        state = event.data["new_state"]
        if state is None or state.state in ("unavailable", "unknown"):
            if (
                key == AC
                and self.start_at is not None
                and state
                and state.state == "unavailable"
                and state.last_updated == event.time_fired
                and self.paused is None
                and not self.before_gap
                and (self.pv_entity is None or self.pv is not None)
                and self.readings[AC].value > _STANDBY_W
                and self.window.pulse is None
            ):
                self._withdraw("telemetry", at, AC, "unavailable")
                self.reason = "telemetry"
                self.paused = at
                self.before_gap = self.readings.copy()
                if self.pv is not None:
                    self.before_gap[_PV_POWER] = self.pv
                self.grid_since = None
                if self._cancel_expiry:
                    self._cancel_expiry()
                self._expire(dt_util.utcnow())
                return
            issue = "unavailable"
        elif key == GRID:
            issue = "grid_unavailable"
        elif key != _GRID_SETPOINT and state.attributes.get(
            "unit_of_measurement"
        ) not in (
            ("V",)
            if key == VOLTAGE
            else ("%",)
            if key == CONF_SOC_ENTITY
            else ("kW", "W")
        ):
            issue = "unit"
        else:
            issue = "conflict"
        self.reset("telemetry", at, key, issue)

    def _resume(self, key: str, reading: _Reading) -> bool:
        before = self.before_gap.get(key)
        if before is None:
            return True
        if abs(reading.value - before.value) > _GAP_TOLERANCE.get(key, float("inf")):
            self.reset("telemetry", reading.at, key, "gap_change")
            return False
        if self.paused is None:
            self.before_gap.pop(key)
        elif key == AC:
            duration = reading.at - self.paused
            if duration <= 0 or duration + sum(g[2] for g in self.gaps) > _GAP_BUDGET:
                self.reset("telemetry", reading.at, AC, "gap_limit")
                return False
            self.gaps.append((before.at, reading.at, duration))
            self.paused = None
            # A post-gap battery or voltage report may arrive after the AC
            # meter. Its first comparison is still part of the proof.
            current = self.readings.copy()
            if self.pv is not None:
                current[_PV_POWER] = self.pv
            self.before_gap = {
                role: original
                for role, original in self.before_gap.items()
                if role != AC
                and role in _GAP_TOLERANCE
                and current[role].at < reading.at
            }
        return True

    @callback
    def observe(self, event: Event[Any]) -> None:
        topology = self.topology
        if topology is None:
            return
        at = event.time_fired.timestamp()
        key = self.channels.get(event.data["entity_id"])
        reading = NetDischargeCapture._event_reading(key, event) if key else None
        # Continue measuring targets after a source transition, even though
        # this invalidates the episode for future estimates.
        if key == BATTERY:
            if reading is None:
                self.scores.gap()
            else:
                cfg = self.owner.raw_config
                self.scores.sample(
                    at,
                    reading.value,
                    float(cfg.get("battery_charge_efficiency", 1)),
                    float(cfg.get("battery_discharge_efficiency", 1)),
                )
        elif key == CONF_SOC_ENTITY:
            self.scores.soc = (at, reading.value) if reading else None
        generation = actor_generation(self.owner, topology.actors)
        if generation is None or key is None:
            self.reset("topology_changed", at)
            return
        if (
            key == AC
            and reading
            and not compatible_meter(event.data["new_state"].attributes)
        ):
            reading = None
        if reading and (
            key == VOLTAGE
            and reading.value > topology.threshold_v
            or key == AC
            and reading.value <= 0
        ):
            self._contradiction(at)
        if self._expired(at):
            return
        if key == _PV_POWER:
            self._solar(reading, at, event)
            return
        if reading is None:
            self._invalid(key, event, at)
            return
        prev = self.readings.get(key)
        if (
            at < max(generation)
            or self.generation is not None
            and self.generation != generation
        ):
            self.reset("telemetry", at, key, "generation")
            return
        if prev and (
            at < prev.at
            or (key in (GRID, _GRID_SETPOINT) or at == prev.at)
            and prev.value != reading.value
        ):
            self.reset("telemetry", at, key, "conflict")
            return
        if not self._resume(key, reading):
            return
        published = (getattr(self.owner, "data", None) or {}).get("soc_outlook") or {}
        if (
            (published.get("basis") == "reference" or published.get("return_basis"))
            and published.get("status") == "estimated"
            and (
                key == CONF_SOC_ENTITY
                and _bucket(reading.value) != published["reference_soc"]
                or key == VOLTAGE
                and not published["reference_low_v"]
                <= reading.value
                <= published["reference_high_v"]
            )
        ):
            self._withdraw("changed", at)
        if (
            (
                published.get("basis") in ("measured_zero_pv", "darkness", "reference")
                or published.get("return_basis")
            )
            and published.get("status") == "estimated"
            and key == AC
            and (
                reading.value <= _STANDBY_W
                or abs(reading.value - published["ac_w"]) > 5
                or reading.value < published.get("reference_min_ac_w", 0)
                or reading.value > published.get("reference_max_ac_w", float("inf"))
            )
        ):
            self._withdraw("ac_change", at)
        self.generation = generation
        self.readings[key] = reading
        if key == VOLTAGE and reading.value > topology.threshold_v:
            self.reset("voltage", at)
            return
        if key in self.window.probes:
            self.window.probes[key].append(reading)
        if key in (AC, BATTERY) and (reason := self.window.add(key, reading)):
            if reason == "sustained_draw":
                self._contradiction(at)
            self.reset(reason, at)
            return
        if len(self.readings) != len(self.channels) - int(self.pv_entity is not None):
            return
        if self.start_at is None:
            self.start_at = max(v.at for v in self.readings.values())
            self._expire(dt_util.utcnow())
            if not self.readings:
                return
        if (
            self.paused is not None
            or self.readings[_GRID_POWER].value
            <= max(0, self.readings[_GRID_SETPOINT].value) + GRID_IMPORT_MARGIN_W
        ):
            # Remove only a forecast depending on the grid margin. The
            # original measurements remain useful for independent evidence.
            if (
                self.grid_since is not None
                and published.get("basis", "grid_import") == "grid_import"
                and published.get("status") == "estimated"
            ):
                self._withdraw("grid_margin", at)
            self.grid_since = None
        elif self.grid_since is None:
            self.grid_since = at
        end = min(v.at for v in self.readings.values())
        while self.gaps and self.gaps[0][1] <= end - _WINDOW:
            _, self.start_at, _ = self.gaps.popleft()
        if key in (AC, BATTERY):
            # A zero-PV proof may close up to one report later than the
            # other channels. Keep its left endpoint until capture.
            cutoff = end - _WINDOW - _MAX_AGE - sum(b - a for a, b, _ in self.gaps)
            values = self.window.samples[key]
            while len(values) > 1 and values[1].at <= cutoff:
                values.popleft()

    def capture(
        self, inputs: PlanInputs, support: SupportParams, now: datetime
    ) -> SupplyEstimate | None:
        topology = self.topology
        at = now.timestamp()
        self.detail = {}
        if (
            topology is None
            or self.start_at is None
            or self._expired(at)
            or self.paused is not None
        ):
            return None
        for entity, key in self.channels.items():
            state = self.owner.hass.states.get(entity)
            if key == _PV_POWER:
                if self.pv and (
                    state is None
                    or self.pv.at > at
                    or _reading(key, state, state.last_reported.timestamp()) != self.pv
                ):
                    self._lose_pv(at, "conflict")
                    if not self.readings:
                        return None
                continue
            current = self.readings[key]
            limit = _GRID_SETPOINT_MAX_AGE if key == _GRID_SETPOINT else _MAX_AGE
            if (
                state is None
                or not 0 <= at - current.at <= limit
                or _reading(key, state, state.last_reported.timestamp()) != current
            ):
                self.reset("telemetry", at, key, "conflict")
                return None
        gate = self.owner.voltage_gate
        if (
            not gate.coordinate_matches(inputs.soc_coordinate)
            or gate.monitor.phase != "tracking"
        ):
            if self.learning.invalidate(None):
                self.owner._save_persistent_state()
            self.reset("coordinate_changed", at)
            return None
        if (
            self.generation != actor_generation(self.owner, topology.actors)
            or gate.forecast_soc(now) != inputs.start_soc_percent
        ):
            self.reset("coordinate_changed", at)
            return None
        end = min(r.at for r in self.readings.values())
        if (
            self.pv is not None
            and self.pv_free_since is not None
            and end - (self.grid_since or end) < _WINDOW
        ):
            end = min(end, self.pv.at)
        skipped = sum(
            max(0, min(end, b) - max(a, self.start_at)) for a, b, _ in self.gaps
        )
        span = max(0.0, end - self.start_at - skipped)
        grid_seconds = max(0.0, end - (self.grid_since or end))
        self.detail = {
            "observed_seconds": round(span, 2),
            "remaining_seconds": round(max(0, _WINDOW - span), 2),
            "grid_seconds": round(grid_seconds, 2),
            "grid_import_w": self.readings[_GRID_POWER].value,
            "grid_setpoint_w": self.readings[_GRID_SETPOINT].value,
            "gap_seconds": round(sum(g[2] for g in self.gaps), 3),
            "excluded_seconds": round(skipped, 3),
            "basis": "unconfirmed",
        }
        self.reason = "warming"
        if (
            span < _WINDOW
            or self.gaps
            and self.gaps[-1][1] > end
            or self.before_gap
            or any(
                series[0].at > end - _WINDOW - skipped
                for series in self.window.samples.values()
            )
        ):
            return None
        if self.window.pulse is not None:
            self.reason = "pulse"
            return None
        draw, intake, excess = self.window.average(
            end, tuple((a, b) for a, b, _ in self.gaps)
        )
        native = support.native48_base_w
        cap = support.psu48_max_power_w
        modeled_dc = intake * support.psu48_eta
        if (
            excess > _MAX_EXCESS_WH
            or not cap
            or draw >= native
            # The AC meter and modeled efficiency can slightly overstate
            # rated DC delivery. Only the plausibility check gets this band.
            or modeled_dc > cap + max(1.0, min(3.0, 0.05 * cap))
        ):
            self.reset("power_budget", at)
            return None
        residual = max(draw, native - min(cap, modeled_dc))
        self.detail.update(
            rest_w=round(draw, 2),
            ac_w=round(intake, 2),
            missing_w=round(residual - draw, 2),
            excess_wh=round(excess, 3),
        )
        self.reason = "ready"
        last = inputs.slots[-1]
        horizon = last.start.timestamp() + last.duration * 3600
        if horizon <= at:
            self.reason = "changed"
            return None
        # Grid margin cannot establish that the PSU supplied the load
        # without assistance from solar generation.
        start = end - _WINDOW - skipped
        basis = "unconfirmed"
        if (
            self.pv is not None
            and self.pv.at >= end
            and self.pv_free_since is not None
            and self.pv_free_since <= start
        ):
            basis = "measured_zero_pv"
        elif (
            topology.site is not None
            and _certified_dark_until(topology.site, start, at) >= at
        ):
            basis = "darkness"
        sample = (
            self.window.learned_window(end, draw, intake) if not self.gaps else None
        )
        stable = (
            sample is not None
            and sample.high_v - sample.low_v <= 0.1 + 1e-9
            and not (
                any(r.value > 1 for r in self.window.samples[BATTERY])
                and any(r.value < -1 for r in self.window.samples[BATTERY])
            )
            and all(
                r.value > _STANDBY_W and abs(r.value - intake) <= 5
                for r in self.window.samples[AC]
            )
        )
        clean = stable and basis != "unconfirmed"
        if self.learning.update(
            at, sample if clean else None, self.owner.raw_config, support, gate.monitor
        ):
            self.owner._save_persistent_state()
        return_basis = basis
        reference = None
        if grid_seconds >= _WINDOW:
            basis = "grid_import"
        else:
            ac_w = self.readings[AC].value
            reference = min(native - residual, ac_w * support.psu48_eta)
            lower_ac = 0.0
            if basis == "unconfirmed":
                match = self.learning.match(sample, ac_w, support)
                if match is None:
                    self.reason = "grid_margin"
                    return None
                basis = "reference"
                reference = min(reference, match.delivery_w)
                horizon = min(horizon, match.valid_until)
                lower_ac = match.low_ac_w
                self.detail.update(
                    reference_soc=match.soc,
                    reference_low_v=match.low_v,
                    reference_high_v=match.high_v,
                    reference_max_ac_w=match.high_ac_w,
                )
            if horizon <= at or reference <= 0 or min(ac_w, intake) <= _STANDBY_W:
                self.reason = "power_budget"
                return None
            residual = native - reference
            self.detail.update(
                missing_w=round(residual - draw, 2),
                reference_w=round(reference, 2),
                # Match the publication check's tolerance for meter noise.
                reference_min_ac_w=max(
                    lower_ac, (reference - 0.25) / support.psu48_eta
                ),
            )
        # A stable pre-charge observation can cover one small energy
        # excursion. Never persist twilight or mixed-PV periods as training.
        recovery = None
        if stable and sample is not None and sample.valid():
            recovery = self._return_sample(
                sample,
                support,
                native - residual,
                return_basis,
                topology,
                at,
                grid_seconds,
            )
        self.detail.update(
            basis=basis, charge_w=round(self.window.charge_w, 2), valid_until=horizon
        )
        return SupplyEstimate(
            at,
            span,
            horizon,
            residual,
            self.start_at,
            self.readings[_GRID_POWER].value,
            self.readings[_GRID_SETPOINT].value,
            kind="estimate" if reference is None else "reference",
            reference_w=reference,
            return_evidence=recovery,
            support_bands=self.learning.bands(
                at, gate.learner, gate.monitor, support, topology.threshold_v
            ),
        )

    def _return_sample(
        self,
        sample: OnWindow,
        support: SupportParams,
        power: float,
        source: str,
        topology: _Topology,
        now: float,
        grid_seconds: float,
    ) -> OutlookReturnEvidence | None:
        """Bound the return by the weakest measurement, never relay state."""
        minimum = min(r.value for r in self.window.samples[AC])
        power = min(power, minimum * support.psu48_eta)
        oldest = sample.oldest
        if source == "unconfirmed":
            match = self.learning.match(sample, self.readings[AC].value, support)
            if match is not None:
                source = "reference"
                power = min(power, match.delivery_w)
                oldest = min(oldest, match.valid_until - _HISTORY_SECONDS)
                self.detail.update(
                    reference_low_v=match.low_v,
                    reference_high_v=match.high_v,
                    reference_min_ac_w=max(
                        self.detail.get("reference_min_ac_w", 0), match.low_ac_w
                    ),
                    reference_max_ac_w=match.high_ac_w,
                )
            elif (
                topology.site is not None
                and self.pv_entity is None
                and grid_seconds >= _WINDOW
                and power >= support.native48_base_w
                and _below_twilight(topology.site, sample.start, now)
            ):
                source = "twilight"
            else:
                return None
        if power <= 0 or sample.high_v > topology.threshold_v:
            return None
        self.detail["return_candidate"] = source
        return OutlookReturnEvidence(sample.soc, sample.high_v, power, oldest)

    def publish(
        self,
        inputs: PlanInputs,
        result: PlanResult,
        support: SupportParams,
        now: datetime,
    ) -> dict[str, Any] | None:
        if self.topology is None:
            return None
        current = self.capture(inputs, support, now)
        captured = inputs.supply_estimate
        trajectory = result.estimated_trajectory
        data = {
            "status": "unavailable",
            "reason": self.reason,
            **self._diagnostic(),
            "plan_start": inputs.slots[0].start.timestamp(),
            "interruptions": [event.copy() for event in self.events],
            "native_w": support.native48_base_w,
            **self.detail,
        }
        if current is None:
            return data
        if (
            captured is None
            or current.episode_start != captured.episode_start
            or current.kind != captured.kind
            or current.valid_until < captured.valid_until
            or self.last_stop_at is not None
            and self.last_stop_at > captured.captured_at
            or current.support_bands != captured.support_bands
            or current.power_w > captured.power_w + 0.25
            or result.estimate_until is not None
            and now.timestamp() >= result.estimate_until
        ):
            return {**data, "reason": "changed"}
        if trajectory is None:
            return {**data, "reason": result.estimate_stop}
        if getattr(trajectory, "return_support_used", False):
            observed = captured.return_evidence
            live = current.return_evidence
            if (
                observed is None
                or live is None
                or live.oldest < observed.oldest
                or abs(live.voltage_v - observed.voltage_v) > 0.1 + 1e-9
                or _bucket(observed.soc_percent) != _bucket(live.soc_percent)
                or live.delivery_w + 0.25 < observed.delivery_w
            ):
                return {**data, "reason": "changed"}
            data.update(
                return_basis=data["return_candidate"],
                return_limit_w=round(observed.delivery_w, 2),
                return_voltage_v=observed.voltage_v,
                return_valid_until=min(
                    captured.valid_until, observed.oldest + _HISTORY_SECONDS
                ),
                reference_soc=_bucket(observed.soc_percent),
                reference_min_ac_w=max(
                    data.get("reference_min_ac_w", 0),
                    (observed.delivery_w - 0.25) / support.psu48_eta,
                ),
            )
            data.setdefault("reference_low_v", observed.voltage_v - 0.1 - 1e-9)
            data.setdefault(
                "reference_high_v",
                min(self.topology.threshold_v, observed.voltage_v + 0.1 + 1e-9),
            )
        return {
            **data,
            "status": "estimated",
            "reason": result.estimate_stop,
            "end_at": result.estimate_until,
            "end_soc": result.estimate_end_soc,
            "residual_w": round(captured.power_w, 2),
            "min_soc": round(trajectory.min_soc_percent, 1),
            "soc": [
                round(inputs.start_soc_percent, 1),
                *(round(f.soc_end_percent, 1) for f in trajectory.flows),
            ],
        }
