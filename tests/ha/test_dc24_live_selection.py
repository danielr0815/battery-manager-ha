"""Live ESS evidence and path efficiency govern coordinated 24 V takeover."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from test_dc24_stability import (
    KNX48,
    KNX_RAIL_GROUPS,
    STATUS48,
    configure,
    ess_config,
    ess_power,
    tick,
)
from test_pv_takeover import (
    DCDC,
    PLAN_WINDOW,
    PSU24,
    PSU48,
    apply_plan,
    commands,
    pause_inverter_block,
    periodic_control,
    report,
)
from test_pv_takeover import rig as rig
from test_pv_takeover import takeover as takeover

from custom_components.battery_manager import grid_settings
from custom_components.battery_manager.const import (
    CONF_DC24_MEASURE_EFFICIENCY,
    CONF_PSU24_MAX_CURRENT_A,
    CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY,
)
from custom_components.battery_manager.coordinated_supply import (
    reconcile_supply_feedback,
)
from custom_components.battery_manager.dc24_stability import MIN_RUN

pytestmark = pytest.mark.freeze_time(real_asyncio=True)


@pytest.fixture
def coupled_ess(takeover, hass, freezer):
    c, calls, *_ = takeover
    ess_config(c, hass)
    c.raw_config[grid_settings.BASELINE] = 20
    hass.states.async_set(PSU48, "off")
    tick(freezer, MIN_RUN)
    return c, calls


async def observe(c, hass, freezer, seconds, *, forecast=None, **values):
    for offset in range(0, seconds or 1, 60):
        elapsed = min(seconds - offset, 60)
        tick(freezer, elapsed)
        hass.states.async_set(STATUS48, "off")
        ess_power(
            hass,
            target=values.get("target", 20),
            override=values.get("override", 0),
            ac_in=values.get("ac_in", -250),
            ac_out=values.get("ac_out", -500),
        )
        report(
            hass,
            pv=values.get("pv", 900),
            battery=values.get("battery", 200),
            imported=values.get("imported", 20),
            soc=values.get("soc", 19),
            voltage=52 if values.get("soc", 19) >= 80 else 49.49,
        )
        if "rail_w" in values:
            hass.states.async_set(
                c.raw_config[CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY],
                values["rail_w"],
                {"unit_of_measurement": "W"},
            )
        if "converter_output_w" in values:
            hass.states.async_set(
                c.raw_config["dcdc_output_power_entity"],
                values["converter_output_w"],
                {"unit_of_measurement": "W"},
            )
        if "converter_input_w" in values:
            hass.states.async_set(
                c.raw_config["dcdc_input_power_entity"],
                values["converter_input_w"],
                {"unit_of_measurement": "W"},
            )
        await apply_plan(c, **(forecast or {}))


@pytest.mark.parametrize(
    ("target", "override", "active", "imported", "reason"),
    [
        (20, 0, False, 50, "qualified"),
        (21, 0, False, 50, "ess_import_target"),
        (20, 1, False, 50, "ess_import_target"),
        ("unavailable", 0, False, 50, "ess_measurement_missing"),
        (20, "unavailable", False, 50, "ess_measurement_missing"),
        (20, 0, True, 50, "ess_import_target"),
        (20, 0, False, 51, "battery_margin"),
    ],
)
async def test_exact_idle_target_and_full_import_bound(
    coupled_ess, hass, freezer, target, override, active, imported, reason
):
    c, calls = coupled_ess
    if active:
        c.grid_charge.control.helper = "input_number.test_charge"
    evidence = dict(target=target, override=override, battery=110, imported=imported)
    await observe(c, hass, freezer, 0, **evidence)
    assert c.dc24_stability.qualification == reason
    await observe(c, hass, freezer, PLAN_WINDOW, **evidence)
    assert commands(calls) == (
        [(DCDC, True), (PSU24, False)] if reason == "qualified" else []
    )


@pytest.mark.parametrize(("battery", "switched"), [(129, False), (130, True)])
async def test_low_solar_forecast_needs_fifty_watts_after_load_and_import(
    coupled_ess, hass, freezer, battery, switched
):
    c, calls = coupled_ess
    forecast = dict(forecast_pv=75, hold_dc24=None, hold_dc48=None)
    await observe(c, hass, freezer, 0, forecast=forecast, battery=battery)
    assert c.live_ac.envelope.dc_sources[0]
    assert not c.live_ac.envelope.dc_plan.battery_phase
    await observe(c, hass, freezer, PLAN_WINDOW - 1, forecast=forecast, battery=battery)
    assert commands(calls) == []
    await observe(c, hass, freezer, 1, forecast=forecast, battery=battery)
    assert commands(calls) == ([(DCDC, True), (PSU24, False)] if switched else [])


@pytest.mark.parametrize(
    ("soc", "battery", "imported", "ac_in", "switched"),
    [
        (79, 400, 20, -250, False),
        (80, 283, 20, -250, False),
        (80, 284, 20, -250, True),
        (100, 0, -300, -500, True),
        (100, 0, 0, -500, False),
    ],
)
async def test_psu_efficiency_yields_only_to_proven_pv_priority(
    coupled_ess, hass, freezer, soc, battery, imported, ac_in, switched
):
    c, calls = coupled_ess
    c.raw_config.update(psu24_efficiency=0.93, dcdc_efficiency=0.9)
    forecast = dict(hold_dc24=None, hold_dc48=None)
    evidence = dict(soc=soc, battery=battery, imported=imported, ac_in=ac_in)
    await observe(c, hass, freezer, 0, forecast=forecast, **evidence)
    comparison = c.dc24_stability.comparison
    assert comparison is not None
    assert comparison.ac_saving_w < 2
    await observe(c, hass, freezer, PLAN_WINDOW, forecast=forecast, **evidence)
    assert commands(calls) == ([(DCDC, True), (PSU24, False)] if switched else [])


@pytest.mark.parametrize("revoke", ["target", "margin", "forecast"])
async def test_live_override_is_revoked_before_psu_off(
    coupled_ess, hass, freezer, revoke
):
    c, calls = coupled_ess
    forecast = dict(forecast_pv=75, hold_dc24=None, hold_dc48=None)
    await observe(c, hass, freezer, 0, forecast=forecast)
    await observe(c, hass, freezer, PLAN_WINDOW - 1, forecast=forecast)

    async def turn_on(call):
        actor = call.data["entity_id"]
        calls.append((actor, True))
        hass.states.async_set(actor, "on")
        if actor != DCDC:
            return
        if revoke == "target":
            ess_power(hass, target=21)
        elif revoke == "margin":
            report(hass, battery=126, imported=20)
        else:
            c.live_ac.envelope = None

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    await observe(c, hass, freezer, 1, forecast=forecast)
    assert (DCDC, True) in calls
    assert (PSU24, False) not in calls
    assert hass.states.is_state(PSU24, "on")


async def test_missing_ess_sample_discards_the_earlier_window(
    coupled_ess, hass, freezer
):
    c, calls = coupled_ess
    await observe(c, hass, freezer, 0)
    await observe(c, hass, freezer, PLAN_WINDOW - 1)
    await observe(c, hass, freezer, 1, target="unavailable")
    await observe(c, hass, freezer, 1)
    await observe(c, hass, freezer, PLAN_WINDOW - 1)
    assert commands(calls) == []
    await observe(c, hass, freezer, 1)
    assert commands(calls) == [(DCDC, True), (PSU24, False)]


async def test_window_accepts_ten_minutes_but_requires_current_margin(
    coupled_ess, hass, freezer
):
    c, calls = coupled_ess
    await observe(c, hass, freezer, 0)
    await observe(c, hass, freezer, 299)
    await observe(c, hass, freezer, 1, battery=70)
    await observe(c, hass, freezer, 299, battery=70)
    await observe(c, hass, freezer, 1)
    await observe(c, hass, freezer, 299)
    await observe(c, hass, freezer, 1, battery=70)
    assert commands(calls) == []
    await observe(c, hass, freezer, 1)
    assert commands(calls) == []
    await observe(c, hass, freezer, 300)
    assert commands(calls) == [(DCDC, True), (PSU24, False)]


@pytest.mark.parametrize(("rail_w", "switched"), [(76, True), (77, False)])
async def test_larger_measured_rail_load_counts_against_takeover_margin(
    coupled_ess, hass, freezer, rail_w, switched
):
    c, calls = coupled_ess
    c.raw_config[CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY] = "sensor.test_24v_output"
    await observe(c, hass, freezer, 0, rail_w=rail_w, battery=100)
    assert c.dc24_stability.comparison.required_w == pytest.approx(rail_w / 0.95)
    await observe(c, hass, freezer, PLAN_WINDOW, rail_w=rail_w, battery=100)
    assert commands(calls) == ([(DCDC, True), (PSU24, False)] if switched else [])


async def test_overlap_load_growth_below_plan_uses_measured_efficiency(
    coupled_ess, hass, freezer
):
    c, calls = coupled_ess
    meter = "sensor.test_24v_output"
    c.raw_config.update(
        {
            CONF_DC24_MEASURE_EFFICIENCY: True,
            CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY: meter,
            "dcdc_input_power_entity": "sensor.test_dcdc_input",
            "dcdc_output_power_entity": "sensor.test_dcdc_output",
        }
    )
    configure(c, hass, psu=False, soc=19)
    await observe(c, hass, freezer, 0, converter_input_w=100, converter_output_w=50)
    assert c.dc24_stability.comparison.dcdc_eta == 0.5
    configure(c, hass, psu=True, soc=19)
    tick(freezer, MIN_RUN)
    evidence = dict(rail_w=20, battery=95, imported=20)
    await observe(c, hass, freezer, 0, **evidence)
    await observe(c, hass, freezer, PLAN_WINDOW - 1, **evidence)
    assert c.dc24_stability.comparison.load_w == 57
    assert c.dc24_stability.comparison.comparison_load_w == 20
    assert c.dc24_stability.comparison.required_w == 60

    async def turn_on(call):
        actor = call.data["entity_id"]
        calls.append((actor, True))
        hass.states.async_set(actor, "on")
        if actor == DCDC:
            hass.states.async_set(meter, 50, {"unit_of_measurement": "W"})

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    await observe(c, hass, freezer, 1, **evidence)
    assert commands(calls) == [(DCDC, True)]
    assert c.dc24_stability.qualification == "battery_margin"
    assert hass.states.is_state(PSU24, "on")


async def test_knx_witness_refresh_works_with_a_low_forecast(
    coupled_ess, hass, freezer, request
):
    c, calls = coupled_ess
    c.raw_config["dc24_live_48v_feedback"] = KNX48
    destination, source = KNX48.split("@")
    seen = []

    async def read(call):
        seen.append((call.data["address"], dt_util.utcnow()))
        async_dispatcher_send(
            hass,
            "knx_telegram",
            object(),
            {
                "direction": "Incoming",
                "telegramtype": "GroupValueResponse",
                "source": source,
                "destination": destination,
                "payload": 0,
            },
        )

    hass.services.async_register("knx", "read", read)
    c.dc24_stability.start()
    request.addfinalizer(c.dc24_stability.stop)
    forecast = dict(forecast_pv=75, hold_dc24=None, hold_dc48=None)
    await observe(c, hass, freezer, 0, forecast=forecast)
    await periodic_control(c)
    assert len(seen) == 1
    await observe(c, hass, freezer, 720, forecast=forecast)
    await periodic_control(c)
    assert [address for address, _ in seen] == [destination, destination]
    await observe(c, hass, freezer, 180, forecast=forecast)
    assert commands(calls) == [(DCDC, True), (PSU24, False)]


@pytest.mark.parametrize("revoke", [None, "ess_target", "rail_capacity"])
async def test_bound_pv_takeover_rechecks_same_psu_booking(
    coupled_ess, hass, freezer, request, revoke
):
    c, calls = coupled_ess
    psu_feedback = "binary_sensor.test_psu24_status"
    dcdc_feedback = "binary_sensor.test_dcdc_status"
    c.raw_config.update(
        support_dc24_feedback=psu_feedback, support_dcdc_feedback=dcdc_feedback
    )
    if revoke == "rail_capacity":
        c.raw_config[CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY] = "sensor.test_24v_output"
        c.raw_config["dcdc_max_current_a"] = 100 / 24
    hass.states.async_set(psu_feedback, "on")
    hass.states.async_set(dcdc_feedback, "off")
    c.dc24_stability.start()
    request.addfinalizer(c.dc24_stability.stop)
    switch_calls = []

    async def turn_on(call):
        assert call.data["entity_id"] == DCDC
        switch_calls.append((DCDC, True, call.context.id))
        calls.append((DCDC, True))
        hass.states.async_set(DCDC, "on")

    async def turn_off(call):
        assert call.data["entity_id"] == PSU24
        switch_calls.append((PSU24, False, call.context.id))
        calls.append((PSU24, False))
        hass.states.async_set(PSU24, "off")
        hass.states.async_set(psu_feedback, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    forecast = dict(forecast_pv=75, hold_dc24=None, hold_dc48=None)
    await observe(c, hass, freezer, 0, forecast=forecast)
    await observe(c, hass, freezer, PLAN_WINDOW, forecast=forecast)
    assert commands(calls) == [(DCDC, True)]
    dcdc_request = c._supply_actor_requests[DCDC]
    assert dcdc_request.state == "pending"
    assert c._entity_tristate(DCDC) is None

    # A routine power report while feedback lags cannot revoke the
    # authorized ON or prove that the relay has already switched.
    tick(freezer, 1)
    ess_power(hass, target=20)
    report(hass, battery=200, imported=20)
    assert c.dc24_stability.admitted is not None
    hass.states.async_set(dcdc_feedback, "on")
    reconcile_supply_feedback(c, DCDC)
    assert dcdc_request.state == "confirmed"

    book_real = c._store.async_book_rail_off
    booked = []

    async def book(actor, context, payload):
        durable = await book_real(actor, context, payload)
        assert durable
        assert actor == PSU24
        saved = await c._store.async_load()
        assert saved["support_commands_pending"][PSU24]["context_id"] == context
        assert c._entity_tristate(PSU24) is None
        booked.append(context)
        if revoke == "ess_target":
            ess_power(hass, target=21)
        elif revoke == "rail_capacity":
            hass.states.async_set(
                "sensor.test_24v_output", 150, {"unit_of_measurement": "W"}
            )
        return durable

    with patch.object(c._store, "async_book_rail_off", side_effect=book):
        await periodic_control(c)

    assert booked == [dcdc_request.context_id]
    assert switch_calls == [
        (DCDC, True, booked[0]),
        *([] if revoke else [(PSU24, False, booked[0])]),
    ]
    assert hass.states.is_state(psu_feedback, "on" if revoke else "off")
    if revoke:
        saved = await c._store.async_load()
        assert PSU24 not in saved["support_commands_pending"]


async def test_live_ess_retries_qualified_unmet_knx_converter_on(
    coupled_ess, hass, freezer, request
):
    c, calls = coupled_ess
    c.raw_config.update(
        support_dc24_feedback=f"{KNX_RAIL_GROUPS[PSU24]}@1.1.14",
        support_dcdc_feedback=f"{KNX_RAIL_GROUPS[DCDC]}@1.1.14",
    )
    c.rail_feedback.start()
    request.addfinalizer(c.rail_feedback.stop)

    def feedback(actor, on):
        async_dispatcher_send(
            hass,
            "knx_telegram",
            None,
            {
                "direction": "Incoming",
                "source": "1.1.14",
                "destination": KNX_RAIL_GROUPS[actor],
                "telegramtype": "GroupValueResponse",
                "payload": int(on),
            },
        )

    retry = False

    async def turn_on(call):
        actor = call.data["entity_id"]
        calls.append((actor, True))
        hass.states.async_set(actor, "on")
        if retry:
            feedback(actor, True)

    async def turn_off(call):
        actor = call.data["entity_id"]
        calls.append((actor, False))
        hass.states.async_set(actor, "off")
        feedback(actor, False)

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    feedback(PSU24, True)
    feedback(DCDC, False)
    forecast = dict(forecast_pv=75, hold_dc24=None, hold_dc48=None)
    await observe(c, hass, freezer, 0, forecast=forecast)
    await observe(c, hass, freezer, PLAN_WINDOW, forecast=forecast)
    first = c._supply_actor_requests[DCDC]
    assert first.state == "pending"
    assert commands(calls) == [(DCDC, True)]

    c.dc24_stability.observe()
    tick(freezer, 31)
    feedback(DCDC, False)
    assert first.state == "on_unmet"
    await observe(c, hass, freezer, 0, forecast=forecast)
    await observe(c, hass, freezer, PLAN_WINDOW - 1, forecast=forecast)
    assert commands(calls) == [(DCDC, True)]

    retry = True
    feedback(DCDC, False)
    await observe(c, hass, freezer, 1, forecast=forecast)
    assert commands(calls) == [(DCDC, True), (DCDC, True), (PSU24, False)], (
        c._coordinated_support_diag,
        c.dc24_stability.qualification,
        c.dc24_stability.admitted,
    )
    recovered = c._supply_actor_requests[DCDC]
    assert recovered.context_id != first.context_id
    assert recovered.state == "confirmed" and recovered.knx_on_retried


@pytest.mark.parametrize(("rail_w", "switched"), [(99, True), (150, False)])
async def test_measured_converter_load_limits_psu_return(
    coupled_ess, hass, freezer, rail_w, switched
):
    c, calls = coupled_ess
    c.raw_config.update(
        {
            CONF_DC24_MEASURE_EFFICIENCY: True,
            CONF_PSU24_MAX_CURRENT_A: 100 / 24,
            "dcdc_output_power_entity": "sensor.test_dcdc_output",
        }
    )
    configure(c, hass, psu=False, soc=19)
    tick(freezer, MIN_RUN)
    evidence = dict(converter_output_w=rail_w, battery=-70)
    await observe(c, hass, freezer, 0, **evidence)
    assert c.dc24_stability.comparison.load_w == rail_w
    await observe(c, hass, freezer, PLAN_WINDOW, **evidence)
    expected = [(PSU24, True), (DCDC, False)] if switched else []
    assert [cmd for cmd in commands(calls) if cmd[0] != PSU48] == expected
    if not switched:
        assert c.data["coordinated_support"]["dc24_stability"] == "psu24_capacity"


@pytest.mark.parametrize("joins_rail_first", [False, True])
async def test_psu_return_rechecks_load_after_inverter_block(
    coupled_ess, hass, freezer, joins_rail_first
):
    c, calls = coupled_ess
    meter = "sensor.test_dcdc_output"
    c.raw_config.update(
        {
            CONF_DC24_MEASURE_EFFICIENCY: True,
            CONF_PSU24_MAX_CURRENT_A: 100 / 24,
            "dcdc_output_power_entity": meter,
        }
    )
    configure(c, hass, psu=False, soc=19)
    tick(freezer, MIN_RUN)
    evidence = dict(converter_output_w=99, battery=-70)
    await observe(c, hass, freezer, 0, **evidence)
    await observe(c, hass, freezer, PLAN_WINDOW - 1, **evidence)
    if joins_rail_first:

        async def turn_on(call):
            actor = call.data["entity_id"]
            calls.append((actor, True))
            hass.states.async_set(actor, "on")
            if actor == PSU24:
                hass.states.async_set(meter, 150, {"unit_of_measurement": "W"})

        hass.services.async_register("homeassistant", "turn_on", turn_on)
        await observe(c, hass, freezer, 1, **evidence)
    else:
        waiting, confirm = pause_inverter_block(hass)
        task = asyncio.create_task(observe(c, hass, freezer, 1, **evidence))
        try:
            async with asyncio.timeout(5):
                await waiting.wait()
            hass.states.async_set(meter, 150, {"unit_of_measurement": "W"})
        finally:
            confirm.set()
            await task

    assert ((PSU24, True) in calls) is joins_rail_first
    assert (DCDC, False) not in calls
    assert hass.states.is_state(DCDC, "on")


@pytest.mark.parametrize("invalidate", ["source", "reset", "handover"])
async def test_invalidated_source_drops_current_conversion_diagnostics(
    coupled_ess, hass, freezer, invalidate
):
    c, _ = coupled_ess
    forecast = dict(forecast_pv=75, hold_dc24=None, hold_dc48=None)
    await observe(c, hass, freezer, 0, forecast=forecast)
    stability = c.dc24_stability
    assert stability.live_overrides_plan

    if invalidate == "source":
        hass.states.async_set(DCDC, "unavailable")
        stability.observe()
    elif invalidate == "handover":
        await c.async_set_support_manual("dc24", True)
        stability.observe()
    else:
        stability.reset_pair()

    diagnostics = stability.supply_diagnostics(dt_util.utcnow().timestamp())[
        "stability"
    ]
    assert diagnostics["conversion"] is None
    assert diagnostics["qualified_margin_w"] is None
    assert not diagnostics["live_overrides_plan"]
    assert not diagnostics["live_pv_priority"]
    assert diagnostics["pv_qualification"] == "source_unconfirmed"
