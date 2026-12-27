"""Price and profile authority for source changes delayed by HA services."""

import asyncio
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48
from test_coordinated_actuation import rig as rig
from test_legacy_supply_protection import _publish_switch_report
from test_plan_health import CAPTURE
from test_reserve_policy import configure

from custom_components.battery_manager.const import (
    CONF_DC_LOAD_ENTITY,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_RESERVE_MODE,
    CONF_SUPPORT_DC48_SWITCH,
)
from custom_components.battery_manager.coordinated_supply import (
    execute_coordinated_support,
)
from custom_components.battery_manager.core.model import (
    BatteryParams,
    ConverterParams,
    HourSlot,
    MarketPrice,
    ReserveParams,
    SupportParams,
    SystemConfig,
)
from custom_components.battery_manager.core.optimize import plan
from custom_components.battery_manager.core.support import support_state
from custom_components.battery_manager.market import CONF_MARKET_ENTITY
from custom_components.battery_manager.planning_cycle import CyclePlan

pytestmark = pytest.mark.freeze_time(real_asyncio=True)


@pytest.mark.parametrize(
    ("mode", "source", "activate", "change"),
    [
        ("coordinated", "dc24", True, "price"),
        ("coordinated", "dc24", True, "during_service"),
        ("coordinated", "dc24", False, "vacation"),
        ("coordinated", "dc48", True, "homecoming"),
        ("coordinated", "dc48", True, "during_service"),
        ("coordinated", "dc48", False, "price"),
        ("coordinated", "dc24", True, "same_price"),
        ("coordinated", "dc24", True, "physical"),
        ("coordinated", "dc24", False, "direct_pv"),
        ("legacy", "dc24", True, "price"),
        ("legacy", "dc24", True, "during_service"),
        ("legacy", "dc24", False, "vacation"),
        ("legacy", "dc48", True, "homecoming"),
        ("legacy", "dc48", False, "price"),
    ],
)
async def test_waiting_economic_source_switch_revalidates_current_plan_evidence(
    rig, hass, freezer, monkeypatch, mode, source, activate, change
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    legacy = mode == "legacy"
    soc = 5 if change == "physical" else 80
    configure(c, hass, soc, sun=8)
    c._schedule_replan = Mock()
    market = "sensor.f080_waiting_source_market"
    c.raw_config[CONF_MARKET_ENTITY] = market
    if legacy:
        c.raw_config.update(
            {
                CONF_RESERVE_MODE: "off",
                CONF_INVERTER_LIMIT_ENTITY: None,
                CONF_INVERTER_BLOCK_SWITCH: None,
            }
        )
    exact_price_case = not legacy and source == "dc24" and activate
    if exact_price_case:
        c.raw_config[CONF_SUPPORT_DC48_SWITCH] = None

    feedback = {PSU24: "binary_sensor.market_psu24", DCDC: "binary_sensor.market_dcdc"}
    c.raw_config.update(
        support_dc24_feedback=feedback[PSU24], support_dcdc_feedback=feedback[DCDC]
    )
    initial = {
        "dc24": source == "dc24" and not activate,
        "dc48": source == "dc48" and not activate,
    }
    c._support_state.update(initial)
    for entity, state in (
        (PSU24, initial["dc24"]),
        (DCDC, not initial["dc24"]),
        (PSU48, initial["dc48"]),
    ):
        hass.states.async_set(entity, "on" if state else "off")
        if entity in feedback:
            hass.states.async_set(feedback[entity], "on" if state else "off")

    def publish_prices(values, state):
        hass.states.async_set(
            market,
            state,
            {
                "data": [
                    {
                        "start_time": (now + timedelta(hours=index)).isoformat(),
                        "end_time": (now + timedelta(hours=index + 1)).isoformat(),
                        "price_eur_per_mwh": value,
                    }
                    for index, value in enumerate(values)
                ]
            },
        )

    initial_prices = (100, 300, 100)
    revised_prices = (300, 100, 100)
    publish_prices(initial_prices, "100")
    if change == "homecoming":
        await c.learner.async_set_vacation(True)
    capture, config, inputs = await c._capture_plan_inputs(
        now, hass.loop.time(), soc, [8, 8, 8], 0
    )
    inputs = replace(
        inputs,
        slots=tuple(
            HourSlot(
                index, now + timedelta(hours=index), 1, now.hour + index, pv, 0, dc
            )
            for index, (pv, dc) in enumerate(((0, 100), (0, 100), (250, 0)))
        ),
        pv_daily_credit=(),
    )
    if exact_price_case:
        config = SystemConfig(
            battery=BatteryParams(1000, 5, 95, 1, 1),
            charger=ConverterParams(2000, 1, 0),
            inverter=ConverterParams(1000, 1, 0),
            support=SupportParams(
                configured=True, coordinated=True, dc48_available=False
            ),
            reserve=ReserveParams(True, 1),
        )
        config = replace(config, control=replace(config.control, soc_buffer_percent=0))
    result = plan(config, inputs)
    desired = dict(initial)
    desired[source] = activate
    if exact_price_case and change != "physical":
        assert support_state(config, soc, False, False, False) == (False, False)
        assert result.support_dc24_now
        revised = replace(
            inputs,
            market_prices=tuple(
                MarketPrice(price.start, price.end, value)
                for price, value in zip(
                    inputs.market_prices, revised_prices, strict=True
                )
            ),
        )
        assert not plan(config, revised).support_dc24_now
    # Preserve the remaining captured evidence when staging each source direction.
    result = replace(
        result, support_dc24_now=desired["dc24"], support_dc48_now=desired["dc48"]
    )
    if result.trajectory.flows:
        first, *rest = result.trajectory.flows
        result = replace(
            result,
            trajectory=replace(
                result.trajectory,
                flows=(replace(first, support_dc48_requested=desired["dc48"]), *rest),
            ),
        )
    selected = CyclePlan(
        capture, config, inputs, result, config.reserve.enabled, {}, False, None
    )
    c._publish_actor_authority(selected)
    assert not c._authority.load_evidence_lost(inputs)
    if change == "direct_pv":
        c.live_ac.envelope = replace(c.live_ac.envelope, dc_plan=None)
        c.raw_config.update(
            {
                "operation_pv_power_entity": "sensor.source_pv_power",
                "operation_house_power_entity": "sensor.source_house_power",
                CONF_DC_LOAD_ENTITY: "sensor.source_dc_power",
            }
        )
        for entity, state in (
            ("sensor.source_pv_power", "500"),
            ("sensor.source_house_power", "100"),
            ("sensor.source_dc_power", "100"),
        ):
            hass.states.async_set(entity, state, {"unit_of_measurement": "W"})
        assert c.live_ac.pv_source_permission(config)

    async def change_evidence():
        freezer.tick(2)
        if change in ("vacation", "homecoming"):
            await c.learner.async_set_vacation(change == "vacation")
        else:
            publish_prices(
                initial_prices if change == "same_price" else revised_prices, "300"
            )
        assert c._authority.load_evidence_lost(inputs) == (change != "same_price")
        assert c.plan_evidence_lost(profile_only=True) == (
            change in ("vacation", "homecoming")
        )

    monkeypatch.delattr(c, "_switch_entity")
    blocking_limit, unblock_service = asyncio.Event(), asyncio.Event()

    async def set_limit(call):
        assert call.data["value"] == 0
        calls.append((LIMIT, 0))
        blocking_limit.set()
        await unblock_service.wait()
        hass.states.async_set(LIMIT, "0")
        hass.states.async_set(BLOCK, "on")

    async def set_switch(call):
        entity = call.data["entity_id"]
        on = call.service == "turn_on"
        calls.append((entity, on))
        source_actor = PSU24 if source == "dc24" else PSU48
        if change == "during_service" and (entity, on) == (source_actor, True):
            await change_evidence()
        await _publish_switch_report(
            hass, feedback, entity, "on" if on else "off", call.context
        )

    async def elapsed_overlap(seconds):
        freezer.tick(seconds)

    hass.services.async_register("number", "set_value", set_limit)
    for domain in ("homeassistant", "switch"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, set_switch)
    with patch(
        "custom_components.battery_manager.rail_transfer.asyncio",
        SimpleNamespace(sleep=elapsed_overlap),
    ):
        if legacy:
            async with c._switch_lock:
                pending = asyncio.create_task(
                    c._execute_support_switching(desired, pv_plan=(config, inputs))
                )
                if change != "during_service":
                    await change_evidence()
            await pending
        else:
            pending = asyncio.create_task(
                execute_coordinated_support(c, desired, False, config, now)
            )
            try:
                await asyncio.wait_for(blocking_limit.wait(), timeout=5)
                if change != "during_service":
                    await change_evidence()
            finally:
                unblock_service.set()
                await pending

    relay_calls = [(actor, on) for actor, on in calls if actor in (PSU24, PSU48, DCDC)]
    if change in ("same_price", "physical"):
        assert relay_calls == [(PSU24, True), (DCDC, False)]
    elif change == "direct_pv":
        assert relay_calls == [(DCDC, True), (PSU24, False)]
        assert c._coordinated_support_diag["pv_priority"]
    elif change == "during_service":
        assert relay_calls == [(PSU24 if source == "dc24" else PSU48, True)]
        assert hass.states.is_state(DCDC, "on")
        if not legacy:
            assert c._coordinated_support_diag["reason"] == "plan_changed"
    else:
        assert relay_calls == []
        assert hass.states.is_state(PSU24, "on" if initial["dc24"] else "off")
        assert hass.states.is_state(PSU48, "on" if initial["dc48"] else "off")


@pytest.mark.parametrize(
    "change",
    [
        "before_entry",
        "inverter_wait",
        "meter_lost",
        "after_48v_confirmation",
        "measured_homecoming",
        "price_only",
        "superseded_forecast",
        "expired_measurement",
    ],
)
async def test_pv_source_release_needs_current_dc_forecast_or_measured_demand(
    rig, hass, freezer, monkeypatch, change
):
    c, calls, *_ = rig
    now = CAPTURE.replace(minute=0)
    freezer.move_to(now)
    configure(c, hass, 80, sun=8)
    c._schedule_replan = Mock()
    market = "sensor.f080_pv_source_market"
    meter = "sensor.f080_pv_dc_demand"
    c.raw_config.update(
        {
            CONF_MARKET_ENTITY: market,
            CONF_DC_LOAD_ENTITY: meter,
            "dc_base_load_w": 100,
            "dc_variable_load_w": 200,
            "dc_variable_start_hour": 0,
            "dc_variable_end_hour": 24,
            "operation_pv_power_entity": "sensor.pv_source_pv",
            "operation_house_power_entity": "sensor.pv_source_house",
        }
    )
    for entity, state in (
        ("sensor.pv_source_pv", "350"),
        ("sensor.pv_source_house", "150"),
    ):
        hass.states.async_set(entity, state, {"unit_of_measurement": "W"})
    if change in ("meter_lost", "measured_homecoming", "expired_measurement"):
        hass.states.async_set(meter, "100", {"unit_of_measurement": "W"})

    def publish_price(price):
        hass.states.async_set(
            market,
            str(price),
            {
                "data": [
                    {
                        "start_time": now.isoformat(),
                        "end_time": (now + timedelta(hours=1)).isoformat(),
                        "price_eur_per_mwh": price,
                    }
                ]
            },
        )

    publish_price(100)
    feedback = {
        PSU24: "binary_sensor.pv_source_psu24",
        DCDC: "binary_sensor.pv_source_dcdc",
    }
    c.raw_config.update(
        support_dc24_feedback=feedback[PSU24], support_dcdc_feedback=feedback[DCDC]
    )
    for entity, state in ((PSU24, "on"), (PSU48, "on"), (DCDC, "off")):
        hass.states.async_set(entity, state)
        if entity in feedback:
            hass.states.async_set(feedback[entity], state)
    c._support_state.update(dc24=True, dc48=True)
    await c.learner.async_set_vacation(True)
    capture, config, inputs = await c._capture_plan_inputs(
        now, hass.loop.time(), 80, [8, 8, 8], 0
    )
    assert inputs.slots[0].dc_wh / inputs.slots[0].duration == pytest.approx(100)
    assert config.dc_profile.power_w(now.hour) == 300
    config = replace(config, control=replace(config.control, soc_buffer_percent=0))
    result = plan(config, inputs)
    c._publish_actor_authority(
        CyclePlan(capture, config, inputs, result, True, {}, False, None)
    )
    c.live_ac.envelope = replace(c.live_ac.envelope, dc_plan=None)
    assert c.live_ac.envelope.dc_forecast_w == pytest.approx(100)
    assert c.live_ac.pv_source_permission(config)
    assert not c.plan_evidence_lost(inputs, profile_only=True)

    async def homecoming():
        await c.learner.async_set_vacation(False)
        assert not c.learner.vacation_active
        assert c.plan_evidence_lost(inputs, profile_only=True)

    if change == "expired_measurement":
        freezer.move_to(c.live_ac.envelope.expires)
        hass.states.async_set(meter, "100", {"unit_of_measurement": "W"})
        assert not c.live_ac.pv_source_permission(config)
        return
    if change == "superseded_forecast":
        successor = replace(inputs, soc_coordinate=replace(inputs.soc_coordinate))
        c._authority.install(successor, c.live_ac.envelope.expires)
        assert c.authority_revoked(inputs, load_start=False)
        assert not c.live_ac.pv_source_permission(config)
        return

    monkeypatch.delattr(c, "_switch_entity")
    blocked, resume = asyncio.Event(), asyncio.Event()

    async def set_limit(call):
        assert call.data["value"] == 0
        calls.append((LIMIT, 0))
        blocked.set()
        await resume.wait()
        hass.states.async_set(LIMIT, "0")
        hass.states.async_set(BLOCK, "on")

    async def set_switch(call):
        entity = call.data["entity_id"]
        on = call.service == "turn_on"
        calls.append((entity, on))
        await _publish_switch_report(
            hass, feedback, entity, "on" if on else "off", call.context
        )
        if change == "after_48v_confirmation" and (entity, on) == (PSU48, False):
            await homecoming()

    async def elapsed_overlap(seconds):
        freezer.tick(seconds)

    hass.services.async_register("number", "set_value", set_limit)
    for domain in ("homeassistant", "switch"):
        for service in ("turn_on", "turn_off"):
            hass.services.async_register(domain, service, set_switch)
    if change == "before_entry":
        await homecoming()
    with patch(
        "custom_components.battery_manager.rail_transfer.asyncio",
        SimpleNamespace(sleep=elapsed_overlap),
    ):
        pending = asyncio.create_task(
            execute_coordinated_support(
                c, {"dc24": True, "dc48": True}, False, config, now
            )
        )
        try:
            await asyncio.wait_for(blocked.wait(), timeout=5)
            if change == "price_only":
                publish_price(300)
                assert c.plan_evidence_lost(inputs)
                assert not c.plan_evidence_lost(inputs, profile_only=True)
            elif change in ("inverter_wait", "meter_lost", "measured_homecoming"):
                await homecoming()
                if change == "meter_lost":
                    hass.states.async_set(meter, "unavailable")
        finally:
            resume.set()
            await pending

    if change == "after_48v_confirmation":
        assert c.plan_evidence_lost(inputs, profile_only=True)
        await c.live_ac.run()

    relay_calls = [(actor, on) for actor, on in calls if actor in (PSU24, PSU48, DCDC)]
    if change in ("measured_homecoming", "price_only"):
        assert relay_calls == [(PSU48, False), (DCDC, True), (PSU24, False)]
        assert c._coordinated_support_diag["pv_priority"]
    elif change == "after_48v_confirmation":
        assert relay_calls == [(PSU48, False), (PSU48, True)]
        assert hass.states.is_state(PSU24, "on")
        assert hass.states.is_state(DCDC, "off")
    else:
        assert relay_calls == []
        assert hass.states.is_state(PSU48, "on")
        assert hass.states.is_state(PSU24, "on")
