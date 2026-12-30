"""Data model for the Battery Manager core (frozen dataclasses only)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from types import MappingProxyType
from typing import Literal

# Operator 2026-09-07: avoid storage cycling for forecast noise. These are
# planning thresholds, never permission to cross physical discharge floors.
STORAGE_ACTION_MINUTES = 15
STORAGE_TARGET_TOLERANCE_WH = 50.0
STORAGE_TARGET_TOLERANCE_PERCENT = 2.0
# Upper bound for power observations at a configured electrical boundary.
MAX_MEASURED_POWER_W = 100_000


def physical_time(value: datetime) -> datetime:
    """Compare aware clocks across folds while retaining legacy naive times."""
    return value.astimezone(UTC) if value.tzinfo else value


def _require(condition: bool, message: str) -> None:
    """Fail-fast input validation for the core dataclasses (code review
    2026-07): a physically impossible parameter (eta 0, negative power) used
    to plan silently garbage instead of failing at the config boundary. NaN
    fails every comparison below, so it is rejected by the same checks."""
    if not condition:
        raise ValueError(message)


def _finite_fields(value: object) -> None:
    """All numeric model inputs must be finite, including optional limits."""
    assert is_dataclass(value)
    for item in fields(value):
        number = getattr(value, item.name)
        if isinstance(number, (float, int)) and not isinstance(number, bool):
            _require(
                isfinite(number), f"{type(value).__name__}.{item.name} must be finite"
            )


@dataclass(frozen=True)
class BatteryParams:
    """48 V battery parameters."""

    capacity_wh: float = 5000.0
    soc_min_percent: float = 5.0
    soc_max_percent: float = 95.0
    eta_charge: float = 0.97
    eta_discharge: float = 0.97

    def __post_init__(self) -> None:
        _require(
            self.capacity_wh > 0,
            f"BatteryParams.capacity_wh must be > 0, got {self.capacity_wh!r}",
        )
        _require(
            0.0 < self.eta_charge <= 1.0,
            f"BatteryParams.eta_charge must be in (0, 1], got {self.eta_charge!r}",
        )
        _require(
            0.0 < self.eta_discharge <= 1.0,
            "BatteryParams.eta_discharge must be in (0, 1], "
            f"got {self.eta_discharge!r}",
        )
        _finite_fields(self)

    def energy_wh(self, soc_percent: float) -> float:
        return soc_percent / 100.0 * self.capacity_wh

    def soc_percent(self, energy_wh: float) -> float:
        return max(0.0, min(100.0, energy_wh / self.capacity_wh * 100.0))


@dataclass(frozen=True)
class ConverterParams:
    """AC->DC charger or DC->AC inverter parameters."""

    max_power_w: float = 2300.0
    eta: float = 0.92
    standby_power_w: float = 0.0

    def __post_init__(self) -> None:
        _require(
            self.max_power_w >= 0.0,
            f"ConverterParams.max_power_w must be >= 0, got {self.max_power_w!r}",
        )
        _require(
            0.0 < self.eta <= 1.0,
            f"ConverterParams.eta must be in (0, 1], got {self.eta!r}",
        )
        _require(
            self.standby_power_w >= 0.0,
            "ConverterParams.standby_power_w must be >= 0, "
            f"got {self.standby_power_w!r}",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class PVParams:
    """Distribution of daily PV forecasts onto hours (v1: two-window model)."""

    peak_power_w: float = 3200.0
    morning_start_hour: int = 7
    morning_end_hour: int = 13
    afternoon_end_hour: int = 18
    morning_ratio: float = 0.8

    def __post_init__(self) -> None:
        _require(
            self.peak_power_w >= 0.0,
            f"PVParams.peak_power_w must be >= 0, got {self.peak_power_w!r}",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class LoadProfile:
    """Static base + windowed variable load profile."""

    base_w: float = 50.0
    variable_w: float = 25.0
    variable_start_hour: int = 6
    variable_end_hour: int = 22

    def __post_init__(self) -> None:
        _require(
            self.base_w >= 0.0,
            f"LoadProfile.base_w must be >= 0, got {self.base_w!r}",
        )
        _require(
            self.variable_w >= 0.0,
            f"LoadProfile.variable_w must be >= 0, got {self.variable_w!r}",
        )
        _finite_fields(self)

    def power_w(self, hour_of_day: int) -> float:
        power = self.base_w
        start, end = self.variable_start_hour, self.variable_end_hour
        if start < end:
            in_window = start <= hour_of_day < end
        elif start > end:
            # Night-spanning window (e.g. 20 -> 6): wrap around midnight so the
            # variable load is applied to the intended hours instead of none.
            in_window = hour_of_day >= start or hour_of_day < end
        else:
            in_window = False  # start == end: empty window
        if in_window:
            power += self.variable_w
        return power


@dataclass(frozen=True)
class SurplusLoad:
    """A switchable load meant to consume PV surplus (Fossibot, dehumidifier).

    Loads earlier in SystemConfig.loads have higher priority when surplus is
    scarce; with enough surplus they run in parallel. (Order = the configured
    per-load priority since v0.8.2, default creation order, F-LOAD-PRIORITY —
    the core keeps no priority field, the order carries it.)
    """

    load_id: str
    name: str
    nominal_power_w: float
    battery_tolerance: float = 0.15  # allowed battery share of the load's power
    min_runtime_min: int = 30  # minimum ON time (dwell before switch-off)
    min_off_min: int = 30  # minimum OFF time (dwell before re-on; anti-short-cycle)
    energy_limited: bool = False  # True: needs energy until "full" (powerstation)
    capacity_wh: float = 0.0  # storage size if energy_limited
    target_soc_percent: float = 100.0
    # True iff a charge-enable gate is configured (F-GATE-TOPUP R1): the G1
    # dwell-exempt target stop then delivers exactly `rem`, so the planner may
    # book ONE final quantum below min_runtime (the stall band). Neutral
    # default keeps every legacy constructor and all goldens bit-identical.
    gate_stop_capable: bool = False

    # None preserves disabled recovery in old recordings.
    recovery_soc_percent: float | None = None
    eta_charge: float = 1.0
    max_charge_power_w: float | None = None

    def __post_init__(self) -> None:
        _require(
            self.nominal_power_w >= 0.0,
            f"SurplusLoad.nominal_power_w must be >= 0, got {self.nominal_power_w!r}",
        )
        _require(
            0.0 <= self.battery_tolerance <= 1.0,
            f"SurplusLoad.battery_tolerance must be in [0, 1], "
            f"got {self.battery_tolerance!r}",
        )
        _require(
            0.0 < self.eta_charge <= 1.0, "SurplusLoad.eta_charge must be in (0, 1]"
        )
        _require(
            self.max_charge_power_w is None or self.max_charge_power_w > 0.0,
            "SurplusLoad.max_charge_power_w must be positive or None",
        )
        _require(
            self.recovery_soc_percent is None
            or 0.0 <= self.recovery_soc_percent <= self.target_soc_percent <= 100.0,
            "SurplusLoad recovery must be within the charge target",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class SurplusLoadState:
    """Runtime state of a surplus load, read from HA entities each cycle."""

    load_id: str
    available: bool = True  # False: unplugged/unavailable -> never scheduled
    soc_percent: float | None = None  # for energy_limited loads
    # Robust windowed estimate while the load runs at BM's request
    # (F-ROBUST-POWER; None during warm-up and while off).
    measured_power_w: float | None = None
    # Last run's robust estimate, persisted (F-PLANNER-HONESTY R1 intent,
    # estimator per F-ROBUST-POWER): honest planning power for an OFF load
    # whose configured nominal is wrong (F2400-B: 300 W configured vs ~505 W
    # real — every gate ~40 % under).
    learned_power_w: float | None = None
    # F5 (2026-07-24 forensics): the load's power-deviation warning (F-L7) is
    # LATCHED — its real draw has been near 0 W for the dwell despite an active
    # recommendation (full water tank). While latched the coordinator overrides
    # the planning power with the MEASURED Ist-Leistung (~2 W) so the planner
    # stops booking phantom full-power slots against a saturated device
    # (24.07: 5.4 kWh phantom plan vs 2 W reality). Highest precedence in
    # planning_power_w; clamped >= 0. None = not latched (normal precedence).
    # The learned/measured fields stay untouched, so the release restores the
    # normal planning power in the same cycle.
    saturated_power_w: float | None = None
    # Cascade planning may provisionally use a persisted SOC, but execution
    # must distinguish it from a genuinely fresh device observation.  The HA
    # boundary normalizes this to the same naive-local clock as PlanInputs.now;
    # the pure core therefore never mixes aware UTC and naive slot timestamps.
    # Neutral defaults preserve every legacy constructor and code path.
    soc_observed_at: datetime | None = None
    soc_source: Literal["live", "cache", "missing"] = "live"
    # Intent may still start/wake this load. Until the controlled device is
    # confirmed running, its forecast cannot prove consumption is exhausted
    # and justify deliberate export. Recommendation-only callers stay neutral.
    feedin_ready: bool = True
    # Earliest physically permitted start, on the same clock as PlanInputs.
    # None means no known timed lock; it never asserts hardware confirmation.
    not_before: datetime | None = None

    # Known remaining physical ON dwell and pass-3-only stability floor.
    minimum_run_until: datetime | None = None
    predrain_not_before: datetime | None = None
    # Reported active charge-input path (plug/gate), never inferred battery
    # charging or output passthrough. Missing old replay evidence stays False.
    on: bool = False
    # A missing meter can describe zero current demand for an offline
    # surplus load. It cannot describe the power needed to wake a storage unit.
    power_unavailable_estimate: bool = False

    def can_start_at(self, when: datetime) -> bool:
        return self.not_before is None or physical_time(when) >= physical_time(
            self.not_before
        )

    def __post_init__(self) -> None:
        _require(isinstance(self.on, bool), "SurplusLoadState.on must be a bool")
        _require(
            self.soc_source in ("live", "cache", "missing"),
            f"SurplusLoadState.soc_source is invalid: {self.soc_source!r}",
        )
        self._validate_runtime_values()

    def _validate_runtime_values(self) -> None:
        _finite_fields(self)
        _require(
            self.soc_percent is None or 0 <= self.soc_percent <= 100,
            "SurplusLoadState.soc_percent must be in [0, 100] or None",
        )
        for name in ("measured_power_w", "learned_power_w", "saturated_power_w"):
            value = getattr(self, name)
            _require(
                value is None or value >= 0,
                f"SurplusLoadState.{name} must be nonnegative or None",
            )

    def remaining_energy_wh(self, load: SurplusLoad) -> float | None:
        """Energy still absorbable, or None if unlimited."""
        if not load.energy_limited:
            return None
        soc = self.soc_percent if self.soc_percent is not None else 0.0
        remaining = (load.target_soc_percent - soc) / 100.0 * load.capacity_wh
        return max(0.0, remaining)

    def planning_power_w(self, load: SurplusLoad) -> float:
        if self.power_unavailable_estimate:
            return 0.0
        # F5: a latched power warning (full tank) overrides everything — plan
        # the load at its measured saturated draw (~0 W) so it books no phantom
        # energy. The learned/measured values are preserved for the release.
        if self.saturated_power_w is not None:
            return max(0.0, self.saturated_power_w)
        # Precedence (R1): live measured (present only during/around an active
        # run) > learned from past runs > configured nominal.
        if self.measured_power_w is not None and self.measured_power_w > 0:
            return self.measured_power_w
        if self.learned_power_w is not None and self.learned_power_w > 0:
            return self.learned_power_w
        return load.nominal_power_w


@dataclass(frozen=True)
class Appliance:
    """Household appliance (washer, dishwasher) with a known run profile."""

    appliance_id: str
    name: str
    run_energy_wh: float
    run_duration_h: float
    opportunistic_start: bool = False  # expose "may start on surplus" advisor

    def __post_init__(self) -> None:
        _finite_fields(self)
        _require(self.run_energy_wh >= 0, "Appliance.run_energy_wh must be nonnegative")
        _require(self.run_duration_h > 0, "Appliance.run_duration_h must be positive")


type ApplianceAdvisoryReason = Literal[
    "soc_coordinate_hold",
    "forecast_horizon_short",
    "extra_grid_import",
    "soc_condition",
    "dc_service",
    "house_recharge",
]


@dataclass(frozen=True)
class ApplianceAdvisory:
    """Existing start decision and every failed gate, without another simulation."""

    allowed: bool
    reasons: tuple[ApplianceAdvisoryReason, ...] = ()


@dataclass(frozen=True)
class ApplianceRun:
    """A detected running appliance: remaining consumption to add to AC load."""

    appliance_id: str
    remaining_energy_wh: float
    remaining_hours: float

    def __post_init__(self) -> None:
        _finite_fields(self)
        _require(
            self.remaining_energy_wh >= 0,
            "ApplianceRun.remaining_energy_wh must be nonnegative",
        )
        _require(
            self.remaining_hours >= 0,
            "ApplianceRun.remaining_hours must be nonnegative",
        )
        _require(
            self.remaining_energy_wh == 0 or self.remaining_hours > 0,
            "ApplianceRun positive energy requires positive remaining_hours",
        )


@dataclass(frozen=True)
class VoltageGateBand:
    """Recent SOC coordinates of voltage thresholds at a comparable current.

    Positive current means discharge. These are estimates, never evidence of
    available PSU power. Separate signed bands prevent charge/relaxation mixing.
    """

    current_min_a: float
    current_max_a: float
    on_soc: float | None = None
    # Kept for historical recordings and voltage-learning diagnostics.
    delivery_soc: float | None = None
    off_soc: float | None = None
    spread_percent: float = 0.0
    samples: int = 0
    valid_until: float = 0.0

    def __post_init__(self) -> None:
        _require(self.current_min_a < self.current_max_a, "Invalid gate current band")
        for name in ("on_soc", "delivery_soc", "off_soc"):
            value = getattr(self, name)
            _require(value is None or 0 <= value <= 100, "Invalid gate SOC")
        _require(
            self.spread_percent >= 0 and self.samples >= 0, "Invalid gate evidence"
        )
        _finite_fields(self)


@dataclass(frozen=True)
class SupportParams:
    """Emergency grid-support paths for the DC rails (docs/ALGORITHM.md D-A9).

    The two-bus model (docs/DC_TOPOLOGY.md, F-N3) splits the DC load into a
    24 V rail share (fed by the DC/DC converter from the battery, or by a
    grid 24 V PSU) and a native 48 V bus share, with per-device efficiency
    and power caps. All F-N3 fields carry NEUTRAL defaults — 100 % rail
    share, unit efficiencies, uncapped currents, gate always open — so the
    model reproduces the legacy single-bus behaviour bit-for-bit until the
    operator enters real device values (phased rollout).
    """

    configured: bool = False
    # F-COORDINATED-DC-SUPPORT: opt in only when a confirmed inverter
    # blocking actuator is configured. The legacy flat path is uncoordinated.
    coordinated: bool = False
    dc24_available: bool = True
    dc48_available: bool = True
    dc24_active: bool = False
    dc48_active: bool = False
    psu48_bus_voltage_v: float | None = None
    dc48_power_w: float = 60.0  # fixed-power PSU feeding the 48 V battery bus
    # Manual override (F-N2): the operator switched a PSU on externally —
    # the simulation must treat that path as permanently active over the
    # whole horizon (winter operation), while the executor keeps hands off.
    dc24_forced_on: bool = False
    dc48_forced_on: bool = False

    # --- F-N3 two-bus parameters (docs/DC_TOPOLOGY.md) ---
    # A FIXED native-48 V base load (W) carved off the DC load BEFORE the rail
    # split — for a roughly constant load wired directly to the 48 V bus, which
    # a percentage share cannot represent (it would scale with the total DC
    # load). 0 = none. Applied per slot as native48_base_w * duration, capped at
    # the slot's DC load.
    native48_base_w: float = 0.0
    # Fraction of the REMAINING DC load (after the fixed 48 V base) that sits on
    # the 24 V rail (rest = native 48 V bus load). 1.0 = today's behaviour.
    dc24_share: float = 1.0
    # DC/DC converter (battery 48 V -> 24 V rail): efficiency, rail-side
    # power cap (V_out x I_max, None = uncapped), output voltage.
    dcdc_eta: float = 1.0
    dcdc_max_power_w: float | None = None
    dcdc_output_voltage_v: float = 24.0
    # Grid-fed 24 V support PSU (replaces the DC/DC): efficiency, rail-side
    # cap, output voltage. When both sources are on, the higher output
    # voltage wins (operator rule, phase 2+); phase 1 selects by schedule.
    psu24_eta: float = 1.0
    psu24_max_power_w: float | None = None
    psu24_output_voltage_v: float = 24.0
    # 48 V support PSU: efficiency and rail-/bus-side cap wired for phase 3+;
    # phase 1 still injects the flat `dc48_power_w`. `gate_soc_percent` is the
    # voltage gate's SOC proxy — None = always open (neutral).
    psu48_eta: float = 1.0
    psu48_max_power_w: float | None = None
    psu48_output_voltage_v: float = 49.56
    gate_soc_percent: float | None = 40.0
    # Neutral for old recordings. HA enables the adaptive path with a voltage
    # sensor and coordinated source ownership (F-ADAPTIVE-48V-GATE).
    adaptive_voltage_gate: bool = False
    psu48_on_voltage_v: float = 49.56
    psu48_off_voltage_v: float = 49.8
    psu48_live_until: float = 0.0
    psu48_gate_bands: tuple[VoltageGateBand, ...] = ()
    # F-DC-SOURCE-STABILITY: confirmed economic phases survive replanning.
    # Epoch seconds keep old recordings neutral and the pure core HA-free.
    dc24_phase_until: float = 0.0
    dc48_phase_until: float = 0.0

    def __post_init__(self) -> None:
        _require(
            self.dc24_phase_until >= 0 and self.dc48_phase_until >= 0,
            "Source phase deadlines must be nonnegative",
        )
        _require(
            0 < self.psu48_on_voltage_v < self.psu48_off_voltage_v <= 60,
            "Invalid PSU48 voltage hysteresis",
        )
        _require(
            isinstance(self.psu48_gate_bands, tuple)
            and all(
                isinstance(band, VoltageGateBand) for band in self.psu48_gate_bands
            ),
            "Gate bands must be an immutable tuple of VoltageGateBand",
        )
        _require(
            0.0 <= self.dc24_share <= 1.0, "SupportParams.dc24_share must be in [0, 1]"
        )
        _require(
            self.psu48_output_voltage_v > 0,
            "SupportParams.psu48_output_voltage_v must be positive",
        )
        _require(
            self.psu48_bus_voltage_v is None or 0 < self.psu48_bus_voltage_v <= 60,
            "SupportParams.psu48_bus_voltage_v must be in (0, 60] or None",
        )
        _require(
            self.dc48_power_w >= 0.0,
            f"SupportParams.dc48_power_w must be >= 0, got {self.dc48_power_w!r}",
        )
        _require(
            self.native48_base_w >= 0.0,
            f"SupportParams.native48_base_w must be >= 0, got {self.native48_base_w!r}",
        )
        for name in ("dcdc_eta", "psu24_eta", "psu48_eta"):
            eta = getattr(self, name)
            _require(
                0.0 < eta <= 1.0,
                f"SupportParams.{name} must be in (0, 1], got {eta!r}",
            )
        _require(
            self.gate_soc_percent is None or 0.0 <= self.gate_soc_percent <= 100.0,
            "SupportParams.gate_soc_percent must be in [0, 100] or None, "
            f"got {self.gate_soc_percent!r}",
        )
        for name in ("dcdc_max_power_w", "psu24_max_power_w", "psu48_max_power_w"):
            cap = getattr(self, name)
            _require(
                cap is None or cap >= 0.0,
                f"SupportParams.{name} must be >= 0 or None, got {cap!r}",
            )
        _finite_fields(self)


@dataclass(frozen=True)
class ControlParams:
    """Planner tuning (decisions D-A1..D-A4 in docs/ALGORITHM.md).

    `soc_buffer_percent` is the PLANNING buffer (threshold search floor,
    load-allocation floor, appliance advisor) — it may be set dynamically
    per run from the learned forecast uncertainty (D-C8).

    The grid-support escalation (D-A9) uses four ABSOLUTE battery-SOC
    thresholds, deliberately independent of the planning buffer so a
    dynamically widened planning buffer never moves the grid PSUs. The sane
    ordering (low to high) is:
      soc_min < dc48_activate < dc48_recovery <= dc24_activate < dc24_recovery
    Each stage is a hysteresis loop: it switches ON below its activate SOC and
    OFF again at/above its recovery SOC. A wider gap between activate and
    recovery latches a PSU on longer, so an SOC parked near a threshold holds
    steadily on grid instead of chattering across it each cycle. Defaults
    (10 / 11 / 5.5 / 10) reproduce the legacy hard-coded behaviour at the
    default battery config (soc_min 5 %, buffer 5 %).
    """

    inverter_min_soc_percent: float = 20.0
    soc_buffer_percent: float = 5.0
    support_dc24_activate_soc: float = 10.0
    support_dc24_recovery_soc: float = 11.0
    support_dc48_activate_soc: float = 5.5
    support_dc48_recovery_soc: float = 10.0
    hysteresis_percent: float = 1.0
    threshold_inertia_percent: float = 2.0
    export_tiebreak: float = 0.05
    min_switch_interval_s: int = 60

    # --- F-PREDRAIN two-buffer pre-drain (docs/F-PREDRAIN.md, WP2) ---
    # All NEUTRAL defaults: confidences 1.0, cutoff/end unused, so the planner
    # matches the pre-feature behaviour until the coordinator/config-flow
    # fallbacks wire the recommended live values (alpha 0.5 / beta 1.2). The
    # recommended values are NOT the dataclass defaults on purpose (goldens
    # must stay frozen).
    #
    # RETIRED (F-STRICT-SURPLUS R1, 2026-07-19): the Z2' import-trade ratio.
    # Loads may never buy grid import; the planner applies a fixed absolute
    # artifact slack (optimize.IMPORT_ARTIFACT_SLACK_WH) instead. The field
    # stays so older callers/tests construct without error; the planner
    # ignores it.
    import_trade_ratio: float = 0.0
    # Lower-buffer stress confidence (alpha): PV multiplier of the pessimistic
    # re-simulation that must still keep the inverter reserve above its floor.
    # 1.0 = trust the forecast fully (stress sim == nominal sim, gate off).
    predrain_pv_confidence: float = 1.0
    # Upper-buffer reserve confidence (beta): PV multiplier of the optimistic
    # re-simulation used to justify an in-window pre-drain that the nominal
    # forecast alone does not. 1.0 = gate off.
    upper_pv_reserve: float = 1.0
    # A slot counts as "strong PV" (inside the day's absorption window) when its
    # average power reaches this threshold.
    strong_pv_cutoff_w: float = 200.0
    # Site override: cap the PV window's end at the last slot starting before
    # this local hour ("sun behind the house"). None = derive purely from the
    # forecast shape.
    pv_window_end_hour: int | None = None

    def __post_init__(self) -> None:
        _require(self.min_switch_interval_s >= 0, "Switch interval must be nonnegative")
        _finite_fields(self)


@dataclass(frozen=True)
class FeedInParams:
    """Early feed-in of unavoidable export (F-FEEDIN, docs/F-FEEDIN.md).

    When the forecast shows export the loads cannot absorb, the planner books
    that energy as morning feed-in (PV surplus passed straight through to the
    grid) instead of letting it clip at midday with a full battery. ALL
    NEUTRAL defaults — disabled, 0 W cap, no SOC floor — so the planner
    short-circuits the whole pass and every legacy constructor, the goldens
    and the whole test corpus stay bit-identical (the R8-style anchor).
    """

    enabled: bool = False
    max_w: float = 0.0
    min_soc_percent: float = 0.0
    deadline_hour: int = 9
    # Operator-owned setpoint (manual mode, F-FEEDIN R9): while the operator
    # owns the setpoint entity the executor writes nothing, but the plan must
    # still reflect reality — today's remaining slots book exactly this value
    # (0 = no feed-in today, nothing in the chart); tomorrow falls back to
    # the automatic schedule if automatic_enabled. None = no manual override,
    # automatic planning; the goldens never set it.
    manual_w: float | None = None
    # Runtime pause suppresses automatic bookings on EVERY horizon day. Manual
    # setpoints remain observable today without implying a restart tomorrow.
    automatic_enabled: bool = True

    def __post_init__(self) -> None:
        _require(
            self.max_w >= 0.0,
            f"FeedInParams.max_w must be >= 0, got {self.max_w!r}",
        )
        _require(
            0.0 <= self.min_soc_percent <= 100.0,
            f"FeedInParams.min_soc_percent must be in [0, 100], "
            f"got {self.min_soc_percent!r}",
        )
        _require(
            0 <= self.deadline_hour <= 23,
            f"FeedInParams.deadline_hour must be in [0, 23], "
            f"got {self.deadline_hour!r}",
        )
        _require(
            self.manual_w is None or self.manual_w >= 0.0,
            f"FeedInParams.manual_w must be None or >= 0, got {self.manual_w!r}",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class CascadeMember:
    """One storage in a linear AC-output cascade, ordered root to leaf.

    ``recovery_soc_percent`` keeps its persisted compatibility name but is the
    normal Aux discharge target: the planner may spend energy above it without
    promising a refill.  Energy below it is available only when otherwise
    exported energy demonstrably restores the target.  The lower
    ``discharge_floor_soc_percent`` remains the absolute safety boundary.
    """

    load_id: str
    discharge_floor_soc_percent: float
    recovery_soc_percent: float
    eta_charge: float = 1.0
    eta_discharge: float = 1.0
    max_charge_power_w: float | None = None
    max_output_power_w: float | None = None
    max_passthrough_power_w: float | None = None
    output_overhead_w: float = 0.0

    def __post_init__(self) -> None:
        _require(bool(self.load_id), "CascadeMember.load_id must not be empty")
        _require(
            0.0 <= self.discharge_floor_soc_percent <= 100.0,
            "CascadeMember.discharge_floor_soc_percent must be in [0, 100]",
        )
        _require(
            0.0 <= self.recovery_soc_percent <= 100.0,
            "CascadeMember.recovery_soc_percent must be in [0, 100]",
        )
        _require(
            self.discharge_floor_soc_percent < self.recovery_soc_percent,
            "CascadeMember requires safety floor < cascade discharge target",
        )
        for field_name, value in (
            ("eta_charge", self.eta_charge),
            ("eta_discharge", self.eta_discharge),
        ):
            _require(
                0.0 < value <= 1.0,
                f"CascadeMember.{field_name} must be in (0, 1]",
            )
        for field_name, optional_value in (
            ("max_charge_power_w", self.max_charge_power_w),
            ("max_output_power_w", self.max_output_power_w),
            ("max_passthrough_power_w", self.max_passthrough_power_w),
        ):
            _require(
                optional_value is None or optional_value > 0.0,
                f"CascadeMember.{field_name} must be None or > 0",
            )
        _require(
            self.output_overhead_w >= 0.0,
            "CascadeMember.output_overhead_w must be >= 0",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class LoadCascade:
    """A disjoint linear storage chain ending in one continuous load."""

    cascade_id: str
    members: tuple[CascadeMember, ...]
    terminal_load_id: str
    startup_transition_s: float = 0.0

    def __post_init__(self) -> None:
        _require(bool(self.cascade_id), "LoadCascade.cascade_id must not be empty")
        _require(bool(self.members), "LoadCascade.members must not be empty")
        ids = tuple(member.load_id for member in self.members)
        _require(len(ids) == len(set(ids)), "LoadCascade member IDs must be unique")
        _require(
            bool(self.terminal_load_id),
            "LoadCascade.terminal_load_id must not be empty",
        )
        _require(
            self.terminal_load_id not in ids,
            "LoadCascade terminal must not also be a storage member",
        )
        _require(
            self.startup_transition_s >= 0.0,
            "LoadCascade.startup_transition_s must be >= 0",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class CascadeRuntimeState:
    """Persisted daily state supplied to the otherwise stateless planner."""

    cascade_id: str
    episode_day: date | None = None
    phase: Literal["idle", "proving", "running", "recovering", "complete"] = "idle"
    source_cursor: int = 0
    active_source_id: str | None = None
    recovery_pending_ids: tuple[str, ...] = ()
    # None: no HA path projection (old recordings / pure-core callers).
    # An empty tuple explicitly means the accepted Aux path has no OFF dwell.
    # Root/charge-gate pauses remain in SurplusLoadState.not_before and must
    # not withdraw a running battery supply (Bad, 2026-09-08).
    aux_path_releases: tuple[datetime, ...] | None = None


@dataclass(frozen=True)
class CascadeSourceSegment:
    """One source serving the terminal during part of one forecast slot."""

    slot_index: int
    start_offset_h: float
    run_hours: float
    source: Literal["direct_pv", "aux", "house_battery"]
    source_load_id: str | None
    root_input_on: bool
    terminal_energy_wh: float
    transition_hours: float = 0.0


@dataclass(frozen=True)
class CascadeMemberFlow:
    """One member's storage and boundary energy during a forecast slot."""

    load_id: str
    soc_start_percent: float
    soc_end_percent: float
    input_wh: float = 0.0
    output_wh: float = 0.0
    own_charge_input_wh: float = 0.0
    battery_charge_wh: float = 0.0
    battery_discharge_wh: float = 0.0
    soc_known: bool = True
    # Preserve partial charging windows for UI timelines without reverse-calculating rounded energy.
    charge_hours: float | None = None


@dataclass(frozen=True)
class CascadeSlotFlow:
    """Root and internal cascade flows for one slot."""

    root_input_wh: float = 0.0
    terminal_served_wh: float = 0.0
    aux_terminal_wh: float = 0.0
    segments: tuple[CascadeSourceSegment, ...] = ()
    member_flows: tuple[CascadeMemberFlow, ...] = ()


@dataclass(frozen=True)
class CascadePlan:
    """Planner/executor contract for one configured storage cascade."""

    cascade_id: str
    terminal_load_id: str
    schedule: tuple[bool, ...]
    run_hours: tuple[float, ...]
    flows: tuple[CascadeSlotFlow, ...]
    planned_root_energy_wh: float = 0.0
    planned_aux_energy_wh: float = 0.0
    recovery_deadline: datetime | None = None
    recovery_reached_at: tuple[tuple[str, datetime | None], ...] = ()
    aggregate_soc_percent: float | None = None
    aggregate_soc_stale: bool = False
    provisional_live_soc_required: bool = False
    close_after_min_runtime: bool = False
    warning: str | None = None
    proposed_runtime: CascadeRuntimeState | None = None


@dataclass(frozen=True)
class ReserveParams:
    """Opt-in preservation; the upper scenario is not a probability guarantee."""

    enabled: bool = False
    upper_pv_factor: float = 1.2
    soft_soc_ceiling_percent: float | None = None
    # Neutral for old recordings; HA enables one SOC reporting quantum to
    # prevent economic source starts at a repeatedly crossed energy boundary.
    dc_start_margin_percent: float = 0.0

    def __post_init__(self) -> None:
        _require(1 <= self.upper_pv_factor <= 1.5, "Invalid reserve upper PV factor")
        _require(0 <= self.dc_start_margin_percent <= 100, "Invalid DC start margin")
        _require(
            self.soft_soc_ceiling_percent is None
            or 0 <= self.soft_soc_ceiling_percent <= 100,
            "Invalid reserve soft SOC ceiling",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class SystemConfig:
    """Complete static system description."""

    battery: BatteryParams = field(default_factory=BatteryParams)
    charger: ConverterParams = field(
        default_factory=lambda: ConverterParams(eta=0.92, standby_power_w=10.0)
    )
    inverter: ConverterParams = field(
        default_factory=lambda: ConverterParams(eta=0.95, standby_power_w=15.0)
    )
    pv: PVParams = field(default_factory=PVParams)
    ac_profile: LoadProfile = field(
        default_factory=lambda: LoadProfile(50.0, 75.0, 6, 20)
    )
    dc_profile: LoadProfile = field(
        default_factory=lambda: LoadProfile(50.0, 25.0, 6, 22)
    )
    control: ControlParams = field(default_factory=ControlParams)
    support: SupportParams = field(default_factory=SupportParams)
    feedin: FeedInParams = field(default_factory=FeedInParams)
    loads: tuple[SurplusLoad, ...] = ()
    appliances: tuple[Appliance, ...] = ()
    cascades: tuple[LoadCascade, ...] = ()
    reserve: ReserveParams = field(default_factory=ReserveParams)

    def __post_init__(self) -> None:
        for label, ids in (
            ("load", [load.load_id for load in self.loads]),
            ("appliance", [appliance.appliance_id for appliance in self.appliances]),
        ):
            _require(
                all(ids) and len(ids) == len(set(ids)) if ids else True,
                f"Invalid or duplicate {label} IDs",
            )
        _require(
            not self.reserve.enabled
            or (self.support.configured and self.support.coordinated),
            "Reserve requires coordinated support",
        )
        if not self.cascades:
            return
        loads = {load.load_id: load for load in self.loads}
        used: set[str] = set()
        cascade_ids: set[str] = set()
        for cascade in self.cascades:
            _require(
                cascade.cascade_id not in cascade_ids,
                f"Duplicate cascade ID {cascade.cascade_id!r}",
            )
            cascade_ids.add(cascade.cascade_id)
            for member in cascade.members:
                load = loads.get(member.load_id)
                _require(load is not None, f"Unknown cascade member {member.load_id!r}")
                assert load is not None
                _require(
                    load.energy_limited and load.capacity_wh > 0.0,
                    f"Cascade member {member.load_id!r} must be energy-limited",
                )
                _require(
                    member.recovery_soc_percent <= load.target_soc_percent,
                    f"Cascade member {member.load_id!r} requires cascade discharge "
                    "target <= charge target",
                )
                _require(
                    member.load_id not in used,
                    f"Cascade load {member.load_id!r} is used more than once",
                )
                used.add(member.load_id)
            terminal = loads.get(cascade.terminal_load_id)
            _require(
                terminal is not None,
                f"Unknown cascade terminal {cascade.terminal_load_id!r}",
            )
            assert terminal is not None
            _require(
                not terminal.energy_limited,
                f"Cascade terminal {cascade.terminal_load_id!r} must be continuous",
            )
            _require(
                terminal.load_id not in used,
                f"Cascade load {terminal.load_id!r} is used more than once",
            )
            used.add(terminal.load_id)


@dataclass(frozen=True)
class HourSlot:
    """One simulation interval (first slot may be a partial hour)."""

    index: int
    start: datetime
    duration: float  # fraction of an hour, (0, 1]
    hour_of_day: int
    pv_wh: float
    ac_wh: float  # profile + appliance remainder, WITHOUT surplus loads
    dc_wh: float
    # Empirical P10/P90 forecast band for this slot (F-QUANTILE-BANDS R2),
    # present only where the balcony forecaster's quantile buckets covered the
    # slot. Neutral None defaults keep every legacy constructor, all goldens
    # and the whole test corpus bit-identical (R8).
    pv_p10_wh: float | None = None
    pv_p90_wh: float | None = None
    # Evidence is assessed before a partial horizon or a runtime release
    # prorates the published hour. None preserves hand-built / legacy slots.
    source_band: bool | None = None
    # Elapsed end and W of each published PV period within this interval.
    pv_segments: tuple[tuple[float, float], ...] = ()
    # Prefixes shorter than this interval (elapsed hours, W). Energy remains
    # in the ordinary AC totals; these describe its placement, never a credit.
    appliance_prefixes: tuple[tuple[float, float], ...] = ()
    load_prefixes: tuple[tuple[float, float], ...] = field(
        default=(), metadata={"record": False}
    )

    # A frozen served booking, attached only for equivalent counterfactuals.
    feedin_segments: tuple[tuple[float, float], ...] = field(
        default=(), metadata={"record": False}
    )

    @property
    def instant(self) -> datetime:
        return physical_time(self.start)

    @property
    def end_instant(self) -> datetime:
        return self.instant + timedelta(hours=self.duration)

    def __post_init__(self) -> None:
        _require(self.duration > 0, "HourSlot.duration must be positive")
        if self.pv_segments:
            previous = energy = 0.0
            for end, watts in self.pv_segments:
                _require(
                    previous < end <= self.duration and isfinite(watts) and watts >= 0,
                    "Invalid PV period",
                )
                energy += (end - previous) * watts
                previous = end
            _require(
                previous == self.duration and abs(energy - self.pv_wh) < 1e-6,
                "PV periods must cover slot energy",
            )
        for hours, power in self.appliance_prefixes + self.load_prefixes:
            _require(
                0 < hours < self.duration and isfinite(power) and power > 0,
                "Invalid physical run prefix",
            )
        _require(
            sum(h * w for h, w in self.appliance_prefixes) <= self.ac_wh + 1e-6,
            "Appliance prefixes exceed AC demand",
        )
        _require(
            min(self.pv_wh, self.ac_wh, self.dc_wh) >= 0,
            "Slot energies must be nonnegative",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class MarketPrice:
    """Published spot interval, EUR/MWh; never a household tariff."""

    start: datetime
    end: datetime
    eur_per_mwh: float

    def __post_init__(self) -> None:
        _require(
            self.start.tzinfo is not None and self.end.tzinfo is not None,
            "Market prices require timezone-aware intervals",
        )
        _require(
            self.end.timestamp() > self.start.timestamp(), "Invalid price interval"
        )
        _finite_fields(self)


@dataclass(frozen=True)
class ConsumptionUncertaintyInterval:
    """P80 minus P50 energy, on the same elapsed interval as the P50 forecast."""

    start: datetime
    end: datetime
    ac_p80_minus_p50_wh: float
    dc_p80_minus_p50_wh: float

    def __post_init__(self) -> None:
        _require(
            self.start.tzinfo is not None and self.end.tzinfo is not None,
            "Consumption uncertainty requires aware timestamps",
        )
        _require(
            self.end.astimezone(UTC) > self.start.astimezone(UTC),
            "Invalid uncertainty interval",
        )
        _require(
            self.ac_p80_minus_p50_wh >= 0 and self.dc_p80_minus_p50_wh >= 0,
            "Consumption uncertainty must be nonnegative",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class ConsumptionUncertaintySnapshot:
    """Immutable, nonoverlapping AC/DC coverage; gaps cannot fund a release."""

    intervals: tuple[ConsumptionUncertaintyInterval, ...]

    def __post_init__(self) -> None:
        _require(
            isinstance(self.intervals, tuple), "Uncertainty intervals must be immutable"
        )
        for before, after in zip(self.intervals, self.intervals[1:], strict=False):
            _require(
                after.start.astimezone(UTC) >= before.end.astimezone(UTC),
                "Consumption uncertainty intervals overlap",
            )


@dataclass(frozen=True)
class RechargeCertificate:
    start: datetime
    end: datetime
    anchor: datetime
    kind: str
    battery_draw_wh: float
    # Exact stored-Wh debit per physical decision, never a freely reusable sum.
    step_debits: tuple[tuple[datetime, float], ...] = ()
    reference_id: str | None = None


@dataclass(frozen=True)
class RechargeSummary:
    status: str
    anchors: tuple[datetime, ...] = ()
    certificates: tuple[RechargeCertificate, ...] = ()
    validations: int = 0
    rejection_reasons: tuple[str, ...] = ()
    reference_id: str | None = None


@dataclass(frozen=True)
class SocCoordinateSnapshot:
    """Coordinate provenance, not an independently measured stored-energy budget.

    Generation changes at every episode transition, including return to tracking.
    An old plan therefore cannot revive when settling finishes.
    """

    epoch: int = 0
    phase: Literal["tracking", "reconciling", "settling"] = "tracking"
    generation: int = 0
    captured_at: float = 0.0

    def __post_init__(self) -> None:
        _require(type(self.epoch) is int and self.epoch >= 0, "Invalid SOC epoch")
        _require(
            type(self.generation) is int and self.generation >= 0,
            "Invalid SOC generation",
        )
        _require(
            self.phase in ("tracking", "reconciling", "settling"), "Invalid SOC phase"
        )
        _require(self.captured_at >= 0, "Invalid SOC capture time")
        _finite_fields(self)

    @property
    def holds_optional_discharge(self) -> bool:
        return self.phase != "tracking"

    def same_coordinate(self, other: SocCoordinateSnapshot) -> bool:
        """Capture time does not change coordinate identity between plans."""
        return (self.epoch, self.phase, self.generation) == (
            other.epoch,
            other.phase,
            other.generation,
        )


@dataclass(frozen=True)
class PsuPowerObservation:
    """Physical power at one electrical boundary over a covered interval."""

    source_id: str
    role: Literal["ac_input", "dc_output"]
    power_w: float
    published_at: float
    interval_start: float
    interval_end: float
    source_generation: int
    topology_fingerprint: str

    def __post_init__(self) -> None:
        _require(
            bool(self.source_id) and bool(self.topology_fingerprint),
            "Missing PSU source binding",
        )
        _require(self.role in ("ac_input", "dc_output"), "Invalid PSU measurement role")
        _require(0 <= self.power_w <= MAX_MEASURED_POWER_W, "Invalid PSU power")
        _require(
            0 <= self.interval_start <= self.interval_end <= self.published_at,
            "Invalid PSU observation interval",
        )
        _require(
            type(self.source_generation) is int and self.source_generation >= 0,
            "Invalid PSU source generation",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class PsuDeliverySnapshot:
    """Present electrical evidence; never a future charging guarantee."""

    captured_at: float
    source_generation: int
    topology_fingerprint: str
    confirmed_on: bool = False
    confirmed_on_since: float | None = None
    dc_output: PsuPowerObservation | None = None
    ac_input: PsuPowerObservation | None = None
    quality: Literal["unknown", "measured", "stale", "unconfirmed", "incompatible"] = (
        "unknown"
    )
    source_id: Literal["dc24", "dc48"] = "dc48"

    def __post_init__(self) -> None:
        _require(self.source_id in ("dc24", "dc48"), "Invalid PSU source")
        _require(
            self.captured_at >= 0 and bool(self.topology_fingerprint),
            "Invalid PSU capture",
        )
        _require(
            type(self.source_generation) is int and self.source_generation >= 0,
            "Invalid PSU source generation",
        )
        _require(
            self.confirmed_on_since is None
            or 0 <= self.confirmed_on_since <= self.captured_at,
            "Invalid PSU ON time",
        )
        _require(
            self.quality
            in ("unknown", "measured", "stale", "unconfirmed", "incompatible"),
            "Invalid PSU quality",
        )
        for name, role in (("dc_output", "dc_output"), ("ac_input", "ac_input")):
            observation = getattr(self, name)
            _require(
                observation is None
                or (
                    isinstance(observation, PsuPowerObservation)
                    and observation.role == role
                ),
                "Invalid PSU channel",
            )
        _finite_fields(self)


@dataclass(frozen=True)
class Psu48SupplyEvidence:
    """Qualified, continuous evidence for native DC supply in the active topology.

    Power is either measured PSU DC output or residual battery-terminal
    discharge. The latter is transferable only to the same fixed native load.
    Times are epoch seconds so the evidence horizon uses elapsed time.
    """

    captured_at: float
    observed_seconds: float
    valid_until: float
    kind: Literal["night", "grid_import", "direct"]
    power_w: float
    grid_import_w: float | None = None
    grid_setpoint_w: float | None = None

    def __post_init__(self) -> None:
        _require(
            self.kind in ("night", "grid_import", "direct"), "Invalid PSU evidence"
        )
        _require(
            0 <= self.captured_at <= self.valid_until
            and self.observed_seconds >= 0
            and self.power_w >= 0,
            "Invalid PSU evidence interval or power",
        )
        _finite_fields(self)


@dataclass(frozen=True)
class OutlookSupportBand:
    """Local discharge observation paired with measured support at this voltage.

    The load is terminal demand before PSU support. The oldest contributing
    observation expires after 72 elapsed hours, even for shorter windows.
    """

    soc_min: float
    soc_max: float
    discharge_min_w: float
    discharge_max_w: float
    voltage_v: float
    delivery_w: float
    window_hours: int
    valid_until: float

    def __post_init__(self) -> None:
        _finite_fields(self)
        _require(
            0 <= self.soc_min <= self.soc_max <= 100
            and 0 < self.discharge_min_w <= self.discharge_max_w
            and self.voltage_v > 0
            and self.delivery_w >= 0
            and self.window_hours in (24, 48, 72)
            and self.valid_until >= 0,
            "Invalid outlook support band",
        )


@dataclass(frozen=True)
class OutlookReturnEvidence:
    """Stable pre-charge observation, usable after draining one solar gain."""

    soc_percent: float
    voltage_v: float  # highest measured terminal voltage in the window
    delivery_w: float
    oldest: float  # timestamp of the oldest contributing reading

    def __post_init__(self) -> None:
        _finite_fields(self)
        _require(
            all(type(getattr(self, f.name)) in (int, float) for f in fields(self))
            and 0 <= self.soc_percent <= 100
            and 40 <= self.voltage_v <= 60
            and self.delivery_w > 0
            and self.oldest >= 0,
            "Invalid outlook return evidence",
        )


@dataclass(frozen=True)
class OutlookBridge:
    """Metered storage change since the preceding stable supply window."""

    began_at: float
    stored_wh: float
    remaining_wh: float
    charging: bool
    delta_wh: float
    start_soc_percent: float
    # Fixed after the 24 V rail has returned and the stored gain starts draining.
    drain_started_at: float | None = None

    def __post_init__(self) -> None:
        _finite_fields(self)
        _require(
            all(
                type(getattr(self, f.name)) in (int, float)
                for f in fields(self)
                if f.name not in ("charging", "drain_started_at")
            )
            and (
                self.drain_started_at is None
                or (
                    type(self.drain_started_at) in (int, float)
                    and self.began_at <= self.drain_started_at
                )
            )
            and type(self.charging) is bool
            and self.began_at >= 0
            and 0 <= self.start_soc_percent <= 100
            and 0 <= self.remaining_wh <= self.stored_wh
            and self.delta_wh <= self.remaining_wh + 1e-6,
            "Invalid outlook bridge",
        )


@dataclass(frozen=True)
class SupplyEstimate:
    """Conditional display scenario. Never a source of dispatch permission."""

    captured_at: float
    observed_seconds: float
    valid_until: float
    power_w: float  # residual discharge after AC and hardware caps
    episode_start: float
    grid_import_w: float
    grid_setpoint_w: float
    kind: Literal["estimate", "reference"] = "estimate"
    support_bands: tuple[OutlookSupportBand, ...] = ()
    # Independent PSU evidence is bounded in both power and elapsed time.
    # Older recordings rely on the grid margin and have no such reference.
    reference_w: float | None = None
    return_evidence: OutlookReturnEvidence | None = None
    bridge: OutlookBridge | None = None
    # Short startup window backed by a previously qualified observation.
    provisional: bool = False
    # A distinct full-window observation, never interchangeable with a
    # startup reference or a grid-gap continuation at publication.
    low_draw: bool = False

    def __post_init__(self) -> None:
        _finite_fields(self)
        if self.kind == "reference":
            _require(
                self.reference_w is not None
                and all(
                    type(value) in (int, float)
                    for value in (
                        self.captured_at,
                        self.observed_seconds,
                        self.valid_until,
                        self.power_w,
                        self.episode_start,
                        self.grid_import_w,
                        self.grid_setpoint_w,
                        self.reference_w,
                    )
                )
                and self.reference_w >= 0
                and self.observed_seconds
                <= self.captured_at - self.episode_start + 1e-6,
                "Invalid supply reference",
            )
        else:
            _require(
                self.kind == "estimate" and self.reference_w is None,
                "Invalid supply estimate kind or reference",
            )
        _require(
            0 <= self.episode_start <= self.captured_at <= self.valid_until
            and self.power_w >= 0
            and self.observed_seconds >= 0
            and type(self.provisional) is bool
            and type(self.low_draw) is bool
            and (
                not self.low_draw
                or (self.kind == "estimate" and self.return_evidence is None)
            )
            and (
                not self.provisional
                or (self.kind == "reference" and self.return_evidence is not None)
            )
            and (
                self.return_evidence is None
                or isinstance(self.return_evidence, OutlookReturnEvidence)
            )
            and isinstance(self.support_bands, tuple)
            and (
                self.bridge is None
                or (
                    isinstance(self.bridge, OutlookBridge)
                    and self.kind == "reference"
                    and self.return_evidence is not None
                    and self.bridge.began_at <= self.captured_at
                    and (
                        self.bridge.drain_started_at is None
                        or self.bridge.drain_started_at <= self.captured_at
                    )
                )
            )
            and all(
                isinstance(band, OutlookSupportBand) for band in self.support_bands
            ),
            "Invalid supply estimate",
        )


def validate_runtime_ids(
    loads: tuple[SurplusLoadState, ...],
    appliances: tuple[ApplianceRun, ...],
    cascades: tuple[CascadeRuntimeState, ...],
) -> None:
    """Reject ambiguous observations before summing runs or indexing by ID."""
    for label, ids in (
        ("load state", [load.load_id for load in loads]),
        ("appliance run", [run.appliance_id for run in appliances]),
        ("cascade state", [state.cascade_id for state in cascades]),
    ):
        _require(
            all(ids) and len(ids) == len(set(ids)), f"Invalid or duplicate {label} IDs"
        )


@dataclass(frozen=True)
class PlanInputs:
    """Everything a planning run needs, assembled by series.build_slots()."""

    now: datetime
    start_soc_percent: float
    slots: tuple[HourSlot, ...]
    load_states: tuple[SurplusLoadState, ...] = ()
    appliance_runs: tuple[ApplianceRun, ...] = ()
    cascade_runtime_states: tuple[CascadeRuntimeState, ...] = ()
    # Historical observation reference only. Retained for old recordings;
    # neither AC preparation nor protection may depend on this ledger.
    reserve_hold_soc_percent: float | None = None
    market_prices: tuple[MarketPrice, ...] = ()
    consumption_uncertainty: ConsumptionUncertaintySnapshot | None = None
    recharge_required_ac_wh: tuple[float, ...] = ()
    soc_coordinate: SocCoordinateSnapshot | None = None
    psu_delivery: tuple[PsuDeliverySnapshot, ...] = ()
    # Captured daily kWh whose positive synthetic PV contributed to this HA plan.
    # None preserves replay of older records and stand-alone core callers.
    pv_daily_credit: tuple[tuple[date, float], ...] | None = None
    pv_hourly_used: bool = False
    psu48_supply: Psu48SupplyEvidence | None = None
    supply_estimate: SupplyEstimate | None = None

    def __post_init__(self) -> None:
        _require(
            self.soc_coordinate is None
            or isinstance(self.soc_coordinate, SocCoordinateSnapshot),
            "Invalid SOC coordinate snapshot",
        )
        _require(
            isinstance(self.psu_delivery, tuple)
            and all(
                isinstance(snapshot, PsuDeliverySnapshot)
                for snapshot in self.psu_delivery
            ),
            "Invalid PSU delivery snapshots",
        )
        _require(
            self.psu48_supply is None
            or isinstance(self.psu48_supply, Psu48SupplyEvidence),
            "Invalid PSU 48 V supply evidence",
        )
        _require(
            self.supply_estimate is None
            or isinstance(self.supply_estimate, SupplyEstimate),
            "Invalid conditional PSU supply estimate",
        )
        _require(0 <= self.start_soc_percent <= 100, "Start SOC must be in [0, 100]")
        _require(
            not self.recharge_required_ac_wh
            or len(self.recharge_required_ac_wh) == len(self.slots),
            "Required AC must align with slots",
        )
        _require(
            all(
                isfinite(value) and value >= 0 for value in self.recharge_required_ac_wh
            ),
            "Required AC must be finite and nonnegative",
        )
        validate_runtime_ids(
            self.load_states, self.appliance_runs, self.cascade_runtime_states
        )
        for previous, current in zip(self.slots, self.slots[1:], strict=False):
            _require(
                (current.start.tzinfo is None) == (previous.start.tzinfo is None)
                and current.instant > previous.instant
                and current.instant >= previous.end_instant,
                "Slot starts must be strictly ordered and intervals must not overlap",
            )
        for previous_price, current_price in zip(
            self.market_prices, self.market_prices[1:], strict=False
        ):
            _require(
                current_price.start.timestamp() >= previous_price.end.timestamp(),
                "Market price intervals must not overlap",
            )
        _finite_fields(self)

    def covers_run(self, duration_h: float) -> bool:
        """A missing interval cannot count towards a start-now commitment."""
        cursor = self.now.astimezone(UTC) if self.now.tzinfo else self.now
        end = cursor + timedelta(hours=duration_h)
        for slot in self.slots:
            if slot.instant != cursor:
                return False
            cursor = slot.end_instant
            if cursor >= end:
                return True
        return False


@dataclass(frozen=True)
class SwitchingInterval:
    """Planned switch states on [start, end), not measured device feedback."""

    start: datetime
    end: datetime
    inverter_on: bool
    support_dc24: bool
    support_dc48: bool


@dataclass(frozen=True)
class DCDeficitInterval:
    """Unserved DC on one physical simulation interval, never measured usage."""

    start: datetime
    end: datetime
    unserved_dc_wh: float

    def __post_init__(self) -> None:
        _require(
            (self.start.tzinfo is None) == (self.end.tzinfo is None),
            "DC deficit timestamps must share timezone awareness",
        )
        start = self.start.astimezone(UTC) if self.start.tzinfo else self.start
        end = self.end.astimezone(UTC) if self.end.tzinfo else self.end
        _require(end > start, "DC deficit interval must have positive duration")
        _require(self.unserved_dc_wh >= 0, "unserved_dc_wh must be nonnegative")
        _finite_fields(self)


@dataclass(frozen=True)
class HourFlows:
    """Energy flows of one simulated slot."""

    soc_start_percent: float
    soc_end_percent: float
    grid_import_wh: float
    grid_export_wh: float
    battery_charge_wh: float
    battery_discharge_wh: float
    inverter_on: bool
    inverter_output_wh: float
    extra_ac_wh: float  # surplus loads scheduled in this slot
    support_dc24: bool
    support_dc48: bool
    # F-N3 two-bus diagnostics (docs/DC_TOPOLOGY.md); 0 under neutral defaults.
    psu48_delivered_wh: float = 0.0  # PSU energy actually put on the 48 V bus
    psu24_delivered_wh: float = 0.0  # rail energy served from the grid PSU
    dcdc_input_wh: float = 0.0  # bus energy the DC/DC drew to feed the rail
    dcdc_loss_wh: float = 0.0
    unserved_dc_wh: float = 0.0  # rail demand above the active source's cap
    gate_open: bool = False  # 48 V supply permitted by the physical balance
    # F-FEEDIN: booked early feed-in actually served from this slot's PV
    # surplus (after clamping), so the export composition stays traceable
    # (natural vs. pre-shifted). 0 under neutral defaults.
    feedin_wh: float = 0.0
    support_mode: str = "battery"
    support_dc24_start: bool = False
    support_dc48_start: bool = False
    inverter_start: bool = False
    # New diagnostics append to the positional contract; old records default to zero.
    psu48_battery_charge_wh: float = 0.0
    reserve_preparation_start: datetime | None = None
    reserve_ceiling_percent: float = 0.0
    reserve_dc_ceiling_percent: float = 0.0
    inverter_limit_w: float = 0.0
    # Retain sub-hour decisions before hourly energy aggregation loses edges.
    switching_schedule: tuple[SwitchingInterval, ...] = ()
    # None = legacy evidence unavailable; () = physically deficit-free.
    # Sparse intervals retain the five-minute placement lost by hourly sums.
    dc_deficit_intervals: tuple[DCDeficitInterval, ...] | None = None
    # None preserves the unsaldiert accounting of pre-0.56 recordings.
    # New simulations book only PSU intake not covered by simultaneous PV.
    psu_grid_import_wh: float | None = None
    # First-step intent survives a voltage-gated OFF, so live voltage can
    # restore support without inventing a new economic permission.
    support_dc48_requested: bool | None = None
    # Preserve within-slot protection evidence across aggregation.
    interior_min_soc: float | None = None
    load_grid_deficit: bool = False
    load_prefixes: tuple[tuple[float, float], ...] = ()

    # Earliest physical maximum and the non-uniform delivered feed-in profile.
    interior_max_soc: float | None = None
    peak_after_hours: float | None = None
    feedin_segments: tuple[tuple[float, float], ...] = ()

    # End offset (h), import/export (W), inverter state. None marks older
    # recordings without subslot evidence, () a single uniform step.
    grid_segments: tuple[tuple[float, float, float, bool], ...] | None = None
    # Display only, before a slot total erases a supply change. Each tuple
    # contains elapsed hours, stored Wh and withdrawn Wh at the battery.
    _battery_segments: tuple[tuple[float, float, float], ...] = field(
        default=(), compare=False, repr=False, metadata={"record": False}
    )

    @property
    def maximum_soc(self) -> float:
        return (
            self.soc_end_percent
            if self.interior_max_soc is None
            else max(self.interior_max_soc, self.soc_end_percent)
        )

    @property
    def minimum_soc(self) -> float:
        return (
            self.soc_end_percent
            if self.interior_min_soc is None
            else min(self.interior_min_soc, self.soc_end_percent)
        )


ReserveDecisionReason = Literal[
    "no_preparation_needed",
    "soc_coordinate_hold",
    "pv_headroom_preparation",
    "dc_support_protection",
    "dc_reserve_holding",
    "dc_pv_supply",
    "dc_market_supply",
    "dc_priority",
    "manual_support",
    "no_ac_demand",
]


@dataclass(frozen=True)
class EconomicInterval:
    start: datetime
    end: datetime
    eur_per_mwh: float
    avoided_import_wh: float
    allocated_battery_wh: float = 0.0
    avoided_total_grid_import_wh: float = 0.0


@dataclass(frozen=True)
class JointTargetDiagnostic:
    """Observed candidate outcomes, never an exhaustive feasibility claim."""

    start: datetime
    end: datetime
    eur_per_mwh: float
    variant: str
    attempted: int = 0
    local_rejections: tuple[tuple[str, int], ...] = ()
    proof_rejections: tuple[tuple[str, int], ...] = ()
    proved_improvements: int = 0
    not_searched: bool = True


@dataclass(frozen=True)
class JointDispatchSummary:
    """Immutable proof summary; absent in recordings predating joint dispatch."""

    joint_status: str
    joint_budget_wh: float
    unavoidable_dc_draw_wh: float | None
    joint_validations: int = 0
    joint_rejection_reasons: tuple[str, ...] = ()
    economic_intervals: tuple[EconomicInterval, ...] = ()
    economic_daily_hours: tuple[tuple[str, float], ...] = ()
    reference_grid_import_wh: float = 0.0
    actual_grid_import_wh: float = 0.0
    reference_grid_export_wh: float = 0.0
    actual_grid_export_wh: float = 0.0
    reference_end_soc_percent: float = 0.0
    actual_end_soc_percent: float = 0.0
    reference_battery_draw_wh: float = 0.0
    actual_battery_draw_wh: float = 0.0
    joint_shifted_wh: float = 0.0
    target_diagnostics: tuple[JointTargetDiagnostic, ...] = ()
    target_diagnostics_truncated: bool = False


@dataclass(frozen=True)
class ReserveDecision:
    """Current physical reserve decision shared by replay and HA diagnostics.

    Headroom and unavoidable export describe the simulated PV scenario within
    the binding horizon: expected PV plus bounded uncertainty for live planning,
    explicit lower/upper scenarios for offline comparisons. No fixed SOC target.
    """

    preparation_horizon_end: datetime
    inverter_limit_w: float
    headroom_wh: float
    unavoidable_export_wh: float
    reason: ReserveDecisionReason
    # Current stored energy reserved for DC and future solar preparation.
    live_ac_floor_percent: float = 100.0
    # A better measured opportunity may consume only already planned AC energy
    # before the next net PV recharge. None means there is no such opportunity.
    live_ac_override_demand_w: float | None = None
    live_ac_override_floor_percent: float = 100.0
    market_ranking_reason: str = "load_priority_no_prices"
    dc_budget_wh: float = 0.0
    dc_shifted_wh: float = 0.0
    joint: JointDispatchSummary | None = None
    recharge: RechargeSummary | None = None
    market_dc24_target: bool | None = None


@dataclass(frozen=True)
class Trajectory:
    """Result of simulating one policy over all slots."""

    flows: tuple[HourFlows, ...]
    total_import_wh: float
    total_export_wh: float
    end_soc_percent: float
    reserve_decision: ReserveDecision | None = None
    # Ephemeral exact transfer intervals for nominal settlement. They never
    # affect acceptance comparisons, recharge fingerprints or recordings.
    _dispatch: tuple[tuple[tuple[HourSlot, HourFlows, float], ...], ...] = field(
        default=(), compare=False, repr=False, metadata={"record": False}
    )

    # Only a conditional display trajectory can depend on the pre-charge
    # observation. HA rechecks that evidence before publishing such a plan.
    return_support_used: bool = False
    # First planned transfer for which the estimate actually used a return.
    bridge_start: float | None = None

    @property
    def min_soc_percent(self) -> float:
        if not self.flows:
            return self.end_soc_percent
        return min(f.minimum_soc for f in self.flows)

    @property
    def max_soc_percent(self) -> float:
        if not self.flows:
            return self.end_soc_percent
        return max(f.maximum_soc for f in self.flows)


@dataclass(frozen=True)
class StorageDiagnostics:
    """Immutable evidence: deficit/day-end are stored Wh, charge totals AC Wh."""

    target_soc_percent: float
    initial_deficit_wh: float
    recovery_planned_wh: float
    topup_planned_wh: float
    capacity_wh: float = 0.0
    day_end_energy_wh: tuple[tuple[date, float], ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class LoadPlan:
    """Planned activation for one surplus load."""

    load_id: str
    schedule: tuple[bool, ...]  # per slot: run_hours[i] > 0
    planned_energy_wh: float
    # One entry per activation decision, for transparency/diagnostics:
    # (start slot, covered slot count, pass number, booked energy Wh).
    # Pass 1 = direct surplus, pass 2 = preemptive ("zielbasiert",
    # energy-limited only), pass 3 = pre-drain block (continuous loads,
    # exactly one entry — F-PREDRAIN-BLOCK).
    allocations: tuple[tuple[int, int, int, float], ...] = ()
    # Planned RUN HOURS actually booked in each slot (F-SUBHOUR): a
    # non-energy-limited load may run only a sub-hour fraction of a slot
    # (a multiple of min_runtime_min), so `schedule` alone (a bool) can no
    # longer express the committed duration the executor must deliver. Same
    # length/indexing as `schedule`; schedule[i] == (run_hours[i] > 0).
    # Empty () means "not populated" (legacy callers) -> treat as whole slots.
    run_hours: tuple[float, ...] = ()
    # Explain-plan (F-PLANNER-HONESTY R12): one terse English string per entry
    # of `allocations`, same order — why the planner accepted that booking.
    # Empty default keeps every legacy constructor valid; consumers must not
    # assume it is populated.
    reasons: tuple[str, ...] = ()
    managed_by_cascade: bool = False
    # First hard-gate rejection per attempted start; retained as evidence of
    # the attempted candidate, not as a claim that all alternatives failed.
    rejected_candidates: tuple[tuple[int, str], ...] = ()
    storage: StorageDiagnostics | None = None

    @property
    def active_now(self) -> bool:
        return bool(self.schedule) and self.schedule[0]

    def active_run_hours(self, durations: tuple[float, ...] | None = None) -> float:
        """Contiguous planned run length (h) from slot 0 (F-SUBHOUR R7).

        The total on-time the executor should deliver for the CURRENT
        activation: the run hours over the unbroken REAL-TIME block starting at
        slot 0. A run in slot i is contiguous with slot i+1 only if it fills
        slot i to its boundary (``_spread_energy`` always fills an earlier slot
        before spilling, so ``run_hours[i] < duration[i]`` means the run ENDS
        inside slot i — e.g. a 30-min cap in a full hour with the next hour
        separately scheduled). ``durations`` gives the per-slot hour lengths
        (slot 0 may be a partial hour); the block therefore terminates at the
        first slot not filled to its own duration. Without ``durations`` the
        legacy whole-slot fallback counts contiguous scheduled slots."""
        if not self.schedule or not self.schedule[0]:
            return 0.0
        total = 0.0
        for idx, on in enumerate(self.schedule):
            if not on:
                break
            if self.run_hours and idx < len(self.run_hours):
                rh = self.run_hours[idx]
                total += rh
                if (
                    durations is not None
                    and idx < len(durations)
                    and rh < durations[idx] - 1e-9
                ):
                    break  # run ends inside this slot -> real-time block ends
            else:
                total += 1.0
        return total


@dataclass(frozen=True)
class PlanResult:
    """Accepted dispatch and, when qualified, its nominal operating forecast."""

    threshold_percent: float
    inverter_on: bool  # raw policy for slot 0 (hysteresis applied by caller)
    trajectory: Trajectory
    load_plans: tuple[LoadPlan, ...]
    appliance_windows: Mapping[str, bool]
    support_dc24_now: bool
    support_dc48_now: bool
    grid_import_kwh: float
    grid_export_kwh: float
    lost_surplus_kwh: float  # export remaining after load allocation
    min_soc_percent: float
    max_soc_percent: float
    hours_to_max_soc: float
    # --- F-PREDRAIN diagnostics (docs/F-PREDRAIN.md §3.5, WP2) ---
    # Simulated grid import the load allocation added over the no-loads base
    # (>= 0 clamp). Since F-STRICT-SURPLUS R1 this is NOT a trade for rescued
    # export — it is bounded by the absolute IMPORT_ARTIFACT_SLACK_WH (50 Wh),
    # so a default-param night pre-drain reads up to ~50 Wh here (the standby
    # artifact riding the slack), NOT 0.0.
    import_trade_used_wh: float = 0.0
    # Min SOC of the final accepted series under the alpha stress sim, or None
    # when alpha == 1.0 (stress gate off).
    stressed_min_soc_percent: float | None = None
    # Per calendar day (ISO date -> local hour): the last "strong PV" slot of
    # that day's absorption window (F4). Empty when no day has strong PV.
    pv_window_ends: Mapping[str, int] = field(default_factory=dict)
    # End of the merge-bounded threshold horizon (F-NIGHT-RESCUE R7): the T*
    # scan was truncated at this time because the battery is provably full and
    # clipping there even under the stressed PV. None = full-horizon scan.
    threshold_horizon_end: datetime | None = None
    # Stressed export summed over the selected contiguous full-battery episode.
    # This drives the continuous terminal-credit ramp even when the 250 Wh
    # truncation edge is not reached, and explains a null horizon diagnostic.
    threshold_merge_margin_wh: float = 0.0
    # Per calendar day (ISO date -> Wh): the export the load allocation
    # PREVENTED that day (F-STRICT-SURPLUS R4) — max(0, base_export -
    # alloc_export), both simulated WITHOUT support so even a manually fixed
    # winter PSU cannot deflate the figure (base = no loads / no PSUs; alloc =
    # accepted loads / no PSUs). The counterfactual that makes "why is a load
    # running although SOC never reaches max?" answerable on the dashboard.
    prevented_export_by_day_wh: Mapping[str, float] = field(default_factory=dict)
    # --- F-FEEDIN early feed-in (docs/F-FEEDIN.md) ---
    # Planned feed-in power per slot (W, index-aligned with the slots): the
    # unavoidable residual export, pre-shifted into the morning surplus. Empty
    # () when the feature is disabled (neutral default) — a full-length zero
    # tuple when enabled but nothing was bookable.
    feedin_schedule_w: tuple[float, ...] = ()
    # Per calendar day (ISO date -> Wh): the feed-in actually booked that day
    # (shaped like `prevented_export_by_day_wh`; days without feed-in absent).
    feedin_by_day_wh: Mapping[str, float] = field(default_factory=dict)
    cascade_plans: tuple[CascadePlan, ...] = ()
    feedin_decisions: tuple[tuple[int, str], ...] = ()
    # Additive explanation of appliance_windows; absent in older recordings.
    appliance_advisories: Mapping[str, ApplianceAdvisory] = field(default_factory=dict)
    soc_coordinate: SocCoordinateSnapshot | None = None
    # The present legacy export window does not borrow from later days.
    feedin_current_day_proven: bool = False
    # Evidence can change the physical expectation along the accepted dispatch.
    # Keep the guard budgets, actuator decisions and reference on trajectory.
    operating_trajectory: Trajectory | None = None
    psu48_supply_until: float | None = None
    psu48_supply_end_soc: float | None = None
    psu48_supply_stop_reason: str | None = None
    estimated_trajectory: Trajectory | None = None
    estimate_until: float | None = None
    estimate_end_soc: float | None = None
    estimate_stop: str | None = None

    def __post_init__(self) -> None:
        # Copy first: retained caller dictionaries cannot mutate a published plan.
        for name in (
            "appliance_windows",
            "pv_window_ends",
            "prevented_export_by_day_wh",
            "feedin_by_day_wh",
            "appliance_advisories",
        ):
            object.__setattr__(self, name, MappingProxyType(dict(getattr(self, name))))
