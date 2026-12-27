"""Coordinated DC reserve policy (F-COORDINATED-DC-SUPPORT R1–R6).

The five-minute grid makes the same reserve decision before each small energy
transfer, rather than feeding a PSU for an entire hour before its threshold.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from .model import HourFlows, HourSlot, PlanInputs, SystemConfig, Trajectory
from .reserve_energy import dc_loads, rail_available
from .simulate import step_hour
from .simulation_steps import SUPPORT_STEP_HOURS as SUPPORT_STEP_HOURS
from .simulation_steps import aggregate_flows, split_slot, step_extra, step_feedin


def support_state(
    config: SystemConfig, soc: float, dc24: bool, dc48: bool, recovering: bool
) -> tuple[bool, bool]:
    """Select support with hysteresis; PSU recovery cannot re-enable AC drain."""
    support, control = config.support, config.control
    if soc >= control.support_dc48_recovery_soc:
        dc48 = False
    if recovering and soc >= control.support_dc24_recovery_soc:
        dc24 = False
    dc48 = support.dc48_available and (
        dc48 or support.dc48_forced_on or soc <= control.support_dc48_activate_soc
    )
    dc24 = support.dc24_available and (
        dc24
        or dc48
        or support.dc24_forced_on
        or soc <= control.support_dc24_activate_soc
    )
    return dc24, dc48


def simulate_support(
    config: SystemConfig,
    inputs: PlanInputs,
    threshold: float,
    extra_ac: tuple[float, ...] | None,
    pv_scale: float | Sequence[float],
    feedin: tuple[float, ...] | None,
) -> Trajectory:
    """Run all candidate plans with the same coordinated support policy."""
    soc = inputs.start_soc_percent
    dc24, dc48 = config.support.dc24_active, config.support.dc48_active
    flows: list[HourFlows] = []
    dispatch: list[tuple[tuple[HourSlot, HourFlows, float], ...]] = []
    for i, slot in enumerate(inputs.slots):
        scale = pv_scale if isinstance(pv_scale, (float, int)) else pv_scale[i]
        extra = extra_ac[i] if extra_ac else 0.0
        export = feedin[i] if feedin else 0.0
        support = config.support
        _, rail_wh = dc_loads(config, slot)
        if support.dc24_available and not rail_available(config, slot, rail_wh):
            # Never switch away from a working DC/DC to an undersized PSU.
            support = replace(support, dc24_available=False)
        effective = (
            config if support is config.support else replace(config, support=support)
        )
        parts: list[HourFlows] = []
        pieces = split_slot(slot)
        for small, ratio in pieces:
            actual_extra = step_extra(slot, small, extra, ratio)
            if support.adaptive_voltage_gate:
                effective = replace(
                    effective, support=replace(effective.support, dc48_active=dc48)
                )
            # Only PV sufficient for the full DC demand can release support.
            # The PSU's own charging must not create an AC cycling loop.
            recovering = small.pv_wh * scale > (
                small.ac_wh
                + actual_extra
                + small.dc_wh / support.dcdc_eta / config.charger.eta
                + config.charger.standby_power_w * small.duration
            )
            dc24, dc48 = support_state(effective, soc, dc24, dc48, recovering)
            inv_threshold = max(threshold, config.control.inverter_min_soc_percent)
            flow = step_hour(
                effective,
                soc,
                small,
                inv_threshold,
                actual_extra,
                dc24,
                dc48,
                scale,
                step_feedin(slot, small, export),
            )
            # Reserve the next five-minute deficit before crossing a support
            # activation boundary, including response time in the grid.
            next24, next48 = support_state(
                effective, min(soc, flow.soc_end_percent), dc24, dc48, False
            )
            if (next24, next48) != (dc24, dc48):
                dc24, dc48 = next24, next48
                flow = step_hour(
                    effective,
                    soc,
                    small,
                    inv_threshold,
                    actual_extra,
                    dc24,
                    dc48,
                    scale,
                    step_feedin(slot, small, export),
                )
            parts.append(flow)
            dc48 = flow.support_dc48
            soc = flow.soc_end_percent
        first = parts[0]
        if (
            inputs.psu48_supply is not None or inputs.supply_estimate is not None
        ) and pv_scale == 1.0:
            dispatch.append(
                tuple(
                    (
                        small,
                        part,
                        config.inverter.max_power_w if part.inverter_on else 0.0,
                    )
                    for (small, _), part in zip(pieces, parts, strict=True)
                )
            )
        flows.append(
            replace(
                aggregate_flows(slot, parts, pieces),
                inverter_start=first.inverter_on,
                support_dc24_start=first.support_dc24,
                support_dc48_start=first.support_dc48,
                support_mode=(
                    "dc48"
                    if first.support_dc48
                    else "dc24"
                    if first.support_dc24
                    else "battery"
                    if first.inverter_on
                    else "reserve"
                ),
            )
        )
    return Trajectory(
        tuple(flows),
        sum(f.grid_import_wh for f in flows),
        sum(f.grid_export_wh for f in flows),
        soc,
        _dispatch=tuple(dispatch),
    )
