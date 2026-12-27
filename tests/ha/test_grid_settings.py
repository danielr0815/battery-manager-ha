"""Opt-in validation for grid charging and its independent interlock."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from custom_components.battery_manager import grid_settings as gs

SETTINGS = {
    gs.ENABLE: True,
    gs.TAKEOVER: True,
    gs.LIMIT: 1250,
    gs.POWER: 1000,
    gs.BATTERY: "sensor.battery_w",
    gs.AC_OUT: "sensor.ac_output_w",
    gs.SWITCH: "switch.ac_charge_disable",
    gs.AUTOMATION: "automation.charge_disable",
    gs.PHASES: ["sensor.phase_1", "sensor.phase_2", "sensor.phase_3"],
    gs.ACTOR: "number.grid_setpoint",
    gs.READBACK: "sensor.grid_setpoint",
    "live_ac_grid_power_entity": "sensor.grid_w",
    "reserve_grid_available_entity": "binary_sensor.grid_available",
    "inverter_discharge_limit_entity": "switch.discharge_limit",
}


@pytest.mark.parametrize(
    ("updates", "expected"),
    [
        ({}, None),
        ({gs.ENABLE: False, gs.POWER: None, gs.LIMIT: None}, None),
        ({gs.TAKEOVER: False, gs.POWER: None, gs.SWITCH: None}, None),
        ({"live_ac_grid_power_entity": None}, "grid_charge_measurements"),
        ({gs.BATTERY: None}, "grid_charge_measurements"),
        ({gs.PHASES: ["sensor.phase_1"] * 3}, "grid_charge_guard"),
        ({gs.SWITCH: None}, "grid_charge_guard"),
        ({"reserve_grid_available_entity": None}, "grid_charge_protection"),
        ({"inverter_discharge_limit_entity": None}, "grid_charge_protection"),
        ({gs.LIMIT: 0}, "grid_charge_limit"),
        ({gs.POWER: float("inf")}, "grid_charge_limit"),
        ({gs.READBACK: SETTINGS[gs.ACTOR]}, "grid_charge_setpoint"),
    ],
)
def test_independent_opt_ins_validate_each_required_binding(updates, expected):
    hass = SimpleNamespace(states=SimpleNamespace(is_state=Mock(return_value=True)))
    assert gs.error(SETTINGS | updates, hass) == expected


def test_conflicting_automation_requires_confirmed_off():
    hass = SimpleNamespace(states=SimpleNamespace(is_state=Mock(return_value=False)))
    assert gs.error(SETTINGS, hass) == "grid_charge_conflict"
    hass.states.is_state.assert_called_once_with(SETTINGS[gs.AUTOMATION], "off")


def test_grid_meter_prefers_live_sum_then_reuses_existing_site_binding():
    assert gs.grid_meter(SETTINGS) == "sensor.grid_w"
    assert (
        gs.grid_meter({"soc_expectation_grid_power_entity": "sensor.ess"})
        == "sensor.ess"
    )
    assert gs.grid_meter({}) is None


def test_form_preserves_settings_and_constrains_power_and_switch_selection():
    fields = gs.fields(SETTINGS)
    by_name = {key.schema: (key, selector) for key, selector in fields.items()}
    enabled, _ = by_name[gs.ENABLE]
    assert enabled.default() is True
    power, power_selector = by_name[gs.POWER]
    assert power.description["suggested_value"] == 1000
    assert power_selector.config["min"] == 1
    assert power_selector.config["unit_of_measurement"] == "W"
    switch_selector = by_name[gs.SWITCH][1]
    phase_selector = by_name[gs.PHASES][1]
    assert switch_selector.config["domain"] == ["switch"]
    assert switch_selector.config["multiple"] is False
    assert phase_selector.config["domain"] == ["sensor"]
    assert phase_selector.config["multiple"] is True
