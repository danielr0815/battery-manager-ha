"""Physical command, ownership and recovery contracts for controlled loads."""

import asyncio
from dataclasses import asdict
from datetime import timedelta
from types import SimpleNamespace

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.battery_manager import coordinator as coordinator_module
from custom_components.battery_manager import load_decision
from custom_components.battery_manager.const import (
    CONF_LOAD_OUTPUT_SWITCH,
    DOMAIN,
    INPUT_OFF_POLICY_KEEP,
)
from custom_components.battery_manager.core.model import LoadPlan
from custom_components.battery_manager.load_actuation import (
    CalibrationBinding,
    LoadAction,
    input_off_allowed,
)
from tests.ha.test_load_switching import (
    ENABLE,
    PLUG,
    POWER_FEEDBACK,
    _setup,
    _wait_for_calibration_state,
)


def _plans(load_id, *, active=True):
    run_h = 0.25 if active else 0.0
    return SimpleNamespace(
        load_plans=[LoadPlan(load_id, (active,), 300 * run_h, run_hours=(run_h,))]
    )


def _reports(hass, *, active):
    for actor in (ENABLE, PLUG):
        hass.states.async_set(actor, "on" if active else "off")


def _calibration_marker(c, lid, binding):
    c._load_power_calibration_binding = binding
    c._load_power_calibration_restored = lid


@pytest.mark.parametrize("release", ["continuous", "restart", "stop"])
async def test_fresh_plan_adopts_or_releases_confirmed_calibration(hass, release):
    calls = []
    c, lid, _ = await _setup(hass, calls, min_runtime_min=30, min_off_min=60)
    c._listeners_setup = False
    c._floor_guard_active = False
    on = release != "restart"
    _reports(hass, active=on)
    c._load_charging_active[lid] = on
    if on:
        c._load_plug_owned[lid] = True
        c._load_plug_owned_entities[lid] = PLUG
    _calibration_marker(c, lid, CalibrationBinding(lid, 0, PLUG, ENABLE, True))
    c._load_power_calibration_release.add(lid)
    if on:
        now = dt_util.now()
        c._last_load_switch[lid] = now
    else:
        stopped_at = max(
            hass.states.get(actor).last_changed for actor in (ENABLE, PLUG)
        )
        now = stopped_at + timedelta(minutes=60)
        c._last_load_switch[lid] = stopped_at
    calls.clear()

    await c._apply_load_switching(
        _plans(lid, active=release != "stop"), now, slot_durations=(1.0,)
    )
    if c._load_switch_task is not None:
        await c._load_switch_task

    if release == "continuous":
        assert calls == []
        assert c._load_run_deadline[lid] == now + timedelta(minutes=30)
    elif release == "restart":
        assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]
        assert c._load_plug_owned_entities[lid] == PLUG
    else:
        assert calls == [("turn_off", ENABLE), ("turn_off", PLUG)]
        assert not c._load_charging_active[lid]
        assert lid not in c._load_run_deadline
    assert c._load_power_calibration_restored is None
    assert c._load_power_calibration_binding is None
    assert lid not in c._load_power_calibration_release


async def test_plan_and_executor_hold_replacement_during_unfinished_old_release(hass):
    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    c._floor_guard_active = True
    _reports(hass, active=True)
    binding = CalibrationBinding(lid, 0, "switch.prior_input", ENABLE, True)
    _calibration_marker(c, lid, binding)
    calls.clear()

    await c._apply_load_switching(_plans(lid, active=False), dt_util.now())
    await c._execute_load_switching([LoadAction(lid, data, False, True)])

    assert calls == []
    assert hass.states.is_state(PLUG, "on")
    assert hass.states.is_state(ENABLE, "on")
    assert c._load_power_calibration_binding is binding


async def test_active_safety_stop_excludes_normal_planning_for_same_load(hass):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    c._floor_guard_active = False
    _reports(hass, active=False)
    waiting = asyncio.Event()
    safety = asyncio.create_task(waiting.wait())
    c._load_safety_tasks[lid] = safety
    calls.clear()
    try:
        assert (
            load_decision.collect(c, _plans(lid), dt_util.now(), (1.0,), 1000, {}, None)
            == []
        )
        assert calls == []
    finally:
        waiting.set()
        await safety
        c._load_safety_tasks.pop(lid, None)
    await c._apply_load_switching(_plans(lid), dt_util.now(), (1.0,))
    await c._load_switch_task
    assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]


async def test_latch_hold_clears_run_deadline_without_relay_command(hass):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    c._floor_guard_active = False
    c._inverter_recommendation = True
    c._load_power_warning[lid] = True
    _reports(hass, active=True)
    hass.states.async_set(POWER_FEEDBACK, "0")
    now = dt_util.now()
    c._load_run_deadline[lid] = now + timedelta(minutes=12)
    c._arm_off_timer(lid, c._load_run_deadline[lid])
    calls.clear()
    await c._apply_load_switching(
        _plans(lid, active=False), now, shadow_active={lid: True}
    )
    assert calls == []
    assert lid in c._load_latch_hold
    assert lid not in c._load_run_deadline
    assert lid not in c._load_off_timer


@pytest.mark.parametrize("output_state", ["off", "on", "unavailable"])
async def test_detached_calibration_uses_old_output_before_cutting_owned_input(
    hass, output_state
):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    _reports(hass, active=True)
    old_plug = "switch.retired_input"
    old_gate = "input_boolean.retired_gate"
    old_output = "switch.retired_output"
    context = Context()
    hass.states.async_set(old_plug, "on", context=context)
    hass.states.async_set(old_gate, "on")
    hass.states.async_set(old_output, output_state)
    binding = CalibrationBinding(
        lid,
        0,
        old_plug,
        old_gate,
        True,
        output=old_output,
        minimum_runtime_min=0,
        plug_context=context.id,
    )
    _calibration_marker(c, lid, binding)
    calls.clear()

    await c.async_recover_power_calibration()

    if output_state == "off":
        assert calls == [("turn_off", old_gate), ("turn_off", old_plug)]
        assert c._load_power_calibration_restored is None
    else:
        assert calls == [("turn_off", old_gate)]
        assert hass.states.is_state(old_plug, "on")
        assert c._load_power_calibration_binding is binding
    assert hass.states.is_state(PLUG, "on")
    assert hass.states.is_state(ENABLE, "on")


@pytest.mark.parametrize("loss", ["foreign_report", "manual_input", "repurposed"])
async def test_recovery_rejects_an_old_input_without_current_authority(hass, loss):
    calls = []
    c, lid, _ = await _setup(hass, calls, output_switch="switch.current_output")
    c._listeners_setup = False
    _reports(hass, active=True)
    old_plug = "switch.current_output" if loss == "repurposed" else "switch.prior_plug"
    old_gate = "input_boolean.prior_gate"
    context = Context()
    hass.states.async_set(
        old_plug, "on", context=Context() if loss == "foreign_report" else context
    )
    hass.states.async_set(old_gate, "off")
    binding = CalibrationBinding(
        lid,
        0,
        old_plug,
        old_gate,
        True,
        plug_context=context.id,
        manual_input=loss == "manual_input",
    )
    _calibration_marker(c, lid, binding)
    calls.clear()

    assert not input_off_allowed(c, lid, calibration=binding)
    await c.async_recover_power_calibration()
    assert calls == []
    assert hass.states.is_state(old_plug, "on")
    assert c._load_power_calibration_binding is binding


async def test_calibration_recovery_drains_gate_before_obeying_manual_handover(hass):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    context = Context()
    hass.states.async_set(PLUG, "on", context=context)
    hass.states.async_set(ENABLE, "on")
    _calibration_marker(
        c, lid, CalibrationBinding(lid, 0, PLUG, ENABLE, True, plug_context=context.id)
    )
    calls.clear()

    async def turn_off(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        hass.states.async_set(entity, "off")
        c.take_over_load_input(lid)

    hass.services.async_register("homeassistant", "turn_off", turn_off)
    await c.async_recover_power_calibration()

    assert calls == [("turn_off", ENABLE)]
    assert hass.states.is_state(PLUG, "on")
    assert c._load_power_calibration_binding.manual_input
    assert not c._load_power_calibration_binding.stop_plug
    assert c._load_power_calibration_restored == lid


async def test_unverified_calibration_input_cannot_override_live_gate(hass):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    context = Context()
    hass.states.async_set(PLUG, "on", context=context)
    hass.states.async_set(ENABLE, "on")
    binding = CalibrationBinding(lid, 0, PLUG, ENABLE, True, plug_context=context.id)
    _calibration_marker(c, lid, binding)
    calls.clear()

    assert not await c._switch_entity(PLUG, False, actor_owner="load:" + lid)
    assert calls == []
    hass.states.async_set(ENABLE, "off")
    c._load_actor_requests.pop(ENABLE, None)
    assert await c._switch_entity(PLUG, False, actor_owner="load:" + lid)
    assert calls == [("turn_off", PLUG)]


async def test_persisted_removed_cascade_still_owns_its_previous_actor(hass):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    actor = "switch.prior_cascade_output"
    hass.states.async_set(actor, "on")
    owner = "removed_cascade"
    state = c.cascade_manager._state(owner)
    state.update(
        enabled=True,
        actor_topology={
            "members": [(lid, {CONF_LOAD_OUTPUT_SWITCH: actor})],
            "terminal": {},
        },
    )
    calls.clear()

    assert not await c._switch_entity(actor, False)
    assert not await c._switch_entity(actor, False)
    assert (actor, None, False) in c._cascade_actor_block_warned
    assert calls == []
    c.set_load_enabled(lid, False)
    assert not await c._switch_entity(
        "switch.retired_other_actor", True, actor_owner=owner
    )
    assert not await c._switch_entity(
        "switch.unowned", False, actor_owner="load:missing"
    )
    assert not await c._set_number_value(PLUG, 0)
    assert calls == []


async def test_legacy_recovery_marker_blocks_new_probe_and_manual_control(hass):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    _reports(hass, active=True)
    calls.clear()
    c._load_power_calibration_restored = lid
    assert not c.power_calibration_button_available(lid)
    await c.async_recover_power_calibration()
    with pytest.raises(HomeAssistantError, match="still needs release"):
        await c.async_toggle_load_power_calibration(lid)
    c.set_load_enabled(lid, False)
    with pytest.raises(HomeAssistantError, match="needs Battery Manager control"):
        await c.async_toggle_load_power_calibration(lid)
    assert calls == []


@pytest.mark.parametrize("revoked", ["stale_generation", "abort_before_dispatch"])
async def test_reserved_calibration_loses_authority_before_background_start(
    hass, revoked
):
    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    _reports(hass, active=False)
    c._load_power_calibration_binding = CalibrationBinding(lid, 0, PLUG, ENABLE, False)
    c._load_power_calibration_id = lid
    calls.clear()
    if revoked == "stale_generation":
        c._load_control_generation[lid] = 1
        await c._run_load_power_calibration(lid, data, 0, control_generation=0)
    else:
        c._load_power_calibration_abort_requested = True
        with pytest.raises(asyncio.CancelledError):
            await c._run_load_power_calibration(lid, data, 0, control_generation=0)
    assert calls == []
    assert c._load_power_calibration_id is None
    assert c._load_power_calibration_binding is None
    assert not c._load_power_calibration_release
    assert not c._load_power_calibration_restored


async def test_probe_ignores_unavailable_and_subthreshold_power_publications(
    hass, monkeypatch
):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    _reports(hass, active=False)
    hass.states.async_set(POWER_FEEDBACK, "0")
    monkeypatch.setattr(coordinator_module, "POWER_CALIBRATION_POLL_S", 0.001)
    seen = {value: asyncio.Event() for value in (None, 1.0)}
    real_read = c._read_power_w

    def track(entity):
        value = real_read(entity)
        if entity == POWER_FEEDBACK and value in seen:
            seen[value].set()
        return value

    monkeypatch.setattr(c, "_read_power_w", track)
    await c.async_toggle_load_power_calibration(lid)
    await _wait_for_calibration_state(c, lid, "waiting_for_power")
    for reading, observed in (("unavailable", None), ("1", 1.0)):
        hass.states.async_set(POWER_FEEDBACK, reading)
        await seen[observed].wait()
        diag = c.load_power_calibration_diagnostics(lid)
        assert diag["state"] == "waiting_for_power"
        assert diag["samples"] == 0
    await c.async_toggle_load_power_calibration(lid)
    assert lid not in c._load_learned_power_w
    assert c._load_power_calibration_binding is None


async def test_legacy_keep_policy_cannot_cut_a_plug_without_gate(hass):
    calls = []
    c, lid, data = await _setup(
        hass, calls, policy=INPUT_OFF_POLICY_KEEP, charge_enable=None
    )
    c._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    calls.clear()
    await c._execute_load_switching([LoadAction(lid, data, False, True)])
    assert calls == []
    assert hass.states.is_state(PLUG, "on")


def test_corrupt_mapped_calibration_binding_is_rejected():
    binding = CalibrationBinding("load", 1, PLUG, ENABLE, True)
    assert CalibrationBinding.from_storage(asdict(binding)) == binding
    assert (
        CalibrationBinding.from_storage({**asdict(binding), "stop_plug": "yes"}) is None
    )


async def test_calibration_waits_for_fresh_plan_stop_to_confirm(hass, monkeypatch):
    calls = []
    c, lid, _ = await _setup(hass, calls, min_runtime_min=30)
    c._listeners_setup = False
    c._floor_guard_active = False
    _reports(hass, active=False)
    hass.states.async_set(POWER_FEEDBACK, "0")

    entered, finish = asyncio.Event(), asyncio.Event()

    async def turn_off(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        if entity == ENABLE:
            entered.set()
            await finish.wait()
        hass.states.async_set(entity, "off")

    async def refresh():
        await c._apply_load_switching(_plans(lid, active=False), dt_util.now())

    hass.services.async_register("homeassistant", "turn_off", turn_off)
    monkeypatch.setattr(c, "async_request_refresh", refresh)
    await c.async_toggle_load_power_calibration(lid)
    task = c._load_power_calibration_task
    await _wait_for_calibration_state(c, lid, "waiting_for_power")
    calls.clear()

    abort = asyncio.create_task(c.async_toggle_load_power_calibration(lid))
    await entered.wait()
    try:
        assert calls == [("turn_off", ENABLE)]
        assert hass.states.is_state(PLUG, "on")
        assert c._load_power_calibration_restored == lid
        assert c._persistent_payload()["load_power_calibration_active"]["plug"] == PLUG
        assert not abort.done()
        assert task is not None and not task.done()
        with pytest.raises(HomeAssistantError, match="still needs release"):
            await c.async_toggle_load_power_calibration(lid)
    finally:
        finish.set()
        await abort

    assert calls == [("turn_off", ENABLE), ("turn_off", PLUG)]
    assert c._load_power_calibration_restored is None
    assert c._persistent_payload()["load_power_calibration_active"] is None


async def test_queued_stop_with_displaced_cleanup_revision_does_not_dispatch(hass):
    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    _reports(hass, active=True)
    c._load_charging_active[lid] = True
    c._load_plug_owned[lid] = True
    c._load_plug_owned_entities[lid] = PLUG
    calls.clear()

    await c._execute_load_switching(
        [LoadAction(lid, data, False, True, coordinate_cleanup=1)]
    )

    assert calls == []
    assert hass.states.is_state(ENABLE, "on")
    assert hass.states.is_state(PLUG, "on")
    assert c._load_plug_owned_entities[lid] == PLUG


async def test_gate_off_feedback_cannot_release_input_after_rebind(hass, monkeypatch):
    from custom_components.battery_manager.const import CONF_LOAD_CHARGE_ENABLE

    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    _reports(hass, active=True)
    c._load_charging_active[lid] = True
    c._load_plug_owned[lid] = True
    c._load_plug_owned_entities[lid] = PLUG
    replacement = "input_boolean.replacement_gate"
    hass.states.async_set(replacement, "on")
    calls.clear()

    async def hold_reload(_entry_id):
        return True

    async def turn_off(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        if entity == ENABLE:
            hass.config_entries.async_update_subentry(
                c.entry,
                c.entry.subentries[lid],
                data={**data, CONF_LOAD_CHARGE_ENABLE: replacement},
            )
        hass.states.async_set(entity, "off")

    monkeypatch.setattr(hass.config_entries, "async_reload", hold_reload)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    await c._execute_load_switching([LoadAction(lid, data, False, True)])

    assert calls == [("turn_off", ENABLE)]
    assert hass.states.is_state(ENABLE, "off")
    assert hass.states.is_state(replacement, "on")
    assert hass.states.is_state(PLUG, "on")
    assert c._load_plug_owned_entities[lid] == PLUG


@pytest.mark.parametrize("fresh_plan", [True, False])
async def test_calibration_reported_off_preserves_pause_before_next_plan(
    hass, monkeypatch, fresh_plan
):
    calls = []
    min_off = timedelta(minutes=60)
    c, lid, _ = await _setup(hass, calls, min_off_min=60)
    c._listeners_setup = False
    c._floor_guard_active = False
    _reports(hass, active=False)
    hass.states.async_set(POWER_FEEDBACK, "0")

    await c.async_toggle_load_power_calibration(lid)
    await _wait_for_calibration_state(c, lid, "waiting_for_power")
    assert hass.states.is_state(ENABLE, "on")
    assert hass.states.is_state(PLUG, "on")

    # The probe's historical ON stamp does not describe this new OFF edge.
    c._last_load_switch[lid] = dt_util.now() - 2 * min_off
    _reports(hass, active=False)
    stopped_at = max(hass.states.get(actor).last_changed for actor in (ENABLE, PLUG))

    async def refresh():
        if not fresh_plan:
            raise RuntimeError("fresh plan unavailable")
        await c._apply_load_switching(_plans(lid), stopped_at, (1.0,))

    monkeypatch.setattr(c, "async_request_refresh", refresh)
    calls.clear()
    await c.async_toggle_load_power_calibration(lid)

    assert calls == []
    assert c._load_power_calibration_restored is None
    assert c._last_load_switch[lid] == stopped_at
    persisted = c._persistent_payload()["last_load_switch"][lid]
    assert dt_util.parse_datetime(persisted) == stopped_at

    await c._apply_load_switching(
        _plans(lid), stopped_at + min_off - timedelta(seconds=1), (1.0,)
    )
    assert calls == []
    assert hass.states.is_state(PLUG, "off")
    await c._apply_load_switching(_plans(lid), stopped_at + min_off, (1.0,))
    await c._load_switch_task
    assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]


@pytest.mark.parametrize("already_off", [True, False])
async def test_startup_calibration_recovery_dwell_survives_second_reload(
    hass, already_off
):
    """The first setup phase uses only the saved marker and real actor reports."""
    calls = []
    min_off = timedelta(minutes=60)
    c, lid, _ = await _setup(hass, calls, min_off_min=60)
    c._listeners_setup = False
    # Keep HA's background startup planning inactive while the two real
    # reloads establish which cooldown state is actually stored.
    hass.states.async_set(
        "sensor.test_soc", "5", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    context = Context()
    state = "off" if already_off else "on"
    hass.states.async_set(ENABLE, state)
    hass.states.async_set(PLUG, state, context=context)
    _calibration_marker(
        c, lid, CalibrationBinding(lid, 0, PLUG, ENABLE, True, plug_context=context.id)
    )
    c._last_load_switch[lid] = dt_util.now() - 2 * min_off
    await c.async_flush_persistent_state()
    calls.clear()

    entry_id = c.entry.entry_id
    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry_id]
    assert reloaded._load_power_calibration_restored is None
    expected = [] if already_off else [("turn_off", ENABLE), ("turn_off", PLUG)]
    assert calls == expected
    stopped_at = max(hass.states.get(actor).last_changed for actor in (ENABLE, PLUG))
    assert reloaded._last_load_switch[lid] == stopped_at

    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    reloaded = hass.data[DOMAIN][entry_id]
    assert reloaded._load_power_calibration_restored is None
    assert reloaded._last_load_switch[lid] == stopped_at
    reloaded._listeners_setup = False
    reloaded._floor_guard_active = False
    await reloaded._apply_load_switching(
        _plans(lid), stopped_at + min_off - timedelta(seconds=1), (1.0,)
    )
    assert calls == expected
    await reloaded._apply_load_switching(_plans(lid), stopped_at + min_off, (1.0,))
    await reloaded._load_switch_task
    assert calls == [*expected, ("turn_on", ENABLE), ("turn_on", PLUG)]


@pytest.mark.parametrize("attr", ["assumed_state", "restored"])
@pytest.mark.parametrize("plan_release", [False, True])
async def test_unconfirmed_off_reports_hold_calibration_recovery_marker(
    hass, attr, plan_release
):
    calls = []
    c, lid, _ = await _setup(hass, calls, min_off_min=60)
    c._listeners_setup = False
    c._floor_guard_active = False
    for actor in (ENABLE, PLUG):
        hass.states.async_set(actor, "off", {attr: True})
    binding = CalibrationBinding(lid, 0, PLUG, ENABLE, True)
    _calibration_marker(c, lid, binding)
    if plan_release:
        c._load_power_calibration_release.add(lid)
    calls.clear()

    await c.async_recover_power_calibration()
    await c._apply_load_switching(_plans(lid), dt_util.now(), (1.0,))
    if c._load_switch_task is not None:
        await c._load_switch_task

    assert calls == []
    assert c._load_power_calibration_binding is binding
    assert c._load_power_calibration_restored == lid
    assert c._persistent_payload()["load_power_calibration_active"] is not None


@pytest.mark.parametrize("attr", ["assumed_state", "restored"])
async def test_idle_plan_requires_both_calibration_stop_reports(hass, attr):
    calls = []
    c, lid, _ = await _setup(hass, calls, min_off_min=60)
    c._listeners_setup = False
    hass.states.async_set(ENABLE, "off", {attr: True})
    hass.states.async_set(PLUG, "off")
    binding = CalibrationBinding(lid, 0, PLUG, ENABLE, True)
    _calibration_marker(c, lid, binding)
    c._load_power_calibration_release.add(lid)
    calls.clear()

    await c._apply_load_switching(_plans(lid, active=False), dt_util.now(), (1.0,))

    assert calls == []
    assert c._load_power_calibration_binding is binding
    assert c._persistent_payload()["load_power_calibration_active"] is not None

    hass.states.async_set(ENABLE, "off")
    await c._apply_load_switching(_plans(lid, active=False), dt_util.now(), (1.0,))
    assert calls == []
    assert c._load_power_calibration_restored is None
    assert lid in c._last_load_switch


@pytest.mark.parametrize("recovery", [False, True])
@pytest.mark.parametrize("gate_report", ["on", "unknown"])
async def test_gate_rebound_during_input_stop_prevents_calibration_release(
    hass, recovery, gate_report
):
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    context = Context()
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(PLUG, "on", context=context)
    c._load_charging_active[lid] = True
    c._load_plug_owned[lid] = True
    c._load_plug_owned_entities[lid] = PLUG
    binding = CalibrationBinding(lid, 0, PLUG, ENABLE, True, plug_context=context.id)
    _calibration_marker(c, lid, binding)
    c._load_power_calibration_release.add(lid)
    calls.clear()

    async def turn_off(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        hass.states.async_set(entity, "off")
        if entity == PLUG:
            hass.states.async_set(ENABLE, gate_report)

    hass.services.async_register("homeassistant", "turn_off", turn_off)
    if recovery:
        await c.async_recover_power_calibration()
    else:
        await c._apply_load_switching(_plans(lid, active=False), dt_util.now(), (1.0,))
        await c._load_switch_task

    assert calls == [("turn_off", ENABLE), ("turn_off", PLUG)]
    assert hass.states.is_state(PLUG, "off")
    assert hass.states.is_state(ENABLE, gate_report)
    assert c._load_power_calibration_binding is binding
    assert c._persistent_payload()["load_power_calibration_active"] is not None


@pytest.mark.parametrize("recovery", [False, True])
async def test_rebind_during_input_stop_cannot_discharge_old_calibration_marker(
    hass, monkeypatch, recovery
):
    from custom_components.battery_manager.const import CONF_LOAD_CHARGE_ENABLE

    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    context = Context()
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(PLUG, "on", context=context)
    c._load_charging_active[lid] = True
    c._load_plug_owned[lid] = True
    c._load_plug_owned_entities[lid] = PLUG
    binding = CalibrationBinding(lid, 0, PLUG, ENABLE, True, plug_context=context.id)
    _calibration_marker(c, lid, binding)
    c._load_power_calibration_release.add(lid)
    replacement = "input_boolean.replacement_gate"
    hass.states.async_set(replacement, "on")
    calls.clear()

    async def hold_reload(_entry_id):
        return True

    async def turn_off(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        if entity == PLUG:
            hass.config_entries.async_update_subentry(
                c.entry,
                c.entry.subentries[lid],
                data={**data, CONF_LOAD_CHARGE_ENABLE: replacement},
            )
        hass.states.async_set(entity, "off")

    monkeypatch.setattr(hass.config_entries, "async_reload", hold_reload)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    if recovery:
        await c.async_recover_power_calibration()
    else:
        await c._apply_load_switching(_plans(lid, active=False), dt_util.now(), (1.0,))
        await c._load_switch_task

    assert calls == [("turn_off", ENABLE), ("turn_off", PLUG)]
    assert hass.states.is_state(replacement, "on")
    assert c._load_power_calibration_binding is binding


async def test_late_confirmed_startup_off_releases_marker_and_preserves_dwell(hass):
    calls = []
    min_off = timedelta(minutes=60)
    c, lid, _ = await _setup(hass, calls, min_off_min=60)
    c._listeners_setup = False
    c._floor_guard_active = False
    hass.states.async_set(ENABLE, "off", {"assumed_state": True})
    hass.states.async_set(PLUG, "off")
    _calibration_marker(c, lid, CalibrationBinding(lid, 0, PLUG, ENABLE, True))
    calls.clear()
    await c.async_recover_power_calibration()

    assert c._load_power_calibration_restored == lid
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(ENABLE, "off")
    stopped_at = hass.states.get(ENABLE).last_changed
    await c._apply_load_switching(_plans(lid), stopped_at, (1.0,))

    assert calls == []
    assert c._load_power_calibration_restored is None
    assert c._last_load_switch[lid] == stopped_at
    await c._apply_load_switching(_plans(lid), stopped_at + min_off, (1.0,))
    await c._load_switch_task
    assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]


@pytest.mark.parametrize("attr", ["assumed_state", "restored", None])
async def test_calibration_plan_stop_requires_gate_confirmation_before_input(
    hass, attr
):
    calls = []
    c, lid, _ = await _setup(hass, calls, output_switch="switch.passthrough")
    c._listeners_setup = False
    context = Context()
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(PLUG, "on", context=context)
    hass.states.async_set("switch.passthrough", "on" if attr is None else "off")
    c._load_charging_active[lid] = True
    c._load_plug_owned[lid] = attr is not None
    if attr is not None:
        c._load_plug_owned_entities[lid] = PLUG
    binding = CalibrationBinding(
        lid,
        0,
        PLUG,
        ENABLE,
        attr is not None,
        output="switch.passthrough",
        minimum_runtime_min=0,
        plug_context=context.id,
    )
    _calibration_marker(c, lid, binding)
    c._load_power_calibration_release.add(lid)
    c._load_input_on_since[lid] = dt_util.now() - timedelta(hours=1)
    calls.clear()

    async def turn_off(call):
        entity = call.data["entity_id"]
        calls.append(("turn_off", entity))
        attrs = {attr: True} if attr is not None and entity == ENABLE else {}
        hass.states.async_set(entity, "off", attrs)

    hass.services.async_register("homeassistant", "turn_off", turn_off)
    await c._apply_load_switching(_plans(lid, active=False), dt_util.now(), (1.0,))
    await c._load_switch_task

    assert calls == [("turn_off", ENABLE)]
    assert hass.states.is_state(PLUG, "on")
    if attr is None:
        assert c._load_power_calibration_restored is None
        assert hass.states.is_state("switch.passthrough", "on")
    else:
        assert c._load_power_calibration_binding is binding


@pytest.mark.parametrize(
    ("actor", "state", "attrs"),
    [
        (ENABLE, "unavailable", {}),
        (ENABLE, "on", {"assumed_state": True}),
        (ENABLE, "on", {"restored": True}),
        (PLUG, "on", {"assumed_state": True}),
    ],
)
async def test_seamless_calibration_handover_needs_both_live_on_reports(
    hass, actor, state, attrs
):
    calls = []
    c, lid, _ = await _setup(hass, calls, min_runtime_min=30)
    c._listeners_setup = False
    c._floor_guard_active = False
    _reports(hass, active=True)
    c._load_charging_active[lid] = True
    hass.states.async_set(actor, state, attrs)
    binding = CalibrationBinding(lid, 0, PLUG, ENABLE, True)
    _calibration_marker(c, lid, binding)
    c._load_power_calibration_release.add(lid)
    calls.clear()

    now = dt_util.now()
    await c._apply_load_switching(_plans(lid), now, (1.0,))
    assert calls == []
    assert lid not in c._load_run_deadline
    assert c._load_power_calibration_binding is binding

    hass.states.async_set(actor, "on")
    await c._apply_load_switching(_plans(lid), now, (1.0,))
    assert calls == []
    assert c._load_run_deadline[lid] == now + timedelta(minutes=30)
    assert c._load_power_calibration_restored is None


@pytest.mark.parametrize("assumed", [False, True])
async def test_gate_dropout_during_input_start_blocks_calibration_plan_takeover(
    hass, assumed
):
    calls = []
    c, lid, _ = await _setup(hass, calls, min_off_min=0)
    c._listeners_setup = False
    c._floor_guard_active = False
    _reports(hass, active=False)
    binding = CalibrationBinding(lid, 0, PLUG, ENABLE, True)
    _calibration_marker(c, lid, binding)
    c._load_power_calibration_release.add(lid)
    calls.clear()

    async def turn_on(call):
        entity = call.data["entity_id"]
        calls.append(("turn_on", entity))
        hass.states.async_set(entity, "on", context=call.context)
        if entity == PLUG:
            hass.states.async_set(
                ENABLE,
                "on" if assumed else "unavailable",
                {"assumed_state": True} if assumed else {},
            )

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    await c._apply_load_switching(_plans(lid), dt_util.now(), (1.0,))
    await c._load_switch_task

    assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]
    assert c._load_power_calibration_binding is binding
    assert lid not in c._load_run_deadline


@pytest.mark.parametrize("replacement", ["input_and_gate", "gate", "output"])
async def test_late_old_binding_off_is_consumed_without_switching_replacement(
    hass, replacement
):
    calls = []
    output_only = replacement == "output"
    c, lid, _ = await _setup(
        hass,
        calls,
        min_off_min=60,
        output_switch="switch.replacement_output" if output_only else None,
    )
    c._listeners_setup = False
    hass.states.async_set(
        "sensor.test_soc", "5", {"unit_of_measurement": "%", "device_class": "battery"}
    )
    _reports(hass, active=False)
    old_plug = (
        "switch.prior_calibration_input" if replacement == "input_and_gate" else PLUG
    )
    old_gate = ENABLE if output_only else "input_boolean.prior_calibration_gate"
    hass.states.async_set(old_plug, "off")
    hass.states.async_set(old_gate, "off", {"restored": True})
    binding = CalibrationBinding(
        lid,
        0,
        old_plug,
        old_gate,
        True,
        output="switch.prior_output" if output_only else None,
    )
    _calibration_marker(c, lid, binding)
    previous = dt_util.now() - timedelta(hours=2)
    c._last_load_switch[lid] = previous
    await c.async_flush_persistent_state()
    calls.clear()

    entry_id = c.entry.entry_id
    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    c = hass.data[DOMAIN][entry_id]
    assert c._load_power_calibration_binding == binding
    assert calls == []
    c._listeners_setup = False
    c._floor_guard_active = False

    hass.states.async_set(old_gate, "on")
    hass.states.async_set(old_gate, "off")
    stopped_at = hass.states.get(old_gate).last_changed
    now = dt_util.now()
    await c._apply_load_switching(_plans(lid), now, (1.0,))

    assert calls == []
    assert c._load_power_calibration_restored is None
    if output_only:
        now = stopped_at + timedelta(minutes=60)
        await c._apply_load_switching(_plans(lid), now - timedelta(seconds=1), (1.0,))
        if c._load_switch_task is not None:
            await c._load_switch_task
        assert calls == []
        assert c._last_load_switch[lid] == stopped_at
        assert c._load_last_off[lid] == (stopped_at, False)
    else:
        assert c._last_load_switch[lid] == previous
        assert lid not in c._load_last_off

    await c._apply_load_switching(_plans(lid), now, (1.0,))
    await c._load_switch_task
    assert calls == [("turn_on", ENABLE), ("turn_on", PLUG)]
    assert hass.states.is_state(old_gate, "on" if output_only else "off")


@pytest.mark.parametrize("mismatch", ["other-load", "stale-generation"])
async def test_invalid_calibration_binding_never_releases_an_idle_load(hass, mismatch):
    calls = []
    c, lid, _ = await _setup(hass, calls, min_off_min=0)
    c._listeners_setup = False
    c._floor_guard_active = False
    _reports(hass, active=False)
    binding = CalibrationBinding(
        "different" if mismatch == "other-load" else lid,
        1 if mismatch == "stale-generation" else 0,
        PLUG,
        ENABLE,
        True,
    )
    _calibration_marker(c, lid, binding)
    calls.clear()
    await c.async_recover_power_calibration()
    await c._apply_load_switching(_plans(lid), dt_util.now(), (1.0,))
    if c._load_switch_task is not None:
        await c._load_switch_task
    assert calls == []
    assert c._load_power_calibration_restored == lid
    assert c._load_power_calibration_binding is binding
    assert not c.power_calibration_button_available(lid)
