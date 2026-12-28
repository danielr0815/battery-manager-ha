"""Opt-in validation for grid charging and its independent interlock."""

from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_config_flow import _no_change_options_payload, _setup_entry

from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager.config_flow import (
    SECTION_FEEDIN,
    SECTION_LEARNING,
)
from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.grid_inputs import Order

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


@pytest.mark.parametrize(
    ("value", "error"),
    [
        (0, None),
        (20, None),
        (1250, "grid_charge_baseline"),
        (-1, "grid_charge_baseline"),
        (20.5, "grid_charge_baseline"),
        (float("inf"), "grid_charge_baseline"),
        (True, "grid_charge_baseline"),
        ("bad", "grid_charge_baseline"),
    ],
)
def test_grid_charge_baseline_requires_whole_watts_below_enabled_limit(value, error):
    assert gs.error(SETTINGS | {gs.BASELINE: value}) == error


@pytest.mark.parametrize(
    ("unit", "limits", "supported"),
    [
        ("W", {"min": -1000, "max": 1000, "step": 5}, True),
        ("W", {"min": -1000, "max": 19, "step": 5}, False),
        ("W", {"min": 21, "max": 1000, "step": 1}, False),
        ("W", {"min": -999, "max": 1000, "step": 5}, False),
        ("W", {"min": -1000, "max": 1000, "step": 0}, False),
        ("W", {"min": -1000, "max": 1000}, False),
        ("W", {"min": -1000, "max": float("inf"), "step": 1}, False),
        ("kW", {"min": -1, "max": 1, "step": 0.001}, True),
        ("kW", {"min": -1, "max": 1, "step": 0.1}, False),
        ("VA", {"min": -1000, "max": 1000, "step": 1}, False),
    ],
)
async def test_grid_charge_baseline_must_fit_helper(hass, unit, limits, supported):
    actor = SETTINGS[gs.ACTOR]
    hass.states.async_set(actor, "0", limits | {"unit_of_measurement": unit})
    assert gs.baseline_supported({}, None)
    assert not gs.baseline_supported({gs.BASELINE: 20}, None)
    assert gs.baseline_supported({gs.BASELINE: 20}, hass.states.get(actor)) == supported


async def test_grid_charge_options_validate_and_preserve_baseline(hass):
    actor = "input_number.grid_setpoint"
    entry = MockConfigEntry(domain=DOMAIN, options={gs.BASELINE: 20, gs.ACTOR: actor})
    entry.add_to_hass(hass)
    hass.states.async_set(
        actor, "0.02", {"min": -1, "max": 1, "step": 0.1, "unit_of_measurement": "kW"}
    )
    options = hass.config_entries.options
    form = await options.async_init(entry.entry_id)
    schema = form["data_schema"].schema
    payload = _no_change_options_payload(schema)
    assert payload[gs.SECTION][gs.BASELINE] == 20
    payload[SECTION_FEEDIN][gs.ACTOR] = actor
    result = await options.async_configure(form["flow_id"], payload)
    assert result["type"] == "form"
    assert result["errors"]["base"] == "grid_charge_baseline"

    hass.states.async_set(
        actor, "0.02", {"min": -1, "max": 1, "step": 0.005, "unit_of_measurement": "kW"}
    )
    payload.pop(gs.SECTION)  # Legacy clients retain fields absent from their form.
    result = await options.async_configure(form["flow_id"], payload)
    assert result["type"] == "create_entry"
    assert entry.options[gs.BASELINE] == 20


async def test_grid_charge_options_reject_shared_correction_and_ess_readback(hass):
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    options = hass.config_entries.options
    form = await options.async_init(entry.entry_id)
    payload = _no_change_options_payload(form["data_schema"].schema)
    payload[SECTION_LEARNING][gs.READBACK] = "sensor.shared_power"
    payload[gs.SECTION][gs.CORRECTION] = "sensor.shared_power"
    result = await options.async_configure(form["flow_id"], payload)
    assert result["type"] == "form"
    assert result["errors"]["base"] == "grid_charge_setpoint"


async def test_grid_charge_baseline_change_cancels_order_when_reload_waits(
    hass, monkeypatch
):
    entry = await _setup_entry(hass)
    c = entry.runtime_data
    c.raw_config.update({gs.ENABLE: True, gs.BASELINE: 20})
    grid = c.grid_charge
    now = dt_util.utcnow()
    grid.orders[gs.MAIN] = Order(gs.MAIN, 80, now, now + timedelta(hours=1), False)
    # The pending ESS receipt makes the old coordinator survive unload.
    grid.block_export = True
    release = AsyncMock(return_value=False)
    monkeypatch.setattr(grid, "_release", release)

    hass.config_entries.async_update_entry(
        entry, options={gs.ENABLE: True, gs.BASELINE: 35}
    )
    await hass.async_block_till_done()

    release.assert_awaited_once()
    assert entry.runtime_data is c
    assert not grid.closed
    assert grid.invalidated
    assert not grid.orders
    assert grid.last[gs.MAIN] == "cancelled"
    assert (await grid.store.async_load())["orders"] == []
