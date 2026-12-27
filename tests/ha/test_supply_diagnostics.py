"""Channel-level DC evidence and independent energy checks for the HA outlook."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import DCDC, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_outlook_transfer import plant
from test_psu_forecast_display import AC_INPUT
from test_psu_forecast_display import forecast_sensor as forecast_sensor
from test_voltage_gate_runtime import fresh
from test_voltage_gate_runtime import gate as gate

from custom_components.battery_manager.core.model import (
    DCDeficitInterval,
    HourFlows,
    HourSlot,
    PlanInputs,
    SupplyEstimate,
    Trajectory,
)
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.dc24_stability import (
    AC_IN,
    AC_OUT,
    BATTERY_ENTITY,
    ESS_MODE,
    ESS_OVERRIDE,
    ESS_SETPOINT,
    IMPORT_ENTITY,
    MAX_48_STATUS_AGE,
    MAX_AGE,
    PSU48_FEEDBACK,
    PV_ENTITY,
    RAIL_UPPER_W,
)
from custom_components.battery_manager.load_actuation import ActorRequest
from custom_components.battery_manager.supply_diagnostics import deficit_diagnostics

PV, BATTERY, IMPORT = "sensor.local_pv", "sensor.local_battery", "sensor.local_grid"


@pytest.mark.parametrize(
    ("raw", "attributes", "elapsed", "status", "reason"),
    [
        (None, {}, 0, "missing", "state_missing"),
        ("unavailable", {"unit_of_measurement": "W"}, 0, "missing", "unavailable"),
        ("unknown", {}, 0, "missing", "unknown"),
        ("12", {"unit_of_measurement": "W"}, MAX_AGE, "valid", None),
        ("12", {"unit_of_measurement": "W"}, MAX_AGE + 1, "stale", "stale_report"),
        ("12", {"unit_of_measurement": "W"}, -1, "contradictory", "future_report"),
        ("12", {}, 0, "invalid", "unit_missing"),
        ("12", {"unit_of_measurement": "V"}, 0, "invalid", "invalid_unit"),
        ("oops", {"unit_of_measurement": "W"}, 0, "invalid", "not_numeric"),
        ("inf", {"unit_of_measurement": "kW"}, 0, "invalid", "nonfinite"),
        ("12", {"restored": True}, 0, "invalid", "restored"),
        ("12", {"assumed_state": True}, 0, "invalid", "assumed_state"),
        ("-1", {"unit_of_measurement": "W"}, 0, "contradictory", "negative_generation"),
    ],
)
async def test_pv_rejection_is_assigned_to_the_individual_channel(
    rig, hass, raw, attributes, elapsed, status, reason
):
    c, calls, *_ = rig
    c.raw_config.update({PV_ENTITY: PV, BATTERY_ENTITY: BATTERY, IMPORT_ENTITY: IMPORT})
    if raw is not None:
        hass.states.async_set(PV, raw, attributes)
    hass.states.async_set(BATTERY, "-0.013", {"unit_of_measurement": "kW"})
    hass.states.async_set(IMPORT, "-2", {"unit_of_measurement": "W"})
    at = hass.states.get(BATTERY).last_reported.timestamp()
    report_time = (
        hass.states.get(PV).last_reported.timestamp() if raw is not None else at
    )
    # Compare each role to the same snapshot timestamp while exercising the
    # PV age edge independently from the other channels' age.
    rows = c.dc24_stability.measurement_diagnostics(report_time + elapsed)
    pv = rows["pv"]
    assert pv["entity_id"] == PV
    assert pv["status"] == status
    assert pv["reason"] == reason
    assert (
        pv["age_seconds"] == pytest.approx(elapsed)
        if raw is not None
        else pv["age_seconds"] is None
    )
    assert pv["unit"] == attributes.get("unit_of_measurement")
    assert rows["battery"]["role"] == "battery_terminal_charge_positive"
    assert rows["battery"]["power_w"] == -13
    assert rows["grid_import"]["role"] == "qualified_grid_import_positive"
    assert rows["grid_import"]["power_w"] == -2
    assert calls == []


async def test_duplicate_bindings_and_missing_ess_channels_remain_visible(rig, hass):
    c, calls, *_ = rig
    c.raw_config.update(
        {
            PV_ENTITY: PV,
            BATTERY_ENTITY: PV,
            ESS_MODE: True,
            AC_IN: "sensor.local_ac_in",
            AC_OUT: "sensor.local_ac_out",
            ESS_SETPOINT: "number.local_grid_setpoint",
            ESS_OVERRIDE: "number.local_grid_override",
            RAIL_UPPER_W: 100,
        }
    )
    hass.states.async_set(PV, "12", {"unit_of_measurement": "W"})
    stability = c.dc24_stability
    rows = stability.measurement_diagnostics(dt_util.utcnow().timestamp())
    for name in ("pv", "battery"):
        assert rows[name]["status"] == "contradictory"
        assert rows[name]["reason"] == "shared_binding"
    assert rows["grid_import"]["reason"] == "not_configured"
    for name in ("ac_in", "ac_out", "grid_setpoint", "ess_override"):
        assert rows[name]["status"] == "missing"
        assert rows[name]["reason"] == "state_missing"
    assert calls == []


@pytest.mark.freeze_time(real_asyncio=True)
async def test_physical_48v_witness_distinguishes_state_age_and_order(
    rig, hass, freezer
):
    c, calls, *_ = rig
    witness = "binary_sensor.local_psu48"
    c.raw_config.update({ESS_MODE: True, PSU48_FEEDBACK: witness})
    stability = c.dc24_stability

    def feedback():
        return stability.feedback_diagnostics(dt_util.utcnow().timestamp())["psu48"]

    assert feedback()["reason"] == "feedback_unconfirmed"
    hass.states.async_set(witness, "on")
    assert feedback()["status"] == "contradictory"
    assert feedback()["reason"] == "actor_disagrees"
    assert feedback()["state"] is True
    hass.states.async_set(witness, "off", {"assumed_state": True})
    assert feedback()["reason"] == "assumed_state"
    hass.states.async_set(witness, "off", {"restored": True})
    assert feedback()["reason"] == "restored"
    hass.states.async_set(witness, "off")
    assert feedback()["status"] == "confirmed"
    assert feedback()["state"] is False
    freezer.tick(timedelta(seconds=MAX_48_STATUS_AGE))
    assert feedback()["status"] == "confirmed"
    freezer.tick(timedelta(seconds=1))
    assert feedback()["status"] == "stale"
    assert feedback()["age_seconds"] == MAX_48_STATUS_AGE + 1
    hass.states.async_set(witness, "off")
    c._supply_actor_requests[PSU48] = ActorRequest(False, dt_util.utcnow(), "pending")
    assert feedback()["reason"] == "command_unconfirmed"
    freezer.tick(timedelta(seconds=1))
    c._supply_actor_requests[PSU48] = ActorRequest(False, dt_util.utcnow(), "confirmed")
    assert feedback()["reason"] == "report_predates_transition"
    hass.states.async_set(witness, "off")
    assert feedback()["status"] == "confirmed"
    assert calls == []


async def test_knx_48v_diagnostics_do_not_use_the_actor_echo(rig):
    c, calls, *_ = rig
    stability = c.dc24_stability
    c.raw_config[ESS_MODE] = True
    at = dt_util.utcnow().timestamp()

    def feedback():
        return stability.feedback_diagnostics(at)["psu48"]

    assert feedback()["reason"] == "feedback_not_configured"
    c.raw_config[PSU48_FEEDBACK] = PSU48
    assert feedback()["reason"] == "feedback_ineligible"
    c.raw_config[PSU48_FEEDBACK] = "2/1/32@1.2.34"
    assert feedback()["reason"] == "feedback_unconfirmed"
    stability.knx48 = (False, at + 1)
    assert feedback()["reason"] == "future_report"
    stability.knx48 = (False, at)
    assert feedback()["status"] == "confirmed"
    assert feedback()["binding"] == "2/1/32@1.2.34"
    assert calls == []


def test_storage_limit_deficit_from_the_remaining_elapsed_forecast():
    now = datetime(2032, 1, 21, 20, 33, 17, tzinfo=UTC)
    durations = (1283 / 3600, 1, 1)
    slots = []
    start = now
    for i, duration in enumerate(durations):
        slots.append(
            HourSlot(i, start, duration, start.hour, 0, 220 * duration, 60 * duration)
        )
        start += timedelta(hours=duration)
    config = plant(now, True, True, 49.49)
    config = replace(
        config,
        support=replace(config.support, dc24_forced_on=True, dc48_forced_on=True),
    )
    start_soc = 5.1
    residual_w = 20
    estimate = SupplyEstimate(
        now.timestamp(),
        1800,
        start.timestamp(),
        residual_w,
        now.timestamp() - 1800,
        360,
        0,
    )
    inputs = PlanInputs(now, start_soc, tuple(slots), supply_estimate=estimate)
    result = plan(config, inputs)
    assert (
        result.trajectory
        == plan(config, replace(inputs, supply_estimate=None)).trajectory
    )
    assert result.estimated_trajectory is not None
    assert result.estimate_until is not None
    boundary = datetime.fromtimestamp(result.estimate_until, UTC)
    reserve_wh = 5000 * (start_soc - 5) / 100
    expected_cover_time = timedelta(hours=reserve_wh * 0.97 / residual_w)
    assert boundary == now + expected_cover_time
    assert result.estimate_end_soc == pytest.approx(5)
    assert result.estimate_stop == "net_storage_limit"

    rows, total = deficit_diagnostics(
        inputs.slots,
        result.estimated_trajectory,
        5,
        basis="conditional",
        window_end=boundary,
        stop_reason=result.estimate_stop,
    )
    assert datetime.fromisoformat(rows[0]["start"]) == boundary
    assert datetime.fromisoformat(rows[-1]["end"]) == start
    for row in rows:
        elapsed = datetime.fromisoformat(row["end"]) - datetime.fromisoformat(
            row["start"]
        )
        assert row["unserved_dc_wh"] == pytest.approx(
            35 * elapsed.total_seconds() / 3600
        )
        assert row["reason"] == "net_storage_limit"
        assert row["basis"] == "conservative"
    assert total == pytest.approx(35 * (start - boundary).total_seconds() / 3600)
    assert total == pytest.approx(sum(row["unserved_dc_wh"] for row in rows))


def test_legacy_slot_energy_is_split_at_expiry_through_the_autumn_fold():
    start = datetime(2026, 10, 25, 2, 35, tzinfo=ZoneInfo("Europe/Berlin"))
    expiry = datetime(2026, 10, 25, 1, 5, tzinfo=UTC)
    slot = HourSlot(0, start, 1, 2, 0, 100, 50)
    flow = HourFlows(5, 5, 0, 0, 0, 0, False, 0, 0, True, True, unserved_dc_wh=8.117)
    trajectory = Trajectory((flow,), 0, 0, 5)
    rows, total = deficit_diagnostics(
        (slot,),
        trajectory,
        5,
        basis="conditional",
        window_end=expiry,
        stop_reason="supply_evidence_ends",
    )
    before, after = rows
    assert before["end"] == after["start"] == expiry.isoformat()
    assert before["start"] == "2026-10-25T00:35:00+00:00"
    assert after["end"] == "2026-10-25T01:35:00+00:00"
    assert (before["basis"], after["basis"]) == ("conditional", "conservative")
    assert (before["reason"], after["reason"]) == (
        "dc_shortfall_at_storage_floor",
        "supply_evidence_ends",
    )
    assert before["resolution"] == after["resolution"] == "slot"
    assert before["unserved_dc_wh"] == after["unserved_dc_wh"] == 8.117 / 2
    assert total == 8.117

    actual = DCDeficitInterval(start, expiry, 8.117)
    slots = (slot,)
    trajectory = replace(
        trajectory, flows=(replace(flow, dc_deficit_intervals=(actual,)),)
    )
    rows, total = deficit_diagnostics(slots, trajectory, 5, basis="operating")
    assert rows[0]["resolution"] == "simulation_interval"
    assert rows[0]["end"] == expiry.isoformat()
    assert total == 8.117


@pytest.mark.freeze_time(real_asyncio=True)
async def test_real_sensor_replaces_conditional_deficit_intervals_on_grid_loss(
    forecast_sensor, hass, freezer
):
    c, sensor = forecast_sensor
    freezer.move_to("2030-01-21T20:12:50Z")
    grid_power = "sensor.local_house_grid"
    setpoint = "number.local_grid_request"
    c.raw_config.update(
        {
            PV_ENTITY: PV,
            BATTERY_ENTITY: BATTERY,
            IMPORT_ENTITY: grid_power,
            "ac_base_load_w": 600,
            "soc_expectation_grid_power_entity": grid_power,
            "soc_expectation_grid_setpoint_entity": setpoint,
            "operation_pv_power_entity": PV,
        }
    )
    c.voltage_gate.start_observing()
    for _ in range(62):
        freezer.tick(timedelta(seconds=30))
        hass.states.async_set(PSU24, "on")
        hass.states.async_set(PSU48, "on")
        hass.states.async_set(DCDC, "off")
        hass.states.async_set("binary_sensor.synthetic_grid", "on")
        for entity, watts in (
            (PV, 0),
            (BATTERY, 0),
            (grid_power, 400),
            (setpoint, 30),
            (AC_INPUT, 45),
        ):
            hass.states.async_set(entity, str(watts), {"unit_of_measurement": "W"})
        fresh(hass, voltage=49.49, soc=5, power=0)
        await hass.async_block_till_done()
    for period in ("today", "tomorrow", "day_after"):
        hass.states.async_set(
            f"sensor.synthetic_pv_{period}", "0", {"unit_of_measurement": "kWh"}
        )
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()

    attrs = hass.states.get(sensor.entity_id).attributes
    measured = attrs["coordinated_support"]
    assert attrs["soc_outlook"]["status"] == "estimated"
    assert measured["psu48_power_source"] == "estimate"
    assert measured["measurements"]["grid_import"]["power_w"] == 400
    assert measured["feedback"]["psu24"]["state"] is True
    assert measured["deficit_total_wh"] == 0
    assert measured["deficit_intervals"] == []

    hass.states.async_set(grid_power, "30", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    attrs = hass.states.get(sensor.entity_id).attributes
    conservative = attrs["coordinated_support"]
    assert attrs["soc_outlook"]["status"] == "unavailable"
    assert conservative["psu48_power_source"] == "unknown"
    assert conservative["measurements"]["grid_import"]["power_w"] == 30
    rows = conservative["deficit_intervals"]
    assert rows
    assert all(row["reason"] == "supply_evidence_changed" for row in rows)
    first, last = (
        datetime.fromisoformat(rows[0]["start"]),
        datetime.fromisoformat(rows[-1]["end"]),
    )
    expected = 35 * (last - first).total_seconds() / 3600
    assert conservative["deficit_total_wh"] == pytest.approx(expected)
    assert conservative["forecast_unserved_dc_wh"] == round(expected, 2)
