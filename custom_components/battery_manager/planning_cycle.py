"""Typed boundaries between input capture, planning, control and publication."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import TYPE_CHECKING, Any

from .appliance_runtime import PlanningSignature
from .const import (
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
)
from .core import (
    ApplianceRun,
    PlanInputs,
    PlanResult,
    SurplusLoadState,
    SystemConfig,
)
from .core.load_profile import Bins
from .reserve_runtime import (
    joint_diagnostics,
    reserve_diagnostics,
)

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


@dataclass(frozen=True, slots=True)
class ConsumptionProfileInput:
    vacation: bool
    bins: dict[str, Bins | None] | None


@dataclass(frozen=True, slots=True)
class Snapshot:
    """Values captured before a notification, planning or switching can yield."""

    now: datetime
    captured_monotonic: float
    soc: float
    forecasts: list[float | None]
    handover_revision: int
    load_device_revision: int
    load_states: tuple[SurplusLoadState, ...]
    soc_observations: dict[str, dict[str, Any]]
    execution_by_id: dict[str, dict[str, Any]]
    appliance_runs: tuple[ApplianceRun, ...]
    appliance_signature: dict[str, PlanningSignature]
    feedin_delivered_wh: float
    consumption_profile: ConsumptionProfileInput
    profile_diag: dict[str, Any]
    forecast_predictions: list[dict[str, Any]]
    market_diag: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CyclePlan:
    """Selected planner result and the exact switching authority it carries."""

    snapshot: Snapshot
    config: SystemConfig
    inputs: PlanInputs
    result: PlanResult
    reserve_path: bool
    reserve_diag: dict[str, Any]
    reserve_preparing: bool
    reserve_inverter_limit_w: int | None


@dataclass(frozen=True, slots=True)
class ControlDecision:
    threshold: float
    recommendation: bool
    pv_power_w: float
    floor_guard: bool


async def calculate(
    coordinator: BatteryManagerCoordinator,
    snapshot: Snapshot,
    config: SystemConfig,
    inputs: PlanInputs,
) -> CyclePlan:
    """Keep the standard reference for reserve diagnostics and shadow mode."""
    now, soc, market_diag = snapshot.now, snapshot.soc, snapshot.market_diag
    reserve_mode = coordinator.raw_config.get(CONF_RESERVE_MODE, "off")
    reserve_path = reserve_mode != "off" and config.support.coordinated
    reserve_diag: dict[str, Any] = {"mode": "off"}
    reserve_preparing = False
    reserve_inverter_limit_w = None
    if reserve_path:
        # A known PV-only increase may raise intent. Missing observations
        # must never turn grid-supported charging into a solar credit.
        pv_entity = coordinator.raw_config.get("operation_pv_power_entity")
        import_entity = coordinator.raw_config.get("operation_import_power_entity")
        pv_value = coordinator._reserve_power(pv_entity)
        import_value = coordinator._reserve_power(import_entity)
        solar_only = (
            pv_value is not None
            and pv_value > 0
            and import_value is not None
            and import_value <= 0
            and all(
                not coordinator.raw_config.get(key)
                or coordinator._entity_tristate(coordinator.raw_config[key]) is False
                for key in (CONF_SUPPORT_DC24_SWITCH, CONF_SUPPORT_DC48_SWITCH)
            )
        )
        # Configuration changes reset the retained intent, never impose
        # a learning/soak delay on the forecast-driven policy.
        signature = repr(
            tuple(
                sorted(
                    (key, value)
                    for key, value in coordinator.raw_config.items()
                    if key != CONF_RESERVE_MODE
                )
            )
        )
        coordinator._reserve_runtime.observe(
            now,
            soc,
            solar_only=solar_only,
            preparing=coordinator._reserve_preparing,
            signature=signature,
        )
        inputs = replace(
            inputs, reserve_hold_soc_percent=coordinator._reserve_runtime.hold_soc
        )
        # The baseline is observable even in active mode, so added reserve
        # import is never misreported as import purchased by optional loads.
        baseline_config = replace(
            config, reserve=replace(config.reserve, enabled=False)
        )
        baseline = await coordinator._async_plan("baseline", baseline_config, inputs)
        reserve_config = replace(config, reserve=replace(config.reserve, enabled=True))
        if coordinator._reserve_grid_available() is not True:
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
        elif not coordinator.raw_config.get(CONF_RESERVE_TRANSFER_VERIFIED):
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
        candidate = await coordinator._async_plan("reserve", reserve_config, inputs)
        active = config.reserve.enabled
        reserve_diag = reserve_diagnostics(
            reserve_config,
            inputs,
            candidate,
            baseline,
            coordinator._reserve_runtime,
            "active" if active else "shadow",
        )
        reserve_diag["dc24_transfer_verified"] = bool(
            coordinator.raw_config.get(CONF_RESERVE_TRANSFER_VERIFIED)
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
        reserve_diag["grid_available"] = coordinator._reserve_grid_available()
        reserve_diag["solar_credit_verified"] = solar_only
        reserve_diag["forecast_archive"] = "operation_history:7d_raw/30d_report"
        config, result = (
            (reserve_config, candidate) if active else (baseline_config, baseline)
        )
        first = candidate.trajectory.flows[0] if candidate.trajectory.flows else None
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
        result = await coordinator._async_plan("standard", config, inputs)
    return CyclePlan(
        snapshot,
        config,
        inputs,
        result,
        reserve_path,
        reserve_diag,
        reserve_preparing,
        reserve_inverter_limit_w,
    )
