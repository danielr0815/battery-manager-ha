"""Conditional forecast continuation of measured battery residual demand."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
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
    CONF_DCDC_SWITCH,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    DEFAULT_CONFIG,
)
from .const import (
    CONF_FEEDIN_BATTERY_POWER_ENTITY as BATTERY,
)
from .const import (
    CONF_RESERVE_GRID_ENTITY as GRID,
)
from .const import (
    CONF_SUPPORT_DC48_POWER_ENTITY as AC,
)
from .core.model import (
    OutlookBridge,
    OutlookReturnEvidence,
    PlanInputs,
    PlanResult,
    SocCoordinateSnapshot,
    SupplyEstimate,
    SupportParams,
)
from .core.psu_expectation import GRID_IMPORT_MARGIN_W, MIN_OBSERVED_SECONDS
from .core.psu_supply import (
    OUTLOOK_BRIDGE_SECONDS,
    PROVISIONAL_OBSERVED_SECONDS,
    bridge_soc_matches,
    outlook_saturated,
)
from .net_discharge import (
    _GRID_POWER,
    _GRID_SETPOINT,
    _GRID_SETPOINT_MAX_AGE,
    _MAX_GRID_PULSE_W,
    _NIGHT_DEPRESSION,
    _PV_POWER,
    _ZERO_NOISE_W,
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
from .rail_feedback import RAIL_FEEDBACK_KEYS, valid_binding
from .support_meter import compatible_meter

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

# Measurement qualification limits. These do not modify the strict supply monitor.
_WINDOW = MIN_OBSERVED_SECONDS
_MAX_EXCESS_WH = 0.25
_MAX_PULSE_SECONDS = 30
# Display only. Allow one meter count above the ordinary residual threshold
# only with a separate, complete battery-net proof and continuous grid import.
_LOW_DRAW_W = _MAX_GRID_PULSE_W + _ZERO_NOISE_W
_LOW_DRAW_PEAK_W = _LOW_DRAW_W + _MAX_GRID_PULSE_W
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
# Only an already qualified display observation may cross these boundaries.
# Two nominal publication intervals plus delivery jitter, at most 10% missing.
_AC_GRACE = 65
_AC_MISSING_SECONDS = 180
_GRID_DIP_W = 10
_GRID_DEFICIT_WH = 0.05


class _Excursions:
    """Rolling duration and Wh of positive excursions with no cancellation."""

    def __init__(self, budget_wh: float) -> None:
        self.budget_wh = budget_wh
        self.closed: deque[tuple[float, float, float]] = deque()
        self.active: _Reading | None = None
        self.last_end: float | None = None

    def affects(self, end: float) -> bool:
        # A time budget may already be clear while a slower channel still
        # closes a window containing the disturbance. Never train on it.
        return self.active is not None or (
            self.last_end is not None and self.last_end > end - _WINDOW
        )

    def totals(self, at: float) -> tuple[float, float]:
        cutoff = at - _WINDOW
        while self.closed and self.closed[0][1] <= cutoff:
            self.closed.popleft()
        seconds = energy = 0.0
        for start, end, watts in self.closed:
            duration = end - max(start, cutoff)
            seconds += duration
            energy += duration * watts
        if self.active:
            duration = at - self.active.at
            seconds += duration
            energy += duration * self.active.value
        return seconds, energy / 3600

    def update(self, at: float, watts: float | None) -> None:
        if self.active and self.active.value == watts:
            return
        if self.active and at > self.active.at:
            self.closed.append((self.active.at, at, self.active.value))
            self.last_end = at
        self.active = _Reading(at, watts) if watts is not None else None

    def deadline(self, at: float) -> float:
        seconds, wh = self.totals(at)
        if len(self.closed) >= _MAX_SAMPLES:
            return at - 1
        if self.active is None:
            return float("inf")
        # A previous interval may age out before the timer fires. Recompute
        # on expiry, rather than extending a budget on every new sample.
        left = _MAX_PULSE_SECONDS - seconds
        if self.active.value > 0:
            left = min(left, (self.budget_wh - wh) * 3600 / self.active.value)
        return at + left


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
        self.high_pulse: float | None = None
        self.sustained_at: float | None = None
        self.low_draw_excess_wh = 0.0
        self.charge_w = 0.0
        # Probe retention is independent of the current episode. If a probe
        # overflows, the live outlook can still qualify without learning.
        self.probes: dict[str, deque[_Reading]] = {
            key: deque(maxlen=_MAX_SAMPLES) for key in (VOLTAGE, CONF_SOC_ENTITY)
        }

    def learned_window(
        self, end: float, draw: float, intake: float, duration: float = _WINDOW
    ) -> OnWindow | None:
        start = end - duration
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
            if (
                self.high_pulse is not None
                and reading.at - self.high_pulse > _MAX_PULSE_SECONDS
            ):
                return "sustained_draw"
            if reading.value < -_LOW_DRAW_W:
                if self.high_pulse is None:
                    self.high_pulse = reading.at
            else:
                self.high_pulse = None
            if self.pulse is not None and reading.at - self.pulse > _MAX_PULSE_SECONDS:
                # Preserve the measurements, not the ordinary qualification.
                # The last affected interval must leave the entire rolling
                # window before a regular observation can train a reference.
                self.sustained_at = reading.at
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
        self,
        end: float,
        gaps: tuple[tuple[float, float], ...] = (),
        duration: float = _WINDOW,
    ) -> tuple[float, float, float]:
        # Never carry readings across the missing part of the window.
        start = end - duration
        for left_at, right_at in reversed(gaps):
            if right_at > start:
                start -= right_at - left_at
        for values in self.samples.values():
            while len(values) > 1 and values[1].at <= start:
                values.popleft()
        draw, intake, excess, charge, low_draw_excess = self.integrals(start, end, gaps)
        self.charge_w = charge / duration
        self.low_draw_excess_wh = low_draw_excess / 3600
        return draw / duration, intake / duration, excess / 3600

    def integrals(
        self, start: float, end: float, gaps: tuple[tuple[float, float], ...] = ()
    ) -> tuple[float, float, float, float, float]:
        """Read watt-seconds without advancing either meter's retained window."""
        draw = intake = excess = charge = low_draw_excess = 0.0
        for key, values in self.samples.items():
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
                    low_draw_excess += max(0.0, -left.value - _LOW_DRAW_W) * seconds
        return draw, intake, excess, charge, low_draw_excess


@dataclass
class _Transfer:
    """One forecasted PV interval, local to this running observation session."""

    source: SupplyEstimate
    coordinate: SocCoordinateSnapshot | None
    energy: OutlookBridge
    samples: dict[str, _Reading]
    capacity: float
    charge_eta: float
    discharge_eta: float
    max_soc: float
    returned: bool = False
    disconnected: bool = False
    drain_start: float | None = None
    drain_end: float | None = None

    def observe(self, key: str, reading: _Reading) -> bool:
        previous = self.samples[key]
        if (
            reading.at < previous.at
            or reading.at == previous.at
            and reading != previous
        ):
            return False
        self.samples[key] = reading
        maximum_wh = self.max_soc / 100 * self.capacity
        if key == CONF_SOC_ENTITY:
            return not outlook_saturated(
                reading.value / 100 * self.capacity, maximum_wh
            ) and bridge_soc_matches(self.energy, reading.value, self.capacity)
        if key != BATTERY:
            return True
        b = self.energy
        # Integrate the previous report only up to the next actual report.
        hours = (reading.at - max(b.began_at, previous.at)) / 3600
        if hours <= 0:
            return True
        watts = previous.value
        delta = (
            watts * hours * (self.charge_eta if watts > 0 else 1 / self.discharge_eta)
        )
        stored = b.stored_wh + max(0.0, delta)
        if b.stored_wh and not b.charging and watts > 1:
            return False
        # Samples during discharge of a measured solar gain belong to
        # the elevated voltage phase, even when the BMS still rounds to
        # the same percentage. End this interval at the energy crossing.
        if (
            self.drain_start is not None
            and self.drain_end is None
            and delta < 0
            and b.remaining_wh + delta <= 0
        ):
            self.drain_end = (
                previous.at + 3600 * b.remaining_wh * self.discharge_eta / (-watts)
            )
        self.energy = replace(
            b,
            stored_wh=stored,
            remaining_wh=max(0.0, b.remaining_wh + delta),
            charging=watts > 1 or (b.charging and watts >= -1),
            delta_wh=b.delta_wh + delta,
        )
        if (
            self.drain_start is None
            and self.energy.remaining_wh > 0
            and reading.value < -1
        ):
            self.drain_start = reading.at
        # A rounded SOC can legitimately advance while the gain is stored.
        # Compare actual SOC on its own reports, which can arrive later.
        soc = b.start_soc_percent + 100 * self.energy.delta_wh / self.capacity
        energy_wh = b.start_soc_percent / 100 * self.capacity + self.energy.delta_wh
        return not outlook_saturated(energy_wh, maximum_wh) and _bucket(soc) >= _bucket(
            b.start_soc_percent
        )

    def deadline(self) -> float:
        return min(
            (self.energy.drain_started_at or self.energy.began_at)
            + OUTLOOK_BRIDGE_SECONDS,
            self.source.valid_until,
            *(v.at + _age_limit(k) for k, v in self.samples.items()),
        )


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
        self.grid_dips = _Excursions(_GRID_DEFICIT_WH)
        self.charge_pulses = _Excursions(_MAX_EXCESS_WH)
        self.confirmed_w: float | None = None
        self._grid_continuation: SupplyEstimate | None = None
        self._pending_draw_end: tuple[dict[str, Any], float] | None = None
        self.confirmed_min_ac_w = 0.0
        self.ac_frame: dict[str, _Reading] = {}
        self.draw_since_ac = False
        self.late_ac = False
        self.charge_frame: dict[str, _Reading] = {}
        self.pending_frame: dict[str, _Reading] = {}
        self.last_channel: str | None = None
        self.last_issue: str | None = None
        self.last_budget: dict[str, Any] | None = None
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
        self.transfer: _Transfer | None = None
        self._cancel_transfer: Callable[[], None] | None = None

    def _forget(self) -> None:
        self.transfer = None
        if self._cancel_transfer is not None:
            self._cancel_transfer()
            self._cancel_transfer = None

    @callback
    def _check_transfer(self, now: datetime) -> None:
        self._cancel_transfer = None
        if self.transfer is None:
            return
        left = self.transfer.deadline() - now.timestamp()
        if left < 0:
            self._forget()
            self._withdraw("telemetry", now.timestamp())
        else:
            self._cancel_transfer = async_call_later(
                self.owner.hass, left + 0.001, self._check_transfer
            )

    def _arm_transfer(
        self, start: float, source: SupplyEstimate, inputs: PlanInputs, now: datetime
    ) -> None:
        self._forget()
        if not 0 <= start - now.timestamp() <= 3600:
            return
        cfg = self.owner.raw_config
        self.transfer = _Transfer(
            source,
            inputs.soc_coordinate,
            OutlookBridge(start, 0, 0, False, 0, inputs.start_soc_percent),
            dict(self.readings),
            float(cfg["battery_capacity_wh"]),
            float(
                cfg.get(
                    "battery_charge_efficiency",
                    DEFAULT_CONFIG["battery_charge_efficiency"],
                )
            ),
            float(
                cfg.get(
                    "battery_discharge_efficiency",
                    DEFAULT_CONFIG["battery_discharge_efficiency"],
                )
            ),
            float(
                cfg.get(
                    "battery_max_soc_percent", DEFAULT_CONFIG["battery_max_soc_percent"]
                )
            ),
        )
        self._check_transfer(now)

    def _transfer_estimate(
        self,
        inputs: PlanInputs,
        support: SupportParams,
        now: datetime,
        transfer: _Transfer,
    ) -> SupplyEstimate | None:
        at = now.timestamp()
        gate = self.owner.voltage_gate
        source = transfer.source
        proof = source.return_evidence
        assert proof is not None and self.topology is not None
        cfg = self.owner.raw_config
        readings = transfer.samples
        # Only the rail pair and the 48 V relay may have changed. Retain
        # all inverter and physical feedback checks of the original path.
        expected = {}
        for role, on in (
            (CONF_SUPPORT_DC24_SWITCH, support.dc24_active),
            (CONF_DCDC_SWITCH, not support.dc24_active),
            (CONF_SUPPORT_DC48_SWITCH, support.dc48_active),
        ):
            expected[cfg[role].lower()] = "on" if on else "off"
            feedback = cfg.get(RAIL_FEEDBACK_KEYS.get(role, ""))
            if feedback not in (None, "") and not valid_binding(feedback):
                return None
            if feedback:
                expected[feedback.lower()] = expected[cfg[role].lower()]
        actors = tuple(
            (entity, expected.get(entity, value))
            for entity, value in self.topology.actors
        )
        if (
            at > transfer.deadline()
            or not gate.coordinate_matches(transfer.coordinate)
            or not gate.coordinate_matches(inputs.soc_coordinate)
            or gate.forecast_soc(now) != inputs.start_soc_percent
            or actor_generation(self.owner, actors) is None
            or any(self.owner.support_handed_over(key) for key in ("dc24", "dc48"))
            or transfer.capacity != cfg["battery_capacity_wh"]
            or not bridge_soc_matches(
                transfer.energy, inputs.start_soc_percent, transfer.capacity
            )
            or transfer.energy.drain_started_at is not None
            and not support.dc24_active
        ):
            return None
        for entity, key in self.channels.items():
            if key == _PV_POWER:
                continue
            state = self.owner.hass.states.get(entity)
            if (
                not state
                or _reading(key, state, state.last_reported.timestamp())
                != readings[key]
            ):
                return None
        energy = transfer.energy
        ac = readings[AC].value
        if transfer.returned and not (support.dc24_active and support.dc48_active):
            return None
        if (
            support.dc48_active
            and energy.remaining_wh <= 1e-6
            and readings[BATTERY].value <= 1
            and (
                readings[VOLTAGE].value > self.topology.threshold_v
                or ac * support.psu48_eta + 0.25 < proof.delivery_w
                or readings[BATTERY].value < -4
            )
        ):
            return None
        if (
            support.dc48_active
            and support.dc24_active
            and energy.stored_wh > 0
            and energy.remaining_wh <= 1e-6
            and readings[BATTERY].value <= 1
        ):
            transfer.returned = True
        end = inputs.slots[-1]
        until = min(
            source.valid_until,
            proof.oldest + _HISTORY_SECONDS,
            end.start.timestamp() + end.duration * 3600,
        )
        if until <= at:
            return None
        # A new observation during OFF can veto the earlier return.
        # Keep the older constraints until their own expiry, too.
        bands = self.learning.bands(
            at,
            gate.learner,
            gate.monitor,
            support,
            self.topology.threshold_v,
            gain_discharge=(transfer.drain_start, transfer.drain_end or at + 1e-6)
            if transfer.drain_start is not None
            else None,
        )
        self.detail = dict(
            basis="reference",
            return_candidate="reference",
            ac_w=ac,
            observed_seconds=source.observed_seconds,
            provisional=source.provisional,
            transition_start=energy.began_at,
            transition_delta_wh=round(energy.delta_wh, 3),
            valid_until=until,
        )
        self.reason = "ready"
        return replace(
            source,
            captured_at=at,
            valid_until=until,
            kind="reference",
            reference_w=proof.delivery_w,
            power_w=max(source.power_w, support.native48_base_w - proof.delivery_w),
            bridge=energy,
            support_bands=tuple(dict.fromkeys(source.support_bands + bands)),
            grid_import_w=readings[_GRID_POWER].value,
            grid_setpoint_w=readings[_GRID_SETPOINT].value,
        )

    def _age(self, key: str) -> float:
        if key == AC and self.late_ac:
            missing = sum(b - a for a, b, _ in self.gaps)
            return min(_AC_GRACE, _AC_MISSING_SECONDS - missing)
        return _age_limit(key)

    def _oldest(self) -> str:
        return min(self.readings, key=lambda k: self.readings[k].at + self._age(k))

    def _uncertainty(self, at: float, end: float | None = None) -> dict[str, Any]:
        if end is None:
            end = min(r.at for r in self.readings.values())
        seconds, wh = self.grid_dips.totals(at)
        pulses, charge = self.charge_pulses.totals(at)
        reason = None
        if self.late_ac or any(duration == 0 for _, _, duration in self.gaps):
            reason = "ac_gap"
        elif self.charge_pulses.affects(end):
            reason = "charge_pulse"
        elif self.grid_dips.affects(end):
            reason = "grid_dip"
        return dict(
            uncertain=reason is not None,
            uncertainty_reason=reason,
            grid_dip_seconds=round(seconds, 3),
            grid_deficit_wh=round(wh, 6),
            charge_pulse_seconds=round(pulses, 3),
            charge_pulse_wh=round(charge, 6),
            ac_age_seconds=round(at - self.readings[AC].at, 3),
        )

    def _mark_uncertain(self, at: float) -> None:
        published = (getattr(self.owner, "data", None) or {}).get("soc_outlook")
        if published and published.get("status") == "estimated":
            if self.readings[AC].value < published.get(
                "reference_min_ac_w", self.confirmed_min_ac_w
            ):
                self._withdraw("ac_change", at)
                return
            detail = self._uncertainty(at)
            if published.get("uncertainty_reason") != detail["uncertainty_reason"]:
                published.update(detail)
                self.owner.async_update_listeners()

    def _lose_margin(self, at: float) -> None:
        if self.late_ac or self.charge_frame:
            self.reset("grid_margin", at)
            return
        published = (getattr(self.owner, "data", None) or {}).get("soc_outlook") or {}
        if published.get("status") == "estimated" and (
            published.get("basis", "grid_import") == "grid_import"
            or published.get("provisional")
        ):
            self._withdraw("grid_margin", at)
        self.confirmed_w = None
        self._grid_continuation = None
        self.grid_dips = _Excursions(_GRID_DEFICIT_WH)

    def _comparable(self, frame: dict[str, _Reading]) -> bool:
        return all(
            abs(self.readings[k].value - frame[k].value) <= tolerance + 1e-9
            for k, tolerance in ((VOLTAGE, 0.04), (CONF_SOC_ENTITY, 0), (AC, 5))
            if k in frame
        )

    def _track_drain(self, transfer: _Transfer, topology: _Topology) -> bool:
        """Allow one bounded discharge after the 24 V rail has returned."""
        energy = transfer.energy
        if transfer.drain_start is None or energy.charging:
            return True
        # A 48 V relay held off by voltage hysteresis cannot contribute.
        # All other actors, including physical rail feedback, must agree.
        relay = self.owner.raw_config[CONF_SUPPORT_DC48_SWITCH].lower()
        actors = tuple(pair for pair in topology.actors if pair[0] != relay)
        if actor_generation(self.owner, actors) is None:
            return energy.drain_started_at is None
        if energy.drain_started_at is None and energy.remaining_wh > 0:
            transfer.energy = replace(energy, drain_started_at=transfer.drain_start)
        return True

    def _deadline(self, at: float) -> float:
        key = self._oldest()
        deadline = min(
            self.readings[key].at + self._age(key),
            self.grid_dips.deadline(at),
            self.charge_pulses.deadline(at),
        )
        if self.pv is not None:
            deadline = min(deadline, self.pv.at + _MAX_AGE)
        if self.paused is not None:
            deadline = min(deadline, self.paused + _GAP_LIMIT)
        if self.window.high_pulse is not None:
            deadline = min(deadline, self.window.high_pulse + _MAX_PULSE_SECONDS)
        return deadline

    def _expired(self, at: float) -> bool:
        if not self.readings or at <= self._deadline(at):
            return False
        if (
            self.window.high_pulse is not None
            and at - self.window.high_pulse > _MAX_PULSE_SECONDS
        ):
            self._contradiction(at)
            self.reset("sustained_draw", at)
            return True
        if at > self.charge_pulses.deadline(at):
            self.reset("charging", at)
            return True
        if at > self.grid_dips.deadline(at):
            self._lose_margin(at)
            if not self.readings:
                return True
            if at <= self._deadline(at):
                return False
        key = self._oldest()
        if BATTERY in self.readings and at - self.readings[BATTERY].at > _MAX_AGE:
            self.scores.gap()
        if (
            key == AC
            and not self.late_ac
            and at - self.readings[key].at > _MAX_AGE
            and self.confirmed_w is not None
            and self.ac_frame
            and self.paused is None
            and self.window.pulse is None
            and not self.draw_since_ac
            and not self.charge_frame
            and self._comparable(self.ac_frame)
        ):
            self.late_ac = True
            if at <= self._deadline(at):
                self._mark_uncertain(at)
                return False
            key = self._oldest()
        if at - self.readings[key].at > self._age(key):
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
                self.owner.hass, self._deadline(at) - at + 0.001, self._expire
            )

    def _reschedule(self) -> None:
        if self._cancel_expiry:
            self._cancel_expiry()
        self._expire(dt_util.utcnow())

    def reset(
        self, reason: str, at: float, key: str | None = None, issue: str | None = None
    ) -> None:
        self._pending_draw_end = None
        had_transfer = self.transfer is not None
        if reason in ("coordinate_changed", "unavailable"):
            self._forget()
        if self._cancel_expiry is not None:
            self._cancel_expiry()
            self._cancel_expiry = None
        if self.start_at is not None or (had_transfer and self.transfer is None):
            self._withdraw(reason, at, key, issue)
        self.grid_since = self.pv_free_since = self.paused = None
        self.pv = None
        self.before_gap.clear()
        self.gaps.clear()
        self.grid_dips = _Excursions(_GRID_DEFICIT_WH)
        self.charge_pulses = _Excursions(_MAX_EXCESS_WH)
        self.confirmed_w = None
        self._grid_continuation = None
        self.ac_frame.clear()
        self.draw_since_ac = False
        self.late_ac = False
        self.charge_frame.clear()
        self.pending_frame.clear()
        self.start_at = None
        self.generation = None
        self.readings.clear()
        self.window = ResidualWindow()
        self.reason = reason
        self.detail = {}

    def _diagnostic(self) -> dict[str, Any]:
        return {
            **({"last_budget": self.last_budget} if self.last_budget else {}),
            "last_stop": self.last_stop,
            "last_stop_at": self.last_stop_at,
            "last_channel": self.last_channel,
            "last_issue": self.last_issue,
            "age_seconds": self.age_seconds,
        }

    def _withdraw(
        self, reason: str, at: float, key: str | None = None, issue: str | None = None
    ) -> None:
        if self.transfer is not None:
            if at >= self.transfer.energy.began_at:
                return
            self._forget()
        self.last_stop, self.last_stop_at = reason, at
        self.last_budget = (
            {
                key: self.detail.get(key)
                for key in (
                    "rest_w",
                    "ac_w",
                    "excess_wh",
                    "low_draw_excess_wh",
                    "cap_w",
                    "modeled_dc_w",
                )
            }
            if reason == "power_budget" and "excess_wh" in self.detail
            else None
        )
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
                    **self.owner.dc24_stability.supply_diagnostics(
                        dt_util.utcnow().timestamp()
                    ),
                    **{
                        key: support[key]
                        for key in (
                            "forecast_mode",
                            "forecast_unserved_dc_wh",
                            "deficit_intervals",
                            "deficit_total_wh",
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
                if quality := getattr(self.owner, "quality", None):
                    quality.observe("fallback", published)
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
            or published.get("low_draw")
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
                and not self.late_ac
                and not self.charge_frame
                and not self.before_gap
                and (self.pv_entity is None or self.pv is not None)
                and self.readings[AC].value > _STANDBY_W
                and self.window.pulse is None
                and not self.draw_since_ac
            ):
                self._withdraw("telemetry", at, AC, "unavailable")
                self.confirmed_w = None
                self._grid_continuation = None
                self.grid_dips = _Excursions(_GRID_DEFICIT_WH)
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

    def _continuation(self, key: str, reading: _Reading) -> bool:
        """Check the live reports before reusing a qualified interval."""
        at = reading.at
        published = (getattr(self.owner, "data", None) or {}).get("soc_outlook") or {}
        # HA callbacks for the same reporting round may arrive in any
        # order. Check the first post-recovery values even if the ending
        # battery/AC reading arrived before the other channels.
        if self.pending_frame:
            if not self._comparable(self.pending_frame):
                self.reset("telemetry", at, key, "gap_change")
                return False
            self.pending_frame.pop(key, None)
        if self.late_ac:
            if not self._comparable(self.ac_frame):
                self.reset("telemetry", at, key, "gap_change")
                return False
            if key == AC:
                # Zero explicit downtime distinguishes a late publication
                # from an unavailable state. Exclude the entire interval.
                self.gaps.append((self.ac_frame[AC].at, at, 0.0))
                self.late_ac = False
                self._await_frame(self.ac_frame, at)
        if self.charge_frame and not self._comparable(self.charge_frame):
            self.reset("charging", at)
            return False
        if key == AC and reading.value <= _STANDBY_W:
            self._contradiction(at)
            self.reset("ac_change", at)
            return False
        if (
            key == AC
            and reading.value
            < published.get("reference_min_ac_w", self.confirmed_min_ac_w)
            and self._uncertainty(at)["uncertain"]
            and published.get("status") == "estimated"
        ):
            self._withdraw("ac_change", at)
        if key == BATTERY:
            if reading.value < -4 and self._uncertainty(at)["uncertain"]:
                self.reset("sustained_draw", at)
                return False
            if (
                reading.value < -4
                and self.confirmed_w is not None
                and -reading.value >= self.confirmed_w
                and published.get("status") == "estimated"
            ):
                # Full loss of the credited contribution is already visible
                # at the battery, even before the next AC meter report.
                self._withdraw("pulse", at)
            if reading.value > _MAX_CHARGE_W:
                if self.late_ac or self.window.pulse is not None:
                    self.reset("charging", at)
                    return False
                if not self.charge_frame:
                    self.charge_frame = self.readings.copy()
                    self._withdraw("charging", at)
                    self.reason = "charging"
                self.charge_pulses.update(at, reading.value)
                self._reschedule()
            elif self.charge_frame:
                self.charge_pulses.update(at, None)
                self._await_frame(self.charge_frame, at)
                self.charge_frame.clear()
        return bool(self.readings)

    def _await_frame(self, frame: dict[str, _Reading], at: float) -> None:
        self.pending_frame = {
            key: frame[key]
            for key in (VOLTAGE, CONF_SOC_ENTITY, AC)
            if self.readings[key].at < at
        }

    def _grid(self, at: float) -> None:
        margin = self.readings[_GRID_POWER].value - max(
            0, self.readings[_GRID_SETPOINT].value
        )
        if self.paused is not None or margin <= GRID_IMPORT_MARGIN_W:
            self.grid_since = None
            if (
                self.confirmed_w is not None
                and self.paused is None
                and self.window.pulse is None
                and margin >= GRID_IMPORT_MARGIN_W - _GRID_DIP_W
            ):
                deficit = GRID_IMPORT_MARGIN_W - margin
                if not self.grid_dips.active or self.grid_dips.active.value != deficit:
                    self.grid_dips.update(at, deficit)
                    self._mark_uncertain(at)
                    self._reschedule()
            else:
                self._lose_margin(at)
        elif self.grid_since is None:
            self.grid_dips.update(at, None)
            self.grid_since = at

    @callback
    def _check_draw_end(self) -> None:
        """Check the closed pulse after HA delivered the independent meter events."""
        if self._pending_draw_end is None:
            return
        published, end = self._pending_draw_end
        if (self.owner.data or {}).get("soc_outlook") is not published:
            self._pending_draw_end = None
            return
        now = dt_util.utcnow()
        net = self.owner.voltage_gate.net_discharge_diagnostic(now)
        if net.get("reason") == "net_publication_unconfirmed":
            return
        measured = net.get("net_discharge_w")
        if measured is not None and net.get("evidence_mode") is None:
            if net["observed_until"] < end:
                # Another channel still has to close the pulse interval.
                return
            self._pending_draw_end = None
            if measured <= _LOW_DRAW_W:
                # The strict mean spans the entire episode. A cluster of
                # short peaks can still exceed the separate half-hour budget.
                # Inspect the exact battery edge without trimming slower AC
                # or setpoint reports needed for the next plan capture.
                draw, _, excess, _, low_excess = self.window.integrals(
                    end - _WINDOW, end
                )
                if low_excess > _MAX_EXCESS_WH * 3600:
                    self.detail.update(
                        rest_w=round(draw / _WINDOW, 2),
                        excess_wh=round(excess / 3600, 3),
                        low_draw_excess_wh=round(low_excess / 3600, 3),
                    )
                    self._withdraw(
                        "power_budget", now.timestamp(), BATTERY, "draw_excess"
                    )
                return
        self._pending_draw_end = None
        self._withdraw("power_budget", now.timestamp(), BATTERY, "draw_unconfirmed")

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
        transfer = self.transfer
        if transfer is not None and key is None:
            # Expected relay edges may interrupt the original measurement.
            # An inverter command or unknown feedback is never a PV handover.
            state = event.data["new_state"]
            cfg = self.owner.raw_config
            inverter = tuple(
                (entity, value)
                for entity, value in topology.actors
                if entity
                in (
                    cfg.get(CONF_INVERTER_LIMIT_ENTITY),
                    cfg.get(CONF_INVERTER_BLOCK_SWITCH),
                )
            )
            off = (
                event.data["entity_id"] == cfg[CONF_SUPPORT_DC48_SWITCH].lower()
                and state is not None
                and state.state == "off"
            )
            if (
                at < transfer.energy.began_at
                or at > transfer.deadline()
                or transfer.returned
                or off
                and transfer.disconnected
                or state is None
                or state.state in ("unknown", "unavailable")
                or actor_generation(self.owner, inverter) is None
            ):
                self._forget()
                self._withdraw("topology_changed", at)
            elif off:
                transfer.disconnected = True
        if (
            transfer is not None
            and key in transfer.samples
            and (
                at > transfer.deadline()
                or reading is None
                or key == AC
                and not compatible_meter(event.data["new_state"].attributes)
                or not transfer.observe(key, reading)
                or transfer.returned
                and (
                    key == BATTERY
                    and reading.value < -4
                    or key == VOLTAGE
                    and reading.value > topology.threshold_v
                    or key == AC
                    and reading.value <= _STANDBY_W
                )
            )
        ):
            self._forget()
            self._withdraw("telemetry", at, key)
        if self.transfer is not None and not self._track_drain(self.transfer, topology):
            self._forget()
            self._withdraw("topology_changed", at)
        generation = actor_generation(self.owner, topology.actors)
        if (
            transfer is not None
            and self.transfer is transfer
            and generation is not None
            and transfer.energy.remaining_wh <= 1e-6
            and (transfer.energy.stored_wh or transfer.disconnected)
            and max(generation)
            <= min(transfer.samples[k].at for k in (AC, VOLTAGE, BATTERY))
            and transfer.samples[VOLTAGE].value <= topology.threshold_v
            and abs(transfer.samples[BATTERY].value) <= 1
            and transfer.samples[AC].value > _STANDBY_W
        ):
            # A brief supply failure can start and end between two plans.
            # From the first confirmed return, enforce live withdrawal.
            transfer.returned = True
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
        if self._pending_draw_end is not None:
            self.owner.hass.loop.call_soon(self._check_draw_end)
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
        if published.get("low_draw") and published.get("status") == "estimated":
            if (
                key == BATTERY
                and not -_LOW_DRAW_PEAK_W <= reading.value <= _ZERO_NOISE_W
            ):
                self._withdraw("power_budget", at, key, "draw_range")
            elif key == AC and (
                reading.value <= _STANDBY_W
                or not published["reference_min_ac_w"]
                <= reading.value
                <= published["reference_max_ac_w"]
            ):
                self._withdraw("ac_change", at, key)
            elif (
                key == BATTERY
                and self.window.high_pulse is not None
                and reading.value >= -_LOW_DRAW_W
            ):
                # The outlook may receive a report before the strict monitor.
                # Never consume or reset its independent proof mid-publication.
                self._pending_draw_end = (published, at)
                self.owner.hass.loop.call_soon(self._check_draw_end)
        if (
            published.get("provisional")
            and published.get("status") == "estimated"
            and key == BATTERY
            and reading.value < -4
        ):
            self._withdraw("pulse", at)
        if (
            (published.get("basis") == "reference" or published.get("return_basis"))
            and published.get("status") == "estimated"
            and "transition_start" not in published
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
        if self.confirmed_w is not None and not self._continuation(key, reading):
            return
        if key in self.window.probes:
            self.window.probes[key].append(reading)
        # A charging impulse is accounted for separately, never subtracted
        # from discharge. The signed battery score above still sees it.
        sample = _Reading(at, 0) if key == BATTERY and self.charge_frame else reading
        previous_sustained = self.window.sustained_at
        if key in (AC, BATTERY) and (reason := self.window.add(key, sample)):
            if reason == "sustained_draw":
                self._contradiction(at)
            self.reset(reason, at)
            return
        if (
            key == BATTERY
            and self.window.sustained_at == at
            and (previous_sustained is None or previous_sustained <= at - _WINDOW)
        ):
            self._contradiction(at)
            self.confirmed_w = None
            self._grid_continuation = None
            if not published.get("low_draw"):
                self._withdraw("sustained_draw", at)
        if len(self.readings) != len(self.channels) - int(self.pv_entity is not None):
            return
        if self.start_at is None:
            self.start_at = max(v.at for v in self.readings.values())
            self._expire(dt_util.utcnow())
            if not self.readings:
                return
        if key == AC or not self.ac_frame:
            self.ac_frame = self.readings.copy()
            self.draw_since_ac = self.readings[BATTERY].value < -4
        elif key == BATTERY and reading.value < -4:
            # A pulse entirely inside an unclosed AC interval would otherwise
            # disappear from the integration when that gap is excluded.
            self.draw_since_ac = True
        self._grid(at)
        if not self.readings:
            return
        end = min(v.at for v in self.readings.values())
        # A newer gap pushes the left edge back too. Expiring the first
        # gap after 1800 wall-clock seconds alone would lose valid history
        # and re-enter warm-up exactly half an hour after every outage.
        skipped = sum(b - a for a, b, _ in self.gaps)
        while self.gaps and self.gaps[0][0] <= end - _WINDOW - skipped:
            skipped -= self.gaps[0][1] - self.gaps[0][0]
            _, self.start_at, _ = self.gaps.popleft()
        if key in (AC, BATTERY):
            # A zero-PV proof may close up to one report later than the
            # other channels. Keep its left endpoint until capture.
            cutoff = end - _WINDOW - _MAX_AGE - skipped
            values = self.window.samples[key]
            while len(values) > 1 and values[1].at <= cutoff:
                values.popleft()

    def capture(
        self, inputs: PlanInputs, support: SupportParams, now: datetime
    ) -> SupplyEstimate | None:
        self._grid_continuation = None
        transfer = self.transfer
        if transfer is not None and now.timestamp() >= transfer.energy.began_at:
            # Once there is a new complete window, prefer it to the old
            # reference. Do not retain an expired transition until next plan.
            if (
                self.start_at is not None
                and self.start_at >= transfer.energy.began_at
                and self.readings
                and min(v.at for v in self.readings.values()) - self.start_at >= _WINDOW
            ):
                fresh = self._ordinary_capture(inputs, support, now)
                if fresh is not None:
                    self._forget()
                    return fresh
            result = self._transfer_estimate(inputs, support, now, transfer)
            if result is not None:
                return result
            self._forget()
            self._withdraw("changed", now.timestamp())
        return self._ordinary_capture(inputs, support, now)

    def _ordinary_capture(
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
            or self.charge_frame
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
            limit = self._age(key)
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
        if self.gaps and self.gaps[-1][2] == 0 and end < self.gaps[-1][1]:
            # The AC meter can recover before the next other report.
            # The last common endpoint is still the start of the gap.
            end = min(end, self.gaps[-1][0])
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
            "excluded_seconds": round(
                skipped + (at - self.readings[AC].at if self.late_ac else 0), 3
            ),
            "basis": "unconfirmed",
            **self._uncertainty(at, end),
        }
        self.reason = "warming"
        # Until the regular half hour closes, use the whole episode. A
        # rolling ten-minute window would evict the earlier learning data.
        provisional = span < _WINDOW
        duration = min(span, _WINDOW)
        if (
            span < PROVISIONAL_OBSERVED_SECONDS
            or provisional
            and (self.gaps or grid_seconds < span)
            or self.gaps
            and self.gaps[-1][2] > 0
            and self.gaps[-1][1] > end
            or self.before_gap
            or any(
                series[0].at > end - duration - skipped
                for series in self.window.samples.values()
            )
        ):
            return None
        sustained = (
            self.window.sustained_at is not None
            and self.window.sustained_at > end - duration
        )
        draw, intake, excess = self.window.average(
            end, tuple((a, b) for a, b, _ in self.gaps if b <= end), duration
        )
        # A series of short peaks can exceed the energy budget without a
        # sustained excursion. Select the applicable pulse limit only now.
        extended = sustained or excess > _MAX_EXCESS_WH
        if self.window.pulse is not None and (
            provisional or not extended or self.window.high_pulse is not None
        ):
            self.reason = "pulse"
            return None
        native = support.native48_base_w
        cap = support.psu48_max_power_w
        modeled_dc = intake * support.psu48_eta
        self.detail.update(
            rest_w=round(draw, 2),
            ac_w=round(intake, 2),
            excess_wh=round(excess, 3),
            low_draw_excess_wh=round(self.window.low_draw_excess_wh, 3),
            cap_w=cap,
            modeled_dc_w=round(modeled_dc, 3),
        )
        # The AC meter and modeled efficiency can slightly overstate
        # rated DC delivery. Only the plausibility check gets this band.
        if (
            not cap
            or draw >= native
            or modeled_dc > cap + max(1.0, min(3.0, 0.05 * cap))
        ):
            if not provisional:
                self.reset(
                    "power_budget",
                    at,
                    issue=(
                        "missing_cap"
                        if not cap
                        else "native_load"
                        if draw >= native
                        else "ac_limit"
                    ),
                )
            return None
        residual = max(draw, native - min(cap, modeled_dc))
        self.detail["missing_w"] = round(residual - draw, 2)
        last = inputs.slots[-1]
        horizon = last.start.timestamp() + last.duration * 3600
        if horizon <= at:
            self.reason = "changed"
            return None
        if extended:
            if provisional:
                return None
            return self._low_draw_capture(
                support, now, horizon, span, grid_seconds, draw, intake, residual
            )
        # Grid margin cannot establish that the PSU supplied the load
        # without assistance from solar generation.
        start = end - duration - skipped
        basis = "unconfirmed"
        if (
            not provisional
            and self.pv is not None
            and self.pv.at >= end
            and self.pv_free_since is not None
            and self.pv_free_since <= start
        ):
            basis = "measured_zero_pv"
        elif (
            not provisional
            and topology.site is not None
            and _certified_dark_until(topology.site, start, at) >= at
        ):
            basis = "darkness"
        sample = (
            self.window.learned_window(end, draw, intake, duration)
            if not self.gaps and not self.detail["uncertain"]
            else None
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
        if provisional and (
            not stable
            or sample is None
            or not sample.valid()
            or any(r.value < -4 for r in self.window.samples[BATTERY])
        ):
            return None
        # Startup may consult an existing reference, never teach itself.
        clean = not provisional and stable and basis != "unconfirmed"
        if self.learning.update(
            at, sample if clean else None, self.owner.raw_config, support, gate.monitor
        ):
            self.owner._save_persistent_state()
        return_basis = basis
        reference = None
        if self.confirmed_w is not None and self.detail["uncertain"]:
            # The core distinguishes current grid proof from a bounded
            # reference. Preserve the actual grid reading even during a dip.
            basis = "grid_import"
            reference = min(
                self.confirmed_w,
                native - residual,
                self.readings[AC].value * support.psu48_eta,
            )
            residual = native - reference
            self.detail.update(
                reference_w=round(reference, 2),
                missing_w=round(residual - draw, 2),
            )
        elif grid_seconds >= _WINDOW:
            basis = "grid_import"
            if not self.gaps and min(intake, self.readings[AC].value) > _STANDBY_W:
                self.confirmed_w = min(
                    native - residual, self.readings[AC].value * support.psu48_eta
                )
                self.confirmed_min_ac_w = (native - residual - 0.25) / support.psu48_eta
        else:
            ac_w = self.readings[AC].value
            reference = min(native - residual, ac_w * support.psu48_eta)
            lower_ac = 0.0
            if basis == "unconfirmed":
                match = self.learning.match(sample, ac_w, support)
                if match is None:
                    if not provisional:
                        self.reason = "grid_margin"
                    return None
                basis = "reference"
                reference = min(reference, match.delivery_w)
                if provisional:
                    # Check every intake report against the same reference
                    # that must remain valid after publication.
                    for reading in self.window.samples[AC]:
                        if not match.low_ac_w <= reading.value <= match.high_ac_w:
                            return None
                        reference = min(reference, reading.value * support.psu48_eta)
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
        # A stable pre-charge observation can cover one continuous energy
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
        if provisional and recovery is None:
            return None
        self.reason = "ready"
        self.detail.update(
            basis=basis,
            charge_w=round(self.window.charge_w, 2),
            valid_until=horizon,
            provisional=provisional,
        )
        estimate = SupplyEstimate(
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
            provisional=provisional,
            support_bands=self.learning.bands(
                at, gate.learner, gate.monitor, support, topology.threshold_v
            ),
        )
        if basis == "grid_import" and reference is not None:
            self._grid_continuation = estimate
        return estimate

    def _low_draw_capture(
        self,
        support: SupportParams,
        now: datetime,
        horizon: float,
        span: float,
        grid_seconds: float,
        draw: float,
        intake: float,
        residual: float,
    ) -> SupplyEstimate | None:
        """A separate display observation, never a new strict or learned proof."""
        assert self.start_at is not None
        at = now.timestamp()
        self.confirmed_w = None
        self._grid_continuation = None
        if self.window.low_draw_excess_wh > _MAX_EXCESS_WH or any(
            not -_LOW_DRAW_PEAK_W <= r.value <= _ZERO_NOISE_W
            for r in self.window.samples[BATTERY]
        ):
            self.reset("power_budget", at, BATTERY, "draw_excess")
            return None
        if (
            grid_seconds < _WINDOW
            or self.gaps
            or self.detail["uncertain"]
            or any(
                r.value <= _STANDBY_W or abs(r.value - intake) > 5
                for r in self.window.samples[AC]
            )
        ):
            self.reset("power_budget", at, issue="draw_unconfirmed")
            return None
        # Unlike a short grid-import proof, a night observation excludes
        # PV independently and uses the larger of adjacent terminal readings.
        net = self.owner.voltage_gate.net_discharge_diagnostic(now)
        measured = net.get("net_discharge_w")
        if net.get("reason") == "net_episode_too_short":
            # The two monitors may start a report apart. Do not lose an
            # entire half hour because one common endpoint is still missing.
            self.reason = "warming"
            self.detail["remaining_seconds"] = max(
                0.0, _WINDOW - net.get("observed_seconds", 0.0)
            )
            return None
        if (
            measured is None
            or net.get("evidence_mode") is not None
            or measured > _LOW_DRAW_W
            or net["observed_seconds"] < _WINDOW
        ):
            self.reset("power_budget", at, BATTERY, "draw_unconfirmed")
            return None
        native = support.native48_base_w
        weakest = min(r.value for r in self.window.samples[AC])
        residual = max(residual, measured, native - weakest * support.psu48_eta)
        if residual > _LOW_DRAW_W or residual >= native:
            self.reset("power_budget", at, AC, "ac_insufficient")
            return None
        self.reason = "ready"
        self.detail.update(
            basis="grid_import",
            low_draw=True,
            net_discharge_w=round(measured, 3),
            missing_w=round(residual - draw, 2),
            reference_min_ac_w=max(
                intake - 5, (native - residual - 0.25) / support.psu48_eta
            ),
            reference_max_ac_w=intake + 5,
            valid_until=horizon,
        )
        gate = self.owner.voltage_gate
        assert self.topology is not None
        return SupplyEstimate(
            at,
            min(span, net["observed_seconds"]),
            horizon,
            residual,
            max(self.start_at, net["observed_from"]),
            self.readings[_GRID_POWER].value,
            self.readings[_GRID_SETPOINT].value,
            low_draw=True,
            support_bands=self.learning.bands(
                at, gate.learner, gate.monitor, support, self.topology.threshold_v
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
        previous_continuation = self._grid_continuation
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
            # Only our own bounded grid continuation can replace or be
            # replaced by the continuous proof while planning. Other
            # references use the same kind but have different provenance.
            and not (
                captured.kind == "estimate"
                and current is self._grid_continuation
                or current.kind == "estimate"
                and captured is previous_continuation
            )
            or current.provisional != captured.provisional
            or current.low_draw != captured.low_draw
            or (current.bridge is None) != (captured.bridge is None)
            or current.bridge is not None
            and captured.bridge is not None
            and (
                current.bridge.began_at != captured.bridge.began_at
                or abs(current.bridge.delta_wh - captured.bridge.delta_wh) > 0.5
            )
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
            self._forget()
            return {**data, "reason": result.estimate_stop}
        if data.get("basis") == "grid_import":
            # A new plan may already have reduced its credit after an AC
            # drop. Validate that plan, not the original higher delivery.
            data["reference_min_ac_w"] = max(
                data.get("reference_min_ac_w", 0),
                (support.native48_base_w - captured.power_w - 0.25) / support.psu48_eta,
            )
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
        if captured.bridge is None:
            start = getattr(trajectory, "bridge_start", None)
            if start is not None and captured.return_evidence is not None:
                self._arm_transfer(start, captured, inputs, now)
            else:
                self._forget()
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
