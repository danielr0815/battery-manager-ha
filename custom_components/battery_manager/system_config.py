"""Translate HA topology, live support authority and device capabilities for the planner."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.util import dt as dt_util

from .appliance_learning import start_advice_block
from .const import (
    ACTOR_CONFIRM_TIMEOUT_S,
    CASCADE_OFF_CONFIRM_GRACE_S,
    CASCADE_SAFE_OFF_RECOVERY_S,
    CONF_APPLIANCE_OPPORTUNISTIC,
    CONF_APPLIANCE_RUN_ENERGY_WH,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_CASCADE_ACTOR_TIMEOUT_S,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_DC24_SHARE_PERCENT,
    CONF_DCDC_EFFICIENCY,
    CONF_DCDC_MAX_CURRENT_A,
    CONF_DCDC_OUTPUT_VOLTAGE_V,
    CONF_DCDC_SWITCH,
    CONF_FEEDIN_DEADLINE_HOUR,
    CONF_FEEDIN_ENABLED,
    CONF_FEEDIN_MAX_W,
    CONF_FEEDIN_MIN_SOC,
    CONF_GATE_SOC_PERCENT,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_BATTERY_TOLERANCE,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_DISCHARGE_FLOOR_SOC,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_ETA_CHARGE,
    CONF_LOAD_ETA_DISCHARGE,
    CONF_LOAD_HANDOVER_TIMEOUT_S,
    CONF_LOAD_MAX_CHARGE_POWER_W,
    CONF_LOAD_MAX_OUTPUT_POWER_W,
    CONF_LOAD_MAX_PASSTHROUGH_POWER_W,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_OVERHEAD_W,
    CONF_LOAD_POWER_W,
    CONF_LOAD_PRIORITY,
    CONF_LOAD_RECOVERY_SOC,
    CONF_LOAD_TARGET_SOC,
    CONF_LOAD_WAKE_TIMEOUT_S,
    CONF_NATIVE48_BASE_W,
    CONF_PREDRAIN_PV_CONFIDENCE,
    CONF_PSU24_EFFICIENCY,
    CONF_PSU24_MAX_CURRENT_A,
    CONF_PSU24_OUTPUT_VOLTAGE_V,
    CONF_PSU48_EFFICIENCY,
    CONF_PSU48_MAX_CURRENT_A,
    CONF_PSU48_OFF_VOLTAGE_V,
    CONF_PSU48_ON_VOLTAGE_V,
    CONF_PSU48_OUTPUT_VOLTAGE_V,
    CONF_PV_WINDOW_END_HOUR,
    CONF_RESERVE_MODE,
    CONF_RESERVE_UPPER_FACTOR,
    CONF_STRONG_PV_CUTOFF_W,
    CONF_SUPPORT_DC24_ACTIVATE_SOC,
    CONF_SUPPORT_DC24_RECOVERY_SOC,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_ACTIVATE_SOC,
    CONF_SUPPORT_DC48_POWER_W,
    CONF_SUPPORT_DC48_RECOVERY_SOC,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_UPPER_PV_RESERVE,
    PREDRAIN_PV_CONFIDENCE_DEFAULT,
    STRONG_PV_CUTOFF_W_DEFAULT,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
    UPPER_PV_RESERVE_DEFAULT,
)
from .core import (
    Appliance,
    BatteryParams,
    CascadeMember,
    ControlParams,
    ConverterParams,
    FeedInParams,
    LoadCascade,
    LoadProfile,
    PVParams,
    SupportParams,
    SurplusLoad,
    SystemConfig,
)
from .core.model import ReserveParams
from .core.policy import DC_SOURCE_START_MARGIN_PERCENT

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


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


def _loads(entry: ConfigEntry) -> tuple[SurplusLoad, ...]:
    loads = []
    # F-LOAD-PRIORITY R3: the planner core reads priority from the ORDER of
    # SystemConfig.loads, so the loads are built in effective priority order
    # (stored per-load priority, legacy fallback: insertion position).
    for subentry_id, subentry in ordered_load_subentries(entry):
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
    return tuple(loads)


def _appliances(coordinator: BatteryManagerCoordinator) -> tuple[Appliance, ...]:
    appliances = []
    for subentry_id, subentry in coordinator.entry.subentries.items():
        data = subentry.data
        if subentry.subentry_type == SUBENTRY_TYPE_APPLIANCE:
            appliances.append(
                Appliance(
                    appliance_id=subentry_id,
                    name=subentry.title,
                    run_energy_wh=coordinator._appliance_learning.energy(
                        subentry_id,
                        float(data[CONF_APPLIANCE_RUN_ENERGY_WH]),
                        coordinator._appliance_program(subentry_id, data),
                    ),
                    run_duration_h=coordinator._appliance_duration(
                        data, dt_util.utcnow(), subentry_id
                    ),
                    opportunistic_start=bool(
                        data.get(CONF_APPLIANCE_OPPORTUNISTIC, False)
                        and start_advice_block(coordinator.hass, data, dt_util.utcnow())
                        is None
                    ),
                )
            )
    return tuple(appliances)


def _cascades(entry: ConfigEntry) -> tuple[LoadCascade, ...]:
    cascades = []
    load_subentries = entry.subentries
    for cascade_id, subentry in entry.subentries.items():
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
    return tuple(cascades)


def build(coordinator: BatteryManagerCoordinator) -> SystemConfig:
    """Translate entry data + subentries into the core SystemConfig."""
    cfg = coordinator.raw_config
    phase24, phase48 = coordinator.source_phases.deadlines(dt_util.utcnow())
    loads = _loads(coordinator.entry)
    appliances = _appliances(coordinator)
    cascades = _cascades(coordinator.entry)
    support_configured = bool(
        cfg.get(CONF_SUPPORT_DC24_SWITCH)
        or cfg.get(CONF_SUPPORT_DC48_SWITCH)
        or cfg.get(CONF_INVERTER_LIMIT_ENTITY)
    )
    support_voltage = (
        coordinator._read_float(cfg[CONF_BATTERY_VOLTAGE_ENTITY])
        if cfg.get(CONF_BATTERY_VOLTAGE_ENTITY)
        else None
    )
    if support_voltage is not None and not 40 <= support_voltage <= 60:
        support_voltage = None
    adaptive_voltage, voltage_until = coordinator.voltage_gate.voltage_snapshot()
    coordinated = bool(cfg.get(CONF_INVERTER_LIMIT_ENTITY))
    manual24 = coordinated and coordinator._support_manual["dc24"]
    manual48 = coordinated and coordinator._support_manual["dc48"]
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
            and coordinator._support_state["dc24"]
            and (
                not reserve_active
                or "dc24" not in coordinator._reserve_legacy_hold_sources
            ),
            dc48_active=not manual48
            and coordinator._support_state["dc48"]
            and (
                not reserve_active
                or "dc48" not in coordinator._reserve_legacy_hold_sources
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
            psu48_gate_bands=coordinator.voltage_gate.bands(dt_util.now()),
            dc24_phase_until=phase24 if reserve_active else 0.0,
            dc48_phase_until=phase48 if reserve_active else 0.0,
            dc48_power_w=float(cfg.get(CONF_SUPPORT_DC48_POWER_W, 60.0)),
            # Only the legacy override guarantees a planner target. A
            # released relay has no guaranteed contribution to the plan.
            dc24_forced_on=not coordinated and coordinator._support_manual["dc24"],
            dc48_forced_on=not coordinated and coordinator._support_manual["dc48"],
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
            automatic_enabled=coordinator.feedin_enabled(),
            max_w=float(cfg.get(CONF_FEEDIN_MAX_W, 1000.0)),
            min_soc_percent=float(cfg.get(CONF_FEEDIN_MIN_SOC, 30.0)),
            deadline_hour=int(cfg.get(CONF_FEEDIN_DEADLINE_HOUR, 9)),
            # Manual mode (R9, operator decision 2026-08-08): the plan and
            # the chart mirror the operator-owned setpoint for the rest of
            # today (0 W books nothing); tomorrow plans automatically
            # only if the runtime switch is on. Unreadable -> None;
            # automatic_enabled still keeps a paused schedule empty.
            manual_w=coordinator._feedin_manual_plan_w(),
        ),
        loads=loads,
        appliances=appliances,
        cascades=cascades,
    )
