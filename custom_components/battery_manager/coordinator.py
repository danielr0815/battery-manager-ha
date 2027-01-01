"""Data update coordinator for the Battery Manager integration."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Coroutine, Mapping, Sequence
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    Context,
    Event,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import (
    HomeAssistantError,
    UnsupportedStorageVersionError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import (
    actor_dispatch,
    feedin_actuation,
    feedin_control,
    grid_charge,
    grid_storage,
    load_decision,
    plan_publication,
    planning_cycle,
    power_calibration,
    realized_surplus,
    runtime_restore,
    system_config,
)
from .actor_ownership import (
    COLLISION_OWNER,
    LOAD_ACTOR_KEYS,
    SUPPLY_OWNER,
    actor_claims,
    actor_conflicts,
    blocked_load_ids,
    command_allowed,
)
from .appliance_learning import (
    ApplianceLearning,
    appliance_source,
    apply_appliance_source_health,
    duration_hours,
    measurement,
    observation_block,
    program_name,
)
from .appliance_runtime import ApplianceRuntime, PlanningSignature
from .cascade_manager import CascadeManager
from .const import (
    APPLIANCE_DETECTION_MAX_DROPOUT_MIN,
    APPLIANCE_RUNNING_STATES,
    CONF_APPLIANCE_DETECTION_ENTITY,
    CONF_APPLIANCE_ENERGY_ENTITY,
    CONF_APPLIANCE_OFF_THRESHOLD_W,
    CONF_APPLIANCE_POWER_ENTITY,
    CONF_APPLIANCE_POWER_THRESHOLD_W,
    CONF_APPLIANCE_PROGRAM_ENTITY,
    CONF_APPLIANCE_REMAINING_TIME_ENTITY,
    CONF_APPLIANCE_RUN_ENERGY_WH,
    CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY,
    CONF_APPLIANCE_SUPPLY_SWITCH,
    CONF_APPLIANCE_TOTAL_TIME_ENTITY,
    CONF_BATTERY_CELLS_SERIES,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_BUFFER_MAX_PERCENT,
    CONF_BUFFER_MIN_PERCENT,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_DCDC_SWITCH,
    CONF_EXPORT_METER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_FEEDIN_ENABLED,
    CONF_FEEDIN_MIN_SOC,
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC,
    CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC,
    CONF_HOUSE_SOC_STALE_EDGE_PERCENT,
    CONF_HOUSE_SOC_STALE_MID_PERCENT,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_AVAILABILITY_ENTITY,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_ENTITY,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_INPUT_POWER_ENTITY,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_POWER_WARNING_DWELL_MIN,
    CONF_LOAD_POWER_WARNING_PCT,
    CONF_LOAD_REQUIRE_POWER_FEEDBACK,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_TANK_FULL_RUNTIME_MIN,
    CONF_PSU48_CTRL_LOG_ONLY,
    CONF_PSU48_OFF_VOLTAGE_V,
    CONF_PSU48_ON_VOLTAGE_V,
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_MODE,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    CONF_WARNING_NOTIFY_ON_RESOLVE,
    CONF_WARNING_NOTIFY_TARGETS,
    DC48_CTRL_DWELL_OFF_S,
    DC48_CTRL_DWELL_ON_S,
    DC48_CTRL_FAILSAFE_MIN,
    DC48_CTRL_VOLTAGE_MAX,
    DC48_CTRL_VOLTAGE_MIN,
    DEBOUNCE_SECONDS,
    DEFAULT_CONFIG,
    DEFAULT_LOAD_CONFIG,
    DOMAIN,
    FEEDIN_BOOKING_STORE_KEY,
    FEEDIN_MANUAL_GRACE_S,
    FEEDIN_SETPOINT_EXPORT_SIGN,
    FREEZE_STALE_HOURS,
    HOUSE_SOC_STALE_CHECK_MAX_PERCENT,
    HOUSE_SOC_STALE_CHECK_MIN_PERCENT,
    HOUSE_SOC_STALE_POWER_W,
    INITIAL_UPDATE_INTERVAL_SECONDS,
    LATCH_HOLD_OVERPOWER_FACTOR,
    LIVE_AC_POWER_KEYS,
    LOAD_RUNTIME_MIN_W,
    LOAD_RUNTIME_TICK_MAX_S,
    LOAD_SOC_CACHE_MAX_AGE_HOURS,
    MAX_HISTORICAL_FORECAST_AGE_HOURS,
    MAX_HISTORICAL_SOC_AGE_HOURS,
    OPERATION_POWER_SOURCES,
    POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S,
    POWER_CALIBRATION_JUMP_FRACTION,
    POWER_CALIBRATION_MAX_TOTAL_S,
    POWER_CALIBRATION_MIN_MEASURE_S,
    POWER_CALIBRATION_MIN_SAMPLE_INTERVAL_S,
    POWER_CALIBRATION_MIN_SAMPLES,
    POWER_CALIBRATION_POLL_S,
    POWER_CALIBRATION_START_WAIT_S,
    PREDRAIN_BLOCK_LOG_ENERGY_WH,
    PREDRAIN_BLOCK_LOG_RATE_LIMIT_MIN,
    PREDRAIN_BLOCK_LOG_SHIFT_MIN,
    PREDRAIN_BLOCK_STABLE_MINUTES,
    PREDRAIN_BLOCK_STABLE_PLANS,
    PV_CURVE_AC_ETA_MIN,
    PV_FORECAST_MODE_AUTO,
    PV_FORECAST_MODE_DAILY,
    PV_FORECAST_MODE_HOURLY,
    REALIZED_ENERGY_UNIT_FACTORS_WH,
    REC_FLICKER_CONTINUATION_MIN,
    REC_FLICKER_MAX_CONTINUATIONS,
    REC_FLICKER_PINGPONG_WINDOW_MIN,
    STALE_LOAD_SHED_HOURS,
    STALE_LOAD_SOC_MIN,
    STANDBY_FRACTION,
    STARTUP_RETRY_ATTEMPTS,
    STARTUP_SOC_GRACE_S,
    STORAGE_VERSION,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
    SUPPORT_HANDOVER_STORE_KEY,
    SUPPORT_SWITCH_FAIL_ALERT,
    TANK_LEARN_SAMPLES,
    TANK_WARN_LEAD_MIN,
    UPDATE_INTERVAL_SECONDS,
)
from .coordinated_supply import (
    capture_supply_request,
    execute_coordinated_support,
    protection_targets,
    reconcile_supply_feedback,
)
from .core import (
    DAY_TYPE_ABSENCE,
    ApplianceRun,
    CascadeRuntimeState,
    PlanInputs,
    PlanResult,
    PVParams,
    SurplusLoadState,
    SystemConfig,
    aggregate_hours,
    build_slots,
    plan,
    power_learning,
    profile_value,
    quantile_band_slots,
    slot_starts,
)
from .core.forecast_hours import HourlyForecast
from .core.live_ac import LIVE_AC_PLAN_MAX_AGE_S
from .core.model import (
    ConsumptionUncertaintyInterval,
    ConsumptionUncertaintySnapshot,
    SocCoordinateSnapshot,
)
from .core.series import fixed_local_time
from .core.support import support_state
from .daily_pv import DailyPVCache, forecast_energy_wh
from .dc24_stability import Dc24Stability
from .elapsed_time import elapsed, instant
from .execution import execution_attributes, load_execution
from .feedin_actuation import FeedInStop as _FeedInStop
from .feedin_actuation import FeedInWrite as _FeedInWrite
from .history_profile import ProfileLearner
from .live_ac import LiveACRuntime
from .load_actuation import (
    LOAD_RETRY_INTERVAL_S,
    ActorRequest,
    CalibrationBinding,
    LoadAction,
    LoadOnEdge,
    bind_coordinate_request,
    cleanup_grid_stop,
    confirm_state,
    confirms_load_on,
    coordinate_request_current,
    coordinate_request_revoked,
    execute_load_switching,
    input_diagnostics,
    reconcile_feedback,
    reject_foreign_load_on,
    remember_displaced_start,
    restore_confirmed_load_runs,
)
from .load_safety import (
    POWER_MEASUREMENT_MAX_AGE_SECONDS,
    GridStopEvidence,
    availability_reported,
    await_independent_stops,
    load_sources_available,
    queue_unavailable_load_stop,
    start_blocked,
)
from .localization import message
from .market import price_entity, read_prices
from .net_discharge import grid_measurement_health
from .operating_quality import OperatingQuality
from .operation_recorder import OperationRecorder
from .plan_health import PlanAuthority, PlanHealth, RejectedPlan
from .plan_output import daily_surplus_breakdown
from .planning import (
    PLANNING_LATE_RETRY_S,
    PLANNING_MIN_REPLAN_SPACING_S,
    PLANNING_SOC_TOLERANCE_PERCENT,
    PlanningRunner,
    feedin_inputs,
    planning_boundary,
    source_plan_expiry,
)
from .planning_cycle import (
    ConsumptionProfileInput,
    ControlDecision,
    CyclePlan,
    Snapshot,
)
from .presence import PresenceController
from .rail_feedback import RAIL_FEEDBACK_KEYS, RailFeedback, valid_binding
from .rail_transfer import GRID_REPORT_MAX_AGE as _GRID_REPORT_MAX_AGE
from .rail_transfer import RailOverlap
from .rail_transfer import grid_report_value as _grid_report_value
from .rail_transfer import inverter_report_confirms as _inverter_report_confirms
from .reserve_runtime import (
    RESERVE_POLICY_VERSION,
    ReserveRuntime,
)
from .runtime_persistence import persistent_payload
from .runtime_restore import _stored_wh as _stored_wh
from .runtime_store import RuntimeStore as _RuntimeStore
from .source_health import (
    power_zero_after,
    soc_percent,
    soc_source_sleeping,
    soc_unit_valid,
    source_health,
)
from .source_phases import SourcePhases
from .supply_forecast import read_supply_evidence
from .system_config import ordered_load_subentries as ordered_load_subentries
from .voltage_gate import CoordinatePlanChanged, VoltageGateRuntime, requested_dc48

_profile_sources = plan_publication.profile_sources


if TYPE_CHECKING:
    from .device_control import PendingOutput

_LOGGER = logging.getLogger(__name__)

# Each channel may independently provide its AC-side version of the curve.
_WH_PERIOD_ATTRS = (
    ("wh_period", "wh_period_ac"),
    ("wh_period_p10", "wh_period_ac_p10"),
    ("wh_period_p90", "wh_period_ac_p90"),
)


class PvPlanningEvidenceLost(RejectedPlan):
    """A PV forecast used to authorize this calculation has become unavailable."""


@dataclass(frozen=True)
class _PvEvidenceCheck:
    inputs: PlanInputs
    pv: PVParams
    mode: str
    bindings: tuple[str, str, str]
    publications: tuple[State | None, ...]
    totals: tuple[float | None, ...]
    checked_at: datetime
    expires: datetime


def effective_config(entry: ConfigEntry) -> dict[str, Any]:
    """Resolve defaults consistently for startup and live option comparison."""
    stored = {**entry.data, **entry.options}
    # Coordinated installations default to active unless explicitly disabled.
    stored.setdefault(
        CONF_RESERVE_MODE, "active" if stored.get(CONF_INVERTER_LIMIT_ENTITY) else "off"
    )
    return {**DEFAULT_CONFIG, **stored}


class BatteryManagerCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Reads inputs, runs the core planner, applies hysteresis and switching."""

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, *, defer_startup: bool = False
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            # F-EXECUTOR-GUARDS R10: pass the entry explicitly — newer HA cores
            # hard-error on the implicit ContextVar lookup (report_usage).
            config_entry=entry,
            update_interval=timedelta(seconds=INITIAL_UPDATE_INTERVAL_SECONDS),
        )
        # Alias kept deliberately (R10): the code base reads `self.entry`
        # everywhere; `self.config_entry` is the base-class attribute.
        self.entry = entry
        self.raw_config = effective_config(entry)
        self.grid_storage = grid_storage.StorageControl()
        self.grid_charge = grid_charge.GridCharge(self)
        # Single source of truth for the version, set from manifest.json in
        # async_setup_entry (the device sw_version — avoids a hard-coded
        # constant drifting from the manifest).
        self.integration_version: str | None = None

        # Input caching for graceful degradation
        self._last_valid_soc: float | None = None
        self._last_soc_update: datetime | None = None
        self._daily_pv = DailyPVCache()
        # D-A8 stage 2 fail-safe (data-loss load shed): start of the current
        # continuous data loss (persisted — the 2 h budget must survive a
        # restart) and the shed latch (also persisted: the shed fires ONCE per
        # outage episode, not again after every restart during it; recovery
        # clears both). The background task handle lets unload cancel it.
        self._data_stale_since: datetime | None = None
        self._stale_shed_active = False
        self._stale_shed_pending: set[str] = set()
        self._load_actor_requests: dict[str, ActorRequest] = {}
        self._load_on_edges: dict[str, LoadOnEdge] = {}
        self._pause_tasks: dict[str, asyncio.Task] = {}
        self._stale_shed_task: asyncio.Task | None = None
        self._shed_groups: set[asyncio.Task[None]] = set()
        self._shedding_loads: set[str] = set()
        # House-SOC stale watchdog (energy-based, banded sibling of the G2
        # load guard): evidence tuple (frozen value, last accumulation time,
        # accumulated battery throughput in Wh) while power flow is measured
        # or expected, and the latch (frozen value, for the unlatch compare +
        # log). A configured live house-battery power sensor is the preferred
        # flow proof; the expected slot-0 battery flow of the last VALID plan
        # remains the compatibility fallback — see _update_house_soc_watchdog.
        # In-memory only (like G2): a restart re-accumulates the evidence.
        self._house_soc_frozen: tuple[float, datetime, float] | None = None
        self._house_soc_stale: float | None = None
        self._expected_battery_power_w: float | None = None
        # Hourly PV forecast (docs/F-PREDRAIN.md F1): merged offset-aware local hour -> Wh
        # map, cached with the same stale-fallback semantics as the daily state.
        # The ingestion mode is a system option (WP3); absent = the recommended
        # "auto" (hourly when present, else two-window). Read once here — an
        # options change reloads the entry and rebuilds the coordinator.
        self._pv_forecast_mode = self.raw_config.get(
            CONF_PV_FORECAST_MODE, PV_FORECAST_MODE_AUTO
        )
        # PER-ENTITY stale-cache (FIX-4): a cycle where one forecast entity is
        # unavailable must not clobber the merged map with a partial read. Each
        # entity keeps its own last-good (median, p10, p90, timestamp) — the
        # quantile bands (F-QUANTILE-BANDS R1) ride in the SAME cache entry so
        # a stale reuse can never pair fresh medians with other-day bands. The
        # merge reuses a cached entry within MAX_HISTORICAL_FORECAST_AGE_HOURS.
        self._pv_hourly_by_entity: dict[
            str,
            tuple[
                dict[datetime, float],
                dict[datetime, float],
                dict[datetime, float],
                datetime,
            ],
        ] = {}
        self._pv_hourly_reported_publications: dict[str, datetime] = {}
        self._pv_evidence_checks: dict[bool, _PvEvidenceCheck] = {}
        # FIX-10: state-change guard for the "hourly mode but no wh_period" warning.
        self._pv_hourly_empty_warned = False
        # Per-day PV source label ("hourly"/"two_window") for WP4 sensor exposure.
        self._pv_source_by_day: dict[str, str] = {}
        # FIX-11 + 7-day live audit 31.07.–07.08.2026: per pre-drain block
        # (load + block day) the last LOGGED booking (start, end, Wh) with its
        # log time. The raw (load, start, end) change-gate ratcheted with the
        # clock and the forecast — 4,196 INFO lines in 7 days (1,753 on
        # 08-04 ≈ 1/min). Now only MATERIAL changes log (see
        # _log_night_predrain), rate-limited per block.
        self._night_predrain_logged: dict[
            str, tuple[datetime, datetime, float, datetime]
        ] = {}

        # Hysteresis / switching state (docs/ALGORITHM.md D-A2)
        self._displayed_threshold: float | None = None
        self._inverter_recommendation = False
        self._last_inverter_switch: datetime | None = None
        self._reserve_runtime = ReserveRuntime()
        self.live_ac = LiveACRuntime(self)
        self._reserve_legacy_hold_sources: set[str] = set()
        self._reserve_diag: dict[str, Any] = {}
        self._coordinated_support_diag: dict[str, Any] = {}
        self._reserve_preparing = False
        self._reserve_inverter_limit_w: int | None = None
        self._support_state = {"dc24": False, "dc48": False}
        # Coordinated entries release the relay. Legacy entries retain the
        # force-on override and track external changes in _update_support_modes.
        self._support_manual = {"dc24": False, "dc48": False}
        self._support_handover_revision = 0
        self._support_handover_changes = {"dc24": 0, "dc48": 0}
        self._published_support_handover_revision = 0
        self._support_migration: dict[str, Any] = {}
        self._last_support_switch: datetime | None = None
        self._supply_actor_requests: dict[str, ActorRequest] = {}
        self._unconfirmed_dcdc_off: set[str] = set()
        self.source_phases = SourcePhases(self)
        self.dc24_stability = Dc24Stability(self)
        self.rail_feedback = RailFeedback(self)
        # Last commanded direction per PSU (for the late-confirmation
        # grace), pending unconfirmed activations, the level-triggered
        # DC/DC restore task, and the one-shot pre-0.6.5 adoption flag.
        self._last_support_cmd: dict[str, tuple[bool, datetime]] = {}
        self._legacy_native_off: dict[
            str, tuple[tuple[str | None, str | None], datetime]
        ] = {}
        self._legacy_manual_off: dict[str, datetime] = {}
        self._legacy_recovery_attempted: dict[
            str, tuple[tuple[str | None, str | None], datetime, datetime]
        ] = {}
        self._support_pending_confirm = {"dc24": False, "dc48": False}
        # True after we command a PSU OFF until we OBSERVE it reach 'off';
        # a lagging 'on' in that window is our own actuation catching up,
        # not an external override (distinguishes it from an operator ON
        # right after our OFF, where the device is seen off in between).
        self._support_pending_off = {"dc24": False, "dc48": False}
        # Support-actuator failure escalation (F7/U5): consecutive failed
        # switch operations in the support path; a repair issue + push is
        # raised at SUPPORT_SWITCH_FAIL_ALERT. In-memory only (like the G2/F4
        # guards): a restart re-accumulates within a few cycles.
        self._support_fail_count = 0
        self._support_fail_alerted = False
        self._dcdc_restore_task: asyncio.Task | None = None
        self._support_adopt_once = False
        # R2 voltage controller for the regulated manual 48 V PSU (v0.7.7):
        # while dc48 is in manual mode AND a battery-voltage sensor is
        # configured, the PSU is cycled by battery voltage with asymmetric
        # hysteresis instead of held permanently on. Continuous in-region
        # timers implement the ON/OFF dwell; a separate timer arms the
        # fail-safe when the reading is missing/implausible. The controller
        # never exits manual mode — only the R3 switch does (operator ans A).
        self._dc48_below_since: datetime | None = None
        self._dc48_above_since: datetime | None = None
        self._dc48_invalid_since: datetime | None = None
        self._dc48_ctrl_task: asyncio.Task | None = None
        # True while the PSU is off BECAUSE the R2 controller switched it off
        # (not the operator). Persisted so a config change that flips log_only
        # — which reloads the entry — cannot reinterpret a controller-caused
        # off as an operator wall-off and silently drop manual mode (answer A).
        self._dc48_ctrl_caused_off = False
        self._dc48_ctrl_diag: dict[str, Any] = {
            "active": False,
            "mode": "off",
            "decision": None,
            "reason": "idle",
            "voltage": None,
        }
        # 48 V gate calibration (F-N3 phase 3): SOC bracket where the real
        # battery voltage crosses the PSU output — helps pick gate_soc.
        self.voltage_gate = VoltageGateRuntime(self)
        self._gate_cal: dict[str, float | None] = {
            "below_max_soc": None,
            "above_min_soc": None,
        }
        self._switch_lock = asyncio.Lock()
        # Feed-in exclusively owns its helper through actor claims. A slow
        # helper or export booking cannot delay a protective DC/DC start.
        self._feedin_lock = asyncio.Lock()
        self._switch_task: asyncio.Task | None = None
        self._switch_startup_protection = False
        self._startup_supply_retry = False
        self._startup_supply_successor: (
            Callable[[], Coroutine[Any, Any, None]] | None
        ) = None
        self._assumed_state_warned = False
        # Entity-boundary ownership violations indicate an internal stale or
        # misrouted actor path.  Remember each shape so a ten-second retry loop
        # stays visible once without flooding the HA log indefinitely.
        self._cascade_actor_block_warned: set[tuple[str, str | None, bool]] = set()

        # Appliance run tracking and load power smoothing
        self._appliance_learning = ApplianceLearning()
        self._appliance_observed_idle: set[str] = set()
        self._appliance_started: dict[str, datetime] = {}
        # H1: keys restored from persistence get ONE restart-boundary staleness
        # check in _get_appliance_runs, so a run that finished during downtime
        # cannot pin a genuinely-new run at 0 remaining.
        self._appliance_started_restored: set[str] = set()
        # Dropout clock per appliance: a switched-off appliance takes its
        # integration offline for hours (2026-08-08 incident: the washer's
        # frontlader entities were unavailable 22:00 → 08:43 while a run
        # started unseen). After APPLIANCE_DETECTION_MAX_DROPOUT_MIN of
        # continuous dropout the run is treated as OFF (operator rule) —
        # shorter dropouts keep holding the latch (soak phases).
        self._appliance_dropout_since: dict[str, datetime] = {}
        self.appliances = ApplianceRuntime(self)
        # Robust planning-power estimation (docs/F-ROBUST-POWER.md): per load
        # a rolling buffer of ACCEPTED (timestamp, watts) samples — only
        # readings past the v0.6.2 standby bar while the load runs at BM's
        # request (the single gate; standby poisoning stays impossible). The
        # time-weighted windowed median in core/power_learning.py replaces
        # the former EMA/run-max pair after the 2026-07-18 818 W incident (a
        # 60 s compressor-restart transient was EMA-blended and frozen by the
        # run-max). Buffer lifecycle = the run; `_load_learned_power_w` is
        # the persisted write-through of the estimate an OFF load plans with.
        self._load_power_samples: dict[str, deque[tuple[datetime, float]]] = {}
        # Change-gated 3x-nominal estimate warning (sensor-lie observability;
        # deliberately no clamp — levels above nominal can be legitimate).
        self._load_power_overrun_warned: set[str] = set()
        self._load_learned_power_w: dict[str, float] = {}
        # F-POWER-CALIBRATION: one explicit operator probe may own a controlled
        # energy-limited load at a time. It deliberately bypasses the planner
        # and G4 (the operator authorised a bounded grid-powered measurement),
        # while the normal executor skips exactly that load. The active marker
        # is persisted so a clean restart can stop an interrupted probe before
        # the first plan. Samples/diagnostics are volatile; a failed or aborted
        # probe never changes the persisted learned value.
        self._load_power_calibration_id: str | None = None
        self._load_power_calibration_task: asyncio.Task | None = None
        self._load_power_calibration_binding: CalibrationBinding | None = None
        self._load_power_calibration_abort_requested = False
        self._load_power_calibration_restored: str | None = None
        self._load_power_calibration_release: set[str] = set()
        self._load_power_calibration_diag: dict[str, dict[str, Any]] = {}
        self._actuation_shutdown = False
        # Stale-SOC guard (F-EXECUTOR-GUARDS G2): evidence tuple (frozen value,
        # since) while actively charging above the standby bar, and the latch
        # (frozen value, for the log + unlatch compare). Persisted (7-day live
        # audit 2026-08-02: a coordinator reload dropped the F4 latch and the
        # recommendation duty-cycled a demonstrably unplugged device for
        # 110 min, ~225 Wh misbooked) — see _persistent_payload for the
        # downtime-safe clock semantics.
        self._load_soc_frozen: dict[str, tuple[float, datetime]] = {}
        self._load_soc_stale: dict[str, float] = {}
        # Telemetry-freeze watchdog (F4): per energy-limited load a reference
        # (soc, power, window_start, rec_seen) while SOC AND power sit EXACTLY
        # still, and the resulting stale latch. Persisted like G2 — the
        # precedence freeze ran 174.7 h; a reload must not rebuild the 6 h
        # evidence (FREEZE_STALE_HOURS) from zero.
        self._load_freeze_ref: dict[str, tuple[float, float, datetime, bool]] = {}
        self._load_freeze_stale: set[str] = set()

        # Charging-path control (docs/LOAD_CONTROL.md): SOC cache survives
        # sleeping devices and restarts; plug ownership implements the
        # configurable input-off policy.
        self._store = _RuntimeStore(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}", atomic_writes=True
        )
        # A blocked export disk write cannot serialize a protective KNX ON
        # retry, which has its own durable obligation in the main store.
        self._feedin_booking_store = _RuntimeStore(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{FEEDIN_BOOKING_STORE_KEY}.{entry.entry_id}",
            atomic_writes=True,
        )
        self._feedin_booking_generation = 0
        self._support_handover_store = Store[dict[str, list[str | None]]](
            hass,
            1,
            f"{DOMAIN}.{SUPPORT_HANDOVER_STORE_KEY}.{entry.entry_id}",
            atomic_writes=True,
        )
        self._load_soc_cache: dict[str, dict[str, Any]] = {}
        self._load_soc_observations: dict[str, dict[str, Any]] = {}
        self._load_plug_owned: dict[str, bool] = {}
        self._load_plug_owned_entities: dict[str, str] = {}
        self._load_input_on_since: dict[str, datetime] = {}
        self._load_action_generation: dict[str, int] = {}
        self._last_load_switch: dict[str, datetime] = {}
        self._plan_boundary_cancel: Callable[[], None] | None = None
        self._plan_boundary_at: datetime | None = None
        self._published_plan_boundaries: tuple[datetime, ...] = ()
        self._plan_refresh_cancel: Callable[[], None] | None = None
        self._plan_prefetched_boundary: datetime | None = None
        self._plan_boundary_tasks: set[asyncio.Task] = set()
        self._expired_at: dict[asyncio.Task, datetime] = {}
        self._load_charging_active: dict[str, bool] = {}
        # Dwell x replan flicker continuation (F8): the last CONFIRMED OFF per
        # load as (timestamp, flicker_eligible) — eligible only for a
        # recommendation (plan/deadline) stop, NOT a G4/G1 safety stop — and the
        # off-episode timestamps of recently GRANTED continuations for the
        # ping-pong cap. In-memory only (a fresh flicker re-detects instantly).
        self._load_last_off: dict[str, tuple[datetime, bool]] = {}
        self._load_flicker_hist: dict[str, list[datetime]] = {}
        # F10 latch opportunistic hold (F-TANK recovery): the set of loads whose
        # current run is a latch hold (F5 books the load at ~0 W, so the plan
        # never asks for it, but while the surplus gates hold the executor keeps
        # it ON so an emptied tank runs immediately). Marking the run lets its
        # gate-loss STOP be classified flicker-ineligible (never seeds an F8
        # continuation) and be dropped on the latch release. In-memory only.
        self._load_latch_hold: set[str] = set()
        # G4 floor guard (operator rule 2026-07-18): True while surplus loads
        # are barred from running because they would be grid-fed. None until
        # the first update cycle computed it (treated as inactive by readers;
        # the first computation itself initialises conservatively).
        self._floor_guard_active: bool | None = None
        # Per-reason timestamp of the last emitted floor-guard TRIPPED WARNING
        # (keys: "soc", "rec"). Rate-limits the WARNING to one per 15 min per
        # reason (further trips log at DEBUG), so a flapping guard cannot spam
        # the log (live 2026-07-24: 9 WARN in 37 min). In-memory only — a
        # restart legitimately re-announces the current state once.
        self._floor_guard_warn_at: dict[str, datetime] = {}
        # Last plan's slot-0 activation per load: the learning gate for
        # recommendation-only loads (no control switch), see _bm_load_active.
        # _load_learn_ok snapshots at each activation edge whether the
        # outlet was idle — a pre-existing manual/foreign draw must not be
        # learned (it would flip the next plan: period-2 oscillation).
        self._load_plan_active: dict[str, bool] = {}
        self._load_learn_ok: dict[str, bool] = {}
        # Power-deviation warning (F-L7): sustained-deviation start per load
        # and the resulting warning flag + diagnostics for the entity.
        self._load_deviation_since: dict[str, datetime] = {}
        self._load_power_warning: dict[str, bool] = {}
        self._load_warning_diag: dict[str, dict[str, Any]] = {}
        self._load_switch_task: asyncio.Task | None = None
        self._load_safety_tasks: dict[str, asyncio.Task[None]] = {}
        self._last_load_grid_action: dict[str, Any] | None = None
        # F-SUBHOUR (approach A): the frozen sub-hour run deadline per controlled
        # non-energy-limited load, and the one-shot timer that force-switches it
        # OFF at that deadline so the planned partial-hour energy is delivered
        # exactly (no ~250 Wh over-run). Persisted so a restart never uncaps a run.
        self._load_run_deadline: dict[str, datetime] = {}
        self._load_off_timer: dict[str, Any] = {}
        # Preserve the BM preference independently of the HA device's status.
        self._load_bm_enabled: dict[str, bool] = {}
        self._load_devices_disabled: set[str] = set()
        self._load_device_reenable_pending: set[str] = set()
        self._load_device_revision = 0
        self._unsub_load_devices: Callable[[], None] | None = None
        self._device_control_pending: set[str] = set()
        self._device_control_outputs: dict[str, PendingOutput] = {}
        self._device_control_physical: set[str] = set()
        self._unconfirmed_releases: dict[str, object] = {}
        self._unconfirmed_full_releases: set[str] = set()
        self._load_released_actors: dict[str, list[str]] = {}
        self._load_control_generation: dict[str, int] = {}
        # F-CASCADE-STORAGE: the manager owns every actor in configured
        # chains.  Its serialisable state is restored below; new cascades are
        # deliberately disabled until the operator explicitly enables them.
        self._cascade_state: dict[str, dict[str, Any]] = {}
        self.cascade_manager = CascadeManager(self)
        # F-PREDRAIN-BLOCK stability gate: per continuous load the current
        # block signature (start, end) with the count of consecutive identical
        # plans and its first-seen time; and the set of loads whose block may
        # be ACTUATED now (stable long enough). In-memory only — a restart
        # re-counts, which merely delays the block (the safe direction).
        self._predrain_block_evidence: dict[
            str, tuple[tuple[str | None, str], int, datetime]
        ] = {}
        self._predrain_block_stable: set[str] = set()
        # Real active-runtime counter per load (v0.7.18): accumulated seconds the
        # load really ran (persisted, so the count survives restarts), plus the
        # last-tick cursor of an in-progress run (NOT persisted — a restored
        # cursor would credit the restart gap; see _update_load_runtime).
        self._load_runtime_seconds: dict[str, float] = {}
        self._load_run_since: dict[str, datetime] = {}
        # V6 (F-TANK, operator design 2026-07-24): the consumable-tank model.
        # `_load_tank_samples` holds the last TANK_LEARN_SAMPLES observed
        # full-tank runtimes (minutes); their median is the learned full-tank
        # runtime, persisted like the power-warning latch. `_load_tank_full_min`
        # is the runtime captured at the power-warning latch ENTRY (the tank-full
        # event), committed as a sample and cleared at the latch RELEASE (the
        # tank-emptied event) — persisted so a restart mid-tank-cycle still
        # learns. `_load_tank_notified` (in-memory, one per tank cycle) gates the
        # single "tank nearly full" push. `_load_tank_diag` carries the sensor
        # attributes computed each cycle.
        self._load_tank_samples: dict[str, list[float]] = {}
        self._load_tank_full_min: dict[str, float] = {}
        self._load_tank_notified: set[str] = set()
        self._load_tank_diag: dict[str, dict[str, Any]] = {}

        # F-FEEDIN early grid feed-in executor state (docs/F-FEEDIN.md).
        # `_feedin_switch_on` is the runtime on/off switch (persisted, default
        # on — the config toggle is the opt-in). `_feedin_manual_until` is the
        # manual-mode deadline (persisted ISO date; the operator changed the
        # setpoint externally, so we keep hands off until the next midnight —
        # F-N2 pattern). `_feedin_last_written_w` is the last setpoint WE wrote
        # (persisted, positive W of feed-in), the ownership baseline the
        # manual-override detection compares against. `_feedin_last_write_at`
        # anchors the propagation grace (in-memory — after a restart the
        # adoption pass re-establishes the baseline instead of judging).
        self._feedin_switch_on = True
        self._feedin_manual_until: date | None = None
        self._feedin_write_pending = False
        self._feedin_last_written_w: float | None = None
        self._feedin_last_write_at: datetime | None = None
        self._feedin_confirmed_export: tuple[State, datetime] | None = None
        # One-shot startup adoption flag: the first judgement pass adopts the
        # actual entity value (and flags manual when it drifted from the
        # persisted own value while HA was down).
        self._feedin_adopted = False
        self._feedin_startup_recovery = False
        self._feedin_task: asyncio.Task | None = None
        self._feedin_task_order: (
            tuple[asyncio.Task, feedin_control.FeedInOrder] | None
        ) = None
        # Delivered-energy bookkeeping for the upward-trim cap: (day, Wh
        # delivered today, last tick). Restored from the persisted `realized`
        # block on startup (F-REALIZED-SURPLUS); the tick cursor re-arms at
        # boot so the downtime gap is never credited (see _feedin_tick).
        self._feedin_delivered: tuple[date, float, datetime] | None = None
        self._planned_feedin_delivered_wh = 0.0
        # Throttle anchor of the upward trim (one raise per 60 s, requirement
        # 10). In-memory — a restart merely delays the next raise.
        self._feedin_last_upward_at: datetime | None = None
        self._feedin_negative_reports: dict[
            tuple[str, str], tuple[State, datetime]
        ] = {}
        # Throttle cursor of the re-anchor and the value we wrote BEFORE the
        # last write (the manual-mode grace only excuses a state still showing
        # that previous value — see _update_feedin_mode). Both in-memory: a
        # restart re-arms them, which is the safe direction.
        self._feedin_last_reanchor_at: datetime | None = None
        self._feedin_prev_written_w: float | None = None
        # R16 stability brake (F-FEEDIN): the plan's slot-0 feed-in value over
        # a sliding FEEDIN_STABLE_WINDOW_S window. An upward setpoint write is
        # held while the spread exceeds FEEDIN_STABLE_SPREAD_W (the 2026-08-08
        # flap swung the setpoint 0<->~1 kW every 1-2 min). In-memory: a
        # restart re-seeds from the first pass — the safe direction, since the
        # brake only ever delays upward movement.
        self._feedin_plan_trace: deque[tuple[datetime, float]] = deque()
        self._feedin_brake_engaged = False
        # The setpoint entity that currently carries a non-zero value of ours.
        # Persisted: it is the only way to still zero an entity the operator
        # unwired in the options flow (_feedin_release_orphan).
        self._feedin_owned_entity: str | None = None
        self._feedin_stops: dict[str, _FeedInStop] = {}
        self._feedin_last_export: _FeedInWrite | None = None
        self._feedin_permission: feedin_control.FeedInPermission | None = None
        self._feedin_reduction_deadline: tuple[str, datetime] | None = None
        self._feedin_open_exports: dict[str, _FeedInWrite] = {}
        self._feedin_booked_context: str | None = None
        self._feedin_export_history: dict[str, _FeedInWrite] = {}
        self._feedin_revoked_exports: dict[str, _FeedInWrite] = {}
        self._feedin_zero_contexts: dict[str, str] = {}
        self._feedin_zero_history: set[str] = set()
        self._feedin_manual_entity: str | None = None
        self._feedin_other_manual: dict[str, date] = {}
        self._feedin_orphan_listener: Callable[[], None] | None = None

        # F-REALIZED-SURPLUS realized surplus accounting
        # (docs/F-REALIZED-SURPLUS.md): the measured day counters (lost /
        # prevented / feed-in Wh), the monotone corrected true-export total
        # and the last counter readings they were derived from — one dict in
        # exactly the persisted shape so _persistent_payload is a straight
        # copy. `date` is the LOCAL ISO date the day counters belong to
        # (None until the first tick). Store UTC meter timestamps alongside
        # the Wh readings to preserve jump filtering through a clock change.
        # Omit disconnected meters so downtime cannot be credited. Only
        # _realized_runtime_base is volatile. It is
        # the runtime-counter checkpoint of the prevented-export estimate for
        # loads without an energy counter.
        # `external_debt_wh` is the not-yet-applied remainder of the
        # external-load export correction: a coarse load counter delivers its
        # chunk in one cycle while the export meter trickles, so the surplus of
        # the correction waits here for the following cycles instead of being
        # clamped away. It is NOT a day counter — it survives midnight, because
        # the metering artefact it tracks does too.
        self._realized: dict[str, Any] = {
            "date": None,
            "lost_wh": 0.0,
            "prevented_wh": 0.0,
            "feedin_wh": 0.0,
            "true_export_total_wh": 0.0,
            "external_debt_wh": 0.0,
            "last_readings_wh": {},
        }
        self._realized_last_ts: dict[str, datetime] = {}
        self._realized_relearn: set[str] = set()
        self._realized_runtime_base: dict[str, float] = {}
        self._realized_unit_warned: set[str] = set()

        # Learned consumption profiles (docs/CONSUMPTION_FORECAST.md)
        self.learner = ProfileLearner(hass, entry)
        self.presence = PresenceController(self)

        self._planning = PlanningRunner()
        self.plan_health = PlanHealth()
        self._retry_plan_task: asyncio.Task[None] | None = None
        self._authority = PlanAuthority()
        self._retry_error: RejectedPlan | None = None
        self._provisional: PlanInputs | None = None
        self._debounce_due = False
        self._pv_rejection = "pv_forecast"
        self._update_lock = asyncio.Lock()
        self._retry_capture_at: datetime | None = None
        self._covered_retry_boundaries: set[asyncio.Task] = set()
        self._covered_retry_timer: Callable[[], None] | None = None
        self._update_task: asyncio.Task | None = None
        self._initial_refresh_task: asyncio.Task | None = None
        self._planning_protection_task: asyncio.Task | None = None
        self._planning_protection_pending = False
        self._startup_complete = False
        self._successful_updates = 0
        # V8: anchor of the SOC startup grace window, stamped on the first
        # refresh (None until then) — see _async_update_data.
        self._startup_at: datetime | None = None
        # V8: latches True on the FIRST successful cycle and never resets, so a
        # genuine SOC dropout after a good cycle (which zeroes _successful_updates)
        # cannot re-enter the startup grace even if it happens inside the window.
        self.operation_recorder = OperationRecorder(self)
        self.quality = OperatingQuality(self)
        self._plan_metadata: dict[str, str] = {}
        self._inverter_control: dict[str, Any] = {}
        self._inverter_release_pending = False
        self._inverter_revoke_witnesses: dict[str, tuple[State, datetime]] | None = None
        self._last_planner_recording: (
            tuple[SystemConfig, PlanInputs, PlanResult] | None
        ) = None
        self._last_planner_recording_revision: int | None = None
        self._first_success_done = False

        self._debounce_task: asyncio.Task | None = None
        self._fast_update_task: asyncio.Task | None = None
        self._fast_trim_pending = False
        self._planned_appliance_signature: dict[str, PlanningSignature] = {}
        self._listeners_setup: bool = False
        self._unsub_state_listener: Callable[[], None] | None = None
        self._unsub_legacy_source_reports: Callable[[], None] | None = None
        self._control_ready = not defer_startup
        self._planning_ready = not defer_startup
        self._runtime_save_pending = False
        if not defer_startup:
            self._setup_entity_listeners()

    def start_passive_feedback(self) -> None:
        """Capture transient KNX reports while the ownership Stores load."""
        self.rail_feedback.start()
        self.dc24_stability.start()

    # ------------------------------------------------------------------
    # Persistent state (SOC cache, plug ownership)
    # ------------------------------------------------------------------

    async def async_load_persistent_state(self) -> None:
        """Restore the load-SOC cache and plug ownership after a restart."""
        await self.learner.async_load()
        try:
            data = await self._store.async_load()
        except UnsupportedStorageVersionError:
            # A store written by a NEWER envelope major (downgrade scenario)
            # is refused by HA before the migrate callback runs. The cached
            # state is re-derivable, so — like the learner store — this must
            # never break the entry setup.
            _LOGGER.warning(
                "Discarding persisted runtime state: the store was written "
                "by a newer version and cannot be read; the cached values "
                "are re-derived at runtime"
            )
            data = None
        self._reserve_runtime.restore(data.get("reserve") if data else None)
        self.voltage_gate.restore(data.get("voltage_gate") if data else None)
        if data:
            runtime_restore.load_ownership(self, data)
            runtime_restore.load_learning(self, data)
            runtime_restore.appliance_runs(self, data)
            runtime_restore.supply(self, data)
            runtime_restore.pending_actions(self, data)
            runtime_restore.meter_balances(self, data)
        await self.grid_charge.prepare_soc_refresh_startup(data)

        await self._restore_feedin_state(data or {})
        if (
            self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            and (handovers := await self._support_handover_store.async_load())
            is not None
        ):
            for key in self._support_manual:
                binding = self.support_handover_binding(key)
                self._support_manual[key] = bool(
                    binding[0] and handovers.get(key) == binding
                )
                if self._support_manual[key]:
                    self._support_state[key] = False
                    for entity in binding:
                        if entity:
                            self._supply_actor_requests.pop(entity, None)
                    if key == "dc24":
                        self._unconfirmed_dcdc_off.clear()
        if self._actuation_shutdown:
            return

        # A safety action can schedule a runtime save before the archive's
        # asynchronous read decides whether legacy history still needs migrating.
        legacy_history = data.get("operation_history") if data else None
        self.operation_recorder.legacy_backup = legacy_history
        # Ownership includes the separate operator handover Store. Safety can
        # now consult live feedback while the diagnostic archive is restored.
        starting_control = not self._control_ready
        self._load_devices_disabled = self._disabled_load_devices()
        for load_id, sub in self.entry.subentries.items():
            if sub.subentry_type == SUBENTRY_TYPE_LOAD and (
                not self.load_bm_enabled(load_id)
                or load_id in self._load_device_reenable_pending
            ):
                self._release_load_control(load_id)
                self._save_persistent_state()
        self._control_ready = True
        self.voltage_gate.ready = True
        if starting_control:
            self._setup_entity_listeners()
            self.dc24_stability.observe()
        else:
            self.voltage_gate.start_observing()
        if data:
            restore_confirmed_load_runs(self)
        self._track_feedin_orphans()
        if self._runtime_save_pending:
            self._save_persistent_state()
        if starting_control:
            reconcile_supply_feedback(self)
            self._start_planning_protection()
        await self.quality.async_load()
        if not self._actuation_shutdown:
            self.quality.start()
            self.operation_recorder.start_restore(legacy_history)

    def _persistent_payload(self) -> dict[str, Any]:
        return persistent_payload(self)

    def _save_persistent_state(self) -> None:
        self._runtime_save_pending = not self._control_ready
        if self._runtime_save_pending:
            return
        self.operation_recorder.schedule_storage()
        self._store.async_delay_save(self._persistent_payload, 10)

    async def async_book_terminal_test(
        self, cascade_id: str, snapshot: dict[str, Any] | None
    ) -> bool:
        # Verify the durable pause, control generation and safety marker as
        # well as the restore vector, including a deliberate removal.
        expected = self.cascade_manager.persistent_state_snapshot()[cascade_id]
        return (
            self._control_ready
            and expected.get("terminal_test_restore") == snapshot
            and await self._store.async_book_terminal_test(
                cascade_id, expected, self._persistent_payload
            )
        )

    async def async_flush_persistent_state(self) -> None:
        """Acknowledge control state independently of the diagnostic writer."""
        if not self._control_ready:
            return
        await self._store.async_save(self._persistent_payload())
        self.operation_recorder.schedule_storage()

    async def async_flush_final_state(self) -> None:
        """Drain both stores before the next owner can read them on reload."""
        if not self._control_ready:
            return
        try:
            # Only a committed archive can retire the runtime migration copy.
            await self.operation_recorder.async_flush()
        finally:
            self.operation_recorder.storage.stop_scheduling()
            try:
                await self._store.async_save(self._persistent_payload())
            finally:
                await self.quality.async_flush()

    # ------------------------------------------------------------------
    # Configuration assembly
    # ------------------------------------------------------------------

    def _tracked_entities(self, *, planning_only: bool = False) -> list[str]:
        cfg = self.raw_config
        entities = [
            cfg[CONF_PV_FORECAST_TODAY],
            cfg[CONF_PV_FORECAST_TOMORROW],
            cfg[CONF_PV_FORECAST_DAY_AFTER],
        ]
        if not planning_only:
            # Normal battery evolution is covered by the five-minute plan.
            # SOC events still run protection and check threshold crossings.
            entities.append(cfg[CONF_SOC_ENTITY])
        market_entity = price_entity(self.hass, cfg)
        if market_entity:
            entities.append(market_entity)
        # Support switches are tracked so a manual toggle (F-N2) is picked
        # up by the debounced refresh instead of the next 5-min poll — and
        # a dead 24 V rail (PSU manually off, DC/DC still off) is healed
        # quickly.
        for key in (
            CONF_RESERVE_GRID_ENTITY,
            CONF_INVERTER_LIMIT_ENTITY,
            CONF_INVERTER_BLOCK_SWITCH,
            CONF_SUPPORT_DC24_SWITCH,
            CONF_SUPPORT_DC48_SWITCH,
            CONF_DCDC_SWITCH,
        ):
            if cfg.get(key):
                entities.append(cfg[key])
        if not planning_only:
            for key in RAIL_FEEDBACK_KEYS.values():
                if valid_binding(binding := cfg.get(key)) and binding.startswith(
                    "binary_sensor."
                ):
                    entities.append(binding)
        # The R2 48 V controller (v0.7.7) reads battery_voltage_entity but it
        # is deliberately NOT tracked: an analog voltage sags/rises every few
        # seconds, so a debounced full replan per change would be constant and
        # wasteful. The controller runs on the 5-min poll instead — the PSU
        # hard-gates above its own output voltage, so sub-poll latency is
        # irrelevant (docs/DC_TOPOLOGY.md §6, fallback-only variant).
        # F-FEEDIN (requirements 9/10): the battery-power sensor drives the
        # event-driven trim — every Victron update (typ. every few seconds)
        # fires the cheap debounced trim instead of waiting for
        # the 5-min planning cycle. The setpoint entity itself is tracked so an
        # external override is judged promptly (F-N2 pattern). Unlike the
        # voltage analog above this is deliberate: the trim MUST react in
        # seconds so a sudden unmeasured consumer cannot drain the battery.
        if cfg.get(CONF_FEEDIN_ENABLED):
            for key in (CONF_FEEDIN_SETPOINT_ENTITY, CONF_FEEDIN_BATTERY_POWER_ENTITY):
                if cfg.get(key) and not planning_only:
                    entities.append(cfg[key])
        # F-REALIZED-SURPLUS: the export meter wakes the coordinator so the
        # realized deltas are booked promptly instead of only at the 5-min
        # planning cycle (same event-driven pattern as the feed-in trim).
        if cfg.get(CONF_EXPORT_METER_ENTITY) and not planning_only:
            entities.append(cfg[CONF_EXPORT_METER_ENTITY])
        cascade_member_ids = {
            load_id
            for subentry in self.entry.subentries.values()
            if subentry.subentry_type == SUBENTRY_TYPE_CASCADE
            for load_id in subentry.data.get(CONF_CASCADE_MEMBER_IDS, [])
        }
        for subentry_id, subentry in self.entry.subentries.items():
            data = subentry.data
            if subentry.subentry_type == SUBENTRY_TYPE_LOAD:
                keys = [
                    CONF_LOAD_SOC_ENTITY,
                    CONF_LOAD_POWER_ENTITY,
                    # F-REALIZED-SURPLUS: the per-load kWh counter (when wired)
                    # feeds the realized accounting on every state change.
                    CONF_LOAD_ENERGY_ENTITY,
                ]
                if not planning_only:
                    keys.extend(
                        (
                            CONF_LOAD_AVAILABILITY_ENTITY,
                            CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
                            CONF_LOAD_INPUT_POWER_ENTITY,
                        )
                    )
                if subentry_id in cascade_member_ids or not planning_only:
                    keys.extend(
                        (
                            CONF_LOAD_CONTROL_SWITCH,
                            CONF_LOAD_CHARGE_ENABLE,
                            CONF_LOAD_OUTPUT_SWITCH,
                            CONF_LOAD_OUTPUT_POWER_ENTITY,
                        )
                    )
                for key in keys:
                    if data.get(key):
                        entities.append(data[key])
            elif subentry.subentry_type == SUBENTRY_TYPE_APPLIANCE:
                for key in (
                    CONF_APPLIANCE_DETECTION_ENTITY,
                    CONF_APPLIANCE_SUPPLY_SWITCH,
                    CONF_APPLIANCE_POWER_ENTITY,
                    CONF_APPLIANCE_ENERGY_ENTITY,
                    CONF_APPLIANCE_PROGRAM_ENTITY,
                    CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY,
                    CONF_APPLIANCE_TOTAL_TIME_ENTITY,
                    CONF_APPLIANCE_REMAINING_TIME_ENTITY,
                ):
                    if planning_only and key in (
                        CONF_APPLIANCE_POWER_ENTITY,
                        CONF_APPLIANCE_ENERGY_ENTITY,
                    ):
                        continue
                    if (
                        planning_only
                        and key == CONF_APPLIANCE_DETECTION_ENTITY
                        and data.get(key) == data.get(CONF_APPLIANCE_POWER_ENTITY)
                    ):
                        # Power-derived cycle edges are checked by the observer;
                        # a standby watt fluctuation is not a new appliance run.
                        continue
                    if data.get(key):
                        entities.append(data[key])
        return entities

    def build_system_config(self) -> SystemConfig:
        """Translate entry data + subentries into the core SystemConfig."""
        return system_config.build(self)

    def _cascade_runtime_state(self, cascade_id: str) -> CascadeRuntimeState:
        """Expose the persisted executor episode to the stateless core."""
        return self.cascade_manager.runtime_state(cascade_id)

    def cascade_enabled(self, cascade_id: str) -> bool:
        return self.cascade_manager.enabled(cascade_id)

    async def async_set_cascade_enabled(self, cascade_id: str, enabled: bool) -> bool:
        changed = await self.cascade_manager.async_set_enabled(cascade_id, enabled)
        await self.async_request_refresh()
        return changed

    async def async_reset_cascade_fault(self, cascade_id: str) -> bool:
        changed = await self.cascade_manager.async_reset_fault(cascade_id)
        await self.async_request_refresh()
        return changed

    # ------------------------------------------------------------------
    # Input reading
    # ------------------------------------------------------------------

    def _read_float(self, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            value = float(state.state)
        except ValueError, TypeError:
            return None
        return value if math.isfinite(value) else None

    def source_health_snapshot(
        self, now: datetime, market: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        """Expose configured measuring roles with their own freshness boundary."""
        power_roles = {
            **{key: key.removesuffix("_power_entity") for key in LIVE_AC_POWER_KEYS},
            **OPERATION_POWER_SOURCES,
        }
        bindings = {role: self.raw_config.get(key) for key, role in power_roles.items()}
        bindings["house_soc"] = self.raw_config.get(CONF_SOC_ENTITY)
        bindings["battery_voltage"] = self.raw_config.get(CONF_BATTERY_VOLTAGE_ENTITY)
        bindings["inverter_limit"] = self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        bindings["inverter_block"] = self.raw_config.get(CONF_INVERTER_BLOCK_SWITCH)
        rows = source_health(
            self.hass,
            bindings,
            now,
            kinds={role: "power" for role in power_roles.values()},
            max_ages_s={
                role: 30 if key in LIVE_AC_POWER_KEYS else 300
                for key, role in power_roles.items()
            },
            fallbacks={
                role: "planned_limit"
                if key in LIVE_AC_POWER_KEYS
                else "no_measured_energy"
                for key, role in power_roles.items()
            },
            boundaries={role: role for role in power_roles.values()},
            normalizers={"house_soc": soc_percent},
        )
        rows.extend(grid_measurement_health(self.hass, self.raw_config, now))
        if self.raw_config.get(CONF_DCDC_SWITCH) or self.raw_config.get(
            CONF_SUPPORT_DC24_SWITCH
        ):
            rows.extend(self.rail_feedback.diagnostics())
        for key, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
                continue
            appliance_rows = source_health(
                self.hass,
                {
                    f"{key}_power": subentry.data.get(CONF_APPLIANCE_POWER_ENTITY),
                    f"{key}_energy": subentry.data.get(CONF_APPLIANCE_ENERGY_ENTITY),
                },
                now,
                kinds={f"{key}_power": "power", f"{key}_energy": "energy"},
                fallbacks={f"{key}_power": "cycle_energy_or_configured_model"},
                boundaries={
                    f"{key}_power": "appliance_input",
                    f"{key}_energy": "appliance_input",
                },
            )
            block = observation_block(self.hass, subentry.data, now)
            for row, signal in zip(
                appliance_rows,
                (CONF_APPLIANCE_POWER_ENTITY, CONF_APPLIANCE_ENERGY_ENTITY),
                strict=True,
            ):
                apply_appliance_source_health(
                    row, self.hass, subentry.data, signal, block
                )
            rows.extend(appliance_rows)
        if market and market.get("source"):
            rows.append(dict(market["source"]))
        return rows

    def _read_power_w(self, entity_id: str) -> float | None:
        """Normalize power telemetry at the boundary; missing units mean W.

        HA permits changing a power sensor's display unit to kW. Comparing
        that raw value to a watt threshold silently misclassifies running loads.
        """
        value = self._read_float(entity_id)
        state = self.hass.states.get(entity_id)
        if value is None or state is None:
            return None
        factor = {
            None: 1.0,
            "": 1.0,
            "W": 1.0,
            "kW": 1000.0,
            "MW": 1e6,
            "GW": 1e9,
            "mW": 0.001,
        }.get(state.attributes.get("unit_of_measurement"))
        if factor is None:
            return None
        watts = value * factor
        return watts if math.isfinite(watts) else None

    def _get_soc(self, now: datetime) -> float | None:
        # House-SOC stale watchdog latched: the source demonstrably serves a
        # FROZEN value, so neither the live read nor the cache (which holds
        # the same frozen number) may count as valid. Returning None routes
        # into the normal UpdateFailed path — and thereby into the D-A8
        # stage-2 escalation (STALE_LOAD_SHED_HOURS). The latch is released
        # by _update_house_soc_watchdog on the first CHANGED reading.
        if self._house_soc_stale is not None:
            return None
        state = self.hass.states.get(self.raw_config[CONF_SOC_ENTITY])
        if not soc_unit_valid(state):
            # A replaced or misconfigured sensor invalidates the prior binding.
            self._last_valid_soc = self._last_soc_update = None
            return None
        value = soc_percent(state)
        if value is not None:
            self._last_valid_soc = value
            self._last_soc_update = now
            return value
        if (
            self._last_valid_soc is not None
            and self._last_soc_update is not None
            and timedelta(0)
            <= dt_util.as_utc(now) - dt_util.as_utc(self._last_soc_update)
            <= timedelta(hours=MAX_HISTORICAL_SOC_AGE_HOURS)
        ):
            return self._last_valid_soc
        return None

    def _update_house_soc_watchdog(self, now: datetime) -> None:
        """Energy-based, banded stale watchdog for the HOUSE battery SOC
        (G2's sibling).

        `_get_soc` accepts any in-range value as fresh, so a BMS serving a
        cached, frozen SOC (with fresh timestamps — age checks cannot catch
        it) would keep the planner running on fiction forever. While the SOC
        reading stays EXACTLY unchanged, the watchdog accumulates battery
        energy throughput; once that exceeds the band's configured share of
        capacity, the SOC would have had to move, so the reading is latched as
        stale and `_get_soc` treats it as invalid.

        Flow proof: when a live house-battery power sensor is configured for
        feed-in control, its measured |power| is authoritative. A configured
        but unreadable sensor PAUSES the proof; falling back to the plan there
        would recreate the 2026-09-02 false latch after cascade execution had
        diverged from the plan. Installations without such a sensor retain the
        expected slot-0 battery flow of the last VALID plan as a compatibility
        fallback. Accumulation also PAUSES below HOUSE_SOC_STALE_POWER_W
        (standby / float charge: a constant SOC is physically correct there,
        no evidence either way). Only a CHANGED reading resets the evidence —
        a pause keeps it, so duty-cycled flow still accumulates. Values below
        21 % or above 89 %
        are exempt altogether: balancing and charge/discharge clamping make a
        constant displayed SOC physically plausible there regardless of the
        expected flow. Inside the inclusive 21-89 % plausibility window, the
        configurable edge bands still allow more unexplained drift
        (house_soc_stale_edge_percent) than the mid band
        (house_soc_stale_mid_percent).
        Unlatch: any DIFFERENT live reading (INFO once, G2 pattern).
        In-memory only — a restart re-accumulates the evidence energy.
        """
        raw = soc_percent(self.hass.states.get(self.raw_config[CONF_SOC_ENTITY]))
        if raw is not None and (
            raw < HOUSE_SOC_STALE_CHECK_MIN_PERCENT
            or raw > HOUSE_SOC_STALE_CHECK_MAX_PERCENT
        ):
            # 2026-08-30 incident: the absolute plan-flow proxy repeatedly
            # latched valid Victron plateaus (14/17/18/99 %) and made every
            # coordinator-backed entity unavailable. Do not even retain
            # evidence outside the useful window. Clearing an existing latch
            # here also makes a deployed fix recover without waiting for the
            # displayed SOC to change first.
            if self._house_soc_stale is not None:
                _LOGGER.info(
                    "House battery SOC stale-watchdog latch cleared at %.1f%%"
                    " — outside the %.1f-%.1f%% plausibility window",
                    raw,
                    HOUSE_SOC_STALE_CHECK_MIN_PERCENT,
                    HOUSE_SOC_STALE_CHECK_MAX_PERCENT,
                )
            self._house_soc_stale = None
            self._house_soc_frozen = None
            return
        frozen_value = self._house_soc_stale
        if frozen_value is not None:
            if raw is not None and raw != frozen_value:
                self._house_soc_stale = None
                self._house_soc_frozen = None
                _LOGGER.info(
                    "House battery SOC reports %.1f%% again (was frozen at"
                    " %.1f%%) — stale watchdog latch cleared",
                    raw,
                    frozen_value,
                )
            else:
                return  # still frozen (or no reading): stay latched
        if raw is None:
            return  # no reading this cycle: keep the evidence untouched
        evidence = self._house_soc_frozen
        if evidence is None or evidence[0] != raw:
            # New (or changed) value: (re)seed — no elapsed time to add yet.
            self._house_soc_frozen = (raw, now, 0.0)
            return
        battery_power_entity = self.raw_config.get(CONF_FEEDIN_BATTERY_POWER_ENTITY)
        if battery_power_entity:
            power_w = self._read_power_w(battery_power_entity)
            flow_proof = "the battery-power sensor measured"
        else:
            power_w = self._expected_battery_power_w
            flow_proof = "the plan expected"
        _value, last, accumulated_wh = evidence
        if power_w is not None and abs(power_w) >= HOUSE_SOC_STALE_POWER_W:
            accumulated_wh += (
                abs(power_w) * (elapsed(now, last)).total_seconds() / 3600.0
            )
        # Advance the cursor on pause cycles too, so a later above-bar cycle
        # is only charged the time actually spent with significant flow.
        self._house_soc_frozen = (raw, now, accumulated_wh)
        cfg = self.raw_config
        # Edge bounds INCLUSIVE (2026-08-02): the Victron calibration plateau
        # demonstrably covers 88.0 itself, so `>= high` must put 88.0 into
        # the loose edge band, not the tight mid band (the operator's
        # "set to 88" intent). Symmetric `<= low` for the bottom plateau.
        if raw <= float(cfg[CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC]) or raw >= float(
            cfg[CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC]
        ):
            drift_percent = float(cfg[CONF_HOUSE_SOC_STALE_EDGE_PERCENT])
        else:
            drift_percent = float(cfg[CONF_HOUSE_SOC_STALE_MID_PERCENT])
        threshold_wh = float(cfg["battery_capacity_wh"]) * drift_percent / 100.0
        if accumulated_wh > threshold_wh:
            self._house_soc_stale = raw
            _LOGGER.warning(
                "House battery SOC frozen at %.1f%% — %s %.0f Wh of battery"
                " flow without any SOC change (band drift"
                " allowance %.1f%% of capacity) — treating the reading as"
                " STALE (UpdateFailed path) until the sensor reports a"
                " different value",
                raw,
                flow_proof,
                accumulated_wh,
                drift_percent,
            )

    def _pv_forecast_bindings(self) -> tuple[str, str, str]:
        cfg = self.raw_config
        return (
            cfg[CONF_PV_FORECAST_TODAY],
            cfg[CONF_PV_FORECAST_TOMORROW],
            cfg[CONF_PV_FORECAST_DAY_AFTER],
        )

    def _get_forecasts(self, now: datetime) -> list[float | None] | None:
        return self._daily_pv.read(self.hass, self._pv_forecast_bindings(), now)

    def pv_evidence_valid(
        self, credit: tuple[tuple[date, float], ...] | None, now: datetime | None = None
    ) -> bool:
        """Accept only forecasts that still cover each captured synthetic credit."""
        if credit is None:
            return True  # Legacy replay and isolated actuator calls.
        now = now or dt_util.now()
        totals = self._get_forecasts(now)
        if totals is None:
            return False
        return self._pv_daily_credit_covered(
            credit, totals, dt_util.as_local(now).date()
        )

    @staticmethod
    def _pv_daily_credit_covered(
        credit: tuple[tuple[date, float], ...],
        totals: list[float | None],
        today: date,
    ) -> bool:
        return all(
            0 <= (i := (day - today).days) < len(totals)
            and (totals[i] or 0.0) >= captured_kwh
            for day, captured_kwh in credit
        )

    def authority_revoked(self, inputs: PlanInputs, *, load_start: bool = True) -> bool:
        """A queued task may outlive both a rejection and its replacement."""
        return (
            self._authority.revoked(inputs)
            or self._authority.expired(inputs)
            or load_start
            and self._authority.load_evidence_lost(inputs)
        )

    def plan_evidence_lost(
        self, inputs: PlanInputs | None = None, *, profile_only: bool = False
    ) -> bool:
        """Check the price and profile evidence attached to a published capture."""
        if inputs is None:
            recording = self._last_planner_recording
            if recording is None:
                return False
            inputs = recording[1]
        return self._authority.load_evidence_lost(inputs, profile_only=profile_only)

    def pv_plan_evidence_valid(
        self,
        config: SystemConfig,
        inputs: PlanInputs,
        now: datetime | None = None,
        *,
        today_only: bool = False,
    ) -> bool:
        """Reconstruct the captured PV slots when hourly evidence may differ."""
        if self._authority.revoked(inputs, today_only=today_only):
            return False
        credit = inputs.pv_daily_credit
        if credit is None:
            return True
        now = now or dt_util.now()
        capture = dt_util.as_local(inputs.now)
        day = capture.date()
        if today_only:
            credit = tuple(item for item in credit if item[0] == day)
        forecasts = self._get_forecasts(now)
        if forecasts is None or day != dt_util.as_local(now).date():
            self._pv_rejection = "pv_missing" if forecasts is None else "pv_date"
            return False
        if not self._pv_daily_credit_covered(credit, forecasts, day):
            self._pv_rejection = "pv_daily_credit"
            return False
        bindings = self._pv_forecast_bindings()
        publications = tuple(self.hass.states.get(binding) for binding in bindings)
        totals_signature = tuple(forecasts[:1] if today_only else forecasts)
        instant = dt_util.as_utc(now)
        checked = self._pv_evidence_checks.get(today_only)
        if (
            checked is not None
            and checked.inputs is inputs
            and checked.pv == config.pv
            and checked.mode == self._pv_forecast_mode
            and checked.bindings == bindings
            and checked.totals == totals_signature
            and checked.checked_at <= instant <= checked.expires
            and all(
                old is new
                for old, new in zip(checked.publications, publications, strict=True)
            )
        ):
            return True
        median, p10, p90 = self._get_pv_hourly(now)
        valid = not inputs.pv_hourly_used and not (median or p10 or p90)
        if not valid:
            valid = self._pv_slots_match(
                config, inputs, capture, totals_signature, median, p10, p90, today_only
            )
        if valid:
            # A publication or any fallback may expire without a state event.
            # Daily cache expiry is checked on every invocation above.
            max_age = timedelta(hours=MAX_HISTORICAL_FORECAST_AGE_HOURS)
            expires = min(
                (
                    cached[3] + max_age
                    for binding in bindings
                    if (cached := self._pv_hourly_by_entity.get(binding)) is not None
                    and instant <= cached[3] + max_age
                ),
                default=instant + max_age,
            )
            self._pv_evidence_checks[today_only] = _PvEvidenceCheck(
                inputs,
                config.pv,
                self._pv_forecast_mode,
                bindings,
                publications,
                totals_signature,
                instant,
                expires,
            )
        else:
            self._pv_rejection = "pv_hourly"
        return valid

    @staticmethod
    def _pv_slots_match(
        config: SystemConfig,
        inputs: PlanInputs,
        capture: datetime,
        forecasts: tuple[float | None, ...],
        median: dict[datetime, float] | None,
        p10: dict[datetime, float] | None,
        p90: dict[datetime, float] | None,
        today_only: bool,
    ) -> bool:
        totals = [total or 0.0 for total in forecasts]
        refreshed = build_slots(
            config,
            capture,
            inputs.start_soc_percent,
            totals,
            load_states=inputs.load_states,
            pv_hourly=median,
            pv_hourly_p10=p10,
            pv_hourly_p90=p90,
            cascade_runtime_states=inputs.cascade_runtime_states,
        ).slots
        captured = (
            tuple(slot for slot in inputs.slots if slot.start.date() == capture.date())
            if today_only
            else inputs.slots
        )
        # Quantile changes can alter whether the stress calculation uses the
        # measured band or its scalar fallback, even if the median stays put.
        return len(captured) == len(refreshed) and all(
            (old.pv_wh, old.pv_p10_wh, old.pv_p90_wh, old.pv_segments, old.source_band)
            == (
                new.pv_wh,
                new.pv_p10_wh,
                new.pv_p90_wh,
                new.pv_segments,
                new.source_band,
            )
            for old, new in zip(captured, refreshed, strict=True)
        )

    # ------------------------------------------------------------------
    # D-A8 stage 2: fail-safe load shed after a sustained data loss
    # ------------------------------------------------------------------

    def _queue_load_shed(self, reason: str = "stale-data load shed") -> None:
        """Track every batch until drained. Only individual actors exclude retries."""
        if self._actuation_shutdown:
            return
        task = self.entry.async_create_background_task(
            self.hass,
            self._execute_stale_load_shed(reason),
            name="battery_manager_stale_load_shed",
        )
        self._stale_shed_task = task
        self._shed_groups.add(task)
        task.add_done_callback(self._shed_groups.discard)

    async def _note_data_loss(self, now: datetime) -> None:
        """Stamp the data-loss clock; fire the fail-safe load shed once the
        outage persists >= STALE_LOAD_SHED_HOURS.

        This hook lives at the UpdateFailed raise site of
        `_async_update_data` — deliberately not in a coordinator error
        callback: it is the ONLY place that (a) knows the failure IS a data
        loss (SOC/forecasts invalid, as opposed to a planner exception) and
        (b) keeps being evaluated while the outage lasts (the coordinator
        keeps polling even while failing, so the 2 h mark is crossed on the
        first refresh past it). The V8 startup grace returns earlier, so the
        clock only starts on a steady-state failure. The clock and the latch
        are persisted: a restart must not reset the budget. The separate
        pending requests survive a failed shutdown; confirmed OFFs are not
        resent. Detached tasks survive refresh cancellation, and retries use
        the actor's current state and minimum retry interval.
        """
        if self._data_stale_since is None:
            self._data_stale_since = now
            self._save_persistent_state()
        if self._stale_shed_active:
            self._queue_load_shed()
            return
        if elapsed(now, self._data_stale_since) < timedelta(
            hours=STALE_LOAD_SHED_HOURS
        ):
            return
        if not any(
            subentry.subentry_type == SUBENTRY_TYPE_LOAD
            and subentry.data.get(CONF_LOAD_CONTROL_SWITCH)
            for subentry in self.entry.subentries.values()
        ):
            # No controlled loads: a shed would be pure noise (no actuator,
            # nothing to protect) — the plain UpdateFailed unavailability
            # already covers the outage.
            return
        self._stale_shed_active = True
        self._stale_shed_pending = {
            key
            for key, subentry in self.entry.subentries.items()
            if subentry.subentry_type == SUBENTRY_TYPE_LOAD
            and subentry.data.get(CONF_LOAD_CONTROL_SWITCH)
        }
        self._save_persistent_state()
        _LOGGER.warning(
            "No valid input data for %d+ h — fail-safe (D-A8 stage 2):"
            " force-switching all controlled surplus loads OFF until data"
            " recovers",
            STALE_LOAD_SHED_HOURS,
        )
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"stale_data_load_shed_{self.entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="stale_data_load_shed",
        )
        await self._push_notification(
            message(self.hass, "data_lost_title"),
            message(self.hass, "data_lost", hours=STALE_LOAD_SHED_HOURS),
        )
        self._queue_load_shed()

    async def _note_data_recovered(self) -> None:
        """End a data-loss episode on the first valid update: reset the
        clock; if the stage-2 shed had fired, release the latch, resolve the
        repair issue and push the recovery (gated like the power-warning
        resolve). Recovery never switches anything ON by itself — the normal
        plan of the same cycle re-enables loads where appropriate."""
        if self._data_stale_since is None and not self._stale_shed_active:
            return
        had_shed = self._stale_shed_active
        self._data_stale_since = None
        self._stale_shed_active = False
        self._save_persistent_state()
        if not had_shed:
            return
        _LOGGER.info(
            "Input data recovered — stale-data load shed ended, normal planning resumes"
        )
        ir.async_delete_issue(
            self.hass, DOMAIN, f"stale_data_load_shed_{self.entry.entry_id}"
        )
        if self.raw_config.get(CONF_WARNING_NOTIFY_ON_RESOLVE, True):
            await self._push_notification(
                message(self.hass, "data_recovered_title"),
                message(self.hass, "data_recovered"),
            )

    @staticmethod
    def _read_wh_period(
        state: State, attr: str, problems: Counter[str]
    ) -> list[tuple[datetime, float]]:
        """Parse Wh buckets without discarding their sub-hour timestamps."""
        raw = state.attributes.get(attr)
        if not isinstance(raw, dict):
            return []
        # Fixed offsets distinguish the two autumn hours. Different ISO
        # spellings of a single instant must never create energy.
        entries: dict[datetime, float | None] = {}
        for key, value in raw.items():
            try:
                ts = dt_util.parse_datetime(str(key), raise_on_error=True)
                if ts.tzinfo is None:
                    ts = ts.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
                ts = fixed_local_time(dt_util.as_local(ts))
            except ValueError, OverflowError:
                # An impossible calendar date or offset overflow belongs to
                # this bucket. Preserve its neighbours and let an empty
                # median map engage the existing cache/day fallback.
                problems["invalid_timestamp"] += 1
                continue
            try:
                wh = float(value)
            except TypeError, ValueError, OverflowError:
                problems["invalid_value"] += 1
                continue
            if not math.isfinite(wh):  # NaN / ±inf
                problems["non_finite_value"] += 1
                continue
            if wh < 0.0:  # a negative forecast bucket is physically meaningless
                wh = 0.0
                problems["negative_value_clamped"] += 1
            if ts in entries:
                if entries[ts] != wh:
                    entries[ts] = None
                    problems["conflicting_timestamp"] += 1
                else:
                    problems["duplicate_timestamp"] += 1
            else:
                entries[ts] = wh
        return [(ts, value) for ts, value in entries.items() if value is not None]

    def _pv_publication_curves(
        self, state: State, target: date, problems: Counter[str]
    ) -> tuple[dict[datetime, float], dict[datetime, float], dict[datetime, float]]:
        """Normalize one publication without lending its daily total to other days."""
        if state.state in ("unknown", "unavailable"):
            return {}, {}, {}
        curves = [
            (
                self._read_wh_period(state, plain, problems),
                self._read_wh_period(state, ac, problems),
            )
            for plain, ac in _WH_PERIOD_ATTRS
        ]
        plain_median, ac_median = curves[0]
        plain_by_day: defaultdict[date, list[tuple[datetime, float]]] = defaultdict(
            list
        )
        ac_by_day: defaultdict[date, list[tuple[datetime, float]]] = defaultdict(list)
        for curve, days in ((plain_median, plain_by_day), (ac_median, ac_by_day)):
            for when, wh in curve:
                days[when.date()].append((when, wh))

        state_wh = forecast_energy_wh(state)
        factors: dict[date, float] = {}
        for day, buckets in plain_by_day.items():
            dc_wh = sum(wh for _, wh in buckets)
            if dc_wh <= 0 or not math.isfinite(dc_wh):
                continue
            ac_buckets = ac_by_day.get(day)
            if ac_buckets is not None and Counter(
                when for when, _ in ac_buckets
            ) == Counter(when for when, _ in buckets):
                # Compare the actual published periods. Aggregation would
                # make distinct quarter hours appear to cover the same time.
                ac_wh = sum(wh for _, wh in ac_buckets)
                if math.isfinite(ac_wh):
                    factors[day] = min(ac_wh / dc_wh, 1.0)
            elif day == target and state_wh is not None and state_wh > 0:
                # Legacy DC curve / AC state (2026-08-07 audit). With only a
                # daily aggregate, keep the existing plausible efficiency floor.
                factors[day] = min(max(state_wh / dc_wh, PV_CURVE_AC_ETA_MIN), 1.0)
        # Legacy providers can publish only plain curves that already describe
        # AC. Once a source reveals a distinct AC basis, days without a usable
        # conversion must fall back to the daily model, not treat DC as AC.
        mixed_basis = any(ac for _, ac in curves) or any(
            factor < 1.0 for factor in factors.values()
        )

        def periods_by_hour(
            buckets: list[tuple[datetime, float]],
        ) -> dict[datetime, Counter[datetime]]:
            periods: defaultdict[datetime, Counter[datetime]] = defaultdict(Counter)
            for when, _ in buckets:
                hour = when.replace(minute=0, second=0, microsecond=0)
                periods[hour][when] += 1
            return periods

        def normalized(
            plain: list[tuple[datetime, float]],
            ac: list[tuple[datetime, float]],
        ) -> tuple[dict[datetime, float], dict[datetime, Counter[datetime]]]:
            ac_days = {when.date() for when, _ in ac}
            selected = list(ac)
            for when, wh in plain:
                day = when.date()
                if day in ac_days:
                    continue
                factor = factors.get(day)
                if factor is not None:
                    selected.append((when, wh * factor))
                elif not mixed_basis:
                    selected.append((when, wh))
            return aggregate_hours(selected), periods_by_hour(selected)

        (median, median_periods), (p10, p10_periods), (p90, p90_periods) = (
            normalized(*pair) for pair in curves
        )
        # A band is evidence only for the same periods as the chosen median.
        # Comparing hourly totals alone can make a missing quarter look like
        # an optimistic, fully covered hour to the planner's uncertainty model.
        return (
            median,
            {
                hour: wh
                for hour, wh in p10.items()
                if p10_periods[hour] == median_periods.get(hour) and wh <= median[hour]
            },
            {
                hour: wh
                for hour, wh in p90.items()
                if p90_periods[hour] == median_periods.get(hour) and wh >= median[hour]
            },
        )

    def _get_pv_hourly(
        self, now: datetime
    ) -> tuple[
        dict[datetime, float] | None,
        dict[datetime, float] | None,
        dict[datetime, float] | None,
    ]:
        """Select one publication and its available quantiles for each local hour."""
        if self._pv_forecast_mode == PV_FORECAST_MODE_DAILY:
            return None, None, None
        max_age = timedelta(hours=MAX_HISTORICAL_FORECAST_AGE_HOURS)
        instant = dt_util.as_utc(now)
        selected: dict[
            datetime,
            tuple[tuple[bool, datetime, bool, int], float, float | None, float | None],
        ] = {}
        physical = HourlyForecast()
        for offset, entity in enumerate(self._pv_forecast_bindings()):
            state = self.hass.states.get(entity)
            fresh = False
            if (
                state is not None
                and not state.attributes.get("restored")
                and timedelta(0) <= instant - state.last_reported <= max_age
            ):
                target = dt_util.as_local(state.last_reported).date() + timedelta(
                    days=offset
                )
                problems: Counter[str] = Counter()
                curves = self._pv_publication_curves(state, target, problems)
                if (
                    problems
                    and self._pv_hourly_reported_publications.get(entity)
                    != state.last_reported
                ):
                    self._pv_hourly_reported_publications[entity] = state.last_reported
                    _LOGGER.debug(
                        "Hourly PV bucket validation on %s: %s",
                        entity,
                        ", ".join(
                            f"{reason}={count}"
                            for reason, count in sorted(problems.items())
                        ),
                    )
                if curves[0]:
                    fresh = True
                    self._pv_hourly_by_entity[entity] = (*curves, state.last_reported)
            candidate = self._pv_hourly_by_entity.get(entity)
            if candidate is None:
                continue
            median, p10, p90, published = candidate
            if not timedelta(0) <= instant - published <= max_age:
                continue
            target = dt_util.as_local(published).date() + timedelta(days=offset)
            for hour, wh in median.items():
                rank = (fresh, published, hour.date() == target, offset)
                previous = selected.get(hour)
                if previous is None or rank > previous[0]:
                    physical.select(hour, median)
                    selected[hour] = (rank, wh, p10.get(hour), p90.get(hour))
        self._maybe_warn_hourly_empty(bool(selected))
        return (
            physical or None,
            {hour: value[2] for hour, value in selected.items() if value[2] is not None}
            or None,
            {hour: value[3] for hour, value in selected.items() if value[3] is not None}
            or None,
        )

    def _maybe_warn_hourly_empty(self, has_data: bool) -> None:
        """FIX-10: in explicit "hourly" mode, warn ONCE (state-change guarded, not
        per cycle) when the merged hourly map is empty/expired and the planner
        silently falls back to the two-window model. "auto"/"daily" stay quiet."""
        if self._pv_forecast_mode != PV_FORECAST_MODE_HOURLY:
            self._pv_hourly_empty_warned = False
            return
        if not has_data and not self._pv_hourly_empty_warned:
            _LOGGER.warning(
                "battery_manager: hourly PV mode active but no wh_period data —"
                " falling back to the two-window model"
            )
            self._pv_hourly_empty_warned = True
        elif has_data:
            self._pv_hourly_empty_warned = False

    def _pv_day_sources(
        self,
        now: datetime,
        forecasts: list[float | None],
        pv_hourly: dict[datetime, float] | None,
    ) -> dict[str, str]:
        """Identify the daily anchor and any independent hourly evidence."""
        covered_days = {key.date() for key in (pv_hourly or {})}
        sources: dict[str, str] = {}
        for offset, total in enumerate(forecasts):
            day = now.date() + timedelta(days=offset)
            if total is None:
                label = "hourly_only" if day in covered_days else "unknown"
            else:
                label = "hourly" if day in covered_days else "two_window"
            sources[day.isoformat()] = label
        return sources

    def _quantile_coverage(self, inputs) -> dict[str, dict[str, Any]]:
        """Weight each productive source hour by its actual horizon duration.

        One daylight hour can begin with a dark PV period. A load release
        within that hour must not remove the dark period from the weight.
        Keep both local autumn hours distinct by their UTC offsets.
        """
        band = quantile_band_slots(inputs.slots)
        daylight: dict[str, float] = {}
        banded: dict[str, float] = {}
        hours: dict[tuple[str, int, timedelta | None], tuple[float, bool, bool]] = {}
        for slot, has_band in zip(inputs.slots, band, strict=True):
            day = slot.start.date().isoformat()
            daylight.setdefault(day, 0.0)
            banded.setdefault(day, 0.0)
            key = day, slot.start.hour, slot.start.utcoffset()
            duration, productive, evidenced = hours.get(key, (0.0, False, False))
            hours[key] = (
                duration + slot.duration,
                productive or slot.pv_wh > 0,
                evidenced or has_band,
            )
        for (day, _, _), (duration, productive, evidenced) in hours.items():
            if productive:
                daylight[day] += duration
                if evidenced:
                    banded[day] += duration
        coverage: dict[str, dict[str, Any]] = {}
        for day in daylight:
            total, hits = daylight[day], banded[day]
            source = "scalar" if hits == 0 else "p10/p90" if hits == total else "mixed"
            coverage[day] = {
                "coverage": round(hits / total, 2) if total else 0.0,
                "source": source,
            }
        return coverage

    def _update_predrain_block_evidence(self, result, inputs, now: datetime) -> None:
        """Stability gate for pass-3 pre-drain blocks (F-PREDRAIN-BLOCK R7).

        A continuous load's block is only ACTUATED after
        PREDRAIN_BLOCK_STABLE_PLANS consecutive plans proposed the identical
        [start, end) window AND the first proposal is at least
        PREDRAIN_BLOCK_STABLE_MINUTES old — the 2026-08-01 flicker run showed
        a marginal block flipping in and out within minutes, producing a
        pointless 19-min battery run; the time floor covers fast state-driven
        refresh cadences where three plans pass in ~90 s. The count resets on
        any signature change; a RUNNING load is never cut by this gate (only
        the OFF->ON transition is gated — the plan itself retracts the
        recommendation when the block disappears). In-memory only: a restart
        re-counts, which merely delays the block.
        """
        signatures: dict[str, tuple[str | None, str]] = {}
        slot0_day = inputs.slots[0].start.date() if inputs.slots else None
        for load_plan in result.load_plans:
            for start, count, pass_no, _wh in load_plan.allocations:
                if pass_no != 3 or start + count > len(inputs.slots):
                    continue
                # Per-day blocks (R1, v0.22.0): only the block of slot 0's
                # own day is actuation-relevant — future-day blocks are
                # plan/display until their day comes and must not feed the
                # stability evidence (or switch anything now).
                if inputs.slots[start].start.date() != slot0_day:
                    continue
                last = inputs.slots[start + count - 1]
                signatures[load_plan.load_id] = (
                    # A block covering slot 0 starts "now" — slot 0's own start
                    # moves with every refresh, which would reset the evidence
                    # on every cycle instead of counting a stable running block.
                    None if start == 0 else inputs.slots[start].start.isoformat(),
                    (last.start + timedelta(hours=last.duration)).isoformat(),
                )
        stable: set[str] = set()
        for load_id, signature in signatures.items():
            prev = self._predrain_block_evidence.get(load_id)
            same = prev is not None and prev[0] == signature
            if (
                prev is not None
                and signature[0] is None
                and prev[0][0] is not None
                and prev[0][1] == signature[1]
            ):
                previous_start = dt_util.parse_datetime(prev[0][0])
                same = previous_start is not None and previous_start <= now
            if prev is not None and same:
                count, first_seen = prev[1] + 1, prev[2]
            else:
                count, first_seen = 1, now
            self._predrain_block_evidence[load_id] = (signature, count, first_seen)
            if count >= PREDRAIN_BLOCK_STABLE_PLANS and elapsed(
                now, first_seen
            ) >= timedelta(minutes=PREDRAIN_BLOCK_STABLE_MINUTES):
                stable.add(load_id)
        # Loads whose block vanished lose the evidence (and the stability).
        for load_id in list(self._predrain_block_evidence):
            if load_id not in signatures:
                del self._predrain_block_evidence[load_id]
        self._predrain_block_stable = stable

    def _predrain_block_attr(self, load_plan, inputs) -> dict[str, Any] | None:
        """The load's pass-3 pre-drain block for the sensor attributes: the
        [start, end) window plus the stability-gate progress (consecutive
        identical plans), or None when the plan books no block."""
        for start, count, pass_no, _wh in load_plan.allocations:
            if pass_no == 3 and start + count <= len(inputs.slots):
                last = inputs.slots[start + count - 1]
                evidence = self._predrain_block_evidence.get(load_plan.load_id)
                return {
                    "start": inputs.slots[start].start.isoformat(),
                    "end": (last.start + timedelta(hours=last.duration)).isoformat(),
                    "stable_plans": evidence[1] if evidence else 0,
                }
        return None

    def _log_night_predrain(self, result, inputs, config: SystemConfig) -> None:
        """One INFO line when the plan books a pre-drain block (pass 3).

        The block IS the F-PREDRAIN-BLOCK feature's headline action: a
        continuous load running ahead of today's SOC peak to make room —
        surface it with the load name, the block's [start, end) window and
        the booked energy. Only continuous loads can appear here (pass 3 is
        their pass; energy-limited loads bet slot-wise in pass 2, daylight
        only). Emitted only on MATERIAL change vs the last LOGGED booking
        (FIX-11 hardened by the 7-day live audit 31.07.–07.08.2026): the raw
        (load, start, end) change-gate ratcheted with the clock (slot 0
        covers "now") and the forecast (booked Wh), so every cycle looked
        like a new booking — 4,196 lines in 7 days (1,753 on 08-04 ≈ 1/min).
        Material means: a new block (load + block-day unseen, or re-booked
        after a gap), the start shifted >= PREDRAIN_BLOCK_LOG_SHIFT_MIN, or
        the energy changed >= PREDRAIN_BLOCK_LOG_ENERGY_WH; even those are
        rate-limited to one line per block per PREDRAIN_BLOCK_LOG_RATE_LIMIT_MIN
        (oscillating forecasts), with suppressed changes at DEBUG. Comparing
        against the last LOGGED — not last seen — booking means a slowly
        ratcheting block still surfaces once its cumulative drift crosses a
        threshold. The stability gate keeps the ACTUATION itself off a
        flickering block (F-PREDRAIN-BLOCK R7).
        """
        if not result.load_plans:
            self._night_predrain_logged.clear()
            return
        booked: list[str] = []
        seen: set[str] = set()
        now = dt_util.utcnow()
        for load_plan, load in zip(result.load_plans, config.loads, strict=True):
            if load.energy_limited:
                continue
            for start, count, pass_no, wh in load_plan.allocations:
                if pass_no != 3 or start + count > len(inputs.slots):
                    continue
                block_start = inputs.slots[start].start
                last = inputs.slots[start + count - 1]
                block_end = last.start + timedelta(hours=last.duration)
                # Per load AND block day (per-day blocks, R1): tomorrow's
                # block is a separate booking from today's.
                key = f"{load.load_id}:{block_start.date().isoformat()}"
                seen.add(key)
                prev = self._night_predrain_logged.get(key)
                material = (
                    prev is None
                    or abs((block_start - prev[0]).total_seconds())
                    >= PREDRAIN_BLOCK_LOG_SHIFT_MIN * 60
                    or abs(wh - prev[2]) >= PREDRAIN_BLOCK_LOG_ENERGY_WH
                )
                if not material:
                    continue
                line = (
                    f"{load.name} {block_start.strftime('%Y-%m-%d %H:%M')}"
                    f" -> {block_end.strftime('%H:%M')} ({wh:.0f} Wh)"
                )
                if prev is not None and elapsed(now, prev[3]) < timedelta(
                    minutes=PREDRAIN_BLOCK_LOG_RATE_LIMIT_MIN
                ):
                    _LOGGER.debug(
                        "F-PREDRAIN-BLOCK: rate-limited booking change for %s", line
                    )
                    continue
                booked.append(line)
                self._night_predrain_logged[key] = (block_start, block_end, wh, now)
        # Blocks that vanished lose their logged record: a re-booking after
        # a gap is a NEW booking and logs again.
        for key in list(self._night_predrain_logged):
            if key not in seen:
                del self._night_predrain_logged[key]
        if booked:
            _LOGGER.info("F-PREDRAIN-BLOCK: pre-drain booked for %s", "; ".join(booked))

    async def _update_power_warnings(self, result, now: datetime) -> None:
        """Per-load power-deviation warning (operator requirement F-L7).

        While a load runs at the integration's request but its real draw
        deviates from the CONFIGURED power by more than the per-load
        percentage for the per-load dwell in sustained minutes, the load's
        warning binary sensor turns on — full water tank (draw near 0 W),
        wrong nominal power or a foreign consumer on the measured outlet.
        Short defrost pauses reset the timer before the dwell elapses. A
        missing reading freezes the current state.

        The warning LATCHES: once on, it clears only when the load runs at
        its configured power again (active + measured back within band), not
        merely because BM stopped requesting it — a full tank is still full
        while the load is off (operator wish 2026-07-12). On the on/off edge
        it pushes a notification to the configured targets.
        """
        active_by_id = {lp.load_id: lp.active_now for lp in result.load_plans}
        for subentry_id, subentry in self.entry.subentries.items():
            if (
                subentry.subentry_type != SUBENTRY_TYPE_LOAD
                or self.load_device_disabled(subentry_id)
            ):
                continue
            data = subentry.data
            # Subentries created before the warning existed lack the key:
            # default 0 % (off) — the operator opts a load in per device.
            pct = float(
                data.get(
                    CONF_LOAD_POWER_WARNING_PCT,
                    DEFAULT_LOAD_CONFIG[CONF_LOAD_POWER_WARNING_PCT],
                )
            )
            power_entity = data.get(CONF_LOAD_POWER_ENTITY)
            if pct <= 0 or not power_entity:
                # Warning disabled (0 %) or no feedback sensor: drop any
                # lingering latch/timer so the feature turns fully off (and a
                # latch can never get stuck once recovery is unobservable).
                self._load_deviation_since.pop(subentry_id, None)
                if self._load_power_warning.pop(subentry_id, None):
                    self._save_persistent_state()
                continue
            dwell = float(
                data.get(
                    CONF_LOAD_POWER_WARNING_DWELL_MIN,
                    DEFAULT_LOAD_CONFIG[CONF_LOAD_POWER_WARNING_DWELL_MIN],
                )
            )
            if self._floor_guard_active:
                # G4: under the floor guard no load runs at BM's request —
                # a recommendation-only load stopped by the operator's
                # automation must not trip a 0 W "full tank" warning while
                # its plan flag is nominally still active.
                active = False
            elif subentry_id in self._load_charging_active:
                active = self._load_charging_active[subentry_id]
            else:
                active = active_by_id.get(subentry_id, False)
            if not active:
                # Reset the dwell timer, but keep a latched warning on: it
                # clears only when the load demonstrably runs again.
                self._load_deviation_since.pop(subentry_id, None)
                continue
            raw = self._read_power_w(power_entity)
            if raw is None:
                continue  # no reading: keep the current state
            nominal = float(data[CONF_LOAD_POWER_W])
            self._load_warning_diag[subentry_id] = {
                "expected_w": nominal,
                "measured_w": raw,
                "since": self._load_deviation_since.get(subentry_id),
            }
            if abs(raw - nominal) <= pct / 100.0 * nominal:
                # Demonstrably running at its configured power again -> clear.
                self._load_deviation_since.pop(subentry_id, None)
                await self._set_power_warning(subentry_id, subentry.title, False)
                continue
            since = self._load_deviation_since.setdefault(subentry_id, now)
            self._load_warning_diag[subentry_id]["since"] = since
            if elapsed(now, since) >= timedelta(minutes=dwell):
                await self._set_power_warning(
                    subentry_id,
                    subentry.title,
                    True,
                    raw=raw,
                    nominal=nominal,
                    dwell=dwell,
                )

    async def _set_power_warning(
        self,
        subentry_id: str,
        title: str,
        on: bool,
        raw: float | None = None,
        nominal: float | None = None,
        dwell: float | None = None,
    ) -> None:
        if self._load_power_warning.get(subentry_id, False) == on:
            return
        self._load_power_warning[subentry_id] = on
        # V6 (F-TANK): the power-warning latch edges ARE the tank events.
        subentry = self.entry.subentries.get(subentry_id)
        if subentry is not None and self._tank_enabled(subentry.data):
            if on:
                # Latch ENTRY = tank full: capture the runtime achieved this
                # cycle (the runtime it took to fill the tank). The counter has
                # frozen at the fill point — the ~2 W standby stays below the
                # runtime bar — so this is the true full-tank runtime. Committed
                # as a learning sample only at the release, once the emptying is
                # confirmed (a latch that never releases must not learn).
                self._load_tank_full_min[subentry_id] = self.load_runtime_minutes(
                    subentry_id
                )
            else:
                # Latch RELEASE = the device runs at full power again -> the tank
                # was emptied. Learn the captured full-tank runtime, then reset
                # the runtime counter (a fresh tank cycle) and re-arm the push.
                full_min = self._load_tank_full_min.pop(subentry_id, None)
                if full_min is not None:
                    self._tank_record_sample(subentry_id, full_min)
                self._load_runtime_seconds[subentry_id] = 0.0
                if subentry_id in self._load_run_since:
                    self._load_run_since[subentry_id] = dt_util.utcnow()
                self._load_tank_notified.discard(subentry_id)
        if not on:
            # F10: the latch released — if a hold was running it succeeded (tank
            # emptied / draw back in band), so the run is now a genuine plan run
            # and its later stop follows the normal flicker rules.
            self._load_latch_hold.discard(subentry_id)
        # Persist the latch so a coordinator reload (any options save) or a
        # restart does not silently drop a raised warning (operator wish
        # 2026-07-12); async_flush_persistent_state writes it before a reload.
        self._save_persistent_state()
        if on:
            _LOGGER.warning(
                "Load %s draws %.0f W while %.0f W are configured"
                " (sustained > %g min) — full tank, wrong configured power"
                " or a foreign consumer?",
                title,
                raw,
                nominal,
                dwell,
            )
            await self._notify_power_warning(
                title, on=True, raw=raw, nominal=nominal, dwell=dwell
            )
        else:
            _LOGGER.info("Load %s: power warning cleared", title)
            await self._notify_power_warning(title, on=False)

    async def _push_notification(self, msg_title: str, message: str) -> None:
        """Push to the configured global notify targets
        (CONF_WARNING_NOTIFY_TARGETS) — the same mechanism the power warning
        uses: each target is called independently so one stale/removed
        target (ServiceNotFound) neither stalls the update nor blocks the
        others. No targets -> no-op. Used by the fail-safe escalations
        (D-A8 stage 2, support-switch failures) whose messages are not
        per-load power warnings.
        """
        targets = self.raw_config.get(CONF_WARNING_NOTIFY_TARGETS) or []
        for service in targets:
            try:
                await self.hass.services.async_call(
                    "notify",
                    service,
                    {"title": msg_title, "message": message},
                    blocking=False,
                )
            except Exception as err:
                _LOGGER.warning(
                    "Notification to notify.%s failed: %s",
                    service,
                    err,
                )

    async def _notify_power_warning(
        self,
        title: str,
        on: bool,
        raw: float | None = None,
        nominal: float | None = None,
        dwell: float | None = None,
    ) -> None:
        """Push the power warning to the configured global notify targets.

        Targets are `notify` service names (e.g. "mobile_app_pixel"); each is
        called independently so one stale/removed target (ServiceNotFound)
        neither stalls the update nor blocks the others. No targets -> no-op.
        """
        targets = self.raw_config.get(CONF_WARNING_NOTIFY_TARGETS) or []
        if not targets:
            return
        if on:
            msg_title = message(self.hass, "power_warning_title", name=title)
            body = message(
                self.hass,
                "power_warning",
                name=title,
                raw=raw,
                nominal=nominal,
                dwell=dwell,
            )
        else:
            if not self.raw_config.get(CONF_WARNING_NOTIFY_ON_RESOLVE, True):
                return
            msg_title = message(self.hass, "power_resolved_title", name=title)
            body = message(self.hass, "power_resolved", name=title)
        for service in targets:
            try:
                await self.hass.services.async_call(
                    "notify",
                    service,
                    {"title": msg_title, "message": body},
                    blocking=False,
                )
            except Exception as err:
                _LOGGER.warning(
                    "Power-warning notification to notify.%s failed: %s",
                    service,
                    err,
                )

    async def _update_tank_forecast(self, result, now: datetime) -> None:
        """V6 (F-TANK): refresh per-tank-load runtime diagnostics and push the
        single "tank nearly full" notification per tank cycle.

        The push fires ONCE per tank cycle (latch -> reset) when the predicted
        remaining tank RUN time drops below TANK_WARN_LEAD_MIN AND the load is
        still planned to run in the current plan — so an idle device never warns
        and the lead time is grounded in planned runtime, not wall-clock time
        (operator design point 4). A load already latched full is skipped: the
        F-L7 power warning has already fired for it."""
        planned_upcoming = {
            lp.load_id: bool(lp.schedule) and any(lp.schedule)
            for lp in result.load_plans
        }
        for subentry_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_LOAD:
                continue
            data = subentry.data
            if not self._tank_enabled(data):
                self._load_tank_diag.pop(subentry_id, None)
                continue
            learned = self._tank_learned_full_min(subentry_id, data)
            remaining = self._tank_remaining_min(subentry_id, data) or 0.0
            self._load_tank_diag[subentry_id] = {
                "tank_remaining_min": round(remaining, 1),
                "tank_learned_full_min": round(learned, 1),
                "tank_samples": len(self._load_tank_samples.get(subentry_id, [])),
            }
            if self._load_power_warning.get(subentry_id, False):
                continue  # already latched full — F-L7 warning covers it
            if (
                planned_upcoming.get(subentry_id, False)
                and remaining < TANK_WARN_LEAD_MIN
                and subentry_id not in self._load_tank_notified
            ):
                self._load_tank_notified.add(subentry_id)
                await self._notify_tank_full_soon(subentry.title, remaining)

    async def _notify_tank_full_soon(self, title: str, remaining_min: float) -> None:
        """Push the "tank nearly full" warning to the global notify targets
        (V6), reusing the power-warning target list. No targets -> no-op; each
        target is called independently so one stale service cannot block."""
        targets = self.raw_config.get(CONF_WARNING_NOTIFY_TARGETS) or []
        if not targets:
            return
        msg_title = message(self.hass, "tank_title", name=title)
        body = message(
            self.hass, "tank", name=title, minutes=max(0, round(remaining_min))
        )
        for service in targets:
            try:
                await self.hass.services.async_call(
                    "notify",
                    service,
                    {"title": msg_title, "message": body},
                    blocking=False,
                )
            except Exception as err:
                _LOGGER.warning(
                    "Tank notification to notify.%s failed: %s",
                    service,
                    err,
                )

    def _update_plan_active(self, result) -> None:
        """Track each load's plan activation and its learning permission.

        At the OFF->ON edge of a recommendation, `_load_learn_ok` snapshots
        whether the measured outlet was idle: only then did the draw start
        in response to the plan, so only then may it train the planning
        power. Without the snapshot, a pre-existing manual/foreign draw
        would be learned on the first active cycle, flip the next plan to
        inactive, get deleted again, and so on — a period-2 recommendation
        oscillation (adversarial-review finding, 2026-07-05).
        """
        for load_plan in result.load_plans:
            prev = self._load_plan_active.get(load_plan.load_id, False)
            sub = self.entry.subentries.get(load_plan.load_id)
            active = (
                load_plan.active_now
                and sub is not None
                and self.load_bm_enabled(load_plan.load_id)
                and load_sources_available(self, sub.data)
            )
            if active and not prev:
                self._load_learn_ok[load_plan.load_id] = not self._draw_above_standby(
                    load_plan.load_id
                )
            elif not active:
                self._load_learn_ok.pop(load_plan.load_id, None)
            self._load_plan_active[load_plan.load_id] = active

    def _load_standby_bar(self, data: Mapping[str, Any]) -> float:
        """The single standby threshold, reused by the median learner, the G2
        stale-SOC evidence path, and the F4 rec-only evidence check: readings
        below max(10 W, STANDBY_FRACTION * nominal) are standby/idle draw, not a
        charge sample (2026-07-05 live incident: a 400 W dehumidifier idling at
        ~20 W cleared the old flat 10 W bar and got planned at 22 W)."""
        return max(10.0, STANDBY_FRACTION * float(data[CONF_LOAD_POWER_W]))

    def _draw_above_standby(self, subentry_id: str) -> bool:
        """True when the load's feedback currently reads above the standby
        threshold — i.e. something is already drawing on the measured
        outlet."""
        subentry = self.entry.subentries.get(subentry_id)
        if subentry is None:
            return False
        data = subentry.data
        if not data.get(CONF_LOAD_POWER_ENTITY):
            return False
        raw = self._read_power_w(data[CONF_LOAD_POWER_ENTITY])
        if raw is None:
            return False
        return raw >= self._load_standby_bar(data)

    def _update_gate_calibration(self, config: SystemConfig, soc: float) -> None:
        """Track the SOC bracket where the real battery voltage crosses the
        48 V PSU output (F-N3 phase 3). The gate SOC proxy should sit near
        this crossing; the bracket is exposed as a hint for the operator.

        Because the bus voltage sags under load, the two edges can overlap;
        both are surfaced raw so the operator can judge in-season.
        """
        entity_id = self.raw_config.get(CONF_BATTERY_VOLTAGE_ENTITY)
        if not entity_id or not config.support.configured:
            return
        voltage = self._read_float(entity_id)
        if voltage is None or not (40.0 <= voltage <= 60.0):
            return  # missing or implausible reading
        threshold = config.support.psu48_output_voltage_v
        if voltage < threshold:
            # PSU would deliver here — remember the highest such SOC.
            prev = self._gate_cal["below_max_soc"]
            if prev is None or soc > prev:
                self._gate_cal["below_max_soc"] = soc
        else:
            # PSU gated off — remember the lowest such SOC.
            prev = self._gate_cal["above_min_soc"]
            if prev is None or soc < prev:
                self._gate_cal["above_min_soc"] = soc

    def _gate_calibration_diag(self, config: SystemConfig) -> dict[str, Any]:
        below = self._gate_cal["below_max_soc"]
        above = self._gate_cal["above_min_soc"]
        cells = int(self.raw_config.get(CONF_BATTERY_CELLS_SERIES, 16))
        threshold = config.support.psu48_output_voltage_v
        suggested = None
        if below is not None and above is not None and below <= above:
            suggested = round((below + above) / 2.0, 1)
        return {
            "threshold_v": threshold,
            "volt_per_cell": round(threshold / cells, 3) if cells else None,
            "delivering_below_soc_max": below,
            "gated_above_soc_min": above,
            "suggested_gate_soc": suggested,
            "gate_soc_active": config.support.gate_soc_percent,
            **(
                {"adaptive": self.voltage_gate.diagnostic(dt_util.now())}
                if config.support.adaptive_voltage_gate
                else {}
            ),
        }

    def _bm_load_active(self, subentry_id: str) -> bool:
        """True while the load runs at the integration's own request.

        Switched loads: the real charging state (plug AND enable on, healed
        from entity states every cycle — the feedback meters the device
        itself, so even a manually started charge yields correct device
        data; contamination is bounded by the switch dwell). Recommendation-
        only loads: the last plan's slot-0 activation AND a clean start
        (see _update_plan_active). Feedback samples outside these windows
        come from manual runs or foreign consumers on the measured outlet
        and must not train the planning power (operator decision F-L6,
        2026-07-05: manual activations must not influence future planning).
        """
        if subentry_id in self.cascade_manager.managed_load_ids():
            return self.cascade_manager.load_is_active(subentry_id)
        if subentry_id in self._load_charging_active:
            return bool(self._load_charging_active[subentry_id])
        return bool(self._load_plan_active.get(subentry_id)) and bool(
            self._load_learn_ok.get(subentry_id, False)
        )

    @staticmethod
    def _load_soc_within_window(stamp: datetime | None, now: datetime) -> bool:
        if stamp is None or stamp.tzinfo is None:
            return False
        age = dt_util.as_utc(now) - dt_util.as_utc(stamp)
        return timedelta(0) <= age <= timedelta(hours=LOAD_SOC_CACHE_MAX_AGE_HOURS)

    def _remember_load_soc(
        self, load_id: str, entity: str, value: float, published: datetime
    ) -> None:
        stamp = published.isoformat()
        cached = self._load_soc_cache.get(load_id)
        if cached and cached.get("entity_id") == entity:
            previous = cached.get("observed_at")
            if previous == stamp and cached.get("soc") == value:
                return
        # Persist an unchanged value on its first report each UTC day.
        # Rereading a publication never moves its timestamp.
        self._load_soc_cache[load_id] = {
            "entity_id": entity,
            "soc": value,
            "ts": stamp,
            "observed_at": stamp,
        }
        if (
            cached is None
            or cached.get("soc") != value
            or cached.get("entity_id") != entity
            or str(cached.get("observed_at"))[:10] != stamp[:10]
        ):
            self._save_persistent_state()

    def _cached_load_soc(
        self, load_id: str, entity: str, now: datetime
    ) -> tuple[float, datetime, datetime | None] | None:
        cached = self._load_soc_cache.get(load_id)
        if not isinstance(cached, dict) or cached.get("entity_id") != entity:
            return None
        value = cached.get("soc")
        observed = cached.get("observed_at")
        # Legacy stores tracked the reread instead of the publication.
        raw_stamp = cached.get("ts") if observed is None else observed
        if (
            not isinstance(value, int | float)
            or isinstance(value, bool)
            or not 0 <= value <= 100
            or not isinstance(raw_stamp, str)
        ):
            return None
        try:
            stamp = datetime.fromisoformat(raw_stamp)
            if self._load_soc_within_window(stamp, now):
                return float(value), stamp, stamp if observed is not None else None
        except ValueError, OverflowError:
            pass
        return None

    @staticmethod
    def _soc_observation(
        soc: float | None, source: str, observed: datetime | None, now: datetime
    ) -> dict[str, Any]:
        """HA publication provenance only; never a physical freshness guarantee.

        Legacy cache timestamps track rereads, not source publications. Keep
        those separate and leave unavailable publication ages explicitly unknown.
        """
        age = None
        if observed is not None and observed.tzinfo is not None:
            elapsed = (dt_util.as_utc(now) - observed).total_seconds()
            if 0 <= elapsed <= LOAD_SOC_CACHE_MAX_AGE_HOURS * 3600:
                age = elapsed
        return {
            "source": source if soc is not None else "unknown",
            "soc_percent": soc,
            "observed_at": observed.isoformat()
            if observed is not None and age is not None
            else None,
            "age_seconds": age,
            "captured_at": now.isoformat(),
        }

    def load_bm_enabled(self, load_id: str) -> bool:
        """Whether the load is enabled in both BM and its HA device registry."""
        return self._load_bm_enabled.get(
            load_id, True
        ) and not self.load_device_disabled(load_id)

    def load_device_disabled(self, load_id: str) -> bool:
        """Read the specific BM subentry device at the point of use."""
        entry_id = self.entry.entry_id
        device = dr.async_get(self.hass).async_get_device_by_identifier(
            (DOMAIN, f"{entry_id}_{load_id}"), entry_id
        )
        return bool(
            device is not None
            and device.config_subentry_id == load_id
            and device.disabled
        )

    def _disabled_load_devices(self) -> set[str]:
        return {
            load_id
            for load_id, sub in self.entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE_LOAD
            and self.load_device_disabled(load_id)
        }

    @callback
    def start_load_device_monitor(self) -> None:
        self._load_devices_disabled = self._disabled_load_devices()
        self._unsub_load_devices = self.hass.bus.async_listen(
            dr.EVENT_DEVICE_REGISTRY_UPDATED, self._load_device_changed
        )

    @callback
    def _load_device_changed(
        self, event: Event[dr.EventDeviceRegistryUpdatedData]
    ) -> None:
        if self._actuation_shutdown or (
            event.data["action"] == "update"
            and not {"disabled_by", "config_subentry_id", "identifiers"}.intersection(
                event.data.get("changes", {})
            )
        ):
            return
        disabled = self._disabled_load_devices()
        if disabled == self._load_devices_disabled:
            return
        newly_disabled = disabled - self._load_devices_disabled
        self._load_device_reenable_pending.update(
            self._load_devices_disabled - disabled
        )
        self._load_device_reenable_pending.difference_update(newly_disabled)
        self._load_devices_disabled = disabled
        self._load_device_revision += 1
        if not self._control_ready:
            return  # Apply the handover after persisted ownership has loaded.
        probe_released = False
        for load_id in newly_disabled:
            probe_released |= self._release_load_control(load_id)
            self._load_deviation_since.pop(load_id, None)
            published = (self.data or {}).get("load_plans", {}).get(load_id)
            if published is not None:
                published.update(
                    input_diagnostics(self, load_id),
                    device_disabled=True,
                    available=False,
                    active=False,
                    power_warning=False,
                    charging_active=False,
                    planned_hours=0,
                    planned_energy_kwh=0.0,
                    today_kwh=0.0,
                    tomorrow_kwh=0.0,
                    daily=[],
                    schedule=[],
                )
        if newly_disabled:
            self._save_persistent_state()
            self.async_update_listeners()
        if probe_released:
            self.entry.async_create_background_task(
                self.hass,
                self.grid_charge.save(require_write=False),
                "battery_manager_release_disabled_probe",
            )
        self._schedule_replan()

    async def async_release_load(
        self, load_id: str, *, input_only: bool = False
    ) -> None:
        """BM-LAST-024: revoke immediately, acknowledge only durable authority."""
        if input_only:
            self.take_over_load_input(load_id)
        else:
            self.set_load_enabled(load_id, False)
        generation = self._load_control_generation.get(load_id, 0)
        actors = self._load_released_actors.get(load_id)
        plug = self.entry.subentries[load_id].data.get(CONF_LOAD_CONTROL_SWITCH)
        token = self._unconfirmed_releases[load_id] = object()
        if not input_only:
            self._unconfirmed_full_releases.add(load_id)
        if self.grid_storage.release_probe_input(load_id):
            await self.grid_charge.save()

        def released(data: dict[str, Any]) -> bool:
            marker = data.get("load_power_calibration_active")
            return (
                not data["plug_owned"].get(load_id)
                and load_id not in data["plug_owned_entities"]
                and not data["load_actor_requests"].get(plug, {}).get("desired")
                and not (
                    isinstance(marker, dict)
                    and marker.get("load_id") == load_id
                    and marker.get("stop_plug")
                )
                and data["load_control_generation"].get(load_id, 0) == generation
                and (
                    input_only
                    or (
                        data["load_bm_enabled"].get(load_id) is False
                        and data["load_released_actors"].get(load_id) == actors
                    )
                )
            )

        if not self._control_ready or not await self._store.async_book_handover(
            self._persistent_payload, released
        ):
            raise HomeAssistantError("Could not save load handover. Retry the release.")
        if self._unconfirmed_releases.get(load_id) is token:
            self._unconfirmed_releases.pop(load_id)
            self._unconfirmed_full_releases.discard(load_id)

    def take_over_load_input(self, load_id: str) -> None:
        """Relinquish BM input ownership without changing relays or planning."""
        sub = self.entry.subentries.get(load_id)
        if sub is None:
            return
        self._load_plug_owned[load_id] = False
        self._load_plug_owned_entities.pop(load_id, None)
        self._load_input_on_since.pop(load_id, None)
        binding = self._load_power_calibration_binding
        if binding is not None and binding.load_id == load_id:
            self._load_power_calibration_binding = replace(
                binding, stop_plug=False, plug_context=None, manual_input=True
            )
        plug = sub.data.get(CONF_LOAD_CONTROL_SWITCH)
        if isinstance(plug, str):
            request = self._load_actor_requests.get(plug)
            if request is not None and request.desired:
                self._load_actor_requests.pop(plug, None)
        self._save_persistent_state()
        if self.data and load_id in self.data.get("load_plans", {}):
            self.data["load_plans"][load_id].update(input_diagnostics(self, load_id))
        self.async_update_listeners()

    def released_load_actors(self, only_load_id: str | None = None) -> set[str]:
        """Actors reserved for manual use, including old persisted wiring.

        Retain disabled bindings across reassignment/restart: a stale cleanup
        must never regain authority merely because options changed first.
        """
        actors: set[str] = set()
        for load_id, sub in self.entry.subentries.items():
            if (
                sub.subentry_type != SUBENTRY_TYPE_LOAD
                or (only_load_id is not None and load_id != only_load_id)
                or (
                    load_id not in self._load_devices_disabled
                    and load_id not in self._load_device_reenable_pending
                    and self.load_bm_enabled(load_id)
                )
            ):
                continue
            actors.update(self._load_released_actors.get(load_id, ()))
            actors.update(sub.data[key] for key in LOAD_ACTOR_KEYS if sub.data.get(key))
            if (path := self.grid_storage.paths.get(load_id)) is not None:
                actors.update(path.actors)
            for state in self._cascade_state.values():
                topology = state.get("actor_topology") or {}
                entries = list(topology.get("members", ()))
                entries.append(
                    (topology.get("terminal_id"), topology.get("terminal", {}))
                )
                for member_id, data in entries:
                    if member_id == load_id:
                        actors.update(
                            data[key] for key in LOAD_ACTOR_KEYS if data.get(key)
                        )
        return actors

    def _release_load_control(self, load_id: str) -> bool:
        """Revoke volatile obligations synchronously, without device commands."""
        probe_released = self.grid_storage.release_probe_input(load_id)
        actors = self.released_load_actors(load_id)
        if binding := self._load_plug_owned_entities.get(load_id):
            actors.add(binding)
        actors.update(
            actor
            for actor, request in self._load_actor_requests.items()
            if request.owner == "load:" + load_id
        )
        self._load_released_actors[load_id] = sorted(
            set(self._load_released_actors.get(load_id, ())) | actors
        )
        self._load_control_generation[load_id] = (
            self._load_control_generation.get(load_id, 0) + 1
        )
        self._load_action_generation[load_id] = (
            self._load_action_generation.get(load_id, 0) + 1
        )
        self._load_plug_owned[load_id] = False
        self._load_plug_owned_entities.pop(load_id, None)
        self._load_input_on_since.pop(load_id, None)
        self._load_run_deadline.pop(load_id, None)
        self._cancel_off_timer(load_id)
        self._load_charging_active.pop(load_id, None)
        self._load_plan_active.pop(load_id, None)
        self._load_learn_ok.pop(load_id, None)
        self._load_latch_hold.discard(load_id)
        self._stale_shed_pending.discard(load_id)
        self.live_ac.revoked_load_starts.pop(load_id, None)
        for actor in actors:
            self._load_actor_requests.pop(actor, None)
            self._load_on_edges.pop(actor, None)
        self._complete_power_calibration_release(load_id)
        if self._load_power_calibration_id == load_id:
            already_aborting = self._load_power_calibration_abort_requested
            starting = (
                self.load_power_calibration_diagnostics(load_id)["state"] == "starting"
            )
            self._load_power_calibration_abort_requested = True
            self._load_power_calibration_binding = None
            self._set_power_calibration_diag(load_id, state="aborted")
            task = self._load_power_calibration_task
            if task is not None and not starting and not already_aborting:
                task.cancel()
        self.cascade_manager.release_member_control(load_id)
        return probe_released

    def set_load_enabled(self, load_id: str, enabled: bool) -> None:
        """OFF immediately hands actors to the operator; ON permits fresh plans."""
        if enabled and load_id in self._device_control_physical:
            raise HomeAssistantError("Wait for the manual device command to finish")
        if enabled and load_id in self._unconfirmed_releases:
            raise HomeAssistantError(
                "Retry the unconfirmed load release before enabling control"
            )
        self._load_bm_enabled[load_id] = bool(enabled)
        previous = self._pause_tasks.pop(load_id, None)
        if previous is not None:
            previous.cancel()
        if not enabled:
            self._release_load_control(load_id)
        elif (
            self.load_bm_enabled(load_id)
            and load_id not in self._load_device_reenable_pending
        ):
            self._load_released_actors.pop(load_id, None)
        self._save_persistent_state()

    def discard_soc_refresh_start(
        self, load_id: str, plug: str, request: ActorRequest
    ) -> None:
        if self._load_actor_requests.get(plug) is not request:
            return
        self._load_actor_requests.pop(plug)
        self._save_persistent_state()
        execution = (
            (self.data or {}).get("load_plans", {}).get(load_id, {}).get("execution")
        )
        if (
            execution
            and (requests := execution.get("actor_requests", {}))
            .get(plug, {})
            .get("requested_at")
            == request.requested_at.isoformat()
        ):
            requests.pop(plug)
            self.async_update_listeners()
        self.hass.async_create_task(self.async_request_refresh())

    async def _switch_load_entity(
        self,
        entity_id: str,
        desired: bool,
        *,
        actor_owner: str | None = None,
        grid_stop: GridStopEvidence | None = None,
    ) -> bool:
        """Confirm physical feedback and limit retries, including service failures."""
        if desired and (
            not coordinate_request_current(self)
            or (
                actor_owner
                and actor_owner.removeprefix("load:") in self._unconfirmed_releases
            )
        ):
            return False
        if entity_id in self.released_load_actors():
            return False
        state = self.hass.states.get(entity_id)
        previous = self._load_actor_requests.get(entity_id)
        if state is not None and state.state == ("on" if desired else "off"):
            if not desired:
                remember_displaced_start(self, entity_id, previous)
            self._load_actor_requests.pop(entity_id, None)
            return True
        now = dt_util.now()
        if (
            previous is not None
            and previous.desired == desired
            and previous.state != "confirmed"
        ):
            # A confirmed command is complete. If the device subsequently
            # reports the opposite state, stopping it again is a new action,
            # not a retry of the old request subject to the failure backoff.
            if (
                elapsed(now, previous.requested_at)
            ).total_seconds() < LOAD_RETRY_INTERVAL_S:
                return False
            if state is None or state.state not in ("on", "off"):
                return False
        request = ActorRequest(desired, now, owner=actor_owner)
        bind_coordinate_request(self, request)
        manual_wake = request.command is not None and request.command.soc_refresh_start
        context = Context() if desired and request.command is not None else None
        if context is not None:
            request.context_id = context.id
        remember_displaced_start(self, entity_id, previous)
        self._load_actor_requests[entity_id] = request
        self._save_persistent_state()
        if desired and (
            not coordinate_request_current(self)
            or (
                actor_owner
                and actor_owner.removeprefix("load:") in self._unconfirmed_releases
            )
        ):
            request.state = "coordinate_changed"
            coordinate_request_revoked(self, entity_id, request)
            if manual_wake and request.command is not None:
                self.discard_soc_refresh_start(
                    request.command.load_id, entity_id, request
                )
            return False
        calibration = (
            request.command.calibration_confirmation if request.command else None
        )
        binding = self._load_power_calibration_binding
        if (
            desired
            and calibration is not None
            and binding is not None
            and binding.plug == entity_id
            and binding.manual_input
        ):
            request.state = "service_failed"
            return False
        if (
            desired
            and calibration is not None
            and binding is not None
            and binding.plug == entity_id
            and context is not None
        ):
            binding = replace(binding, stop_plug=True, plug_context=context.id)
            self._load_power_calibration_binding = binding
            if (
                not await self._store.async_book_load_calibration(
                    binding, self._persistent_payload
                )
                or self._load_power_calibration_binding is not binding
                or self._load_actor_requests.get(entity_id) is not request
                or not coordinate_request_current(self)
                or self._entity_tristate(entity_id) is not False
            ):
                request.state = "service_failed"
                return False
        if (
            desired
            and request.command is not None
            and request.command.grid_permission is not None
        ):
            load_id = request.command.load_id
            try:
                prepared = await grid_storage.prepare_start(
                    self,
                    load_id,
                    entity_id,
                    lambda: (
                        self._load_actor_requests.get(entity_id) is request
                        and coordinate_request_current(self)
                        # The journal write can outlive our actor ownership.
                        # Reject here while the unsent edge can still be removed.
                        and (
                            not manual_wake
                            or self._switch_entity_owned(entity_id, True, actor_owner)
                        )
                    ),
                )
            except BaseException:
                if manual_wake:
                    self.discard_soc_refresh_start(load_id, entity_id, request)
                raise
            if not prepared:
                request.state = "service_failed"
                if manual_wake:
                    self.discard_soc_refresh_start(load_id, entity_id, request)
                return False
        request.sent = True
        if not desired and request.command is not None:
            command = request.command
            if command.coordinate_cleanup is not None:
                grid_stop = cleanup_grid_stop(self, command.load_id, entity_id)
            else:
                grid_stop = grid_stop or command.grid_stop
        if grid_stop is not None:
            switched = await self._switch_entity(
                entity_id, desired, actor_owner=actor_owner, grid_stop=grid_stop
            )
        elif context is None:
            switched = await self._switch_entity(
                entity_id, desired, actor_owner=actor_owner
            )
        else:
            switched = await self._switch_entity(
                entity_id, desired, actor_owner=actor_owner, context=context
            )
        if (
            desired
            and request.command is not None
            and request.command.grid_permission is not None
            and (path := self.grid_storage.paths.get(request.command.load_id))
            is not None
            and grid_storage.reported(self, entity_id) is True
        ):
            path.pending.pop(entity_id, None)
        if (
            self._load_actor_requests.get(entity_id) is not request
            or request.state == "coordinate_changed"
            or desired
            and reject_foreign_load_on(self, entity_id)
        ):
            return False
        if desired and (
            not coordinate_request_current(self)
            or (
                actor_owner
                and actor_owner.removeprefix("load:") in self._unconfirmed_releases
            )
        ):
            request.state = "coordinate_changed"
            coordinate_request_revoked(self, entity_id, request)
            return False
        if not switched:
            request.state = "service_failed"
            return False
        if desired and calibration is not None:
            confirmed = await confirm_state(
                self.hass,
                entity_id,
                True,
                deadline=asyncio.get_running_loop().time() + calibration.timeout,
            )
        else:
            confirmed = await confirm_state(self.hass, entity_id, desired)
        if (
            self._load_actor_requests.get(entity_id) is not request
            or request.state == "coordinate_changed"
            or desired
            and reject_foreign_load_on(self, entity_id)
        ):
            return False
        if desired and (
            not coordinate_request_current(self)
            or (
                actor_owner
                and actor_owner.removeprefix("load:") in self._unconfirmed_releases
            )
        ):
            request.state = "coordinate_changed"
            coordinate_request_revoked(self, entity_id, request)
            return False
        if not confirmed or (
            desired and not confirms_load_on(self, entity_id, request)
        ):
            request.state = "confirmation_failed"
            return False
        request.state = "confirmed"
        return True

    def power_calibration_supported(self, load_id: str) -> bool:
        return power_calibration.supported(self, load_id)

    def power_calibration_button_available(self, load_id: str) -> bool:
        """The active load's button remains available so a second press aborts."""
        return (
            load_id not in self.grid_storage.owned
            and self.power_calibration_supported(load_id)
            and self.load_bm_enabled(load_id)
            and self._load_power_calibration_id in (None, load_id)
            and self._load_power_calibration_restored is None
        )

    def load_power_calibration_diagnostics(self, load_id: str) -> dict[str, Any]:
        """Volatile progress/result details exposed on the planning-power sensor."""
        return dict(self._load_power_calibration_diag.get(load_id, {"state": "idle"}))

    def load_planning_power_diagnostics(self, load_id: str) -> dict[str, Any]:
        """Exact scalar and source used by the latest published plan."""
        plan_data = ((self.data or {}).get("load_plans") or {}).get(load_id, {})
        subentry = self.entry.subentries.get(load_id)
        configured = (
            float(subentry.data.get(CONF_LOAD_POWER_W, 0.0)) if subentry else None
        )
        return {
            "planning_power_w": plan_data.get("planning_power_w"),
            "source": plan_data.get("planning_power_source"),
            "configured_power_w": configured,
            "learned_power_w": self._load_learned_power_w.get(load_id),
            "calibration": self.load_power_calibration_diagnostics(load_id),
        }

    def _set_power_calibration_diag(self, load_id: str, **values: Any) -> None:
        diag = dict(self._load_power_calibration_diag.get(load_id, {}))
        diag.update(values)
        self._load_power_calibration_diag[load_id] = diag
        self.async_update_listeners()

    async def async_toggle_load_power_calibration(self, load_id: str) -> None:
        """Start a bounded manual probe, or abort it on a second button press."""
        if load_id in self.grid_storage.owned or self.grid_charge.block_export:
            raise HomeAssistantError("Grid charging owns the charging path")
        await power_calibration.toggle(self, load_id)

    async def _run_load_power_calibration(
        self,
        load_id: str,
        data: Mapping[str, Any],
        baseline_w: float,
        *,
        control_generation: int | None = None,
    ) -> None:
        """Actuate, sample new sensor publications, learn their median, release."""
        if control_generation is None:
            control_generation = self._load_control_generation.get(load_id, 0)
        await power_calibration.run(
            self,
            power_calibration.CalibrationRun(
                load_id, data, baseline_w, control_generation
            ),
            power_calibration.CalibrationLimits(
                actor_confirm_timeout_s=POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S,
                jump_fraction=POWER_CALIBRATION_JUMP_FRACTION,
                max_total_s=POWER_CALIBRATION_MAX_TOTAL_S,
                min_measure_s=POWER_CALIBRATION_MIN_MEASURE_S,
                min_sample_interval_s=POWER_CALIBRATION_MIN_SAMPLE_INTERVAL_S,
                min_samples=POWER_CALIBRATION_MIN_SAMPLES,
                poll_s=POWER_CALIBRATION_POLL_S,
                start_wait_s=POWER_CALIBRATION_START_WAIT_S,
            ),
        )

    def _complete_power_calibration_release(self, load_id: str) -> None:
        self._load_power_calibration_release.discard(load_id)
        if self._load_power_calibration_restored == load_id:
            self._load_power_calibration_restored = None
            self._load_power_calibration_binding = None
        self._save_persistent_state()

    async def async_recover_power_calibration(self) -> None:
        """Stop a probe that was persisted active across an integration reload."""
        await power_calibration.recover(self)

    def _load_is_running(
        self, load_id: str, data: Mapping[str, Any], now: datetime
    ) -> bool:
        """True while the load REALLY draws power (runtime counter, v0.7.18).

        Uses the configured power-feedback sensor when present (so any real run
        counts, including manual ones). Without usable power feedback it falls
        back to BM's own "load is on" signal: the real charging state for a
        switched load, else — for a recommendation-only load (no charging state) —
        the DEADLINE-CAPPED published `active` (FIX-12), mirroring
        `_effective_load_active`. The raw plan-active flag would over-credit
        runtime across a night pre-drain block glued to the following day, where
        the published `active` is capped off between the frozen deadline and its
        re-anchor."""
        power_entity = data.get(CONF_LOAD_POWER_ENTITY)
        if power_entity:
            power = self._read_power_w(power_entity)
            if power is not None:
                return power > LOAD_RUNTIME_MIN_W
        if load_id in self._load_charging_active:
            return bool(self._load_charging_active[load_id])
        # G4: the plan-based fallback (recommendation-only loads without a
        # power reading) must not accrue runtime while the floor guard holds
        # everything off — the published `active` the operator follows is
        # False, so the device is not running at BM's request.
        if self._floor_guard_active:
            return False
        if not self._load_plan_active.get(load_id, False):
            return False
        deadline = self._load_run_deadline.get(load_id)
        return deadline is None or instant(now) < instant(deadline)

    def _update_load_runtime(self, now: datetime) -> None:
        """Accumulate real active runtime per load with a capped tick.

        `_load_run_since` holds the timestamp of the last tick while running (a
        live cursor, not the run start). Each cycle — and on the power-sensor
        events that trigger a refresh — the elapsed time since that cursor is
        added while the load runs, and the final partial is added on the off
        transition. Any single tick is capped at ``LOAD_RUNTIME_TICK_MAX_S``, so a
        normal 300 s cycle is never clipped while a stalled loop or a clock jump
        within a session can never inflate the counter (a gap longer than the cap
        adds nothing). A restart gap is handled separately by not persisting the
        cursor, so the first post-restart tick only re-arms it."""
        for subentry_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_LOAD:
                continue
            running = self._load_is_running(subentry_id, subentry.data, now)
            last = self._load_run_since.get(subentry_id)
            if last is not None:
                delta = (elapsed(now, last)).total_seconds()
                if 0.0 < delta <= LOAD_RUNTIME_TICK_MAX_S:
                    self._load_runtime_seconds[subentry_id] = (
                        self._load_runtime_seconds.get(subentry_id, 0.0) + delta
                    )
            if running:
                self._load_run_since[subentry_id] = now
            else:
                self._load_run_since.pop(subentry_id, None)

    def load_runtime_minutes(self, load_id: str) -> float:
        """Accumulated real runtime in minutes.

        Current as of the last update cycle: ``_update_load_runtime`` runs at the
        top of every refresh before entities read this, so the in-progress run is
        already folded in."""
        return self._load_runtime_seconds.get(load_id, 0.0) / 60.0

    async def reset_load_runtime(self, load_id: str) -> None:
        """Reset a load's runtime counter to zero (reset button, v0.7.18). A run
        in progress restarts its cursor from now so only post-reset time counts.

        V6 (F-TANK): the reset button also means "tank emptied" — start a fresh
        tank cycle. Any pending tank-full capture is dropped (a manual reset
        precedes the auto-detected latch release and would otherwise learn a
        premature sample) and the one-per-cycle notification gate is re-armed.

        F10 (F-TANK recovery): the reset is also the explicit operator signal
        that the deadlock cause is fixed, so a latched F-L7 power warning is
        cleared here. F5 plans a latched load at ~0 W and the BM then never
        commands it, so the latch — which clears only while the load runs
        BM-commanded and back in band — can otherwise never release on its own.
        The pending tank-full capture is dropped BEFORE the release below so the
        release path learns no premature sample (a manual reset is not an
        observed full-tank cycle). Self-correcting: if the tank is really still
        full the power collapses again next run and the latch returns after the
        F-L7 dwell."""
        self._load_runtime_seconds[load_id] = 0.0
        if load_id in self._load_run_since:
            self._load_run_since[load_id] = dt_util.utcnow()
        self._load_tank_full_min.pop(load_id, None)
        self._load_tank_notified.discard(load_id)
        if self._load_power_warning.get(load_id, False):
            self._load_deviation_since.pop(load_id, None)
            subentry = self.entry.subentries.get(load_id)
            title = subentry.title if subentry is not None else load_id
            await self._set_power_warning(load_id, title, False)
        self._save_persistent_state()
        self.async_update_listeners()

    def _tank_enabled(self, data: Mapping[str, Any]) -> bool:
        """True iff the consumable-tank model is opted in for this load (V6).

        Requires a configured full-tank runtime > 0 AND a power-feedback sensor
        (the tank-full / tank-emptied events are detected via the power-warning
        latch, which needs feedback). 0 = off is the safety anchor: exactly the
        pre-feature behaviour, no runtime cap."""
        return float(data.get(CONF_LOAD_TANK_FULL_RUNTIME_MIN, 0) or 0) > 0.0 and bool(
            data.get(CONF_LOAD_POWER_ENTITY)
        )

    def _tank_learned_full_min(
        self, subentry_id: str, data: Mapping[str, Any]
    ) -> float:
        """Learned full-tank runtime in minutes (V6): the median of the last
        observed tank-full samples, or the configured starting estimate while no
        sample exists yet."""
        samples = self._load_tank_samples.get(subentry_id)
        if samples:
            return float(median(samples))
        return float(data.get(CONF_LOAD_TANK_FULL_RUNTIME_MIN, 0) or 0)

    def _tank_remaining_min(
        self, subentry_id: str, data: Mapping[str, Any]
    ) -> float | None:
        """Remaining tank RUN time in minutes (V6), or None when the feature is
        off for this load. Learned full-tank runtime minus the runtime since the
        last emptying, clamped >= 0. Drives ONLY the emptying notification and
        diagnostics — never the planner (operator rule 2026-07-24: no preemptive
        curtailment; a really-full tank surfaces via the F5 power collapse)."""
        if not self._tank_enabled(data):
            return None
        learned = self._tank_learned_full_min(subentry_id, data)
        used = self.load_runtime_minutes(subentry_id)
        return max(0.0, learned - used)

    def _tank_record_sample(self, subentry_id: str, runtime_min: float) -> None:
        """Append a tank-full runtime sample (V6), keeping the last
        TANK_LEARN_SAMPLES. A non-positive sample is ignored (a spurious latch
        right after a reset must not poison the median)."""
        if runtime_min <= 0.0:
            return
        samples = self._load_tank_samples.setdefault(subentry_id, [])
        samples.append(round(runtime_min, 1))
        del samples[:-TANK_LEARN_SAMPLES]

    def tank_diagnostics(self, load_id: str) -> dict[str, Any] | None:
        """Tank model diagnostics for the runtime sensor (V6), or None when the
        feature is off for this load."""
        return self._load_tank_diag.get(load_id)

    def _update_soc_stale(
        self,
        subentry_id: str,
        title: str,
        live_soc: float | None,
        raw_power: float | None,
        sample_bar: float | None,
        charging: bool,
    ) -> bool:
        """Stale-SOC latch for one load (F-EXECUTOR-GUARDS G2, R5-R7).

        The fossibot integration serves cached SOC values with FRESH
        timestamps, so availability/age checks cannot catch a frozen reading
        and the planner keeps re-booking run after run against a frozen
        `remaining` (v0.8.1's executor cap only bounds a single run). While
        the device DEMONSTRABLY charges — `charging` (the real charging state
        for a switched load; the active recommendation for a rec-only load,
        F4) AND the raw feedback above the v0.6.2 standby bar (the single
        threshold, reused) — a SOC that stays EXACTLY unchanged for
        STALE_LOAD_SOC_MIN minutes is latched as stale. The evidence clock
        measures continuous charging against a frozen value, not wall time: it
        RESETS when charging stops or the sample bar is not met (an
        end-of-charge taper never accumulates false evidence), and loads
        without a SOC or power entity never latch (no evidence, R7). Unlatch:
        any DIFFERENT live reading, charging or not. Latch logs WARNING once,
        unlatch INFO once (change-gated). Returns True while latched."""
        frozen_value = self._load_soc_stale.get(subentry_id)
        if frozen_value is not None:
            if live_soc is not None and live_soc != frozen_value:
                del self._load_soc_stale[subentry_id]
                self._load_soc_frozen.pop(subentry_id, None)
                # Persist the release edge (the latch outlives reloads now).
                self._save_persistent_state()
                _LOGGER.info(
                    "Load %s: SOC reports %.1f%% again (was frozen at %.1f%%)"
                    " — stale latch cleared",
                    title,
                    live_soc,
                    frozen_value,
                )
            else:
                return True  # still frozen (or no reading): stay latched
        if (
            live_soc is None
            or raw_power is None
            or sample_bar is None
            or not charging
            or raw_power < sample_bar
        ):
            # No evidence this cycle: the clock resets (R7).
            self._load_soc_frozen.pop(subentry_id, None)
            return False
        evidence = self._load_soc_frozen.get(subentry_id)
        if evidence is None or evidence[0] != live_soc:
            self._load_soc_frozen[subentry_id] = (live_soc, dt_util.utcnow())
            return False
        if dt_util.utcnow() - evidence[1] >= timedelta(minutes=STALE_LOAD_SOC_MIN):
            self._load_soc_stale[subentry_id] = live_soc
            # Persist the latch edge immediately (the delayed save coalesces):
            # a reload must not drop it — audit 2026-08-02.
            self._save_persistent_state()
            _LOGGER.warning(
                "Load %s: SOC frozen at %.1f%% for %d+ minutes while actively"
                " charging — treating the reading as STALE and holding the"
                " load unavailable until the sensor reports a different value",
                title,
                live_soc,
                STALE_LOAD_SOC_MIN,
            )
            return True
        return False

    def _update_telemetry_freeze(
        self,
        subentry_id: str,
        title: str,
        live_soc: float | None,
        raw_power: float | None,
        rec_active: bool,
        sample_bar: float | None,
        input_off: bool,
        charge_gate_off: bool,
    ) -> bool:
        """Telemetry-freeze watchdog for energy-limited loads (F4, 2026-07-24
        forensics), independent of the switching path AND the G2 latch.

        The Fossibot B2 (recommendation-only) froze SOC AND input at 87.5 % /
        144 W for 95 h while the planner kept re-booking the same ~50 Wh top-up
        and the recommendation duty-cycled in the 15-min raster — displacing
        ~0.4 kWh of dehumidifier slots, with no warning. When BOTH the SOC and
        the measured power (at or above the standby bar) stay EXACTLY unchanged
        for FREEZE_STALE_HOURS while
        the recommendation was active at least once in the window, the
        telemetry is frozen: latch stale (WARNING once) and hold the load
        unavailable — the SAME consequence as the G2 stale-SOC guard. Recovery:
        any change in SOC or power releases the latch (INFO once). A plain
        last_changed watchdog is deliberately avoided (cached values carry
        fresh timestamps, so a legitimately idle device would false-positive);
        the key is EXACT stasis DESPITE an active recommendation over hours.
        A confirmed OFF charge gate resets only unlatched evidence: positive
        input can supply passthrough while charging is deliberately paused.
        Returns True while latched."""
        ref = self._load_freeze_ref.get(subentry_id)
        if sample_bar is not None and (
            (live_soc is not None and raw_power is not None and raw_power < sample_bar)
            or (
                input_off
                and live_soc is None
                and raw_power is None
                and ref is not None
                and ref[1] < sample_bar
            )
        ):
            # An unchanged full/idle Fossibot is expected. A recommendation
            # seen once near charge completion must not turn hours of 0 W
            # into a permanent start veto (October 2026 incident). Also remove
            # persisted false positives from the old rule without requiring
            # a SOC change that can only happen after charging is allowed.
            # With the external socket confirmed OFF, both onboard sensors
            # may be unavailable. Persisted standby evidence is sufficient
            # to repair that false latch; missing telemetry alone is not.
            self._load_freeze_ref.pop(subentry_id, None)
            if subentry_id in self._load_freeze_stale:
                self._load_freeze_stale.discard(subentry_id)
                self._save_persistent_state()
                _LOGGER.info(
                    "Load %s: standby is not frozen charging evidence"
                    " — freeze latch cleared",
                    title,
                )
            return False
        if subentry_id in self._load_freeze_stale:
            if (
                live_soc is not None
                and raw_power is not None
                and ref is not None
                and (live_soc != ref[0] or raw_power != ref[1])
            ):
                self._load_freeze_stale.discard(subentry_id)
                self._load_freeze_ref.pop(subentry_id, None)
                # Persist the release edge (the latch outlives reloads now).
                self._save_persistent_state()
                _LOGGER.info(
                    "Load %s: telemetry moving again (SOC %.1f%%, %.0f W) —"
                    " freeze latch cleared",
                    title,
                    live_soc,
                    raw_power,
                )
                return False
            return True  # still frozen (or no reading): stay latched
        if input_off or charge_gate_off or live_soc is None or raw_power is None:
            # A confirmed disconnected input cannot supply charging evidence,
            # including cached positive readings left over from the last run.
            # A closed charge gate can leave substantial passthrough power
            # with an unchanged SOC (Fossibot timer pause, October 2026).
            # Discard only the unlatched clock here: an OFF request alone
            # cannot clear an established fault or prove the input is OFF.
            self._load_freeze_ref.pop(subentry_id, None)
            return False
        if ref is None or ref[0] != live_soc or ref[1] != raw_power:
            # First sample, or telemetry moved: (re)start the window here.
            self._load_freeze_ref[subentry_id] = (
                live_soc,
                raw_power,
                dt_util.utcnow(),
                rec_active,
            )
            return False
        # SOC AND power both EXACTLY unchanged since the window start.
        rec_seen = ref[3] or rec_active
        if rec_seen != ref[3]:
            # The first recommendation starts evidence; preceding idle hours
            # must not cause an immediate latch on the very first start.
            self._load_freeze_ref[subentry_id] = (
                ref[0],
                ref[1],
                dt_util.utcnow(),
                rec_seen,
            )
            return False
        if rec_seen and dt_util.utcnow() - ref[2] >= timedelta(
            hours=FREEZE_STALE_HOURS
        ):
            self._load_freeze_stale.add(subentry_id)
            # Persist the latch edge immediately: a coordinator reload must
            # not drop it — audit 2026-08-02 (110 min duty-cycling, ~225 Wh).
            self._save_persistent_state()
            _LOGGER.warning(
                "Load %s: SOC %.1f%% and power %.0f W frozen for %d+ h while the"
                " recommendation was active — treating the telemetry as STALE"
                " and holding the load unavailable until either value changes",
                title,
                live_soc,
                raw_power,
                FREEZE_STALE_HOURS,
            )
            return True
        return False

    def _warn_estimate_overrun(
        self, subentry_id: str, title: str, learned: float, data
    ) -> None:
        """Sensor-lie observability (F-ROBUST-POWER): warn ONCE per run when
        the robust estimate exceeds 3x the configured nominal power. The
        median cannot detect a plausible frozen sensor value, and levels
        above nominal are legitimate (operator-raised charge rates), so this
        deliberately observes instead of clamping."""
        nominal = float(data[CONF_LOAD_POWER_W])
        if learned > 3.0 * nominal:
            if subentry_id not in self._load_power_overrun_warned:
                self._load_power_overrun_warned.add(subentry_id)
                _LOGGER.warning(
                    "Load %s: robust power estimate %.0f W exceeds 3x the"
                    " configured %.0f W — check the power sensor (frozen/"
                    "cached value?) or the configured nominal power",
                    title,
                    learned,
                    nominal,
                )
        else:
            self._load_power_overrun_warned.discard(subentry_id)

    def _get_load_states(
        self, now: datetime | None = None
    ) -> tuple[SurplusLoadState, ...]:
        if now is None:
            now = dt_util.utcnow()
        states = []
        self._load_soc_observations = {}
        # A disabled, hard-faulted or hands-off cascade cannot execute a
        # schedule. Remove its members and terminal from the effective plan so
        # the house-SOC trajectory, feed-in and competing load allocations do
        # not reserve energy for actors that are deliberately not owned.
        cascade_blocked = (
            self.cascade_manager.planning_blocked_load_ids()
            | blocked_load_ids(
                actor_claims(self.raw_config, self.entry.subentries),
                self.entry.subentries,
            )
        )
        available_sources = {
            load_id: self.load_bm_enabled(load_id)
            and load_sources_available(self, subentry.data)
            for load_id, subentry in self.entry.subentries.items()
            if subentry.subentry_type == SUBENTRY_TYPE_LOAD
        }
        for subentry in self.entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            # A downstream charge or terminal run requires every upstream
            # member. A terminal outage still permits independent charging.
            path = [
                *subentry.data.get(CONF_CASCADE_MEMBER_IDS, ()),
                subentry.data.get(CONF_CASCADE_TERMINAL_LOAD_ID),
            ]
            for index, load_id in enumerate(path):
                if not available_sources.get(load_id, False):
                    cascade_blocked.update(path[index:])
                    break

        for subentry_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_LOAD:
                continue
            data = subentry.data
            available = (
                available_sources[subentry_id] and subentry_id not in cascade_blocked
            )
            device_disabled = self.load_device_disabled(subentry_id)
            soc = None
            live_soc = None  # validated LIVE reading only (stale guard input)
            observation_source = "unknown"
            observation_stamp = None
            soc_stamp = None
            if soc_entity := data.get(CONF_LOAD_SOC_ENTITY):
                source = self.hass.states.get(soc_entity)
                raw_soc = soc_percent(source)
                if (
                    source is not None
                    and availability_reported(source)
                    and raw_soc is not None
                    and self._load_soc_within_window(source.last_reported, now)
                ):
                    soc = live_soc = raw_soc
                    soc_stamp = observation_stamp = source.last_reported
                    observation_source = "live-source"
                elif (
                    soc_source_sleeping(source)
                    and subentry_id not in self._load_soc_stale
                    and subentry_id not in self._load_freeze_stale
                    and (cached := self._cached_load_soc(subentry_id, soc_entity, now))
                    is not None
                ):
                    soc, soc_stamp, observation_stamp = cached
                    observation_source = "cached"
            self._load_soc_observations[subentry_id] = self._soc_observation(
                soc, observation_source, observation_stamp, now
            )
            measured = None
            raw = None
            min_sample_w = None
            zero_after = None
            if power_entity := data.get(CONF_LOAD_POWER_ENTITY):
                raw = self._read_power_w(power_entity)
                zero_after = power_zero_after(self.hass.states.get(power_entity))
                # Readings below a fraction of the nominal power are
                # standby draw, not a charge sample (a 400 W dehumidifier
                # idling at ~20 W cleared the old flat 10 W bar and got
                # planned at 22 W — 2026-07-05 live incident).
                min_sample_w = self._load_standby_bar(data)
                bm_active = self._bm_load_active(subentry_id)
                buf = self._load_power_samples.get(subentry_id)
                calibrating = self._load_power_calibration_id == subentry_id
                if calibrating:
                    # The manual probe owns its own publication-aware buffer
                    # and commits atomically on success. Feeding the normal
                    # learner here could change the persisted value before an
                    # abort, violating the probe's all-or-nothing contract.
                    self._load_power_samples.pop(subentry_id, None)
                elif raw is not None and raw >= min_sample_w and bm_active:
                    # F-ROBUST-POWER: append the accepted sample and serve the
                    # time-weighted windowed median. During warm-up (< 5 min
                    # accepted coverage) the estimate is None — start-up
                    # inrush can never be served or learned (supersedes the
                    # F-PLANNER-HONESTY R2a seed rule); planning falls back
                    # to learned/nominal via planning_power_w.
                    if buf is None:
                        buf = self._load_power_samples[subentry_id] = deque(
                            maxlen=power_learning.MAX_SAMPLES
                        )
                    buf.append((now, raw))
                    est = power_learning.robust_power_estimate(buf, now)
                    measured = est.watts
                    if measured is not None:
                        # Write-through: the persisted learned value always
                        # holds the run's CURRENT robust estimate ("last
                        # stable estimate wins"), so an OFF load later plans
                        # at its real level — sustained changes included,
                        # spikes excluded by construction. Persist only on
                        # >= 1 W movement: sub-watt jitter would otherwise
                        # re-trigger the delayed save every cycle (~dozens
                        # of .storage writes per run-hour, review finding).
                        learned = round(measured, 1)
                        prev_learned = self._load_learned_power_w.get(subentry_id)
                        if prev_learned is None or abs(learned - prev_learned) >= 1.0:
                            self._load_learned_power_w[subentry_id] = learned
                            self._save_persistent_state()
                        self._warn_estimate_overrun(
                            subentry_id, subentry.title, learned, data
                        )
                elif buf is not None:
                    if bm_active:
                        # Mid-run feedback gap (v0.5.1 semantics): keep
                        # serving the buffer's estimate; the last sample
                        # covers at most GAP_CAP_S, so a long outage decays
                        # into warm-up (None) rather than a stale value.
                        measured = power_learning.robust_power_estimate(buf, now).watts
                    else:
                        # Run over (or the device is being used outside the
                        # manager's plan): a taper/standby/foreign window
                        # must not stick as "measured" planning power. The
                        # LEARNED write-through value keeps serving.
                        del self._load_power_samples[subentry_id]
                        self._load_power_overrun_warned.discard(subentry_id)
            # F-EXECUTOR-GUARDS G2 (R6): a stale-latched load is held
            # unavailable — the planner stops re-booking against the frozen
            # `remaining`, and the plan-driven OFF runs through the normal
            # executor path.
            #
            # G2 evidence signal. A switched load uses its real charging state
            # (plug+enable). A recommendation-only load has no charging state,
            # but the recommendation drives the operator's manual plug-in — so
            # while it is active AND the raw feedback clears the standby bar
            # (checked inside _update_soc_stale) the device is demonstrably
            # charging, and the SOC-frozen latch can supervise it too (F4: the
            # Fossibot B2 rec-only telemetry-freeze was previously invisible to
            # G2 because _load_charging_active is never set for a rec-only
            # load). `_load_plan_active` holds the last published recommendation
            # — the very signal the operator acted on — a one-cycle lag the
            # 12-min G2 clock absorbs, exactly like the switched-load path.
            charging = (
                self._load_charging_active.get(subentry_id, False)
                if data.get(CONF_LOAD_CONTROL_SWITCH)
                else self._load_plan_active.get(subentry_id, False)
            )
            if self._update_soc_stale(
                subentry_id, subentry.title, live_soc, raw, min_sample_w, charging
            ):
                available = False
            # F4 telemetry-freeze watchdog: a redundant guard for energy-limited
            # loads independent of the switching path — SOC AND power frozen
            # EXACTLY for FREEZE_STALE_HOURS while the recommendation was active.
            if data.get(CONF_LOAD_ENERGY_LIMITED) and self._update_telemetry_freeze(
                subentry_id,
                subentry.title,
                live_soc,
                raw,
                self._load_plan_active.get(subentry_id, False),
                min_sample_w,
                bool(
                    (plug := data.get(CONF_LOAD_CONTROL_SWITCH))
                    and self._entity_tristate(plug) is False
                ),
                bool(
                    (gate := data.get(CONF_LOAD_CHARGE_ENABLE))
                    and self._entity_tristate(gate) is False
                ),
            ):
                available = False
            if (
                soc_entity
                and live_soc is not None
                and soc_stamp is not None
                and subentry_id not in self._load_soc_stale
                and subentry_id not in self._load_freeze_stale
            ):
                self._remember_load_soc(subentry_id, soc_entity, live_soc, soc_stamp)
            # F5 (2026-07-24): a LATCHED power warning (full tank — real draw
            # near 0 W despite an active recommendation) feeds the MEASURED
            # Ist-Leistung into planning so the planner stops booking phantom
            # full-power slots (24.07: 5.4 kWh phantom plan vs 2 W reality). The
            # latch is one cycle old here (_update_power_warnings runs at the end
            # of the cycle), exactly like the other coordinator-computed latches.
            # The learned/measured values stay untouched, so the release restores
            # normal planning power the same cycle. `raw` is the current feedback
            # reading (None -> 0 W: a full tank books nothing either way).
            saturated_power_w = None
            if self._load_power_warning.get(subentry_id, False):
                saturated_power_w = max(0.0, raw if raw is not None else 0.0)
            # V6 (F-TANK) is deliberately NOT fed into the planner: the tank
            # prediction only drives the emptying notification and diagnostics
            # (operator rule 2026-07-24: a dehumidifier is NEVER switched off
            # preemptively because the tank MIGHT be full — the device stops
            # itself when it really is, and THAT is detected via the power
            # collapse -> power-warning latch -> saturated_power_w above).
            projection = load_execution(self, subentry_id, data, now)
            plug = data.get(CONF_LOAD_CONTROL_SWITCH)
            power_unavailable_estimate = (
                not device_disabled
                and zero_after is not None
                and zero_after <= now
                and not data.get(CONF_LOAD_ENERGY_LIMITED)
                and subentry_id not in self.cascade_manager.managed_load_ids()
                and (
                    grid_storage.reported(self, plug) is False
                    if plug
                    else not available
                    and not self._load_plan_active.get(subentry_id, False)
                )
                and all(
                    request["state"] == "confirmed"
                    for request in projection["actor_requests"].values()
                )
            )
            # Keep estimating the demand of running and unconfirmed paths.
            # Another load can otherwise start while this one is still on.
            if power_unavailable_estimate:
                available = False
            states.append(
                SurplusLoadState(
                    load_id=subentry_id,
                    available=available,
                    not_before=projection["not_before"],
                    minimum_run_until=projection["minimum_run_until"],
                    predrain_not_before=projection["predrain_not_before"],
                    feedin_ready=not projection["confirmation_pending"]
                    and not power_unavailable_estimate,
                    # A reported active charging path is a continuation, not
                    # a fresh storage start. Unknown feedback cannot waive the
                    # minimum energy/duration for a new action.
                    on=not device_disabled and self._charging_is_active(data) is True,
                    soc_percent=soc,
                    measured_power_w=measured,
                    learned_power_w=self._load_learned_power_w.get(subentry_id),
                    saturated_power_w=saturated_power_w,
                    power_unavailable_estimate=power_unavailable_estimate,
                    soc_observed_at=(
                        fixed_local_time(dt_util.as_local(soc_stamp))
                        if soc_stamp is not None
                        else None
                    ),
                    soc_source=(
                        "live"
                        if live_soc is not None
                        else "cache"
                        if soc is not None
                        else "missing"
                    ),
                )
            )
        return tuple(states)

    def _appliance_is_running(self, data: Mapping[str, Any], latched: bool) -> bool:
        """Detection with hysteresis (F-SUBHOUR H2).

        A numeric detection entity starts a run at `power_threshold_w` and keeps
        it latched until the power drops below `off_threshold_w` (default = the
        on threshold, i.e. no hysteresis unless configured lower). A brief
        sub-threshold dip during a run (e.g. a dishwasher soak between heater
        bursts) therefore does not reset the run clock and re-inject the full
        energy. During an entity dropout the last (latched) state is held —
        but only up to APPLIANCE_DETECTION_MAX_DROPOUT_MIN, which the caller
        (_get_appliance_runs) enforces before delegating here."""
        entity_id = data.get(CONF_APPLIANCE_DETECTION_ENTITY)
        if not entity_id:
            return False
        state = appliance_source(self.hass, data, CONF_APPLIANCE_DETECTION_ENTITY)
        if state is None or state.state in ("unknown", "unavailable"):
            return latched  # hold last state during a dropout, do not reset
        # F-APPLIANCE-TELEMETRY: a ready dishwasher still reports 4.5 h.
        # Neither program duration nor a future end timestamp proves activity.
        if state.attributes.get("device_class") in (
            "duration",
            "timestamp",
        ) or entity_id in (
            data.get(CONF_APPLIANCE_REMAINING_TIME_ENTITY),
            data.get(CONF_APPLIANCE_TOTAL_TIME_ENTITY),
        ):
            return False
        try:
            power = float(state.state)
        except ValueError, TypeError:
            phase = state.state.lower()
            if phase in ("pause", "paused", "rinse_hold", "actionrequired"):
                return latched  # a pause belongs to the same measured cycle
            return phase in APPLIANCE_RUNNING_STATES
        on_th = float(data.get(CONF_APPLIANCE_POWER_THRESHOLD_W, 10.0))
        off_th = min(float(data.get(CONF_APPLIANCE_OFF_THRESHOLD_W, on_th)), on_th)
        if state.attributes.get("unit_of_measurement") == "kW":
            power *= 1000
        threshold = off_th if latched else on_th
        return math.isfinite(power) and power > 0 and power >= threshold

    def _appliance_program(self, key: str, data: Mapping[str, Any]) -> str | None:
        """Selected program is a preview only; a running cycle uses active program."""
        running = self._appliance_is_running(data, key in self._appliance_started)
        detection = appliance_source(self.hass, data, CONF_APPLIANCE_DETECTION_ENTITY)
        uncertain = detection is None or detection.state in {"unknown", "unavailable"}
        if key in self._appliance_learning.programs and (running or uncertain):
            return self._appliance_learning.programs[key]
        signal = (
            CONF_APPLIANCE_PROGRAM_ENTITY
            if running
            else CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY
        )
        return program_name(appliance_source(self.hass, data, signal))

    def _appliance_duration(
        self, data: Mapping[str, Any], now: datetime, key: str = ""
    ) -> float:
        return self.appliances.duration(data, now, key)[0]

    @staticmethod
    def _appliance_finished(state) -> bool:
        """Do not teach partial consumption when a program errors or aborts."""
        if state is None:
            return False
        try:
            return math.isfinite(float(state.state))
        except TypeError, ValueError:
            return state.state.lower() in {
                "off",
                "end",
                "finished",
                "power_off",
                "sleep",
                "standby",
                "ready",
                "inactive",
            }

    def _get_appliance_runs(self, now: datetime) -> tuple[ApplianceRun, ...]:
        return self.appliances.update(now)

    def _observe_appliance_runs(self, now: datetime) -> tuple[ApplianceRun, ...]:
        runs = []
        for subentry_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
                continue
            data = subentry.data
            block = observation_block(self.hass, data, now)

            def sensor(key, data=data):
                return appliance_source(self.hass, data, key)

            state = sensor(CONF_APPLIANCE_DETECTION_ENTITY)

            remaining = duration_hours(
                sensor(CONF_APPLIANCE_REMAINING_TIME_ENTITY), now, remaining=True
            )
            detection_valid = state is not None and state.state not in (
                "unknown",
                "unavailable",
            )
            if not detection_valid or block:
                # Detection dropout (operator rule, incident 2026-08-08 — see
                # APPLIANCE_DETECTION_MAX_DROPOUT_MIN): hold the latch across
                # short gaps (a soak phase looks identical), but once the
                # dropout lasts longer than the limit assume the device is
                # OFF — a switched-off appliance takes its integration offline
                # for hours and must not stay "running" (and must not hide a
                # fresh run once it comes back).
                since = self._appliance_dropout_since.setdefault(subentry_id, now)
                if block or elapsed(now, since) >= timedelta(
                    minutes=APPLIANCE_DETECTION_MAX_DROPOUT_MIN
                ):
                    self._appliance_learning.discard(
                        subentry_id, now, block or "detection_unknown"
                    )
                    self._appliance_learning.programs.pop(subentry_id, None)
                    self._appliance_observed_idle.discard(subentry_id)
                    self._appliance_started.pop(subentry_id, None)
                    self._appliance_started_restored.discard(subentry_id)
                    self._appliance_dropout_since.pop(subentry_id, None)
                    continue
                running = subentry_id in self._appliance_started
            else:
                self._appliance_dropout_since.pop(subentry_id, None)
                running = self._appliance_is_running(
                    data, subentry_id in self._appliance_started
                )
            self._appliance_learning.observe(
                subentry_id,
                now,
                running,
                measurement(sensor(CONF_APPLIANCE_POWER_ENTITY), "power", now=now),
                measurement(sensor(CONF_APPLIANCE_ENERGY_ENTITY), "energy"),
                complete_start=subentry_id in self._appliance_observed_idle,
                program=program_name(sensor(CONF_APPLIANCE_PROGRAM_ENTITY)),
                valid=detection_valid and (running or self._appliance_finished(state)),
                invalid_reason="aborted" if detection_valid else "detection_unknown",
                power_source=data.get(CONF_APPLIANCE_POWER_ENTITY),
                energy_source=data.get(CONF_APPLIANCE_ENERGY_ENTITY),
                power_reason=(
                    "power_publication_gap"
                    if sensor(CONF_APPLIANCE_POWER_ENTITY) is not None
                    and measurement(
                        sensor(CONF_APPLIANCE_POWER_ENTITY), "power", now=now
                    )
                    is None
                    else None
                ),
            )
            if running:
                self._appliance_observed_idle.discard(subentry_id)
                started = self._appliance_started.setdefault(subentry_id, now)
                duration = self._appliance_duration(data, now, subentry_id)
                elapsed_h = (elapsed(now, started)).total_seconds() / 3600.0
                # H1 restart-boundary re-anchor: a persisted start restored across
                # a restart may belong to a run that finished during downtime
                # while a NEW run is now active. Only at the first post-restart
                # evaluation, if it is already fully elapsed, treat it as a fresh
                # run so the active run is not silently omitted at 0 remaining.
                if subentry_id in self._appliance_started_restored:
                    self._appliance_started_restored.discard(subentry_id)
                    if duration > 0 and elapsed_h >= duration:
                        started = self._appliance_started[subentry_id] = now
                        elapsed_h = 0.0
                remaining_h = (
                    remaining
                    if remaining is not None
                    else max(0.0, duration - elapsed_h)
                )
                if remaining_h > 0 and duration > 0:
                    runs.append(
                        ApplianceRun(
                            appliance_id=subentry_id,
                            remaining_energy_wh=self._appliance_learning.energy(
                                subentry_id,
                                float(data[CONF_APPLIANCE_RUN_ENERGY_WH]),
                                self._appliance_program(subentry_id, data),
                            )
                            * min(1.0, remaining_h / duration),
                            remaining_hours=remaining_h,
                        )
                    )
            else:
                if (
                    detection_valid
                    and state is not None
                    and (
                        self._appliance_finished(state)
                        or state.state.lower()
                        in {"initial", "delayedstart", "reserved"}
                    )
                ):
                    self._appliance_observed_idle.add(subentry_id)
                else:
                    self._appliance_observed_idle.discard(subentry_id)
                self._appliance_started.pop(subentry_id, None)
                self._appliance_started_restored.discard(subentry_id)
        return tuple(runs)

    # ------------------------------------------------------------------
    # Learned consumption series (docs/CONSUMPTION_FORECAST.md D-C5)
    # ------------------------------------------------------------------

    def async_setup_learning(self) -> None:
        """Start the nightly learning job (plus an initial catch-up run)."""
        self.learner.async_schedule()

    @staticmethod
    def _consumption_uncertainty_snapshot(
        inputs: PlanInputs, predictions: Sequence[Mapping[str, Any]]
    ) -> ConsumptionUncertaintySnapshot | None:
        """Retain measured AC/DC coverage on the original hourly grid."""
        if not inputs.slots:
            return None
        horizon_start = dt_util.as_utc(inputs.slots[0].start)
        last_slot = inputs.slots[-1]
        horizon_end = dt_util.as_utc(last_slot.start) + timedelta(
            hours=last_slot.duration
        )
        by_start = {
            dt_util.as_utc(stamp): (stamp, item)
            for item in predictions
            if (stamp := dt_util.parse_datetime(item["start"])) is not None
        }
        intervals = []
        for source_start, (stamp, item) in sorted(by_start.items()):
            if any(
                item[path]["source"] != "learned" or item[path]["p80_w"] is None
                for path in ("ac", "dc")
            ):
                continue
            # Planning can split the original hour at a load release. Its
            # measured band still covers the hour, including the split tail.
            next_hour = stamp.replace(minute=0, second=0, microsecond=0) + timedelta(
                hours=1
            )
            start = max(horizon_start, source_start)
            end = min(horizon_end, dt_util.as_utc(next_hour))
            if start >= end:
                continue
            hours = (end - start).total_seconds() / 3600.0
            intervals.append(
                ConsumptionUncertaintyInterval(
                    start=start,
                    end=end,
                    ac_p80_minus_p50_wh=max(
                        0.0, item["ac"]["p80_w"] - item["ac"]["p50_w"]
                    )
                    * hours,
                    dc_p80_minus_p50_wh=max(
                        0.0, item["dc"]["p80_w"] - item["dc"]["p50_w"]
                    )
                    * hours,
                )
            )
        return ConsumptionUncertaintySnapshot(tuple(intervals)) if intervals else None

    def _learned_series(
        self,
        now: datetime,
        config: SystemConfig,
        num_days: int,
        *,
        profile: ConsumptionProfileInput | None = None,
    ) -> tuple[
        tuple[float | None, ...] | None,
        tuple[float | None, ...] | None,
        dict[str, list[float]],
        bool,
        dict[str, Any],
    ]:
        """Build per-slot consumption overrides from the learned profiles.

        Bin lookup shares the core's real-time grid (D-C5): the spring
        hour is skipped, both autumn hours reuse the local profile bin,
        and the horizon ends at local midnight after 23/25 real hours. In vacation mode an invalid absence bin falls back to the
        static base load WITHOUT the variable share (D-C4) — deliberately
        not None, which would re-add variable_w via the core fallback.
        Also returns the P80−P50 band per slot (dynamic buffer, D-C8) and
        whether any quantiles are active.
        """
        if profile is None:
            profile = ConsumptionProfileInput(
                self.learner.vacation_active, self.learner.profiles_for_planning()
            )
        vacation = profile.vacation
        profiles = profile.bins or {}
        diag: dict[str, Any] = {
            "vacation_mode": vacation,
            **self.learner.diagnostics(),
        }
        coverage = diag.get("coverage_detail")
        # Planning diagnostics belong to this snapshot, not the learner's
        # committed historical data shared with an in-flight learning worker.
        diag["coverage_detail"] = {
            path: dict(coverage[path])
            if isinstance(coverage, dict) and isinstance(coverage.get(path), dict)
            else {}
            for path in ("ac", "dc")
        }
        series: dict[str, list[float | None]] = {"ac": [], "dc": []}
        # P80−P50 per slot in W: the uncertainty band feeding the dynamic
        # SOC buffer (D-C8); 0 where no quantiles exist for the slot.
        band: dict[str, list[float]] = {"ac": [], "dc": []}
        static_profiles = {"ac": config.ac_profile, "dc": config.dc_profile}
        delta_sum = {"ac": 0.0, "dc": 0.0}
        delta_count = {"ac": 0, "dc": 0}
        starts = slot_starts(now, num_days)
        learned_hours = {"ac": 0.0, "dc": 0.0}
        quantile_hours = {"ac": 0.0, "dc": 0.0}
        predictions: list[dict[str, Any]] = []
        durations = [
            min(
                1.0,
                (
                    start.replace(minute=0, second=0, microsecond=0)
                    + timedelta(hours=1)
                    - start
                ).total_seconds()
                / 3600,
            )
            for start in starts
        ]
        for start, duration in zip(starts, durations, strict=True):
            local = start
            dt_key = (
                DAY_TYPE_ABSENCE
                if vacation
                else self.learner.planning_daytype(local.date())
            )
            prediction: dict[str, Any] = {"start": start.isoformat(), "daytype": dt_key}
            for path in ("ac", "dc"):
                value = profile_value(profiles.get(path), dt_key, local.hour, "p50")
                p80 = profile_value(profiles.get(path), dt_key, local.hour, "p80")
                learned_value = value
                if value is not None and p80 is not None:
                    quantile_hours[path] += duration
                band[path].append(
                    max(0.0, p80 - value)
                    if value is not None and p80 is not None
                    else 0.0
                )
                if value is not None:
                    learned_hours[path] += duration
                    # Diagnostic: learned vs. static for the same hour (D-C6)
                    delta_sum[path] += value - static_profiles[path].power_w(local.hour)
                    delta_count[path] += 1
                if value is None and vacation:
                    value = float(self.raw_config[f"{path}_base_load_w"])
                series[path].append(value)
                prediction[path] = {
                    "p50_w": value
                    if value is not None
                    else static_profiles[path].power_w(local.hour),
                    "p80_w": max(learned_value, p80)
                    if learned_value is not None and p80 is not None
                    else None,
                    "source": "learned"
                    if learned_value is not None
                    else "vacation_base"
                    if vacation
                    else "static",
                }
            predictions.append(prediction)

        overrides: list[tuple[float | None, ...] | None] = []
        for path in ("ac", "dc"):
            values = series[path]
            filled = sum(1 for v in values if v is not None)
            if delta_count[path]:
                source = "learned"
            elif filled:
                source = "vacation_base"
            else:
                source = "static"
            diag[f"{path}_source"] = source
            diag[f"{path}_slot_coverage"] = (
                round(filled / len(values), 2) if values else 0.0
            )
            diag[f"{path}_mean_delta_w"] = (
                round(delta_sum[path] / delta_count[path], 1)
                if delta_count[path]
                else None
            )
            detail = dict(diag.get("coverage_detail", {}).get(path, {}))
            detail["learned_duration_fraction"] = (
                round(learned_hours[path] / sum(durations), 3) if durations else 0.0
            )
            detail["uncertainty_known_hours"] = quantile_hours[path]
            detail["uncertainty_unknown_hours"] = sum(durations) - quantile_hours[path]
            detail["uncertainty_policy"] = "measured_band_only"
            diag.setdefault("coverage_detail", {})[path] = detail
            overrides.append(tuple(values) if filled else None)
        quantiles_active = any(quantile_hours[path] for path in ("ac", "dc"))
        diag["_forecast_predictions"] = predictions
        return overrides[0], overrides[1], band, quantiles_active, diag

    def _dynamic_buffer(
        self,
        config: SystemConfig,
        slots,
        band: dict[str, list[float]],
        *,
        source_starts: tuple[datetime, ...] | None = None,
    ) -> tuple[float, dict[str, Any]]:
        """Dynamic SOC buffer from the P80−P50 band (D-C8, active immediately).

        Critical window: now until the first slot with forecast PV surplus
        (none -> whole horizon). AC uncertainty converts through discharge
        AND inverter efficiency, DC only through discharge efficiency.
        Statically filled slots contribute 0 (their band is 0).
        """
        eta_dis = config.battery.eta_discharge
        eta_inv = config.inverter.eta
        uncertainty_wh = 0.0
        window_hours = 0.0
        hour_indexes = {
            at.astimezone(UTC).replace(minute=0, second=0, microsecond=0): i
            for i, at in enumerate(source_starts or ())
        }
        for i, slot in enumerate(slots):
            if slot.pv_wh > slot.ac_wh + slot.dc_wh:
                break
            window_hours += slot.duration
            i = hour_indexes.get(
                slot.start.astimezone(UTC).replace(minute=0, second=0, microsecond=0), i
            )
            ac_band = band["ac"][i] if i < len(band["ac"]) else 0.0
            dc_band = band["dc"][i] if i < len(band["dc"]) else 0.0
            uncertainty_wh += ac_band * slot.duration / (eta_dis * eta_inv)
            uncertainty_wh += dc_band * slot.duration / eta_dis
        raw = uncertainty_wh / config.battery.capacity_wh * 100.0
        low = float(self.raw_config[CONF_BUFFER_MIN_PERCENT])
        # Defensive: the options flow validates min < max, but an inverted
        # pair from old/hand-edited options must not pin the buffer silently.
        high = max(low, float(self.raw_config[CONF_BUFFER_MAX_PERCENT]))
        buffer_percent = round(min(max(raw, low), high), 1)
        return buffer_percent, {
            "soc_buffer_source": "dynamic",
            "soc_buffer_effective": buffer_percent,
            "buffer_uncertainty_wh": round(uncertainty_wh, 0),
            "buffer_window_hours": window_hours,
        }

    # ------------------------------------------------------------------
    # Update cycle
    # ------------------------------------------------------------------

    async def _async_plan(
        self, phase: str, config: SystemConfig, inputs: PlanInputs
    ) -> PlanResult:
        self.plan_health.phase = phase

        async def protect_inputs() -> None:
            await self._async_planning_protection()
            self._ensure_planning_inputs(inputs)

        await protect_inputs()
        result = await self._planning.async_run(
            self.hass, plan, phase, config, inputs, protect_inputs
        )
        self._ensure_planning_inputs(inputs)
        return result

    def _ensure_planning_inputs(
        self,
        inputs: PlanInputs,
        *,
        check_soc_drift: bool = True,
        handover_revision: int | None = None,
    ) -> None:
        """Reject unsafe inputs; SOC drift invalidates unfinished calculations.

        A published plan is refreshed periodically. Its telemetry checks keep
        source thresholds and slot expiry, without treating normal SOC evolution
        since capture as a reason to repeat the complete economic search.
        """
        if self._actuation_shutdown:
            raise asyncio.CancelledError
        if (
            handover_revision is not None
            and handover_revision != self._support_handover_revision
        ):
            raise RejectedPlan(
                "Supply control changed during calculation; awaiting fresh plan",
                "source_change",
                "supply",
            )
        if not self.voltage_gate.coordinate_matches(inputs.soc_coordinate):
            raise CoordinatePlanChanged
        now = dt_util.now()
        boundary = planning_boundary(inputs)
        current_soc = self._get_soc(now)
        initial_soc = inputs.start_soc_percent
        config = self.build_system_config()
        control = config.control
        thresholds: tuple[float, ...] = (
            control.inverter_min_soc_percent,
            control.inverter_min_soc_percent + control.hysteresis_percent,
            control.support_dc24_activate_soc,
            control.support_dc24_recovery_soc,
            control.support_dc48_activate_soc,
            control.support_dc48_recovery_soc,
        )
        if self.raw_config.get(CONF_FEEDIN_ENABLED):
            thresholds += (config.feedin.min_soc_percent,)
        if check_soc_drift:
            self._ensure_pv_planning_evidence(config, inputs, now)
        message = "Planning inputs changed during calculation; awaiting fresh plan"
        if current_soc is None:
            raise RejectedPlan(message, "soc_missing", "soc")
        if current_soc != initial_soc:
            if any(
                min(initial_soc, current_soc)
                <= threshold
                <= max(initial_soc, current_soc)
                for threshold in thresholds
            ):
                raise RejectedPlan(message, "soc_threshold", "soc")
            if check_soc_drift and abs(current_soc - initial_soc) > min(
                PLANNING_SOC_TOLERANCE_PERCENT, control.hysteresis_percent
            ):
                raise RejectedPlan(message, "soc_drift", "soc")
        if boundary is not None and dt_util.as_utc(now) >= boundary:
            price_edge = any(
                dt_util.as_utc(at) == boundary
                for price in inputs.market_prices
                for at in (price.start, price.end)
            )
            raise RejectedPlan(
                message,
                "price_boundary" if price_edge else "time_boundary",
                "market_price" if price_edge else "slot",
                boundary=boundary,
            )

    def _ensure_pv_planning_evidence(
        self, config: SystemConfig, inputs: PlanInputs, now: datetime | None = None
    ) -> None:
        if not self.pv_plan_evidence_valid(config, inputs, now):
            raise PvPlanningEvidenceLost(
                "PV forecast evidence lost during planning",
                "pv_missing" if self._pv_rejection == "pv_missing" else "pv_forecast",
                self._pv_rejection,
            )

    def published_pv_authority_valid(self) -> bool:
        recording = self._last_planner_recording
        return recording is None or self.pv_plan_evidence_valid(
            recording[0], recording[1]
        )

    async def _withdraw_invalid_pv_authority(self, now: datetime) -> bool:
        recording = self._last_planner_recording
        if recording is None:
            return False
        config, inputs, result = recording
        if self.pv_plan_evidence_valid(config, inputs, now):
            return True
        # A late withdrawal must change revision before the source owner can
        # continue a pending removal. Keep the independently proven export
        # record only until its existing current-slot guards end it.
        keep_feedin = result.feedin_current_day_proven and self.pv_plan_evidence_valid(
            config, inputs, now, today_only=True
        )
        self._authority.revoke(inputs, keep_feedin)
        self._enforce_feedin_pv_limit()
        if not keep_feedin:
            self._last_planner_recording = None
        await self._revoke_plan_authority(now)
        return False

    async def _revoke_plan_authority(self, now: datetime) -> None:
        if self._last_planner_recording_revision == self.live_ac.plan_revision:
            self.live_ac.plan_revision += 1
            self.live_ac.envelope = None
            self.source_phases.cancel_handover()
            self.live_ac.refresh()
            self._reserve_inverter_limit_w = None
            self._coordinated_inverter_target = False
            self._inverter_recommendation = False
            if self.data:
                self.data["inverter_recommendation"] = False
            await self._coordinated_data_loss(self._get_soc(now), now)

    async def _withdraw_failed_publication(self) -> None:
        """Withdraw a newly installed revision before yielding to its actors."""
        inputs = self._provisional
        if inputs is None:
            return
        self._authority.revoke(inputs)
        self._last_planner_recording = None
        await self._revoke_plan_authority(dt_util.now())
        await self._feedin_force_zero("Plan invalidated before publication")
        await self._async_planning_protection()

    async def _async_planning_protection(self) -> None:
        """Evaluate protective actions without waiting for economic planning."""
        if not self._control_ready or self._actuation_shutdown:
            return
        now = dt_util.now()
        self._update_house_soc_watchdog(now)
        soc = self._get_soc(now)
        self._check_live_feedin_stop(soc)
        self._reserve_reconcile_legacy_hold(soc)
        config = self.build_system_config()
        low = soc is not None and soc <= config.control.inverter_min_soc_percent
        grid = self._reserve_grid_available() if config.reserve.enabled else True
        # Unknown grid blocks PSU use, not already-authorized battery discharge.
        # Only an active/unknown PSU or known grid loss needs an immediate block.
        grid_block = grid is False or (
            grid is None and self.automatic_support_active_or_unknown()
        )
        # A confirmed dark rail needs the battery path even if grid feedback
        # is missing. The source owner selects the appropriate transition.
        cold_rail = self._startup_rail_unpowered()
        if soc is None or low or grid_block or cold_rail:
            await self._coordinated_data_loss(soc, now)
        if soc is None:
            await self._note_data_loss(now)
        elif low:
            self._inverter_recommendation = False
            self._update_floor_guard(soc, config, now=now)
            self.appliances.set_floor_guard(True)
            if self.data:
                self.data["inverter_recommendation"] = False
                self.data["floor_guard_active"] = True
                self.async_update_listeners()
            await self._feedin_force_zero("G4 floor guard during planning")
            self._queue_load_shed("G4 floor guard")
        if not config.support.coordinated:
            await self._restore_needed_legacy_sources(config)

    async def async_initial_refresh(self) -> None:
        """Open regular planning when the entry's setup has handed it over."""
        self._planning_ready = True
        await self.async_refresh()

    async def async_request_refresh(self) -> None:
        if self._planning_ready and not self._actuation_shutdown:
            permission = self._feedin_permission
            if permission is not None and self.plan_evidence_lost(
                permission[1], profile_only=True
            ):
                self._enforce_feedin_pv_limit()
            await super().async_request_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        if not self._planning_ready:
            return {"valid": False, "startup_pending": True}
        # Direct refreshes and debounced sensor updates may overlap. A single
        # owner prevents parallel CPU searches and out-of-order actuation.
        async with self._update_lock:
            current = asyncio.current_task()
            retry = current is self._retry_plan_task
            if (
                current is not None
                and (due := self._expired_at.get(current)) is not None
            ):
                if current in self._covered_retry_boundaries:
                    if not self.last_update_success and self.last_exception is not None:
                        raise self.last_exception
                    return self.data
                # The exact callback always withdrew expired authority first.
                # If an earlier recovery has already covered this same edge,
                # its accepted capture is also the boundary refresh.
                record = self._last_planner_recording
                if (
                    self.last_update_success
                    and self.plan_health.status == "valid"
                    and record is not None
                    and dt_util.as_utc(record[1].now) >= due
                ):
                    return self.data
            # A boundary refresh may already have held HA's debouncer lock
            # when the follow-up queued. It owns the newer outcome.
            if retry and (
                self.last_update_success or self.last_exception is not self._retry_error
            ):
                if not self.last_update_success and self.last_exception is not None:
                    raise self.last_exception
                return self.data
            self._update_task = asyncio.current_task()
            self.plan_health.start(retry)
            published = None
            try:
                data = await self._async_update_data_serial()
                if not data.get("valid"):
                    self.appliances.plan_failed()
                    self.plan_health.reject(
                        RejectedPlan("Waiting for SOC", "soc_missing", "soc")
                    )
                elif not self._actuation_shutdown:
                    self.plan_health.accept(data.get("plan_metadata", {}))
                    published = data
                return data
            except RejectedPlan as error:
                self.appliances.plan_failed()
                self.plan_health.reject(error)
                if isinstance(error, PvPlanningEvidenceLost):
                    now = dt_util.now()
                    await self._withdraw_invalid_pv_authority(now)
                    if self._last_planner_recording is None:
                        await self._feedin_force_zero(
                            "PV forecast evidence lost during planning"
                        )
                    if self._get_forecasts(now) is None:
                        await self._note_data_loss(now)
                else:
                    await self._withdraw_failed_publication()
                if not retry and error.status != "waiting":
                    self._queue_plan_retry(error)
                raise
            except CoordinatePlanChanged:
                # A normal BMS coordinate reconciliation invalidates economic
                # work, not the integration or necessary source supply.
                self.voltage_gate.request_fresh_plan()
                self.appliances.plan_failed()
                self.plan_health.reject(
                    RejectedPlan("Coordinate changed", "soc_coordinate", "soc")
                )
                await self._withdraw_failed_publication()
                data = dict(self.data or {"valid": False})
                data["soc_coordinate"] = self.voltage_gate.monitor.diagnostic()
                data["planning_pending"] = "soc_coordinate_update"
                return data
            except BaseException as error:
                self.appliances.plan_failed()
                if not isinstance(error, asyncio.CancelledError):
                    self.plan_health.reject()
                    await self._withdraw_failed_publication()
                raise
            finally:
                if retry and self._retry_capture_at is not None:
                    self._covered_retry_boundaries.update(
                        task
                        for task, due in self._expired_at.items()
                        if due <= self._retry_capture_at
                    )
                    if (
                        self._plan_boundary_at is not None
                        and self._plan_boundary_at <= self._retry_capture_at
                    ):
                        self._covered_retry_timer = self._plan_boundary_cancel
                    self._retry_capture_at = None
                self._provisional = None
                self._update_task = None
                self.plan_health.finish()
                if not self._actuation_shutdown and not self.hass.is_stopping:
                    self.quality.observe("attempt", published, retry)
                    if published is None and self.plan_health.last_rejection:
                        self.operation_recorder.event(
                            "plan_rejected", self.plan_health.last_rejection
                        )
                    self.plan_health.notify()

    def _queue_plan_retry(self, error: RejectedPlan) -> None:
        """Retry only after HA has published this exact failure to consumers."""
        if self._retry_plan_task is not None and not self._retry_plan_task.done():
            return

        self._retry_error = error

        async def followup() -> None:
            try:
                if (
                    not self._actuation_shutdown
                    and not self.hass.is_stopping
                    and not self.last_update_success
                    and self.last_exception is error
                    and not self._update_lock.locked()
                ):
                    await self.async_refresh()
            finally:
                self._retry_error = None

        # Never cancel a timer already running switching or protection code.
        # An armed sensor debounce is absorbed by the earlier HA refresh.
        self._retry_plan_task = self.entry.async_create_background_task(
            self.hass,
            followup(),
            "battery_manager_plan_retry",
            eager_start=False,
        )

    async def _reconcile_actor_ownership(self) -> None:
        claims = actor_claims(self.raw_config, self.entry.subentries)
        conflicts = actor_conflicts(claims)
        issue = f"actor_conflict_{self.entry.entry_id}"
        if conflicts:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="actor_conflict",
                translation_placeholders={"actors": ", ".join(sorted(conflicts))},
            )
            async with self._switch_lock:
                # Gates/output first, inputs last: removing input must not
                # leave an ambiguous storage charging through another owner.
                ordered: dict[str, None] = {}
                for key in (
                    CONF_LOAD_CHARGE_ENABLE,
                    CONF_LOAD_OUTPUT_SWITCH,
                    CONF_LOAD_CONTROL_SWITCH,
                ):
                    for sub in self.entry.subentries.values():
                        actor = sub.data.get(key)
                        if (
                            sub.subentry_type == SUBENTRY_TYPE_LOAD
                            and isinstance(actor, str)
                            and actor
                        ):
                            ordered.setdefault(actor, None)
                for actor in ordered:
                    if self._entity_tristate(actor) is False or not command_allowed(
                        claims, actor, False, COLLISION_OWNER
                    ):
                        continue
                    if (
                        not await self._switch_entity(
                            actor, False, actor_owner=COLLISION_OWNER
                        )
                        or self._entity_tristate(actor) is not False
                    ):
                        # Preserve input until the preceding gate/output
                        # removal is actually confirmed; retry next cycle.
                        break
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue)

    async def _async_update_data_serial(self) -> dict[str, Any]:
        if self._actuation_shutdown or self.hass.is_stopping:
            return self.data or {}
        await self._reconcile_actor_ownership()
        await self.cascade_manager.async_reconcile_topologies()
        reconcile_feedback(self)
        now = dt_util.now()
        if self._startup_at is None:
            self._startup_at = now  # V8: anchor the SOC startup grace window
        feedin_delivered_at_capture = (
            self._feedin_tick(now) if self._feedin_entities() is not None else 0.0
        )
        # Runtime counter: accumulate real active minutes every cycle (and on the
        # power-sensor state events that trigger a refresh), before any early-out
        # so it tracks continuously (v0.7.18).
        self._update_load_runtime(now)
        # F-FEEDIN: release a setpoint entity the operator unwired in the
        # options flow. Runs BEFORE any early-out — the whole point is that it
        # must not depend on a successful cycle.
        await self._feedin_release_orphan()
        now = dt_util.now()
        self.plan_health.captured_at = now.isoformat()
        if asyncio.current_task() is self._retry_plan_task:
            self._retry_capture_at = dt_util.as_utc(now)
            self._debounce_due = False
        captured_monotonic = self.hass.loop.time()
        # Manual-override detection first: build_system_config feeds the
        # forced flags into the simulation (F-N2).
        self._update_support_modes()
        # The house-SOC stale watchdog runs BEFORE _get_soc so its latch is
        # current for this cycle's validity decision (it reads the raw SOC
        # entity itself and unlatches on the first changed reading).
        self._update_house_soc_watchdog(now)
        soc = self._get_soc(now)
        self._reserve_reconcile_legacy_hold(soc)
        forecasts = self._get_forecasts(now)

        if soc is None or forecasts is None:
            self._reserve_runtime.interrupt()
            await self._coordinated_data_loss(soc, now)
            missing = "SOC" if soc is None else "PV forecasts"
            # V8 startup grace: within STARTUP_SOC_GRACE_S of the first refresh
            # and before any successful cycle, a not-yet-available SOC source
            # (Victron sensor still booting after an HA restart) waits quietly
            # instead of escalating to an ERROR + UpdateFailed. Retry runs at
            # the short startup interval; a prior valid state (a re-setup that
            # already had a good cycle) is held, else a not-ready placeholder
            # keeps the entities unavailable WITHOUT a logged error. Only SOC is
            # graced — the Victron dropout is the observed startup case; a
            # missing forecast keeps the normal path. After the grace window,
            # or after the first success (steady state), the old path runs.
            if (
                soc is None
                and not self._first_success_done
                and elapsed(now, self._startup_at)
                < timedelta(seconds=STARTUP_SOC_GRACE_S)
            ):
                _LOGGER.debug(
                    "SOC source %s not ready yet; waiting out the startup grace"
                    " (%.0f s) before failing",
                    self.raw_config[CONF_SOC_ENTITY],
                    STARTUP_SOC_GRACE_S,
                )
                if self.data is not None and self.data.get("valid"):
                    return self.data
                return {"valid": False, "startup_pending": True, "last_update": now}
            self._successful_updates = 0
            # D-A8 stage 2: stamp the data-loss clock and fire the fail-safe
            # load shed once the outage persists. Must run BEFORE the raise —
            # the UpdateFailed path never reaches the switching code, so the
            # shed trigger cannot live in any plan/switching path.
            await self._note_data_loss(now)
            # F-FEEDIN R12: kill the export too. `_apply_feedin` — which holds
            # the G4/stale fail-safes and the SOC floor — is never reached on
            # this path, so without this the setpoint kept exporting for the
            # whole outage and drained the battery once PV fell below it
            # (review 2026-08-03). Idempotent, so the repeated failing cycles
            # write exactly once.
            await self._feedin_force_zero(f"no valid input data ({missing})")
            raise RejectedPlan(
                f"No valid input data available ({missing})",
                "soc_missing" if soc is None else "pv_missing",
                "soc" if soc is None else "pv_forecast",
            )

        capture, config, inputs = await self._capture_plan_inputs(
            now, captured_monotonic, soc, forecasts, feedin_delivered_at_capture
        )
        self.plan_health.phase = "calculate"
        selected = await planning_cycle.calculate(self, capture, config, inputs)
        self.plan_health.phase = "authority"
        self._publish_actor_authority(selected)
        decision = self._control_decision(selected)
        self.plan_health.phase = "actuation"
        await self._actuate_plan(selected, decision)
        self.plan_health.phase = "publication"
        data = plan_publication.publish(self, selected, decision)
        self.learner.record_forecasts(
            capture.forecast_predictions,
            dt_util.utcnow(),
            capture.profile_diag.get("computed_at"),
        )
        return data

    async def _capture_plan_inputs(
        self,
        now: datetime,
        captured_monotonic: float,
        soc: float,
        forecasts: list[float | None],
        feedin_delivered_at_capture: float,
    ) -> tuple[Snapshot, SystemConfig, PlanInputs]:
        """Freeze authority and diagnostics together before any recovery await."""
        # The feed-in manual verdict must precede the config build: in manual
        # mode the planner books the operator-owned setpoint for the rest of
        # today (R9, operator decision 2026-08-08), so the plan would be one
        # cycle stale if the judgement ran after it.
        self._update_feedin_mode(now)

        handover_revision = self._support_handover_revision
        load_device_revision = self._load_device_revision
        config = self.build_system_config()
        load_states = self._get_load_states(now)
        soc_observations = dict(self._load_soc_observations)
        # Snapshot before actuation: a successful switch in this cycle must
        # not retroactively change the explanation of the plan that caused it.
        execution_by_id = {
            state.load_id: execution_attributes(
                load_execution(
                    self, state.load_id, self.entry.subentries[state.load_id].data, now
                )
            )
            for state in load_states
        }
        appliance_runs = self._get_appliance_runs(now)
        appliance_signature = self.appliances.planning_signature()
        consumption_profile = ConsumptionProfileInput(
            self.learner.vacation_active, deepcopy(self.learner.profiles_for_planning())
        )
        ac_series, dc_series, band, quantiles_active, profile_diag = (
            self._learned_series(
                now, config, len(forecasts), profile=consumption_profile
            )
        )
        forecast_predictions = profile_diag.pop("_forecast_predictions", [])

        # Hourly PV forecast (docs/F-PREDRAIN.md F1): None/empty -> two-window.
        # The p10/p90 quantile maps (F-QUANTILE-BANDS R1) ride along; without
        # them no slot carries a band and the planner stays on the scalar dials.
        pv_hourly, pv_hourly_p10, pv_hourly_p90 = self._get_pv_hourly(now)
        self._pv_source_by_day = self._pv_day_sources(now, forecasts, pv_hourly)

        inputs = build_slots(
            config,
            now,
            soc,
            [total or 0.0 for total in forecasts],
            appliance_runs=appliance_runs,
            load_states=load_states,
            ac_load_w=ac_series,
            dc_load_w=dc_series,
            pv_hourly=pv_hourly,
            pv_hourly_p10=pv_hourly_p10,
            pv_hourly_p90=pv_hourly_p90,
            cascade_runtime_states=tuple(
                self._cascade_runtime_state(cascade.cascade_id)
                for cascade in config.cascades
            ),
        )
        market_prices, market_diag = read_prices(self.hass, self.raw_config, now)
        daily_credit_days = {
            slot.start.date()
            for slot in inputs.slots
            if slot.pv_wh > 0
            and slot.start.replace(minute=0, second=0, microsecond=0)
            not in (pv_hourly or {})
        }
        inputs = replace(
            inputs,
            # Only positive synthetic energy depends on a daily total. A
            # fully hourly day keeps its own independent evidence.
            pv_daily_credit=tuple(
                (day, total)
                for offset, total in enumerate(forecasts)
                if total is not None
                and (day := now.date() + timedelta(days=offset)) in daily_credit_days
            ),
            pv_hourly_used=bool(pv_hourly or pv_hourly_p10 or pv_hourly_p90),
            market_prices=market_prices,
            soc_coordinate=self.voltage_gate.coordinate_snapshot(now),
            psu_delivery=self.voltage_gate.psu.capture(self, now),
            consumption_uncertainty=self._consumption_uncertainty_snapshot(
                inputs, forecast_predictions
            ),
        )
        if config.support.adaptive_voltage_gate:
            supply, _ = read_supply_evidence(self, inputs, now)
            self.voltage_gate.outlook.scores.mark(now.timestamp())
            inputs = replace(
                inputs,
                psu48_supply=supply,
                supply_estimate=self.voltage_gate.outlook.capture(
                    inputs, config.support, now
                )
                if supply is None or supply.kind != "direct"
                else None,
            )
        capture = Snapshot(
            now,
            captured_monotonic,
            soc,
            forecasts,
            handover_revision,
            load_device_revision,
            load_states,
            soc_observations,
            execution_by_id,
            appliance_runs,
            appliance_signature,
            feedin_delivered_at_capture,
            consumption_profile,
            profile_diag,
            forecast_predictions,
            market_diag,
        )
        # Snapshot SOC, weather and supply evidence without yielding between
        # the reads. A recovery notification may yield to newer HA reports.
        await self._note_data_recovered()
        # Dynamic SOC buffer (D-C8): replaces the fixed planning buffer as
        # soon as any learned quantiles exist. Only soc_buffer_percent is
        # overridden here; the grid-support escalation reads its own absolute
        # SOC thresholds, so a widened planning buffer never moves the PSUs.
        if quantiles_active:
            buffer_percent, buffer_diag = self._dynamic_buffer(
                config,
                inputs.slots,
                band,
                source_starts=slot_starts(now, len(forecasts)),
            )
            config = replace(
                config,
                control=replace(config.control, soc_buffer_percent=buffer_percent),
            )
        else:
            buffer_diag = {
                "soc_buffer_source": "fixed",
                "soc_buffer_effective": config.control.soc_buffer_percent,
            }
        profile_diag.update(buffer_diag)
        return capture, config, inputs

    def _plan_prices_match(self, inputs: PlanInputs, capture: Snapshot) -> bool:
        captured = inputs.market_prices
        if not captured:
            return True
        prices, diagnosis = read_prices(self.hass, self.raw_config, dt_util.now())
        return (
            diagnosis.get("entity_id") == capture.market_diag.get("entity_id")
            and len(prices) == len(captured)
            and all(
                current.start.timestamp() == original.start.timestamp()
                and current.end.timestamp() == original.end.timestamp()
                and current.eur_per_mwh == original.eur_per_mwh
                for current, original in zip(prices, captured, strict=True)
            )
        )

    def _plan_evidence_change(
        self, inputs: PlanInputs, capture: Snapshot, *, profile_only: bool = False
    ) -> tuple[str, str, str] | None:
        if not profile_only and not self._plan_prices_match(inputs, capture):
            return (
                "Market price evidence changed during planning",
                "price_evidence",
                "market_price",
            )
        profile = capture.consumption_profile
        if (
            self.learner.vacation_active != profile.vacation
            or self.learner.profiles_for_planning() != profile.bins
            or self.learner.data.get("computed_at")
            != capture.profile_diag.get("computed_at")
        ):
            return (
                "Consumption profile changed during planning",
                "profile_evidence",
                "consumption_profile",
            )
        return None

    def _check_revision(self, plan: CyclePlan) -> datetime:
        config, inputs, result = plan.config, plan.inputs, plan.result
        capture = plan.snapshot
        evidence_change = self._plan_evidence_change(inputs, capture)
        # Check deadlines after sampling the evidence, immediately before
        # committing the candidate and without masking an expired slot.
        self._ensure_planning_inputs(
            feedin_inputs(inputs, result), handover_revision=capture.handover_revision
        )
        if capture.load_device_revision != self._load_device_revision:
            raise RejectedPlan(
                "Load device availability changed during planning",
                "source_change",
                "load_device",
            )
        activated = dt_util.utcnow()
        if (
            config.reserve.enabled
            and result.trajectory.reserve_decision is not None
            and activated
            >= dt_util.as_utc(inputs.now) + timedelta(seconds=LIVE_AC_PLAN_MAX_AGE_S)
        ):
            raise RejectedPlan(
                "Planning inputs expired during calculation",
                "plan_expired",
                "plan_age",
                boundary=dt_util.as_utc(inputs.now)
                + timedelta(seconds=LIVE_AC_PLAN_MAX_AGE_S),
            )
        if evidence_change is not None:
            raise RejectedPlan(*evidence_change)
        return activated

    def _publish_actor_authority(self, plan: CyclePlan) -> None:
        """Commit one validated revision synchronously before any actuator can run."""
        config, inputs, result = plan.config, plan.inputs, plan.result
        capture = plan.snapshot
        now, handover_revision, captured_monotonic = (
            capture.now,
            capture.handover_revision,
            capture.captured_monotonic,
        )
        reserve_path, reserve_diag = plan.reserve_path, plan.reserve_diag
        reserve_preparing, reserve_inverter_limit_w = (
            plan.reserve_preparing,
            plan.reserve_inverter_limit_w,
        )
        activated = self._check_revision(plan)
        for load_id in self._load_device_reenable_pending:
            # Commands queued while the device was disabled cannot inherit the
            # fresh plan's permission.
            self._load_control_generation[load_id] = (
                self._load_control_generation.get(load_id, 0) + 1
            )
            if self.load_bm_enabled(load_id):
                self._load_released_actors.pop(load_id, None)
        if self._load_device_reenable_pending:
            self._load_device_reenable_pending.clear()
            self._save_persistent_state()
        self._planning.publication_seconds = self.hass.loop.time() - captured_monotonic
        self._plan_metadata = {
            "captured_at": inputs.now.isoformat(),
            "activated_at": activated.isoformat(),
        }
        # Publish complete actor authority together, before set_plan advances
        # the revision and before any shadow/source/load await. A new revision
        # must never finance source removal with the preceding plan's record.
        if not reserve_path:
            # Disabling observations does not confirm a pending source transfer.
            # Keep the migration marker for a later return to active policy.
            policy_version = self._reserve_runtime.policy_version
            self._reserve_runtime = ReserveRuntime()
            self._reserve_runtime.policy_version = policy_version
            self._reserve_legacy_hold_sources.clear()
            self._support_migration.pop("reserve_holding_pending", None)
        self._reserve_diag = reserve_diag
        self._reserve_preparing = reserve_preparing
        self._reserve_inverter_limit_w = reserve_inverter_limit_w
        deadline = planning_boundary(feedin_inputs(inputs, result))
        if config.reserve.enabled and result.trajectory.reserve_decision is not None:
            deadline = source_plan_expiry(inputs, result)
        self._authority.install(
            inputs,
            deadline,
            load_evidence_valid=lambda profile_only: (
                self._plan_evidence_change(inputs, capture, profile_only=profile_only)
                is None
            ),
        )
        self._provisional = inputs
        self._last_planner_recording = (config, inputs, result)
        self._published_support_handover_revision = handover_revision
        self.voltage_gate.published_coordinate = inputs.soc_coordinate
        self.live_ac.set_plan(config, inputs, result)
        self._last_planner_recording_revision = self.live_ac.plan_revision
        self.source_phases.publish_handover(
            self.live_ac.envelope, self._planning.continuation_seconds()
        )
        if reserve_path:
            self._save_persistent_state()
        self.operation_recorder.plan(config, inputs, result)
        if self._reserve_diag.get("mode") in ("shadow", "active"):
            self.operation_recorder.reserve(self._reserve_diag)
        self._arm_plan_boundary(inputs, result)
        self._update_plan_active(result)
        self._update_predrain_block_evidence(result, inputs, now)
        self._log_night_predrain(result, inputs, config)
        # Flow proof for the house-SOC stale watchdog: the slot-0 battery
        # flow (charge + discharge power) this FRESH plan expects right now.
        # Kept across later failing cycles (the plan no longer runs then), so
        # the watchdog can still prove a freeze against the last expectation.
        flows = result.trajectory.flows
        slot0_slot = inputs.slots[0] if inputs.slots else None
        if flows and slot0_slot is not None and slot0_slot.duration > 0.0:
            self._expected_battery_power_w = (
                flows[0].battery_charge_wh + flows[0].battery_discharge_wh
            ) / slot0_slot.duration
        else:
            self._expected_battery_power_w = None

    def _control_decision(self, plan: CyclePlan) -> ControlDecision:
        config, inputs, result = plan.config, plan.inputs, plan.result
        capture = plan.snapshot
        now, soc = capture.now, capture.soc
        threshold = self._apply_threshold_inertia(result.threshold_percent, config)
        if config.reserve.enabled:
            # Stopping is immediate; release still observes the existing dwell.
            release_ready = self._last_inverter_switch is None or elapsed(
                now, self._last_inverter_switch
            ) >= timedelta(seconds=config.control.min_switch_interval_s)
            recommendation = bool(
                result.inverter_on
                and self._reserve_inverter_limit_w
                and (self._inverter_recommendation or release_ready)
            )
            if recommendation != self._inverter_recommendation:
                self._last_inverter_switch = now
            self._inverter_recommendation = recommendation
        else:
            recommendation = self._apply_hysteresis(soc, threshold, config, now)
            if not self.voltage_gate.coordinate_permission_valid(inputs.soc_coordinate):
                # Hysteresis must not recreate a battery entitlement withheld
                # by the Core while its SOC coordinate is being reconciled.
                recommendation = self._inverter_recommendation = False
        if config.support.coordinated:
            recommendation = (recommendation and result.inverter_on) or bool(
                self.live_ac.refresh()
            )
            self._coordinated_inverter_target = recommendation
            recommendation = (
                recommendation
                and self._inverter_limit_confirmed(False)
                and not self.automatic_support_active_or_unknown()
            )
            self._inverter_recommendation = recommendation
        # G4 floor guard: needs the just-updated recommendation; must run
        # BEFORE load switching so this cycle already enforces it. The rec-off
        # branch is gated on PV coverage (planner-G4 parity): the current slot's
        # forecast PV power (the only PV the coordinator ingests) vs the running
        # surplus loads' learned power (nominal fallback), matching
        # `_slot_serviceable`'s `pv_wh` vs load-power test.
        slot0 = inputs.slots[0] if inputs.slots else None
        pv_power_w = (
            slot0.pv_wh / slot0.duration
            if slot0 is not None and slot0.duration > 0.0
            else 0.0
        )
        running_load_power_w = self._guard_running_load_power(result, config, now)
        floor_guard = self._update_floor_guard(
            soc, config, pv_power_w, running_load_power_w, now
        )
        return ControlDecision(threshold, recommendation, pv_power_w, floor_guard)

    async def _actuate_plan(self, plan: CyclePlan, decision: ControlDecision) -> None:
        """Enforce ownership and floor guard before loads, then feed-in and learning."""
        config, inputs, result = plan.config, plan.inputs, plan.result
        capture = plan.snapshot
        now, soc, load_states = (
            capture.now,
            capture.soc,
            capture.load_states,
        )
        pv_power_w, floor_guard = decision.pv_power_w, decision.floor_guard
        # The shadow overlay is never published. The current revision and its
        # complete command authority must already agree before this await.
        shadow_active = await self._latch_shadow_active(config, inputs, load_states)
        self.plan_health.phase = "actuation"
        self._check_revision(plan)
        await self._apply_support_switching(result, config, now)
        self._check_revision(plan)
        if not config.support.coordinated:
            self._run_dc48_controller(now)
        await self._apply_load_switching(
            result,
            now,
            tuple(s.duration for s in inputs.slots),
            pv_power_w,
            shadow_active,
            pv_plan=(config, inputs),
        )
        self._check_revision(plan)
        cascade_safety_reason = (
            "G4 floor guard"
            if floor_guard
            else "stale-data load shed"
            if self._stale_shed_active
            else None
        )
        await self.cascade_manager.async_apply(
            config,
            result,
            load_states,
            now,
            safety_reason=cascade_safety_reason,
            pv_plan=(config, inputs),
        )
        self._check_revision(plan)
        await self._update_power_warnings(result, now)
        self._check_revision(plan)
        # F-FEEDIN: the manual-override judgement already ran at the top of
        # the cycle (before build_system_config, so the plan books the
        # operator-owned setpoint in manual mode); the mode gates every write
        # of the two-phase setpoint executor incl. the event-driven trim.
        await self._apply_feedin(result, config, soc, now, inputs=inputs)
        self._check_revision(plan)
        # V6 (F-TANK): after the power warnings settle (their latch edges drive
        # the tank learning/auto-reset), refresh the tank diagnostics and fire
        # the one-per-cycle "tank nearly full" push.
        await self._update_tank_forecast(result, now)
        self._check_revision(plan)
        self._update_gate_calibration(config, soc)
        self.voltage_gate.observe(dt_util.now())

        self._successful_updates += 1
        self._first_success_done = True  # V8: latch — grace never re-arms
        if not self._startup_complete and (
            self._successful_updates >= 2
            or self._successful_updates >= STARTUP_RETRY_ATTEMPTS
        ):
            self._startup_complete = True
            self.update_interval = timedelta(seconds=UPDATE_INTERVAL_SECONDS)

    def _daily_surplus_breakdown(
        self, inputs, result, trajectory=None
    ) -> list[dict[str, Any]]:
        """Project a completed plan without mutating planner or runtime state."""
        return daily_surplus_breakdown(inputs, result, trajectory)

    # ------------------------------------------------------------------
    # F-REALIZED-SURPLUS realized surplus accounting
    # (docs/F-REALIZED-SURPLUS.md)
    # ------------------------------------------------------------------

    def _energy_unit_factor(self, entity_id: str) -> float:
        """Wh per unit of an energy counter, from its own
        `unit_of_measurement`. An unrecognised unit falls back to kWh and warns
        ONCE per entity — silently guessing 1000x either way corrupts the
        counters, so the operator has to be told (review 2026-08-03)."""
        state = self.hass.states.get(entity_id)
        unit = state.attributes.get("unit_of_measurement") if state else None
        factor = REALIZED_ENERGY_UNIT_FACTORS_WH.get(unit or "")
        if factor is not None:
            return factor
        if entity_id not in self._realized_unit_warned:
            self._realized_unit_warned.add(entity_id)
            _LOGGER.warning(
                "Realized surplus: energy counter %s reports an unknown unit"
                " %r — assuming kWh. Pick a counter with a Wh/kWh/MWh unit if"
                " the realized figures look wrong by a factor of 1000",
                entity_id,
                unit,
            )
        return REALIZED_ENERGY_UNIT_FACTORS_WH["kWh"]

    def _counter_delta(
        self, entity_id: str, power_w: float | None, now: datetime
    ) -> float | None:
        return realized_surplus.MeterWindow(
            self._realized["last_readings_wh"],
            self._realized_last_ts,
            self._realized_relearn,
            self._read_float,
            self._energy_unit_factor,
        ).delta(entity_id, power_w, now)

    def _update_realized_surplus(
        self, now: datetime, daily: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        return realized_surplus.update(self, now, daily)

    def _realized_forecast(
        self, today: date, daily: list[dict[str, Any]]
    ) -> dict[str, Any]:
        return realized_surplus.project(self._realized, today, daily)

    def feedin_delivered_today_kwh(self) -> float:
        """Realized early feed-in energy today in kWh (F-REALIZED-SURPLUS
        sensor 7). Read straight from the executor integral — unlike the
        other realized sensors this one does not need the export meter, so it
        must not depend on the `realized` data block."""
        delivered = self._feedin_delivered
        if delivered is None or delivered[0] != dt_util.now().date():
            return 0.0
        return round(delivered[1] / 1000.0, 3)

    def _load_per_day_kwh(self, load_plan, inputs, anchor) -> dict[str, Any]:
        """Per-day planned energy for ONE surplus load — the per-load analogue
        of _daily_surplus_breakdown's loads_kwh. The load's planned energy is
        partitioned over the days its run hours START in (planner-local
        slot.start.date), so the entries sum to planned_energy_kwh (rounding
        aside); the planning power is constant per cycle, so
        `planned_energy_wh / Σ run_hours` recovers it exactly.

        Returns `{today_kwh, tomorrow_kwh, daily}` with `today` = the plan's
        slot-0 day (`anchor`) and `tomorrow` = anchor + 1 — a day the load does
        not run on renders 0.0, matching the aggregate convention.
        """
        run_hours = load_plan.run_hours
        total_h = sum(run_hours)
        by_day: dict[str, float] = {}
        order: list[str] = []
        if total_h > 0.0:
            power_w = load_plan.planned_energy_wh / total_h
            for i, hours in enumerate(run_hours):
                if hours <= 0.0 or i >= len(inputs.slots):
                    continue
                day = inputs.slots[i].start.date().isoformat()
                if day not in by_day:
                    by_day[day] = 0.0
                    order.append(day)
                by_day[day] += power_w * hours
        daily = [{"date": day, "kwh": round(by_day[day] / 1000.0, 3)} for day in order]
        by_date = {e["date"]: e["kwh"] for e in daily}
        today = anchor.isoformat() if anchor is not None else None
        tomorrow = (
            (anchor + timedelta(days=1)).isoformat() if anchor is not None else None
        )
        return {
            "today_kwh": by_date.get(today, 0.0),
            "tomorrow_kwh": by_date.get(tomorrow, 0.0),
            "daily": daily,
        }

    # ------------------------------------------------------------------
    # Output post-processing (D-A2, D-A9/F-N1)
    # ------------------------------------------------------------------

    def _apply_threshold_inertia(
        self, new_threshold: float, config: SystemConfig
    ) -> float:
        if self._displayed_threshold is None or (
            abs(new_threshold - self._displayed_threshold)
            >= config.control.threshold_inertia_percent
        ):
            self._displayed_threshold = new_threshold
        return self._displayed_threshold

    def _apply_hysteresis(
        self, soc: float, threshold: float, config: SystemConfig, now: datetime
    ) -> bool:
        hyst = config.control.hysteresis_percent
        desired = self._inverter_recommendation
        if soc >= threshold + hyst:
            desired = True
        elif soc <= threshold - hyst:
            desired = False

        if desired != self._inverter_recommendation:
            interval = timedelta(seconds=config.control.min_switch_interval_s)
            if (
                self._last_inverter_switch is None
                or elapsed(now, self._last_inverter_switch) >= interval
            ):
                self._inverter_recommendation = desired
                self._last_inverter_switch = now
        return self._inverter_recommendation

    def _update_support_modes(self) -> None:
        """Manual-override detection for the support PSUs (F-N2, 2026-07-05).

        A PSU that turns ON without the integration having switched it
        (e.g. permanent winter operation) puts that path into MANUAL mode:
        the automatic control keeps hands off it — including the 24 V
        make-before-break — until the PSU is switched OFF externally
        again. Both mode and the BM's own support state are persisted, so
        after a restart "on, but not ours" is still distinguishable from
        "on, because we switched it on".

        An unexpected ON is only adopted as a late-confirming device when
        the integration's LAST COMMAND for that specific PSU was 'on' and
        recent, or when that command's confirmation is still pending —
        per-key and per-direction, so an operator ON right after a BM OFF
        enters manual mode instead of being reverted (review finding).
        """
        if self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
            # External switches are reconciled by the common controller. They
            # must never become an implicit persistent manual request.
            return
        if self._switch_task is not None and not self._switch_task.done():
            return  # our own sequence is in flight: no verdict possible
        changed = False
        for key, conf_key in (
            ("dc24", CONF_SUPPORT_DC24_SWITCH),
            ("dc48", CONF_SUPPORT_DC48_SWITCH),
        ):
            entity_id = self.raw_config.get(conf_key)
            if not entity_id:
                continue
            real = self._entity_tristate(entity_id)
            if real is None:
                continue  # unavailable/unknown: no verdict
            if self._support_manual[key]:
                if real:
                    self._support_state[key] = True
                    if key == "dc48":
                        # Back on: it is no longer "off because of us".
                        self._dc48_ctrl_caused_off = False
                elif key == "dc48" and (
                    self._dc48_controller_regulating()
                    or (self._dc48_ctrl_caused_off and self._dc48_controller_engaged())
                ):
                    # The R2 voltage controller cycles this PSU: a hard 'off'
                    # is its own doing (or an operator wall-flip the controller
                    # will correct), NOT an exit signal. The R3 switch is the
                    # sole mode truth for the regulated 48 V PSU (operator
                    # answer A) — so reflect the physical off but STAY manual.
                    # `_dc48_ctrl_caused_off` holds this even if log_only is
                    # later flipped back on, so a controller-caused off is never
                    # reinterpreted as an operator wall-off (review round 2). It
                    # is gated on _engaged() so that removing the voltage sensor
                    # (controller can no longer cycle the PSU) does NOT trap the
                    # PSU off in manual forever (review round 3).
                    self._support_state[key] = False
                else:
                    # Manually switched off: automatic control resumes.
                    self._support_manual[key] = False
                    self._support_state[key] = False
                    if key == "dc48":
                        self._dc48_ctrl_caused_off = False
                    changed = True
                    _LOGGER.info(
                        "%s support PSU manually switched off — automatic"
                        " control resumes",
                        "24 V" if key == "dc24" else "48 V",
                    )
            elif real and not self._support_state[key]:
                if (
                    key == "dc24"
                    and (pending := self._supply_actor_requests.get(entity_id))
                    and pending.desired
                ):
                    # The target can confirm before the old source is OFF.
                    # Only the shared sequence can complete this transition.
                    continue
                if self._support_pending_confirm[key]:
                    # Our own activation whose confirmation timed out —
                    # the device just reported late. Adopt, don't pause.
                    self._support_pending_confirm[key] = False
                    self._support_state[key] = True
                    changed = True
                    continue
                cmd = self._last_support_cmd.get(key)
                grace = timedelta(
                    seconds=int(self.raw_config.get("min_switch_interval_s", 60))
                )
                if (
                    cmd is not None
                    and cmd[0]
                    and elapsed(dt_util.now(), cmd[1]) < grace
                ):
                    # We commanded THIS PSU on just now: late confirmation,
                    # not a manual override.
                    self._support_state[key] = True
                    changed = True
                    continue
                if self._support_pending_off[key] and cmd is not None and not cmd[0]:
                    # We commanded THIS PSU off and have NOT yet seen it reach
                    # 'off': a lagging 'on' is our own actuation catching up,
                    # not an external override. This escape is UN-TIMED
                    # (mirroring the ON-side _support_pending_confirm): a device
                    # slower than min_switch_interval_s that emits no state event
                    # must not be misread as a manual override (review #10). The
                    # flag is cleared only when the device is observed off (below)
                    # or a new command is issued — an operator ON *after* the
                    # device was seen off then still enters manual.
                    continue
                if self._support_adopt_once:
                    # Pre-0.6.5 store without an ownership record: an ON
                    # left over from the old version's own escalation must
                    # not flip to manual on the upgrade restart.
                    self._support_state[key] = True
                    changed = True
                    continue
                # On, but not switched by us: manual override starts.
                self._support_manual[key] = True
                self._support_state[key] = True
                if key == "dc48":
                    self._dc48_ctrl_caused_off = False  # it is on, not off-by-us
                changed = True
                _LOGGER.info(
                    "%s support PSU was switched on externally — automatic"
                    " control for this PSU is paused until it is switched"
                    " off manually (F-N2)",
                    "24 V" if key == "dc24" else "48 V",
                )
            elif not real:
                # Hard 'off' settles pending confirmations in both directions:
                # a later 'on' after this is a genuine external override.
                self._support_pending_confirm[key] = False
                self._support_pending_off[key] = False
        self._support_adopt_once = False
        # Level-triggered rail guard: PSU hard-off AND DC/DC hard-off is
        # always pathological (manual shutdown, failed restore, boot race).
        self._ensure_dc24_rail_supplied()
        if changed:
            self._save_persistent_state()

    def _ensure_dc24_rail_supplied(self) -> None:
        """The 24 V rail must never be left dead: whenever BOTH the 24 V
        PSU and the DC/DC converter read hard 'off', switch the DC/DC back
        on (level-triggered, retried every cycle until it sticks)."""
        dcdc_entity = self.raw_config.get(CONF_DCDC_SWITCH)
        psu_entity = self.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
        if not dcdc_entity or not psu_entity:
            return
        if self._dcdc_restore_task is not None and not self._dcdc_restore_task.done():
            return
        if (
            self._entity_tristate(psu_entity) is not False
            or self._entity_tristate(dcdc_entity) is not False
        ):
            return

        async def _restore() -> None:
            async with self._switch_lock:
                # Re-check under the lock: a sequence may have run meanwhile.
                if (
                    self._entity_tristate(psu_entity) is False
                    and self._entity_tristate(dcdc_entity) is False
                    and await self._switch_entity(
                        dcdc_entity, True, actor_owner=SUPPLY_OWNER
                    )
                ):
                    _LOGGER.info(
                        "24 V rail: DC/DC converter switched back on"
                        " (rail had no supply)",
                    )

        self._dcdc_restore_task = self.entry.async_create_background_task(
            self.hass, _restore(), name="battery_manager_dcdc_restore"
        )

    # ------------------------------------------------------------------
    # R2 voltage controller for the regulated manual 48 V PSU (F-N3, v0.7.7)
    # ------------------------------------------------------------------

    def _dc48_controller_engaged(self) -> bool:
        """The controller runs its timers and logs decisions whenever the
        48 V PSU is in manual mode AND both a battery-voltage sensor and the
        PSU switch are configured. In log-only mode it still runs (it only
        withholds actuation) so the shakedown can record what it *would* do.
        """
        return (
            not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            and self._support_manual.get("dc48", False)
            and bool(self.raw_config.get(CONF_BATTERY_VOLTAGE_ENTITY))
            and bool(self.raw_config.get(CONF_SUPPORT_DC48_SWITCH))
        )

    def _dc48_controller_regulating(self) -> bool:
        """True only when the controller may actually switch the PSU — i.e.
        engaged AND not in log-only shakedown. This is also the condition
        under which a hard 'off' must not exit manual mode (operator ans A)."""
        return self._dc48_controller_engaged() and not bool(
            self.raw_config.get(CONF_PSU48_CTRL_LOG_ONLY, True)
        )

    def _run_dc48_controller(self, now: datetime) -> None:
        """Battery-voltage hysteresis control of the manual 48 V PSU.

        ON  when V stays <= on_voltage for DC48_CTRL_DWELL_ON_S,
        OFF when V stays >= off_voltage for DC48_CTRL_DWELL_OFF_S,
        HOLD in the band between (off_voltage > on_voltage). A missing or
        implausible reading arms a fail-safe that forces the PSU ON after
        DC48_CTRL_FAILSAFE_MIN minutes (the hardware self-gates above its
        output voltage, so 'on' can never overcharge). Decisions are always
        logged; actuation is skipped in log-only mode.
        """
        diag = self._dc48_ctrl_diag
        if not self._dc48_controller_engaged():
            # Idle: reset the timers so a later activation debounces cleanly.
            self._dc48_below_since = None
            self._dc48_above_since = None
            self._dc48_invalid_since = None
            # The controller is no longer cycling the PSU, so a physical 'off'
            # can no longer be "its own doing": drop the caused-off record so it
            # can't keep the exemption alive (defense-in-depth, review round 3).
            self._dc48_ctrl_caused_off = False
            diag.update(
                active=False,
                mode="off",
                decision=None,
                reason="inactive",
                voltage=None,
            )
            return

        log_only = not self._dc48_controller_regulating()
        mode = "log_only" if log_only else "regulating"
        on_v = float(self.raw_config.get(CONF_PSU48_ON_VOLTAGE_V, 49.56))
        off_v = float(self.raw_config.get(CONF_PSU48_OFF_VOLTAGE_V, 49.8))

        if off_v <= on_v:
            # Defensive: both flows validate off > on, but a hand-edited or
            # legacy config with a collapsed/inverted band would chatter the
            # PSU (the else-branch HOLD region vanishes). Disable regulation
            # rather than actuate — mirrors the buffer clamp in the dynamic
            # buffer. The operator sees a warning and the diagnostic reason.
            self._dc48_below_since = None
            self._dc48_above_since = None
            diag.update(
                active=True,
                mode=mode,
                decision="hold",
                voltage=None,
                reason="invalid_config_off_le_on",
            )
            _LOGGER.warning(
                "48 V R2 controller disabled: off-voltage %.2f V <= on-voltage"
                " %.2f V (collapsed hysteresis band) — fix the configuration",
                off_v,
                on_v,
            )
            return

        entity_id = self.raw_config[CONF_BATTERY_VOLTAGE_ENTITY]
        voltage = self._read_float(entity_id)
        plausible = (
            voltage is not None
            and DC48_CTRL_VOLTAGE_MIN <= voltage <= DC48_CTRL_VOLTAGE_MAX
        )

        if not plausible:
            # Stale/implausible reading: FREEZE the dwell timers (do not reset)
            # so a brief sensor blip does not lose accumulated dwell (spec §6
            # "einfrieren") — this also denies a flapping sensor a way to stall
            # regulation forever. Arm the fail-safe; a sustained outage forces
            # the PSU on regardless.
            if self._dc48_invalid_since is None:
                self._dc48_invalid_since = now
            invalid_for = elapsed(now, self._dc48_invalid_since)
            if invalid_for >= timedelta(minutes=DC48_CTRL_FAILSAFE_MIN):
                diag.update(
                    active=True,
                    mode=mode,
                    decision="on",
                    voltage=voltage,
                    reason="failsafe_no_reading",
                )
                self._dc48_actuate(True, "fail-safe (no valid voltage)", log_only)
            else:
                diag.update(
                    active=True,
                    mode=mode,
                    decision="hold",
                    voltage=voltage,
                    reason="waiting_failsafe",
                )
            return

        assert voltage is not None
        # Valid reading: clear the fail-safe timer.
        self._dc48_invalid_since = None

        if voltage <= on_v:
            self._dc48_above_since = None
            if self._dc48_below_since is None:
                self._dc48_below_since = now
            held = elapsed(now, self._dc48_below_since)
            if held >= timedelta(seconds=DC48_CTRL_DWELL_ON_S):
                diag.update(
                    active=True,
                    mode=mode,
                    decision="on",
                    voltage=voltage,
                    reason="below_on_voltage",
                )
                self._dc48_actuate(True, f"V {voltage:.2f} <= on {on_v:.2f}", log_only)
            else:
                diag.update(
                    active=True,
                    mode=mode,
                    decision="hold",
                    voltage=voltage,
                    reason="on_dwell",
                )
        elif voltage >= off_v:
            self._dc48_below_since = None
            if self._dc48_above_since is None:
                self._dc48_above_since = now
            held = elapsed(now, self._dc48_above_since)
            if held >= timedelta(seconds=DC48_CTRL_DWELL_OFF_S):
                diag.update(
                    active=True,
                    mode=mode,
                    decision="off",
                    voltage=voltage,
                    reason="above_off_voltage",
                )
                self._dc48_actuate(
                    False, f"V {voltage:.2f} >= off {off_v:.2f}", log_only
                )
            else:
                diag.update(
                    active=True,
                    mode=mode,
                    decision="hold",
                    voltage=voltage,
                    reason="off_dwell",
                )
        else:
            # Hysteresis band: hold and reset both dwell timers.
            self._dc48_below_since = None
            self._dc48_above_since = None
            diag.update(
                active=True,
                mode=mode,
                decision="hold",
                voltage=voltage,
                reason="hysteresis_band",
            )

    def _dc48_actuate(self, target: bool, reason: str, log_only: bool) -> None:
        """Bring the 48 V PSU to ``target`` if it is not already there.

        Edge-triggered against the physical switch state (self-heals drift).
        In log-only mode the intended action is only logged. A real switch
        runs detached under the switch lock and records the F-N2 command
        bookkeeping so the manual-override detector never misreads the
        controller's own OFF as an external event.
        """
        entity_id = self.raw_config[CONF_SUPPORT_DC48_SWITCH]
        current = self._entity_tristate(entity_id)
        if current is target:
            return  # already in the desired state
        if current is None and target is False:
            return  # can't confirm an unavailable switch; only force-ON blind

        if log_only:
            _LOGGER.info(
                "48 V R2 controller (log-only) would switch %s: %s",
                "on" if target else "off",
                reason,
            )
            return

        if self._dc48_ctrl_task is not None and not self._dc48_ctrl_task.done():
            return  # our own actuation is still in flight
        if self._switch_task is not None and not self._switch_task.done():
            return  # a planner sequence holds the switch lock; retry next cycle

        async def _do() -> None:
            async with self._switch_lock:
                # Re-check under the lock: the operator may have exited manual
                # (async_set_support_manual, which also holds this lock) while
                # this actuation was queued. A stale controller command must not
                # fire in auto mode — the R3 switch owns the final state then.
                if not self._dc48_controller_regulating():
                    return
                if self._entity_tristate(entity_id) is target:
                    return
                if await self._switch_entity(
                    entity_id, target, actor_owner=SUPPLY_OWNER
                ):
                    self._support_state["dc48"] = target
                    # Remember whether the PSU is now off BECAUSE of us, so a
                    # later log_only flip can't reinterpret it as an operator
                    # wall-off and drop manual mode (review round 2).
                    self._dc48_ctrl_caused_off = target is False
                    # Record the F-N2 command bookkeeping only on a confirmed
                    # actuation (rolled forward, never on a failed switch) so
                    # the manual-override detector never misreads the
                    # controller's own OFF as an external operator action.
                    # NB: deliberately NOT touching _last_support_switch — that
                    # is the planner's shared dc24/dc48 throttle and the
                    # controller must not consume it (it has its own guards).
                    self._last_support_cmd["dc48"] = (target, dt_util.now())
                    self._support_pending_confirm["dc48"] = False
                    self._support_pending_off["dc48"] = not target
                    self._save_persistent_state()
                    _LOGGER.info(
                        "48 V R2 controller switched %s: %s",
                        "on" if target else "off",
                        reason,
                    )
                    if self.data:
                        self.data["support_dc48"] = target
                        self.async_update_listeners()

        self._dc48_ctrl_task = self.entry.async_create_background_task(
            self.hass, _do(), name="battery_manager_dc48_controller"
        )

    def support_manual(self, key: str) -> bool:
        """Public accessor for a PSU's manual-override state (R3 switch)."""
        return self._support_manual.get(key, False)

    def feedin_enabled(self) -> bool:
        """Public accessor for the feed-in runtime switch (F-FEEDIN R6)."""
        return self._feedin_switch_on

    def feedin_manual(self) -> bool:
        """Public accessor for the feed-in manual-override state (F-FEEDIN R7):
        True while the operator owns the setpoint — from the external change
        until the next midnight (the stored date is exclusive)."""
        entity_id = self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY)
        return isinstance(entity_id, str) and self._feedin_manual_owns(entity_id)

    def _feedin_manual_plan_w(self) -> float | None:
        """The operator-owned setpoint for the planner (F-FEEDIN R9).

        Only while manual mode is active; a negative entity value means
        export (FEEDIN_SETPOINT_EXPORT_SIGN, already flipped by
        _feedin_read_power_w) — a positive setpoint is an IMPORT request and
        books no feed-in (clamped to 0). Unreadable entity -> None, so the
        plan falls back to the automatic schedule instead of inventing one.
        """
        if not self.feedin_manual():
            return None
        value = self._feedin_read_power_w()
        if value is None:
            return None
        return max(0.0, value)

    async def async_set_feedin_enabled(self, on: bool) -> None:
        """Runtime on/off switch for early feed-in (F-FEEDIN R6).

        Off pauses automatic planning for the entire horizon and writes the
        setpoint 0 immediately (auto mode only — in manual mode the operator
        owns the value, which stays visible in today's forecast). On resumes
        planning and plan-following. Store persistence retains the pause.
        """
        if self.grid_charge.retired or self._feedin_switch_on == on:
            return
        self._feedin_switch_on = on
        _LOGGER.info("Early feed-in runtime switch turned %s", "on" if on else "off")
        if on:
            self.grid_charge.setpoint.end_manual()
        if on and self._feedin_manual_until is not None:
            # Operator rule 2026-08-08: a rising edge on the runtime switch
            # hands the setpoint back to the automation — manual mode ends
            # NOW instead of at midnight. The operator's last value is
            # adopted as the baseline so it is not re-judged as an override.
            self._feedin_manual_until = None
            self._feedin_manual_entity = None
            self._feedin_last_written_w = self._feedin_read_power_w()
            self._feedin_last_write_at = None
            _LOGGER.info(
                "Feed-in manual mode ended (runtime switch on) — automatic"
                " control resumes"
            )
        self._save_persistent_state()
        self.async_update_listeners()
        if not on:
            # Write the 0 HERE, not via the refresh: while the inputs are stale
            # the refresh raises UpdateFailed before `_apply_feedin`, so the
            # switch read "off" while the plant kept exporting (review
            # 2026-08-03).
            await self._feedin_force_zero("runtime switch off")
        await self.async_request_refresh()

    def dc48_controller_diagnostic(self) -> dict[str, Any]:
        """Public snapshot of the R2 controller state (active/mode/decision/
        reason/voltage) for the 48 V support-mode sensor, so the log-only
        shakedown and the live regulation are observable in the UI."""
        return dict(self._dc48_ctrl_diag)

    def learned_state_snapshot(self) -> dict[str, Any]:
        """V7: a JSON-serialisable snapshot of the coordinator's learned and
        latched runtime state for the config-entry diagnostics endpoint.

        Everything a forensic pass previously had to guess at: the learned
        planning power and consumable-tank model per load, the power-warning /
        stale-SOC / telemetry-freeze latches, the T*-inertia value, the
        floor-guard state and the startup/SOC-cache bookkeeping. Sets are
        rendered as sorted lists and timestamps as ISO strings so the standard
        diagnostics JSON serialiser handles them."""

        def _iso(value: datetime | None) -> str | None:
            return value.isoformat() if value is not None else None

        return {
            "startup": {
                "startup_complete": self._startup_complete,
                "successful_updates": self._successful_updates,
                "startup_at": _iso(self._startup_at),
                "last_valid_soc_percent": self._last_valid_soc,
                "last_soc_update": _iso(self._last_soc_update),
            },
            "threshold_inertia": {
                "displayed_threshold_percent": self._displayed_threshold
            },
            "floor_guard": {"active": self._floor_guard_active},
            "soc_coordinate": self.voltage_gate.monitor.diagnostic(),
            "learned_power_w": dict(self._load_learned_power_w),
            "load_runtime_seconds": dict(self._load_runtime_seconds),
            "power_warning_latched": dict(self._load_power_warning),
            # F-PREDRAIN-BLOCK: consecutive-plan stability per proposed block.
            "predrain_block_stable_plans": {
                load_id: count
                for load_id, (
                    _sig,
                    count,
                    _first,
                ) in self._predrain_block_evidence.items()
            },
            "soc_stale_frozen_soc": dict(self._load_soc_stale),
            "telemetry_freeze_stale": sorted(self._load_freeze_stale),
            "tank": {
                "diag": {k: dict(v) for k, v in self._load_tank_diag.items()},
                "samples": {k: list(v) for k, v in self._load_tank_samples.items()},
                "pending_full_min": dict(self._load_tank_full_min),
            },
            "actor_conflicts": actor_conflicts(
                actor_claims(self.raw_config, self.entry.subentries)
            ),
            "support": {
                "state": dict(self._support_state),
                "manual": dict(self._support_manual),
                "dc48_controller": dict(self._dc48_ctrl_diag),
                "dc24_stability": self._coordinated_support_diag.get("dc24_stability"),
                "dc24_confirmation": {
                    role: (
                        (
                            "on_unmet"
                            if request.state == "on_unmet"
                            else f"awaiting_{'on' if request.desired else 'off'}"
                        )
                        if (request := self._supply_actor_requests.get(entity))
                        and request.state != "confirmed"
                        else (
                            "unknown"
                            if self._entity_tristate(entity) is None
                            else "reported"
                        )
                    )
                    for role in RAIL_FEEDBACK_KEYS
                    if (entity := self.raw_config.get(role))
                },
            },
        }

    def support_active(self, key: str) -> bool | None:
        """Observe an operator-owned relay or return the confirmed auto state."""
        if self.support_handed_over(key):
            psu = self.support_handover_binding(key)[0]
            return self._entity_tristate(psu) if psu else None
        return self._support_state.get(key, False)

    def support_handed_over(self, key: str) -> bool:
        return bool(
            self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        ) and self.support_manual(key)

    def automatic_support_active_or_unknown(self) -> bool:
        return any(
            not self.support_handed_over(key)
            and (entity := self.support_handover_binding(key)[0])
            and (
                self._entity_tristate(entity) is not False
                or (
                    (request := self._supply_actor_requests.get(entity)) is not None
                    and request.desired
                    and request.state != "confirmed"
                )
            )
            for key in self._support_manual
        )

    def support_handover_binding(self, key: str) -> list[str | None]:
        config = self.raw_config
        return [
            config.get(
                CONF_SUPPORT_DC24_SWITCH if key == "dc24" else CONF_SUPPORT_DC48_SWITCH
            ),
            config.get(CONF_DCDC_SWITCH) if key == "dc24" else None,
        ]

    def _ensure_support_commands_settled(self, actors: list[str | None]) -> None:
        """An outstanding automatic command must settle before ownership changes."""
        reconcile_supply_feedback(self)
        for entity in actors:
            command = self._supply_actor_requests.get(entity) if entity else None
            if (
                command is not None
                and (command.state != "confirmed" or command.knx_on_retried)
            ) or (
                entity
                and entity == self.raw_config.get(CONF_DCDC_SWITCH)
                and self._unconfirmed_dcdc_off
            ):
                raise HomeAssistantError(
                    f"Wait for the previous automatic command to {entity} to settle"
                )

    async def _async_set_support_handover(self, key: str, on: bool) -> None:
        actors = self.support_handover_binding(key)
        if not actors[0]:
            return
        async with self._switch_lock:
            if self._actuation_shutdown or self._support_manual[key] == on:
                return
            if on:
                self._ensure_support_commands_settled(actors)
            # Write the ownership edge before its switch can acknowledge it.
            # The usual delayed save would lose the operator's authority on
            # an unexpected restart immediately after a successful handover.
            previous = {
                path: self.support_handover_binding(path)
                for path in self._support_manual
                if self.support_handed_over(path)
            }
            handovers = dict(previous)
            if on:
                handovers[key] = self.support_handover_binding(key)
            else:
                handovers.pop(key, None)
            await self._support_handover_store.async_save(handovers)
            if await self._support_handover_store.async_load() != handovers:
                raise HomeAssistantError(
                    "Manual power supply ownership could not be saved"
                )
            if bool(self._actuation_shutdown):
                await self._support_handover_store.async_save(previous)
                raise HomeAssistantError("Battery Manager stopped during the handover")
            self._support_manual[key] = on
            self._support_state[key] = False
            if key == "dc24":
                self.dc24_stability.reset()
            else:
                self.dc24_stability.reset_pair()
            for entity in actors:
                if entity:
                    self._supply_actor_requests.pop(entity, None)
                    self.source_phases.clear(key, entity)
            # A queued decision can predate either edge of the transfer.
            self._mark_support_change(key)
            self._save_persistent_state()
        self.async_update_listeners()
        await self.async_request_refresh()

    def _mark_support_change(self, key: str) -> None:
        self._support_handover_revision += 1
        self._support_handover_changes[key] = self._support_handover_revision
        self._legacy_native_off.pop(key, None)
        if not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
            entity, _ = self._source_binding(key)
            if entity is not None:
                self._legacy_manual_off[entity] = dt_util.utcnow()

    async def async_set_support_manual(self, key: str, on: bool) -> None:
        """Transfer a coordinated PSU relay or apply the legacy force-on override.

        In legacy mode turning it on actuates the PSU and forecasts a fixed
        source. Coordinated manual mode releases the relay and, on the 24 V
        path, the converter. Both modes restore automatic control on OFF.
        """
        if self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
            await self._async_set_support_handover(key, on)
            return
        conf_key = (
            CONF_SUPPORT_DC24_SWITCH if key == "dc24" else CONF_SUPPORT_DC48_SWITCH
        )
        psu_entity = self.raw_config.get(conf_key)
        if not psu_entity:
            return  # not configured
        label = "24 V" if key == "dc24" else "48 V"
        async with self._switch_lock:
            # Judge idempotence AFTER acquiring the lock, so a rapid second
            # toggle issued during a make-before-break window is honoured
            # against the settled state instead of the pre-lock snapshot.
            if self._support_manual.get(key, False) == on:
                return
            if on:
                actuated = (
                    await self._sequence_dc24(True, psu_entity)
                    if key == "dc24"
                    else await self._switch_entity(
                        psu_entity, True, actor_owner=SUPPLY_OWNER
                    )
                )
                if not actuated:
                    _LOGGER.warning(
                        "Manual %s support activation failed to actuate the PSU",
                        label,
                    )
                    return
                self._support_manual[key] = True
                self._support_state[key] = True
                _LOGGER.info("%s support PSU set to MANUAL (operator switch)", label)
            else:
                actuated = (
                    await self._sequence_dc24(False, psu_entity)
                    if key == "dc24"
                    else await self._switch_entity(
                        psu_entity, False, actor_owner=SUPPLY_OWNER
                    )
                )
                if not actuated:
                    # Restore aborted (e.g. DC/DC unconfirmed): the PSU is
                    # physically still on, so keep manual mode rather than
                    # desyncing the model. The next cycle / retry heals it.
                    _LOGGER.warning(
                        "Manual %s support deactivation failed to actuate —"
                        " staying in manual mode",
                        label,
                    )
                    return
                self._support_manual[key] = False
                self._support_state[key] = False
                _LOGGER.info(
                    "%s support PSU manual mode ended (operator switch) —"
                    " automatic control resumes",
                    label,
                )
            self._mark_support_change(key)
            now = dt_util.now()
            self._last_support_switch = now
            self._last_support_cmd[key] = (on, now)
            self._support_pending_confirm[key] = False
            self._support_pending_off[key] = not on
            if key == "dc48":
                # Operator took over mode truth via the R3 switch: any prior
                # controller-caused-off record is void.
                self._dc48_ctrl_caused_off = False
        self._save_persistent_state()
        self.async_update_listeners()
        await self.async_request_refresh()

    def _sync_support_state_from_entities(self) -> None:
        """Adopt the real switch states while no sequence is running.

        Heals ON->OFF desyncs from restarts and aborted sequences. An
        OFF->ON transition is deliberately NOT adopted here: judging it
        (manual override vs late confirmation) is the exclusive job of
        _update_support_modes — adopting it would let the next plan revert
        an operator's ON without ever entering manual mode (review
        finding). Manual-mode PSUs are skipped entirely.
        'unavailable'/'unknown' states are ignored — never treated as 'off'.
        """
        changed = False
        for key, conf_key in (
            ("dc24", CONF_SUPPORT_DC24_SWITCH),
            ("dc48", CONF_SUPPORT_DC48_SWITCH),
        ):
            if self._support_manual[key]:
                continue
            entity_id = self.raw_config.get(conf_key)
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            if state is None or state.state not in ("on", "off"):
                continue
            real = state.state == "on"
            if real and not self._support_state[key]:
                continue  # OFF->ON is judged by _update_support_modes only
            if self._support_state[key] != real:
                self._support_state[key] = real
                changed = True
        if changed:
            self._save_persistent_state()

    def _warn_unreliable_switches_once(self) -> None:
        """Warn if a support switch cannot confirm its real device state."""
        if self._assumed_state_warned:
            return
        self._assumed_state_warned = True
        for conf_key in (
            CONF_SUPPORT_DC24_SWITCH,
            CONF_SUPPORT_DC48_SWITCH,
            CONF_DCDC_SWITCH,
        ):
            entity_id = self.raw_config.get(conf_key)
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            if state is not None and state.attributes.get("assumed_state"):
                _LOGGER.warning(
                    "%s reports an assumed state only; the make-before-break"
                    " confirmation cannot detect an unresponsive device."
                    " Use state-reporting switches for the 24 V rail supplies.",
                    entity_id,
                )

    def _switch_entity_owned(
        self, entity_id: str, turn_on: bool, actor_owner: str | None
    ) -> bool:
        return actor_dispatch.owned(self, entity_id, turn_on, actor_owner)

    async def _switch_entity(
        self,
        entity_id: str,
        turn_on: bool,
        *,
        actor_owner: str | None = None,
        context: Context | None = None,
        grid_stop: GridStopEvidence | None = None,
        may_dispatch: Callable[[], bool] | None = None,
    ) -> bool:
        return await actor_dispatch.switch(
            self,
            actor_dispatch.SwitchCommand(
                entity_id, turn_on, actor_owner, context, grid_stop, may_dispatch
            ),
        )

    async def _set_number_value(
        self,
        entity_id: str,
        value: float,
        *,
        actor_owner: str | None = None,
        context: Context | None = None,
    ) -> bool:
        return await actor_dispatch.set_number(
            self, entity_id, value, actor_owner=actor_owner, context=context
        )

    def _entity_is_on(self, entity_id: str) -> bool:
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == "on"

    async def _sequence_dc24(
        self,
        activate: bool,
        psu_entity: str,
        *,
        may_remove: Callable[[], bool] | None = None,
        may_start: Callable[[], bool] | None = None,
        require_inverter_block: bool = False,
        expected_bindings: tuple[str | None, str | None] | None = None,
        command_context: Context | None = None,
    ) -> bool:
        """Switch the 24 V rail supply make-before-break (docs/ALGORITHM.md D-A9).

        The rail is fed either by the DC/DC converter (from battery) or the
        grid PSU — never by neither. Activation: PSU on -> delay -> DC/DC off.
        Deactivation: DC/DC on -> delay -> PSU off. If the newly activated
        source does not confirm 'on', the switchover is aborted and the
        previous source stays on.
        """
        dcdc_entity = self.raw_config.get(CONF_DCDC_SWITCH)
        delay_s = float(self.raw_config.get(CONF_SUPPORT_SWITCH_DELAY_S, 3))
        bindings = expected_bindings or (psu_entity, dcdc_entity)

        def still_bound() -> bool:
            return (psu_entity, dcdc_entity) == bindings == self._source_binding("dc24")

        def start_allowed() -> bool:
            return still_bound() and (may_start is None or may_start())

        def transfer_allowed() -> bool:
            return still_bound() and (may_remove is None or may_remove())

        if not start_allowed():
            return False

        if not dcdc_entity:
            # No switchable DC/DC configured: plain PSU toggle (parallel feed).
            return (
                await self._switch_entity(
                    psu_entity,
                    activate,
                    actor_owner=SUPPLY_OWNER,
                    may_dispatch=start_allowed,
                )
                and start_allowed()
            )

        first_on, then_off = (
            (psu_entity, dcdc_entity) if activate else (dcdc_entity, psu_entity)
        )
        grid_entity = self.raw_config.get(CONF_RESERVE_GRID_ENTITY)
        if activate and grid_entity and self._reserve_grid_available() is not True:
            return False
        if not await self._switch_entity(
            first_on,
            True,
            actor_owner=SUPPLY_OWNER,
            may_dispatch=start_allowed,
            context=command_context,
        ):
            return False
        if not start_allowed():
            return False
        proof = self.rail_feedback.report(first_on)
        pending = self._supply_actor_requests.get(first_on)
        if proof is None or not proof[0] or (pending and pending.state != "confirmed"):
            _LOGGER.error(
                "New 24 V supply %s did not report 'on'; aborting switchover,"
                " %s stays on",
                first_on,
                then_off,
            )
            if activate:
                # The ON service succeeded but the device has not confirmed
                # yet: remember it so a late 'on' report is adopted as ours
                # instead of being misread as a manual override (F-N2).
                self._support_pending_confirm["dc24"] = True
            return False
        # Overlap starts with physical ON, not with an accepted service. A late
        # publication retries through the same owner and receives the full delay.
        overlap = RailOverlap(
            self, first_on, grid_entity, proof, transfer_allowed, require_inverter_block
        )
        if not overlap.prepare(activate):
            return False
        return await overlap.transfer(
            then_off,
            delay_s,
            async_track_state_change_event,
            command_context=command_context,
        )

    def _reserve_power(self, entity) -> float | None:
        state = self.hass.states.get(entity) if entity else None
        if (
            state is None
            or not 0
            <= (dt_util.utcnow() - state.last_reported).total_seconds()
            <= POWER_MEASUREMENT_MAX_AGE_SECONDS
        ):
            return None
        return self._reserve_power_value(state)

    def _reserve_power_value(self, state: State) -> float | None:
        value = self._read_float(state.entity_id)
        unit = state.attributes.get("unit_of_measurement")
        return (
            value * (1000 if unit == "kW" else 1)
            if value is not None and unit in ("W", "kW")
            else None
        )

    def _reserve_grid_available(self) -> bool | None:
        entity = self.raw_config.get(CONF_RESERVE_GRID_ENTITY)
        state = self.hass.states.get(entity) if entity else None
        if (
            state is None
            or not timedelta(0)
            <= dt_util.utcnow() - state.last_reported
            <= _GRID_REPORT_MAX_AGE
        ):
            return None
        return _grid_report_value(state)

    def _soc_permits_ac_release(self) -> bool:
        # A cached planning SOC cannot authorize a physical discharge. Use
        # the same live reading and age bound as protective source removal.
        entity = self.raw_config.get(CONF_SOC_ENTITY)
        state = self.hass.states.get(entity) if entity else None
        soc = self.voltage_gate._soc(dt_util.utcnow())
        return bool(
            state is not None
            and soc_unit_valid(state)
            and not state.attributes.get("assumed_state")
            and not state.attributes.get("restored")
            and soc is not None
            and soc > float(self.raw_config["inverter_min_soc_percent"])
        )

    def _ac_release_block_reason(self) -> str | None:
        if self.grid_charge.block_discharge:
            return "grid_charge"
        if not self._soc_permits_ac_release():
            return "soc_protection"
        if self.automatic_support_active_or_unknown() or (
            not self.support_handed_over("dc24")
            and (dcdc := self.raw_config.get(CONF_DCDC_SWITCH))
            and self._entity_tristate(dcdc) is not True
        ):
            return "source_unconfirmed"
        return None

    def _effective_inverter_limit_w(self) -> int | float:
        if self.grid_charge.block_discharge:
            return 0.0
        if self._reserve_inverter_limit_w is None:
            return float(self.raw_config["inverter_max_power_w"])
        live = self.live_ac.refresh()
        planned = (
            self.live_ac.planned_limit()
            if self.raw_config.get(CONF_RESERVE_MODE) == "active"
            else self._reserve_inverter_limit_w
        )
        requested = max(planned, live)
        # F-BINARY-INVERTER: the actuator is an enable/disable permission.
        # Both planners budget full permission; never publish intermediate watts.
        return float(self.raw_config["inverter_max_power_w"]) if requested > 0 else 0

    def _inverter_limit_confirmed(self, blocked: bool) -> bool:
        """The watt limit is the actuator; Victron's switch is read-only proof."""
        target = 0.0 if blocked else float(self._effective_inverter_limit_w())
        return self._inverter_target_confirmed(target)

    def _inverter_target_confirmed(self, target: float) -> bool:
        entity = self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        if not entity:
            return False
        if not target:
            if self._inverter_release_pending:
                return False
            for actor, (before, reported) in (
                self._inverter_revoke_witnesses or {}
            ).items():
                # HA may mutate last_reported in place for an identical value.
                current = self.hass.states.get(actor)
                if current is before and current.last_reported <= reported:
                    return False
        feedback = self.raw_config.get(CONF_INVERTER_BLOCK_SWITCH)
        return _inverter_report_confirms(self.hass.states.get(entity), target) and (
            not feedback
            or _inverter_report_confirms(self.hass.states.get(feedback), target == 0)
        )

    async def _confirm_inverter_limit(self, blocked: bool, diag: dict) -> bool:
        target = 0.0 if blocked else float(self._effective_inverter_limit_w())
        if not target:
            return await self._write_inverter_limit(0.0, diag)
        if self._inverter_revoke_witnesses is not None:
            if not self._inverter_limit_confirmed(True):
                await self._write_inverter_limit(0.0, diag)
                return False
            self._inverter_revoke_witnesses = None
        # Live and planned starts share this boundary. A service can yield
        # while the battery falls through the floor or an external PSU starts.
        reason = self._ac_release_block_reason()
        if reason is None:
            confirmed = await self._write_inverter_limit(target, diag)
            reason = self._ac_release_block_reason()
            if reason is None:
                return confirmed
        self._inverter_recommendation = False
        if await self._write_inverter_limit(0.0, diag):
            diag["reason"] = reason
        return False

    async def _write_inverter_limit(self, target: float, diag: dict) -> bool:
        if target and self.grid_charge.block_discharge:
            return False
        entity = self.raw_config[CONF_INVERTER_LIMIT_ENTITY]
        diag["discharge_limit_target_w"] = target
        if self._inverter_control.get("requested_limit_w") != target:
            self._inverter_control = {
                "requested_limit_w": target,
                "requested_at": dt_util.utcnow().isoformat(),
                "confirmed": False,
            }
        self.live_ac.note_command(target)
        # Do not hammer an already accepted number while waiting for the
        # separate Victron feedback. Its state event resumes confirmation.
        value = self._read_float(entity)
        revoke = not target and self._inverter_release_pending
        if revoke or value is None or abs(value - target) >= 0.1:
            if target:
                self._inverter_release_pending = True
            elif revoke or self._inverter_revoke_witnesses is not None:
                # An accepted enable may still arrive after the service
                # returns. Countermand it even if HA still shows the old 0 W.
                self._inverter_revoke_witnesses = {
                    actor: (state, state.last_reported)
                    for actor in (
                        entity,
                        self.raw_config.get(CONF_INVERTER_BLOCK_SWITCH),
                    )
                    if actor and (state := self.hass.states.get(actor)) is not None
                }
            if not await self._set_number_value(
                entity, target, actor_owner=SUPPLY_OWNER
            ):
                diag["reason"] = "inverter_limit_command_failed"
                self._inverter_control["confirmed"] = False
                return False
            if not target:
                self._inverter_release_pending = False
        if not self._inverter_limit_confirmed(target == 0):
            diag["reason"] = "inverter_limit_unconfirmed"
            self._inverter_control["confirmed"] = False
            return False
        self._inverter_control["confirmed"] = True
        self._inverter_release_pending = False
        self._inverter_revoke_witnesses = None
        return True

    def inverter_control_snapshot(self) -> dict[str, Any]:
        """Requested permission and actual publication are distinct evidence."""
        entity = self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        state = self.hass.states.get(entity) if entity else None
        observed = self._read_float(entity) if entity else None
        snapshot = {
            **self._inverter_control,
            "observed_limit_w": observed,
            "observed_at": state.last_reported.isoformat() if state else None,
        }
        target = snapshot.get("requested_limit_w")
        snapshot["confirmed"] = bool(
            target is not None and self._inverter_target_confirmed(target)
        )
        return snapshot

    def _reserve_reconcile_legacy_hold(self, soc: float | None) -> None:
        """Retire old economic PSU requests without inventing confirmations.

        The pre-0.47 policy used physical ON as a protection latch even when
        it had only requested high-SOC grid holding. Keep that state until
        the ordered return to the battery is confirmed; only its planning
        latch is cleared. Retaining the old policy version retries this
        reconciliation after a failed transfer or restart.
        """
        if self.raw_config.get(
            CONF_RESERVE_MODE
        ) != "active" or not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
            # Shadow and legacy operation retain their actual protection latch;
            # an unfinished active-policy transfer cannot leak into either.
            self._reserve_legacy_hold_sources.clear()
            self._support_migration.pop("reserve_holding_pending", None)
            return
        if (
            soc is None
            or self._reserve_runtime.policy_version >= RESERVE_POLICY_VERSION
        ):
            return
        config = self.build_system_config()
        pending = set()
        for key, entity_key, recovery in (
            (
                "dc24",
                CONF_SUPPORT_DC24_SWITCH,
                config.control.support_dc24_recovery_soc,
            ),
            (
                "dc48",
                CONF_SUPPORT_DC48_SWITCH,
                config.control.support_dc48_recovery_soc,
            ),
        ):
            entity = self.raw_config.get(entity_key)
            if not entity:
                continue
            actual = self._entity_tristate(entity)
            if actual is False:
                # A persisted ON may have changed while HA was down. Real OFF
                # confirmation clears that stale latch, not the manual request.
                self._support_state[key] = False
                continue
            if self._support_manual[key] or soc < recovery:
                continue
            if actual is True or self._support_state[key]:
                pending.add(key)
        self._reserve_legacy_hold_sources = pending
        self._support_migration["reserve_holding_pending"] = sorted(pending)
        if not pending:
            self._reserve_runtime.policy_version = RESERVE_POLICY_VERSION
        self._save_persistent_state()

    async def _coordinated_data_loss(self, soc, now) -> None:
        """Keep protection operational when no economic plan can be built."""
        if not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
            return
        if self._switch_task is not None and not self._switch_task.done():
            if self._switch_startup_protection:
                # Sensor protection can change while the initial pass awaits
                # AC confirmation, including before planning is available.
                self._startup_supply_retry = True
            return
        config = self.build_system_config()
        # Unknown SOC never justifies releasing the inverter. Preserve DC
        # supply and request both configured sources until measurements return.
        desired = protection_targets(self, config, soc, now)
        self._inverter_recommendation = False
        request = capture_supply_request(
            self,
            desired,
            False,
            now,
            protection_only=True,
            protection_soc_missing=soc is None,
        )

        async def run_startup_protection() -> None:
            try:
                await execute_coordinated_support(
                    self, desired, False, config, now, request=request
                )
                while (
                    self._startup_supply_retry
                    and self._startup_supply_successor is None
                ):
                    self._startup_supply_retry = False
                    retry_now = dt_util.now()
                    retry_soc = self._get_soc(retry_now)
                    retry_config = self.build_system_config()
                    retry_desired = protection_targets(
                        self, retry_config, retry_soc, retry_now
                    )
                    retry = capture_supply_request(
                        self,
                        retry_desired,
                        False,
                        retry_now,
                        protection_only=True,
                        protection_soc_missing=retry_soc is None,
                    )
                    await execute_coordinated_support(
                        self,
                        retry_desired,
                        False,
                        retry_config,
                        retry_now,
                        request=retry,
                    )
                successor = self._startup_supply_successor
            finally:
                self._switch_startup_protection = False
                self._startup_supply_retry = False
                self._startup_supply_successor = None
            if successor is not None:
                await successor()

        self._switch_startup_protection = request.initial_protection
        self._switch_task = self.entry.async_create_background_task(
            self.hass,
            run_startup_protection()
            if request.initial_protection
            else execute_coordinated_support(
                self, desired, False, config, now, request=request
            ),
            name="battery_manager_coordinated_protection",
        )

    async def _apply_coordinated_support(self, result, config, now) -> None:
        """One owner for AC blocking and the two DC sources (R5).

        Commands never count as confirmations. A delayed or unavailable
        actuator leaves the old source on and AC discharge blocked.
        """
        desired = {"dc24": result.support_dc24_now, "dc48": requested_dc48(result)}
        inverter = bool(
            getattr(self, "_coordinated_inverter_target", result.inverter_on)
        )
        if self._switch_task is not None and not self._switch_task.done():
            if self._switch_startup_protection:
                # The first publication can land during AC confirmation.
                # Pass its authority to the same entry-scoped source task.
                request = capture_supply_request(self, desired, inverter, now)

                def successor() -> Coroutine[Any, Any, None]:
                    return execute_coordinated_support(
                        self, desired, inverter, config, now, request=request
                    )

                self._startup_supply_successor = successor
            return
        self._switch_task = self.entry.async_create_background_task(
            self.hass,
            self._execute_coordinated_support(desired, inverter, config, now),
            name="battery_manager_coordinated_support",
        )

    def _execute_coordinated_support(
        self, desired, inverter, config, now
    ) -> Coroutine[Any, Any, None]:
        request = capture_supply_request(self, desired, inverter, now)
        return execute_coordinated_support(
            self, desired, inverter, config, now, request=request
        )

    async def _apply_support_switching(
        self, result, config: SystemConfig, now: datetime
    ) -> None:
        """Evaluate support paths and start switching if needed (decision F-N1).

        The actual switching runs in an entry-scoped background task so that
        a cancelled debounce/refresh task can never abort a make-before-break
        sequence halfway (review finding: cancellation propagation). While a
        sequence is in flight, evaluation is skipped; afterwards the idle
        re-sync adopts the real switch states.
        """
        if config.support.coordinated:
            await self._apply_coordinated_support(result, config, now)
            return
        if not config.support.configured:
            return
        if self._switch_task is not None and not self._switch_task.done():
            return
        self._warn_unreliable_switches_once()
        self._sync_support_state_from_entities()
        self._wake_legacy_protection(config)

        desired = {"dc24": result.support_dc24_now, "dc48": result.support_dc48_now}
        # Manual-mode PSUs (F-N2) are not ours to switch: pin desired to
        # the current state so no action is derived for them.
        for key, manual in self._support_manual.items():
            if manual:
                desired[key] = self._support_state[key]
        if (
            self._support_state["dc24"]
            and not desired["dc24"]
            and not self._legacy_dc24_off_confirmable(self._source_binding("dc24"))
        ):
            # An ineligible OFF must not consume the shared switch interval.
            desired["dc24"] = True
        if desired == self._support_state:
            return
        interval = timedelta(seconds=config.control.min_switch_interval_s)
        if (
            self._last_support_switch is not None
            and elapsed(now, self._last_support_switch) < interval
        ):
            return

        deferred_dc24_off = not desired["dc24"] and not self._source_binding("dc24")[1]
        for key in ("dc24", "dc48"):
            if (
                not self._support_manual[key]
                and desired[key] != self._support_state[key]
                and not (key == "dc24" and deferred_dc24_off)
            ):
                self._book_legacy_support_switch(key, desired[key], now)
        self._switch_task = self.entry.async_create_background_task(
            self.hass,
            self._execute_support_switching(
                desired,
                pv_plan=record[:2]
                if (record := self._last_planner_recording) is not None
                and record[2] is result
                else None,
            ),
            name="battery_manager_support_switching",
        )
        self._switch_task.add_done_callback(self._legacy_switch_finished)

    def _book_legacy_support_switch(
        self, key: str, activate: bool, at: datetime
    ) -> None:
        # A late device confirmation must be distinguishable from a manual
        # override, including while its service is still running (F-N2).
        self._last_support_switch = at
        self._last_support_cmd[key] = (activate, at)
        self._support_pending_confirm[key] = False
        self._support_pending_off[key] = not activate

    def _legacy_live_soc(self) -> float | None:
        entity = self.raw_config.get(CONF_SOC_ENTITY)
        state = self.hass.states.get(entity) if entity else None
        if (
            state is None
            or state.attributes.get("assumed_state")
            or state.attributes.get("restored")
        ):
            return None
        return self.voltage_gate._soc(dt_util.utcnow())

    def _legacy_physical_need(self, config: SystemConfig, soc: float, key: str) -> bool:
        dc24, dc48 = support_state(config, soc, False, False, False)
        if key == "dc48":
            return dc48
        # A parallel 24 V PSU can need protection even though the planner
        # cannot assign it a transfer without a switchable converter.
        return dc24 or (
            bool(self.raw_config.get(CONF_SUPPORT_DC24_SWITCH))
            and (dc48 or soc <= config.control.support_dc24_activate_soc)
        )

    def _legacy_protection_allowed(
        self,
        config: SystemConfig,
        key: str,
        binding: tuple[str | None, str | None],
        *,
        interrupted: bool = False,
    ) -> bool:
        if (
            self._actuation_shutdown
            or self.hass.is_stopping
            or not self._legacy_source_owned(key, binding)
            or (
                self.raw_config.get(CONF_RESERVE_GRID_ENTITY)
                and self._reserve_grid_available() is not True
            )
        ):
            return False
        entity = binding[0]
        soc = self._legacy_live_soc()
        if entity is None or (
            not interrupted
            and (soc is None or not self._legacy_physical_need(config, soc, key))
        ):
            return False
        request = self._supply_actor_requests.get(entity)
        return request is None or request.desired or request.state == "confirmed"

    def _legacy_manually_off(self, entity: str) -> bool:
        for observed in (entity, self.rail_feedback.binding(entity)):
            state = self.hass.states.get(observed) if observed else None
            if state is not None and state.state == "off" and state.context.user_id:
                return True
        return False

    def _legacy_off_overridden(self, entity: str, issued: datetime) -> bool:
        operator_at = self._legacy_manual_off.get(entity)
        return self._legacy_manually_off(entity) or (
            operator_at is not None and operator_at >= issued
        )

    def _legacy_dc24_transfer(self) -> tuple[str, str | None, str | None] | None:
        psu, dcdc = self._source_binding("dc24")
        if psu is None or dcdc is None:
            return None
        return dcdc, self.rail_feedback.binding(psu), self.rail_feedback.binding(dcdc)

    def _legacy_dc24_off_confirmable(
        self, binding: tuple[str | None, str | None]
    ) -> bool:
        psu, dcdc = binding
        # A standalone OFF needs the qualified channel used for protection
        # recovery. The transfer sequence checks both rails on its own.
        return bool(dcdc) or (
            psu is not None and self.rail_feedback.report(psu) is not None
        )

    def _legacy_off_report(self, entity: str) -> datetime | None:
        if self.rail_feedback.is_rail_actor(entity):
            report = self.rail_feedback.report(entity)
            return report[1] if report is not None and report[0] is False else None
        state = self.hass.states.get(entity)
        if (
            state is None
            or state.state != "off"
            or state.attributes.get("assumed_state")
            or state.attributes.get("restored")
        ):
            return None
        return state.last_reported

    def _legacy_recovery_evidence(
        self, key: str, binding: tuple[str, str | None]
    ) -> tuple[tuple[str | None, str | None], datetime, datetime] | None:
        entity, _ = binding
        request = self._supply_actor_requests.get(entity)
        if request is not None:
            if request.desired or request.state != "confirmed":
                return None
            issued = request.requested_at
        else:
            recorded = self._legacy_native_off.get(key)
            if recorded is None:
                return None
            if recorded[0] != binding:
                self._legacy_native_off.pop(key, None)
                return None
            issued = recorded[1]
        if self._legacy_off_overridden(entity, issued):
            return None
        witnessed = self._legacy_off_report(entity)
        if witnessed is None or witnessed < issued:
            return None
        evidence = binding, issued, witnessed
        if self._legacy_recovery_attempted.get(key) == evidence:
            return None
        return evidence

    def _legacy_protection_targets(
        self, config: SystemConfig
    ) -> dict[str, tuple[str, str | None]]:
        targets = {}
        for key in ("dc24", "dc48"):
            entity, dcdc = binding = self._source_binding(key)
            if (
                entity is not None
                and self._legacy_protection_allowed(config, key, binding)
                and self._legacy_recovery_evidence(key, (entity, dcdc)) is not None
            ):
                targets[key] = entity, dcdc
        return targets

    def _wake_legacy_protection(self, config: SystemConfig | None = None) -> None:
        if (
            not self._control_ready
            or self._actuation_shutdown
            or self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            or not (
                self.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
                or self.raw_config.get(CONF_SUPPORT_DC48_SWITCH)
            )
        ):
            return
        if self._legacy_protection_targets(config or self.build_system_config()):
            self._start_planning_protection(recheck=True)

    @callback
    def _legacy_switch_finished(self, task: asyncio.Task) -> None:
        if not task.cancelled():
            self._wake_legacy_protection()

    async def _restore_needed_legacy_sources(self, config: SystemConfig) -> None:
        targets = self._legacy_protection_targets(config)
        if not targets:
            return
        async with self._switch_lock:
            for key, binding in targets.items():
                await self._restore_legacy_protection(key, binding)

    async def _restore_legacy_protection(
        self, key: str, binding: tuple[str, str | None], *, interrupted: bool = False
    ) -> None:
        entity, dcdc = binding
        evidence = self._legacy_recovery_evidence(key, binding)
        if evidence is None:
            return

        def permitted() -> bool:
            return not self._legacy_off_overridden(
                entity, evidence[1]
            ) and self._legacy_protection_allowed(
                self.build_system_config(), key, binding, interrupted=interrupted
            )

        if not permitted():
            return
        self._legacy_recovery_attempted[key] = evidence
        sent_at = dt_util.now()
        request = self._supply_actor_requests.get(entity)
        transfer = request.legacy_dc24_transfer if request else None

        def may_remove() -> bool:
            return transfer == self._legacy_dc24_transfer() and permitted()

        if key == "dc24" and dcdc is not None and transfer and may_remove():
            restored = await self._sequence_dc24(
                True,
                entity,
                may_start=permitted,
                may_remove=may_remove,
                expected_bindings=binding,
            )
        else:
            restored = await self._switch_entity(
                entity, True, actor_owner=SUPPLY_OWNER, may_dispatch=permitted
            )
        if not restored or not self._legacy_source_owned(key, binding):
            return
        if request is not None and self._supply_actor_requests.get(entity) is request:
            # A restored rail OFF can outlast removal of the converter.
            # The direct ON path no longer replaces it in the rail ledger.
            self._supply_actor_requests.pop(entity, None)
        self._legacy_native_off.pop(key, None)
        self._last_support_cmd[key] = (True, sent_at)
        self._last_support_switch = dt_util.now()
        running = self._entity_tristate(entity) is True
        self._support_state[key] = running
        self._support_pending_confirm[key] = not running
        self._support_pending_off[key] = False
        self._save_persistent_state()
        self.async_update_listeners()

    def _legacy_support_permitted(
        self,
        key: str,
        activate: bool,
        coordinate: SocCoordinateSnapshot | None,
        pv_plan: tuple[SystemConfig, PlanInputs] | None,
    ) -> bool:
        """Economic source changes require their captured coordinate authority.

        Turning on necessary protection/a dead rail remains independent of an
        economic SOC budget. Removal during reconciliation has no such proof.
        Manual source ownership is checked separately at every mutation.
        """
        if not activate:
            soc = self._legacy_live_soc()
            if soc is None:
                return False
            if self._legacy_physical_need(self.build_system_config(), soc, key):
                return False
        if self.voltage_gate.coordinate_permission_valid(coordinate) and (
            pv_plan is None
            or (
                not self.authority_revoked(pv_plan[1])
                and self.pv_plan_evidence_valid(*pv_plan)
                and (
                    (record := self._last_planner_recording) is None
                    or dt_util.utcnow() < source_plan_expiry(record[1], record[2])
                )
            )
        ):
            return True
        if not activate:
            return False
        soc = self._get_soc(dt_util.now())
        config = self.build_system_config()
        threshold = (
            config.control.support_dc24_activate_soc
            if key == "dc24"
            else config.control.support_dc48_activate_soc
        )
        if soc is None or soc <= threshold:
            return True
        if key == "dc24":
            dcdc = self.raw_config.get(CONF_DCDC_SWITCH)
            return bool(dcdc and self._entity_tristate(dcdc) is not True)
        voltage = self.voltage_gate.voltage()
        return voltage is not None and voltage <= config.support.psu48_on_voltage_v

    def _execute_support_switching(
        self,
        desired: dict[str, bool],
        *,
        pv_plan: tuple[SystemConfig, PlanInputs] | None = None,
    ) -> Coroutine[Any, Any, None]:
        """Freeze legacy authority before scheduling, just like coordinated supply."""
        return self._async_execute_support_switching(
            dict(desired),
            self.voltage_gate.published_coordinate,
            pv_plan,
            bindings={key: self._source_binding(key) for key in desired},
        )

    def _source_binding(self, key: str) -> tuple[str | None, str | None]:
        entity, dcdc = self.support_handover_binding(key)
        return entity, dcdc

    def _legacy_source_owned(
        self, key: str, expected: tuple[str | None, str | None]
    ) -> bool:
        return (
            not self._support_manual[key]
            and not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            and self._source_binding(key) == expected
        )

    async def _dispatch_legacy_parallel_psu(
        self,
        key: str,
        binding: tuple[str, str | None],
        activate: bool,
        permitted: Callable[[], bool],
    ) -> bool:
        if not permitted():
            return False
        pending = self._legacy_native_off.get(key)
        if pending is not None and pending[0] == binding:
            report = self._legacy_off_report(binding[0])
            if report is None or report < pending[1]:
                return False
        if key == "dc24" and not activate:
            if not self._switch_entity_owned(binding[0], activate, SUPPLY_OWNER):
                return False
            # This direct path has no asynchronous booking before its service.
            self._book_legacy_support_switch(key, activate, dt_util.now())
        dispatched_at = dt_util.utcnow()
        switched = await self._switch_entity(
            binding[0], activate, actor_owner=SUPPLY_OWNER, may_dispatch=permitted
        )
        if switched and self._legacy_source_owned(key, binding):
            if activate:
                self._legacy_native_off.pop(key, None)
            else:
                self._legacy_native_off[key] = binding, dispatched_at
        return switched

    async def _cancel_legacy_transfer(
        self,
        binding: tuple[str, str],
        transfer: tuple[str, str | None, str | None],
        started: datetime,
    ) -> None:
        psu, dcdc = binding

        def permitted() -> bool:
            request = self._supply_actor_requests.get(psu)
            return (
                (request is None or request.desired)
                and self._entity_tristate(psu) is True
                and transfer == self._legacy_dc24_transfer()
                and not self._legacy_off_overridden(psu, started)
                and self._legacy_protection_allowed(
                    self.build_system_config(), "dc24", binding, interrupted=True
                )
            )

        # If PSU OFF was sent, restoration must wait for its qualified
        # confirmation. Only an incomplete transfer can use the live ON.
        if (
            self._entity_tristate(dcdc) is True
            and permitted()
            and await self._sequence_dc24(
                True,
                psu,
                may_start=permitted,
                may_remove=permitted,
                expected_bindings=binding,
            )
        ):
            self._support_state["dc24"] = True

    async def _async_execute_support_switching(
        self,
        desired: dict[str, bool],
        coordinate: SocCoordinateSnapshot | None,
        pv_plan: tuple[SystemConfig, PlanInputs] | None,
        *,
        bindings: dict[str, tuple[str | None, str | None]] | None = None,
    ) -> None:
        """Carry out the switching sequences with final live coordinate checks."""
        async with self._switch_lock:
            if bindings is None:
                bindings = {key: self._source_binding(key) for key in desired}
            dc24_binding, dc48_binding = bindings["dc24"], bindings["dc48"]
            dc48_entity, _ = dc48_binding

            def dc48_permitted() -> bool:
                return self._legacy_source_owned(
                    "dc48", dc48_binding
                ) and self._legacy_support_permitted(
                    "dc48", desired["dc48"], coordinate, pv_plan
                )

            if (
                dc48_entity
                and desired["dc48"] != self._support_state["dc48"]
                and dc48_permitted()
            ):
                was_on = self._entity_tristate(dc48_entity) is True
                switched = await self._dispatch_legacy_parallel_psu(
                    "dc48", (dc48_entity, None), desired["dc48"], dc48_permitted
                )
                if not dc48_permitted():
                    if switched and was_on and not desired["dc48"]:
                        await self._restore_legacy_protection(
                            "dc48", (dc48_entity, None), interrupted=True
                        )
                elif switched:
                    # A successful service call is no device confirmation; the
                    # idle re-sync corrects _support_state on the next cycle.
                    self._support_state["dc48"] = desired["dc48"]
                    _LOGGER.info(
                        "48 V support PSU switched %s (%s)",
                        "on" if desired["dc48"] else "off",
                        dc48_entity,
                    )
                    await self._note_support_switch_result(ok=True)
                else:
                    await self._note_support_switch_result(ok=False)

            dc24_entity, dcdc = dc24_binding

            def dc24_permitted() -> bool:
                return (
                    self._legacy_source_owned("dc24", dc24_binding)
                    and (
                        desired["dc24"]
                        or self._legacy_dc24_off_confirmable(dc24_binding)
                    )
                    and self._legacy_support_permitted(
                        "dc24", desired["dc24"], coordinate, pv_plan
                    )
                )

            if (
                dc24_entity
                and desired["dc24"] != self._support_state["dc24"]
                and dc24_permitted()
            ):
                was_on = self._entity_tristate(dc24_entity) is True
                dcdc_was_on = self._entity_tristate(dcdc) if dcdc else None
                transfer = self._legacy_dc24_transfer()
                started = dt_util.utcnow()

                # _sequence_dc24's False covers BOTH failure classes the F7/U5
                # escalation counts: a failed service call AND an unconfirmed
                # make-before-break switchover.
                switched = (
                    await self._sequence_dc24(
                        desired["dc24"],
                        dc24_entity,
                        may_start=dc24_permitted,
                        may_remove=dc24_permitted,
                        expected_bindings=dc24_binding,
                    )
                    if dcdc
                    else await self._dispatch_legacy_parallel_psu(
                        "dc24", (dc24_entity, dcdc), desired["dc24"], dc24_permitted
                    )
                )
                if not dc24_permitted():
                    if was_on and not desired["dc24"]:
                        await self._restore_legacy_protection(
                            "dc24", (dc24_entity, dcdc), interrupted=True
                        )
                        if dcdc and transfer and dcdc_was_on is False:
                            await self._cancel_legacy_transfer(
                                (dc24_entity, dcdc), transfer, started
                            )
                elif switched:
                    self._support_state["dc24"] = desired["dc24"]
                    _LOGGER.info(
                        "24 V rail now fed by %s",
                        "grid PSU" if desired["dc24"] else "DC/DC converter",
                    )
                    await self._note_support_switch_result(ok=True)
                else:
                    await self._note_support_switch_result(ok=False)

        # Persist the BM's own support state: after a restart it is the
        # evidence that an 'on' PSU is ours and not a manual override.
        self._save_persistent_state()
        # Reflect the new state in the entities without waiting for a replan.
        if self.data:
            self.data["support_dc24"] = self._support_state["dc24"]
            self.data["support_dc48"] = self._support_state["dc48"]
            self.async_update_listeners()

    async def _note_support_switch_result(self, ok: bool) -> None:
        """F7/U5: escalate PERSISTENT support-actuator failure to the operator.

        No retry counter or backoff lives here: the 5-min cycle re-derives
        desired != state and retries implicitly, so a transient hiccup heals
        itself. What needs surfacing is an actuator that KEEPS failing —
        after SUPPORT_SWITCH_FAIL_ALERT consecutive failures (a failed
        service call OR an unconfirmed make-before-break sequence) a repair
        issue is raised and pushed ONCE; the first success resets the streak
        and resolves the issue. Scope is the automatic support path
        (`_execute_support_switching`); the operator-driven manual mode and
        the R2 voltage controller have their own diagnostics and are
        deliberately not counted.
        """
        if ok:
            self._support_fail_count = 0
            if self._support_fail_alerted:
                self._support_fail_alerted = False
                ir.async_delete_issue(
                    self.hass, DOMAIN, f"support_switch_failed_{self.entry.entry_id}"
                )
                _LOGGER.info(
                    "Support switching succeeded again — failure issue resolved"
                )
            return
        self._support_fail_count += 1
        if (
            self._support_fail_count < SUPPORT_SWITCH_FAIL_ALERT
            or self._support_fail_alerted
        ):
            return
        self._support_fail_alerted = True
        _LOGGER.warning(
            "Support switching failed %d times in a row — raising a repair"
            " issue (the 5-min cycle keeps retrying automatically)",
            self._support_fail_count,
        )
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"support_switch_failed_{self.entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="support_switch_failed",
        )
        await self._push_notification(
            message(self.hass, "support_title"),
            message(self.hass, "support", count=self._support_fail_count),
        )

    # ------------------------------------------------------------------
    # Direct charging-path control per load (docs/LOAD_CONTROL.md §3)
    # ------------------------------------------------------------------

    def _entity_tristate(self, entity_id: str) -> bool | None:
        """on/off as bool; None while unavailable/unknown (not 'off')."""
        feedback = getattr(self, "rail_feedback", None)
        if feedback is not None and feedback.is_rail_actor(entity_id):
            pending = self._supply_actor_requests.get(entity_id)
            report = feedback.report(entity_id)
            if pending and pending.state != "confirmed" and feedback.binding(entity_id):
                if (
                    pending.state == "on_unmet"
                    and feedback.is_coordinated_knx_dcdc(entity_id)
                    and report is not None
                    and report[0] is False
                    and report[1] > pending.requested_at
                ):
                    return False
                return None
            return report[0] if report else None
        state = self.hass.states.get(entity_id)
        if state is None or state.state not in ("on", "off"):
            return None
        if (
            entity_id == getattr(self, "raw_config", {}).get(CONF_SUPPORT_DC48_SWITCH)
            and self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            and (
                state.attributes.get("assumed_state")
                or state.attributes.get("restored")
            )
        ):
            return None
        return state.state == "on"

    def _charging_is_active(self, data: Mapping[str, Any]) -> bool | None:
        """Charging is active iff the input plug is on AND (if configured)
        the charge-enable gate is on. A plug that is on for passthrough
        purposes with the gate off does NOT count as charging. Returns
        None while an involved entity is unavailable/unknown — a dropout
        must not read as 'charge over' (it would delete the learned power
        EMA mid-charge; same principle as the support-switch re-sync)."""
        input_entity = data.get(CONF_LOAD_CONTROL_SWITCH)
        if not input_entity:
            # Recommendation-only loads have no observed charging path.
            return None
        plug = self._entity_tristate(input_entity)
        if plug is not True:
            return plug  # False, or None while unavailable
        enable = data.get(CONF_LOAD_CHARGE_ENABLE)
        if not enable:
            return True
        return self._entity_tristate(enable)

    def _seamless_extension_ok(self, load_id: str, data) -> bool:
        """F-SEAMLESS-RUNS: may an expired run deadline be extended instead
        of force-switching OFF?

        Non-energy-limited loads: always — the deadline is pure quantum
        bookkeeping for them. Energy-limited loads: only while the G2
        stale-SOC guard CAN supervise the load RIGHT NOW — control switch
        configured AND the SOC and power-feedback entities currently
        READABLE (not merely configured: during a sensor outage G2 gathers
        no evidence, so an extension would reopen the unbounded-charge
        hole; review finding 2026-07-18) AND not stale-latched. Anything
        G2 cannot supervise keeps the F-RESIDUAL-TOPUP R7/R8 duty-cycle
        cap (recommendation-only energy-limited loads included), because
        for those the cap is the ONLY defence against a stale `remaining`
        stretching a small top-up into an unbounded charge."""
        if not data.get(CONF_LOAD_ENERGY_LIMITED):
            return True
        if not data.get(CONF_LOAD_CONTROL_SWITCH):
            return False
        if load_id in self._load_soc_stale:
            return False
        soc_entity = data.get(CONF_LOAD_SOC_ENTITY)
        power_entity = data.get(CONF_LOAD_POWER_ENTITY)
        if not soc_entity or not power_entity:
            return False
        now = dt_util.utcnow()
        for entity in (soc_entity, power_entity):
            source = self.hass.states.get(entity)
            if (
                source is None
                or not availability_reported(source)
                or not timedelta(0)
                <= now - source.last_reported
                <= timedelta(seconds=UPDATE_INTERVAL_SECONDS)
            ):
                return False
        soc = self._read_float(soc_entity)
        power = self._read_power_w(power_entity)
        return (
            soc is not None and 0.0 <= soc <= 100.0 and power is not None and power >= 0
        )

    def _maintain_recommendation_deadline(
        self, load_id, data, plan, now: datetime, slot_durations
    ) -> None:
        """Sub-hour cap for a recommendation-only load (no control switch;
        F-SUBHOUR R12, extended to energy-limited loads by F-RESIDUAL-TOPUP R9).
        BM cannot switch the load, so the deadline only governs the published
        `active` flag the operator's automation follows: it is anchored on the
        OFF->ON edge and held (even once past) so the sensor reads active from the
        run's start to `run_start + max(min_runtime, run)` and off for the rest. A
        later export window (plan cycles inactive->active) re-anchors.

        F-SEAMLESS-RUNS: when the plan is STILL active at the expired
        deadline and the load is extension-eligible, the window re-anchors
        IMMEDIATELY (without the min_runtime floor — it was already served)
        so the published `active` never dips at a quantum boundary — the
        operator's automation keeps the device running seamlessly.

        FIX-5 (fallback for extension-INELIGIBLE loads, i.e. energy-limited
        recommendation-only loads keeping the F-RESIDUAL-TOPUP R9 cap):
        while the plan stays CONTINUOUSLY active, the frozen deadline used
        to wedge the published `active` False from expiry until the whole
        block ended (hours). Once `now >= deadline + min_off` (min_off
        falls back to min_runtime) we RE-ANCHOR a fresh run window —
        mirroring a controlled load's force-off -> min_off dwell -> re-on
        cycle — so the sensor duty-cycles instead of staying wedged off."""
        active = bool(plan and plan.active_now)
        if not active:
            if load_id in self._load_run_deadline:
                self._load_run_deadline.pop(load_id, None)
                self._cancel_off_timer(load_id)
            return
        min_runtime = int(data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30))

        def _anchor(floor_min: int) -> None:
            off_min = max(
                floor_min, round(plan.active_run_hours(slot_durations) * 60.0)
            )
            off_at = instant(now) + timedelta(minutes=max(1, off_min))
            self._load_run_deadline[load_id] = off_at
            self._arm_off_timer(load_id, off_at)

        deadline = self._load_run_deadline.get(load_id)
        if deadline is None:
            _anchor(min_runtime)  # OFF->ON edge: freeze the first run window
            return
        if instant(now) >= instant(deadline) and self._seamless_extension_ok(
            load_id, data
        ):
            # F-SEAMLESS-RUNS: still booked at the boundary — re-anchor now,
            # no min_runtime floor (already served), `active` never dips.
            _anchor(1)
            return
        # Extension-ineligible fallback (FIX-5): re-anchor once the min_off
        # dwell (since the deadline) has elapsed.
        min_off = int(data.get(CONF_LOAD_MIN_OFF_MIN, min_runtime))
        if instant(now) >= instant(deadline) + timedelta(minutes=min_off):
            _anchor(min_runtime)

    def _guard_running_load_power(
        self, result: PlanResult, config: SystemConfig, now: datetime
    ) -> float:
        """Count actual held loads even when a new allocation rejects them.

        A rejected minimum-runtime continuation must not disappear from G4
        while the executor still holds the physical charging path ON. Planned
        starts retain their existing conservative power budget. Cascade-owned
        paths keep their own supply accounting and explicit calibration retains
        operator ownership.
        """
        managed = self.cascade_manager.managed_load_ids()
        total = 0.0
        for load_plan, load in zip(result.load_plans, config.loads, strict=True):
            entry = self.entry.subentries.get(load_plan.load_id)
            data = entry.data if entry else {}
            physical = False
            if load_plan.load_id not in managed and (
                load_plan.load_id != self._load_power_calibration_id
            ):
                if data.get(CONF_LOAD_CONTROL_SWITCH):
                    current = self._charging_is_active(data)
                    physical = (
                        self._load_charging_active.get(load_plan.load_id, False)
                        if current is None
                        else current
                    )
                elif data.get(CONF_LOAD_POWER_ENTITY):
                    physical = self._load_is_running(load_plan.load_id, data, now)
            if load_plan.active_now or physical:
                measured = (
                    self._read_power_w(data[CONF_LOAD_POWER_ENTITY])
                    if physical and data.get(CONF_LOAD_POWER_ENTITY)
                    else None
                )
                total += (
                    max(0.0, measured)
                    if measured is not None and measured > LOAD_RUNTIME_MIN_W
                    else self._load_learned_power_w.get(load_plan.load_id)
                    or load.nominal_power_w
                )
        return total

    def _update_floor_guard(
        self,
        soc: float,
        config: SystemConfig,
        pv_power_w: float = 0.0,
        running_load_power_w: float = 0.0,
        now: datetime | None = None,
    ) -> bool:
        """G4 floor guard (F-EXECUTOR-GUARDS, operator rule 2026-07-18):
        surplus loads must NEVER run grid-fed — "Wenn der Inverter aus ist
        oder der SOC 20 % erreicht, dürfen Zusatzlasten nicht mehr
        angesteuert werden."

        Trips when the battery SOC reaches the inverter-cutoff floor
        (`inverter_min_soc_percent`; the real inverter shuts down there, so
        any still-running load falls onto the grid — the 2026-07-18 06:21
        incident: 432 W dehumidifier grid-fed for ~10 min because only the
        min_runtime dwell timed the OFF). The SOC branch LATCHES: it releases
        only at `floor + hysteresis_percent`, so a SOC hovering at the floor
        cannot flap the loads, and it is UNCONDITIONAL (PV cannot rescue a
        cut-off inverter). A restart inside the release band starts latched
        (conservative).

        The inverter-recommendation-off branch is GATED on PV coverage to match
        the planner-G4 definition (F-STRICT-SURPLUS R2, `_slot_serviceable`):
        grid-fed = inverter off AND PV below the running surplus loads' power.
        A T*-driven inverter shutdown only routes the loads to the grid when PV
        cannot cover them; while PV >= the running loads' (learned) power the
        loads ran demonstrably PV-fed and must NOT be tripped off (live
        2026-07-24 flap window: PV 1391-1680 W vs a ~410 W dehumidifier, yet the
        old unconditional branch forced it off for ~67 min in the PV-richest
        morning). Must run AFTER `_apply_hysteresis` so the recommendation
        member is fresh for this cycle.
        """
        floor = config.control.inverter_min_soc_percent
        hyst = max(0.0, config.control.hysteresis_percent)
        prev = self._floor_guard_active
        if prev is None or prev:
            # Release threshold (and restart init): strictly ABOVE the floor
            # even at hysteresis 0 — otherwise trip (<= floor) and release
            # (< floor + 0) would overlap at exactly the floor SOC (a
            # persistent state: the inverter cuts off there) and the guard
            # would flap every cycle, re-enabling loads at the floor.
            soc_low = soc <= floor or soc < floor + hyst
        else:
            soc_low = soc <= floor  # trip threshold
        # Planner-G4 parity: rec-off only grid-feeds the loads when PV cannot
        # cover them. Strict `<` (PV exactly equal counts as covered) mirrors
        # `_slot_serviceable`'s `pv_wh + _EPS < ac_wh`.
        coordinate_current = self.voltage_gate.coordinate_permission_valid(
            self.voltage_gate.published_coordinate
        )
        rec_off_grid_fed = (
            coordinate_current
            and not self._inverter_recommendation
            and pv_power_w < running_load_power_w
        )
        guard = soc_low or rec_off_grid_fed
        if guard and not prev:
            reason_key = "soc" if soc_low else "rec"
            reason_text = (
                f"SOC {soc:.1f} % at the {floor:.0f} % inverter floor"
                if soc_low
                else (
                    "inverter recommendation off and PV"
                    f" {pv_power_w:.0f} W below the {running_load_power_w:.0f} W"
                    " running surplus loads"
                )
            )
            # Part C rate limit: one WARNING per reason per 15 min; further trips
            # of the same reason log at DEBUG so a flapping guard cannot spam.
            stamp = now or dt_util.utcnow()
            last = self._floor_guard_warn_at.get(reason_key)
            level = (
                logging.WARNING
                if last is None or stamp - last >= timedelta(minutes=15)
                else logging.DEBUG
            )
            if level == logging.WARNING:
                self._floor_guard_warn_at[reason_key] = stamp
            _LOGGER.log(
                level,
                "Floor guard TRIPPED (%s): surplus loads are forced off and"
                " blocked until SOC recovers above %.1f %% with the inverter"
                " recommendation on (G4)",
                reason_text,
                floor + hyst,
            )
        elif prev and not guard:
            _LOGGER.info(
                "Floor guard released at SOC %.1f %% — surplus loads may run again",
                soc,
            )
        self._floor_guard_active = guard
        return guard

    def _effective_load_active(self, load_plan, now: datetime) -> bool:
        """Published `active` for the load binary sensor: the whole-slot
        `active_now` capped by the frozen sub-hour deadline (F-SUBHOUR) and
        forced off entirely while the G4 floor guard is active — the
        operator's own automations follow this flag, and they must stop
        with the executor (a grid-fed run is forbidden either way)."""
        sub = self.entry.subentries.get(load_plan.load_id)
        if (
            start_blocked(self)
            or not self.load_bm_enabled(load_plan.load_id)
            or (sub is not None and not load_sources_available(self, sub.data))
        ):
            return False
        deadline = self._load_run_deadline.get(load_plan.load_id)
        return bool(load_plan.active_now) and (
            deadline is None or instant(now) < instant(deadline)
        )

    def _flicker_continuation_ok(
        self, load_id: str, now: datetime, off_time: datetime, *, record: bool = True
    ) -> bool:
        """F8: may an OFF->ON within REC_FLICKER_CONTINUATION_MIN of a
        recommendation-driven stop waive min_off as a run continuation?

        True only within the window AND while the load has not exhausted its
        ping-pong budget: after REC_FLICKER_MAX_CONTINUATIONS waived
        continuations within REC_FLICKER_PINGPONG_WINDOW_MIN minutes, the
        normal min_off applies again, so a genuinely flapping plan can never
        short-cycle a compressor. Each distinct off episode (keyed by its
        timestamp) counts once, so a retried ON in the same episode — e.g. a
        failed actuation re-attempted next cycle — is not double-charged."""
        if elapsed(now, off_time) > timedelta(minutes=REC_FLICKER_CONTINUATION_MIN):
            return False
        recent = [
            t
            for t in self._load_flicker_hist.get(load_id, [])
            if elapsed(now, t) < timedelta(minutes=REC_FLICKER_PINGPONG_WINDOW_MIN)
        ]
        if off_time in recent:
            # Same off episode retried within the window: already granted.
            if record:
                self._load_flicker_hist[load_id] = recent
            return True
        if len(recent) >= REC_FLICKER_MAX_CONTINUATIONS:
            # Ping-pong budget spent: fall back to the normal min_off.
            if record:
                self._load_flicker_hist[load_id] = recent
            return False
        recent.append(off_time)
        if record:
            self._load_flicker_hist[load_id] = recent
        return True

    def _latched_hold_candidates(self) -> set[str]:
        """F11: the SWITCHABLE loads eligible for a latch hold this cycle — a
        power warning is latched AND the load has a control switch AND power
        feedback. This is exactly `_latch_hold_ok`'s structural pre-filter (it
        excludes the floor-guard/inverter/shadow-plan gates, which decide
        whether the hold may actually run). Used to (a) decide whether a shadow
        plan is even needed and (b) pick which loads' F5 saturated override to
        clear in it."""
        candidates: set[str] = set()
        for subentry_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_LOAD:
                continue
            data = subentry.data
            if (
                self._load_power_warning.get(subentry_id, False)
                and data.get(CONF_LOAD_CONTROL_SWITCH)
                and data.get(CONF_LOAD_POWER_ENTITY)
            ):
                candidates.add(subentry_id)
        return candidates

    async def _latch_shadow_active(
        self, config: SystemConfig, inputs, load_states
    ) -> dict[str, bool]:
        """F11: per latched-switchable load, whether the SHADOW plan activates
        its slot 0 right now — i.e. whether the normal planner WOULD run the
        load this instant if it were not latched.

        A load latched by F-L7 (full tank) is planned by F5 at its measured
        ~0 W (`saturated_power_w`), so the honest plan never books it and F10's
        opportunistic hold has no plan flag to lean on. Instead of a stricter-
        than-planning PV heuristic, replan with `saturated_power_w` cleared for
        exactly the latched switchable loads (every other state field
        unchanged) and read each one's slot-0 `active_now`. The hold then
        follows EXACTLY the planner's rules (floor, strict-surplus, pass-2
        lost-export coverage, dwell/quantum, ...).

        The shadow plan is NEVER published — sensors, attributes and forecasts
        keep coming from the honest `result`; it feeds `_latch_hold_ok` only.
        It is computed ONLY when a hold candidate exists (no permanent double
        plan). `plan` is a pure core function of (config, inputs) with no
        coordinator side effects (no learning/diagnostics/persistence writes),
        so the shadow run cannot leak into published state; the cleared states
        are fresh `replace` copies, and the untouched states are shared frozen
        objects the planner only reads.
        """
        candidates = self._latched_hold_candidates()
        if not candidates:
            return {}
        shadow_states = tuple(
            replace(state, saturated_power_w=None)
            if state.load_id in candidates
            else state
            for state in load_states
        )
        shadow_inputs = replace(inputs, load_states=shadow_states)
        shadow_result = await self._async_plan("load_shadow", config, shadow_inputs)
        return {
            lp.load_id: lp.active_now
            for lp in shadow_result.load_plans
            if lp.load_id in candidates
        }

    def _latch_hold_ok(
        self,
        subentry_id: str,
        data: Mapping[str, Any],
        pv_power_w: float,
        shadow_active: dict[str, bool],
    ) -> bool:
        """F10/F11: may a still-latched SWITCHABLE load be held ON right now?

        A load whose F-L7 warning is latched is planned by F5 at its measured
        ~0 W, so the plan never asks for it and the latch (which clears only
        while the load runs BM-commanded and back in band) can never release on
        its own. Instead of probing periodically the executor holds the load ON
        opportunistically — as long as the surplus gates hold it keeps running
        so an emptied tank is used the instant the power is there (operator wish
        2026-07-24: "the dehumidifier can ALWAYS run when the power would be
        there, not only every few hours"). No interval, no auto-stop: it runs
        until a gate drops or the latch releases (then the normal plan resumes
        seamlessly).

        F11 (2026-07-25): the hold fires EXACTLY when the normal planner would
        activate the load now, were it not latched — decided by the shadow plan
        (`_latch_shadow_active`: replan with the F5 saturated override cleared).
        This replaces F10's stricter "slot-0 PV >= load power" heuristic, which
        barred bookings the real planner makes anyway (e.g. an early-morning,
        battery-fed pass-2 run "covered by otherwise-lost export, latest
        feasible slot" at PV ~0 while the SOC stays above the floor). Gates:

        - a power warning is latched;
        - the load is switchable AND has power feedback (a latch implies
          feedback, but be explicit — the hold needs the in-band signal to
          eventually release the latch);
        - no floor guard (SOC above the inverter floor);
        - the inverter recommendation is on;
        - the shadow plan activates the load's slot 0 (the MAIN gate — all of
          the optimizer's own gates, incl. floor / strict-surplus / pass-2
          lost-export coverage, are thereby honoured implicitly);
        - over-power EXTRA protection: a latch can also mean the outlet draws
          MORE than configured (a foreign consumer). The shadow plan then
          replans at the too-small learned/nominal power and may book the load
          although its real draw would need grid import. So when the measured
          feedback clears the standby bar AND sits clearly above the planning
          power (>= LATCH_HOLD_OVERPOWER_FACTOR x), additionally require the
          slot-0 forecast PV to cover the real draw (`pv_power_w >= raw`) — the
          SOLE remaining role of `pv_power_w`, no longer the main gate.

        The min_off dwell is applied by the caller's ON path, so this method
        does not re-check it.
        """
        if not self._load_power_warning.get(subentry_id, False):
            return False
        if not data.get(CONF_LOAD_CONTROL_SWITCH) or not data.get(
            CONF_LOAD_POWER_ENTITY
        ):
            return False
        if self._floor_guard_active:
            return False
        if not self._inverter_recommendation:
            return False
        # Main gate: the normal planner would activate this load now (shadow
        # plan with the F5 override cleared), so the hold routes it exactly
        # where a legitimate surplus run would go — never grid-fed.
        if not shadow_active.get(subentry_id, False):
            return False
        # Over-power extra protection (foreign consumer): the shadow plan
        # replanned at the too-small learned/nominal power; if the real draw is
        # clearly above that, gate it on PV covering the real draw as well.
        planning_power = self._load_learned_power_w.get(subentry_id) or float(
            data.get(CONF_LOAD_POWER_W, 0.0)
        )
        raw = self._read_power_w(data[CONF_LOAD_POWER_ENTITY])
        if (
            raw is not None
            and raw >= self._load_standby_bar(data)
            and raw > planning_power * LATCH_HOLD_OVERPOWER_FACTOR
        ):
            return pv_power_w >= raw
        return True

    async def _apply_load_switching(
        self,
        result,
        now: datetime,
        slot_durations: tuple[float, ...] | None = None,
        pv_power_w: float = 0.0,
        shadow_active: dict[str, bool] | None = None,
        *,
        pv_plan: tuple[SystemConfig, PlanInputs] | None = None,
    ) -> None:
        """Evaluate controlled loads and start switching where needed.

        While the G4 floor guard is active (SOC at the inverter floor or
        inverter recommendation off, `_update_floor_guard`), every controlled
        load is forced OFF dwell-exempt and nothing switches ON — a surplus
        load must never run grid-fed (operator rule 2026-07-18). The D-A8
        stage-2 stale-data shed latch (`_stale_shed_active`) forces the same
        OFF semantics: without valid input data no load may (re-)start.

        F10/F11 latch opportunistic hold: a still-latched switchable load (F5
        plans it at ~0 W, so the plan never asks for it) is held ON for as long
        as the surplus gates hold. `shadow_active` is the F11 shadow plan's
        slot-0 `active_now` per latched switchable load (`_latch_shadow_active`);
        `_latch_hold_ok` fires the hold exactly when that plan would run the
        load now, plus the `pv_power_w` over-power guard. It runs until a gate
        drops (normal min_runtime-dwelled stop; G4 immediate) or the latch
        releases (the normal plan then resumes seamlessly).
        """
        if shadow_active is None:
            shadow_active = {}
        if self._load_switch_task is not None and not self._load_switch_task.done():
            return

        actions = load_decision.collect(
            self, result, now, slot_durations, pv_power_w, shadow_active, pv_plan
        )
        if actions:
            self._load_switch_task = self.entry.async_create_background_task(
                self.hass,
                self._execute_load_switching(actions, now),
                name="battery_manager_load_switching",
            )

    def _execute_load_switching(
        self,
        actions: Sequence[LoadAction | tuple[Any, ...]],
        now: datetime | None = None,
    ) -> Coroutine[Any, Any, None]:
        """Capture authority when queued, before the coroutine can be scheduled.

        A coroutine body may start only after OFF -> ON has already revoked its
        old intent. Immutable stamps survive fanout and every retry/rollback.
        """
        captured = []
        for action in actions:
            command = LoadAction.from_legacy(action)
            if not command.coordinate_captured:
                command = replace(
                    command,
                    soc_coordinate=getattr(
                        getattr(self, "voltage_gate", None),
                        "published_coordinate",
                        None,
                    ),
                    coordinate_captured=True,
                )
            if command.control_generation is None:
                command = replace(
                    command,
                    control_generation=self._load_control_generation.get(
                        command.load_id, 0
                    ),
                )
            captured.append(command)
        return execute_load_switching(self, captured, now)

    async def _execute_stale_load_shed(
        self, reason: str = "stale-data load shed"
    ) -> None:
        """Reconcile fail-safe OFFs until physical feedback confirms each path.

        The outage latch prevents starts; the pending set records unfinished
        work. Independent loads confirm concurrently so an unreachable device
        cannot delay another load's safety shutdown.
        """
        now = dt_util.now()
        managed = self.cascade_manager.managed_load_ids()
        actions = []
        for load_id, subentry in self.entry.subentries.items():
            data = subentry.data
            plug = data.get(CONF_LOAD_CONTROL_SWITCH)
            if (
                subentry.subentry_type != SUBENTRY_TYPE_LOAD
                or not plug
                or load_id in managed
                or load_id in self.grid_storage.owned
            ):
                continue
            if self._charging_is_active(
                data
            ) is False and not self._load_plug_owned.get(load_id, False):
                self._stale_shed_pending.discard(load_id)
                continue
            self._stale_shed_pending.add(load_id)
            actions.append(
                LoadAction(
                    load_id,
                    dict(data),
                    False,
                    self._entity_is_on(plug),
                    reason=reason,
                    protection_shed=True,
                    control_generation=self._load_control_generation.get(load_id, 0),
                )
            )
        self._save_persistent_state()
        # BM-SIG-029: a cascade lock must not delay an independent gate.
        # The actor dispatcher still enforces exclusive cascade ownership.
        await await_independent_stops(
            self.cascade_manager.async_safety_off_active(reason, now),
            *(self._shed_one_load(action, now) for action in actions),
        )

    async def _shed_one_load(self, action: LoadAction, now: datetime) -> None:
        load_id = action.load_id
        if load_id in self._shedding_loads:
            return
        self._shedding_loads.add(load_id)
        try:
            await self._execute_load_switching([action], now)
        finally:
            self._shedding_loads.discard(load_id)
            if self._charging_is_active(
                action.data
            ) is False and not self._load_plug_owned.get(load_id, False):
                self._stale_shed_pending.discard(load_id)
            self._save_persistent_state()

    # ------------------------------------------------------------------
    # F-FEEDIN early grid feed-in executor (docs/F-FEEDIN.md)
    # ------------------------------------------------------------------

    def _persistent_feedin_state(self) -> dict[str, Any]:
        return {
            "feedin_booking_generation": self._feedin_booking_generation,
            "feedin_switch_on": self._feedin_switch_on,
            "feedin_manual_until": (
                self._feedin_manual_until.isoformat()
                if self._feedin_manual_until is not None
                else None
            ),
            "feedin_last_written_w": self._feedin_last_written_w,
            "feedin_owned_entity": self._feedin_owned_entity,
            "feedin_stop": self._persistent_feedin_stop(),
        }

    async def _restore_feedin_state(self, data: dict[str, Any]) -> None:
        def generation(payload: dict[str, Any]) -> int:
            value = payload.get("feedin_booking_generation")
            return value if type(value) is int and value > 0 else 0

        try:
            journal = await self._feedin_booking_store.async_load()
        except UnsupportedStorageVersionError:
            _LOGGER.warning("Could not read the newer feed-in booking store")
            journal = None
        # The main runtime file supersedes a booked intent as soon as it
        # checkpoints the same generation, including after a settled zero.
        if isinstance(journal, dict) and generation(journal) > generation(data):
            data = journal
        self._feedin_booking_generation = generation(data)
        self._feedin_switch_on = bool(data.get("feedin_switch_on", True))
        manual_until = data.get("feedin_manual_until")
        if isinstance(manual_until, str):
            with contextlib.suppress(ValueError):
                self._feedin_manual_until = date.fromisoformat(manual_until)
        last_written = data.get("feedin_last_written_w")
        if isinstance(last_written, int | float):
            self._feedin_last_written_w = float(last_written)
        owned = data.get("feedin_owned_entity")
        if isinstance(owned, str) and owned:
            self._feedin_owned_entity = owned
        self._restore_feedin_stop(data.get("feedin_stop"))
        self._feedin_last_export = next(
            (
                write
                for write in reversed(self._feedin_export_history.values())
                if write.entity_id == self._feedin_owned_entity
                and write.context_id not in self._feedin_revoked_exports
            ),
            None,
        )

    def _feedin_entities(self) -> tuple[str, str] | None:
        """(setpoint, battery_power) entity ids when the feed-in wiring is
        configured — independent of the enable TOGGLE, so disabling the
        feature (or the runtime switch) can still write the one-shot 0 in
        auto mode (F-FEEDIN fail-safe)."""
        setpoint = self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY)
        battery = self.raw_config.get(CONF_FEEDIN_BATTERY_POWER_ENTITY)
        if setpoint and battery:
            return setpoint, battery
        return None

    def _feedin_read_power_w(self) -> float | None:
        """Current feed-in power at the setpoint entity in POSITIVE watts of
        export (the entity holds the negative-export convention; the sign
        flips at this boundary — see FEEDIN_SETPOINT_EXPORT_SIGN). None when
        the entity is missing/unavailable/non-numeric: no verdict possible."""
        entities = self._feedin_entities()
        if entities is None:
            return None
        return self._feedin_actual_power_w(self.hass.states.get(entities[0]))

    def _feedin_actual_power_w(self, state: State | None) -> float | None:
        if (
            state is None
            or state.attributes.get("assumed_state")
            or state.attributes.get("restored")
        ):
            return None
        factor = self._feedin_setpoint_factor(state)
        value = self._read_float(state.entity_id)
        if factor is None or value is None:
            return None
        watts = FEEDIN_SETPOINT_EXPORT_SIGN * value * factor
        return watts if math.isfinite(watts) else None

    @staticmethod
    def _feedin_setpoint_factor(state: State | None) -> float | None:
        if state is None:
            return None
        # Unitless legacy helpers historically carry signed watts.
        unit = state.attributes.get("unit_of_measurement")
        if unit in (None, "", "W"):
            return 1.0
        return 1000.0 if unit == "kW" else None

    def _feedin_import_protected(self, actual: float | None) -> bool:
        """A baseline opt-in needs a known non-import value before export."""
        return (
            actual is None or actual < 0.0
        ) and self.grid_charge.setpoint.baseline_w > 0.0

    def _feedin_matches_baseline(self, actual: float) -> bool:
        baseline = self.grid_charge.setpoint.baseline_w
        return baseline > 0.0 and math.isclose(
            -actual, baseline, rel_tol=0, abs_tol=1e-9
        )

    def _feedin_tick(self, now: datetime) -> float:
        """Integrate the applied setpoint into today's delivered feed-in energy
        and return the Wh delivered so far today (drives the upward-trim cap).

        Persisted since F-REALIZED-SURPLUS: `_update_realized_surplus` bridges
        the day value into the `realized` store block and startup restores it,
        so a restart keeps the day's total (the tick cursor re-arms at boot —
        the downtime gap itself is still never credited). Before that a
        restart re-integrated from 0, which merely WIDENED the upward cap by
        the forgotten amount — benign either way, since the day's total export
        is invariant (docs/F-FEEDIN.md)."""
        applied_w = self._feedin_last_written_w or 0.0
        if self._feedin_import_protected(applied_w):
            applied_w = 0.0
        today = now.date()
        state = self._feedin_delivered
        if state is not None and now.timestamp() <= state[2].timestamp():
            # CPU planning can finish with a capture from before a live tick,
            # including before midnight. Never reset or rewind that integral.
            return state[1]
        if state is None or state[0] != today:
            self._feedin_delivered = (today, 0.0, now)
            return 0.0
        day, wh, tick = state
        wh += applied_w * (now.timestamp() - tick.timestamp()) / 3600.0
        self._feedin_delivered = (day, wh, now)
        return wh

    def _update_feedin_mode(self, now: datetime) -> None:
        """Manual-override detection for the feed-in setpoint (F-FEEDIN R7;
        F-N2 pattern, _update_support_modes).

        A setpoint that differs from the value WE last wrote — outside the
        ~1-cycle grace after our own write — means the operator took over the
        external controller's input_number: the feature enters MANUAL mode
        until the next midnight (persisted) and keeps hands off, including the
        trim. On startup the actual value is ADOPTED as the baseline; if it
        differs from the persisted own value, that change happened while HA
        was down and counts as an override too — after a reboot "changed, but
        not by us" must stay distinguishable from "unchanged since our write".
        """
        if self.grid_charge.control.owns_import:
            return
        entities = self._feedin_entities()
        if entities is None:
            return
        entity_id = entities[0]
        if self.grid_charge.setpoint.manual_owns(entity_id):
            return  # The handoff can still be in progress at midnight.
        if entity_id in self._feedin_stops or self._feedin_entity_export_open(
            entity_id
        ):
            return  # Feedback provenance is handled before legacy value adoption.
        if self._feedin_write_pending or (
            self._feedin_task is not None and not self._feedin_task.done()
        ):
            return  # eager HA task startup can publish before task assignment
        actual = self._feedin_read_power_w()
        if actual is None:
            return  # unavailable/unknown: no verdict
        if feedin_actuation.revoke_on_unit_change(
            self, entity_id, self.hass.states.get(entity_id), actual
        ):
            return
        if self._feedin_matches_baseline(actual) and self._feedin_manual_until is None:
            # A matching idle target is deliberate. Keep its actual value
            # for later override detection and for grid-charge admission.
            self._feedin_adopted = True
            if self._feedin_last_written_w != actual:
                self._feedin_last_written_w = actual
                self._feedin_last_write_at = None
                self._save_persistent_state()
            return
        if not self._feedin_adopted:
            self._feedin_adopted = True
            last = self._feedin_last_written_w
            if last is None:
                # Never wrote (fresh setup): adopt silently as the baseline.
                self._feedin_last_written_w = actual
                self._save_persistent_state()
            elif abs(actual - last) > 1.0:
                # 1 W tolerance: input_number round-trips our rounded writes.
                self._feedin_last_written_w = actual
                self._feedin_enter_manual(
                    now, "changed while Home Assistant was offline"
                )
            return
        if self._feedin_manual_until is not None:
            if now.date() < self._feedin_manual_until:
                return  # manual mode: hands off
            # Midnight reset: re-ADOPT whatever the operator left as the new
            # baseline — judging it as a fresh override would re-enter manual
            # immediately and the feature could never resume.
            self._feedin_manual_until = None
            self._feedin_last_written_w = actual
            self._feedin_last_write_at = None
            self._save_persistent_state()
            _LOGGER.info(
                "Feed-in manual mode ended (midnight reset) — automatic control resumes"
            )
            return
        if self._feedin_last_written_w is None:
            self._feedin_last_written_w = actual
            self._save_persistent_state()
            return
        if abs(actual - self._feedin_last_written_w) <= 1.0:
            return
        if (
            self._feedin_last_write_at is not None
            and elapsed(now, self._feedin_last_write_at)
            < timedelta(seconds=FEEDIN_MANUAL_GRACE_S)
            and self._feedin_prev_written_w is not None
            and abs(actual - self._feedin_prev_written_w) <= 1.0
        ):
            # Propagation lag: the entity still shows the value we wrote BEFORE
            # the last write. Any OTHER value is an operator action — the grace
            # must not blanket-excuse every difference, because the trim
            # refreshes the write timestamp every few seconds and would then
            # mask an override for as long as it runs (review 2026-08-03).
            return
        self._feedin_enter_manual(now, f"setpoint externally set to {actual:.0f} W")

    def _feedin_enter_manual(self, now: datetime, reason: str) -> None:
        """Enter manual mode until the next midnight (F-FEEDIN R7): the stored
        date is EXCLUSIVE, so automatic control resumes at 00:00 tomorrow."""
        self._feedin_manual_until = now.date() + timedelta(days=1)
        self._feedin_manual_entity = self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY)
        self._save_persistent_state()
        _LOGGER.info(
            "Feed-in setpoint was changed externally (%s) — manual mode until"
            " midnight, automatic control paused (F-FEEDIN)",
            reason,
        )

    async def _feedin_release_orphan(self) -> None:
        """Continue the persisted stop or release a previously wired helper."""
        owned = self._feedin_owned_entity
        entities = self._feedin_entities()
        if owned is not None and (entities is None or owned != entities[0]):
            self._latch_feedin_stop(owned, "setpoint no longer wired")
        self._recover_feedin_startup_binding(dt_util.now())
        self._queue_feedin_stop()

    def _recover_feedin_startup_binding(self, now: datetime) -> bool:
        """Adopt the persisted helper before re-establishing automatic zero."""
        if not self._feedin_startup_recovery:
            return False
        entity_id = self._feedin_owned_entity
        if (
            entity_id is None
            or self._feedin_entities() is None
            or self._feedin_manual_owns(entity_id)
        ):
            self._feedin_startup_recovery = False
            return False
        self._update_feedin_mode(now)
        if not self._feedin_adopted:
            return True
        self._feedin_startup_recovery = False
        self._latch_feedin_stop(entity_id, "restore acknowledged export from prior run")
        self._queue_feedin_stop()
        return False

    def _feedin_manual_owns(self, entity_id: str) -> bool:
        if self.grid_charge.setpoint.manual_owns(entity_id):
            return True
        if (until := self._feedin_other_manual.get(entity_id)) is not None:
            return dt_util.now().date() < until
        return (
            self._feedin_manual_until is not None
            and dt_util.now().date() < self._feedin_manual_until
            and self._feedin_manual_entity in (None, entity_id)
        )

    def _latch_feedin_stop(self, entity_id: str, reason: str) -> None:
        """Book the stop before yielding, including while a write owns the lock."""
        if entity_id in self._feedin_stops or self._feedin_manual_owns(entity_id):
            return
        self._feedin_revoked_exports.update(
            (context_id, write)
            for context_id, write in self._feedin_export_history.items()
            if write.entity_id == entity_id
        )
        self._feedin_stops[entity_id] = _FeedInStop(
            entity_id,
            reason,
            needs_zero_report=self._feedin_entity_export_open(entity_id),
        )
        self._save_persistent_state()

    def _feedin_entity_export_open(self, entity_id: str) -> bool:
        return any(
            write.entity_id == entity_id
            and write.context_id != self._feedin_booked_context
            for write in self._feedin_open_exports.values()
        )

    def _pending_feedin_stops(self) -> tuple[_FeedInStop, ...]:
        return tuple(
            stop
            for stop in self._feedin_stops.values()
            if not self._feedin_manual_owns(stop.entity_id)
        )

    def _queue_feedin_stop(self) -> None:
        stops = self._pending_feedin_stops()
        if (
            not stops
            or self._actuation_shutdown
            or self._feedin_write_pending
            or (self._feedin_task is not None and not self._feedin_task.done())
        ):
            return
        self._feedin_task = self.entry.async_create_background_task(
            self.hass,
            self._execute_feedin(0.0, stops[0].reason),
            name="battery_manager_feedin_failsafe",
            eager_start=False,
        )

    async def _feedin_force_zero(self, reason: str) -> None:
        """Keep an automatic zero pending until the affected helper confirms."""
        self._request_feedin_stop(reason)

    def _request_feedin_stop(self, reason: str) -> None:
        if self.grid_charge.control.owns_import:
            return
        entities = self._feedin_entities()
        if entities is not None and not self._recover_feedin_startup_binding(
            dt_util.now()
        ):
            entity_id = entities[0]
            state = self.hass.states.get(entity_id)
            actual = self._feedin_actual_power_w(state)
            if (
                actual is None
                or (
                    abs(actual) > 0.5
                    and (
                        not self._feedin_import_protected(actual)
                        or self._feedin_owned_entity == entity_id
                    )
                )
                or self._feedin_open_exports
                or self._feedin_write_pending
                or (self._feedin_task is not None and not self._feedin_task.done())
            ):
                self._latch_feedin_stop(entity_id, reason)
        self._queue_feedin_stop()

    def _check_live_feedin_stop(self, soc: float | None) -> None:
        if self._withdraw_expired_feedin_permission():
            return
        if self._feedin_entities() is not None and (
            reason := self._feedin_protection_reason(soc)
        ):
            self._request_feedin_stop(reason)
        else:
            self._queue_feedin_stop()

    def _withdraw_expired_feedin_permission(self) -> bool:
        permission = self._feedin_permission
        reduction = self._feedin_reduction_deadline
        if reduction is not None and dt_util.utcnow() >= reduction[1]:
            # The open service may still report export after the edge.
            self._latch_feedin_stop(reduction[0], "export reduction expired")
            self._queue_feedin_stop()
            return True
        if permission is None or not self._feedin_plan_expired(permission[1]):
            return False
        self._request_feedin_stop("feed-in plan expired")
        return True

    async def _settle_feedin_stop(self) -> bool:
        """Called under the feed-in lock, after the older service returns."""
        tried: set[str] = set()
        import_helper = self.grid_charge.control.helper
        while stop := next(
            (
                stop
                for stop in self._pending_feedin_stops()
                if stop.entity_id not in tried
                and (
                    import_helper is None
                    or (
                        import_helper == stop.entity_id
                        and feedin_actuation.visible_revoked_export(
                            self, stop.entity_id
                        )
                    )
                )
            ),
            None,
        ):
            tried.add(stop.entity_id)
            await self._settle_feedin_helper(stop)
        return bool(tried)

    async def _settle_feedin_helper(self, stop: _FeedInStop) -> None:
        entity_id = stop.entity_id
        if self._feedin_manual_owns(entity_id):
            return
        state = self.hass.states.get(entity_id)
        actual = self._feedin_actual_power_w(state)
        if actual is None:
            return
        if state is not None and any(
            key is not None and key in self._feedin_open_exports
            for key in (state.context.id, state.context.parent_id)
        ):
            self._observe_feedin_feedback(entity_id, state)
        pending = self._feedin_entity_export_open(entity_id)
        if not self._feedin_import_protected(actual) and (
            abs(actual) > 0.5
            or (
                stop.needs_zero_report
                and (not pending or entity_id not in self._feedin_zero_contexts)
            )
        ):
            await self._write_feedin_setpoint(entity_id, 0.0, stop.reason)
        self._complete_feedin_stop(stop)

    def _complete_feedin_stop(self, stop: _FeedInStop) -> None:
        if (
            stop.needs_zero_report
            or self._feedin_manual_owns(stop.entity_id)
            or self._feedin_entity_export_open(stop.entity_id)
        ):
            return
        actual = self._feedin_actual_power_w(self.hass.states.get(stop.entity_id))
        protected = self._feedin_import_protected(actual)
        if actual is None or (abs(actual) > 0.5 and not protected):
            return
        was_owned = self._feedin_owned_entity == stop.entity_id
        if was_owned:
            self._feedin_owned_entity = None
        if stop.entity_id == self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY):
            self._feedin_last_written_w = actual if protected else 0.0
            self._feedin_permission = None
        elif was_owned:
            self._feedin_last_written_w = None
            self._feedin_adopted = False
        self._feedin_stops.pop(stop.entity_id, None)
        self._feedin_zero_contexts.pop(stop.entity_id, None)
        self._save_persistent_state()

    async def _apply_feedin(
        self,
        result,
        config: SystemConfig,
        soc: float,
        now: datetime,
        *,
        inputs: PlanInputs | None = None,
        trim: bool = True,
    ) -> None:
        await feedin_control.apply(
            self, result, config, soc, now, inputs=inputs, trim=trim
        )

    async def _execute_feedin(
        self,
        desired_w: float,
        reason: str,
        *,
        plan: tuple[SystemConfig, PlanInputs] | None = None,
        independent_limit_w: float | None = None,
        booked_entity: str | None = None,
        reducing_from: PlanInputs | None = None,
    ) -> None:
        await feedin_control.execute(
            self,
            feedin_control.FeedInOrder(
                desired_w,
                reason,
                plan,
                independent_limit_w,
                booked_entity,
                reducing_from,
            ),
        )

    def _feedin_protection_reason(self, soc: float | None) -> str | None:
        if self.grid_charge.retired or self.grid_charge.block_export:
            return "grid_charge"
        if not self.raw_config.get(CONF_FEEDIN_ENABLED):
            return "feature disabled"
        if not self._feedin_switch_on:
            return "runtime switch off"
        if self._floor_guard_active:
            return "G4 floor guard"
        if self._stale_shed_active:
            return "stale-data shed"
        if soc is None:
            return "SOC unavailable"
        if soc <= float(self.raw_config["inverter_min_soc_percent"]):
            return "G4 floor guard"
        floor = float(self.raw_config.get(CONF_FEEDIN_MIN_SOC, 30.0))
        if soc <= floor:
            return f"SOC {soc:.1f} % at/below the {floor:.0f} % feed-in floor"
        return None

    def _feedin_actuation_protection(
        self, plan: tuple[SystemConfig, PlanInputs] | None
    ) -> str | None:
        if plan is not None and self._feedin_plan_expired(plan[1]):
            return "feed-in plan expired"
        # Passes without captured inputs are also used by the deterministic
        # executor tests. The decision phase already checked their explicit SOC.
        soc = self._get_soc(dt_util.now()) if plan is not None else math.inf
        return self._feedin_protection_reason(soc)

    @staticmethod
    def _feedin_plan_expired(inputs: PlanInputs) -> bool:
        boundary = planning_boundary(inputs)
        return boundary is not None and dt_util.as_utc(dt_util.now()) >= boundary

    def _permitted_feedin_power(
        self,
        requested: float,
        plan: tuple[SystemConfig, PlanInputs] | None,
        independent_limit_w: float | None,
    ) -> float:
        return self._effective_feedin_permission(requested, plan, independent_limit_w)[
            0
        ]

    def _effective_feedin_permission(
        self,
        requested: float,
        plan: tuple[SystemConfig, PlanInputs] | None,
        independent_limit_w: float | None,
    ) -> tuple[float, feedin_control.FeedInPermission | None]:
        if requested <= 0.0 or plan is None:
            return requested, None
        permission = (*plan, independent_limit_w)
        if independent_limit_w is None:
            return (
                (requested, permission)
                if feedin_control.forecast_allows_feedin(self, *plan)
                else (0.0, None)
            )
        if not self.pv_plan_evidence_valid(*plan, today_only=True):
            return 0.0, None
        if self._authority.pending_reduction(plan[1]):
            # Only a reduction already covered by both plans can cross
            # ownership. Never let the retired plan start or raise export.
            record = self._last_planner_recording
            actual = self._feedin_read_power_w()
            if record is None or actual is None or requested > actual + 0.5:
                return 0.0, None
            config, inputs, result = record
            current = feedin_inputs(inputs, result)
            if (
                self._feedin_plan_expired(current)
                or not result.feedin_schedule_w
                or not feedin_control.forecast_allows_feedin(
                    self, config, current, today_only=result.feedin_current_day_proven
                )
            ):
                return 0.0, None
            limit = result.feedin_schedule_w[0]
            if limit > 0 and current.slots and current.slots[0].feedin_segments:
                limit = current.slots[0].feedin_segments[0][1]
            limit = min(limit, config.feedin.max_w, independent_limit_w)
            return min(requested, limit), (
                config,
                current,
                limit if result.feedin_current_day_proven else None,
            )
        if (
            requested > independent_limit_w
            and not feedin_control.forecast_allows_feedin(self, *plan)
        ):
            return independent_limit_w, permission
        return requested, permission

    def _enforce_feedin_pv_limit(self) -> None:
        """React to lost forecast or profile evidence during plan calculation."""
        permission = self._feedin_permission
        entities = self._feedin_entities()
        if (
            permission is None
            or entities is None
            or self._feedin_manual_owns(entities[0])
        ):
            return
        config, inputs, independent_limit = permission
        reason = (
            "Consumption profile evidence lost"
            if self.plan_evidence_lost(inputs, profile_only=True)
            else "PV forecast evidence lost"
        )
        if self._feedin_plan_expired(inputs):
            self._request_feedin_stop("feed-in plan expired")
            return
        actual = self._feedin_read_power_w()
        if actual is None:
            if not feedin_control.forecast_allows_feedin(self, config, inputs):
                self._request_feedin_stop(reason)
            return
        requested = max(
            (
                write.power_w
                for write in self._feedin_open_exports.values()
                if write.entity_id == entities[0]
            ),
            default=0.0,
        )
        busy = self._feedin_task is not None and not self._feedin_task.done()
        pending = self._feedin_task_order
        if busy and pending is not None and pending[0] is self._feedin_task:
            order = pending[1]
            if order.booked_entity == entities[0]:
                requested = max(requested, order.desired_w)
        exposed = max(actual, requested)
        if exposed <= 0.0:
            return
        permitted = self._permitted_feedin_power(
            exposed, (config, inputs), independent_limit
        )
        if permitted <= 0.0 or requested > permitted + 0.5:
            self._request_feedin_stop(reason)
        elif actual > permitted + 0.5:
            if busy:
                # The existing reduction owns the lock and still fits.
                if requested <= 0.0:
                    self._request_feedin_stop(reason)
            elif self._feedin_owned_entity == entities[0]:
                feedin_control.queue_order(
                    self,
                    feedin_control.FeedInOrder(
                        permitted,
                        reason,
                        (config, inputs),
                        independent_limit,
                        entities[0],
                        inputs,
                    ),
                )

    async def _write_feedin_setpoint(
        self,
        entity_id: str,
        desired_w: float,
        reason: str,
        *,
        positive_authorized: Callable[[], bool] | None = None,
    ) -> bool:
        return await feedin_actuation.write(
            self, entity_id, desired_w, reason, positive_authorized=positive_authorized
        )

    def _observe_feedin_feedback(
        self, entity_id: str, state: State | None, previous: State | None = None
    ) -> None:
        feedin_actuation.observe(self, entity_id, state, previous)

    def feedin_stop_diagnostic(self) -> dict[str, Any]:
        stops = [asdict(stop) for stop in self._feedin_stops.values()]
        return {
            "stop": stops[0] if stops else None,
            "stops": stops,
            "open_exports": [
                asdict(write) for write in self._feedin_open_exports.values()
            ],
            "manual_entity": self._feedin_manual_entity,
        }

    def _persistent_feedin_stop(self) -> dict[str, Any]:
        return {
            **self.feedin_stop_diagnostic(),
            "export_history": [
                asdict(write) for write in self._feedin_export_history.values()
            ],
            "revoked_exports": [
                asdict(write) for write in self._feedin_revoked_exports.values()
            ],
            "zero_history": sorted(self._feedin_zero_history),
            "other_manual": {
                entity: until.isoformat()
                for entity, until in self._feedin_other_manual.items()
            },
        }

    def _restore_feedin_stop(self, data: object) -> None:
        if not isinstance(data, dict):
            return
        manual = data.get("manual_entity")
        if isinstance(manual, str):
            self._feedin_manual_entity = manual
        if isinstance(other := data.get("other_manual"), dict):
            for entity_id, until in other.items():
                if isinstance(entity_id, str) and isinstance(until, str):
                    with contextlib.suppress(ValueError):
                        self._feedin_other_manual[entity_id] = date.fromisoformat(until)
        if isinstance(zeros := data.get("zero_history"), list):
            self._feedin_zero_history.update(
                key for key in zeros if isinstance(key, str)
            )
        for key, target in (
            ("open_exports", self._feedin_open_exports),
            ("export_history", self._feedin_export_history),
            ("revoked_exports", self._feedin_revoked_exports),
        ):
            writes = data.get(key)
            if not isinstance(writes, list):
                continue
            for write in writes:
                if not isinstance(write, dict):
                    continue
                entity_id = write.get("entity_id")
                power_w = write.get("power_w")
                context_id = write.get("context_id")
                # Legacy records omit the factor because their writer sent
                # the watt value directly as the helper's raw setpoint.
                factor = write.get("watts_per_unit", 1.0)
                if (
                    isinstance(entity_id, str)
                    and isinstance(power_w, int | float)
                    and isinstance(context_id, str)
                ):
                    target[context_id] = _FeedInWrite(
                        entity_id,
                        power_w,
                        context_id,
                        factor
                        if type(factor) in (float, int) and factor in (1, 1000)
                        else None,
                    )
        self._feedin_export_history.update(self._feedin_revoked_exports)
        self._feedin_export_history.update(self._feedin_open_exports)
        stops = data.get("stops", [data.get("stop")])
        if isinstance(stops, list):
            for stop in stops:
                if (
                    isinstance(stop, dict)
                    and isinstance(stop.get("entity_id"), str)
                    and isinstance(stop.get("reason"), str)
                ):
                    self._feedin_stops[stop["entity_id"]] = _FeedInStop(
                        stop["entity_id"],
                        stop["reason"],
                        stop.get("needs_zero_report") is True,
                    )
        for write in self._feedin_open_exports.values():
            self._feedin_revoked_exports[write.context_id] = write
            self._feedin_stops.setdefault(
                write.entity_id,
                _FeedInStop(write.entity_id, "unconfirmed export after restart", True),
            )
        owned = self._feedin_owned_entity
        last = self._feedin_last_written_w
        entities = self._feedin_entities()
        self._feedin_startup_recovery = (
            entities is not None
            and owned == entities[0]
            and owned not in self._feedin_stops
            and self._feedin_manual_until is None
            and last is not None
            and last > 0.5
            and any(
                write.entity_id == owned
                and abs(write.power_w - last) <= 0.5
                and write.context_id not in self._feedin_revoked_exports
                for write in self._feedin_export_history.values()
            )
        )

    # ------------------------------------------------------------------
    # Entity listeners
    # ------------------------------------------------------------------

    def _track_feedin_orphans(self) -> None:
        configured = self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY)
        entities = {write.entity_id for write in self._feedin_revoked_exports.values()}
        entities.update(self._feedin_stops)
        if self._feedin_owned_entity is not None:
            entities.add(self._feedin_owned_entity)
        if configured and not self.raw_config.get(CONF_FEEDIN_ENABLED):
            entities.add(configured)
        else:
            entities.discard(configured)
        if entities:
            self._feedin_orphan_listener = async_track_state_change_event(
                self.hass, entities, self._handle_feedin_orphan_feedback
            )

    @callback
    def _handle_feedin_orphan_feedback(self, event) -> None:
        if not self._actuation_shutdown:
            self._observe_feedin_feedback(
                event.data["entity_id"],
                event.data["new_state"],
                event.data.get("old_state"),
            )

    def _setup_entity_listeners(self) -> None:
        try:
            self._unsub_state_listener = async_track_state_change_event(
                self.hass, self._tracked_entities(), self._handle_entity_change
            )
            if not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
                manual_sources = {
                    observed
                    for key in ("dc24", "dc48")
                    if (actor := self._source_binding(key)[0]) is not None
                    for observed in (actor, self.rail_feedback.binding(actor))
                    if observed is not None and "@" not in observed
                }
                if manual_sources:
                    self._unsub_legacy_source_reports = async_track_state_report_event(
                        self.hass, manual_sources, self._legacy_source_reported
                    )
            self._listeners_setup = True
            self.voltage_gate.start_observing()
            self.rail_feedback.start()
            self.dc24_stability.start()
            self.live_ac.start()
        except Exception as err:
            _LOGGER.warning(
                "Failed to set up entity listeners: %s. Relying on polling.", err
            )

    def _record_legacy_manual_off(self, entity: str, reported: datetime) -> None:
        for key in ("dc24", "dc48"):
            actor, _ = self._source_binding(key)
            if actor is not None and entity in (
                actor,
                self.rail_feedback.binding(actor),
            ):
                previous = self._legacy_manual_off.get(actor)
                if previous is None or reported > previous:
                    self._legacy_manual_off[actor] = reported
                    self._save_persistent_state()

    @callback
    def _legacy_source_reported(self, event) -> None:
        if (
            self._listeners_setup
            and not self._actuation_shutdown
            and not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            and event.context.user_id
            and event.data["new_state"].state == "off"
        ):
            # An equal HA report keeps the previous State context.
            self._record_legacy_manual_off(
                event.data["entity_id"], event.data["last_reported"]
            )

    def _observe_load_availability(self, event) -> None:
        entity = event.data["entity_id"]
        changed = False
        for load_id, sub in self.entry.subentries.items():
            if sub.subentry_type != SUBENTRY_TYPE_LOAD or self.load_device_disabled(
                load_id
            ):
                continue
            data = sub.data
            witness = data.get(CONF_LOAD_AVAILABILITY_ENTITY)
            required_power = data.get(CONF_LOAD_REQUIRE_POWER_FEEDBACK) and data.get(
                CONF_LOAD_POWER_ENTITY
            )
            if entity not in (witness, required_power):
                continue
            if not load_sources_available(self, data):
                self._load_plan_active[load_id] = False
                published = (self.data or {}).get("load_plans", {}).get(load_id)
                if published and (
                    published.get("active") or published.get("available")
                ):
                    published.update(active=False, available=False)
                    changed = True
                queue_unavailable_load_stop(self, load_id, data)
            # A dual-purpose actor may skip the normal replanning path below.
            # Watt changes on a reachability-only meter need no economic plan.
            before = event.data.get("old_state")
            after = event.data.get("new_state")
            if entity == required_power or availability_reported(
                before
            ) != availability_reported(after):
                self._schedule_replan()
        if changed:
            self.async_update_listeners()

    def _startup_rail_unpowered(self) -> bool:
        return (
            not self._planning_ready
            and bool(self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY))
            and not self.support_handed_over("dc24")
            and self.dc24_stability.states() == (False, False)
        )

    @callback
    def _rail_feedback_updated(self, entity: str, changed: bool) -> None:
        if not self._control_ready or self._actuation_shutdown:
            return
        reconciled = reconcile_supply_feedback(self, entity)
        self.dc24_stability.observe()
        if reconciled or changed:
            self._wake_legacy_protection()
            if self._startup_rail_unpowered():
                self._start_planning_protection(recheck=True)
            self._schedule_replan()

    @callback
    def _handle_entity_change(self, event) -> None:
        if not self._listeners_setup or self._actuation_shutdown:
            return
        if event is not None:
            self.cascade_manager.observe_actor_feedback(event)
            if event.data["entity_id"] == self.raw_config.get(
                CONF_FEEDIN_SETPOINT_ENTITY
            ):
                self._observe_feedin_feedback(
                    event.data["entity_id"],
                    event.data["new_state"],
                    event.data.get("old_state"),
                )
        reconcile_feedback(self, event)
        if event is not None:
            self._observe_load_availability(event)
            entity = event.data["entity_id"]
            state = event.data["new_state"]
            if (
                state is not None
                and state.state == "off"
                and state.context.user_id
                and not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            ):
                self._record_legacy_manual_off(entity, state.last_reported)
            if not self._planning_ready and (
                entity == self.raw_config.get(CONF_RESERVE_GRID_ENTITY)
                or (
                    entity in (self.raw_config.get(key) for key in RAIL_FEEDBACK_KEYS)
                    and self._startup_rail_unpowered()
                )
            ):
                # Grid and source changes must reach the safety owner even
                # while the full refresh still waits for setup to finish.
                self._start_planning_protection(recheck=True)
            for actor_key in RAIL_FEEDBACK_KEYS:
                if (
                    actor := self.raw_config.get(actor_key)
                ) and self.rail_feedback.binding(actor) == entity:
                    self._rail_feedback_updated(actor, True)
            # Normal-load relay feedback only needs ownership/diagnostics.
            # Scheduling another runtime/planning pass for our own confirmed
            # writes adds no observation and races counter resets. Output
            # events still wake the independent cleanup path below.
            managed = self.cascade_manager.managed_load_ids()
            if any(
                load_id not in managed
                and sub.subentry_type == SUBENTRY_TYPE_LOAD
                and entity
                in (
                    sub.data.get(CONF_LOAD_CONTROL_SWITCH),
                    sub.data.get(CONF_LOAD_CHARGE_ENABLE),
                    sub.data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY),
                    sub.data.get(CONF_LOAD_INPUT_POWER_ENTITY),
                )
                for load_id, sub in self.entry.subentries.items()
            ):
                return
        own_source_feedback = (
            event is not None
            and event.data["entity_id"] in self._supply_actor_requests
            and reconcile_supply_feedback(self, event.data["entity_id"])
        )
        if event is not None and event.data["entity_id"] in (
            self.raw_config.get(CONF_SUPPORT_DC24_SWITCH),
            self.raw_config.get(CONF_SUPPORT_DC48_SWITCH),
            self.raw_config.get(CONF_RESERVE_GRID_ENTITY),
        ):
            self._wake_legacy_protection()
        soc_event = (
            event is not None
            and event.data["entity_id"] == self.raw_config[CONF_SOC_ENTITY]
        )
        if soc_event:
            # Record even brief SOC protection while an export awaits feedback.
            self._check_live_feedin_stop(self._get_soc(dt_util.now()))
        if (
            event is not None
            and self._feedin_permission is not None
            and event.data["entity_id"] in self._pv_forecast_bindings()
        ):
            self._enforce_feedin_pv_limit()
        if self._planning.phase is not None or soc_event:
            self._start_planning_protection(
                recheck=soc_event and not self._planning_ready
            )
        # Small power fluctuations drove two complete searches every ~28 s
        # (live CPU audit 2026-10-05). Keep trim/observation independent of
        # economic planning, including while a planner worker is running.
        if own_source_feedback or (
            event is not None
            and event.data["entity_id"]
            not in self._tracked_entities(planning_only=True)
        ):
            self._fast_trim_pending |= event.data["entity_id"] == self.raw_config.get(
                CONF_FEEDIN_BATTERY_POWER_ENTITY
            )
            if self._fast_update_task is None or self._fast_update_task.done():
                self._fast_update_task = self.entry.async_create_background_task(
                    self.hass,
                    self._debounced_fast_update(),
                    name="battery_manager_fast_update",
                )
            return
        self._schedule_replan()

    def _start_planning_protection(self, *, recheck: bool = False) -> None:
        if self._planning_protection_task and not self._planning_protection_task.done():
            # A startup safety edge must survive a pass that is still running.
            self._planning_protection_pending |= recheck
            return
        self._planning_protection_pending = True
        self._planning_protection_task = self.entry.async_create_background_task(
            self.hass,
            self._run_listener_protection(),
            name="battery_manager_planning_protection",
        )

    async def _run_listener_protection(self) -> None:
        while self._planning_protection_pending and not self._actuation_shutdown:
            self._planning_protection_pending = False
            await self._async_planning_protection()

    def _schedule_replan(self) -> None:
        if not self._planning_ready or self._actuation_shutdown:
            return
        self._debounce_due = True
        if self._debounce_task is not None and not self._debounce_task.done():
            # A window is already armed: absorb this event instead of
            # cancelling and restarting the sleep. Restarting starves the
            # debounce outright for any input that updates faster than
            # DEBOUNCE_SECONDS — the F-FEEDIN battery-power sensor publishes
            # every 1-2 s, so the refresh (and with it the event-driven trim
            # that must react in SECONDS) never ran between the 5-min polls
            # (review 2026-08-03). Absorbing keeps the coalescing but bounds
            # the latency at DEBOUNCE_SECONDS.
            return
        self._debounce_task = self.hass.async_create_task(self._debounced_update())

    async def _debounced_fast_update(self) -> None:
        from .fast_updates import async_fast_update

        await asyncio.sleep(DEBOUNCE_SECONDS)
        trim = self._fast_trim_pending
        self._fast_trim_pending = False
        await async_fast_update(self, trim=trim)

    async def _debounced_update(self) -> None:
        await asyncio.sleep(DEBOUNCE_SECONDS)
        if getattr(self, "_debounce_due", True):
            self._debounce_due = False
            await self.async_request_refresh()

    def _arm_plan_boundary(self, inputs: PlanInputs, result: PlanResult) -> None:
        """Protect exact authority expiry independently of a preparatory run."""
        if self._actuation_shutdown:
            return
        if self._plan_refresh_cancel is not None:
            self._plan_refresh_cancel()
            self._plan_refresh_cancel = None
        now = dt_util.utcnow()
        captured = dt_util.as_utc(inputs.now)
        boundary = planning_boundary(feedin_inputs(inputs, result))
        envelope = self.live_ac.envelope
        expires = envelope.expires if envelope is not None else None
        # Publication precedes several awaits in _actuate_plan. Until the
        # actuator accepts the replacement, the old export still owns its
        # earlier expiry. Keep both new deadlines for the callback, even
        # when the existing timer already points at the earliest boundary.
        self._published_plan_boundaries = tuple(
            at for at in (boundary, expires) if at is not None
        )
        reduction = self._feedin_reduction_deadline
        if reduction is not None and boundary is not None and boundary < reduction[1]:
            # A replacement may publish after the reduction's final dispatch
            # check, while the old relay command can still acknowledge export.
            self._feedin_reduction_deadline = reduction[0], boundary
        self._withdraw_expired_feedin_permission()
        exact = self._next_plan_boundary(now)
        self._arm_exact_plan_boundary(exact)

        soft = set()
        if self._reserve_inverter_limit_w is not None and envelope is None:
            soft.add(captured + timedelta(minutes=5))
        for load_plan in result.load_plans:
            for slot, hours in zip(inputs.slots, load_plan.run_hours, strict=False):
                if hours > 0:
                    soft.add(dt_util.as_utc(slot.start) + timedelta(hours=hours))
        for cascade in result.cascade_plans:
            for slot, flow in zip(inputs.slots, cascade.flows, strict=False):
                for segment in flow.segments:
                    start = dt_util.as_utc(slot.start)
                    soft.add(start + timedelta(hours=segment.start_offset_h))
                    soft.add(
                        start
                        + timedelta(hours=segment.start_offset_h + segment.run_hours)
                    )
        prefetch_at = None
        if expires is not None and exact != self._plan_prefetched_boundary:
            earliest = now + timedelta(seconds=PLANNING_LATE_RETRY_S)
            if boundary is None or expires < boundary:
                earliest = max(
                    earliest,
                    captured + timedelta(seconds=PLANNING_MIN_REPLAN_SPACING_S),
                )
            prefetch_at = max(
                expires - timedelta(seconds=self._planning.lead_seconds()), earliest
            )
            if prefetch_at < expires:
                soft.add(prefetch_at)
        due = min((at for at in soft if at > now), default=None)
        if due is None or (exact is not None and due >= exact):
            return

        @callback
        def refresh(_now: datetime) -> None:
            if self._plan_refresh_cancel is not cancel:
                return
            self._plan_refresh_cancel = None
            if self._actuation_shutdown:
                return
            if due == prefetch_at:
                self._plan_prefetched_boundary = exact
            self.hass.async_create_task(
                self.async_request_refresh(), "battery_manager_plan_refresh"
            )

        cancel = async_track_point_in_time(self.hass, refresh, due)
        self._plan_refresh_cancel = cancel

    def _next_plan_boundary(self, after: datetime) -> datetime | None:
        """Earliest remaining plan, live AC or currently authorized export edge."""
        boundaries = self._published_plan_boundaries
        permission = self._feedin_permission
        if permission is not None:
            expiry = planning_boundary(permission[1])
            if expiry is not None:
                boundaries = (*boundaries, expiry)
        if self._feedin_reduction_deadline is not None:
            boundaries = (*boundaries, self._feedin_reduction_deadline[1])
        return min((at for at in boundaries if at > after), default=None)

    def _arm_exact_plan_boundary(self, at: datetime | None) -> None:
        if self._plan_boundary_at == at:
            return
        if self._plan_boundary_cancel is not None:
            self._plan_boundary_cancel()
            self._plan_boundary_cancel = None
        self._covered_retry_timer = None
        self._plan_boundary_at = at
        if at is None:
            return

        @callback
        def refresh(_now: datetime) -> None:
            if self._plan_boundary_cancel is not cancel:
                return
            covered = self._covered_retry_timer is cancel
            self._covered_retry_timer = None
            self._plan_boundary_cancel = None
            self._plan_boundary_at = None
            if self._actuation_shutdown:
                return
            # Re-read ownership at expiry. A successful handover keeps the
            # new permission. A stalled handover must stop the old output
            # before a refresh can queue behind it.
            self._withdraw_expired_feedin_permission()
            self._arm_exact_plan_boundary(self._next_plan_boundary(at))

            def cleanup(task: asyncio.Task) -> None:
                self._expired_at.pop(task)
                self._covered_retry_boundaries.discard(task)
                self._plan_boundary_tasks.discard(task)

            # The HA refresh lock queues this behind an unfinished preflight.
            # Register the edge before scheduling can begin, even on cancellation.
            task = self.entry.async_create_background_task(
                self.hass,
                self.async_refresh(),
                name="battery_manager_plan_boundary",
                eager_start=False,
            )
            self._expired_at[task] = at
            if covered:
                self._covered_retry_boundaries.add(task)
            self._plan_boundary_tasks.add(task)
            task.add_done_callback(cleanup)

        cancel = async_track_point_in_time(self.hass, refresh, at)
        self._plan_boundary_cancel = cancel

    def _cancel_plan_timers(self) -> None:
        self._published_plan_boundaries = ()
        self._arm_exact_plan_boundary(None)
        if self._plan_refresh_cancel is not None:
            self._plan_refresh_cancel()
            self._plan_refresh_cancel = None

    def _load_not_before(
        self, load_id: str, data: dict, now: datetime
    ) -> datetime | None:
        """Project a confirmed OFF dwell; never turn an unknown actor into ON."""
        cascade_release = self.cascade_manager.load_not_before(load_id, now)
        if cascade_release is not None:
            return fixed_local_time(dt_util.as_local(cascade_release))
        off_info = self._load_last_off.get(load_id)
        if (
            off_info
            and off_info[1]
            and self._flicker_continuation_ok(load_id, now, off_info[0], record=False)
        ):
            return None
        last = self._last_load_switch.get(load_id)
        if (
            last is None
            or not data.get(CONF_LOAD_CONTROL_SWITCH)
            or self._charging_is_active(data) is True
        ):
            return None
        minimum = int(
            data.get(CONF_LOAD_MIN_OFF_MIN, data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30))
        )
        release = instant(last) + timedelta(minutes=minimum)
        return fixed_local_time(dt_util.as_local(release)) if release > now else None

    def _arm_off_timer(self, load_id: str, off_at: datetime) -> None:
        """Arm a one-shot timer to force a load OFF at its frozen run deadline.

        The 300 s poll is too coarse to stop a sub-hour run precisely, so a
        point-in-time timer requests a refresh at the deadline; the next
        `_apply_load_switching` pass then sees `now >= deadline` and switches the
        load off (F-SUBHOUR approach A, R8). Re-arming cancels any prior timer.
        """
        self._cancel_off_timer(load_id)
        if not self.load_bm_enabled(load_id):
            return

        @callback
        def _fire(_now: datetime) -> None:
            self._load_off_timer.pop(load_id, None)
            self.hass.async_create_task(
                self.async_request_refresh(), "battery_manager_subhour_off"
            )

        self._load_off_timer[load_id] = async_track_point_in_time(
            self.hass, _fire, off_at
        )

    def _cancel_off_timer(self, load_id: str) -> None:
        """Cancel a load's pending force-OFF timer, if any."""
        unsub = self._load_off_timer.pop(load_id, None)
        if unsub is not None:
            with contextlib.suppress(Exception):
                unsub()

    def actuation_stopped(self) -> bool:
        """Report whether shutdown interrupted entry setup."""
        return self._actuation_shutdown

    async def async_cancel_actuation_tasks(self) -> None:
        """Cancel and await any in-flight background actuation task.

        Called on unload BEFORE async_flush_final_state so that no detached
        switch/controller task can take the switch lock and mutate the persisted
        support-mode / caused-off state AFTER the flush has captured the payload
        (the flush awaits an executor write, yielding the loop; review #7).
        Cancelling mid-sequence is safe: a make-before-break leaves at worst both
        sources on (never sourceless) and the reload re-reads and heals.
        """
        self.operation_recorder.sample()
        self.operation_recorder.event("shutdown", {})
        self.appliances.stop()
        self.quality.stop()
        self.operation_recorder.stop()
        self._actuation_shutdown = True
        self.voltage_gate.stop_observing()
        self.rail_feedback.stop()
        self.dc24_stability.stop()
        self.live_ac.stop()
        self.source_phases.cancel_handover()
        self._cancel_plan_timers()
        await self.cascade_manager.async_shutdown()
        # F-SUBHOUR: drop any pending force-OFF timers before flush/unload so a
        # detached point-in-time callback cannot fire after teardown (R13).
        for load_id in list(self._load_off_timer):
            self._cancel_off_timer(load_id)
        tasks = [
            self.operation_recorder.restore_task,
            self.live_ac.task,
            self._initial_refresh_task,
            self._retry_plan_task,
            self._update_task,
            *self._plan_boundary_tasks,
            *self.source_phases.handover_tasks,
            self._planning_protection_task,
            self._fast_update_task,
            self._switch_task,
            self._dc48_ctrl_task,
            self._load_switch_task,
            *self._load_safety_tasks.values(),
            self._dcdc_restore_task,
            *self._shed_groups,
            self._feedin_task,
            self._load_power_calibration_task,
            *self._pause_tasks.values(),
        ]
        tasks = list(
            dict.fromkeys(task for task in tasks if task is not asyncio.current_task())
        )
        for task in tasks:
            if task is not None and not task.done():
                task.cancel()
        for task in tasks:
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

    def cleanup(self) -> None:
        """Release entity listeners and cancel pending debounce work."""
        self._cancel_plan_timers()
        for task in self._plan_boundary_tasks | self.source_phases.handover_tasks:
            task.cancel()
        self.source_phases.cancel_handover()
        self.appliances.stop()
        self.quality.stop()
        self.operation_recorder.stop()
        self.operation_recorder.storage.stop_scheduling()
        self.live_ac.stop()
        self.cascade_manager.cleanup()
        self.voltage_gate.stop_observing()
        self.rail_feedback.stop()
        self.dc24_stability.stop()
        self.learner.async_unschedule()
        if self._unsub_load_devices is not None:
            self._unsub_load_devices()
            self._unsub_load_devices = None
        if self._unsub_state_listener is not None:
            self._unsub_state_listener()
            self._unsub_state_listener = None
        if self._unsub_legacy_source_reports is not None:
            self._unsub_legacy_source_reports()
            self._unsub_legacy_source_reports = None
        if self._feedin_orphan_listener is not None:
            self._feedin_orphan_listener()
            self._feedin_orphan_listener = None
        self._listeners_setup = False
        if self._debounce_task:
            self._debounce_task.cancel()
            self._debounce_task = None
        if self._fast_update_task:
            self._fast_update_task.cancel()
            self._fast_update_task = None

    def get_last_hourly_details(self) -> list[dict[str, Any]]:
        if self.data and self.data.get("hourly_details"):
            return list(self.data["hourly_details"])
        return []
