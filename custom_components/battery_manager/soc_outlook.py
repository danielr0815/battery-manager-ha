"""Conditional forecast continuation of measured battery residual demand."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from datetime import date, datetime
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
from .core.model import PlanInputs, PlanResult, SupplyEstimate, SupportParams
from .core.psu_expectation import GRID_IMPORT_MARGIN_W, MIN_OBSERVED_SECONDS
from .net_discharge import (
    _GRID_POWER,
    _GRID_SETPOINT,
    _GRID_SETPOINT_MAX_AGE,
    NetDischargeCapture,
    _GridTopology,
    _Reading,
    _reading,
    _Topology,
)
from .outlook_learning import _MAX_CHARGE_W, OnWindow, OutlookLearning, _bucket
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

    def average(self, end: float) -> tuple[float, float, float]:
        start = end - _WINDOW
        draw = intake = excess = charge = 0.0
        for key, values in self.samples.items():
            while len(values) > 1 and values[1].at <= start:
                values.popleft()
            for left, right in zip(values, list(values)[1:], strict=False):
                seconds = max(0.0, min(end, right.at) - max(start, left.at))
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
        self.scores = OutlookScores(owner.raw_config)
        self.learning = OutlookLearning()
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

    def _deadline(self) -> float:
        return min(
            value.at + (_GRID_SETPOINT_MAX_AGE if key == _GRID_SETPOINT else _MAX_AGE)
            for key, value in self.readings.items()
        )

    @callback
    def _expire(self, now: datetime) -> None:
        self._cancel_expiry = None
        if self.start_at is None:
            return
        at = now.timestamp()
        if at > self._deadline():
            if at - self.readings[BATTERY].at > _MAX_AGE:
                self.scores.gap()
            self.reset("telemetry", at)
            return
        # A channel may have refreshed since arming. Recheck the earliest
        # deadline instead of allocating a new timer per power publication.
        self._cancel_expiry = async_call_later(
            self.owner.hass, self._deadline() - at + 0.001, self._expire
        )

    def reset(self, reason: str, at: float) -> None:
        if self._cancel_expiry is not None:
            self._cancel_expiry()
            self._cancel_expiry = None
        if self.start_at is not None:
            self.last_stop, self.last_stop_at = reason, at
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
                    "last_stop": reason,
                    "last_stop_at": at,
                }
                self.owner.async_update_listeners()
        self.start_at = None
        self.generation = None
        self.readings.clear()
        self.window = ResidualWindow()
        self.reason = reason
        self.detail = {}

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
        if self.topology == topology and self.channels == channels:
            return
        self.stop()
        self.topology = topology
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
        if self.learning.invalidate(
            soc.value if soc and 0 <= at - soc.at <= _MAX_AGE else None
        ):
            self.owner._save_persistent_state()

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
        prev = self.readings.get(key)
        limit = _GRID_SETPOINT_MAX_AGE if key == _GRID_SETPOINT else _MAX_AGE
        if (
            reading is None
            or self.readings
            and at > self._deadline()
            or at < max(generation)
            or (
                prev
                and (
                    not 0 <= at - prev.at <= limit
                    or (key in (GRID, _GRID_SETPOINT) or at == prev.at)
                    and prev.value != reading.value
                )
            )
            or self.generation is not None
            and self.generation != generation
        ):
            self.reset("telemetry", at)
            return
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
        if len(self.readings) != len(self.channels):
            return
        if (
            self.readings[_GRID_POWER].value
            <= max(0, self.readings[_GRID_SETPOINT].value) + GRID_IMPORT_MARGIN_W
        ):
            self.reset("grid_margin", at)
            return
        if self.start_at is None:
            self.start_at = max(v.at for v in self.readings.values())
            self._expire(dt_util.utcnow())
        # Bound buffers even while regular planning is suspended.
        if key in (AC, BATTERY):
            values = self.window.samples[key]
            while (
                len(values) > 1 and values[1].at < at - _WINDOW - _GRID_SETPOINT_MAX_AGE
            ):
                values.popleft()

    def capture(
        self, inputs: PlanInputs, support: SupportParams, now: datetime
    ) -> SupplyEstimate | None:
        topology = self.topology
        at = now.timestamp()
        self.detail = {}
        if topology is None or self.start_at is None:
            return None
        for entity, key in self.channels.items():
            state = self.owner.hass.states.get(entity)
            current = self.readings[key]
            limit = _GRID_SETPOINT_MAX_AGE if key == _GRID_SETPOINT else _MAX_AGE
            if (
                state is None
                or not 0 <= at - current.at <= limit
                or _reading(key, state, state.last_reported.timestamp()) != current
            ):
                self.reset("telemetry", at)
                return None
        gate = self.owner.voltage_gate
        if (
            self.generation != actor_generation(self.owner, topology.actors)
            or not gate.coordinate_matches(inputs.soc_coordinate)
            or gate.monitor.phase != "tracking"
            or gate.forecast_soc(now) != inputs.start_soc_percent
        ):
            self.reset("coordinate_changed", at)
            return None
        end = min(r.at for r in self.readings.values())
        span = max(0.0, end - self.start_at)
        self.detail = {
            "observed_seconds": round(span, 1),
            "remaining_seconds": round(max(0, _WINDOW - span), 1),
        }
        self.reason = "warming"
        if span < _WINDOW:
            return None
        if self.window.pulse is not None:
            self.reason = "pulse"
            return None
        draw, intake, excess = self.window.average(end)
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
        if self.learning.update(
            at,
            self.window.learned_window(end, draw, intake),
            self.owner.raw_config,
            support,
            gate.monitor,
        ):
            self.owner._save_persistent_state()
        return SupplyEstimate(
            at,
            span,
            horizon,
            residual,
            self.start_at,
            self.readings[_GRID_POWER].value,
            self.readings[_GRID_SETPOINT].value,
            support_bands=self.learning.bands(
                at, gate.learner, gate.monitor, support, topology.threshold_v
            ),
        )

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
            "last_stop": self.last_stop,
            "last_stop_at": self.last_stop_at,
            "native_w": support.native48_base_w,
            **self.detail,
        }
        if current is None:
            return data
        if (
            captured is None
            or current.episode_start != captured.episode_start
            or current.support_bands != captured.support_bands
            or current.power_w > captured.power_w + 0.25
            or result.estimate_until is not None
            and now.timestamp() >= result.estimate_until
        ):
            return {**data, "reason": "changed"}
        if trajectory is None:
            return {**data, "reason": result.estimate_stop}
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
