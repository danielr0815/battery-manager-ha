"""Data update coordinator for the Battery Manager integration."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Coroutine, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, date, datetime, timedelta
from statistics import median
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import (
    Context,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import (
    HomeAssistantError,
    ServiceNotFound,
    UnsupportedStorageVersionError,
)
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_track_point_in_time,
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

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
    start_advice_block,
)
from .appliance_runtime import ApplianceRuntime, PlanningSignature
from .cascade_manager import CascadeManager
from .const import (
    ACTOR_CONFIRM_TIMEOUT_S,
    APPLIANCE_DETECTION_MAX_DROPOUT_MIN,
    APPLIANCE_RUNNING_STATES,
    CASCADE_OFF_CONFIRM_GRACE_S,
    CASCADE_SAFE_OFF_RECOVERY_S,
    CONF_APPLIANCE_DETECTION_ENTITY,
    CONF_APPLIANCE_ENERGY_ENTITY,
    CONF_APPLIANCE_OFF_THRESHOLD_W,
    CONF_APPLIANCE_OPPORTUNISTIC,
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
    CONF_CASCADE_ACTOR_TIMEOUT_S,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_DC24_SHARE_PERCENT,
    CONF_DCDC_EFFICIENCY,
    CONF_DCDC_MAX_CURRENT_A,
    CONF_DCDC_OUTPUT_VOLTAGE_V,
    CONF_DCDC_SWITCH,
    CONF_EXPORT_METER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_FEEDIN_DEADLINE_HOUR,
    CONF_FEEDIN_ENABLED,
    CONF_FEEDIN_MAX_W,
    CONF_FEEDIN_MIN_SOC,
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_GATE_SOC_PERCENT,
    CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC,
    CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC,
    CONF_HOUSE_SOC_STALE_EDGE_PERCENT,
    CONF_HOUSE_SOC_STALE_MID_PERCENT,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_AVAILABILITY_ENTITY,
    CONF_LOAD_BATTERY_TOLERANCE,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_DISCHARGE_FLOOR_SOC,
    CONF_LOAD_ENERGY_ENTITY,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_ETA_CHARGE,
    CONF_LOAD_ETA_DISCHARGE,
    CONF_LOAD_HANDOVER_TIMEOUT_S,
    CONF_LOAD_IN_HOUSE,
    CONF_LOAD_INPUT_POWER_ENTITY,
    CONF_LOAD_MAX_CHARGE_POWER_W,
    CONF_LOAD_MAX_OUTPUT_POWER_W,
    CONF_LOAD_MAX_PASSTHROUGH_POWER_W,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_OVERHEAD_W,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_POWER_WARNING_DWELL_MIN,
    CONF_LOAD_POWER_WARNING_PCT,
    CONF_LOAD_PRIORITY,
    CONF_LOAD_RECOVERY_SOC,
    CONF_LOAD_REQUIRE_POWER_FEEDBACK,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_TANK_FULL_RUNTIME_MIN,
    CONF_LOAD_TARGET_SOC,
    CONF_LOAD_WAKE_TIMEOUT_S,
    CONF_NATIVE48_BASE_W,
    CONF_PREDRAIN_PV_CONFIDENCE,
    CONF_PSU24_EFFICIENCY,
    CONF_PSU24_MAX_CURRENT_A,
    CONF_PSU24_OUTPUT_VOLTAGE_V,
    CONF_PSU48_CTRL_LOG_ONLY,
    CONF_PSU48_EFFICIENCY,
    CONF_PSU48_MAX_CURRENT_A,
    CONF_PSU48_OFF_VOLTAGE_V,
    CONF_PSU48_ON_VOLTAGE_V,
    CONF_PSU48_OUTPUT_VOLTAGE_V,
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_MODE,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_PV_WINDOW_END_HOUR,
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_RESERVE_UPPER_FACTOR,
    CONF_SOC_ENTITY,
    CONF_STRONG_PV_CUTOFF_W,
    CONF_SUPPORT_DC24_ACTIVATE_SOC,
    CONF_SUPPORT_DC24_RECOVERY_SOC,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_ACTIVATE_SOC,
    CONF_SUPPORT_DC48_POWER_W,
    CONF_SUPPORT_DC48_RECOVERY_SOC,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    CONF_UPPER_PV_RESERVE,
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
    FEEDIN_MANUAL_GRACE_S,
    FEEDIN_REANCHOR_DEADBAND_W,
    FEEDIN_REANCHOR_MIN_INTERVAL_S,
    FEEDIN_SETPOINT_EXPORT_SIGN,
    FEEDIN_STABLE_SPREAD_W,
    FEEDIN_STABLE_WINDOW_S,
    FEEDIN_TRIM_DEADBAND_W,
    FEEDIN_UPWARD_MIN_INTERVAL_S,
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
    PREDRAIN_PV_CONFIDENCE_DEFAULT,
    PV_CURVE_AC_ETA_MIN,
    PV_FORECAST_MODE_AUTO,
    PV_FORECAST_MODE_DAILY,
    PV_FORECAST_MODE_HOURLY,
    REALIZED_ENERGY_UNIT_FACTORS_WH,
    REALIZED_JUMP_MAX_FACTOR,
    REALIZED_JUMP_MAX_WH,
    REC_FLICKER_CONTINUATION_MIN,
    REC_FLICKER_MAX_CONTINUATIONS,
    REC_FLICKER_PINGPONG_WINDOW_MIN,
    STALE_LOAD_SHED_HOURS,
    STALE_LOAD_SOC_MIN,
    STANDBY_FRACTION,
    STARTUP_RETRY_ATTEMPTS,
    STARTUP_SOC_GRACE_S,
    STORAGE_VERSION,
    STRONG_PV_CUTOFF_W_DEFAULT,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
    SUPPORT_HANDOVER_STORE_KEY,
    SUPPORT_MODE_AUTO,
    SUPPORT_MODE_MANUAL,
    SUPPORT_SWITCH_FAIL_ALERT,
    TANK_LEARN_SAMPLES,
    TANK_WARN_LEAD_MIN,
    UPDATE_INTERVAL_SECONDS,
    UPPER_PV_RESERVE_DEFAULT,
)
from .consumption_projection import project_consumption, projected_grid
from .coordinated_supply import (
    capture_supply_request,
    execute_coordinated_support,
    protection_targets,
    reconcile_supply_feedback,
)
from .core import (
    DAY_TYPE_ABSENCE,
    Appliance,
    ApplianceRun,
    BatteryParams,
    CascadeMember,
    CascadeRuntimeState,
    ControlParams,
    ConverterParams,
    FeedInParams,
    LoadCascade,
    LoadProfile,
    PlanInputs,
    PlanResult,
    PVParams,
    SupportParams,
    SurplusLoad,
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
from .core.live_ac import LIVE_AC_PLAN_MAX_AGE_S
from .core.model import (
    ConsumptionUncertaintyInterval,
    ConsumptionUncertaintySnapshot,
    ReserveParams,
    SocCoordinateSnapshot,
    Trajectory,
)
from .core.optimize import elapsed_to_max
from .core.policy import DC_SOURCE_START_MARGIN_PERCENT
from .core.series import fixed_local_time
from .core.simulation_steps import switching_schedule
from .daily_pv import DailyPVCache, forecast_energy_wh
from .dc24_stability import Dc24Stability
from .execution import execution_attributes, load_execution
from .history_profile import ProfileLearner
from .live_ac import LiveACRuntime
from .load_actuation import (
    LOAD_RETRY_INTERVAL_S,
    ActorRequest,
    LoadAction,
    LoadOnEdge,
    bind_coordinate_request,
    cleanup_grid_stop,
    confirm_state,
    confirms_load_on,
    coordinate_request_current,
    coordinate_request_revoked,
    end_interrupted_load_run,
    execute_load_switching,
    input_diagnostics,
    input_off_allowed,
    reconcile_feedback,
    reject_foreign_load_on,
    remember_displaced_start,
    restore_confirmed_load_runs,
    restore_coordinate_cleanup,
    restore_load_booking,
    restore_load_on_edges,
)
from .load_safety import (
    POWER_MEASUREMENT_MAX_AGE_SECONDS,
    GridStopEvidence,
    availability_reported,
    grid_guard_diagnostic,
    load_sources_available,
    queue_unavailable_load_stop,
    record_grid_stop,
    start_blocked,
)
from .localization import message
from .market import price_entity, read_prices
from .net_discharge import grid_measurement_health
from .operation_recorder import OperationRecorder
from .plan_output import daily_surplus_breakdown
from .planning import (
    PLANNING_LATE_RETRY_S,
    PLANNING_MIN_REPLAN_SPACING_S,
    PLANNING_SOC_TOLERANCE_PERCENT,
    PlanningRunner,
    planning_boundary,
)
from .presence import PresenceController
from .rail_feedback import RAIL_FEEDBACK_KEYS, RAIL_REPORT_MAX_AGE, RailFeedback
from .reserve_runtime import (
    RESERVE_POLICY_VERSION,
    ReserveRuntime,
    joint_diagnostics,
    reserve_diagnostics,
)
from .runtime_persistence import persistent_payload
from .source_health import source_health
from .source_phases import SourcePhases
from .supply_forecast import published_supply_forecast, read_supply_evidence
from .voltage_gate import CoordinatePlanChanged, VoltageGateRuntime, requested_dc48

_LOGGER = logging.getLogger(__name__)


def _inverter_report_confirms(state: State | None, target: bool | float) -> bool:
    if (
        state is None
        or state.attributes.get("assumed_state")
        or state.attributes.get("restored")
    ):
        return False
    if isinstance(target, bool):
        return state.state == ("on" if target else "off")
    try:
        return abs(float(state.state) - target) < 0.1
    except ValueError:
        return False


@dataclass
class _FeedInWrite:
    entity_id: str
    power_w: float
    context_id: str


@dataclass
class _FeedInStop:
    entity_id: str
    reason: str
    needs_zero_report: bool = False


class _RuntimeStore(Store):
    """Coordinator runtime store whose migration can never crash the entry
    setup.

    HA's default ``_async_migrate_func`` raises NotImplementedError for any
    envelope mismatch, which ``Store.async_load`` only swallows for a
    same-major minor diff — so bumping STORAGE_VERSION without a migration
    would kill the whole entry setup on the first load after the update
    (same incident class as the LEARNED_STORE_MAJOR pin, see
    history_profile._LearnedProfileStore). Everything in this store is a
    cache or a re-derivable latch (SOC cache, plug ownership, learned power,
    runtime counters), so any combination we do not explicitly migrate is
    discarded with a warning instead of raising.
    """

    _pending_booking: tuple[str, Callable[[dict[str, Any]], bool]] | None = None
    _written_booking: str | None = None

    def __init__(
        self, hass: HomeAssistant, version: int, key: str, *, atomic_writes: bool
    ) -> None:
        super().__init__(hass, version, key, atomic_writes=atomic_writes)
        self._booking_lock = asyncio.Lock()

    async def async_book_feedin(
        self, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Require a successful Store write with this export before dispatch."""
        return await self._async_book(
            context_id,
            payload,
            lambda payload: any(
                write["context_id"] == context_id
                for write in payload.get("feedin_stop", {}).get("open_exports", ())
            ),
        )

    async def async_book_rail_off(
        self, entity_id: str, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Require the same actuator and exact OFF command in the write."""

        def contains_command(payload: dict[str, Any]) -> bool:
            command = payload.get("support_commands_pending", {}).get(entity_id, {})
            return (
                command.get("context_id") == context_id
                and command.get("on") is False
                and command.get("state") == "pending"
            )

        def pending_payload() -> dict[str, Any]:
            data = payload()
            data["support_commands_pending"][entity_id]["state"] = "pending"
            return data

        return await self._async_book(context_id, pending_payload, contains_command)

    async def async_cancel_rail_off(
        self, entity_id: str, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Verify that an undispatched OFF is absent from the durable state."""

        def omits_command(payload: dict[str, Any]) -> bool:
            command = payload.get("support_commands_pending", {}).get(entity_id, {})
            return command.get("context_id") != context_id

        return await self._async_book(context_id, payload, omits_command)

    async def async_book_knx_on_retry(
        self, entity_id: str, context_id: str, payload: Callable[[], dict[str, Any]]
    ) -> bool:
        """Persist the ambiguous older ON before another ON can be sent."""

        def contains_command(payload: dict[str, Any]) -> bool:
            command = payload.get("support_commands_pending", {}).get(entity_id, {})
            return (
                command.get("context_id") == context_id
                and command.get("on") is True
                and command.get("knx_on_retried") is True
            )

        return await self._async_book(context_id, payload, contains_command)

    async def _async_book(
        self,
        context_id: str,
        payload: Callable[[], dict[str, Any]],
        contains_command: Callable[[dict[str, Any]], bool],
    ) -> bool:
        async with self._booking_lock:
            self._pending_booking = (context_id, contains_command)
            self._written_booking = None
            try:
                # Another checked write may have updated the runtime while
                # this one waited for the booking lock.
                write = asyncio.create_task(self.async_save(payload()))
                try:
                    await asyncio.shield(write)
                except asyncio.CancelledError:
                    # The executor write may outlive its awaiter. Drain it
                    # before releasing the lock to a compensating write.
                    with contextlib.suppress(Exception):
                        await write
                    raise
                return self._written_booking == context_id
            finally:
                self._pending_booking = None

    async def _async_write_data(self, data: dict) -> None:
        booking = self._pending_booking
        if booking is not None and "data_func" in data:
            data["data"] = data.pop("data_func")()
        await super()._async_write_data(data)
        if booking is not None:
            context_id, contains_command = booking
            if contains_command(data["data"]):
                self._written_booking = context_id

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: Any
    ) -> Any:
        if old_major_version in (1, STORAGE_VERSION):
            # Same envelope major: minor diffs are compatible — the payload
            # is a flat dict whose keys are each restored defensively
            # (.get + isinstance checks) in async_load_persistent_state.
            return old_data
        _LOGGER.warning(
            "Discarding persisted runtime state: unsupported store envelope "
            "version %s.%s (expected major %s); the cached values are "
            "re-derived at runtime",
            old_major_version,
            old_minor_version,
            STORAGE_VERSION,
        )
        return None


def _profile_sources(predictions: Sequence[Mapping[str, Any]]) -> dict[datetime, str]:
    """The original local hour and offset survive splits and the autumn fold."""
    return {
        datetime.fromisoformat(item["start"]).replace(
            minute=0, second=0, microsecond=0
        ): "/".join(
            "L" if item[path]["source"] == "learned" else "S" for path in ("ac", "dc")
        )
        for item in predictions
    }


def _power_cap(voltage_v: Any, current_a: Any) -> float | None:
    """Rail-side power cap V_out x I_max; 0 A (or less) means uncapped."""
    current = float(current_a)
    if current <= 0:
        return None
    return float(voltage_v) * current


def _optional_positive(values: Any, key: str) -> float | None:
    """Translate an optional positive numeric config field into the core."""
    value = values.get(key)
    return float(value) if value not in (None, "") else None


def _gate_soc(percent: Any) -> float | None:
    """48 V PSU gate SOC; >= 100 % means always open (no gate)."""
    value = float(percent)
    return value if value < 100.0 else None


def _stored_wh(value: Any) -> float:
    """Defensive store restore for a Wh counter: numbers pass through,
    anything else (missing, None, corrupt) starts neutral at 0."""
    return (
        float(value)
        if isinstance(value, int | float) and math.isfinite(value) and value >= 0
        else 0.0
    )


# Each channel may independently provide its AC-side version of the curve.
_WH_PERIOD_ATTRS = (
    ("wh_period", "wh_period_ac"),
    ("wh_period_p10", "wh_period_ac_p10"),
    ("wh_period_p90", "wh_period_ac_p90"),
)


def ordered_load_subentries(entry: ConfigEntry) -> list[tuple[str, ConfigSubentry]]:
    """Load subentries in effective priority order (F-LOAD-PRIORITY R3).

    Single source of truth for load ordering: the planner core treats the
    ORDER of `SystemConfig.loads` as priority (docs/ALGORITHM.md D-A4), so this
    is where a stored per-load priority materialises. Sort key per load:
    `(stored priority if present else insertion position + 1, insertion
    position)` — an entry with NO stored priorities anywhere sorts exactly like
    the raw insertion order (the pre-v0.8.2 behaviour, regression anchor), and
    in a mixed legacy state stored values win positions with the insertion
    order breaking ties (R7).
    """
    loads = [
        (subentry_id, subentry)
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_TYPE_LOAD
    ]

    def sort_key(indexed: tuple[int, tuple[str, ConfigSubentry]]) -> tuple[int, int]:
        position, (_subentry_id, subentry) = indexed
        return (int(subentry.data.get(CONF_LOAD_PRIORITY, position + 1)), position)

    return [pair for _, pair in sorted(enumerate(loads), key=sort_key)]


class PvPlanningEvidenceLost(UpdateFailed):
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
        stored_config = {**entry.data, **entry.options}
        self.raw_config = {**DEFAULT_CONFIG, **stored_config}
        # Operator request 2026-09-26: forecast control starts immediately on
        # coordinated installations. Preserve an explicitly selected off/shadow.
        if CONF_RESERVE_MODE not in stored_config:
            self.raw_config[CONF_RESERVE_MODE] = (
                "active" if stored_config.get(CONF_INVERTER_LIMIT_ENTITY) else "off"
            )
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
        self._plan_refresh_cancel: Callable[[], None] | None = None
        self._plan_prefetched_boundary: datetime | None = None
        self._plan_boundary_tasks: set[asyncio.Task] = set()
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
        # Per-load "BM control active" switch (v0.7.17). Missing/True = BM plans
        # and actuates the load; False holds it UNAVAILABLE (planner drops it,
        # executor switches it off) without touching the control-switch config.
        self._load_bm_enabled: dict[str, bool] = {}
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
        # One-shot startup adoption flag: the first judgement pass adopts the
        # actual entity value (and flags manual when it drifted from the
        # persisted own value while HA was down).
        self._feedin_adopted = False
        self._feedin_startup_recovery = False
        self._feedin_task: asyncio.Task | None = None
        # Delivered-energy bookkeeping for the upward-trim cap: (day, Wh
        # delivered today, last tick). Restored from the persisted `realized`
        # block on startup (F-REALIZED-SURPLUS); the tick cursor re-arms at
        # boot so the downtime gap is never credited (see _feedin_tick).
        self._feedin_delivered: tuple[date, float, datetime] | None = None
        self._planned_feedin_delivered_wh = 0.0
        # Throttle anchor of the upward trim (one raise per 60 s, requirement
        # 10). In-memory — a restart merely delays the next raise.
        self._feedin_last_upward_at: datetime | None = None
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
        self._feedin_permission: (
            tuple[SystemConfig, PlanInputs, float | None] | None
        ) = None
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
        # (None until the first tick). The companions stay in-memory:
        # `_realized_last_ts` holds the reading timestamps (the jump filter's
        # elapsed-hours input — a restored reading must not inherit a
        # downtime gap as elapsed time, so it falls back to the absolute
        # cap), `_realized_relearn` marks counters whose next valid state is
        # a fresh baseline after an unavailable/unknown dropout (the outage
        # gap is never dumped as one delta), and `_realized_runtime_base` is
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
            "last_readings": {},
        }
        self._realized_last_ts: dict[str, datetime] = {}
        self._realized_relearn: set[str] = set()
        self._realized_runtime_base: dict[str, float] = {}
        self._realized_unit_warned: set[str] = set()

        # Learned consumption profiles (docs/CONSUMPTION_FORECAST.md)
        self.learner = ProfileLearner(hass, entry)
        self.presence = PresenceController(self)

        self._planning = PlanningRunner()
        self._update_lock = asyncio.Lock()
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
            # Cache entries are keyed by subentry AND carry the source entity
            # id so a reconfigured load never reuses another device's SOC.
            self._load_soc_cache = {
                k: v
                for k, v in data.get("load_soc", {}).items()
                if isinstance(v, dict) and "soc" in v
            }
            # Historical booleans carry no wiring identity and cannot safely
            # grant control over an input reconfigured while HA was offline.
            self._load_plug_owned_entities = {
                k: entity
                for k, entity in data.get("plug_owned_entities", {}).items()
                if k in self.entry.subentries
                and self.entry.subentries[k].data.get(CONF_LOAD_CONTROL_SWITCH)
                == entity
                and data.get("plug_owned", {}).get(k) is True
            }
            self._load_plug_owned = dict.fromkeys(self._load_plug_owned_entities, True)
            for load_id, stamp in data.get("load_input_on_since", {}).items():
                parsed = (
                    dt_util.parse_datetime(stamp) if isinstance(stamp, str) else None
                )
                if load_id in self._load_plug_owned_entities and parsed is not None:
                    self._load_input_on_since[load_id] = parsed
            # The switch dwell survives restarts: a wiped timestamp allowed
            # switching right after boot (co-factor of the 2026-07-05
            # night-charge incident). The live power-sample buffer is
            # deliberately NOT persisted — a stale window (last readings of a
            # finished charge) would otherwise serve as fresh measurement;
            # the LEARNED write-through value below carries across restarts.
            for k, v in data.get("last_load_switch", {}).items():
                ts = dt_util.parse_datetime(v) if isinstance(v, str) else None
                if ts is not None:
                    self._last_load_switch[k] = ts
            # F-SUBHOUR: restore the frozen run deadline so a restart mid-run
            # still force-offs at the planned time (the poll enforces it; a past
            # deadline offs on the first refresh) — never uncapped (R13).
            for k, v in data.get("load_run_deadline", {}).items():
                ts = dt_util.parse_datetime(v) if isinstance(v, str) else None
                if ts is not None:
                    self._load_run_deadline[k] = ts
            self._load_bm_enabled = {
                k: bool(v)
                for k, v in data.get("load_bm_enabled", {}).items()
                if (sub := self.entry.subentries.get(k)) is not None
                and sub.subentry_type == SUBENTRY_TYPE_LOAD
            }
            generations = data.get("load_control_generation")
            self._load_control_generation = (
                {
                    key: value
                    for key, value in generations.items()
                    if key in self.entry.subentries
                    and type(value) is int
                    and value >= 0
                }
                if isinstance(generations, dict)
                else {}
            )
            self._load_released_actors = {
                str(key): [actor for actor in actors if isinstance(actor, str)]
                for key, actors in data.get("load_released_actors", {}).items()
                if isinstance(actors, list)
                and (sub := self.entry.subentries.get(key)) is not None
                and sub.subentry_type == SUBENTRY_TYPE_LOAD
            }
            cascade_state = data.get("cascade_state")
            if isinstance(cascade_state, dict):
                self._cascade_state = {
                    str(k): dict(v)
                    for k, v in cascade_state.items()
                    if isinstance(v, dict)
                }
                # Wake indexes, deadlines and proof phases describe one live
                # process and are invalid after HA downtime.  The manager
                # releases a disabled chain or reclassifies an enabled chain's
                # confirmed live actor vector before execution resumes.
                self.cascade_manager.normalize_restored_state()
            self._load_runtime_seconds = {
                k: float(v) for k, v in data.get("load_runtime_seconds", {}).items()
            }
            # F-PLANNER-HONESTY R3: restore the learned planning power; entries
            # whose load subentry vanished are dropped (a re-created load must
            # not inherit another device's power).
            self._load_learned_power_w = {
                k: float(v)
                for k, v in data.get("load_learned_power", {}).items()
                if k in self.entry.subentries
            }
            restored_calibration = data.get("load_power_calibration_active")
            if isinstance(
                restored_calibration, str
            ) and self.power_calibration_supported(restored_calibration):
                self._load_power_calibration_restored = restored_calibration
            # F-L7 latched power warning: restore per-load, dropping entries
            # whose subentry vanished (a re-created load must not inherit a
            # stale warning). The dwell timer is intentionally NOT restored.
            self._load_power_warning = {
                k: bool(v)
                for k, v in data.get("load_power_warning", {}).items()
                if k in self.entry.subentries
            }
            # V6 (F-TANK): restore the learned tank samples and the pending
            # tank-full runtime capture, dropping entries whose subentry vanished
            # (a re-created load must not inherit another device's tank model).
            self._load_tank_samples = {
                k: [float(x) for x in v]
                for k, v in data.get("load_tank_samples", {}).items()
                if k in self.entry.subentries and isinstance(v, list)
            }
            self._load_tank_full_min = {
                k: float(v)
                for k, v in data.get("load_tank_full_min", {}).items()
                if k in self.entry.subentries
            }
            # F-EXECUTOR-GUARDS G2 + F4 (7-day live audit 2026-08-02): restore
            # latch AND evidence clock. The clock re-arms as now - elapsed_s,
            # so the reload/downtime gap itself is never credited as freeze
            # evidence (downtime is not evidence — the payload stores the
            # ACCUMULATED seconds, not the wall-clock start). Entries whose
            # load subentry vanished are dropped (a re-created load must not
            # inherit a stale latch); corrupt entries are skipped like every
            # other block here.
            restore_now = dt_util.utcnow()
            for k, v in data.get("load_soc_stale_guard", {}).items():
                if k not in self.entry.subentries or not isinstance(v, dict):
                    continue
                soc = v.get("soc")
                elapsed = v.get("elapsed_s")
                if not isinstance(soc, int | float) or not isinstance(
                    elapsed, int | float
                ):
                    continue
                self._load_soc_frozen[k] = (
                    float(soc),
                    restore_now - timedelta(seconds=max(0.0, float(elapsed))),
                )
                if v.get("latched"):
                    self._load_soc_stale[k] = float(soc)
            for k, v in data.get("load_freeze_guard", {}).items():
                if k not in self.entry.subentries or not isinstance(v, dict):
                    continue
                soc = v.get("soc")
                power = v.get("power")
                elapsed = v.get("elapsed_s")
                if (
                    not isinstance(soc, int | float)
                    or not isinstance(power, int | float)
                    or not isinstance(elapsed, int | float)
                ):
                    continue
                self._load_freeze_ref[k] = (
                    float(soc),
                    float(power),
                    restore_now - timedelta(seconds=max(0.0, float(elapsed))),
                    bool(v.get("rec_seen")),
                )
                if v.get("latched"):
                    self._load_freeze_stale.add(k)
            # The tick cursor (_load_run_since) is intentionally not restored —
            # see _persistent_payload; the first tick re-arms it so a restart gap
            # is never credited as runtime.
            # F-SUBHOUR H1: restore appliance run starts (a still-running
            # appliance keeps its real elapsed; a finished one is popped on the
            # next _get_appliance_runs when detection reads not-running).
            self._appliance_learning.restore(data.get("appliance_energy_samples", {}))
            self._appliance_learning.restore_programs(
                data.get("appliance_program_samples", {})
            )
            self._appliance_learning.restore_metadata(
                data.get("appliance_metadata", {}), now=dt_util.utcnow()
            )
            for k, v in data.get("appliance_started", {}).items():
                ts = dt_util.parse_datetime(v) if isinstance(v, str) else None
                if ts is not None:
                    self._appliance_started[k] = ts
                    self._appliance_started_restored.add(k)
            # Support-PSU manual override (F-N2) survives restarts, together
            # with the last known BM support state: after a restart, "PSU is
            # on but we never switched it on" must only read as manual when
            # the BM really did not have it on before. Flags of a PSU whose
            # switch was removed from the config are dropped — they could
            # never be cleared again and would poison the simulation.
            for key, conf_key in (
                ("dc24", CONF_SUPPORT_DC24_SWITCH),
                ("dc48", CONF_SUPPORT_DC48_SWITCH),
            ):
                if not self.raw_config.get(conf_key):
                    continue
                self._support_manual[key] = bool(
                    data.get("support_manual", {}).get(key, False)
                )
                self._support_state[key] = bool(
                    data.get("support_state", {}).get(key, False)
                )
            self._support_migration = dict(data.get("support_migration") or {})
            pending = data.get("support_commands_pending", {})
            coordinated = bool(self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY))
            for actor_key in (
                CONF_SUPPORT_DC24_SWITCH,
                CONF_SUPPORT_DC48_SWITCH,
                CONF_DCDC_SWITCH,
            ):
                entity = self.raw_config.get(actor_key)
                command = pending.get(entity)
                if (
                    entity
                    and (coordinated or self.rail_feedback.is_rail_actor(entity))
                    and command
                    and (requested := dt_util.parse_datetime(command["at"]))
                ):
                    restored_state = command.get("state")
                    retried = command.get("knx_on_retried") is True
                    if restored_state != "service_failed" and not (
                        command["on"] is True
                        and self.rail_feedback.is_coordinated_knx_dcdc(entity)
                        and (
                            restored_state == "on_unmet"
                            or (retried and restored_state == "confirmed")
                        )
                    ):
                        restored_state = "pending"
                    self._supply_actor_requests[entity] = ActorRequest(
                        command["on"],
                        requested,
                        restored_state,
                        context_id=command.get("context_id"),
                        knx_on_retried=retried,
                    )
            retry = data.get("unconfirmed_dcdc_off", {})
            if retry.get("entity") == self.raw_config.get(CONF_DCDC_SWITCH):
                self._unconfirmed_dcdc_off = set(retry.get("contexts", ()))
            self.source_phases.restore(data.get("source_phases"), dt_util.utcnow())
            self.dc24_stability.restore(data.get("dc24_stability"))
            if (
                self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
                and data.get("support_control_mode") != "coordinated"
            ):
                # Legacy 'manual' can mean an external automation toggled a
                # relay. Never reinterpret it as a new explicit grid request.
                self._support_migration = {
                    "legacy_manual_requests_cleared": dict(self._support_manual)
                }
                self._support_manual = {"dc24": False, "dc48": False}
                _LOGGER.info(
                    "Coordinated DC control enabled; legacy manual requests cleared"
                )
            elif self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY):
                if any(self._support_manual.values()):
                    self._support_migration["forced_on_requests_cleared"] = dict(
                        self._support_manual
                    )
                self._support_manual = {"dc24": False, "dc48": False}
            # R2 controller-caused-off flag survives the reload that a config
            # change (e.g. log_only) triggers — only meaningful while the 48 V
            # switch is configured and the path is in manual mode.
            if (
                self.raw_config.get(CONF_SUPPORT_DC48_SWITCH)
                and self._support_manual["dc48"]
            ):
                self._dc48_ctrl_caused_off = bool(
                    data.get("dc48_ctrl_caused_off", False)
                )
            # Pre-0.6.5 store: no ownership record exists. The first mode
            # pass adopts an already-on PSU instead of flipping it to
            # manual (the old version may have switched it on itself).
            self._support_adopt_once = "support_state" not in data
            # D-A8 stage 2: the data-loss clock and the shed latch survive
            # restarts — a reboot must not reset the 2 h budget (an outage
            # spanning a restart would else never escalate) and must not
            # re-fire an already-executed shed (the latch is "once per
            # episode", not "once per session"). The latch is only honoured
            # together with a valid timestamp (inconsistent store = re-derive
            # from scratch rather than blocking loads forever).
            stale_since = data.get("stale_since")
            self._data_stale_since = (
                dt_util.parse_datetime(stale_since)
                if isinstance(stale_since, str)
                else None
            )
            self._stale_shed_active = (
                bool(data.get("stale_shed_active", False))
                and self._data_stale_since is not None
            )
            self._stale_shed_pending = set(data.get("stale_shed_pending", []))
            for entity, request in data.get("load_actor_requests", {}).items():
                stamp = dt_util.parse_datetime(request.get("requested_at", ""))
                owner = request.get("owner")
                if isinstance(owner, str) and owner.startswith("load:"):
                    sub = self.entry.subentries.get(owner.removeprefix("load:"))
                    if (
                        sub is None
                        or sub.subentry_type != SUBENTRY_TYPE_LOAD
                        or entity not in (sub.data.get(key) for key in LOAD_ACTOR_KEYS)
                    ):
                        continue
                if stamp is not None:
                    restored = ActorRequest(
                        bool(request["desired"]),
                        stamp,
                        request.get("state", "pending"),
                        owner,
                        request.get("sent") is True,
                        context_id=request.get("context_id")
                        if isinstance(request.get("context_id"), str)
                        else None,
                    )
                    if "booking" not in request or restore_load_booking(
                        self, entity, restored, request["booking"]
                    ):
                        self._load_actor_requests[entity] = restored
            for load_id, enabled in self._load_bm_enabled.items():
                if not enabled:
                    self._release_load_control(load_id)
            restore_load_on_edges(self, data.get("load_on_edges"))
            restore_coordinate_cleanup(self, data.get("revoked_load_starts"))
            # F-FEEDIN: the runtime switch, the manual-mode deadline and our
            # last written setpoint survive restarts — after a reboot "setpoint
            # ≠ ours" must still be judgeable as an external override instead
            # of being silently adopted (F-N2 pattern). The in-flight grace
            # anchor and the delivered-Wh integral are deliberately volatile.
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
            # F-REALIZED-SURPLUS: the measured day counters, the monotone
            # true-export total and the last counter readings survive
            # restarts (decision 8); a missing/corrupt block starts neutral.
            # The companions (reading timestamps, re-learn flags, runtime
            # checkpoints) are deliberately volatile — see __init__.
            realized = data.get("realized")
            if isinstance(realized, dict):
                stored_date = realized.get("date")
                last_readings = realized.get("last_readings")
                self._realized = {
                    "date": stored_date if isinstance(stored_date, str) else None,
                    "lost_wh": _stored_wh(realized.get("lost_wh")),
                    "prevented_wh": _stored_wh(realized.get("prevented_wh")),
                    "feedin_wh": _stored_wh(realized.get("feedin_wh")),
                    "true_export_total_wh": _stored_wh(
                        realized.get("true_export_total_wh")
                    ),
                    "external_debt_wh": _stored_wh(realized.get("external_debt_wh")),
                    "last_readings": (
                        {
                            k: float(v)
                            for k, v in last_readings.items()
                            if isinstance(v, int | float)
                            and math.isfinite(v)
                            and v >= 0
                        }
                        if isinstance(last_readings, dict)
                        else {}
                    ),
                }
            # F-FEEDIN/F-REALIZED-SURPLUS: the delivered-Wh integral lives in
            # the persisted realized block now — restore it so a restart no
            # longer re-integrates from 0. The tick cursor re-arms at now:
            # the downtime gap is never credited (same rule as the runtime
            # tick cursor).
            restored_at = dt_util.now()
            if (
                self._realized["date"] == restored_at.date().isoformat()
                and self._realized["feedin_wh"] > 0.0
            ):
                self._feedin_delivered = (
                    restored_at.date(),
                    self._realized["feedin_wh"],
                    restored_at,
                )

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
        await self.operation_recorder.async_restore(legacy_history)
        if not self._actuation_shutdown:
            self.operation_recorder.start()

    def _persistent_payload(self) -> dict[str, Any]:
        return persistent_payload(self)

    def _save_persistent_state(self) -> None:
        self._runtime_save_pending = not self._control_ready
        if self._runtime_save_pending:
            return
        self.operation_recorder.schedule_storage()
        self._store.async_delay_save(self._persistent_payload, 10)

    async def async_flush_persistent_state(self) -> None:
        """Write the persistent state immediately, cancelling any pending
        delayed save. Called on unload so a config-entry reload (which does not
        fire EVENT_HOMEASSISTANT_FINAL_WRITE) cannot beat the 10 s delayed write
        and read back a stale support-mode / caused-off record (review round 3)."""
        if not self._control_ready:
            return
        await self.operation_recorder.async_flush()
        await self._store.async_save(self._persistent_payload())
        if self._actuation_shutdown:
            self.operation_recorder.storage.stop_scheduling()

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
                if (binding := cfg.get(key)) and binding.startswith("binary_sensor."):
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
        cfg = self.raw_config
        phase24, phase48 = self.source_phases.deadlines(dt_util.utcnow())
        loads = []
        appliances = []
        cascades = []
        # F-LOAD-PRIORITY R3: the planner core reads priority from the ORDER of
        # SystemConfig.loads, so the loads are built in effective priority order
        # (stored per-load priority, legacy fallback: insertion position).
        for subentry_id, subentry in ordered_load_subentries(self.entry):
            data = subentry.data
            loads.append(
                SurplusLoad(
                    load_id=subentry_id,
                    name=subentry.title,
                    nominal_power_w=float(data[CONF_LOAD_POWER_W]),
                    battery_tolerance=float(data.get(CONF_LOAD_BATTERY_TOLERANCE, 15.0))
                    / 100.0,
                    min_runtime_min=int(data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30)),
                    # Back-compat: an existing load without the key keeps its
                    # symmetric dwell (min_off == min_runtime), see F-SUBHOUR R14.
                    min_off_min=int(
                        data.get(
                            CONF_LOAD_MIN_OFF_MIN,
                            data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30),
                        )
                    ),
                    energy_limited=bool(data.get(CONF_LOAD_ENERGY_LIMITED, False)),
                    capacity_wh=float(data.get(CONF_LOAD_CAPACITY_WH, 0.0)),
                    target_soc_percent=float(data.get(CONF_LOAD_TARGET_SOC, 100.0)),
                    recovery_soc_percent=(
                        float(data[CONF_LOAD_RECOVERY_SOC])
                        if data.get(CONF_LOAD_ENERGY_LIMITED)
                        and data.get(CONF_LOAD_RECOVERY_SOC) is not None
                        else None
                    ),
                    eta_charge=float(data.get(CONF_LOAD_ETA_CHARGE, 1.0))
                    if data.get(CONF_LOAD_ENERGY_LIMITED)
                    else 1.0,
                    max_charge_power_w=(
                        float(data[CONF_LOAD_MAX_CHARGE_POWER_W])
                        if data.get(CONF_LOAD_ENERGY_LIMITED)
                        and data.get(CONF_LOAD_MAX_CHARGE_POWER_W) is not None
                        else None
                    ),
                    # F-GATE-TOPUP R1: a configured charge-enable gate means the
                    # G1 dwell-exempt target stop delivers exactly `rem`, so the
                    # planner may book the final sub-quantum top-up.
                    gate_stop_capable=bool(data.get(CONF_LOAD_CHARGE_ENABLE)),
                )
            )
        for subentry_id, subentry in self.entry.subentries.items():
            data = subentry.data
            if subentry.subentry_type == SUBENTRY_TYPE_APPLIANCE:
                appliances.append(
                    Appliance(
                        appliance_id=subentry_id,
                        name=subentry.title,
                        run_energy_wh=self._appliance_learning.energy(
                            subentry_id,
                            float(data[CONF_APPLIANCE_RUN_ENERGY_WH]),
                            self._appliance_program(subentry_id, data),
                        ),
                        run_duration_h=self._appliance_duration(
                            data, dt_util.utcnow(), subentry_id
                        ),
                        opportunistic_start=bool(
                            data.get(CONF_APPLIANCE_OPPORTUNISTIC, False)
                            and start_advice_block(self.hass, data, dt_util.utcnow())
                            is None
                        ),
                    )
                )

        load_subentries = self.entry.subentries
        for cascade_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            members: list[CascadeMember] = []
            for member_id in subentry.data.get(CONF_CASCADE_MEMBER_IDS, []):
                member_entry = load_subentries.get(member_id)
                if member_entry is None:
                    # Invalid references remain stored and fail closed in the
                    # executor.  Excluding them here keeps the pure core from
                    # accepting a topology it cannot model.
                    members = []
                    break
                values = member_entry.data

                members.append(
                    CascadeMember(
                        load_id=member_id,
                        discharge_floor_soc_percent=float(
                            values.get(CONF_LOAD_DISCHARGE_FLOOR_SOC, 20.0)
                        ),
                        recovery_soc_percent=float(
                            values.get(CONF_LOAD_RECOVERY_SOC, 50.0)
                        ),
                        eta_charge=float(values.get(CONF_LOAD_ETA_CHARGE, 1.0)),
                        eta_discharge=float(values.get(CONF_LOAD_ETA_DISCHARGE, 1.0)),
                        max_charge_power_w=_optional_positive(
                            values, CONF_LOAD_MAX_CHARGE_POWER_W
                        ),
                        max_output_power_w=_optional_positive(
                            values, CONF_LOAD_MAX_OUTPUT_POWER_W
                        ),
                        max_passthrough_power_w=_optional_positive(
                            values, CONF_LOAD_MAX_PASSTHROUGH_POWER_W
                        ),
                        output_overhead_w=float(
                            values.get(CONF_LOAD_OUTPUT_OVERHEAD_W, 0.0)
                        ),
                    )
                )
            terminal_id = subentry.data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
            if members and terminal_id in load_subentries:
                cascades.append(
                    LoadCascade(
                        cascade_id=cascade_id,
                        members=tuple(members),
                        terminal_load_id=terminal_id or "",
                        # Worst-case time until useful Aux power is proven:
                        # every member may consume its wake timeout, every
                        # required actor edge its confirmation timeout, and
                        # the source proof uses the configured handover bound.
                        # The pure Core reserves this before useful energy.
                        startup_transition_s=(
                            sum(
                                float(
                                    load_subentries[member.load_id].data.get(
                                        CONF_LOAD_WAKE_TIMEOUT_S, 60
                                    )
                                )
                                for member in members
                            )
                            + max(
                                float(
                                    load_subentries[member.load_id].data.get(
                                        CONF_LOAD_HANDOVER_TIMEOUT_S, 180
                                    )
                                )
                                for member in members
                            )
                            + (3 * len(members) + 3)
                            * (
                                float(
                                    subentry.data.get(
                                        CONF_CASCADE_ACTOR_TIMEOUT_S,
                                        ACTOR_CONFIRM_TIMEOUT_S,
                                    )
                                )
                                + CASCADE_SAFE_OFF_RECOVERY_S
                            )
                            # Up to N gates, N-1 skipped outputs and Root can
                            # need delayed OFF confirmation before Aux proof.
                            + 2 * len(members) * CASCADE_OFF_CONFIRM_GRACE_S
                        ),
                    )
                )

        support_configured = bool(
            cfg.get(CONF_SUPPORT_DC24_SWITCH)
            or cfg.get(CONF_SUPPORT_DC48_SWITCH)
            or cfg.get(CONF_INVERTER_LIMIT_ENTITY)
        )

        support_voltage = (
            self._read_float(cfg[CONF_BATTERY_VOLTAGE_ENTITY])
            if cfg.get(CONF_BATTERY_VOLTAGE_ENTITY)
            else None
        )
        if support_voltage is not None and not 40 <= support_voltage <= 60:
            support_voltage = None
        adaptive_voltage, voltage_until = self.voltage_gate.voltage_snapshot()
        coordinated = bool(cfg.get(CONF_INVERTER_LIMIT_ENTITY))
        manual24 = coordinated and self._support_manual["dc24"]
        manual48 = coordinated and self._support_manual["dc48"]
        reserve_active = cfg.get(CONF_RESERVE_MODE) == "active" and coordinated
        return SystemConfig(
            reserve=ReserveParams(
                enabled=reserve_active,
                upper_pv_factor=float(cfg.get(CONF_RESERVE_UPPER_FACTOR, 1.2)),
                # Operator 2026-10-06: leave roughly 15 SOC points available
                # when future DC needs do not require the full battery.
                soft_soc_ceiling_percent=85.0,
                dc_start_margin_percent=DC_SOURCE_START_MARGIN_PERCENT,
            ),
            battery=BatteryParams(
                capacity_wh=float(cfg["battery_capacity_wh"]),
                soc_min_percent=float(cfg["battery_min_soc_percent"]),
                soc_max_percent=float(cfg["battery_max_soc_percent"]),
                eta_charge=float(cfg["battery_charge_efficiency"]),
                eta_discharge=float(cfg["battery_discharge_efficiency"]),
            ),
            charger=ConverterParams(
                max_power_w=float(cfg["charger_max_power_w"]),
                eta=float(cfg["charger_efficiency"]),
                standby_power_w=float(cfg["charger_standby_power_w"]),
            ),
            inverter=ConverterParams(
                max_power_w=float(cfg["inverter_max_power_w"]),
                eta=float(cfg["inverter_efficiency"]),
                standby_power_w=float(cfg["inverter_standby_power_w"]),
            ),
            pv=PVParams(
                peak_power_w=float(cfg["pv_max_power_w"]),
                morning_start_hour=int(cfg["pv_morning_start_hour"]),
                morning_end_hour=int(cfg["pv_morning_end_hour"]),
                afternoon_end_hour=int(cfg["pv_afternoon_end_hour"]),
                morning_ratio=float(cfg["pv_morning_ratio"]),
            ),
            ac_profile=LoadProfile(
                base_w=float(cfg["ac_base_load_w"]),
                variable_w=float(cfg["ac_variable_load_w"]),
                variable_start_hour=int(cfg["ac_variable_start_hour"]),
                variable_end_hour=int(cfg["ac_variable_end_hour"]),
            ),
            dc_profile=LoadProfile(
                base_w=float(cfg["dc_base_load_w"]),
                variable_w=float(cfg["dc_variable_load_w"]),
                variable_start_hour=int(cfg["dc_variable_start_hour"]),
                variable_end_hour=int(cfg["dc_variable_end_hour"]),
            ),
            control=ControlParams(
                inverter_min_soc_percent=float(cfg["inverter_min_soc_percent"]),
                soc_buffer_percent=float(cfg["soc_buffer_percent"]),
                # Grid-support escalation thresholds (D-A9) as absolute SOC %,
                # independent of the planning buffer (D-C8). Neutral defaults
                # reproduce the historical hard-coded thresholds.
                support_dc24_activate_soc=float(cfg[CONF_SUPPORT_DC24_ACTIVATE_SOC]),
                support_dc24_recovery_soc=float(cfg[CONF_SUPPORT_DC24_RECOVERY_SOC]),
                support_dc48_activate_soc=float(cfg[CONF_SUPPORT_DC48_ACTIVATE_SOC]),
                support_dc48_recovery_soc=float(cfg[CONF_SUPPORT_DC48_RECOVERY_SOC]),
                hysteresis_percent=float(cfg["hysteresis_percent"]),
                threshold_inertia_percent=float(cfg["threshold_inertia_percent"]),
                min_switch_interval_s=int(cfg["min_switch_interval_s"]),
                # F-PREDRAIN two-buffer pre-drain (docs/F-PREDRAIN.md §3). The
                # absent-key fallbacks are the RECOMMENDED live values (NOT the
                # neutral core defaults), so an un-reconfigured install runs with
                # the feature active. pv_window_end_hour has no default: absent =
                # unset (None), deriving the window purely from the forecast.
                # A stored import_trade_ratio key is deliberately ignored —
                # retired by F-STRICT-SURPLUS R1 (loads never buy import).
                predrain_pv_confidence=float(
                    cfg.get(CONF_PREDRAIN_PV_CONFIDENCE, PREDRAIN_PV_CONFIDENCE_DEFAULT)
                ),
                upper_pv_reserve=float(
                    cfg.get(CONF_UPPER_PV_RESERVE, UPPER_PV_RESERVE_DEFAULT)
                ),
                strong_pv_cutoff_w=float(
                    cfg.get(CONF_STRONG_PV_CUTOFF_W, STRONG_PV_CUTOFF_W_DEFAULT)
                ),
                pv_window_end_hour=(
                    int(cfg[CONF_PV_WINDOW_END_HOUR])
                    if cfg.get(CONF_PV_WINDOW_END_HOUR) is not None
                    else None
                ),
            ),
            support=SupportParams(
                configured=support_configured,
                coordinated=coordinated,
                dc24_available=bool(
                    cfg.get(CONF_SUPPORT_DC24_SWITCH) and cfg.get(CONF_DCDC_SWITCH)
                )
                and not manual24,
                dc48_available=bool(cfg.get(CONF_SUPPORT_DC48_SWITCH)) and not manual48,
                dc24_active=not manual24
                and self._support_state["dc24"]
                and (
                    not reserve_active
                    or "dc24" not in self._reserve_legacy_hold_sources
                ),
                dc48_active=not manual48
                and self._support_state["dc48"]
                and (
                    not reserve_active
                    or "dc48" not in self._reserve_legacy_hold_sources
                ),
                psu48_bus_voltage_v=adaptive_voltage
                if cfg.get(CONF_INVERTER_LIMIT_ENTITY)
                and cfg.get(CONF_BATTERY_VOLTAGE_ENTITY)
                else support_voltage,
                adaptive_voltage_gate=bool(
                    cfg.get(CONF_INVERTER_LIMIT_ENTITY)
                    and cfg.get(CONF_BATTERY_VOLTAGE_ENTITY)
                ),
                psu48_on_voltage_v=float(cfg[CONF_PSU48_ON_VOLTAGE_V]),
                psu48_off_voltage_v=float(cfg[CONF_PSU48_OFF_VOLTAGE_V]),
                psu48_live_until=voltage_until,
                psu48_gate_bands=self.voltage_gate.bands(dt_util.now()),
                dc24_phase_until=phase24 if reserve_active else 0.0,
                dc48_phase_until=phase48 if reserve_active else 0.0,
                dc48_power_w=float(cfg.get(CONF_SUPPORT_DC48_POWER_W, 60.0)),
                # Only the legacy override guarantees a planner target. A
                # released relay has no guaranteed contribution to the plan.
                dc24_forced_on=not coordinated and self._support_manual["dc24"],
                dc48_forced_on=not coordinated and self._support_manual["dc48"],
                # F-N3 two-bus device parameters (docs/DC_TOPOLOGY.md). A
                # 0 A current means "uncapped" (None); the rail-side power
                # cap is V_out x I_max.
                native48_base_w=float(cfg[CONF_NATIVE48_BASE_W]),
                dc24_share=float(cfg[CONF_DC24_SHARE_PERCENT]) / 100.0,
                dcdc_eta=float(cfg[CONF_DCDC_EFFICIENCY]),
                dcdc_output_voltage_v=float(cfg[CONF_DCDC_OUTPUT_VOLTAGE_V]),
                dcdc_max_power_w=_power_cap(
                    cfg[CONF_DCDC_OUTPUT_VOLTAGE_V], cfg[CONF_DCDC_MAX_CURRENT_A]
                ),
                psu24_eta=float(cfg[CONF_PSU24_EFFICIENCY]),
                psu24_output_voltage_v=float(cfg[CONF_PSU24_OUTPUT_VOLTAGE_V]),
                psu24_max_power_w=_power_cap(
                    cfg[CONF_PSU24_OUTPUT_VOLTAGE_V], cfg[CONF_PSU24_MAX_CURRENT_A]
                ),
                psu48_eta=float(cfg[CONF_PSU48_EFFICIENCY]),
                psu48_output_voltage_v=float(cfg[CONF_PSU48_OUTPUT_VOLTAGE_V]),
                psu48_max_power_w=_power_cap(
                    cfg[CONF_PSU48_OUTPUT_VOLTAGE_V], cfg[CONF_PSU48_MAX_CURRENT_A]
                ),
                # Gate (phase 3): >= 100 % means always open (None).
                gate_soc_percent=_gate_soc(cfg[CONF_GATE_SOC_PERCENT]),
            ),
            # F-FEEDIN early grid feed-in (docs/F-FEEDIN.md): the absent-key
            # fallbacks read neutral (disabled), so a pre-feature install
            # plans bit-identically; the recommended live values come from
            # DEFAULT_CONFIG (merged into raw_config).
            feedin=FeedInParams(
                enabled=bool(cfg.get(CONF_FEEDIN_ENABLED, False)),
                automatic_enabled=self.feedin_enabled(),
                max_w=float(cfg.get(CONF_FEEDIN_MAX_W, 1000.0)),
                min_soc_percent=float(cfg.get(CONF_FEEDIN_MIN_SOC, 30.0)),
                deadline_hour=int(cfg.get(CONF_FEEDIN_DEADLINE_HOUR, 9)),
                # Manual mode (R9, operator decision 2026-08-08): the plan and
                # the chart mirror the operator-owned setpoint for the rest of
                # today (0 W books nothing); tomorrow plans automatically
                # only if the runtime switch is on. Unreadable -> None;
                # automatic_enabled still keeps a paused schedule empty.
                manual_w=self._feedin_manual_plan_w(),
            ),
            loads=tuple(loads),
            appliances=tuple(appliances),
            cascades=tuple(cascades),
        )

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
        )
        rows.extend(grid_measurement_health(self.hass, self.raw_config, now))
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
        value = self._read_float(self.raw_config[CONF_SOC_ENTITY])
        if value is not None and 0.0 <= value <= 100.0:
            self._last_valid_soc = value
            self._last_soc_update = now
            return value
        if (
            self._last_valid_soc is not None
            and self._last_soc_update is not None
            and now - self._last_soc_update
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
        raw = self._read_float(self.raw_config[CONF_SOC_ENTITY])
        if raw is not None and not 0.0 <= raw <= 100.0:
            raw = None  # implausible: the normal path rejects it the same way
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
            accumulated_wh += abs(power_w) * (now - last).total_seconds() / 3600.0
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

    def pv_plan_evidence_valid(
        self,
        config: SystemConfig,
        inputs: PlanInputs,
        now: datetime | None = None,
        *,
        today_only: bool = False,
    ) -> bool:
        """Reconstruct the captured PV slots when hourly evidence may differ."""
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
            return False
        if not self._pv_daily_credit_covered(credit, forecasts, day):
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
            (old.pv_wh, old.pv_p10_wh, old.pv_p90_wh)
            == (new.pv_wh, new.pv_p10_wh, new.pv_p90_wh)
            for old, new in zip(captured, refreshed, strict=True)
        )

    # ------------------------------------------------------------------
    # D-A8 stage 2: fail-safe load shed after a sustained data loss
    # ------------------------------------------------------------------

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
            if self._stale_shed_task is None or self._stale_shed_task.done():
                self._stale_shed_task = self.entry.async_create_background_task(
                    self.hass,
                    self._execute_stale_load_shed(),
                    name="battery_manager_stale_retry",
                )
            return
        if now - self._data_stale_since < timedelta(hours=STALE_LOAD_SHED_HOURS):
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
        self._stale_shed_task = self.entry.async_create_background_task(
            self.hass,
            self._execute_stale_load_shed(),
            name="battery_manager_stale_load_shed",
        )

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
                    selected[hour] = (rank, wh, p10.get(hour), p90.get(hour))
        self._maybe_warn_hourly_empty(bool(selected))
        return (
            {hour: value[1] for hour, value in selected.items()} or None,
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
        """Per forecast day: fraction of DAYLIGHT slots (pv_wh > 0) carrying a
        P10/P90 band, plus a source label (F-QUANTILE-BANDS R7). Computed from
        the same D2 band predicate the planner gates with, so the operator can
        literally watch the bands mature bin by bin."""
        band = quantile_band_slots(inputs.slots)
        daylight: dict[str, int] = {}
        banded: dict[str, int] = {}
        days: list[str] = []
        for slot, has_band in zip(inputs.slots, band, strict=True):
            day = slot.start.date().isoformat()
            if day not in daylight:
                days.append(day)
                daylight[day] = 0
                banded[day] = 0
            if slot.pv_wh <= 0.0:
                continue
            daylight[day] += 1
            if has_band:
                banded[day] += 1
        coverage: dict[str, dict[str, Any]] = {}
        for day in days:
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
            if count >= PREDRAIN_BLOCK_STABLE_PLANS and now - first_seen >= timedelta(
                minutes=PREDRAIN_BLOCK_STABLE_MINUTES
            ):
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
                if prev is not None and now - prev[3] < timedelta(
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
            if subentry.subentry_type != SUBENTRY_TYPE_LOAD:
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
            if now - since >= timedelta(minutes=dwell):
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

    @staticmethod
    def _soc_observation(
        soc: float | None, source: str, stamp: Any, now: datetime
    ) -> dict[str, Any]:
        """HA publication provenance only; never a physical freshness guarantee.

        Legacy cache timestamps track rereads, not source publications. Keep
        those separate and leave unavailable publication ages explicitly unknown.
        """
        observed = dt_util.parse_datetime(stamp) if isinstance(stamp, str) else None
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
        """Whether BM may plan/actuate this load (the per-load control switch)."""
        return self._load_bm_enabled.get(load_id, True)

    def take_over_load_input(self, load_id: str) -> None:
        """Relinquish BM input ownership without changing relays or planning."""
        sub = self.entry.subentries.get(load_id)
        if sub is None:
            return
        self._load_plug_owned[load_id] = False
        self._load_plug_owned_entities.pop(load_id, None)
        self._load_input_on_since.pop(load_id, None)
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
        for load_id, enabled in self._load_bm_enabled.items():
            sub = self.entry.subentries.get(load_id)
            if (
                enabled
                or sub is None
                or sub.subentry_type != SUBENTRY_TYPE_LOAD
                or (only_load_id is not None and load_id != only_load_id)
            ):
                continue
            actors.update(self._load_released_actors.get(load_id, ()))
            actors.update(sub.data[key] for key in LOAD_ACTOR_KEYS if sub.data.get(key))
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

    def _release_load_control(self, load_id: str) -> None:
        """Revoke volatile obligations synchronously, without device commands."""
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
            self._load_power_calibration_id = None
            self._set_power_calibration_diag(load_id, state="aborted")
            task = self._load_power_calibration_task
            if task is not None:
                task.cancel()
        self.cascade_manager.release_member_control(load_id)

    def set_load_enabled(self, load_id: str, enabled: bool) -> None:
        """OFF immediately hands actors to the operator; ON permits fresh plans."""
        self._load_bm_enabled[load_id] = bool(enabled)
        previous = self._pause_tasks.pop(load_id, None)
        if previous is not None:
            previous.cancel()
        if not enabled:
            self._release_load_control(load_id)
        else:
            self._load_released_actors.pop(load_id, None)
        self._save_persistent_state()

    async def _switch_load_entity(
        self,
        entity_id: str,
        desired: bool,
        *,
        actor_owner: str | None = None,
        grid_stop: GridStopEvidence | None = None,
    ) -> bool:
        """Confirm physical feedback and limit retries, including service failures."""
        if desired and not coordinate_request_current(self):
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
            if (now - previous.requested_at).total_seconds() < LOAD_RETRY_INTERVAL_S:
                return False
            if state is None or state.state not in ("on", "off"):
                return False
        request = ActorRequest(desired, now, owner=actor_owner)
        bind_coordinate_request(self, request)
        context = Context() if desired and request.command is not None else None
        if context is not None:
            request.context_id = context.id
        remember_displaced_start(self, entity_id, previous)
        self._load_actor_requests[entity_id] = request
        self._save_persistent_state()
        if desired and not coordinate_request_current(self):
            request.state = "coordinate_changed"
            coordinate_request_revoked(self, entity_id, request)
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
            self._load_actor_requests.get(entity_id) is not request
            or request.state == "coordinate_changed"
            or desired
            and reject_foreign_load_on(self, entity_id)
        ):
            return False
        if desired and not coordinate_request_current(self):
            request.state = "coordinate_changed"
            coordinate_request_revoked(self, entity_id, request)
            return False
        if not switched:
            request.state = "service_failed"
            return False
        confirmed = await confirm_state(self.hass, entity_id, desired)
        if (
            self._load_actor_requests.get(entity_id) is not request
            or request.state == "coordinate_changed"
            or desired
            and reject_foreign_load_on(self, entity_id)
        ):
            return False
        if desired and not coordinate_request_current(self):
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
        """Whether a load has every actor/sensor needed for a manual probe."""
        subentry = self.entry.subentries.get(load_id)
        if (
            subentry is None
            or subentry.subentry_type != SUBENTRY_TYPE_LOAD
            or not self.load_bm_enabled(load_id)
        ):
            return False
        data = subentry.data
        if not (
            data.get(CONF_LOAD_ENERGY_LIMITED)
            and data.get(CONF_LOAD_CONTROL_SWITCH)
            and data.get(CONF_LOAD_POWER_ENTITY)
        ):
            return False
        # A cascade has exactly one actor owner. A per-member calibration must
        # never bypass CascadeManager's wake/handover/safe-off state machine.
        return not any(
            load_id in cascade.data.get(CONF_CASCADE_MEMBER_IDS, [])
            for cascade in self.entry.subentries.values()
            if cascade.subentry_type == SUBENTRY_TYPE_CASCADE
        )

    def power_calibration_button_available(self, load_id: str) -> bool:
        """The active load's button remains available so a second press aborts."""
        return self.power_calibration_supported(load_id) and (
            self._load_power_calibration_id in (None, load_id)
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
        task = self._load_power_calibration_task
        if task is not None and not task.done():
            if self._load_power_calibration_id != load_id:
                raise HomeAssistantError(
                    "Another surplus-load power calibration is already running"
                )
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            return
        if not self.power_calibration_supported(load_id):
            raise HomeAssistantError(
                "Power calibration needs an energy-limited, directly controlled "
                "load with a power-feedback sensor and no cascade ownership"
            )
        data = self.entry.subentries[load_id].data
        if self._charging_is_active(data):
            raise HomeAssistantError(
                "Power calibration can only start while the load is not charging"
            )
        baseline = self._read_power_w(data[CONF_LOAD_POWER_ENTITY])
        if baseline is None:
            raise HomeAssistantError("The load power-feedback sensor is unavailable")
        if baseline >= self._load_standby_bar(data):
            raise HomeAssistantError(
                "The load already draws power; calibration needs an idle baseline"
            )

        control_generation = self._load_control_generation.get(load_id, 0)
        self._load_power_calibration_id = load_id
        self._load_power_calibration_restored = None
        self._set_power_calibration_diag(
            load_id,
            state="starting",
            samples=0,
            baseline_w=round(baseline, 1),
            result_w=None,
            error=None,
        )
        # Persist actor ownership BEFORE applying grid power. A clean reload can
        # then stop a probe interrupted between any two awaits below.
        await self.async_flush_persistent_state()
        if (
            not self.load_bm_enabled(load_id)
            or self._load_control_generation.get(load_id, 0) != control_generation
        ):
            self._load_power_calibration_id = None
            return
        self._load_power_calibration_task = self.entry.async_create_background_task(
            self.hass,
            self._run_load_power_calibration(
                load_id, dict(data), baseline, control_generation=control_generation
            ),
            name=f"battery_manager_power_calibration_{load_id}",
        )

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
        if (
            not self.load_bm_enabled(load_id)
            or self._load_control_generation.get(load_id, 0) != control_generation
        ):
            return
        loop = asyncio.get_running_loop()
        started_at = loop.time()
        measurement_started_at: float | None = None
        samples: list[float] = []
        power_entity = data[CONF_LOAD_POWER_ENTITY]
        baseline_state = self.hass.states.get(power_entity)
        last_buffered_update = (
            baseline_state.last_reported if baseline_state is not None else None
        )
        last_buffered_at: float | None = None
        activation_attempted = False
        cancelled = False
        try:
            plug_was_on = self._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH])
            activation_attempted = True
            await self._execute_load_switching(
                [
                    (
                        load_id,
                        data,
                        True,
                        plug_was_on,
                        0.0,
                        False,
                        "manual power calibration",
                        True,  # explicit operator-authorised G4/plan bypass
                    )
                ]
            )
            # A blocking HA service call only waits for the service handler; a
            # physical Shelly may publish its new state seconds later. The
            # v0.27.0 live Fossibot-B probe checked exactly once here, mistook
            # that propagation delay for an actor failure and immediately ran
            # the release OFF before the power station could wake. Keep the
            # overall four-minute cap, but give both plug and optional gate a
            # bounded confirmation window before sampling starts.
            self._set_power_calibration_diag(load_id, state="waiting_for_actor")
            actor_deadline = loop.time() + POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S
            while self._charging_is_active(data) is not True:
                if loop.time() >= actor_deadline:
                    raise HomeAssistantError(
                        "The load did not confirm charging active within "
                        f"{POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S:g} seconds"
                    )
                await asyncio.sleep(POWER_CALIBRATION_POLL_S)
            self._set_power_calibration_diag(load_id, state="waiting_for_power")

            while loop.time() - started_at < POWER_CALIBRATION_MAX_TOTAL_S:
                await asyncio.sleep(POWER_CALIBRATION_POLL_S)
                now_mono = loop.time()
                raw = self._read_power_w(power_entity)
                state = self.hass.states.get(power_entity)
                if raw is None or state is None:
                    continue

                jump_w = abs(raw - baseline_w)
                jump_threshold_w = POWER_CALIBRATION_JUMP_FRACTION * float(
                    data[CONF_LOAD_POWER_W]
                )
                if measurement_started_at is None and (
                    jump_w >= jump_threshold_w
                    or now_mono - started_at >= POWER_CALIBRATION_START_WAIT_S
                ):
                    measurement_started_at = now_mono
                    self._set_power_calibration_diag(load_id, state="measuring")

                if measurement_started_at is None:
                    continue
                # last_reported advances even when the sensor publishes the
                # same numeric value again; last_updated intentionally does
                # not. A stable 500 W report every 30 s is still four real
                # measurements and must therefore fill the buffer.
                is_new_publication = state.last_reported != last_buffered_update
                sample_interval_ok = (
                    last_buffered_at is None
                    or now_mono - last_buffered_at
                    >= POWER_CALIBRATION_MIN_SAMPLE_INTERVAL_S
                )
                if (
                    is_new_publication
                    and sample_interval_ok
                    and raw >= self._load_standby_bar(data)
                ):
                    samples.append(raw)
                    last_buffered_update = state.last_reported
                    last_buffered_at = now_mono
                    self._set_power_calibration_diag(
                        load_id, samples=len(samples), last_sample_w=round(raw, 1)
                    )

                measured_for = now_mono - measurement_started_at
                enough = len(samples) >= POWER_CALIBRATION_MIN_SAMPLES or (
                    measured_for >= POWER_CALIBRATION_MIN_MEASURE_S and bool(samples)
                )
                if enough:
                    learned = round(float(median(samples)), 1)
                    self._load_learned_power_w[load_id] = learned
                    self._load_power_samples.pop(load_id, None)
                    self._warn_estimate_overrun(
                        load_id,
                        self.entry.subentries[load_id].title,
                        learned,
                        data,
                    )
                    self._set_power_calibration_diag(
                        load_id,
                        state="successful",
                        samples=len(samples),
                        result_w=learned,
                        completed_at=dt_util.now().isoformat(),
                    )
                    break
            else:
                raise HomeAssistantError(
                    "No usable power samples arrived within the four-minute limit"
                )
        except asyncio.CancelledError:
            cancelled = True
            self._set_power_calibration_diag(load_id, state="aborted")
            raise
        except Exception as err:  # actuator/sensor failure must not poison learning
            _LOGGER.warning("Load power calibration for %s failed: %s", load_id, err)
            self._set_power_calibration_diag(
                load_id, state="failed", error=str(err), samples=len(samples)
            )
        finally:
            # Release ownership to a FRESH plan. While the marker is present the
            # executor skipped this load, so no normal plan could terminate the
            # grid-powered probe halfway through its measurement.
            self._load_power_calibration_id = None
            activation_attempted = (
                activation_attempted
                and self.load_bm_enabled(load_id)
                and self._load_control_generation.get(load_id, 0) == control_generation
            )
            self._load_power_calibration_restored = (
                load_id if activation_attempted else None
            )
            if activation_attempted:
                self._load_power_calibration_release.add(load_id)
            await self.async_flush_persistent_state()
            if activation_attempted:
                if not self._actuation_shutdown:
                    with contextlib.suppress(Exception):
                        await self.async_request_refresh()
                    switch_task = self._load_switch_task
                    if switch_task is not None and not switch_task.done():
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await switch_task
                # A failed refresh never reached the release branch. Do not
                # leave an explicitly grid-powered probe running indefinitely.
                if load_id in self._load_power_calibration_release:
                    await self._execute_load_switching(
                        [
                            (
                                load_id,
                                data,
                                False,
                                self._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH]),
                                0.0,
                                False,
                                "power calibration release fallback",
                                True,
                            )
                        ]
                    )
            else:
                self._load_power_calibration_release.discard(load_id)
                await self.async_flush_persistent_state()
            if self._load_power_calibration_task is asyncio.current_task():
                self._load_power_calibration_task = None
            if cancelled:
                _LOGGER.info("Load power calibration for %s aborted", load_id)
            self.async_update_listeners()

    def _complete_power_calibration_release(self, load_id: str) -> None:
        self._load_power_calibration_release.discard(load_id)
        if self._load_power_calibration_restored == load_id:
            self._load_power_calibration_restored = None
        self._save_persistent_state()

    async def async_recover_power_calibration(self) -> None:
        """Stop a probe that was persisted active across an integration reload."""
        load_id = self._load_power_calibration_restored
        if load_id is None or not self.power_calibration_supported(load_id):
            return
        data = dict(self.entry.subentries[load_id].data)
        await self._execute_load_switching(
            [
                (
                    load_id,
                    data,
                    False,
                    self._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH]),
                    0.0,
                    False,
                    "interrupted power calibration recovery",
                    True,
                )
            ]
        )
        if self._charging_is_active(data) is False:
            self._complete_power_calibration_release(load_id)
            await self.async_flush_persistent_state()
        else:
            _LOGGER.error(
                "Interrupted power calibration for %s could not be stopped", load_id
            )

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
        return deadline is None or now < deadline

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
                delta = (now - last).total_seconds()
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
            load_id: load_sources_available(self, subentry.data)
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
            available = available_sources[subentry_id]
            if not self._load_bm_enabled.get(subentry_id, True):
                available = False  # per-load "BM control" switch off (v0.7.17)
            if subentry_id in cascade_blocked:
                available = False
            soc = None
            live_soc = None  # validated LIVE reading only (stale guard input)
            observation_source = "unknown"
            observation_stamp = None
            soc_stamp = None
            if soc_entity := data.get(CONF_LOAD_SOC_ENTITY):
                source = self.hass.states.get(soc_entity)
                raw_soc = self._read_float(soc_entity)
                cached = self._load_soc_cache.get(subentry_id)
                if (
                    source is not None
                    and not source.attributes.get("restored")
                    and not source.attributes.get("assumed_state")
                    and raw_soc is not None
                    and 0.0 <= raw_soc <= 100.0
                    and self._load_soc_within_window(source.last_reported, now)
                ):
                    soc = live_soc = raw_soc
                    soc_stamp = source.last_reported
                    observation_source = "live-source"
                    observation_stamp = soc_stamp.isoformat()
                    # Persist a stable value on its first report each UTC day.
                    # Replanning cannot renew the lifetime of a sleeping device.
                    changed = (
                        cached is None
                        or cached.get("soc") != raw_soc
                        or cached.get("entity_id") != soc_entity
                        or str(cached.get("observed_at"))[:10] != observation_stamp[:10]
                    )
                    self._load_soc_cache[subentry_id] = {
                        "entity_id": soc_entity,
                        "soc": raw_soc,
                        "ts": observation_stamp,
                        "observed_at": observation_stamp,
                    }
                    if changed:
                        self._save_persistent_state()
                elif cached is not None and cached.get("entity_id") == soc_entity:
                    # Older stores have only ts. If a publication time exists
                    # it always governs expiry, even when a reread saved a newer ts.
                    observation_stamp = cached.get("observed_at")
                    stored = (
                        cached.get("ts")
                        if observation_stamp is None
                        else observation_stamp
                    )
                    parsed = (
                        dt_util.parse_datetime(stored)
                        if isinstance(stored, str)
                        else None
                    )
                    value = cached.get("soc")
                    if (
                        isinstance(value, (int, float))
                        and not isinstance(value, bool)
                        and 0.0 <= value <= 100.0
                        and self._load_soc_within_window(parsed, now)
                    ):
                        soc = value
                        soc_stamp = parsed
                        observation_source = "cached"
            self._load_soc_observations[subentry_id] = self._soc_observation(
                soc, observation_source, observation_stamp, now
            )
            measured = None
            raw = None
            min_sample_w = None
            if data.get(CONF_LOAD_POWER_ENTITY):
                raw = self._read_power_w(data[CONF_LOAD_POWER_ENTITY])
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
            states.append(
                SurplusLoadState(
                    load_id=subentry_id,
                    available=available,
                    not_before=projection["not_before"],
                    minimum_run_until=projection["minimum_run_until"],
                    predrain_not_before=projection["predrain_not_before"],
                    feedin_ready=not projection["confirmation_pending"],
                    # A reported active charging path is a continuation, not
                    # a fresh storage start. Unknown feedback cannot waive the
                    # minimum energy/duration for a new action.
                    on=self._charging_is_active(data) is True,
                    soc_percent=soc,
                    measured_power_w=measured,
                    learned_power_w=self._load_learned_power_w.get(subentry_id),
                    saturated_power_w=saturated_power_w,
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
        return math.isfinite(power) and power >= (off_th if latched else on_th)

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
                if block or now - since >= timedelta(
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
                elapsed_h = (now - started).total_seconds() / 3600.0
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
        self, now: datetime, config: SystemConfig, num_days: int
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
        vacation = self.learner.vacation_active
        profiles = self.learner.profiles_for_planning() or {}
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
            raise UpdateFailed(
                "Supply control changed during calculation; awaiting fresh plan"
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
        if not check_soc_drift and self.raw_config.get(CONF_FEEDIN_ENABLED):
            thresholds += (config.feedin.min_soc_percent,)
        changed = current_soc is None or (
            current_soc != initial_soc
            and (
                (
                    check_soc_drift
                    and abs(current_soc - initial_soc)
                    > min(PLANNING_SOC_TOLERANCE_PERCENT, control.hysteresis_percent)
                )
                or any(
                    min(initial_soc, current_soc)
                    <= threshold
                    <= max(initial_soc, current_soc)
                    for threshold in thresholds
                )
            )
        )
        if check_soc_drift:
            self._ensure_pv_planning_evidence(config, inputs, now)
        if changed or (boundary is not None and dt_util.as_utc(now) >= boundary):
            raise UpdateFailed(
                "Planning inputs changed during calculation; awaiting fresh plan"
            )

    def _ensure_pv_planning_evidence(
        self, config: SystemConfig, inputs: PlanInputs, now: datetime | None = None
    ) -> None:
        if not self.pv_plan_evidence_valid(config, inputs, now):
            raise PvPlanningEvidenceLost("PV forecast evidence lost during planning")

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
        if not keep_feedin:
            self._last_planner_recording = None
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
        return False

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
            if self._stale_shed_task is None or self._stale_shed_task.done():
                self._stale_shed_task = self.entry.async_create_background_task(
                    self.hass,
                    self._execute_stale_load_shed("G4 floor guard"),
                    name="battery_manager_planning_floor_guard",
                )

    async def async_initial_refresh(self) -> None:
        """Open regular planning when the entry's setup has handed it over."""
        self._planning_ready = True
        await self.async_refresh()

    async def async_request_refresh(self) -> None:
        if self._planning_ready and not self._actuation_shutdown:
            await super().async_request_refresh()

    async def _async_update_data(self) -> dict[str, Any]:
        if not self._planning_ready:
            return {"valid": False, "startup_pending": True}
        # Direct refreshes and debounced sensor updates may overlap. A single
        # owner prevents parallel CPU searches and out-of-order actuation.
        async with self._update_lock:
            self._update_task = asyncio.current_task()
            try:
                data = await self._async_update_data_serial()
                if not data.get("valid"):
                    self.appliances.plan_failed()
                return data
            except PvPlanningEvidenceLost:
                self.appliances.plan_failed()
                now = dt_util.now()
                await self._withdraw_invalid_pv_authority(now)
                if self._last_planner_recording is None:
                    await self._feedin_force_zero(
                        "PV forecast evidence lost during planning"
                    )
                if self._get_forecasts(now) is None:
                    await self._note_data_loss(now)
                raise
            except CoordinatePlanChanged:
                # A normal BMS coordinate reconciliation invalidates economic
                # work, not the integration or necessary source supply.
                self.voltage_gate.request_fresh_plan()
                self.appliances.plan_failed()
                data = dict(self.data or {"valid": False})
                data["soc_coordinate"] = self.voltage_gate.monitor.diagnostic()
                data["planning_pending"] = "soc_coordinate_update"
                return data
            except BaseException:
                self.appliances.plan_failed()
                raise
            finally:
                self._update_task = None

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
                and now - self._startup_at < timedelta(seconds=STARTUP_SOC_GRACE_S)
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
            raise UpdateFailed(f"No valid input data available ({missing})")

        # The feed-in manual verdict must precede the config build: in manual
        # mode the planner books the operator-owned setpoint for the rest of
        # today (R9, operator decision 2026-08-08), so the plan would be one
        # cycle stale if the judgement ran after it.
        self._update_feedin_mode(now)

        handover_revision = self._support_handover_revision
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
        ac_series, dc_series, band, quantiles_active, profile_diag = (
            self._learned_series(now, config, len(forecasts))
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
        reserve_mode = self.raw_config.get(CONF_RESERVE_MODE, "off")
        reserve_path = reserve_mode != "off" and config.support.coordinated
        reserve_diag: dict[str, Any] = {"mode": "off"}
        reserve_preparing = False
        reserve_inverter_limit_w = None
        if reserve_path:
            # A known PV-only increase may raise intent. Missing observations
            # must never turn grid-supported charging into a solar credit.
            pv_entity = self.raw_config.get("operation_pv_power_entity")
            import_entity = self.raw_config.get("operation_import_power_entity")
            pv_value = self._reserve_power(pv_entity)
            import_value = self._reserve_power(import_entity)
            solar_only = (
                pv_value is not None
                and pv_value > 0
                and import_value is not None
                and import_value <= 0
                and all(
                    not self.raw_config.get(key)
                    or self._entity_tristate(self.raw_config[key]) is False
                    for key in (CONF_SUPPORT_DC24_SWITCH, CONF_SUPPORT_DC48_SWITCH)
                )
            )
            # Configuration changes reset the retained intent, never impose
            # a learning/soak delay on the forecast-driven policy.
            signature = repr(
                tuple(
                    sorted(
                        (key, value)
                        for key, value in self.raw_config.items()
                        if key != CONF_RESERVE_MODE
                    )
                )
            )
            self._reserve_runtime.observe(
                now,
                soc,
                solar_only=solar_only,
                preparing=self._reserve_preparing,
                signature=signature,
            )
            inputs = replace(
                inputs, reserve_hold_soc_percent=self._reserve_runtime.hold_soc
            )
            # The baseline is observable even in active mode, so added reserve
            # import is never misreported as import purchased by optional loads.
            baseline_config = replace(
                config, reserve=replace(config.reserve, enabled=False)
            )
            baseline = await self._async_plan("baseline", baseline_config, inputs)
            reserve_config = replace(
                config, reserve=replace(config.reserve, enabled=True)
            )
            if self._reserve_grid_available() is not True:
                reserve_config = replace(
                    reserve_config,
                    support=replace(
                        reserve_config.support,
                        dc24_available=False,
                        dc48_available=False,
                        dc24_forced_on=False,
                        dc48_forced_on=False,
                    ),
                )
            elif not self.raw_config.get(CONF_RESERVE_TRANSFER_VERIFIED):
                # Immediate planning does not prove an autonomous rail fallback.
                # Keep the DC/DC supplying 24 V until that path is confirmed.
                reserve_config = replace(
                    reserve_config,
                    support=replace(
                        reserve_config.support,
                        dc24_available=False,
                        dc24_forced_on=False,
                    ),
                )
            candidate = await self._async_plan("reserve", reserve_config, inputs)
            active = config.reserve.enabled
            reserve_diag = reserve_diagnostics(
                reserve_config,
                inputs,
                candidate,
                baseline,
                self._reserve_runtime,
                "active" if active else "shadow",
            )
            reserve_diag["dc24_transfer_verified"] = bool(
                self.raw_config.get(CONF_RESERVE_TRANSFER_VERIFIED)
            )
            market_diag["avoided_grid_import_wh"] = sum(
                max(
                    0.0,
                    flow.inverter_output_wh
                    - reserve_config.inverter.standby_power_w
                    * sum(
                        (interval.end.timestamp() - interval.start.timestamp()) / 3600
                        for interval in flow.switching_schedule
                        if interval.inverter_on
                    ),
                )
                for flow in candidate.trajectory.flows
            )
            joint = joint_diagnostics(candidate.trajectory.reserve_decision)
            if joint is not None:
                if not market_diag["enabled"]:
                    joint["joint_status"] = "market_off"
                market_diag["joint"] = joint
                market_diag["preferred_intervals"] = joint["economic_intervals"]
            reserve_diag["market"] = market_diag
            reserve_diag["requested_mode"] = reserve_mode
            reserve_diag["grid_available"] = self._reserve_grid_available()
            reserve_diag["solar_credit_verified"] = solar_only
            reserve_diag["forecast_archive"] = "operation_history:7d_raw/30d_report"
            config, result = (
                (reserve_config, candidate) if active else (baseline_config, baseline)
            )
            first = (
                candidate.trajectory.flows[0] if candidate.trajectory.flows else None
            )
            reserve_preparing = bool(
                active
                and first
                and not first.support_dc24_start
                and (first.inverter_start or first.reserve_dc_ceiling_percent < soc)
            )
            if active:
                reserve_inverter_limit_w = (
                    max(0, int(first.inverter_limit_w)) if first else 0
                )
        else:
            result = await self._async_plan("standard", config, inputs)
        self._ensure_planning_inputs(inputs, handover_revision=handover_revision)
        activated = dt_util.utcnow()
        if (
            config.reserve.enabled
            and result.trajectory.reserve_decision is not None
            and activated
            >= dt_util.as_utc(inputs.now) + timedelta(seconds=LIVE_AC_PLAN_MAX_AGE_S)
        ):
            raise UpdateFailed("Planning inputs expired during calculation")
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
        self.learner.record_forecasts(
            forecast_predictions, dt_util.utcnow(), profile_diag.get("computed_at")
        )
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

        threshold = self._apply_threshold_inertia(result.threshold_percent, config)
        if config.reserve.enabled:
            # Stopping is immediate; release still observes the existing dwell.
            release_ready = (
                self._last_inverter_switch is None
                or now - self._last_inverter_switch
                >= timedelta(seconds=config.control.min_switch_interval_s)
            )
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
        # The shadow overlay is never published. The current revision and its
        # complete command authority must already agree before this await.
        shadow_active = await self._latch_shadow_active(config, inputs, load_states)
        self._ensure_planning_inputs(inputs, handover_revision=handover_revision)
        await self._apply_support_switching(result, config, now)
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
        await self._update_power_warnings(result, now)
        # F-FEEDIN: the manual-override judgement already ran at the top of
        # the cycle (before build_system_config, so the plan books the
        # operator-owned setpoint in manual mode); the mode gates every write
        # of the two-phase setpoint executor incl. the event-driven trim.
        await self._apply_feedin(result, config, soc, now, inputs=inputs)
        # V6 (F-TANK): after the power warnings settle (their latch edges drive
        # the tank learning/auto-reset), refresh the tank diagnostics and fire
        # the one-per-cycle "tank nearly full" push.
        await self._update_tank_forecast(result, now)
        self._ensure_pv_planning_evidence(config, inputs)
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

        load_plans: dict[str, dict[str, Any]] = {}
        load_states_by_id = {state.load_id: state for state in load_states}
        # Anchor for the per-load today/tomorrow split: the plan's slot-0 day
        # (same convention as the aggregate _daily_surplus_breakdown / the
        # sensor's _per_day_attrs) — NOT each load's own first booking day, so a
        # load that only runs tomorrow correctly reads today=0.0.
        day_anchor = inputs.slots[0].start.date() if inputs.slots else None
        for load_plan, load in zip(result.load_plans, config.loads, strict=True):
            load_state = load_states_by_id[load_plan.load_id]
            planning_power_w = load_state.planning_power_w(load)
            if load_state.saturated_power_w is not None:
                planning_power_source = "saturated"
            elif load_state.measured_power_w is not None and (
                load_state.measured_power_w > 0
            ):
                planning_power_source = "live"
            elif load_state.learned_power_w is not None and (
                load_state.learned_power_w > 0
            ):
                planning_power_source = "learned"
            else:
                planning_power_source = "configured"
            pass_by_slot: dict[int, int] = {}
            for start, count, pass_no, _wh in load_plan.allocations:
                for j in range(start, start + count):
                    pass_by_slot[j] = pass_no
            # Explain-plan (F-PLANNER-HONESTY R14): the acceptance reason per
            # covered slot. zip is deliberately non-strict — a legacy plan
            # without reasons renders its schedule without the `why` key.
            why_by_slot: dict[int, str] = {}
            for (start, count, _p, _wh2), why in zip(
                load_plan.allocations, load_plan.reasons, strict=False
            ):
                for j in range(start, start + count):
                    why_by_slot[j] = why
            # Booked energy per SLOT (operator ask 2026-08-03: the card's hover
            # readout shows the energy of the hovered hour per lane). The
            # allocation carries the energy of the whole booking, so it is
            # split across its slots by the run hours actually committed there
            # — F-SUBHOUR: a slot may run only a fraction of its duration, so
            # an equal split would misreport the last hour of a run.
            wh_by_slot: dict[int, float] = {}
            for start, count, _p3, booked_wh in load_plan.allocations:
                covered = range(start, start + count)
                hours = [
                    (
                        load_plan.run_hours[j]
                        if load_plan.run_hours and j < len(load_plan.run_hours)
                        else 1.0
                    )
                    for j in covered
                ]
                total_h = sum(hours)
                for j, h in zip(covered, hours, strict=True):
                    wh_by_slot[j] = (
                        booked_wh * h / total_h if total_h > 0 else booked_wh / count
                    )
            if load_plan.allocations:
                _LOGGER.debug(
                    "Load %s planned: %s",
                    load.name,
                    "; ".join(
                        f"pass {p} from slot {s} ({c} slot(s), {wh:.0f} Wh)"
                        for s, c, p, wh in load_plan.allocations
                    ),
                )
            diag = self._load_warning_diag.get(load_plan.load_id, {})
            since = diag.get("since")
            load_plans[load_plan.load_id] = {
                "name": load.name,
                "storage": asdict(load_plan.storage)
                if load_plan.storage is not None
                else None,
                **input_diagnostics(self, load_plan.load_id),
                "available": load_state.available
                and load_sources_available(
                    self, self.entry.subentries[load_plan.load_id].data
                ),
                "soc_percent": load_state.soc_percent,
                "soc_observation": soc_observations.get(load_plan.load_id),
                "target_soc_percent": load.target_soc_percent
                if load.energy_limited
                else None,
                "observed_power_w": load_state.measured_power_w,
                "not_before": next(
                    (
                        state.not_before.isoformat()
                        for state in inputs.load_states
                        if state.load_id == load.load_id
                        and state.not_before is not None
                    ),
                    None,
                ),
                "execution": execution_by_id[load_plan.load_id],
                "feedin_waiting_for_confirmation": (
                    config.feedin.enabled
                    and config.feedin.automatic_enabled
                    and not load.energy_limited
                    and not load_state.feedin_ready
                ),
                # Effective active: whole-slot active_now capped by the frozen
                # sub-hour deadline (F-SUBHOUR R8/R12), so the binary sensor an
                # operator's automation follows flips off at the run's end.
                "active": self._effective_load_active(load_plan, now),
                # F-PREDRAIN-BLOCK: the load's pass-3 block window + the
                # stability-gate progress (None when the plan books none).
                "predrain_block": self._predrain_block_attr(load_plan, inputs),
                "rejected_candidates": [
                    {"start": inputs.slots[index].start.isoformat(), "reason": reason}
                    for index, reason in load_plan.rejected_candidates
                ],
                "planned_hours": sum(load_plan.schedule),
                "planned_energy_kwh": round(load_plan.planned_energy_wh / 1000.0, 3),
                # Per-load today/tomorrow planned energy (analogous to the
                # aggregate loads_today/tomorrow_kwh) so the card can show a
                # per-load heute/morgen split; `daily` sums to
                # planned_energy_kwh (rounding aside).
                **self._load_per_day_kwh(load_plan, inputs, day_anchor),
                "charging_active": self._load_charging_active.get(load_plan.load_id),
                "power_warning": self._load_power_warning.get(load_plan.load_id, False),
                "expected_power_w": diag.get("expected_w"),
                "measured_power_w": diag.get("measured_w"),
                # F-PLANNER-HONESTY R5: the run-max learned planning power an
                # OFF load is evaluated with (None until the first learned run).
                "learned_power_w": self._load_learned_power_w.get(load_plan.load_id),
                # The exact scalar consumed by this planning run, not merely
                # the persisted learned fallback. During a run the robust live
                # estimate wins; F5 may temporarily supply saturated (~0 W).
                "planning_power_w": round(planning_power_w, 1),
                "planning_power_source": planning_power_source,
                # F-EXECUTOR-GUARDS R8: True while a stale guard holds the load
                # unavailable — the G2 stale-SOC latch (frozen reading during
                # active charging) OR the F4 telemetry-freeze watchdog (SOC and
                # power frozen for hours despite an active recommendation).
                "soc_stale": (
                    load_plan.load_id in self._load_soc_stale
                    or load_plan.load_id in self._load_freeze_stale
                ),
                "deviating_since": since.isoformat() if since else None,
                "schedule": [
                    {
                        "start": slot.start.isoformat(),
                        "end": (
                            slot.start
                            + timedelta(
                                hours=(
                                    load_plan.run_hours[slot.index]
                                    if load_plan.run_hours
                                    else slot.duration
                                )
                            )
                        ).isoformat(),
                        # 1 = direct surplus, 2 = preemptive ("zielbasiert")
                        "pass": pass_by_slot.get(slot.index),
                        # Booked energy of THIS slot (Wh) — the card's hover
                        # readout renders it per lane.
                        "wh": round(wh_by_slot.get(slot.index, 0.0), 1),
                        # Acceptance reason (R14); absent for legacy plans.
                        **(
                            {"why": why_by_slot[slot.index]}
                            if slot.index in why_by_slot
                            else {}
                        ),
                    }
                    for slot, on in zip(inputs.slots, load_plan.schedule, strict=True)
                    if on
                ],
                "managed_by_cascade": (
                    next(
                        (
                            cascade.cascade_id
                            for cascade in config.cascades
                            if load_plan.load_id
                            in (
                                *(member.load_id for member in cascade.members),
                                cascade.terminal_load_id,
                            )
                        ),
                        None,
                    )
                    if load_plan.managed_by_cascade
                    else None
                ),
            }

        trajectory = result.trajectory
        soc_expectation = None
        if config.support.adaptive_voltage_gate:
            trajectory, soc_expectation = published_supply_forecast(
                self, inputs, result, dt_util.now()
            )
        outlook = (
            self.voltage_gate.outlook.publish(
                inputs, result, config.support, dt_util.now()
            )
            if config.support.adaptive_voltage_gate
            else None
        )

        local_now = fixed_local_time(now)

        def forecast_fields(
            trajectory: Trajectory, expectation: dict[str, Any] | None
        ) -> dict[str, Any]:
            """Project a single accepted dispatch consistently across HA entities."""
            soc_forecast = [{"t": local_now.isoformat(), "soc": round(soc, 1)}]
            operating = trajectory is not result.trajectory
            if operating:
                soc_forecast[0]["safety_soc"] = round(soc, 1)
            # F-FEEDIN: the per-slot planned feed-in power rides on each forecast
            # point (only when the schedule is populated — the card renders its
            # lane purely on attribute presence, keeping old backends compatible).
            feedin_schedule = result.feedin_schedule_w
            for i, (slot, flow) in enumerate(
                zip(inputs.slots, trajectory.flows, strict=True)
            ):
                point = {
                    "t": (slot.start + timedelta(hours=slot.duration)).isoformat(),
                    "soc": round(flow.soc_end_percent, 1),
                }
                if operating:
                    point["safety_soc"] = round(
                        result.trajectory.flows[i].soc_end_percent, 1
                    )
                if config.support.coordinated:
                    point["support_mode"] = flow.support_mode
                    point["psu24_wh"] = round(flow.psu24_delivered_wh, 2)
                    point["psu48_wh"] = round(flow.psu48_delivered_wh, 2)
                    point["unserved_dc_wh"] = round(flow.unserved_dc_wh, 2)
                # Grid-support flags for the slot ending at this point, so the card
                # can render a 24 V / 48 V support lane. Only emitted when active,
                # to keep the forecast attribute compact.
                if flow.support_dc24:
                    point["dc24"] = True
                if flow.support_dc48:
                    point["dc48"] = True
                if feedin_schedule:
                    point["feedin"] = round(feedin_schedule[i], 1)
                soc_forecast.append(point)

            sources = _profile_sources(forecast_predictions)

            def source_at(start: datetime) -> str:
                return sources.get(
                    fixed_local_time(start).replace(minute=0, second=0, microsecond=0),
                    "S/S",
                )

            hourly_details = [
                {
                    "hour": slot.index,
                    "datetime": slot.start.isoformat(),
                    "duration_minutes": int(slot.duration * 60),
                    "initial_soc_percent": flow.soc_start_percent,
                    "final_soc_percent": flow.soc_end_percent,
                    "pv_production_wh": slot.pv_wh,
                    "ac_consumption_wh": slot.ac_wh + flow.extra_ac_wh,
                    "dc_consumption_wh": slot.dc_wh,
                    "surplus_load_wh": flow.extra_ac_wh,
                    "grid_import_wh": flow.grid_import_wh,
                    "grid_export_wh": flow.grid_export_wh,
                    "battery_charge_wh": flow.battery_charge_wh,
                    "battery_discharge_wh": flow.battery_discharge_wh,
                    "inverter_enabled": flow.inverter_on,
                    "support_dc24": flow.support_dc24,
                    "support_dc48": flow.support_dc48,
                    # F-N3 two-bus diagnostics (docs/DC_TOPOLOGY.md).
                    "psu48_delivered_wh": flow.psu48_delivered_wh,
                    "psu24_delivered_wh": flow.psu24_delivered_wh,
                    "psu_grid_import_wh": flow.psu_grid_import_wh,
                    "dcdc_input_wh": flow.dcdc_input_wh,
                    "dcdc_loss_wh": flow.dcdc_loss_wh,
                    "unserved_dc_wh": flow.unserved_dc_wh,
                    "gate_open": flow.gate_open,
                    "support_mode": flow.support_mode,
                    "profile_sources": source_at(slot.start),
                }
                for slot, flow in zip(inputs.slots, trajectory.flows, strict=True)
            ]

            # Consumption forecast for the bundled consumption card (operator
            # request 2026-08-08): per slot the planned consumption in W, split
            # by voltage level. ac_w = base profile + appliance runs (slot.ac_wh);
            # the planned surplus loads ride as their OWN layer (extra_ac_wh).
            # The DC total splits into 24 V rail / native 48 V exactly like the
            # kernel (fixed native48 base first, then dc24_share of the
            # remainder) — an approximation, there is no separate 24 V
            # measurement. src carries the L(earned)/S(tatic) origin per path so
            # the card can tint fallback slots.
            consumption_forecast = []
            for slot, flow in zip(inputs.slots, trajectory.flows, strict=True):
                dc_w = slot.dc_wh / slot.duration
                native48_base_w = min(dc_w, config.support.native48_base_w)
                rail_w = (dc_w - native48_base_w) * config.support.dc24_share
                consumption_forecast.append(
                    {
                        "t": slot.start.isoformat(),
                        "duration_h": slot.duration,
                        "ac_w": round(slot.ac_wh / slot.duration, 1),
                        "loads_w": round(flow.extra_ac_wh / slot.duration, 1),
                        **project_consumption(slot, flow, config.support, profile_diag),
                        "dc24_w": round(rail_w, 1),
                        "dc48_w": round(dc_w - rail_w, 1),
                        "src": source_at(slot.start),
                    }
                )

            grid_forecast = projected_grid(trajectory, consumption_forecast)
            for details, flow in zip(hourly_details, grid_forecast.flows, strict=True):
                details["grid_import_wh"] = flow.grid_import_wh
                details["grid_export_wh"] = flow.grid_export_wh
                details["psu_grid_import_wh"] = flow.psu_grid_import_wh
            daily_surplus = self._daily_surplus_breakdown(inputs, result, grid_forecast)
            return {
                "soc_forecast": soc_forecast,
                "soc_expectation": expectation,
                "hourly_details": hourly_details,
                "consumption_forecast": consumption_forecast,
                "min_soc_forecast_percent": trajectory.min_soc_percent,
                "max_soc_forecast_percent": trajectory.max_soc_percent,
                "hours_to_max_soc": elapsed_to_max(inputs, trajectory)
                if operating
                else result.hours_to_max_soc,
                "grid_import_kwh": round(grid_forecast.total_import_wh / 1000, 3),
                "grid_export_kwh": round(grid_forecast.total_export_wh / 1000, 3),
                "lost_surplus_kwh": round(grid_forecast.total_export_wh / 1000, 3),
                # F-PERDAY-SURPLUS R1: per-calendar-day lost-surplus / import split
                # (single source for the today/tomorrow sensor attributes and the
                # dashboard cards); the sums equal the totals above (rounding aside).
                "daily_surplus": daily_surplus,
                "coordinated_support": {
                    **getattr(self, "_coordinated_support_diag", {}),
                    "enabled": config.support.coordinated,
                    "forecast_mode": flows[0].support_mode if flows else "unknown",
                    "forecast_unserved_dc_wh": round(
                        sum(f.unserved_dc_wh for f in trajectory.flows), 2
                    ),
                    "psu48_power_source": (
                        "estimate"
                        if trajectory is result.estimated_trajectory
                        else inputs.psu48_supply.kind
                        if operating and inputs.psu48_supply
                        else "unknown"
                    ),
                    "manual_requests": dict(self._support_manual),
                    "migration": dict(self._support_migration),
                },
            }

        if (
            outlook is not None
            and outlook["status"] == "estimated"
            and result.estimated_trajectory is not None
        ):
            # The measurement may be revoked between plan publications.
            # Keep a matching conservative projection with no evidence credit.
            fallback = forecast_fields(
                result.trajectory,
                {
                    "status": "unqualified",
                    "reason": "supply_evidence_changed",
                },
            )
            projection = forecast_fields(
                result.estimated_trajectory,
                {
                    "status": "available",
                    "basis": "conditional",
                    "operating_forecast": True,
                    "end_at": dt_util.as_local(
                        datetime.fromtimestamp(outlook["end_at"], UTC)
                    ).isoformat(),
                    "end_soc": outlook["end_soc"],
                    "stop_reason": outlook["reason"],
                },
            )
            projection["_outlook_fallback"] = fallback
            for key in ("grid_import_kwh", "grid_export_kwh"):
                outlook[key] = projection[key]
        else:
            projection = forecast_fields(trajectory, soc_expectation)
        # F-REALIZED-SURPLUS: advance the measured day counters (export meter,
        # per-load energy counters, feed-in integral) against the fresh
        # per-day forecast, so the `realized` block below can mix Ist +
        # Restprognose. Runs every successful cycle; None without an export
        # meter (the key then stays absent — backend-compat).
        # Telemetry may already have booked newer meter readings while the
        # CPU worker ran. Account live readings at publication, not capture.
        published_at = dt_util.now()
        realized = self._update_realized_surplus(
            published_at, projection["daily_surplus"]
        )
        self._planned_feedin_delivered_wh = feedin_delivered_at_capture
        self._planned_appliance_signature = appliance_signature
        self.appliances.plan_updated(
            result, inputs, floor_guard, config, appliance_signature
        )

        scores = self.voltage_gate.outlook.scores
        if outlook is not None and outlook["status"] == "estimated":
            scores.record(
                projection["soc_forecast"],
                outlook,
                dt_util.utcnow().timestamp(),
                config.battery.capacity_wh,
            )
        return {
            "valid": True,
            "last_update": now,
            "outlook_validation": scores.report(),
            "plan_metadata": dict(self._plan_metadata),
            "inverter_control": self.inverter_control_snapshot(),
            # Publications can arrive during CPU work. Their age is measured
            # at publication of the result, not at the older plan-input time.
            "source_health": self.source_health_snapshot(dt_util.utcnow(), market_diag),
            "input_soc_percent": soc,
            "input_forecasts_kwh": forecasts,
            "soc_threshold_percent": threshold,
            "inverter_recommendation": recommendation,
            # G4 floor guard: surfaced for diagnostics and operator automations.
            "floor_guard_active": floor_guard,
            **projection,
            # F-REALIZED-SURPLUS: measured day counters + Ist/forecast mixes
            # (only with an export meter configured — see above).
            **({"realized": realized} if realized is not None else {}),
            # F-PREDRAIN diagnostics (docs/F-PREDRAIN.md §3.5) for the SOC-forecast
            # sensor (WP4): per-day PV source, the traded import, the stressed
            # reserve and the derived per-day PV-window end hours.
            "pv_source": dict(self._pv_source_by_day),
            # F-QUANTILE-BANDS R7: per-day band coverage of daylight slots, so
            # the maturing P10/P90 evidence is observable from the sensor.
            "quantile_coverage": self._quantile_coverage(inputs),
            "import_trade_used_wh": round(result.import_trade_used_wh, 1),
            "stressed_min_soc": (
                round(result.stressed_min_soc_percent, 2)
                if result.stressed_min_soc_percent is not None
                else None
            ),
            # F-NIGHT-RESCUE R7: end of the merge-bounded T* horizon (null =
            # full-horizon scan) — makes 04:13-class threshold jumps explicable.
            "threshold_horizon_end": (
                result.threshold_horizon_end.isoformat()
                if result.threshold_horizon_end is not None
                else None
            ),
            # Full-episode stressed export behind the T* terminal-credit ramp.
            # Unlike the horizon end this remains informative below 250 Wh.
            "threshold_merge_margin_wh": round(result.threshold_merge_margin_wh, 1),
            "pv_window_ends": dict(result.pv_window_ends),
            "feedin_decisions": [
                {"start": inputs.slots[i].start.isoformat(), "reason": reason}
                for i, reason in result.feedin_decisions
            ],
            "load_plans": load_plans,
            "cascade_plans": self.cascade_manager.payload(result, config, inputs.slots),
            # Detected appliance runs (washer, dishwasher, …) for the forecast
            # card: they already shape the AC consumption forecast but were
            # invisible on the card (operator request 2026-08-08). One block
            # per run: now -> now + remaining_hours, carrying the remaining
            # energy like a load slot's `wh`.
            "appliance_plans": [
                {
                    "name": self.entry.subentries[run.appliance_id].title,
                    "active": True,
                    "schedule": [
                        {
                            "start": local_now.isoformat(),
                            "end": (
                                local_now + timedelta(hours=run.remaining_hours)
                            ).isoformat(),
                            "wh": round(run.remaining_energy_wh, 1),
                        }
                    ],
                }
                for run in appliance_runs
                if run.appliance_id in self.entry.subentries
            ],
            "soc_outlook": outlook,
            "switching_schedule": [
                {
                    "start": interval.start.isoformat(),
                    "end": interval.end.isoformat(),
                    "inverter_on": interval.inverter_on,
                    "dc24_on": interval.support_dc24,
                    "dc48_on": interval.support_dc48,
                }
                for interval in switching_schedule(
                    inputs.slots, result.trajectory.flows
                )
            ],
            # Static planning context for the bundled forecast card
            "plan_params": {
                "battery_min_soc_percent": config.battery.soc_min_percent,
                "battery_max_soc_percent": config.battery.soc_max_percent,
                "inverter_min_soc_percent": config.control.inverter_min_soc_percent,
                "soc_buffer_percent": config.control.soc_buffer_percent,
            },
            # G4: while the floor guard is active an appliance start would run
            # grid-fed too — the advisory must not invite one.
            "appliance_windows": {
                k: (bool(v) and not floor_guard)
                for k, v in result.appliance_windows.items()
            },
            "support_dc24": self.support_active("dc24"),
            "support_dc48": self.support_active("dc48"),
            "support_dc24_mode": "manual" if self._support_manual["dc24"] else "auto",
            "support_dc48_mode": "manual" if self._support_manual["dc48"] else "auto",
            # F-FEEDIN R7: executor mode for the feed-in mode sensor (mirrors
            # the support mode keys above).
            "feedin_mode": (
                SUPPORT_MODE_MANUAL if self.feedin_manual() else SUPPORT_MODE_AUTO
            ),
            "support_dc48_controller": dict(self._dc48_ctrl_diag),
            "reserve": dict(self._reserve_diag),
            "live_ac": dict(self.live_ac.diagnostics),
            "load_grid_guard": grid_guard_diagnostic(self),
            "consumption_profile": profile_diag,
            "gate_calibration": self._gate_calibration_diag(config),
        }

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
        """Advance the persisted last reading of a kWh energy counter and
        return the plausible Wh delta since the previous reading, else None.

        Jump filter (operator decision 7): negative deltas (counter reset /
        telemetry glitch) and deltas above the plausibility cap are dropped —
        but the reading STILL advances either way, otherwise a single bad
        jump would poison every later delta (the inflated baseline would keep
        producing huge deltas forever). The cap is REALIZED_JUMP_MAX_FACTOR x
        planning power x elapsed hours, where the elapsed time is measured
        since the reading's VALUE last changed — NOT since our last read: a
        coarse counter (the Fritz!Powerline publishes in ~0.1 kWh chunks) sits
        unchanged for many cycles and then delivers the whole accrual window in
        one delta, so a per-read elapsed would false-positive on every
        legitimate chunk. EVERY caller passes a power — including the export
        meter, which used to fall back to the flat absolute cap and therefore
        discarded a whole legitimate accrual after any cycle gap (planner
        failure, HA restart); since the baseline advances anyway, that energy
        was lost forever (review 2026-08-03). The absolute REALIZED_JUMP_MAX_WH
        now only covers a reading restored from the store, which carries no
        timestamp and thus no elapsed time.

        The reading is scaled by the counter's OWN unit (`_energy_unit_factor`)
        instead of assuming kWh: the options-flow selector filters by device
        class only, so a Wh-unit counter is a valid pick and would otherwise be
        read 1000x too large — every delta swallowed by the filter, all realized
        sensors stuck at 0 with nothing but a DEBUG line (review 2026-08-03).

        While the sensor is unavailable/unknown nothing is booked and the
        next valid state RE-LEARNS the baseline instead of dumping the outage
        gap as one delta.
        """
        readings: dict[str, float] = self._realized["last_readings"]
        value = self._read_float(entity_id)
        if value is None:
            if entity_id in readings:
                self._realized_relearn.add(entity_id)
            return None
        last = readings.get(entity_id)
        if (
            last is None
            or not math.isfinite(last)
            or entity_id in self._realized_relearn
        ):
            # First ever reading, or the first valid state after a dropout:
            # baseline only, no delta.
            readings[entity_id] = value
            self._realized_relearn.discard(entity_id)
            self._realized_last_ts[entity_id] = now
            return None
        if value == last:
            # No new energy: keep the accrual window open (see the docstring
            # — the window anchors the jump cap of the NEXT change).
            return None
        last_ts = self._realized_last_ts.get(entity_id)
        delta_wh = (value - last) * self._energy_unit_factor(entity_id)
        readings[entity_id] = value
        self._realized_last_ts[entity_id] = now
        if delta_wh < 0.0:
            # Counter reset or telemetry backwards jump: dropped (a monotone
            # counter never legitimately decreases).
            return None
        cap = REALIZED_JUMP_MAX_WH
        if power_w and last_ts is not None:
            elapsed_h = (now - last_ts).total_seconds() / 3600.0
            cap = REALIZED_JUMP_MAX_FACTOR * power_w * elapsed_h
        if delta_wh > cap:
            _LOGGER.debug(
                "Realized surplus: dropping implausible counter jump of %s"
                " (+%.0f Wh, cap %.0f Wh)",
                entity_id,
                delta_wh,
                cap,
            )
            return None
        return delta_wh

    def _update_realized_surplus(
        self, now: datetime, daily: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Advance the realized (measured) surplus accounting and return the
        `realized` data block, or None when no export meter is configured
        (backend-compat: the key stays absent and everything behaves as
        before).

        Runs near the daily-breakdown assembly so the fresh per-day FORECAST
        values (`daily`) are in scope: the today values mix realized
        (measurement so far) + forecast for the rest of the day, tomorrow is
        pure forecast (operator decisions 1/4/5). The counters themselves are
        always maintained and persisted (even without an export meter — the
        feed-in integral lives here since F-REALIZED-SURPLUS).
        """
        today = now.date()
        state = self._realized
        # Day rollover by LOCAL date (decision 8): the day counters restart
        # at 0; the last readings carry over as the new day's baseline, so
        # midnight itself never shows up as a counter jump.
        if state["date"] != today.isoformat():
            state["date"] = today.isoformat()
            state["lost_wh"] = 0.0
            state["prevented_wh"] = 0.0
            state["feedin_wh"] = 0.0

        changed = False
        external_delta_wh = 0.0
        prevented_delta_wh = 0.0
        for subentry_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_LOAD:
                continue
            # Jump-filter cap power: the learned planning power wins (it is
            # what the load really draws), the nominal power is the fallback.
            power_w = self._load_learned_power_w.get(subentry_id) or float(
                subentry.data.get(CONF_LOAD_POWER_W, 0.0)
            )
            energy_entity = subentry.data.get(CONF_LOAD_ENERGY_ENTITY)
            if energy_entity:
                delta = self._counter_delta(energy_entity, power_w or None, now)
                if delta is None:
                    continue
                changed = True
                # Prevented realized (decision 5): the real energy of EVERY
                # load with an energy counter.
                prevented_delta_wh += delta
                if not bool(subentry.data.get(CONF_LOAD_IN_HOUSE, True)):
                    # External load (decision 3): fed THROUGH the export
                    # measuring node, so its consumption sits falsely in the
                    # export counter and is subtracted below.
                    external_delta_wh += delta
            else:
                # No energy counter: estimate from the EXISTING runtime
                # counter's delta x planning power instead of running a
                # second runtime integrator. The checkpoint is in-memory; a
                # restart re-arms it (the first delta after a restart is 0,
                # the same bounded loss as the runtime cursor itself).
                runtime_s = self._load_runtime_seconds.get(subentry_id, 0.0)
                base = self._realized_runtime_base.get(subentry_id)
                self._realized_runtime_base[subentry_id] = runtime_s
                if base is not None and runtime_s > base:
                    prevented_delta_wh += (runtime_s - base) / 3600.0 * power_w
                    changed = True
        state["prevented_wh"] += prevented_delta_wh

        export_entity = self.raw_config.get(CONF_EXPORT_METER_ENTITY)
        if export_entity:
            # Cap power of the export meter: the plant can never export more
            # than its PV peak (feed-in is passthrough, the battery is never
            # discharged to the grid), so the jump filter scales with elapsed
            # time like every load counter instead of falling back to the flat
            # absolute floor — which used to discard a whole legitimate
            # accrual after any cycle gap (review 2026-08-03).
            export_delta = self._counter_delta(
                export_entity, float(self.raw_config["pv_max_power_w"]), now
            )
            # Corrected export (decisions 3/4): export counter minus the real
            # consumption of the external loads fed through it. The correction
            # is CARRIED FORWARD as a debt instead of being clamped away: a
            # coarse load counter delivers ~0.1 kWh in one chunk while the
            # export meter advances a few Wh per cycle, so a per-cycle clamp
            # discarded almost the entire correction and the artefact this
            # exists to remove survived (review 2026-08-03). A load delta
            # arriving on a cycle where the export meter did not move is debt
            # too, not a loss.
            pending = external_delta_wh + state["external_debt_wh"]
            if export_delta is None:
                if pending != state["external_debt_wh"]:
                    state["external_debt_wh"] = pending
                    changed = True
            else:
                corr = export_delta - pending
                state["external_debt_wh"] = max(0.0, -corr)
                corr = max(0.0, corr)
                # Early feed-in (F-FEEDIN) counts as lost here — consistent
                # with the planner — and is additionally counted separately
                # below.
                state["lost_wh"] += corr
                state["true_export_total_wh"] += corr
                changed = True
        elif external_delta_wh:
            # No export meter: nothing to correct, so no debt may accumulate.
            state["external_debt_wh"] = 0.0

        # Realized early feed-in (decision 6): bridge the executor's
        # delivered-Wh integral (advanced in _apply_feedin via _feedin_tick,
        # just before this runs) into the persisted counters — the same-day
        # value only.
        delivered = self._feedin_delivered
        feedin_wh = (
            delivered[1] if delivered is not None and delivered[0] == today else 0.0
        )
        if feedin_wh != state["feedin_wh"]:
            state["feedin_wh"] = feedin_wh
            changed = True

        if changed:
            self._save_persistent_state()

        if not export_entity:
            return None
        return self._realized_forecast(today, daily)

    def _realized_forecast(
        self, today: date, daily: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Mix a projection with the same already-booked meter readings."""
        state = self._realized
        by_date = {entry["date"]: entry for entry in daily}
        today_fc = by_date.get(today.isoformat(), {})
        tomorrow_fc = by_date.get((today + timedelta(days=1)).isoformat(), {})
        lost_realized = state["lost_wh"] / 1000.0
        prevented_realized = state["prevented_wh"] / 1000.0
        return {
            "date": today.isoformat(),
            "lost_surplus_realized_kwh": round(lost_realized, 3),
            "lost_surplus_today_kwh": round(
                lost_realized + today_fc.get("lost_surplus_kwh", 0.0), 3
            ),
            "lost_surplus_tomorrow_kwh": tomorrow_fc.get("lost_surplus_kwh", 0.0),
            "prevented_export_realized_kwh": round(prevented_realized, 3),
            "prevented_export_today_kwh": round(
                prevented_realized + today_fc.get("prevented_export_kwh", 0.0), 3
            ),
            "prevented_export_tomorrow_kwh": tomorrow_fc.get(
                "prevented_export_kwh", 0.0
            ),
            "early_feed_in_realized_kwh": round(state["feedin_wh"] / 1000.0, 3),
            "true_export_total_kwh": round(state["true_export_total_wh"] / 1000.0, 3),
        }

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
                or now - self._last_inverter_switch >= interval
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
                if cmd is not None and cmd[0] and dt_util.now() - cmd[1] < grace:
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
            invalid_for = now - self._dc48_invalid_since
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
            held = now - self._dc48_below_since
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
            held = now - self._dc48_above_since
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
        if self._feedin_switch_on == on:
            return
        self._feedin_switch_on = on
        _LOGGER.info("Early feed-in runtime switch turned %s", "on" if on else "off")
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
            self._support_handover_revision += 1
            self._support_handover_changes[key] = self._support_handover_revision
            self._save_persistent_state()
        self.async_update_listeners()
        await self.async_request_refresh()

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
        # F-CASCADE-STORAGE final physical boundary (live 2026-09-01): the
        # normal load-ID guards correctly exclude cascade members, yet the
        # live Root still received a generic OFF every ~10 s while the cascade
        # remained in waking_members.  Entity ownership is the invariant that
        # matters physically.  Re-resolve it immediately before every service
        # call, and require CascadeManager to present the owning cascade ID.
        # This also fail-closes support/calibration/stale detached paths if a
        # future refactor accidentally points them at a cascade actor.
        if any(
            self.support_handed_over(key)
            and entity_id in self.support_handover_binding(key)
            for key in self._support_manual
        ):
            return False
        if entity_id in self.released_load_actors():
            return False
        if (
            actor_owner
            and self.cascade_manager.member_control_released(actor_owner)
            and turn_on
        ):
            return False
        claims = actor_claims(self.raw_config, self.entry.subentries)
        normalized_owner = (
            "cascade:" + actor_owner
            if actor_owner is not None
            and actor_owner in self.entry.subentries
            and self.entry.subentries[actor_owner].subentry_type
            == SUBENTRY_TYPE_CASCADE
            else actor_owner
        )
        if not command_allowed(claims, entity_id, turn_on, normalized_owner):
            _LOGGER.warning(
                "Blocked actor request for %s (owner=%s)", entity_id, actor_owner
            )
            return False
        reserved_by = self.cascade_manager.actor_owner(entity_id)
        if (
            reserved_by is not None
            and actor_owner not in (reserved_by, COLLISION_OWNER)
            and not (
                actor_owner == SUPPLY_OWNER
                and SUPPLY_OWNER in claims.get(entity_id, ())
            )
        ):
            warning_key = (entity_id, actor_owner, turn_on)
            if warning_key not in self._cascade_actor_block_warned:
                self._cascade_actor_block_warned.add(warning_key)
                _LOGGER.warning(
                    "Blocked non-owner switch request for cascade actor %s"
                    " (owner=%s, caller=%s, requested=%s)",
                    entity_id,
                    reserved_by,
                    actor_owner or "generic",
                    "ON" if turn_on else "OFF",
                )
            else:
                _LOGGER.debug(
                    "Repeated non-owner request remains blocked for cascade actor %s",
                    entity_id,
                )
            return False
        if not turn_on and actor_owner and actor_owner.startswith("load:"):
            load_id = actor_owner.removeprefix("load:")
            sub = self.entry.subentries.get(load_id)
            if sub is None:
                return False
            if sub.data.get(
                CONF_LOAD_CONTROL_SWITCH
            ) == entity_id and not input_off_allowed(self, load_id):
                return False
        return True

    async def _cancel_unsent_rail_off(
        self, entity_id: str, context_id: str, previous: ActorRequest | None
    ) -> None:
        if previous is not None and previous.knx_on_retried:
            self._supply_actor_requests[entity_id] = previous
        else:
            self._supply_actor_requests.pop(entity_id, None)
        self.source_phases.cancel_request(entity_id)
        # A delayed cleanup could make a never-sent command survive restart.
        try:
            cancelled = await self._store.async_cancel_rail_off(
                entity_id, context_id, self._persistent_payload
            )
        except Exception:
            _LOGGER.exception("Could not cancel the pending 24 V OFF")
            cancelled = False
        if not cancelled:
            _LOGGER.error("24 V OFF cancellation is not durable for %s", entity_id)
            self._save_persistent_state()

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
        if not self._switch_entity_owned(entity_id, turn_on, actor_owner):
            return False
        service = "turn_on" if turn_on else "turn_off"
        service_domain = "homeassistant"
        native_rail_off = False
        supply_request = None
        previous = None
        retry_unmet = None
        rail_actor = actor_owner == SUPPLY_OWNER and self.rail_feedback.is_rail_actor(
            entity_id
        )
        if actor_owner == SUPPLY_OWNER and (
            self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
            or (
                rail_actor
                and self.raw_config.get(CONF_DCDC_SWITCH)
                and self.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
            )
        ):
            if (
                not turn_on
                and entity_id == self.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
                and self._unconfirmed_dcdc_off
            ):
                reconcile_supply_feedback(self, self.raw_config.get(CONF_DCDC_SWITCH))
                if self._unconfirmed_dcdc_off:
                    return False
            reconcile_supply_feedback(self, entity_id)
            if (
                not turn_on
                and entity_id == self.raw_config.get(CONF_DCDC_SWITCH)
                and self._unconfirmed_dcdc_off
            ):
                return self._entity_tristate(entity_id) is False
            if (
                turn_on
                and entity_id == self.raw_config.get(CONF_DCDC_SWITCH)
                and self._unconfirmed_dcdc_off
                and self.rail_feedback.binding(entity_id)
            ):
                return False
            previous = self._supply_actor_requests.get(entity_id)
            if (
                previous is not None
                and previous.knx_on_retried
                and not turn_on
                and may_dispatch is None
            ):
                return False
            retry_unmet = (
                previous
                if previous is not None and previous.state == "on_unmet"
                else None
            )
            if retry_unmet is not None:
                if not turn_on:
                    # Current policy can use an observed OFF without a new
                    # command that could later interrupt a handback.
                    return self._entity_tristate(entity_id) is False
                if not self.rail_feedback.knx_dcdc_on_unmet(
                    entity_id, retry_unmet.requested_at
                ):
                    return False
            retry_dcdc_off = False
            if previous is not None and previous.state not in ("confirmed", "on_unmet"):
                # An accepted request can reach a relay after HA returns.
                # Never let one confirmation discharge two issued commands.
                if not (
                    previous.state == "service_failed"
                    and not previous.desired
                    and not turn_on
                    and entity_id == self.raw_config.get(CONF_DCDC_SWITCH)
                    and self._reserve_grid_available() is True
                    and not self._unconfirmed_dcdc_off
                    and not self.rail_feedback.binding(entity_id)
                ):
                    return previous.state == "pending" and previous.desired is turn_on
                # The verified grid-return path can retry a failed DC/DC OFF
                # with the PSU still supplying the rail. A later handover
                # still requires separate feedback for both attempts.
                self._unconfirmed_dcdc_off.add(previous.context_id or "")
                retry_dcdc_off = True
            state = self.hass.states.get(entity_id)
            if (
                state is not None
                and not state.attributes.get("assumed_state")
                and self._entity_tristate(entity_id) is turn_on
            ):
                return True
            context = context or Context()
            if retry_dcdc_off:
                self._unconfirmed_dcdc_off.add(context.id)
            supply_request = ActorRequest(
                turn_on,
                dt_util.now(),
                context_id=context.id,
                knx_on_retried=retry_unmet is not None
                or bool(previous and previous.knx_on_retried),
            )
            if turn_on and self.rail_feedback.is_coordinated_knx_dcdc(entity_id):
                supply_request.state = "dispatching_on"
            self._supply_actor_requests[entity_id] = supply_request
            self._save_persistent_state()
            self.source_phases.requested(entity_id, turn_on)
            if retry_unmet is not None:
                try:
                    durable = await self._store.async_book_knx_on_retry(
                        entity_id, context.id, self._persistent_payload
                    )
                except Exception:
                    _LOGGER.exception("Could not persist the repeated KNX ON")
                    durable = False
                if not durable or not self.rail_feedback.knx_dcdc_on_unmet(
                    entity_id, retry_unmet.requested_at
                ):
                    self._supply_actor_requests[entity_id] = retry_unmet
                    self.source_phases.cancel_request(entity_id)
                    self._save_persistent_state()
                    return False
                supply_request.requested_at = dt_util.now()
            if not turn_on and rail_actor and self.rail_feedback.binding(entity_id):
                supply_request.state = "booked"
                # Book OFF durably before dispatch. Otherwise a hard restart
                # could reuse an ON report while the old OFF is still in transit.
                try:
                    durable = await self._store.async_book_rail_off(
                        entity_id, context.id, self._persistent_payload
                    )
                except asyncio.CancelledError:
                    await self._cancel_unsent_rail_off(entity_id, context.id, previous)
                    raise
                except Exception:
                    _LOGGER.exception("Could not persist the pending 24 V OFF")
                    durable = False
                report = (
                    self.rail_feedback.report(entity_id)
                    if supply_request.knx_on_retried
                    else None
                )
                can_send = not supply_request.knx_on_retried or (
                    report is not None and report[0]
                )
                native_rail_off = may_dispatch is not None
                if native_rail_off:
                    # The generic forwarder yields before the actual actor
                    # service accepts OFF. Use the guarded dispatch directly.
                    service_domain = entity_id.partition(".")[0]
                if (
                    not durable
                    or not can_send
                    or self._actuation_shutdown
                    or (
                        native_rail_off
                        and not self.hass.services.has_service(service_domain, service)
                    )
                    or not self._switch_entity_owned(entity_id, turn_on, actor_owner)
                    or (may_dispatch is not None and not may_dispatch())
                ):
                    await self._cancel_unsent_rail_off(entity_id, context.id, previous)
                    return False
                supply_request.state = "pending"
                supply_request.requested_at = dt_util.now()
                # A restored request never has this same-process ON witness.
                supply_request.sent = supply_request.knx_on_retried
        recorder = getattr(self, "operation_recorder", None)
        request = (
            recorder.event(
                "command_requested",
                {
                    "entity_id": entity_id,
                    "service": service,
                    "owner": actor_owner,
                    **recorder.command_context(),
                },
            )
            if recorder
            else None
        )
        if (
            grid_stop is not None
            and not turn_on
            and actor_owner is not None
            and actor_owner.startswith("load:")
        ):
            record_grid_stop(self, grid_stop, actor_owner.removeprefix("load:"))
        try:
            await self.hass.services.async_call(
                service_domain,
                service,
                {"entity_id": entity_id},
                blocking=True,
                context=context,
            )
        except Exception as err:
            _LOGGER.error("%s failed for %s: %s", service, entity_id, err)
            if supply_request is not None and supply_request.state in (
                "pending",
                "dispatching_on",
            ):
                if isinstance(err, ServiceNotFound) and not native_rail_off:
                    # The service registry rejected the dispatch before a
                    # relay could receive it. A later cycle may try again.
                    if previous is not None and (
                        retry_unmet is not None or previous.knx_on_retried
                    ):
                        self._supply_actor_requests[entity_id] = previous
                        self._save_persistent_state()
                    else:
                        self._supply_actor_requests.pop(entity_id, None)
                    if supply_request.context_id:
                        self._unconfirmed_dcdc_off.discard(supply_request.context_id)
                    self.source_phases.cancel_request(entity_id)
                else:
                    supply_request.state = "service_failed"
            if recorder:
                recorder.event(
                    "command_result",
                    {
                        "request": request,
                        "entity_id": entity_id,
                        "success": False,
                        "error": type(err).__name__,
                    },
                )
            return False
        except asyncio.CancelledError:
            if supply_request is not None and supply_request.state in (
                "pending",
                "dispatching_on",
            ):
                supply_request.state = "service_failed"
            if recorder:
                recorder.event(
                    "command_cancelled", {"request": request, "entity_id": entity_id}
                )
            raise
        if recorder:
            recorder.event(
                "command_result",
                {"request": request, "entity_id": entity_id, "success": True},
            )
        if supply_request is not None:
            if supply_request.state == "dispatching_on":
                supply_request.state = "pending"
            reconcile_supply_feedback(self)
        return True

    async def _set_number_value(
        self,
        entity_id: str,
        value: float,
        *,
        actor_owner: str | None = None,
        context: Context | None = None,
    ) -> bool:
        """Write a setpoint only after rechecking its current owner."""
        if entity_id in self.released_load_actors():
            return False
        if not command_allowed(
            actor_claims(self.raw_config, self.entry.subentries),
            entity_id,
            value != 0,
            actor_owner,
        ):
            _LOGGER.warning("Rejected conflicting setpoint command for %s", entity_id)
            return False
        recorder = getattr(self, "operation_recorder", None)
        request = (
            recorder.event(
                "command_requested",
                {
                    "entity_id": entity_id,
                    "service": "set_value",
                    "value": value,
                    **recorder.command_context(),
                },
            )
            if recorder
            else None
        )
        try:
            await self.hass.services.async_call(
                entity_id.partition(".")[0],
                "set_value",
                {"entity_id": entity_id, "value": value},
                blocking=True,
                context=context,
            )
        except Exception as err:
            _LOGGER.error("set_value failed for %s: %s", entity_id, err)
            if recorder:
                recorder.event(
                    "command_result",
                    {
                        "request": request,
                        "entity_id": entity_id,
                        "success": False,
                        "error": type(err).__name__,
                    },
                )
            return False
        except asyncio.CancelledError:
            if recorder:
                recorder.event(
                    "command_cancelled", {"request": request, "entity_id": entity_id}
                )
            raise
        if recorder:
            recorder.event(
                "command_result",
                {"request": request, "entity_id": entity_id, "success": True},
            )
        return True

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
        if may_start is not None and not may_start():
            return False

        if not dcdc_entity:
            # No switchable DC/DC configured: plain PSU toggle (parallel feed).
            return await self._switch_entity(
                psu_entity, activate, actor_owner=SUPPLY_OWNER
            )

        first_on, then_off = (
            (psu_entity, dcdc_entity) if activate else (dcdc_entity, psu_entity)
        )
        if not await self._switch_entity(first_on, True, actor_owner=SUPPLY_OWNER):
            return False
        if may_start is not None and not may_start():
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
        soc_entity = self.raw_config.get(CONF_SOC_ENTITY)
        soc_limits = tuple(
            float(self.raw_config[key])
            for key in (
                "battery_min_soc_percent",
                "inverter_min_soc_percent",
                CONF_SUPPORT_DC24_ACTIVATE_SOC,
                CONF_SUPPORT_DC24_RECOVERY_SOC,
            )
            if self.raw_config.get(key) is not None
        )

        def soc_region(state: State) -> tuple[bool, ...] | None:
            try:
                value = float(state.state)
            except ValueError:
                return None
            return (
                tuple(value <= bound for bound in soc_limits)
                if 0 <= value <= 100
                else None
            )

        target_feedback = self.rail_feedback.binding(first_on)
        target_is_knx = "@" in (target_feedback or "")
        target_entity = target_feedback or first_on
        guard_entities = {
            entity
            for entity in (
                target_entity,
                self.raw_config.get(CONF_RESERVE_GRID_ENTITY),
                self.raw_config.get(CONF_SOC_ENTITY),
            )
            if entity and "@" not in entity
        }
        guard_entities.add(first_on)
        inverter_limit = self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
        inverter_switch = self.raw_config.get(CONF_INVERTER_BLOCK_SWITCH)
        inverter_targets: dict[str, bool | float] = {}
        if require_inverter_block:
            if not inverter_limit:
                return False
            inverter_targets[inverter_limit] = 0.0
            if inverter_switch:
                inverter_targets[inverter_switch] = True
            guard_entities.update(inverter_targets)
        inverter_proofs = {
            entity: self.hass.states.get(entity) for entity in inverter_targets
        }
        if any(
            not _inverter_report_confirms(state, inverter_targets[entity])
            for entity, state in inverter_proofs.items()
        ):
            return False
        interrupted = False
        inverter_block_interrupted = False
        feedback_interrupted = False
        last_target_report = proof[1]
        last_target_state = (
            None if target_is_knx else self.hass.states.get(target_entity)
        )

        def observe_target(
            old: State,
            new: State,
            previous: datetime,
            reported: datetime,
        ) -> None:
            nonlocal feedback_interrupted, last_target_report, last_target_state
            if (
                old is not last_target_state
                or previous != last_target_report
                or not timedelta(0) <= reported - previous <= RAIL_REPORT_MAX_AGE
                or new.state != "on"
                or new.attributes.get("assumed_state")
                or new.attributes.get("restored")
            ):
                feedback_interrupted = True
                return
            last_target_report = reported
            last_target_state = new

        @callback
        def observe_target_report(event: Event[EventStateReportedData]) -> None:
            # Repeated reports update HA's state object in place. The event
            # preserves the exact times of this link even if it is queued.
            state = event.data["new_state"]
            observe_target(
                state,
                state,
                event.data["old_last_reported"],
                event.data["last_reported"],
            )

        @callback
        def observe_guard(event: Event[EventStateChangedData]) -> None:
            nonlocal interrupted, inverter_block_interrupted, feedback_interrupted
            old = event.data["old_state"]
            new = event.data["new_state"]
            entity = event.data["entity_id"]
            if entity in inverter_targets:
                if _inverter_report_confirms(new, inverter_targets[entity]):
                    inverter_proofs[entity] = new
                else:
                    inverter_block_interrupted = True
                return
            if not target_is_knx and entity == target_entity:
                if old is None or new is None:
                    feedback_interrupted = True
                else:
                    observe_target(old, new, old.last_reported, new.last_updated)
                return
            if entity == first_on and target_is_knx:
                if new is None or new.state not in ("on", "off"):
                    interrupted = True
                    self.rail_feedback.invalidate_connection(first_on)
                return
            if (
                event.data["entity_id"] == soc_entity
                and old is not None
                and new is not None
            ):
                interrupted |= soc_region(old) != soc_region(new) or (
                    may_remove is not None and not may_remove()
                )
                return
            interrupted |= (
                old is None
                or new is None
                or old.state != new.state
                or bool(old.attributes.get("assumed_state"))
                != bool(new.attributes.get("assumed_state"))
                or bool(old.attributes.get("restored"))
                != bool(new.attributes.get("restored"))
            )

        def may_dispatch() -> bool:
            nonlocal inverter_block_interrupted, feedback_interrupted
            # Identical reports preserve HA's state object. Any replacement
            # needs the matching event to prove validity and advance the proof.
            inverter_block_interrupted |= require_inverter_block and (
                self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY) != inverter_limit
                or self.raw_config.get(CONF_INVERTER_BLOCK_SWITCH) != inverter_switch
                or any(
                    self.hass.states.get(entity) is not witness
                    for entity, witness in inverter_proofs.items()
                )
            )
            current = self.rail_feedback.report(first_on)
            # KNX records continuity on each telegram. For HA entities the
            # latest report must already be part of the observed chain.
            if (
                current is None
                or not current[0]
                or self.rail_feedback.binding(first_on) != target_feedback
                or (
                    current[2] != proof[2]
                    if target_is_knx
                    else (
                        current[1] != last_target_report
                        or self.hass.states.get(target_entity) is not last_target_state
                    )
                )
            ):
                feedback_interrupted = True
                return False
            return (
                not interrupted
                and not inverter_block_interrupted
                and not feedback_interrupted
                and self._switch_entity_owned(first_on, True, SUPPLY_OWNER)
                and (may_remove is None or may_remove())
            )

        unsub = async_track_state_change_event(self.hass, guard_entities, observe_guard)
        unsub_report = (
            None
            if target_is_knx
            else async_track_state_report_event(
                self.hass, target_entity, observe_target_report
            )
        )
        try:
            await asyncio.sleep(delay_s)
            if not may_dispatch():
                return False
            if not await self._switch_entity(
                then_off,
                False,
                actor_owner=SUPPLY_OWNER,
                may_dispatch=may_dispatch,
            ):
                return False
        finally:
            unsub()
            if unsub_report is not None:
                unsub_report()
            if inverter_block_interrupted or feedback_interrupted:
                self._schedule_replan()
        pending_off = self._supply_actor_requests.get(then_off)
        return (
            self._entity_tristate(first_on) is True
            and self._entity_tristate(then_off) is False
            and (pending_off is None or pending_off.state in ("confirmed", "on_unmet"))
            and (may_remove is None or may_remove())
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
            or not 0 <= (dt_util.utcnow() - state.last_reported).total_seconds() <= 30
        ):
            return None
        value = state.state.lower()
        if value in ("on", "ac_input_1", "ac_input_2"):
            return True
        if value in ("off", "disconnected", "not_connected"):
            return False
        return None

    def _soc_permits_ac_release(self) -> bool:
        # A cached planning SOC cannot authorize a physical discharge. Use
        # the same live reading and age bound as protective source removal.
        entity = self.raw_config.get(CONF_SOC_ENTITY)
        state = self.hass.states.get(entity) if entity else None
        soc = self.voltage_gate._soc(dt_util.utcnow())
        return bool(
            state is not None
            and state.attributes.get("unit_of_measurement") in (None, "", "%")
            and not state.attributes.get("assumed_state")
            and not state.attributes.get("restored")
            and soc is not None
            and soc > float(self.raw_config["inverter_min_soc_percent"])
        )

    def _ac_release_block_reason(self) -> str | None:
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

        desired = {"dc24": result.support_dc24_now, "dc48": result.support_dc48_now}
        # Manual-mode PSUs (F-N2) are not ours to switch: pin desired to
        # the current state so no action is derived for them.
        for key, manual in self._support_manual.items():
            if manual:
                desired[key] = self._support_state[key]
        if desired == self._support_state:
            return
        interval = timedelta(seconds=config.control.min_switch_interval_s)
        if (
            self._last_support_switch is not None
            and now - self._last_support_switch < interval
        ):
            return

        self._last_support_switch = now
        # Per-key command record (direction + time): the basis for telling
        # a late-confirming device from a manual override (F-N2).
        for key in ("dc24", "dc48"):
            if (
                not self._support_manual[key]
                and desired[key] != self._support_state[key]
            ):
                self._last_support_cmd[key] = (desired[key], now)
                self._support_pending_confirm[key] = False
                self._support_pending_off[key] = not desired[key]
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
        if self.voltage_gate.coordinate_permission_valid(coordinate) and (
            pv_plan is None or self.pv_plan_evidence_valid(*pv_plan)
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
            dict(desired), self.voltage_gate.published_coordinate, pv_plan
        )

    async def _restore_legacy_source(
        self,
        key: str,
        was_on: bool,
        dcdc_was_on: bool | None,
        *,
        expected_bindings: tuple[str | None, str | None] | None = None,
    ) -> None:
        conf_key = (
            CONF_SUPPORT_DC24_SWITCH if key == "dc24" else CONF_SUPPORT_DC48_SWITCH
        )
        entity = self.raw_config.get(conf_key)
        dcdc = self.raw_config.get(CONF_DCDC_SWITCH) if key == "dc24" else None
        bindings = expected_bindings or (entity, dcdc)

        def owned() -> bool:
            return (
                not self._support_manual[key]
                and not self.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)
                and (
                    self.raw_config.get(conf_key),
                    self.raw_config.get(CONF_DCDC_SWITCH) if key == "dc24" else None,
                )
                == bindings
            )

        if not was_on or not entity or not owned():
            return
        if (
            key == "dc24"
            and dcdc_was_on is False
            and dcdc
            and self._entity_tristate(dcdc) is True
        ):
            if await self._sequence_dc24(
                True, entity, may_start=owned, may_remove=owned
            ):
                self._support_state[key] = True
            return
        if self._entity_tristate(entity) is not True and not await self._switch_entity(
            entity, True, actor_owner=SUPPLY_OWNER
        ):
            return
        if owned() and self._entity_tristate(entity) is True:
            self._support_state[key] = True

    async def _async_execute_support_switching(
        self,
        desired: dict[str, bool],
        coordinate: SocCoordinateSnapshot | None,
        pv_plan: tuple[SystemConfig, PlanInputs] | None,
    ) -> None:
        """Carry out the switching sequences with final live coordinate checks."""
        async with self._switch_lock:
            dc48_entity = self.raw_config.get(CONF_SUPPORT_DC48_SWITCH)
            if (
                dc48_entity
                and not self._support_manual["dc48"]
                and desired["dc48"] != self._support_state["dc48"]
                and self._legacy_support_permitted(
                    "dc48", desired["dc48"], coordinate, pv_plan
                )
            ):
                was_on = self._entity_tristate(dc48_entity) is True
                switched = await self._switch_entity(
                    dc48_entity, desired["dc48"], actor_owner=SUPPLY_OWNER
                )
                if self._support_manual["dc48"] or not self._legacy_support_permitted(
                    "dc48", desired["dc48"], coordinate, pv_plan
                ):
                    await self._restore_legacy_source(
                        "dc48", was_on, None, expected_bindings=(dc48_entity, None)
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

            dc24_entity = self.raw_config.get(CONF_SUPPORT_DC24_SWITCH)
            if (
                dc24_entity
                and not self._support_manual["dc24"]
                and desired["dc24"] != self._support_state["dc24"]
                and self._legacy_support_permitted(
                    "dc24", desired["dc24"], coordinate, pv_plan
                )
            ):
                was_on = self._entity_tristate(dc24_entity) is True
                dcdc = self.raw_config.get(CONF_DCDC_SWITCH)
                dcdc_was_on = self._entity_tristate(dcdc) if dcdc else None

                def permitted() -> bool:
                    return not self._support_manual[
                        "dc24"
                    ] and self._legacy_support_permitted(
                        "dc24", desired["dc24"], coordinate, pv_plan
                    )

                # _sequence_dc24's False covers BOTH failure classes the F7/U5
                # escalation counts: a failed service call AND an unconfirmed
                # make-before-break switchover.
                switched = await self._sequence_dc24(
                    desired["dc24"],
                    dc24_entity,
                    may_start=permitted,
                    may_remove=permitted,
                )
                if not permitted():
                    await self._restore_legacy_source(
                        "dc24",
                        was_on,
                        dcdc_was_on,
                        expected_bindings=(dc24_entity, dcdc),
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
            off_at = now + timedelta(minutes=max(1, off_min))
            self._load_run_deadline[load_id] = off_at
            self._arm_off_timer(load_id, off_at)

        deadline = self._load_run_deadline.get(load_id)
        if deadline is None:
            _anchor(min_runtime)  # OFF->ON edge: freeze the first run window
            return
        if now >= deadline and self._seamless_extension_ok(load_id, data):
            # F-SEAMLESS-RUNS: still booked at the boundary — re-anchor now,
            # no min_runtime floor (already served), `active` never dips.
            _anchor(1)
            return
        # Extension-ineligible fallback (FIX-5): re-anchor once the min_off
        # dwell (since the deadline) has elapsed.
        min_off = int(data.get(CONF_LOAD_MIN_OFF_MIN, min_runtime))
        if now >= deadline + timedelta(minutes=min_off):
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
        if start_blocked(self) or (
            sub is not None and not load_sources_available(self, sub.data)
        ):
            return False
        deadline = self._load_run_deadline.get(load_plan.load_id)
        return bool(load_plan.active_now) and (deadline is None or now < deadline)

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
        if now - off_time > timedelta(minutes=REC_FLICKER_CONTINUATION_MIN):
            return False
        recent = [
            t
            for t in self._load_flicker_hist.get(load_id, [])
            if now - t < timedelta(minutes=REC_FLICKER_PINGPONG_WINDOW_MIN)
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

        floor_guard = bool(self._floor_guard_active)
        # D-A8 stage 2: while the stale-data shed latch is active, every
        # controlled load is forced OFF dwell-exempt and nothing switches ON
        # (the G4 semantics). Normally unreachable — a successful update
        # releases the latch BEFORE this runs — but a latch restored from
        # persistence or set after this cycle's data was read must never see
        # a re-ON without valid data.
        decided_at = dt_util.utcnow()
        grid_observation = grid_guard_diagnostic(self, checked_at=decided_at)
        grid_guard = grid_observation["active"]
        grid_stop = (
            GridStopEvidence(decided_at, "plan", grid_observation)
            if grid_guard
            else None
        )
        force_off = floor_guard or self._stale_shed_active or grid_guard
        plans_by_id = {lp.load_id: lp for lp in result.load_plans}
        cascade_managed = self.cascade_manager.managed_load_ids()
        actions: list[LoadAction] = []
        for subentry_id, subentry in self.entry.subentries.items():
            if subentry.subentry_type != SUBENTRY_TYPE_LOAD or not self.load_bm_enabled(
                subentry_id
            ):
                continue
            data = subentry.data
            plan = plans_by_id.get(subentry_id)
            safety = self._load_safety_tasks.get(subentry_id)
            if safety is not None and not safety.done():
                continue
            if subentry_id in cascade_managed or (
                plan is not None and getattr(plan, "managed_by_cascade", False)
            ):
                # F-CASCADE-STORAGE: the central manager is the sole actor
                # owner. Compatibility recommendation entities remain present
                # but publish OFF with a managed_by_cascade marker.
                self._load_charging_active[subentry_id] = False
                self._load_run_deadline.pop(subentry_id, None)
                self._cancel_off_timer(subentry_id)
                continue
            if not data.get(CONF_LOAD_CONTROL_SWITCH):
                # Recommendation-only load: no switch to drive, but F-SUBHOUR R12
                # still needs a sub-hour cap so the published `active` (which the
                # operator's own automation follows) flips off at the deadline.
                self._maintain_recommendation_deadline(
                    subentry_id,
                    data,
                    plan if load_sources_available(self, data) else None,
                    now,
                    slot_durations,
                )
                continue
            if end_interrupted_load_run(self, subentry_id, data):
                self._save_persistent_state()
            current = self._charging_is_active(data)
            if current is None:
                # Entity dropout: keep the last known charging state.
                current = self._load_charging_active.get(subentry_id, False)
            self._load_charging_active[subentry_id] = current
            if self._load_power_calibration_id == subentry_id:
                # Explicit operator ownership: the bounded task below samples
                # this load outside the plan (and may knowingly buy grid power).
                # Every other load continues through the normal executor.
                self._load_run_deadline.pop(subentry_id, None)
                self._cancel_off_timer(subentry_id)
                continue
            if not force_off and not load_sources_available(self, data):
                queue_unavailable_load_stop(self, subentry_id, data)
                continue
            calibration_release = subentry_id in self._load_power_calibration_release
            active_now = bool(plan and plan.active_now)
            # F-PREDRAIN-BLOCK stability gate (R7): a pass-3 slot-0 only
            # starts an OFF load after the block held stable (plans + time
            # floor, see _update_predrain_block_evidence); a RUNNING load
            # keeps its plan flag — the gate never cuts a run mid-block, the
            # plan itself retracts the recommendation when the block vanishes.
            slot0_pass = (
                next(
                    (
                        pass_no
                        for start, _count, pass_no, _wh in getattr(
                            plan, "allocations", ()
                        )
                        if start == 0
                    ),
                    None,
                )
                if plan
                else None
            )
            if active_now and not current and slot0_pass == 3:
                active_now = subentry_id in self._predrain_block_stable
            # F-SUBHOUR (approach A) + F-RESIDUAL-TOPUP R7: once a load's frozen
            # sub-hour run deadline passes, force it OFF even if the plan still
            # wants it on — the booked partial-hour energy has been delivered.
            # Energy-limited loads are included as an UPPER CAP over their primary
            # level-driven target-SOC stop (R8): the fossibot integration serves
            # stale cached SOC with fresh timestamps, which would else hold the
            # plan active for the whole slot hour and deliver real_power × 1 h
            # against ~150 Wh of validated energy. The min_off dwell then blocks
            # an immediate re-on (duty-cycling).
            deadline = self._load_run_deadline.get(subentry_id)
            # V9a: the switch-action reason, derived from the anlass at the
            # decision point (the one INFO line the executor logs per confirmed
            # switch). Refined below for target-SOC / flicker-continuation.
            # F10 latch opportunistic hold: a latched load (F5 books 0 W, so the
            # plan never asks for it) is held ON while the surplus gates hold —
            # precedence over the deadline/quantum logic (but never over the G4
            # floor guard). A stale sub-hour deadline from an earlier normal run
            # (that then latched) is cleared so the held run is not force-offed;
            # the run ends only on a gate loss or the latch release.
            hold = self._latch_hold_ok(subentry_id, data, pv_power_w, shadow_active)
            if force_off:
                # G4 / stale-data shed: unsupervised operation is forbidden
                # — force OFF, block ON.
                desired = False
                reason = (
                    "G4 floor guard"
                    if floor_guard
                    else "stale-data load shed"
                    if self._stale_shed_active
                    else "measured grid import"
                )
            elif hold:
                desired = True
                reason = "latch hold"
                self._load_latch_hold.add(subentry_id)
                if subentry_id in self._load_run_deadline:
                    self._load_run_deadline.pop(subentry_id, None)
                    self._cancel_off_timer(subentry_id)
            elif current and deadline is not None and now >= deadline:
                # F-SEAMLESS-RUNS: THIS refresh's plan was recomputed with
                # fresh remaining/SOC data BEFORE switching runs. If it
                # re-booked a contiguous run starting now and the load is
                # extension-eligible, continue seamlessly — no OFF/ON relay
                # cycle, no compressor restart, no min_off pause. min_off is
                # thereby armed only by DELIBERATE deactivations (plan-off,
                # target stop, floor guard, deadline without re-booking) —
                # the operator's min_off semantics (2026-07-18).
                run_h = plan.active_run_hours(slot_durations) if plan else 0.0
                if (
                    active_now
                    and run_h > 0.0
                    and self._seamless_extension_ok(subentry_id, data)
                ):
                    off_at = now + timedelta(minutes=max(1, round(run_h * 60.0)))
                    self._load_run_deadline[subentry_id] = off_at
                    self._arm_off_timer(subentry_id, off_at)
                    # Persist the extended deadline in THIS cycle so a
                    # restart right after the boundary restores it.
                    self._save_persistent_state()
                    _LOGGER.info(
                        "Load %s: plan re-booked %.2f h at the run deadline —"
                        " extending seamlessly to %s",
                        subentry.title,
                        run_h,
                        off_at,
                    )
                    continue  # no OFF, no dwell stamp
                desired = False
                reason = "quantum end"
            else:
                desired = active_now
                reason = "plan slot" if active_now else "plan off"
            if desired == current:
                # A helper OFF is not proof that our input stop completed.
                # Retained ownership makes this cleanup safe for passthrough.
                plug = data[CONF_LOAD_CONTROL_SWITCH]
                if (
                    not desired
                    and data.get(CONF_LOAD_CHARGE_ENABLE)
                    and self._load_plug_owned.get(subentry_id, False)
                    and self._entity_tristate(plug) is True
                ):
                    actions.append(
                        LoadAction(
                            subentry_id,
                            dict(data),
                            False,
                            True,
                            reason="unfinished input stop",
                        )
                    )
                    continue
                if calibration_release:
                    if desired and plan is not None:
                        # The fresh plan keeps the already-running probe load:
                        # take it over seamlessly and restore the usual frozen
                        # run deadline that the calibration ON deliberately did
                        # not create.
                        run_h = plan.active_run_hours(slot_durations)
                        if run_h > 0.0:
                            off_min = max(
                                int(data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30)),
                                round(run_h * 60.0),
                            )
                            off_at = now + timedelta(minutes=off_min)
                            self._load_run_deadline[subentry_id] = off_at
                            self._arm_off_timer(subentry_id, off_at)
                    self._complete_power_calibration_release(subentry_id)
                # Orphan sweep (7-day live audit 2026-08-04): a gate left ON
                # while the load is NOT charging and shall not charge is
                # unreachable for every other path (desired == current here),
                # so without this sweep it would stay on forever — the live
                # gate sat orphaned for 3.4 days. The ON-path rollback in
                # _execute_load_switching prevents NEW orphans; this heals a
                # pre-existing one (and a failed rollback) within a cycle.
                # LOAD_CONTROL.md §3: the gate may only be on while charging,
                # so the OFF is always safe — and dwell-exempt like G1 (the
                # gate switches no load-current path worth protecting). A
                # failing OFF simply re-queues next cycle (bounded log via
                # _switch_entity's ERROR, and the state IS broken then).
                enable_entity = data.get(CONF_LOAD_CHARGE_ENABLE)
                if not desired and enable_entity and self._entity_is_on(enable_entity):
                    actions.append(
                        LoadAction(
                            subentry_id,
                            dict(data),
                            False,
                            self._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH]),
                            0.0,
                            False,  # a safety cleanup never seeds a flicker window
                            "orphaned enable cleanup",
                        )
                    )
                continue
            # Split dwell (R14): ON->OFF is gated by the minimum ON time
            # (min_runtime), OFF->ON by the minimum OFF time (min_off) — the
            # latter protects compressor loads from short-cycling.
            if current:  # pending switch OFF
                dwell_min = int(data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30))
                # F8: only a RECOMMENDATION-driven stop (the plan flickered /
                # the deadline expired without a re-booking) is a flicker
                # continuation candidate. A G4 floor-guard or G1 target-SOC
                # stop is deliberate — it keeps the full min_off, and the
                # continuation window must NOT undercut it (a G4 stop resuming
                # within 5 min would else re-run the load grid-fed).
                flicker_eligible = True
                if force_off:
                    # G4 / stale-data shed: the safety OFF is dwell-EXEMPT —
                    # every dwell minute runs the load grid-fed/unsupervised
                    # (the 06:21 incident lost ~10 min × 432 W exactly to
                    # this hold). The confirmed switch still stamps the dwell
                    # timestamp, so min_off fully gates the later re-on
                    # (compressor protection).
                    dwell_min = 0
                    flicker_eligible = False
                elif calibration_release:
                    # Releasing a bounded manual probe is not a plan flicker;
                    # its short duration must not be amplified to min_runtime.
                    dwell_min = 0
                    flicker_eligible = False
                    reason = "power calibration complete"
                elif subentry_id in self._load_latch_hold:
                    # F10: a gate-loss stop that ends a latch hold is NOT a
                    # recommendation-driven flap — it must not seed an F8
                    # flicker continuation (which would waive min_off for a
                    # following ON). Full min_runtime still gates this OFF, and
                    # a later re-hold is normally min_off-gated.
                    flicker_eligible = False
                # F-EXECUTOR-GUARDS G1 (R1-R3): a target-SOC stop of an
                # energy-limited load with a charge-enable gate is dwell-
                # EXEMPT. min_runtime protects relays/compressors from short
                # cycling, but the enable gate switches no load current path
                # mechanically worth protecting (the plug — if switched at
                # all — switches currentless in the ordered OFF branch), while
                # every dwell minute overshoots the target at real power
                # (~250 Wh in 30 min at ~505 W, landing at ~95 % for a 90 %
                # target). Plug-only loads keep the full dwell (the plug relay
                # is exactly what min_runtime protects); an absent SOC reading
                # keeps it too (conservative). The confirmed switch still
                # stamps the dwell timestamp, so min_off fully gates a re-on:
                # a SOC hovering at the target cannot flap the switch (R2).
                if data.get(CONF_LOAD_ENERGY_LIMITED) and data.get(
                    CONF_LOAD_CHARGE_ENABLE
                ):
                    soc = (
                        self._read_float(data[CONF_LOAD_SOC_ENTITY])
                        if data.get(CONF_LOAD_SOC_ENTITY)
                        else None
                    )
                    target = float(data.get(CONF_LOAD_TARGET_SOC, 100.0))
                    if soc is not None and soc >= target:
                        dwell_min = 0
                        flicker_eligible = False
                        if reason == "plan off":
                            reason = "target SOC reached"
            else:  # pending switch ON
                flicker_eligible = False
                dwell_min = int(
                    data.get(
                        CONF_LOAD_MIN_OFF_MIN,
                        data.get(CONF_LOAD_MIN_RUNTIME_MIN, 30),
                    )
                )
                if calibration_release:
                    dwell_min = 0
                    reason = "power calibration plan takeover"
                # F8 flicker continuation: a short plan flicker at a slot/
                # quantum boundary (the recommendation drops for seconds-to-
                # minutes and returns) would else be amplified into a full
                # min_off pause. If the last stop was a recommendation-driven
                # off (flicker_eligible, tracked in _load_last_off) and the
                # recommendation returned within REC_FLICKER_CONTINUATION_MIN,
                # treat this ON as a continuation of the same run and waive
                # min_off — subject to a ping-pong cap so min_off still guards
                # a genuinely flapping plan from short-cycling a compressor.
                off_info = self._load_last_off.get(subentry_id)
                if (
                    off_info is not None
                    and off_info[1]
                    and self._flicker_continuation_ok(subentry_id, now, off_info[0])
                ):
                    dwell_min = 0
                    reason = f"{reason} (flicker continuation)"
            last = self._last_load_switch.get(subentry_id)
            if last is not None and now - last < timedelta(minutes=dwell_min):
                continue
            # The dwell timestamp is stamped only on a CONFIRMED switch inside
            # the executor — not here — so a failed actuation does not consume
            # the dwell window and block an immediate retry (review #11).
            plug_was_on = self._entity_is_on(data[CONF_LOAD_CONTROL_SWITCH])
            # The planned contiguous run (h) lets the ON path freeze a deadline.
            run_h = plan.active_run_hours(slot_durations) if plan else 0.0
            actions.append(
                LoadAction(
                    subentry_id,
                    dict(data),
                    desired,
                    plug_was_on,
                    run_h,
                    flicker_eligible,
                    reason,
                    pv_plan=pv_plan if desired else None,
                    grid_stop=grid_stop if reason == "measured grid import" else None,
                )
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
        await self.cascade_manager.async_safety_off_active(reason, now)
        managed = self.cascade_manager.managed_load_ids()
        actions = []
        for load_id, subentry in self.entry.subentries.items():
            data = subentry.data
            plug = data.get(CONF_LOAD_CONTROL_SWITCH)
            if (
                subentry.subentry_type != SUBENTRY_TYPE_LOAD
                or not plug
                or load_id in managed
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
                )
            )
        self._save_persistent_state()
        if actions:
            await self._execute_load_switching(actions, now)
        for action in actions:
            if self._charging_is_active(
                action.data
            ) is False and not self._load_plug_owned.get(action.load_id, False):
                self._stale_shed_pending.discard(action.load_id)
        self._save_persistent_state()

    # ------------------------------------------------------------------
    # F-FEEDIN early grid feed-in executor (docs/F-FEEDIN.md)
    # ------------------------------------------------------------------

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
        value = self._read_power_w(state.entity_id)
        return FEEDIN_SETPOINT_EXPORT_SIGN * value if value is not None else None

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
        today = now.date()
        state = self._feedin_delivered
        if state is not None and now <= state[2]:
            # CPU planning can finish with a capture from before a live tick,
            # including before midnight. Never reset or rewind that integral.
            return state[1]
        if state is None or state[0] != today:
            self._feedin_delivered = (today, 0.0, now)
            return 0.0
        day, wh, tick = state
        wh += applied_w * (now - tick).total_seconds() / 3600.0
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
        entities = self._feedin_entities()
        if entities is None:
            return
        entity_id = entities[0]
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
            and now - self._feedin_last_write_at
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
        entities = self._feedin_entities()
        if entities is not None and not self._recover_feedin_startup_binding(
            dt_util.now()
        ):
            entity_id = entities[0]
            state = self.hass.states.get(entity_id)
            actual = self._feedin_actual_power_w(state)
            if (
                actual is None
                or abs(actual) > 0.5
                or self._feedin_open_exports
                or self._feedin_write_pending
                or (self._feedin_task is not None and not self._feedin_task.done())
            ):
                self._latch_feedin_stop(entity_id, reason)
        self._queue_feedin_stop()

    def _check_live_feedin_stop(self, soc: float | None) -> None:
        if self._feedin_entities() is not None and (
            reason := self._feedin_protection_reason(soc)
        ):
            self._request_feedin_stop(reason)
        else:
            self._queue_feedin_stop()

    async def _settle_feedin_stop(self) -> bool:
        """Called under the switch lock, after the older service returns."""
        tried: set[str] = set()
        while stop := next(
            (
                stop
                for stop in self._pending_feedin_stops()
                if stop.entity_id not in tried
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
        if abs(actual) > 0.5 or (
            stop.needs_zero_report
            and (not pending or entity_id not in self._feedin_zero_contexts)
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
        if actual is None or abs(actual) > 0.5:
            return
        was_owned = self._feedin_owned_entity == stop.entity_id
        if was_owned:
            self._feedin_owned_entity = None
        if stop.entity_id == self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY):
            self._feedin_last_written_w = 0.0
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
        """Decision phase of the feed-in executor (F-FEEDIN R9/R10; two-phase
        like _apply_load_switching).

        desired base = the plan's slot-0 feed-in power, gated on: feature
        enabled, runtime switch on and live SOC above `min_soc` (manual mode
        returns earlier and never reaches a write). The G4 floor guard and the
        D-A8 stale shed force 0 dwell-exempt — an unsupervised export must not
        keep running (same argument as the load force-off).

        On top of the plan value the EVENT-DRIVEN trim runs: this pass fires
        on every tracked battery-power update (debounced fast update), not just on
        the 5-min poll. Battery-power convention: positive = charging
        (requirement 1).
        """
        entities = self._feedin_entities()
        if entities is None:
            return
        if self._recover_feedin_startup_binding(now):
            return
        if self.feedin_manual():
            return  # R7: the operator owns the setpoint — never write
        today_only = inputs is not None and result.feedin_current_day_proven
        if inputs is not None and not self.pv_plan_evidence_valid(
            config, inputs, today_only=today_only
        ):
            await self._feedin_force_zero("PV forecast evidence lost before feed-in")
            return
        params = config.feedin
        if reason := self._feedin_protection_reason(soc):
            await self._feedin_force_zero(reason)
            return
        if self._pending_feedin_stops():
            self._queue_feedin_stop()
            return
        plan_w = result.feedin_schedule_w[0] if result.feedin_schedule_w else 0.0
        if plan_w <= 0.0 and (
            self._feedin_open_exports
            or (self._feedin_task is not None and not self._feedin_task.done())
        ):
            await self._feedin_force_zero("plan slot")
            return
        if self._feedin_entity_export_open(entities[0]):
            return
        if self._feedin_task is not None and not self._feedin_task.done():
            return
        current = self._feedin_read_power_w()
        if current is None:
            # Entity dropout: steer against the last value we wrote.
            current = self._feedin_last_written_w
        # Advance the delivered-energy integral (the realized accounting and
        # sensor 7 read it). Its value is deliberately NOT used as a trim cap —
        # see the upward-trim branch.
        self._feedin_tick(now)
        # R16 stability trace: one sample of the plan's slot-0 value per pass,
        # pruned to the sliding window (cadence-free: debounced battery-power
        # events and the 5-min poll both just append).
        self._feedin_plan_trace.append((now, plan_w))
        trace_cutoff = now - timedelta(seconds=FEEDIN_STABLE_WINDOW_S)
        while self._feedin_plan_trace and self._feedin_plan_trace[0][0] < trace_cutoff:
            self._feedin_plan_trace.popleft()
        trace_values = [v for _, v in self._feedin_plan_trace]
        plan_spread = max(trace_values) - min(trace_values) if trace_values else 0.0
        if plan_spread <= FEEDIN_STABLE_SPREAD_W and self._feedin_brake_engaged:
            self._feedin_brake_engaged = False
            _LOGGER.info(
                "Feed-in plan value stable again (spread %.0f W over %d s) — "
                "setpoint brake released (F-FEEDIN R16)",
                plan_spread,
                FEEDIN_STABLE_WINDOW_S,
            )
        base_w = min(plan_w, params.max_w)
        reason = "plan slot"

        desired = base_w
        trimmed = False
        battery_power_w = self._read_power_w(entities[1])
        if trim and base_w > 0.0 and battery_power_w is not None:
            cur = current if current is not None else 0.0
            if battery_power_w < -FEEDIN_TRIM_DEADBAND_W:
                # Downward trim (requirement 10): the battery is DISCHARGING —
                # the feed-in is eating into the battery (e.g. a kettle the
                # forecast never saw). Cut the setpoint by the discharge amount
                # IMMEDIATELY and unthrottled: seconds of unwanted discharge,
                # not minutes; an internal input_number tolerates the write
                # rate. Trim writes carry no deadband.
                desired = max(0.0, cur + battery_power_w)
                trimmed = True
                reason = f"trim down (battery {battery_power_w:.0f} W)"
            elif battery_power_w > FEEDIN_TRIM_DEADBAND_W:
                # Upward trim: surplus the plan booked as export is charging
                # the battery instead. Raise the setpoint by the charge amount
                # (hold the battery at ~0 W, work the day's target off faster)
                # — throttled to one raise per 60 s (anti-hunting against the
                # external controller) and capped at min(max_w, remaining
                # target as a rate) so the trim can never overshoot the booked
                # energy.
                last_up = self._feedin_last_upward_at
                if last_up is None or now - last_up >= timedelta(
                    seconds=FEEDIN_UPWARD_MIN_INTERVAL_S
                ):
                    today = now.date().isoformat()
                    # `feedin_by_day_wh` is booked over `inputs.slots`, which
                    # START at the current slot — it is ALREADY the remaining
                    # amount for today. Subtracting the energy delivered
                    # earlier today double-counted it and drove the cap to 0
                    # for the rest of the day, silently disabling the upward
                    # trim exactly when the plan still wanted export (review
                    # 2026-08-03).
                    remaining_wh = result.feedin_by_day_wh.get(today, 0.0)
                    midnight = (now + timedelta(days=1)).replace(
                        hour=0, minute=0, second=0, microsecond=0
                    )
                    hours_left = max(
                        (midnight - now).total_seconds() / 3600.0, 1.0 / 60.0
                    )
                    rate_cap = min(params.max_w, remaining_wh / hours_left)
                    raised = min(cur + battery_power_w, rate_cap)
                    if raised > cur:
                        desired = raised
                        trimmed = True
                        self._feedin_last_upward_at = now
                        reason = f"trim up (battery +{battery_power_w:.0f} W)"

        if not trim:
            desired = min(base_w, current or 0.0)
            trimmed = True  # A safety cap takes effect without re-anchor dwell.
        if (
            inputs is not None
            and today_only
            and max(desired, current or 0.0) > base_w
            and not self.pv_plan_evidence_valid(config, inputs)
        ):
            desired = min(desired, base_w)
            trimmed = True
            reason = "cap at independently proven feed-in"

        reanchored = False
        if current is None:
            write = desired != (self._feedin_last_written_w or 0.0)
        elif trimmed:
            # Trim writes carry no deadband (requirement 10) — but an UNCHANGED
            # value must never be rewritten: a sustained discharge clamps the
            # trim at 0 and re-wrote that same 0 on every pass, one INFO line
            # and one service call per event for the whole episode (review
            # 2026-08-03).
            write = abs(desired - current) > 0.5
        elif (desired > 0.0) != (current > 0.0):
            write = True  # 0 <-> >0 transitions always write
        else:
            # Re-anchor: pull the setpoint back to the plan slot value once the
            # trim increments drifted beyond the re-anchor deadband — the ONLY
            # place the 25 W deadband applies. Throttled to the PLANNING
            # interval: this pass also runs on every debounced battery-power
            # event, so an ungated re-anchor undid each throttled upward trim
            # seconds later and the setpoint oscillated against the external
            # controller for the whole window (review 2026-08-03).
            last_anchor = self._feedin_last_reanchor_at
            write = abs(desired - current) > FEEDIN_REANCHOR_DEADBAND_W and (
                last_anchor is None
                or now - last_anchor
                >= timedelta(seconds=FEEDIN_REANCHOR_MIN_INTERVAL_S)
            )
            reanchored = write
        if not write:
            return
        if desired <= 0.0:
            await self._feedin_force_zero(reason)
            return
        # R16 stability brake: an UPWARD write (plan slot, 0->>0 transition,
        # upward trim or re-anchor — any source) follows the plan anchor only
        # once the plan held within FEEDIN_STABLE_SPREAD_W across the sliding
        # window; downward writes (incl. ->0 and every fail-safe) are never
        # braked — in doubt the battery charges, not the grid. A braked write
        # returns BEFORE the re-anchor stamp: the write never happened, so no
        # throttle cursor may be consumed by it.
        current_eff = (
            current if current is not None else (self._feedin_last_written_w or 0.0)
        )
        if desired > current_eff and plan_spread > FEEDIN_STABLE_SPREAD_W:
            if not self._feedin_brake_engaged:
                self._feedin_brake_engaged = True
                _LOGGER.info(
                    "Feed-in setpoint held at %.0f W — the plan value is "
                    "unstable (spread %.0f W over %d s, F-FEEDIN R16)",
                    current_eff,
                    plan_spread,
                    FEEDIN_STABLE_WINDOW_S,
                )
            return
        if reanchored:
            self._feedin_last_reanchor_at = now
        if inputs is not None:
            self._feedin_permission = (config, inputs, base_w if today_only else None)
        self._feedin_task = self.entry.async_create_background_task(
            self.hass,
            self._execute_feedin(
                desired,
                reason,
                plan=(config, inputs) if inputs is not None else None,
                independent_limit_w=base_w if today_only else None,
                booked_entity=entities[0],
            ),
            name="battery_manager_feedin",
            eager_start=False,
        )

    async def _execute_feedin(
        self,
        desired_w: float,
        reason: str,
        *,
        plan: tuple[SystemConfig, PlanInputs] | None = None,
        independent_limit_w: float | None = None,
        booked_entity: str | None = None,
    ) -> None:
        """Actuation phase: write the setpoint under the switch lock, with the
        in-flight guard re-check (mirrors _execute_load_switching)."""
        async with self._switch_lock:
            if await self._settle_feedin_stop():
                return
            entities = self._feedin_entities()
            if entities is None or booked_entity not in (None, entities[0]):
                return
            entity_id = entities[0]
            if self._feedin_manual_owns(entity_id):
                return
            while True:
                if protection := self._feedin_actuation_protection(plan):
                    desired_w, reason = 0.0, protection
                permitted = self._permitted_feedin_power(
                    desired_w, plan, independent_limit_w
                )
                if permitted <= 0.0:
                    self._latch_feedin_stop(
                        entity_id,
                        reason
                        if desired_w <= 0.0
                        else ("PV forecast evidence lost before feed-in write"),
                    )
                    await self._settle_feedin_stop()
                    return

                def authorized(requested: float = permitted) -> bool:
                    return (
                        self._feedin_entities() == entities
                        and self._feedin_actuation_protection(plan) is None
                        and self._permitted_feedin_power(
                            requested, plan, independent_limit_w
                        )
                        == requested
                    )

                await self._write_feedin_setpoint(
                    entity_id, permitted, reason, positive_authorized=authorized
                )
                if self._feedin_manual_owns(entity_id):
                    return
                if protection := self._feedin_actuation_protection(plan):
                    self._latch_feedin_stop(entity_id, protection)
                elif self._feedin_entities() != entities:
                    self._latch_feedin_stop(entity_id, "setpoint no longer wired")
                elif (
                    self._permitted_feedin_power(permitted, plan, independent_limit_w)
                    <= 0.0
                ):
                    self._latch_feedin_stop(
                        entity_id, "PV forecast evidence lost during feed-in write"
                    )
                if await self._settle_feedin_stop():
                    return
                desired_w = self._permitted_feedin_power(
                    permitted, plan, independent_limit_w
                )
                if desired_w == permitted:
                    return
                reason = "PV forecast evidence lost during feed-in write"

    def _feedin_protection_reason(self, soc: float | None) -> str | None:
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
        # Passes without captured inputs are also used by the deterministic
        # executor tests. The decision phase already checked their explicit SOC.
        soc = self._get_soc(dt_util.now()) if plan is not None else math.inf
        return self._feedin_protection_reason(soc)

    def _permitted_feedin_power(
        self,
        requested: float,
        plan: tuple[SystemConfig, PlanInputs] | None,
        independent_limit_w: float | None,
    ) -> float:
        if requested <= 0.0 or plan is None:
            return requested
        if independent_limit_w is None:
            return requested if self.pv_plan_evidence_valid(*plan) else 0.0
        if not self.pv_plan_evidence_valid(*plan, today_only=True):
            return 0.0
        if requested > independent_limit_w and not self.pv_plan_evidence_valid(*plan):
            return independent_limit_w
        return requested

    async def _write_feedin_setpoint(
        self,
        entity_id: str,
        desired_w: float,
        reason: str,
        *,
        positive_authorized: Callable[[], bool] | None = None,
    ) -> None:
        # A service may publish before async_create_background_task returns.
        # Task identity alone cannot distinguish that own write.
        if entity_id in self.released_load_actors() or not command_allowed(
            actor_claims(self.raw_config, self.entry.subentries),
            entity_id,
            desired_w > 0.0,
            "feedin",
        ):
            return
        context = Context()
        value = round(FEEDIN_SETPOINT_EXPORT_SIGN * desired_w, 1) if desired_w else 0.0
        self._feedin_write_pending = True
        try:
            if desired_w > 0.0:
                request = _FeedInWrite(entity_id, abs(value), context.id)
                self._feedin_booked_context = context.id
                self._feedin_open_exports[context.id] = request
                self._feedin_export_history[context.id] = request
                durable = await self._store.async_book_feedin(
                    context.id, self._persistent_payload
                )
                if (
                    not durable
                    or self._actuation_shutdown
                    or self._feedin_manual_owns(entity_id)
                    or self._pending_feedin_stops()
                    or (positive_authorized is not None and not positive_authorized())
                ):
                    self._feedin_open_exports.pop(context.id, None)
                    self._feedin_export_history.pop(context.id, None)
                    self._feedin_revoked_exports.pop(context.id, None)
                    self._save_persistent_state()
                    return
                self._feedin_last_export = request
                self._feedin_owned_entity = entity_id
                self._feedin_booked_context = None
            else:
                self._feedin_zero_contexts[entity_id] = context.id
                self._feedin_zero_history.add(context.id)
            before = self.hass.states.get(entity_id)
            reported_before = before.last_reported if before is not None else None
            written = await self._set_number_value(
                entity_id, value, actor_owner="feedin", context=context
            )
        finally:
            self._feedin_write_pending = False
            self._feedin_booked_context = None
        state = self.hass.states.get(entity_id)
        actual = self._feedin_actual_power_w(state)
        own_context = state is not None and context.id in (
            state.context.id,
            state.context.parent_id,
        )
        unambiguous_report = (
            state is not None
            and state.context.user_id is None
            and not self._known_feedin_context(state.context)
            and (state is not before or state.last_reported != reported_before)
            and not self._feedin_revoked_matches(entity_id, desired_w, context.id)
        )
        confirmed = (
            (own_context or unambiguous_report)
            and actual is not None
            and abs(actual - desired_w) <= 0.5
        )
        if (
            desired_w > 0.0
            and not confirmed
            and actual is not None
            and abs(actual - desired_w) <= 0.5
            and self._feedin_revoked_matches(entity_id, desired_w, context.id)
        ):
            self._latch_feedin_stop(entity_id, "obsolete export order unclear")
        if confirmed and desired_w > 0.0:
            self._feedin_open_exports.pop(context.id, None)
        if desired_w <= 0.0 and (stop := self._feedin_stops.get(entity_id)) is not None:
            stop.needs_zero_report = not confirmed or self._feedin_entity_export_open(
                entity_id
            )
        if not written and not confirmed:
            if desired_w > 0.0:
                self._latch_feedin_stop(entity_id, "unconfirmed export service failure")
            return
        if self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY) == entity_id and (
            desired_w > 0.0 or confirmed
        ):
            self._feedin_prev_written_w = self._feedin_last_written_w
            self._feedin_last_written_w = desired_w
            self._feedin_last_write_at = dt_util.now()
        _LOGGER.info("Feed-in setpoint -> %.0f W (%s)", desired_w, reason)
        self._save_persistent_state()

    def _known_feedin_context(self, context: Context) -> bool:
        return any(
            key is not None
            and (key in self._feedin_export_history or key in self._feedin_zero_history)
            for key in (context.id, context.parent_id)
        )

    def _feedin_revoked_matches(
        self, entity_id: str, power_w: float, exclude_context: str
    ) -> bool:
        return any(
            write.entity_id == entity_id
            and write.context_id != exclude_context
            and abs(write.power_w - power_w) <= 0.5
            for write in self._feedin_revoked_exports.values()
        )

    def _observe_feedin_feedback(self, entity_id: str, state: State | None) -> None:
        """Apply only current, attributable setpoint feedback to the stop."""
        if state is not self.hass.states.get(entity_id):
            return  # A newer report already replaced this queued event.
        stop = self._feedin_stops.get(entity_id)
        watched = (
            entity_id == self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY)
            or (stop is not None and stop.entity_id == entity_id)
            or any(
                w.entity_id == entity_id for w in self._feedin_revoked_exports.values()
            )
        )
        if not watched:
            return
        actual = self._feedin_actual_power_w(state)
        if state is None or actual is None:
            return
        context = state.context
        if context.user_id is not None and not self._feedin_manual_owns(entity_id):
            now = dt_util.now()
            if entity_id == self.raw_config.get(CONF_FEEDIN_SETPOINT_ENTITY):
                self._feedin_enter_manual(
                    now, f"setpoint externally set to {actual:.0f} W"
                )
            else:
                self._feedin_other_manual[entity_id] = now.date() + timedelta(days=1)
                self._save_persistent_state()
            return
        if self._feedin_startup_recovery and entity_id == self._feedin_owned_entity:
            self._recover_feedin_startup_binding(dt_util.now())
        old = self._feedin_revoked_exports.get(context.id) or (
            self._feedin_revoked_exports.get(context.parent_id)
            if context.parent_id is not None
            else None
        )
        reported = self._feedin_open_exports.get(context.id) or (
            self._feedin_open_exports.get(context.parent_id)
            if context.parent_id is not None
            else None
        )
        if (
            reported is None
            and old is None
            and context.user_id is None
            and not self._known_feedin_context(context)
        ):
            candidates = [
                write
                for write in self._feedin_open_exports.values()
                if write.entity_id == entity_id
                and write.context_id != self._feedin_booked_context
                and abs(write.power_w - actual) <= 0.5
            ]
            if len(candidates) == 1 and not self._feedin_revoked_matches(
                entity_id, actual, candidates[0].context_id
            ):
                reported = candidates[0]
                old = self._feedin_revoked_exports.get(reported.context_id)
            elif candidates:
                old = next(
                    (
                        write
                        for write in self._feedin_revoked_exports.values()
                        if write.entity_id == entity_id
                        and abs(write.power_w - actual) <= 0.5
                    ),
                    None,
                )
        if (
            old is None
            and reported is None
            and actual > 0.0
            and not self._feedin_manual_owns(entity_id)
            and not self._known_feedin_context(context)
        ):
            # Some number providers publish without the initiating context.
            # Their current value can identify an old write only if it does
            # not match the current intent.
            last = self._feedin_last_export
            if (
                stop is not None
                or last is None
                or last.entity_id != entity_id
                or abs(last.power_w - actual) > 0.5
            ):
                candidates = [
                    write
                    for write in self._feedin_revoked_exports.values()
                    if write.entity_id == entity_id
                    and abs(write.power_w - actual) <= 0.5
                ]
                if candidates:
                    old = candidates[0]
        if (
            reported is not None
            and reported.entity_id == entity_id
            and abs(reported.power_w - actual) <= 0.5
        ):
            self._feedin_open_exports.pop(reported.context_id, None)
            self._save_persistent_state()
        if (
            old is not None
            and old.entity_id == entity_id
            and abs(old.power_w - actual) <= 0.5
        ):
            self._latch_feedin_stop(entity_id, "obsolete export setpoint reported")
            if (stop := self._feedin_stops.get(entity_id)) is not None:
                stop.needs_zero_report = True
                self._save_persistent_state()
        elif (
            stop is not None
            and stop.entity_id == entity_id
            and abs(actual) <= 0.5
            and self._feedin_zero_contexts.get(entity_id)
            in (context.id, context.parent_id)
            and entity_id in self._feedin_zero_contexts
            and not self._feedin_entity_export_open(entity_id)
        ):
            stop.needs_zero_report = False
            if not self._feedin_write_pending:
                self._complete_feedin_stop(stop)
        self._queue_feedin_stop()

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
                if (
                    isinstance(entity_id, str)
                    and isinstance(power_w, int | float)
                    and isinstance(context_id, str)
                ):
                    target[context_id] = _FeedInWrite(entity_id, power_w, context_id)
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
                event.data["entity_id"], event.data["new_state"]
            )

    def _setup_entity_listeners(self) -> None:
        try:
            self._unsub_state_listener = async_track_state_change_event(
                self.hass, self._tracked_entities(), self._handle_entity_change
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

    def _observe_load_availability(self, event) -> None:
        entity = event.data["entity_id"]
        changed = False
        for load_id, sub in self.entry.subentries.items():
            if sub.subentry_type != SUBENTRY_TYPE_LOAD:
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
                    event.data["entity_id"], event.data["new_state"]
                )
        reconcile_feedback(self, event)
        if event is not None:
            self._observe_load_availability(event)
            entity = event.data["entity_id"]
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
        soc_event = (
            event is not None
            and event.data["entity_id"] == self.raw_config[CONF_SOC_ENTITY]
        )
        if soc_event:
            # Record even brief SOC protection while another protective path
            # awaits feedback under the shared actuator lock.
            self._check_live_feedin_stop(self._get_soc(dt_util.now()))
        permission = self._feedin_permission
        if (
            event is not None
            and permission is not None
            and event.data["entity_id"]
            in (
                self.raw_config[CONF_PV_FORECAST_TODAY],
                self.raw_config[CONF_PV_FORECAST_TOMORROW],
                self.raw_config[CONF_PV_FORECAST_DAY_AFTER],
            )
        ):
            config, inputs, independent_limit = permission
            if (
                self._permitted_feedin_power(1.0, (config, inputs), independent_limit)
                <= 0.0
            ):
                self._request_feedin_stop("PV forecast evidence lost")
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
        boundary = planning_boundary(inputs)
        envelope = self.live_ac.envelope
        expires = envelope.expires if envelope is not None else None
        exact = min((at for at in (boundary, expires) if at is not None), default=None)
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

    def _arm_exact_plan_boundary(self, at: datetime | None) -> None:
        if self._plan_boundary_at == at:
            return
        if self._plan_boundary_cancel is not None:
            self._plan_boundary_cancel()
            self._plan_boundary_cancel = None
        self._plan_boundary_at = at
        if at is None:
            return

        @callback
        def refresh(_now: datetime) -> None:
            if self._plan_boundary_cancel is not cancel:
                return
            self._plan_boundary_cancel = None
            self._plan_boundary_at = None
            if self._actuation_shutdown:
                return
            # The HA refresh lock queues this behind an unfinished preflight.
            # A debounced request could otherwise be deferred beyond the boundary.
            task = self.entry.async_create_background_task(
                self.hass, self.async_refresh(), name="battery_manager_plan_boundary"
            )
            self._plan_boundary_tasks.add(task)
            task.add_done_callback(self._plan_boundary_tasks.discard)

        cancel = async_track_point_in_time(self.hass, refresh, at)
        self._plan_boundary_cancel = cancel

    def _cancel_plan_timers(self) -> None:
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
        release = last + timedelta(minutes=minimum)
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

        Called on unload BEFORE async_flush_persistent_state so that no detached
        switch/controller task can take the switch lock and mutate the persisted
        support-mode / caused-off state AFTER the flush has captured the payload
        (the flush awaits an executor write, yielding the loop; review #7).
        Cancelling mid-sequence is safe: a make-before-break leaves at worst both
        sources on (never sourceless) and the reload re-reads and heals.
        """
        self.operation_recorder.sample()
        self.operation_recorder.event("shutdown", {})
        self.appliances.stop()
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
            self.live_ac.task,
            self._initial_refresh_task,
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
            self._stale_shed_task,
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
        self.operation_recorder.stop()
        self.operation_recorder.storage.stop_scheduling()
        self.live_ac.stop()
        self.cascade_manager.cleanup()
        self.voltage_gate.stop_observing()
        self.rail_feedback.stop()
        self.dc24_stability.stop()
        self.learner.async_unschedule()
        if self._unsub_state_listener is not None:
            self._unsub_state_listener()
            self._unsub_state_listener = None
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
