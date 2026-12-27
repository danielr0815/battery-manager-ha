"""Both DC supplies yield to measured PV through the coordinated HA owner."""

import asyncio
from asyncio import sleep as yield_to_loop
from datetime import timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.exceptions import ServiceNotFound
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48, execute
from test_coordinated_actuation import rig as rig
from test_dc24_stability import (
    GRID,
    IMPORT,
    KNX48,
    SOC,
    STATUS48,
    configure,
    ess_config,
    ess_power,
    powers,
    tick,
)
from test_soc_coordinate_runtime import transition

from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.core.model import HourSlot, PlanInputs
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.dc24_stability import (
    MAX_AGE,
    MIN_RUN,
    PV_REASON,
    Dc24Stability,
)
from custom_components.battery_manager.voltage_gate import (
    OFF_DWELL_SECONDS,
    ON_DWELL_SECONDS,
    requested_dc48,
)

VOLTAGE = "sensor.pv_takeover_voltage"
PLAN_WINDOW = 900
PLAN_TRIAL_TIMEOUT = PLAN_WINDOW + 120
pytestmark = pytest.mark.freeze_time(real_asyncio=True)


@pytest.fixture
def takeover(rig, hass, freezer):
    freezer.move_to("2026-12-17T10:00:00Z")
    c, calls, dead, failures = rig
    c.raw_config.update(
        battery_voltage_entity=VOLTAGE,
        native48_base_w=43,
        psu48_max_current_a=5,
        min_switch_interval_s=0,
    )
    hass.states.async_set(PSU48, "on")
    configure(c, hass, psu=True, soc=19)
    c.raw_config["dc24_live_rail_upper_w"] = 525
    c.voltage_gate.ready = True
    c._schedule_replan = Mock()
    c.async_request_refresh = AsyncMock()
    c._switch_entity = BatteryManagerCoordinator._switch_entity.__get__(c)

    async def switch(call):
        actor = call.data["entity_id"]
        on = call.service == "turn_on"
        calls.append((actor, on))
        if actor in failures:
            raise ServiceNotFound(call.domain, call.service)
        if actor not in dead:
            hass.states.async_set(actor, "on" if on else "off")

    for service in ("turn_on", "turn_off"):
        hass.services.async_register("homeassistant", service, switch)
    return c, calls, dead, failures


def report(
    hass,
    *,
    pv=900,
    battery=400,
    imported=46,
    voltage=49.49,
    grid=True,
    soc=19,
    soc_attributes=None,
    ess=False,
):
    if ess:
        ess_power(hass)
    powers(hass, pv=pv, battery=battery, imported=imported)
    hass.states.async_set(VOLTAGE, voltage, {"unit_of_measurement": "V"})
    hass.states.async_set(GRID, "on" if grid else "off")
    hass.states.async_set(SOC, str(soc), soc_attributes or {"unit_of_measurement": "%"})
    for actor in (PSU24, DCDC):
        state = hass.states.get(actor)
        if state and state.state in ("on", "off"):
            hass.states.async_set(actor, state.state, state.attributes)


async def apply_plan(
    c,
    *,
    forecast_pv=500,
    forecast_dc=100,
    refill_pv=None,
    hold_dc24=False,
    hold_dc48=False,
):
    now = dt_util.utcnow()
    inputs = PlanInputs(
        now,
        c._get_soc(now),
        tuple(
            HourSlot(
                index,
                now + timedelta(hours=index),
                1,
                (now.hour + index) % 24,
                refill_pv if index and refill_pv is not None else forecast_pv,
                0,
                forecast_dc,
            )
            for index in range(2)
        ),
    )
    config = c.build_system_config()
    result = plan(config, inputs)
    if hold_dc24 is not None:
        assert result.support_dc24_now is hold_dc24
    if hold_dc48 is not None:
        assert requested_dc48(result) is hold_dc48
    if forecast_pv and hold_dc24 is False:
        assert result.trajectory.reserve_decision.reason == PV_REASON
    elif not forecast_pv:
        assert result.trajectory.flows[0].battery_discharge_wh > 0
    c._last_planner_recording = (config, inputs, result)
    c._published_support_handover_revision = c._support_handover_revision
    c.live_ac.set_plan(config, inputs, result)
    c._last_planner_recording_revision = c.live_ac.plan_revision
    await c._apply_support_switching(result, config, now)
    await c._switch_task


async def advance(c, hass, freezer, seconds, *, forecast=None, **measurements):
    while seconds:
        step = min(60, seconds)
        tick(freezer, step)
        report(hass, **measurements)
        await apply_plan(c, **(forecast or {}))
        seconds -= step


async def periodic_control(c):
    c.live_ac._tick(dt_util.utcnow())
    await c.live_ac.task


def pause_inverter_block(hass):
    hass.states.async_set(LIMIT, "2300")
    hass.states.async_set(BLOCK, "off")
    command_received = asyncio.Event()
    confirm_block = asyncio.Event()

    async def delayed_block(call):
        assert call.data["value"] == 0
        command_received.set()
        await confirm_block.wait()
        hass.states.async_set(LIMIT, "0")
        hass.states.async_set(BLOCK, "on")

    hass.services.async_register("number", "set_value", delayed_block)
    return command_received, confirm_block


def commands(calls):
    return [(actor, on) for actor, on in calls if actor in (DCDC, PSU24, PSU48)]


async def test_measured_11am_margin_keeps_both_psus_on(takeover, hass, freezer):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass, pv=283, battery=0)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW + 1, pv=283, battery=0)

    assert commands(calls) == []
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(PSU48, "on")
    assert c.data["coordinated_support"]["dc48_stability"] == "battery_margin"


async def test_11am_mixed_source_with_43w_discharge_requests_48v_recovery(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    report(hass, pv=283, battery=-43)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, pv=283, battery=-43)
    assert commands(calls) == []
    assert hass.states.is_state(PSU48, "off")

    await advance(c, hass, freezer, 1, pv=283, battery=-43)
    await advance(c, hass, freezer, ON_DWELL_SECONDS, pv=283, battery=-43)
    assert commands(calls) == [(PSU48, True)]
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(PSU48, "on")


@pytest.mark.parametrize("psu24_on", [True, False])
async def test_stable_pv_replaces_the_two_sources_after_separate_windows(
    takeover, hass, freezer, psu24_on
):
    c, calls, *_ = takeover
    configure(c, hass, psu=psu24_on, soc=19)
    tick(freezer, MIN_RUN)
    # A running DC/DC is already represented in measured battery power.
    before_w = 400 if psu24_on else 300
    report(hass, battery=before_w)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, battery=before_w)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1, battery=before_w)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU48, "off")
    await advance(c, hass, freezer, PLAN_WINDOW - 1, battery=180)
    assert commands(calls) == [(PSU48, False)]

    await advance(c, hass, freezer, 1, battery=180)
    expected = [(PSU48, False)]
    if psu24_on:
        expected += [(DCDC, True), (PSU24, False)]
    assert commands(calls) == expected
    assert hass.states.is_state(PSU24, "off")
    assert hass.states.is_state(DCDC, "on")


@pytest.mark.parametrize(("efficiency", "rail_off"), [(1.0, True), (0.5, False)])
async def test_48v_switches_without_525w_margin_and_24v_includes_dcdc_losses(
    takeover, hass, freezer, efficiency, rail_off
):
    c, calls, *_ = takeover
    c.raw_config["dcdc_efficiency"] = efficiency
    tick(freezer, MIN_RUN)
    # 70 W exceeds the 43 W native branch. The other branch needs 57 W
    # on the rail, which is 114 W at 50% DC/DC efficiency.
    report(hass, battery=116)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW, battery=116)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU24, "on")

    await advance(c, hass, freezer, PLAN_WINDOW, battery=116)
    assert commands(calls) == (
        [(PSU48, False), (DCDC, True), (PSU24, False)] if rail_off else [(PSU48, False)]
    )
    assert hass.states.is_state(PSU48, "off")
    assert hass.states.is_state(PSU24, "off" if rail_off else "on")


async def test_live_48v_independently_follows_the_plan_to_keep_24v_on(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    c.raw_config.update(dcdc_efficiency=0.93, psu24_efficiency=0.89)
    tick(freezer, MIN_RUN)
    forecast = {"forecast_pv": 185, "forecast_dc": 149, "hold_dc24": True}
    report(hass, battery=116)
    await apply_plan(c, **forecast)
    await advance(c, hass, freezer, PLAN_WINDOW, forecast=forecast, battery=116)

    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(PSU48, "off")


async def test_five_minute_surplus_does_not_start_a_pv_transfer(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass, battery=0)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW, battery=0)
    await advance(c, hass, freezer, 300, battery=400)
    await advance(c, hass, freezer, PLAN_WINDOW, battery=0)

    assert commands(calls) == []
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(PSU48, "on")


async def test_five_minute_cloud_does_not_reverse_measured_pv_supply(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    configure(c, hass, psu=False, soc=19)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    report(hass, battery=70)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW, battery=70)
    await advance(c, hass, freezer, 300, pv=0, battery=-160)
    await advance(c, hass, freezer, PLAN_WINDOW, battery=70)

    assert commands(calls) == []
    assert hass.states.is_state(DCDC, "on")
    assert hass.states.is_state(PSU48, "off")


async def test_48v_precheck_uses_elapsed_coverage_despite_five_minute_cloud(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass, battery=116)
    await apply_plan(c)
    await advance(c, hass, freezer, 300, battery=116)
    report(hass, pv=0, battery=-3000)
    await apply_plan(c)
    await advance(c, hass, freezer, 300, pv=0, battery=-3000)
    report(hass, battery=116)
    await apply_plan(c)
    await advance(c, hass, freezer, 299, battery=116)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1, battery=116)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU24, "on")


@pytest.mark.parametrize(
    ("exported_w", "soc_attributes", "rail_off"),
    [
        (0, {"unit_of_measurement": "%"}, False),
        (300, {"unit_of_measurement": "%"}, True),
        (300, {"unit_of_measurement": "%", "restored": True}, False),
        (300, {"unit_of_measurement": "V"}, False),
    ],
)
async def test_full_battery_can_replace_24v_supply_on_verified_export(
    takeover, hass, freezer, exported_w, soc_attributes, rail_off
):
    c, calls, *_ = takeover
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    no_charge = {
        "battery": 0,
        "imported": -exported_w,
        "soc": 100,
        "voltage": 52,
        "soc_attributes": soc_attributes,
    }
    forecast = {"hold_dc24": True, "hold_dc48": True}
    if soc_attributes.get("unit_of_measurement") == "V":
        # A conflicting unit cannot build PlanInputs. Withdraw the valid SOC
        # only after the plan has been installed and exercise the live owner.
        report(hass, **{**no_charge, "soc_attributes": {"unit_of_measurement": "%"}})
        await apply_plan(c, **forecast)
        for _ in range(PLAN_WINDOW // 60):
            tick(freezer, 60)
            report(hass, **no_charge)
            assert c._get_soc(dt_util.utcnow()) is None
            await periodic_control(c)
        # No 24 V transition. The loss of SOC requires 48 V protection.
        assert commands(calls) == [(PSU48, True)]
        assert hass.states.is_state(PSU24, "on")
        assert hass.states.is_state(PSU48, "on")
        return
    report(hass, **no_charge)
    await apply_plan(c, **forecast)
    await advance(c, hass, freezer, PLAN_WINDOW, forecast=forecast, **no_charge)

    assert commands(calls) == ([(DCDC, True), (PSU24, False)] if rail_off else [])
    assert hass.states.is_state(PSU48, "off")


async def test_night_plan_allows_expected_battery_discharge(takeover, hass, freezer):
    c, calls, *_ = takeover
    freezer.move_to("2026-07-14T03:30:00Z")
    configure(c, hass, psu=False, soc=94)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    night = {"pv": 0, "battery": -100, "imported": 0, "soc": 94}
    forecast = {"forecast_pv": 0, "refill_pv": 1000}
    report(hass, **night)
    await apply_plan(c, **forecast)
    await advance(c, hass, freezer, PLAN_WINDOW * 2, forecast=forecast, **night)

    assert commands(calls) == []
    assert hass.states.is_state(DCDC, "on")
    assert hass.states.is_state(PSU48, "off")


async def test_new_pv_phase_does_not_inherit_planned_night_discharge(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    freezer.move_to("2026-07-14T03:30:00Z")
    configure(c, hass, psu=False, soc=94)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    night = {"pv": 0, "battery": -100, "imported": 0, "soc": 94}
    forecast = {"forecast_pv": 0, "refill_pv": 1000}
    report(hass, **night)
    await apply_plan(c, **forecast)
    assert c.live_ac.envelope.dc_plan.battery_phase
    await advance(c, hass, freezer, PLAN_WINDOW * 2, forecast=forecast, **night)

    morning = {"battery": -100, "imported": 0, "soc": 94}
    forecast = {"hold_dc24": None, "hold_dc48": None}
    report(hass, **morning)
    await apply_plan(c, **forecast)
    assert not c.live_ac.envelope.dc_plan.battery_phase
    await advance(c, hass, freezer, PLAN_WINDOW - 1, forecast=forecast, **morning)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1, forecast=forecast, **morning)
    assert commands(calls) == [(PSU24, True), (DCDC, False)]


async def test_night_discharge_above_the_plan_returns_24v_then_48v(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    freezer.move_to("2026-07-14T03:30:00Z")
    configure(c, hass, psu=False, soc=94)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    night = {"pv": 0, "battery": -600, "imported": 0, "soc": 94}
    forecast = {
        "forecast_pv": 0,
        "refill_pv": 1000,
        "hold_dc24": None,
        "hold_dc48": None,
    }
    report(hass, **night)
    await apply_plan(c, **forecast)
    assert c.live_ac.envelope.dc_plan.battery_phase
    await advance(c, hass, freezer, PLAN_WINDOW - 1, forecast=forecast, **night)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1, forecast=forecast, **night)
    assert commands(calls) == [(PSU24, True), (DCDC, False)]
    await advance(c, hass, freezer, PLAN_WINDOW - 1, forecast=forecast, **night)
    assert commands(calls) == [(PSU24, True), (DCDC, False)]
    await advance(c, hass, freezer, 1, forecast=forecast, **night)
    await advance(c, hass, freezer, ON_DWELL_SECONDS, forecast=forecast, **night)
    assert commands(calls) == [(PSU24, True), (DCDC, False), (PSU48, True)]


@pytest.mark.parametrize("during_inverter_confirmation", [False, True])
async def test_recovered_night_draw_does_not_authorize_24v_support(
    takeover, hass, freezer, during_inverter_confirmation
):
    c, calls, *_ = takeover
    freezer.move_to("2026-07-14T03:30:00Z")
    configure(c, hass, psu=False, soc=94)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    forecast = {"forecast_pv": 0, "refill_pv": 1000}
    night = {"pv": 0, "imported": 0, "soc": 94}
    report(hass, battery=-600, **night)
    await apply_plan(c, **forecast)
    await advance(
        c, hass, freezer, PLAN_WINDOW - 1, forecast=forecast, battery=-600, **night
    )
    assert commands(calls) == []

    if during_inverter_confirmation:
        command_received, confirm_block = pause_inverter_block(hass)
        task = asyncio.create_task(
            advance(c, hass, freezer, 1, forecast=forecast, battery=-600, **night)
        )
        await asyncio.wait_for(command_received.wait(), timeout=1)
        report(hass, battery=-100, **night)
        confirm_block.set()
        await task
    else:
        await advance(c, hass, freezer, 1, forecast=forecast, battery=-100, **night)

    assert commands(calls) == []
    assert hass.states.is_state(DCDC, "on")
    assert hass.states.is_state(PSU24, "off")


@pytest.mark.parametrize("lose_import_before_off", [False, True])
async def test_remaining_grid_load_holds_night_24v_support_after_minimum_run(
    takeover, hass, freezer, lose_import_before_off
):
    c, calls, *_ = takeover
    freezer.move_to("2026-07-14T03:30:00Z")
    configure(c, hass, psu=False, soc=94)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    forecast = {
        "forecast_pv": 0,
        "refill_pv": 1000,
        "hold_dc24": None,
        "hold_dc48": None,
    }
    night = {"pv": 0, "soc": 94}
    report(hass, battery=-600, imported=0, **night)
    await apply_plan(c, **forecast)
    assert c.live_ac.envelope.dc_plan.battery_phase
    await advance(
        c,
        hass,
        freezer,
        PLAN_WINDOW,
        forecast=forecast,
        battery=-600,
        imported=0,
        **night,
    )
    assert commands(calls) == [(PSU24, True), (DCDC, False)]

    await advance(
        c,
        hass,
        freezer,
        MIN_RUN + PLAN_WINDOW,
        forecast=forecast,
        battery=-43,
        imported=557,
        **night,
    )
    assert commands(calls) == [(PSU24, True), (DCDC, False)]
    assert c.data["coordinated_support"]["dc24_stability"] == "grid_load_deviation"
    assert hass.states.is_state(PSU24, "on")

    report(hass, battery=-43, imported=57, **night)
    await apply_plan(c, **forecast)
    await advance(
        c,
        hass,
        freezer,
        PLAN_WINDOW - 1,
        forecast=forecast,
        battery=-43,
        imported=57,
        **night,
    )
    assert commands(calls) == [(PSU24, True), (DCDC, False)]
    if lose_import_before_off:

        async def switch_and_lose_import(call):
            actor = call.data["entity_id"]
            calls.append((actor, True))
            hass.states.async_set(actor, "on")
            if actor == DCDC:
                hass.states.async_set(IMPORT, "unavailable")

        hass.services.async_register("homeassistant", "turn_on", switch_and_lose_import)

    await advance(
        c, hass, freezer, 1, forecast=forecast, battery=-43, imported=57, **night
    )
    if lose_import_before_off:
        assert (DCDC, True) in calls
        assert (PSU24, False) not in calls
        assert hass.states.is_state(PSU24, "on")
        assert (
            c.data["coordinated_support"]["dc24_stability"] == "overlap_evidence_lost"
        )
    else:
        assert commands(calls) == [
            (PSU24, True),
            (DCDC, False),
            (DCDC, True),
            (PSU24, False),
        ]


@pytest.mark.parametrize("rail_w", [486, 487])
@pytest.mark.parametrize("battery_phase", [False, True])
async def test_24v_uses_converter_output_limit_alongside_input_bound(
    takeover, hass, freezer, rail_w, battery_phase
):
    c, calls, *_ = takeover
    if battery_phase:
        freezer.move_to("2026-07-14T03:30:00Z")
        c.dc24_stability.reset()
        configure(c, hass, psu=True, soc=94)
        c.raw_config["dc24_live_rail_upper_w"] = 525
    c.raw_config.update(
        dcdc_output_voltage_v=24.3, dcdc_max_current_a=20, dcdc_efficiency=0.93
    )
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    forecast = {
        "forecast_pv": 0 if battery_phase else 1500,
        "forecast_dc": 43 + rail_w,
        "refill_pv": 2200,
        "hold_dc24": False if battery_phase else None,
        "hold_dc48": None,
    }
    measurements = (
        {"battery": -43, "pv": 0, "soc": 94} if battery_phase else {"battery": 800}
    )
    report(hass, **measurements)
    await apply_plan(c, **forecast)
    assert c.live_ac.envelope.dc_plan.converter_w == pytest.approx(rail_w / 0.93)
    assert c.live_ac.envelope.dc_plan.battery_phase is battery_phase
    if not battery_phase:
        await advance(c, hass, freezer, PLAN_WINDOW, forecast=forecast, **measurements)

    assert commands(calls) == ([(DCDC, True), (PSU24, False)] if rail_w == 486 else [])
    if rail_w == 487 and battery_phase:
        assert c.data["coordinated_support"]["dc24_stability"] == "converter_capacity"


async def test_sustained_deficit_keeps_converter_if_24v_psu_is_undersized(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    c.raw_config.update(psu24_output_voltage_v=24.3, psu24_max_current_a=2)
    configure(c, hass, psu=False, soc=19)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    report(hass, battery=-150)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW * 2, battery=-150)

    assert (PSU24, True) not in calls
    assert (DCDC, False) not in calls
    assert hass.states.is_state(DCDC, "on")
    assert c.data["coordinated_support"]["dc24_stability"] == "psu24_capacity"


async def test_failed_48v_trial_recovers_and_holds_against_rapid_retries(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]
    await advance(c, hass, freezer, 1, battery=-43)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, battery=-43)
    assert commands(calls) == [(PSU48, False)]
    await advance(c, hass, freezer, 1, battery=-43)
    assert c.data["coordinated_support"]["dc48_stability"] == "pv_retry_hold"
    await advance(c, hass, freezer, ON_DWELL_SECONDS, battery=-43)
    assert commands(calls) == [(PSU48, False), (PSU48, True)]

    await advance(c, hass, freezer, MIN_RUN - ON_DWELL_SECONDS - 1)
    assert commands(calls) == [(PSU48, False), (PSU48, True)]
    assert hass.states.is_state(PSU24, "on")


@pytest.mark.parametrize("restart", [False, True])
async def test_retry_hold_keeps_24v_on_even_if_48v_stays_off_in_voltage_band(
    takeover, hass, freezer, restart
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    hass.states.async_set(PSU24, "on")
    hass.states.async_set(DCDC, "off")
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]

    if restart:
        payload = c._persistent_payload()
        tick(freezer, 60)
        c.dc24_stability = Dc24Stability(c)
        c._store.async_load = AsyncMock(return_value=payload)
        await c.async_load_persistent_state()
        report(hass, voltage=49.7)
        await apply_plan(c)
    else:
        await advance(c, hass, freezer, 1, battery=-43, voltage=49.7)
        await advance(c, hass, freezer, PLAN_WINDOW, battery=-43, voltage=49.7)

    await advance(c, hass, freezer, MIN_RUN - 1, voltage=49.7)
    diagnostic = c.data["coordinated_support"]
    assert diagnostic["dc24_stability"] == "pv_retry_hold"
    assert diagnostic["dc48_stability"] == "pv_retry_hold"
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU48, "off")
    assert hass.states.is_state(PSU24, "on")

    await advance(c, hass, freezer, 1, voltage=49.7)
    assert commands(calls) == [(PSU48, False), (DCDC, True), (PSU24, False)]
    assert hass.states.is_state(DCDC, "on")


async def test_missing_battery_reports_restart_the_precheck_window(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 60)

    tick(freezer, MAX_AGE + 1)
    report(hass, battery="unavailable")
    await apply_plan(c)
    assert c.data["coordinated_support"]["dc48_stability"] == "missing_measurement"
    assert commands(calls) == []

    tick(freezer, 1)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1)
    assert commands(calls) == []
    await advance(c, hass, freezer, 1)
    assert commands(calls) == [(PSU48, False)]


@pytest.mark.parametrize("unavailable", [False, True])
async def test_pv_loss_during_inverter_confirmation_revokes_48v_off(
    takeover, hass, freezer, unavailable
):
    c, calls, *_ = takeover
    if not unavailable:
        ess_config(c, hass)
        hass.states.async_set(STATUS48, "on")
    tick(freezer, MIN_RUN)
    report(hass, ess=not unavailable)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, ess=not unavailable)

    command_received, confirm_block = pause_inverter_block(hass)
    task = asyncio.create_task(advance(c, hass, freezer, 1, ess=not unavailable))
    await asyncio.wait_for(command_received.wait(), timeout=1)
    if unavailable:
        tick(freezer, MAX_AGE + 1)
        report(hass, pv=0, battery="unavailable")
    else:
        report(hass, battery=0, ess=True)
    confirm_block.set()
    await task

    assert commands(calls) == []
    assert hass.states.is_state(PSU48, "on")
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(BLOCK, "on")
    assert c.data["coordinated_support"]["dc48_stability"] == "precheck_revoked"
    c._schedule_replan.assert_called()
    if not unavailable:
        await advance(c, hass, freezer, 1, ess=True)
        assert commands(calls) == [(PSU48, False)]


async def test_current_48v_margin_is_required_without_erasing_older_coverage(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    ess_config(c, hass)
    hass.states.async_set(STATUS48, "on")
    tick(freezer, MIN_RUN)
    report(hass, ess=True)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, ess=True)
    await advance(c, hass, freezer, 1, battery=0, ess=True)
    assert commands(calls) == []
    assert hass.states.is_state(PSU48, "on")

    await advance(c, hass, freezer, 1, ess=True)
    assert commands(calls) == [(PSU48, False)]


@pytest.mark.parametrize("remaining_w", [0, -43])
async def test_sustained_discharge_under_pv_plan_returns_24v_to_grid_first(
    takeover, hass, freezer, remaining_w
):
    c, calls, *_ = takeover
    configure(c, hass, psu=False, soc=19)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    report(hass, battery=-60)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, battery=-60)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1, battery=-60)
    assert commands(calls) == [(PSU24, True), (DCDC, False)]
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(DCDC, "off")

    await advance(c, hass, freezer, 1, battery=remaining_w)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, battery=remaining_w)
    assert commands(calls) == [(PSU24, True), (DCDC, False)]
    await advance(c, hass, freezer, 1, battery=remaining_w)
    await advance(c, hass, freezer, ON_DWELL_SECONDS, battery=remaining_w)
    if remaining_w < 0:
        assert commands(calls) == [(PSU24, True), (DCDC, False), (PSU48, True)]
    else:
        assert commands(calls) == [(PSU24, True), (DCDC, False)]


@pytest.mark.parametrize("earlier_spike", [False, True])
async def test_backups_wait_for_the_new_episode_after_an_isolated_peak(
    takeover, hass, freezer, earlier_spike
):
    c, calls, *_ = takeover
    configure(c, hass, psu=False, soc=19)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    report(hass, battery=197)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW, battery=197)

    spike_w = -153 if earlier_spike else 197
    report(hass, battery=spike_w)
    await apply_plan(c)
    await advance(c, hass, freezer, 180, battery=spike_w)
    report(hass, battery=197)
    await apply_plan(c)
    await advance(c, hass, freezer, 300, battery=197)

    report(hass, battery=-153)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, battery=-153)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1, battery=-153)
    assert commands(calls) == [(PSU24, True), (DCDC, False)]

    await advance(c, hass, freezer, 1, battery=-43)
    await advance(c, hass, freezer, PLAN_WINDOW - 1, battery=-43)
    assert commands(calls) == [(PSU24, True), (DCDC, False)]
    await advance(c, hass, freezer, 1, battery=-43)
    await advance(c, hass, freezer, ON_DWELL_SECONDS, battery=-43)
    assert commands(calls) == [(PSU24, True), (DCDC, False), (PSU48, True)]


async def test_48v_off_request_without_feedback_does_not_authorize_24v_off(
    takeover, hass, freezer
):
    c, calls, dead, _ = takeover
    dead.add(PSU48)
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU48, "on")

    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(DCDC, "off")


async def test_pending_48v_off_does_not_block_independent_24v_soc_protection(
    takeover, hass, freezer
):
    c, calls, dead, _ = takeover
    configure(c, hass, psu=False, soc=19)
    dead.add(PSU48)
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]

    tick(freezer, 5)
    report(hass)
    hass.states.async_set(SOC, "9")
    await periodic_control(c)

    assert commands(calls) == [(PSU48, False), (PSU24, True), (DCDC, False)]
    assert hass.states.is_state(PSU48, "on")
    assert hass.states.is_state(PSU24, "on")
    assert hass.states.is_state(DCDC, "off")


@pytest.mark.parametrize("deficit", [False, True])
async def test_periodic_tick_waits_for_delayed_48v_off_feedback(
    takeover, hass, freezer, deficit
):
    c, calls, dead, _ = takeover
    dead.add(PSU48)
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]

    tick(freezer, 5)
    battery = -43 if deficit else 400
    report(hass, battery=battery)
    await periodic_control(c)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU48, "on")
    assert c.data["coordinated_support"]["dc48_stability"] == "pv_trial"

    dead.remove(PSU48)
    hass.states.async_set(PSU48, "off")
    await advance(c, hass, freezer, 1)
    await advance(c, hass, freezer, PLAN_WINDOW - 1)
    assert commands(calls) == [(PSU48, False)]
    await advance(c, hass, freezer, 1)
    assert commands(calls) == [(PSU48, False), (DCDC, True), (PSU24, False)]


async def test_expired_pv_plan_returns_48v_via_periodic_control_pass(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]
    envelope = c.live_ac.envelope

    freezer.move_to(envelope.expires)
    report(hass, battery=-43)
    await periodic_control(c)
    assert commands(calls) == [(PSU48, False)]

    for _ in range((PLAN_TRIAL_TIMEOUT + ON_DWELL_SECONDS) // 60):
        tick(freezer, 60)
        report(hass, battery=-43)
        await periodic_control(c)
    assert c.live_ac.envelope is envelope
    assert commands(calls) == [(PSU48, False), (PSU48, True)]
    assert hass.states.is_state(PSU24, "on")


@pytest.mark.parametrize(
    "obstacle",
    [
        "no_trial",
        "undispatched_off",
        "open_off",
        "manual",
        "grid_loss",
        "untrusted_grid_then_return",
        "rewired",
        "high_voltage",
        "missing_voltage",
    ],
)
async def test_expired_pv_retry_requires_the_live_confirmed_48v_path(
    takeover, hass, freezer, obstacle
):
    c, calls, dead, _ = takeover
    if obstacle == "open_off":
        dead.add(PSU48)
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    if obstacle == "no_trial":
        hass.states.async_set(PSU48, "off")
        assert c.dc24_stability.trial_started is None
    elif obstacle == "undispatched_off":
        with patch.object(c, "released_load_actors", lambda: {PSU48}):
            await advance(c, hass, freezer, PLAN_WINDOW)
        assert not commands(calls)
        assert PSU48 not in c._supply_actor_requests
        assert c.dc24_stability.trial_started is not None
        hass.states.async_set(PSU48, "off")
    else:
        await advance(c, hass, freezer, PLAN_WINDOW)
        assert commands(calls) == [(PSU48, False)]
        assert c._supply_actor_requests[PSU48].state == (
            "pending" if obstacle == "open_off" else "confirmed"
        )
    if obstacle == "untrusted_grid_then_return":
        c.dc24_stability.start()
        with patch("asyncio.sleep", new=yield_to_loop):
            hass.states.async_set(GRID, "on", {"assumed_state": True})
            await hass.async_block_till_done()
            assert c._reserve_grid_available() is None
            hass.states.async_set(GRID, "on")
            await hass.async_block_till_done()
            assert c._reserve_grid_available() is True

    freezer.move_to(c.live_ac.envelope.expires)
    if obstacle == "manual":
        await c.async_set_support_manual("dc48", True)
        assert c.support_handed_over("dc48")
    elif obstacle == "rewired":
        replacement = "switch.replacement_psu48"
        c.raw_config["support_dc48_switch_entity"] = replacement
        hass.states.async_set(replacement, "off")
    elif obstacle == "missing_voltage":
        c.raw_config.pop("battery_voltage_entity")
    elif obstacle == "no_trial":
        # A retained hold reason alone cannot prove a physical OFF attempt.
        c.dc24_stability.retry_until = dt_util.utcnow().timestamp() + MIN_RUN

    for _ in range((PLAN_TRIAL_TIMEOUT + ON_DWELL_SECONDS) // 60):
        tick(freezer, 60)
        report(
            hass,
            battery=-43,
            grid=obstacle != "grid_loss",
            voltage=53 if obstacle == "high_voltage" else 49.49,
        )
        await periodic_control(c)
    assert (PSU48, True) not in calls
    if obstacle == "open_off":
        assert c._supply_actor_requests[PSU48].state == "pending"
    elif obstacle == "rewired":
        assert (replacement, True) not in calls
    else:
        assert hass.states.is_state(PSU48, "off")


async def _start_confirmed_pv_trial(c, hass, freezer, calls):
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW)
    assert commands(calls) == [(PSU48, False)]
    recorded = c._supply_actor_requests[PSU48]
    assert recorded.state == "confirmed" and not recorded.desired
    return recorded.requested_at


async def _detect_expired_plan_retry_in_voltage_band(c, hass, freezer, attempt):
    freezer.move_to(c.live_ac.envelope.expires)
    for _ in range((PLAN_TRIAL_TIMEOUT + 60) // 60):
        report(hass, battery=-43, voltage=49.7)
        await periodic_control(c)
        if c.dc24_stability.retry_until is not None:
            break
        tick(freezer, 60)
    assert dt_util.utcnow() < attempt + timedelta(seconds=MIN_RUN)
    assert c.dc24_stability.permits48_retry(PSU48)


@pytest.mark.parametrize("basis", ["restored_hold", "qualified_retry", "low_soc"])
async def test_coordinate_hold_restores_48v_only_with_current_physical_authority(
    takeover, hass, freezer, basis
):
    c, calls, *_ = takeover
    if basis == "qualified_retry":
        attempt = await _start_confirmed_pv_trial(c, hass, freezer, calls)
        await _detect_expired_plan_retry_in_voltage_band(c, hass, freezer, attempt)
    else:
        hass.states.async_set(PSU48, "off")
        tick(freezer, MIN_RUN)
        report(hass, voltage=49.7)
        await apply_plan(c)
        freezer.move_to(c.live_ac.envelope.expires)
        payload = c.dc24_stability.export()
        payload.update(pair=PSU48, retry_until=dt_util.utcnow().timestamp() + MIN_RUN)
        c.dc24_stability = Dc24Stability(c)
        c.dc24_stability.restore(payload)
        assert c.dc24_stability.retry_until is not None
        assert not c.dc24_stability.permits48_retry(PSU48)

    soc = (
        c.build_system_config().control.support_dc48_activate_soc
        if basis == "low_soc"
        else 19
    )
    transition(c, "settling", new_epoch=True)
    report(hass, battery=-43, soc=soc)
    await periodic_control(c)
    assert c._coordinated_support_diag["reason"] == "soc_coordinate_hold"
    tick(freezer, ON_DWELL_SECONDS)
    report(hass, battery=-43, soc=soc)
    await periodic_control(c)

    assert calls.count((PSU48, True)) == int(basis != "restored_hold")
    assert hass.states.is_state(PSU48, "off" if basis == "restored_hold" else "on")


@pytest.mark.parametrize("timing", ["deadline", "24h_late", "restart", "restart_24h"])
async def test_pv_retry_48v_permission_expires_from_the_confirmed_off_attempt(
    takeover, hass, freezer, timing
):
    c, calls, *_ = takeover
    attempted_at = await _start_confirmed_pv_trial(c, hass, freezer, calls)
    deadline = attempted_at + timedelta(seconds=MIN_RUN)
    if timing in ("24h_late", "restart_24h"):
        stored = c._persistent_payload()["dc24_stability"]
        assert stored["trial_started"] == attempted_at.timestamp()
        freezer.move_to(attempted_at + timedelta(days=1))
        if timing == "restart_24h":
            c.dc24_stability = Dc24Stability(c)
            c.dc24_stability.restore(stored)
            assert c.dc24_stability.retry_until is None
    else:
        await _detect_expired_plan_retry_in_voltage_band(c, hass, freezer, attempted_at)
        if timing == "deadline":
            freezer.move_to(deadline - timedelta(seconds=1))
            report(hass, battery=-43, voltage=49.7)
            assert c.dc24_stability.permits48_retry(PSU48)
            freezer.move_to(deadline)
        else:
            stored = c._persistent_payload()["dc24_stability"]
            c.dc24_stability = Dc24Stability(c)
            c.dc24_stability.restore(stored)
            assert c.dc24_stability.retry_until > dt_util.utcnow().timestamp()
            assert dt_util.utcnow() < deadline

    report(hass, battery=-43)
    await periodic_control(c)
    assert not c.dc24_stability.permits48_retry(PSU48)
    if timing in ("24h_late", "restart_24h"):
        assert c.dc24_stability.retry_until is None
    tick(freezer, ON_DWELL_SECONDS)
    report(hass, battery=-43)
    await periodic_control(c)
    assert commands(calls) == [(PSU48, False)]


async def test_trial_and_retry_edges_are_persisted_despite_five_second_ticks(
    takeover, hass, freezer, hass_storage
):
    c, calls, *_ = takeover
    c._save_persistent_state = BatteryManagerCoordinator._save_persistent_state.__get__(
        c
    )

    def persisted_pair():
        return hass_storage[c._store.key]["data"]["dc24_stability"]

    async def periodic_pass(battery):
        tick(freezer, 5)
        report(hass, battery=battery)
        await periodic_control(c)

    with patch.object(c._store, "async_save", wraps=c._store.async_save) as save:
        tick(freezer, MIN_RUN)
        report(hass)
        await apply_plan(c)
        await advance(c, hass, freezer, PLAN_WINDOW)
        assert commands(calls) == [(PSU48, False)]
        trial = persisted_pair()
        assert trial["trial_started"] == dt_util.utcnow().timestamp()
        assert trial["retry_until"] is None
        save.assert_awaited_once()

        await periodic_pass(180)
        save.assert_awaited_once()

        await periodic_pass(-43)
        save.assert_awaited_once()
        await advance(c, hass, freezer, PLAN_WINDOW, battery=-43)
        retry = persisted_pair()
        assert retry["trial_started"] is None
        assert retry["retry_until"] == dt_util.utcnow().timestamp() + MIN_RUN
        assert save.await_count == 2

        for _ in range(4):
            await periodic_pass(400)
        assert save.await_count == 2
        assert persisted_pair() == retry


async def test_ess_target_and_missing_post_command_witness_block_pv_takeover(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    ess_config(c, hass)
    hass.states.async_set(SOC, "19")
    hass.states.async_set(STATUS48, "on")
    tick(freezer, MIN_RUN)

    async def observe(seconds, *, target=0):
        tick(freezer, seconds)
        ess_power(hass, target=target)
        report(hass)
        await apply_plan(c)

    for _ in range(PLAN_WINDOW // 60 + 1):
        await observe(60, target=150)
    assert commands(calls) == []
    assert c.data["coordinated_support"]["dc48_stability"] == "ess_import_target"
    await observe(1)
    for _ in range(PLAN_WINDOW // 60):
        await observe(60)
    assert commands(calls) == [(PSU48, False)]

    for _ in range(PLAN_TRIAL_TIMEOUT // 60):
        await observe(60)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU24, "on")

    hass.states.async_set(STATUS48, "off")
    await observe(0)
    for _ in range((PLAN_WINDOW - 1) // 60):
        await observe(60)
    await observe((PLAN_WINDOW - 1) % 60)
    assert commands(calls) == [(PSU48, False)]
    hass.states.async_set(STATUS48, "off")
    await observe(1)
    assert commands(calls) == [(PSU48, False), (DCDC, True), (PSU24, False)]


async def test_ess_24v_requires_a_full_window_after_48v_confirmation(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    ess_config(c, hass)
    hass.states.async_set(STATUS48, "on")
    tick(freezer, MIN_RUN)
    report(hass, ess=True)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW, ess=True)
    assert commands(calls) == [(PSU48, False)]

    for _ in range(5):
        tick(freezer, 60)
        ess_power(hass, ac_in=50)
        report(hass)
        await apply_plan(c)
    hass.states.async_set(STATUS48, "off")
    report(hass, ess=True)
    await apply_plan(c)

    await advance(c, hass, freezer, PLAN_WINDOW - 1, ess=True)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU24, "on")
    hass.states.async_set(STATUS48, "off")
    await advance(c, hass, freezer, 1, ess=True)
    assert commands(calls) == [(PSU48, False), (DCDC, True), (PSU24, False)]


@pytest.mark.parametrize("valid_refresh", [False, True])
async def test_ess_reads_knx_witness_before_expiry_and_checks_the_sender(
    takeover, hass, freezer, request, valid_refresh
):
    c, calls, *_ = takeover
    ess_config(c, hass, feedback=KNX48)
    hass.states.async_set(PSU48, "off")
    destination, address = KNX48.split("@")
    reads = []

    async def read(call):
        reads.append(call.data["address"])
        sender = (
            address
            if len(reads) == 1 or (len(reads) == 3 and valid_refresh)
            else "1.1.15"
        )
        async_dispatcher_send(
            hass,
            "knx_telegram",
            object(),
            {
                "direction": "Incoming",
                "telegramtype": "GroupValueResponse",
                "source": sender,
                "destination": destination,
                "payload": 0,
            },
        )

    hass.services.async_register("knx", "read", read)
    c.dc24_stability.start()
    request.addfinalizer(c.dc24_stability.stop)
    tick(freezer, MIN_RUN)
    report(hass, ess=True)
    await apply_plan(c)
    await periodic_control(c)
    assert reads == [destination]

    await advance(c, hass, freezer, 719, ess=True)
    await periodic_control(c)
    assert reads == [destination]
    await advance(c, hass, freezer, 1, ess=True)
    await periodic_control(c)
    assert reads == [destination] * 2
    await advance(c, hass, freezer, 119, ess=True)
    await periodic_control(c)
    assert reads == [destination] * 2
    await advance(c, hass, freezer, 1, ess=True)
    await periodic_control(c)
    assert reads == [destination] * 3

    await advance(c, hass, freezer, 59, ess=True)
    assert commands(calls) == []
    await advance(c, hass, freezer, 1, ess=True)
    assert commands(calls) == ([(DCDC, True), (PSU24, False)] if valid_refresh else [])
    if not valid_refresh:
        await advance(c, hass, freezer, 1, ess=True)
        assert commands(calls) == []
    assert hass.states.is_state(PSU24, "off" if valid_refresh else "on")


async def test_manual_48v_handover_leaves_relay_under_its_owner(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    await c.async_set_support_manual("dc48", True)
    tick(freezer, MIN_RUN)
    report(hass, pv=283, battery=-43)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW, pv=283, battery=-43)
    assert commands(calls) == []
    assert c.support_handed_over("dc48")
    assert hass.states.is_state(PSU48, "on")


async def test_48v_handback_requires_new_24v_pv_evidence(takeover, hass, freezer):
    c, calls, *_ = takeover
    await c.async_set_support_manual("dc48", True)
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    for _ in range(PLAN_WINDOW // 60 + 1):
        report(hass)
        c.dc24_stability.observe()
        tick(freezer, 60)
    await c.async_set_support_manual("dc48", False)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1)
    assert commands(calls) == [(DCDC, True), (PSU24, False)]


async def test_grid_loss_requires_new_24v_pv_evidence(takeover, hass, freezer):
    c, calls, _, failures = takeover
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1)
    assert commands(calls) == []

    failures.add(DCDC)
    tick(freezer, 1)
    report(hass, grid=False)
    await execute(c)
    assert commands(calls) == [(DCDC, True)]
    assert hass.states.is_state(PSU24, "on")

    failures.remove(DCDC)
    tick(freezer, 1)
    report(hass)
    await apply_plan(c)
    await advance(c, hass, freezer, PLAN_WINDOW - 1)
    assert (PSU24, False) not in calls
    await advance(c, hass, freezer, 1)
    assert commands(calls) == [(DCDC, True), (DCDC, True), (PSU24, False)]


@pytest.mark.parametrize("voltage", [49.7, 50])
async def test_unconfirmed_48v_relay_never_receives_off(
    takeover, hass, freezer, voltage
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass, voltage=voltage)
    hass.states.async_set(PSU48, "on", {"assumed_state": True})

    await execute(c, dc48=True)
    assert commands(calls) == []
    assert hass.states.is_state(PSU48, "on")

    hass.states.async_set(SOC, "5")
    await execute(c, dc48=True)
    assert commands(calls) == [(PSU48, True)]
    assert hass.states.get(PSU48).attributes.get("assumed_state") is None


async def test_upper_voltage_cutoff_keeps_its_own_dwell_without_solar_margin(
    takeover, hass, freezer
):
    c, calls, *_ = takeover
    tick(freezer, MIN_RUN)
    report(hass, battery=0, voltage=50)
    await apply_plan(c)
    await advance(c, hass, freezer, OFF_DWELL_SECONDS - 1, battery=0, voltage=50)
    assert commands(calls) == []

    await advance(c, hass, freezer, 1, battery=0, voltage=50)
    assert commands(calls) == [(PSU48, False)]
    assert hass.states.is_state(PSU24, "on")
