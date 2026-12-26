"""Regressions for the source authority and handoff contracts in D1 and D2."""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, execute
from test_coordinated_actuation import rig as rig
from test_dc24_stability import (
    OVERLAP_SECONDS,
    apply_rail_plan,
    publish_rail_plan,
)
from test_dc24_stability import cold_parallel_rail as cold_parallel_rail
from test_feedin import BASE_DATA

from custom_components.battery_manager.const import (
    CONF_DCDC_SWITCH,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_POWER_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    DEFAULT_CONFIG,
    DOMAIN,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.rail_feedback import RAIL_REPORT_MAX_AGE

DCDC_PROOF = "binary_sensor.dcdc_relay"
PSU_PROOF = "binary_sensor.psu_relay"
PSU_POWER = "sensor.old_source_w"
DELAY = DEFAULT_CONFIG[CONF_SUPPORT_SWITCH_DELAY_S]


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("coordinated", [False, True])
@pytest.mark.parametrize(
    ("first_reply", "booking_revocation"),
    [
        ("echo", "target"),
        ("assumed", "soc"),
        ("restored", None),
        ("unknown", None),
        ("unavailable", None),
        ("stale", None),
        ("foreign", None),
    ],
)
async def test_real_rail_return_waits_for_current_reports_of_both_relays(
    hass, freezer, coordinated, first_reply, booking_revocation
):
    """The DC/DC start alone cannot authorize PSU OFF or inverter release."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **BASE_DATA,
            CONF_DCDC_SWITCH: DCDC,
            CONF_SUPPORT_DC24_SWITCH: PSU24,
            CONF_SUPPORT_DC24_POWER_ENTITY: PSU_POWER,
            CONF_INVERTER_BLOCK_SWITCH: BLOCK if coordinated else None,
            CONF_INVERTER_LIMIT_ENTITY: LIMIT if coordinated else None,
            "support_dcdc_feedback": DCDC_PROOF,
            "support_dc24_feedback": PSU_PROOF,
        },
    )
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry)
    # Keep HA feedback listeners live, with the test as the only cycle driver.
    c._start_planning_protection = Mock()
    c._debounced_fast_update = AsyncMock()
    c._schedule_replan = Mock()
    c.update_interval = None
    c._support_state["dc24"] = True
    log = []
    switch_times = []
    request_contexts = {}
    overlap_after = []
    delay = asyncio.sleep

    hass.states.async_set(DCDC, "off")
    hass.states.async_set(PSU24, "on")
    hass.states.async_set(DCDC_PROOF, "on" if first_reply == "stale" else "off")
    if first_reply == "stale":
        freezer.tick(RAIL_REPORT_MAX_AGE + timedelta(seconds=1))
    hass.states.async_set(PSU_PROOF, "on")
    hass.states.async_set(
        BASE_DATA[CONF_SOC_ENTITY], "80", {"unit_of_measurement": "%"}
    )
    hass.states.async_set(BLOCK, "on")
    hass.states.async_set(LIMIT, "0")

    async def turn_on(call):
        assert call.data["entity_id"] == DCDC
        log.append((DCDC, True))
        request_contexts[DCDC] = call.context
        hass.states.async_set(DCDC, "on", context=call.context)
        if first_reply in ("assumed", "restored"):
            attr = "assumed_state" if first_reply == "assumed" else first_reply
            freezer.tick(timedelta(milliseconds=1))
            hass.states.async_set(DCDC_PROOF, "on", {attr: True}, context=call.context)
        elif first_reply in ("unknown", "unavailable"):
            hass.states.async_set(DCDC_PROOF, first_reply, context=call.context)
        elif first_reply == "foreign":
            hass.states.async_set(
                "binary_sensor.other_relay", "on", context=call.context
            )

    async def turn_off(call):
        assert call.data["entity_id"] == PSU24
        log.append((PSU24, False))
        switch_times.append(dt_util.utcnow())
        request_contexts[PSU24] = call.context
        hass.states.async_set(PSU24, "off", context=call.context)
        # A contrary qualified report defeats the actor's optimistic echo.
        freezer.tick(timedelta(milliseconds=1))
        hass.states.async_set(PSU_PROOF, "on")

    async def set_limit(call):
        value = float(call.data["value"])
        log.append((LIMIT, value))
        hass.states.async_set(LIMIT, str(value), context=call.context)
        hass.states.async_set(
            BLOCK, "on" if value == 0 else "off", context=call.context
        )

    async def overlap(seconds):
        if seconds != DELAY:
            await delay(seconds)
            return
        assert hass.states.is_state(DCDC_PROOF, "on")
        assert hass.states.is_state(PSU_PROOF, "on")
        overlap_after.append(dt_util.utcnow())
        freezer.tick(timedelta(seconds=seconds))

    async def return_rail():
        if coordinated:
            await execute(c, inverter=True)
        else:
            await c._async_execute_support_switching(
                {"dc24": False, "dc48": False}, None, None
            )

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    hass.services.async_register("number", "set_value", set_limit)
    try:
        with patch(
            "custom_components.battery_manager.rail_transfer.asyncio.sleep", overlap
        ):
            await return_rail()
            assert [(entity, value) for entity, value in log if entity != LIMIT] == [
                (DCDC, True)
            ]
            assert (LIMIT, 2300) not in log
            assert not overlap_after
            assert hass.states.is_state(PSU_PROOF, "on")
            assert c._support_state["dc24"]

            # A later cycle after the real dwell receives fresh SOC and relay reports.
            freezer.tick(timedelta(seconds=DEFAULT_CONFIG["min_switch_interval_s"]))
            hass.states.async_set(
                BASE_DATA[CONF_SOC_ENTITY], "80", {"unit_of_measurement": "%"}
            )
            hass.states.async_set(PSU_PROOF, "on")
            acknowledged_on = dt_util.utcnow()
            hass.states.async_set(DCDC_PROOF, "on", context=request_contexts[DCDC])
            if booking_revocation:
                write_booking = c._store.async_book_rail_off

                async def revoke_during_booking(entity, context, payload):
                    assert await write_booking(entity, context, payload)
                    assert entity == PSU24
                    if booking_revocation == "target":
                        hass.states.async_set(DCDC_PROOF, "unknown")
                        freezer.tick(timedelta(milliseconds=1))
                        hass.states.async_set(
                            DCDC_PROOF, "on", context=request_contexts[DCDC]
                        )
                    else:
                        hass.states.async_set(
                            BASE_DATA[CONF_SOC_ENTITY],
                            "80",
                            {"unit_of_measurement": "V"},
                        )
                    return True

                with patch.object(
                    c._store, "async_book_rail_off", revoke_during_booking
                ):
                    await return_rail()
                assert overlap_after == [acknowledged_on]
                assert not switch_times
                assert hass.states.is_state(PSU_PROOF, "on")
                persisted = await c._store.async_load()
                assert PSU24 not in persisted["support_commands_pending"]
                freezer.tick(timedelta(seconds=DEFAULT_CONFIG["min_switch_interval_s"]))
                hass.states.async_set(
                    BASE_DATA[CONF_SOC_ENTITY], "80", {"unit_of_measurement": "%"}
                )
                hass.states.async_set(PSU_PROOF, "on")
                acknowledged_on = dt_util.utcnow()
                hass.states.async_set(DCDC_PROOF, "on")
                overlap_after.clear()
            await return_rail()
            assert overlap_after == [acknowledged_on]
            assert switch_times == [acknowledged_on + timedelta(seconds=DELAY)]
            assert hass.states.is_state(PSU24, "off")
            assert hass.states.is_state(PSU_PROOF, "on")
            assert c._support_state["dc24"]
            assert c._entity_tristate(PSU24) is None
            assert c._supply_actor_requests[PSU24].state == "pending"
            assert (
                c.learned_state_snapshot()["support"]["dc24_confirmation"][
                    CONF_SUPPORT_DC24_SWITCH
                ]
                == "awaiting_off"
            )
            assert (LIMIT, 2300) not in log
            if coordinated:
                assert c._coordinated_support_diag["reason"] != "settled"
                assert not c._inverter_recommendation

            # Neither 0 W nor a restored OFF from the actual feedback entity settles it.
            hass.states.async_set(PSU_POWER, "0", {"unit_of_measurement": "W"})
            hass.states.async_set(PSU_PROOF, "off", {"restored": True})
            assert c._entity_tristate(PSU24) is None

            freezer.tick(timedelta(seconds=DEFAULT_CONFIG["min_switch_interval_s"]))
            hass.states.async_set(
                BASE_DATA[CONF_SOC_ENTITY], "80", {"unit_of_measurement": "%"}
            )
            hass.states.async_set(DCDC_PROOF, "on")
            hass.states.async_set(PSU_PROOF, "off", context=request_contexts[PSU24])
            await return_rail()
        assert c._entity_tristate(PSU24) is False
        assert (
            c.learned_state_snapshot()["support"]["dc24_confirmation"][
                CONF_SUPPORT_DC24_SWITCH
            ]
            == "reported"
        )
        assert not c._support_state["dc24"]
        assert log.count((PSU24, False)) == 1
        if coordinated:
            assert log[-1] == (LIMIT, 2300)
            assert c._inverter_recommendation
    finally:
        await c.async_cancel_actuation_tasks()
        await c.async_flush_persistent_state()
        c.cleanup()


async def test_old_source_cannot_extend_power_proof_after_handover():
    from datetime import UTC, datetime

    from test_cascade_manager import _LiveIncidentCoordinator

    from custom_components.battery_manager.cascade_manager import CascadeManager

    start = datetime(2026, 9, 6, 0, 14, tzinfo=UTC)
    hardware = _LiveIncidentCoordinator(start)
    hardware.hass.states.get("switch.b1_output").state = "on"
    manager = CascadeManager(hardware)
    manager._state("chain").update(enabled=True, phase="proving", source="b1")
    b1 = hardware.hass.states.get("sensor.b1_output_power")
    b2 = hardware.hass.states.get("sensor.b2_output_power")
    b1.state = "200"
    b2.state = "200"
    try:
        # The old source has one positive report before the handover.
        assert manager._power_proven("chain", start) is None
        handover = start + timedelta(seconds=1)
        assert await manager._handover("chain", "b2", handover)
        assert hardware.calls == [
            ("switch.b2_output", True),
            ("switch.b1_output", False),
        ]
        assert manager._state("chain")["source"] == "b2"

        first_new = handover + timedelta(seconds=61)
        b1.last_reported = first_new
        # Both meters can display the same watts. Only a fresh publication of
        # B2 can enter this proof window; B1's newer report counts for nothing.
        assert manager._power_proven("chain", first_new) is None
        b2.last_reported = first_new
        assert manager._power_proven("chain", first_new) is None
        b2.last_reported = first_new + timedelta(seconds=59)
        assert manager._power_proven("chain", b2.last_reported) is None
        b2.last_reported = first_new + timedelta(seconds=60)
        assert manager._power_proven("chain", b2.last_reported) is True
    finally:
        manager.cleanup()


@pytest.mark.freeze_time(real_asyncio=True)
async def test_handover_and_restart_cannot_revive_interrupted_rail_overlap(
    cold_parallel_rail, hass, freezer
):
    c, calls, _, report = cold_parallel_rail
    report(PSU24, True)
    report(DCDC, True)
    publish_rail_plan(c)
    delay = asyncio.sleep

    async def interrupted(seconds):
        if seconds != OVERLAP_SECONDS:
            await delay(seconds)
            return
        freezer.tick(timedelta(seconds=seconds / 2))
        report(PSU24, False)
        freezer.tick(timedelta(seconds=seconds / 2))
        report(PSU24, True)

    with patch(
        "custom_components.battery_manager.rail_transfer.asyncio.sleep", interrupted
    ):
        await apply_rail_plan(c)
    assert (DCDC, False) not in calls
    assert c._entity_tristate(DCDC) is True
    await c.async_set_support_manual("dc24", True)
    assert c.support_handed_over("dc24")
    await c.async_cancel_actuation_tasks()
    await c.async_flush_persistent_state()

    restarted = BatteryManagerCoordinator(hass, c.entry)
    restarted.raw_config.update(c.raw_config)
    restarted._schedule_replan = Mock()
    restarted.async_request_refresh = AsyncMock()
    restarted.data = {"valid": True}
    try:
        await restarted.async_load_persistent_state()
        restarted.rail_feedback.start()
        freezer.tick(timedelta(seconds=1))
        report(PSU24, True)
        report(DCDC, True)
        assert restarted.support_handed_over("dc24")
        calls.clear()
        await execute(restarted, dc24=True)
        assert not any(actor in (PSU24, DCDC) for actor, _ in calls)
        prior_owner = restarted._execute_coordinated_support(
            {"dc24": True, "dc48": False},
            False,
            restarted.build_system_config(),
            dt_util.now(),
        )
        await restarted.async_set_support_manual("dc24", False)
        await prior_owner
        assert not any(actor in (PSU24, DCDC) for actor, _ in calls)
        assert restarted._entity_tristate(DCDC) is True

        calls.clear()
        publish_rail_plan(restarted)
        elapsed = []

        async def renewed(seconds):
            if seconds != OVERLAP_SECONDS:
                await delay(seconds)
                return
            assert restarted._entity_tristate(DCDC) is True
            assert restarted._entity_tristate(PSU24) is True
            assert not any(actor in (PSU24, DCDC) for actor, _ in calls)
            elapsed.append(seconds)
            freezer.tick(timedelta(seconds=seconds))

        with patch(
            "custom_components.battery_manager.rail_transfer.asyncio.sleep", renewed
        ):
            await apply_rail_plan(restarted)
        assert elapsed == [OVERLAP_SECONDS]
        assert [(actor, on) for actor, on in calls if actor in (PSU24, DCDC)] == [
            (DCDC, False)
        ]
        # The switch feedback is still optimistic until the KNX channel reports.
        assert restarted._entity_tristate(DCDC) is None
        freezer.tick(timedelta(milliseconds=1))
        report(DCDC, False)
        assert restarted._entity_tristate(DCDC) is False
    finally:
        await restarted.async_cancel_actuation_tasks()
        await restarted.async_flush_persistent_state()
        restarted.cleanup()
