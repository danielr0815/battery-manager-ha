"""Fast AC permission: measured load, DC ownership, expiry and delayed commands."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from itertools import permutations
from unittest.mock import AsyncMock

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_reserve_policy import configure

from custom_components.battery_manager.live_ac import LiveACEnvelope
from custom_components.battery_manager.market import CONF_MARKET_ENTITY
from custom_components.battery_manager.planning_cycle import CyclePlan
from custom_components.battery_manager.voltage_gate import (
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_PSU48_OFF_VOLTAGE_V,
    CONF_PSU48_ON_VOLTAGE_V,
    OFF_DWELL_SECONDS,
)


@pytest.fixture
async def live(rig, hass, freezer):
    freezer.move_to("2026-09-29T09:00:00+00:00")
    c, calls, dead, failures = rig
    configure(c, hass, 80)
    c.raw_config.update(
        operation_house_power_entity="sensor.house",
        operation_pv_power_entity="sensor.pv",
        operation_import_power_entity="sensor.import",
    )
    c._reserve_inverter_limit_w = 0
    c.live_ac.envelope = LiveACEnvelope(
        c.build_system_config(), dt_util.utcnow() + timedelta(minutes=5), 50, False
    )
    for entity, value in (
        ("sensor.house", 2000),
        ("sensor.pv", 500),
        ("sensor.import", 1500),
    ):
        hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")
    c.async_request_refresh = AsyncMock()
    return c, calls, dead, failures


def fresh(hass):
    for entity in (
        "sensor.test_soc",
        "binary_sensor.grid",
        "sensor.house",
        "sensor.pv",
        "sensor.import",
    ):
        s = hass.states.get(entity)
        hass.states.async_set(entity, s.state, dict(s.attributes), force_update=True)


async def test_live_tick_finishes_voltage_shutdown_during_dc_handover(
    live, hass, freezer
):
    c, calls, *_ = live
    c.raw_config.update(
        {
            CONF_BATTERY_VOLTAGE_ENTITY: "sensor.bus_voltage",
            CONF_PSU48_ON_VOLTAGE_V: 49.56,
            CONF_PSU48_OFF_VOLTAGE_V: 49.8,
        }
    )
    hass.states.async_set(PSU48, "on")
    c._support_state["dc48"] = True
    hass.states.async_set("sensor.bus_voltage", "50", {"unit_of_measurement": "V"})
    started = dt_util.utcnow()
    voltage_off_at = started + timedelta(seconds=OFF_DWELL_SECONDS)
    envelope = replace(
        c.live_ac.envelope,
        config=c.build_system_config(),
        expires=voltage_off_at - timedelta(seconds=5),
        dc_sources=(False, True),
        support_required=True,
    )
    c.live_ac.envelope = envelope
    c.source_phases.publish_handover(envelope, 30)

    await c.live_ac.run()
    assert c.voltage_gate.diagnostics["reason"] == "waiting_off_voltage"
    assert calls == []
    freezer.move_to(envelope.expires)
    fresh(hass)
    hass.states.async_set(
        "sensor.bus_voltage", "50", {"unit_of_measurement": "V"}, force_update=True
    )
    await c.live_ac.run()
    assert c._coordinated_support_diag["plan_handover"]["sources"] == ["dc48"]
    assert hass.states.is_state(PSU48, "on")
    assert c.live_ac.limit_w == 0

    freezer.move_to(voltage_off_at)
    await c.live_ac.run()
    assert calls == [(PSU48, False)]
    assert hass.states.is_state(PSU48, "off")
    assert hass.states.is_state(LIMIT, "0")
    assert c._coordinated_support_diag["plan_handover"] is None


async def test_unplanned_load_releases_without_waiting_for_planner(live, hass):
    c, calls, *_ = live
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 2300
    assert c.data["inverter_recommendation"]
    assert c.data["live_ac"]["reason"] == "measured_ac_demand"
    assert calls == [(LIMIT, 2300)]
    c.async_request_refresh.assert_not_called()
    # Success reduces grid import to zero; the consumer still needs 1500 W.
    hass.states.async_set("sensor.import", "0", {"unit_of_measurement": "W"})
    await c.live_ac.run()
    assert c.live_ac.state.low_since is None
    assert c.live_ac.limit_w == 2300
    assert calls == [(LIMIT, 2300)]


async def test_pause_has_ten_minute_hysteresis_across_fresh_plans(live, hass, freezer):
    c, calls, *_ = live
    await c.live_ac.run()
    hass.states.async_set("sensor.house", "200", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.import", "0", {"unit_of_measurement": "W"})
    await c.live_ac.run()
    for seconds, expected in ((299, 2300), (300, 2300), (599, 2300), (600, 0)):
        freezer.move_to(
            dt_util.parse_datetime("2026-09-29T09:00:00Z") + timedelta(seconds=seconds)
        )
        fresh(hass)
        old = c.live_ac.envelope
        c.live_ac.envelope = LiveACEnvelope(
            old.config,
            dt_util.utcnow() + timedelta(minutes=5),
            old.floor_percent,
            False,
        )
        await c.live_ac.run()
        assert float(hass.states.get(LIMIT).state) == expected
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]


@pytest.mark.parametrize(
    "fault",
    [
        "soc",
        "invalid_soc",
        "grid",
        "psu24",
        "psu48",
        "dcdc",
        "required",
        "budget",
        "house",
        "pv",
        "expired",
        "mode",
    ],
)
async def test_protection_bypasses_hold(live, hass, freezer, fault):
    c, calls, *_ = live
    await c.live_ac.run()
    if fault == "soc":
        hass.states.async_set("sensor.test_soc", "unknown")
    elif fault == "invalid_soc":
        hass.states.async_set("sensor.test_soc", "200")
    elif fault == "grid":
        hass.states.async_set("binary_sensor.grid", "off")
    elif fault in ("psu24", "psu48", "dcdc"):
        hass.states.async_set(
            {"psu24": PSU24, "psu48": PSU48, "dcdc": DCDC}[fault],
            "off" if fault == "dcdc" else "on",
        )
    elif fault in ("required", "budget"):
        old = c.live_ac.envelope
        c.live_ac.envelope = LiveACEnvelope(
            old.config,
            old.expires,
            80 if fault == "budget" else 50,
            fault == "required",
            dc_sources=(fault == "required", False),
        )
    elif fault in ("house", "pv"):
        hass.states.async_set("sensor." + fault, "unavailable")
    elif fault == "expired":
        freezer.tick(timedelta(minutes=5))
        fresh(hass)
    else:
        c.raw_config["reserve_mode"] = "shadow"
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 0
    assert not c.data["inverter_recommendation"]
    assert not c.live_ac.state.active
    assert calls[-1] == (LIMIT, 0)


async def test_manual_relays_and_converter_do_not_revoke_live_ac(live, hass):
    c, calls, *_ = live
    await c.live_ac.run()
    c.async_request_refresh = AsyncMock()
    await c.async_set_support_manual("dc24", True)
    await c.async_set_support_manual("dc48", True)
    hass.states.async_set(PSU24, "on")
    hass.states.async_set(DCDC, "off")
    hass.states.async_set(PSU48, "on")

    await c.live_ac.run()

    assert c.data["inverter_recommendation"]
    assert float(hass.states.get(LIMIT).state) == 2300
    assert calls == [(LIMIT, 2300)]


async def test_no_signal_reports_means_timer_revokes_stale_permission(
    live, hass, freezer
):
    c, calls, *_ = live
    c.live_ac.start()
    c.live_ac.start()  # Starting twice must not install competing timers.
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(hass.states.get(LIMIT).state) == 2300
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert float(hass.states.get(LIMIT).state) == 0
    assert c.live_ac.diagnostics["reason"] == "soc_unavailable"
    c.live_ac.stop()
    fresh(hass)
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]


async def test_kw_and_pending_confirmation_are_not_assumed_success(live, hass):
    c, calls, dead, _ = live
    hass.states.async_set("sensor.house", "2", {"unit_of_measurement": "kW"})
    dead.add(LIMIT)
    await c.live_ac.run()
    assert c.live_ac.limit_w == 2300
    assert not c.data["inverter_recommendation"]
    dead.clear()
    await c.live_ac.run()
    assert c.data["inverter_recommendation"]


async def test_revocation_retries_until_confirmed(live, hass):
    c, calls, dead, _ = live
    await c.live_ac.run()
    dead.add(LIMIT)
    hass.states.async_set("sensor.house", "unavailable")
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 2300
    assert not c.live_ac.diagnostics["confirmed"]
    dead.clear()
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 0


async def test_delayed_release_cannot_survive_new_psu_request(live, hass):
    c, calls, *_ = live
    original = c._set_number_value

    async def change_source(entity, value, **kwargs):
        result = await original(entity, value, **kwargs)
        if value:
            hass.states.async_set(PSU48, "on")
        return result

    c._set_number_value = change_source
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 0
    assert not c.data["inverter_recommendation"]
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]


@pytest.mark.parametrize("source_activates", [False, True], ids=["clear", "dc24-on"])
async def test_fast_path_waits_for_source_owner_and_rechecks(
    live, hass, monkeypatch, source_activates
):
    c, calls, *_ = live
    lock = c._switch_lock
    acquire = lock.acquire
    waiting = asyncio.Event()

    async def observed_acquire():
        assert lock.locked()
        waiting.set()
        return await acquire()

    task = None
    try:
        async with lock:
            monkeypatch.setattr(lock, "acquire", observed_acquire)
            task = asyncio.create_task(c.live_ac.run())
            # The waiter cannot run until observed_acquire yields to the real,
            # occupied lock.
            await asyncio.wait_for(waiting.wait(), timeout=5)
            assert not task.done()
            assert calls == []
            assert hass.states.is_state(PSU24, "off")
            if source_activates:
                hass.states.async_set(PSU24, "on")
    finally:
        if task is not None:
            await task
    if source_activates:
        assert calls == []
        assert hass.states.is_state(LIMIT, "0")
        assert c.live_ac.diagnostics["reason"] == "dc_supply"
    else:
        assert calls == [(LIMIT, 2300)]
        assert float(hass.states.get(LIMIT).state) == 2300
        assert c.live_ac.diagnostics["reason"] == "measured_ac_demand"


async def test_plan_permission_survives_missing_optional_live_meter(live, hass):
    c, calls, *_ = live
    await c.live_ac.run()
    c._reserve_inverter_limit_w = 2300
    hass.states.async_set("sensor.house", "unavailable")
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 2300
    assert c.data["inverter_recommendation"]


async def test_shutdown_never_writes(live):
    c, calls, *_ = live
    c._actuation_shutdown = True
    c.live_ac._tick(dt_util.utcnow())
    await c.live_ac.run()
    assert calls == []


async def test_plan_executor_permission_is_revoked_even_before_first_live_tick(
    live, hass
):
    c, calls, *_ = live
    assert await c._confirm_inverter_limit(False, {})
    assert float(hass.states.get(LIMIT).state) == 2300
    hass.states.async_set("sensor.pv", "unavailable")
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 0


async def test_real_reserve_plan_keeps_forecast_but_releases_measured_load(live, hass):
    from dataclasses import replace

    from custom_components.battery_manager.core import plan
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    c, calls, *_ = live
    config = c.build_system_config()
    config = replace(
        config,
        battery=replace(
            config.battery, capacity_wh=1000, eta_charge=1, eta_discharge=1
        ),
        inverter=replace(config.inverter, max_power_w=1000, eta=1, standby_power_w=0),
        charger=replace(config.charger, max_power_w=2000, eta=1, standby_power_w=0),
        reserve=replace(config.reserve, upper_pv_factor=1),
        support=replace(config.support, native48_base_w=0),
    )
    now = dt_util.now()
    inputs = PlanInputs(
        now,
        80,
        tuple(
            HourSlot(i, now + timedelta(hours=i), 1, (now.hour + i) % 24, pv, ac, 0)
            for i, (pv, ac) in enumerate(((0, 100), (0, 600), (300, 0)))
        ),
    )
    result = plan(config, inputs)
    assert not result.inverter_on
    assert result.trajectory.flows[1].inverter_output_wh > 0
    c.raw_config["inverter_max_power_w"] = 1000
    c.live_ac.set_plan(config, inputs, result)
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 1000
    assert not result.inverter_on
    # Updating the same plan cannot accidentally restore its zero limit.
    c._coordinated_inverter_target = bool(c.live_ac.refresh())
    await c._apply_coordinated_support(result, config, now)
    await c._switch_task
    assert float(hass.states.get(LIMIT).state) == 1000
    assert calls == [(LIMIT, 1000)]


async def test_budget_refresh_is_requested_before_expiry(live, monkeypatch):
    from types import SimpleNamespace

    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    c, *_ = live
    now = dt_util.now()
    inputs = PlanInputs(now, 80, (HourSlot(0, now, 1, now.hour, 0, 100, 0),))
    from unittest.mock import Mock

    timer = Mock(return_value=Mock())
    monkeypatch.setattr(
        "custom_components.battery_manager.coordinator.async_track_point_in_time", timer
    )
    BatteryManagerCoordinator._arm_plan_boundary(
        c, inputs, SimpleNamespace(load_plans=(), cascade_plans=())
    )
    assert timer.call_args.args[2] == dt_util.as_utc(now) + timedelta(minutes=4)


@pytest.mark.parametrize(
    "grid,ac_in,ac_out,expected",
    [
        (1500, -500, -500, 1500),
        (0, -1800, -300, 1500),
        (-300, -800, -1000, 0),
        (0, -50, 10, 60),
    ],
)
async def test_direct_ac_balance_excludes_dc_and_counts_solar_once(
    live, hass, grid, ac_in, ac_out, expected
):
    c, calls, *_ = live
    from custom_components.battery_manager.const import LIVE_AC_POWER_KEYS

    for key, entity, value in zip(
        LIVE_AC_POWER_KEYS,
        ("sensor.net", "sensor.ac_in", "sensor.ac_out"),
        (grid, ac_in, ac_out),
        strict=True,
    ):
        c.raw_config[key] = entity
        hass.states.async_set(entity, str(value / 1000), {"unit_of_measurement": "kW"})
    assert c.live_ac.sources_configured()
    assert c.live_ac.measured_demand() == expected
    await c.live_ac.run()
    assert (float(hass.states.get(LIMIT).state) > 0) is (expected >= 100)
    # An incomplete direct binding must not silently switch to another balance.
    c.raw_config["live_ac_output_power_entity"] = None
    await c.live_ac.run()
    assert c.live_ac.measured_demand() is None
    assert float(hass.states.get(LIMIT).state) == 0


async def test_direct_ac_sources_are_individually_fresh(live, hass, freezer):
    c, calls, *_ = live
    from custom_components.battery_manager.const import LIVE_AC_POWER_KEYS

    for key, value in zip(LIVE_AC_POWER_KEYS, (1500, 0, 0), strict=True):
        c.raw_config[key] = "sensor." + key
        hass.states.async_set("sensor." + key, str(value), {"unit_of_measurement": "W"})
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 2300
    freezer.tick(timedelta(seconds=31))
    fresh(hass)
    for key in LIVE_AC_POWER_KEYS[:2]:
        s = hass.states.get(c.raw_config[key])
        hass.states.async_set(
            s.entity_id, s.state, dict(s.attributes), force_update=True
        )
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 0
    assert c.live_ac.diagnostics["reason"] == "measurement_unavailable"


async def test_small_remaining_budget_switches_off_instead_of_throttling(live, hass):
    c, calls, *_ = live
    await c.live_ac.run()
    config = c.live_ac.envelope.config
    floor = 50 + max(
        config.control.soc_buffer_percent, config.control.hysteresis_percent
    )
    # Ten remaining Wh cannot sustain full permission during the 35-s window.
    hass.states.async_set(
        "sensor.test_soc", str(floor + 10 / config.battery.capacity_wh * 100)
    )
    await c.live_ac.run()
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]
    assert c.live_ac.diagnostics["reason"] == "reserve_budget"
    assert not c.data["inverter_recommendation"]


@pytest.mark.parametrize("fault", ["budget", "expired", "stale_soc", "grid", "source"])
async def test_planned_full_permission_is_guarded_without_optional_load_meters(
    live, hass, freezer, fault
):
    from dataclasses import replace

    c, calls, *_ = live
    c._reserve_inverter_limit_w = 2300
    c.live_ac.envelope = replace(
        c.live_ac.envelope, floor_percent=90, planned_floor_percent=50
    )
    hass.states.async_set("sensor.house", "unavailable")
    assert await c._confirm_inverter_limit(False, {})
    assert calls == [(LIMIT, 2300)]
    assert c.live_ac.limit_w == 0  # Only the forecast permission is active.
    c.live_ac.start()
    if fault == "budget":
        config = c.live_ac.envelope.config
        floor = 50 + config.control.hysteresis_percent
        hass.states.async_set(
            "sensor.test_soc", str(floor + 10 / config.battery.capacity_wh * 100)
        )
    elif fault == "expired":
        c.live_ac.envelope = replace(c.live_ac.envelope, expires=dt_util.utcnow())
    elif fault == "stale_soc":
        freezer.tick(timedelta(seconds=31))
    elif fault == "grid":
        hass.states.async_set("binary_sensor.grid", "off")
    else:
        hass.states.async_set(PSU48, "on")
    freezer.tick(timedelta(seconds=5))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]
    assert not c.data["inverter_recommendation"]
    assert c.live_ac.diagnostics["planned_limit_w"] == 0
    c.live_ac.stop()


async def test_delayed_planned_release_rechecks_its_budget(live, hass):
    from dataclasses import replace

    c, calls, *_ = live
    c._reserve_inverter_limit_w = 2300
    c.live_ac.envelope = replace(
        c.live_ac.envelope, floor_percent=90, planned_floor_percent=50
    )
    original = c._set_number_value

    async def consume_budget(entity, value, **kwargs):
        confirmed = await original(entity, value, **kwargs)
        if value:
            hass.states.async_set("sensor.test_soc", "50")
        return confirmed

    c._set_number_value = consume_budget
    assert not await c._confirm_inverter_limit(False, {})
    await c.live_ac.run()
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]
    assert not c.data["inverter_recommendation"]


async def test_guard_does_not_take_ownership_of_legacy_inverter(live, hass):
    c, calls, *_ = live
    c.raw_config["reserve_mode"] = "off"
    c._reserve_inverter_limit_w = None
    assert await c._confirm_inverter_limit(False, {})
    await c.live_ac.run()
    assert calls == [(LIMIT, 2300)]
    assert float(hass.states.get(LIMIT).state) == 2300


async def test_timer_cannot_start_planned_permission_before_source_owner(live):
    from dataclasses import replace

    c, calls, *_ = live
    c._reserve_inverter_limit_w = 2300
    c.live_ac.envelope = replace(
        c.live_ac.envelope, floor_percent=90, planned_floor_percent=50
    )
    await c.live_ac.run()
    assert c.live_ac.diagnostics["planned_limit_w"] == 2300
    assert calls == []


def _publish_forecast_headroom(live, hass):
    from dataclasses import replace

    from custom_components.battery_manager.core import plan
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    c, calls, *_ = live
    config = c.build_system_config()
    config = replace(
        config,
        battery=replace(
            config.battery, capacity_wh=1000, eta_charge=1, eta_discharge=1
        ),
        inverter=replace(config.inverter, max_power_w=1000, eta=1, standby_power_w=0),
        charger=replace(config.charger, max_power_w=2000, eta=1, standby_power_w=0),
        control=replace(config.control, hysteresis_percent=0),
        reserve=replace(config.reserve, upper_pv_factor=1),
        support=replace(config.support, native48_base_w=0),
    )
    now = dt_util.now()
    hass.states.async_set("sensor.pv_today", "0.9")
    inputs = PlanInputs(
        now,
        80,
        (
            HourSlot(0, now, 1, now.hour, 0, 600, 0),
            HourSlot(1, now + timedelta(hours=1), 1, (now.hour + 1) % 24, 900, 0, 0),
        ),
        pv_daily_credit=((now.date(), 0.9),),
    )
    result = plan(config, inputs)
    assert result.inverter_on
    c.raw_config["inverter_max_power_w"] = 1000
    c._reserve_inverter_limit_w = result.trajectory.flows[0].inverter_limit_w
    hass.states.async_set("sensor.house", "unavailable")
    c._last_planner_recording = (config, inputs, result)
    c.live_ac.set_plan(config, inputs, result)
    c._last_planner_recording_revision = c.live_ac.plan_revision
    return c, calls


async def test_real_forecast_headroom_funds_full_permission_without_live_meters(
    live, hass
):
    c, calls = _publish_forecast_headroom(live, hass)
    assert c.live_ac.limit_w == 0
    assert c.live_ac.planned_limit() == 1000
    assert await c._confirm_inverter_limit(False, {})
    assert calls == [(LIMIT, 1000)]
    # Spending the forecast headroom revokes the plan itself, not just live AC.
    hass.states.async_set(
        "sensor.test_soc", str(c.live_ac.envelope.planned_floor_percent)
    )
    await c.live_ac.run()
    assert calls == [(LIMIT, 1000), (LIMIT, 0)]


async def test_timer_rechecks_forecast_after_waiting_for_source_lock(live, hass):
    from unittest.mock import patch

    c, calls = _publish_forecast_headroom(live, hass)
    assert await c._confirm_inverter_limit(False, {})
    assert calls == [(LIMIT, 1000)]
    calls.clear()
    # The timer owns the previous positive limit but still waits on another
    # source owner before it can maintain that permission.
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")
    about_to_wait = asyncio.Event()
    reconcile = c.live_ac._reconcile_pv_sources

    async def before_lock():
        await reconcile()
        about_to_wait.set()

    with patch.object(c.live_ac, "_reconcile_pv_sources", side_effect=before_lock):
        async with c._switch_lock:
            task = asyncio.create_task(c.live_ac.run())
            await asyncio.wait_for(about_to_wait.wait(), timeout=5)
            hass.states.async_set("sensor.pv_today", "0")
            assert c.live_ac.planned_limit() == 0
        await task

    assert calls == []
    assert not c.data["inverter_recommendation"]
    assert c.live_ac.diagnostics["reason"] == "pv_forecast_evidence_lost"


async def test_timer_withdraws_inverter_limit_when_pv_evidence_is_lost_during_write(
    live,
    hass,
):
    from unittest.mock import patch

    c, calls = _publish_forecast_headroom(live, hass)
    assert await c._confirm_inverter_limit(False, {})
    calls.clear()
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")
    # Measured AC demand alone does not replace the forecast energy budget.
    hass.states.async_set("sensor.house", "2000", {"unit_of_measurement": "W"})
    write = c._set_number_value

    async def withdraw_after_acceptance(entity, value, **kwargs):
        accepted = await write(entity, value, **kwargs)
        if value > 0:
            hass.states.async_set("sensor.pv_today", "0")
        return accepted

    with patch.object(c, "_set_number_value", side_effect=withdraw_after_acceptance):
        await c.live_ac.run()

    assert calls == [(LIMIT, 1000), (LIMIT, 0)]
    assert not c.data["inverter_recommendation"]
    assert c.live_ac.diagnostics["reason"] == "pv_forecast_evidence_lost"


@pytest.mark.parametrize(
    ("change", "phase"),
    [
        ("price", "before"),
        ("price", "after"),
        ("profile", "before"),
        ("profile", "after"),
        ("diagnostics", "before"),
    ],
)
async def test_live_inverter_rechecks_published_price_and_profile_evidence(
    live, hass, monkeypatch, change, phase
):
    c, calls = _publish_forecast_headroom(live, hass)
    config, forecast_inputs, result = c._last_planner_recording
    limit = c._reserve_inverter_limit_w
    now = dt_util.now()
    market = "sensor.live_inverter_prices"
    prices = {
        "data": [
            {
                "start_time": now.isoformat(),
                "end_time": (now + timedelta(hours=1)).isoformat(),
                "price_eur_per_mwh": 120,
            }
        ],
        "unit_of_measurement": "EUR/MWh",
    }
    if change == "price":
        c.raw_config[CONF_MARKET_ENTITY] = market
        hass.states.async_set(market, "120", prices)
    if change == "profile":
        await c.learner.async_set_vacation(True)
    capture, _, captured_inputs = await c._capture_plan_inputs(
        now, hass.loop.time(), 80, c._get_forecasts(now), 0
    )
    assert bool(captured_inputs.market_prices) is (change == "price")
    inputs = replace(
        forecast_inputs,
        market_prices=captured_inputs.market_prices,
        soc_coordinate=captured_inputs.soc_coordinate,
    )
    c._publish_actor_authority(
        CyclePlan(capture, config, inputs, result, True, {}, False, limit)
    )
    assert c.live_ac.envelope.plan_inputs is inputs
    assert c.live_ac.planned_limit() == 1000
    assert float(hass.states.get(LIMIT).state) == 0
    hass.states.async_set("sensor.house", "2000", {"unit_of_measurement": "W"})

    async def change_evidence():
        if change == "price":
            hass.states.async_set(market, STATE_UNAVAILABLE, prices)
        elif change == "profile":
            await c.learner.async_set_vacation(False)
        else:
            c.learner.data["diagnostics"] = {"test": "updated"}
            c.async_update_listeners()

    if phase == "before":
        await change_evidence()
    else:
        write = c._set_number_value

        async def change_after_dispatch(entity, value, **kwargs):
            written = await write(entity, value, **kwargs)
            if entity == LIMIT and value > 0:
                await change_evidence()
            return written

        monkeypatch.setattr(c, "_set_number_value", change_after_dispatch)
    await c.live_ac.run()
    expected = [(LIMIT, 1000)] if change == "diagnostics" else []
    if phase == "after":
        expected = [(LIMIT, 1000), (LIMIT, 0)]
    assert calls == expected
    assert float(hass.states.get(LIMIT).state) == (
        1000 if change == "diagnostics" else 0
    )
    assert c.live_ac.planned_limit() == (1000 if change == "diagnostics" else 0)


async def test_meter_proven_dc_pv_transfer_does_not_spend_stale_inverter_budget(
    live,
    hass,
):
    from dataclasses import replace

    from custom_components.battery_manager.const import CONF_DC_LOAD_ENTITY

    c, calls = _publish_forecast_headroom(live, hass)
    c.live_ac.envelope = replace(
        c.live_ac.envelope, dc_sources=(True, True), support_required=True
    )
    for entity in (PSU24, PSU48):
        hass.states.async_set(entity, "on")
    hass.states.async_set(DCDC, "off")
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.dc"
    hass.states.async_set("sensor.dc", "100", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.house", "200", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.import", "0", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.pv_today", "0")

    await c.live_ac.run()

    assert calls == [(PSU48, False), (DCDC, True), (PSU24, False)]
    assert c._coordinated_support_diag["pv_priority"]
    assert float(hass.states.get(LIMIT).state) == 0


@pytest.mark.parametrize("current_price", [100, None])
@pytest.mark.parametrize("soft_target", [None, 85])
async def test_real_market_plan_keeps_energy_for_later_peak_despite_measured_load(
    live, hass, current_price, soft_target
):
    from dataclasses import replace

    from custom_components.battery_manager.core.model import (
        HourSlot,
        MarketPrice,
        PlanInputs,
    )
    from custom_components.battery_manager.core.optimize import plan

    c, calls, *_ = live
    config = c.live_ac.envelope.config
    config = replace(
        config,
        battery=replace(
            config.battery, capacity_wh=1000, eta_charge=1, eta_discharge=1
        ),
        inverter=replace(config.inverter, max_power_w=2300, eta=1, standby_power_w=0),
        charger=replace(config.charger, max_power_w=2000, eta=1, standby_power_w=0),
        control=replace(config.control, hysteresis_percent=0),
        reserve=replace(
            config.reserve, upper_pv_factor=1, soft_soc_ceiling_percent=soft_target
        ),
        support=replace(config.support, native48_base_w=0),
    )
    now = dt_util.now()
    inputs = PlanInputs(
        now,
        80,
        tuple(
            HourSlot(i, now + timedelta(hours=i), 1, (now.hour + i) % 24, pv, ac, 0)
            for i, (pv, ac) in enumerate([(0, 600), (0, 500), (300, 0), (0, 550)])
        ),
        market_prices=tuple(
            MarketPrice(now + timedelta(hours=i), now + timedelta(hours=i + 1), p)
            for i, p in enumerate([current_price, 300, 100, None])
            if p is not None
        ),
    )
    result = plan(config, inputs)
    assert not result.inverter_on
    assert result.trajectory.flows[1].inverter_output_wh > 0
    assert (
        result.trajectory.reserve_decision.market_ranking_reason == "weighted_partial"
    )
    c.live_ac.set_plan(config, inputs, result)
    await c.live_ac.run()
    assert not calls
    assert c.live_ac.limit_w == 0
    assert c.live_ac.diagnostics["available_wh"] == 0

    decision = result.trajectory.reserve_decision
    assert decision.joint is not None
    assert decision.headroom_wh == 0
    assert c.live_ac.envelope.accepted_budget_wh == 0
    assert c.live_ac.envelope.override_demand_w is None
    # A stronger unexpected load cannot borrow a future price-selected battery
    # allocation. Such an exchange needs another complete physical proof.
    hass.states.async_set("sensor.house", "2500", {"unit_of_measurement": "W"})
    await c.live_ac.run()
    assert c.live_ac.measured_demand() == 2000
    assert not calls
    assert c.live_ac.limit_w == 0
    assert c.live_ac.diagnostics["available_wh"] == 0
    assert c.live_ac.diagnostics["reason"] == "reserve_budget"
    # A consumer cycling down also leaves the reserved future peak untouched.
    hass.states.async_set("sensor.house", "1200", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.import", "700", {"unit_of_measurement": "W"})
    await c.live_ac.run()
    assert not calls
    assert c.live_ac.limit_w == 0
    assert c.live_ac.diagnostics["available_wh"] == 0


async def test_price_boundary_expires_permission_and_schedules_replanning(
    live, hass, monkeypatch
):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
    from custom_components.battery_manager.core.model import (
        HourSlot,
        MarketPrice,
        PlanInputs,
    )
    from custom_components.battery_manager.core.optimize import plan

    c, *_ = live
    now = dt_util.now()
    boundary = now + timedelta(seconds=30)
    config = c.live_ac.envelope.config
    inputs = PlanInputs(
        now,
        80,
        (HourSlot(0, now, 1, now.hour, 0, 100, 0),),
        market_prices=(
            MarketPrice(now, boundary, 100),
            MarketPrice(boundary, now + timedelta(minutes=15), 300),
        ),
    )
    c.live_ac.set_plan(config, inputs, plan(config, inputs))
    assert c.live_ac.envelope.expires == dt_util.as_utc(boundary)
    timer = Mock(return_value=Mock())
    monkeypatch.setattr(
        "custom_components.battery_manager.coordinator.async_track_point_in_time", timer
    )
    BatteryManagerCoordinator._arm_plan_boundary(
        c, inputs, SimpleNamespace(load_plans=(), cascade_plans=())
    )
    # With less than the preparation lead remaining, refresh promptly while
    # retaining the exact price-boundary expiry for existing permission.
    assert timer.call_args.args[2] == dt_util.as_utc(now) + timedelta(seconds=5)
    assert c.live_ac.envelope.expires == dt_util.as_utc(boundary)


@pytest.mark.parametrize(
    ("slot_seconds", "expiry_seconds"), [(3600, 300), (120, 120)], ids=["age", "slot"]
)
async def test_live_ac_cannot_reuse_permission_after_age_or_source_slot(
    live, hass, freezer, slot_seconds, expiry_seconds
):
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs
    from custom_components.battery_manager.core.optimize import plan

    c, calls, *_ = live
    now = dt_util.utcnow()
    duration = slot_seconds / 3600
    config = c.build_system_config()
    config = replace(
        config,
        battery=replace(
            config.battery, capacity_wh=1000, eta_charge=1, eta_discharge=1
        ),
        inverter=replace(config.inverter, max_power_w=1000, eta=1, standby_power_w=0),
        charger=replace(config.charger, max_power_w=2000, eta=1, standby_power_w=0),
        reserve=replace(config.reserve, upper_pv_factor=1),
        support=replace(config.support, native48_base_w=0),
    )
    second_slot = now + timedelta(seconds=slot_seconds)
    third_slot = second_slot + timedelta(hours=1)
    inputs = PlanInputs(
        now,
        80,
        (
            HourSlot(0, now, duration, now.hour, 0, 100 * duration, 0),
            HourSlot(1, second_slot, 1, second_slot.hour, 0, 600, 0),
            HourSlot(2, third_slot, 1, third_slot.hour, 300, 0, 0),
        ),
    )
    c.raw_config["inverter_max_power_w"] = 1000
    c.live_ac.set_plan(config, inputs, plan(config, inputs))
    expiry = now + timedelta(seconds=expiry_seconds)
    assert c.live_ac.envelope.expires == expiry

    freezer.move_to(expiry - timedelta(microseconds=1))
    fresh(hass)
    await c.live_ac.run()
    assert calls == [(LIMIT, 1000)], c.live_ac.diagnostics
    assert float(hass.states.get(LIMIT).state) == 1000

    freezer.move_to(expiry)
    fresh(hass)
    await c.live_ac.run()
    assert calls == [(LIMIT, 1000), (LIMIT, 0)]
    assert hass.states.is_state(BLOCK, "on")
    assert c.live_ac.diagnostics["reason"] == "plan_expired"

    freezer.tick(timedelta(seconds=1))
    fresh(hass)
    assert c.live_ac.measured_demand() == 1500
    await c.live_ac.run()
    assert calls == [(LIMIT, 1000), (LIMIT, 0)]
    assert float(hass.states.get(LIMIT).state) == 0
    assert not c.data["inverter_recommendation"]


async def test_expected_forecast_withdraws_permission_despite_high_p90_and_missing_meters(
    live, hass
):
    """A revised expected forecast revokes confirmed ON without a hold delay."""
    from dataclasses import replace

    from custom_components.battery_manager.core.model import HourSlot, PlanInputs
    from custom_components.battery_manager.core.optimize import plan

    c, calls, *_ = live
    config = c.build_system_config()
    config = replace(
        config,
        battery=replace(
            config.battery, capacity_wh=1000, eta_charge=1, eta_discharge=1
        ),
        inverter=replace(config.inverter, max_power_w=1000, eta=1, standby_power_w=0),
        charger=replace(config.charger, max_power_w=2000, eta=1, standby_power_w=0),
        support=replace(config.support, native48_base_w=0),
    )
    now = dt_util.now()
    inputs = PlanInputs(
        now,
        80,
        (
            HourSlot(0, now, 1, now.hour, 0, 600, 0),
            HourSlot(1, now + timedelta(hours=1), 1, (now.hour + 1) % 24, 900, 0, 0),
        ),
    )
    before = plan(config, inputs)
    assert before.inverter_on
    c.raw_config["inverter_max_power_w"] = 1000
    c._reserve_inverter_limit_w = before.trajectory.flows[0].inverter_limit_w
    hass.states.async_set("sensor.house", "unavailable")
    c.live_ac.set_plan(config, inputs, before)
    assert await c._confirm_inverter_limit(False, {})
    assert calls == [(LIMIT, 1000)]

    revised = replace(
        inputs,
        slots=(
            inputs.slots[0],
            replace(inputs.slots[1], pv_wh=100, pv_p10_wh=50, pv_p90_wh=900),
        ),
    )
    after = plan(config, revised)
    assert not after.inverter_on
    c._reserve_inverter_limit_w = after.trajectory.flows[0].inverter_limit_w
    c.live_ac.set_plan(config, revised, after)
    await c.live_ac.run()
    assert calls == [(LIMIT, 1000), (LIMIT, 0)]
    assert c.live_ac.diagnostics["reason"] == "measurement_unavailable"
    assert c.live_ac.planned_limit() == 0


async def test_coordinate_hold_revokes_old_ac_budget_and_requires_fresh_replan(
    live, hass
):
    from dataclasses import replace

    c, calls, *_ = live
    stamp = c.voltage_gate.coordinate_snapshot(dt_util.now())
    c.live_ac.envelope = replace(c.live_ac.envelope, soc_coordinate=stamp)
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 2300
    monitor = c.voltage_gate.monitor
    monitor.epoch, monitor.phase, monitor.generation, monitor.has_reconciled = (
        1,
        "settling",
        2,
        True,
    )
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 0
    assert c.live_ac.diagnostics["reason"] == "soc_coordinate_hold"
    monitor.phase, monitor.generation = "tracking", 3
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 0
    c.live_ac.envelope = replace(
        c.live_ac.envelope,
        soc_coordinate=c.voltage_gate.coordinate_snapshot(dt_util.now()),
    )
    await c.live_ac.run()
    assert float(hass.states.get(LIMIT).state) == 2300


@pytest.mark.parametrize(
    "dc,pv,expected", [(None, 2000, False), (100, 400, False), (100, 2000, True)]
)
async def test_held_direct_pv_requires_fresh_complete_dc_and_prospective_load(
    live, hass, dc, pv, expected
):
    from custom_components.battery_manager.const import CONF_DC_LOAD_ENTITY

    c, *_ = live
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.actual_dc"
    hass.states.async_set("sensor.house", "100", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.pv", str(pv), {"unit_of_measurement": "W"})
    if dc is not None:
        hass.states.async_set("sensor.actual_dc", str(dc), {"unit_of_measurement": "W"})
    assert c.live_ac.load_pv_permission(300) is expected


async def test_coordinate_changes_during_inverter_ack_are_physically_revoked(
    live, hass
):
    c, calls, *_ = live
    original = c._confirm_inverter_limit

    async def late_limit(blocked, diag):
        result = await original(blocked, diag)
        if not blocked:
            c.voltage_gate.monitor.epoch += 1
            c.voltage_gate.monitor.generation += 1
            c.voltage_gate.monitor.phase = "settling"
            c.voltage_gate.monitor.has_reconciled = True
        return result

    c._confirm_inverter_limit = late_limit
    await c.live_ac.run()
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]
    assert float(hass.states.get(LIMIT).state) == 0
    assert not c._inverter_recommendation


@pytest.mark.parametrize("pending_power", [600, None])
async def test_direct_pv_proof_accounts_for_other_pending_load_starts(
    live, hass, pending_power
):
    from types import SimpleNamespace

    from custom_components.battery_manager.const import (
        CONF_DC_LOAD_ENTITY,
        SUBENTRY_TYPE_LOAD,
    )
    from custom_components.battery_manager.load_actuation import ActorRequest

    c, *_ = live
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.actual_dc"
    for entity, value in (
        ("sensor.house", 100),
        ("sensor.pv", 1000),
        ("sensor.actual_dc", 100),
    ):
        hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})
    assert c.live_ac.load_pv_permission(300)
    original_entry = c.entry
    c.entry = SimpleNamespace(
        subentries={
            "pending": SimpleNamespace(
                subentry_type=SUBENTRY_TYPE_LOAD,
                data={
                    "control_switch_entity": "switch.pending",
                    "power_w": pending_power,
                },
            )
        }
    )
    c._load_actor_requests["switch.pending"] = ActorRequest(True, dt_util.now())
    try:
        assert not c.live_ac.load_pv_permission(300)
    finally:
        c.entry = original_entry
        c._load_actor_requests.pop("switch.pending")


@pytest.mark.parametrize("mode", ["active", "off"])
@pytest.mark.parametrize("envelope_state", ["missing", "expired"])
@pytest.mark.parametrize("source", [PSU24, PSU48])
async def test_coordinate_hold_restore_preserves_confirmed_psu_source(
    live, hass, mode, envelope_state, source
):
    from dataclasses import replace
    from unittest.mock import Mock

    c, calls, *_ = live
    c.raw_config["reserve_mode"] = mode
    c._schedule_replan = Mock()
    c.voltage_gate.coordinate_snapshot(dt_util.now())
    c.voltage_gate.monitor.phase = "settling"
    c.voltage_gate.monitor.has_reconciled = True
    c._last_planner_recording = None
    c.live_ac.envelope = (
        None
        if envelope_state == "missing"
        else replace(
            c.live_ac.envelope, expires=dt_util.utcnow() - timedelta(seconds=1)
        )
    )
    hass.states.async_set(source, "on")
    if source == PSU24:
        hass.states.async_set(DCDC, "off")
    calls.clear()
    await c._execute_coordinated_support(
        {"dc24": False, "dc48": False}, False, c.build_system_config(), dt_util.now()
    )
    assert (source, False) not in calls
    assert hass.states.is_state(source, "on")
    assert not c._inverter_recommendation


@pytest.mark.parametrize("mode", ["active", "off"])
async def test_coordinate_revoked_after_psu48_off_ack_restores_prior_source(
    live, hass, mode
):
    from unittest.mock import Mock

    c, calls, *_ = live
    c.raw_config["reserve_mode"] = mode
    c._schedule_replan = Mock()
    c.live_ac.envelope = None
    c.voltage_gate.coordinate_snapshot(dt_util.now())
    hass.states.async_set(PSU48, "on")
    original = c._switch_entity

    async def late_off(entity, on, **kw):
        result = await original(entity, on, **kw)
        if entity == PSU48 and not on:
            c.voltage_gate.monitor.phase = "settling"
            c.voltage_gate.monitor.has_reconciled = True
            c.voltage_gate.monitor.generation += 1
        return result

    c._switch_entity = late_off
    calls.clear()
    await c._execute_coordinated_support(
        {"dc24": False, "dc48": False}, False, c.build_system_config(), dt_util.now()
    )
    assert (PSU48, False) in calls and (PSU48, True) in calls
    assert hass.states.is_state(PSU48, "on")
    assert not c._inverter_recommendation


async def test_shared_reservation_waits_for_covered_poststart_electrical_balance(
    live, hass, freezer
):
    from custom_components.battery_manager.const import CONF_DC_LOAD_ENTITY

    c, *_ = live
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.actual_dc"
    for entity, value in (
        ("sensor.house", 100),
        ("sensor.pv", 600),
        ("sensor.actual_dc", 80),
        ("sensor.start_input", 0),
    ):
        hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})
    assert c.live_ac.reserve_pv_start(
        "cascade:first", 300, input_entity="sensor.start_input"
    )
    c.live_ac.confirm_pv_start("cascade:first")
    assert not c.live_ac.reserve_pv_start("load:second", 300)
    # ON alone and even a later house publication do not prove the new input
    # load has entered the shared balance.
    freezer.tick(timedelta(seconds=1))
    for entity, value in (
        ("sensor.house", 400),
        ("sensor.pv", 600),
        ("sensor.actual_dc", 80),
        ("sensor.start_input", 0),
    ):
        hass.states.async_set(
            entity, str(value), {"unit_of_measurement": "W"}, force_update=True
        )
    assert not c.live_ac.load_pv_permission(50)
    assert "cascade:first" in c.live_ac._pv_start_reservations
    hass.states.async_set(
        "sensor.start_input", "300", {"unit_of_measurement": "W"}, force_update=True
    )
    assert not c.live_ac.load_pv_permission(50)
    freezer.tick(timedelta(seconds=1))
    for entity, value in (
        ("sensor.house", 400),
        ("sensor.pv", 600),
        ("sensor.actual_dc", 80),
    ):
        hass.states.async_set(
            entity, str(value), {"unit_of_measurement": "W"}, force_update=True
        )
    assert c.live_ac.load_pv_permission(50)
    assert "cascade:first" not in c.live_ac._pv_start_reservations


@pytest.mark.parametrize(
    "invalid",
    [
        "no_config",
        "invalid_power",
        "missing_soc",
        "stale_soc",
        "no_pv",
        "no_dc",
        "missing_house",
        "partial_channels",
    ],
)
async def test_independent_start_proof_rejects_missing_or_invalid_physical_channels(
    live, hass, freezer, invalid
):
    from custom_components.battery_manager.const import CONF_DC_LOAD_ENTITY

    c, *_ = live
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.actual_dc"
    hass.states.async_set("sensor.actual_dc", "80", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.house", "100", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.pv", "3000", {"unit_of_measurement": "W"})
    power = 300
    if invalid == "no_config":
        c.live_ac.envelope = None
        c._last_planner_recording = None
    elif invalid == "invalid_power":
        power = float("nan")
    elif invalid == "missing_soc":
        hass.states.async_remove("sensor.test_soc")
    elif invalid == "stale_soc":
        freezer.tick(timedelta(seconds=31))
    elif invalid == "no_pv":
        hass.states.async_set("sensor.pv", "0", {"unit_of_measurement": "W"})
    elif invalid == "no_dc":
        hass.states.async_remove("sensor.actual_dc")
    elif invalid == "missing_house":
        hass.states.async_remove("sensor.house")
    else:
        c.raw_config["live_ac_grid_power_entity"] = "sensor.missing_channel"
    assert not c.live_ac.load_pv_permission(power)


@pytest.mark.parametrize("net_w,expected", [(-1000, True), (-50, False)])
async def test_direct_pv_uses_complete_signed_ac_balance_instead_of_gross_pv(
    live, hass, net_w, expected
):
    from dataclasses import replace

    from custom_components.battery_manager.const import (
        CONF_DC_LOAD_ENTITY,
        LIVE_AC_POWER_KEYS,
    )

    c, *_ = live
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.actual_dc"
    hass.states.async_set("sensor.actual_dc", "80", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.pv", "2000", {"unit_of_measurement": "W"})
    c.live_ac.envelope = replace(c.live_ac.envelope, dc_forecast_w=80)
    for key, entity, value in zip(
        LIVE_AC_POWER_KEYS,
        ("sensor.net", "sensor.ac_in", "sensor.ac_out"),
        (net_w, 0, 0),
        strict=True,
    ):
        c.raw_config[key] = entity
        hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})
    assert c.live_ac.load_pv_permission(300) is expected
    assert c.live_ac.pv_source_permission(c.live_ac.envelope.config) is expected


async def test_settling_pv_source_cannot_replace_missing_actual_dc_with_old_forecast(
    live, hass
):
    from dataclasses import replace

    from custom_components.battery_manager.const import CONF_DC_LOAD_ENTITY

    c, *_ = live
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.missing_dc"
    hass.states.async_set("sensor.house", "100", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.pv", "2000", {"unit_of_measurement": "W"})
    c.voltage_gate.coordinate_snapshot(dt_util.now())
    c.voltage_gate.monitor.phase = "settling"
    c.voltage_gate.monitor.has_reconciled = True
    c.voltage_gate.monitor.generation += 1
    stamp = c.voltage_gate.coordinate_snapshot(dt_util.now())
    c.live_ac.envelope = replace(
        c.live_ac.envelope, soc_coordinate=stamp, dc_forecast_w=0
    )
    assert not c.live_ac.pv_source_permission(c.live_ac.envelope.config)
    hass.states.async_set("sensor.missing_dc", "80", {"unit_of_measurement": "W"})
    assert c.live_ac.pv_source_permission(c.live_ac.envelope.config)


@pytest.mark.parametrize(
    "order", list(permutations(("sensor.house", "sensor.pv", "sensor.actual_dc")))
)
@pytest.mark.parametrize("equal_timestamp", [False, True])
async def test_reservation_balance_must_follow_actual_input_start_in_all_channel_orders(
    live, hass, freezer, order, equal_timestamp
):
    from custom_components.battery_manager.const import CONF_DC_LOAD_ENTITY

    c, *_ = live
    c.raw_config[CONF_DC_LOAD_ENTITY] = "sensor.actual_dc"
    values = {"sensor.house": 100, "sensor.pv": 600, "sensor.actual_dc": 80}
    for entity, value in (*values.items(), ("sensor.start_input", 0)):
        hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})
    assert c.live_ac.reserve_pv_start(
        "cascade:first", 300, input_entity="sensor.start_input"
    )
    c.live_ac.confirm_pv_start("cascade:first")
    freezer.tick(timedelta(seconds=1))
    for entity, value in values.items():
        hass.states.async_set(
            entity, str(value), {"unit_of_measurement": "W"}, force_update=True
        )
    freezer.tick(timedelta(seconds=4))
    hass.states.async_set(
        "sensor.start_input", "300", {"unit_of_measurement": "W"}, force_update=True
    )
    assert not c.live_ac.reserve_pv_start("load:second", 300)
    assert "cascade:first" in c.live_ac._pv_start_reservations
    values["sensor.house"] = 400
    for index, entity in enumerate(order):
        if not equal_timestamp:
            freezer.tick(timedelta(seconds=1))
        hass.states.async_set(
            entity, str(values[entity]), {"unit_of_measurement": "W"}, force_update=True
        )
        allowed = c.live_ac.load_pv_permission(50)
        assert ("cascade:first" in c.live_ac._pv_start_reservations) is (
            index < 2 or equal_timestamp
        )
        if index == 2 and not equal_timestamp:
            assert allowed
        assert not c.live_ac.reserve_pv_start("load:second", 300)
    if equal_timestamp:
        assert "cascade:first" in c.live_ac._pv_start_reservations
        freezer.tick(timedelta(seconds=1))
        for entity, value in values.items():
            hass.states.async_set(
                entity, str(value), {"unit_of_measurement": "W"}, force_update=True
            )
        assert c.live_ac.load_pv_permission(50)
    assert "cascade:first" not in c.live_ac._pv_start_reservations


@pytest.mark.parametrize(
    ("house", "pv", "imported", "age", "expected"),
    [
        (None, None, 300, 0, None),
        (1200, -50, 900, 0, 1200),
        (1200, 500, 1400, 0, 1400),
        (1200, 500, 1400, 31, 700),
        (100, 500, -400, 0, 0),
    ],
)
async def test_alternative_ac_demand_needs_house_and_pv(
    live, hass, freezer, house, pv, imported, age, expected
):
    c, *_ = live
    hass.states.async_set("sensor.import", str(imported), {"unit_of_measurement": "W"})
    freezer.tick(timedelta(seconds=age))
    for entity, value in (("sensor.house", house), ("sensor.pv", pv)):
        hass.states.async_set(
            entity,
            "unavailable" if value is None else str(value),
            {"unit_of_measurement": "W"},
        )
    assert c.live_ac.measured_demand() == expected
