"""Presence options are validated and saved through the HA options flow."""

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.schema_compat import vol


async def _options(hass, options=None):
    entry = MockConfigEntry(domain=DOMAIN, options=options or {})
    entry.add_to_hass(hass)
    form = await hass.config_entries.options.async_init(entry.entry_id)
    payload = {
        str(key): {
            str(field): field.default()
            for field in section.schema.schema
            if getattr(field, "default", vol.UNDEFINED) is not vol.UNDEFINED
        }
        for key, section in form["data_schema"].schema.items()
    }
    return form, payload


CONFIGURED_PRESENCE = {
    "presence_mode": "auto",
    "presence_door": "binary_sensor.front_door",
    "presence_high": ["binary_sensor.entry"],
    "presence_normal": ["binary_sensor.hall"],
    "presence_low": ["binary_sensor.office"],
    "presence_support": ["binary_sensor.pet_room"],
    "presence_empty_minutes": 17,
}


async def test_presence_options_defaults_and_flat_persistence(hass):
    form, payload = await _options(hass)
    assert payload["presence"] == {
        "presence_mode": "off",
        "presence_empty_minutes": 15,
        "presence_vacation_hours": 12,
        "presence_visit_minutes": 30,
    }
    payload["presence"].update(CONFIGURED_PRESENCE)
    result = await hass.config_entries.options.async_configure(form["flow_id"], payload)
    assert result["type"] == "create_entry"
    assert "presence" not in result["data"]
    assert {
        key: result["data"][key] for key in CONFIGURED_PRESENCE
    } == CONFIGURED_PRESENCE
    assert type(result["data"]["presence_empty_minutes"]) is int
    assert result["data"]["presence_vacation_hours"] == 12
    assert result["data"]["presence_visit_minutes"] == 30


@pytest.mark.parametrize(
    ("updates", "error"),
    [
        ({"presence_door": None}, "presence_sources_required"),
        (
            {"presence_high": [], "presence_normal": []},
            "presence_sources_required",
        ),
        (
            {"presence_high": ["binary_sensor.front_door"]},
            "presence_sources_not_distinct",
        ),
        (
            {"presence_support": ["binary_sensor.entry"]},
            "presence_sources_not_distinct",
        ),
        (
            {"presence_mode": "off", "presence_support": ["binary_sensor.entry"]},
            "presence_sources_not_distinct",
        ),
        ({"presence_empty_minutes": 1.5}, "presence_invalid_delay"),
    ],
)
async def test_presence_options_reject_failed_contract(hass, updates, error):
    form, payload = await _options(hass)
    payload["presence"].update(CONFIGURED_PRESENCE | updates)
    for key, value in updates.items():
        if value is None:
            payload["presence"].pop(key)
    result = await hass.config_entries.options.async_configure(form["flow_id"], payload)
    assert result["type"] == "form"
    assert result["errors"]["base"] == error
    assert any(
        k.startswith("presence_") and v == error for k, v in result["errors"].items()
    )


async def test_presence_options_allow_old_clients_and_clear_selectors(hass):
    form, payload = await _options(hass, CONFIGURED_PRESENCE)
    del payload["presence"]
    saved = await hass.config_entries.options.async_configure(form["flow_id"], payload)
    assert saved["type"] == "create_entry"
    assert {
        key: saved["data"][key] for key in CONFIGURED_PRESENCE
    } == CONFIGURED_PRESENCE

    form, payload = await _options(hass, CONFIGURED_PRESENCE)
    payload["presence"]["presence_mode"] = "off"
    saved = await hass.config_entries.options.async_configure(form["flow_id"], payload)
    assert saved["type"] == "create_entry"
    assert saved["data"]["presence_mode"] == "off"
    assert saved["data"]["presence_door"] is None
    for level in ("high", "normal", "low", "support"):
        assert saved["data"][f"presence_{level}"] == []


async def test_all_invalid_sections_are_expanded_and_keep_edits(hass):
    form, payload = await _options(hass, CONFIGURED_PRESENCE)
    payload["battery"].update(battery_min_soc_percent=70, battery_max_soc_percent=65)
    payload["pv"].update(pv_morning_start_hour=10, pv_morning_end_hour=9)
    payload["presence"].update(CONFIGURED_PRESENCE)
    payload["presence"]["presence_low"] = []
    payload["presence"]["presence_support"] = ["binary_sensor.entry"]
    result = await hass.config_entries.options.async_configure(form["flow_id"], payload)
    errors = result["errors"]
    assert errors["base"] == "min_soc_above_max"
    sections = result["data_schema"].schema
    for name in ("battery", "pv", "presence"):
        assert not sections[name].options["collapsed"]
    assert sections["notifications"].options["collapsed"]
    assert errors["battery_min_soc_percent"] == "min_soc_above_max"
    assert errors["pv_morning_end_hour"] == "pv_windows_out_of_order"
    assert (
        errors["presence_high"]
        == errors["presence_support"]
        == ("presence_sources_not_distinct")
    )
    assert "presence_normal" not in errors
    for name, key in (
        ("pv", "pv_morning_end_hour"),
        ("battery", "battery_min_soc_percent"),
        ("presence", "presence_support"),
        ("presence", "presence_low"),
    ):
        field = next(x for x in sections[name].schema.schema if x == key)
        value = (
            field.default()
            if field.default is not vol.UNDEFINED
            else field.description["suggested_value"]
        )
        assert value == payload[name][key]
    payload["battery"]["battery_min_soc_percent"] = 20
    payload["pv"]["pv_morning_end_hour"] = 12
    payload["presence"]["presence_high"] = []
    fixed = await hass.config_entries.options.async_configure(
        result["flow_id"], payload
    )
    assert fixed["type"] == "create_entry"
    assert fixed["data"]["presence_support"] == ["binary_sensor.entry"]
    assert fixed["data"]["presence_high"] == []
