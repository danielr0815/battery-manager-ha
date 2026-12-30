"""Tests for the Battery Manager coordinator wiring."""

import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager.const import (
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_SOC_ENTITY,
    DEBOUNCE_SECONDS,
    DOMAIN,
    PV_FORECAST_MODE_DAILY,
    STARTUP_SOC_GRACE_S,
)

ENTRY_DATA = {
    CONF_SOC_ENTITY: "sensor.test_soc",
    CONF_PV_FORECAST_TODAY: "sensor.pv_today",
    CONF_PV_FORECAST_TOMORROW: "sensor.pv_tomorrow",
    CONF_PV_FORECAST_DAY_AFTER: "sensor.pv_day_after",
}


def _set_input_states(hass):
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set("sensor.pv_today", "10.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})


async def _setup_entry(hass):
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    _set_input_states(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_forecast_curve_carries_support_flags(hass):
    """Phase 7: when the plan engages a grid-support PSU (last-resort protection
    at low SOC), the SOC forecast curve marks the affected points so the card
    can draw a support lane."""
    from custom_components.battery_manager.const import (
        CONF_SUPPORT_DC24_SWITCH,
        CONF_SUPPORT_DC48_SWITCH,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **ENTRY_DATA,
            CONF_SUPPORT_DC24_SWITCH: "switch.psu24",
            CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
        },
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    # Low SOC + no PV: the DC base load drains the battery below the buffer
    # floor, so the planner escalates grid support.
    hass.states.async_set(
        "sensor.test_soc", "6", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "0.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][entry.entry_id]
    curve = coordinator.data["soc_forecast"]
    assert any(p.get("dc24") or p.get("dc48") for p in curve)
    schedule = coordinator.data["switching_schedule"]
    assert schedule[0]["start"] == curve[0]["t"]
    assert schedule[-1]["end"] == curve[-1]["t"]
    assert all(
        a["end"] == b["start"] for a, b in zip(schedule, schedule[1:], strict=False)
    )
    assert any(b["dc24_on"] or b["dc48_on"] for b in schedule)
    from custom_components.battery_manager.sensor import BatteryManagerSocForecastSensor

    sensor = BatteryManagerSocForecastSensor(coordinator)
    assert sensor.extra_state_attributes["switching_schedule"] == schedule
    assert "switching_schedule" in sensor._unrecorded_attributes


async def test_setup_creates_coordinator_with_active_listeners(hass):
    """Entry setup must arm the entity-change listeners (regression: was never set)."""
    entry = await _setup_entry(hass)

    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator._listeners_setup is True
    assert coordinator._unsub_state_listener is not None
    assert coordinator.last_update_success


async def test_entity_change_schedules_debounced_update(hass):
    """A changed PV forecast still schedules a debounced economic refresh."""
    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    assert coordinator._debounce_task is None
    hass.states.async_set("sensor.pv_today", "11.0", {"unit_of_measurement": "kWh"})
    await hass.async_block_till_done(wait_background_tasks=False)

    assert coordinator._debounce_task is not None
    coordinator._debounce_task.cancel()


async def test_debounced_update_uses_production_delay() -> None:
    """The speed fixture must not erase the production debounce contract."""
    refresh = AsyncMock()
    coordinator = SimpleNamespace(async_request_refresh=refresh)
    with (
        patch(
            "custom_components.battery_manager.coordinator.DEBOUNCE_SECONDS",
            DEBOUNCE_SECONDS,
        ),
        patch(
            "custom_components.battery_manager.coordinator.asyncio.sleep",
            new_callable=AsyncMock,
        ) as sleep,
    ):
        from custom_components.battery_manager.coordinator import (
            BatteryManagerCoordinator,
        )

        await BatteryManagerCoordinator._debounced_update(coordinator)

    sleep.assert_awaited_once_with(DEBOUNCE_SECONDS)
    refresh.assert_awaited_once_with()


async def test_unload_releases_listeners(hass):
    """Unloading the entry must unsubscribe listeners and clear state."""
    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    assert coordinator._listeners_setup is False
    assert coordinator._unsub_state_listener is None


async def test_default_config_builds_support_params_with_40_percent_gate(hass):
    """Device topology stays neutral, while the physical PSU gate defaults 40 %."""
    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    sp = coordinator.build_system_config().support
    assert sp.dc24_share == 1.0
    assert sp.dcdc_eta == 1.0 and sp.psu24_eta == 1.0 and sp.psu48_eta == 1.0
    assert sp.dcdc_max_power_w is None
    assert sp.psu24_max_power_w is None
    assert sp.psu48_max_power_w is None
    assert sp.gate_soc_percent == 40.0


async def test_device_params_map_current_to_power_cap(hass):
    """V_out x I_max becomes the rail-side power cap; 0 A stays uncapped."""
    from custom_components.battery_manager.const import (
        CONF_DC24_SHARE_PERCENT,
        CONF_DCDC_MAX_CURRENT_A,
        CONF_DCDC_OUTPUT_VOLTAGE_V,
        CONF_PSU24_EFFICIENCY,
        CONF_PSU24_MAX_CURRENT_A,
        CONF_PSU24_OUTPUT_VOLTAGE_V,
        CONF_PSU48_MAX_CURRENT_A,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        options={
            CONF_DC24_SHARE_PERCENT: 70.0,
            CONF_DCDC_OUTPUT_VOLTAGE_V: 24.3,
            CONF_DCDC_MAX_CURRENT_A: 20.0,
            CONF_PSU24_OUTPUT_VOLTAGE_V: 24.05,
            CONF_PSU24_MAX_CURRENT_A: 25.0,
            CONF_PSU24_EFFICIENCY: 0.89,
            CONF_PSU48_MAX_CURRENT_A: 0.0,  # uncapped
        },
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    _set_input_states(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    sp = hass.data[DOMAIN][entry.entry_id].build_system_config().support
    assert sp.dc24_share == 0.7
    assert abs(sp.dcdc_max_power_w - 24.3 * 20.0) < 1e-6
    assert abs(sp.psu24_max_power_w - 24.05 * 25.0) < 1e-6
    assert sp.psu24_eta == 0.89
    assert sp.psu48_max_power_w is None  # 0 A -> uncapped


async def test_options_flow_renders_with_device_params(hass):
    """The options form must build (regression guard) and expose the new
    device-parameter fields — now inside the collapsible 'dc_devices'
    section."""
    from custom_components.battery_manager.const import CONF_DC24_SHARE_PERCENT

    entry = await _setup_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == "form"
    schema = result["data_schema"].schema
    section_marker = next((k for k in schema if str(k) == "dc_devices"), None)
    assert section_marker is not None  # grouped into a section
    inner = schema[section_marker].schema.schema
    assert CONF_DC24_SHARE_PERCENT in {str(k) for k in inner}


async def test_gate_soc_maps_and_full_open(hass):
    """gate_soc < 100 maps through; >= 100 means no gate (None)."""
    from custom_components.battery_manager.const import (
        CONF_GATE_SOC_PERCENT,
        CONF_SUPPORT_DC48_SWITCH,
    )

    for entered, expected in ((40.0, 40.0), (100.0, None)):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data=ENTRY_DATA,
            options={
                CONF_GATE_SOC_PERCENT: entered,
                CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
            },
            title="Battery Manager",
            version=2,
            minor_version=5,
        )
        entry.add_to_hass(hass)
        _set_input_states(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        sp = hass.data[DOMAIN][entry.entry_id].build_system_config().support
        assert sp.gate_soc_percent == expected
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.config_entries.async_remove(entry.entry_id)
        await hass.async_block_till_done()


async def test_gate_calibration_brackets_the_crossing(hass):
    """The calibration tracks the highest SOC still below the PSU output
    voltage and the lowest SOC already above it."""
    from custom_components.battery_manager.const import (
        CONF_BATTERY_VOLTAGE_ENTITY,
        CONF_SUPPORT_DC48_SWITCH,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        options={
            CONF_BATTERY_VOLTAGE_ENTITY: "sensor.batt_v",
            CONF_SUPPORT_DC48_SWITCH: "switch.psu48",  # support configured
        },
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    _set_input_states(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    config = coordinator.build_system_config()  # psu48 output 49.56 V default

    # Below the threshold at SOC 40 and 55 -> below_max_soc = 55.
    hass.states.async_set("sensor.batt_v", "49.2")
    coordinator._update_gate_calibration(config, 40.0)
    coordinator._update_gate_calibration(config, 55.0)
    # Above the threshold at SOC 80 and 70 -> above_min_soc = 70.
    hass.states.async_set("sensor.batt_v", "49.9")
    coordinator._update_gate_calibration(config, 80.0)
    coordinator._update_gate_calibration(config, 70.0)

    diag = coordinator._gate_calibration_diag(config)
    assert diag["delivering_below_soc_max"] == 55.0
    assert diag["gated_above_soc_min"] == 70.0
    assert diag["suggested_gate_soc"] == 62.5

    # Implausible reading is ignored.
    hass.states.async_set("sensor.batt_v", "5.0")
    coordinator._update_gate_calibration(config, 10.0)
    assert coordinator._gate_cal["below_max_soc"] == 55.0


# ---------------------------------------------------------------------------
# F-SUBHOUR Feature-2 hardening: appliance detection (H1 persist, H2 hysteresis)
# ---------------------------------------------------------------------------


async def test_appliance_started_survives_restart(hass):
    """H1: the appliance run start is persisted so a restart mid-run keeps the
    real elapsed instead of re-latching at now and re-injecting full energy."""
    from datetime import timedelta

    import homeassistant.util.dt as dt_util

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    started = dt_util.utcnow() - timedelta(minutes=40)
    coordinator._appliance_started["dw"] = started
    await coordinator.async_flush_persistent_state()
    coordinator._appliance_started.clear()
    await coordinator.async_load_persistent_state()
    assert coordinator._appliance_started.get("dw") == started


async def test_appliance_detection_hysteresis(hass):
    """H2: a run stays latched until power drops below the OFF threshold; a brief
    dip above it does not reset the run; a sensor dropout holds the last state."""
    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_OFF_THRESHOLD_W,
        CONF_APPLIANCE_POWER_THRESHOLD_W,
    )

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    dw = "sensor.dishwasher_power"
    data = {
        CONF_APPLIANCE_DETECTION_ENTITY: dw,
        CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
        CONF_APPLIANCE_OFF_THRESHOLD_W: 5.0,
    }
    hass.states.async_set(dw, "50")
    assert coordinator._appliance_is_running(data, latched=False) is True  # start >= 20
    hass.states.async_set(dw, "10")  # dip: below on (20), above off (5)
    assert (
        coordinator._appliance_is_running(data, latched=False) is False
    )  # would not start
    assert (
        coordinator._appliance_is_running(data, latched=True) is True
    )  # stays latched
    hass.states.async_set(dw, "3")  # below off threshold
    assert coordinator._appliance_is_running(data, latched=True) is False  # run ends
    hass.states.async_set(dw, "unavailable")  # sensor dropout
    assert coordinator._appliance_is_running(data, latched=True) is True  # holds last
    assert coordinator._appliance_is_running(data, latched=False) is False

    # Back-compat: no off threshold configured -> off == on threshold (no hysteresis).
    data_no_hys = {
        CONF_APPLIANCE_DETECTION_ENTITY: dw,
        CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
    }
    hass.states.async_set(dw, "10")
    assert coordinator._appliance_is_running(data_no_hys, latched=True) is False


# ---------------------------------------------------------------------------
# F-PREDRAIN F1 (WP1): hourly PV forecast attribute reading
# ---------------------------------------------------------------------------


async def test_coordinator_reads_wh_period_hourly_forecast(hass):
    """The coordinator reads each PV entity's hourly `wh_period` attribute, parses
    naive keys as local and aware/UTC keys with conversion, sums sub-hour buckets,
    skips malformed entries, and labels the per-day PV source."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    await hass.config.async_set_time_zone("Europe/Berlin")

    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc",
        "55",
        {"unit_of_measurement": "%", "device_class": "battery"},
    )
    # Open-Meteo shape: naive-local hourly keys, plus a malformed key and a
    # malformed value that must both be skipped.
    hass.states.async_set(
        "sensor.pv_today",
        "10.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {
                "2026-07-10 10:00:00": 1000.0,
                "2026-07-10 11:00:00": 1500.0,
                "not a datetime": 42.0,
                "2026-07-10 12:00:00": "bad-value",
            },
        },
    )
    # Balcony-forecast shape: aware UTC 15-min buckets. UTC 08:00 = local 10:00
    # (CEST, +2 h); the four quarter-hours must sum into that one local hour.
    hass.states.async_set(
        "sensor.pv_tomorrow",
        "12.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {
                "2026-07-11T08:00:00+00:00": 100.0,
                "2026-07-11T08:15:00+00:00": 150.0,
                "2026-07-11T08:30:00+00:00": 200.0,
                "2026-07-11T08:45:00+00:00": 50.0,
            },
        },
    )
    # No wh_period -> this day stays two-window.
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.last_update_success  # the map is plumbed into build_slots

    pv_map, _p10, _p90 = coordinator._get_pv_hourly(dt_util.now())
    assert pv_map is not None
    # Naive-local keys parsed as local.
    assert (
        pv_map[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1000.0
    )
    assert (
        pv_map[datetime(2026, 7, 10, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1500.0
    )
    # Malformed key and malformed value are both skipped.
    assert datetime(2026, 7, 10, 12, 0) not in pv_map
    # Aware UTC keys converted to local (+2 h); the 15-min buckets are summed.
    assert (
        pv_map[datetime(2026, 7, 11, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 500.0
    )
    # All keys retain an explicit offset, including repeated fall-back hours.
    assert all(key.tzinfo is not None for key in pv_map)

    # Per-day source labelling for a horizon anchored on the fixture day.
    fixture_now = datetime(2026, 7, 10, 9, 0, tzinfo=dt_util.get_default_time_zone())
    sources = coordinator._pv_day_sources(fixture_now, [10, 12, 8], pv_map)
    assert sources == {
        "2026-07-10": "hourly",
        "2026-07-11": "hourly",
        "2026-07-12": "two_window",
    }


async def test_pv_hourly_per_entity_cache_survives_one_unavailable(hass):
    """FIX-4: a cycle where ONE forecast entity goes unavailable must not clobber
    the merged map with a partial read — each entity keeps its own last-good
    buckets. After a full read, today's entity going unavailable still yields
    today's buckets from the per-entity cache, alongside the still-fresh ones."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set(
        "sensor.pv_today",
        "10.0",
        {"unit_of_measurement": "kWh", "wh_period": {"2026-07-10 10:00:00": 1000.0}},
    )
    hass.states.async_set(
        "sensor.pv_tomorrow",
        "12.0",
        {"unit_of_measurement": "kWh", "wh_period": {"2026-07-11 11:00:00": 700.0}},
    )
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    now = dt_util.now()

    full, _p10, _p90 = coordinator._get_pv_hourly(now)
    assert (
        full[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1000.0
    )
    assert full[datetime(2026, 7, 11, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 700.0

    # Today's entity drops out: the partial read must NOT overwrite the cached
    # full map — today's buckets survive from the per-entity cache.
    hass.states.async_set("sensor.pv_today", "unavailable")
    merged, _p10, _p90 = coordinator._get_pv_hourly(now)
    assert (
        merged[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1000.0
    )  # cached, not lost
    assert (
        merged[datetime(2026, 7, 11, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 700.0
    )  # still fresh


async def test_wh_period_skips_nonfinite_and_clamps_negative(hass):
    """FIX-9: NaN/±inf buckets are skipped and negative buckets clamped to 0, so a
    bad forecast attribute yields a finite, non-negative hourly map."""
    import math
    from datetime import datetime

    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set(
        "sensor.pv_today",
        "10.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {
                "2026-07-10 10:00:00": float("nan"),
                "2026-07-10 11:00:00": float("inf"),
                "2026-07-10 12:00:00": -500.0,
                "2026-07-10 13:00:00": 800.0,
            },
        },
    )
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    m, _, _ = coordinator._get_pv_hourly(dt_util.now())
    assert all(math.isfinite(v) and v >= 0.0 for v in m.values())  # finite, non-neg
    assert (
        m[datetime(2026, 7, 10, 12, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 0.0
    )  # -500 clamped to 0
    assert (
        m[datetime(2026, 7, 10, 13, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 800.0
    )  # good value kept
    assert (
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE) not in m
    )  # NaN skipped
    assert (
        datetime(2026, 7, 10, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE) not in m
    )  # inf skipped


# ---------------------------------------------------------------------------
# AC-side η scaling of the hourly curve (2026-08-07 live audit): a source may
# publish wh_period as a DC model curve while the entity state is the AC day
# energy — the AC-side simulation then over-plans PV by the inverter loss.
# ---------------------------------------------------------------------------


async def test_pv_hourly_scales_dc_curve_toward_ac_state(hass, freezer):
    """η scaling: the source publishes wh_period as a DC model curve while the
    entity state is the AC day energy (balcony_solar_forecast shape). The
    buckets are scaled by η = state(Wh)/Σ(curve) — median AND bands get the
    SAME factor, they describe the same physical day."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util
    import pytest

    freezer.move_to(datetime(2026, 7, 10, 6, tzinfo=UTC))
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    # Live-verified shape: state 5.649 kWh (AC) vs Σ buckets 6129 Wh (DC, ==
    # the source's own ..._today_dc sibling) -> η = 5649/6129 ≈ 0.9215.
    hass.states.async_set(
        "sensor.pv_today",
        "5.649",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {
                "2026-07-10 10:00:00": 3000.0,
                "2026-07-10 11:00:00": 3129.0,
            },
            "wh_period_p10": {"2026-07-10 10:00:00": 2000.0},
            "wh_period_p90": {"2026-07-10 10:00:00": 4000.0},
        },
    )
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    eta = 5649.0 / 6129.0
    median, p10, p90 = coordinator._get_pv_hourly(dt_util.now())
    assert median[
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    ] == pytest.approx(3000.0 * eta)
    assert median[
        datetime(2026, 7, 10, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    ] == pytest.approx(3129.0 * eta)
    assert p10[
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    ] == pytest.approx(2000.0 * eta)
    assert p90[
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)
    ] == pytest.approx(4000.0 * eta)


async def test_pv_hourly_consistent_source_stays_unscaled(hass):
    """A source whose state equals its own curve sum is already consistent
    with the AC simulation: η = 1 exactly and the buckets pass through
    untouched."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set(
        "sensor.pv_today",
        "2500",
        {
            "unit_of_measurement": "Wh",
            "wh_period": {
                "2026-07-10 10:00:00": 1000.0,
                "2026-07-10 11:00:00": 1500.0,
            },
        },
    )
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    median, _p10, _p90 = coordinator._get_pv_hourly(dt_util.now())
    assert (
        median[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1000.0
    )
    assert (
        median[datetime(2026, 7, 10, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1500.0
    )


async def test_pv_hourly_underivable_eta_stays_unscaled(hass, freezer):
    """No derivable η — unparsable, non-positive or unit-less state — means
    the curve is taken as read (η = 1): guessing a factor (e.g. blindly
    assuming kWh) could halve a perfectly good curve."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    freezer.move_to(datetime(2026, 7, 10, 6, tzinfo=UTC))
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set(
        "sensor.pv_today",
        "n/a",  # not a number -> η underivable
        {"unit_of_measurement": "kWh", "wh_period": {"2026-07-10 10:00:00": 1000.0}},
    )
    hass.states.async_set(
        "sensor.pv_tomorrow",
        "0",  # non-positive -> η underivable
        {"unit_of_measurement": "kWh", "wh_period": {"2026-07-11 11:00:00": 700.0}},
    )
    hass.states.async_set(
        "sensor.pv_day_after",
        "8.0",  # no unit_of_measurement -> η underivable (no kWh fallback)
        {"wh_period": {"2026-07-12 12:00:00": 500.0}},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    median, _p10, _p90 = coordinator._get_pv_hourly(dt_util.now())
    assert (
        median[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1000.0
    )
    assert (
        median[datetime(2026, 7, 11, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 700.0
    )
    assert (
        median[datetime(2026, 7, 12, 12, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 500.0
    )


async def test_pv_hourly_prefers_explicit_ac_curve(hass, freezer):
    """An entity exposing wh_period_ac (+ the p10/p90 variants) is trusted
    verbatim: those buckets are labelled already-AC, so the DC wh_period is
    ignored and no η scaling is applied on top. A garbage AC attribute falls
    back to the plain one (with normal η derivation)."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    freezer.move_to(datetime(2026, 7, 10, 6, tzinfo=UTC))
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set(
        "sensor.pv_today",
        "5.649",
        {
            "unit_of_measurement": "kWh",
            # DC family — must be IGNORED in favour of the explicit AC curves.
            "wh_period": {"2026-07-10 10:00:00": 3000.0},
            "wh_period_p10": {"2026-07-10 10:00:00": 2500.0},
            "wh_period_ac": {
                "2026-07-10 10:00:00": 2000.0,
                "2026-07-10 11:00:00": 2100.0,
            },
            "wh_period_ac_p10": {"2026-07-10 10:00:00": 1500.0},
            "wh_period_ac_p90": {"2026-07-10 10:00:00": 2600.0},
        },
    )
    # Garbage AC attribute -> plain wh_period with normal η derivation
    # (800 Wh state / 1000 Wh curve = 0.8).
    hass.states.async_set(
        "sensor.pv_tomorrow",
        "0.8",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {"2026-07-11 11:00:00": 1000.0},
            "wh_period_ac": "garbage, not a dict",
        },
    )
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    median, p10, p90 = coordinator._get_pv_hourly(dt_util.now())
    # The explicit AC buckets pass through VERBATIM (no η on top).
    assert (
        median[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 2000.0
    )
    assert (
        median[datetime(2026, 7, 10, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 2100.0
    )
    assert p10 == {
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE): 1500.0
    }
    assert p90 == {
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE): 2600.0
    }
    # Fallback path: garbage AC attr -> DC buckets with derived η = 0.8.
    assert (
        median[datetime(2026, 7, 11, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 800.0
    )


async def test_pv_hourly_eta_is_clamped(hass, freezer):
    """η is clamped to [0.5, 1.0]: a state ABOVE the curve sum is no
    efficiency effect (e.g. the attribute covers only part of the day) -> η=1,
    untouched; a ratio below 0.5 is no plausible inverter efficiency -> the
    curve is halved at most, not shredded."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    freezer.move_to(datetime(2026, 7, 10, 6, tzinfo=UTC))
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    # State 10 kWh (10000 Wh) vs Σ 2500 Wh -> raw η = 4.0 -> clamped to 1.0.
    hass.states.async_set(
        "sensor.pv_today",
        "10.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {
                "2026-07-10 10:00:00": 1000.0,
                "2026-07-10 11:00:00": 1500.0,
            },
        },
    )
    # State 1 kWh (1000 Wh) vs Σ 4000 Wh -> raw η = 0.25 -> clamped to 0.5.
    hass.states.async_set(
        "sensor.pv_tomorrow",
        "1.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {"2026-07-11 11:00:00": 4000.0},
        },
    )
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    median, _p10, _p90 = coordinator._get_pv_hourly(dt_util.now())
    assert (
        median[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1000.0
    )  # η > 1: untouched
    assert (
        median[datetime(2026, 7, 10, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1500.0
    )
    assert (
        median[datetime(2026, 7, 11, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 2000.0
    )  # η clamped to 0.5


async def test_pv_hourly_cache_replay_does_not_rescale(hass, freezer):
    """The FIX-4 per-entity cache stores the ALREADY scaled maps: when the
    entity drops out, the replayed buckets are identical to the fresh read —
    a second η application would shrink them again (η²)."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    freezer.move_to(datetime(2026, 7, 10, 6, tzinfo=UTC))
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set(
        "sensor.pv_today",
        "5.649",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {
                "2026-07-10 10:00:00": 3000.0,
                "2026-07-10 11:00:00": 3129.0,
            },
        },
    )
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    now = dt_util.now()

    fresh, _p10, _p90 = coordinator._get_pv_hourly(now)
    assert (
        fresh[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] != 3000.0
    )  # scaled once ...

    hass.states.async_set("sensor.pv_today", "unavailable")
    replayed, _p10, _p90 = coordinator._get_pv_hourly(now)
    # ... and the replay serves exactly those scaled values (no η²).
    assert replayed == fresh


async def test_hourly_mode_warns_once_when_no_wh_period(hass, caplog):
    """FIX-10: explicit "hourly" mode logs exactly ONE warning (state-change
    guarded, not per cycle) when no wh_period data is available; it re-arms only
    after data returns."""
    import logging

    import homeassistant.util.dt as dt_util

    from custom_components.battery_manager.const import PV_FORECAST_MODE_HOURLY

    entry = await _setup_entry(hass)  # entities carry no wh_period
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._pv_forecast_mode = PV_FORECAST_MODE_HOURLY
    coordinator._pv_hourly_empty_warned = False
    now = dt_util.now()

    def _warned():
        return [
            r
            for r in caplog.records
            if "hourly PV mode active but no wh_period" in r.getMessage()
        ]

    with caplog.at_level(logging.WARNING):
        assert coordinator._get_pv_hourly(now) == (None, None, None)
        # second cycle: no repeat
        assert coordinator._get_pv_hourly(now) == (None, None, None)
    assert len(_warned()) == 1  # state-change guarded: emitted exactly once


async def test_night_predrain_logs_only_on_change(hass, caplog):
    """FIX-11 + 2026-08 audit damping: the F-PREDRAIN-BLOCK line is emitted
    only on a MATERIAL change of the booking (here: block start moved one
    slot = 1 h, past the 30-min threshold), not every 5-min cycle — and a
    material change inside the per-block rate window surfaces once the
    window has passed."""
    import logging
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import (
        HourSlot,
        LoadPlan,
        SurplusLoad,
        SystemConfig,
    )

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    load = SurplusLoad(load_id="deh", name="Entfeuchter", nominal_power_w=400.0)
    config = SystemConfig(loads=(load,))
    slots = tuple(
        HourSlot(
            index=i,
            start=datetime(2026, 7, 10, 3 + i, 0),
            duration=1.0,
            hour_of_day=3 + i,
            pv_wh=0.0,
            ac_wh=0.0,
            dc_wh=0.0,
        )
        for i in range(3)
    )
    inputs = SimpleNamespace(slots=slots)

    def result(start):
        return SimpleNamespace(
            load_plans=(
                LoadPlan(
                    load_id="deh",
                    schedule=(True,) * 3,
                    planned_energy_wh=400.0,
                    allocations=((start, 1, 3, 400.0),),
                    run_hours=(1.0,) * 3,
                ),
            ),
            pv_window_ends={},
            import_trade_used_wh=10.0,
        )

    def _count():
        return sum(1 for r in caplog.records if "pre-drain booked" in r.getMessage())

    with caplog.at_level(logging.INFO):
        coordinator._log_night_predrain(result(0), inputs, config)
        assert _count() == 1
        coordinator._log_night_predrain(result(0), inputs, config)  # identical set
        assert _count() == 1  # not repeated
        # Changed slot (1 h shift >= the 30-min materiality threshold): logs
        # once the per-block rate-limit window (1 h) has passed.
        later = dt_util.utcnow() + timedelta(minutes=61)
        with patch.object(dt_util, "utcnow", return_value=later):
            coordinator._log_night_predrain(result(1), inputs, config)
        assert _count() == 2


async def test_appliance_stale_start_reanchors_after_restart(hass):
    """H1 restart edge: a persisted start whose run already fully elapsed (run
    finished during downtime while a NEW run is active) is re-anchored to now on
    the first post-restart evaluation, so the active run is not omitted at 0."""
    from datetime import timedelta

    import homeassistant.util.dt as dt_util
    from homeassistant.config_entries import ConfigSubentryData

    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_POWER_THRESHOLD_W,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    _set_input_states(hass)
    hass.states.async_set("sensor.dw_power", "500")  # appliance running
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.dw_power",
                    CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
                    CONF_APPLIANCE_RUN_ENERGY_WH: 1000.0,
                    CONF_APPLIANCE_RUN_DURATION_H: 2.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    sub_id = next(iter(entry.subentries))
    now = dt_util.utcnow()
    # Restored start 3 h ago (run 2 h finished during downtime); a new run is on.
    coordinator._appliance_started[sub_id] = now - timedelta(hours=3)
    coordinator._appliance_started_restored.add(sub_id)
    runs = coordinator._get_appliance_runs(now)
    assert len(runs) == 1  # NOT omitted at 0 remaining
    assert runs[0].remaining_hours > 1.9  # re-anchored -> ~full 2 h run
    assert coordinator._appliance_started[sub_id] == now


async def test_appliance_long_dropout_is_treated_as_off(hass):
    """Operator rule (incident 2026-08-08): a switched-off appliance takes its
    integration offline, so the detection entity goes unavailable for hours.
    Short dropouts (< 30 min) keep the latched run (soak-phase gaps), a longer
    one means OFF: the latch is dropped, no run is planned, and a fresh run is
    detected cleanly once the entity returns."""
    from datetime import timedelta

    import homeassistant.util.dt as dt_util
    from homeassistant.config_entries import ConfigSubentryData

    from custom_components.battery_manager.const import (
        APPLIANCE_DETECTION_MAX_DROPOUT_MIN,
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_POWER_THRESHOLD_W,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    _set_input_states(hass)
    hass.states.async_set("sensor.dw_power", "500")  # appliance running
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.dw_power",
                    CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
                    CONF_APPLIANCE_RUN_ENERGY_WH: 1000.0,
                    CONF_APPLIANCE_RUN_DURATION_H: 2.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    sub_id = next(iter(entry.subentries))
    now = dt_util.utcnow()
    assert len(coordinator._get_appliance_runs(now)) == 1  # latched, run booked

    # Dropout begins; below the limit the latch (and the planned run) is held.
    hass.states.async_set("sensor.dw_power", "unavailable")
    t_drop = now + timedelta(minutes=5)
    assert len(coordinator._get_appliance_runs(t_drop)) == 1
    short = t_drop + timedelta(minutes=APPLIANCE_DETECTION_MAX_DROPOUT_MIN - 5)
    assert len(coordinator._get_appliance_runs(short)) == 1

    # Past the limit the device is assumed off: latch dropped, no run planned.
    long = t_drop + timedelta(minutes=APPLIANCE_DETECTION_MAX_DROPOUT_MIN + 1)
    assert coordinator._get_appliance_runs(long) == ()
    assert sub_id not in coordinator._appliance_started
    # A continuing dropout stays off (no stale 30-min re-arming).
    assert coordinator._get_appliance_runs(long + timedelta(hours=5)) == ()

    # The entity returns running -> a FRESH run is anchored at the return time.
    hass.states.async_set("sensor.dw_power", "500")
    t_back = long + timedelta(hours=6)
    runs = coordinator._get_appliance_runs(t_back)
    assert len(runs) == 1
    assert coordinator._appliance_started[sub_id] == t_back
    assert sub_id not in coordinator._appliance_dropout_since


async def test_appliance_dropout_without_latch_stays_off(hass):
    """A dropout while NO run is latched stays off indefinitely (nothing to
    hold, nothing to pop) — the 30-min rule only ever releases a latch."""
    from datetime import timedelta

    import homeassistant.util.dt as dt_util
    from homeassistant.config_entries import ConfigSubentryData

    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_POWER_THRESHOLD_W,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    _set_input_states(hass)
    hass.states.async_set("sensor.dw_power", "unavailable")  # off from the start
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.dw_power",
                    CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
                    CONF_APPLIANCE_RUN_ENERGY_WH: 1000.0,
                    CONF_APPLIANCE_RUN_DURATION_H: 2.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    now = dt_util.utcnow()
    assert coordinator._get_appliance_runs(now) == ()
    assert coordinator._get_appliance_runs(now + timedelta(hours=2)) == ()


async def test_appliance_run_is_published_for_the_card(hass, freezer):
    """Card lane (operator request 2026-08-08): a detected run lands in
    data["appliance_plans"] with the subentry title and one block
    now -> run end carrying the remaining energy."""
    from datetime import timedelta

    import homeassistant.util.dt as dt_util
    from homeassistant.config_entries import ConfigSubentryData

    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_POWER_THRESHOLD_W,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    freezer.move_to(dt_util.utcnow())
    _set_input_states(hass)
    hass.states.async_set("sensor.dw_power", "500")  # appliance running
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.dw_power",
                    CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
                    CONF_APPLIANCE_RUN_ENERGY_WH: 1000.0,
                    CONF_APPLIANCE_RUN_DURATION_H: 2.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]

    plans = coordinator.data["appliance_plans"]
    assert len(plans) == 1
    plan = plans[0]
    assert plan["name"] == "Dishwasher"
    assert plan["active"] is True
    assert len(plan["schedule"]) == 1
    block = plan["schedule"][0]
    assert block["wh"] == 1000.0  # full run energy remaining
    start = dt_util.parse_datetime(block["start"])
    end = dt_util.parse_datetime(block["end"])
    assert end - start == timedelta(hours=2.0)

    # A finished appliance publishes no lane.
    hass.states.async_set("sensor.dw_power", "0")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.data["appliance_plans"] == []


async def test_appliance_cycle_phase_states_count_as_running(hass):
    """Live incident 2026-08-08: a frontlader/gorenje washer reports its run as
    running -> rinsing -> spinning. Only "running" matched
    APPLIANCE_RUNNING_STATES, so the run (and the card lane) vanished
    mid-cycle although the machine was still working."""
    import homeassistant.util.dt as dt_util
    from homeassistant.config_entries import ConfigSubentryData

    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    _set_input_states(hass)
    hass.states.async_set("sensor.wm_status", "running")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.wm_status",
                    CONF_APPLIANCE_RUN_ENERGY_WH: 1000.0,
                    CONF_APPLIANCE_RUN_DURATION_H: 2.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    now = dt_util.utcnow()
    assert len(coordinator._get_appliance_runs(now)) == 1
    for phase in ("rinsing", "spinning", "drying"):
        hass.states.async_set("sensor.wm_status", phase)
        runs = coordinator._get_appliance_runs(now)
        assert len(runs) == 1, phase
    hass.states.async_set("sensor.wm_status", "off")
    assert coordinator._get_appliance_runs(now) == ()


# ---------------------------------------------------------------------------
# F-LOAD-PRIORITY R3/R7: SystemConfig.loads is built in effective priority
# order (stored per-load priority; legacy fallback: insertion position).
# ---------------------------------------------------------------------------


async def _setup_entry_with_load_data(hass, loads):
    """An entry with load subentries built from (title, data) pairs."""
    from homeassistant.config_entries import ConfigSubentryData

    from custom_components.battery_manager.const import SUBENTRY_TYPE_LOAD

    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data=data,
                subentry_type=SUBENTRY_TYPE_LOAD,
                title=title,
                unique_id=None,
            )
            for title, data in loads
        ],
    )
    entry.add_to_hass(hass)
    _set_input_states(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    title_by_id = {sid: sub.title for sid, sub in entry.subentries.items()}
    return coordinator, title_by_id


def _load_titles(coordinator, title_by_id):
    config = coordinator.build_system_config()
    return [title_by_id[load.load_id] for load in config.loads]


async def test_long_power_outage_is_estimated_in_plan_without_load_authority(
    hass, freezer
):
    from custom_components.battery_manager.const import (
        CONF_LOAD_CONTROL_SWITCH,
        CONF_LOAD_POWER_ENTITY,
        CONF_LOAD_POWER_W,
    )

    start = datetime(2026, 12, 30, 11, tzinfo=UTC)
    freezer.move_to(start)
    entity = "sensor.dryer_power"
    outlet = "switch.dryer"
    attributes = {"unit_of_measurement": "W", "device_class": "power"}
    hass.states.async_set(entity, "unavailable", attributes)
    hass.states.async_set(outlet, "off")
    coordinator, titles = await _setup_entry_with_load_data(
        hass,
        [
            (
                "Dryer",
                {
                    CONF_LOAD_POWER_ENTITY: entity,
                    CONF_LOAD_POWER_W: 300.0,
                    CONF_LOAD_CONTROL_SWITCH: outlet,
                },
            )
        ],
    )
    load_id = next(iter(titles))
    load = coordinator.build_system_config().loads[0]
    earlier = coordinator._get_load_states(start + timedelta(seconds=179))[0]
    assert earlier.planning_power_w(load) == 300

    ready = start + timedelta(minutes=3)
    freezer.move_to(ready)
    state = coordinator._get_load_states(ready)[0]
    assert state.planning_power_w(load) == 0
    assert state.measured_power_w is None
    assert not state.available
    assert not state.feedin_ready
    assert coordinator._read_power_w(entity) is None
    await coordinator.async_refresh()
    view = coordinator.data["load_plans"][load_id]
    assert view["planning_power_source"] == "sensor_absence"
    assert view["planning_power_w"] == 0
    assert not view["schedule"]

    hass.states.async_set(outlet, "on")
    coordinator._last_load_switch[load_id] = ready
    running = coordinator._get_load_states(ready)[0]
    assert running.on and running.available
    assert running.minimum_run_until is not None
    assert running.planning_power_w(load) == 300

    hass.states.async_set(entity, "0", attributes)
    state = coordinator._get_load_states(ready)[0]
    assert state.available
    assert not state.power_unavailable_estimate
    assert state.planning_power_w(load) == 300


async def test_load_order_legacy_is_insertion_order(hass):
    """R3 regression anchor: with NO stored priorities anywhere the loads sort
    exactly like the raw insertion (creation) order — the pre-v0.8.2 behaviour."""
    from custom_components.battery_manager.const import CONF_LOAD_POWER_W

    coordinator, titles = await _setup_entry_with_load_data(
        hass,
        [(t, {CONF_LOAD_POWER_W: 300.0}) for t in ("A", "B", "C")],
    )
    assert _load_titles(coordinator, titles) == ["A", "B", "C"]


async def test_load_order_explicit_priorities_reorder(hass):
    """Planner effect smoke test: two loads with inverted stored priorities
    produce config.loads in inverted order (1 = highest priority first)."""
    from custom_components.battery_manager.const import (
        CONF_LOAD_POWER_W,
        CONF_LOAD_PRIORITY,
    )

    coordinator, titles = await _setup_entry_with_load_data(
        hass,
        [
            ("A", {CONF_LOAD_POWER_W: 300.0, CONF_LOAD_PRIORITY: 2}),
            ("B", {CONF_LOAD_POWER_W: 400.0, CONF_LOAD_PRIORITY: 1}),
        ],
    )
    assert _load_titles(coordinator, titles) == ["B", "A"]


async def test_load_order_mixed_stored_wins_insertion_breaks_ties(hass):
    """R7 (legacy mix): stored values win positions, ties broken by insertion —
    a keyless A (pseudo-priority 1 by position) stays ahead of C's stored 1,
    while C overtakes the keyless B (pseudo 2)."""
    from custom_components.battery_manager.const import (
        CONF_LOAD_POWER_W,
        CONF_LOAD_PRIORITY,
    )

    coordinator, titles = await _setup_entry_with_load_data(
        hass,
        [
            ("A", {CONF_LOAD_POWER_W: 300.0}),  # legacy: pseudo (1, pos 0)
            ("B", {CONF_LOAD_POWER_W: 300.0}),  # legacy: pseudo (2, pos 1)
            ("C", {CONF_LOAD_POWER_W: 300.0, CONF_LOAD_PRIORITY: 1}),  # (1, pos 2)
        ],
    )
    assert _load_titles(coordinator, titles) == ["A", "C", "B"]


# ---------------------------------------------------------------------------
# F-PLANNER-HONESTY F3: explain-plan surfaced through the coordinator data
# dict and the SOC-forecast sensor (docs/F-PLANNER-HONESTY.md R5/R14/R15).
# ---------------------------------------------------------------------------


async def test_load_plan_dict_carries_why_and_learned_power(hass):
    """R14: every per-load schedule entry carries the acceptance reason as
    `why` (matching its `pass`), and the dict exposes `learned_power_w` next
    to the existing diagnostics (R5); the SOC-forecast sensor attribute
    passes the schedule entries through verbatim.

    Placement-agnostic on purpose: an EMPTY energy-limited load with a high
    house SOC and strong PV on every horizon day books pass-1 surplus hours
    at any wall-clock hour — the assertions iterate whatever entries exist
    instead of pinning slots."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.battery_manager.const import (
        CONF_LOAD_CAPACITY_WH,
        CONF_LOAD_ENERGY_LIMITED,
        CONF_LOAD_POWER_W,
        ENTITY_SOC_FORECAST_CURVE,
    )

    coordinator, _titles = await _setup_entry_with_load_data(
        hass,
        [
            (
                "F1",
                {
                    CONF_LOAD_POWER_W: 300.0,
                    CONF_LOAD_ENERGY_LIMITED: True,
                    CONF_LOAD_CAPACITY_WH: 2000.0,
                },
            )
        ],
    )
    entry = coordinator.entry
    sub_id = next(iter(entry.subentries))
    hass.states.async_set(
        "sensor.test_soc", "93", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    coordinator._load_learned_power_w[sub_id] = 505.4
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    plan_dict = coordinator.data["load_plans"][sub_id]
    assert plan_dict["learned_power_w"] == 505.4  # R5 diagnostics
    assert plan_dict["planning_power_w"] == 505.4
    assert plan_dict["planning_power_source"] == "learned"
    schedule = plan_dict["schedule"]
    assert schedule, "scenario must book at least one slot"
    for entry_row in schedule:
        assert entry_row["why"].startswith(f"pass {entry_row['pass']} @ ")

    # The sensor's `loads` attribute carries the same schedule entries.
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{ENTITY_SOC_FORECAST_CURVE}"
    )
    assert eid is not None
    attrs = hass.states.get(eid).attributes
    assert attrs["loads"][0]["planning_power_w"] == 505.4
    assert attrs["loads"][0]["planning_power_source"] == "learned"
    sensor_schedule = attrs["loads"][0]["schedule"]
    assert sensor_schedule and all("why" in row for row in sensor_schedule)
    assert attrs["loads"][0]["load_id"] == sub_id
    assert attrs["loads"][0]["target_soc_percent"] == 100
    assert attrs["loads"][0]["available"] is True
    # F-STANDALONE-LOADS-CARD: actual coordinator -> entity -> registered JS card.
    import json
    import subprocess
    from pathlib import Path

    script = Path(__file__).parents[1] / "frontend" / "backend-contract.mjs"
    completed = await hass.async_add_executor_job(
        lambda: subprocess.run(
            ["node", str(script)],
            input=json.dumps(
                {
                    "loads_attributes": dict(attrs),
                    "time_zone": hass.config.time_zone,
                    "expected_load_id": sub_id,
                    "expected_wh": sum(row["wh"] for row in sensor_schedule),
                }
            ),
            text=True,
            capture_output=True,
            check=False,
        )
    )
    assert completed.returncode == 0, completed.stderr


async def test_refresh_awaits_power_warning_update(hass):
    """Async-seam guard (0.12.0): _async_update_data must AWAIT the now-async
    _update_power_warnings. A dropped `await` would leave the coroutine
    unscheduled — power warnings, the persisted latch and push notifications
    would silently stop — yet the unit tests that call the method directly
    stay green. Drive a real refresh and assert the method actually ran."""
    coordinator, _titles = await _setup_entry_with_load_data(
        hass, [("F1", {"power_w": 300.0})]
    )
    ran: list[bool] = []
    real = coordinator._update_power_warnings

    async def _wrapped(result, now):
        ran.append(True)
        return await real(result, now)

    coordinator._update_power_warnings = _wrapped
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert ran, "_async_update_data must await _update_power_warnings"


async def test_refresh_at_floor_soc_activates_guard_end_to_end(hass):
    """G4 end-to-end: a real refresh at SOC 19 % (below the 20 % inverter
    floor) trips the floor guard inside the cycle — the published
    diagnostics and the per-load `active` all read guarded, so operator
    automations stop with the executor."""
    coordinator, _titles = await _setup_entry_with_load_data(
        hass, [("F1", {"power_w": 300.0})]
    )
    cascade_safety: list[str | None] = []
    real_cascade_apply = coordinator.cascade_manager.async_apply

    async def observed_cascade_apply(*args, **kwargs):
        cascade_safety.append(kwargs.get("safety_reason"))
        return await real_cascade_apply(*args, **kwargs)

    coordinator.cascade_manager.async_apply = observed_cascade_apply
    hass.states.async_set(
        "sensor.test_soc", "19", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    # HA may coalesce an explicit refresh with a sensor-triggered calculation
    # that captured the previous SOC. That calculation must protect the floor
    # and reject its old inputs, without reaching economic cascade async_apply.
    # Settle the original publication before requesting the stable-input cycle
    # whose full plan/cascade publication is the contract of this test.
    await hass.async_block_till_done(wait_background_tasks=True)
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    data = coordinator.data
    assert data["floor_guard_active"] is True
    assert coordinator._floor_guard_active is True
    assert cascade_safety[-1] == "G4 floor guard"
    for lp in data["load_plans"].values():
        assert lp["active"] is False
    # appliance advisory gating is pinned load-bearingly (baseline True ->
    # guarded False) in test_floor_guard_gates_appliance_advisory_end_to_end.


async def test_floor_guard_gates_appliance_advisory_end_to_end(hass, freezer):
    """G4: the appliance start-window advisory flips to False under the
    guard — pinned load-bearingly against a baseline where the SAME
    appliance advisory is True (high SOC, strong PV). The planner's `now`
    is PINNED to an early morning with the whole 10 kWh PV day ahead: the
    plan is built from wall-clock `dt_util.now()`, and at some afternoon/
    evening times the baseline advisory is legitimately False (too little
    PV left for an import-free appliance run). Sensor publication and planning
    use the same local morning."""
    from datetime import datetime

    from homeassistant.config_entries import ConfigSubentryData
    from homeassistant.util import dt as dt_util

    pinned = dt_util.as_local(datetime(2026, 7, 19, 5, 30, tzinfo=UTC))
    freezer.move_to(pinned)

    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_NAME,
        CONF_APPLIANCE_OPPORTUNISTIC,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_NAME: "DW",
                    CONF_APPLIANCE_OPPORTUNISTIC: True,
                    CONF_APPLIANCE_RUN_ENERGY_WH: 500.0,
                    CONF_APPLIANCE_RUN_DURATION_H: 1.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="DW",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    _set_input_states(hass)
    hass.states.async_set(
        "sensor.test_soc", "93", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    with patch.object(dt_util, "now", return_value=pinned):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][entry.entry_id]

        baseline = coordinator.data["appliance_windows"]
        assert baseline and any(baseline.values()), (
            f"scenario must produce a True advisory as baseline, got {baseline}"
        )

        hass.states.async_set(
            "sensor.test_soc",
            "19",
            {"unit_of_measurement": "%", "device_class": "battery"},
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        data = coordinator.data
        assert data["floor_guard_active"] is True
        assert data["appliance_windows"] and all(
            v is False for v in data["appliance_windows"].values()
        )


# ---------------------------------------------------------------------------
# F-PERDAY-SURPLUS: per-calendar-day lost-surplus / grid-import breakdown
# (docs/F-PERDAY-SURPLUS.md R1-R3).
# ---------------------------------------------------------------------------


async def test_daily_surplus_breakdown_splits_by_start_day(hass):
    """R1: the trajectory is grouped by each slot's planner-local START day, so a
    23:00 slot lands on its start day even where it conceptually crosses midnight
    (D-A7); the per-day kWh match a hand computation and their sums equal the
    existing totals (rounding aside)."""
    from datetime import datetime
    from types import SimpleNamespace

    from custom_components.battery_manager.core.model import HourSlot

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    # Two calendar days: day-1 22:00 + 23:00, day-2 00:00 + 01:00. The 23:00
    # slot carries export and must be attributed to day-1, not day-2.
    starts = [
        datetime(2026, 7, 10, 22, 0),
        datetime(2026, 7, 10, 23, 0),
        datetime(2026, 7, 11, 0, 0),
        datetime(2026, 7, 11, 1, 0),
    ]
    slots = tuple(
        HourSlot(
            index=i,
            start=s,
            duration=1.0,
            hour_of_day=s.hour,
            pv_wh=0.0,
            ac_wh=0.0,
            dc_wh=0.0,
        )
        for i, s in enumerate(starts)
    )
    # (export_wh, import_wh, extra_ac_wh) per slot — extra_ac_wh is the
    # surplus-load energy (F-PERDAY-SURPLUS §5 v2).
    flows_wh = [
        (300.0, 0.0, 150.0),
        (700.0, 50.0, 0.0),
        (0.0, 200.0, 400.0),
        (1000.0, 0.0, 0.0),
    ]
    flows = tuple(
        SimpleNamespace(grid_export_wh=e, grid_import_wh=i, extra_ac_wh=x)
        for e, i, x in flows_wh
    )
    inputs = SimpleNamespace(slots=slots)
    # Per-day prevented export (F-STRICT-SURPLUS R4) comes straight from the
    # PlanResult (already max(0, base - alloc), pre-escalation): day-1 200 Wh,
    # day-2 0 Wh.
    result = SimpleNamespace(
        trajectory=SimpleNamespace(flows=flows),
        prevented_export_by_day_wh={"2026-07-10": 200.0, "2026-07-11": 0.0},
    )

    daily = coordinator._daily_surplus_breakdown(inputs, result)

    assert [d["date"] for d in daily] == ["2026-07-10", "2026-07-11"]  # chronological
    # Day-1: export 300 + 700 = 1000 Wh (23:00 counts here), import 50 Wh,
    # surplus-load energy 150 Wh, prevented export 200 Wh from the PlanResult.
    assert daily[0] == {
        "date": "2026-07-10",
        "lost_surplus_kwh": 1.0,
        "grid_import_kwh": 0.05,
        "loads_kwh": 0.15,
        "prevented_export_kwh": 0.2,
        # Additive since v0.24.1: per-day delivered grid-support energy, the
        # source of the card legend's heute/morgen for the support lanes.
        "support_dc24_kwh": 0.0,
        "support_dc48_kwh": 0.0,
    }
    # Day-2: export 0 + 1000 = 1000 Wh, import 200 Wh, loads 400 Wh, prevented 0.
    assert daily[1] == {
        "date": "2026-07-11",
        "lost_surplus_kwh": 1.0,
        "grid_import_kwh": 0.2,
        "loads_kwh": 0.4,
        "prevented_export_kwh": 0.0,
        "support_dc24_kwh": 0.0,
        "support_dc48_kwh": 0.0,
    }
    # R1 / R-V2-3 invariant: the sums equal the trajectory totals.
    total_export = sum(e for e, _i, _x in flows_wh) / 1000.0
    total_import = sum(i for _e, i, _x in flows_wh) / 1000.0
    total_loads = sum(x for _e, _i, x in flows_wh) / 1000.0
    assert sum(d["lost_surplus_kwh"] for d in daily) == total_export
    assert sum(d["grid_import_kwh"] for d in daily) == total_import
    assert sum(d["loads_kwh"] for d in daily) == total_loads


async def test_load_per_day_kwh_splits_by_start_day(hass):
    """Per-load today/tomorrow: the load's planned energy is partitioned over
    the days its run hours START in, anchored on the plan's slot-0 day (a load
    that skips a day reads 0.0 there), and the partition sums to
    planned_energy_kwh. Synthetic LoadPlan so a concrete split is asserted."""
    from datetime import datetime
    from types import SimpleNamespace

    from custom_components.battery_manager.core.model import HourSlot, LoadPlan

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]

    starts = [
        datetime(2026, 7, 10, 22, 0),  # today
        datetime(2026, 7, 10, 23, 0),  # today
        datetime(2026, 7, 11, 0, 0),  # tomorrow
        datetime(2026, 7, 12, 10, 0),  # day 3 (neither today nor tomorrow)
    ]
    slots = tuple(
        HourSlot(
            index=i,
            start=s,
            duration=1.0,
            hour_of_day=s.hour,
            pv_wh=0.0,
            ac_wh=0.0,
            dc_wh=0.0,
        )
        for i, s in enumerate(starts)
    )
    inputs = SimpleNamespace(slots=slots)
    # 400 W, run 1.0 + 0.5 today, 1.0 tomorrow, 0.5 on day 3 → planned
    # 400*(1+0.5+1+0.5)=1200 Wh; power recovered as planned/Σh = 1200/3 = 400.
    lp = LoadPlan(
        load_id="x",
        schedule=(True, True, True, True),
        planned_energy_wh=1200.0,
        run_hours=(1.0, 0.5, 1.0, 0.5),
    )
    anchor = starts[0].date()  # plan slot-0 day
    out = coordinator._load_per_day_kwh(lp, inputs, anchor)

    assert out["today_kwh"] == 0.6  # (1.0+0.5)*400 = 600 Wh
    assert out["tomorrow_kwh"] == 0.4  # 1.0*400 = 400 Wh
    assert out["daily"] == [
        {"date": "2026-07-10", "kwh": 0.6},
        {"date": "2026-07-11", "kwh": 0.4},
        {"date": "2026-07-12", "kwh": 0.2},
    ]
    # Partition sums to the load's planned energy.
    assert sum(d["kwh"] for d in out["daily"]) == 1.2
    # A load that booked nothing: empty daily, both days 0.0.
    empty = coordinator._load_per_day_kwh(
        LoadPlan(load_id="y", schedule=(), planned_energy_wh=0.0, run_hours=()),
        inputs,
        anchor,
    )
    assert empty == {"today_kwh": 0.0, "tomorrow_kwh": 0.0, "daily": []}


async def test_forecast_sensors_expose_per_day_attributes(hass):
    """R2/R3: the lost-surplus and grid-import forecast sensors carry
    today_kwh/tomorrow_kwh/daily and the SOC-forecast sensor carries the same
    daily list; on real plan data the per-day sums equal the totals (R1)."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.battery_manager.const import (
        ENTITY_GRID_IMPORT_FORECAST,
        ENTITY_LOST_SURPLUS,
        ENTITY_SOC_FORECAST_CURVE,
    )

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    daily = coordinator.data["daily_surplus"]
    assert daily and all(
        {"date", "lost_surplus_kwh", "grid_import_kwh", "loads_kwh"} <= d.keys()
        for d in daily
    )
    today = daily[0]["date"]  # today = date of slot 0

    reg = er.async_get(hass)

    def _attrs(entity_key):
        eid = reg.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{entity_key}"
        )
        assert eid is not None
        return hass.states.get(eid).attributes

    for entity_key, value_key in (
        (ENTITY_LOST_SURPLUS, "lost_surplus_kwh"),
        (ENTITY_GRID_IMPORT_FORECAST, "grid_import_kwh"),
    ):
        attrs = _attrs(entity_key)
        assert attrs["daily"] == daily  # single source
        # today_kwh is the value_key metric of the slot-0 day.
        assert attrs["today_kwh"] == daily[0][value_key]
        assert isinstance(attrs["tomorrow_kwh"], float)
        # R1 invariant on real data: Σ daily == the sensor's own total, rounding
        # aside — each day is rounded to 3 decimals independently of the total,
        # so the sum can differ by up to half a milli-kWh per day.
        total = coordinator.data[value_key]
        assert abs(sum(d[value_key] for d in daily) - total) <= 0.0005 * len(daily)
        assert today  # slot-0 day present

    # R3: the SOC-forecast sensor exposes the same daily list.
    soc_attrs = _attrs(ENTITY_SOC_FORECAST_CURVE)
    assert soc_attrs["daily"] == daily
    # §5 v2 (R-V2-2): loads_today/tomorrow follow the exact same slot-0-day
    # convention; (R-V2-3) the per-day loads sum equals the horizon total of
    # extra_ac_wh (surplus loads only — appliances enter the AC forecast).
    assert soc_attrs["loads_today_kwh"] == daily[0]["loads_kwh"]
    assert isinstance(soc_attrs["loads_tomorrow_kwh"], float)
    total_loads_wh = sum(
        h["surplus_load_wh"] for h in coordinator.data["hourly_details"]
    )
    assert abs(
        sum(d["loads_kwh"] for d in daily) - total_loads_wh / 1000.0
    ) <= 0.0005 * len(daily)
    # Per-load today/tomorrow planned energy (operator request 2026-07-12): the
    # SOC-forecast `loads` entries each carry the split (correctness of the
    # partition is exercised on synthetic data in
    # test_load_per_day_kwh_splits_by_start_day).
    for load in soc_attrs["loads"]:
        assert "today_kwh" in load and "tomorrow_kwh" in load

    # F-NIGHT-RESCUE R7: the merge-bound diagnostic is wired through (ISO
    # string when the T* scan was truncated, None on a full-horizon scan).
    assert "threshold_horizon_end" in soc_attrs
    assert (
        soc_attrs["threshold_horizon_end"] == coordinator.data["threshold_horizon_end"]
    )
    assert (
        soc_attrs["threshold_merge_margin_wh"]
        == coordinator.data["threshold_merge_margin_wh"]
    )


def test_per_day_attrs_falls_back_to_zero_for_missing_day():
    """R2: today_kwh/tomorrow_kwh fall back to 0.0 when the horizon lacks that
    day; today is the date of slot 0 (the first entry) and tomorrow is today+1."""
    from custom_components.battery_manager.sensor import _per_day_attrs

    # Horizon covers only today (slot-0 day); tomorrow is absent.
    daily = [{"date": "2026-07-11", "lost_surplus_kwh": 2.5, "grid_import_kwh": 0.4}]
    attrs = _per_day_attrs(daily, "lost_surplus_kwh")
    assert attrs["today_kwh"] == 2.5
    assert attrs["tomorrow_kwh"] == 0.0  # day absent -> 0.0
    assert attrs["daily"] == daily

    # Empty horizon -> both scalars fall back to 0.0.
    empty = _per_day_attrs([], "grid_import_kwh")
    assert empty["today_kwh"] == 0.0 and empty["tomorrow_kwh"] == 0.0
    assert empty["daily"] == []


# ---------------------------------------------------------------------------
# F-QUANTILE-BANDS R13: quantile-attribute ingestion (same parse/cache path as
# the median wh_period, docs/F-QUANTILE-BANDS.md R1) and the per-day coverage
# diagnostics (R7).
# ---------------------------------------------------------------------------


async def test_pv_hourly_parses_quantile_attributes_with_stale_cache(hass):
    """R1/R13: wh_period_p10/p90 are parsed from the SAME entities with the
    same tolerance rules; garbage quantile attributes yield nothing (never an
    error); a dropout serves median AND bands from the same per-entity cache
    entry, so stale medians can never pair with other-day bands."""
    from datetime import datetime

    import homeassistant.util.dt as dt_util

    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set(
        "sensor.pv_today",
        "10.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {"2026-07-10 10:00:00": 1000.0},
            "wh_period_p10": {"2026-07-10 10:00:00": 600.0},
            "wh_period_p90": {"2026-07-10 10:00:00": 1400.0},
        },
    )
    hass.states.async_set(
        "sensor.pv_tomorrow",
        "12.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {"2026-07-11 11:00:00": 700.0},
            "wh_period_p10": "garbage, not a dict",  # tolerated -> no p10
            # no wh_period_p90 at all -> no p90 for this day
        },
    )
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    now = dt_util.now()

    median, p10, p90 = coordinator._get_pv_hourly(now)
    assert (
        median[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 1000.0
    )
    assert (
        median[datetime(2026, 7, 11, 11, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)] == 700.0
    )
    # Quantiles cover only where the attributes did (partial coverage is fine).
    assert p10 == {
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE): 600.0
    }
    assert p90 == {
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE): 1400.0
    }

    # Dropout: median AND bands survive together from the same cache entry.
    hass.states.async_set("sensor.pv_today", "unavailable")
    median2, p10_2, p90_2 = coordinator._get_pv_hourly(now)
    assert (
        median2[datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE)]
        == 1000.0
    )
    assert p10_2 == {
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE): 600.0
    }
    assert p90_2 == {
        datetime(2026, 7, 10, 10, 0, tzinfo=dt_util.DEFAULT_TIME_ZONE): 1400.0
    }


async def test_quantile_coverage_attribute_wiring(hass):
    """R7/R13: the coordinator computes per-day daylight band coverage from
    the planner's own D2 predicate, the data dict and the SOC-forecast sensor
    carry it, and a partially banded day reads "mixed"."""
    from datetime import datetime

    from homeassistant.helpers import entity_registry as er

    from custom_components.battery_manager.const import ENTITY_SOC_FORECAST_CURVE
    from custom_components.battery_manager.core import SystemConfig, build_slots

    entry = await _setup_entry(hass)  # no band data anywhere
    coordinator = hass.data[DOMAIN][entry.entry_id]

    # Live wiring: without any p10/p90 data every day reads "scalar".
    coverage = coordinator.data["quantile_coverage"]
    assert coverage and all(day["source"] == "scalar" for day in coverage.values())
    reg = er.async_get(hass)
    eid = reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{ENTITY_SOC_FORECAST_CURVE}"
    )
    assert eid is not None
    attrs = hass.states.get(eid).attributes
    assert attrs["quantile_coverage"] == coverage

    # Deterministic mixed-coverage computation on hand-built inputs: bands on
    # two of the daylight hours of day 1 only.
    cfg = SystemConfig()
    now = datetime(2026, 7, 4, 8, 0)
    base = build_slots(cfg, now, 55.0, [10.0, 12.0])
    banded = [s for s in base.slots if s.pv_wh >= 25.0 and s.duration == 1.0][:2]
    p10 = {s.start: s.pv_wh * 0.7 for s in banded}
    p90 = {s.start: s.pv_wh * 1.3 for s in banded}
    inputs = build_slots(
        cfg, now, 55.0, [10.0, 12.0], pv_hourly_p10=p10, pv_hourly_p90=p90
    )
    mixed = coordinator._quantile_coverage(inputs)
    assert mixed["2026-07-04"]["source"] == "mixed"
    assert 0.0 < mixed["2026-07-04"]["coverage"] < 1.0
    assert mixed["2026-07-05"] == {"coverage": 0.0, "source": "scalar"}


# ---------------------------------------------------------------------------
# V8: startup grace for an unavailable SOC source
# ---------------------------------------------------------------------------


async def _setup_with_unavailable_soc(hass):
    """Entry setup with a valid PV forecast but an unavailable SOC source."""
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.test_soc", "unavailable")
    hass.states.async_set("sensor.pv_today", "10.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, hass.data[DOMAIN][entry.entry_id]


async def test_startup_grace_holds_unavailable_soc(hass, caplog):
    """Within the startup grace, an unavailable SOC source does NOT escalate to
    an ERROR + UpdateFailed: the coordinator stays successful with a not-ready
    placeholder (entities read unavailable via valid=False) and logs no error.

    `dt_util.now` is pinned (pattern: the floor-guard test above): the grace
    decision compares wall-clock `now` against the refresh's own `_startup_at`
    anchor, and only the pin keeps that delta at exactly 0 — a background
    refresh firing late on a loaded runner can otherwise spend real seconds of
    the 120 s grace budget between setup and the assertions."""
    from datetime import datetime

    from homeassistant.util import dt as dt_util

    pinned = dt_util.as_local(datetime(2026, 7, 19, 5, 30, tzinfo=UTC))
    with (
        patch.object(dt_util, "now", return_value=pinned),
        caplog.at_level(logging.ERROR),
    ):
        _entry, coordinator = await _setup_with_unavailable_soc(hass)

    assert coordinator.last_update_success is True
    assert coordinator.data.get("valid") is False
    assert coordinator.data.get("startup_pending") is True
    assert not [r for r in caplog.records if "No valid input data" in r.getMessage()]


async def test_startup_grace_expires_to_update_failed(hass, caplog):
    """After the grace window elapses, the same unavailable SOC source escalates
    to the normal UpdateFailed path (last_update_success False, error logged).

    Pinned clock for the same reason as the sibling test — with a frozen `now`
    the anchor subtraction lands the grace delta at EXACTLY GRACE+1 s, so the
    boundary crossing cannot drift with runner load (this test flaked once,
    non-reproducibly, before the pin)."""
    from datetime import datetime

    from homeassistant.util import dt as dt_util

    pinned = dt_util.as_local(datetime(2026, 7, 19, 5, 30, tzinfo=UTC))
    with patch.object(dt_util, "now", return_value=pinned):
        _entry, coordinator = await _setup_with_unavailable_soc(hass)
        assert coordinator.last_update_success is True  # still in grace

        # Push the grace anchor past the window and refresh again.
        coordinator._startup_at = coordinator._startup_at - timedelta(
            seconds=STARTUP_SOC_GRACE_S + 1
        )
        with caplog.at_level(logging.ERROR):
            await coordinator.async_refresh()
            await hass.async_block_till_done()

    assert coordinator.last_update_success is False
    assert [r for r in caplog.records if "No valid input data" in r.getMessage()]


async def test_soc_dropout_after_first_success_still_fails(hass):
    """Steady state is unchanged: once a first cycle has succeeded, a genuine SOC
    dropout (source unavailable AND cache expired) fails immediately even inside
    the grace time window — the grace only covers the pre-first-success start."""
    entry = await _setup_entry(hass)  # valid SOC -> first success
    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.last_update_success and coordinator.data.get("valid")
    assert coordinator._successful_updates >= 1

    # Simulate the SOC source dropping with no usable cached value.
    coordinator._last_valid_soc = None
    coordinator._last_soc_update = None
    # The grace time window is still open, but the first-success latch is set —
    # a post-success dropout must fail regardless.
    hass.states.async_set("sensor.test_soc", "unavailable")
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.last_update_success is False


# ---------------------------------------------------------------------------
# V7: config-entry diagnostics
# ---------------------------------------------------------------------------


async def test_diagnostics_snapshot_has_core_blocks(hass):
    """The diagnostics dump carries the entry, subentries, core config, learned
    state and last-plan-metric blocks without raising."""
    from custom_components.battery_manager.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    entry = await _setup_entry(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)

    assert set(diag) >= {
        "entry",
        "subentries",
        "core_config",
        "learned_state",
        "last_plan_metrics",
    }
    assert diag["entry"]["version"] == 2
    assert "battery" in diag["core_config"]
    learned = diag["learned_state"]
    assert {"startup", "floor_guard", "learned_power_w", "tank"} <= set(learned)
    assert diag["last_plan_metrics"]["valid"] is True


async def test_diagnostics_no_coordinator_still_dumps_entry(hass):
    """If the coordinator is absent (setup failed / unloaded), diagnostics still
    return the entry snapshot instead of raising."""
    from custom_components.battery_manager.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["coordinator"] is None
    assert diag["entry"]["title"] == "Battery Manager"
    assert diag["subentries"] == []


async def test_daily_breakdown_carries_support_energy_per_day(hass):
    """Operator ask 2026-08-03: the card's legend shows the grid-support lanes
    with the same heute/morgen figure as every other lane, so the per-day
    delivered PSU energy rides in the `daily` breakdown."""
    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    daily = coordinator.data["daily_surplus"]
    assert daily
    for day in daily:
        assert {"support_dc24_kwh", "support_dc48_kwh"} <= day.keys()
        assert day["support_dc24_kwh"] >= 0.0
        assert day["support_dc48_kwh"] >= 0.0


async def test_load_schedule_entries_carry_per_slot_energy(hass):
    """The hover readout renders the energy of the hovered hour per lane, so
    every schedule entry carries its own booked Wh. The per-slot values of one
    booking must add up to the allocation's energy (they are a split of it, not
    an independent estimate)."""
    from custom_components.battery_manager.const import CONF_LOAD_POWER_W

    coordinator, _titles = await _setup_entry_with_load_data(
        hass, [("Dehumidifier", {CONF_LOAD_POWER_W: 400.0})]
    )
    plans = coordinator.data["load_plans"]
    assert plans
    for plan in plans.values():
        for block in plan["schedule"]:
            assert "wh" in block
            assert block["wh"] >= 0.0
    booked_total = sum(
        block["wh"] for plan in plans.values() for block in plan["schedule"]
    )
    planned_total = sum(
        (plan.get("planned_energy_kwh") or 0.0) * 1000.0 for plan in plans.values()
    )
    if planned_total > 0:
        assert abs(booked_total - planned_total) <= max(1.0, planned_total * 0.02)


async def test_cascade_commands_refresh_only_after_manager_result():
    """The coordinator is the UI boundary for cascade commands: it propagates
    the manager outcome and requests one fresh published plan after each edge."""
    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator

    manager = SimpleNamespace(
        async_set_enabled=AsyncMock(return_value=False),
        async_reset_fault=AsyncMock(return_value=True),
    )
    coordinator = SimpleNamespace(
        cascade_manager=manager,
        async_request_refresh=AsyncMock(),
    )

    accepted = await BatteryManagerCoordinator.async_set_cascade_enabled(
        coordinator, "chain", True
    )
    reset = await BatteryManagerCoordinator.async_reset_cascade_fault(
        coordinator, "chain"
    )

    assert accepted is False
    assert reset is True
    manager.async_set_enabled.assert_awaited_once_with("chain", True)
    manager.async_reset_fault.assert_awaited_once_with("chain")
    assert coordinator.async_request_refresh.await_count == 2


async def test_unknown_energy_unit_falls_back_once_and_zero_curve_is_unscaled(
    hass, caplog, freezer
):
    """F-REALIZED-SURPLUS warns once before assuming kWh; an empty hourly PV
    curve remains neutral because no physically meaningful ratio exists."""
    from datetime import datetime

    now = datetime(2026, 9, 4, tzinfo=UTC)
    freezer.move_to(now)
    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    hass.states.async_set(
        "sensor.energy_unknown",
        "12",
        {"unit_of_measurement": "bananas"},
    )
    hass.states.async_set(
        "sensor.pv_today",
        "10.0",
        {"unit_of_measurement": "kWh", "wh_period": {"2026-09-04T10:00:00+00:00": 0}},
    )

    with caplog.at_level(logging.WARNING):
        first = coordinator._energy_unit_factor("sensor.energy_unknown")
        second = coordinator._energy_unit_factor("sensor.energy_unknown")

    assert first == second == 1000.0
    assert caplog.text.count("reports an unknown unit") == 1
    median, _, _ = coordinator._get_pv_hourly(now)
    assert set(median.values()) == {0}
    coordinator._pv_forecast_mode = PV_FORECAST_MODE_DAILY
    assert coordinator._get_pv_hourly(datetime(2026, 9, 4)) == (None, None, None)


async def test_recent_soc_cache_bridges_a_short_sensor_dropout(hass):
    """The documented startup/dropout tolerance reuses only a recent valid SOC,
    keeping planning available through a transient unavailable state."""
    from homeassistant.util import dt as dt_util

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    now = dt_util.now()
    coordinator._last_valid_soc = 61.5
    coordinator._last_soc_update = now
    hass.states.async_set("sensor.test_soc", "unavailable")

    assert coordinator._get_soc(now + timedelta(minutes=1)) == 61.5


def test_missing_optional_load_inputs_fail_closed():
    """Missing power/appliance inputs cannot prove activity, while a legacy SOC
    cache without a timestamp remains trusted once for migration compatibility."""
    from custom_components.battery_manager.const import (
        CONF_LOAD_POWER_ENTITY,
        CONF_LOAD_POWER_W,
    )
    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator

    coordinator = SimpleNamespace(
        entry=SimpleNamespace(
            subentries={
                "load": SimpleNamespace(
                    data={
                        CONF_LOAD_POWER_W: 400.0,
                        CONF_LOAD_POWER_ENTITY: "sensor.not_published",
                    }
                )
            }
        ),
        _read_float=lambda _entity_id: None,
        _read_power_w=lambda _entity_id: None,
    )

    assert (
        BatteryManagerCoordinator._draw_above_standby(coordinator, "missing") is False
    )
    assert BatteryManagerCoordinator._draw_above_standby(coordinator, "load") is False
    assert (
        BatteryManagerCoordinator._appliance_is_running(coordinator, {}, True) is False
    )


def test_power_units_and_invalid_numbers_at_input_boundary():
    from custom_components.battery_manager.coordinator import (
        BatteryManagerCoordinator as Coordinator,
    )
    from custom_components.battery_manager.coordinator import _stored_wh

    state = SimpleNamespace(state="0.45", attributes={"unit_of_measurement": "kW"})
    coordinator = SimpleNamespace(
        hass=SimpleNamespace(states=SimpleNamespace(get=lambda _: state))
    )
    coordinator._read_float = lambda entity: Coordinator._read_float(
        coordinator, entity
    )
    for unit, raw, expected in [
        ("kW", "0.45", 450),
        ("W", "450", 450),
        ("MW", "0.00045", 450),
        ("mW", "450000", 450),
        (None, "450", 450),
        ("kWh", "0.45", None),
        ("GW", "1e308", None),
        ("W", "NaN", None),
        ("W", "inf", None),
        ("W", "-inf", None),
    ]:
        state.state = raw
        state.attributes["unit_of_measurement"] = unit
        assert Coordinator._read_power_w(coordinator, "sensor.power") == expected
    for invalid in (float("nan"), float("inf"), -1):
        assert _stored_wh(invalid) == 0


async def test_hourly_pv_and_learning_share_dst_grid(hass, freezer):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from custom_components.battery_manager.core.series import build_slots

    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    now = datetime(2026, 10, 25, tzinfo=ZoneInfo("Europe/Berlin"))
    freezer.move_to(now)
    hass.states.async_set(
        "sensor.pv_today",
        "0.9",
        {
            "unit_of_measurement": "kWh",
            "wh_period": {
                "2026-10-25T02:00:00+02:00": 400,
                "2026-10-25T02:00:00+01:00": 500,
            },
        },
    )
    curve, _, _ = coordinator._get_pv_hourly(now)
    assert len(curve) == 2
    config = coordinator.build_system_config()
    ac, dc, band, _, _ = coordinator._learned_series(now, config, 1)
    inputs = build_slots(
        config, now, 50, [0.9], ac_load_w=ac, dc_load_w=dc, pv_hourly=curve
    )
    assert len(inputs.slots) == len(band["ac"]) == 25
    repeated = [slot for slot in inputs.slots if slot.start.hour == 2]
    assert [slot.pv_wh for slot in repeated] == [400, 500]
    assert (repeated[1].start - repeated[0].start).total_seconds() == 3600
    await hass.config_entries.async_unload(entry.entry_id)


async def test_real_consumption_payload_obeys_card_horizon(hass):
    import json
    import subprocess
    from pathlib import Path

    import pytest

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    points = coordinator.data["consumption_forecast"]
    hourly = coordinator.data["hourly_details"]
    for point, details in zip(points, hourly, strict=True):
        assert point["ac_total_w"] == pytest.approx(
            sum(point[key] for key in ("ac_w", "loads_w", "psu24_ac_w", "psu48_ac_w")),
            abs=0.2,
        )
        assert point["grid_import_w"] * point["duration_h"] == pytest.approx(
            details["grid_import_wh"]
        )
    assert coordinator.data["grid_import_kwh"] == pytest.approx(
        sum(details["grid_import_wh"] for details in hourly) / 1000, abs=0.0005
    )
    remaining = 6.0
    expected = 0.0
    for point in points:
        take = min(remaining, point["duration_h"])
        expected += take * sum(
            point[key] for key in ("ac_w", "dc48_w", "dc24_w", "loads_w")
        )
        remaining -= take
        if remaining <= 0:
            break
    assert remaining == 0
    payload = json.dumps(
        {
            "consumption": points,
            "expected_wh": expected,
            "time_zone": hass.config.time_zone,
        }
    )
    script = Path(__file__).parents[1] / "frontend" / "backend-contract.mjs"
    result = await hass.async_add_executor_job(
        lambda: subprocess.run(
            ["node", str(script)],
            input=payload,
            text=True,
            capture_output=True,
            check=False,
        )
    )
    assert result.returncode == 0, result.stderr
    await hass.config_entries.async_unload(entry.entry_id)


async def test_ha_stop_stops_actuation_and_flushes_state(hass):
    """A normal HA stop, not just entry unload, quiesces the coordinator."""
    from homeassistant.const import EVENT_HOMEASSISTANT_STOP

    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    with patch.object(
        coordinator,
        "async_flush_final_state",
        wraps=coordinator.async_flush_final_state,
    ) as flush:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert coordinator._actuation_shutdown is True
        assert coordinator._unsub_state_listener is None
        flush.assert_awaited_once()
        before = coordinator.data
        assert await coordinator._async_update_data() is before


@pytest.mark.parametrize("date", [(2026, 3, 29), (2026, 10, 25)])
@pytest.mark.parametrize("seconds", [-1, 21_599, 21_600, 21_601])
async def test_soc_cache_uses_elapsed_time_across_clock_changes(hass, date, seconds):
    entry = await _setup_entry(hass)
    coordinator = hass.data[DOMAIN][entry.entry_id]
    berlin = ZoneInfo("Europe/Berlin")
    start = datetime(*date, tzinfo=berlin)
    assert coordinator._get_soc(start) == 55
    hass.states.async_set("sensor.test_soc", "unavailable")
    now = (start.astimezone(UTC) + timedelta(seconds=seconds)).astimezone(berlin)
    assert coordinator._get_soc(now) == (55 if 0 <= seconds <= 21_600 else None)


async def test_appliance_zero_off_threshold_records_two_complete_runs(hass):
    from datetime import timedelta

    from homeassistant.config_entries import ConfigSubentryData
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_ENERGY_ENTITY,
        CONF_APPLIANCE_OFF_THRESHOLD_W,
        CONF_APPLIANCE_POWER_ENTITY,
        CONF_APPLIANCE_POWER_THRESHOLD_W,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    _set_input_states(hass)
    sensor = "sensor.dw_power"
    counter = "sensor.dw_energy"
    hass.states.async_set(counter, "0", {"unit_of_measurement": "Wh"})
    hass.states.async_set(sensor, "0", {"unit_of_measurement": "W"})
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=ENTRY_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: sensor,
                    CONF_APPLIANCE_ENERGY_ENTITY: counter,
                    CONF_APPLIANCE_OFF_THRESHOLD_W: 0.0,
                    CONF_APPLIANCE_POWER_ENTITY: sensor,
                    CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
                    CONF_APPLIANCE_RUN_ENERGY_WH: 100.0,
                    CONF_APPLIANCE_RUN_DURATION_H: 2.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    c = hass.data[DOMAIN][entry.entry_id]
    c._listeners_setup = False
    c.appliances.stop()
    lid = next(iter(entry.subentries))
    now = dt_util.utcnow()
    energy = 0

    def observe(power):
        nonlocal now, energy
        now += timedelta(seconds=10)
        energy += 5
        hass.states.async_set(sensor, str(power), {"unit_of_measurement": "W"})
        hass.states.async_set(counter, str(energy), {"unit_of_measurement": "Wh"})
        return c._get_appliance_runs(now)

    assert not observe(0)
    for count in (1, 2):
        assert not observe(19.9)
        assert observe(50)[0].appliance_id == lid
        assert observe(0.1)[0].appliance_id == lid
        assert observe(50)[0].appliance_id == lid
        assert not observe(0)
        assert lid not in c._appliance_started
        assert len(c._appliance_learning.samples.get(lid, [])) == count, (
            c._appliance_learning.metadata_payload()
        )


async def test_soc_forecast_publishes_mixed_quantile_coverage(hass, freezer):
    """BM-PLAN-063: publish one evidenced and one fallback hour on the HA entity."""
    from homeassistant.helpers import entity_registry as er

    from custom_components.battery_manager.const import ENTITY_SOC_FORECAST_CURVE

    freezer.move_to(datetime(2026, 7, 10, 6, tzinfo=UTC))
    await hass.config.async_set_time_zone("Europe/Berlin")
    entry = MockConfigEntry(
        domain=DOMAIN, data=ENTRY_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    _set_input_states(hass)
    # The two explicit AC buckets cover all of today's PV. Only 10:00 has
    # usable quantiles, so no synthetic residual can dilute the expected half.
    hass.states.async_set(
        "sensor.pv_today",
        "2.0",
        {
            "unit_of_measurement": "kWh",
            "wh_period_ac": {
                "2026-07-10 10:00:00": 1000.0,
                "2026-07-10 11:00:00": 1000.0,
            },
            "wh_period_ac_p10": {"2026-07-10 10:00:00": 600.0},
            "wh_period_ac_p90": {"2026-07-10 10:00:00": 1400.0},
        },
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{ENTITY_SOC_FORECAST_CURVE}"
    )
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None
    published = state.attributes["quantile_coverage"]
    assert published["2026-07-10"] == {"coverage": 0.5, "source": "mixed"}
    assert published["2026-07-11"] == {"coverage": 0.0, "source": "scalar"}
    assert published == hass.data[DOMAIN][entry.entry_id].data["quantile_coverage"]
