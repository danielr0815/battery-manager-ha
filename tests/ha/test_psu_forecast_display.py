"""Qualified support reaches the primary HA forecast while dispatch stays conservative."""

import json
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.components.sensor import DATA_COMPONENT
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockEntityPlatform
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_voltage_gate_runtime import fresh
from test_voltage_gate_runtime import gate as gate

from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.core.model import HourFlows, HourSlot
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.plan_publication import _battery_power
from custom_components.battery_manager.quality_sensor import QualitySensor
from custom_components.battery_manager.sensor import (
    BatteryManagerSocForecastSensor,
    PlanningStatusSensor,
)
from custom_components.battery_manager.supply_forecast import (
    published_supply_forecast,
    read_supply_evidence,
)

AC_INPUT = "sensor.synthetic_psu_48_ac"
DC_OUTPUT = "sensor.synthetic_psu_48_dc"


@pytest.fixture
async def forecast_sensor(gate, hass, monkeypatch):
    c, *_ = gate
    # Publication also records load forecasts. Keep that code path but avoid
    # leaving its delayed persistence timer behind the fixture's frozen clock.
    monkeypatch.setattr(c.learner._store, "async_delay_save", Mock())
    c.raw_config.update(
        reserve_mode="active",
        reserve_transfer_verified=True,
        reserve_grid_available_entity="binary_sensor.synthetic_grid",
        psu48_max_current_a=1.15,
        support_dc48_power_entity=AC_INPUT,
        # Keep the already confirmed automatic sources in their recovery band
        # while the tests collect measured forecast evidence at 69% SOC.
        support_dc24_recovery_soc=75,
        support_dc48_recovery_soc=75,
    )
    hass.states.async_set("binary_sensor.synthetic_grid", "on")
    for entity, value in (
        (PSU24, "on"),
        (PSU48, "on"),
        (DCDC, "off"),
        (BLOCK, "on"),
        (LIMIT, "0"),
    ):
        hass.states.async_set(entity, value)
    c._support_state.update(dc24=True, dc48=True)
    for period in ("today", "tomorrow", "day_after"):
        entity = f"sensor.synthetic_pv_{period}"
        c.raw_config[f"pv_forecast_{period}_entity"] = entity
        hass.states.async_set(entity, "0", {"unit_of_measurement": "kWh"})

    # Run the real planner with fixed test telemetry, including the original
    # state reports consumed by the production DC episode listener.
    async def calculate(_phase, config, inputs):
        return plan(config, inputs)

    monkeypatch.setattr(c, "_async_plan", AsyncMock(side_effect=calculate))
    # Drive plan publication explicitly so polling cannot act on intentionally
    # stale inputs during the compressed observation episode.
    monkeypatch.setattr(c, "update_interval", None)
    sensor = BatteryManagerSocForecastSensor(c)
    assert await async_setup_component(hass, "sensor", {})
    await hass.data[DATA_COMPONENT].async_add_entities([sensor])
    try:
        yield c, sensor
    finally:
        await sensor.async_remove()
        c.voltage_gate.stop_observing()


@pytest.mark.parametrize(
    ("dc_meter", "reports", "lowest_w", "status", "reason", "observed_seconds"),
    [
        (AC_INPUT, 0, 35, "unqualified", "invalid_dc_topology", None),
        (DC_OUTPUT, 0, 35, "unqualified", "missing_dc_power_limit", None),
        (DC_OUTPUT, 0, 35, "unqualified", "episode_unproven", None),
        (DC_OUTPUT, 3, 35, "unqualified", "episode_too_short", 60),
        (
            DC_OUTPUT,
            61,
            35,
            "available",
            None,
            1800,
        ),
        (DC_OUTPUT, 90, 0, "no_window", "no_positive_delivery", 2670),
        (DC_OUTPUT, 241, 35, "available", None, 7200),
    ],
)
async def test_psu_evidence_is_explained_on_forecast_sensor(
    forecast_sensor,
    hass,
    freezer,
    dc_meter,
    reports,
    lowest_w,
    status,
    reason,
    observed_seconds,
):
    c, sensor = forecast_sensor
    if dc_meter:
        c.raw_config["support_dc48_output_power_entity"] = dc_meter
    if reason == "missing_dc_power_limit":
        c.raw_config["psu48_max_current_a"] = 0
    if reports == 61:
        # The real planner starts with a slot just under one hour.
        freezer.tick(timedelta(minutes=30))
    c.voltage_gate.start_observing()
    for i in range(reports):
        freezer.tick(timedelta(seconds=30))
        # Refresh the physical relay reports after clock jumps and during
        # episodes longer than their 65-minute validity.
        for entity, state_value in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
            hass.states.async_set(entity, state_value)
        hass.states.async_set("binary_sensor.synthetic_grid", "on")
        watts = lowest_w if i == 1 else 40
        hass.states.async_set(DC_OUTPUT, str(watts), {"unit_of_measurement": "W"})
        await hass.async_block_till_done()
    hass.states.async_set(AC_INPUT, "50", {"unit_of_measurement": "W"})
    hass.states.async_set("binary_sensor.synthetic_grid", "on")
    start_soc = c.build_system_config().battery.soc_min_percent if reports == 61 else 69
    fresh(hass, voltage=49.49, soc=start_soc, power=0)
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()

    state = hass.states.get(sensor.entity_id)
    attrs = state.attributes
    _, inputs, result = c._last_planner_recording
    diagnostic = attrs["soc_expectation"]
    assert diagnostic["status"] == status
    assert diagnostic["relay_confirmed_on"]
    assert diagnostic.get("reason") == reason
    assert diagnostic.get("observed_seconds") == observed_seconds
    if status != "unqualified":
        assert diagnostic["delivery_w"] == lowest_w
    if status == "available":
        assert diagnostic["operating_forecast"]
        assert diagnostic["end_soc"] == pytest.approx(start_soc)
        assert result.operating_trajectory is not None
        if reports == 61:
            # At the battery floor both curves have the same SOC. The
            # observed PSU still serves native demand during the safe window.
            expected_deficit = sum(
                f.unserved_dc_wh for f in result.operating_trajectory.flows
            )
            assert expected_deficit < sum(
                f.unserved_dc_wh for f in result.trajectory.flows
            )
            assert c.data["coordinated_support"]["forecast_unserved_dc_wh"] == round(
                expected_deficit, 2
            )
        else:
            assert attrs["forecast"][1]["soc"] > attrs["forecast"][1]["safety_soc"]
        assert c.data["coordinated_support"]["psu48_power_source"] == "direct"
        assert c.data["reserve"]["psu48_power_source"] == "unknown"
        assert (
            datetime.fromisoformat(diagnostic["end_at"]).timestamp()
            == result.psu48_supply_until
        )
        weaker = replace(
            inputs, psu48_supply=replace(inputs.psu48_supply, power_w=lowest_w + 1)
        )
        fallback, stale = published_supply_forecast(c, weaker, result, dt_util.now())
        assert fallback is result.trajectory
        assert stale["reason"] == "supply_evidence_changed"
    else:
        assert result.operating_trajectory is None
        assert all("safety_soc" not in p for p in attrs["forecast"])
    published = result.operating_trajectory or result.trajectory
    assert [p["soc"] for p in attrs["forecast"]] == [
        inputs.start_soc_percent,
        *(round(f.soc_end_percent, 1) for f in published.flows),
    ]
    assert float(state.state) == _one_hour(state.attributes)
    assert "soc_expectation" in sensor._unrecorded_attributes


async def test_battery_net_expectation_is_limited_to_observed_night(
    forecast_sensor, hass, freezer, monkeypatch
):
    """Real HA publications, with no PSU output or solar power meter configured."""
    c, sensor = forecast_sensor
    hass.config.latitude = 52.5
    hass.config.longitude = 13.4
    freezer.move_to("2026-10-14T20:20:00Z")
    # As on a site with no optional block switch or PSU AC meter, the actual
    # inverter discharge-limit feedback still confirms the supply mode.
    c.raw_config.pop("inverter_block_switch_entity", None)
    c.raw_config.pop("support_dc48_power_entity", None)
    live_sources = {
        "live_ac_grid_power_entity": "sensor.site_grid",
        "live_ac_input_power_entity": "sensor.converter_input",
        "live_ac_output_power_entity": "sensor.converter_output",
    }
    c.raw_config.update(live_sources)
    c.voltage_gate.start_observing()
    for i in range(241):
        freezer.tick(timedelta(seconds=20))
        hass.states.async_set(
            "sensor.converter_input", str(130 + i % 2), {"unit_of_measurement": "W"}
        )
        freezer.tick(timedelta(seconds=10))
        hass.states.async_set(
            "sensor.converter_output", str(60 + i % 2), {"unit_of_measurement": "W"}
        )
        hass.states.async_set("sensor.site_grid", "130", {"unit_of_measurement": "W"})
        # Refresh the physical relay reports after clock jumps and during
        # episodes longer than their 65-minute validity.
        for entity, state_value in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
            hass.states.async_set(entity, state_value)
        hass.states.async_set("binary_sensor.synthetic_grid", "on")
        fresh(hass, voltage=49.49, soc=69, power=0)
        await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.synthetic_grid", "on")
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()

    state = hass.states.get(sensor.entity_id)
    diagnostic = state.attributes["soc_expectation"]
    assert diagnostic["basis"] == "battery_net"
    config, inputs, result = c._last_planner_recording
    assert diagnostic["status"] == "available"
    assert diagnostic["net_discharge_w"] == 0
    assert diagnostic["observed_seconds"] == 7200
    boundary = datetime.fromisoformat(diagnostic["end_at"])
    rows = c.data["battery_power_forecast"]
    before = next(row for row in rows if datetime.fromisoformat(row["end"]) == boundary)
    after = next(
        row for row in rows if datetime.fromisoformat(row["start"]) == boundary
    )
    assert before["charge_w"] == before["discharge_w"] == 0
    assert after["charge_w"] == 0
    assert after["discharge_w"] == pytest.approx(35 / config.battery.eta_discharge)
    assert _battery_energy(rows) == pytest.approx(
        config.battery.capacity_wh
        * (result.operating_trajectory.end_soc_percent - 69)
        / 100
    )
    assert "delivery_w" not in diagnostic
    forecast = state.attributes["forecast"]
    assert result.operating_trajectory is not None
    assert forecast[1]["soc"] == 69
    assert forecast[1]["safety_soc"] < 69
    assert diagnostic["end_soc"] == pytest.approx(69)
    assert c.data["grid_import_kwh"] == round(
        result.operating_trajectory.total_import_wh / 1000, 3
    )
    assert c.data["grid_import_kwh"] > round(
        result.trajectory.total_import_wh / 1000, 3
    )
    assert [p["safety_soc"] for p in forecast] == [
        inputs.start_soc_percent,
        *(round(f.soc_end_percent, 1) for f in result.trajectory.flows),
    ]
    assert float(state.state) == _one_hour(state.attributes)
    assert c.live_ac.measured_demand() == 60

    # Replan at the same instant with the same battery, PV and actor evidence.
    # Removing all three direct Live-AC bindings leaves both SOC curves intact.
    for key in live_sources:
        c.raw_config.pop(key)
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()
    without_ports = hass.states.get(sensor.entity_id)
    assert without_ports.state == state.state
    assert without_ports.attributes["forecast"] == forecast
    assert without_ports.attributes["soc_expectation"] == diagnostic

    # A later qualified episode cannot retrospectively explain an older
    # plan, even if the BMS coordinate and all current readings still agree.
    older_inputs = replace(inputs, now=inputs.now - timedelta(hours=3))
    points, evidence = read_supply_evidence(c, older_inputs, dt_util.now())
    assert points is None
    assert evidence["reason"] == "net_plan_outside_observation"

    # A completed CPU run may already be past its first planned switch,
    # even though the measured episode itself would last much longer.
    expired_plan = replace(result, psu48_supply_until=dt_util.now().timestamp())
    reference, rejected = published_supply_forecast(
        c, inputs, expired_plan, dt_util.now()
    )
    assert reference is result.trajectory
    assert rejected["reason"] == "supply_evidence_changed"
    with monkeypatch.context() as m:
        m.setattr(c.voltage_gate, "forecast_soc", lambda now: None)
        reference, rejected = published_supply_forecast(
            c, inputs, result, dt_util.now()
        )
        assert reference is result.trajectory
        assert rejected["reason"] == "supply_soc_anchor_changed"
    with monkeypatch.context() as m:
        m.setattr(c.voltage_gate, "coordinate_matches", lambda snapshot: False)
        reference, rejected = published_supply_forecast(
            c, inputs, result, dt_util.now()
        )
        assert reference is result.trajectory
        assert rejected["reason"] == "net_coordinate_unstable"
    # An observation can end exactly at astronomical dawn.
    expired = {
        **c.voltage_gate.net_discharge_diagnostic(dt_util.now()),
        "valid_until": dt_util.now().timestamp(),
    }
    with monkeypatch.context() as m:
        m.setattr(c.voltage_gate, "net_discharge_diagnostic", lambda now: expired)
        observation, rejected = read_supply_evidence(c, inputs, dt_util.now())
        assert observation is None
        assert rejected["reason"] == "supply_evidence_ends"

    # An old qualification cannot survive a source change at publication.
    hass.states.async_set(DCDC, "on")
    await hass.async_block_till_done()
    fresh(hass, voltage=49.49, soc=69, power=0)
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()
    attrs = hass.states.get(sensor.entity_id).attributes
    assert attrs["soc_expectation"]["status"] == "unqualified"
    assert all("safety_soc" not in p for p in attrs["forecast"])


@pytest.mark.parametrize("measured_pv_w", [0, 200])
async def test_grid_import_expectation_publishes_only_observed_partial_slot(
    forecast_sensor, hass, freezer, monkeypatch, measured_pv_w
):
    c, sensor = forecast_sensor
    hass.config.latitude = 52.5
    hass.config.longitude = 13.4
    freezer.move_to("2026-11-19T10:40:00Z")
    grid_power = "sensor.synthetic_victron_grid_power"
    grid_setpoint = "number.synthetic_victron_grid_setpoint"
    pv_power = "sensor.synthetic_solar_power"
    c.raw_config.update(
        ac_base_load_w=600,
        soc_expectation_grid_power_entity=grid_power,
        soc_expectation_grid_setpoint_entity=grid_setpoint,
        operation_pv_power_entity=pv_power,
    )

    def pv_series(now):
        hour = now.replace(minute=0, second=0, microsecond=0)
        return {hour: 200}, {hour: 150}, {hour: 300}

    monkeypatch.setattr(c, "_get_pv_hourly", pv_series)
    c.voltage_gate.start_observing()
    for _ in range(62):
        freezer.tick(timedelta(seconds=30))
        # Refresh the physical relay reports after clock jumps and during
        # episodes longer than their 65-minute validity.
        for entity, state_value in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
            hass.states.async_set(entity, state_value)
        hass.states.async_set("binary_sensor.synthetic_grid", "on")
        hass.states.async_set(AC_INPUT, "45", {"unit_of_measurement": "W"})
        hass.states.async_set(grid_power, "400", {"unit_of_measurement": "W"})
        hass.states.async_set(grid_setpoint, "30", {"unit_of_measurement": "W"})
        hass.states.async_set(
            pv_power, str(measured_pv_w), {"unit_of_measurement": "W"}
        )
        fresh(hass, voltage=49.49, soc=69, power=0)
        await hass.async_block_till_done()
    for period in ("today", "tomorrow", "day_after"):
        hass.states.async_set(
            f"sensor.synthetic_pv_{period}",
            "0",
            {"unit_of_measurement": "kWh"},
            force_update=True,
        )
    export_meter = "sensor.synthetic_export"
    c.raw_config["export_meter_entity"] = export_meter
    c.raw_config.setdefault("pv_max_power_w", 1000)
    counter = Mock(return_value=125.0)
    monkeypatch.setattr(c, "_counter_delta", counter)
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()

    state = hass.states.get(sensor.entity_id)
    forecast = state.attributes["forecast"]
    config, inputs, result = c._last_planner_recording
    # The strict proof is still short and independent of the primary forecast.
    _, diagnostic = published_supply_forecast(c, inputs, result, dt_util.now())
    raw_evidence = c.voltage_gate.net_discharge_diagnostic(dt_util.now())
    assert raw_evidence["net_discharge_w"] == 0
    assert raw_evidence.get("evidence_mode") == (
        "grid_import" if measured_pv_w else None
    )
    assert diagnostic["status"] == "available"
    assert diagnostic["basis"] == "battery_net"
    assert diagnostic["evidence_mode"] == "grid_import"
    assert diagnostic["net_discharge_w"] == 0
    assert diagnostic["grid_import_w"] == 400
    assert diagnostic["grid_setpoint_w"] == 30
    assert diagnostic["grid_margin_w"] == 50
    assert "delivery_w" not in diagnostic
    assert 1800 <= diagnostic["observed_seconds"] <= 1830
    end_at = datetime.fromisoformat(diagnostic["end_at"])
    assert end_at == dt_util.now() + timedelta(seconds=diagnostic["observed_seconds"])
    assert end_at < datetime.fromisoformat(forecast[1]["t"])
    assert diagnostic["end_soc"] == 69
    assert forecast[1]["safety_soc"] < forecast[1]["soc"] == 69
    assert float(state.state) == _one_hour(state.attributes)
    assert result.operating_trajectory is not None

    outlook = state.attributes["soc_outlook"]
    assert outlook and outlook["status"] == "estimated", outlook
    scenario = result.estimated_trajectory
    assert scenario is not None
    assert outlook["grid_import_kwh"] == round(scenario.total_import_wh / 1000, 3)
    assert outlook["grid_export_kwh"] == round(scenario.total_export_wh / 1000, 3)
    counter.assert_called_once_with(
        export_meter, float(c.raw_config["pv_max_power_w"]), dt_util.now()
    )
    assert c.data["realized"]["lost_surplus_realized_kwh"] == 0.125
    assert c.data["realized"]["lost_surplus_today_kwh"] == pytest.approx(
        0.125 + c.data["daily_surplus"][0]["lost_surplus_kwh"]
    )
    primary = state.attributes["soc_expectation"]
    assert primary["basis"] == "conditional"
    assert datetime.fromisoformat(primary["end_at"]).timestamp() == outlook["end_at"]
    assert [point["soc"] for point in forecast] == outlook["soc"]
    assert (
        inputs.supply_estimate.valid_until
        == datetime.fromisoformat(forecast[-1]["t"]).timestamp()
    )
    assert inputs.supply_estimate.valid_until - inputs.now.timestamp() > 86400
    assert c.data["grid_import_kwh"] == outlook["grid_import_kwh"]
    assert c.data["min_soc_forecast_percent"] == scenario.min_soc_percent
    assert c.data["hourly_details"][-1]["final_soc_percent"] == scenario.end_soc_percent
    assert sum(
        day["grid_import_kwh"] for day in state.attributes["daily"]
    ) == pytest.approx(outlook["grid_import_kwh"], abs=0.002)
    assert c.data["coordinated_support"]["psu48_power_source"] == "estimate"
    assert state.attributes["outlook_validation"]["pending"]["1"] == 1

    # The setpoint can report later than the other channels. Even a long
    # qualifying episode cannot extend the hour from its actual last sample.
    if measured_pv_w:
        common_end = dt_util.now().timestamp() - 60
        original_grid = {
            **raw_evidence,
            "observed_until": common_end,
            "observed_from": common_end - 7200,
            "observed_seconds": 7200,
        }
        with monkeypatch.context() as m:
            m.setattr(
                c.voltage_gate, "net_discharge_diagnostic", lambda now: original_grid
            )
            observation, _ = read_supply_evidence(c, inputs, dt_util.now())
            assert observation.valid_until == common_end + 3600

    first, *rest = inputs.slots
    unmatched = replace(inputs, slots=(replace(first, pv_p90_wh=first.ac_wh), *rest))
    rejected = plan(config, unmatched)
    trajectory, details = published_supply_forecast(
        c, unmatched, rejected, dt_util.now()
    )
    assert trajectory is rejected.trajectory
    assert details["reason"] == "net_grid_plan_margin_not_met"

    if measured_pv_w == 0:
        # A telemetry pass booked more energy since publication. Revocation
        # must preserve the newer totals without reading the meter again.
        c.data["realized"] = c._update_realized_surplus(
            dt_util.now(), c.data["daily_surplus"]
        )
        c.data["coordinated_support"]["fresh_feedback"] = True
        assert c.data["realized"]["true_export_total_kwh"] == 0.250
        hass.states.async_set(grid_power, "30", {"unit_of_measurement": "W"})
        await hass.async_block_till_done()
        trajectory, details = published_supply_forecast(
            c, inputs, result, dt_util.now()
        )
        assert trajectory is result.trajectory
        assert details["reason"] == "supply_evidence_changed"
        reverted = hass.states.get(sensor.entity_id)
        assert reverted.attributes["soc_outlook"]["status"] == "unavailable"
        assert [p["soc"] for p in reverted.attributes["forecast"]] == [
            p["safety_soc"] for p in forecast
        ]
        assert c.data["min_soc_forecast_percent"] == result.trajectory.min_soc_percent
        assert float(reverted.state) == _one_hour(reverted.attributes)
        assert "_outlook_fallback" not in c.data
        assert counter.call_count == 2
        assert c.data["coordinated_support"]["fresh_feedback"]
        assert c.data["coordinated_support"]["psu48_power_source"] == "unknown"
        assert c.data["realized"]["true_export_total_kwh"] == 0.250
        assert c.data["realized"]["lost_surplus_realized_kwh"] == 0.250
        assert c.data["realized"]["lost_surplus_today_kwh"] == pytest.approx(
            0.250 + c.data["daily_surplus"][0]["lost_surplus_kwh"]
        )


@pytest.mark.parametrize("bus_voltage", [48.55, 49.56])
@pytest.mark.parametrize("low_import", [False, True])
async def test_light_charging_publishes_zero_residual_at_low_soc(
    forecast_sensor, hass, freezer, bus_voltage, low_import
):
    """Original HA reports reproduce the low-SOC winter measurements."""
    c, sensor = forecast_sensor
    hass.config.latitude = 52.5
    hass.config.longitude = 13.4
    freezer.move_to("2026-12-15T19:29:30Z")
    grid_power = "sensor.synthetic_victron_grid_power"
    grid_setpoint = "number.synthetic_victron_grid_setpoint"
    c.raw_config.update(
        ac_base_load_w=250,
        psu48_output_voltage_v=49.56,
        psu48_efficiency=0.89,
        soc_expectation_grid_power_entity=grid_power,
        soc_expectation_grid_setpoint_entity=grid_setpoint,
    )
    c.voltage_gate.start_observing()

    async def report(sample, *, battery_w=None):
        freezer.tick(timedelta(seconds=30))
        for entity, state in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
            hass.states.async_set(entity, state)
        hass.states.async_set("binary_sensor.synthetic_grid", "on")
        for entity, watts in (
            (AC_INPUT, (66.3, 66.4, 66.5)[sample % 3]),
            (grid_power, ((38, 67, 50) if low_import else (239, 281, 325))[sample % 3]),
            (grid_setpoint, 0),
        ):
            hass.states.async_set(entity, str(watts), {"unit_of_measurement": "W"})
        fresh(
            hass,
            voltage=bus_voltage,
            soc=11,
            power=(4, 7, 14)[sample % 3] if battery_w is None else battery_w,
        )
        await hass.async_block_till_done()

    async def publish():
        for period in ("today", "tomorrow", "day_after"):
            hass.states.async_set(
                f"sensor.synthetic_pv_{period}",
                "0",
                {"unit_of_measurement": "kWh"},
                force_update=True,
            )
        c.data = await c._async_update_data_serial()
        c.async_update_listeners()
        return hass.states.get(sensor.entity_id)

    for sample in range(60):
        await report(sample)

    warming = await publish()
    before = warming.attributes["soc_outlook"]
    assert before["status"] == "unavailable"
    assert before["reason"] == "warming"
    assert before["observed_seconds"] == 1770
    assert float(warming.state) < 11

    await report(60)
    state = await publish()
    attrs = state.attributes
    config, inputs, result = c._last_planner_recording
    estimate = inputs.supply_estimate
    assert config.support.psu48_max_power_w == pytest.approx(56.994)
    assert config.support.native48_base_w == 35
    assert config.support.psu48_eta == 0.89
    assert inputs.start_soc_percent == 11
    assert inputs.psu48_supply is None
    assert c.voltage_gate.net_discharge_diagnostic(dt_util.now())["reason"] == (
        "net_charging_detected"
    )
    assert estimate is not None
    assert estimate.observed_seconds == 1800
    assert estimate.power_w == 0
    assert attrs["soc_expectation"]["basis"] == "conditional"
    outlook = attrs["soc_outlook"]
    assert outlook["status"] == "estimated"
    basis = "darkness" if low_import else "grid_import"
    assert outlook["basis"] == attrs["outlook_status"]["basis"] == basis
    assert "outlook_status" not in sensor._unrecorded_attributes
    assert estimate.kind == ("reference" if low_import else "estimate")
    if low_import:
        assert outlook["grid_seconds"] < 1800
        # Compare the entire accepted plan, including all commands and
        # reserve decisions, with exactly the same run without the display.
        baseline = plan(config, replace(inputs, supply_estimate=None))
        assert (
            replace(
                result,
                estimated_trajectory=None,
                estimate_end_soc=None,
                estimate_until=None,
                estimate_stop=None,
            )
            == baseline
        )
    assert outlook["ac_w"] == pytest.approx(66.4)
    assert outlook["rest_w"] == outlook["missing_w"] == outlook["residual_w"] == 0
    assert outlook["end_soc"] == 11
    forecast = attrs["forecast"]
    assert [p["soc"] for p in forecast] == outlook["soc"]
    assert forecast[1]["safety_soc"] < forecast[1]["soc"] == 11
    assert float(state.state) == _one_hour(attrs) == 11

    # The next clearly charging report revokes the display before any replan.
    await report(61, battery_w=16)
    reverted = hass.states.get(sensor.entity_id)
    assert reverted.attributes["soc_outlook"]["status"] == "unavailable"
    assert reverted.attributes["soc_outlook"]["reason"] == "charging"
    assert reverted.attributes["outlook_status"]["basis"] == "safety"
    assert reverted.attributes["outlook_status"]["last_stop"] == "charging"
    assert [p["soc"] for p in reverted.attributes["forecast"]] == [
        inputs.start_soc_percent,
        *(round(f.soc_end_percent, 1) for f in result.trajectory.flows),
    ]
    assert float(reverted.state) == _one_hour(reverted.attributes) < 11
    assert c._last_planner_recording[2] is result


def _one_hour(attrs):
    curve = attrs["forecast"]
    points = {datetime.fromisoformat(p["t"]): p["soc"] for p in curve}
    target = min(points) + timedelta(hours=1)
    evidence = attrs["soc_expectation"]
    if evidence.get("operating_forecast"):
        points[datetime.fromisoformat(evidence["end_at"])] = evidence["end_soc"]
    left = max(t for t in points if t < target)
    right = min(t for t in points if t >= target)
    return round(
        points[left]
        + (points[right] - points[left]) * ((target - left) / (right - left)),
        1,
    )


async def test_partial_hour_soc_sensor_snapshot_reverts_on_supply_loss(
    forecast_sensor, hass, freezer, monkeypatch
):
    c, sensor = forecast_sensor
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-12-15T19:44:30Z")
    grid_power = "sensor.synthetic_grid_import"
    grid_setpoint = "number.synthetic_grid_setpoint"
    c.raw_config.update(
        ac_base_load_w=250,
        psu48_output_voltage_v=49.56,
        psu48_efficiency=0.89,
        soc_expectation_grid_power_entity=grid_power,
        soc_expectation_grid_setpoint_entity=grid_setpoint,
    )
    planning, quality = PlanningStatusSensor(c), QualitySensor(c, "quality")
    platform = MockEntityPlatform(hass, domain="sensor", platform_name=DOMAIN)
    platform.config_entry = c.entry
    await platform.async_add_entities([planning, quality])
    c.voltage_gate.start_observing()

    for _ in range(61):
        freezer.tick(timedelta(seconds=30))
        for entity, state in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
            hass.states.async_set(entity, state)
        hass.states.async_set("binary_sensor.synthetic_grid", "on")
        for entity, watts in ((AC_INPUT, 66.4), (grid_power, 400), (grid_setpoint, 0)):
            hass.states.async_set(entity, str(watts), {"unit_of_measurement": "W"})
        fresh(hass, voltage=49.56, soc=11, power=0)
        await hass.async_block_till_done()

    for period in ("today", "tomorrow", "day_after"):
        hass.states.async_set(
            f"sensor.synthetic_pv_{period}",
            "0",
            {"unit_of_measurement": "kWh"},
            force_update=True,
        )

    start = dt_util.utcnow()
    deadline = start + timedelta(hours=1)
    capture = c.voltage_gate.outlook.capture

    def bounded_capture(inputs, support, now):
        estimate = capture(inputs, support, now)
        # Retain the real qualification and inject only an earlier validity limit.
        if estimate is not None:
            assert estimate.valid_until > deadline.timestamp()
            return replace(estimate, valid_until=deadline.timestamp())
        return None

    monkeypatch.setattr(c.voltage_gate.outlook, "capture", bounded_capture)
    c.async_set_updated_data(await c._async_update_data())
    _, inputs, result = c._last_planner_recording
    assert inputs.slots[0].duration == 0.75
    assert result.estimate_until == deadline.timestamp()

    def selected(attrs, keys):
        return {key: attrs[key] for key in keys if key in attrs}

    def snapshot():
        plan_state = hass.states.get(sensor.entity_id)
        status_state = hass.states.get(planning.entity_id)
        quality_state = hass.states.get(quality.entity_id)
        attrs = plan_state.attributes
        assert attrs["quality_entry_id"] == c.entry.entry_id
        assert attrs["quality_entity"] == quality.entity_id
        assert attrs["planning_status_entity"] == planning.entity_id
        # Normalize the generated registry IDs. Keep all curve points and both
        # diagnostic publications that the card checks before using the plan.
        forecast = {
            "quality_entry_id": "synthetic-entry",
            "quality_entity": "sensor.synthetic_forecast_quality",
            "planning_status_entity": "sensor.synthetic_planning_status",
        }
        forecast["forecast"] = [
            selected(point, ("t", "soc", "safety_soc")) for point in attrs["forecast"]
        ]
        forecast["soc_expectation"] = selected(
            attrs["soc_expectation"],
            (
                "status",
                "basis",
                "operating_forecast",
                "end_at",
                "end_soc",
                "stop_reason",
                "reason",
            ),
        )
        forecast["soc_outlook"] = selected(
            attrs["soc_outlook"],
            (
                "status",
                "basis",
                "soc",
                "end_at",
                "end_soc",
                "residual_w",
                "observed_seconds",
                "reason",
                "last_stop",
                "last_stop_at",
                "last_channel",
                "last_issue",
            ),
        )
        forecast["plan_metadata"] = selected(
            attrs["plan_metadata"], ("captured_at", "activated_at")
        )
        status_fields = ("captured_at", "last_valid_at", "phase", "status")
        assert (
            status_state.state
            == quality_state.attributes["planning"]["status"]
            == "valid"
        )
        return {
            "sensor.synthetic_soc_forecast": {
                "state": plan_state.state,
                "attributes": forecast,
            },
            "sensor.synthetic_planning_status": {
                "state": status_state.state,
                "attributes": selected(status_state.attributes, status_fields),
            },
            "sensor.synthetic_forecast_quality": {
                "state": quality_state.state,
                "attributes": {
                    "as_of": quality_state.attributes["as_of"],
                    "planning": selected(
                        quality_state.attributes["planning"], status_fields
                    ),
                },
            },
        }

    entity_id = "sensor.synthetic_soc_forecast"
    before = snapshot()
    primary = before[entity_id]
    attrs = primary["attributes"]
    assert attrs["soc_outlook"]["status"] == "estimated"
    assert attrs["soc_outlook"]["end_at"] == deadline.timestamp()
    assert [point["soc"] for point in attrs["forecast"]] == attrs["soc_outlook"]["soc"]
    assert datetime.fromisoformat(attrs["forecast"][1]["t"]) < deadline
    assert deadline < datetime.fromisoformat(attrs["forecast"][2]["t"])
    assert datetime.fromisoformat(attrs["forecast"][-1]["t"]) > start + timedelta(
        hours=24
    )
    assert (
        float(primary["state"]) == _one_hour(attrs) == attrs["soc_outlook"]["end_soc"]
    )

    freezer.tick(timedelta(seconds=1))
    hass.states.async_set(AC_INPUT, "unavailable")
    await hass.async_block_till_done()
    after = snapshot()
    safety = after[entity_id]
    assert safety["attributes"]["soc_outlook"]["status"] == "unavailable"
    assert "end_at" not in safety["attributes"]["soc_outlook"]
    assert "soc" not in safety["attributes"]["soc_outlook"]
    assert not safety["attributes"]["soc_expectation"].get("operating_forecast")
    assert [point["soc"] for point in safety["attributes"]["forecast"]] == [
        inputs.start_soc_percent,
        *(round(flow.soc_end_percent, 1) for flow in result.trajectory.flows),
    ]
    assert (
        float(safety["state"])
        == _one_hour(safety["attributes"])
        < float(primary["state"])
    )
    assert c._last_planner_recording[2] is result

    actual = {"entity_id": entity_id, "before": before, "after": after}
    fixture_path = Path(__file__).parents[1] / "fixtures" / "soc-partial-snapshot.json"
    assert actual == json.loads(fixture_path.read_text(encoding="utf-8"))


async def test_psu_snapshot_is_withdrawn_before_first_ha_publication(
    forecast_sensor, hass, freezer, monkeypatch
):
    """The real planning snapshot can outlive its direct metering evidence."""
    c, sensor = forecast_sensor
    c.raw_config["support_dc48_output_power_entity"] = DC_OUTPUT
    freezer.tick(timedelta(minutes=30))
    c.voltage_gate.start_observing()
    for _ in range(61):
        freezer.tick(timedelta(seconds=30))
        for entity, state_value in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
            hass.states.async_set(entity, state_value)
        hass.states.async_set("binary_sensor.synthetic_grid", "on")
        hass.states.async_set(DC_OUTPUT, "35", {"unit_of_measurement": "W"})
        await hass.async_block_till_done()
    hass.states.async_set(AC_INPUT, "50", {"unit_of_measurement": "W"})
    fresh(hass, voltage=49.49, soc=69, power=0)
    captured = []

    async def calculate(_phase, config, inputs):
        result = plan(config, inputs)
        if result.operating_trajectory is not None:
            assert inputs.psu48_supply is not None
            assert inputs.psu48_supply.kind == "direct"
            captured.append(result)
            hass.states.async_set(DC_OUTPUT, "unavailable")
        return result

    monkeypatch.setattr(c, "_async_plan", calculate)
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()
    assert captured
    _, inputs, result = c._last_planner_recording
    assert result.operating_trajectory is not None
    state = hass.states.get(sensor.entity_id)
    assert state.attributes["soc_expectation"]["status"] != "available"
    assert not state.attributes["soc_expectation"].get("operating_forecast")
    assert [point["soc"] for point in state.attributes["forecast"]] == [
        inputs.start_soc_percent,
        *(round(flow.soc_end_percent, 1) for flow in result.trajectory.flows),
    ]
    assert c.data["min_soc_forecast_percent"] == result.trajectory.min_soc_percent


def _battery_energy(rows):
    return sum(
        (row["charge_w"] - row["discharge_w"])
        * (
            datetime.fromisoformat(row["end"]) - datetime.fromisoformat(row["start"])
        ).total_seconds()
        / 3600
        for row in rows
    )


def test_battery_power_keeps_both_directions_and_submicrosecond_energy():
    start = datetime.fromisoformat("2026-10-25T02:30:00+02:00")
    slot = HourSlot(0, start, 1, 2, 0, 0, 0)
    tiny = 1e-10
    flow = HourFlows(
        60,
        59,
        0,
        0,
        48.5,
        100 / 0.97,
        False,
        0,
        0,
        False,
        False,
        _battery_segments=(
            (tiny, tiny * 97, 0),
            (0.5 - tiny, (0.5 - tiny) * 97, 0),
            (0.5 - tiny, 0, (0.5 - tiny) * 200 / 0.97),
            (tiny, 0, tiny * 200 / 0.97),
        ),
    )
    rows = _battery_power(slot, flow)
    assert len(rows) == 2
    assert rows[0]["charge_w"] == pytest.approx(97)
    assert rows[0]["discharge_w"] == rows[1]["charge_w"] == 0
    assert rows[1]["discharge_w"] == pytest.approx(200 / 0.97)
    assert _battery_energy(rows) == pytest.approx(48.5 - 100 / 0.97, abs=1e-12)
    assert datetime.fromisoformat(rows[0]["end"]) == start + timedelta(minutes=30)
    assert datetime.fromisoformat(rows[1]["end"]) == start + timedelta(hours=1)
    assert _battery_energy(
        _battery_power(slot, replace(flow, _battery_segments=()))
    ) == pytest.approx(_battery_energy(rows))


async def test_small_winter_discharge_keeps_conditional_soc_and_matching_power(
    forecast_sensor, hass, freezer
):
    """Synthetic reports reproduce measured means and excess, not household history."""
    c, sensor = forecast_sensor
    hass.config.latitude = 52.5
    hass.config.longitude = 13.4
    freezer.move_to("2026-12-29T21:51:00.562907Z")
    grid = "sensor.site_grid"
    target = "number.site_target"
    c.raw_config.update(
        battery_capacity_wh=5000,
        battery_discharge_efficiency=0.97,
        battery_charge_efficiency=0.97,
        ac_base_load_w=250,
        psu48_output_voltage_v=49.56,
        psu48_efficiency=0.89,
        soc_expectation_grid_power_entity=grid,
        soc_expectation_grid_setpoint_entity=target,
    )
    c.voltage_gate.start_observing()

    async def report(seconds, watts, intake):
        freezer.tick(timedelta(seconds=seconds))
        for entity, state in (
            (PSU24, "on"),
            (PSU48, "on"),
            (DCDC, "off"),
            ("binary_sensor.synthetic_grid", "on"),
        ):
            hass.states.async_set(entity, state)
        for entity, power in ((AC_INPUT, intake), (grid, 216), (target, 20)):
            hass.states.async_set(entity, str(power), {"unit_of_measurement": "W"})
        fresh(hass, voltage=49.49, soc=71, power=watts)
        await hass.async_block_till_done()

    # Each 90 s cycle has the same mean draw and duration above 4 W.
    # The strict proof integrates the greater of adjacent draws. Split the
    # last zero interval so that it independently reconstructs 4.385 W.
    mean = 3.4809287725554574
    net = 4.384755942584778
    high = 198.9239296913147 / 20
    normal = (mean * 90 - 9 * high) / 4
    idle = 90 - normal - high
    tail = ((net - mean) * 90 - 50) / 4
    ac = (42.37077449459499 * 90 - 39.9 * high - 45.6 * tail) / (90 - high - tail)
    # Bind the original meter values before the first complete interval.
    await report(0, -4, ac)
    await report(1, -4, ac)
    for _ in range(20):
        await report((normal - 10) / 2, -4, ac)
        await report((normal - 10) / 2, -4, ac)
        await report(10, -9, 39.9)
        await report(high, 0, ac)
        await report(idle - tail, 0, 45.6)
        await report(tail, -4, ac)
    await report(0.001, -4, 41.3)
    for period in ("today", "tomorrow", "day_after"):
        hass.states.async_set(
            f"sensor.synthetic_pv_{period}",
            "0",
            {"unit_of_measurement": "kWh"},
            force_update=True,
        )
    c.data = await c._async_update_data_serial()
    c.async_update_listeners()
    attrs = hass.states.get(sensor.entity_id).attributes
    config, inputs, result = c._last_planner_recording
    outlook = attrs["soc_outlook"]
    assert outlook["status"] == "estimated", outlook
    assert outlook["low_draw"]
    assert outlook["rest_w"] == pytest.approx(mean, abs=0.005)
    assert outlook["excess_wh"] == pytest.approx(0.2762832356823816, abs=0.0005)
    assert outlook["ac_w"] == 42.37
    assert inputs.psu48_supply.kind == "night"
    assert inputs.psu48_supply.power_w == pytest.approx(net, abs=0.0001)
    assert inputs.supply_estimate.power_w == pytest.approx(net, abs=0.0001)
    assert inputs.supply_estimate.return_evidence is None
    assert not c.voltage_gate.outlook.learning.windows
    assert attrs["soc_expectation"]["basis"] == "conditional"
    assert result.psu48_supply_until < inputs.now.timestamp() + 3600
    assert result.estimate_until > inputs.now.timestamp() + 48 * 3600
    assert (
        result.trajectory
        == plan(config, replace(inputs, supply_estimate=None)).trajectory
    )
    rows = attrs["battery_power_forecast"]
    assert rows == c.data["battery_power_forecast"]
    assert "battery_power_forecast" in sensor._unrecorded_attributes
    assert rows[0]["charge_w"] == 0
    assert rows[0]["discharge_w"] == pytest.approx(net / 0.97, abs=0.0001)
    assert all(a["end"] == b["start"] for a, b in zip(rows, rows[1:], strict=False))
    assert _battery_energy(rows) == pytest.approx(
        (result.estimated_trajectory.end_soc_percent - 71) * 50
    )
    assert float(hass.states.get(sensor.entity_id).state) == 70.9
    # Loss of transformer input must retire the entire conditional publication.
    await report(1, -4, 5)
    assert c.data["soc_outlook"]["status"] == "unavailable"
    fallback = c.data["battery_power_forecast"]
    assert fallback[0]["discharge_w"] == pytest.approx(35 / 0.97)
    assert _battery_energy(fallback) == pytest.approx(
        (result.trajectory.end_soc_percent - 71) * 50
    )
