"""A revised PV forecast must preserve the supported next-morning SOC."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from core.model import (
    BatteryParams,
    ConverterParams,
    HourSlot,
    OutlookReturnEvidence,
    PlanInputs,
    ReserveParams,
    SupplyEstimate,
    SupportParams,
    SystemConfig,
)
from core.optimize import plan


@pytest.mark.parametrize("pv_wh", [(277, 294), (297, 312)], ids=["initial", "revised"])
@pytest.mark.parametrize("provisional", [False, True], ids=["qualified", "provisional"])
def test_pv_forecast_revision_preserves_next_morning_soc(pv_wh, provisional):
    now = datetime(2026, 1, 1, 10, tzinfo=UTC)
    at = now.timestamp()
    hours = [(0, 210, 72), (pv_wh[0], 179, 72.6), (pv_wh[1], 194, 73.2)]
    # The forecast ends at 08:00 UTC on the following day.
    hours.extend([(0, 210, 72)] * 19)
    slots = []
    for index, (pv, ac, dc) in enumerate(hours):
        start = now + timedelta(hours=index)
        slots.append(HourSlot(index, start, 1, start.hour, pv, ac, dc))
    config = SystemConfig(
        battery=BatteryParams(capacity_wh=5000, eta_charge=0.97, eta_discharge=0.97),
        charger=ConverterParams(eta=0.92, standby_power_w=10),
        reserve=ReserveParams(enabled=True),
        support=SupportParams(
            configured=True,
            coordinated=True,
            adaptive_voltage_gate=True,
            dc24_active=True,
            dc48_active=True,
            native48_base_w=35,
            psu48_bus_voltage_v=49.49,
            psu48_live_until=at + 300,
            psu48_max_power_w=57,
            psu48_eta=0.89,
            psu24_eta=0.89,
            dcdc_eta=0.93,
        ),
    )
    inputs = PlanInputs(now, 19, tuple(slots))
    observed_seconds = 600 if provisional else 1800
    estimate = SupplyEstimate(
        captured_at=at,
        observed_seconds=observed_seconds,
        valid_until=at + len(slots) * 3600,
        power_w=0,
        episode_start=at - observed_seconds,
        grid_import_w=210,
        grid_setpoint_w=0,
        kind="reference",
        reference_w=35,
        return_evidence=OutlookReturnEvidence(19, 49.5, 35, at - 3600),
        provisional=provisional,
    )

    without_estimate = plan(config, inputs)
    result = plan(config, replace(inputs, supply_estimate=estimate))

    assert (
        replace(
            result,
            estimated_trajectory=None,
            estimate_until=None,
            estimate_end_soc=None,
            estimate_stop=None,
        )
        == without_estimate
    )
    outlook = result.estimated_trajectory
    assert outlook is not None
    assert outlook.return_support_used
    assert result.estimate_stop == "forecast_ends"
    assert result.estimate_end_soc == pytest.approx(19, abs=0.1)
    assert without_estimate.trajectory.flows[-1].soc_end_percent == pytest.approx(
        5, abs=0.4
    )
    before, solar_first, solar_second, *after = outlook.flows
    assert before.support_dc24 and before.support_dc48
    for solar in (solar_first, solar_second):
        assert not solar.support_dc24 and not solar.support_dc48
        assert solar.psu24_delivered_wh == solar.psu48_delivered_wh == 0
        assert solar.battery_charge_wh > 0
    assert all(dark.support_dc24 and dark.support_dc48 for dark in after)
    assert sum(dark.battery_discharge_wh for dark in after) == pytest.approx(
        solar_first.battery_charge_wh + solar_second.battery_charge_wh
    )
    assert after[-1].psu48_delivered_wh == pytest.approx(35)
