"""0.64.0 manual authority overrides planner, protection and stale feedback."""

import asyncio
from copy import deepcopy
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from custom_components.battery_manager import planning_cycle
from custom_components.battery_manager.actor_ownership import (
    COLLISION_OWNER,
    SUPPLY_OWNER,
)
from custom_components.battery_manager.const import (
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_POWER_W,
    DOMAIN,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.load_actuation import (
    ActorRequest,
    LoadAction,
    reconcile_feedback,
)
from custom_components.battery_manager.load_safety import stop_unsafe_loads
from custom_components.battery_manager.plan_health import RejectedPlan
from tests.ha.test_load_switching import ENABLE, PLUG, _setup


async def test_registry_disable_hands_off_only_its_load_and_suppresses_warnings(hass):
    calls = []
    independent = "switch.independent_load"
    availability = "binary_sensor.load_reachable"
    hass.states.async_set(availability, "on")
    c, lid, _ = await _setup(
        hass,
        calls,
        availability_entity=availability,
        additional_load_data=(
            {
                CONF_LOAD_POWER_W: 500.0,
                CONF_LOAD_ENERGY_LIMITED: False,
                CONF_LOAD_CONTROL_SWITCH: independent,
            },
        ),
    )
    other = next(load_id for load_id in c.entry.subentries if load_id != lid)
    registry = dr.async_get(hass)
    entry_id = c.entry.entry_id
    device = registry.async_get_device_by_identifier(
        (DOMAIN, f"{entry_id}_{lid}"), entry_id
    )
    ext = registry.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={("external", PLUG)},
        name="External actor",
    )
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(independent, "on")
    c._load_plug_owned.update({lid: True, other: True})
    c._load_plug_owned_entities.update({lid: PLUG, other: independent})
    c._load_actor_requests[PLUG] = ActorRequest(
        True, dt_util.now(), owner=f"load:{lid}"
    )
    c._load_power_warning.update({lid: True, other: True})
    c._load_learned_power_w[lid] = 270.0
    c.data["load_plans"][lid].update(active=True, available=True, power_warning=True)
    c.data["load_plans"][other].update(active=True, available=True, power_warning=True)
    calls.clear()
    with patch.object(c, "_schedule_replan") as replan:
        registry.async_update_device(ext.id, disabled_by=dr.DeviceEntryDisabler.USER)
        assert c.load_bm_enabled(lid)
        replan.assert_not_called()
        registry.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
        replan.assert_called_once()

    assert c.load_device_disabled(lid)
    assert not c.load_bm_enabled(lid)
    assert c._persistent_payload()["load_bm_enabled"].get(lid, True) is True
    assert c._persistent_payload()["load_released_actors"][lid] == sorted(
        (PLUG, ENABLE)
    )
    assert not c._load_plug_owned[lid]
    assert PLUG not in c._load_actor_requests
    assert c._load_learned_power_w[lid] == 270.0
    assert c._load_plug_owned[other]
    assert c.data["load_plans"][other]["power_warning"]
    plan = c.data["load_plans"][lid]
    assert plan["device_disabled"] and not plan["available"] and not plan["active"]
    assert not plan["power_warning"]
    assert plan["schedule"] == []

    hass.states.async_set(availability, "off")
    for owner in (None, f"load:{lid}", COLLISION_OWNER, SUPPLY_OWNER):
        assert not await c._switch_entity(PLUG, False, actor_owner=owner)
    assert calls == []
    states = {state.load_id: state for state in c._get_load_states()}
    assert not states[lid].available and not states[lid].on
    assert states[other].available
    for actor in (PLUG, ENABLE, independent):
        assert hass.states.is_state(actor, "on")


@pytest.mark.parametrize("bm_preference", [True, False])
async def test_registry_reenable_invalidates_existing_plan_and_respects_bm_preference(
    hass, bm_preference
):
    c, lid, _ = await _setup(hass, [])
    registration = dr.async_get(hass)
    entry_id = c.entry.entry_id
    device = registration.async_get_device_by_identifier(
        (DOMAIN, f"{entry_id}_{lid}"), entry_id
    )
    c.set_load_enabled(lid, bm_preference)
    old_plan = None
    calculate = planning_cycle.calculate

    async def capture_plan(*args, **kwargs):
        nonlocal old_plan
        old_plan = await calculate(*args, **kwargs)
        return old_plan

    with patch.object(planning_cycle, "calculate", capture_plan):
        await c.async_refresh()
    assert old_plan is not None
    with patch.object(c, "_schedule_replan") as replan:
        registration.async_update_device(
            device.id, disabled_by=dr.DeviceEntryDisabler.USER
        )
        registration.async_update_device(device.id, disabled_by=None)
        assert replan.call_count == 2
    assert c.load_bm_enabled(lid) is bm_preference
    assert c._persistent_payload()["load_bm_enabled"][lid] is bm_preference
    assert PLUG in c.released_load_actors()
    with pytest.raises(RejectedPlan, match="Load device availability changed"):
        c._publish_actor_authority(old_plan)
    await c.async_refresh()
    assert (PLUG not in c.released_load_actors()) is bm_preference
    assert c.data["load_plans"][lid]["available"] is bm_preference
    assert c.data["load_plans"][lid]["manual_control"] is not bm_preference
    assert c.data["load_plans"][lid]["sources_available"] is True


@pytest.mark.parametrize("old_actors", [[], ["switch.old_manual_input"]])
async def test_registry_reenable_restore_retains_handover_until_fresh_plan(
    hass, old_actors
):
    calls = []
    previous, lid, _ = await _setup(hass, calls)
    registry = dr.async_get(hass)
    entry_id = previous.entry.entry_id
    device = registry.async_get_device_by_identifier(
        (DOMAIN, f"{entry_id}_{lid}"), entry_id
    )
    with patch.object(previous, "_schedule_replan"):
        registry.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
        booking = deepcopy(previous._persistent_payload())
        registry.async_update_device(device.id, disabled_by=None)
    booking["load_released_actors"][lid] = old_actors
    await previous.async_cancel_actuation_tasks()
    previous.cleanup()

    hass.states.async_set(PLUG, "on")
    for actor in old_actors:
        hass.states.async_set(actor, "on")
    restored = BatteryManagerCoordinator(hass, previous.entry, defer_startup=True)
    try:
        restored.start_load_device_monitor()
        with patch.object(
            restored._store, "async_load", AsyncMock(return_value=booking)
        ):
            await restored.async_load_persistent_state()
        assert restored.load_bm_enabled(lid)
        assert {PLUG, ENABLE, *old_actors} <= restored.released_load_actors()
        calls.clear()
        assert not await restored._switch_entity(PLUG, False, actor_owner=f"load:{lid}")
        for actor in old_actors:
            assert not await restored._switch_entity(actor, False)
        assert calls == []

        await restored.async_initial_refresh()
        assert restored.data["valid"]
        assert not restored.released_load_actors()
        assert lid not in restored._persistent_payload()["load_released_actors"]
        assert all(hass.states.is_state(actor, "on") for actor in old_actors)
    finally:
        await restored.async_cancel_actuation_tasks()
        restored.cleanup()


@pytest.mark.parametrize("initial", ["on", "off"])
async def test_disabled_device_is_untouched_by_guards_cleanup_and_all_owners(
    hass, initial
):
    calls = []
    output = "switch.manual_output"
    c, lid, data = await _setup(hass, calls, output_switch=output)
    c._listeners_setup = False
    for entity in (PLUG, ENABLE, output):
        hass.states.async_set(entity, initial)
    c._load_plug_owned[lid] = True
    c._load_plug_owned_entities[lid] = PLUG
    c._load_input_on_since[lid] = dt_util.now()
    deadline = dt_util.now() + timedelta(minutes=1)
    c._load_run_deadline[lid] = deadline
    c._arm_off_timer(lid, deadline)
    c._load_actor_requests[PLUG] = ActorRequest(
        True, dt_util.now(), owner="load:" + lid
    )
    calls.clear()
    c.set_load_enabled(lid, False)
    assert not c._load_plug_owned[lid]
    assert lid not in c._load_input_on_since
    assert lid not in c._load_run_deadline
    assert lid not in c._load_off_timer
    assert PLUG not in c._load_actor_requests
    c._floor_guard_active = True
    c._stale_shed_active = True
    await c._execute_load_switching([LoadAction(lid, data, False, True)])
    await stop_unsafe_loads(c)
    for entity in (PLUG, ENABLE, output):
        for owner in (None, "load:" + lid, COLLISION_OWNER, SUPPLY_OWNER):
            for desired in (False, True):
                assert not await c._switch_entity(entity, desired, actor_owner=owner)
        assert hass.states.is_state(entity, initial)
    assert calls == []
    assert not c.power_calibration_button_available(lid)
    # Manual charging while released is also protected from late reconciliation.
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(ENABLE, "on")
    reconcile_feedback(c)
    assert not c._load_plug_owned[lid]
    assert PLUG not in c._load_actor_requests
    assert calls == []


@pytest.mark.parametrize("release", ["bm", "registry"])
async def test_restart_revokes_legacy_requests_and_preserves_old_wiring(hass, release):
    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    hass.states.async_set(PLUG, "on")
    payload = deepcopy(c._persistent_payload())
    if release == "bm":
        payload["load_bm_enabled"][lid] = False
    else:
        registry = dr.async_get(hass)
        entry_id = c.entry.entry_id
        device = registry.async_get_device_by_identifier(
            (DOMAIN, f"{entry_id}_{lid}"), entry_id
        )
        # A device already disabled while the coordinator has yet to restore
        # ownership. Its saved BM preference remains enabled.
        c._control_ready = False
        registry.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    # A store written before the handover can still contain ownership and ON.
    payload["plug_owned"][lid] = True
    payload["plug_owned_entities"][lid] = PLUG
    payload["load_run_deadline"][lid] = dt_util.now().isoformat()
    payload["load_actor_requests"][PLUG] = {
        "desired": True,
        "requested_at": dt_util.now().isoformat(),
        "owner": "load:" + lid,
    }
    c._load_bm_enabled.clear()
    c._load_released_actors.clear()
    with patch.object(c._store, "async_load", AsyncMock(return_value=payload)):
        await c.async_load_persistent_state()
    assert not c.load_bm_enabled(lid)
    assert c._persistent_payload()["load_bm_enabled"].get(lid, True) is (
        release == "registry"
    )
    assert not c._load_plug_owned[lid]
    assert lid not in c._load_run_deadline
    assert PLUG not in c._load_actor_requests
    sub = c.entry.subentries[lid]
    c.hass.config_entries.async_update_subentry(
        c.entry, sub, data={**data, CONF_LOAD_CONTROL_SWITCH: "switch.new_manual_input"}
    )
    calls.clear()
    assert not await c._switch_entity(PLUG, False, actor_owner=COLLISION_OWNER)
    assert not await c._switch_entity(
        "switch.new_manual_input", True, actor_owner="load:" + lid
    )
    assert calls == []
    assert PLUG in c._persistent_payload()["load_released_actors"][lid]

    # Updating the binding schedules an HA config-entry reload. Finish it
    # while HA is still running so the shutdown fixture can stop the new entry.
    await hass.async_block_till_done()
    assert c.entry.state is ConfigEntryState.LOADED
    assert c.entry.runtime_data is not c
    assert c.live_ac._cancel is None


@pytest.mark.parametrize("release", ["bm", "registry"])
async def test_off_on_during_confirmation_cannot_restore_old_input_ownership(
    hass, release
):
    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    c._floor_guard_active = False
    hass.states.async_set(ENABLE, "on")
    hass.states.async_set(PLUG, "off")
    requested = asyncio.Event()

    async def acknowledge(call):
        requested.set()

    hass.services.async_register("homeassistant", "turn_on", acknowledge)
    task = asyncio.create_task(
        c._execute_load_switching([LoadAction(lid, data, True, False, run_h=1)])
    )
    await requested.wait()
    if release == "bm":
        c.set_load_enabled(lid, False)
        c.set_load_enabled(lid, True)
    else:
        registry = dr.async_get(hass)
        entry_id = c.entry.entry_id
        device = registry.async_get_device_by_identifier(
            (DOMAIN, f"{entry_id}_{lid}"), entry_id
        )
        with patch.object(c, "_schedule_replan"):
            registry.async_update_device(
                device.id, disabled_by=dr.DeviceEntryDisabler.USER
            )
            registry.async_update_device(device.id, disabled_by=None)
    calls.clear()
    hass.states.async_set(PLUG, "on")
    await task
    reconcile_feedback(c)
    assert not c._load_plug_owned[lid]
    assert PLUG not in c._load_actor_requests
    assert lid not in c._load_run_deadline
    assert calls == []
    assert hass.states.is_state(ENABLE, "on")


async def test_release_aborts_calibration_without_cleanup_even_after_resume(hass):
    """Revocation invalidates the old probe's finally-block release obligation."""
    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    started = asyncio.Event()

    async def in_flight_probe(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    with (
        patch.object(
            c, "_execute_load_switching", side_effect=in_flight_probe
        ) as command,
        patch.object(c, "async_request_refresh", AsyncMock()) as refresh,
    ):
        c._load_power_calibration_id = lid
        task = asyncio.create_task(c._run_load_power_calibration(lid, data, 0))
        c._load_power_calibration_task = task
        await started.wait()
        c.set_load_enabled(lid, False)
        c.set_load_enabled(lid, True)
        await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert command.call_count == 1
    refresh.assert_not_awaited()
    assert c._load_power_calibration_id is None
    assert c._load_power_calibration_restored is None
    assert lid not in c._load_power_calibration_release


@pytest.mark.parametrize("boundary", ["flush", "task_start"])
async def test_calibration_start_off_on_cannot_use_old_permission(hass, boundary):
    """Permission belongs to the button invocation, before persistence yields."""
    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    entered, resume = asyncio.Event(), asyncio.Event()

    write = c._store._async_write_data

    async def flush(value):
        if value.get("data", {}).get("load_power_calibration_active"):
            entered.set()
            await resume.wait()
        await write(value)

    if boundary == "flush":
        with (
            patch.object(c._store, "_async_write_data", side_effect=flush),
            patch.object(c, "_read_power_w", return_value=0),
        ):
            running = asyncio.create_task(c.async_toggle_load_power_calibration(lid))
            await entered.wait()
            c.set_load_enabled(lid, False)
            c.set_load_enabled(lid, True)
            calls.clear()
            resume.set()
            await running
        assert c._load_power_calibration_task is None
    else:
        generation = c._load_control_generation.get(lid, 0)
        c.set_load_enabled(lid, False)
        c.set_load_enabled(lid, True)
        calls.clear()
        await c._run_load_power_calibration(
            lid, dict(c.entry.subentries[lid].data), 0, control_generation=generation
        )
    assert calls == []
    assert c._load_power_calibration_id is None
    assert c._load_power_calibration_restored is None
    assert lid not in c._load_power_calibration_release


@pytest.mark.parametrize("activate", [False, True])
async def test_queued_coroutine_not_started_before_off_on_retains_old_permission(
    hass, activate
):
    """Queue creation captures the epoch before asyncio runs the coroutine body."""
    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    c._floor_guard_active = False
    initial = "off" if activate else "on"
    hass.states.async_set(PLUG, initial)
    hass.states.async_set(ENABLE, initial)
    c._load_plug_owned[lid] = not activate
    # Calling the production coroutine factory is the same boundary used by
    # planning, fast safety, calibration and detached background tasks.
    invocation = c._execute_load_switching(
        [LoadAction(lid, data, activate, not activate, run_h=1)]
    )
    started = asyncio.Event()

    async def start_later():
        await started.wait()
        await invocation

    running = asyncio.create_task(start_later())
    c.set_load_enabled(lid, False)
    c.set_load_enabled(lid, True)
    calls.clear()
    started.set()
    await running
    assert calls == []
    assert not c._load_plug_owned[lid]
    assert lid not in c._load_run_deadline
    assert PLUG not in c._load_actor_requests
    assert hass.states.is_state(PLUG, initial)
    assert hass.states.is_state(ENABLE, initial)


async def _persisted_revoked_input(hass, calls):
    from test_load_switching import _detach_listener

    c, lid, data = await _setup(hass, calls, charge_enable=None)
    _detach_listener(c)
    c._load_actor_requests.clear()
    c._floor_guard_active = c._stale_shed_active = False
    c.raw_config["operation_import_power_entity"] = "sensor.clear_grid"
    hass.states.async_set("sensor.clear_grid", "0", {"unit_of_measurement": "W"})
    hass.states.async_set(PLUG, "off")
    stamp = c.voltage_gate.coordinate_snapshot(dt_util.now())

    async def accept(call):
        calls.append(("turn_on", call.data["entity_id"]))

    async def no_feedback(_hass, _entity, desired):
        if not desired:
            return _hass.states.is_state(_entity, "off")
        c.voltage_gate.monitor.phase = "settling"
        c.voltage_gate.monitor.has_reconciled = True
        c.voltage_gate.monitor.generation += 1
        return False

    hass.services.async_register("homeassistant", "turn_on", accept)
    with patch(
        "custom_components.battery_manager.coordinator.confirm_state", no_feedback
    ):
        await c._execute_load_switching(
            [
                LoadAction(
                    lid,
                    data,
                    True,
                    False,
                    soc_coordinate=stamp,
                    coordinate_captured=True,
                )
            ]
        )
    payload = deepcopy(c._persistent_payload())
    assert payload["load_actor_requests"][PLUG]["sent"] is True
    assert payload["revoked_load_starts"]["items"][lid]["sent"] is True
    assert payload["revoked_load_starts"]["items"][lid]["binding"]["plug"] == PLUG
    return c, lid, payload


def _forget_runtime_cleanup(c):
    c.live_ac.revoked_load_starts.clear()
    c.live_ac._pv_start_reservations.clear()
    c._load_actor_requests.clear()
    c._load_control_generation.clear()
    c._load_charging_active.clear()
    c._load_plug_owned.clear()
    c._load_plug_owned_entities.clear()
    c._load_input_on_since.clear()
    c._last_load_switch.clear()


@pytest.mark.parametrize("arrival", ["surviving_on", "after_restore"])
async def test_revoked_own_input_survives_real_persistence_restore_without_dwell(
    hass, freezer, arrival
):
    calls = []
    c, lid, payload = await _persisted_revoked_input(hass, calls)
    requested = payload["revoked_load_starts"]["items"][lid]["requested_at"]
    payload["last_load_switch"][lid] = requested
    payload["load_run_deadline"][lid] = (
        dt_util.now() + timedelta(minutes=10)
    ).isoformat()
    _forget_runtime_cleanup(c)
    calls.clear()
    freezer.tick(timedelta(seconds=5))
    if arrival == "surviving_on":
        hass.states.async_set(PLUG, "on")
    with patch.object(c._store, "async_load", AsyncMock(return_value=payload)):
        await c.async_load_persistent_state()
    assert lid in c.live_ac.revoked_load_starts
    assert "load:" + lid in c.live_ac._pv_start_reservations
    assert not c._load_charging_active[lid]
    assert lid not in c._load_run_deadline
    assert lid not in c._last_load_switch
    if arrival == "after_restore":
        assert not c._load_plug_owned.get(lid, False)
        freezer.tick(timedelta(seconds=5))
        hass.states.async_set(PLUG, "on")
    reconcile_feedback(c)
    if c.live_ac.coordinate_cleanup_task is not None:
        await c.live_ac.coordinate_cleanup_task
    assert hass.states.is_state(PLUG, "off")
    assert ("turn_off", PLUG) in calls
    assert not c._load_plug_owned.get(lid, False)
    assert not c._load_charging_active[lid]
    assert lid not in c._last_load_switch


@pytest.mark.parametrize(
    "invalid",
    [
        "legacy",
        "sent",
        "generation",
        "disabled",
        "binding",
        "policy",
        "version",
        "naive_time",
        "invalid_time",
        "invalid_policy",
        "invalid_actors",
    ],
)
async def test_restore_does_not_claim_unproved_legacy_or_changed_manual_binding(
    hass, invalid
):
    calls = []
    c, lid, payload = await _persisted_revoked_input(hass, calls)
    item = payload["revoked_load_starts"]["items"][lid]
    if invalid == "legacy":
        payload.pop("revoked_load_starts")
        payload["load_actor_requests"][PLUG].pop("sent")
    elif invalid == "sent":
        item["sent"] = False
    elif invalid == "generation":
        payload["load_control_generation"][lid] = item["control_generation"] + 1
    elif invalid == "disabled":
        payload["load_bm_enabled"][lid] = False
    elif invalid == "binding":
        item["binding"]["plug"] = "switch.foreign"
    elif invalid == "policy":
        item["binding"]["input_off_policy"] = "keep_on"
    elif invalid == "version":
        payload["revoked_load_starts"]["version"] = 99
    elif invalid == "invalid_time":
        item["requested_at"] = "invalid"
    elif invalid == "invalid_policy":
        item["binding"]["input_off_policy"] = "unknown"
    elif invalid == "invalid_actors":
        item["actors"] = [PLUG, PLUG]
    else:
        item["requested_at"] = "2026-02-03T12:00:00"
    _forget_runtime_cleanup(c)
    hass.states.async_set(PLUG, "on")
    calls.clear()
    with patch.object(c._store, "async_load", AsyncMock(return_value=payload)):
        await c.async_load_persistent_state()
    reconcile_feedback(c)
    await asyncio.gather(*await stop_unsafe_loads(c))
    assert lid not in c.live_ac.revoked_load_starts
    assert hass.states.is_state(PLUG, "on")
    assert calls == []
    assert not c._load_plug_owned.get(lid, False)
    assert not c._load_charging_active.get(lid, False)


async def test_inflight_listener_never_adopts_revoked_input_as_minimum_dwell(hass):
    from test_load_switching import _detach_listener

    calls = []
    c, lid, data = await _setup(hass, calls, charge_enable=None)
    _detach_listener(c)
    c._load_actor_requests.clear()
    c._floor_guard_active = c._stale_shed_active = False
    hass.states.async_set(PLUG, "off")
    before = c._last_load_switch.get(lid)
    stamp = c.voltage_gate.coordinate_snapshot(dt_util.now())
    waiting, finish = asyncio.Event(), asyncio.Event()

    async def accepted(call):
        calls.append(("turn_on", call.data["entity_id"]))

    async def confirmation(_hass, entity, desired):
        if not desired:
            return _hass.states.is_state(entity, "off")
        waiting.set()
        await finish.wait()
        return _hass.states.is_state(entity, "on")

    hass.services.async_register("homeassistant", "turn_on", accepted)
    with patch(
        "custom_components.battery_manager.coordinator.confirm_state", confirmation
    ):
        running = asyncio.create_task(
            c._execute_load_switching(
                [
                    LoadAction(
                        lid,
                        data,
                        True,
                        False,
                        soc_coordinate=stamp,
                        coordinate_captured=True,
                    )
                ]
            )
        )
        c._load_switch_task = running
        await waiting.wait()
        try:
            c.voltage_gate.monitor.phase = "settling"
            c.voltage_gate.monitor.has_reconciled = True
            c.voltage_gate.monitor.generation += 1
            hass.states.async_set(PLUG, "on")
            reconcile_feedback(c)
            assert not c._load_charging_active.get(lid, False)
            assert c._last_load_switch.get(lid) == before
            finish.set()
            await running
            if c.live_ac.coordinate_cleanup_task is not None:
                await c.live_ac.coordinate_cleanup_task
        finally:
            if not running.done():
                running.cancel()
            await asyncio.gather(running, return_exceptions=True)
    assert hass.states.is_state(PLUG, "off")
    assert not c._load_charging_active.get(lid, False)
    assert c._last_load_switch.get(lid) == before


async def test_reload_releases_deleted_load_binding_for_replacement(hass):
    from types import MappingProxyType

    from homeassistant.config_entries import ConfigSubentry
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.battery_manager.const import SUBENTRY_TYPE_LOAD
    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator

    calls = []
    previous, old_id, data = await _setup(hass, calls)
    previous.set_load_enabled(old_id, False)
    prior = deepcopy(previous._persistent_payload())
    assert PLUG in previous.released_load_actors()

    replacement = ConfigSubentry(
        data=MappingProxyType(data),
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Replacement",
        unique_id=None,
    )
    entry = MockConfigEntry(
        domain="battery_manager",
        data=previous.entry.data,
        subentries_data=[replacement.as_dict()],
    )
    entry.add_to_hass(hass)
    current = BatteryManagerCoordinator(hass, entry)
    try:
        with patch.object(current._store, "async_load", AsyncMock(return_value=prior)):
            await current.async_load_persistent_state()
        new_id = next(iter(entry.subentries))
        assert new_id != old_id and old_id not in entry.subentries
        assert current.load_bm_enabled(new_id)
        assert PLUG not in current.released_load_actors()
        assert old_id not in current._persistent_payload()["load_released_actors"]
        calls.clear()
        hass.states.async_set(PLUG, "off")
        assert await current._switch_entity(PLUG, True, actor_owner="load:" + new_id)
        assert calls == [("turn_on", PLUG)]
    finally:
        await current.async_cancel_actuation_tasks()
        current.cleanup()


@pytest.mark.parametrize("same_load", [True, False])
async def test_second_calibration_press_during_persistence_aborts_without_switching(
    hass, same_load
):
    from homeassistant.config_entries import ConfigSubentry
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.battery_manager.const import CONF_LOAD_CHARGE_ENABLE
    from tests.ha.test_load_switching import POWER_FEEDBACK

    calls = []
    c, lid, data = await _setup(hass, calls)
    c._listeners_setup = False
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")
    previous = c.entry.subentries[lid]
    other = ConfigSubentry(
        subentry_type=previous.subentry_type,
        title="Second load",
        unique_id=None,
        data={
            **data,
            CONF_LOAD_CONTROL_SWITCH: "switch.second_input",
            CONF_LOAD_CHARGE_ENABLE: "input_boolean.second_gate",
        },
    )
    hass.config_entries.async_add_subentry(c.entry, other)
    assert c.power_calibration_supported(other.subentry_id)

    entered, resume = asyncio.Event(), asyncio.Event()
    real_write = c._store._async_write_data

    async def flush(value):
        if value.get("data", {}).get("load_power_calibration_active"):
            entered.set()
            await resume.wait()
        await real_write(value)

    with (
        patch.object(c._store, "_async_write_data", side_effect=flush),
        patch.object(c, "_run_load_power_calibration", AsyncMock()) as run,
    ):
        first = asyncio.create_task(c.async_toggle_load_power_calibration(lid))
        await entered.wait()
        if not same_load:
            with pytest.raises(HomeAssistantError, match="Another surplus-load"):
                await c.async_toggle_load_power_calibration(other.subentry_id)
            assert c._load_power_calibration_id == lid
        await c.async_toggle_load_power_calibration(lid)
        resume.set()
        await first
        await hass.async_block_till_done()
    run.assert_not_awaited()
    assert c._load_power_calibration_id is None
    assert c._load_power_calibration_task is None
    assert c.load_power_calibration_diagnostics(lid)["state"] == "aborted"
    assert calls == []


async def test_calibration_rejects_actor_dispatch_after_failed_runtime_write(hass):
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.util.file import WriteError

    from tests.ha.test_load_switching import POWER_FEEDBACK

    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")
    real_write = c._store._async_write_data

    async def fail_booking(value):
        if value.get("data", {}).get("load_power_calibration_active"):
            raise WriteError("simulated storage rejection")
        await real_write(value)

    with (
        patch.object(c._store, "_async_write_data", side_effect=fail_booking),
        pytest.raises(HomeAssistantError, match="could not persist its actor binding"),
    ):
        await c.async_toggle_load_power_calibration(lid)
    assert c._load_power_calibration_binding is None
    assert c._load_power_calibration_id is None
    assert c._load_power_calibration_task is None
    assert calls == []


@pytest.mark.parametrize("interrupt", ["write_error", "manual_input"])
async def test_second_calibration_booking_requires_receipt_and_off_state(
    hass, freezer, interrupt
):
    """The first reservation authorizes the gate but does not book plug ON."""
    from homeassistant.core import Context
    from homeassistant.util.file import WriteError

    from tests.ha.test_load_switching import POWER_FEEDBACK, _detach_listener

    calls = []
    c, lid, _ = await _setup(hass, calls)
    _detach_listener(c)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(ENABLE, "off")
    hass.states.async_set(POWER_FEEDBACK, "0")
    calls.clear()
    bookings = []
    real_write = c._store._async_write_data
    manual = Context(user_id="operator")

    async def write(value):
        binding = value.get("data", {}).get("load_power_calibration_active")
        if binding and c._store._pending_booking is not None:
            bookings.append(
                (dict(binding), tuple(calls), hass.states.is_state(PLUG, "off"))
            )
            if binding["stop_plug"]:
                freezer.tick(timedelta(seconds=1))
                if interrupt == "write_error":
                    raise WriteError("simulated failure of the plug ON booking")
                hass.states.async_set(PLUG, "on", context=manual)
        await real_write(value)

    with (
        patch.object(c._store, "_async_write_data", side_effect=write),
        patch.object(c, "async_request_refresh", AsyncMock()),
    ):
        await c.async_toggle_load_power_calibration(lid)
        task = c._load_power_calibration_task
        assert task is not None
        await task

    assert len(bookings) == 2
    (first, initial_calls, _), (second, plug_calls, initially_off) = bookings
    assert first["load_id"] == second["load_id"] == lid
    assert first["stop_plug"] is False and first["plug_context"] is None
    assert initial_calls == ()
    assert second["stop_plug"] is True and second["plug_context"]
    assert second["plug_context"] != manual.id
    assert initially_off
    assert plug_calls == (("turn_on", ENABLE),)
    assert c.load_power_calibration_diagnostics(lid)["state"] == "failed"
    assert hass.states.is_state(ENABLE, "off")
    assert calls == [("turn_on", ENABLE), ("turn_off", ENABLE)]
    assert c._load_power_calibration_task is None
    if interrupt == "manual_input":
        state = hass.states.get(PLUG)
        assert state.state == "on" and state.context.id == manual.id
        assert c._load_power_calibration_restored == lid
        freezer.tick(timedelta(seconds=1))
        hass.states.async_set(PLUG, "off", context=manual)
        await c.async_recover_power_calibration()
    assert hass.states.is_state(PLUG, "off")
    assert c._load_power_calibration_restored is None
    assert c._load_power_calibration_binding is None
    saved = await c._store.async_load()
    assert saved["load_power_calibration_active"] is None
    assert calls == [("turn_on", ENABLE), ("turn_off", ENABLE)]


async def test_restart_releases_unissued_calibration_without_assuming_plug_off(
    hass, freezer
):
    """An initial reservation with no gate and no ON intent has no OFF debt."""
    from dataclasses import asdict

    from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
    from custom_components.battery_manager.load_actuation import CalibrationBinding

    calls = []
    previous, lid, _ = await _setup(hass, calls, charge_enable=None)
    await previous.async_cancel_actuation_tasks()
    previous.cleanup()
    payload = previous._persistent_payload()

    binding = CalibrationBinding(
        load_id=lid,
        control_generation=previous._load_control_generation.get(lid, 0),
        plug=PLUG,
        gate=None,
        stop_plug=False,
    )
    assert await previous._store.async_book_load_calibration(
        binding, lambda: {**payload, "load_power_calibration_active": asdict(binding)}
    )
    freezer.tick(timedelta(seconds=1))
    hass.states.async_set(PLUG, "unavailable")
    calls.clear()
    restored = BatteryManagerCoordinator(hass, previous.entry)
    try:
        await restored.async_load_persistent_state()
        assert restored._load_power_calibration_restored == lid
        assert restored._load_power_calibration_binding == binding
        assert lid not in restored._last_load_switch
        assert lid not in restored._load_last_off

        await restored.async_recover_power_calibration()

        assert restored._load_power_calibration_restored is None
        assert restored._load_power_calibration_binding is None
        assert lid not in restored._last_load_switch
        assert lid not in restored._load_last_off
        saved = await restored._store.async_load()
        assert saved["load_power_calibration_active"] is None
        assert hass.states.is_state(PLUG, "unavailable")
        assert calls == []
    finally:
        await restored.async_cancel_actuation_tasks()
        restored.cleanup()


@pytest.mark.parametrize("input_only", [False, True])
async def test_handover_is_durable_before_delayed_save(hass, input_only):
    """BM-LAST-024/034: a fresh reader must see the acknowledged release."""
    from types import SimpleNamespace
    from unittest.mock import Mock

    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.storage import Store
    from homeassistant.util.file import WriteError

    from custom_components.battery_manager.button import SurplusLoadInputTakeoverButton
    from custom_components.battery_manager.switch import SurplusLoadControlSwitch

    calls = []
    c, lid, _ = await _setup(hass, calls)
    c._listeners_setup = False
    old = "switch.previous_plug"
    c._load_plug_owned[lid] = True
    c._load_plug_owned_entities[lid] = PLUG if input_only else old
    c._load_input_on_since[lid] = dt_util.now()
    c._load_actor_requests[PLUG] = ActorRequest(
        True, dt_util.now(), owner="load:" + lid
    )
    await c._store.async_save(c._persistent_payload())
    calls.clear()
    entity = SimpleNamespace(
        coordinator=c, _subentry_id=lid, async_write_ha_state=Mock()
    )

    async def release():
        if input_only:
            await SurplusLoadInputTakeoverButton.async_press(entity)
        else:
            await SurplusLoadControlSwitch.async_turn_off(entity)

    async def read():
        return await Store(hass, c._store.version, c._store.key).async_load()

    entered, finish = asyncio.Event(), asyncio.Event()

    async def failing_write(data):
        entered.set()
        await finish.wait()
        raise WriteError("simulated failure")

    with patch.object(c, "async_request_refresh", AsyncMock()):
        with patch.object(c._store, "_async_write_data", failing_write):
            task = asyncio.create_task(release())
            await entered.wait()
            assert not c._load_plug_owned[lid] and not task.done()
            assert c.load_bm_enabled(lid) is input_only
            with pytest.raises(HomeAssistantError, match="unconfirmed"):
                c.set_load_enabled(lid, True)
            finish.set()
            with pytest.raises(HomeAssistantError, match="handover"):
                await task
        assert (await read())["plug_owned"][lid]
        assert not await c._switch_load_entity(PLUG, True, actor_owner="load:" + lid)
        with pytest.raises(HomeAssistantError, match="unconfirmed"):
            c.set_load_enabled(lid, True)
        await release()
    saved = await read()
    assert not saved["plug_owned"][lid]
    assert lid not in saved["plug_owned_entities"]
    assert lid not in saved["load_input_on_since"]
    assert PLUG not in saved["load_actor_requests"]
    assert saved["load_bm_enabled"].get(lid, True) is input_only
    if not input_only:
        assert {PLUG, old} <= set(saved["load_released_actors"][lid])
        assert saved["load_control_generation"][lid] == c._load_control_generation[lid]
    c.set_load_enabled(lid, True)
    assert c.load_bm_enabled(lid)
    assert calls == []


async def test_cascade_disable_requires_written_snapshot_before_reactivation(hass):
    """ADR-058: retry the disabled chain after an unacknowledged write."""
    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.helpers.storage import Store

    c, _, _ = await _setup(hass, [])
    manager = c.cascade_manager
    manager._state("chain")["enabled"] = True
    with patch.object(manager, "async_safe_off", AsyncMock(return_value=True)):
        with (
            patch.object(c._store, "async_save", AsyncMock()),
            pytest.raises(HomeAssistantError, match="handover"),
        ):
            await manager.async_set_enabled("chain", False)
        assert not manager.enabled("chain")
        with pytest.raises(HomeAssistantError, match="Retry"):
            await manager.async_set_enabled("chain", True)
        assert await manager.async_set_enabled("chain", False)
    saved = await Store(hass, c._store.version, c._store.key).async_load()
    assert saved["cascade_state"]["chain"]["enabled"] is False
