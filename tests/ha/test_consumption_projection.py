"""Consumption display on the simulation's existing AC and grid balances."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.battery_manager.consumption_projection import (
    project_consumption,
    projected_grid,
)
from custom_components.battery_manager.core.model import (
    HourFlows,
    HourSlot,
    SupportParams,
    SwitchingInterval,
    Trajectory,
)

SLOT = HourSlot(
    index=0,
    start=datetime(2026, 12, 12, 10, 30, tzinfo=UTC),
    duration=0.5,
    hour_of_day=10,
    pv_wh=0,
    ac_wh=100,
    dc_wh=130,
)
FLOW = HourFlows(
    soc_start_percent=40,
    soc_end_percent=39,
    grid_import_wh=200,
    grid_export_wh=0,
    battery_charge_wh=0,
    battery_discharge_wh=30,
    inverter_on=False,
    inverter_output_wh=0,
    extra_ac_wh=50,
    support_dc24=True,
    support_dc48=True,
    psu24_delivered_wh=40,
    psu48_delivered_wh=45,
)
SUPPORT = SupportParams(configured=True, psu24_eta=0.8, psu48_eta=0.9)


def test_model_intake_uses_efficiency_and_preserves_simulated_grid_import():
    actual = project_consumption(SLOT, FLOW, SUPPORT, {})

    assert actual["psu24_ac_w"] == 100
    assert actual["psu48_ac_w"] == 100
    assert actual["ac_total_w"] == 500  # 200 W base + 100 W surplus load + 200 W PSU
    assert (
        actual["grid_import_w"] == 400
    )  # Simulated import already contains both PSUs.
    assert actual["psu_source"] == "model"
    assert "dc_estimate_w" not in actual


def test_learned_power_replaces_model_for_each_planned_fraction():
    midpoint = SLOT.start + timedelta(minutes=15)
    schedule = (
        SwitchingInterval(SLOT.start, midpoint, False, True, False),
        SwitchingInterval(
            midpoint, SLOT.start + timedelta(minutes=15 + 15), False, False, True
        ),
    )
    flow = replace(
        FLOW,
        switching_schedule=schedule,
        psu24_delivered_wh=20,
        psu48_delivered_wh=22.5,
    )
    profile = {
        "psu_learning": {
            "24": {
                "hours": 24,
                "on_hours": 3,
                "on_w": 200,
                "on_w_by_hour": [None] * 10 + [120] + [None] * 13,
            },
            "48": {"hours": 20, "on_hours": 2.5, "on_w": 1000},
        },
        "dc_estimate": {
            "hours": 4,
            "mean_w": 180,
            "mean_w_by_hour": [None] * 10 + [160] + [None] * 13,
        },
    }

    actual = project_consumption(SLOT, flow, SUPPORT, profile)

    assert actual["psu24_ac_w"] == 60
    assert actual["psu48_ac_w"] == 50
    assert actual["ac_total_w"] == 410
    assert actual["grid_import_w"] == 410  # Replace 25 modeled Wh with 30 learned Wh.
    assert actual["psu_source"] == "mixed"
    assert actual["dc_estimate_w"] == 160


@pytest.mark.parametrize(
    ("learned_w", "import_wh", "export_wh", "expected_grid_w"),
    [
        (140, 0, 30, 0),  # Extra 20 Wh consume a share of the existing export.
        (180, 0, 30, 20),  # Extra 40 Wh consume export, then import 10 Wh.
        (80, 40, 0, 60),  # 10 Wh lower intake reduce existing import.
        (0, 40, 0, 0),  # Learned zero is valid and cannot produce negative import.
    ],
)
def test_grid_import_reflects_only_difference_from_simulated_psu(
    learned_w, import_wh, export_wh, expected_grid_w
):
    flow = replace(
        FLOW,
        support_dc24=False,
        psu24_delivered_wh=0,
        grid_import_wh=import_wh,
        grid_export_wh=export_wh,
    )
    profile = {
        "psu_learning": {
            "24": {"hours": 4, "on_w": 500},
            "48": {"hours": 3, "on_w": learned_w},
        },
        "dc_estimate": {"hours": 0, "mean_w": 250},
    }

    actual = project_consumption(SLOT, flow, SUPPORT, profile)

    assert actual["psu24_ac_w"] == 0
    assert actual["psu48_ac_w"] == learned_w
    assert actual["ac_total_w"] == 300 + learned_w
    assert actual["grid_import_w"] == expected_grid_w
    assert actual["psu_source"] == "profile"
    assert "dc_estimate_w" not in actual


def test_inactive_psus_leave_end_use_and_grid_import_as_planned():
    flow = replace(
        FLOW,
        support_dc24=False,
        support_dc48=False,
        psu24_delivered_wh=0,
        psu48_delivered_wh=0,
    )
    profile = {
        "psu_learning": {
            "24": {"hours": 5, "on_w": 80},
            "48": {"hours": 6, "on_w": 60},
        }
    }

    actual = project_consumption(SLOT, flow, SUPPORT, profile)

    assert actual["psu24_ac_w"] == actual["psu48_ac_w"] == 0
    assert actual["ac_total_w"] == 300
    assert actual["grid_import_w"] == 400
    assert actual["psu_source"] == "model"


def test_schedule_measures_elapsed_time_at_fall_clock_change():
    berlin = ZoneInfo("Europe/Berlin")
    start = datetime(2026, 10, 25, 2, 45, tzinfo=berlin)
    midpoint = datetime(2026, 10, 25, 2, 0, tzinfo=berlin, fold=1)
    end = datetime(2026, 10, 25, 2, 15, tzinfo=berlin, fold=1)
    flow = replace(
        FLOW,
        support_dc48=False,
        psu24_delivered_wh=20,
        psu48_delivered_wh=0,
        switching_schedule=(
            SwitchingInterval(start, midpoint, False, True, False),
            SwitchingInterval(midpoint, end, False, False, False),
        ),
    )
    profile = {"psu_learning": {"24": {"hours": 8, "on_w": 120}}}

    actual = project_consumption(
        replace(SLOT, start=start, hour_of_day=2), flow, SUPPORT, profile
    )

    assert actual["psu24_ac_w"] == 60
    assert actual["grid_import_w"] == 410


def test_stale_evidence_uses_model_independently_on_each_rail():
    profile = {
        "psu_learning": {
            "24": {"on_hours": 5, "on_w": 300, "stale": True},
            "48": {"on_hours": 5, "on_w": 160, "stale": False},
        },
        "dc_estimate": {"hours": 5, "mean_w": 200, "stale": True},
    }

    actual = project_consumption(SLOT, FLOW, SUPPORT, profile)

    assert actual["psu24_ac_w"] == 100
    assert actual["psu48_ac_w"] == 160
    assert actual["psu_source"] == "mixed"
    assert "dc_estimate_w" not in actual


def test_projected_grid_balances_daily_totals_and_preserves_original_dispatch():
    slot = replace(SLOT, pv_wh=220)
    exporting = replace(FLOW, grid_import_wh=0, grid_export_wh=30, psu_grid_import_wh=0)
    trajectory = Trajectory(
        flows=(FLOW, exporting),
        total_import_wh=200,
        total_export_wh=30,
        end_soc_percent=39,
    )
    learned = {"psu_learning": {"24": {"on_hours": 5, "on_w": 120}}}
    points = [
        {"duration_h": SLOT.duration, **project_consumption(SLOT, FLOW, SUPPORT, {})},
        {
            "duration_h": slot.duration,
            **project_consumption(slot, exporting, SUPPORT, learned),
        },
    ]
    model_export = {
        "duration_h": slot.duration,
        **project_consumption(slot, exporting, SUPPORT, {}),
    }
    assert projected_grid(trajectory, [points[0], model_export]) is trajectory

    actual = projected_grid(trajectory, points)

    assert actual.flows[0] == FLOW
    assert actual.flows[1] == replace(exporting, grid_export_wh=20)
    assert actual.total_import_wh == 200
    assert actual.total_export_wh == 20
    assert actual.end_soc_percent == trajectory.end_soc_percent
    assert trajectory.flows[1].grid_export_wh == trajectory.total_export_wh == 30

    importing_point = {
        "duration_h": SLOT.duration,
        **project_consumption(SLOT, FLOW, SUPPORT, learned),
    }
    imported = projected_grid(trajectory, [importing_point, points[1]])
    assert imported.total_import_wh == pytest.approx(210)
    assert imported.flows[0] == replace(
        FLOW, grid_import_wh=210, psu_grid_import_wh=110
    )
    assert trajectory.flows[0].psu_grid_import_wh is None


@pytest.mark.parametrize(("import_wh", "export_wh"), [(0, 0), (2, 0), (0, 18), (2, 18)])
def test_lower_psu_intake_never_invents_export_or_battery_energy(import_wh, export_wh):
    """The last quarter hour needs 7.2 Wh instead of 10.79 Wh. No new source."""
    start = datetime(2026, 12, 30, 12, tzinfo=UTC)
    end = start + timedelta(hours=1)
    slot = replace(SLOT, start=start, duration=1, hour_of_day=12, pv_wh=344.32)
    flow = replace(
        FLOW,
        grid_import_wh=import_wh,
        grid_export_wh=export_wh,
        psu24_delivered_wh=9.6,
        psu48_delivered_wh=0,
        support_dc48=False,
        battery_charge_wh=45,
        battery_discharge_wh=0,
        switching_schedule=(
            SwitchingInterval(start, end - timedelta(minutes=15), False, False, False),
            SwitchingInterval(end - timedelta(minutes=15), end, False, True, False),
        ),
    )
    plan = Trajectory(
        flows=(flow,),
        total_import_wh=import_wh,
        total_export_wh=export_wh,
        end_soc_percent=39,
    )
    profile = {"psu_learning": {"24": {"hours": 4, "on_w": 28.8}}}
    point = project_consumption(slot, flow, replace(SUPPORT, psu24_eta=0.89), profile)
    assert point["psu24_ac_w"] == 7.2
    assert point["grid_import_w"] == 0
    assert point["grid_export_w"] == export_wh
    actual = projected_grid(plan, [{"duration_h": 1, **point}])
    assert actual.total_export_wh == export_wh
    assert actual.total_import_wh == 0
    assert actual.flows[0].battery_charge_wh == 45
    assert actual.flows[0].battery_discharge_wh == 0
