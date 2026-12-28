"""Tests for the early grid feed-in executor (F-FEEDIN, docs/F-FEEDIN.md).

Covers the two-phase setpoint executor (_apply_feedin/_execute_feedin): the
plan anchor with the negative-export sign convention, the event-driven
battery-power trim (downward immediate/unthrottled, upward 60-s throttled and
rate-capped), the re-anchor deadband, the manual-override mode with midnight
reset (Store-persisted), the runtime on/off switch, the G4/D-A8 fail-safe
zeros, startup adoption and the entity gating on the config toggle.

The setpoint service is faked per service re-registration (pattern:
_register_switch_services in test_load_switching.py); executor passes are
driven directly with a SimpleNamespace plan result (pattern: the
_apply_support_switching tests in test_support_switching.py).
"""

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.core import Context, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_stale_failsafe import _publish_pv

from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager.const import (
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_FEEDIN_DEADLINE_HOUR,
    CONF_FEEDIN_ENABLED,
    CONF_FEEDIN_MAX_W,
    CONF_FEEDIN_MIN_SOC,
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_SOC_ENTITY,
    DOMAIN,
    ENTITY_FEEDIN_MODE,
    ENTITY_FEEDIN_SWITCH,
    FEEDIN_MANUAL_GRACE_S,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator

SETPOINT = "input_number.acpowersetpoint"
BATT_POWER = "sensor.victron_system_battery_power"

BASE_DATA = {
    CONF_SOC_ENTITY: "sensor.test_soc",
    CONF_PV_FORECAST_TODAY: "sensor.pv_today",
    CONF_PV_FORECAST_TOMORROW: "sensor.pv_tomorrow",
    CONF_PV_FORECAST_DAY_AFTER: "sensor.pv_day_after",
}

FEEDIN_DATA = {
    CONF_FEEDIN_ENABLED: True,
    CONF_FEEDIN_SETPOINT_ENTITY: SETPOINT,
    CONF_FEEDIN_BATTERY_POWER_ENTITY: BATT_POWER,
    CONF_FEEDIN_MAX_W: 1000.0,
    CONF_FEEDIN_MIN_SOC: 30.0,
    CONF_FEEDIN_DEADLINE_HOUR: 9,
}

# Morning surplus (trim/anchor scenarios) and late evening (upward cap).
MORNING = datetime(2026, 7, 19, 7, 30, tzinfo=UTC)
LATE = datetime(2026, 7, 19, 23, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
async def _unload_entries_after_test(hass):
    """Unload whatever the test set up (lingering-timer guard, same reason
    as in test_config_flow.py)."""
    await hass.config.async_set_time_zone("UTC")
    # These tests drive the clock explicitly. A historical plan boundary
    # would otherwise dispatch immediately on HA's real-time event loop.
    with patch.object(BatteryManagerCoordinator, "_arm_plan_boundary"):
        yield
    await hass.async_block_till_done()
    for entry in hass.config_entries.async_entries(DOMAIN):
        await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


def _register_setpoint_service(hass, call_log):
    """Fake input_number.set_value: logs (entity_id, value) and applies the
    new state like a real input_number (the executor reads the value back)."""

    async def set_value(call):
        entity_id = call.data["entity_id"]
        value = float(call.data["value"])
        call_log.append((entity_id, value))
        previous = hass.states.get(entity_id)
        attributes = previous.attributes if previous is not None else None
        hass.states.async_set(entity_id, str(value), attributes, context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)


def _cancel_debounce(coordinator):
    """Drop a pending debounced refresh so every pass in a test is the
    explicit one (a stray refresh would stamp real-time state)."""
    if coordinator._debounce_task:
        coordinator._debounce_task.cancel()
        coordinator._debounce_task = None


def _set_battery_power(hass, coordinator, value):
    hass.states.async_set(BATT_POWER, value)
    _cancel_debounce(coordinator)


def _set_setpoint(hass, coordinator, value):
    hass.states.async_set(SETPOINT, value)
    _cancel_debounce(coordinator)


def _result(plan_w, by_day_wh=None):
    """Minimal PlanResult stand-in for the feed-in executor."""
    return SimpleNamespace(
        feedin_schedule_w=(plan_w,) if plan_w else (),
        feedin_by_day_wh=by_day_wh or {},
    )


async def _executor_pass(
    hass, coordinator, result, *, soc=55.0, moment=MORNING, seed_plan_trace=True
):
    """One executor pass pinned to `moment` (mirrors the _async_update_data
    call site; the background actuation completes inside the pinned window).

    `seed_plan_trace`: the R16 stability brake reads the plan value's spread
    over a sliding window; tests for the trim/re-anchor/fail-safe mechanics
    predate it and step the plan value deliberately — seeding the trace with
    the pass's own value keeps them isolated from the brake (spread 0). The
    brake's own tests pass False and drive the trace themselves."""
    config = coordinator.build_system_config()
    if seed_plan_trace:
        plan_w = result.feedin_schedule_w[0] if result.feedin_schedule_w else 0.0
        coordinator._feedin_plan_trace.clear()
        coordinator._feedin_plan_trace.append((moment, plan_w))
    with patch.object(dt_util, "now", return_value=moment):
        await coordinator._apply_feedin(result, config, soc, moment)
        if coordinator._feedin_task is not None:
            await coordinator._feedin_task
        await hass.async_block_till_done()
    _cancel_debounce(coordinator)


async def _refresh_at(hass, coordinator, moment):
    """One full coordinator refresh pinned to `moment` — the feed-in mode
    judgement and the executor run inside _async_update_data. The R16 plan
    trace is cleared first: these tests exercise other mechanics, so the
    planner's own value must not trip the stability brake mid-test."""
    coordinator._feedin_plan_trace.clear()
    with patch.object(dt_util, "now", return_value=moment):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    _cancel_debounce(coordinator)


async def _setup_base(hass):
    """Config entry WITHOUT the feed-in section (feature off)."""
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})
    entry = MockConfigEntry(
        domain=DOMAIN, data=BASE_DATA, title="Battery Manager", version=2
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN][entry.entry_id], entry


async def _setup(hass, call_log, *, feedin_enabled=True, grid_options=None):
    """Config entry with the feed-in section enabled and the setpoint service
    faked (the setup-time refresh may already have driven the executor — the
    planner books feed-in on the sunny test day; _reset_executor_baseline
    brings the tests back to a deterministic baseline)."""
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    _publish_pv(hass, MORNING.replace(hour=0, minute=0), ("10.0",) * 3)
    hass.states.async_set(SETPOINT, "0")
    hass.states.async_set(BATT_POWER, "0")
    _register_setpoint_service(hass, call_log)

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            **BASE_DATA,
            **FEEDIN_DATA,
            CONF_FEEDIN_ENABLED: feedin_enabled,
            **(grid_options or {}),
        },
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    with patch.object(dt_util, "now", return_value=MORNING):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data[DOMAIN][entry.entry_id]
        if coordinator._feedin_task is not None:
            await coordinator._feedin_task
    # The tests drive every refresh explicitly (pinned in time). The live
    # tracked-entity listener would otherwise schedule a 5-s-debounced full
    # replan on every setpoint/battery-power state change, stamping real-time
    # state and racing the pinned passes; the event WIRING is asserted via
    # _tracked_entities() instead (test_downward_trim_is_immediate_and_unthrottled).
    coordinator._listeners_setup = False
    _cancel_debounce(coordinator)
    return coordinator, entry


def _reset_executor_baseline(hass, coordinator, call_log):
    """Re-baseline after the setup-time refresh: adopted at a 0 setpoint,
    auto mode, no trim/tick history (pattern: the _load_* resets in
    test_load_switching._setup)."""
    coordinator._feedin_adopted = True
    coordinator._feedin_last_written_w = 0.0
    coordinator._feedin_last_write_at = None
    coordinator._feedin_manual_until = None
    coordinator._feedin_last_upward_at = None
    coordinator._feedin_last_reanchor_at = None
    coordinator._feedin_prev_written_w = None
    coordinator._feedin_owned_entity = None
    coordinator._feedin_delivered = None
    coordinator._feedin_plan_trace.clear()
    coordinator._feedin_brake_engaged = False
    hass.states.async_set(SETPOINT, "0")
    hass.states.async_set(BATT_POWER, "0")
    _cancel_debounce(coordinator)
    call_log.clear()


async def _setup_feedin(hass, call_log, *, grid_options=None):
    coordinator, entry = await _setup(hass, call_log, grid_options=grid_options)
    _reset_executor_baseline(hass, coordinator, call_log)
    return coordinator, entry


# ---------------------------------------------------------------------------
# Plan anchor: slot > 0 writes the negative setpoint, slot 0 re-anchors to 0
# ---------------------------------------------------------------------------


async def test_plan_slot_writes_negative_setpoint_and_reanchors_to_zero(hass):
    """Sign convention: export is written NEGATIVE (a 500 W feed-in -> -500);
    the write is capped at max_w; a plan slot of 0 re-anchors the setpoint
    directly to 0 (the trim never engages on a 0 booking)."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)

    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == [(SETPOINT, -500.0)]
    assert float(hass.states.get(SETPOINT).state) == -500.0
    assert coordinator._feedin_last_written_w == 500.0

    # Plan above the max_w cap: the configured ceiling wins.
    await _executor_pass(hass, coordinator, _result(1500.0))
    assert calls[-1] == (SETPOINT, -1000.0)

    # Plan 0 -> direct re-anchor to 0 (0 <-> >0 transitions always write).
    await _executor_pass(hass, coordinator, _result(0.0))
    assert calls[-1] == (SETPOINT, 0.0)
    assert float(hass.states.get(SETPOINT).state) == 0.0
    assert coordinator._feedin_last_written_w == 0.0


# ---------------------------------------------------------------------------
# Event-driven battery-power trim (requirements 9/10)
# ---------------------------------------------------------------------------


async def test_downward_trim_is_immediate_and_unthrottled(hass):
    """Battery discharging (< -50 W deadband): the setpoint is cut by the
    discharge amount IMMEDIATELY, once per battery-power event, unthrottled —
    a sudden unmeasured consumer must not drain the battery for minutes."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    # The battery-power sensor (and the setpoint, for the override judgement)
    # drives the debounced refresh — the trim never waits for the 5-min poll.
    assert BATT_POWER in coordinator._tracked_entities()
    assert SETPOINT in coordinator._tracked_entities()

    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == [(SETPOINT, -500.0)]

    _set_battery_power(hass, coordinator, "-200")
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=5)
    )
    assert calls[-1] == (SETPOINT, -300.0)  # 500 booked - 200 discharging

    _set_battery_power(hass, coordinator, "-150")
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=10)
    )
    assert calls[-1] == (SETPOINT, -150.0)  # second trim right behind, no throttle

    _set_battery_power(hass, coordinator, "-400")
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=15)
    )
    assert calls[-1] == (SETPOINT, 0.0)  # clamped at 0 — never a battery drain


async def test_upward_trim_throttled_to_one_raise_per_minute(hass):
    """Battery charging (> +50 W): raise the setpoint by the charge amount to
    hold the battery at ~0 W — but max. one raise per 60 s (anti-hunting
    against the external controller)."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    day = {MORNING.date().isoformat(): 20000.0}  # cap never binds here

    await _executor_pass(hass, coordinator, _result(500.0, day))
    assert calls == [(SETPOINT, -500.0)]

    _set_battery_power(hass, coordinator, "200")
    await _executor_pass(hass, coordinator, _result(500.0, day))
    assert calls[-1] == (SETPOINT, -700.0)
    assert coordinator._feedin_last_upward_at == MORNING

    calls.clear()
    # A second raise inside the 60 s window is throttled. The plan is passed
    # at the trimmed value so ONLY the throttle is under test here (the
    # re-anchor pull on a drifted setpoint has its own test below).
    await _executor_pass(
        hass,
        coordinator,
        _result(700.0, day),
        moment=MORNING + timedelta(seconds=30),
    )
    assert calls == []

    # After the interval the next event raises again.
    await _executor_pass(
        hass,
        coordinator,
        _result(700.0, day),
        moment=MORNING + timedelta(seconds=61),
    )
    assert calls == [(SETPOINT, -900.0)]
    assert coordinator._feedin_last_upward_at == MORNING + timedelta(seconds=61)


async def test_upward_trim_capped_by_remaining_target_rate(hass):
    """The raise can never overshoot the booked energy: capped at
    min(max_w, remaining target Wh / hours until midnight)."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    day = {LATE.date().isoformat(): 700.0}  # 700 Wh left, 1 h to midnight

    await _executor_pass(hass, coordinator, _result(500.0, day), moment=LATE)
    assert calls == [(SETPOINT, -500.0)]

    _set_battery_power(hass, coordinator, "400")
    await _executor_pass(hass, coordinator, _result(500.0, day), moment=LATE)
    # cur + battery = 900, but the rate cap is min(1000, 700 Wh / 1 h) = 700.
    assert calls[-1] == (SETPOINT, -700.0)


async def test_battery_power_deadband_writes_nothing(hass):
    """Inside the ±50 W deadband the battery counts as idle: no trim write."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)

    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == [(SETPOINT, -500.0)]
    calls.clear()

    _set_battery_power(hass, coordinator, "30")
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=5)
    )
    assert calls == []

    _set_battery_power(hass, coordinator, "-49")
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=10)
    )
    assert calls == []


async def test_reanchor_pulls_drifted_setpoint_back_to_plan(hass):
    """The plan is the anchor: a setpoint drifted beyond the 25 W re-anchor
    deadband is pulled back to the plan slot value; drift below it is
    tolerated (the trim increments are estimates)."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    day = {MORNING.date().isoformat(): 20000.0}

    await _executor_pass(hass, coordinator, _result(500.0, day))
    _set_battery_power(hass, coordinator, "200")
    await _executor_pass(hass, coordinator, _result(500.0, day))  # trim -> 700
    assert calls[-1] == (SETPOINT, -700.0)

    # Battery idle again: the trim increment drifted 200 W from the plan —
    # beyond the deadband, so the next pass re-anchors to the slot value.
    _set_battery_power(hass, coordinator, "0")
    await _executor_pass(
        hass, coordinator, _result(500.0, day), moment=MORNING + timedelta(seconds=5)
    )
    assert calls[-1] == (SETPOINT, -500.0)

    # Sub-deadband drift (10 W) is tolerated: no write.
    _set_setpoint(hass, coordinator, "-490")
    await _executor_pass(
        hass, coordinator, _result(500.0, day), moment=MORNING + timedelta(seconds=10)
    )
    assert calls[-1] == (SETPOINT, -500.0)


# ---------------------------------------------------------------------------
# Manual-override mode (R7) — external takeover, midnight reset, Store
# ---------------------------------------------------------------------------


async def test_external_override_enters_manual_mode_until_midnight(hass):
    """A setpoint changed externally (≠ our last write, beyond the ~1-cycle
    grace) pauses the feature until the next midnight — persisted in the
    Store, mirrored by the mode sensor, hands off including the trim."""
    calls: list[tuple[str, float]] = []
    coordinator, entry = await _setup_feedin(hass, calls)
    registry = er.async_get(hass)
    mode_eid = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_MODE}"
    )
    assert hass.states.get(mode_eid).state == "auto"

    # The operator takes over the setpoint (export 900 W ≠ adopted baseline 0).
    _set_setpoint(hass, coordinator, "-900")

    # Judged on the next cycle — beyond the grace after any own write this
    # reads as an override, not as propagation lag.
    later = MORNING + timedelta(seconds=FEEDIN_MANUAL_GRACE_S + 1)
    await _refresh_at(hass, coordinator, later)
    tomorrow = later.date() + timedelta(days=1)
    # feedin_manual() compares against the CURRENT date — the manual window
    # (frozen July day) lies in the past from the test's wall clock, so the
    # accessor is read inside the pinned window too.
    with patch.object(dt_util, "now", return_value=later):
        assert coordinator.feedin_manual() is True
    assert coordinator._feedin_manual_until == tomorrow
    # Store-persisted (survives a restart).
    assert coordinator._persistent_payload()["feedin_manual_until"] == (
        tomorrow.isoformat()
    )
    # No writes while the operator owns the setpoint — not even the anchor.
    assert calls == []
    assert coordinator.data["feedin_mode"] == "manual"
    assert hass.states.get(mode_eid).state == "manual"

    # Midnight reset: automatic control re-adopts the operator's value as the
    # new baseline and resumes (here: re-anchors the idle-night plan to 0).
    # The SOC sensor is nudged first: it has been frozen at 55 the whole test,
    # and a full day's plan drift against a frozen reading is exactly what the
    # stale watchdog (correctly) fails the cycle with — which would skip the
    # judgement and with it the reset under test.
    hass.states.async_set(
        "sensor.test_soc", "56", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    midnight = (MORNING + timedelta(days=1)).replace(
        hour=0, minute=0, second=5, microsecond=0
    )
    _publish_pv(hass, midnight, ("10.0",) * 3)
    await _refresh_at(hass, coordinator, midnight)
    assert coordinator.feedin_manual() is False
    assert coordinator._feedin_manual_until is None
    assert coordinator._persistent_payload()["feedin_manual_until"] is None
    assert hass.states.get(mode_eid).state == "auto"
    assert float(hass.states.get(SETPOINT).state) == 0.0


async def test_runtime_switch_rising_edge_exits_manual_mode(hass):
    """Operator rule 2026-08-08: manual mode ends on a rising edge of the
    runtime switch (off -> on) — not only at midnight. The operator's last
    value is adopted as the baseline (not re-judged as an override), and the
    resumed automation re-anchors the setpoint to the plan."""
    calls: list[tuple[str, float]] = []
    coordinator, entry = await _setup_feedin(hass, calls)
    registry = er.async_get(hass)
    switch_eid = registry.async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_SWITCH}"
    )

    _set_setpoint(hass, coordinator, "-900")
    later = MORNING + timedelta(seconds=FEEDIN_MANUAL_GRACE_S + 1)
    await _refresh_at(hass, coordinator, later)
    assert coordinator._feedin_manual_until is not None
    assert calls == []  # hands off while the operator owns the setpoint

    # Switch during the same day's idle evening, while manual mode still owns
    # the setpoint and the automatic plan would re-anchor it to zero.
    idle = later.replace(hour=23)
    hass.states.async_set(
        "sensor.test_soc", "56", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    with patch.object(dt_util, "now", return_value=idle):
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": switch_eid}, blocking=True
        )
        await hass.async_block_till_done()
        # Advance past HA's refresh coalescing window without a wall-clock wait.
        coordinator._debounced_refresh.async_cancel()
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": switch_eid}, blocking=True
        )
        await hass.async_block_till_done()
    _cancel_debounce(coordinator)
    assert coordinator._feedin_manual_until is None
    assert coordinator._persistent_payload()["feedin_manual_until"] is None
    # The operator's 900 W was adopted as the baseline on the rising edge (so
    # it is not re-judged as an override), and the resumed automation
    # re-anchored the setpoint to the plan's idle value in the same refresh.
    assert calls and calls[-1] == (SETPOINT, 0.0)
    assert float(hass.states.get(SETPOINT).state) == 0.0


async def test_manual_mode_plans_the_operator_value_until_midnight(hass):
    """The plan mirrors the operator-owned setpoint for the rest of today —
    so the SOC forecast and the card lane reflect reality — while tomorrow
    plans automatically again. 0 W books nothing (no chart lane). The
    executor stays hands-off throughout (operator decision 2026-08-08)."""
    calls: list[tuple[str, float]] = []
    coordinator, _entry = await _setup_feedin(hass, calls)

    _set_setpoint(hass, coordinator, "-450")
    later = MORNING + timedelta(seconds=FEEDIN_MANUAL_GRACE_S + 1)
    await _refresh_at(hass, coordinator, later)
    today = later.date()
    feedins_today = [
        p.get("feedin", 0.0)
        for p in coordinator.data["soc_forecast"]
        if dt_util.parse_datetime(p["t"]).date() == today
    ]
    assert any(w == pytest.approx(450.0) for w in feedins_today)
    assert calls == []  # planned, never written

    # Operator value 0 W: nothing is planned for today — no feed-in lane.
    _set_setpoint(hass, coordinator, "0")
    await _refresh_at(hass, coordinator, later + timedelta(minutes=5))
    feedins_today = [
        p.get("feedin", 0.0)
        for p in coordinator.data["soc_forecast"]
        if dt_util.parse_datetime(p["t"]).date() == today
    ]
    assert not any(w > 0.0 for w in feedins_today)
    assert calls == []


# ---------------------------------------------------------------------------
# Runtime on/off switch (R6)
# ---------------------------------------------------------------------------


async def test_runtime_switch_off_writes_zero_once(hass):
    """Switch off pauses the executor: one 0 write (auto mode), then hands
    off — the setpoint is never driven while paused."""
    calls: list[tuple[str, float]] = []
    coordinator, entry = await _setup_feedin(hass, calls)
    registry = er.async_get(hass)
    switch_eid = registry.async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_SWITCH}"
    )
    assert hass.states.get(switch_eid).state == "on"

    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == [(SETPOINT, -500.0)]
    calls.clear()

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": switch_eid}, blocking=True
    )
    await hass.async_block_till_done()
    _cancel_debounce(coordinator)
    assert coordinator.feedin_enabled() is False
    assert hass.states.get(switch_eid).state == "off"
    # Persisted like the F-N2 manual flags, so a restart keeps the pause.
    assert coordinator._persistent_payload()["feedin_switch_on"] is False
    # The switch-off refresh already wrote the one-shot 0.
    assert calls == [(SETPOINT, 0.0)]

    # Further passes stay hands-off (no repeated writes).
    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == [(SETPOINT, 0.0)]


async def test_runtime_switch_off_survives_restart(hass):
    """The paused state is Store-backed: an unload/reload cycle (the unload
    flushes the runtime store) keeps the runtime switch off."""
    calls: list[tuple[str, float]] = []
    coordinator, entry = await _setup_feedin(hass, calls)
    await coordinator.async_set_feedin_enabled(False)
    await hass.async_block_till_done()
    _cancel_debounce(coordinator)
    assert coordinator.feedin_enabled() is False

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    with patch.object(dt_util, "now", return_value=MORNING + timedelta(minutes=5)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    reloaded = hass.data[DOMAIN][entry.entry_id]
    assert reloaded is not coordinator
    assert reloaded.feedin_enabled() is False
    assert not reloaded.build_system_config().feedin.automatic_enabled
    assert not any(p.get("feedin", 0) > 0 for p in reloaded.data["soc_forecast"])
    registry = er.async_get(hass)
    switch_eid = registry.async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_SWITCH}"
    )
    assert hass.states.get(switch_eid).state == "off"


# ---------------------------------------------------------------------------
# Fail-safes: G4 floor guard / D-A8 stale shed force the setpoint to 0
# ---------------------------------------------------------------------------


async def test_floor_guard_and_stale_shed_force_zero(hass):
    """An unsupervised export must not keep running: both fail-safes force
    the setpoint 0 (dwell-exempt) and block any positive write while latched."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)

    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == [(SETPOINT, -500.0)]
    calls.clear()

    coordinator._floor_guard_active = True
    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == [(SETPOINT, 0.0)]
    assert coordinator._feedin_last_written_w == 0.0
    # No positive write while the guard holds, plan booking notwithstanding.
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=5)
    )
    assert calls == [(SETPOINT, 0.0)]

    coordinator._floor_guard_active = False
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=10)
    )
    assert calls[-1] == (SETPOINT, -500.0)  # recovered

    calls.clear()
    coordinator._stale_shed_active = True
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=15)
    )
    assert calls == [(SETPOINT, 0.0)]


async def test_soc_at_feedin_floor_blocks_feedin(hass):
    """The live SOC gate is exclusive: at/below feedin_min_soc the executor
    stays at 0; one percent above it the plan is followed."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)

    await _executor_pass(hass, coordinator, _result(500.0), soc=30.0)
    assert calls == []  # 30 % is NOT above the 30 % floor

    await _executor_pass(hass, coordinator, _result(500.0), soc=31.0)
    assert calls == [(SETPOINT, -500.0)]


# ---------------------------------------------------------------------------
# Startup adoption: "changed while HA was down" counts as an override
# ---------------------------------------------------------------------------


async def test_startup_adoption_offline_change_enters_manual(hass, hass_storage):
    """Persisted own value 300 W, actual 900 W at startup: the drift happened
    while HA was down and counts as an operator override — manual mode, the
    actual value adopted as the new baseline, hands off."""
    calls: list[tuple[str, float]] = []
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set(SETPOINT, "-900")  # operator changed it while down
    hass.states.async_set(BATT_POWER, "0")
    _register_setpoint_service(hass, calls)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**BASE_DATA, **FEEDIN_DATA},
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    key = f"{DOMAIN}.{entry.entry_id}"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"feedin_last_written_w": 300.0},
    }

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._listeners_setup = False  # explicit refreshes only (see _setup)
    _cancel_debounce(coordinator)

    assert coordinator._feedin_adopted is True
    assert coordinator.feedin_manual() is True
    assert coordinator._feedin_last_written_w == 900.0
    # The executor keeps hands off — the setup refresh wrote nothing either.
    assert calls == []
    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls == []


async def test_startup_adoption_matching_value_stays_auto(hass, hass_storage):
    """Persisted own value == actual value at startup: unchanged since our
    write, so the feature stays in auto mode (no false-positive override)."""
    calls: list[tuple[str, float]] = []
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set(SETPOINT, "-500")
    hass.states.async_set(BATT_POWER, "0")
    _register_setpoint_service(hass, calls)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**BASE_DATA, **FEEDIN_DATA},
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    key = f"{DOMAIN}.{entry.entry_id}"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"feedin_last_written_w": 500.0},
    }

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator._listeners_setup = False  # explicit refreshes only (see _setup)
    _cancel_debounce(coordinator)

    assert coordinator._feedin_adopted is True
    assert coordinator.feedin_manual() is False


@pytest.mark.parametrize("former_helper_pending", [False, True])
@pytest.mark.parametrize("offline_change", [False, True])
async def test_restart_zeros_acknowledged_auto_export_after_adoption(
    hass, offline_change, former_helper_pending
):
    calls = []
    coordinator, entry = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500))
    assert calls == [(SETPOINT, -500)]
    if former_helper_pending:
        former = "input_number.former"
        coordinator._latch_feedin_stop(former, "earlier export")
        coordinator._feedin_other_manual[former] = MORNING.date() + timedelta(days=1)
    assert await hass.config_entries.async_unload(entry.entry_id)
    if offline_change:
        hass.states.async_set(SETPOINT, "-900")
    calls.clear()

    with patch.object(dt_util, "now", return_value=MORNING + timedelta(minutes=5)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        reloaded = hass.data[DOMAIN][entry.entry_id]
        if reloaded._feedin_task is not None:
            await reloaded._feedin_task
        assert reloaded.feedin_manual() is offline_change
    if offline_change:
        assert calls == []
        assert float(hass.states.get(SETPOINT).state) == -900.0
    else:
        assert calls[0] == (SETPOINT, 0)
        assert SETPOINT not in reloaded._feedin_stops
    if former_helper_pending:
        assert former in reloaded._feedin_other_manual


@pytest.mark.parametrize(
    ("raw", "operator"),
    [("-500", False), ("-0.8", True)],
    ids=["old-command-same-raw", "actual-operator-change"],
)
async def test_restart_recognizes_legacy_export_written_in_raw_watts(
    hass, raw, operator
):
    entry = MockConfigEntry(domain=DOMAIN, data={**BASE_DATA, **FEEDIN_DATA}, version=2)
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    legacy_context = Context()
    report_context = Context(user_id="operator") if operator else legacy_context
    power_unit = {"unit_of_measurement": "kW"}
    hass.states.async_set(SETPOINT, raw, power_unit, context=report_context)
    calls = []

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((call.data["entity_id"], value))
        hass.states.async_set(SETPOINT, str(value), power_unit, context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    legacy_state = {
        "feedin_last_written_w": 500.0,
        "feedin_owned_entity": SETPOINT,
        "feedin_stop": {
            "export_history": [
                {
                    "entity_id": SETPOINT,
                    "power_w": 500.0,
                    "context_id": legacy_context.id,
                }
            ],
        },
    }

    with patch.object(dt_util, "now", return_value=MORNING):
        await c._restore_feedin_state(legacy_state)
        assert c._feedin_startup_recovery
        c._recover_feedin_startup_binding(MORNING)
        assert c.feedin_manual() is operator
        if not operator:
            assert c.feedin_stop_diagnostic()["stop"]["needs_zero_report"]
            await c._feedin_task
    assert calls == ([] if operator else [(SETPOINT, 0)])
    assert c._feedin_read_power_w() == (800 if operator else 0)
    assert not c._feedin_open_exports
    assert c.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize("factor", [None, 42, "1", True])
async def test_restart_does_not_infer_watts_for_explicitly_unknown_export_factor(
    hass, factor
):
    entry = MockConfigEntry(domain=DOMAIN, data={**BASE_DATA, **FEEDIN_DATA})
    entry.add_to_hass(hass)
    c = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    context = Context()
    await c._restore_feedin_state(
        {
            "feedin_owned_entity": SETPOINT,
            "feedin_stop": {
                "export_history": [
                    {
                        "entity_id": SETPOINT,
                        "context_id": context.id,
                        "power_w": 500.0,
                        "watts_per_unit": factor,
                    }
                ],
            },
        }
    )
    assert c._feedin_export_history[context.id].watts_per_unit is None


# ---------------------------------------------------------------------------
# Entity gating: switch + mode sensor only with the config toggle
# ---------------------------------------------------------------------------


async def test_entities_exist_with_config_toggle(hass):
    calls: list[tuple[str, float]] = []
    _, entry = await _setup_feedin(hass, calls)
    registry = er.async_get(hass)
    switch_eid = registry.async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_SWITCH}"
    )
    mode_eid = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_MODE}"
    )
    assert switch_eid is not None
    assert mode_eid is not None
    assert hass.states.get(switch_eid).state == "on"  # default: on
    assert hass.states.get(mode_eid).state == "auto"


async def test_entities_absent_without_config_toggle(hass):
    coordinator, entry = await _setup_base(hass)
    registry = er.async_get(hass)
    assert (
        registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_SWITCH}"
        )
        is None
    )
    assert (
        registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_MODE}"
        )
        is None
    )
    # The feed-in entities are not tracked inputs either (feature off).
    assert SETPOINT not in coordinator._tracked_entities()
    assert BATT_POWER not in coordinator._tracked_entities()


# ---------------------------------------------------------------------------
# Fail-safes OUTSIDE the planning path, and the write-storm guards
# (review 2026-08-03 — every case below shipped broken in the first cut)
# ---------------------------------------------------------------------------


async def test_data_loss_forces_setpoint_to_zero_exactly_once(hass):
    """A SOC dropout raises UpdateFailed BEFORE `_apply_feedin`, so the export
    used to keep running unsupervised for the whole outage — draining the
    battery once PV fell below the setpoint. The zero is written from the
    failure path itself, and only once however long the outage lasts."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls[-1] == (SETPOINT, -500.0)

    # Outage that outlasted the input caches (SOC 6 h, forecasts 72 h) — that
    # is when `_get_soc`/`_get_forecasts` return None and the cycle fails.
    hass.states.async_set("sensor.test_soc", "unavailable")
    coordinator._last_valid_soc = None
    await _refresh_at(hass, coordinator, MORNING + timedelta(minutes=5))
    assert not coordinator.last_update_success
    assert calls[-1] == (SETPOINT, 0.0)

    writes = len(calls)
    await _refresh_at(hass, coordinator, MORNING + timedelta(minutes=10))
    await _refresh_at(hass, coordinator, MORNING + timedelta(minutes=15))
    assert len(calls) == writes  # idempotent: no write storm during the outage


async def test_runtime_switch_off_writes_zero_while_inputs_are_stale(hass):
    """The switch promised "the next `_apply_feedin` pass writes 0" — but that
    pass never comes while the inputs are stale, so the switch read `off` while
    the plant kept exporting. The zero is now written by the switch itself."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls[-1] == (SETPOINT, -500.0)

    hass.states.async_set("sensor.test_soc", "unavailable")
    coordinator._last_valid_soc = None
    with patch.object(dt_util, "now", return_value=MORNING + timedelta(minutes=5)):
        await coordinator.async_set_feedin_enabled(False)
        await hass.async_block_till_done()
    _cancel_debounce(coordinator)
    assert calls[-1] == (SETPOINT, 0.0)


async def test_unwired_setpoint_entity_is_released_to_zero_after_reload(hass):
    """Clearing the setpoint entity in the options flow stranded the last
    exported value forever: `_apply_feedin` returns before it can write the
    documented one-shot 0. The owning entity is persisted, so the reloaded
    coordinator releases it."""
    calls: list[tuple[str, float]] = []
    coordinator, entry = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500.0))
    assert calls[-1] == (SETPOINT, -500.0)
    assert coordinator._feedin_owned_entity == SETPOINT

    await coordinator.async_flush_persistent_state()
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    # The operator cleared the wiring: config_flow writes None for a cleared
    # selector field.
    hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_FEEDIN_SETPOINT_ENTITY: None},
    )
    calls.clear()
    with patch.object(dt_util, "now", return_value=MORNING + timedelta(minutes=5)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry.entry_id]
    reloaded._listeners_setup = False
    _cancel_debounce(reloaded)

    assert (SETPOINT, 0.0) in calls
    assert reloaded._feedin_owned_entity is None


async def test_downward_trim_does_not_rewrite_an_unchanged_value(hass):
    """Trim writes carry no deadband — but a sustained discharge clamps the
    trim at 0, and re-writing that same 0 on every pass flooded the log and
    hammered the state machine for the whole episode."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(400.0))
    assert calls[-1] == (SETPOINT, -400.0)

    _set_battery_power(hass, coordinator, "-800")
    await _executor_pass(
        hass, coordinator, _result(400.0), moment=MORNING + timedelta(seconds=5)
    )
    assert calls[-1] == (SETPOINT, 0.0)  # clamped

    writes = len(calls)
    for offset in (10, 15, 20):
        await _executor_pass(
            hass,
            coordinator,
            _result(400.0),
            moment=MORNING + timedelta(seconds=offset),
        )
    assert len(calls) == writes  # same value, still discharging: nothing written


async def test_reanchor_is_throttled_to_the_planning_interval(hass):
    """`_apply_feedin` also runs on every debounced battery-power event, so an
    ungated re-anchor undid each throttled upward trim seconds later and the
    setpoint oscillated against the external controller. One re-anchor per
    planning interval."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    day = {MORNING.date().isoformat(): 20000.0}

    await _executor_pass(hass, coordinator, _result(500.0, day))
    _set_battery_power(hass, coordinator, "200")
    await _executor_pass(hass, coordinator, _result(500.0, day))
    assert calls[-1] == (SETPOINT, -700.0)

    # First re-anchor: allowed, pulls back to the plan value.
    _set_battery_power(hass, coordinator, "0")
    await _executor_pass(
        hass, coordinator, _result(500.0, day), moment=MORNING + timedelta(seconds=5)
    )
    assert calls[-1] == (SETPOINT, -500.0)

    # Trim up again, then drift back inside the throttle window: the re-anchor
    # must NOT fire — that pair was the oscillation.
    _set_battery_power(hass, coordinator, "200")
    await _executor_pass(
        hass, coordinator, _result(500.0, day), moment=MORNING + timedelta(seconds=70)
    )
    assert calls[-1] == (SETPOINT, -700.0)
    _set_battery_power(hass, coordinator, "0")
    await _executor_pass(
        hass, coordinator, _result(500.0, day), moment=MORNING + timedelta(seconds=75)
    )
    assert calls[-1] == (SETPOINT, -700.0)  # unchanged: re-anchor suppressed

    # Past the interval it re-anchors again.
    await _executor_pass(
        hass, coordinator, _result(500.0, day), moment=MORNING + timedelta(seconds=320)
    )
    assert calls[-1] == (SETPOINT, -500.0)


async def test_external_change_during_an_active_trim_enters_manual_mode(hass):
    """The trim refreshes the write timestamp every few seconds, so a grace
    that blanket-excuses every difference masked operator overrides for as long
    as the trim ran. Only a state still showing the PREVIOUS value we wrote is
    propagation lag."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500.0))
    _set_battery_power(hass, coordinator, "-200")
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=5)
    )
    assert calls[-1] == (SETPOINT, -300.0)

    # Operator caps the export by hand, well inside the grace window.
    moment = MORNING + timedelta(seconds=10)
    assert moment - MORNING < timedelta(seconds=FEEDIN_MANUAL_GRACE_S)
    _set_setpoint(hass, coordinator, "-200")
    with patch.object(dt_util, "now", return_value=moment):
        coordinator._update_feedin_mode(moment)
        # Read inside the pinned window: feedin_manual() compares against the
        # CURRENT date (pattern: the override test above).
        assert coordinator.feedin_manual() is True

    writes = len(calls)
    await _executor_pass(hass, coordinator, _result(500.0), moment=moment)
    assert len(calls) == writes  # the operator owns the setpoint now


async def test_lagging_setpoint_state_is_not_read_as_an_override(hass):
    """The other side of the same rule: while the entity still shows the value
    we wrote BEFORE the last write, that is propagation lag, not an override."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500.0))
    _set_battery_power(hass, coordinator, "-200")
    await _executor_pass(
        hass, coordinator, _result(500.0), moment=MORNING + timedelta(seconds=5)
    )
    assert calls[-1] == (SETPOINT, -300.0)

    _set_setpoint(hass, coordinator, "-500")  # still the previous value
    moment = MORNING + timedelta(seconds=10)
    with patch.object(dt_util, "now", return_value=moment):
        coordinator._update_feedin_mode(moment)
    assert not coordinator.feedin_manual()


async def test_upward_trim_cap_ignores_the_energy_delivered_earlier(hass):
    """`feedin_by_day_wh` is booked over the slots from NOW on — it is already
    the remaining amount. Subtracting the energy delivered earlier today drove
    the cap to 0 and silently disabled the upward trim for the rest of the
    day."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    # The plan still books 12 kWh from now on (rate cap ~727 W over the 16.5 h
    # to midnight — above the 700 W the trim wants), while MORE than that was
    # already delivered earlier today. The old `day - delivered` drove the cap
    # to 0; the plan value alone must be used.
    day = {MORNING.date().isoformat(): 12000.0}
    coordinator._feedin_delivered = (MORNING.date(), 12500.0, MORNING)

    await _executor_pass(hass, coordinator, _result(500.0, day))
    assert calls[-1] == (SETPOINT, -500.0)
    _set_battery_power(hass, coordinator, "200")
    await _executor_pass(
        hass, coordinator, _result(500.0, day), moment=MORNING + timedelta(seconds=70)
    )
    assert calls[-1] == (SETPOINT, -700.0)


async def test_fast_tracked_input_does_not_starve_the_debounce(hass):
    """The battery-power sensor publishes every 1-2 s. Cancelling and
    restarting the 5 s sleep on every event meant the debounced refresh — and
    with it the trim that must react in SECONDS — never ran at all."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    coordinator._listeners_setup = True
    _cancel_debounce(coordinator)

    coordinator._handle_entity_change(None)
    armed = coordinator._debounce_task
    assert armed is not None
    for _ in range(5):
        coordinator._handle_entity_change(None)
    # Same task, still pending: the burst was absorbed, not restarted.
    assert coordinator._debounce_task is armed
    assert not armed.cancelled()

    coordinator._listeners_setup = False
    _cancel_debounce(coordinator)


# ---------------------------------------------------------------------------
# R16 plan-value stability brake (2026-08-08 pass-3 flicker incident)
# ---------------------------------------------------------------------------


async def test_plan_value_flap_holds_upward_writes(hass, caplog):
    """R16 stability brake: while the plan's slot-0 value scatters by more
    than FEEDIN_STABLE_SPREAD_W over the sliding window, every UPWARD write
    is held — the 2026-08-08 pass-3 flicker otherwise swung the setpoint
    0<->~1 kW every 1-2 min. Downward writes are never braked, and once the
    plan settles the anchor write goes through."""
    import logging

    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    t0 = MORNING

    async def pass_at(k_s, plan_w):
        await _executor_pass(
            hass,
            coordinator,
            _result(plan_w),
            moment=t0 + timedelta(seconds=k_s),
            seed_plan_trace=False,
        )

    with caplog.at_level(logging.INFO):
        # Stable 300 W plan: the first pass seeds the trace (spread 0), the
        # anchor write fires immediately.
        for k in (0, 10, 20):
            await pass_at(k, 300.0)
        assert calls == [(SETPOINT, -300.0)]

        # The plan starts flapping 0 <-> 800 W: the drop to 0 writes at once
        # (downward is never braked); every re-raise is held.
        await pass_at(30, 0.0)
        assert calls[-1] == (SETPOINT, 0.0)
        for k in range(40, 170, 10):
            await pass_at(k, 800.0 if (k // 10) % 2 == 0 else 0.0)
        assert all(v > -800.0 for _, v in calls), "no upward burst may pass"
        assert calls == [(SETPOINT, -300.0), (SETPOINT, 0.0)]
        assert coordinator._feedin_brake_engaged

        # The plan settles at 800 W; once the flap has aged out of the
        # window, the anchor write goes through and the brake releases.
        for k in range(220, 400, 10):
            await pass_at(k, 800.0)
        assert calls[-1] == (SETPOINT, -800.0)
        assert not coordinator._feedin_brake_engaged

    texts = [r.getMessage() for r in caplog.records]
    assert sum("F-FEEDIN R16" in t and "held at" in t for t in texts) == 1
    assert sum("brake released" in t for t in texts) == 1


async def test_downward_trim_stays_immediate_during_plan_flap(hass):
    """R16 never brakes the safety direction: with the plan value flapping,
    a discharging battery still cuts the setpoint immediately and
    unthrottled."""
    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    t0 = MORNING

    async def pass_at(k_s, plan_w):
        await _executor_pass(
            hass,
            coordinator,
            _result(plan_w),
            moment=t0 + timedelta(seconds=k_s),
            seed_plan_trace=False,
        )

    # Stable anchor 300 W first (write fires), then the plan starts flapping
    # (800 W pass held by the brake: trace spread 500 W).
    for k in (0, 10, 20):
        await pass_at(k, 300.0)
    assert calls == [(SETPOINT, -300.0)]
    await pass_at(30, 800.0)
    assert calls == [(SETPOINT, -300.0)]  # held

    # Battery discharging 800 W mid-flap: trim down by the discharge amount —
    # immediate, no brake, no deadband.
    _set_battery_power(hass, coordinator, "-800")
    await pass_at(40, 800.0)
    assert calls[-1] == (SETPOINT, 0.0)
    assert float(hass.states.get(SETPOINT).state) == 0.0


async def test_removing_battery_sensor_releases_owned_export_setpoint(hass):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500))
    with patch.object(
        coordinator,
        "raw_config",
        {**coordinator.raw_config, CONF_FEEDIN_BATTERY_POWER_ENTITY: None},
    ):
        await coordinator._feedin_release_orphan()
        await coordinator._feedin_task
    assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
    assert coordinator._feedin_owned_entity is None


async def test_runtime_switch_updates_forecast_for_all_days_and_resumes(hass):
    """R8: actual switch services remove feed-in from chart/day totals and restore it."""
    calls = []
    coordinator, entry = await _setup_feedin(hass, calls)
    moment = MORNING.replace(hour=7, minute=30)
    await _refresh_at(hass, coordinator, moment)
    assert any(p.get("feedin", 0) > 0 for p in coordinator.data["soc_forecast"])
    # The switch requests a refresh. Clear the HA cooldown so its replanning
    # can finish inside this pinned pass even after a deferred startup refresh.
    coordinator._debounced_refresh.async_cancel()
    registry = er.async_get(hass)
    switch_eid = registry.async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_{ENTITY_FEEDIN_SWITCH}"
    )
    with patch.object(dt_util, "now", return_value=moment):
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": switch_eid}, blocking=True
        )
        await hass.async_block_till_done()
    _cancel_debounce(coordinator)
    assert not coordinator.build_system_config().feedin.automatic_enabled
    assert not any(p.get("feedin", 0) > 0 for p in coordinator.data["soc_forecast"])
    assert all(
        "planned_feedin_kwh" not in day for day in coordinator.data["daily_surplus"]
    )
    assert coordinator.data["grid_export_kwh"] > 0
    assert float(hass.states.get(SETPOINT).state) == 0
    with patch.object(dt_util, "now", return_value=moment):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": switch_eid}, blocking=True
        )
        await hass.async_block_till_done()
    _cancel_debounce(coordinator)
    assert coordinator.build_system_config().feedin.automatic_enabled
    # HA coalesces immediate OFF/ON refresh requests. Drive the next refresh
    # explicitly rather than waiting through its production cooldown.
    await _refresh_at(hass, coordinator, moment)
    assert any(p.get("feedin", 0) > 0 for p in coordinator.data["soc_forecast"])


async def test_eager_own_write_cannot_enter_manual_before_task_assignment(hass):
    calls = []
    coordinator, entry = await _setup_feedin(hass, calls)
    coordinator._feedin_adopted = True
    coordinator._feedin_last_written_w = 500
    coordinator._feedin_task = None
    original = coordinator._set_number_value

    async def observed(entity, value, **kwargs):
        result = await original(entity, value, **kwargs)
        coordinator._update_feedin_mode(dt_util.now())
        assert not coordinator.feedin_manual()
        return result

    coordinator._set_number_value = observed
    await coordinator._execute_feedin(0, "regression eager confirmation")
    assert coordinator._feedin_last_written_w == 0
    assert not coordinator._feedin_write_pending
    assert not coordinator.feedin_manual()


@pytest.mark.parametrize("service_fails", [False, True])
async def test_short_soc_stop_withdraws_inflight_export(hass, service_fails):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    entered, resume = asyncio.Event(), asyncio.Event()
    sent = []

    async def delayed_set_value(call):
        value = float(call.data["value"])
        calls.append((call.data["entity_id"], value))
        if value == -500 and not sent:
            sent.append(call.context)
            entered.set()
            await resume.wait()
            if service_fails:
                raise RuntimeError("transport failed after dispatch")
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", delayed_set_value)
    config = coordinator.build_system_config()
    with patch.object(dt_util, "now", return_value=MORNING):
        await coordinator._apply_feedin(_result(500), config, 55, MORNING)
        await asyncio.wait_for(entered.wait(), timeout=5)
        try:
            await coordinator._apply_feedin(_result(500), config, 25, MORNING)
            await coordinator._apply_feedin(_result(500), config, 55, MORNING)
            assert coordinator.feedin_stop_diagnostic()["stop"] is not None
            assert hass.states.get(SETPOINT).state == "0"
            assert calls == [(SETPOINT, -500)]
        finally:
            resume.set()
        await coordinator._feedin_task
        assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
        if service_fails:
            await coordinator._apply_feedin(_result(500), config, 55, MORNING)
            await coordinator._feedin_task
            assert coordinator.feedin_stop_diagnostic()["open_exports"]
            assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
            hass.states.async_set(SETPOINT, "-500", context=sent[0])
            coordinator._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
            await coordinator._feedin_task
            assert calls[-1] == (SETPOINT, 0)
        assert coordinator.feedin_stop_diagnostic()["stop"] is None
        assert float(hass.states.get(SETPOINT).state) == 0.0

        await coordinator._apply_feedin(_result(500), config, 55, MORNING)
        await coordinator._feedin_task
        assert calls[-1] == (SETPOINT, -500)


@pytest.mark.parametrize("contextless", [False, True])
async def test_old_current_export_reopens_stop_but_historical_event_does_not(
    hass, contextless
):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    issued = {}

    async def set_value(call):
        value = float(call.data["value"])
        calls.append(value)
        issued[value] = call.context
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    await _executor_pass(hass, coordinator, _result(500))
    old = hass.states.get(SETPOINT)
    await _executor_pass(hass, coordinator, _result(600))
    await _executor_pass(hass, coordinator, _result(600), soc=25)
    await _executor_pass(hass, coordinator, _result(700))
    assert calls == [-500, -600, 0, -700]
    coordinator._observe_feedin_feedback(SETPOINT, old)
    assert coordinator.feedin_stop_diagnostic()["stop"] is None
    assert calls == [-500, -600, 0, -700]

    unrelated = "input_number.unrelated"
    hass.states.async_set(unrelated, "-500", context=Context(user_id="operator"))
    coordinator._observe_feedin_feedback(unrelated, hass.states.get(unrelated))
    assert unrelated not in coordinator._feedin_other_manual
    assert calls == [-500, -600, 0, -700]

    hass.states.async_set(
        SETPOINT, "-500", context=None if contextless else issued[-500]
    )
    coordinator._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
    await coordinator._feedin_task
    assert calls == [-500, -600, 0, -700, 0]
    assert not coordinator.feedin_manual()


async def test_operator_takes_over_while_old_export_is_unconfirmed(hass):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    entered, resume = asyncio.Event(), asyncio.Event()

    async def set_value(call):
        value = float(call.data["value"])
        calls.append(value)
        entered.set()
        await resume.wait()

    hass.services.async_register("input_number", "set_value", set_value)
    with patch.object(dt_util, "now", return_value=MORNING):
        config = coordinator.build_system_config()
        await coordinator._apply_feedin(_result(500), config, 55, MORNING)
        await asyncio.wait_for(entered.wait(), timeout=5)
        try:
            await coordinator._feedin_force_zero("test SOC stop")
            hass.states.async_set(SETPOINT, "-700", context=Context(user_id="operator"))
            coordinator._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
        finally:
            resume.set()
        await coordinator._feedin_task
        assert coordinator.feedin_manual()
        assert coordinator.feedin_stop_diagnostic()["open_exports"]
        assert calls == [-500]


async def test_stop_during_durable_booking_keeps_existing_zero(hass):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    entered, resume = asyncio.Event(), asyncio.Event()
    book = coordinator._feedin_booking_store.async_book_feedin

    async def delayed_booking(context_id, payload):
        durable = await book(context_id, payload)
        assert durable
        entered.set()
        await resume.wait()
        return durable

    with (
        patch.object(
            coordinator._feedin_booking_store, "async_book_feedin", delayed_booking
        ),
        patch.object(dt_util, "now", return_value=MORNING),
    ):
        config = coordinator.build_system_config()
        await coordinator._apply_feedin(_result(500), config, 55, MORNING)
        await asyncio.wait_for(entered.wait(), timeout=5)
        try:
            booked_task = coordinator._feedin_task
            await coordinator._apply_feedin(_result(500), config, 55, MORNING)
            assert coordinator._feedin_task is booked_task
            await coordinator._feedin_force_zero("brief stop before dispatch")
            assert not calls
        finally:
            resume.set()
        await coordinator._feedin_task
        assert not calls
        assert coordinator.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize("late", [False, True])
async def test_contextless_same_export_leaves_order_unconfirmed(hass, late):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, coordinator, _result(500))
    await _executor_pass(hass, coordinator, _result(500), soc=25)

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if late and value:
            return
        hass.states.async_set(
            SETPOINT, str(value), context=None if value else call.context
        )

    hass.services.async_register("input_number", "set_value", set_value)
    await _executor_pass(hass, coordinator, _result(500))
    if late:
        assert calls == [(SETPOINT, -500), (SETPOINT, 0), (SETPOINT, -500)]
        assert len(coordinator._feedin_open_exports) == 1
        hass.states.async_set(SETPOINT, "-500")
        coordinator._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
        await coordinator._feedin_task
    assert calls == [(SETPOINT, -500), (SETPOINT, 0), (SETPOINT, -500), (SETPOINT, 0)]
    diagnostic = coordinator.feedin_stop_diagnostic()
    assert diagnostic["stop"]["reason"] == (
        "obsolete export setpoint reported" if late else "obsolete export order unclear"
    )
    assert diagnostic["open_exports"]


@pytest.mark.parametrize("old_manual", [False, True])
async def test_rewired_old_helper_can_stop_while_replacement_has_own_stop(
    hass, old_manual
):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    replacement = "input_number.replacement"
    hass.states.async_set(replacement, "0")
    old_export = None
    entered, resume = asyncio.Event(), asyncio.Event()

    async def set_value(call):
        nonlocal old_export
        entity_id = call.data["entity_id"]
        value = float(call.data["value"])
        calls.append((entity_id, value))
        if entity_id == SETPOINT and value == -500:
            old_export = call.context
        if entity_id == replacement and value == 0:
            entered.set()
            await resume.wait()
        hass.states.async_set(entity_id, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    await _executor_pass(hass, coordinator, _result(500))
    await _executor_pass(hass, coordinator, _result(500), soc=25)
    coordinator.raw_config[CONF_FEEDIN_SETPOINT_ENTITY] = replacement
    await _executor_pass(hass, coordinator, _result(700))
    with patch.object(dt_util, "now", return_value=MORNING):
        await coordinator._feedin_force_zero("replacement protection")
        await asyncio.wait_for(entered.wait(), timeout=5)
        try:
            hass.states.async_set(SETPOINT, "-500", context=old_export)
            coordinator._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
            assert len(coordinator.feedin_stop_diagnostic()["stops"]) == 2
            if old_manual:
                hass.states.async_set(
                    SETPOINT, "-550", context=Context(user_id="operator")
                )
                coordinator._observe_feedin_feedback(
                    SETPOINT, hass.states.get(SETPOINT)
                )
        finally:
            resume.set()
        await coordinator._feedin_task
    assert calls[:4] == [
        (SETPOINT, -500),
        (SETPOINT, 0),
        (replacement, -700),
        (replacement, 0),
    ]
    assert calls[4:] == ([] if old_manual else [(SETPOINT, 0)])


async def test_coordinated_feedin_does_not_issue_setpoint_for_pv_serving_psu(hass):
    from datetime import UTC, datetime, timedelta

    from custom_components.battery_manager.core.model import (
        ConverterParams,
        FeedInParams,
        HourSlot,
        PlanInputs,
        SupportParams,
        SystemConfig,
    )
    from custom_components.battery_manager.core.optimize import plan

    calls: list[tuple[str, float]] = []
    coordinator, _ = await _setup_feedin(hass, calls)
    start = datetime(2026, 11, 18, 7, tzinfo=UTC)
    config = SystemConfig(
        inverter=ConverterParams(1000, 1, 0),
        support=SupportParams(
            configured=True,
            coordinated=True,
            dc24_forced_on=True,
            dc48_available=False,
        ),
        feedin=FeedInParams(enabled=True, max_w=400),
    )
    slots = tuple(
        HourSlot(i, start + timedelta(hours=i), 1, 7 + i, pv, 100, 400)
        for i, pv in enumerate((500, 3500, 3500, 3500))
    )
    result = plan(config, PlanInputs(start, 55, slots))

    await _executor_pass(hass, coordinator, result, moment=start)

    assert result.trajectory.flows[0].feedin_wh == 0
    assert calls == []


@pytest.mark.parametrize("boundary", ["slot", "market"])
@pytest.mark.parametrize("pause_at", ["lock", "booking", "service"])
async def test_feedin_expiry_revokes_actuation(freezer, hass, boundary, pause_at):
    from custom_components.battery_manager.core.model import (
        HourSlot,
        MarketPrice,
        PlanInputs,
    )

    freezer.move_to(MORNING)
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    config = coordinator.build_system_config()
    now = dt_util.now()
    expiry = now + timedelta(seconds=1)
    market = (MarketPrice(now, expiry, 60),) if boundary == "market" else ()
    duration = 1 / 3600 if boundary == "slot" else 1
    inputs = PlanInputs(
        now,
        55,
        (HourSlot(0, now, duration, now.hour, 0, 100, 60),),
        market_prices=market,
    )
    result = _result(500)
    result.feedin_current_day_proven = False
    entered, resume = asyncio.Event(), asyncio.Event()
    persist = coordinator._feedin_booking_store._async_write_data
    booking_count = 0

    async def delayed_booking(data):
        nonlocal booking_count
        if data.get("data", {}).get("feedin_stop", {}).get("open_exports"):
            booking_count += 1
            if pause_at == "booking":
                entered.set()
                await resume.wait()
        await persist(data)

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if pause_at == "service" and value < 0:
            entered.set()
            await resume.wait()
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    # Legacy test fallback shares the supply lock until the fix introduces its
    # own export lock. The test pauses the actual actuation lock in both cases.
    lock = getattr(coordinator, "_feedin_lock", coordinator._switch_lock)
    if pause_at == "lock":
        await lock.acquire()
    try:
        with patch.object(
            coordinator._feedin_booking_store, "_async_write_data", delayed_booking
        ):
            await coordinator._apply_feedin(
                result, config, 55, now, inputs=inputs, trim=True
            )
            task = coordinator._feedin_task
            assert task is not None
            try:
                if pause_at != "lock":
                    await asyncio.wait_for(entered.wait(), timeout=5)
                freezer.tick(timedelta(seconds=1))
            finally:
                resume.set()
                if pause_at == "lock":
                    lock.release()
            await task
    finally:
        if pause_at == "lock" and lock.locked():
            lock.release()
    assert booking_count == (0 if pause_at == "lock" else 1)
    assert calls == ([(SETPOINT, -500), (SETPOINT, 0)] if pause_at == "service" else [])
    assert not coordinator._feedin_open_exports
    assert coordinator.feedin_stop_diagnostic()["stop"] is None
    assert coordinator._feedin_read_power_w() == 0


@pytest.mark.parametrize("unit", [None, "W", "kW"])
async def test_feedin_writes_and_reads_matching_unit(hass, unit):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    attrs = {"unit_of_measurement": unit} if unit else {}
    hass.states.async_set(SETPOINT, "0", attrs)

    async def set_value(call):
        value = call.data["value"]
        calls.append(value)
        hass.states.async_set(SETPOINT, str(value), attrs, context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    await _executor_pass(hass, coordinator, _result(500))
    assert calls == [-0.5 if unit == "kW" else -500]
    assert coordinator._feedin_read_power_w() == 500
    assert not coordinator._feedin_open_exports


@pytest.mark.parametrize("new_unit", ["kW", "V"])
async def test_feedin_rechecks_unit_after_booking(hass, new_unit):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    attrs = {"unit_of_measurement": "W"}
    hass.states.async_set(SETPOINT, "0", attrs)

    async def set_value(call):
        value = call.data["value"]
        calls.append(value)
        hass.states.async_set(SETPOINT, str(value), attrs, context=call.context)

    book = coordinator._feedin_booking_store.async_book_feedin

    async def change_unit(*args):
        durable = await book(*args)
        attrs["unit_of_measurement"] = new_unit
        hass.states.async_set(SETPOINT, "0", attrs)
        return durable

    hass.services.async_register("input_number", "set_value", set_value)
    with patch.object(
        coordinator._feedin_booking_store, "async_book_feedin", change_unit
    ):
        await _executor_pass(hass, coordinator, _result(500))
    assert calls == ([-0.5] if new_unit == "kW" else [])
    assert coordinator._feedin_read_power_w() == (500 if new_unit == "kW" else None)
    assert not coordinator._feedin_open_exports


async def test_feedin_zeroes_old_write_when_units_change_during_service(hass):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    attrs = {"unit_of_measurement": "W"}
    hass.states.async_set(SETPOINT, "0", attrs)

    async def set_value(call):
        value = call.data["value"]
        calls.append(value)
        attrs["unit_of_measurement"] = "kW"
        hass.states.async_set(SETPOINT, str(value), attrs, context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    await _executor_pass(hass, coordinator, _result(500))
    assert calls == [-500, 0]
    assert coordinator._feedin_read_power_w() == 0
    assert not coordinator._feedin_open_exports
    assert coordinator.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize("pause_at", ["lock", "booking", "service"])
async def test_cancelled_feedin_cannot_dispatch_booked_export_or_bypass_zero(
    hass, pause_at
):
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    entered, resume = asyncio.Event(), asyncio.Event()
    persist = coordinator._feedin_booking_store._async_write_data
    old_context = None

    async def write(data):
        if pause_at == "booking" and data.get("data", {}).get("feedin_stop", {}).get(
            "open_exports"
        ):
            entered.set()
            await resume.wait()
        await persist(data)

    async def set_value(call):
        nonlocal old_context
        value = call.data["value"]
        calls.append(value)
        if pause_at == "service" and value < 0:
            old_context = call.context
            entered.set()
            await resume.wait()
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    lock = coordinator._feedin_lock
    if pause_at == "lock":
        await lock.acquire()

    with patch.object(coordinator._feedin_booking_store, "_async_write_data", write):
        task = asyncio.create_task(coordinator._execute_feedin(500, "plan slot"))
        try:
            if pause_at == "lock":
                await asyncio.sleep(0)
            else:
                await asyncio.wait_for(entered.wait(), 5)
            task.cancel()
            await asyncio.sleep(0)
            if pause_at == "booking":
                assert not task.done()
                task.cancel()
                await asyncio.sleep(0)
                assert not task.done()
                assert coordinator._feedin_booking_store._booking_lock.locked()
        finally:
            resume.set()
            if pause_at == "lock":
                lock.release()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert not lock.locked()
    assert not coordinator._feedin_booking_store._booking_lock.locked()
    assert not coordinator._feedin_write_pending
    assert coordinator._feedin_booked_context is None
    if pause_at == "service":
        assert coordinator.feedin_stop_diagnostic()["stop"] is not None
        assert old_context is not None
        # The external writer can still publish after the caller cancelled.
        hass.states.async_set(SETPOINT, "-500", context=old_context)
        await coordinator._execute_feedin(400, "obsolete queued start")
        assert calls == [-500, 0]
        await coordinator._execute_feedin(400, "fresh plan")
        assert calls == [-500, 0, -400]
    else:
        await coordinator.async_flush_persistent_state()
        saved = await coordinator._store.async_load()
        assert not saved["feedin_stop"]["open_exports"]
        assert not calls
    assert not coordinator._feedin_open_exports
    assert coordinator.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize(
    ("confirmed_first", "source_unit", "target_unit", "raw"),
    [(False, "W", "kW", -500), (True, "W", "kW", -500), (True, "kW", "W", -0.5)],
)
async def test_feedin_rejects_delayed_unit_change_after_export_service(
    hass, confirmed_first, source_unit, target_unit, raw
):
    from homeassistant.helpers.event import async_track_state_change_event

    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    attrs = {"unit_of_measurement": source_unit}
    hass.states.async_set(SETPOINT, "0", attrs)
    original_context = None

    async def set_value(call):
        nonlocal original_context
        value = call.data["value"]
        calls.append(value)
        if value < 0:
            original_context = call.context
        if value == 0 or confirmed_first:
            hass.states.async_set(SETPOINT, str(value), attrs, context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)

    @callback
    def observe(event):
        coordinator._observe_feedin_feedback(
            SETPOINT, event.data["new_state"], event.data["old_state"]
        )

    unsubscribe = async_track_state_change_event(hass, SETPOINT, observe)
    try:
        with patch.object(dt_util, "now", return_value=MORNING):
            await _executor_pass(hass, coordinator, _result(500))
            assert calls == [raw]
            assert original_context is not None
            assert bool(coordinator._feedin_open_exports) is not confirmed_first
            attrs["unit_of_measurement"] = target_unit
            hass.states.async_set(
                SETPOINT,
                str(raw),
                attrs,
                context=Context(user_id="configuration-editor")
                if confirmed_first
                else original_context,
            )
            await hass.async_block_till_done(wait_background_tasks=True)
            coordinator._update_feedin_mode(MORNING + timedelta(minutes=5))
        assert not coordinator.feedin_manual()
        assert calls == [raw, 0]
        assert coordinator._feedin_read_power_w() == 0
        assert not coordinator._feedin_open_exports
        assert coordinator.feedin_stop_diagnostic()["stop"] is None
    finally:
        unsubscribe()


@pytest.mark.freeze_time(real_asyncio=True)
async def test_feedin_plan_timer_protects_active_export_while_refresh_waits(
    hass, freezer
):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    freezer.move_to(MORNING)
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    now = dt_util.now()
    inputs = PlanInputs(now, 55, (HourSlot(0, now, 1 / 3600, now.hour, 0, 100, 60),))
    result = _result(500)
    result.feedin_current_day_proven = False
    await coordinator._apply_feedin(
        result, coordinator.build_system_config(), 55, now, inputs=inputs
    )
    await coordinator._feedin_task
    assert calls == [(SETPOINT, -500)]
    assert not coordinator._feedin_open_exports
    entered, resume, zero_sent = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def refresh():
        entered.set()
        await resume.wait()

    async def set_zero(call):
        value = call.data["value"]
        calls.append((SETPOINT, value))
        hass.states.async_set(SETPOINT, str(value), context=call.context)
        zero_sent.set()

    hass.services.async_register("input_number", "set_value", set_zero)
    earlier = now + timedelta(milliseconds=500)
    expiry = now + timedelta(seconds=1)
    coordinator._arm_exact_plan_boundary(earlier)
    with patch.object(coordinator, "async_refresh", refresh):
        try:
            freezer.move_to(earlier)
            async_fire_time_changed(hass, earlier)
            await asyncio.wait_for(entered.wait(), 5)
            assert calls == [(SETPOINT, -500)]
            assert coordinator._plan_boundary_at == expiry
            freezer.move_to(expiry)
            async_fire_time_changed(hass, expiry)
            await asyncio.wait_for(zero_sent.wait(), 5)
            await coordinator._feedin_task
            assert not resume.is_set()
            assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
            assert coordinator._feedin_read_power_w() == 0
            assert not coordinator._feedin_open_exports
            assert coordinator.feedin_stop_diagnostic()["stop"] is None
        finally:
            resume.set()


async def test_feedin_journal_recovers_new_booking_until_the_runtime_checkpoints_it(
    hass,
):
    calls = []
    coordinator, entry = await _setup_feedin(hass, calls)
    await coordinator.async_flush_persistent_state()
    before = await coordinator._store.async_load()

    async def delayed_setpoint(call):
        calls.append(call.data["value"])

    hass.services.async_register("input_number", "set_value", delayed_setpoint)
    await _executor_pass(hass, coordinator, _result(500))
    assert calls == [-500]
    assert coordinator._feedin_open_exports
    journal = await coordinator._feedin_booking_store.async_load()
    assert journal["feedin_booking_generation"] > before["feedin_booking_generation"]
    restored = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    await restored._restore_feedin_state(before)
    assert restored.feedin_stop_diagnostic()["stop"]["needs_zero_report"]
    assert restored._feedin_open_exports == coordinator._feedin_open_exports

    _register_setpoint_service(hass, calls)
    request = next(iter(coordinator._feedin_open_exports.values()))
    hass.states.async_set(SETPOINT, "-500", context=Context(id=request.context_id))
    coordinator._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
    await coordinator._feedin_force_zero("test checkpoint")
    await coordinator._feedin_task
    await coordinator.async_flush_persistent_state()
    checkpoint = await coordinator._store.async_load()
    assert (
        checkpoint["feedin_booking_generation"] == journal["feedin_booking_generation"]
    )
    settled = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    await settled._restore_feedin_state(checkpoint)
    assert not settled._feedin_open_exports
    assert settled.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.freeze_time(real_asyncio=True)
async def test_active_export_stops_when_new_booking_loses_soc_and_runtime_permission(
    hass, freezer
):
    """Stop the confirmed predecessor without dispatching the booked successor."""
    from unittest.mock import AsyncMock

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, c, _result(500))
    assert calls == [(SETPOINT, -500)]
    assert not c._feedin_open_exports
    entered, resume = asyncio.Event(), asyncio.Event()
    real_write = c._feedin_booking_store._async_write_data

    async def hold_booking(data):
        await real_write(data)
        entered.set()
        await resume.wait()

    async def apply(watts, soc):
        now = dt_util.now()
        c._feedin_plan_trace.clear()
        await c._apply_feedin(_result(watts), c.build_system_config(), soc, now)

    with (
        patch.object(c._feedin_booking_store, "_async_write_data", hold_booking),
        patch.object(c, "async_request_refresh", AsyncMock()),
    ):
        await apply(670, 55)
        task = c._feedin_task
        try:
            await asyncio.wait_for(entered.wait(), 5)
            await apply(670, 25)
            c._check_live_feedin_stop(None)
            await c.async_set_feedin_enabled(False)
            assert c.feedin_stop_diagnostic()["stop"]["reason"].startswith("SOC 25")
            assert c._feedin_read_power_w() == 500
            assert calls == [(SETPOINT, -500)]
        finally:
            resume.set()
        await task
        assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
        assert not c._feedin_open_exports
        assert c.feedin_stop_diagnostic()["stop"] is None

        # The SOC stop has recovered, but runtime OFF is still authoritative.
        await apply(670, 55)
        assert calls == [(SETPOINT, -500), (SETPOINT, 0)]

        await c.async_set_feedin_enabled(True)
        await apply(670, 55)
        await c._feedin_task
        assert calls == [(SETPOINT, -500), (SETPOINT, 0), (SETPOINT, -670)]


@pytest.mark.parametrize("failure", ["unavailable", "timeout", "contradiction"])
async def test_pending_export_stop_identifies_reason_until_real_zero(hass, failure):
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, c, _result(500))
    expired = True

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if expired:
            if failure == "timeout":
                raise TimeoutError("simulated helper timeout")
            assert failure == "contradiction"
            hass.states.async_set(SETPOINT, "-200", context=call.context)
        else:
            hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    if failure == "unavailable":
        hass.states.async_set(SETPOINT, "unavailable")

    with patch.object(dt_util, "now", return_value=MORNING):
        await c._feedin_force_zero("test SOC protection")
        await c._feedin_task
        stop = c.feedin_stop_diagnostic()["stop"]
        assert stop["reason"] == "test SOC protection"
        assert stop["entity_id"] == SETPOINT
        assert not c.feedin_manual()
        expected = [(SETPOINT, -500)]
        if failure != "unavailable":
            expected.append((SETPOINT, 0))
            assert stop["needs_zero_report"]
        assert calls == expected

        expired = False
        if failure == "unavailable":
            hass.states.async_set(SETPOINT, "-500")
        await c._execute_feedin(670, "queued export before zero")
        assert c.feedin_stop_diagnostic()["stop"] is None
        assert c._feedin_read_power_w() == 0
        assert calls == [*expected, (SETPOINT, 0)]

        await c._feedin_force_zero("same protection at confirmed zero")
        assert calls == [*expected, (SETPOINT, 0)]


@pytest.mark.freeze_time(real_asyncio=True)
async def test_unavailable_old_helper_retains_zero_obligation_through_reload_with_replacement(
    hass, freezer
):
    freezer.move_to(MORNING)
    calls = []
    c, entry = await _setup_feedin(hass, calls)
    replacement = "input_number.replacement_after_reload"
    issued = {}

    async def set_value(call):
        entity = call.data["entity_id"]
        value = float(call.data["value"])
        calls.append((entity, value))
        issued.setdefault(value, []).append(call.context)
        # Simulate the positive write returning without its report.
        if value == 0:
            hass.states.async_set(entity, "0", context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    await _executor_pass(hass, c, _result(500))
    hass.states.async_set(SETPOINT, "unavailable")
    await c.async_set_feedin_enabled(False)
    await c._feedin_task
    assert c.feedin_stop_diagnostic()["stop"]["entity_id"] == SETPOINT
    assert c._feedin_open_exports
    assert calls == [(SETPOINT, -500)]
    await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_FEEDIN_SETPOINT_ENTITY: replacement}
    )
    hass.states.async_set(replacement, "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    c = entry.runtime_data
    assert c.feedin_stop_diagnostic()["stop"]["entity_id"] == SETPOINT
    assert calls == [(SETPOINT, -500)]

    # An isolated zero echo from either helper cannot resolve the real order.
    hass.states.async_set(SETPOINT, "0")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c._feedin_open_exports
    assert c.feedin_stop_diagnostic()["stop"]["entity_id"] == SETPOINT
    assert calls == [(SETPOINT, -500), (SETPOINT, 0)]

    hass.states.async_set(SETPOINT, "-500", context=issued[-500][0])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c.feedin_stop_diagnostic()["stop"] is None
    assert not c._feedin_open_exports
    assert calls == [(SETPOINT, -500), (SETPOINT, 0), (SETPOINT, 0)]
    await c._feedin_force_zero("unchanged stable null")
    assert calls == [(SETPOINT, -500), (SETPOINT, 0), (SETPOINT, 0)]


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("change", ["unwired", "rewired", "operator", "soc-floor"])
async def test_queued_export_rechecks_owner_and_permission_after_lock(
    hass, freezer, change
):
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    config = c.build_system_config()
    inputs = PlanInputs(
        MORNING, 55, (HourSlot(0, MORNING, 1, MORNING.hour, 0, 100, 60),)
    )
    result = _result(500)
    result.feedin_current_day_proven = False
    booking_generation = c._feedin_booking_generation
    replacement = "input_number.replacement_in_queue"
    hass.states.async_set(replacement, "0")

    async with c._feedin_lock:
        await c._apply_feedin(result, config, 55, MORNING, inputs=inputs)
        task = c._feedin_task
        assert task is not None and not task.done()
        if change == "operator":
            hass.states.async_set(SETPOINT, "-700", context=Context(user_id="operator"))
            c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
            assert c.feedin_manual()
        elif change == "soc-floor":
            hass.states.async_set(BASE_DATA[CONF_SOC_ENTITY], "25")
            assert c._get_soc(dt_util.now()) == 25
        else:
            c.raw_config[CONF_FEEDIN_SETPOINT_ENTITY] = (
                replacement if change == "rewired" else None
            )
        assert calls == []

    await task
    assert calls == []
    assert c._feedin_booking_generation == booking_generation
    assert not c._feedin_open_exports
    assert c.feedin_stop_diagnostic()["stop"] is None
    assert float(hass.states.get(SETPOINT).state) == (
        -700 if change == "operator" else 0
    )
    assert hass.states.is_state(replacement, "0")


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "change", ["rewired", "operator", "SOC floor", "PV revoked", "PV restricted"]
)
async def test_running_export_rechecks_permission_after_service(hass, freezer, change):
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    config = c.build_system_config()
    today = MORNING.date()
    tomorrow = today + timedelta(days=1)
    inputs = PlanInputs(
        MORNING,
        55,
        (HourSlot(0, MORNING, 1, MORNING.hour, 0, 100, 60),),
        pv_daily_credit=((today, 8), (tomorrow, 8)),
    )
    result = _result(500, {today.isoformat(): 90_000})
    result.feedin_current_day_proven = change == "PV restricted"
    expected_w = 650 if change == "PV restricted" else 500
    if change == "PV restricted":
        hass.states.async_set(BATT_POWER, "650")
    replacement = "input_number.replacement_after_dispatch"
    hass.states.async_set(replacement, "0")
    entered, resume = asyncio.Event(), asyncio.Event()
    stop_reasons = []

    async def set_value(call):
        entity = call.data["entity_id"]
        value = float(call.data["value"])
        calls.append((entity, value))
        if value == -expected_w:
            entered.set()
            await resume.wait()
            if change == "operator":
                return  # The device keeps the more recent operator value.
        if value == 0:
            stop_reasons.append(c.feedin_stop_diagnostic()["stop"]["reason"])
        hass.states.async_set(entity, str(value), context=call.context)

    assert c.pv_plan_evidence_valid(config, inputs)
    hass.services.async_register("input_number", "set_value", set_value)
    await c._apply_feedin(result, config, 55, MORNING, inputs=inputs)
    task = c._feedin_task
    try:
        await asyncio.wait_for(entered.wait(), 5)
        if change == "rewired":
            c.raw_config[CONF_FEEDIN_SETPOINT_ENTITY] = replacement
        elif change == "operator":
            hass.states.async_set(SETPOINT, "-700", context=Context(user_id="operator"))
            c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
        elif change == "SOC floor":
            hass.states.async_set(BASE_DATA[CONF_SOC_ENTITY], "25")
            assert c._get_soc(dt_util.now()) == 25
        else:
            freezer.tick(timedelta(seconds=1))
            hass.states.async_set(
                "sensor.pv_tomorrow", "0", {"unit_of_measurement": "kWh"}
            )
            assert not c.pv_plan_evidence_valid(config, inputs)
            # Today's captured basis still permits the separately proven cap.
            assert c.pv_plan_evidence_valid(config, inputs, today_only=True)
        assert calls == [(SETPOINT, -expected_w)]
    finally:
        resume.set()
    await task

    assert hass.states.is_state(replacement, "0")
    assert c.feedin_stop_diagnostic()["stop"] is None
    if change == "operator":
        assert c.feedin_manual()
        assert c._feedin_entity_export_open(SETPOINT)
        assert hass.states.is_state(SETPOINT, "-700")
        assert calls == [(SETPOINT, -500)]
    elif change == "PV restricted":
        assert calls == [(SETPOINT, -650), (SETPOINT, -500)]
        assert c._feedin_read_power_w() == 500
        assert not c._feedin_open_exports
        assert not stop_reasons
    else:
        assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
        assert float(hass.states.get(SETPOINT).state) == 0
        assert not c._feedin_open_exports
        assert stop_reasons == [
            {
                "rewired": "setpoint no longer wired",
                "SOC floor": "SOC 25.0 % at/below the 30 % feed-in floor",
                "PV revoked": "PV forecast evidence lost during feed-in write",
            }[change]
        ]


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "outcome", ["confirmed", "unconfirmed", "expired before send", "expired in service"]
)
async def test_feed_in_reduction_transfers_authority_only_on_timely_confirmation(
    hass, freezer, outcome
):
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    config = c.build_system_config()
    entered, resume = asyncio.Event(), asyncio.Event()
    old_expiry = MORNING + timedelta(seconds=10)
    new_expiry = MORNING + timedelta(hours=1)
    original = PlanInputs(
        MORNING, 55, (HourSlot(0, MORNING, 10 / 3600, MORNING.hour, 0, 100, 60),)
    )
    smaller = PlanInputs(
        MORNING, 55, (HourSlot(0, MORNING, 1, MORNING.hour, 0, 100, 60),)
    )
    prior = _result(600)
    prior.feedin_current_day_proven = False
    reduction = _result(350)
    reduction.feedin_current_day_proven = False
    contexts = []
    stop_reasons = []

    async def set_value(call):
        value = float(call.data["value"])
        calls.append((SETPOINT, value))
        if value == -350:
            contexts.append(call.context)
            entered.set()
            await resume.wait()
            if outcome == "unconfirmed":
                return
        if value == 0:
            stop_reasons.append(c.feedin_stop_diagnostic()["stop"]["reason"])
        hass.states.async_set(SETPOINT, str(value), context=call.context)

    hass.services.async_register("input_number", "set_value", set_value)
    await c._apply_feedin(prior, config, 55, MORNING, inputs=original)
    await c._feedin_task
    assert c._feedin_permission[1] is original
    assert calls == [(SETPOINT, -600)]

    if outcome == "expired before send":
        async with c._feedin_lock:
            await c._apply_feedin(
                reduction, config, 55, MORNING, inputs=smaller, trim=False
            )
            freezer.move_to(old_expiry)
            assert calls == [(SETPOINT, -600)]
        await c._feedin_task
        assert calls == [(SETPOINT, -600), (SETPOINT, 0)]
        assert stop_reasons == ["previous export permission expired"]
    else:
        await c._apply_feedin(
            reduction, config, 55, MORNING, inputs=smaller, trim=False
        )
        task = c._feedin_task
        try:
            await asyncio.wait_for(entered.wait(), 5)
            assert c._feedin_permission[1] is original
            assert calls == [(SETPOINT, -600), (SETPOINT, -350)]
            if outcome == "expired in service":
                freezer.move_to(old_expiry)
        finally:
            resume.set()
        await task
        if outcome == "confirmed":
            assert c._feedin_permission[1] is smaller
            assert c._plan_boundary_at == new_expiry
            assert calls == [(SETPOINT, -600), (SETPOINT, -350)]
            assert c._feedin_read_power_w() == 350
            assert not stop_reasons
        else:
            assert calls == [(SETPOINT, -600), (SETPOINT, -350), (SETPOINT, 0)]
            assert stop_reasons == ["export reduction not confirmed in time"]
            if outcome == "unconfirmed":
                assert c._feedin_entity_export_open(SETPOINT)
                assert c._feedin_permission[1] is original
                hass.states.async_set(SETPOINT, "-350", context=contexts[0])
                c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
                await c._feedin_task
                assert calls == [
                    (SETPOINT, -600),
                    (SETPOINT, -350),
                    (SETPOINT, 0),
                    (SETPOINT, 0),
                ]
            assert c._feedin_read_power_w() == 0

    assert not c._feedin_open_exports
    assert c.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize("protection", [False, True])
async def test_late_contextless_confirmation_requires_unambiguous_export_order(
    hass, protection
):
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    config = c.build_system_config()
    zero_contexts = []

    async def delayed_setpoint(call):
        value = float(call.data["value"])
        calls.append(value)
        if value == 0:
            zero_contexts.append(call.context)

    hass.services.async_register("input_number", "set_value", delayed_setpoint)

    def publish(raw, context=None):
        hass.states.async_set(SETPOINT, raw, context=context, force_update=True)
        c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))

    with patch.object(dt_util, "now", return_value=MORNING):
        await c._apply_feedin(_result(500), config, 55, MORNING)
        await c._feedin_task
        original = next(iter(c._feedin_open_exports))
        assert calls == [-500]

        publish("unavailable")
        assert original in c._feedin_open_exports
        publish("0")
        assert original in c._feedin_open_exports

        if protection:
            await c._apply_feedin(_result(0), config, 55, MORNING)
            await c._feedin_task
            assert calls == [-500, 0]
            assert c.feedin_stop_diagnostic()["stop"]["reason"] == "plan slot"
            # Even the actual first zero acknowledgement cannot settle the
            # older positive command while its order is still unresolved.
            publish("0", zero_contexts[0])
            assert c.feedin_stop_diagnostic()["stop"]["needs_zero_report"]
            assert original in c._feedin_open_exports
            await c._feedin_task
            assert calls == [-500, 0]

        publish("-500")
        assert original not in c._feedin_open_exports
        assert not c.feedin_manual()

        if protection:
            await c._feedin_task
            assert calls == [-500, 0, 0]
            assert c.feedin_stop_diagnostic()["stop"]["needs_zero_report"]
            publish("0", zero_contexts[-1])
            assert c.feedin_stop_diagnostic()["stop"] is None
            assert c._feedin_read_power_w() == 0
            assert calls == [-500, 0, 0]
        else:
            assert c._feedin_read_power_w() == 500
            assert c.feedin_stop_diagnostic()["stop"] is None
            assert calls == [-500]


async def test_contextless_feedback_recovers_acknowledged_export_after_restart(hass):
    calls = []
    c, entry = await _setup_feedin(hass, calls)
    await _executor_pass(hass, c, _result(500))
    assert calls == [(SETPOINT, -500)]
    assert not c._feedin_open_exports
    await c.async_flush_persistent_state()
    assert await hass.config_entries.async_unload(entry.entry_id)

    recovered = BatteryManagerCoordinator(hass, entry, defer_startup=True)
    await recovered._restore_feedin_state(await recovered._store.async_load())
    assert recovered._feedin_startup_recovery
    hass.states.async_set(SETPOINT, "unavailable")
    calls.clear()

    with patch.object(dt_util, "now", return_value=MORNING):
        await recovered._apply_feedin(
            _result(700), recovered.build_system_config(), 55, MORNING
        )
        assert calls == []
        assert recovered._feedin_startup_recovery
        hass.states.async_set(SETPOINT, "-500")
        recovered._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
        assert not recovered._feedin_startup_recovery
        assert (
            recovered.feedin_stop_diagnostic()["stop"]["reason"]
            == "restore acknowledged export from prior run"
        )
        await recovered._feedin_task
    assert calls == [(SETPOINT, 0)]
    assert not recovered.feedin_manual()
    assert recovered.feedin_stop_diagnostic()["stop"] is None


async def test_export_executor_does_not_book_for_released_shared_helper(hass):
    from types import MappingProxyType

    from homeassistant.config_entries import ConfigSubentry

    from custom_components.battery_manager.const import (
        CONF_LOAD_CONTROL_SWITCH,
        CONF_LOAD_POWER_W,
        SUBENTRY_TYPE_LOAD,
    )

    calls = []
    c, entry = await _setup_feedin(hass, calls)
    shared = ConfigSubentry(
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Legacy shared actuator",
        unique_id=None,
        data=MappingProxyType(
            {CONF_LOAD_CONTROL_SWITCH: SETPOINT, CONF_LOAD_POWER_W: 100}
        ),
    )
    hass.config_entries.async_add_subentry(entry, shared)
    c.set_load_enabled(shared.subentry_id, False)
    assert SETPOINT in c.released_load_actors()
    before = c._feedin_booking_generation

    await _executor_pass(hass, c, _result(500))
    assert calls == []
    assert c._feedin_booking_generation == before
    assert not c._feedin_open_exports
    assert c._feedin_read_power_w() == 0


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("invalid", ["expired slot", "lost PV"])
async def test_invalid_export_proposal_stops_active_setpoint_before_booking(
    hass, freezer, invalid
):
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    await _executor_pass(hass, c, _result(500))
    before = c._feedin_booking_generation

    duration = 1 / 3600 if invalid == "expired slot" else 1
    inputs = PlanInputs(
        MORNING,
        55,
        (HourSlot(0, MORNING, duration, MORNING.hour, 0, 100, 60),),
        pv_daily_credit=((MORNING.date(), 8),),
    )
    result = _result(700)
    result.feedin_current_day_proven = False
    freezer.tick(timedelta(seconds=1))
    if invalid == "lost PV":
        hass.states.async_set("sensor.pv_today", "0")

    await c._apply_feedin(
        result, c.build_system_config(), 55, dt_util.now(), inputs=inputs
    )
    await c._feedin_task
    assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
    assert c._feedin_booking_generation == before
    assert not c._feedin_open_exports
    assert c.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.freeze_time(real_asyncio=True)
async def test_existing_export_reduces_to_independent_plan_when_future_evidence_is_lost(
    hass, freezer
):
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    config = c.build_system_config()
    today = MORNING.date()
    tomorrow = today + timedelta(days=1)
    inputs = PlanInputs(
        MORNING,
        55,
        (HourSlot(0, MORNING, 1, MORNING.hour, 0, 100, 60),),
        pv_daily_credit=((today, 8), (tomorrow, 8)),
    )
    prior = _result(650)
    prior.feedin_current_day_proven = False
    await c._apply_feedin(prior, config, 55, MORNING, inputs=inputs)
    await c._feedin_task
    assert calls == [(SETPOINT, -650)]

    freezer.tick(timedelta(seconds=1))
    hass.states.async_set("sensor.pv_tomorrow", "0", {"unit_of_measurement": "kWh"})
    assert c.pv_plan_evidence_valid(config, inputs, today_only=True)
    assert not c.pv_plan_evidence_valid(config, inputs)
    reduction = _result(500)
    reduction.feedin_current_day_proven = True
    await c._apply_feedin(
        reduction, config, 55, dt_util.now(), inputs=inputs, trim=False
    )
    await c._feedin_task

    assert calls == [(SETPOINT, -650), (SETPOINT, -500)]
    assert c._feedin_permission == (config, inputs, 500)
    assert c._feedin_read_power_w() == 500
    assert not c._feedin_open_exports
    assert c.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize(
    ("unit", "raw", "watts"),
    [("W", "20", 20), ("kW", "1.001", 1001), ("W", "21", 20)],
)
async def test_positive_grid_baseline_protects_setpoint_from_feedin(
    hass, unit, raw, watts
):
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    c.raw_config[gs.BASELINE] = watts
    hass.states.async_set(
        SETPOINT,
        raw,
        {"unit_of_measurement": unit},
        context=Context(user_id="operator"),
    )
    with patch.object(dt_util, "now", return_value=MORNING):
        c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
        c._update_feedin_mode(MORNING)
        assert c.feedin_manual() is (raw == "21")
        assert c._feedin_read_power_w() == pytest.approx(
            -float(raw) * (1000 if unit == "kW" else 1)
        )
    next_day = MORNING + timedelta(days=1)
    with patch.object(dt_util, "now", return_value=next_day):
        c._update_feedin_mode(next_day)
        assert not c.feedin_manual()
        await _executor_pass(hass, c, _result(0), moment=next_day)
        await _executor_pass(hass, c, _result(500), moment=next_day)
        c.grid_charge.block_export = True
        c._check_live_feedin_stop(55)
        await _executor_pass(hass, c, _result(500), moment=next_day)
        c.grid_charge.block_export = False
        await c._execute_feedin(500, "already queued export")
        await c._execute_feedin(0, "already queued zero")
    assert calls == []
    assert hass.states.get(SETPOINT).state == raw
    assert c.feedin_stop_diagnostic()["stop"] is None


async def test_matching_grid_baseline_preserves_existing_manual_hold(hass):
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    c.raw_config[gs.BASELINE] = 20
    # Explicitly setting the baseline during a charge is a manual takeover.
    with patch.object(dt_util, "now", return_value=MORNING):
        c.grid_charge.control.helper = SETPOINT
        try:
            hass.states.async_set(SETPOINT, "20", context=Context(user_id="operator"))
            c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
            assert c.feedin_manual()
        finally:
            c.grid_charge.control.helper = None
        c._update_feedin_mode(MORNING)
        assert c.feedin_manual()
    await _executor_pass(hass, c, _result(500))
    assert calls == []
    assert c._feedin_read_power_w() == -20


_AC_SETPOINT_ATTRIBUTES = {
    "unit_of_measurement": "W",
    "min": -1500,
    "max": 1500,
    "step": 1,
}


async def _operator_changes_setpoint(hass, value):
    hass.states.async_set(
        SETPOINT,
        str(value),
        _AC_SETPOINT_ATTRIBUTES,
        context=Context(user_id="operator"),
    )
    await hass.async_block_till_done()


@pytest.mark.parametrize("permission", [gs.TAKEOVER, gs.ENABLE])
async def test_direct_setpoint_keeps_import_baseline_and_zero_releases_manual_export(
    hass, freezer, permission
):
    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(
        hass, calls, grid_options={permission: True, gs.LIMIT: 1000, gs.BASELINE: 30}
    )
    hass.states.async_set(SETPOINT, "0", _AC_SETPOINT_ATTRIBUTES)
    c._listeners_setup = True
    c._feedin_switch_on = False

    await _operator_changes_setpoint(hass, 20)
    assert c.grid_charge.setpoint.baseline_w == 20
    assert not c.feedin_manual()
    c._feedin_switch_on = True
    await _executor_pass(hass, c, _result(500))
    assert calls == []
    assert float(hass.states.get(SETPOINT).state) == 20

    await _operator_changes_setpoint(hass, -300)
    assert c.grid_charge.setpoint.baseline_w == 20
    assert c.feedin_manual()
    assert c._feedin_manual_plan_w() == 300
    await _executor_pass(hass, c, _result(0))
    assert calls == []

    c._feedin_switch_on = False
    await _operator_changes_setpoint(hass, 0)
    assert c.grid_charge.setpoint.baseline_w == 0
    assert not c.feedin_manual()
    c._update_feedin_mode(MORNING)
    assert not c.feedin_manual()
    freezer.move_to(MORNING.replace(hour=0, minute=0) + timedelta(days=1))
    await c.grid_charge.tick()
    assert calls == []
    assert float(hass.states.get(SETPOINT).state) == 0


async def test_direct_export_returns_to_baseline_at_midnight_with_feedin_disabled(
    hass, freezer
):
    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup(
        hass, calls, feedin_enabled=False, grid_options={gs.TAKEOVER: True}
    )
    await hass.config.async_set_time_zone("Europe/Berlin")
    hass.states.async_set(SETPOINT, "0", _AC_SETPOINT_ATTRIBUTES)
    await _operator_changes_setpoint(hass, 20)
    await _operator_changes_setpoint(hass, -300)

    assert c.feedin_manual()
    assert c.grid_charge.setpoint.baseline_w == 20
    assert calls == []
    # Berlin reaches midnight at 22:00 UTC in July.
    freezer.move_to(MORNING.replace(hour=21, minute=59))
    await c.grid_charge.tick()
    assert c.feedin_manual()
    assert calls == []

    freezer.move_to(MORNING.replace(hour=22, minute=0))
    await c.grid_charge.tick()
    await hass.async_block_till_done()
    assert calls == [(SETPOINT, 20)]
    assert not c.feedin_manual()
    assert float(hass.states.get(SETPOINT).state) == 20
    c._update_feedin_mode(dt_util.now())
    assert not c.feedin_manual()


async def test_feedin_rising_edge_ends_managed_manual_export_before_midnight(
    hass, freezer
):
    freezer.move_to(MORNING)
    calls = []
    c, _ = await _setup_feedin(hass, calls, grid_options={gs.TAKEOVER: True})
    hass.states.async_set(SETPOINT, "0", _AC_SETPOINT_ATTRIBUTES)
    c._listeners_setup = True
    c._feedin_switch_on = False
    await _operator_changes_setpoint(hass, -300)
    assert c.feedin_manual()
    assert calls == []

    await c.async_set_feedin_enabled(True)
    await c.grid_charge.tick()
    await hass.async_block_till_done()
    assert calls == [(SETPOINT, 0)]
    assert not c.feedin_manual()
    assert float(hass.states.get(SETPOINT).state) == 0


@pytest.mark.parametrize("direct", [False, True])
async def test_positive_grid_baseline_keeps_delayed_export_stop(hass, direct):
    calls = []
    c, _ = await _setup_feedin(
        hass,
        calls,
        grid_options={gs.BASELINE: 0 if direct else 20, gs.TAKEOVER: direct},
    )
    hass.states.async_set(SETPOINT, "0", _AC_SETPOINT_ATTRIBUTES)

    async def delayed_setpoint(call):
        calls.append((call.data["entity_id"], call.data["value"]))

    hass.services.async_register("input_number", "set_value", delayed_setpoint)
    await _executor_pass(hass, c, _result(500))
    assert calls == [(SETPOINT, -500)]
    request = next(iter(c._feedin_open_exports.values()))
    previous = hass.states.get(SETPOINT)
    hass.states.async_set(
        SETPOINT, "20", _AC_SETPOINT_ATTRIBUTES, context=Context(user_id="operator")
    )
    with patch.object(dt_util, "now", return_value=MORNING):
        c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT), previous)
        assert not c.feedin_manual()
        if not direct:
            c.grid_charge.block_export = True
            c._check_live_feedin_stop(55)
        assert c.grid_charge.setpoint.baseline_w == 20
        await c._feedin_task
        assert calls == [(SETPOINT, -500)]
        assert c._feedin_read_power_w() == -20
        assert c.feedin_stop_diagnostic()["stop"]["needs_zero_report"]

        _register_setpoint_service(hass, calls)
        hass.states.async_set(
            SETPOINT,
            "-500",
            _AC_SETPOINT_ATTRIBUTES,
            context=Context(id=request.context_id),
        )
        c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
        await c._feedin_task
    assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
    assert not c._feedin_open_exports
    assert c.feedin_stop_diagnostic()["stop"] is None


@pytest.mark.parametrize("assumed", [False, True])
async def test_positive_grid_baseline_blocks_export_after_durable_booking(
    hass, assumed
):
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    c.raw_config[gs.BASELINE] = 20
    original = c._feedin_booking_store.async_book_feedin

    async def set_baseline_during_booking(*args):
        durable = await original(*args)
        hass.states.async_set(
            SETPOINT,
            "20",
            {"assumed_state": assumed},
            context=Context(user_id="operator"),
        )
        c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
        return durable

    with patch.object(
        c._feedin_booking_store, "async_book_feedin", set_baseline_during_booking
    ):
        await _executor_pass(hass, c, _result(500))
    assert calls == []
    assert hass.states.get(SETPOINT).state == "20"
    assert c._feedin_read_power_w() == (None if assumed else -20)
    assert not c._feedin_open_exports


@pytest.mark.parametrize("old_report_remains", [True, False])
async def test_revoked_export_echo_stops_during_owned_import(hass, old_report_remains):
    calls = []
    c, _ = await _setup_feedin(hass, calls)
    c.raw_config[gs.BASELINE] = 20
    await _executor_pass(hass, c, _result(500))
    old = c._feedin_last_export
    assert old is not None
    await _executor_pass(hass, c, _result(0))
    assert old.context_id in c._feedin_revoked_exports
    assert c.feedin_stop_diagnostic()["stop"] is None
    assert calls == [(SETPOINT, -500), (SETPOINT, 0)]
    calls.clear()

    hass.states.async_set(SETPOINT, "600")
    c.grid_charge.control.helper = SETPOINT
    c.grid_charge.control.request_w = 600
    try:
        # A late report arrives after a newer import has taken the helper.
        async with c._feedin_lock:
            hass.states.async_set(
                SETPOINT, "-500", context=Context(parent_id=old.context_id)
            )
            c._observe_feedin_feedback(SETPOINT, hass.states.get(SETPOINT))
            assert c.feedin_stop_diagnostic()["stop"]["needs_zero_report"]
            if not old_report_remains:
                # The same wattage from an unrelated context proves no ownership.
                foreign = Context()
                hass.states.async_set(
                    SETPOINT, "-500", force_update=True, context=foreign
                )
                assert hass.states.get(SETPOINT).context.id == foreign.id
        await c._feedin_task
        assert c.grid_charge.control.owns_import
        if old_report_remains:
            assert calls == [(SETPOINT, 0)]
            assert c._feedin_read_power_w() == 0
            assert hass.states.get(SETPOINT).context.id in c._feedin_zero_history
            assert c.feedin_stop_diagnostic()["stop"] is None
        else:
            assert calls == []
            assert c._feedin_read_power_w() == 500
            assert c.feedin_stop_diagnostic()["stop"]["needs_zero_report"]
    finally:
        c.grid_charge.control.helper = None
