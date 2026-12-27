"""F-080 compares real HA publications, actor feedback, and durable quality windows."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from threading import Event
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STOP,
    STATE_UNAVAILABLE,
    EntityStateAttribute,
)
from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinator import ENTRY_DATA, _set_input_states
from test_load_switching import _detach_listener

from custom_components.battery_manager import archive_storage
from custom_components.battery_manager.const import (
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY,
    CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC48_SWITCH,
    DOMAIN,
    ENTITY_SOC_FORECAST_CURVE,
    LIVE_AC_POWER_KEYS,
)
from custom_components.battery_manager.dc24_stability import MAX_AGE, PV_ENTITY
from custom_components.battery_manager.operating_quality import OperatingQuality
from custom_components.battery_manager.operation_history import MAX_SAMPLE_S
from custom_components.battery_manager.quality_window import QualityWindow
from custom_components.battery_manager.sensor import BatteryManagerSocForecastSensor

pytestmark = pytest.mark.freeze_time(real_asyncio=True)
AT = datetime(2026, 10, 25, 0, 40, tzinfo=UTC)
AC = "sensor.quality_ac"
GRID = "sensor.quality_grid"
NET_GRID = "sensor.quality_net_grid"
ACTOR = "switch.quality_feedback"


def store_key(entry):
    return f"{DOMAIN}.quality.{entry.entry_id}"


def state_ids(hass, entry):
    registry = er.async_get(hass)
    forecast_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{ENTITY_SOC_FORECAST_CURVE}"
    )
    quality_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_quality"
    )
    return forecast_id, quality_id


@pytest.fixture
async def setup_quality(hass, freezer):
    entries = []

    async def start(entry=None, *, monitored_actor=False, extra_config=None):
        if entry is None:
            freezer.move_to(AT)
            await hass.config.async_set_time_zone("Europe/Berlin")
            _set_input_states(hass)
            config = {
                **ENTRY_DATA,
                "operation_house_power_entity": AC,
                "operation_import_power_entity": GRID,
                **(extra_config or {}),
            }
            if monitored_actor:
                config[CONF_SUPPORT_DC48_SWITCH] = ACTOR
                hass.states.async_set(ACTOR, "off")
            entry = MockConfigEntry(domain=DOMAIN, data=config, version=2)
        if entry not in entries:
            entry.add_to_hass(hass)
            entries.append(entry)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        c = entry.runtime_data
        await c.operation_recorder.async_wait_restored()
        # Meter and actor events continue through the journal. Tests control
        # when HA recalculates so reports can be tied to the accepted plan.
        _detach_listener(c)
        assert c.last_update_success
        return c

    yield start

    for entry in entries:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


def watts(row, field, points):
    start, end = [
        datetime.fromisoformat(point["t"]).timestamp() for point in points[:2]
    ]
    return row[field] * 3600 / (end - start)


async def test_real_plan_meter_reports_and_outage_keep_their_own_clock(
    setup_quality, hass, freezer
):
    c = await setup_quality()
    forecast_id, quality_id = state_ids(hass, c.entry)
    initial = c.quality.snapshot()
    assert hass.states.get(forecast_id).attributes["quality_entity"] == quality_id
    assert initial["archive"]["restore_status"] == "ready"
    assert initial["windows"]["24"]["availability_pct"] is None
    accepted = c.data
    points = accepted["soc_forecast"]
    first = accepted["hourly_details"][0]
    expected_ac = watts(first, "ac_consumption_wh", points)
    expected_ac -= watts(
        {"surplus": first.get("surplus_load_wh", 0)}, "surplus", points
    )
    expected_grid = watts(first, "grid_import_wh", points)

    freezer.tick(2)
    hass.states.async_set(AC, "300", {"unit_of_measurement": "W"})
    hass.states.async_set(GRID, "40", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.test_soc", "54", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    freezer.tick(10)
    hass.states.async_set(AC, "100", {"unit_of_measurement": "W"})
    hass.states.async_set(GRID, "70", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.test_soc", "53", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    freezer.tick(10)
    hass.states.async_set(
        "sensor.test_soc", STATE_UNAVAILABLE, {"unit_of_measurement": "W"}
    )
    await hass.async_block_till_done()
    await c.async_refresh()

    failed = c.quality.snapshot()["windows"]["24"]
    before = initial["windows"]["24"]
    assert not c.last_update_success
    assert hass.states.get(forecast_id).state == STATE_UNAVAILABLE
    assert hass.states.get(forecast_id).attributes["quality_entity"] == quality_id
    assert hass.states.get(quality_id).state != STATE_UNAVAILABLE
    assert failed["attempts"] - before["attempts"] == 1
    assert failed["rejections"] - before["rejections"] == 1
    assert failed["interruptions"] - before["interruptions"] == 1
    assert failed["ac_s"] == failed["grid_s"] == 20
    assert failed["ac_bias_w"] == pytest.approx(expected_ac - 200, abs=0.001)
    assert failed["grid_bias_w"] == pytest.approx(expected_grid - 55, abs=0.001)
    assert failed["ac_mae_w"] == pytest.approx(
        (abs(expected_ac - 300) + abs(expected_ac - 100)) / 2, abs=0.001
    )
    assert failed["soc_samples"] == 2

    freezer.tick(10)
    hass.states.async_set(AC, "110", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    in_outage = c.quality.snapshot()["windows"]["24"]
    assert in_outage["observed_s"] - failed["observed_s"] == 10
    assert in_outage["unavailable_s"] - failed["unavailable_s"] == 10
    freezer.tick(MAX_SAMPLE_S + 1)
    hass.states.async_set(AC, "120", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    after_gap = c.quality.snapshot()["windows"]["24"]
    assert after_gap == in_outage

    freezer.tick(5)
    hass.states.async_set("sensor.test_soc", "51", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    await c.async_refresh()
    recovered = c.quality.snapshot()["windows"]["24"]
    assert c.last_update_success
    assert recovered["recoveries"] - before["recoveries"] == 1
    assert recovered["recovery_avg_s"] == MAX_SAMPLE_S + 16
    assert recovered["unavailable_s"] - failed["unavailable_s"] == 15
    assert recovered["soc_samples"] == failed["soc_samples"]
    assert float(hass.states.get(quality_id).state) == recovered["availability_pct"]


@pytest.mark.parametrize(
    "binding", [CONF_SOC_EXPECTATION_GRID_POWER_ENTITY, LIVE_AC_POWER_KEYS[0]]
)
async def test_signed_site_meter_uses_actual_reports_sign_and_freshness(
    setup_quality, hass, freezer, binding
):
    c = await setup_quality(
        extra_config={"operation_import_power_entity": None, binding: NET_GRID}
    )
    # Complete the startup cadence so the normal startup poll cannot be
    # mistaken for a refresh triggered by an observed meter report.
    await c.async_refresh()
    await hass.async_block_till_done()
    first = c.data["hourly_details"][0]
    expected = watts(first, "grid_import_wh", c.data["soc_forecast"])
    before = c.quality.snapshot()["windows"]["24"]

    async def report(offset, entity, value, unit="W", **attrs):
        freezer.move_to(AT + timedelta(seconds=offset))
        hass.states.async_set(entity, value, {"unit_of_measurement": unit, **attrs})
        await hass.async_block_till_done()

    await report(1, NET_GRID, "-0.2", "kW")
    await report(11, NET_GRID, "0.1", "kW")
    await report(36, NET_GRID, "0.1", "kW")
    await report(61, AC, "200")
    refreshed = c.quality.snapshot()["windows"]["24"]
    assert refreshed["grid_s"] == 60
    assert refreshed["grid_bias_w"] == pytest.approx(
        expected - (100 * 50 / 60), abs=0.001
    )
    assert refreshed["grid_mae_w"] == pytest.approx(
        (10 * abs(expected) + 50 * abs(expected - 100)) / 60, abs=0.001
    )

    await report(70, NET_GRID, "900", **{EntityStateAttribute.ASSUMED_STATE: True})
    await report(72, NET_GRID, "900", **{EntityStateAttribute.RESTORED: True})
    await report(74, NET_GRID, STATE_UNAVAILABLE)
    await report(80, AC, "210")
    invalid = c.quality.snapshot()["windows"]["24"]
    assert invalid["grid_s"] == 65
    assert invalid["grid_bias_w"] == pytest.approx(
        expected - (100 * 55 / 65), abs=0.001
    )

    await report(81, NET_GRID, "200")
    await report(91, AC, "220")
    end = c.quality.snapshot()["windows"]["24"]
    assert end["grid_s"] == 75
    assert end["grid_bias_w"] == pytest.approx(expected - 100, abs=0.001)
    assert end["attempts"] == before["attempts"]
    assert end["requests"] == before["requests"]


async def test_failed_explicit_import_meter_does_not_fall_back_to_site_meter(
    setup_quality, hass, freezer
):
    c = await setup_quality(
        extra_config={CONF_SOC_EXPECTATION_GRID_POWER_ENTITY: NET_GRID}
    )
    freezer.tick(1)
    hass.states.async_set(GRID, STATE_UNAVAILABLE, {"unit_of_measurement": "W"})
    hass.states.async_set(NET_GRID, "320", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    freezer.tick(10)
    hass.states.async_set(AC, "180", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    failed = c.quality.snapshot()["windows"]["24"]
    assert failed["grid_s"] == 0
    assert failed["grid_bias_w"] is None
    assert failed["observed_s"] >= 10

    freezer.tick(5)
    hass.states.async_set(GRID, "80", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    freezer.tick(10)
    hass.states.async_set(AC, "190", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    current = c.quality.snapshot()["windows"]["24"]
    assert current["grid_s"] == 10
    expected = watts(
        c.data["hourly_details"][0], "grid_import_wh", c.data["soc_forecast"]
    )
    assert current["grid_bias_w"] == pytest.approx(expected - 80, abs=0.001)


@pytest.mark.parametrize("explicit", [False, True])
async def test_conflicting_site_meter_and_setpoint_are_unmeasured(
    setup_quality, hass, freezer, explicit
):
    fallback = "sensor.quality_unassociated_site"
    c = await setup_quality(
        extra_config={
            "operation_import_power_entity": NET_GRID if explicit else None,
            CONF_SOC_EXPECTATION_GRID_POWER_ENTITY: fallback if explicit else NET_GRID,
            CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY: NET_GRID,
        }
    )
    freezer.tick(5)
    hass.states.async_set(NET_GRID, "500", {"unit_of_measurement": "W"})
    hass.states.async_set(fallback, "600", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    freezer.tick(10)
    hass.states.async_set(AC, "250", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    row = c.quality.snapshot()["windows"]["24"]
    assert row["observed_s"] >= 10
    assert row["grid_s"] == 0
    assert row["grid_mae_w"] is None


async def test_unplausible_meters_leave_a_gap_and_cannot_poison_the_saved_window(
    setup_quality, hass, hass_storage, freezer
):
    c = await setup_quality()

    async def report(offset, ac, grid, soc, *, unit="W"):
        freezer.move_to(AT + timedelta(seconds=offset))
        hass.states.async_set(AC, ac, {"unit_of_measurement": unit})
        hass.states.async_set(GRID, grid, {"unit_of_measurement": unit})
        hass.states.async_set("sensor.test_soc", soc, {"unit_of_measurement": "%"})
        await hass.async_block_till_done()

    await report(1, "250", "60", "54")
    await report(11, "1e18", "1e18", "120")
    await report(21, "150", "150", "-20", unit="kW")
    await report(26, "0", "0", "53")
    await report(36, "0", "0", "53")
    row = c.quality.snapshot()["windows"]["24"]
    assert (row["ac_s"], row["grid_s"], row["soc_samples"]) == (20, 20, 3)
    assert row["observed_s"] == 36
    entry = c.entry
    assert await hass.config_entries.async_unload(entry.entry_id)
    persisted = hass_storage[store_key(entry)]["data"]
    assert sum(minute.get("grid_s", 0) for minute in persisted.values()) == 20
    freezer.tick(35)
    reloaded = await setup_quality(entry)
    snapshot = reloaded.quality.snapshot()
    assert snapshot["storage_error"] is None
    assert snapshot["observation_error"] is None
    restored = snapshot["windows"]["24"]
    for metric in (
        "ac_s",
        "grid_s",
        "ac_mae_w",
        "grid_mae_w",
        "soc_samples",
        "observed_s",
    ):
        assert restored[metric] == row[metric]


@pytest.mark.parametrize(
    "alias", [CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY, CONF_FEEDIN_SETPOINT_ENTITY]
)
async def test_ac_setpoint_alias_does_not_disqualify_the_separate_grid_meter(
    setup_quality, hass, freezer, alias
):
    c = await setup_quality(extra_config={alias: AC})
    freezer.tick(5)
    hass.states.async_set(AC, "500", {"unit_of_measurement": "W"})
    hass.states.async_set(GRID, "80", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    freezer.tick(10)
    c.quality.observe("sample")
    row = c.quality.snapshot()["windows"]["24"]
    assert row["ac_s"] == 0
    assert row["ac_bias_w"] is None
    assert row["grid_s"] == 10
    expected = watts(
        c.data["hourly_details"][0], "grid_import_wh", c.data["soc_forecast"]
    )
    assert row["grid_bias_w"] == pytest.approx(expected - 80, abs=0.001)


@pytest.mark.parametrize(
    "binding",
    [
        "operation_import_power_entity",
        CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
        LIVE_AC_POWER_KEYS[0],
    ],
)
async def test_psu_output_is_not_site_grid_evidence(
    setup_quality, hass, freezer, binding
):
    c = await setup_quality(
        extra_config={
            "operation_import_power_entity": None,
            binding: NET_GRID,
            CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY: NET_GRID,
        }
    )
    freezer.tick(5)
    hass.states.async_set(NET_GRID, "500", {"unit_of_measurement": "W"})
    hass.states.async_set(AC, "100", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    freezer.tick(10)
    c.quality.observe("sample")
    row = c.quality.snapshot()["windows"]["24"]
    assert row["grid_s"] == 0
    assert row["grid_bias_w"] is None
    assert row["ac_s"] == 10


async def test_single_feed_site_and_converter_port_can_share_its_meter(
    setup_quality, hass, freezer
):
    c = await setup_quality(
        extra_config={
            "operation_import_power_entity": None,
            LIVE_AC_POWER_KEYS[0]: NET_GRID,
            LIVE_AC_POWER_KEYS[1]: NET_GRID,
        }
    )
    freezer.tick(5)
    hass.states.async_set(NET_GRID, "80", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    freezer.tick(10)
    c.quality.observe("sample")
    row = c.quality.snapshot()["windows"]["24"]
    assert row["grid_s"] == 10
    expected = watts(
        c.data["hourly_details"][0], "grid_import_wh", c.data["soc_forecast"]
    )
    assert row["grid_bias_w"] == pytest.approx(expected - 80, abs=0.001)


async def test_extreme_signed_grid_report_leaves_an_unmeasured_interval(
    setup_quality, hass, freezer
):
    c = await setup_quality(
        extra_config={
            "operation_import_power_entity": None,
            LIVE_AC_POWER_KEYS[0]: NET_GRID,
        }
    )
    freezer.tick(1)
    hass.states.async_set(NET_GRID, "1e18", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    freezer.tick(10)
    hass.states.async_set(AC, "250", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    row = c.quality.snapshot()["windows"]["24"]
    assert row["observed_s"] == 11
    assert row["grid_s"] == 0
    assert row["grid_mae_w"] is None


async def test_explicit_meters_report_directly_and_reject_assumed_or_restored_values(
    setup_quality, hass, freezer
):
    c = await setup_quality()
    await c.async_refresh()
    await hass.async_block_till_done()
    c._async_unsub_refresh()
    c.operation_recorder.stop()

    async def report(offset, *, ac_attr=None, grid_attr=None, soc=None, soc_attr=None):
        freezer.move_to(AT + timedelta(seconds=offset))
        hass.states.async_set(
            AC, "200", {"unit_of_measurement": "W", **(ac_attr or {})}
        )
        hass.states.async_set(
            GRID, "50", {"unit_of_measurement": "W", **(grid_attr or {})}
        )
        if soc is not None:
            hass.states.async_set(
                "sensor.test_soc", soc, {"unit_of_measurement": "%", **(soc_attr or {})}
            )
        await hass.async_block_till_done()

    await report(1, soc="54")
    await report(250, soc="54")
    await report(
        400,
        ac_attr={EntityStateAttribute.ASSUMED_STATE: True},
        grid_attr={EntityStateAttribute.RESTORED: True},
        soc="53",
        soc_attr={EntityStateAttribute.ASSUMED_STATE: True},
    )
    await report(
        410,
        ac_attr={EntityStateAttribute.RESTORED: True},
        grid_attr={EntityStateAttribute.ASSUMED_STATE: True},
        soc="52",
        soc_attr={EntityStateAttribute.RESTORED: True},
    )
    row = c.quality.snapshot()["windows"]["24"]
    assert (row["ac_s"], row["grid_s"]) == (399, 399)
    assert row["soc_samples"] == 2
    assert row["observed_s"] == 410


async def test_switch_request_service_result_and_physical_feedback_are_distinct(
    setup_quality, hass, freezer
):
    c = await setup_quality(monitored_actor=True)
    before = c.quality.snapshot()["windows"]["24"]

    async def sent(_call):
        return None

    async def failed(_call):
        raise HomeAssistantError("synthetic service failure")

    async def cancelled(_call):
        raise asyncio.CancelledError

    hass.services.async_register("homeassistant", "turn_on", sent)
    assert await c._switch_entity("switch.unmanaged", True)
    issued = c.quality.snapshot()["windows"]["24"]
    assert issued["requests"] == before["requests"] + 1
    assert issued["switches"] == before["switches"]
    assert issued["failures"] == before["failures"]

    freezer.tick(1)
    hass.states.async_set(ACTOR, "on")
    await hass.async_block_till_done()
    hass.states.async_set(ACTOR, "on", force_update=True)
    await hass.async_block_till_done()
    hass.services.async_register("homeassistant", "turn_off", failed)
    assert not await c._switch_entity("switch.unmanaged", False)
    hass.services.async_register("homeassistant", "turn_on", cancelled)
    with pytest.raises(asyncio.CancelledError):
        await c._switch_entity("switch.unmanaged", True)
    end = c.quality.snapshot()["windows"]["24"]
    assert end["requests"] == before["requests"] + 3
    assert end["switches"] == before["switches"] + 1
    assert end["failures"] == before["failures"] + 1
    assert end["cancellations"] == before["cancellations"] + 1


async def test_unload_retains_only_aggregates_and_restart_does_not_fill_its_gap(
    setup_quality, hass, hass_storage, freezer, monkeypatch
):
    c = await setup_quality()
    current = c.quality.snapshot()["windows"]["168"]
    person = "person.private_example"
    for state, ids in (
        ("home", []),
        ("away", [person]),
        ("away", [person]),
        ("visit", [person]),
        ("home", []),
    ):
        c.quality.observe("presence", {"state": state, "ignored": ids})
    recorder = c.operation_recorder
    for _ in range(3):
        recorder.event("quality_test_detail", {"entity_id": person})
    detail_count = len(recorder.history.events)
    with monkeypatch.context() as patch:
        patch.setattr(archive_storage, "EVENT_BUDGET", 1)
        await recorder.async_flush()
    released = detail_count - len(recorder.history.events)
    assert released > 0
    freezer.tick(17)
    hass.states.async_set(AC, "100", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    before = c.quality.snapshot()["windows"]["168"]
    assert before["observed_s"] - current["observed_s"] == 17
    assert (
        before["absences"],
        before["visits"],
        before["returns"],
        before["ignored"],
    ) == (1, 1, 1, 1)
    assert before["released_events"] == current["released_events"] + released
    entry = c.entry
    assert await hass.config_entries.async_unload(entry.entry_id)
    stored = hass_storage[store_key(entry)]["data"]
    assert person not in json.dumps(stored)
    assert (
        sum(row.get("observed_s", 0) for row in stored.values()) == before["observed_s"]
    )

    freezer.tick(23)
    recovered = await setup_quality(entry)
    after = recovered.quality.snapshot()["windows"]["168"]
    assert after["observed_s"] == before["observed_s"]
    assert after["unavailable_s"] == before["unavailable_s"]
    for key in ("absences", "visits", "returns", "ignored", "released_events"):
        assert after[key] == before[key]
    assert after["attempts"] > before["attempts"]


@pytest.mark.parametrize("corrupt", [False, True], ids=["restored", "corrupt"])
async def test_switch_counts_before_and_during_quality_store_load(
    setup_quality, hass, hass_storage, freezer, monkeypatch, corrupt
):
    freezer.move_to(AT - timedelta(minutes=1))
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    key = store_key(entry)
    minute = int(AT.timestamp() // 60)
    stored = {
        str(minute - 1): {"requests": 5, "failures": 1, "switches": 1},
        str(minute): {
            "requests": 7,
            "failures": 2,
            "cancellations": 3,
            "switches": 4,
            "observed_s": 45,
            "unavailable_s": 0,
        },
    }
    original = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"invalid-minute": {}} if corrupt else stored,
    }
    hass_storage[key] = original
    counts = ("requests", "failures", "cancellations", "switches")
    read_entered, release_read = asyncio.Event(), asyncio.Event()
    validation_entered, release_validation = asyncio.Event(), Event()
    loop = asyncio.get_running_loop()
    load_quality = OperatingQuality.async_load
    read_store = Store.async_load
    validate = QualityWindow.load

    def summary():
        row = entry.runtime_data.quality.snapshot()["windows"]["24"]
        return tuple(row[name] for name in counts)

    async def sent(_call):
        return None

    async def failed(_call):
        raise HomeAssistantError("test switch failure")

    async def cancelled(_call):
        raise asyncio.CancelledError

    async def issue_before_load(quality):
        assert await quality.owner._switch_entity("switch.early_quality", True)
        await load_quality(quality)

    async def pause_read(store):
        if store.key == key:
            read_entered.set()
            await release_read.wait()
        return await read_store(store)

    def pause_validation(stored, now):
        loop.call_soon_threadsafe(validation_entered.set)
        assert release_validation.wait(timeout=10)
        return validate(stored, now)

    hass.services.async_register("homeassistant", "turn_on", sent)
    hass.services.async_register("homeassistant", "turn_off", failed)
    with monkeypatch.context() as patch:
        patch.setattr(OperatingQuality, "async_load", issue_before_load)
        patch.setattr(Store, "async_load", pause_read)
        patch.setattr(QualityWindow, "load", staticmethod(pause_validation))
        startup = hass.async_create_task(setup_quality(entry))
        try:
            async with asyncio.timeout(5):
                await read_entered.wait()
                assert summary() == (1, 0, 0, 0)
                c = entry.runtime_data
                assert not await c._switch_entity("switch.early_quality", False)
                assert summary() == (2, 1, 0, 0)
                release_read.set()
                await validation_entered.wait()
                freezer.move_to(AT)
                hass.services.async_register("homeassistant", "turn_on", cancelled)
                with pytest.raises(asyncio.CancelledError):
                    await c._switch_entity("switch.early_quality", True)
                assert summary() == (3, 1, 1, 0)
                assert hass_storage[key] == original
        finally:
            release_read.set()
            release_validation.set()
            c = await startup

    if corrupt:
        assert summary() == (3, 1, 1, 0)
        assert c.quality.snapshot()["storage_error"] == "ValueError"
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert hass_storage[key] == original
        return

    assert summary() == (15, 4, 4, 5)
    assert c.quality.snapshot()["storage_error"] is None
    assert c.quality.snapshot()["windows"]["24"]["observed_s"] == 45
    assert await hass.config_entries.async_unload(entry.entry_id)
    saved = hass_storage[key]["data"]
    assert [saved[str(m)]["requests"] for m in (minute - 1, minute)] == [7, 8]
    assert saved[str(minute - 1)]["failures"] == 2
    assert saved[str(minute)]["cancellations"] == 4
    await setup_quality(entry)
    assert summary() == (15, 4, 4, 5)


async def test_corrupt_storage_leaves_the_controller_and_diagnostics_available(
    setup_quality, hass, hass_storage, freezer
):
    freezer.move_to(AT)
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    key = store_key(entry)
    corrupt = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"not-a-minute": {}},
    }
    hass_storage[key] = corrupt
    c = await setup_quality(entry)
    _, quality_id = state_ids(hass, entry)
    assert c.quality.snapshot()["storage_error"] == "ValueError"
    assert hass.states.get(quality_id).attributes["storage_error"] == "ValueError"
    assert c.data["valid"]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass_storage[key] == corrupt


@pytest.mark.parametrize(
    "outcome", ["restored", "corrupt", "cancelled", "closed", "late_stop_flush"]
)
async def test_stop_during_quality_store_load(
    hass, hass_storage, freezer, monkeypatch, outcome
):
    freezer.move_to(AT)
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    key = store_key(entry)
    minute = str(int(AT.timestamp() // 60))
    original = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"invalid-minute": {}}
        if outcome == "corrupt"
        else {minute: {"requests": 7}},
    }
    hass_storage[key] = original
    read_entered, release_read = asyncio.Event(), asyncio.Event()
    read = Store.async_load

    async def pause_read(store):
        if store.key == key:
            read_entered.set()
            await release_read.wait()
        return await read(store)

    async def sent(_call):
        return None

    hass.services.async_register("homeassistant", "turn_on", sent)
    monkeypatch.setattr(Store, "async_load", pause_read)
    # HA's STOP stage waits for its own tasks, leaving the in-progress setup
    # outside that drain. The setup lock is still held by this pending entry.
    startup = asyncio.create_task(hass.config_entries.async_setup(entry.entry_id))
    try:
        async with asyncio.timeout(5):
            await read_entered.wait()
            c = entry.runtime_data
            quality = c.quality
            save = AsyncMock(wraps=quality.store.async_save)
            delay_save = Mock(wraps=quality.store.async_delay_save)
            monkeypatch.setattr(quality.store, "async_save", save)
            monkeypatch.setattr(quality.store, "async_delay_save", delay_save)
            assert await c._switch_entity("switch.early_quality", True)

            if outcome == "late_stop_flush":
                stop_waiting, release_stop = asyncio.Event(), asyncio.Event()
                flush = c.async_flush_final_state

                async def pause_stop_flush():
                    stop_waiting.set()
                    await release_stop.wait()
                    await flush()

                monkeypatch.setattr(c, "async_flush_final_state", pause_stop_flush)
                hass.set_state(CoreState.stopping)
                hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
                try:
                    await stop_waiting.wait()
                    assert c.actuation_stopped()
                    release_read.set()
                    assert not await startup
                    hass.set_state(CoreState.not_running)
                finally:
                    release_stop.set()
                await hass.async_block_till_done()
                assert quality.snapshot()["windows"]["24"]["requests"] == 8
                save.assert_not_awaited()
                assert hass_storage[key] == original
                return

            hass.set_state(CoreState.stopping)
            hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
            await hass.async_block_till_done()
            assert c.actuation_stopped()
            assert not startup.done()
            save.assert_not_awaited()
            assert hass_storage[key] == original

            if outcome == "cancelled":
                startup.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await startup
            else:
                hass.set_state(
                    CoreState.not_running
                    if outcome == "closed"
                    else CoreState.final_write
                )
                release_read.set()
                assert not await startup

        assert quality.snapshot()["windows"]["24"]["requests"] == (
            1 if outcome in ("cancelled", "corrupt") else 8
        )
        assert quality.snapshot()["storage_error"] == (
            "ValueError" if outcome == "corrupt" else None
        )
        hass.set_state(CoreState.not_running)
        quality.observe("command_requested")
        delay_save.assert_not_called()
        if outcome == "restored":
            save.assert_awaited_once()
            assert hass_storage[key]["data"][minute]["requests"] == 8
        else:
            save.assert_not_awaited()
            assert hass_storage[key] == original
    finally:
        if not startup.done():
            startup.cancel()
            with pytest.raises(asyncio.CancelledError):
                await startup
        hass.set_state(CoreState.running)


@pytest.mark.parametrize("outcome", ["written", "write_error", "closed_at_lock"])
async def test_quality_shutdown_confirms_final_write(
    setup_quality, hass, hass_storage, monkeypatch, outcome
):
    c = await setup_quality()
    quality = c.quality
    key = store_key(c.entry)
    await quality.store.async_save(quality.history.dump())
    original = hass_storage[key]
    quality.observe("command_requested")
    store_write = Store._async_write_data.mock
    write = store_write.side_effect
    writes = []
    save_started = asyncio.Event()
    save = quality.store.async_save
    delay_save = Mock(wraps=quality.store.async_delay_save)

    async def record_write(store, data):
        if store.key == key:
            writes.append(hass.state)
            if outcome == "write_error":
                raise WriteError("quality test write failure")
        await write(store, data)

    async def record_save(snapshot):
        save_started.set()
        await save(snapshot)

    monkeypatch.setattr(store_write, "side_effect", record_write)
    monkeypatch.setattr(quality.store, "async_save", record_save)
    monkeypatch.setattr(quality.store, "async_delay_save", delay_save)
    hass.set_state(CoreState.stopping)
    try:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        async with asyncio.timeout(5):
            await hass.async_block_till_done()
            assert c.actuation_stopped()
            quality.observe("command_requested")
            delay_save.assert_not_called()
            assert not save_started.is_set()
            assert not writes
            assert hass_storage[key] == original

            hass.set_state(CoreState.final_write)
            if outcome == "closed_at_lock":
                async with quality.store._write_lock:
                    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
                    await save_started.wait()
                    hass.set_state(CoreState.not_running)
            else:
                hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
            await hass.async_block_till_done()

        assert writes == (
            [] if outcome == "closed_at_lock" else [CoreState.final_write]
        )
        assert quality.snapshot()["storage_error"] == (
            None if outcome == "written" else "OSError"
        )
        if outcome == "written":
            before = sum(row.get("requests", 0) for row in original["data"].values())
            after = sum(
                row.get("requests", 0) for row in hass_storage[key]["data"].values()
            )
            assert after == before + 2
        else:
            assert hass_storage[key] == original
    finally:
        hass.set_state(CoreState.running)


async def test_archive_failure_is_reported_without_discarding_operating_quality(
    setup_quality, hass, monkeypatch
):
    monkeypatch.setattr(
        archive_storage.ArchiveStorage,
        "async_load",
        AsyncMock(side_effect=OSError("archive unreadable")),
    )
    c = await setup_quality()
    snapshot = c.quality.snapshot()
    assert snapshot["archive"]["restore_status"] == "failed"
    assert snapshot["archive"]["last_error"] == "OSError"
    row = snapshot["windows"]["24"]
    assert row["archive_errors"] == 1
    assert row["restore_avg_ms"] is None
    assert row["validation_avg_ms"] is None
    assert row["attempts"] >= 1
    _, quality_id = state_ids(hass, c.entry)
    assert (
        hass.states.get(quality_id).attributes["archive"]["restore_status"] == "failed"
    )
    assert c.last_update_success


async def test_snapshot_ages_without_a_new_sample_and_reports_observer_errors(
    setup_quality, freezer
):
    c = await setup_quality()
    quality = c.quality
    quality.observe("released", 17)
    cached = quality.snapshot()
    assert cached["windows"]["168"]["released_events"] >= 17
    quality.observe("presence", {"state": "away"})
    assert quality.snapshot()["observation_error"] == "KeyError"
    freezer.tick(168 * 3600)
    aged = quality.snapshot()
    assert aged["windows"]["168"]["released_events"] == 0
    assert datetime.fromisoformat(aged["as_of"]) == AT + timedelta(hours=168)


@pytest.mark.parametrize("error", ["OSError", "unconfirmed"])
async def test_quality_store_write_failure_updates_a_cached_snapshot(
    setup_quality, monkeypatch, error
):
    c = await setup_quality()
    quality = c.quality
    assert quality.snapshot()["storage_error"] is None
    save = AsyncMock(
        side_effect=OSError("synthetic storage failure") if error == "OSError" else None
    )
    monkeypatch.setattr(quality.store, "async_save", save)
    if error == "unconfirmed":
        monkeypatch.setattr(quality.store, "async_load", AsyncMock(return_value={}))
    await quality.async_flush()
    save.assert_awaited_once()
    assert quality.snapshot()["storage_error"] == "OSError"
    assert c.data["valid"]


async def test_supply_summary_weights_only_published_validity_and_partial_estimate(
    setup_quality,
):
    c = await setup_quality()
    quality = OperatingQuality(c)
    points = [
        {"t": AT.isoformat()},
        {"t": (AT + timedelta(minutes=15)).isoformat(), "psu48_wh": 45},
    ]
    supply = {
        "measurements": {"dc": {"status": "valid"}},
        "feedback": {"psu48": {"status": "confirmed"}},
        "psu48_power_source": "estimate",
        "deficit_total_wh": 9,
    }
    quality.observe("fallback", {"coordinated_support": supply, "soc_forecast": points})
    assert quality.snapshot()["supply"] == {}
    quality.observe(
        "attempt",
        {"valid": True, "coordinated_support": supply, "soc_forecast": points},
        False,
    )
    lower = supply | {
        "measurements": {"dc": {"status": "unknown"}},
        "feedback": {"psu48": {"status": "pending"}},
        "deficit_total_wh": 3,
    }
    quality.observe(
        "fallback", {"coordinated_support": lower, "soc_forecast": points[:1]}
    )
    payload = quality.snapshot()
    row = payload["windows"]["24"]
    assert (row["measurement_pct"], row["confirmation_pct"]) == (50, 50)
    assert row["estimate_avg_w"] == 180
    assert row["deficit_avg_wh"] == 6
    assert payload["supply"]["psu48_power_source"] == "estimate"
    assert "estimated_power_w" not in payload["supply"]
    for malformed in ([points[0], points[0]], [points[0], {"t": points[1]["t"]}]):
        quality.observe(
            "fallback",
            {
                "coordinated_support": {"psu48_power_source": "estimate"},
                "soc_forecast": malformed,
            },
        )
        malformed_snapshot = quality.snapshot()
        assert malformed_snapshot["windows"]["24"] == row
        assert "estimated_power_w" not in malformed_snapshot["supply"]


async def test_supply_snapshot_rechecks_live_meter_age_without_replanning(
    setup_quality, hass, freezer
):
    pv = "sensor.quality_supply_pv"
    c = await setup_quality(extra_config={PV_ENTITY: pv})
    hass.states.async_set(pv, "600", {"unit_of_measurement": "W"})
    await c.async_refresh()
    before = c.quality.snapshot()
    initial = before["supply"]["measurements"]["pv"]
    assert initial["status"] == "valid"
    assert initial["power_w"] == 600
    former_plan = c._last_planner_recording

    freezer.tick(max(MAX_AGE + 1, 60))
    after = c.quality.snapshot()
    measurement = after["supply"]["measurements"]["pv"]
    assert (measurement["status"], measurement["reason"]) == ("stale", "stale_report")
    assert measurement["age_seconds"] > MAX_AGE
    assert c._last_planner_recording is former_plan
    assert after["windows"]["24"]["attempts"] == before["windows"]["24"]["attempts"]
    assert after["supply"].get("deficit_intervals") == before["supply"].get(
        "deficit_intervals"
    )


async def test_archive_validation_and_write_failure_have_separate_denominators(
    setup_quality, monkeypatch
):
    c = await setup_quality()
    quality = OperatingQuality(c)
    info = {
        "restore_status": "ready",
        "last_error": None,
        "restore_total_ms": 40,
        "restore_validate_ms": None,
    }
    monkeypatch.setattr(c.operation_recorder, "restore_diagnostics", lambda: info)
    quality.observe("archive")
    row = quality.snapshot()["windows"]["24"]
    assert row["restore_avg_ms"] == 40
    assert row["validation_avg_ms"] is None
    assert row["validations"] == 0

    info.update(restore_total_ms=100, restore_validate_ms=80)
    quality.observe("archive")
    quality.observe("archive_write_error")
    row = quality.snapshot()["windows"]["24"]
    assert row["restore_avg_ms"] == 70
    assert row["validation_avg_ms"] == 80
    assert row["validations"] == 1
    assert row["archive_errors"] == 0
    assert row["archive_write_errors"] == 1


async def test_real_post_commit_archive_error_is_counted_once(
    setup_quality, monkeypatch
):
    c = await setup_quality()
    recorder = c.operation_recorder
    before = c.quality.snapshot()["windows"]["24"]
    previous_generation = recorder.storage.generation
    cleanup = recorder.storage._collect_unreferenced

    def fail_after_commit():
        if recorder.storage.generation > previous_generation:
            raise OSError("test archive cleanup after a committed manifest")
        cleanup()

    recorder.event("quality_archive_fixture", {})
    with monkeypatch.context() as patch:
        patch.setattr(recorder.storage, "_collect_unreferenced", fail_after_commit)
        await recorder.async_flush()
    assert recorder.storage.generation > previous_generation
    intermediate = c.quality.snapshot()
    assert intermediate["archive"]["last_error"] == "OSError"
    row = intermediate["windows"]["24"]
    assert row["archive_write_errors"] == before["archive_write_errors"] + 1
    assert row["archive_errors"] == before["archive_errors"]

    await recorder.async_flush()
    latest = c.quality.snapshot()["windows"]["24"]
    assert latest["archive_write_errors"] == row["archive_write_errors"]


async def test_soc_diagnostic_uses_same_qualified_turn_as_forecast_sensor(
    setup_quality, freezer
):
    c = await setup_quality()
    at = AT.timestamp()
    turn, end = AT + timedelta(hours=1), AT + timedelta(hours=2)
    c.data = {
        **c.data,
        "soc_forecast": [
            {"t": AT.isoformat(), "soc": 50},
            {"t": end.isoformat(), "soc": 50},
        ],
        "soc_expectation": {
            "operating_forecast": True,
            "end_at": turn.isoformat(),
            "end_soc": 51,
        },
    }
    sensor = BatteryManagerSocForecastSensor(c)
    assert sensor.native_value == 51
    quality = OperatingQuality(c)
    quality.observe("attempt", c.data, False)
    freezer.move_to(turn)
    quality.comparison.sample(at + 3600, {"soc": (sensor.native_value, at + 3600)})
    row = quality.snapshot()["windows"]["24"]
    assert (row["soc_samples"], row["soc_bias_pp"], row["soc_mae_pp"]) == (1, 0, 0)


async def test_incomplete_attempt_does_not_create_an_observation(
    setup_quality, monkeypatch, caplog
):
    c = await setup_quality()
    quality = OperatingQuality(c)
    monkeypatch.setattr(c.plan_health, "duration_ms", None)
    for _ in range(2):
        quality.observe("attempt", c.data, False)
    snapshot = quality.snapshot()
    assert snapshot["observation_error"] == "ValueError"
    assert snapshot["windows"]["24"]["attempts"] == 0
    assert snapshot["windows"]["24"]["availability_pct"] is None
    assert caplog.text.count("Incomplete quality observation for attempt") == 1


async def test_learning_quality_reuses_completed_published_dst_pairs(
    setup_quality, freezer
):
    c = await setup_quality()
    learner = c.learner
    first = AT.replace(minute=0)
    second = first + timedelta(hours=2)
    future = first + timedelta(hours=12)
    day = first.date().isoformat()
    learner.data["daily_hours"][day] = {
        "ac": [None, None, 600, 300, *([None] * 9), 1000, *([None] * 10)]
    }
    learner.record_forecasts(
        [
            {
                "start": start.isoformat(),
                "daytype": "weekend",
                "ac": {"p50_w": watts},
                "dc": {"p50_w": 20},
            }
            for start, watts in ((first, 400), (second, 200), (future, 500))
        ],
        first - timedelta(minutes=30),
        None,
    )
    freezer.move_to(first + timedelta(hours=4))
    await c.async_refresh()

    summary = c.quality.snapshot()["learning"]["24"]
    assert summary["ac"] == {
        "samples": 2,
        "hours": 3,
        "coverage_pct": 12.5,
        "mae_w": 100,
        "bias_w": 33.33,
    }
    assert summary["dc"] == {
        "samples": 0,
        "hours": 0,
        "coverage_pct": 0,
        "mae_w": None,
        "bias_w": None,
    }
