"""Numerical acceptance boundaries for pre-drain, BM-PLAN-046/048."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from core.model import (
    BatteryParams,
    ControlParams,
    ConverterParams,
    HourSlot,
    PlanInputs,
    SurplusLoad,
    SurplusLoadState,
    SystemConfig,
)
from core.optimize import plan
from core.simulate import simulate


def _scenario(pv_wh, *, soc, battery, charger_eta=1, inverter_eta=1):
    """No other demand or standby affects the measured export difference."""
    now = datetime(2026, 7, 4, 6)
    config = SystemConfig(
        battery=battery,
        charger=ConverterParams(2000, charger_eta, 0),
        inverter=ConverterParams(2000, inverter_eta, 0),
        control=ControlParams(predrain_pv_confidence=1, upper_pv_reserve=1),
        loads=(
            SurplusLoad(
                "dehumidifier",
                "Dehumidifier",
                400,
                min_runtime_min=60,
                battery_tolerance=0.15,
            ),
        ),
    )
    inputs = PlanInputs(
        now,
        soc,
        tuple(
            HourSlot(i, now + timedelta(hours=i), 1, now.hour + i, pv, 0, 0)
            for i, pv in enumerate(pv_wh)
        ),
    )
    return config, inputs


_charge_paths = pytest.mark.parametrize(
    "charger_eta,charge_eta", [(0.9, 0.9), (0.81, 1.0), (1.0, 0.81)]
)
_return_paths = pytest.mark.parametrize(
    "discharge_eta,inverter_eta,accepted",
    [
        (0.993, 0.950, True),
        (0.994, 0.950, False),
        (0.950, 0.993, True),
        (0.950, 0.994, False),
    ],
)


@_charge_paths
@_return_paths
def test_round_trip_efficiency_changes_the_actual_block_decision(
    charger_eta, charge_eta, discharge_eta, inverter_eta, accepted
):
    """BM-PLAN-048: 260 Wh recovered lies between 259.799 and 260.060 Wh.

    The battery needs 810 Wh to fill. At 81% combined charge efficiency,
    1,000 Wh of the 1,260 Wh forecast suffice. The candidate runs
    entirely on PV, so varying either return-path efficiency changes only the
    opportunity gate. Omitting any of the four losses rejects the positive case.
    """
    config, inputs = _scenario(
        (400, 860),
        soc=90,
        battery=BatteryParams(16200, 5, 95, charge_eta, discharge_eta),
        charger_eta=charger_eta,
        inverter_eta=inverter_eta,
    )
    result = plan(config, inputs)
    base = simulate(config, inputs, result.threshold_percent)
    candidate = simulate(config, inputs, result.threshold_percent, extra_ac_wh=(400, 0))
    assert base.total_export_wh == pytest.approx(260)
    assert candidate.total_export_wh == pytest.approx(0)
    assert candidate.total_import_wh == base.total_import_wh == 0
    assert candidate.min_soc_percent == pytest.approx(90)
    assert candidate.max_soc_percent == pytest.approx(94.3)
    assert base.max_soc_percent == pytest.approx(95)
    assert result.load_plans[0].allocations == (((0, 1, 3, 400),) if accepted else ())
    assert result.load_plans[0].run_hours == ((1, 0) if accepted else (0, 0))
    assert result.trajectory == (candidate if accepted else base)


@_charge_paths
@_return_paths
def test_storage_pass2_uses_round_trip_at_the_booking_boundary(
    charger_eta, charge_eta, discharge_eta, inverter_eta, accepted
):
    """BM-PLAN-048: the same 260 Wh C1 boundary also governs storage bets.

    The first hour secures the daily maximum. The storage load can only
    start at 07:00, with 100 Wh of PV and 300 Wh drawn via the inverter.
    The final 160 Wh refill part of that draw but the last half-hour alone
    is too short for a new run. All 260 Wh of baseline export disappear.
    """
    config, inputs = _scenario(
        (0, 100, 160),
        soc=95,
        battery=BatteryParams(4000, 5, 95, charge_eta, discharge_eta),
        charger_eta=charger_eta,
        inverter_eta=inverter_eta,
    )
    storage = replace(config.loads[0], energy_limited=True, capacity_wh=400)
    config = replace(config, loads=(storage,))
    inputs = replace(
        inputs,
        slots=(*inputs.slots[:-1], replace(inputs.slots[-1], duration=0.5)),
        load_states=(SurplusLoadState(storage.load_id, soc_percent=0),),
    )
    result = plan(config, inputs)
    base = simulate(config, inputs, result.threshold_percent)
    candidate = simulate(
        config, inputs, result.threshold_percent, extra_ac_wh=(0, 400, 0)
    )
    assert base.total_export_wh == pytest.approx(260)
    assert candidate.total_export_wh == pytest.approx(0)
    assert candidate.total_import_wh == base.total_import_wh == 0
    assert candidate.max_soc_percent == base.max_soc_percent == pytest.approx(95)
    assert result.load_plans[0].allocations == (((1, 1, 2, 400),) if accepted else ())
    assert result.load_plans[0].run_hours == ((0, 1, 0) if accepted else (0, 0, 0))
    assert result.trajectory == (candidate if accepted else base)


@pytest.mark.parametrize(
    "second_peak,block_start,block_hours", [(500, 3, 1), (900, 2, 2)]
)
def test_two_export_windows_share_one_latest_block_before_the_first_peak(
    second_peak, block_start, block_hours
):
    """BM-PLAN-046: a larger second window moves only the first block's start."""
    config, inputs = _scenario(
        (0, 0, 0, 0, 300, 0, 0, second_peak),
        soc=95,
        battery=BatteryParams(4000, 5, 95, 1, 1),
    )
    result = plan(config, inputs)
    load = result.load_plans[0]
    # The direct run at 13:00 absorbs 400 Wh. This leaves distinct export
    # windows at 10:00 and 13:00, separated by two hours without production.
    assert [a for a in load.allocations if a[2] == 1] == [(7, 1, 1, 400)]
    direct = simulate(
        config, inputs, result.threshold_percent, extra_ac_wh=(0,) * 7 + (400,)
    )
    assert [f.grid_export_wh for f in direct.flows] == pytest.approx(
        [0, 0, 0, 0, 300, 0, 0, second_peak - 400]
    )
    assert [a for a in load.allocations if a[2] == 3] == [
        (block_start, block_hours, 3, direct.total_export_wh)
    ]
    assert load.run_hours == (0,) * block_start + (1,) * block_hours + (0, 0, 0, 1)
    assert inputs.slots[block_start + block_hours].hour_of_day == 10
    assert result.trajectory.total_import_wh == result.trajectory.total_export_wh == 0
    assert result.trajectory.end_soc_percent == pytest.approx(95)
