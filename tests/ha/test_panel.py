"""The sidebar is optional and its inventory follows HA entity permissions."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.auth import EVENT_USER_UPDATED
from homeassistant.auth.models import Group
from homeassistant.components import frontend, websocket_api
from homeassistant.config_entries import ConfigSubentry
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinator import ENTRY_DATA, _set_input_states, _setup_entry
from test_market_adapter import publish, rows
from test_presence import CONFIG as PRESENCE

from custom_components.battery_manager import CARD_URL, appliance_api, panel
from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.sensor import BatteryManagerSocForecastSensor


async def _request(socket, command="inventory", **args):
    await socket.send_json_auto_id({"type": f"battery_manager/{command}", **args})
    return await socket.receive_json()


async def _read(socket):
    response = await _request(socket)
    assert response["success"], response
    return response["result"]


def _index(payload):
    return {item["id"]: item for item in payload["devices"]}


def _restricted(user, readable, controls=()):
    entity_ids = {key: {"read": True} for key in readable}
    for key in controls:
        entity_ids[key]["control"] = True
    user.groups = [
        Group(name="Selected", policy={"entities": {"entity_ids": entity_ids}})
    ]


@pytest.fixture
async def site(hass):
    """Leave SOC unavailable. Inventory must work without the first forecast."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        title="Local equipment",
        data={
            **ENTRY_DATA,
            "feedin_enabled": True,
            "feedin_battery_power_entity": "sensor.battery",
            "support_dc24_switch_entity": "switch.psu24",
            "support_dc24_output_power_entity": "sensor.psu24_power",
            "support_dc24_power_entity": "sensor.psu24_input",
            "support_dc48_power_entity": "sensor.psu48_input",
            "dc24_live_pv_entity": "sensor.ac_solar",
            "support_dc48_switch_entity": "switch.psu48",
            "operation_pv_power_entity": "sensor.pv_w",
            "operation_house_power_entity": "sensor.house_w",
            "live_ac_grid_power_entity": "sensor.net_w",
            "soc_expectation_grid_power_entity": "sensor.other_w",
            **PRESENCE,
            "grid_charge_enabled": True,
            "grid_charge_limit_w": 900,
            "grid_charge_power_w": 500,
            "power_warning_notify_targets": ["private_target"],
        },
    )
    entry.add_to_hass(hass)
    for key, kind, data in (
        (
            "b1",
            "surplus_load",
            {
                "power_w": 400,
                "energy_limited": True,
                "capacity_wh": 1200,
                "soc_entity": "sensor.b1_soc",
                "power_entity": "sensor.b1_w",
                "control_switch_entity": "switch.b1_input",
                "output_switch_entity": "switch.b1_output",
                "charging_feedback_entity": "binary_sensor.b1_charging",
            },
        ),
        ("terminal", "surplus_load", {"power_w": 100, "soc_entity": "sensor.obsolete"}),
        (
            "chain",
            "cascade",
            {"member_load_ids": ["b1"], "terminal_load_id": "terminal"},
        ),
        (
            "wash",
            "appliance",
            {
                "detection_entity": "sensor.wash",
                "run_energy_wh": 1000,
                "run_duration_h": 2,
            },
        ),
        (
            "other",
            "appliance",
            {
                "detection_entity": "sensor.other",
                "run_energy_wh": 800,
                "run_duration_h": 1,
            },
        ),
    ):
        assert hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                subentry_id=key,
                subentry_type=kind,
                title="Same name",
                data=data,
                unique_id=None,
            ),
        )
    _set_input_states(hass)
    hass.states.async_set("sensor.test_soc", "unavailable")
    hass.states.async_set("sensor.wash", "idle")
    hass.states.async_set("sensor.other", "idle")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_panel_reload_owns_only_its_registered_path(hass, hass_ws_client):
    entry = await _setup_entry(hass)
    panels = hass.data[frontend.DATA_PANELS]
    original = panels[panel.PATH]
    download = panels["battery-manager-download"]
    assert original.sidebar_title == "Battery Manager" and not original.require_admin
    config = original.config["_panel_custom"]
    assert config["name"] == "battery-manager-panel"
    assert (
        config["module_url"] == f"{CARD_URL}?v={entry.runtime_data.integration_version}"
    )
    assert config["module_url"] == download.config["_panel_custom"]["module_url"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert panels[panel.PATH] is not original
    assert panels["battery-manager-download"] is download
    ws = await hass_ws_client(hass)
    current = await _read(ws)
    assert current["entry_id"] == entry.entry_id
    assert current["version"] == entry.runtime_data.integration_version
    assert [device["id"] for device in current["devices"]] == ["main"]
    assert not current["features"]["grid_charge"]
    assert not current["features"]["presence"]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert panel.PATH not in panels and panels["battery-manager-download"] is download
    assert (await _request(ws))["error"]["code"] == "not_loaded"


@pytest.mark.parametrize("when", ["before", "after"])
async def test_panel_never_overwrites_or_removes_foreign_path(hass, when):
    def register():
        frontend.async_register_built_in_panel(
            hass, "foreign", frontend_url_path=panel.PATH, update=True
        )
        return hass.data[frontend.DATA_PANELS][panel.PATH]

    if when == "before":
        foreign = register()
    entry = await _setup_entry(hass)
    if when == "after":
        foreign = register()
    assert hass.data[frontend.DATA_PANELS][panel.PATH] is foreign
    assert entry.runtime_data.last_update_success
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.data[frontend.DATA_PANELS][panel.PATH] is foreign


async def test_panel_failure_keeps_inventory_and_planning_online(hass, hass_ws_client):
    with patch.object(
        panel.panel_custom, "async_register_panel", AsyncMock(side_effect=RuntimeError)
    ):
        entry = await _setup_entry(hass)
    assert not frontend.async_panel_exists(hass, panel.PATH)
    assert entry.runtime_data.last_update_success
    assert (await _read(await hass_ws_client(hass)))["entry_id"] == entry.entry_id


async def test_inventory_live_roles_and_ordered_members_survive_missing_plan(
    hass, site, hass_ws_client
):
    ws = await hass_ws_client(hass)
    payload = await _read(ws)
    data = _index(payload)
    assert list(data) == ["main", "b1", "terminal", "chain", "wash", "other"]
    assert [row["kind"] for row in payload["devices"]] == [
        "main",
        "storage",
        "load",
        "cascade",
        "appliance",
        "appliance",
    ]
    main = data["main"]["entities"]
    assert hass.states.get(main["forecast"]).state == "unavailable"
    assert hass.states.get(main["planning"]).state == "waiting"
    assert (main["power"], main["soc"], main["grid"]) == (
        "sensor.battery",
        "sensor.test_soc",
        "sensor.net_w",
    )
    assert (main["house"], main["pv"], main["dc24"]) == (
        "sensor.house_w",
        "sensor.pv_w",
        "sensor.psu24_power",
    )
    assert (main["ac_grid"], main["pv_generation"], main["psu24"], main["psu48"]) == (
        "sensor.net_w",
        "sensor.ac_solar",
        "sensor.psu24_input",
        "sensor.psu48_input",
    )
    assert "private_target" not in repr(payload)
    assert "grid_charge" not in main
    assert set(data["main"]["controls"]) == {
        "vacation",
        "manual24",
        "manual48",
        "feedin",
    }
    assert payload["features"]["support24"] and payload["features"]["support48"]
    assert payload["features"]["grid_charge"] and payload["features"]["feedin"]
    assert payload["features"]["presence"]
    assert (
        data["chain"]["members"] == ["b1"] and data["chain"]["terminal"] == "terminal"
    )
    assert data["chain"]["path_complete"]
    assert data["b1"]["cascade_managed"] and data["terminal"]["cascade_managed"]
    assert set(data["chain"]["controls"]) == {"automation", "reset_fault"}
    charger = data["b1"]["entities"]["grid_charge"]
    assert hass.states.get(charger).attributes["grid_charge"]["kind"] == "cascade"
    assert "soc" not in data["terminal"]["entities"]
    assert data["b1"]["entities"]["charging"] == "binary_sensor.b1_charging"
    assert data["b1"]["entities"]["input"] == "switch.b1_input"
    assert "input" not in data["b1"]["controls"]
    assert {"reset", "takeover", "automation"} <= set(data["b1"]["controls"])
    assert (
        data["wash"]["details"]
        and data["wash"]["entities"]["detection"] == "sensor.wash"
    )
    assert {"status", "program", "remaining", "learning"} <= data["wash"][
        "entities"
    ].keys()
    assert data["wash"]["entities"]["status"] != data["other"]["entities"]["status"]


@pytest.mark.parametrize("late_source", [False, True])
async def test_inventory_invalidations_follow_registry_and_account(
    hass, hass_ws_client, hass_admin_user, late_source
):
    registry = er.async_get(hass)
    original = registry.async_get_or_create(
        "sensor",
        "example",
        "soc",
        suggested_object_id="first" if late_source else "test_soc",
    )
    entry = await _setup_entry(hass)
    ws = await hass_ws_client(hass)
    before = _index(await _read(ws))["main"]["entities"]
    subscription = await _request(ws, "inventory_changed")
    assert subscription["success"]
    event = {"type": "event", "id": subscription["id"], "event": {}}
    # A fixture state has no entity owner to remove it on registry rename.
    hass.states.async_remove(before["soc"])
    if late_source:
        registry.async_update_entity(original.entity_id, new_entity_id=before["soc"])
        await hass.async_block_till_done()
        assert await asyncio.wait_for(ws.receive_json(), 5) == event
        assert _index(await _read(ws))["main"]["entities"]["soc"] == before["soc"]
        # A second rename could mask a missing binding at first registration.
        registry.async_remove(before["soc"])
    else:
        registry.async_update_entity(before["soc"], new_entity_id="sensor.new_soc")
    await hass.async_block_till_done()
    assert await asyncio.wait_for(ws.receive_json(), 5) == event
    changed = _index(await _read(ws))["main"]
    if late_source:
        assert "soc" not in changed["entities"]
    else:
        assert changed["source_renamed"]
        assert changed["entities"]["soc"] == "sensor.new_soc"
    assert entry.runtime_data.raw_config["soc_entity"] == before["soc"]
    replacement = registry.async_get_or_create(
        "sensor", "example", "replacement", suggested_object_id="test_soc"
    )
    assert replacement.entity_id == before["soc"]
    await hass.async_block_till_done()
    assert await asyncio.wait_for(ws.receive_json(), 5) == event
    if not late_source:
        assert _index(await _read(ws))["main"]["entities"]["soc"] == "sensor.new_soc"
        registry.async_remove("sensor.new_soc")
        await hass.async_block_till_done()
        assert await asyncio.wait_for(ws.receive_json(), 5) == event
    assert "soc" not in _index(await _read(ws))["main"]["entities"]
    registry.async_get_or_create("sensor", "other", "unrelated")
    registry.async_update_entity(before["vacation"], name="Just a title")
    hass.bus.async_fire(EVENT_USER_UPDATED, {"user_id": "not_this_user"})
    await hass.async_block_till_done()
    assert (await _read(ws))["entry_id"] == entry.entry_id
    registry.async_update_entity(
        before["vacation"], new_entity_id="switch.new_vacation"
    )
    await hass.async_block_till_done()
    assert await ws.receive_json() == event
    after = _index(await _read(ws))["main"]["entities"]
    assert after["vacation"] == "switch.new_vacation"
    assert after["forecast"] == before["forecast"]
    area = ar.async_get(hass).async_create("Equipment")
    device_id = registry.async_get(after["vacation"]).device_id
    dr.async_get(hass).async_update_device(device_id, area_id=area.id)
    await hass.async_block_till_done()
    assert await ws.receive_json() == event
    registry.async_update_entity(
        after["vacation"], disabled_by=er.RegistryEntryDisabler.USER
    )
    await hass.async_block_till_done()
    assert await ws.receive_json() == event
    disabled = _index(await _read(ws))["main"]
    assert "vacation" not in disabled["entities"]
    assert "vacation" not in disabled["controls"]
    hass.bus.async_fire(EVENT_USER_UPDATED, {"user_id": hass_admin_user.id})
    await hass.async_block_till_done()
    assert await ws.receive_json() == event
    await ws.send_json_auto_id(
        {"type": "unsubscribe_events", "subscription": subscription["id"]}
    )
    assert (await ws.receive_json())["success"]
    hass.bus.async_fire(EVENT_USER_UPDATED, {"user_id": hass_admin_user.id})
    await hass.async_block_till_done()
    assert (await _read(ws))["entry_id"] == entry.entry_id


async def test_inventory_read_and_control_are_independent(
    hass, site, hass_admin_user, hass_ws_client
):
    ws = await hass_ws_client(hass)
    data = _index(await _read(ws))
    vacation = data["main"]["entities"]["vacation"]
    automation = data["chain"]["entities"]["automation"]
    partial = [
        vacation,
        automation,
        data["b1"]["entities"]["runtime"],
        "sensor.b1_w",
        "sensor.other",
    ]
    _restricted(hass_admin_user, partial, [vacation, "sensor.b1_w"])
    current = _index(await _read(ws))
    assert set(current) == {"main", "chain", "b1"}
    assert current["main"]["controls"] == ["vacation"]
    assert current["main"]["entities"] == {"vacation": vacation}
    assert current["chain"]["controls"] == []
    assert current["chain"]["members"] == ["b1"]
    assert not current["chain"]["path_complete"] and "terminal" not in current["chain"]
    assert current["b1"]["controls"] == []
    assert current["b1"]["entities"] == {
        "runtime": data["b1"]["entities"]["runtime"],
        "power": "sensor.b1_w",
    }
    _restricted(hass_admin_user, ["sensor.other"])
    assert (await _request(ws))["error"]["code"] == websocket_api.ERR_UNAUTHORIZED
    assert (await _request(ws, "appliances"))["result"] == {"entries": []}
    assert (await _request(ws, "appliances", entry_id=site.entry_id))["error"][
        "code"
    ] == "not_loaded"


async def test_appliance_details_require_own_sensors_and_all_snapshot_sources(
    hass, site, hass_admin_user, hass_ws_client
):
    ws = await hass_ws_client(hass)
    data = _index(await _read(ws))
    readable = list(data["wash"]["entities"].values())
    readable.extend(
        source
        for source in data["other"]["entities"].values()
        if source != "sensor.other"
    )
    _restricted(hass_admin_user, readable)
    limited = _index(await _read(ws))
    assert limited["wash"]["details"] and not limited["other"]["details"]
    assert "detection" not in limited["other"]["entities"]

    async def details(**args):
        return await _request(ws, "appliances", entry_id=site.entry_id, **args)

    result = (await details())["result"]
    assert [row["id"] for row in result["appliances"]] == ["wash"]
    assert result["revision"] == result["appliances"][0]["revision"]
    assert "sensor.other" not in repr(result)
    assert (await details(appliance_ids=["wash"]))["success"]
    for forbidden_id in ("other", "foreign"):
        assert (await details(appliance_ids=["wash", forbidden_id]))["error"][
            "code"
        ] == "not_found"
    _restricted(hass_admin_user, [data["wash"]["entities"]["status"], "sensor.wash"])
    assert not _index(await _read(ws))["wash"]["details"]
    assert (await details())["error"]["code"] == "not_loaded"
    connection = Mock(user=hass_admin_user)
    hass_admin_user.is_active = False
    for handler in (panel.inventory, appliance_api.appliance_snapshot):
        connection.reset_mock()
        handler(hass, connection, {"id": 8})
        connection.send_result.assert_not_called()
        assert connection.send_error.call_args.args[1] == websocket_api.ERR_UNAUTHORIZED


async def test_panel_forecast_uses_captured_pv_band_grid_and_spot_intervals(
    hass, freezer
):
    now = datetime(2026, 7, 10, 8, 30, tzinfo=UTC)
    freezer.move_to(now)
    await hass.config.async_set_time_zone("Europe/Berlin")
    _set_input_states(hass)
    keys = ["2026-07-10 10:00:00", "2026-07-10 11:00:00"]
    hass.states.async_set(
        "sensor.pv_today",
        "2.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period_ac": dict.fromkeys(keys, 1000.0),
            "wh_period_ac_p10": dict(zip(keys, (600, 1000), strict=True)),
            "wh_period_ac_p90": dict(zip(keys, (1400, 1000), strict=True)),
        },
    )
    prices = rows(now, values=(-25, 30, 80))
    publish(hass, [prices[0], prices[2]])
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    sensor = BatteryManagerSocForecastSensor(coordinator)
    attrs = sensor.extra_state_attributes
    assert attrs["grid_baseline_w"] == 0
    first, second = attrs["consumption_forecast"][:2]
    for point, detail in zip(
        attrs["consumption_forecast"], coordinator.data["hourly_details"], strict=True
    ):
        assert point["battery_charge_wh"] == detail["battery_charge_wh"]
        assert point["battery_discharge_wh"] == detail["battery_discharge_wh"]
        assert point["feedin_wh"] >= 0
    assert first["battery_charge_wh"] > 0
    assert first["grid_export_adjustment_wh"] == pytest.approx(0.0)
    assert first["duration_h"] == 0.5
    assert (first["pv_wh"], first["pv_p10_wh"], first["pv_p90_wh"]) == (500, 300, 700)
    assert (
        second["pv_wh"] == 1000 and second["pv_p10_wh"] is second["pv_p90_wh"] is None
    )
    assert [
        (
            datetime.fromisoformat(price["start"]),
            datetime.fromisoformat(price["end"]),
            price["eur_per_mwh"],
        )
        for price in attrs["market_prices"]
    ] == [
        (now + timedelta(hours=i), now + timedelta(hours=i + 1), value)
        for i, value in [(0, -25), (2, 80)]
    ]
    assert "market_prices" in sensor._unrecorded_attributes
    assert [
        (row["grid_import_wh"], row["grid_export_wh"])
        for row in attrs["consumption_forecast"]
    ] == [
        (row["grid_import_wh"], row["grid_export_wh"])
        for row in coordinator.data["hourly_details"]
    ]
