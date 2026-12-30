"""Nominal 48 V supply along the independently accepted dispatch."""

from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime, timedelta
from math import floor

from .model import (
    BatteryParams,
    HourFlows,
    HourSlot,
    OutlookBridge,
    OutlookReturnEvidence,
    OutlookSupportBand,
    PlanInputs,
    PlanResult,
    Psu48SupplyEvidence,
    SupplyEstimate,
    SystemConfig,
    Trajectory,
)
from .planning_control import check_cancelled
from .psu_expectation import (
    GRID_IMPORT_MARGIN_W,
    MAX_PROJECTION_SECONDS,
    MIN_OBSERVED_SECONDS,
)
from .reserve_energy import (
    ENERGY_EPSILON_WH,
    FLOW_EPSILON_WH,
    charger_dc_demand,
    dc_discharge,
    dc_loads,
    pv_storage_charge,
)
from .series import appliance_run_energy
from .simulate import step_hour
from .uncertainty import effective_uncertainty
from .voltage_gate import PSU_MEASUREMENT_MAX_AGE_S

# The strict daytime proof needs comparable house demand and PV.
GRID_IMPORT_PROJECTION_SECONDS = 3600.0
PROVISIONAL_OBSERVED_SECONDS = 600.0
# Time limit for the transfer and, only after the measured return of 24 V,
# for the discharge phase. Replanning cannot move either time anchor.
OUTLOOK_BRIDGE_SECONDS = 3 * 3600
_RETURN_LOAD_EPSILON_W = 1e-9
_ENERGY_FIELDS = tuple(
    field.name for field in fields(HourFlows) if field.name.endswith("_wh")
)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _slice(slot: HourSlot, start: datetime, hours: float) -> HourSlot:
    ratio = hours / slot.duration
    return replace(
        slot,
        start=start.astimezone(slot.start.tzinfo)
        if slot.start.tzinfo
        else start.replace(tzinfo=None),
        duration=hours,
        pv_wh=slot.pv_wh * ratio,
        ac_wh=slot.ac_wh * ratio,
        dc_wh=slot.dc_wh * ratio,
    )


def _settle_slot(
    before: HourFlows, parts: list[HourFlows], durations: list[float]
) -> HourFlows:
    return replace(
        before,
        **{name: sum(getattr(part, name) for part in parts) for name in _ENERGY_FIELDS},
        soc_start_percent=parts[0].soc_start_percent,
        soc_end_percent=parts[-1].soc_end_percent,
        gate_open=any(part.gate_open for part in parts),
        # A supported prefix can itself contain a PV gain discharge and
        # subsequent return. Keep both sides of every such edge.
        _battery_segments=tuple(
            segment
            for hours, part in zip(durations, parts, strict=True)
            for segment in (
                part._battery_segments
                or ((hours, part.battery_charge_wh, part.battery_discharge_wh),)
            )
        ),
        dc_deficit_intervals=tuple(
            interval for part in parts for interval in part.dc_deficit_intervals or ()
        ),
    )


def _load_stop(
    config: SystemConfig, slot: HourSlot, rail_tolerance: float
) -> str | None:
    support = config.support
    native, rail = dc_loads(config, slot)
    if abs(native - support.native48_base_w * slot.duration) > ENERGY_EPSILON_WH:
        return "native_load_changed"
    if (
        support.psu24_max_power_w is not None
        and rail > support.psu24_max_power_w * slot.duration + rail_tolerance
    ):
        return "topology_changed"
    return None


def outlook_saturated(energy_wh: float, maximum_wh: float) -> bool:
    """Keep a storage ceiling binding through Wh-to-SOC rounding."""
    return energy_wh >= maximum_wh - FLOW_EPSILON_WH


@dataclass(frozen=True)
class _SolarGain:
    """Track stored energy, not PV input or a rounded change of SOC."""

    observation: OutlookReturnEvidence
    stored_wh: float = 0.0
    remaining_wh: float = 0.0
    charging: bool = False

    def after(self, flow: HourFlows, battery: BatteryParams) -> _SolarGain | None:
        if flow.battery_charge_wh > FLOW_EPSILON_WH:
            # A second rise or saturation loses the link to the observation.
            # Crossing a rounded BMS boundary alone does not lose that link.
            if (self.stored_wh and not self.charging) or outlook_saturated(
                battery.energy_wh(flow.soc_end_percent),
                battery.energy_wh(battery.soc_max_percent),
            ):
                return None
            stored = self.stored_wh + flow.battery_charge_wh
            return _SolarGain(self.observation, stored, stored, True)
        return replace(
            self,
            remaining_wh=max(0.0, self.remaining_wh - flow.battery_discharge_wh),
            charging=False,
        )


def bridge_soc_matches(
    bridge: OutlookBridge, soc_percent: float, capacity_wh: float
) -> bool:
    """Allow overlapping rounded SOC intervals while preserving the anchor."""
    expected = bridge.start_soc_percent + 100 * bridge.delta_wh / capacity_wh
    anchor = floor(bridge.start_soc_percent + 0.5)
    # Both endpoints may be rounded by half a point. Intervals just touching
    # are disjoint because each boundary belongs to its upper SOC class.
    return (
        max(0.0, anchor - 0.5) <= expected <= 100
        and floor(soc_percent + 0.5) >= anchor
        and abs(expected - soc_percent) < 1
    )


def _initial_gain(config: SystemConfig, inputs: PlanInputs) -> _SolarGain | None:
    estimate = inputs.supply_estimate
    if estimate is None or (sample := estimate.return_evidence) is None:
        return None
    if (
        sample.voltage_v > config.support.psu48_output_voltage_v
        or sample.oldest + MIN_OBSERVED_SECONDS > estimate.captured_at
        or inputs.soc_coordinate is not None
        and inputs.soc_coordinate.phase != "tracking"
    ):
        return None
    bucket = floor(sample.soc_percent + 0.5)
    if (bridge := estimate.bridge) is None:
        return (
            _SolarGain(sample)
            if floor(inputs.start_soc_percent + 0.5) == bucket
            else None
        )
    battery = config.battery
    energy = battery.energy_wh(bridge.start_soc_percent) + bridge.delta_wh
    maximum = battery.energy_wh(battery.soc_max_percent)
    drain = bridge.drain_started_at
    if (
        sample.oldest + MIN_OBSERVED_SECONDS > bridge.began_at
        or (
            drain is not None
            and (
                drain - bridge.began_at > OUTLOOK_BRIDGE_SECONDS
                or not config.support.dc24_active
                or bridge.charging
                or bridge.stored_wh <= 0
            )
        )
        or estimate.captured_at - (drain if drain is not None else bridge.began_at)
        > OUTLOOK_BRIDGE_SECONDS
        or floor(bridge.start_soc_percent + 0.5) != bucket
        or not bridge_soc_matches(bridge, inputs.start_soc_percent, battery.capacity_wh)
        or energy <= battery.energy_wh(battery.soc_min_percent)
        # Even after some discharge, the earlier peak must fit. Any drain
        # beyond the gain makes this only a lower bound on that peak.
        or outlook_saturated(energy + (bridge.stored_wh - bridge.remaining_wh), maximum)
        or outlook_saturated(battery.energy_wh(inputs.start_soc_percent), maximum)
    ):
        return None
    return _SolarGain(sample, bridge.stored_wh, bridge.remaining_wh, bridge.charging)


def _transfer_end(
    trajectory: Trajectory, estimate: SupplyEstimate, expires: datetime
) -> datetime | None:
    """Only one continuous 48 V interruption with a scheduled return qualifies."""
    bridge = estimate.bridge
    drain = bridge.drain_started_at if bridge else None
    began = bridge.began_at if bridge else None
    if drain is not None:
        began = drain
    for dispatch in trajectory._dispatch:
        for slot, command, _ in dispatch:
            if command.inverter_on or (
                (command.support_dc48 or drain is not None) and not command.support_dc24
            ):
                return None
            start = _utc(slot.start)
            if began is None:
                if command.support_dc48:
                    continue
                if slot.pv_wh <= slot.ac_wh:
                    return None
                began = start.timestamp()
            elif command.support_dc48:
                if (
                    start < expires
                    and start.timestamp() - began <= OUTLOOK_BRIDGE_SECONDS
                ):
                    return start
                return None
    return None


def _hold_for_confirmation(
    dispatch: tuple[tuple[HourSlot, HourFlows, float], ...], until: datetime
) -> tuple[tuple[HourSlot, HourFlows, float], ...]:
    """Split only the display balance where the assumed relay delay ends."""
    parts = []
    for slot, command, limit in dispatch:
        start = _utc(slot.start)
        if (
            command.support_dc48
            and command.support_dc24
            and not command.inverter_on
            and command.extra_ac_wh <= ENERGY_EPSILON_WH
            and start < until < start + timedelta(hours=slot.duration)
        ):
            hours = (until - start).total_seconds() / 3600
            for part in (
                _slice(slot, start, hours),
                _slice(slot, until, slot.duration - hours),
            ):
                ratio = part.duration / slot.duration
                parts.append(
                    (
                        part,
                        replace(
                            command,
                            extra_ac_wh=command.extra_ac_wh * ratio,
                            feedin_wh=command.feedin_wh * ratio,
                        ),
                        limit,
                    )
                )
        else:
            parts.append((slot, command, limit))
    return tuple(parts)


def _matching_bands(
    estimate: SupplyEstimate,
    soc: float,
    discharge_w: float,
    end: datetime,
    *,
    soc_tolerance: float = 0.0,
    load_tolerance_w: float = 0.0,
) -> list[OutlookSupportBand]:
    at = end.timestamp()
    return [
        band
        for band in estimate.support_bands
        if band.soc_min - soc_tolerance <= soc <= band.soc_max + soc_tolerance
        and band.discharge_min_w - load_tolerance_w
        <= discharge_w
        <= band.discharge_max_w + load_tolerance_w
        and at + (72 - band.window_hours) * 3600
        <= band.valid_until
        <= estimate.captured_at + 72 * 3600
    ]


def _supported_power(
    config: SystemConfig,
    estimate: SupplyEstimate,
    soc: float,
    discharge_w: float,
    qualified_w: float,
    end: datetime,
    hours: float,
    charged: bool,
) -> float | None:
    """None means no local post-charge evidence. Zero is a binding veto."""
    matches = _matching_bands(estimate, soc, discharge_w, end)
    if not matches:
        return None if charged else qualified_w

    # A wider history cannot override a local taper or a voltage veto.
    window = min(band.window_hours for band in matches)
    local = [band for band in matches if band.window_hours == window]
    if any(band.voltage_v > config.support.psu48_output_voltage_v for band in local):
        return 0.0
    power = min(qualified_w, min(band.delivery_w for band in local))
    if not charged:
        return power
    lower_soc = max(band.soc_min for band in local)

    # After charging, PV has first claim on the bus. A partial contribution
    # is only transferable if the whole dispatch prefix stays in range.
    power = min(power, discharge_w)
    battery = config.battery
    drawn = (discharge_w - power) * hours / battery.eta_discharge
    available = battery.energy_wh(soc) - battery.energy_wh(lower_soc)
    return power if drawn <= available + FLOW_EPSILON_WH else 0.0


def _return_power(
    config: SystemConfig,
    gain: _SolarGain,
    soc: float,
    discharge_w: float,
    qualified_w: float,
    end: datetime,
    hours: float,
) -> tuple[float, float]:
    """Delay support until discharge has fully consumed the stored PV gain."""
    battery = config.battery
    sample = gain.observation
    bucket = floor(sample.soc_percent + 0.5)
    delay = gain.remaining_wh * battery.eta_discharge / discharge_w
    energy = battery.energy_wh(soc) - gain.remaining_wh
    power = min(qualified_w, sample.delivery_w, discharge_w)
    lower = battery.energy_wh(bucket - 0.5)
    if (
        (hours - delay) * power <= FLOW_EPSILON_WH
        or end.timestamp() > sample.oldest + 72 * 3600
        # A partial step can reconstruct exactly 80% a few ulps low.
        or discharge_w + _RETURN_LOAD_EPSILON_W < 0.8 * config.support.native48_base_w
        or energy >= battery.energy_wh(bucket + 0.5)
        or energy <= battery.energy_wh(battery.soc_min_percent) + FLOW_EPSILON_WH
    ):
        return 0.0, 0.0
    # As with historical evidence, the whole supported portion must remain
    # in the observed SOC range. The shortfall never exceeds native demand.
    drawn = (discharge_w - power) * (hours - delay) / battery.eta_discharge
    if energy - drawn < lower - FLOW_EPSILON_WH:
        return 0.0, 0.0
    return delay, power


def _estimate_flow(
    config: SystemConfig,
    soc: float,
    slot: HourSlot,
    commanded: HourFlows,
    delivery_w: float,
    expires: datetime,
    estimate: SupplyEstimate,
    charged: bool,
    gain: _SolarGain | None,
) -> tuple[HourFlows, datetime | None, bool]:
    """Settle a comparable prefix with the inverter off.

    Until actual charging the current PSU observation can persist through
    weak PV. Afterwards, only the DC shortfall after PV can be supported.
    """
    support, battery, charger = config.support, config.battery, config.charger
    native, rail = dc_loads(config, slot)
    supplied_rail = rail if commanded.support_dc24 else 0.0
    dcdc = (rail - supplied_rail) / support.dcdc_eta
    bus_load = native + dcdc
    balance = (
        slot.pv_wh
        - slot.ac_wh
        - commanded.extra_ac_wh
        - supplied_rail / support.psu24_eta
    )
    limit = charger.max_power_w * slot.duration
    standby = min(limit, charger.standby_power_w * slot.duration)
    served, intake = charger_dc_demand(
        bus_load, min(limit, max(0.0, balance)), standby, charger.eta
    )
    start = _utc(slot.start)
    end = min(expires, start + timedelta(hours=slot.duration))
    hours = min(slot.duration, (expires - start).total_seconds() / 3600)
    delay = power = 0.0
    returned = False
    if commanded.support_dc48 and served < bus_load - FLOW_EPSILON_WH:
        discharge_w = (bus_load - served) / slot.duration
        local = _supported_power(
            config, estimate, soc, discharge_w, delivery_w, end, hours, charged
        )
        if local is not None:
            power = local
        elif gain is not None:
            delay, power = _return_power(
                config, gain, soc, discharge_w, delivery_w, end, hours
            )
            returned = power > 0.0
            # Apply the same rounding tolerance at both ends of the drain.
            # A near match may veto this fallback, never grant new historical
            # credit or change plans without return evidence.
            if returned and estimate.support_bands:
                at_return = battery.soc_percent(
                    battery.energy_wh(soc) - gain.remaining_wh
                )
                if any(
                    _matching_bands(
                        estimate,
                        point,
                        discharge_w,
                        end,
                        soc_tolerance=battery.soc_percent(FLOW_EPSILON_WH),
                        load_tolerance_w=_RETURN_LOAD_EPSILON_W,
                    )
                    for point in (soc, at_return)
                ):
                    delay = power = 0.0
                    returned = False

    def settle(
        part_soc: float, part_start: datetime, part_hours: float, part_power: float
    ) -> tuple[HourFlows, datetime | None]:
        # Balance each homogeneous part separately. Averaging the delivery
        # first could cancel export before the return against later import.
        delivered = min(native, part_power * slot.duration)
        ac_balance = balance - delivered / support.psu48_eta
        charger_dc, charger_ac = served, intake
        if not charged and served < bus_load - FLOW_EPSILON_WH:
            charger_dc, charger_ac = charger_dc_demand(
                bus_load - delivered,
                min(limit, max(0.0, ac_balance)),
                standby,
                charger.eta,
            )
        grid_import = max(0.0, charger_ac - ac_balance)
        surplus = max(0.0, ac_balance - charger_ac)
        feedin = min(commanded.feedin_wh, surplus)
        surplus -= feedin

        # Each dispatch step is homogeneous. Only a residual drain can shorten
        # it further, and earlier solar service/charging has already changed SOC.
        ratio = part_hours / slot.duration
        energy = battery.energy_wh(part_soc)
        floor = battery.energy_wh(battery.soc_min_percent)
        residual = bus_load - delivered - charger_dc
        drawn = stored = charge_ac = 0.0
        floor_at = None
        if residual > FLOW_EPSILON_WH:
            drawn, _ = dc_discharge(
                energy, floor, residual * ratio, battery.eta_discharge
            )
            if energy - drawn <= floor + FLOW_EPSILON_WH:
                ratio = min(ratio, drawn * battery.eta_discharge / residual)
                floor_at = part_start + timedelta(hours=slot.duration * ratio)
        elif delivered == 0.0:
            charge_ac, stored = pv_storage_charge(
                energy,
                max(floor, battery.energy_wh(battery.soc_max_percent)),
                surplus * ratio,
                max(0.0, limit - charger_ac) * ratio,
                standby * ratio,
                charger.eta,
                battery.eta_charge,
                charger_dc * ratio,
            )
        return HourFlows(
            soc_start_percent=part_soc,
            soc_end_percent=battery.soc_percent(energy - drawn + stored),
            grid_import_wh=grid_import * ratio,
            grid_export_wh=(feedin + surplus) * ratio - charge_ac,
            battery_charge_wh=stored,
            battery_discharge_wh=drawn,
            inverter_on=False,
            inverter_output_wh=0.0,
            extra_ac_wh=commanded.extra_ac_wh * ratio,
            support_dc24=commanded.support_dc24,
            support_dc48=commanded.support_dc48,
            psu48_delivered_wh=delivered * ratio,
            psu24_delivered_wh=supplied_rail * ratio,
            dcdc_input_wh=dcdc * ratio,
            dcdc_loss_wh=(dcdc - (rail - supplied_rail)) * ratio,
            gate_open=delivered > 0.0,
            feedin_wh=feedin * ratio,
            dc_deficit_intervals=(),
            psu_grid_import_wh=min(
                grid_import,
                supplied_rail / support.psu24_eta + delivered / support.psu48_eta,
            )
            * ratio,
        ), floor_at

    if delay:
        first, _ = settle(soc, start, delay, 0.0)
        last, floor_at = settle(
            first.soc_end_percent, start + timedelta(hours=delay), hours - delay, power
        )
        settled_hours = (floor_at - start).total_seconds() / 3600 if floor_at else hours
        return (
            _settle_slot(first, [first, last], [delay, settled_hours - delay]),
            floor_at,
            returned,
        )
    flow, floor_at = settle(soc, start, hours, power)
    return flow, floor_at, returned


def operating_supply(
    config: SystemConfig, inputs: PlanInputs, result: PlanResult
) -> PlanResult:
    """Settle nominal physics with supply evidence while retaining actuator decisions.

    A strict observation cannot start again after an interruption.
    Re-settle later steps from the resulting storage energy, including PV charge
    and export at the battery ceiling. The conservative trajectory still owns
    every permission, comparison, stress proof and reserve budget.
    """
    primary = (
        _settle(config, inputs, result, inputs.psu48_supply)
        if inputs.psu48_supply is not None
        else result
    )
    estimate = inputs.supply_estimate
    if estimate is None or (
        inputs.psu48_supply is not None and inputs.psu48_supply.kind == "direct"
    ):
        return primary
    scenario = _settle(config, inputs, result, estimate)
    # Copy only the display fields, never promote this to qualified delivery.
    return replace(
        primary,
        trajectory=scenario.trajectory,
        estimated_trajectory=scenario.operating_trajectory,
        estimate_until=scenario.psu48_supply_until,
        estimate_end_soc=scenario.psu48_supply_end_soc,
        estimate_stop=scenario.psu48_supply_stop_reason,
    )


def _settle(
    config: SystemConfig,
    inputs: PlanInputs,
    result: PlanResult,
    evidence: Psu48SupplyEvidence | SupplyEstimate,
) -> PlanResult:
    accepted_trajectory = result.trajectory
    accepted_dispatch = accepted_trajectory._dispatch
    if accepted_dispatch:
        result = replace(result, trajectory=replace(result.trajectory, _dispatch=()))

    support = config.support
    now = _utc(inputs.now)
    if not 0 <= now.timestamp() - evidence.captured_at <= PSU_MEASUREMENT_MAX_AGE_S:
        return replace(result, psu48_supply_stop_reason="supply_evidence_stale")
    provisional = isinstance(evidence, SupplyEstimate) and evidence.provisional
    minimum = PROVISIONAL_OBSERVED_SECONDS if provisional else MIN_OBSERVED_SECONDS
    if evidence.observed_seconds < minimum:
        return replace(result, psu48_supply_stop_reason="supply_evidence_short")
    bridge = evidence.bridge if isinstance(evidence, SupplyEstimate) else None
    gain = (
        _initial_gain(config, inputs) if isinstance(evidence, SupplyEstimate) else None
    )
    if not (
        support.configured
        and support.coordinated
        and support.adaptive_voltage_gate
        and support.dc24_available
        and support.dc48_available
        and (not provisional or gain is not None)
        and (
            (support.dc24_active and support.dc48_active)
            if bridge is None
            else gain is not None and (support.dc24_active or not support.dc48_active)
        )
        and support.native48_base_w > 0
        and accepted_dispatch
    ):
        return replace(result, psu48_supply_stop_reason="no_matching_plan_window")
    native_w = support.native48_base_w
    delivery_w = (
        evidence.power_w if evidence.kind == "direct" else native_w - evidence.power_w
    )
    limit_w = support.psu48_max_power_w
    if evidence.kind == "reference":
        # A low grid reading does not identify the supplier. Transfer at
        # most the separately qualified share, even before any solar gain.
        assert evidence.reference_w is not None
        delivery_w = min(delivery_w, evidence.reference_w)
        if limit_w is not None:
            delivery_w = min(delivery_w, limit_w)
        if provisional and gain is not None:
            delivery_w = min(delivery_w, gain.observation.delivery_w)
    if delivery_w == 0.0:
        return replace(result, psu48_supply_stop_reason="no_positive_delivery")
    if delivery_w < 0 or (limit_w is not None and delivery_w > limit_w):
        return replace(result, psu48_supply_stop_reason="supply_power_implausible")
    delivery_w = min(native_w, delivery_w)

    required_import_w = 0.0
    if evidence.kind in ("grid_import", "estimate") or (provisional and bridge is None):
        if evidence.grid_import_w is None or evidence.grid_setpoint_w is None:
            return replace(
                result, psu48_supply_stop_reason="net_grid_plan_margin_not_met"
            )
        required_import_w = max(0.0, evidence.grid_setpoint_w) + GRID_IMPORT_MARGIN_W
        if evidence.grid_import_w <= required_import_w:
            return replace(
                result, psu48_supply_stop_reason="net_grid_plan_margin_not_met"
            )

    expiry_reason = "supply_evidence_ends"
    if isinstance(evidence, SupplyEstimate):
        # The observation only starts the scenario. It can continue through
        # comparable dispatch up to the plan's actual elapsed-time boundary.
        last_slot = inputs.slots[-1]
        forecast_end = _utc(last_slot.start) + timedelta(hours=last_slot.duration)
        valid_until = evidence.valid_until
        if provisional and gain is not None:
            valid_until = min(valid_until, gain.observation.oldest + 72 * 3600)
        if valid_until >= forecast_end.timestamp():
            expires = forecast_end
            expiry_reason = "forecast_ends"
        else:
            expires = datetime.fromtimestamp(valid_until, UTC)
    else:
        maximum_seconds = (
            GRID_IMPORT_PROJECTION_SECONDS
            if evidence.kind == "grid_import"
            else MAX_PROJECTION_SECONDS
        )
        expires = datetime.fromtimestamp(
            min(
                evidence.valid_until,
                evidence.captured_at + min(evidence.observed_seconds, maximum_seconds),
            ),
            UTC,
        )
    if expires <= now:
        return replace(result, psu48_supply_stop_reason="supply_evidence_ends")
    if evidence.kind in ("night", "grid_import") and evidence.power_w > 0:
        # Strict indirect proofs exclude PV charging, so their constant
        # residual fixes the floor time in advance. The conditional outlook
        # instead recomputes it from each step's actual storage energy.
        battery = config.battery
        available_wh = (
            max(
                0.0,
                battery.energy_wh(inputs.start_soc_percent)
                - battery.energy_wh(battery.soc_min_percent),
            )
            * battery.eta_discharge
        )
        if available_wh <= evidence.power_w * (expires - now).total_seconds() / 3600:
            expires = now + timedelta(hours=available_wh / evidence.power_w)
            expiry_reason = "net_storage_limit"
            if expires <= now:
                return replace(result, psu48_supply_stop_reason=expiry_reason)

    # Switch decisions were already validated without nominal supply. Reusing
    # the SOC/voltage switch proxy here could silently change the dispatch.
    fixed = replace(
        config,
        support=replace(support, adaptive_voltage_gate=False, gate_soc_percent=None),
    )
    if isinstance(evidence, Psu48SupplyEvidence):
        upper_factor = (
            config.reserve.upper_pv_factor
            if config.reserve.enabled
            else config.control.upper_pv_reserve
        )
        _, upper, _ = effective_uncertainty(
            inputs, config.control.predrain_pv_confidence, upper_factor
        )
        appliances_wh = appliance_run_energy(inputs.slots, inputs.appliance_runs)
    # Scaling the demand and cap to a partial slot or dispatch step can
    # shift an exact equality by a few ulps. Keep strict proofs unchanged.
    rail_tolerance = (
        0.0 if isinstance(evidence, Psu48SupplyEvidence) else FLOW_EPSILON_WH
    )
    flows = []
    soc = inputs.start_soc_percent
    covered_end = now
    covered_soc = None
    charged = bridge is not None
    if bridge is not None:
        battery = config.battery
        soc = battery.soc_percent(
            battery.energy_wh(bridge.start_soc_percent) + bridge.delta_wh
        )
    transfer_end = (
        _transfer_end(accepted_trajectory, evidence, expires)
        if isinstance(evidence, SupplyEstimate) and gain is not None
        else None
    )
    hold_until = (
        now + timedelta(minutes=5)
        if bridge is not None and not support.dc48_active
        else None
    )
    transfer_start = None
    return_support_used = False
    stop = None
    for index, (slot, accepted, dispatch) in enumerate(
        zip(inputs.slots, result.trajectory.flows, accepted_dispatch, strict=True)
    ):
        check_cancelled()
        if stop is None:
            if (
                inputs.recharge_required_ac_wh
                and inputs.recharge_required_ac_wh[index] > ENERGY_EPSILON_WH
            ):
                stop = "additional_load"
            else:
                stop = _load_stop(config, slot, rail_tolerance)
        if stop is None and isinstance(evidence, Psu48SupplyEvidence):
            upper_pv_wh = max(
                slot.pv_wh,
                min(
                    config.pv.peak_power_w * slot.duration,
                    max(slot.pv_wh * upper[index], slot.pv_p90_wh or 0.0),
                ),
            )
            # A short appliance run can inflate the average of a long slot.
            # Its energy stays in the AC balance, but only house base demand
            # establishes continuous AC deficit under the upper PV forecast.
            base_ac_wh = max(0.0, slot.ac_wh - appliances_wh[index])
            if (
                evidence.kind == "grid_import"
                and base_ac_wh - upper_pv_wh <= required_import_w * slot.duration
            ):
                stop = "net_grid_plan_margin_not_met"
            elif upper_pv_wh > (
                ENERGY_EPSILON_WH if evidence.kind == "night" else base_ac_wh
            ):
                stop = "pv_window"
        parts = []
        durations = []
        if hold_until is not None and stop is None:
            dispatch = _hold_for_confirmation(dispatch, hold_until)
        for small, commanded, limit_w in dispatch:
            start = _utc(small.start)
            end = start + timedelta(hours=small.duration)
            estimated = None
            if stop is None:
                if start != covered_end:
                    stop = "no_matching_plan_window"
                elif commanded.inverter_on or (
                    not (commanded.support_dc24 and commanded.support_dc48)
                    and (transfer_end is None or start >= transfer_end or gain is None)
                ):
                    stop = "topology_changed"
                elif commanded.extra_ac_wh > ENERGY_EPSILON_WH:
                    stop = "additional_load"
                elif isinstance(evidence, SupplyEstimate):
                    stop = _load_stop(config, small, rail_tolerance)
                    if (
                        not commanded.support_dc24
                        and support.dcdc_max_power_w is not None
                        and dc_loads(config, small)[1]
                        > support.dcdc_max_power_w * small.duration + FLOW_EPSILON_WH
                    ):
                        stop = "topology_changed"
                elif commanded.battery_charge_wh > ENERGY_EPSILON_WH:
                    stop = "pv_window"
            if stop is None and isinstance(evidence, SupplyEstimate):
                charged |= not commanded.support_dc48
                estimated, floor_at, returned = _estimate_flow(
                    config,
                    soc,
                    small,
                    commanded,
                    0.0
                    if hold_until is not None and start < hold_until
                    else delivery_w,
                    expires,
                    evidence,
                    charged,
                    gain,
                )
                return_support_used |= returned
                if gain is not None:
                    gain = gain.after(estimated, config.battery)
                charged |= estimated.battery_charge_wh > FLOW_EPSILON_WH
                if charged and transfer_start is None:
                    transfer_start = start.timestamp()
                if floor_at is not None:
                    expires = floor_at
                    expiry_reason = "net_storage_limit"
                    if expires <= start:
                        stop = expiry_reason
            if stop is not None and covered_soc is None:
                return replace(result, psu48_supply_stop_reason=stop)
            segments: tuple[tuple[HourSlot, datetime, float], ...]
            if stop is None and start < expires < end:
                hours = (expires - start).total_seconds() / 3600
                segments = (
                    (_slice(small, start, hours), expires, delivery_w),
                    (_slice(small, expires, small.duration - hours), end, 0.0),
                )
            else:
                segments = ((small, end, delivery_w if stop is None else 0.0),)
            # Storage retained by nominal support cannot enlarge already
            # allocated AC delivery even if the inverter was ON at the floor.
            limit_w = min(limit_w, commanded.inverter_output_wh / small.duration)
            for segment, segment_end, power in segments:
                ratio = segment.duration / small.duration
                flow = (
                    estimated
                    if power > 0 and estimated is not None
                    else step_hour(
                        fixed,
                        soc,
                        segment,
                        0.0 if commanded.inverter_on else 100.0,
                        commanded.extra_ac_wh * ratio,
                        commanded.support_dc24,
                        commanded.support_dc48,
                        feedin_wh=commanded.feedin_wh * ratio,
                        inverter_limit_w=limit_w,
                        psu48_native_delivery_wh=power * segment.duration,
                    )
                )
                parts.append(flow)
                durations.append(segment.duration)
                soc = flow.soc_end_percent
                if power > 0:
                    covered_end = segment_end
                    covered_soc = soc
                    if covered_end >= expires:
                        stop = expiry_reason
        flows.append(_settle_slot(accepted, parts, durations))
    assert covered_soc is not None
    return replace(
        result,
        operating_trajectory=Trajectory(
            tuple(flows),
            sum(flow.grid_import_wh for flow in flows),
            sum(flow.grid_export_wh for flow in flows),
            soc,
            return_support_used=return_support_used,
            bridge_start=transfer_start
            if return_support_used and bridge is None
            else None,
        ),
        psu48_supply_until=covered_end.timestamp(),
        psu48_supply_end_soc=covered_soc,
        psu48_supply_stop_reason=stop or "forecast_ends",
    )
