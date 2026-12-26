"""Replan from virtual meter reports, without injecting a supply estimate."""

from dataclasses import dataclass, replace
from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util
from test_outlook_references import _METER
from test_outlook_references import measurement as measurement
from test_psu_net_discharge import (
    _DCDC,
    _LIMIT,
    _PCC,
    _POWER,
    _PSU24,
    _PSU48,
    _PV,
    _SETPOINT,
    _report,
    _set,
)
from test_psu_net_discharge import runtime as runtime

from custom_components.battery_manager.core.model import (
    BatteryParams,
    ConverterParams,
    HourSlot,
    PlanInputs,
    ReserveParams,
    SupportParams,
    SystemConfig,
)
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.gate_learning import GateSample
from custom_components.battery_manager.voltage_gate import requested_dc48


def plant(now, active24, active48, volts):
    return SystemConfig(
        battery=BatteryParams(capacity_wh=5000, eta_charge=0.97, eta_discharge=0.97),
        charger=ConverterParams(max_power_w=2300, eta=0.92, standby_power_w=10),
        reserve=ReserveParams(enabled=True),
        support=SupportParams(
            configured=True,
            coordinated=True,
            adaptive_voltage_gate=True,
            dc24_active=active24,
            dc48_active=active48,
            native48_base_w=35,
            psu48_bus_voltage_v=volts,
            psu48_live_until=now.timestamp() + 300,
            psu48_max_power_w=56.994,
            psu48_eta=0.89,
            psu24_eta=0.89,
            dcdc_eta=0.93,
            psu48_on_voltage_v=49.56,
        ),
    )


@dataclass(frozen=True)
class _MeterReading:
    energy: float
    watts: float
    soc: int
    volts: float
    meter: float
    pv: float
    pcc: float


def _plant_tick(profile, case, offset, energy, on24, on48):
    """Advance the independent plant by 30 seconds from actual rail states."""
    ix = max(0, (offset - 1) // 3600)
    pv, ac, dc = profile[ix]
    if case == "large" and 3600 < offset <= 7200:
        # A higher measured yield than forecast crosses two rounded
        # SOC boundaries and drains past the original three hours.
        pv += 65
    load = ac + ((dc - 35) / 0.89 if on24 else 0)
    demand = 35 + (0 if on24 else (dc - 35) / 0.93)
    generated = max(0, pv - load - 10) * 0.92
    high = energy > 950.00001 or generated > demand
    supply = on48 and not high and not (case == "failed" and offset >= 7200)
    watts = generated - demand + (max(0, demand - generated) if supply else 0)
    if case == "second" and offset == 8100:
        watts = 10
    energy += watts / 120 * (0.97 if watts > 0 else 1 / 0.97)
    soc = round(energy / 50)
    volts = 49.65 if high or case == "late_veto" and 7200 < offset <= 10800 else 49.49
    meter = (61 if supply else 1) if on48 else 0
    pcc = load + meter - pv + (generated / 0.92 + 10 if generated else 0)
    return _MeterReading(energy, watts, soc, volts, meter, pv, pcc)


def _plan_with_outlook(runtime, profile, offset, now, start, on24, on48, reading):
    """Attach a fresh estimate and prove that the control plan did not change."""
    volts, soc = reading.volts, reading.soc
    slots = []
    for j in range(offset // 3600, len(profile)):
        time = max(now, start + timedelta(hours=j))
        duration = (start + timedelta(hours=j + 1) - time).total_seconds() / 3600
        solar, house, rail = profile[j]
        slots.append(
            HourSlot(
                len(slots),
                time,
                duration,
                time.hour,
                solar * duration,
                house * duration,
                rail * duration,
            )
        )
    config = plant(now, on24, on48, volts)
    raw = PlanInputs(
        now, soc, tuple(slots), soc_coordinate=runtime.coordinate_snapshot(now)
    )
    inputs = replace(
        raw, supply_estimate=runtime.outlook.capture(raw, config.support, now)
    )
    result = plan(config, inputs)
    assert replace(
        result,
        estimated_trajectory=None,
        estimate_stop=None,
        estimate_until=None,
        estimate_end_soc=None,
    ) == plan(config, raw)
    return config, raw, inputs, result


@pytest.mark.parametrize(
    "case",
    [
        "switch",
        "held",
        "drop",
        "early_drop",
        "late_veto",
        "veto",
        "cycle",
        "failed",
        "gap",
        "large",
        "rail_loss",
        "invalid_rail",
        "saturation",
        "second",
        "inverter",
        "manual",
        "timeout",
        "early",
        "soc",
    ],
)
async def test_replanning_through_pv_transfer(
    hass, freezer, runtime, measurement, case
):
    owner = runtime.owner
    owner._reserve_power = owner._read_float
    owner.data = {}
    owner.async_update_listeners = lambda: None
    owner._entity_tristate = lambda e: hass.states.get(e).state == "on"
    owner.support_handed_over = lambda k: False
    owner.raw_config.pop("operation_pv_power_entity")
    if case == "saturation":
        owner.raw_config["battery_max_soc_percent"] = 19.2
    freezer.move_to("2026-12-17T00:00:00Z")
    runtime.start_observing()
    start = dt_util.utcnow() + timedelta(minutes=30)
    # Synthetic short solar interval. Forecast and physical plant are
    # computed separately, so a failed source cannot validate itself.
    profile = [(0, 210, 72), (294.77, 181.5, 72.6), (267.2, 209.1, 73.2)] + [
        (0, 210, 72)
    ] * 10
    on24 = on48 = True
    energy = 950.0
    records = {}
    for step in range(661 if case == "large" else 541):
        offset = (step - 60) * 30
        reading = _plant_tick(profile, case, offset, energy, on24, on48)
        energy = reading.energy
        await _report(
            hass,
            freezer,
            seconds=30 if step else 0,
            watts=reading.watts,
            soc=reading.soc,
            voltage=reading.volts,
            skip=(_POWER,) if case == "gap" and offset == 4500 else (),
            **{
                _PCC: reading.pcc,
                _SETPOINT: 0,
                _METER: reading.meter,
                _PV: reading.pv,
            },
        )
        if case in ("switch", "late_veto"):
            runtime.observe(dt_util.utcnow())
        if case == "rail_loss" and offset == 8100:
            assert runtime.outlook.transfer.energy.drain_started_at is not None
            _set(hass, _PSU24, "off")
            await hass.async_block_till_done()
            assert runtime.outlook.transfer is None
            assert owner.data["soc_outlook"]["status"] == "unavailable"
            return
        if case == "early_drop" and offset == 9690:
            assert runtime.outlook.transfer.returned
            for _ in range(4):
                await _report(
                    hass,
                    freezer,
                    watts=-30,
                    soc=19,
                    voltage=49.49,
                    **{_PCC: 220, _SETPOINT: 0, _METER: 1},
                )
            assert runtime.outlook.transfer is None
            assert owner.data["soc_outlook"]["status"] == "unavailable"
            return
        if case == "early" and offset == 1800:
            _set(hass, _PSU48, "off")
            await hass.async_block_till_done()
            assert runtime.outlook.transfer is None
            assert owner.data["soc_outlook"]["status"] == "unavailable"
            return
        if case == "drop" and offset == 9930:
            assert runtime.outlook.transfer.returned
            await _report(
                hass,
                freezer,
                watts=-35,
                soc=19,
                voltage=49.49,
                **{_PCC: 220, _SETPOINT: 0, _METER: 1},
            )
            assert runtime.outlook.transfer is None
            assert owner.data["soc_outlook"]["status"] == "unavailable"
            return
        if offset == 5400:
            if case == "cycle":
                assert not on48
                for state in ("on", "off"):
                    _set(hass, _PSU48, state)
                    await hass.async_block_till_done()
                assert runtime.outlook.transfer is None
                assert owner.data["soc_outlook"]["status"] == "unavailable"
                return
            if case == "inverter":
                _set(hass, _LIMIT, 50)
                await hass.async_block_till_done()
                assert runtime.outlook.transfer is None
                assert owner.data["soc_outlook"]["status"] == "unavailable"
                return
            if case == "manual":
                owner.support_handed_over = lambda k: k == "dc48"
            if case == "timeout":
                freezer.tick(31)
                runtime.outlook._check_transfer(dt_util.utcnow())
                assert runtime.outlook.transfer is None
                assert owner.data["soc_outlook"]["status"] == "unavailable"
                return
            if case == "soc":
                _set(hass, "sensor.battery_soc", 22)
                await hass.async_block_till_done()
                assert runtime.outlook.transfer is None
                return
        if offset < 0 or offset % 900:
            continue
        now = dt_util.utcnow()
        config, raw, inputs, result = _plan_with_outlook(
            runtime, profile, offset, now, start, on24, on48, reading
        )
        if case == "invalid_rail" and offset == 5400:
            assert runtime.outlook.transfer is not None
            owner.raw_config["support_dcdc_feedback"] = 32
            assert runtime.outlook.capture(raw, config.support, now) is None
            assert runtime.outlook.transfer is None
            assert owner.data["soc_outlook"]["status"] == "unavailable"
            return
        if case == "late_veto" and offset == 10800:
            assert not on48
            current = runtime.outlook.capture(raw, config.support, now)
            assert current.support_bands and all(
                b.delivery_w == 0 for b in current.support_bands
            )
            assert not result.estimated_trajectory.return_support_used
            return
        if case == "veto" and offset == 5400:
            assert not on48 and not inputs.supply_estimate.support_bands
            runtime.learner.samples = [
                GateSample(now.timestamp() - age, 19, 49.65, 35 / 49.65)
                for age in (600, 300, 0)
            ]
            stale = runtime.outlook.publish(inputs, result, config.support, now)
            assert stale["status"] == "unavailable" and stale["reason"] == "changed"
            current = runtime.outlook.capture(raw, config.support, now)
            assert current.support_bands and all(
                b.delivery_w == 0 for b in current.support_bands
            )
            projected = plan(config, replace(raw, supply_estimate=current))
            assert not projected.estimated_trajectory.return_support_used
            assert projected.estimated_trajectory.flows[-1].psu48_delivered_wh == 0
            return
        published = runtime.outlook.publish(inputs, result, config.support, now)
        owner.data = {"soc_outlook": published}
        records[offset] = published
        if case == "large" and offset in (7200, 14400, 16200):
            bridge = inputs.supply_estimate.bridge
            if offset == 7200:
                assert reading.soc == 21
                assert bridge.stored_wh == pytest.approx(energy_at_peak(case), abs=0.7)
                assert result.estimated_trajectory.flows[0].psu48_delivered_wh == 0
            else:
                assert bridge.drain_started_at == start.timestamp() + 7230
                assert (
                    bridge.remaining_wh > 0
                    if offset == 14400
                    else runtime.outlook.transfer.returned
                )
        if not offset:
            assert published["status"] == "estimated"
            assert result.estimated_trajectory.bridge_start == start.timestamp() + 3600
        desired = runtime.apply(
            config,
            {"dc24": result.support_dc24_now, "dc48": requested_dc48(result)},
            now,
        )
        if case in ("switch", "cycle", "veto", "late_veto"):
            on24, on48 = desired["dc24"], desired["dc48"]
            for entity, value in ((_PSU24, on24), (_PSU48, on48), (_DCDC, not on24)):
                if owner._entity_tristate(entity) != value:
                    _set(hass, entity, "on" if value else "off")
        # Before the small gain is exhausted, standby and failed supply
        # are observationally identical. Demand is measurable again at +2:45.
        if (case in ("failed", "gap", "saturation", "second") and offset == 9900) or (
            case == "manual" and offset == 5400
        ):
            assert published["status"] == "unavailable"
            return
    assert case in ("switch", "held", "large")
    assert all(
        v["status"] == "estimated" and 18.4 < v["soc"][-1] < 19.6
        for v in records.values()
    ), [(k, v.get("reason"), v.get("end_soc")) for k, v in records.items()]
    assert records[7200]["transition_delta_wh"] == pytest.approx(
        energy_at_peak(case), abs=0.7 if case == "large" else 0.3
    )
    assert abs(records[0]["soc"][-1] - energy / 50) < 0.5


def energy_at_peak(case):
    # DC/DC transfer when both relays open, rail on mains otherwise.
    if case == "switch":
        return ((294.77 - 181.5 - 10) * 0.92 - 35 - 37.6 / 0.93) * 0.97
    pv = 359.77 if case == "large" else 294.77
    return ((pv - 181.5 - 37.6 / 0.89 - 10) * 0.92 - 35) * 0.97
