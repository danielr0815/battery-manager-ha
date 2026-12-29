"""Tests for the direct charging-path control of surplus loads.

Spec: docs/LOAD_CONTROL.md — charging active = input plug on AND charge-enable
on; ownership rule / configurable input-off policy; last-known-SOC caching.
"""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigSubentryData
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager.const import (
    CONF_LOAD_AVAILABILITY_ENTITY,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_INPUT_OFF_POLICY,
    CONF_LOAD_INPUT_POWER_ENTITY,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_POWER_WARNING_DWELL_MIN,
    CONF_LOAD_POWER_WARNING_PCT,
    CONF_LOAD_REQUIRE_POWER_FEEDBACK,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_TANK_FULL_RUNTIME_MIN,
    CONF_LOAD_TARGET_SOC,
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_SOC_ENTITY,
    CONF_WARNING_NOTIFY_ON_RESOLVE,
    CONF_WARNING_NOTIFY_TARGETS,
    DOMAIN,
    INPUT_OFF_POLICY_ALWAYS,
    INPUT_OFF_POLICY_AUTO,
    INPUT_OFF_POLICY_KEEP,
    SUBENTRY_TYPE_LOAD,
)

PLUG = "switch.shelly_fossibot_input"
ENABLE = "input_boolean.charge_fossibot"
FOSSI_SOC = "sensor.fossibot_soc"
POWER_FEEDBACK = "sensor.fossibot_in_total"

BASE_DATA = {
    CONF_SOC_ENTITY: "sensor.test_soc",
    CONF_PV_FORECAST_TODAY: "sensor.pv_today",
    CONF_PV_FORECAST_TOMORROW: "sensor.pv_tomorrow",
    CONF_PV_FORECAST_DAY_AFTER: "sensor.pv_day_after",
}


def _register_switch_services(hass, call_log):
    async def turn_on(call):
        entity_id = call.data["entity_id"]
        call_log.append(("turn_on", entity_id))
        hass.states.async_set(entity_id, "on")

    async def turn_off(call):
        entity_id = call.data["entity_id"]
        call_log.append(("turn_off", entity_id))
        hass.states.async_set(entity_id, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("homeassistant", "turn_off", turn_off)


async def _setup(
    hass,
    call_log,
    *,
    policy=INPUT_OFF_POLICY_AUTO,
    power_w=300.0,
    with_control_switch=True,
    energy_limited=True,
    min_runtime_min=None,
    min_off_min=None,
    power_entity=POWER_FEEDBACK,
    charge_enable=ENABLE,
    power_warning_pct=50.0,
    power_warning_dwell_min=30,
    tank_full_runtime_min=0,
    output_switch=None,
    charging_feedback=None,
    input_power=None,
    additional_load_data=(),
    availability_entity=None,
    require_power_feedback=None,
):
    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set("sensor.pv_today", "10.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set(FOSSI_SOC, "40", {"unit_of_measurement": "%"})
    _register_switch_services(hass, call_log)

    load_data = {
        CONF_LOAD_POWER_W: power_w,
        CONF_LOAD_ENERGY_LIMITED: energy_limited,
        CONF_LOAD_CAPACITY_WH: 2000.0,
        CONF_LOAD_TARGET_SOC: 90.0,
        CONF_LOAD_SOC_ENTITY: FOSSI_SOC,
        CONF_LOAD_POWER_WARNING_PCT: power_warning_pct,
        CONF_LOAD_POWER_WARNING_DWELL_MIN: power_warning_dwell_min,
        CONF_LOAD_TANK_FULL_RUNTIME_MIN: tank_full_runtime_min,
    }
    if charging_feedback is not None:
        load_data[CONF_LOAD_CHARGING_FEEDBACK_ENTITY] = charging_feedback
    if input_power is not None:
        load_data[CONF_LOAD_INPUT_POWER_ENTITY] = input_power
    if output_switch is not None:
        load_data[CONF_LOAD_OUTPUT_SWITCH] = output_switch
        load_data[CONF_LOAD_OUTPUT_POWER_ENTITY] = "sensor.output_w"
    if power_entity is not None:
        load_data[CONF_LOAD_POWER_ENTITY] = power_entity
    if availability_entity is not None:
        load_data[CONF_LOAD_AVAILABILITY_ENTITY] = availability_entity
    if require_power_feedback is not None:
        load_data[CONF_LOAD_REQUIRE_POWER_FEEDBACK] = require_power_feedback
    if min_runtime_min is not None:
        load_data[CONF_LOAD_MIN_RUNTIME_MIN] = min_runtime_min
    if min_off_min is not None:
        load_data[CONF_LOAD_MIN_OFF_MIN] = min_off_min
    if with_control_switch:
        load_data |= {
            CONF_LOAD_CONTROL_SWITCH: PLUG,
            CONF_LOAD_INPUT_OFF_POLICY: policy,
        }
        if charge_enable is not None:  # None -> plug-only load (G1 R3)
            load_data[CONF_LOAD_CHARGE_ENABLE] = charge_enable
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=BASE_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data=load_data,
                subentry_type=SUBENTRY_TYPE_LOAD,
                title="Fossibot Test",
                unique_id=None,
            ),
            *(
                ConfigSubentryData(
                    data=extra,
                    subentry_type=SUBENTRY_TYPE_LOAD,
                    title=f"Independent load {index}",
                    unique_id=None,
                )
                for index, extra in enumerate(additional_load_data)
            ),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = hass.data[DOMAIN][entry.entry_id]
    # The setup-time refresh may already have started charging (sunny test
    # day); reset so each test drives _execute_load_switching from a clean,
    # deterministic state.
    await hass.async_block_till_done()
    coordinator._load_plug_owned.clear()
    coordinator._load_charging_active.clear()
    coordinator._last_load_switch.clear()
    coordinator._load_plan_active.clear()
    coordinator._load_learn_ok.clear()
    sub_id = next(iter(entry.subentries))
    data = dict(entry.subentries[sub_id].data)
    return coordinator, sub_id, data


async def test_start_owns_plug_and_stop_releases_it(hass):
    """Plug was off: we own it — stop turns enable AND plug off (auto)."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    calls.clear()

    await coordinator._execute_load_switching([(sub_id, data, True, False)])
    assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]
    assert coordinator._load_plug_owned[sub_id] is True

    calls.clear()
    await coordinator._execute_load_switching([(sub_id, data, False, True)])
    assert calls == [("turn_off", ENABLE), ("turn_off", PLUG)]
    assert coordinator._load_plug_owned[sub_id] is False


async def test_passthrough_plug_stays_on(hass):
    """Plug was already on (output passthrough): only the enable gate toggles."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "on")  # user automation powers the output
    hass.states.async_set(ENABLE, "off")
    calls.clear()

    await coordinator._execute_load_switching([(sub_id, data, True, True)])
    assert calls == [("turn_on", ENABLE)]
    assert coordinator._load_plug_owned.get(sub_id, False) is False

    calls.clear()
    await coordinator._execute_load_switching([(sub_id, data, False, True)])
    assert calls == [("turn_off", ENABLE)]  # plug untouched
    assert hass.states.get(PLUG).state == "on"


async def test_policy_always_off_switches_foreign_plug_off(hass):
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, policy=INPUT_OFF_POLICY_ALWAYS
    )
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    calls.clear()

    await coordinator._execute_load_switching([(sub_id, data, False, True)])
    assert ("turn_off", PLUG) in calls


async def test_queued_generic_action_is_dropped_after_cascade_takes_ownership(
    hass, monkeypatch
):
    """The final actor boundary rechecks ownership of detached actions."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, policy=INPUT_OFF_POLICY_ALWAYS
    )
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    calls.clear()
    monkeypatch.setattr(
        coordinator.cascade_manager, "managed_load_ids", lambda: {sub_id}
    )

    await coordinator._execute_load_switching([(sub_id, data, False, True)])

    assert calls == []
    assert hass.states.get(PLUG).state == "on"
    assert hass.states.get(ENABLE).state == "on"


async def test_failed_plug_off_keeps_ownership_for_later_cleanup(hass):
    """Review #3: if the plug turn-off fails, ownership/charging state must NOT
    be cleared — otherwise the plug is stranded ON while BM records it as
    not-ours and never cleans it up. Keeping ownership bounds the stranding to
    the next charge cycle instead of forever."""
    from homeassistant.exceptions import HomeAssistantError

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)  # AUTO + charge-enable
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    coordinator._load_plug_owned[sub_id] = True
    coordinator._load_charging_active[sub_id] = True

    async def turn_off(call):
        eid = call.data["entity_id"]
        calls.append(("turn_off", eid))
        if eid == PLUG:
            raise HomeAssistantError("plug offline")  # actuation fails
        hass.states.async_set(eid, "off")

    hass.services.async_register("homeassistant", "turn_off", turn_off)
    calls.clear()

    await coordinator._execute_load_switching([(sub_id, data, False, True)])
    assert ("turn_off", PLUG) in calls  # attempted
    assert hass.states.get(PLUG).state == "on"  # failed -> still on
    assert coordinator._load_plug_owned[sub_id] is True  # KEPT, not dropped


async def test_failed_activation_does_not_consume_dwell(hass):
    """Review #11: a failed actuation must not stamp the min-runtime dwell, so
    the retry next cycle is not blocked for the whole window."""
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")

    async def turn_on(call):
        eid = call.data["entity_id"]
        calls.append(("turn_on", eid))
        if eid == ENABLE:
            raise HomeAssistantError("enable offline")  # activation fails
        hass.states.async_set(eid, "on")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    calls.clear()

    await coordinator._execute_load_switching(
        [(sub_id, data, True, False)], now=dt_util.now()
    )
    assert sub_id not in coordinator._last_load_switch  # dwell NOT consumed


async def test_failed_plug_on_rolls_back_enable_gate(hass, caplog):
    """Audit 2026-08-04: enable ON confirmed but the plug ON fails -> the gate
    is rolled back OFF immediately (WARNING), else it would stay orphaned ON
    forever (live: 3.4 days; LOAD_CONTROL.md §3 violation)."""
    import logging

    from homeassistant.exceptions import HomeAssistantError

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")

    async def turn_on(call):
        eid = call.data["entity_id"]
        calls.append(("turn_on", eid))
        if eid == PLUG:
            raise HomeAssistantError("plug offline")  # BLE-RPC failure
        hass.states.async_set(eid, "on")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    calls.clear()

    with caplog.at_level(logging.WARNING):
        caplog.clear()
        await coordinator._execute_load_switching([(sub_id, data, True, False)])
    assert calls == [
        ("turn_on", ENABLE),
        ("turn_on", PLUG),
        ("turn_off", ENABLE),  # the rollback
    ]
    assert hass.states.get(ENABLE).state == "off"
    assert coordinator._load_charging_active.get(sub_id, False) is False
    assert coordinator._load_plug_owned.get(sub_id, False) is False
    warnings = [r for r in caplog.records if "rolled the gate back OFF" in r.message]
    assert len(warnings) == 1


async def test_failed_enable_on_attempts_no_plug_and_no_rollback(hass):
    """The rollback only follows a CONFIRMED enable ON: if the gate itself
    fails, the plug is never attempted and nothing is rolled back."""
    from homeassistant.exceptions import HomeAssistantError

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")

    async def turn_on(call):
        eid = call.data["entity_id"]
        calls.append(("turn_on", eid))
        if eid == ENABLE:
            raise HomeAssistantError("enable offline")
        hass.states.async_set(eid, "on")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    calls.clear()

    await coordinator._execute_load_switching([(sub_id, data, True, False)])
    assert calls == [("turn_on", ENABLE)]  # no plug try, no rollback OFF
    assert coordinator._load_charging_active.get(sub_id, False) is False


async def test_failed_rollback_off_warns_and_does_not_crash(hass, caplog):
    """If the rollback OFF itself fails, the executor warns and survives —
    the orphan sweep in _apply_load_switching keeps retrying every cycle."""
    import logging

    from homeassistant.exceptions import HomeAssistantError

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")

    async def turn_on(call):
        eid = call.data["entity_id"]
        calls.append(("turn_on", eid))
        if eid == PLUG:
            raise HomeAssistantError("plug offline")
        hass.states.async_set(eid, "on")

    async def turn_off(call):
        eid = call.data["entity_id"]
        calls.append(("turn_off", eid))
        raise HomeAssistantError("gate offline")  # rollback fails too

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    calls.clear()

    with caplog.at_level(logging.WARNING):
        caplog.clear()
        await coordinator._execute_load_switching([(sub_id, data, True, False)])
    assert calls == [
        ("turn_on", ENABLE),
        ("turn_on", PLUG),
        ("turn_off", ENABLE),
    ]
    assert coordinator._load_charging_active.get(sub_id, False) is False
    warnings = [r for r in caplog.records if "rollback OFF failed" in r.message]
    assert len(warnings) == 1


async def test_successful_on_path_never_rolls_back(hass):
    """The unchanged happy path: enable ON + plug ON, no rollback call."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    calls.clear()

    await coordinator._execute_load_switching([(sub_id, data, True, False)])
    assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]
    assert coordinator._load_charging_active[sub_id] is True


async def test_successful_switch_stamps_dwell(hass):
    """The dwell IS stamped on a confirmed switch (throttle still works)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    now = dt_util.now()

    await coordinator._execute_load_switching([(sub_id, data, True, False)], now=now)
    assert now <= coordinator._last_load_switch[sub_id] <= dt_util.now()


async def test_soc_cache_survives_sleeping_device(hass):
    """SOC unavailable (device asleep): planning keeps the last known value."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)

    states = coordinator._get_load_states()
    assert states[0].soc_percent == 40.0

    hass.states.async_set(FOSSI_SOC, "unavailable")
    states = coordinator._get_load_states()
    assert states[0].soc_percent == 40.0  # cached, not None/unavailable
    assert states[0].available is True

    hass.states.async_set(FOSSI_SOC, "62.5")
    states = coordinator._get_load_states()
    assert states[0].soc_percent == 62.5


async def test_cached_soc_timestamp_preserves_its_instant_for_core_clock(hass):
    """An aware persisted UTC timestamp cannot break the first restart plan."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(hass, [])
    cached_at = dt_util.utcnow() - timedelta(hours=1)
    coordinator._load_soc_cache[sub_id] = {
        "entity_id": FOSSI_SOC,
        "soc": 40.0,
        "ts": cached_at.isoformat(),
    }
    hass.states.async_set(FOSSI_SOC, "unavailable")

    state = coordinator._get_load_states(dt_util.now())[0]

    assert state.soc_source == "cache"
    assert state.soc_observed_at is not None
    assert state.soc_observed_at == cached_at


async def test_switch_dwell_survives_restart(hass):
    """The per-load switch dwell must not reset on restart: a wiped
    timestamp allowed switching right after boot (co-factor of the
    2026-07-05 degenerate-slot-0 night charge). The live power-sample
    buffer is deliberately NOT persisted (a stale window must not serve
    as fresh measurement after a restart)."""
    from collections import deque

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)

    from homeassistant.util import dt as dt_util

    ts = dt_util.utcnow().replace(microsecond=0)
    coordinator._load_power_samples[sub_id] = deque([(ts, 505.4)])
    coordinator._last_load_switch[sub_id] = ts

    captured: dict = {}
    coordinator._store.async_delay_save = lambda data_func, _delay: captured.update(
        data_func()
    )
    coordinator._save_persistent_state()
    assert captured["last_load_switch"] == {sub_id: ts.isoformat()}
    assert "power_ema" not in captured

    # Round-trip: a restarted coordinator restores the dwell verbatim. A
    # fresh Store instance simulates the restart (the old one caches its
    # first async_load result for its lifetime).
    from homeassistant.helpers.storage import Store

    await coordinator._store.async_save(captured)
    coordinator._load_power_samples.clear()
    coordinator._last_load_switch.clear()
    coordinator._store = Store(hass, coordinator._store.version, coordinator._store.key)
    await coordinator.async_load_persistent_state()
    assert coordinator._last_load_switch == {sub_id: ts}
    assert coordinator._load_power_samples == {}


def _warm_power(hass, coordinator, watts, *, start=None, minutes=6.0, step_s=30.0):
    """Feed an accepted-sample stream (F-ROBUST-POWER warm-up helper).

    Sets the feedback sensor to `watts` and drives `_get_load_states` with
    synthetic advancing timestamps until `minutes` of coverage exist —
    past the 5-min warm-up the robust estimate serves. Returns (states,
    now) of the last cycle."""
    from homeassistant.util import dt as dt_util

    now = start or dt_util.utcnow()
    hass.states.async_set(POWER_FEEDBACK, str(watts))
    states = None
    end = now + timedelta(minutes=minutes)
    while now <= end:
        states = coordinator._get_load_states(now)
        now += timedelta(seconds=step_s)
    return states, now


async def test_power_estimate_serves_only_while_charging(hass):
    """A feedback gap keeps the estimate only DURING an active charge
    (v0.5.1 rule); after the charge the buffer is discarded so the planner
    falls back to the learned/nominal power."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    coordinator._load_charging_active[sub_id] = True  # BM-initiated charge

    states, now = _warm_power(hass, coordinator, 505)
    assert states[0].measured_power_w == 505.0

    # Feedback drops out mid-charge: the buffer estimate keeps serving.
    hass.states.async_set(POWER_FEEDBACK, "0")
    states = coordinator._get_load_states(now + timedelta(seconds=60))
    assert states[0].measured_power_w == 505.0

    # Charge over: the buffer is dropped, planning returns to learned.
    coordinator._load_charging_active[sub_id] = False
    states = coordinator._get_load_states(now + timedelta(seconds=120))
    assert states[0].measured_power_w is None
    assert sub_id not in coordinator._load_power_samples


async def test_standby_power_never_seeds_ema(hass):
    """A standby reading (dehumidifier idling at ~20 W of 400 W nominal)
    clears the old flat 10 W bar but sits far below STANDBY_FRACTION of
    the nominal power — it must not become the planning power. The live
    plan otherwise booked 11 h × 22 Wh for a device that really pulls
    ~400 W (2026-07-05 incident)."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator._load_charging_active[sub_id] = True  # even mid-charge
    hass.states.async_set(POWER_FEEDBACK, "19.6")

    states = coordinator._get_load_states()
    assert states[0].measured_power_w is None  # planner uses nominal 400 W
    assert sub_id not in coordinator._load_power_samples


async def test_operating_power_above_standby_threshold_is_learned(hass):
    """A real operating value (350 W of 400 W nominal) is above the
    standby threshold and feeds the estimator; when the device drops back
    to standby without an active charge, the buffer is discarded again."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator._load_charging_active[sub_id] = True  # BM-initiated charge

    states, now = _warm_power(hass, coordinator, 350)
    assert states[0].measured_power_w == 350.0

    # Back to standby draw, run over: the measured value must not linger.
    coordinator._load_charging_active[sub_id] = False
    hass.states.async_set(POWER_FEEDBACK, "19.6")
    states = coordinator._get_load_states(now)
    assert states[0].measured_power_w is None
    assert sub_id not in coordinator._load_power_samples


async def test_manual_run_never_trains_planning_power(hass):
    """Operator decision F-L6 (2026-07-05): a manual activation (or a
    foreign consumer on the measured outlet) must not influence future
    planning. For a recommendation-only load, samples feed the estimator
    only during an activation that started with an idle outlet — the draw
    then provably happened in response to the plan."""
    from types import SimpleNamespace

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, with_control_switch=False
    )
    on = SimpleNamespace(load_plans=[SimpleNamespace(load_id=sub_id, active_now=True)])
    off = SimpleNamespace(
        load_plans=[SimpleNamespace(load_id=sub_id, active_now=False)]
    )

    # Manual run at full power, no active recommendation: not learned.
    hass.states.async_set(POWER_FEEDBACK, "400")
    coordinator._update_plan_active(off)
    states = coordinator._get_load_states()
    assert states[0].measured_power_w is None
    assert sub_id not in coordinator._load_power_samples

    # Plan activates WHILE the manual draw is ongoing (dirty edge): the
    # pre-existing draw still must not train — repeatedly (stability!).
    coordinator._update_plan_active(on)
    for _ in range(3):
        states = coordinator._get_load_states()
        assert states[0].measured_power_w is None
        assert sub_id not in coordinator._load_power_samples

    # Clean cycle: recommendation off, outlet idle, then a fresh edge —
    # now the draw follows the plan and is a legitimate warmed stream.
    coordinator._update_plan_active(off)
    hass.states.async_set(POWER_FEEDBACK, "5")
    coordinator._update_plan_active(on)
    states, now = _warm_power(hass, coordinator, 400)
    assert states[0].measured_power_w == 400.0

    # Recommendation ends, device back to standby: the buffer is discarded.
    coordinator._update_plan_active(off)
    hass.states.async_set(POWER_FEEDBACK, "19.6")
    states = coordinator._get_load_states(now)
    assert states[0].measured_power_w is None
    assert sub_id not in coordinator._load_power_samples


async def test_charging_state_survives_entity_dropout(hass):
    """A plug/enable entity dropout (unavailable) must not read as 'charge
    over' — that would delete the learned EMA mid-charge (review finding
    on v0.6.3)."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    assert coordinator._charging_is_active(data) is True

    hass.states.async_set(PLUG, "unavailable")
    assert coordinator._charging_is_active(data) is None  # unknown, not off

    hass.states.async_set(PLUG, "off")
    assert coordinator._charging_is_active(data) is False


async def test_power_warning_after_sustained_deviation(hass):
    """F-L7: a full water tank (draw near 0 W) while the load runs at the
    integration's request trips the warning after the 30-min dwell and
    clears as soon as the real draw is back within the band."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    result = SimpleNamespace(load_plans=[])
    coordinator._load_charging_active[sub_id] = True
    t0 = dt_util.utcnow()

    hass.states.async_set(POWER_FEEDBACK, "2")  # tank full
    await coordinator._update_power_warnings(result, t0)
    assert coordinator._load_power_warning.get(sub_id, False) is False

    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=31))
    assert coordinator._load_power_warning[sub_id] is True

    hass.states.async_set(POWER_FEEDBACK, "395")  # back to normal
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=40))
    assert coordinator._load_power_warning[sub_id] is False


async def test_power_warning_defrost_dip_resets_timer(hass):
    """Short defrost pauses (deviating minutes, then normal draw again)
    keep resetting the dwell timer and never trip the warning."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    result = SimpleNamespace(load_plans=[])
    coordinator._load_charging_active[sub_id] = True
    t0 = dt_util.utcnow()

    hass.states.async_set(POWER_FEEDBACK, "150")  # defrost: fan + heater
    await coordinator._update_power_warnings(result, t0)
    hass.states.async_set(POWER_FEEDBACK, "400")  # compressor back on
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=10))
    hass.states.async_set(POWER_FEEDBACK, "150")  # next defrost
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=45))
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=60))
    # Second dip lasted only 15 min since its own start: no warning.
    assert coordinator._load_power_warning.get(sub_id, False) is False


async def test_power_warning_ignores_manual_runs(hass):
    """Manual/foreign consumption on the measured outlet (load NOT running
    at the integration's request) never trips the warning (F-L6/F-L7)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, with_control_switch=False
    )
    result = SimpleNamespace(load_plans=[])
    t0 = dt_util.utcnow()

    hass.states.async_set(POWER_FEEDBACK, "800")  # foreign consumer
    await coordinator._update_power_warnings(result, t0)
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=45))
    assert coordinator._load_power_warning.get(sub_id, False) is False

    # With an active recommendation the same deviation IS a problem.
    active_plan = SimpleNamespace(load_id=sub_id, active_now=True)
    result = SimpleNamespace(load_plans=[active_plan])
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=50))
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=81))
    assert coordinator._load_power_warning[sub_id] is True


async def test_power_warning_dwell_is_per_load_configurable(hass):
    """The dwell is a per-load setting: a 15-min dwell trips after 15 min,
    not after the old fixed 30 (operator wish 2026-07-12)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, power_warning_dwell_min=15
    )
    result = SimpleNamespace(load_plans=[])
    coordinator._load_charging_active[sub_id] = True
    t0 = dt_util.utcnow()

    hass.states.async_set(POWER_FEEDBACK, "2")  # tank full
    await coordinator._update_power_warnings(result, t0)
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=14))
    assert coordinator._load_power_warning.get(sub_id, False) is False  # < 15
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=16))
    assert coordinator._load_power_warning[sub_id] is True  # >= 15


async def test_power_warning_disabled_at_zero_percent(hass):
    """0 % = off: a sustained deviation never trips (the new default for a
    freshly added load)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, power_warning_pct=0.0
    )
    result = SimpleNamespace(load_plans=[])
    coordinator._load_charging_active[sub_id] = True
    t0 = dt_util.utcnow()

    hass.states.async_set(POWER_FEEDBACK, "2")  # tank full
    await coordinator._update_power_warnings(result, t0)
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=60))
    assert coordinator._load_power_warning.get(sub_id, False) is False


async def test_power_warning_latches_when_deactivated(hass):
    """Regression (operator report 2026-07-12): once tripped, the warning
    stays on when the load is deactivated (BM stops requesting it) — a full
    tank is still full while the load is off — and clears only when the load
    runs at its configured power again."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    result = SimpleNamespace(load_plans=[])
    coordinator._load_charging_active[sub_id] = True
    t0 = dt_util.utcnow()

    # Trip the warning while active.
    hass.states.async_set(POWER_FEEDBACK, "2")  # tank full
    await coordinator._update_power_warnings(result, t0)
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=31))
    assert coordinator._load_power_warning[sub_id] is True

    # Deactivate the load (BM no longer requests it): the OLD behaviour cleared
    # the warning here — it must now LATCH on.
    coordinator._load_charging_active[sub_id] = False
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=40))
    assert coordinator._load_power_warning[sub_id] is True

    # Even a normal reading while inactive must NOT clear it (not BM-driven).
    hass.states.async_set(POWER_FEEDBACK, "400")
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=50))
    assert coordinator._load_power_warning[sub_id] is True

    # Only running at configured power AT BM'S REQUEST clears it.
    coordinator._load_charging_active[sub_id] = True
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=60))
    assert coordinator._load_power_warning[sub_id] is False


async def test_power_warning_latch_survives_reload(hass):
    """The latch is persisted so an options save (coordinator reload) or a
    restart does not silently drop a raised warning; a vanished subentry is
    dropped on restore."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)

    coordinator._load_power_warning = {sub_id: True, "vanished_sub": True}
    payload = coordinator._persistent_payload()
    assert payload["load_power_warning"] == {sub_id: True, "vanished_sub": True}

    await coordinator._store.async_save(payload)
    coordinator._load_power_warning = {}
    await coordinator.async_load_persistent_state()
    # Restored for the live subentry, dropped for the vanished one.
    assert coordinator._load_power_warning == {sub_id: True}


async def test_power_warning_latch_cleared_when_disabled(hass):
    """Turning the warning off (0 %) drops a lingering latch and dwell timer,
    so it can never get stuck invisibly once the feature is disabled."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, power_warning_pct=0.0
    )
    coordinator._load_power_warning[sub_id] = True
    coordinator._load_deviation_since[sub_id] = dt_util.utcnow()
    result = SimpleNamespace(load_plans=[])
    coordinator._load_charging_active[sub_id] = True

    await coordinator._update_power_warnings(result, dt_util.utcnow())
    assert coordinator._load_power_warning.get(sub_id, False) is False
    assert sub_id not in coordinator._load_deviation_since


async def test_power_warning_pushes_notifications(hass):
    """The trip edge pushes a 'problem' notification to every configured
    target (with load name + measured/expected W); the clear edge pushes a
    'resolved' notification. Driven through _set_power_warning to keep the
    edge->notify wiring deterministic (the coordinator's refresh machinery
    resets manual _load_charging_active across async_block_till_done)."""
    captured: list[dict] = []

    async def _fake_notify(call):
        captured.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_test", _fake_notify)

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = ["mobile_app_test"]
    coordinator.raw_config[CONF_WARNING_NOTIFY_ON_RESOLVE] = True

    # Trip edge.
    await coordinator._set_power_warning(
        sub_id, "Fossibot Test", True, raw=2, nominal=400, dwell=30
    )
    await hass.async_block_till_done()
    assert len(captured) == 1
    assert "power warning" in captured[0]["title"].lower()
    assert "Fossibot Test" in captured[0]["message"]
    assert "400 W" in captured[0]["message"]

    # Clear edge.
    await coordinator._set_power_warning(sub_id, "Fossibot Test", False)
    await hass.async_block_till_done()
    assert len(captured) == 2
    assert "cleared" in captured[1]["title"].lower()


async def test_power_warning_notifies_all_targets(hass):
    """A global list with several targets pushes to each (arbitrary users)."""
    captured: list[tuple[str, dict]] = []

    def _make(name):
        async def _fake_notify(call):
            captured.append((name, dict(call.data)))

        return _fake_notify

    for name in ("mobile_app_a", "mobile_app_b"):
        hass.services.async_register("notify", name, _make(name))

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = [
        "mobile_app_a",
        "mobile_app_b",
    ]

    await coordinator._set_power_warning(
        sub_id, "Fossibot Test", True, raw=2, nominal=400, dwell=30
    )
    await hass.async_block_till_done()
    assert {name for name, _ in captured} == {"mobile_app_a", "mobile_app_b"}


async def test_power_warning_resolve_notification_can_be_silenced(hass):
    """With the resolve toggle off, the clear edge sends no push (the trip
    still does)."""
    captured: list[dict] = []

    async def _fake_notify(call):
        captured.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_test", _fake_notify)

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = ["mobile_app_test"]
    coordinator.raw_config[CONF_WARNING_NOTIFY_ON_RESOLVE] = False

    await coordinator._set_power_warning(
        sub_id, "Fossibot Test", True, raw=2, nominal=400, dwell=30
    )
    await coordinator._set_power_warning(sub_id, "Fossibot Test", False)
    await hass.async_block_till_done()
    assert len(captured) == 1  # trip only, no resolve push


async def test_power_warning_no_targets_no_push(hass):
    """No configured targets -> no service call attempted (no-op), even though
    a notify service exists."""
    seen: list[dict] = []

    async def _spy(call):
        seen.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_spy", _spy)

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = []
    await coordinator._set_power_warning(
        sub_id, "Fossibot Test", True, raw=2, nominal=400, dwell=30
    )
    await hass.async_block_till_done()
    assert coordinator._load_power_warning[sub_id] is True
    assert seen == []  # the registered service was NOT invoked


async def test_power_warning_notify_isolates_bad_target(hass):
    """A stale/removed target (ServiceNotFound is raised synchronously even
    with blocking=False) must neither escape into the update cycle nor block
    the remaining good targets — the per-target try/except is load-bearing."""
    captured: list[dict] = []

    async def _ok(call):
        captured.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_good", _ok)

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    # 'mobile_app_deleted' is not registered (e.g. a since-removed phone) and
    # is listed FIRST — it must not stop the good target that follows.
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = [
        "mobile_app_deleted",
        "mobile_app_good",
    ]
    # Awaited directly: an un-caught ServiceNotFound would raise HERE (which is
    # exactly how it would break _async_update_data in production).
    await coordinator._set_power_warning(
        sub_id, "Fossibot Test", True, raw=2, nominal=400, dwell=30
    )
    await hass.async_block_till_done()
    assert len(captured) == 1  # the good target still received the push


async def test_power_warning_notifies_through_update_cycle(hass):
    """The trip push also fires when reached through the production method
    _update_power_warnings (not just _set_power_warning directly), and the
    real raw/nominal/dwell values flow into the message. No block_till_done
    between the two updates, so the coordinator machinery cannot reset the
    manually-driven active state mid-test."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    captured: list[dict] = []

    async def _fake_notify(call):
        captured.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_test", _fake_notify)

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, power_warning_dwell_min=15
    )
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = ["mobile_app_test"]
    result = SimpleNamespace(load_plans=[])
    t0 = dt_util.utcnow()

    hass.states.async_set(POWER_FEEDBACK, "2")  # tank full
    coordinator._load_charging_active[sub_id] = True
    await coordinator._update_power_warnings(result, t0)
    coordinator._load_charging_active[sub_id] = True
    await coordinator._update_power_warnings(result, t0 + timedelta(minutes=16))
    await hass.async_block_till_done()
    assert len(captured) == 1
    assert "Fossibot Test" in captured[0]["message"]
    assert "400 W" in captured[0]["message"]
    assert "15 min" in captured[0]["message"]  # per-load dwell in the text


# ---------------------------------------------------------------------------
# F5 + V6 (F-TANK): latched power warning feeds planning; consumable-tank model
# (docs/F-TANK.md)
# ---------------------------------------------------------------------------


async def test_f5_latched_warning_plans_measured_power(hass):
    """F5: while the power warning is latched, the load is planned at the
    MEASURED draw (~2 W) instead of the learned/nominal power — so the planner
    stops booking phantom full-power slots against a saturated (full-tank)
    device. The release restores the normal planning power in the same read."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False
    )
    load = coordinator.build_system_config().loads[0]
    coordinator._load_learned_power_w[sub_id] = 409.0
    now = dt_util.utcnow()

    # Not latched: plans at the learned power.
    hass.states.async_set(POWER_FEEDBACK, "2")
    state = coordinator._get_load_states(now)[0]
    assert state.saturated_power_w is None
    assert state.planning_power_w(load) == 409.0

    # Latched (full tank): plans at the ~2 W measured draw.
    coordinator._load_power_warning[sub_id] = True
    state = coordinator._get_load_states(now)[0]
    assert state.saturated_power_w == 2.0
    assert state.planning_power_w(load) == 2.0
    # The learned power is NOT poisoned by the 2 W phase (below the standby bar,
    # never sampled) — so the release restores it.
    assert coordinator._load_learned_power_w[sub_id] == 409.0
    assert sub_id not in coordinator._load_power_samples

    # Release: normal planning power again.
    coordinator._load_power_warning[sub_id] = False
    state = coordinator._get_load_states(now)[0]
    assert state.saturated_power_w is None
    assert state.planning_power_w(load) == 409.0


async def test_v6_tank_auto_reset_and_learning(hass):
    """V6: the power-warning latch edges drive the tank model. Latch ENTRY
    captures the runtime reached (tank-full runtime); the RELEASE (device runs
    again -> tank emptied) commits it as a learning sample, resets the runtime
    counter, and the learned full-tank runtime is the median of the samples."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False, tank_full_runtime_min=120
    )

    # Cycle 1: tank fills after 100 min of runtime.
    coordinator._load_runtime_seconds[sub_id] = 100 * 60
    await coordinator._set_power_warning(
        sub_id, "Fossibot Test", True, raw=2, nominal=400, dwell=30
    )
    assert coordinator._load_tank_full_min[sub_id] == 100.0
    await coordinator._set_power_warning(sub_id, "Fossibot Test", False)
    assert coordinator._load_tank_samples[sub_id] == [100.0]
    assert coordinator.load_runtime_minutes(sub_id) == 0.0  # auto-reset
    assert sub_id not in coordinator._load_tank_full_min

    # Cycle 2: tank fills after 80 min -> learned = median(100, 80) = 90.
    coordinator._load_runtime_seconds[sub_id] = 80 * 60
    await coordinator._set_power_warning(
        sub_id, "Fossibot Test", True, raw=2, nominal=400, dwell=30
    )
    await coordinator._set_power_warning(sub_id, "Fossibot Test", False)
    assert coordinator._load_tank_samples[sub_id] == [100.0, 80.0]
    assert coordinator._tank_learned_full_min(sub_id, _data) == 90.0


@pytest.mark.parametrize("tank_minutes", [0, 120])
async def test_v6_tank_prediction_never_caps_planner_state(hass, tank_minutes):
    """V6. Prediction is diagnostic only. The physical collapse drives F5."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, data = await _setup(
        hass,
        [],
        power_w=400.0,
        energy_limited=False,
        tank_full_runtime_min=tank_minutes,
    )
    coordinator._load_runtime_seconds[sub_id] = 90 * 60
    state = coordinator._get_load_states(dt_util.utcnow())[0]
    assert not hasattr(state, "tank_remaining_min")
    if tank_minutes:
        assert coordinator._tank_remaining_min(sub_id, data) == 30.0
    else:
        assert coordinator.tank_diagnostics(sub_id) is None


# ---------------------------------------------------------------------------
# F10 (F-TANK recovery): the F5 deadlock is broken by the reset button clearing
# the latch AND by an opportunistic latch hold (docs/F-TANK.md).
# ---------------------------------------------------------------------------


def _latched(coordinator, sub_id):
    """Put a switchable load into the latched, gates-open state used by the
    latch-hold tests."""
    hass_states = coordinator.hass.states
    hass_states.async_set(PLUG, "off")
    hass_states.async_set(ENABLE, "off")
    coordinator._floor_guard_active = False
    coordinator._inverter_recommendation = True
    coordinator._load_power_warning[sub_id] = True
    coordinator._load_learned_power_w[sub_id] = 400.0


async def test_f10_reset_clears_latch_without_learning(hass):
    """(a) The reset button clears a latched power warning (the operator's
    explicit 'cause fixed' signal), learns NO tank sample (a manual reset is not
    an observed full-tank cycle), and the next planner read carries no F5
    saturated-power override."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False, tank_full_runtime_min=120
    )
    coordinator._load_learned_power_w[sub_id] = 400.0
    # Latched full tank: a pending capture is staged and the F5 override is live.
    coordinator._load_power_warning[sub_id] = True
    coordinator._load_tank_full_min[sub_id] = 100.0
    hass.states.async_set(POWER_FEEDBACK, "2")
    assert coordinator._get_load_states(dt_util.utcnow())[0].saturated_power_w == 2.0

    await coordinator.reset_load_runtime(sub_id)
    await hass.async_block_till_done()

    assert coordinator._load_power_warning[sub_id] is False
    # The pending capture was dropped BEFORE the release -> no premature sample.
    assert coordinator._load_tank_samples.get(sub_id, []) == []
    assert sub_id not in coordinator._load_tank_full_min
    # Next planner read: normal power, no saturated override.
    state = coordinator._get_load_states(dt_util.utcnow())[0]
    assert state.saturated_power_w is None


async def test_f10_hold_keeps_load_on_while_gates_hold(hass):
    """(b) A still-latched switchable load (F5 plans it at ~0 W, the plan never
    asks for it) is held ON and KEEPS running across cycles while the gates hold
    — no auto-stop after min_runtime — and the hold sets charging_active so the
    F-L7 release path can supervise the run."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False, min_runtime_min=30
    )
    _latched(coordinator, sub_id)
    calls.clear()

    t0 = dt_util.utcnow()
    # F11: the shadow plan activates the load's slot 0 (it would run now if not
    # latched); PV is irrelevant to the main gate (the ~2 W draw is below the
    # over-power bar), so the hold fires regardless of pv_power_w.
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), t0, (1.0,), 0.0, {sub_id: True}
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls
    assert coordinator._load_charging_active[sub_id] is True
    assert sub_id in coordinator._load_latch_hold
    # No frozen sub-hour deadline: the hold runs open-ended.
    assert sub_id not in coordinator._load_run_deadline

    # Still full (~2 W) and well past min_runtime: the hold KEEPS it on (no
    # interval, no auto-stop) as long as the gates hold (shadow plan still on).
    hass.states.async_set(POWER_FEEDBACK, "2")
    for minutes in (35, 120, 300):
        calls.clear()
        await coordinator._apply_load_switching(
            _inactive_result(sub_id),
            t0 + timedelta(minutes=minutes),
            (1.0,),
            0.0,
            {sub_id: True},
        )
        await hass.async_block_till_done()
        assert calls == []
        assert coordinator._load_charging_active[sub_id] is True
        assert coordinator._load_power_warning[sub_id] is True  # latch stays
    coordinator._cancel_off_timer(sub_id)


@pytest.mark.parametrize("blocker", ["floor", "inverter", "inactive_shadow_plan"])
async def test_f10_hold_gated_off_when_conditions_unmet(hass, blocker):
    """F10. Each veto prevents a hold even with ample PV."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False
    )
    _latched(coordinator, sub_id)
    calls.clear()
    if blocker == "floor":
        coordinator._floor_guard_active = True
    if blocker == "inverter":
        coordinator._inverter_recommendation = False
    shadow = {} if blocker == "inactive_shadow_plan" else {sub_id: True}
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), dt_util.utcnow(), (1.0,), 1500.0, shadow
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) not in calls


async def test_f10_hold_stops_on_gate_loss_then_reholds_after_min_off(hass, freezer):
    """(d) A gate loss (the shadow plan stops activating the load — the normal
    planner would no longer run it now) stops the hold after the min_runtime
    dwell via the normal path (flicker-INELIGIBLE, so min_off is not waived);
    once the shadow plan activates again AND min_off has elapsed the load is
    held again."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass,
        calls,
        power_w=400.0,
        energy_limited=False,
        min_runtime_min=30,
        min_off_min=45,
    )
    _latched(coordinator, sub_id)
    calls.clear()

    t0 = dt_util.utcnow()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), t0, (1.0,), 0.0, {sub_id: True}
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls
    hass.states.async_set(POWER_FEEDBACK, "2")

    # Gate lost (shadow plan no longer activates) but still inside min_runtime:
    # no premature off.
    calls.clear()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), t0 + timedelta(minutes=20), (1.0,), 0.0, {}
    )
    await hass.async_block_till_done()
    assert calls == []
    assert coordinator._load_charging_active[sub_id] is True

    # Past min_runtime with the gate still lost: stop via the normal path.
    calls.clear()
    t_off = t0 + timedelta(minutes=31)
    freezer.tick(timedelta(minutes=31))
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), t_off, (1.0,), 0.0, {}
    )
    await hass.async_block_till_done()
    assert ("turn_off", PLUG) in calls or ("turn_off", ENABLE) in calls
    assert coordinator._load_charging_active[sub_id] is False
    assert sub_id not in coordinator._load_latch_hold
    # A gate-loss stop is NOT a flicker-continuation seed.
    assert coordinator._load_last_off[sub_id][1] is False

    # Advance HA's clock too, so reported actuator edges follow their commands.
    freezer.tick(timedelta(minutes=30))
    # Gate returns but min_off (45 min) not yet elapsed: no re-hold.
    calls.clear()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id),
        t_off + timedelta(minutes=30),
        (1.0,),
        0.0,
        {sub_id: True},
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) not in calls

    # Gate returns AND min_off elapsed: the load is held again.
    freezer.tick(timedelta(minutes=16))
    calls.clear()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id),
        t_off + timedelta(minutes=46),
        (1.0,),
        0.0,
        {sub_id: True},
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls
    assert coordinator._load_charging_active[sub_id] is True
    coordinator._cancel_off_timer(sub_id)


async def test_f10_hold_gate_uses_measured_when_above_config(hass):
    """(b') Over-power EXTRA protection: even when the shadow plan activates the
    load, a latch can mean the outlet draws MORE than configured (foreign
    consumer). The shadow plan then replanned at the too-small learned/nominal
    power, so the hold additionally requires PV to cover the REAL measured draw
    (>= LATCH_HOLD_OVERPOWER_FACTOR x the planning power). PV between the config
    and the measured draw does NOT start the hold; PV above the real draw does."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False
    )
    _detach_listener(coordinator)
    _latched(coordinator, sub_id)
    # The outlet really draws 900 W (a foreign consumer), well above the standby
    # bar and clearly above the 400 W config/learned power.
    hass.states.async_set(POWER_FEEDBACK, "900")
    # Shadow plan active, but PV 600 W covers the 400 W config, not the 900 W
    # real draw: the over-power guard blocks the hold.
    now = dt_util.utcnow()
    calls.clear()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), now, (1.0,), 600.0, {sub_id: True}
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) not in calls

    # PV 1000 W covers the real 900 W draw: the hold starts.
    calls.clear()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), now, (1.0,), 1000.0, {sub_id: True}
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls
    coordinator._cancel_off_timer(sub_id)


async def test_f10_hold_back_in_band_releases_latch_and_learns(hass):
    """(e) The held device runs back in band (tank was emptied): the F-L7 latch
    releases via the normal supervision path, and the V6 auto-reset + learning
    run (sample committed, runtime counter reset)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False, tank_full_runtime_min=120
    )
    _latched(coordinator, sub_id)
    # A capture staged at the (earlier) latch entry, to be learned on release.
    coordinator._load_tank_full_min[sub_id] = 100.0
    coordinator._load_runtime_seconds[sub_id] = 100 * 60
    calls.clear()

    now = dt_util.utcnow()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), now, (1.0,), 0.0, {sub_id: True}
    )
    await hass.async_block_till_done()
    assert coordinator._load_charging_active[sub_id] is True
    assert sub_id in coordinator._load_latch_hold

    # The device now runs at its configured power again: the supervision path
    # (charging_active True, set by the hold) sees the in-band draw and releases
    # the latch — which commits the sample and resets the counter.
    hass.states.async_set(POWER_FEEDBACK, "400")
    active = SimpleNamespace(
        load_plans=[SimpleNamespace(load_id=sub_id, active_now=False)]
    )
    await coordinator._update_power_warnings(active, now + timedelta(minutes=5))
    await hass.async_block_till_done()

    assert coordinator._load_power_warning[sub_id] is False
    assert coordinator._load_tank_samples[sub_id] == [100.0]
    assert coordinator.load_runtime_minutes(sub_id) == 0.0
    assert sub_id not in coordinator._load_latch_hold
    coordinator._cancel_off_timer(sub_id)


def _shadow_scenario(sub_id, saturated, forecasts):
    """Build an early-morning pre-drain scenario for the F11 shadow-plan tests:
    a continuous load (id = the coordinator's real subentry id), now = 06:00 so
    slot 0 is the LATEST-feasible pre-window pre-drain slot (PV still 0), SOC
    (84 %) well above the inverter floor. With `forecasts` carrying a big
    clipping day the normal planner books the load at slot 0 via pass 2
    (battery-fed, provably refilled from otherwise-lost export); a cloudy horizon
    books nothing. `saturated` sets the F5 override (0 W = fully saturated full
    tank -> the honest plan books NOTHING, the deadlock; None = the full-power
    counterfactual the shadow plan uses)."""
    from dataclasses import replace as _replace
    from datetime import UTC, datetime

    from custom_components.battery_manager.core.model import (
        ControlParams,
        SurplusLoad,
        SurplusLoadState,
        SystemConfig,
    )
    from custom_components.battery_manager.core.series import build_slots

    load = SurplusLoad(load_id=sub_id, name="Entfeuchter", nominal_power_w=400.0)
    # alpha=beta=1.0 disables the stress gate so the deepest pass-2 pre-drain
    # (including slot 0 at 06:00) is admissible when there is export to rescue.
    control = _replace(
        ControlParams(),
        predrain_pv_confidence=1.0,
        upper_pv_reserve=1.0,
        strong_pv_cutoff_w=200.0,
    )
    config = SystemConfig(control=control, loads=(load,))
    states = (SurplusLoadState(load_id=sub_id, saturated_power_w=saturated),)
    inputs = build_slots(
        config,
        datetime(2026, 7, 4, 6, 0, tzinfo=UTC),
        84.0,
        forecasts,
        load_states=states,
    )
    return config, inputs, states


async def test_f11_shadow_plan_holds_battery_fed_pass2_run(hass):
    """F11 core: a latched load in an early-morning pre-drain scenario the normal
    planner WOULD serve via pass 2 (battery-fed, PV = 0 now, big clipping day,
    SOC well above the floor). The honest plan (F5 fully-saturated 0 W override)
    books no run at all — the deadlock — but the shadow plan (override cleared ->
    400 W) activates slot 0, so the hold fires TROTZ PV < load power, exactly
    where the old slot-0-PV>=load-power gate would have blocked it."""
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.optimize import plan as _plan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False
    )
    _latched(coordinator, sub_id)

    config, honest_inputs, honest_states = _shadow_scenario(sub_id, 0.0, [15.0, 12.0])
    # Honest plan (0 W override): no slot-0 booking -> the latch would be stuck.
    honest = _plan(config, honest_inputs)
    assert honest.load_plans[0].active_now is False
    # Shadow plan: the override cleared -> the planner activates slot 0 (pass 2).
    with (
        patch.object(coordinator, "_get_soc", return_value=84.0),
        patch(
            "custom_components.battery_manager.coordinator.dt_util.now",
            return_value=honest_inputs.now,
        ),
    ):
        shadow_active = await coordinator._latch_shadow_active(
            config, honest_inputs, honest_states
        )
    assert shadow_active.get(sub_id) is True
    # The honest inputs were not mutated by the shadow run (purity).
    assert honest_inputs.load_states[0].saturated_power_w == 0.0

    # Drive the hold with pv_power_w = 0 (well below the 400 W load power): it
    # still fires, because the main gate is the shadow plan, not PV.
    calls.clear()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), dt_util.utcnow(), (1.0,), 0.0, shadow_active
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls
    assert sub_id in coordinator._load_latch_hold
    coordinator._cancel_off_timer(sub_id)


async def test_f11_no_hold_without_lost_export_coverage(hass):
    """F11 counter: a cloudy horizon (no export to shift) -> the shadow plan
    books no slot-0 run -> the shadow map is inactive and no hold starts, even
    with the gates open and ample PV passed in."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False
    )
    _latched(coordinator, sub_id)

    config, inputs, states = _shadow_scenario(sub_id, 0.0, [0.5, 0.5])
    with (
        patch.object(coordinator, "_get_soc", return_value=84.0),
        patch(
            "custom_components.battery_manager.coordinator.dt_util.now",
            return_value=inputs.now,
        ),
    ):
        shadow_active = await coordinator._latch_shadow_active(config, inputs, states)
    assert shadow_active.get(sub_id, False) is False

    calls.clear()
    await coordinator._apply_load_switching(
        _inactive_result(sub_id), dt_util.utcnow(), (1.0,), 1500.0, shadow_active
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) not in calls


async def test_f11_shadow_plan_skipped_without_candidate(hass):
    """F11 performance/purity: with no latched switchable load there is no hold
    candidate, so `_latch_shadow_active` returns {} WITHOUT running a second
    plan (the normal single-plan cost path is unchanged)."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False
    )
    # Gates open but NO latch: not a hold candidate.
    coordinator._floor_guard_active = False
    coordinator._inverter_recommendation = True
    coordinator._load_power_warning.pop(sub_id, None)

    config, inputs, states = _shadow_scenario(sub_id, None, [15.0, 12.0])
    assert coordinator._latched_hold_candidates() == set()
    assert await coordinator._latch_shadow_active(config, inputs, states) == {}


async def test_v6_tank_notification_once_below_lead(hass):
    """V6: a single 'tank nearly full' push per tank cycle when the predicted
    remaining tank runtime drops below the lead time AND the load is planned to
    run; a latched (already full) or idle-planned load does not warn."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    captured: list[dict] = []

    async def _fake_notify(call):
        captured.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_test", _fake_notify)

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False, tank_full_runtime_min=100
    )
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = ["mobile_app_test"]
    coordinator._load_runtime_seconds[sub_id] = 50 * 60  # remaining 50 < 60 lead
    now = dt_util.utcnow()
    planned = SimpleNamespace(
        load_plans=[SimpleNamespace(load_id=sub_id, schedule=(True, True))]
    )

    await coordinator._update_tank_forecast(planned, now)
    await hass.async_block_till_done()
    assert len(captured) == 1
    assert "tank" in captured[0]["title"].lower()
    assert "Fossibot Test" in captured[0]["message"]
    assert "50 min" in captured[0]["message"]
    # Diagnostics are exposed on the runtime sensor.
    diag = coordinator.tank_diagnostics(sub_id)
    assert diag["tank_remaining_min"] == 50.0
    assert diag["tank_learned_full_min"] == 100.0
    assert diag["tank_samples"] == 0

    # Same tank cycle: no second push (no spam).
    await coordinator._update_tank_forecast(planned, now + timedelta(minutes=5))
    await hass.async_block_till_done()
    assert len(captured) == 1

    # A NEW tank cycle (runtime reset = tank emptied) re-arms the push.
    await coordinator.reset_load_runtime(sub_id)
    coordinator._load_runtime_seconds[sub_id] = 55 * 60  # remaining 45 < 60
    await coordinator._update_tank_forecast(planned, now + timedelta(minutes=10))
    await hass.async_block_till_done()
    assert len(captured) == 2


async def test_v6_tank_no_notification_when_not_planned(hass):
    """V6: an idle device (not planned to run) never warns, even below the lead
    time — the lead is grounded in planned runtime, not wall-clock time."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    captured: list[dict] = []

    async def _fake_notify(call):
        captured.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_test", _fake_notify)

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, power_w=400.0, energy_limited=False, tank_full_runtime_min=100
    )
    coordinator.raw_config[CONF_WARNING_NOTIFY_TARGETS] = ["mobile_app_test"]
    coordinator._load_runtime_seconds[sub_id] = 50 * 60  # remaining 50 < 60
    idle = SimpleNamespace(
        load_plans=[SimpleNamespace(load_id=sub_id, schedule=(False, False))]
    )
    await coordinator._update_tank_forecast(idle, dt_util.utcnow())
    await hass.async_block_till_done()
    assert captured == []


# ---------------------------------------------------------------------------
# F-SUBHOUR: sub-hour executor (approach A) + split dwell (docs/F-SUBHOUR-ALLOCATION.md)
# ---------------------------------------------------------------------------


async def test_subhour_on_arms_deadline_and_timer(hass):
    """A non-energy-limited load booked for a sub-hour run gets a frozen
    off-deadline and a one-shot timer on the ON edge (F-SUBHOUR R7/R8)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=30
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    before = dt_util.utcnow()
    await coordinator._execute_load_switching([(sub_id, data, True, False, 0.5)])
    assert sub_id in coordinator._load_run_deadline
    # off_at = run_start + max(min_runtime 30, round(0.5 h) = 30 min) = +30 min
    delta = (coordinator._load_run_deadline[sub_id] - before).total_seconds() / 60.0
    assert 29.0 <= delta <= 31.0
    assert sub_id in coordinator._load_off_timer  # one-shot timer armed
    coordinator._cancel_off_timer(sub_id)  # avoid a lingering test timer


async def test_subhour_run_longer_than_min_runtime_sets_that_deadline(hass):
    """A 90-min planned run deadlines at run_start + 90 min, not min_runtime."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    before = dt_util.utcnow()
    await coordinator._execute_load_switching([(sub_id, data, True, False, 1.5)])
    delta = (coordinator._load_run_deadline[sub_id] - before).total_seconds() / 60.0
    assert 89.0 <= delta <= 91.0
    coordinator._cancel_off_timer(sub_id)


async def test_energy_limited_on_arms_deadline_and_forces_off_when_stale(hass):
    """F-RESIDUAL-TOPUP R7: an energy-limited controlled load booked for a
    sub-hour run now gets the SAME frozen off-deadline as a continuous load, and
    is force-switched OFF at the deadline even while the plan (fed a STALE load
    SOC that never reaches target) still wants it on. This upper-caps the run at
    real_power x max(min_runtime, D) instead of a full-hour night charge (R8)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=True, min_runtime_min=30, min_off_min=30
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    t0 = dt_util.utcnow()
    # ON edge: a 0.5 h booking arms off_at = run_start + max(30, 30) = +30 min.
    await coordinator._execute_load_switching(
        [(sub_id, data, True, False, 0.5)], now=t0
    )
    assert sub_id in coordinator._load_run_deadline
    off_at = coordinator._load_run_deadline[sub_id]
    assert 29.0 <= (off_at - t0).total_seconds() / 60.0 <= 31.0
    assert sub_id in coordinator._load_off_timer  # one-shot timer armed

    # Stale SOC: the plan still shows the load active past the deadline.
    # F-SEAMLESS-RUNS: a G2-LATCHED energy-limited load is extension-
    # ineligible, so the R7/R8 cap must force it OFF regardless (the
    # level-driven stop never fired).
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    coordinator._load_charging_active[sub_id] = True
    coordinator._load_soc_stale[sub_id] = 40.0  # G2 latched -> no extension
    calls.clear()
    result = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )
    await coordinator._apply_load_switching(result, off_at + timedelta(minutes=1))
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls or ("turn_off", PLUG) in calls
    assert sub_id not in coordinator._load_run_deadline
    coordinator._cancel_off_timer(sub_id)


async def test_energy_limited_plan_off_before_deadline_clears_timer(hass):
    """F-RESIDUAL-TOPUP R7: the level-driven stop stays PRIMARY — a plan-driven
    OFF before the frozen deadline (target SOC reached early) still switches the
    load off and clears the deadline + one-shot timer."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=True)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    await coordinator._execute_load_switching([(sub_id, data, True, False, 0.5)])
    assert sub_id in coordinator._load_run_deadline
    assert sub_id in coordinator._load_off_timer
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    await coordinator._execute_load_switching([(sub_id, data, False, True, 0.0)])
    assert sub_id not in coordinator._load_run_deadline
    assert sub_id not in coordinator._load_off_timer


async def test_rec_only_energy_limited_active_flips_at_deadline(hass):
    """F-RESIDUAL-TOPUP R9: a recommendation-only ENERGY-LIMITED load also gets
    its published `active` capped by the frozen sub-hour deadline (before this
    fix the recommendation-deadline machinery skipped energy-limited loads)."""
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=True, with_control_switch=False, min_runtime_min=30
    )
    plan = LoadPlan(
        load_id=sub_id, schedule=(True,), planned_energy_wh=0.0, run_hours=(0.5,)
    )
    now = dt_util.utcnow()
    coordinator._maintain_recommendation_deadline(sub_id, data, plan, now, (1.0,))
    assert sub_id in coordinator._load_run_deadline  # anchored despite energy_limited
    assert coordinator._effective_load_active(plan, now) is True
    after = coordinator._load_run_deadline[sub_id] + timedelta(seconds=1)
    assert coordinator._effective_load_active(plan, after) is False  # capped
    coordinator._cancel_off_timer(sub_id)


async def test_off_clears_deadline_and_timer(hass):
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    await coordinator._execute_load_switching([(sub_id, data, True, False, 0.5)])
    assert sub_id in coordinator._load_run_deadline
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    await coordinator._execute_load_switching([(sub_id, data, False, True, 0.0)])
    assert sub_id not in coordinator._load_run_deadline
    assert sub_id not in coordinator._load_off_timer


async def test_deadline_forces_off_when_plan_not_rebooked(hass):
    """Once the frozen deadline passes and THIS refresh's plan did NOT
    re-book the load, it is switched OFF (F-SUBHOUR R8; the re-booked case
    extends seamlessly instead — F-SEAMLESS-RUNS)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=False)
    # Hermetic executor test: detach the entity listener so no debounced
    # background refresh (real plan) interferes with the primed state.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    coordinator._load_charging_active[sub_id] = True
    coordinator._load_run_deadline[sub_id] = dt_util.utcnow() - timedelta(minutes=1)
    calls.clear()
    result = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(False,),
                planned_energy_wh=0.0,
                run_hours=(0.0,),
            )
        ]
    )
    await coordinator._apply_load_switching(result, dt_util.utcnow())
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls or ("turn_off", PLUG) in calls
    assert sub_id not in coordinator._load_run_deadline


async def test_deadline_extends_seamlessly_when_plan_rebooks(hass):
    """F-SEAMLESS-RUNS: at an expired deadline with a freshly re-booked
    contiguous run, the load keeps running — no OFF call, the deadline
    re-freezes at now + booked run, and NO dwell is stamped (min_off arms
    only on deliberate deactivations)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=False)
    # Hermetic executor test: detach the entity listener so no debounced
    # background refresh (real plan) interferes with the primed state.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    await hass.async_block_till_done()  # drain the debounced background refresh
    coordinator._load_charging_active[sub_id] = True
    now = dt_util.utcnow()
    coordinator._load_run_deadline[sub_id] = now - timedelta(minutes=1)
    calls.clear()
    rebooked = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )
    await coordinator._apply_load_switching(rebooked, now, (0.5,))
    await hass.async_block_till_done()
    assert calls == []  # no OFF/ON cycle at the boundary
    assert coordinator._load_charging_active[sub_id] is True
    new_deadline = coordinator._load_run_deadline[sub_id]
    assert 29.0 <= (new_deadline - now).total_seconds() / 60.0 <= 31.0
    assert sub_id not in coordinator._last_load_switch  # no dwell stamp
    coordinator._cancel_off_timer(sub_id)


async def test_extension_uses_booked_run_not_min_runtime(hass):
    """F-SEAMLESS-RUNS: the extension covers exactly the newly booked run —
    min_runtime is NOT re-applied as a floor (it was already served by the
    original run)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30
    )
    # Hermetic executor test: detach the entity listener so no debounced
    # background refresh (real plan) interferes with the primed state.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    await hass.async_block_till_done()  # drain the debounced background refresh
    coordinator._load_charging_active[sub_id] = True
    now = dt_util.utcnow()
    coordinator._load_run_deadline[sub_id] = now - timedelta(seconds=10)
    rebooked = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.2,),
            )
        ]
    )
    await coordinator._apply_load_switching(rebooked, now, (1.0,))
    await hass.async_block_till_done()
    new_deadline = coordinator._load_run_deadline[sub_id]
    assert 11.0 <= (new_deadline - now).total_seconds() / 60.0 <= 13.0  # 0.2 h
    coordinator._cancel_off_timer(sub_id)


async def test_energy_limited_supervisable_extends_seamlessly(hass):
    """F-SEAMLESS-RUNS headline case: an ENERGY-LIMITED load with control
    switch + readable SOC + readable power feedback and no G2 latch DOES
    extend seamlessly at the boundary — the fossibot charges through
    back-to-back quanta without the 30-min pauses."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=True)
    # Hermetic executor test: detach the entity listener so no debounced
    # background refresh (real plan) interferes with the primed state.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(FOSSI_SOC, "40", {"unit_of_measurement": "%"})
    hass.states.async_set(POWER_FEEDBACK, "505")
    await hass.async_block_till_done()  # drain the debounced background refresh
    coordinator._load_charging_active[sub_id] = True
    now = dt_util.utcnow()
    coordinator._load_run_deadline[sub_id] = now - timedelta(minutes=1)
    calls.clear()
    rebooked = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )
    await coordinator._apply_load_switching(rebooked, now, (0.5,))
    await hass.async_block_till_done()
    assert calls == []  # no OFF/ON cycle
    assert coordinator._load_charging_active[sub_id] is True
    assert coordinator._load_run_deadline[sub_id] > now
    coordinator._cancel_off_timer(sub_id)


async def test_energy_limited_unreadable_sensor_never_extends(hass):
    """F-SEAMLESS-RUNS eligibility (review hardening): entities merely
    CONFIGURED are not enough — during a sensor outage G2 gathers no
    evidence, so the extension must be denied and the R7/R8 cap forces
    the OFF."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=True)
    # Hermetic executor test: detach the entity listener so no debounced
    # background refresh (real plan) interferes with the primed state.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(FOSSI_SOC, "unavailable")  # sensor outage
    hass.states.async_set(POWER_FEEDBACK, "505")
    await hass.async_block_till_done()  # drain the debounced background refresh
    coordinator._load_charging_active[sub_id] = True
    now = dt_util.utcnow()
    coordinator._load_run_deadline[sub_id] = now - timedelta(minutes=1)
    calls.clear()
    rebooked = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )
    await coordinator._apply_load_switching(rebooked, now, (0.5,))
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls or ("turn_off", PLUG) in calls
    assert sub_id not in coordinator._load_run_deadline


async def test_energy_limited_without_power_sensor_never_extends(hass):
    """F-SEAMLESS-RUNS eligibility: an energy-limited load WITHOUT a power
    feedback sensor is G2-unsupervisable — the R7/R8 cap stays, no
    extension, forced OFF at the deadline."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=True, power_entity=None
    )
    # Hermetic executor test: detach the entity listener so no debounced
    # background refresh (real plan) interferes with the primed state.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    await hass.async_block_till_done()  # drain the debounced background refresh
    coordinator._load_charging_active[sub_id] = True
    now = dt_util.utcnow()
    coordinator._load_run_deadline[sub_id] = now - timedelta(minutes=1)
    calls.clear()
    rebooked = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )
    await coordinator._apply_load_switching(rebooked, now, (0.5,))
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls or ("turn_off", PLUG) in calls
    assert sub_id not in coordinator._load_run_deadline


async def test_g4_wins_over_extension(hass):
    """G4 ordering: an active floor guard forces OFF even when the plan
    re-booked a contiguous run at the expired deadline."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=False)
    # Hermetic executor test: detach the entity listener so no debounced
    # background refresh (real plan) interferes with the primed state.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set("sensor.test_soc", "19", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()  # drain the debounced background refresh
    coordinator._load_charging_active[sub_id] = True
    coordinator._floor_guard_active = True
    now = dt_util.utcnow()
    coordinator._load_run_deadline[sub_id] = now - timedelta(minutes=1)
    calls.clear()
    rebooked = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )
    await coordinator._apply_load_switching(rebooked, now, (0.5,))
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls or ("turn_off", PLUG) in calls


async def test_min_off_dwell_blocks_re_on(hass):
    """After a switch-off, the minimum OFF time blocks an immediate re-on even
    when the plan wants the load on (F-SUBHOUR R14)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=45
    )
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    coordinator._load_charging_active[sub_id] = False
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=10)  # < 45
    calls.clear()
    result = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )
    await coordinator._apply_load_switching(result, now)
    await hass.async_block_till_done()
    assert calls == []  # min_off dwell blocked the re-on
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=46)  # >= 45
    await coordinator._apply_load_switching(result, now)
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls or ("turn_on", ENABLE) in calls
    coordinator._cancel_off_timer(sub_id)  # the successful on armed a timer


async def test_recommendation_only_load_active_flips_at_deadline(hass):
    """F-SUBHOUR R12: a recommendation-only load (no control switch) gets its
    published `active` capped by the frozen sub-hour deadline, so an operator's
    automation stops it instead of running the whole hour (no over-delivery)."""
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(
        hass, calls, energy_limited=False, with_control_switch=False, min_runtime_min=30
    )
    plan = LoadPlan(
        load_id=sub_id, schedule=(True,), planned_energy_wh=0.0, run_hours=(0.5,)
    )
    now = dt_util.utcnow()
    coordinator._maintain_recommendation_deadline(sub_id, data, plan, now, (1.0,))
    assert sub_id in coordinator._load_run_deadline  # anchored on first-active
    assert coordinator._effective_load_active(plan, now) is True
    after = coordinator._load_run_deadline[sub_id] + timedelta(seconds=1)
    assert coordinator._effective_load_active(plan, after) is False  # capped
    # plan goes inactive -> deadline cleared so a later window can re-anchor
    off_plan = LoadPlan(
        load_id=sub_id, schedule=(False,), planned_energy_wh=0.0, run_hours=(0.0,)
    )
    coordinator._maintain_recommendation_deadline(sub_id, data, off_plan, after, (1.0,))
    assert sub_id not in coordinator._load_run_deadline
    coordinator._cancel_off_timer(sub_id)


async def test_rec_only_seamless_published_active_never_dips(hass):
    """F-SEAMLESS-RUNS (supersedes the FIX-5 duty-cycle for eligible loads):
    a recommendation-only CONTINUOUS load whose plan stays active across a
    quantum boundary re-anchors IMMEDIATELY at the expired deadline — the
    published `active` the operator's automation follows never dips."""
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    coordinator, sub_id, data = await _setup(
        hass,
        [],
        energy_limited=False,
        with_control_switch=False,
        min_runtime_min=30,
        min_off_min=30,
    )
    plan = LoadPlan(
        load_id=sub_id,
        schedule=(True,) * 4,
        planned_energy_wh=1600.0,
        run_hours=(1.0,) * 4,
    )
    durations = (1.0,) * 4
    now = dt_util.utcnow()

    coordinator._maintain_recommendation_deadline(sub_id, data, plan, now, durations)
    d0 = coordinator._load_run_deadline[sub_id]
    assert coordinator._effective_load_active(plan, now) is True

    # At the expired boundary the maintain call re-anchors right away —
    # after the cycle the published active reads True again (no dip).
    t1 = d0 + timedelta(seconds=30)
    coordinator._maintain_recommendation_deadline(sub_id, data, plan, t1, durations)
    assert coordinator._load_run_deadline[sub_id] > d0
    assert coordinator._effective_load_active(plan, t1) is True
    coordinator._cancel_off_timer(sub_id)


async def test_rec_only_energy_limited_keeps_duty_cycle(hass):
    """FIX-5 fallback preserved: a recommendation-only ENERGY-LIMITED load is
    G2-unsupervisable and extension-INELIGIBLE — at the expired deadline the
    published `active` dips and re-anchors only after the min_off dwell
    (the F-RESIDUAL-TOPUP R9 duty-cycle cap)."""
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    coordinator, sub_id, data = await _setup(
        hass,
        [],
        energy_limited=True,
        with_control_switch=False,
        min_runtime_min=30,
        min_off_min=30,
    )
    plan = LoadPlan(
        load_id=sub_id,
        schedule=(True,) * 4,
        planned_energy_wh=1600.0,
        run_hours=(1.0,) * 4,
    )
    durations = (1.0,) * 4
    now = dt_util.utcnow()

    coordinator._maintain_recommendation_deadline(sub_id, data, plan, now, durations)
    d0 = coordinator._load_run_deadline[sub_id]
    assert coordinator._effective_load_active(plan, now) is True

    # Past the deadline, before min_off: wedged OFF, deadline unchanged.
    t1 = d0 + timedelta(minutes=1)
    coordinator._maintain_recommendation_deadline(sub_id, data, plan, t1, durations)
    assert coordinator._load_run_deadline[sub_id] == d0
    assert coordinator._effective_load_active(plan, t1) is False

    # After min_off: re-anchored (duty cycle, not a permanent wedge).
    t2 = d0 + timedelta(minutes=31)
    coordinator._maintain_recommendation_deadline(sub_id, data, plan, t2, durations)
    assert coordinator._load_run_deadline[sub_id] > d0
    assert coordinator._effective_load_active(plan, t2) is True
    coordinator._cancel_off_timer(sub_id)


async def test_runtime_counter_rec_only_capped_by_deadline(hass):
    """FIX-12: a recommendation-only load's runtime counter follows the
    DEADLINE-CAPPED published active, not the raw plan flag — so a night block does
    not over-credit runtime while the published active is capped off between the
    deadline and its re-anchor."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _ = await _setup(
        hass, [], energy_limited=False, with_control_switch=False, power_entity=None
    )
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()
    assert sub_id not in coordinator._load_charging_active  # recommendation-only
    coordinator._load_plan_active[sub_id] = True  # BM recommends it active

    t0 = dt_util.now()
    # Deadline already expired -> published active capped OFF -> NOT counted.
    coordinator._load_run_deadline[sub_id] = t0 - timedelta(minutes=1)
    coordinator._update_load_runtime(t0)
    coordinator._update_load_runtime(t0 + timedelta(minutes=5))
    assert coordinator.load_runtime_minutes(sub_id) == 0.0  # no over-credit

    # Deadline in the future -> published active True -> counts normally.
    coordinator._load_run_deadline[sub_id] = t0 + timedelta(hours=1)
    coordinator._update_load_runtime(t0 + timedelta(minutes=6))  # arms the cursor
    coordinator._update_load_runtime(t0 + timedelta(minutes=9))  # +3 min
    assert abs(coordinator.load_runtime_minutes(sub_id) - 3.0) < 0.01


async def test_load_control_switch_gates_availability(hass):
    """v0.7.17: the per-load 'BM control' switch off -> the load is held
    unavailable (planner drops it), on -> available again; state is persisted."""
    call_log = []
    coordinator, sub_id, _ = await _setup(hass, call_log)

    assert coordinator.load_bm_enabled(sub_id) is True  # default: BM controls it
    states = {s.load_id: s for s in coordinator._get_load_states()}
    assert states[sub_id].available is True

    coordinator.set_load_enabled(sub_id, False)
    assert coordinator.load_bm_enabled(sub_id) is False
    states = {s.load_id: s for s in coordinator._get_load_states()}
    assert states[sub_id].available is False  # held unavailable -> planner drops it
    assert coordinator._persistent_payload()["load_bm_enabled"][sub_id] is False

    coordinator.set_load_enabled(sub_id, True)
    states = {s.load_id: s for s in coordinator._get_load_states()}
    assert states[sub_id].available is True


async def test_faulted_cascade_load_is_removed_from_effective_plan(hass, monkeypatch):
    coordinator, sub_id, _ = await _setup(hass, [])
    monkeypatch.setattr(
        coordinator.cascade_manager,
        "planning_blocked_load_ids",
        lambda: {sub_id},
    )

    states = {state.load_id: state for state in coordinator._get_load_states()}

    assert states[sub_id].available is False


async def test_load_control_switch_entity_created_and_toggles(hass):
    """The switch entity exists per load, defaults on, and toggling it drives
    the coordinator flag."""
    from homeassistant.helpers import entity_registry as er

    call_log = []
    coordinator, sub_id, _ = await _setup(hass, call_log)
    entry_id = coordinator.entry.entry_id
    eid = er.async_get(hass).async_get_entity_id(
        "switch", DOMAIN, f"{entry_id}_load_control_{sub_id}"
    )
    assert eid is not None
    assert hass.states.get(eid).state == "on"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": eid}, blocking=True
    )
    await hass.async_block_till_done()
    assert coordinator.load_bm_enabled(sub_id) is False
    assert hass.states.get(eid).state == "off"

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": eid}, blocking=True
    )
    await hass.async_block_till_done()
    assert coordinator.load_bm_enabled(sub_id) is True
    assert hass.states.get(eid).state == "on"


# ---------------------------------------------------------------------------
# v0.7.18: real active-runtime counter + reset button
# ---------------------------------------------------------------------------


async def test_runtime_counter_accumulates_real_active_minutes(hass):
    """The counter adds the elapsed time between ticks while the load really
    draws power (> LOAD_RUNTIME_MIN_W), captures the final partial on the off
    transition, and does not advance while idle (v0.7.18)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, calls)
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()

    t0 = dt_util.now()
    hass.states.async_set(POWER_FEEDBACK, "300")  # > 5 W -> running
    coordinator._update_load_runtime(t0)  # first tick only arms the cursor
    assert coordinator.load_runtime_minutes(sub_id) == 0.0

    coordinator._update_load_runtime(t0 + timedelta(minutes=5))  # +5 min
    assert abs(coordinator.load_runtime_minutes(sub_id) - 5.0) < 0.01

    hass.states.async_set(POWER_FEEDBACK, "1")  # < 5 W -> stops
    coordinator._update_load_runtime(t0 + timedelta(minutes=7))  # final +2 min
    assert abs(coordinator.load_runtime_minutes(sub_id) - 7.0) < 0.01

    coordinator._update_load_runtime(t0 + timedelta(minutes=30))  # idle: no change
    assert abs(coordinator.load_runtime_minutes(sub_id) - 7.0) < 0.01


async def test_runtime_counter_caps_restart_gap(hass):
    """A gap longer than the tick cap (e.g. HA down mid-run) adds nothing, so
    downtime can never inflate the counter; normal ticks resume after it."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, calls)
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()

    t0 = dt_util.now()
    hass.states.async_set(POWER_FEEDBACK, "300")
    coordinator._update_load_runtime(t0)  # arm cursor
    coordinator._update_load_runtime(t0 + timedelta(hours=2))  # > 900 s cap: dropped
    assert coordinator.load_runtime_minutes(sub_id) == 0.0
    coordinator._update_load_runtime(t0 + timedelta(hours=2, minutes=5))  # +5 min
    assert abs(coordinator.load_runtime_minutes(sub_id) - 5.0) < 0.01


async def test_runtime_counter_reset(hass):
    """Reset zeroes the counter and, for a run still in progress, restarts the
    cursor so only post-reset time counts."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, calls)
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()

    t0 = dt_util.now()
    hass.states.async_set(POWER_FEEDBACK, "300")
    coordinator._update_load_runtime(t0)
    coordinator._update_load_runtime(t0 + timedelta(minutes=10))
    assert abs(coordinator.load_runtime_minutes(sub_id) - 10.0) < 0.01

    await coordinator.reset_load_runtime(sub_id)
    assert coordinator.load_runtime_minutes(sub_id) == 0.0
    # In-progress run kept its cursor -> resumes counting from the reset moment.
    assert sub_id in coordinator._load_run_since
    tr = coordinator._load_run_since[sub_id]
    coordinator._update_load_runtime(tr + timedelta(minutes=3))
    assert abs(coordinator.load_runtime_minutes(sub_id) - 3.0) < 0.01


async def test_runtime_counter_persists_across_restart(hass):
    """Accumulated seconds and the in-progress cursor survive a restart."""
    from homeassistant.helpers.storage import Store
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, calls)
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()

    t0 = dt_util.now()
    hass.states.async_set(POWER_FEEDBACK, "300")
    coordinator._update_load_runtime(t0)
    coordinator._update_load_runtime(t0 + timedelta(minutes=8))
    assert abs(coordinator.load_runtime_minutes(sub_id) - 8.0) < 0.01

    captured: dict = {}
    coordinator._store.async_delay_save = lambda f, _d: captured.update(f())
    coordinator._save_persistent_state()
    assert captured["load_runtime_seconds"][sub_id] > 470  # ~480 s
    assert "load_run_since" not in captured  # cursor deliberately NOT persisted

    await coordinator._store.async_save(captured)
    # A restart creates a new coordinator. The old instance can receive fresh
    # power events while the archive worker is awaited; that is observation,
    # not restoration of a persisted cursor.
    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator

    restored = BatteryManagerCoordinator(hass, coordinator.entry)
    restored._store = Store(hass, coordinator._store.version, coordinator._store.key)
    try:
        await restored.async_load_persistent_state()
        assert abs(restored.load_runtime_minutes(sub_id) - 8.0) < 0.01
        assert sub_id not in restored._load_run_since
    finally:
        restored.cleanup()


async def test_runtime_counter_uses_charging_state_without_power_sensor(hass):
    """When the power-feedback sensor is unavailable, the counter follows BM's
    own charging state instead."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, calls)
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()

    hass.states.async_set(POWER_FEEDBACK, "unavailable")  # feedback down -> fallback
    coordinator._load_charging_active[sub_id] = True
    t0 = dt_util.now()
    coordinator._update_load_runtime(t0)
    coordinator._update_load_runtime(t0 + timedelta(minutes=6))
    assert abs(coordinator.load_runtime_minutes(sub_id) - 6.0) < 0.01

    coordinator._load_charging_active[sub_id] = False
    coordinator._update_load_runtime(t0 + timedelta(minutes=9))  # final +3 min
    assert abs(coordinator.load_runtime_minutes(sub_id) - 9.0) < 0.01
    coordinator._update_load_runtime(t0 + timedelta(minutes=20))  # idle: no change
    assert abs(coordinator.load_runtime_minutes(sub_id) - 9.0) < 0.01


async def test_runtime_sensor_and_reset_button_entities(hass):
    """A runtime sensor (minutes) and a reset button are created per load; the
    sensor reflects the counter and the button zeroes it."""
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, calls)
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()
    entry_id = coordinator.entry.entry_id
    reg = er.async_get(hass)
    sensor_eid = reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_load_runtime_{sub_id}"
    )
    button_eid = reg.async_get_entity_id(
        "button", DOMAIN, f"{entry_id}_load_runtime_reset_{sub_id}"
    )
    assert sensor_eid is not None
    assert button_eid is not None

    t0 = dt_util.now()
    hass.states.async_set(POWER_FEEDBACK, "300")
    coordinator._update_load_runtime(t0)
    coordinator._update_load_runtime(t0 + timedelta(minutes=12))
    coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert float(hass.states.get(sensor_eid).state) == 12.0

    await hass.services.async_call(
        "button", "press", {"entity_id": button_eid}, blocking=True
    )
    await hass.async_block_till_done()
    assert coordinator.load_runtime_minutes(sub_id) == 0.0
    assert float(hass.states.get(sensor_eid).state) == 0.0


async def test_runtime_counter_recommendation_only_load_counts(hass):
    """Fix: a recommendation-only load (no control switch, no power sensor) has
    no charging state, so the counter must fall back to BM's published
    plan-active recommendation instead of staying stuck at 0 forever."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(
        hass, calls, with_control_switch=False, power_entity=None
    )
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()
    assert sub_id not in coordinator._load_charging_active  # recommendation-only

    coordinator._load_plan_active[sub_id] = True  # BM recommends it active
    t0 = dt_util.now()
    coordinator._update_load_runtime(t0)
    coordinator._update_load_runtime(t0 + timedelta(minutes=7))
    assert abs(coordinator.load_runtime_minutes(sub_id) - 7.0) < 0.01

    coordinator._load_plan_active[sub_id] = False  # recommendation ends
    coordinator._update_load_runtime(t0 + timedelta(minutes=10))  # final +3 min
    assert abs(coordinator.load_runtime_minutes(sub_id) - 10.0) < 0.01


async def test_runtime_counter_restart_does_not_credit_downtime(hass):
    """A restart must not credit the downtime gap as runtime: the tick cursor is
    not persisted, so the first post-restart tick only re-arms — even if the load
    stopped while HA was down, no phantom minutes are added."""
    from homeassistant.helpers.storage import Store
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, calls)
    coordinator._load_runtime_seconds.clear()
    coordinator._load_run_since.clear()

    t0 = dt_util.now()
    hass.states.async_set(POWER_FEEDBACK, "300")
    coordinator._update_load_runtime(t0)
    coordinator._update_load_runtime(t0 + timedelta(minutes=5))  # 5 min banked
    assert abs(coordinator.load_runtime_minutes(sub_id) - 5.0) < 0.01

    # Persist and simulate a restart with a fresh Store.
    captured: dict = {}
    coordinator._store.async_delay_save = lambda f, _d: captured.update(f())
    coordinator._save_persistent_state()
    await coordinator._store.async_save(captured)
    # A real restart has a fresh coordinator without the old instance's power
    # subscriptions. Those can legitimately re-arm its cursor during worker IO.
    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator

    restored = BatteryManagerCoordinator(hass, coordinator.entry)
    restored._store = Store(hass, coordinator._store.version, coordinator._store.key)
    try:
        await restored.async_load_persistent_state()
        assert abs(restored.load_runtime_minutes(sub_id) - 5.0) < 0.01
        assert sub_id not in restored._load_run_since  # cursor not restored

        # HA was down 8 min and the load is OFF now: the first tick must not add it.
        hass.states.async_set(POWER_FEEDBACK, "1")  # < 5 W -> stopped
        restored._update_load_runtime(t0 + timedelta(minutes=13))
        assert abs(restored.load_runtime_minutes(sub_id) - 5.0) < 0.01  # no phantom
    finally:
        restored.cleanup()


async def test_load_control_switch_state_survives_restart(hass):
    """v0.7.17: the BM-control flag round-trips through the Store, so a paused
    load stays paused across a restart (the restore path is load-bearing — the
    CHANGELOG promises the state is persisted)."""
    from homeassistant.helpers.storage import Store

    call_log: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, call_log)
    coordinator.set_load_enabled(sub_id, False)

    captured: dict = {}
    coordinator._store.async_delay_save = lambda f, _d: captured.update(f())
    coordinator._save_persistent_state()
    assert captured["load_bm_enabled"][sub_id] is False

    await coordinator._store.async_save(captured)
    coordinator._load_bm_enabled.clear()
    coordinator._store = Store(hass, coordinator._store.version, coordinator._store.key)
    await coordinator.async_load_persistent_state()
    assert coordinator.load_bm_enabled(sub_id) is False  # restored, still paused


async def test_removing_load_subentry_cleans_up_its_entities(hass):
    """v0.7.19: per-load entities are scoped to their subentry (config_subentry_id),
    so removing the load subentry removes ALL its entity-registry rows
    automatically; the shared device's config-entry-level entities survive."""
    from homeassistant.helpers import entity_registry as er

    call_log: list[tuple[str, str]] = []
    coordinator, sub_id, _ = await _setup(hass, call_log)
    entry = coordinator.entry
    reg = er.async_get(hass)

    # All seven per-load entities exist and are scoped to the load subentry.
    expected = [
        ("binary_sensor", f"load_{sub_id}"),
        ("binary_sensor", f"load_power_warning_{sub_id}"),
        ("switch", f"load_control_{sub_id}"),
        ("sensor", f"load_runtime_{sub_id}"),
        ("sensor", f"load_planning_power_{sub_id}"),
        ("button", f"load_runtime_reset_{sub_id}"),
        ("button", f"load_power_calibrate_{sub_id}"),
    ]
    eids = {}
    for platform, key in expected:
        eid = reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}")
        assert eid is not None, f"{key} not created"
        assert reg.async_get(eid).config_subentry_id == sub_id, f"{key} not scoped"
        eids[key] = eid

    # Config-entry-level entities stay at subentry None (not scoped to the load).
    base_eids = [
        e.entity_id
        for e in er.async_entries_for_config_entry(reg, entry.entry_id)
        if e.config_subentry_id is None
    ]
    assert base_eids  # e.g. the main SOC/threshold sensors, vacation switch

    # Remove the load subentry -> HA clears exactly its subentry-scoped rows.
    hass.config_entries.async_remove_subentry(entry, sub_id)
    await hass.async_block_till_done()

    for key, eid in eids.items():
        assert reg.async_get(eid) is None, f"{key} should be removed with the load"
    assert [
        e
        for e in er.async_entries_for_config_entry(reg, entry.entry_id)
        if e.config_subentry_id == sub_id
    ] == []
    # Config-entry-level entities untouched (shared device survives).
    for eid in base_eids:
        assert reg.async_get(eid) is not None


async def test_setup_rehomes_legacy_unscoped_entity(hass):
    """Migration: an entity left at config_subentry_id=None by a pre-v0.7.19
    install is re-homed to its load subentry on the next setup — updated in
    place (same entity_id, no duplicate), so live installs migrate transparently."""
    from homeassistant.helpers import entity_registry as er

    coordinator, sub_id, _ = await _setup(hass, [])
    entry = coordinator.entry
    reg = er.async_get(hass)
    unique_id = f"{entry.entry_id}_load_runtime_{sub_id}"
    eid = reg.async_get_entity_id("sensor", DOMAIN, unique_id)
    assert eid and reg.async_get(eid).config_subentry_id == sub_id

    # Simulate the old, unscoped state.
    reg.async_update_entity(eid, config_subentry_id=None)
    assert reg.async_get(eid).config_subentry_id is None

    # Reload -> the platform re-adds with config_subentry_id -> row re-homed.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert reg.async_get_entity_id("sensor", DOMAIN, unique_id) == eid  # same row
    assert reg.async_get(eid).config_subentry_id == sub_id  # re-homed
    matches = [
        e
        for e in er.async_entries_for_config_entry(reg, entry.entry_id)
        if e.unique_id == unique_id
    ]
    assert len(matches) == 1  # no duplicate created


async def test_appliance_window_removed_when_opportunistic_disabled(hass):
    """v0.7.19: subentry-scoping auto-removes on subentry deletion, but toggling
    an appliance's 'opportunistic' OFF (subentry kept) must still drop its stale
    start-window entity — mirrors the load power-warning cleanup."""
    from homeassistant.config_entries import ConfigSubentryData
    from homeassistant.helpers import entity_registry as er

    from custom_components.battery_manager.const import (
        CONF_APPLIANCE_DETECTION_ENTITY,
        CONF_APPLIANCE_OPPORTUNISTIC,
        CONF_APPLIANCE_POWER_THRESHOLD_W,
        CONF_APPLIANCE_RUN_DURATION_H,
        CONF_APPLIANCE_RUN_ENERGY_WH,
        SUBENTRY_TYPE_APPLIANCE,
    )

    hass.states.async_set(
        "sensor.test_soc", "55", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    hass.states.async_set("sensor.pv_today", "10.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_tomorrow", "12.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.pv_day_after", "8.0", {"unit_of_measurement": "kWh"})
    hass.states.async_set("sensor.dw_power", "0")

    appliance_data = {
        CONF_APPLIANCE_DETECTION_ENTITY: "sensor.dw_power",
        CONF_APPLIANCE_POWER_THRESHOLD_W: 20.0,
        CONF_APPLIANCE_RUN_ENERGY_WH: 1000.0,
        CONF_APPLIANCE_RUN_DURATION_H: 2.0,
        CONF_APPLIANCE_OPPORTUNISTIC: True,
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=BASE_DATA,
        title="Battery Manager",
        version=2,
        subentries_data=[
            ConfigSubentryData(
                data=appliance_data,
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    reg = er.async_get(hass)
    sub_id = next(iter(entry.subentries))
    uid = f"{entry.entry_id}_appliance_{sub_id}"
    eid = reg.async_get_entity_id("binary_sensor", DOMAIN, uid)
    assert eid is not None  # created while opportunistic
    assert reg.async_get(eid).config_subentry_id == sub_id  # scoped

    # Toggle opportunistic OFF (subentry kept) and reload.
    hass.config_entries.async_update_subentry(
        entry,
        entry.subentries[sub_id],
        data={**appliance_data, CONF_APPLIANCE_OPPORTUNISTIC: False},
    )
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get_entity_id("binary_sensor", DOMAIN, uid) is None  # dropped


# ---------------------------------------------------------------------------
# F-PREDRAIN T9: contiguous night-block execution via the frozen deadline
# (docs/F-PREDRAIN.md §5). A pre-drain "make room" run is a multi-hour
# contiguous block for a continuous load; the F-SUBHOUR executor must deliver
# exactly the planned hours, ignore a mid-run plan extension, and honour the
# split dwell (min_runtime on OFF, min_off on re-on).
# ---------------------------------------------------------------------------


def _night_plan(sub_id, hours):
    """A LoadPlan for a `hours`-slot contiguous run from slot 0."""
    from custom_components.battery_manager.core.model import LoadPlan

    return LoadPlan(
        load_id=sub_id,
        schedule=(True,) * hours,
        planned_energy_wh=400.0 * hours,
        run_hours=(1.0,) * hours,
    )


async def test_night_block_runs_exactly_planned_hours_then_force_off(hass):
    """A contiguous booking extends the initial three-hour run without an OFF.
    The next expired deadline without a new booking forces OFF (F-SEAMLESS-RUNS).
    """
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=30
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    now = dt_util.utcnow()
    durations = (1.0, 1.0, 1.0)
    result = SimpleNamespace(load_plans=[_night_plan(sub_id, 3)])

    # ON edge: the 3 h block freezes a +180 min off-deadline.
    await coordinator._apply_load_switching(result, now, durations)
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls
    off_at = coordinator._load_run_deadline[sub_id]
    assert 179.0 <= (off_at - now).total_seconds() / 60.0 <= 181.0
    assert coordinator._load_charging_active[sub_id] is True

    # Just before the deadline the plan still wants it on: no premature off.
    calls.clear()
    await coordinator._apply_load_switching(
        result, now + timedelta(minutes=179), durations
    )
    await hass.async_block_till_done()
    assert calls == []
    assert coordinator._load_charging_active[sub_id] is True

    # Past the deadline with the plan STILL booking a contiguous run: the
    # run extends seamlessly (F-SEAMLESS-RUNS) — no OFF, fresh deadline.
    calls.clear()
    t_ext = off_at + timedelta(minutes=1)
    await coordinator._apply_load_switching(result, t_ext, durations)
    await hass.async_block_till_done()
    assert calls == []
    assert coordinator._load_run_deadline[sub_id] > off_at

    # Past the deadline WITHOUT a re-booked run: forced off (R8 kept).
    inactive = _inactive_result(sub_id)
    calls.clear()
    t_off = coordinator._load_run_deadline[sub_id] + timedelta(minutes=1)
    await coordinator._apply_load_switching(inactive, t_off, durations)
    await hass.async_block_till_done()
    assert ("turn_off", PLUG) in calls or ("turn_off", ENABLE) in calls
    assert sub_id not in coordinator._load_run_deadline
    coordinator._cancel_off_timer(sub_id)


async def test_extended_plan_extends_at_deadline_and_min_off_after_real_off(
    hass, monkeypatch
):
    """(b, F-SEAMLESS-RUNS revision of F-PREDRAIN §5 T9b) A mid-run plan
    extension must not move the frozen deadline (no endless run) — but AT
    the deadline a still-booked plan now extends seamlessly instead of
    force-offing. A real deactivation then switches off and arms min_off,
    which blocks the immediate re-on."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=45
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    now = dt_util.utcnow()
    durations = (1.0,) * 6

    # ON edge with a 2 h block: deadline at +120 min.
    await coordinator._apply_load_switching(
        SimpleNamespace(load_plans=[_night_plan(sub_id, 2)]), now, durations
    )
    await hass.async_block_till_done()
    off_at = coordinator._load_run_deadline[sub_id]
    assert 119.0 <= (off_at - now).total_seconds() / 60.0 <= 121.0

    # Plan extends to 4 h MID-RUN: the frozen deadline must NOT move.
    extended = SimpleNamespace(load_plans=[_night_plan(sub_id, 4)])
    calls.clear()
    await coordinator._apply_load_switching(
        extended, now + timedelta(minutes=60), durations
    )
    await hass.async_block_till_done()
    assert coordinator._load_run_deadline[sub_id] == off_at  # unchanged
    assert calls == []  # still running, no switch

    # AT the (expired) deadline the extended plan is a re-booking: the run
    # continues seamlessly with a fresh deadline, no OFF, and no NEW dwell
    # stamp (the ON-edge stamp from the run start stays untouched).
    stamp_before = coordinator._last_load_switch.get(sub_id)
    off_now = off_at + timedelta(minutes=1)
    calls.clear()
    await coordinator._apply_load_switching(extended, off_now, durations)
    await hass.async_block_till_done()
    assert calls == []
    assert coordinator._load_run_deadline[sub_id] > off_at
    assert coordinator._last_load_switch.get(sub_id) == stamp_before

    # A REAL deactivation (plan off) switches off and stamps the dwell.
    inactive = _inactive_result(sub_id)
    calls.clear()
    monkeypatch.setattr(dt_util, "now", lambda: off_now + timedelta(minutes=5))
    await coordinator._apply_load_switching(
        inactive, off_now + timedelta(minutes=5), durations
    )
    await hass.async_block_till_done()
    assert ("turn_off", PLUG) in calls or ("turn_off", ENABLE) in calls

    # min_off (45) blocks the immediate re-on even though the plan wants on.
    t_off = off_now + timedelta(minutes=5)
    calls.clear()
    await coordinator._apply_load_switching(
        extended, t_off + timedelta(minutes=10), durations
    )
    await hass.async_block_till_done()
    assert calls == []

    # After the min_off dwell elapses the re-on is allowed.
    calls.clear()
    await coordinator._apply_load_switching(
        extended, t_off + timedelta(minutes=46), durations
    )
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls or ("turn_on", ENABLE) in calls
    coordinator._cancel_off_timer(sub_id)


async def test_plan_flap_does_not_switch_off_before_min_runtime(hass):
    """(c) A plan-inactive flap shortly after the block starts must NOT switch the
    load off before its minimum ON time (min_runtime) has elapsed; once it has, a
    still-inactive plan does switch it off (F-PREDRAIN §5 T9c / F-SUBHOUR R14)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=30
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    now = dt_util.utcnow()
    durations = (1.0, 1.0, 1.0)

    # Start the 3 h block.
    await coordinator._apply_load_switching(
        SimpleNamespace(load_plans=[_night_plan(sub_id, 3)]), now, durations
    )
    await hass.async_block_till_done()
    assert coordinator._load_charging_active[sub_id] is True

    # Build the "plan inactive" result explicitly (frozen dataclass -> new one).
    from custom_components.battery_manager.core.model import LoadPlan

    inactive = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(False,),
                planned_energy_wh=0.0,
                run_hours=(0.0,),
            )
        ]
    )

    # Flap inactive 10 min in (< min_runtime 30): must NOT switch off.
    calls.clear()
    await coordinator._apply_load_switching(
        inactive, now + timedelta(minutes=10), durations
    )
    await hass.async_block_till_done()
    assert calls == []
    assert coordinator._load_charging_active[sub_id] is True

    # After min_runtime, a still-inactive plan switches it off.
    calls.clear()
    await coordinator._apply_load_switching(
        inactive, now + timedelta(minutes=31), durations
    )
    await hass.async_block_till_done()
    assert ("turn_off", PLUG) in calls or ("turn_off", ENABLE) in calls
    coordinator._cancel_off_timer(sub_id)


# ---------------------------------------------------------------------------
# F-EXECUTOR-GUARDS G4 — floor guard (operator rule 2026-07-18): "Wenn der
# Inverter aus ist oder der SOC 20 % erreicht, dürfen Zusatzlasten nicht mehr
# angesteuert werden." Incident: a booked dehumidifier run stayed grid-fed
# for ~10 min at the 20 % floor because only the min_runtime dwell timed the
# OFF and no executor path checked SOC/inverter state.
# ---------------------------------------------------------------------------


async def test_floor_guard_forces_off_despite_min_runtime(hass):
    """G4: at the inverter floor a RUNNING load is forced off immediately —
    dwell-exempt — even while the plan still wants it on (inverts the
    plan-flap min_runtime hold for the guard case)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=30
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    now = dt_util.utcnow()
    durations = (1.0, 1.0, 1.0)
    active = SimpleNamespace(load_plans=[_night_plan(sub_id, 3)])

    await coordinator._apply_load_switching(active, now, durations)
    await hass.async_block_till_done()
    assert coordinator._load_charging_active[sub_id] is True

    # SOC hits the 20 % floor 10 min in (far below min_runtime 30): the
    # guard trips and the SAME still-active plan must now force the OFF.
    config = coordinator.build_system_config()
    assert coordinator._update_floor_guard(20.0, config) is True
    calls.clear()
    await coordinator._apply_load_switching(
        active, now + timedelta(minutes=10), durations
    )
    await hass.async_block_till_done()
    assert ("turn_off", PLUG) in calls or ("turn_off", ENABLE) in calls
    assert coordinator._load_charging_active[sub_id] is False
    coordinator._cancel_off_timer(sub_id)


async def test_floor_guard_blocks_switch_on(hass):
    """G4: while the guard is active no load is switched ON, however active
    the plan is."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, energy_limited=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    # Pin the house SOC below the floor so any BACKGROUND refresh triggered
    # by the entity events above keeps the guard tripped too (hermetic).
    hass.states.async_set("sensor.test_soc", "19", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()  # drain setup-cycle actuations
    calls.clear()  # assert only THIS test's switching below
    config = coordinator.build_system_config()
    assert coordinator._update_floor_guard(19.0, config) is True

    await coordinator._apply_load_switching(
        SimpleNamespace(load_plans=[_night_plan(sub_id, 3)]),
        dt_util.utcnow(),
        (1.0, 1.0, 1.0),
    )
    await hass.async_block_till_done()
    assert calls == []
    assert coordinator._load_charging_active.get(sub_id, False) is False


async def test_floor_guard_latch_and_release_hysteresis(hass):
    """G4 latch: trips AT the floor (20), holds through the release band
    (20.5), releases only at floor + hysteresis (21); once released it does
    not re-trip above the floor."""
    calls: list[tuple[str, str]] = []
    coordinator, _sub_id, _data = await _setup(hass, calls)
    config = coordinator.build_system_config()
    coordinator._inverter_recommendation = True
    coordinator._floor_guard_active = False  # released state

    assert coordinator._update_floor_guard(20.0, config) is True  # trip
    assert coordinator._update_floor_guard(20.5, config) is True  # latched
    assert coordinator._update_floor_guard(21.0, config) is False  # release
    assert coordinator._update_floor_guard(20.5, config) is False  # no re-trip
    assert coordinator._update_floor_guard(20.0, config) is True  # trip again


async def test_floor_guard_restart_inside_band_starts_latched(hass):
    """G4: after a restart (member None) a SOC inside the release band counts
    as latched — conservative until the SOC provably recovered."""
    calls: list[tuple[str, str]] = []
    coordinator, _sub_id, _data = await _setup(hass, calls)
    config = coordinator.build_system_config()
    coordinator._inverter_recommendation = True
    coordinator._floor_guard_active = None  # simulate the fresh-restart state
    assert coordinator._update_floor_guard(20.5, config) is True


async def test_floor_guard_trips_on_inverter_recommendation_off(hass):
    """G4 (F-MERGE-HYSTERESIS Part B): an inverter-recommendation OFF trips the
    guard when PV cannot cover the running surplus loads (a T*-driven shutdown
    then routes them to grid); recommendation back on with healthy SOC releases
    it. PV-gating matches the planner-G4 `_slot_serviceable` definition."""
    calls: list[tuple[str, str]] = []
    coordinator, _sub_id, _data = await _setup(hass, calls)
    config = coordinator.build_system_config()
    coordinator._floor_guard_active = False
    coordinator._inverter_recommendation = False
    # PV (100 W) below the running 410 W load -> grid-fed -> trips.
    assert coordinator._update_floor_guard(50.0, config, 100.0, 410.0) is True
    coordinator._inverter_recommendation = True
    assert coordinator._update_floor_guard(50.0, config, 100.0, 410.0) is False


async def test_floor_guard_rec_off_pv_covers_load_does_not_trip(hass):
    """G4 Part B: rec off but PV comfortably above the running surplus loads —
    the loads run PV-fed, so the rec-off branch must NOT trip (live 2026-07-24:
    PV ~1500 W vs a 410 W dehumidifier, forced off ~67 min by the old
    unconditional branch). The SOC floor branch stays sharp regardless of PV."""
    calls: list[tuple[str, str]] = []
    coordinator, _sub_id, _data = await _setup(hass, calls)
    config = coordinator.build_system_config()
    coordinator._floor_guard_active = False
    coordinator._inverter_recommendation = False
    # PV covers the running load -> not grid-fed -> no trip.
    assert coordinator._update_floor_guard(50.0, config, 1500.0, 410.0) is False
    # PV exactly equal counts as covered (strict `<`, planner-G4 parity).
    assert coordinator._update_floor_guard(50.0, config, 410.0, 410.0) is False
    # But at/below the inverter floor the guard trips regardless of PV.
    assert coordinator._update_floor_guard(20.0, config, 1500.0, 410.0) is True


async def test_floor_guard_warn_rate_limited(hass, caplog):
    """G4 Part C: the TRIPPED WARNING fires at most once per reason per 15 min;
    repeated same-reason trips within the window log at DEBUG so a flapping
    guard cannot spam the log (live 2026-07-24: 9 WARN in 37 min)."""
    import logging

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, _sub_id, _data = await _setup(hass, calls)
    config = coordinator.build_system_config()
    coordinator._inverter_recommendation = True

    def _tripped(level):
        return [
            r
            for r in caplog.records
            if r.levelno == level and "TRIPPED" in r.getMessage()
        ]

    t0 = dt_util.utcnow()
    with caplog.at_level(logging.DEBUG):
        # First trip (reason "soc") -> WARNING.
        coordinator._floor_guard_active = False
        assert coordinator._update_floor_guard(20.0, config, now=t0) is True
        assert len(_tripped(logging.WARNING)) == 1

        # Release, then re-trip 5 min later (same reason) -> DEBUG, no WARNING.
        caplog.clear()
        coordinator._update_floor_guard(30.0, config, now=t0 + timedelta(minutes=1))
        assert (
            coordinator._update_floor_guard(20.0, config, now=t0 + timedelta(minutes=5))
            is True
        )
        assert _tripped(logging.WARNING) == []
        assert len(_tripped(logging.DEBUG)) == 1

        # 16 min after the first WARNING the window has elapsed -> WARNING again.
        caplog.clear()
        coordinator._update_floor_guard(30.0, config, now=t0 + timedelta(minutes=6))
        assert (
            coordinator._update_floor_guard(
                20.0, config, now=t0 + timedelta(minutes=16)
            )
            is True
        )
        assert len(_tripped(logging.WARNING)) == 1


async def test_floor_guard_drops_queued_switch_on(hass):
    """G4 in-flight race: an ON action queued BEFORE the trip must not fire —
    _execute_load_switching re-checks the guard per action and drops it."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls, energy_limited=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    # Pin the house SOC below the floor: the drop-path's catch-up refresh
    # runs a REAL cycle, which must keep the guard tripped (hermetic).
    hass.states.async_set("sensor.test_soc", "19", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()  # drain setup-cycle actuations
    calls.clear()  # assert only the drop path below
    coordinator._floor_guard_active = True  # tripped after the action was queued
    await coordinator._execute_load_switching(
        [(sub_id, data, True, False, 1.0)], dt_util.utcnow()
    )
    await hass.async_block_till_done()
    assert not any(c[0] == "turn_on" for c in calls)
    assert coordinator._load_charging_active.get(sub_id, False) is False


async def test_floor_guard_off_stamps_dwell_min_off_gates_re_on(hass):
    """G4: the guard-forced OFF stamps the dwell, so after the guard releases
    a re-ON stays blocked for min_off and succeeds afterwards (compressor
    protection survives the safety off)."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=15
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    now = dt_util.utcnow()
    durations = (1.0, 1.0, 1.0)
    active = SimpleNamespace(load_plans=[_night_plan(sub_id, 3)])

    await coordinator._apply_load_switching(active, now, durations)
    await hass.async_block_till_done()
    assert coordinator._load_charging_active[sub_id] is True

    # Guard trips 5 min in: forced OFF (dwell-exempt) stamps the dwell.
    config = coordinator.build_system_config()
    assert coordinator._update_floor_guard(20.0, config) is True
    off_at = now + timedelta(minutes=5)
    await coordinator._apply_load_switching(active, off_at, durations)
    await hass.async_block_till_done()
    assert coordinator._load_charging_active[sub_id] is False

    # Guard releases; plan still active: min_off (15) blocks the re-ON ...
    assert coordinator._update_floor_guard(25.0, config) is False
    calls.clear()
    await coordinator._apply_load_switching(
        active, off_at + timedelta(minutes=10), durations
    )
    await hass.async_block_till_done()
    assert not any(c[0] == "turn_on" for c in calls)
    # ... and admits it once min_off has elapsed.
    await coordinator._apply_load_switching(
        active, off_at + timedelta(minutes=16), durations
    )
    await hass.async_block_till_done()
    assert any(c[0] == "turn_on" for c in calls)
    coordinator._cancel_off_timer(sub_id)


async def test_floor_guard_caps_published_active(hass):
    """G4: the published per-load `active` (which operator automations and
    recommendation-only loads follow) reads False while the guard is active,
    for an otherwise fully active plan."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    plan = _night_plan(sub_id, 3)
    now = dt_util.utcnow()
    coordinator._floor_guard_active = False
    assert coordinator._effective_load_active(plan, now) is True
    coordinator._floor_guard_active = True
    assert coordinator._effective_load_active(plan, now) is False


# ---------------------------------------------------------------------------
# Learned planning power (docs/F-ROBUST-POWER.md, supersedes the
# F-PLANNER-HONESTY R2 run-max-of-EMA): the write-through of the robust
# windowed estimate survives the run (and restarts), so an OFF load is
# planned at its real power instead of the nominal; the v0.6.2 standby bar
# stays the single sample gate.
# ---------------------------------------------------------------------------


async def _wait_for_state(hass, entity_id: str, expected: str) -> None:
    """Yield until an async switch service has published its confirmed state."""
    import asyncio

    for _ in range(200):
        state = hass.states.get(entity_id)
        if state is not None and state.state == expected:
            return
        await asyncio.sleep(0.005)
    raise AssertionError(f"{entity_id} did not become {expected}")


async def _wait_for_calibration_state(coordinator, load_id: str, expected: str) -> None:
    """Yield until the calibration task publishes the requested phase."""
    import asyncio

    for _ in range(200):
        state = coordinator.load_power_calibration_diagnostics(load_id)["state"]
        if state == expected:
            return
        await asyncio.sleep(0.005)
    raise AssertionError(f"calibration did not enter {expected}")


async def test_manual_power_calibration_bypasses_plan_and_learns_median(
    hass, monkeypatch
):
    """F-POWER-CALIBRATION: an idle energy-limited load starts even under G4,
    accepts only sensor publications at the bounded cadence, commits a robust
    median after four values, and returns actor ownership to a fresh plan."""
    import asyncio

    import custom_components.battery_manager.coordinator as coordinator_module

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")
    coordinator._floor_guard_active = True
    calls.clear()

    # Preserve all production relationships while shrinking wall-clock time.
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_POLL_S", 0.002)
    monkeypatch.setattr(
        coordinator_module, "POWER_CALIBRATION_MIN_SAMPLE_INTERVAL_S", 0.01
    )
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_MIN_SAMPLES", 4)
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_MIN_MEASURE_S", 10.0)
    # Leave scheduling headroom for xdist workers. Individual publications are
    # acknowledged below, so this cap is only a failure bound, not a sleep.
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_MAX_TOTAL_S", 2.0)

    await coordinator.async_toggle_load_power_calibration(sub_id)
    task = coordinator._load_power_calibration_task
    assert task is not None
    await _wait_for_state(hass, ENABLE, "on")
    assert ("turn_on", ENABLE) in calls  # G4 was deliberately bypassed

    # The first high value is a transfer/inrush outlier. Three further sensor
    # publications carry the SAME stable state: last_reported (not last_updated)
    # must count them as real measurements. Their median is 505 W.
    for expected_samples, watts in enumerate((900, 505, 505, 505), start=1):
        hass.states.async_set(POWER_FEEDBACK, str(watts))
        # Do not replace a publication until the calibration loop consumed it.
        # A fixed 15 ms delay raced under parallel CI load and occasionally
        # coalesced all four values into a single last_reported state.
        for _ in range(200):
            if (
                coordinator.load_power_calibration_diagnostics(sub_id)["samples"]
                >= expected_samples
            ):
                break
            await asyncio.sleep(0.005)
        else:
            pytest.fail(f"calibration did not consume sample {expected_samples}")
    await task

    assert coordinator._load_learned_power_w[sub_id] == 505.0
    diag = coordinator.load_power_calibration_diagnostics(sub_id)
    assert diag["state"] == "successful"
    assert diag["samples"] == 4
    assert diag["result_w"] == 505.0
    await _wait_for_state(hass, ENABLE, "off")  # floor-guarded fresh plan is off
    assert sub_id not in coordinator._load_power_calibration_release


async def test_manual_power_calibration_abort_keeps_old_value(hass, monkeypatch):
    """A second button press aborts, releases the actor and changes no learning."""
    import custom_components.battery_manager.coordinator as coordinator_module

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")
    coordinator._floor_guard_active = True
    coordinator._load_learned_power_w[sub_id] = 400.0
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_POLL_S", 0.01)
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_MAX_TOTAL_S", 10.0)

    await coordinator.async_toggle_load_power_calibration(sub_id)
    await _wait_for_state(hass, ENABLE, "on")
    await coordinator.async_toggle_load_power_calibration(sub_id)  # second press

    assert coordinator._load_learned_power_w[sub_id] == 400.0
    assert coordinator.load_power_calibration_diagnostics(sub_id)["state"] == "aborted"
    await _wait_for_state(hass, ENABLE, "off")


async def test_manual_power_calibration_waits_for_delayed_actor_confirmation(
    hass, monkeypatch
):
    """A service return may precede the Shelly state publication in live HA."""
    import asyncio

    import custom_components.battery_manager.coordinator as coordinator_module

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")
    coordinator._floor_guard_active = True
    coordinator._load_learned_power_w[sub_id] = 400.0
    calls.clear()

    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_POLL_S", 0.002)
    # Failure bound only: leave enough scheduler headroom for parallel workers;
    # the observed actor/diagnostic states below end the test immediately.
    monkeypatch.setattr(
        coordinator_module, "POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S", 1.0
    )

    async def delayed_switch(entity_id: str, turn_on: bool, **kwargs) -> bool:
        calls.append(("turn_on" if turn_on else "turn_off", entity_id))
        if turn_on:
            asyncio.get_running_loop().call_later(
                0.02, hass.states.async_set, entity_id, "on"
            )
        else:
            hass.states.async_set(entity_id, "off")
        return True

    monkeypatch.setattr(coordinator, "_switch_entity", delayed_switch)

    await coordinator.async_toggle_load_power_calibration(sub_id)
    task = coordinator._load_power_calibration_task
    assert task is not None
    await _wait_for_state(hass, PLUG, "on")
    await _wait_for_state(hass, ENABLE, "on")
    await _wait_for_calibration_state(coordinator, sub_id, "waiting_for_power")

    assert not task.done()
    assert coordinator.load_power_calibration_diagnostics(sub_id)["state"] == (
        "waiting_for_power"
    )
    assert coordinator._load_learned_power_w[sub_id] == 400.0

    await coordinator.async_toggle_load_power_calibration(sub_id)
    assert coordinator.load_power_calibration_diagnostics(sub_id)["state"] == "aborted"
    await _wait_for_state(hass, ENABLE, "off")


async def test_manual_power_calibration_rejects_invalid_start_states(hass):
    """The explicit grid override is available only from a readable idle state."""
    from homeassistant.exceptions import HomeAssistantError

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")

    with pytest.raises(HomeAssistantError, match="energy-limited"):
        await coordinator.async_toggle_load_power_calibration("missing")

    hass.states.async_set(POWER_FEEDBACK, "unavailable")
    with pytest.raises(HomeAssistantError, match="unavailable"):
        await coordinator.async_toggle_load_power_calibration(sub_id)

    hass.states.async_set(POWER_FEEDBACK, "100")
    with pytest.raises(HomeAssistantError, match="already draws power"):
        await coordinator.async_toggle_load_power_calibration(sub_id)

    hass.states.async_set(POWER_FEEDBACK, "0")
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    with pytest.raises(HomeAssistantError, match="not charging"):
        await coordinator.async_toggle_load_power_calibration(sub_id)


async def test_manual_power_calibration_timeout_preserves_value(hass, monkeypatch):
    """No published charging samples within the cap fails closed and releases."""
    import custom_components.battery_manager.coordinator as coordinator_module

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")
    coordinator._floor_guard_active = True
    coordinator._load_learned_power_w[sub_id] = 400.0
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_POLL_S", 0.002)
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_START_WAIT_S", 0.005)
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_MAX_TOTAL_S", 0.03)

    await coordinator.async_toggle_load_power_calibration(sub_id)
    task = coordinator._load_power_calibration_task
    assert task is not None
    await task

    assert coordinator._load_learned_power_w[sub_id] == 400.0
    diag = coordinator.load_power_calibration_diagnostics(sub_id)
    assert diag["state"] == "failed"
    assert "four-minute limit" in diag["error"]
    await _wait_for_state(hass, ENABLE, "off")


async def test_manual_power_calibration_requires_confirmed_activation(
    hass, monkeypatch
):
    """An unconfirmed actor start fails before sampling and never changes power."""
    from unittest.mock import AsyncMock

    import custom_components.battery_manager.coordinator as coordinator_module

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    coordinator._load_learned_power_w[sub_id] = 400.0
    coordinator._actuation_shutdown = True
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_POLL_S", 0.002)
    monkeypatch.setattr(
        coordinator_module, "POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S", 0.01
    )
    monkeypatch.setattr(coordinator, "_execute_load_switching", AsyncMock())

    await coordinator._run_load_power_calibration(sub_id, data, 0.0)

    assert coordinator._load_learned_power_w[sub_id] == 400.0
    diag = coordinator.load_power_calibration_diagnostics(sub_id)
    assert diag["state"] == "failed"
    assert "confirm charging active" in diag["error"]


async def test_interrupted_power_calibration_is_stopped_before_planning(hass):
    """A persisted active marker owns a fail-closed OFF before first planning."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    coordinator._load_plug_owned[sub_id] = True
    coordinator._load_plug_owned_entities[sub_id] = PLUG
    coordinator._load_charging_active[sub_id] = True
    from custom_components.battery_manager.load_actuation import CalibrationBinding

    coordinator._load_power_calibration_binding = CalibrationBinding(
        sub_id, coordinator._load_control_generation.get(sub_id, 0), PLUG, ENABLE, True
    )
    coordinator._load_power_calibration_restored = sub_id
    calls.clear()

    await coordinator.async_recover_power_calibration()

    assert ("turn_off", ENABLE) in calls
    assert hass.states.get(ENABLE).state == "off"
    assert hass.states.get(PLUG).state == "off"
    assert coordinator._load_power_calibration_restored is None


async def test_planning_power_sensor_and_calibration_button_entities(hass):
    """Every load exposes exact planning W; only eligible loads get the button."""
    from homeassistant.helpers import entity_registry as er

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    reg = er.async_get(hass)
    entry_id = coordinator.entry.entry_id
    sensor_eid = reg.async_get_entity_id(
        "sensor", DOMAIN, f"{entry_id}_load_planning_power_{sub_id}"
    )
    assert sensor_eid is not None
    assert float(hass.states.get(sensor_eid).state) == 300
    coordinator._load_learned_power_w[sub_id] = 505.4
    await coordinator.async_flush_persistent_state()
    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry_id]
    assert reloaded is not coordinator
    assert reloaded._get_load_states()[0].learned_power_w == 505.4
    await reloaded.async_refresh()
    await hass.async_block_till_done()
    button_eid = reg.async_get_entity_id(
        "button", DOMAIN, f"{entry_id}_load_power_calibrate_{sub_id}"
    )
    assert sensor_eid is not None
    assert button_eid is not None
    power_state = hass.states.get(sensor_eid)
    assert float(power_state.state) == 505.4
    assert power_state.attributes["source"] == "learned"
    assert power_state.attributes["configured_power_w"] == 300.0


async def test_continuous_load_has_power_sensor_but_no_calibration_button(hass):
    from homeassistant.helpers import entity_registry as er

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, energy_limited=False)
    reg = er.async_get(hass)
    entry_id = coordinator.entry.entry_id
    assert (
        reg.async_get_entity_id(
            "sensor", DOMAIN, f"{entry_id}_load_planning_power_{sub_id}"
        )
        is not None
    )
    assert (
        reg.async_get_entity_id(
            "button", DOMAIN, f"{entry_id}_load_power_calibrate_{sub_id}"
        )
        is None
    )


async def test_learned_power_is_robust_estimate(hass):
    """F-ROBUST-POWER (supersedes R2 run-max): the learned value is the
    write-through of the robust windowed estimate — a SHORT end-of-charge
    taper is a window minority and cannot erode it — and it keeps serving
    after the run ends (the live buffer is discarded)."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    coordinator._load_charging_active[sub_id] = True  # BM-initiated charge

    states, now = _warm_power(hass, coordinator, 505)
    assert states[0].measured_power_w == 505.0
    assert coordinator._load_learned_power_w[sub_id] == 505.0
    assert states[0].learned_power_w == 505.0

    # Short end-of-charge taper (3 min, still above the standby bar): a
    # window minority — measured and learned both hold the run level.
    states, now = _warm_power(hass, coordinator, 320, start=now, minutes=3.0)
    assert states[0].measured_power_w == 505.0
    assert coordinator._load_learned_power_w[sub_id] == 505.0

    # Run over: the buffer is dropped, the learned value serves — an OFF
    # load now plans at its real 505 W, not the nominal 300 W.
    coordinator._load_charging_active[sub_id] = False
    states = coordinator._get_load_states(now)
    assert states[0].measured_power_w is None
    assert sub_id not in coordinator._load_power_samples
    assert states[0].learned_power_w == 505.0
    from custom_components.battery_manager.core.model import SurplusLoad

    load = SurplusLoad(
        load_id=sub_id, name="t", nominal_power_w=300.0, energy_limited=True
    )
    assert states[0].planning_power_w(load) == 505.0


async def test_learned_power_last_run_wins(hass):
    """The store holds the CURRENT run's robust estimate — a later,
    genuinely lower-powered run replaces the old value once warmed."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    coordinator._load_charging_active[sub_id] = True
    _states, now = _warm_power(hass, coordinator, 505)
    assert coordinator._load_learned_power_w[sub_id] == 505.0

    coordinator._load_charging_active[sub_id] = False
    coordinator._get_load_states(now)  # run 1 over

    coordinator._load_charging_active[sub_id] = True  # run 2, lower power
    _states, now = _warm_power(hass, coordinator, 400, start=now)
    assert coordinator._load_learned_power_w[sub_id] == 400.0  # last run wins


async def test_startup_spike_never_learned(hass):
    """F-ROBUST-POWER (supersedes R2a): a run start consisting only of a
    spike stays inside the 5-min warm-up and learns NOTHING; a spike
    followed by settled samples learns exactly the settled level (the
    median never blends the spike in — the old EMA landed at 781.5)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)

    # A short spike-only run (2 min < warm-up) learns nothing at all.
    coordinator._load_charging_active[sub_id] = True
    t0 = dt_util.utcnow()
    _states, now = _warm_power(hass, coordinator, 900, start=t0, minutes=2.0)
    assert sub_id not in coordinator._load_learned_power_w
    coordinator._load_charging_active[sub_id] = False
    coordinator._get_load_states(now)  # run over
    assert sub_id not in coordinator._load_learned_power_w

    # Spike (2 min) + settled 505 (6 min): the estimate is the settled
    # median from the first served value on — never a spike blend.
    coordinator._load_charging_active[sub_id] = True
    _states, now = _warm_power(hass, coordinator, 900, start=now, minutes=2.0)
    states, now = _warm_power(hass, coordinator, 505, start=now)
    assert states[0].measured_power_w == 505.0
    assert coordinator._load_learned_power_w[sub_id] == 505.0


async def test_standby_sample_never_learns(hass):
    """R2/R6: only samples past the v0.6.2 standby bar feed the learned value
    (the single gate) — an idle 19.6 W of a 400 W load learns nothing, so
    behaviour without accepted samples stays bit-identical to v0.8.2."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator._load_charging_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "19.6")

    states = coordinator._get_load_states()
    assert states[0].measured_power_w is None
    assert sub_id not in coordinator._load_learned_power_w
    assert states[0].learned_power_w is None

    coordinator._load_charging_active[sub_id] = False
    states = coordinator._get_load_states()
    assert sub_id not in coordinator._load_learned_power_w


async def test_learned_power_persists_and_prunes_vanished_loads(hass):
    """R3: `load_learned_power` round-trips through the Store; entries whose
    load subentry vanished are dropped on restore (a re-created load must not
    inherit another device's power)."""
    from homeassistant.helpers.storage import Store

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    coordinator._load_learned_power_w = {sub_id: 505.4, "vanished_load": 300.0}

    captured: dict = {}
    coordinator._store.async_delay_save = lambda f, _d: captured.update(f())
    coordinator._save_persistent_state()
    assert captured["load_learned_power"] == {sub_id: 505.4, "vanished_load": 300.0}

    await coordinator._store.async_save(captured)
    coordinator._load_learned_power_w.clear()
    coordinator._store = Store(hass, coordinator._store.version, coordinator._store.key)
    await coordinator.async_load_persistent_state()
    assert coordinator._load_learned_power_w == {sub_id: 505.4}  # ghost pruned


async def test_818_incident_transient_never_learned(hass):
    """THE 2026-07-18 regression, HA-level twin: a stable 426 W run with one
    1711 W transient held ~60 s (inverter-transfer compressor restart) must
    keep estimate AND learned value in the 426 W band — no 818-class blend."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=400.0)
    coordinator._load_charging_active[sub_id] = True

    _states, now = _warm_power(hass, coordinator, 426, minutes=10.0)
    # The transient: two 30 s cycles at 1711 W (sensor holds the spike).
    states, now = _warm_power(hass, coordinator, 1711, start=now, minutes=1.0)
    assert states[0].measured_power_w is not None
    assert states[0].measured_power_w <= 470.0
    states, now = _warm_power(hass, coordinator, 426, start=now, minutes=5.0)
    assert states[0].measured_power_w == 426.0
    assert 420.0 <= coordinator._load_learned_power_w[sub_id] <= 470.0


async def test_estimate_overrun_warns_at_3x_nominal(hass, caplog):
    """A sustained estimate above 3x nominal logs ONE change-gated warning
    (sensor-lie observability) but is still served — deliberately no clamp
    (levels above nominal are legitimate, e.g. raised charge rates)."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls, power_w=300.0)
    coordinator._load_charging_active[sub_id] = True

    states, _now = _warm_power(hass, coordinator, 1000)
    assert states[0].measured_power_w == 1000.0  # served, not clamped
    assert coordinator._load_learned_power_w[sub_id] == 1000.0
    warnings = [
        r
        for r in caplog.records
        if r.levelname == "WARNING" and "exceeds 3x" in r.message
    ]
    assert len(warnings) == 1  # change-gated: once per run, not per cycle


# ---------------------------------------------------------------------------
# F-EXECUTOR-GUARDS G1: dwell-exempt target-SOC stop (docs/F-EXECUTOR-GUARDS.md
# R1-R4). min_runtime protects relays from short cycling; a charge-enable gate
# switches no load current path, so the target stop must not overshoot through
# the dwell. min_off stays fully armed afterwards.
# ---------------------------------------------------------------------------


def _inactive_result(sub_id):
    from types import SimpleNamespace

    from custom_components.battery_manager.core.model import LoadPlan

    return SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(False,),
                planned_energy_wh=0.0,
                run_hours=(0.0,),
            )
        ]
    )


async def test_orphaned_enable_gate_is_swept_off(hass):
    """Audit 2026-08-04 reconciliation: a charge-enable gate physically ON
    while the load neither charges nor shall charge (desired == current ==
    False) is queued for an OFF every cycle — the live orphan sat ON for 3.4
    days because no path ever reached it. The plug stays untouched (auto
    policy, not owned)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "on")  # orphaned gate
    await hass.async_block_till_done()  # drain setup-cycle actuations
    calls.clear()

    await coordinator._apply_load_switching(_inactive_result(sub_id), dt_util.utcnow())
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls
    assert ("turn_off", PLUG) not in calls  # not ours — stays untouched
    assert hass.states.get(ENABLE).state == "off"

    # Gate off again -> no further action is queued (no per-cycle churn).
    calls.clear()
    await coordinator._apply_load_switching(_inactive_result(sub_id), dt_util.utcnow())
    await hass.async_block_till_done()
    assert calls == []


async def test_orphan_sweep_leaves_passthrough_plug_alone(hass):
    """The sweep only ever touches the gate: plug already on for passthrough
    (foreign ownership) with the gate orphaned ON -> gate OFF, plug ON."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "on")  # operator automation powers the output
    hass.states.async_set(ENABLE, "on")
    coordinator._load_charging_active[sub_id] = False  # not charging per BM
    await hass.async_block_till_done()
    calls.clear()

    await coordinator._apply_load_switching(_inactive_result(sub_id), dt_util.utcnow())
    await hass.async_block_till_done()
    # Plug AND gate on reads as charging (LOAD_CONTROL.md §3), so the plan-off
    # drives the NORMAL OFF path here — still gate-only (plug not owned).
    assert ("turn_off", ENABLE) in calls
    assert ("turn_off", PLUG) not in calls
    assert hass.states.get(PLUG).state == "on"


async def test_target_soc_stop_is_dwell_exempt_with_enable_gate(hass):
    """R1/R4a: energy-limited + charge-enable + soc >= target: the plan-driven
    OFF executes although min_runtime has NOT elapsed."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, min_runtime_min=30, min_off_min=30
    )
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(FOSSI_SOC, "92")  # >= target 90
    coordinator._load_charging_active[sub_id] = True
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=5)  # < 30
    calls.clear()

    await coordinator._apply_load_switching(_inactive_result(sub_id), now)
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls  # stopped despite the ON-dwell


async def test_target_soc_stop_below_target_keeps_dwell(hass):
    """R4b: the same load below its target keeps the full ON-dwell."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, min_runtime_min=30, min_off_min=30
    )
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(FOSSI_SOC, "40")  # < target 90
    coordinator._load_charging_active[sub_id] = True
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=5)
    calls.clear()

    await coordinator._apply_load_switching(_inactive_result(sub_id), now)
    await hass.async_block_till_done()
    assert calls == []  # dwell still blocks the OFF


async def test_target_soc_stop_plug_only_keeps_dwell(hass):
    """R3/R4c: a plug-only energy-limited load (no charge-enable) keeps the
    full dwell even at target — the plug relay is what min_runtime protects."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, min_runtime_min=30, min_off_min=30, charge_enable=None
    )
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(FOSSI_SOC, "92")  # >= target 90
    coordinator._load_charging_active[sub_id] = True
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=5)
    calls.clear()

    await coordinator._apply_load_switching(_inactive_result(sub_id), now)
    await hass.async_block_till_done()
    assert calls == []  # dwell still blocks


async def test_target_soc_stop_min_off_still_gates_re_on(hass):
    """R2/R4d: after a dwell-exempt target stop, the confirmed switch stamped
    the dwell — an immediate plan-driven re-on is blocked by min_off."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, min_runtime_min=30, min_off_min=30
    )
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(FOSSI_SOC, "92")
    coordinator._load_charging_active[sub_id] = True
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=5)
    calls.clear()
    await coordinator._apply_load_switching(_inactive_result(sub_id), now)
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls  # target stop executed

    # SOC hovers at the target and the plan books again: min_off blocks.
    active = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=150.0,
                run_hours=(0.5,),
            )
        ]
    )
    calls.clear()
    await coordinator._apply_load_switching(active, now + timedelta(minutes=5))
    await hass.async_block_till_done()
    assert calls == []  # min_off dwell gates the re-on (no flapping)


# ---------------------------------------------------------------------------
# F-EXECUTOR-GUARDS G2: stale-SOC guard (docs/F-EXECUTOR-GUARDS.md R5-R9).
# The fossibot integration serves cached SOC with fresh timestamps; a SOC
# frozen for STALE_LOAD_SOC_MIN minutes while demonstrably charging latches
# the load unavailable until the sensor reports a different value.
# ---------------------------------------------------------------------------


async def test_stale_soc_latches_and_warns_once(hass, caplog):
    """R5/R6/R9a: frozen SOC + active charging above the bar for the threshold
    time -> available=False, WARNING exactly once (change-gated)."""
    import logging

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    coordinator._load_charging_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "505")
    hass.states.async_set(FOSSI_SOC, "40")

    states = coordinator._get_load_states()
    assert states[0].available is True  # evidence armed, not latched yet
    # Backdate the evidence past the threshold (the established test pattern
    # for dwell/timer clocks in this suite).
    coordinator._load_soc_frozen[sub_id] = (
        40.0,
        dt_util.utcnow() - timedelta(minutes=13),
    )
    with caplog.at_level(logging.WARNING):
        caplog.clear()
        states = coordinator._get_load_states()
        assert states[0].available is False  # latched -> planner drops it
        warnings = [r for r in caplog.records if "STALE" in r.message]
        assert len(warnings) == 1
        states = coordinator._get_load_states()  # next cycle: still latched
        assert states[0].available is False
        warnings = [r for r in caplog.records if "STALE" in r.message]
        assert len(warnings) == 1  # not logged again every cycle


async def test_stale_soc_unlatches_on_changed_reading(hass, caplog):
    """R6/R9b: a DIFFERENT SOC value unlatches (charging or not), logs INFO
    once, and the load is schedulable again."""
    import logging

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    coordinator._load_charging_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "505")
    hass.states.async_set(FOSSI_SOC, "40")
    coordinator._get_load_states()
    coordinator._load_soc_frozen[sub_id] = (
        40.0,
        dt_util.utcnow() - timedelta(minutes=13),
    )
    assert coordinator._get_load_states()[0].available is False  # latched

    hass.states.async_set(FOSSI_SOC, "41")  # the sensor moves again
    with caplog.at_level(logging.INFO):
        caplog.clear()
        states = coordinator._get_load_states()
        assert states[0].available is True
        assert sub_id not in coordinator._load_soc_stale
        infos = [r for r in caplog.records if "stale latch cleared" in r.message]
        assert len(infos) == 1


async def test_stale_soc_taper_and_idle_reset_evidence(hass):
    """R7/R9c: a taper below the standby bar or a charging stop RESETS the
    evidence clock — no false positive at the end of a charge."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    coordinator._load_charging_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "505")
    hass.states.async_set(FOSSI_SOC, "40")
    coordinator._get_load_states()
    backdated = (40.0, dt_util.utcnow() - timedelta(minutes=13))

    # Taper below the bar: the (backdated) evidence is discarded, no latch.
    coordinator._load_soc_frozen[sub_id] = backdated
    hass.states.async_set(POWER_FEEDBACK, "19")  # < bar (75 W for 300 W load)
    states = coordinator._get_load_states()
    assert states[0].available is True
    assert sub_id not in coordinator._load_soc_frozen  # clock reset

    # Charging stopped: same reset, even at full feedback power.
    hass.states.async_set(POWER_FEEDBACK, "505")
    coordinator._load_charging_active[sub_id] = False
    coordinator._load_soc_frozen[sub_id] = backdated
    states = coordinator._get_load_states()
    assert states[0].available is True
    assert sub_id not in coordinator._load_soc_frozen


@pytest.mark.parametrize("missing", ["power", "soc"])
async def test_stale_soc_needs_both_signals(hass, missing):
    """R7/R9d. Without joint evidence the stale guard cannot latch."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(
        hass, [], power_entity=None if missing == "power" else POWER_FEEDBACK
    )
    coordinator._load_charging_active[sub_id] = True
    if missing == "soc":
        hass.states.async_set(POWER_FEEDBACK, "505")
    hass.states.async_set(FOSSI_SOC, "unavailable" if missing == "soc" else "40")
    coordinator._load_soc_frozen[sub_id] = (
        40.0,
        dt_util.utcnow() - timedelta(minutes=13),
    )
    assert coordinator._get_load_states()[0].available is True
    assert sub_id not in coordinator._load_soc_frozen


# ---------------------------------------------------------------------------
# F4: recommendation-only loads reach the G2 stale-SOC latch through the
# recommendation evidence path, plus a telemetry-freeze watchdog for
# energy-limited loads (SOC AND power frozen for hours despite an active
# recommendation). Fossibot B2 froze SOC 87.5 % / input 144 W for 95 h.
# ---------------------------------------------------------------------------


async def test_rec_only_stale_soc_latches_via_recommendation(hass, caplog):
    """F4 part 1: a recommendation-only load has no charging state, but while
    its recommendation is active AND the raw feedback clears the standby bar it
    is demonstrably charging — so a SOC frozen for STALE_LOAD_SOC_MIN minutes
    latches G2 stale (available=False, WARNING once), exactly like a switched
    load. Previously G2 was structurally blind to rec-only loads."""
    import logging

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    coordinator._load_plan_active[sub_id] = True  # recommendation active
    hass.states.async_set(POWER_FEEDBACK, "144")  # over the 75 W bar
    hass.states.async_set(FOSSI_SOC, "87.5")

    states = coordinator._get_load_states()
    assert states[0].available is True  # evidence armed, not latched yet
    coordinator._load_soc_frozen[sub_id] = (
        87.5,
        dt_util.utcnow() - timedelta(minutes=13),
    )
    with caplog.at_level(logging.WARNING):
        caplog.clear()
        states = coordinator._get_load_states()
        assert states[0].available is False  # latched -> planner drops it
        assert sub_id in coordinator._load_soc_stale
        warnings = [r for r in caplog.records if "STALE" in r.message]
        assert len(warnings) == 1


async def test_rec_only_stale_needs_active_recommendation(hass):
    """F4 part 1 negative: with the recommendation INACTIVE (the operator has
    not been told to plug the device in), a frozen SOC gathers no charging
    evidence and never latches — the rec-only path mirrors the switched
    `charging` gate, not a blanket 'always charging'."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    coordinator._load_plan_active[sub_id] = False  # recommendation OFF
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._load_soc_frozen[sub_id] = (
        87.5,
        dt_util.utcnow() - timedelta(minutes=13),
    )
    states = coordinator._get_load_states()
    assert states[0].available is True  # no evidence -> no latch
    assert sub_id not in coordinator._load_soc_stale


async def test_telemetry_freeze_latches_after_hours(hass, caplog):
    """F4 part 2: SOC AND power frozen EXACTLY for FREEZE_STALE_HOURS while the
    recommendation was active -> stale latch (available=False), WARNING once."""
    import logging

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    coordinator._load_plan_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")

    states = coordinator._get_load_states()
    assert states[0].available is True  # freeze window just opened
    ref = coordinator._load_freeze_ref[sub_id]
    # Backdate the window start past the threshold (the established pattern).
    coordinator._load_freeze_ref[sub_id] = (
        ref[0],
        ref[1],
        dt_util.utcnow() - timedelta(hours=6, minutes=1),
        True,
    )
    with caplog.at_level(logging.WARNING):
        caplog.clear()
        states = coordinator._get_load_states()
        assert states[0].available is False  # frozen -> planner drops it
        assert sub_id in coordinator._load_freeze_stale
        warnings = [
            r
            for r in caplog.records
            if "while the recommendation was active" in r.message
        ]
        assert len(warnings) == 1
        states = coordinator._get_load_states()  # next cycle: still latched
        assert states[0].available is False
        warnings = [
            r
            for r in caplog.records
            if "while the recommendation was active" in r.message
        ]
        assert len(warnings) == 1  # not re-logged every cycle


async def test_telemetry_freeze_needs_active_recommendation(hass):
    """F4 part 2 guard: a legitimately idle device (recommendation never active
    in the window) whose SOC and power sit still is NOT flagged — the key is
    stasis DESPITE an active recommendation, not stasis alone."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    coordinator._load_plan_active[sub_id] = False  # never recommended
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")

    coordinator._get_load_states()
    ref = coordinator._load_freeze_ref[sub_id]
    coordinator._load_freeze_ref[sub_id] = (
        ref[0],
        ref[1],
        dt_util.utcnow() - timedelta(hours=6, minutes=1),
        False,
    )
    states = coordinator._get_load_states()
    assert states[0].available is True  # no active recommendation -> no latch
    assert sub_id not in coordinator._load_freeze_stale


async def test_telemetry_freeze_recovers_on_change(hass, caplog):
    """F4 part 3: once SOC or power moves again the freeze latch releases with
    an INFO log and the load is schedulable again."""
    import logging

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    coordinator._load_plan_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._get_load_states()
    ref = coordinator._load_freeze_ref[sub_id]
    coordinator._load_freeze_ref[sub_id] = (
        ref[0],
        ref[1],
        dt_util.utcnow() - timedelta(hours=6, minutes=1),
        True,
    )
    assert coordinator._get_load_states()[0].available is False  # latched

    hass.states.async_set(FOSSI_SOC, "88.0")  # telemetry moves again
    with caplog.at_level(logging.INFO):
        caplog.clear()
        states = coordinator._get_load_states()
        assert states[0].available is True
        assert sub_id not in coordinator._load_freeze_stale
        infos = [r for r in caplog.records if "freeze latch cleared" in r.message]
        assert len(infos) == 1


# ---------------------------------------------------------------------------
# Guard persistence (7-day live audit 2026-08-02): the F4/G2 latches and
# their evidence clocks survive a coordinator reload — a reload that dropped
# the F4 latch duty-cycled an unplugged Fossibot B2 for 110 min (~225 Wh).
# The evidence clock persists as ACCUMULATED seconds, so downtime is never
# credited as freeze evidence.
# ---------------------------------------------------------------------------


async def _roundtrip_guard_state(coordinator):
    """Persist + wipe + restore the guard state (the reload simulation)."""
    payload = coordinator._persistent_payload()
    await coordinator._store.async_save(payload)
    coordinator._load_soc_frozen.clear()
    coordinator._load_soc_stale.clear()
    coordinator._load_freeze_ref.clear()
    coordinator._load_freeze_stale.clear()
    await coordinator.async_load_persistent_state()
    return payload


async def test_freeze_latch_survives_reload(hass):
    """Audit 2026-08-02 (a): a latched F4 freeze keeps suppressing the load
    after a coordinator reload instead of re-opening the duty-cycle hole."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    coordinator._load_plan_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._get_load_states()
    ref = coordinator._load_freeze_ref[sub_id]
    coordinator._load_freeze_ref[sub_id] = (
        ref[0],
        ref[1],
        dt_util.utcnow() - timedelta(hours=6, minutes=1),
        True,
    )
    assert coordinator._get_load_states()[0].available is False  # latched

    payload = await _roundtrip_guard_state(coordinator)
    guard = payload["load_freeze_guard"][sub_id]
    assert guard["latched"] is True and guard["soc"] == 87.5
    assert coordinator._load_freeze_stale == {sub_id}  # latch restored
    assert sub_id in coordinator._load_freeze_ref  # release reference too
    # ... and it still suppresses the load (unchanged telemetry, no release).
    assert coordinator._get_load_states()[0].available is False


async def test_freeze_release_works_after_reload(hass, caplog):
    """Audit 2026-08-02 (b): the 'value changed' release still works on the
    restored reference values after a reload (INFO once, schedulable again)."""
    import logging

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    coordinator._load_plan_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._get_load_states()
    ref = coordinator._load_freeze_ref[sub_id]
    coordinator._load_freeze_ref[sub_id] = (
        ref[0],
        ref[1],
        dt_util.utcnow() - timedelta(hours=6, minutes=1),
        True,
    )
    assert coordinator._get_load_states()[0].available is False
    await _roundtrip_guard_state(coordinator)
    assert sub_id in coordinator._load_freeze_stale

    hass.states.async_set(FOSSI_SOC, "88.0")  # telemetry moves again
    with caplog.at_level(logging.INFO):
        caplog.clear()
        states = coordinator._get_load_states()
        assert states[0].available is True
        assert sub_id not in coordinator._load_freeze_stale
        infos = [r for r in caplog.records if "freeze latch cleared" in r.message]
        assert len(infos) == 1


async def test_freeze_evidence_clock_excludes_downtime(hass):
    """Audit 2026-08-02 (c): the 6 h accumulation survives the reload with its
    ACCUMULATED seconds — the reload/downtime gap itself is not freeze
    evidence. 5 h saved + 2 h 'down' must NOT latch; 5 h saved + 1 h live
    after the reload MUST (the evidence continues, it does not restart)."""
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, with_control_switch=False, energy_limited=True
    )
    # Drive the restored evidence clock directly: queued sensor replanning
    # must not mutate it while restore/diagnostic executor jobs yield.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    coordinator._load_plan_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._get_load_states()
    ref = coordinator._load_freeze_ref[sub_id]
    coordinator._load_freeze_ref[sub_id] = (
        ref[0],
        ref[1],
        dt_util.utcnow() - timedelta(hours=5),
        True,
    )

    payload = coordinator._persistent_payload()
    guard = payload["load_freeze_guard"][sub_id]
    assert guard["latched"] is False and guard["rec_seen"] is True
    assert guard["elapsed_s"] == pytest.approx(5 * 3600, abs=30)
    await coordinator._store.async_save(payload)
    coordinator._load_freeze_ref.clear()

    # Restore at +2 h (the reload's downtime): the clock must still read 5 h.
    down = dt_util.utcnow() + timedelta(hours=2)
    with patch.object(dt_util, "utcnow", return_value=down):
        await coordinator.async_load_persistent_state()
        states = coordinator._get_load_states()
    assert states[0].available is True  # 5 h, NOT 7 h -> no latch
    assert sub_id not in coordinator._load_freeze_stale

    # 1 h 1 min of live evidence after the reload crosses the 6 h bar.
    later = down + timedelta(hours=1, minutes=1)
    with patch.object(dt_util, "utcnow", return_value=later):
        states = coordinator._get_load_states()
    assert states[0].available is False
    assert sub_id in coordinator._load_freeze_stale


async def test_stale_soc_guard_survives_reload(hass):
    """Audit 2026-08-02 (d), G2 latch: the frozen-SOC latch and its unlatch
    compare both survive a reload; a vanished subentry is pruned on restore."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    # The simulated restart clears in-memory evidence. A queued sensor replan
    # could persist that artificial empty state before the restore reads it.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    coordinator._load_charging_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "505")
    hass.states.async_set(FOSSI_SOC, "40")
    coordinator._get_load_states()
    coordinator._load_soc_frozen[sub_id] = (
        40.0,
        dt_util.utcnow() - timedelta(minutes=13),
    )
    assert coordinator._get_load_states()[0].available is False  # latched

    payload = coordinator._persistent_payload()
    assert payload["load_soc_stale_guard"][sub_id]["latched"] is True
    # A load deleted before the reload must not inherit its latch.
    payload["load_soc_stale_guard"]["vanished_sub"] = {
        "soc": 40.0,
        "elapsed_s": 900.0,
        "latched": True,
    }
    await coordinator._store.async_save(payload)
    coordinator._load_soc_frozen.clear()
    coordinator._load_soc_stale.clear()
    await coordinator.async_load_persistent_state()
    assert coordinator._load_soc_stale == {sub_id: 40.0}  # pruned + restored
    assert coordinator._get_load_states()[0].available is False  # still held

    hass.states.async_set(FOSSI_SOC, "41")  # the sensor moves again
    states = coordinator._get_load_states()
    assert states[0].available is True  # release works on restored state
    assert coordinator._load_soc_stale == {}


async def test_stale_soc_evidence_clock_excludes_downtime(hass):
    """Audit 2026-08-02 (d), G2 evidence: the 12 min clock continues from the
    saved accumulation after a reload — downtime is not charging evidence."""
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    # Keep this restoration test independent of queued economic replanning.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    coordinator._load_charging_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "505")
    hass.states.async_set(FOSSI_SOC, "40")
    coordinator._get_load_states()
    coordinator._load_soc_frozen[sub_id] = (
        40.0,
        dt_util.utcnow() - timedelta(minutes=11),
    )

    payload = coordinator._persistent_payload()
    guard = payload["load_soc_stale_guard"][sub_id]
    assert guard["latched"] is False
    assert guard["elapsed_s"] == pytest.approx(11 * 60, abs=10)
    await coordinator._store.async_save(payload)
    coordinator._load_soc_frozen.clear()

    # Restore at +2 h downtime: still 11 min of evidence, not 2 h 11 min.
    down = dt_util.utcnow() + timedelta(hours=2)
    with patch.object(dt_util, "utcnow", return_value=down):
        await coordinator.async_load_persistent_state()
        states = coordinator._get_load_states()
    assert states[0].available is True
    assert sub_id not in coordinator._load_soc_stale

    # 2 min of live charging evidence after the reload crosses the 12 min bar.
    later = down + timedelta(minutes=2)
    with patch.object(dt_util, "utcnow", return_value=later):
        states = coordinator._get_load_states()
    assert states[0].available is False
    assert coordinator._load_soc_stale == {sub_id: 40.0}


async def test_guard_state_absent_behaves_as_before(hass):
    """Audit 2026-08-02 (e): without persisted guard keys a reload restores
    nothing — detection re-arms from scratch exactly like the pre-fix
    in-memory behaviour."""
    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    payload = coordinator._persistent_payload()
    assert payload["load_soc_stale_guard"] == {}
    assert payload["load_freeze_guard"] == {}
    await coordinator._store.async_save(payload)
    await coordinator.async_load_persistent_state()
    assert coordinator._load_soc_stale == {}
    assert coordinator._load_freeze_stale == set()
    # A fresh cycle arms evidence but latches nothing (unchanged semantics).
    coordinator._load_plan_active[sub_id] = True
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    states = coordinator._get_load_states()
    assert states[0].available is True
    assert sub_id in coordinator._load_freeze_ref  # evidence armed, not latched


# ---------------------------------------------------------------------------
# F8: a short recommendation flicker at a slot/quantum boundary must not be
# amplified by min_off into a 15+ min forced pause. A recommendation-driven
# stop whose recommendation returns within REC_FLICKER_CONTINUATION_MIN is a
# run continuation (min_off waived), capped against ping-pong; a G4/G1 safety
# stop is never a flicker candidate.
# ---------------------------------------------------------------------------


def _active_plan(sub_id):
    from types import SimpleNamespace

    from custom_components.battery_manager.core.model import LoadPlan

    return SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=0.0,
                run_hours=(0.5,),
            )
        ]
    )


def _detach_listener(coordinator):
    # Hermetic executor test: cap the entity listener so no debounced
    # background refresh (a real plan) pollutes the recorded switch calls.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False


async def test_flicker_continuation_waives_min_off(hass):
    """F8: the recommendation returned 2 min after a recommendation-driven stop
    (well within the 5-min window) and only 2 min after the switch — min_off
    (45) would else block it, but the continuation waiver switches it on."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=45
    )
    _detach_listener(coordinator)
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    coordinator._load_charging_active[sub_id] = False
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=2)  # < 45
    coordinator._load_last_off[sub_id] = (now - timedelta(minutes=2), True)
    calls.clear()
    await coordinator._apply_load_switching(_active_plan(sub_id), now)
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls or ("turn_on", ENABLE) in calls
    coordinator._cancel_off_timer(sub_id)


async def test_flicker_after_window_keeps_min_off(hass):
    """F8: the recommendation returned 6 min after the stop — past the 5-min
    continuation window — so min_off (still within its 45 min) gates the re-on
    exactly as before."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=45
    )
    _detach_listener(coordinator)
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    coordinator._load_charging_active[sub_id] = False
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=6)  # < 45
    coordinator._load_last_off[sub_id] = (now - timedelta(minutes=6), True)  # > 5
    calls.clear()
    await coordinator._apply_load_switching(_active_plan(sub_id), now)
    await hass.async_block_till_done()
    assert calls == []  # window elapsed -> min_off blocks the re-on


async def test_g4_stop_is_not_a_flicker_continuation(hass):
    """F8 x G4: a floor-guard forced OFF is a deliberate safety stop, not a
    flicker. Even when the recommendation returns 2 min later, min_off must
    still gate the re-on (a G4 stop resuming inside the window would else re-run
    the load grid-fed)."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=45
    )
    _detach_listener(coordinator)
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    coordinator._load_charging_active[sub_id] = True
    coordinator._floor_guard_active = True
    now = dt_util.utcnow()
    calls.clear()
    # G4 forces the running load OFF (dwell-exempt), recording an INELIGIBLE off.
    await coordinator._apply_load_switching(_active_plan(sub_id), now)
    await hass.async_block_till_done()
    assert ("turn_off", ENABLE) in calls or ("turn_off", PLUG) in calls
    assert coordinator._load_last_off[sub_id][1] is False  # not a flicker seed

    # Guard releases, recommendation still on, only 2 min after the stop.
    coordinator._floor_guard_active = False
    calls.clear()
    await coordinator._apply_load_switching(
        _active_plan(sub_id), now + timedelta(minutes=2)
    )
    await hass.async_block_till_done()
    assert calls == []  # min_off applies — a G4 stop is never a continuation
    coordinator._cancel_off_timer(sub_id)


async def test_flicker_pingpong_cap_restores_min_off(hass):
    """F8 ping-pong guard: after REC_FLICKER_MAX_CONTINUATIONS waived
    continuations within the 30-min window, the next in-window flicker falls
    back to the normal min_off — a genuinely flapping plan cannot short-cycle
    the compressor."""
    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=False, min_runtime_min=30, min_off_min=45
    )
    _detach_listener(coordinator)
    now = dt_util.utcnow()
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    coordinator._load_charging_active[sub_id] = False
    coordinator._last_load_switch[sub_id] = now - timedelta(minutes=2)
    coordinator._load_last_off[sub_id] = (now - timedelta(minutes=2), True)
    # Budget already spent: two granted continuations in the last 30 min.
    coordinator._load_flicker_hist[sub_id] = [
        now - timedelta(minutes=20),
        now - timedelta(minutes=10),
    ]
    calls.clear()
    await coordinator._apply_load_switching(_active_plan(sub_id), now)
    await hass.async_block_till_done()
    assert calls == []  # 3rd continuation denied -> min_off gates the re-on

    # A fresh episode after the ping-pong window reopens the budget.
    later = now + timedelta(minutes=40)
    coordinator._last_load_switch[sub_id] = later - timedelta(minutes=2)
    coordinator._load_last_off[sub_id] = (later - timedelta(minutes=2), True)
    calls.clear()
    await coordinator._apply_load_switching(_active_plan(sub_id), later)
    await hass.async_block_till_done()
    assert ("turn_on", PLUG) in calls or ("turn_on", ENABLE) in calls
    coordinator._cancel_off_timer(sub_id)


async def test_switch_action_logs_reason_on_confirmed_switch(hass, caplog):
    """V9a: each confirmed switch action emits exactly one INFO line carrying
    the anlass reason derived at the decision point."""
    import logging

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, data = await _setup(hass, calls)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    calls.clear()

    with caplog.at_level(logging.INFO):
        caplog.clear()
        await coordinator._execute_load_switching(
            [(sub_id, data, True, False, 0.0, False, "plan slot")]
        )
    on_lines = [r for r in caplog.records if "-> ON (plan slot)" in r.getMessage()]
    assert len(on_lines) == 1
    assert "Fossibot Test" in on_lines[0].getMessage()

    with caplog.at_level(logging.INFO):
        caplog.clear()
        await coordinator._execute_load_switching(
            [(sub_id, data, False, True, 0.0, False, "G4 floor guard")]
        )
    off_lines = [
        r for r in caplog.records if "-> OFF (G4 floor guard" in r.getMessage()
    ]
    assert len(off_lines) == 1


async def test_noop_cycle_logs_no_switch_line(hass, caplog):
    """V9a: a cycle that changes nothing (desired == current) queues no action
    and therefore logs no switch line."""
    import logging
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    calls: list[tuple[str, str]] = []
    coordinator, sub_id, _data = await _setup(hass, calls)
    _detach_listener(coordinator)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    coordinator._load_charging_active.clear()
    calls.clear()

    inactive = SimpleNamespace(
        load_plans=[SimpleNamespace(load_id=sub_id, active_now=False)]
    )
    with caplog.at_level(logging.INFO):
        caplog.clear()
        await coordinator._apply_load_switching(inactive, dt_util.now())
        await hass.async_block_till_done()

    assert calls == []
    assert not [
        r
        for r in caplog.records
        if "-> ON (" in r.getMessage() or "-> OFF (" in r.getMessage()
    ]


async def test_feedin_requires_confirmed_controlled_load_state(hass):
    """A pending start, disabled gate and telemetry dropout cannot prove service."""
    coordinator, sub_id, _data = await _setup(hass, [], energy_limited=False)
    for plug, enable, expected in (
        ("off", "off", False),
        ("on", "off", False),
        ("on", "on", True),
        ("unavailable", "on", False),
    ):
        hass.states.async_set(PLUG, plug)
        hass.states.async_set(ENABLE, enable)
        state = next(s for s in coordinator._get_load_states() if s.load_id == sub_id)
        assert state.feedin_ready is expected


@pytest.mark.parametrize("minutes", [15, 30, 45])
async def test_forecast_interval_ends_at_booked_subhour_duration(hass, minutes):
    """The public chart must not turn a partial commitment into an hour bar."""
    from dataclasses import replace
    from unittest.mock import patch

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core import plan as actual_plan

    coordinator, sub_id, _data = await _setup(hass, [], energy_limited=False)

    def partial_plan(config, inputs):
        result = actual_plan(config, inputs)
        plans = tuple(
            replace(
                item,
                run_hours=tuple(
                    min(minutes / 60, slot.duration) if on else 0
                    for slot, on in zip(inputs.slots, item.schedule, strict=True)
                ),
            )
            for item in result.load_plans
        )
        assert any(any(item.schedule) for item in plans)
        return replace(result, load_plans=plans)

    with patch(
        "custom_components.battery_manager.coordinator.plan", side_effect=partial_plan
    ):
        data = await coordinator._async_update_data()
    blocks = data["load_plans"][sub_id]["schedule"]
    assert blocks
    for block in blocks:
        duration = dt_util.parse_datetime(block["end"]) - dt_util.parse_datetime(
            block["start"]
        )
        assert duration <= timedelta(minutes=minutes)
    assert any(
        dt_util.parse_datetime(b["end"]) - dt_util.parse_datetime(b["start"])
        == timedelta(minutes=minutes)
        for b in blocks
    )


@pytest.mark.parametrize("power", [0.0, 5.0])
@pytest.mark.parametrize("controlled", [False, True])
async def test_idle_fossibot_never_latches_after_old_recommendation(
    hass, power, controlled
):
    """An end-of-charge recommendation followed by days of standby is normal."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(
        hass, [], with_control_switch=controlled, energy_limited=True
    )
    hass.states.async_set(FOSSI_SOC, "90")
    hass.states.async_set(POWER_FEEDBACK, str(power))
    coordinator._load_plan_active[sub_id] = False
    coordinator._load_freeze_ref[sub_id] = (
        90.0,
        power,
        dt_util.utcnow() - timedelta(days=3),
        True,
    )
    assert coordinator._get_load_states()[0].available
    assert sub_id not in coordinator._load_freeze_ref
    assert sub_id not in coordinator._load_freeze_stale
    coordinator._load_plan_active[sub_id] = True
    assert coordinator._get_load_states()[0].available
    assert sub_id not in coordinator._load_freeze_stale


async def test_idle_freeze_false_positive_recovers_after_reload(hass):
    """Old persisted 90 % / 0 W latches need no sensor change or manual reset."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(hass, [], energy_limited=True)
    # Observe restore before explicitly running the recovery: queued sensor
    # callbacks otherwise clear the latch while storage I/O yields.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    hass.states.async_set(FOSSI_SOC, "90")
    hass.states.async_set(POWER_FEEDBACK, "0")
    coordinator._load_freeze_ref[sub_id] = (
        90.0,
        0.0,
        dt_util.utcnow() - timedelta(hours=7),
        True,
    )
    coordinator._load_freeze_stale.add(sub_id)
    await _roundtrip_guard_state(coordinator)
    assert sub_id in coordinator._load_freeze_stale
    assert coordinator._get_load_states()[0].available
    assert sub_id not in coordinator._load_freeze_stale
    assert sub_id not in coordinator._persistent_payload()["load_freeze_guard"]
    # Fresh SOC below the target becomes plannable using the existing power
    # estimate; the repair must not invent demand while SOC equals the target.
    hass.states.async_set(FOSSI_SOC, "80")
    state = coordinator._get_load_states()[0]
    assert state.available
    assert state.soc_percent == 80


async def test_first_recommendation_does_not_count_preceding_idle_hours(hass):
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(
        hass, [], with_control_switch=False, energy_limited=True
    )
    hass.states.async_set(FOSSI_SOC, "87.5")
    hass.states.async_set(POWER_FEEDBACK, "144")
    coordinator._load_freeze_ref[sub_id] = (
        87.5,
        144.0,
        dt_util.utcnow() - timedelta(days=3),
        False,
    )
    coordinator._load_plan_active[sub_id] = True
    assert coordinator._get_load_states()[0].available
    assert sub_id not in coordinator._load_freeze_stale
    assert dt_util.utcnow() - coordinator._load_freeze_ref[sub_id][2] < timedelta(
        seconds=1
    )


@pytest.mark.parametrize(
    ("plug_state", "frozen_power", "released"),
    [
        ("off", 0.0, True),
        ("on", 0.0, False),
        ("unavailable", 0.0, False),
        ("off", 144.0, False),
    ],
)
async def test_offline_freeze_repair_requires_confirmed_off_and_standby_evidence(
    hass, plug_state, frozen_power, released
):
    """An offline socket is not a confirmed OFF; positive freeze evidence stays."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(hass, [], energy_limited=True)
    hass.states.async_set(PLUG, plug_state)
    hass.states.async_set(FOSSI_SOC, "unavailable")
    hass.states.async_set(POWER_FEEDBACK, "unavailable")
    coordinator._load_freeze_ref[sub_id] = (
        90.0,
        frozen_power,
        dt_util.utcnow() - timedelta(hours=7),
        True,
    )
    coordinator._load_freeze_stale.add(sub_id)
    assert coordinator._get_load_states()[0].available is released
    assert (sub_id not in coordinator._load_freeze_stale) is released


async def test_sleeping_fossibot_repaired_after_reload_can_start_without_wifi(hass):
    """The external socket starts a planned run before onboard telemetry returns."""
    from types import SimpleNamespace

    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.model import LoadPlan

    calls = []
    coordinator, sub_id, _data = await _setup(
        hass, calls, energy_limited=True, min_runtime_min=0, min_off_min=0
    )
    # This test supplies its own plan at both boundaries. Prevent state events
    # from concurrently replacing it with a separate real-time forecast.
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._listeners_setup = False
    if coordinator._debounce_task:
        coordinator._debounce_task.cancel()
        coordinator._debounce_task = None
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(FOSSI_SOC, "unavailable")
    hass.states.async_set(POWER_FEEDBACK, "unavailable")
    coordinator._load_freeze_ref[sub_id] = (
        90.0,
        0.0,
        dt_util.utcnow() - timedelta(days=3),
        True,
    )
    coordinator._load_freeze_stale.add(sub_id)
    coordinator._load_soc_cache[sub_id] = {
        "entity_id": FOSSI_SOC,
        "soc": 90.0,
        "ts": (dt_util.utcnow() - timedelta(days=30)).isoformat(),
    }
    await _roundtrip_guard_state(coordinator)
    state = coordinator._get_load_states()[0]
    assert state.available
    assert state.soc_percent is None  # expired cached 90 % cannot prevent a start
    result = SimpleNamespace(
        load_plans=[
            LoadPlan(
                load_id=sub_id,
                schedule=(True,),
                planned_energy_wh=150.0,
                run_hours=(0.5,),
            )
        ]
    )
    calls.clear()
    await coordinator._apply_load_switching(result, dt_util.now(), (1.0,))
    await hass.async_block_till_done()
    assert ("turn_on", ENABLE) in calls
    assert ("turn_on", PLUG) in calls
    assert sub_id in coordinator._load_run_deadline
    assert hass.states.get(FOSSI_SOC).state == "unavailable"
    # If Wi-Fi never returns, the existing frozen run cap stops the input;
    # missing telemetry must not qualify for seamless deadline extensions.
    await coordinator._apply_load_switching(
        result, coordinator._load_run_deadline[sub_id] + timedelta(seconds=1), (1.0,)
    )
    await hass.async_block_till_done()
    assert hass.states.get(PLUG).state == "off"


async def test_confirmed_off_input_does_not_accumulate_cached_charge_evidence(hass):
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(hass, [], energy_limited=True)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._load_freeze_ref[sub_id] = (
        87.5,
        144.0,
        dt_util.utcnow() - timedelta(days=3),
        True,
    )
    assert coordinator._get_load_states()[0].available
    assert sub_id not in coordinator._load_freeze_ref


async def test_paused_passthrough_resets_freeze_clock_until_charge_gate_reopens(hass):
    """High passthrough with the charge gate OFF must not block the next charge."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(
        hass, [], policy=INPUT_OFF_POLICY_KEEP, power_w=500.0
    )
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(POWER_FEEDBACK, "300")  # above the 125 W standby bar
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._load_plan_active[sub_id] = True
    start = dt_util.utcnow()
    assert coordinator._get_load_states()[0].available
    assert sub_id in coordinator._load_freeze_ref

    # Even an old recommendation must not turn constant downstream power
    # into frozen charging evidence while the timer adapter pauses charging.
    hass.states.async_set(ENABLE, "off")
    for hours in (7, 72):
        with patch.object(
            dt_util, "utcnow", return_value=start + timedelta(hours=hours)
        ):
            assert coordinator._get_load_states()[0].available
            assert sub_id not in coordinator._load_freeze_ref
            assert sub_id not in coordinator._load_freeze_stale
    assert hass.states.get(PLUG).state == "on"

    # Reopening the gate starts a fresh evidence window. A real later freeze
    # is still detected; the preceding three days of passthrough do not count.
    resumed = start + timedelta(hours=72)
    hass.states.async_set(ENABLE, "on")
    with patch.object(dt_util, "utcnow", return_value=resumed):
        assert coordinator._get_load_states()[0].available
        assert coordinator._load_freeze_ref[sub_id][2] == resumed
    with patch.object(
        dt_util, "utcnow", return_value=resumed + timedelta(hours=6, minutes=1)
    ):
        assert not coordinator._get_load_states()[0].available
        assert sub_id in coordinator._load_freeze_stale


@pytest.mark.parametrize("gate_state", ["unknown", "unavailable"])
async def test_unknown_charge_gate_does_not_discard_freeze_evidence(hass, gate_state):
    """A missing gate state is not proof that passthrough charging was paused."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(hass, [], policy=INPUT_OFF_POLICY_KEEP)
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, gate_state)
    hass.states.async_set(POWER_FEEDBACK, "144")
    hass.states.async_set(FOSSI_SOC, "87.5")
    coordinator._load_freeze_ref[sub_id] = (
        87.5,
        144.0,
        dt_util.utcnow() - timedelta(hours=7),
        True,
    )

    assert not coordinator._get_load_states()[0].available
    assert sub_id in coordinator._load_freeze_stale


@pytest.mark.parametrize(
    ("frozen_power", "telemetry_available"),
    [(144.0, True), (144.0, False), (0.0, False)],
)
async def test_charge_gate_off_preserves_existing_freeze_fault(
    hass, frozen_power, telemetry_available
):
    """Gate OFF neither clears a positive latch nor proves a disconnected input."""
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _data = await _setup(hass, [], policy=INPUT_OFF_POLICY_KEEP)
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(
        POWER_FEEDBACK, str(frozen_power) if telemetry_available else "unavailable"
    )
    hass.states.async_set(FOSSI_SOC, "87.5" if telemetry_available else "unavailable")
    coordinator._load_freeze_ref[sub_id] = (
        87.5,
        frozen_power,
        dt_util.utcnow() - timedelta(hours=7),
        True,
    )
    coordinator._load_freeze_stale.add(sub_id)

    assert not coordinator._get_load_states()[0].available
    assert sub_id in coordinator._load_freeze_stale
    assert coordinator._persistent_payload()["load_freeze_guard"][sub_id]["latched"]


# The input relay is a separate ownership obligation from the charge gate.
@pytest.mark.parametrize("output_state", ["on", "unknown", "unavailable", None])
@pytest.mark.parametrize(
    "reason",
    [
        "plan off",
        "manual pause",
        "quantum end",
        "measured grid import",
        "stale-data load shed",
    ],
)
async def test_auto_input_holds_for_mapped_output_even_at_zero_w(
    hass, output_state, reason
):
    from custom_components.battery_manager.load_actuation import input_diagnostics

    calls = []
    coordinator, load_id, data = await _setup(
        hass, calls, output_switch="switch.output", min_runtime_min=0
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set("sensor.output_w", "0", {"unit_of_measurement": "W"})
    if output_state is None:
        hass.states.async_remove("switch.output")
    else:
        hass.states.async_set("switch.output", output_state)
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities[load_id] = PLUG
    coordinator._load_charging_active[load_id] = True
    calls.clear()

    await coordinator._execute_load_switching(
        [(load_id, data, False, True, 0.0, False, reason)]
    )

    assert hass.states.is_state(ENABLE, "off")
    assert hass.states.is_state(PLUG, "on")
    assert ("turn_off", PLUG) not in calls
    assert coordinator._load_plug_owned[load_id]
    assert coordinator._load_charging_active[load_id] is False
    diag = input_diagnostics(coordinator, load_id)["input_control"]
    assert diag["reason"] == (
        "held_passthrough" if output_state == "on" else "held_unknown"
    )
    assert diag["output_power_w"] == 0.0
    assert diag["input_on"] is True
    for flag in ("assumed_state", "restored"):
        hass.states.async_set(PLUG, "off", {flag: True})
        assert (
            input_diagnostics(coordinator, load_id)["input_control"]["input_on"] is None
        )


async def test_output_off_cleanup_works_without_plan_and_preserves_charge_timestamps(
    hass,
):
    from custom_components.battery_manager.load_safety import stop_unsafe_loads

    calls = []
    coordinator, load_id, data = await _setup(
        hass, calls, output_switch="switch.output", min_runtime_min=0
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set("switch.output", "on")
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities[load_id] = PLUG
    coordinator._load_charging_active[load_id] = True
    await coordinator._execute_load_switching([(load_id, data, False, True)])
    stopped = coordinator._last_load_switch[load_id]
    flicker = coordinator._load_last_off[load_id]
    coordinator.data = {"valid": False, "load_plans": {load_id: {}}}
    hass.states.async_set("switch.output", "off")
    calls.clear()

    await asyncio.gather(*await stop_unsafe_loads(coordinator))

    assert ("turn_off", PLUG) in calls
    assert hass.states.is_state(PLUG, "off")
    assert not coordinator._load_plug_owned[load_id]
    assert coordinator._last_load_switch[load_id] == stopped
    assert coordinator._load_last_off[load_id] == flicker
    assert coordinator.data["load_plans"][load_id]["input_control"]["input_on"] is False


async def test_input_cleanup_waits_for_original_input_dwell_without_sleep(hass):
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.load_actuation import input_off_allowed

    calls = []
    coordinator, load_id, _ = await _setup(
        hass, calls, output_switch="switch.output", min_runtime_min=30
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set("switch.output", "off")
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_input_on_since[load_id] = dt_util.now() - timedelta(minutes=29)
    assert not input_off_allowed(coordinator, load_id)
    coordinator._load_input_on_since[load_id] -= timedelta(minutes=2)
    assert input_off_allowed(coordinator, load_id)


async def test_foreign_input_stays_on_with_confirmed_output_off(hass):
    calls = []
    coordinator, load_id, data = await _setup(
        hass, calls, output_switch="switch.output", min_runtime_min=0
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set("switch.output", "off")
    coordinator._load_plug_owned[load_id] = False
    calls.clear()
    await coordinator._execute_load_switching([(load_id, data, False, True)])
    assert hass.states.is_state(ENABLE, "off")
    assert hass.states.is_state(PLUG, "on")
    assert ("turn_off", PLUG) not in calls


async def test_manual_takeover_drops_late_on_ownership_without_switching(hass):
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.load_actuation import (
        ActorRequest,
        reconcile_feedback,
    )

    calls = []
    coordinator, load_id, _ = await _setup(hass, calls)
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    coordinator._load_actor_requests[PLUG] = ActorRequest(
        True, dt_util.now(), "confirmation_failed", "load:" + load_id
    )
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities[load_id] = PLUG
    before_enabled = coordinator.load_bm_enabled(load_id)
    calls.clear()

    coordinator.take_over_load_input(load_id)
    hass.states.async_set(PLUG, "on")
    reconcile_feedback(coordinator)

    assert not coordinator._load_plug_owned[load_id]
    assert PLUG not in coordinator._load_actor_requests
    assert coordinator.load_bm_enabled(load_id) == before_enabled
    assert hass.states.is_state(ENABLE, "off")
    assert calls == []


async def test_external_off_then_on_does_not_reacquire_input(hass):
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.load_actuation import (
        ActorRequest,
        reconcile_feedback,
    )

    calls = []
    coordinator, load_id, _ = await _setup(hass, calls)
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities[load_id] = PLUG
    coordinator._load_actor_requests[PLUG] = ActorRequest(
        True, dt_util.now() - timedelta(minutes=1), "confirmed", "load:" + load_id
    )
    hass.states.async_set(PLUG, "off")
    reconcile_feedback(coordinator)
    hass.states.async_set(PLUG, "on")
    reconcile_feedback(coordinator)
    assert not coordinator._load_plug_owned[load_id]


async def test_failed_input_cleanup_marks_charging_stopped_once(hass):
    from homeassistant.exceptions import HomeAssistantError

    calls = []
    coordinator, load_id, data = await _setup(hass, calls)
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_charging_active[load_id] = True

    async def fail_input(call):
        if call.data["entity_id"] == PLUG:
            raise HomeAssistantError("offline")
        hass.states.async_set(call.data["entity_id"], "off")

    hass.services.async_register("homeassistant", "turn_off", fail_input)
    await coordinator._execute_load_switching([(load_id, data, False, True)])
    stopped = coordinator._last_load_switch[load_id]
    assert coordinator._load_charging_active[load_id] is False
    assert coordinator._load_plug_owned[load_id] is True
    await coordinator._execute_load_switching([(load_id, data, False, True)])
    assert coordinator._last_load_switch[load_id] == stopped


async def test_owned_input_binding_restores_only_matching_entity(hass):
    calls = []
    coordinator, load_id, _ = await _setup(hass, calls)
    coordinator._listeners_setup = False
    entry = coordinator.entry
    hass.states.async_set(PLUG, "on")
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities[load_id] = PLUG
    await coordinator.async_flush_persistent_state()
    coordinator._load_plug_owned.clear()
    coordinator._load_plug_owned_entities.clear()
    await coordinator.async_load_persistent_state()
    assert coordinator._load_plug_owned[load_id]

    # Complete the lifecycle before changing wiring. Leaving the automatic
    # reload queued races HA shutdown and can register the next learner's
    # nightly timer after the stop event has already been handled.
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    hass.config_entries.async_update_subentry(
        entry,
        entry.subentries[load_id],
        data={
            **entry.subentries[load_id].data,
            CONF_LOAD_CONTROL_SWITCH: "switch.rewired",
        },
    )
    # Restoration must be observed before a new valid plan can independently
    # acquire the new plug. An existing ON is never an ownership proof.
    for entity in (
        "sensor.test_soc",
        "sensor.pv_today",
        "sensor.pv_tomorrow",
        "sensor.pv_day_after",
    ):
        hass.states.async_set(entity, "unavailable")
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        restored = hass.data[DOMAIN][entry.entry_id]
        assert restored is not coordinator
        assert not restored._load_plug_owned.get(load_id, False)
        assert load_id not in restored._load_plug_owned_entities
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_unbound_legacy_boolean_cannot_grant_input_ownership(hass):
    calls = []
    coordinator, load_id, _ = await _setup(hass, calls)
    coordinator._listeners_setup = False
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities.clear()
    await coordinator.async_flush_persistent_state()
    await coordinator.async_load_persistent_state()
    assert not coordinator._load_plug_owned.get(load_id, False)


async def test_output_turning_on_during_gate_confirmation_prevents_input_off(hass):
    calls = []
    coordinator, load_id, data = await _setup(
        hass, calls, output_switch="switch.output", min_runtime_min=0
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set("switch.output", "off")
    coordinator._load_plug_owned[load_id] = True

    async def gate_off_with_new_output(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        hass.states.async_set(entity, "off")
        if entity == ENABLE:
            hass.states.async_set("switch.output", "on")

    hass.services.async_register("homeassistant", "turn_off", gate_off_with_new_output)
    calls.clear()
    await coordinator._execute_load_switching([(load_id, data, False, True)])
    assert ("turn_off", PLUG) not in calls
    assert hass.states.is_state(PLUG, "on")
    assert coordinator._load_plug_owned[load_id]


async def test_gate_off_failure_does_not_confirm_pause(hass):
    from homeassistant.exceptions import HomeAssistantError

    calls = []
    coordinator, load_id, data = await _setup(
        hass, calls, output_switch="switch.output", min_runtime_min=0
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set("switch.output", "off")
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_charging_active[load_id] = True
    before = coordinator._last_load_switch.get(load_id)

    async def unavailable_gate(call):
        calls.append(("turn_off", call.data["entity_id"]))
        raise HomeAssistantError("gate unreachable")

    hass.services.async_register("homeassistant", "turn_off", unavailable_gate)
    calls.clear()
    await coordinator._execute_load_switching([(load_id, data, False, True)])
    assert coordinator._load_charging_active[load_id] is True
    assert coordinator._last_load_switch.get(load_id) == before
    assert ("turn_off", PLUG) not in calls


async def test_feedback_republishes_input_diagnostics_without_a_plan(hass):
    from custom_components.battery_manager.load_actuation import reconcile_feedback

    calls = []
    coordinator, load_id, _ = await _setup(hass, calls, output_switch="switch.output")
    coordinator._listeners_setup = False
    coordinator.data = {"valid": False, "load_plans": {load_id: {}}}
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set("switch.output", "on")
    hass.states.async_set(POWER_FEEDBACK, "0.012", {"unit_of_measurement": "kW"})
    reconcile_feedback(coordinator)
    diag = coordinator.data["load_plans"][load_id]["input_control"]
    assert diag["input_on"] is True
    assert diag["charging"] is None  # no physical battery feedback configured
    assert diag["paused_input_power_w"] is None  # device input is not the wall plug
    hass.states.async_set("switch.output", "unavailable")
    reconcile_feedback(coordinator)
    assert coordinator.data["load_plans"][load_id]["input_control"]["output_on"] is None


async def test_storage_settings_are_mapped_for_ordinary_energy_limited_load(hass):
    from custom_components.battery_manager.const import (
        CONF_LOAD_ETA_CHARGE,
        CONF_LOAD_MAX_CHARGE_POWER_W,
        CONF_LOAD_RECOVERY_SOC,
    )

    calls = []
    coordinator, load_id, data = await _setup(hass, calls)
    coordinator._listeners_setup = False
    original = next(
        load
        for load in coordinator.build_system_config().loads
        if load.load_id == load_id
    )
    assert original.recovery_soc_percent is None
    hass.config_entries.async_update_subentry(
        coordinator.entry,
        coordinator.entry.subentries[load_id],
        data={
            **data,
            CONF_LOAD_RECOVERY_SOC: 45.0,
            CONF_LOAD_ETA_CHARGE: 0.85,
            CONF_LOAD_MAX_CHARGE_POWER_W: 250.0,
        },
    )
    mapped = next(
        load
        for load in coordinator.build_system_config().loads
        if load.load_id == load_id
    )
    assert mapped.recovery_soc_percent == 45.0
    assert mapped.eta_charge == 0.85
    assert mapped.max_charge_power_w == 250.0


def test_consumption_uncertainty_requires_complete_ac_and_dc_coverage():
    from datetime import UTC, datetime

    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    start = datetime(2026, 10, 27, 12, 30, tzinfo=UTC)
    slot = HourSlot(
        index=0,
        start=start,
        duration=0.5,
        hour_of_day=12,
        pv_wh=0.0,
        ac_wh=50.0,
        dc_wh=25.0,
    )
    inputs = PlanInputs(now=start, start_soc_percent=50.0, slots=(slot,))
    prediction = {
        "start": start.isoformat(),
        "ac": {"source": "learned", "p50_w": 100.0, "p80_w": 140.0},
        "dc": {"source": "learned", "p50_w": 50.0, "p80_w": 70.0},
    }
    snapshot = BatteryManagerCoordinator._consumption_uncertainty_snapshot(
        inputs, [prediction]
    )
    assert snapshot is not None
    assert snapshot.intervals[0].ac_p80_minus_p50_wh == 20.0
    assert snapshot.intervals[0].dc_p80_minus_p50_wh == 10.0
    prediction["dc"]["p80_w"] = None
    assert (
        BatteryManagerCoordinator._consumption_uncertainty_snapshot(
            inputs, [prediction]
        )
        is None
    )
    prediction["dc"]["p80_w"] = 70.0
    prediction["dc"]["source"] = "static"
    assert (
        BatteryManagerCoordinator._consumption_uncertainty_snapshot(
            inputs, [prediction]
        )
        is None
    )
    assert (
        BatteryManagerCoordinator._consumption_uncertainty_snapshot(inputs, []) is None
    )


def test_consumption_uncertainty_keeps_both_dst_fold_intervals():
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
    from custom_components.battery_manager.core.model import HourSlot, PlanInputs

    zone = ZoneInfo("Europe/Berlin")
    starts = [datetime(2026, 10, 25, 2, tzinfo=zone, fold=fold) for fold in (0, 1)]
    slots = tuple(
        HourSlot(
            index=index,
            start=start,
            duration=1.0,
            hour_of_day=2,
            pv_wh=0.0,
            ac_wh=50.0,
            dc_wh=25.0,
        )
        for index, start in enumerate(starts)
    )
    inputs = PlanInputs(now=starts[0], start_soc_percent=50.0, slots=slots)
    predictions = [
        {
            "start": start.isoformat(),
            "ac": {"source": "learned", "p50_w": 100.0, "p80_w": 110.0 + index * 10},
            "dc": {"source": "learned", "p50_w": 50.0, "p80_w": 60.0},
        }
        for index, start in enumerate(starts)
    ]
    snapshot = BatteryManagerCoordinator._consumption_uncertainty_snapshot(
        inputs, predictions
    )
    assert snapshot is not None
    first, second = snapshot.intervals
    assert first.end == second.start
    assert first.start.tzinfo == UTC
    assert first.ac_p80_minus_p50_wh == 10.0
    assert second.ac_p80_minus_p50_wh == 20.0


async def test_physical_charging_feedback_and_wall_input_meter_are_independent(hass):
    from custom_components.battery_manager.load_actuation import input_diagnostics

    calls = []
    coordinator, load_id, _ = await _setup(
        hass,
        calls,
        charging_feedback="binary_sensor.battery_charging",
        input_power="sensor.matter_wall_input",
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0", {"unit_of_measurement": "W"})
    hass.states.async_set(
        "sensor.matter_wall_input", "0.006", {"unit_of_measurement": "kW"}
    )
    hass.states.async_set("binary_sensor.battery_charging", "on")
    control = input_diagnostics(coordinator, load_id)["input_control"]
    assert control["charge_enable"] is False
    assert control["charging"] is True  # contradictory feedback stays visible
    assert control["paused_input_power_w"] == 6.0
    hass.states.async_set("binary_sensor.battery_charging", "off")
    assert input_diagnostics(coordinator, load_id)["input_control"]["charging"] is False
    hass.states.async_set("binary_sensor.battery_charging", "unavailable")
    hass.states.async_set("sensor.matter_wall_input", "unknown")
    control = input_diagnostics(coordinator, load_id)["input_control"]
    assert control["charging"] is None
    assert control["paused_input_power_w"] is None


@pytest.mark.parametrize("output_state", ["on", "unknown", "unavailable", None])
@pytest.mark.parametrize(
    "reason",
    [
        "plan off",
        "manual pause",
        "quantum end",
        "measured grid import",
        "stale-data load shed",
    ],
)
async def test_legacy_output_mapping_without_charge_gate_retains_effective_stop(
    hass, output_state, reason
):
    """An existing invalid mapping cannot disable its only stop actuator."""
    calls = []
    coordinator, load_id, data = await _setup(
        hass,
        calls,
        output_switch="switch.output",
        charge_enable=None,
        min_runtime_min=0,
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    if output_state is None:
        hass.states.async_remove("switch.output")
    else:
        hass.states.async_set("switch.output", output_state)
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_charging_active[load_id] = True
    calls.clear()

    await coordinator._execute_load_switching(
        [(load_id, data, False, True, 0.0, False, reason)]
    )

    assert ("turn_off", PLUG) in calls
    assert hass.states.is_state(PLUG, "off")
    assert coordinator._load_charging_active[load_id] is False


async def test_queued_external_off_on_revokes_ownership_before_both_callbacks(hass):
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.load_actuation import ActorRequest

    calls = []
    coordinator, load_id, _ = await _setup(hass, calls)
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "off")
    await hass.async_block_till_done()
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities[load_id] = PLUG
    coordinator._load_input_on_since[load_id] = dt_util.now() - timedelta(minutes=1)
    coordinator._load_actor_requests[PLUG] = ActorRequest(
        True, dt_util.now() - timedelta(minutes=1), "confirmed", "load:" + load_id
    )

    # Do not yield: both events are queued while the final current state is ON.
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PLUG, "on")
    await hass.async_block_till_done()

    assert hass.states.is_state(PLUG, "on")
    assert coordinator._load_plug_owned[load_id] is False
    assert load_id not in coordinator._load_plug_owned_entities
    assert PLUG not in coordinator._load_actor_requests


async def test_input_telemetry_publishes_without_an_economic_replan(hass, monkeypatch):
    from unittest.mock import Mock

    calls = []
    coordinator, load_id, _ = await _setup(
        hass,
        calls,
        charging_feedback="binary_sensor.battery_charging",
        input_power="sensor.wall_input",
    )
    schedule = Mock()
    monkeypatch.setattr(coordinator, "_schedule_replan", schedule)
    coordinator.data = {"valid": False, "load_plans": {load_id: {}}}
    assert "sensor.wall_input" in coordinator._tracked_entities()
    assert "sensor.wall_input" not in coordinator._tracked_entities(planning_only=True)
    assert "binary_sensor.battery_charging" not in coordinator._tracked_entities(
        planning_only=True
    )
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set("binary_sensor.battery_charging", "off")
    hass.states.async_set("sensor.wall_input", "6", {"unit_of_measurement": "W"})
    await hass.async_block_till_done()
    control = coordinator.data["load_plans"][load_id]["input_control"]
    assert control["paused_input_power_w"] == 6.0
    assert control["charging"] is False
    schedule.assert_not_called()


async def test_nonstorage_load_ignores_retained_storage_charge_parameters(hass):
    from custom_components.battery_manager.const import (
        CONF_LOAD_ETA_CHARGE,
        CONF_LOAD_MAX_CHARGE_POWER_W,
        CONF_LOAD_RECOVERY_SOC,
    )

    calls = []
    coordinator, load_id, data = await _setup(hass, calls, energy_limited=False)
    coordinator._listeners_setup = False
    hass.config_entries.async_update_subentry(
        coordinator.entry,
        coordinator.entry.subentries[load_id],
        data={
            **data,
            CONF_LOAD_RECOVERY_SOC: 45.0,
            CONF_LOAD_ETA_CHARGE: 0.85,
            CONF_LOAD_MAX_CHARGE_POWER_W: 250.0,
        },
    )
    mapped = next(
        load
        for load in coordinator.build_system_config().loads
        if load.load_id == load_id
    )
    assert mapped.recovery_soc_percent is None
    assert mapped.eta_charge == 1.0
    assert mapped.max_charge_power_w is None


@pytest.mark.parametrize("output_state", ["on", "off", None])
async def test_keep_on_diagnosis_names_policy_independently_of_output(
    hass, output_state
):
    from custom_components.battery_manager.load_actuation import input_diagnostics

    calls = []
    coordinator, load_id, data = await _setup(
        hass,
        calls,
        policy=INPUT_OFF_POLICY_KEEP,
        output_switch="switch.output" if output_state is not None else None,
    )
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "off")
    if output_state is not None:
        hass.states.async_set("switch.output", output_state)
    calls.clear()
    await coordinator._execute_load_switching([(load_id, data, False, True)])
    control = input_diagnostics(coordinator, load_id)["input_control"]
    assert control["reason"] == "held_policy"
    assert control["output_on"] == (
        None if output_state is None else output_state == "on"
    )
    assert ("turn_off", PLUG) not in calls
    assert hass.states.is_state(PLUG, "on")


async def test_recommendation_only_input_diagnostics_preserve_unknown_feedback(hass):
    from custom_components.battery_manager.load_actuation import (
        input_diagnostics,
        reconcile_feedback,
    )

    calls = []
    coordinator, load_id, data = await _setup(hass, calls, with_control_switch=False)
    assert coordinator._charging_is_active(data) is None
    control = input_diagnostics(coordinator, load_id)["input_control"]
    assert control["input_on"] is None
    assert control["charge_enable"] is None
    assert control["charging"] is None
    assert control["paused_input_power_w"] is None
    for raw, attrs, expected in (
        ("unavailable", {}, None),
        ("0", {"unit_of_measurement": "W"}, 0),
        ("0.2", {"unit_of_measurement": "kW"}, 200),
        ("200", {"unit_of_measurement": "W", "restored": True}, None),
    ):
        hass.states.async_set(POWER_FEEDBACK, raw, attrs)
        evidence = input_diagnostics(coordinator, load_id)["input_control"]
        assert evidence["meter_w"] == expected
        assert coordinator._get_load_states()[0].measured_power_w is None
    reconcile_feedback(coordinator)


async def test_input_takeover_button_relinquishes_only_ownership(hass):
    from homeassistant.helpers import entity_registry as er
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.load_actuation import ActorRequest

    calls = []
    coordinator, load_id, _ = await _setup(hass, calls)
    coordinator._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    coordinator._load_plug_owned[load_id] = True
    coordinator._load_plug_owned_entities[load_id] = PLUG
    coordinator._load_plan_active[load_id] = True
    coordinator._load_actor_requests[PLUG] = ActorRequest(
        True, dt_util.now(), "confirmed", "load:" + load_id
    )
    button_entity = er.async_get(hass).async_get_entity_id(
        "button",
        DOMAIN,
        f"{coordinator.entry.entry_id}_load_input_takeover_{load_id}",
    )
    assert button_entity is not None
    calls.clear()
    await hass.services.async_call(
        "button", "press", {"entity_id": button_entity}, blocking=True
    )
    assert coordinator._load_plug_owned[load_id] is False
    assert load_id not in coordinator._load_plug_owned_entities
    assert PLUG not in coordinator._load_actor_requests
    assert coordinator._load_plan_active[load_id] is True
    assert coordinator.load_bm_enabled(load_id)
    assert hass.states.is_state(PLUG, "on")
    assert hass.states.is_state(ENABLE, "on")
    assert calls == []


async def test_action_buttons_route_to_their_matching_load_and_cascade(
    hass, monkeypatch
):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from custom_components.battery_manager.button import (
        CascadeFaultResetButton,
        SurplusLoadPowerCalibrationButton,
    )
    from custom_components.battery_manager.const import SUBENTRY_TYPE_CASCADE

    calls = []
    coordinator, load_id, _ = await _setup(hass, calls)
    calibrate = AsyncMock()
    reset = AsyncMock()
    monkeypatch.setattr(coordinator, "async_toggle_load_power_calibration", calibrate)
    monkeypatch.setattr(coordinator, "async_reset_cascade_fault", reset)
    calibration_button = SurplusLoadPowerCalibrationButton(coordinator, load_id, "Load")
    assert calibration_button.available
    await calibration_button.async_press()
    calibrate.assert_awaited_once_with(load_id)
    reset.assert_not_awaited()
    cascade_entry = MockConfigEntry(
        domain=DOMAIN,
        subentries_data=[
            ConfigSubentryData(
                data={},
                subentry_type=SUBENTRY_TYPE_CASCADE,
                title="Matching cascade",
                unique_id=None,
            )
        ],
    )
    cascade_id = next(iter(cascade_entry.subentries))
    cascade_coordinator = SimpleNamespace(
        entry=cascade_entry,
        integration_version=coordinator.integration_version,
        async_reset_cascade_fault=reset,
    )
    cascade_button = CascadeFaultResetButton(cascade_coordinator, cascade_id, "Cascade")
    assert cascade_button.available
    await cascade_button.async_press()
    reset.assert_awaited_once_with(cascade_id)
    assert calibrate.await_count == 1


@pytest.mark.parametrize(
    "plug_state,gate_state,already_on",
    [
        ("on", "on", True),
        ("on", "off", False),
        ("off", "on", False),
        ("unavailable", "on", False),
        ("on", "unavailable", False),
    ],
)
async def test_storage_continuation_requires_reported_active_charge_path(
    hass, plug_state, gate_state, already_on
):
    """Only a known active path can waive a new storage action's minimums."""
    from homeassistant.util import dt as dt_util

    coordinator, load_id, _ = await _setup(hass, [])
    hass.states.async_set(PLUG, plug_state)
    hass.states.async_set(ENABLE, gate_state)
    state = next(
        item
        for item in coordinator._get_load_states(dt_util.now())
        if item.load_id == load_id
    )
    assert state.on is already_on


async def test_nonstorage_load_removes_stale_power_calibration_action(hass):
    from homeassistant.helpers import entity_registry as er

    from custom_components.battery_manager import button

    calls = []
    coordinator, load_id, _ = await _setup(hass, calls, energy_limited=False)
    registry = er.async_get(hass)
    unique = f"{coordinator.entry.entry_id}_load_power_calibrate_{load_id}"
    stale = registry.async_get_or_create(
        "button",
        DOMAIN,
        unique,
        config_entry=coordinator.entry,
        config_subentry_id=load_id,
    )
    assert registry.async_get(stale.entity_id) is not None
    await button.async_setup_entry(
        hass, coordinator.entry, lambda _entities, **_kwargs: None
    )
    assert registry.async_get_entity_id("button", DOMAIN, unique) is None
    assert not coordinator.power_calibration_supported(load_id)


async def test_soc_diagnostic_publication_survives_reread_and_sleep(hass):
    """Rereading is not a publication, nor is unavailable a new observation."""

    coordinator, sub_id, _ = await _setup(hass, [])
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    published = hass.states.get(FOSSI_SOC).last_reported
    now = published + timedelta(hours=41)
    [state] = coordinator._get_load_states(now)
    assert state.soc_observed_at == published
    assert coordinator._load_soc_cache[sub_id]["ts"] == published.isoformat()
    live = coordinator._load_soc_observations[sub_id]
    assert live == {
        "source": "live-source",
        "soc_percent": 40.0,
        "observed_at": published.isoformat(),
        "age_seconds": 41 * 3600,
        "captured_at": now.isoformat(),
    }
    hass.states.async_set(FOSSI_SOC, "unknown")
    coordinator._get_load_states(now + timedelta(minutes=1))
    cached = coordinator._load_soc_observations[sub_id]
    assert cached["source"] == "cached"
    assert cached["soc_percent"] == live["soc_percent"]
    assert cached["observed_at"] == live["observed_at"]
    assert cached["age_seconds"] == 41 * 3600 + 60
    assert sub_id not in coordinator._load_soc_stale


@pytest.mark.parametrize(
    ("entity", "cache_hours", "stamp", "source"),
    [
        (FOSSI_SOC, 1, None, "cached"),  # pre-0.64.1 cache
        (FOSSI_SOC, 1, "bad", "unknown"),
        (FOSSI_SOC, 1, "2026-10-01T00:00:00", "unknown"),  # naive
        (FOSSI_SOC, 1, "2099-01-01T00:00:00Z", "unknown"),
        (FOSSI_SOC, 1, "2000-01-01T00:00:00Z", "unknown"),
        ("sensor.other_battery", 1, None, "unknown"),
        (FOSSI_SOC, 169, None, "unknown"),
    ],
)
async def test_soc_diagnostic_unknown_age_never_uses_cache_reread_time(
    hass, entity, cache_hours, stamp, source
):
    from homeassistant.util import dt as dt_util

    coordinator, sub_id, _ = await _setup(hass, [])
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    now = dt_util.utcnow()
    coordinator._load_soc_cache[sub_id] = {
        "entity_id": entity,
        "soc": 64.8,
        "ts": (now - timedelta(hours=cache_hours)).isoformat(),
        "observed_at": stamp,
    }
    hass.states.async_set(FOSSI_SOC, "unavailable")
    states = coordinator._get_load_states(now)
    observation = coordinator._load_soc_observations[sub_id]
    assert observation["source"] == source
    assert observation["observed_at"] is None
    assert observation["age_seconds"] is None
    assert observation["soc_percent"] == states[0].soc_percent
    assert states[0].soc_percent == (64.8 if source == "cached" else None)


async def test_soc_diagnostic_plan_capture_is_coherent_during_async_planning(hass):
    """A concurrent diagnostic reread cannot relabel the in-flight plan value."""
    coordinator, sub_id, _ = await _setup(hass, [])
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    original_plan = coordinator._async_plan
    expected = None

    async def plan_with_new_read(*args, **kwargs):
        nonlocal expected
        if expected is None:
            expected = dict(coordinator._load_soc_observations[sub_id])
            hass.states.async_set(FOSSI_SOC, "77")
            coordinator._get_load_states()
        return await original_plan(*args, **kwargs)

    with patch.object(coordinator, "_async_plan", side_effect=plan_with_new_read):
        result = await coordinator._async_update_data()
    plan = result["load_plans"][sub_id]
    assert expected["soc_percent"] == 40.0
    assert plan["soc_percent"] == 40.0
    assert plan["soc_observation"] == expected
    assert coordinator._load_soc_observations[sub_id]["soc_percent"] == 77.0


@pytest.mark.parametrize("gap_inside", [False, True])
def test_learned_recharge_coverage_stops_at_each_fixed_anchor(gap_inside):
    from dataclasses import replace
    from datetime import UTC, datetime, timedelta

    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
    from custom_components.battery_manager.core.model import (
        BatteryParams,
        ConverterParams,
        HourSlot,
        PlanInputs,
        ReserveParams,
        SupportParams,
        SystemConfig,
    )
    from custom_components.battery_manager.core.optimize import plan
    from custom_components.battery_manager.core.recharge import uncertainty_wh

    now = datetime(2026, 10, 27, tzinfo=UTC)
    config = SystemConfig(
        battery=BatteryParams(1000, 5, 95, 1, 1),
        charger=ConverterParams(1000, 1, 0),
        inverter=ConverterParams(1000, 1, 0),
        support=SupportParams(configured=True, coordinated=True, dc48_available=False),
        reserve=ReserveParams(True, 1),
    )
    config = replace(config, control=replace(config.control, soc_buffer_percent=0))
    # A timed release splits 00:00-01:00 in the plan. The 02:00 solar
    # hour gives the fixed proof endpoint at 03:00.
    series = (
        (0, 0.25, 0, 25),
        (0.25, 0.75, 0, 75),
        (1, 1, 0, 600),
        (2, 1, 325, 0),
        (3, 1, 0, 0),
    )
    slots = tuple(
        HourSlot(
            index,
            now + timedelta(hours=hour),
            duration,
            int(hour),
            pv,
            ac,
            0,
            pv_p10_wh=pv,
        )
        for index, (hour, duration, pv, ac) in enumerate(series)
    )
    inputs = PlanInputs(now, 80, slots)
    predictions = [
        {
            "start": (now + timedelta(hours=hour)).isoformat(),
            "ac": {"source": "learned", "p50_w": 100, "p80_w": 104},
            "dc": {"source": "learned", "p50_w": 0, "p80_w": 0},
        }
        for hour in range(4)
        if hour != (1 if gap_inside else 3)
    ]
    snapshot = BatteryManagerCoordinator._consumption_uncertainty_snapshot(
        inputs, predictions
    )

    assert snapshot is not None
    assert snapshot.intervals[0].start == now
    assert uncertainty_wh(
        snapshot, now + timedelta(minutes=15), now + timedelta(hours=1), config
    ) == pytest.approx(3)
    nominal = plan(config, replace(inputs, consumption_uncertainty=snapshot)).trajectory
    legacy = plan(config, inputs).trajectory
    summary = nominal.reserve_decision.recharge
    assert summary.validations <= 32
    assert nominal.end_soc_percent == pytest.approx(legacy.end_soc_percent)
    assert bool(summary.certificates) is not gap_inside
    if gap_inside:
        assert "consumption_coverage" in summary.rejection_reasons
        assert nominal.total_import_wh == pytest.approx(legacy.total_import_wh)
    else:
        assert all(
            cert.anchor == now + timedelta(hours=3) for cert in summary.certificates
        )
        assert nominal.total_import_wh < legacy.total_import_wh


@pytest.mark.parametrize("quality", ["restored", "assumed_state", "expired"])
async def test_sleeping_storage_does_not_renew_soc_or_disable_charging(hass, quality):
    """A missing device observation cannot refresh the last known SOC."""
    coordinator, load_id, _ = await _setup(hass, [])
    coordinator._unsub_state_listener()
    coordinator._unsub_state_listener = None
    coordinator._load_soc_cache.clear()
    hass.states.async_set(
        FOSSI_SOC, "84", {quality: True} if quality != "expired" else {}
    )
    reported = hass.states.get(FOSSI_SOC).last_reported
    now = reported + (timedelta(days=8) if quality == "expired" else timedelta(0))
    [storage] = coordinator._get_load_states(now)
    assert storage.available and storage.soc_percent is None
    assert storage.soc_source == "missing"
    assert load_id not in coordinator._load_soc_cache
    hass.states.async_set(FOSSI_SOC, "unavailable")
    [still_sleeping] = coordinator._get_load_states(now + timedelta(minutes=1))
    assert still_sleeping.available and still_sleeping.soc_percent is None
    hass.states.async_set(FOSSI_SOC, "83")
    observed = hass.states.get(FOSSI_SOC).last_reported
    [awake] = coordinator._get_load_states(observed)
    assert awake.soc_percent == 83 and awake.soc_observed_at == observed


@pytest.mark.parametrize("quality", ["restored", "assumed_state", "old", "future"])
async def test_expired_storage_deadline_requires_current_soc(hass, freezer, quality):
    """A value usable for planning cannot substitute for active supervision."""
    from homeassistant.util import dt as dt_util

    coordinator, load_id, data = await _setup(hass, [])
    now = dt_util.utcnow()
    freezer.move_to(now - timedelta(minutes=10))
    attributes = {quality: True} if quality in {"restored", "assumed_state"} else {}
    if quality != "old":
        freezer.move_to(now + timedelta(seconds=1) if quality == "future" else now)
    hass.states.async_set(FOSSI_SOC, "42", attributes)
    freezer.move_to(now)
    assert not coordinator._seamless_extension_ok(load_id, data)


@pytest.mark.parametrize("offset_s", [-0.01, 0.0, 0.01])
async def test_calibration_confirm_deadline_starts_after_slow_service(
    hass, monkeypatch, offset_s
):
    """A slow input service does not consume its physical feedback window."""
    from custom_components.battery_manager import load_actuation
    from custom_components.battery_manager.const import (
        POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S,
    )

    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    c._floor_guard_active = True
    for actor in (ENABLE, PLUG):
        hass.states.async_set(actor, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")

    loop = asyncio.get_running_loop()
    real_time = loop.time
    now = [real_time()]
    service_duration_s = 15.0
    subscribed = {actor: asyncio.Event() for actor in (ENABLE, PLUG)}
    activation_result = asyncio.Event()
    real_track = load_actuation.async_track_state_change_event
    real_diag = c._set_power_calibration_diag
    on_contexts = {}

    def track(hass, entities, callback):
        unsubscribe = real_track(hass, entities, callback)
        for actor in entities:
            if actor in subscribed:
                subscribed[actor].set()
        return unsubscribe

    async def turn_on(call):
        actor = call.data["entity_id"]
        calls.append(("turn_on", actor))
        on_contexts[actor] = call.context
        if actor == PLUG:
            now[0] += service_duration_s

    def diag(load_id, **values):
        real_diag(load_id, **values)
        if values.get("state") in {"waiting_for_power", "failed"}:
            activation_result.set()

    monkeypatch.setattr(load_actuation, "async_track_state_change_event", track)
    monkeypatch.setattr(c, "_set_power_calibration_diag", diag)
    hass.services.async_register("homeassistant", "turn_on", turn_on)
    calls.clear()
    with monkeypatch.context() as virtual:
        virtual.setattr(loop, "time", lambda: now[0])
        await c.async_toggle_load_power_calibration(lid)
        task = c._load_power_calibration_task
        assert task is not None
        await subscribed[ENABLE].wait()
        now[0] += 20.0
        hass.states.async_set(ENABLE, "on", context=on_contexts[ENABLE])
        await subscribed[PLUG].wait()
        deadline = now[0] + POWER_CALIBRATION_ACTOR_CONFIRM_TIMEOUT_S
        now[0] = deadline + offset_s
        if offset_s > 0:
            # Keep elapsed time moving while the failure path runs feedback
            # cleanup and its independent scheduler callbacks.
            shift = now[0] - real_time()
            virtual.setattr(loop, "time", lambda: real_time() + shift)
        hass.states.async_set(PLUG, "on", context=on_contexts[PLUG])
        if offset_s > 0:
            await asyncio.wait_for(activation_result.wait(), 2.0)
            await asyncio.wait_for(task, 2.0)
        else:
            await activation_result.wait()
    if offset_s <= 0:
        assert c.load_power_calibration_diagnostics(lid)["state"] == "waiting_for_power"
        await c.async_toggle_load_power_calibration(lid)
    else:
        assert c.load_power_calibration_diagnostics(lid)["state"] == "failed"
    assert c._load_power_calibration_task is None
    assert c._load_power_calibration_restored is None
    assert hass.states.is_state(PLUG, "off")
    assert hass.states.is_state(ENABLE, "off")
    assert [actor for service, actor in calls if service == "turn_on"] == [ENABLE, PLUG]


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("reassigned", ["replacement", "output", "same_input"])
async def test_calibration_recovery_targets_the_persisted_binding_after_rebind(
    hass, monkeypatch, restart, reassigned
):
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.battery_manager import coordinator as coordinator_module

    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    c._floor_guard_active = True
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_POLL_S", 0.001)
    for actor in (PLUG, ENABLE):
        hass.states.async_set(actor, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")

    async def turn_on(call):
        actor = call.data["entity_id"]
        calls.append(("turn_on", actor))
        hass.states.async_set(actor, "on", context=call.context)

    async def turn_off(call):
        actor = call.data["entity_id"]
        calls.append(("turn_off", actor))
        if actor == ENABLE and reassigned != "same_input":
            raise HomeAssistantError("old gate did not accept OFF")
        hass.states.async_set(actor, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    await c.async_toggle_load_power_calibration(lid)
    task = c._load_power_calibration_task
    await _wait_for_calibration_state(c, lid, "waiting_for_power")
    old_binding = c._load_power_calibration_binding
    assert old_binding is not None and old_binding.stop_plug

    new_input = PLUG if reassigned == "same_input" else "switch.replacement_input"
    new_gate = "input_boolean.replacement_gate"
    reload_ready, resume_reload = asyncio.Event(), asyncio.Event()
    real_reload = hass.config_entries.async_reload

    async def delayed_reload(entry_id):
        reload_ready.set()
        await resume_reload.wait()
        return await real_reload(entry_id) if restart else True

    monkeypatch.setattr(hass.config_entries, "async_reload", delayed_reload)
    hass.config_entries.async_update_subentry(
        c.entry,
        c.entry.subentries[lid],
        data={
            **data,
            CONF_LOAD_CONTROL_SWITCH: new_input,
            CONF_LOAD_CHARGE_ENABLE: new_gate,
            **({CONF_LOAD_OUTPUT_SWITCH: ENABLE} if reassigned == "output" else {}),
        },
    )
    for actor in (new_input, new_gate):
        if actor != PLUG:
            hass.states.async_set(actor, "on")
    calls.clear()
    await reload_ready.wait()
    try:
        await task
        assert c._load_power_calibration_binding == old_binding
        assert calls == ([] if reassigned == "output" else [("turn_off", ENABLE)])
        assert hass.states.is_state(PLUG, "on")
        calls.clear()
    finally:
        resume_reload.set()

    await hass.async_block_till_done()
    if restart:
        reloaded = hass.data[DOMAIN][c.entry.entry_id]
        assert reloaded._load_power_calibration_binding == old_binding
        if reassigned in ("output", "same_input"):
            assert calls == []
        else:
            assert calls and all(call == ("turn_off", ENABLE) for call in calls)
    assert hass.states.is_state(new_input, "on")
    assert hass.states.is_state(new_gate, "on")
    assert hass.states.is_state(PLUG, "on")


async def test_calibration_button_keeps_registry_identity_after_manual_reload(hass):
    from homeassistant.helpers import entity_registry as er

    c, lid, _ = await _setup(hass, [])
    registry = er.async_get(hass)
    entry_id = c.entry.entry_id
    unique_id = f"{entry_id}_load_power_calibrate_{lid}"
    entity_id = registry.async_get_entity_id("button", DOMAIN, unique_id)
    assert entity_id is not None
    c.set_load_enabled(lid, False)

    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry_id]
    assert registry.async_get_entity_id("button", DOMAIN, unique_id) == entity_id
    assert hass.states.is_state(entity_id, "unavailable")

    reloaded.set_load_enabled(lid, True)
    reloaded.async_update_listeners()
    assert registry.async_get_entity_id("button", DOMAIN, unique_id) == entity_id
    assert not hass.states.is_state(entity_id, "unavailable")
