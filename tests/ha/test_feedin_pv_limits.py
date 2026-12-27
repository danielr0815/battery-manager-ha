"""F-080 immediately bounds active and queued export when PV evidence changes."""

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from test_fast_updates import unload as unload
from test_feedin import SETPOINT
from test_pv_actuation_evidence import _export, _lose_tomorrow

from custom_components.battery_manager.const import (
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_FEEDIN_SETPOINT_ENTITY,
)
from custom_components.battery_manager.feedin_control import FeedInOrder, queue_order
from custom_components.battery_manager.market import CONF_MARKET_ENTITY
from custom_components.battery_manager.planning import planning_boundary

pytestmark = pytest.mark.freeze_time(real_asyncio=True)
TOMORROW = "sensor.pv_tomorrow"
OTHER = "input_number.unrelated_export_helper"


@pytest.fixture
async def exporting(hass, freezer, monkeypatch):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    config, inputs, limit = c._feedin_permission
    assert limit == pytest.approx(power, abs=0.1)
    assert limit + 100 <= config.feedin.max_w
    assert c.pv_plan_evidence_valid(config, inputs)
    monkeypatch.setattr(c, "_schedule_replan", Mock())
    return c, calls, (config, inputs), limit


def reaffirm_evidence(hass, freezer):
    freezer.tick(1)
    state = hass.states.get(TOMORROW)
    hass.states.async_set(TOMORROW, state.state, state.attributes, force_update=True)


async def raise_above_daily_proof(c, plan, limit):
    await c._execute_feedin(
        limit + 100,
        "existing export with full evidence",
        plan=plan,
        independent_limit_w=limit,
    )
    assert c._feedin_read_power_w() == pytest.approx(limit + 100, abs=0.1)


@pytest.mark.parametrize("lost", [False, True])
async def test_unknown_setpoint_requires_a_stop_only_when_evidence_is_lost(
    exporting, hass, freezer, lost
):
    c, calls, plan, _ = exporting
    hass.states.async_set(SETPOINT, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert c._feedin_read_power_w() is None
    c._listeners_setup = True

    if lost:
        _lose_tomorrow(hass, freezer)
    else:
        reaffirm_evidence(hass, freezer)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c.pv_plan_evidence_valid(*plan) is not lost
    assert c.pv_plan_evidence_valid(*plan, today_only=True)
    assert calls == []
    stop = c.feedin_stop_diagnostic()["stop"]
    if not lost:
        assert stop is None
        return

    assert stop["entity_id"] == SETPOINT
    assert stop["reason"] == "PV forecast evidence lost"
    # An unavailable helper cannot confirm zero. Its next real report lets
    # the previously booked stop settle, without a new economic plan.
    await c._execute_feedin(0, "retry while unavailable")
    assert calls == []
    assert c.feedin_stop_diagnostic()["stop"] == stop
    hass.states.async_set(SETPOINT, str(-c._feedin_last_written_w))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, 0)]
    assert c._feedin_read_power_w() == 0
    assert c.feedin_stop_diagnostic()["stop"] is None


async def test_pv_event_stops_an_expired_permission_without_waiting_for_its_timer(
    exporting, hass, freezer
):
    c, calls, (_, inputs), _ = exporting
    boundary = planning_boundary(inputs)
    assert boundary is not None
    # Exercise the ordering in which the already-due timer has not run yet.
    c._cancel_plan_timers()
    c._async_unsub_refresh()
    c._listeners_setup = True
    freezer.move_to(boundary - timedelta(seconds=1))
    reaffirm_evidence(hass, freezer)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, 0)]
    assert c._feedin_read_power_w() == 0
    assert c._feedin_permission is None


@pytest.mark.parametrize("unexposed", ["zero", "no_permission", "no_binding", "manual"])
async def test_lost_pv_does_not_command_a_helper_without_automatic_exposure(
    exporting, hass, freezer, monkeypatch, unexposed
):
    c, calls, plan, limit = exporting
    permission = c._feedin_permission
    if unexposed == "zero":
        # A current permission can still exist after the actual source falls
        # to zero. There is no positive output or queued command to withdraw.
        hass.states.async_set(SETPOINT, "0")
        await hass.async_block_till_done()
        assert c._feedin_read_power_w() == 0
        assert c._feedin_permission is permission
    elif unexposed == "no_permission":
        await c._execute_feedin(0, "confirmed zero")
        assert c._feedin_permission is None
        calls.clear()
    elif unexposed == "no_binding":
        monkeypatch.setitem(c.raw_config, CONF_FEEDIN_SETPOINT_ENTITY, "")
        assert c._feedin_entities() is None
    else:
        hass.states.async_set(
            SETPOINT, str(-(limit + 100)), context=Context(user_id="operator")
        )
        c._update_feedin_mode(dt_util.now())
        assert c._feedin_manual_owns(SETPOINT)
        assert c._feedin_permission is permission
    c._listeners_setup = True

    _lose_tomorrow(hass, freezer)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not c.pv_plan_evidence_valid(*plan)
    assert calls == []
    assert c.feedin_stop_diagnostic()["stop"] is None
    if unexposed == "manual":
        assert c._feedin_read_power_w() == pytest.approx(limit + 100, abs=0.1)
        assert c._feedin_manual_owns(SETPOINT)


async def test_over_limit_export_already_sent_is_stopped_after_its_acknowledgment(
    exporting, hass, freezer
):
    c, calls, plan, limit = exporting
    entered, finish = asyncio.Event(), asyncio.Event()

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if value < 0:
            entered.set()
            await finish.wait()
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    # No queued-task metadata: the persisted in-flight write is the evidence
    # of exposure. Its larger value has not reached the helper yet.
    in_flight = asyncio.create_task(
        c._execute_feedin(
            limit + 100, "in flight", plan=plan, independent_limit_w=limit
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert c._feedin_read_power_w() == pytest.approx(limit, abs=0.1)
        assert any(write.power_w > limit for write in c._feedin_open_exports.values())
        _lose_tomorrow(hass, freezer)
        assert not await c._withdraw_invalid_pv_authority(dt_util.now())
        stop = c.feedin_stop_diagnostic()["stop"]
        assert stop["needs_zero_report"]
        assert stop["entity_id"] == SETPOINT
        assert calls == [(SETPOINT, pytest.approx(-(limit + 100), abs=0.1))]
    finally:
        finish.set()
        await in_flight
        await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [(SETPOINT, pytest.approx(-(limit + 100), abs=0.1)), (SETPOINT, 0)]
    assert c._feedin_read_power_w() == 0
    assert c.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize(
    "queued", ["over_limit", "within_limit", "foreign_helper", "no_booking"]
)
async def test_pv_event_checks_the_queued_reduction_for_this_helper(
    exporting, hass, freezer, queued
):
    c, calls, plan, limit = exporting
    await raise_above_daily_proof(c, plan, limit)
    calls.clear()
    c._listeners_setup = True
    desired = limit + 50 if queued == "over_limit" else limit - 25
    async with c._feedin_lock:
        if queued == "no_booking":
            c._feedin_task = asyncio.create_task(c._execute_feedin(0, "untracked stop"))
            c._feedin_task_order = None
        else:
            destination = OTHER if queued == "foreign_helper" else SETPOINT
            queue_order(
                c,
                FeedInOrder(
                    desired, "queued reduction", plan, limit, destination, plan[1]
                ),
            )
        waiting = c._feedin_task
        _lose_tomorrow(hass, freezer)
        await hass.async_block_till_done()
        assert waiting is c._feedin_task
        assert not waiting.done()
        assert calls == []
        stop = c.feedin_stop_diagnostic()["stop"]
        if queued == "within_limit":
            assert stop is None
        else:
            assert stop["entity_id"] == SETPOINT
            assert stop["reason"] == "PV forecast evidence lost"
    await waiting
    await hass.async_block_till_done(wait_background_tasks=True)
    expected = desired if queued == "within_limit" else 0
    assert calls == [(SETPOINT, pytest.approx(-expected, abs=0.1))]
    assert c._feedin_read_power_w() == pytest.approx(expected, abs=0.1)
    assert c.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize(
    "change",
    [
        "profile_before_dispatch",
        "profile_after_dispatch",
        "diagnostics",
        "price_only",
        "day",
        "day_cap",
    ],
)
async def test_feedin_rechecks_profile_through_durable_booking(
    hass, freezer, monkeypatch, change
):
    hourly = change in ("day", "day_cap")
    c, calls, power = await _export(hass, freezer, hourly=hourly, first_hour=800)
    if change == "price_only":
        now = dt_util.now()
        market = "sensor.f080_export_prices"
        c.raw_config[CONF_MARKET_ENTITY] = market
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
        hass.states.async_set(market, "120", prices)
        await c.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
        power = c._feedin_read_power_w()
        calls.clear()
    config, inputs, independent = c._feedin_permission
    assert (independent is not None) is hourly
    assert not c.plan_evidence_lost(inputs, profile_only=True)
    assert bool(inputs.market_prices) is (change == "price_only")
    desired = round(power - 25 if change == "day" else power + 25, 1)
    book = c._feedin_booking_store.async_book_feedin
    bookings = []

    async def during_booking(context_id, payload):
        stored = await book(context_id, payload)
        assert stored
        bookings.append(context_id)
        if change in ("profile_before_dispatch", "day", "day_cap"):
            await c.learner.async_set_vacation(True)
        elif change == "diagnostics":
            c.learner.data["diagnostics"] = {"test": str(context_id)}
            c.async_update_listeners()
        elif change == "price_only":
            hass.states.async_set(market, STATE_UNAVAILABLE, prices)
        return stored

    monkeypatch.setattr(c._feedin_booking_store, "async_book_feedin", during_booking)
    if change == "profile_after_dispatch":
        write = c._set_number_value

        async def change_after_dispatch(entity, value, **kwargs):
            written = await write(entity, value, **kwargs)
            if entity == SETPOINT and value < 0:
                await c.learner.async_set_vacation(True)
            return written

        monkeypatch.setattr(c, "_set_number_value", change_after_dispatch)
    await c._execute_feedin(
        desired,
        "queued profile test",
        plan=(config, inputs),
        independent_limit_w=independent,
    )
    assert len(bookings) == (2 if change == "day_cap" else 1)
    assert c.pv_plan_evidence_valid(config, inputs)
    assert c.plan_evidence_lost(inputs, profile_only=True) is (
        change not in ("diagnostics", "price_only")
    )
    if change == "price_only":
        assert c.plan_evidence_lost(inputs)
    if change == "profile_before_dispatch":
        assert calls == [(SETPOINT, 0)]
    elif change == "profile_after_dispatch":
        assert calls == [(SETPOINT, -desired), (SETPOINT, 0)]
    elif change == "day_cap":
        assert calls == [(SETPOINT, pytest.approx(-power, abs=0.1))]
    else:
        assert calls == [(SETPOINT, -desired)]
        assert c._feedin_read_power_w() == pytest.approx(desired, abs=0.1)


@pytest.mark.parametrize("export", ["regular", "missing_feedback", "day_proof"])
async def test_running_export_rechecks_profile_before_requesting_refresh(
    hass, freezer, monkeypatch, export
):
    day_proof = export == "day_proof"
    c, calls, power = await _export(hass, freezer, hourly=day_proof)
    config, inputs, independent = c._feedin_permission
    meter = hass.states.get(c.raw_config[CONF_FEEDIN_BATTERY_POWER_ENTITY])
    assert meter is not None
    meter_report = meter.last_reported
    assert (independent is not None) is day_proof
    if export == "missing_feedback":
        hass.states.async_set(SETPOINT, STATE_UNAVAILABLE)
    request_refresh = AsyncMock()
    monkeypatch.setattr(DataUpdateCoordinator, "async_request_refresh", request_refresh)
    await c.learner.async_set_vacation(True)
    assert c.pv_plan_evidence_valid(config, inputs)
    await c.async_request_refresh()
    request_refresh.assert_awaited_once()
    assert meter.last_reported == meter_report
    await hass.async_block_till_done(wait_background_tasks=True)
    if day_proof:
        assert calls == []
        assert c._feedin_read_power_w() == pytest.approx(power, abs=0.1)
        return
    if export == "missing_feedback":
        assert calls == []
        stop = c.feedin_stop_diagnostic()["stop"]
        assert stop is not None and stop["entity_id"] == SETPOINT
        hass.states.async_set(SETPOINT, str(-power))
        await c._execute_feedin(0, "test confirmed zero")
    assert calls == [(SETPOINT, 0)]
    assert c._feedin_read_power_w() == 0
