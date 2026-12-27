"""Opt-in validation for grid charging and its independent interlock."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_config_flow import _no_change_options_payload

from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager.const import DOMAIN

LEGACY_KEY = "grid_charge_automation"
LEGACY_PHASES = "grid_charge_phases"
AUTOMATION = "automation.charge_disable"
SETTINGS = {
    gs.ENABLE: True,
    gs.TAKEOVER: True,
    gs.LIMIT: 1250,
    gs.POWER: 1000,
    gs.BATTERY: "sensor.battery_w",
    gs.AC_OUT: "sensor.ac_output_w",
    gs.SWITCH: "switch.ac_charge_disable",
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
        ({gs.AC_OUT: None}, "grid_charge_guard"),
        ({gs.SWITCH: None}, "grid_charge_guard"),
        ({"reserve_grid_available_entity": None}, "grid_charge_protection"),
        ({"inverter_discharge_limit_entity": None}, "grid_charge_protection"),
        ({gs.LIMIT: 0}, "grid_charge_limit"),
        ({gs.POWER: float("inf")}, "grid_charge_limit"),
        ({gs.READBACK: SETTINGS[gs.ACTOR]}, "grid_charge_setpoint"),
    ],
)
def test_independent_opt_ins_validate_each_required_binding(updates, expected):
    assert gs.error(SETTINGS | updates) == expected


async def test_confirmed_handover_ignores_legacy_automation_state(hass):
    hass.states.async_set(AUTOMATION, "on")
    assert gs.error(SETTINGS | {LEGACY_KEY: AUTOMATION}) is None


async def test_grid_charge_options_drop_legacy_automation(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        options={LEGACY_KEY: AUTOMATION, LEGACY_PHASES: ["sensor.phase_1"]},
    )
    entry.add_to_hass(hass)
    options = hass.config_entries.options
    form = await options.async_init(entry.entry_id)
    schema = form["data_schema"].schema
    assert LEGACY_KEY not in schema[gs.SECTION].schema.schema
    assert LEGACY_PHASES not in schema[gs.SECTION].schema.schema
    result = await options.async_configure(
        form["flow_id"], _no_change_options_payload(schema)
    )
    assert result["type"] == "create_entry"
    assert LEGACY_KEY not in entry.options
    assert LEGACY_PHASES not in entry.options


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
    assert switch_selector.config["domain"] == ["switch"]
    assert switch_selector.config["multiple"] is False
