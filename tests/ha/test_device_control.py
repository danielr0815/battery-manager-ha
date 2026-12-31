"""User commands are scoped to one load, one role and one current binding."""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinator import ENTRY_DATA, _set_input_states
from test_panel import _index, _read, _request, _restricted

from custom_components.battery_manager import device_control, panel
from custom_components.battery_manager.const import (
    ACTOR_MODE_EXCLUSIVE,
    ACTOR_MODE_SHARED,
    CONF_APPLIANCE_SUPPLY_SWITCH,
    CONF_LOAD_GATE_ACTOR_MODE,
    CONF_LOAD_INPUT_ACTOR_MODE,
    CONF_LOAD_OUTPUT_ACTOR_MODE,
    DOMAIN,
)


@pytest.fixture
async def controls(hass, hass_ws_client, request):
    entry = MockConfigEntry(domain=DOMAIN, version=2, title="House", data=ENTRY_DATA)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    scenario = getattr(request, "param", None)
    for key in ("first", "second", "lamp", "washer"):
        data = {"power_w": 100}
        if key == "washer":
            data = {
                "detection_entity": "sensor.activity",
                "selected_program_entity": "select.program",
                "run_energy_wh": 1000,
                "run_duration_h": 2,
            }
        else:
            data["control_switch_entity"] = f"switch.{key}"
            if key != "lamp":
                data.update(
                    energy_limited=True,
                    capacity_wh=1200,
                    soc_entity=f"sensor.{key}",
                    output_switch_entity=f"switch.{key}_out",
                    charge_enable_entity=f"input_boolean.{key}",
                    charging_feedback_entity=f"binary_sensor.{key}",
                )
                hass.states.async_set(
                    f"sensor.{key}", "50", {"unit_of_measurement": "%"}
                )
                hass.states.async_set(f"binary_sensor.{key}", "off")
                hass.states.async_set(f"input_boolean.{key}", "off")
        if scenario in (ACTOR_MODE_EXCLUSIVE, ACTOR_MODE_SHARED):
            if key == "first":
                data[CONF_LOAD_INPUT_ACTOR_MODE] = ACTOR_MODE_SHARED
                data[CONF_LOAD_GATE_ACTOR_MODE] = scenario
                data[CONF_LOAD_OUTPUT_ACTOR_MODE] = ACTOR_MODE_SHARED
            elif key == "second":
                data[CONF_LOAD_GATE_ACTOR_MODE] = "unknown"
            elif key == "washer":
                data[CONF_APPLIANCE_SUPPLY_SWITCH] = "switch.lamp"
        for entity in (
            data.get("control_switch_entity"),
            data.get("output_switch_entity"),
            data.get("selected_program_entity"),
            data.get("detection_entity"),
        ):
            if entity:
                domain, name = entity.split(".")
                registry.async_get_or_create(
                    domain, "demo", entity, suggested_object_id=name
                )
                if domain == "switch":
                    hass.states.async_set(entity, "off")
        if key == "washer":
            hass.states.async_set("sensor.activity", "idle")
            hass.states.async_set(
                "select.program", "Eco", {"options": ["Eco", "Quick"]}
            )
        assert hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                subentry_id=key,
                subentry_type="appliance" if key == "washer" else "surplus_load",
                title=key,
                data=data,
                unique_id=None,
            ),
        )
    if scenario == "chain":
        assert hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                subentry_id="chain",
                subentry_type="cascade",
                title="B",
                data={
                    "member_load_ids": ["first", "second"],
                    "terminal_load_id": "lamp",
                },
                unique_id=None,
            ),
        )
    _set_input_states(hass)
    hass.states.async_set("sensor.test_soc", "unavailable")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    ws = await hass_ws_client(hass)
    inventory = _index(await _read(ws))

    async def command(role, value, key="first", confirmed=True, **kwargs):
        return await _request(
            ws,
            "device_control",
            entry_id=entry.entry_id,
            device_id=key,
            binding=inventory.get(key, {}).get("control_binding", "missing"),
            role=role,
            value=value,
            confirmed=confirmed,
            **kwargs,
        )

    return entry.runtime_data, ws, command


def _feedback(hass, calls):
    async def accept(call):
        entity = call.data["entity_id"]
        calls.append((entity, call.service, call.context.user_id))
        hass.states.async_set(
            entity, "on" if call.service == "turn_on" else "off", context=call.context
        )

    for action in ("turn_on", "turn_off"):
        hass.services.async_register("switch", action, accept)


def _output_command(c, hass, user, *, still_loaded=lambda: True):
    device = next(d for d in hass.data[panel._BINDINGS].devices if d.id == "first")

    async def command(value):
        return await device_control.execute(
            c,
            device,
            "output",
            value,
            False,
            user,
            Context(user_id=user.id),
            still_loaded,
            lambda: None,
        )

    return command


def _reschedulable_deadline(monkeypatch, name, seconds):
    assert getattr(device_control, name) == seconds
    virtual_seconds = 913
    deadline = None
    timeout = asyncio.timeout

    def controlled_timeout(delay):
        nonlocal deadline
        timer = timeout(delay)
        if delay == virtual_seconds:
            deadline = timer
        return timer

    def expire():
        assert deadline is not None
        deadline.reschedule(asyncio.get_running_loop().time())

    monkeypatch.setattr(device_control, name, virtual_seconds)
    monkeypatch.setattr(asyncio, "timeout", controlled_timeout)
    return expire


@pytest.mark.parametrize(
    "controls", [ACTOR_MODE_EXCLUSIVE, ACTOR_MODE_SHARED], indirect=True
)
async def test_manual_takeover_separates_wake_output_and_charge(
    controls, hass, hass_admin_user
):
    c, ws, send = controls
    devices = _index(await _read(ws))
    device = devices["first"]
    assert device["entities"]["charge_enable"] == "input_boolean.first"
    assert device["entities"]["charging"] == "binary_sensor.first"
    assert device["capabilities"]["automation"]["blocked"] is None
    assert device["capabilities"]["input"]["blocked"] == "manual_required"
    assert device["capabilities"]["output"]["blocked"] == "manual_required"
    assert (await send("input", "on"))["error"]["code"] == "manual_required"
    assert (await send("output", "on"))["error"]["code"] == "manual_required"
    for key in ("second", "lamp"):
        assert devices[key]["capabilities"]["automation"]["blocked"] == "shared_binding"
        assert (await send("automation", "off", key=key))["error"]["code"] == (
            "shared_binding"
        )
        assert c.load_bm_enabled(key)
    assert not (await send("charge_enable", "on"))["success"]
    assert not (await send("input", "on", entity_id="switch.second"))["success"]
    with patch.dict(c.grid_charge.orders, {"first": object()}):
        assert (await send("automation", "off"))["error"]["code"] == "grid_charging"
    with patch.object(type(c._store), "async_book_handover", return_value=False):
        assert (await send("automation", "off"))["error"]["code"] == "service_failed"
    assert _index(await _read(ws))["first"]["capabilities"]["automation"][
        "retry_release"
    ]
    assert not (await send("input", "on"))["success"]
    assert (await send("automation", "off"))["success"]
    capabilities = _index(await _read(ws))["first"]["capabilities"]
    assert not capabilities["automation"].get("retry_release")
    assert capabilities["input"]["blocked"] is None
    assert capabilities["output"]["blocked"] is None
    assert not c.load_bm_enabled("first") and c.load_bm_enabled("second")
    assert hass.states.is_state("switch.first", "off")
    calls = []
    assert (await send("automation", "on"))["success"]
    assert c.load_bm_enabled("first")
    assert (await send("automation", "off"))["success"]
    assert hass.states.is_state("switch.first", "off")
    _feedback(hass, calls)
    hass.states.async_set("switch.first_out", "unavailable")
    assert (
        _index(await _read(ws))["first"]["capabilities"]["input"]["off_blocked"]
        == "output_unknown"
    )
    assert (await send("input", "on"))["success"]
    assert not (await send("output", "on"))["success"]
    for state, attrs in (("unavailable", {}), ("off", {"assumed_state": True})):
        hass.states.async_set("switch.first_out", state, attrs)
        assert (await send("input", "off"))["error"]["code"] == "output_unknown"
    hass.states.async_set("switch.first_out", "off")
    assert (await send("output", "on"))["success"]
    assert (await send("input", "off", confirmed=False))["error"][
        "code"
    ] == "confirmation_required"
    assert (await send("input", "off"))["success"]
    assert (await send("output", "off"))["success"]
    assert calls == [
        (entity, action, hass_admin_user.id)
        for entity, action in [
            ("switch.first", "turn_on"),
            ("switch.first_out", "turn_on"),
            ("switch.first", "turn_off"),
            ("switch.first_out", "turn_off"),
        ]
    ]
    assert not c._load_plug_owned.get("first")
    assert hass.states.is_state("input_boolean.first", "off")


async def test_manual_switch_requires_current_authority_and_identity(
    controls, hass, hass_admin_user
):
    c, ws, send = controls
    with patch.object(c, "_control_ready", False):
        assert (await send("automation", "off", key="lamp"))["error"][
            "code"
        ] == "not_available"
    with patch.object(c, "_load_power_calibration_release", {"lamp"}):
        assert (await send("automation", "off", key="lamp"))["error"]["code"] == "busy"
    with patch.object(c, "_load_power_calibration_restored", "lamp"):
        assert (await send("automation", "off", key="lamp"))["error"]["code"] == "busy"
    with patch.object(c, "_load_power_calibration_id", "lamp"):
        assert (await send("automation", "off", key="lamp"))["error"]["code"] == "busy"
    with patch.dict(c._load_released_actors, {"other": {"switch.lamp"}}):
        assert (await send("automation", "off", key="lamp"))["error"][
            "code"
        ] == "shared_binding"
    with patch.object(c.cascade_manager, "actor_owner", return_value="retained"):
        assert (await send("automation", "off", key="lamp"))["error"][
            "code"
        ] == "cascade_managed"
    assert (await send("input", "toggle", key="lamp"))["error"][
        "code"
    ] == "invalid_option"
    assert (await send("automation", "off", key="lamp"))["success"]
    device = _index(await _read(ws))["lamp"]
    entity = device["entities"]["automation"]
    calls = []

    async def refused(call):
        raise HomeAssistantError("offline")

    hass.services.async_register("switch", "turn_on", refused)
    assert (await send("input", "on", key="lamp"))["error"]["code"] == "service_failed"
    assert not c._device_control_pending
    _feedback(hass, calls)
    assert (await send("input", "off", key="lamp"))["success"]
    assert calls == []
    assert (await send("input", "on", key="lamp"))["success"]
    assert (await send("input", "off", key="lamp"))["success"]
    assert len(calls) == 2
    calls.clear()
    c._unconfirmed_releases["lamp"] = object()
    assert not (await send("input", "on", key="lamp"))["success"]
    assert not (await send("automation", "on", key="lamp"))["success"]
    c._unconfirmed_releases.clear()
    hass.states.async_set(entity, "unavailable")
    assert not (await send("input", "on", key="lamp"))["success"]
    assert not (await send("automation", "on", key="lamp"))["success"]
    hass.states.async_set(entity, "off")
    assert not (await send("input", "on", key="missing"))["success"]
    groups = hass_admin_user.groups
    _restricted(hass_admin_user, [entity, "switch.lamp"], [entity])
    assert not (await send("input", "on", key="lamp"))["success"]
    _restricted(hass_admin_user, ["switch.lamp"], ["switch.lamp"])
    assert (await send("input", "on", key="lamp"))["error"]["code"] == "unauthorized"
    hass_admin_user.groups = groups
    er.async_get(hass).async_update_entity(
        "switch.lamp", new_entity_id="switch.renamed"
    )
    hass.states.async_set("switch.lamp", "off")
    assert not (await send("input", "on", key="lamp"))["success"]
    assert not calls
    assert await hass.config_entries.async_reload(c.entry.entry_id)
    await hass.async_block_till_done()
    current = _index(await _read(ws))["lamp"]
    assert current["control_binding"] != device["control_binding"]
    assert (await send("automation", "on", key="lamp"))["error"][
        "code"
    ] == "not_available"
    assert not c.entry.runtime_data.load_bm_enabled("lamp")
    assert not calls


async def test_manual_feedback_is_bounded_and_device_local(
    controls, hass, hass_ws_client, monkeypatch
):
    c, ws, send = controls
    for key in ("first", "second"):
        assert (await send("automation", "off", key=key))["success"]
    other = await hass_ws_client(hass)
    entered = asyncio.Event()
    calls = []

    async def delayed(call):
        entity = call.data["entity_id"]
        calls.append(entity)
        if entity == "switch.first":
            entered.set()
        else:
            hass.states.async_set(entity, "on", context=call.context)

    hass.services.async_register("switch", "turn_on", delayed)
    pending = asyncio.create_task(send("input", "on"))
    await asyncio.wait_for(entered.wait(), 3)
    with pytest.raises(HomeAssistantError, match="manual device"):
        c.set_load_enabled("first", True)

    bindings = _index(await _read(other))

    async def turn_on(key):
        return await _request(
            other,
            "device_control",
            entry_id=c.entry.entry_id,
            device_id=key,
            binding=bindings[key]["control_binding"],
            role="input",
            value="on",
            confirmed=True,
        )

    assert (await turn_on("first"))["error"]["code"] == "busy"
    assert bindings["first"]["capabilities"]["input"]["blocked"] == "busy"
    assert (await turn_on("second"))["success"]
    subscription = await _request(other, "inventory_changed")
    assert subscription["success"]
    hass.states.async_set("switch.first", "on")
    assert (await pending)["success"]
    event = await asyncio.wait_for(other.receive_json(), 3)
    assert event == {"type": "event", "id": subscription["id"], "event": {}}
    assert (
        _index(await _read(other))["first"]["capabilities"]["input"]["blocked"] is None
    )
    await other.send_json_auto_id(
        {"type": "unsubscribe_events", "subscription": subscription["id"]}
    )
    assert (await other.receive_json())["success"]
    hass.states.async_set("switch.first", "off")
    with monkeypatch.context() as timeout:
        timeout.setattr(device_control, "FEEDBACK_TIMEOUT_S", 0)
        assert (await send("input", "on"))["error"]["code"] == "feedback_timeout"
    assert calls == ["switch.first", "switch.second", "switch.first"]
    assert not c._device_control_pending and not c._device_control_physical

    first_entered = asyncio.Event()
    finish_first = asyncio.Event()
    reverse_entered = asyncio.Event()
    output_calls = []
    service_times_out = False

    async def output_service(call):
        output_calls.append((call.data["entity_id"], call.service))
        if call.service == "turn_on":
            first_entered.set()
            await finish_first.wait()
            if service_times_out:
                raise TimeoutError
        else:
            reverse_entered.set()

    for action in ("turn_on", "turn_off"):
        hass.services.async_register("switch", action, output_service)

    for rejection in (None, "not_available", "service_failed", "feedback_timeout"):
        service_times_out = rejection == "service_failed"
        first_entered.clear()
        finish_first.clear()
        reverse_entered.clear()
        output_calls.clear()
        first = asyncio.create_task(send("output", "on", confirmed=False))
        with patch.object(c, "_control_ready", True), monkeypatch.context() as timeout:
            try:
                await asyncio.wait_for(first_entered.wait(), 3)
                bindings = _index(await _read(other))
                assert bindings["first"]["capabilities"]["output"]["blocked"] == "busy"
                request = {
                    "type": "battery_manager/device_control",
                    "entry_id": c.entry.entry_id,
                    "device_id": "first",
                    "binding": bindings["first"]["control_binding"],
                    "role": "output",
                    "confirmed": False,
                }
                await other.send_json_auto_id({**request, "value": "on"})
                assert (await other.receive_json())["error"]["code"] == "busy"
                await other.send_json_auto_id({**request, "value": "off"})
                operation = c._device_control_outputs["first"]
                await asyncio.wait_for(operation.changed.wait(), 3)
                assert output_calls == [("switch.first_out", "turn_on")]
                if rejection == "feedback_timeout":
                    timeout.setattr(device_control, "FEEDBACK_TIMEOUT_S", 0)
            finally:
                c._control_ready = rejection != "not_available"
                finish_first.set()
            assert (await first)["error"]["code"] == "superseded"
            if rejection in (None, "feedback_timeout"):
                await asyncio.wait_for(reverse_entered.wait(), 3)
                if rejection is None:
                    await hass.async_block_till_done()
                    assert hass.states.is_state("switch.first_out", "off")
                    assert "first" in c._device_control_pending
                    with pytest.raises(HomeAssistantError, match="manual device"):
                        c.set_load_enabled("first", True)
                    hass.states.async_set("switch.first_out", "off")
                assert output_calls == [
                    ("switch.first_out", "turn_on"),
                    ("switch.first_out", "turn_off"),
                ]
            else:
                assert output_calls == [("switch.first_out", "turn_on")]
            reply = await asyncio.wait_for(other.receive_json(), 3)
            if rejection is None:
                assert reply["success"]
                assert reply["result"] == {
                    "state": "off",
                    "output_reported_at": hass.states.get(
                        "switch.first_out"
                    ).last_reported.isoformat(),
                }
            else:
                assert reply["error"]["code"] == rejection
        assert not c._device_control_pending and not c._device_control_physical
        assert not c._device_control_outputs

    switch = "switch.first_out"
    previous_report = hass.states.get(switch).last_reported.isoformat()
    subscription = await _request(other, "inventory_changed")
    assert subscription["success"]
    hass.states.async_set(switch, "off")
    event = await asyncio.wait_for(other.receive_json(), 3)
    assert event == {"type": "event", "id": subscription["id"], "event": {}}
    item = _index(await _read(other))["first"]
    reported_at = hass.states.get(switch).last_reported.isoformat()
    assert previous_report <= reply["error"]["output_timeout_at"] < reported_at
    assert item["capabilities"]["output"]["reported_at"] == reported_at


@pytest.mark.parametrize(
    "rejection", [None, "service_failed", "unauthorized", "not_available"]
)
async def test_manual_output_acknowledges_before_service_finishes(
    controls, hass, hass_ws_client, hass_admin_user, hass_owner_user, rejection
):
    c, _, send = controls
    assert (await send("automation", "off"))["success"]
    other = await hass_ws_client(hass)
    switch = "switch.first_out"
    original_entered = asyncio.Event()
    release_original = asyncio.Event()
    reversal_started = asyncio.Event()
    reversal_entered = asyncio.Event()
    calls = []

    async def service(call):
        calls.append((call.service, call.context.user_id))
        if call.service == "turn_on":
            hass.states.async_set(switch, "on", context=call.context)
            original_entered.set()
            await release_original.wait()
            if rejection == "service_failed":
                raise HomeAssistantError("service failed after feedback")
        else:
            reversal_entered.set()

    for action in ("turn_on", "turn_off"):
        hass.services.async_register("switch", action, service)

    output = _output_command(c, hass, hass_admin_user)

    async def reverse():
        reversal_started.set()
        return await output("off")

    first = asyncio.create_task(send("output", "on", confirmed=False))
    reversal = None
    groups = hass_admin_user.groups
    try:
        await asyncio.wait_for(original_entered.wait(), 3)
        reply = await asyncio.wait_for(first, 3)
        assert reply["success"], reply
        assert reply["result"] == {
            "state": "on",
            "output_reported_at": hass.states.get(switch).last_reported.isoformat(),
        }
        operation = c._device_control_outputs["first"]
        assert not operation.finished.is_set()
        items = _index(await _read(other))
        capability = items["first"]["capabilities"]["output"]
        assert capability["blocked"] == "busy"
        assert capability["reverse_value"] == "off"
        device = next(d for d in hass.data[panel._BINDINGS].devices if d.id == "first")
        owner_capability = device_control.capabilities(c, device, hass_owner_user)
        assert "reverse_value" not in owner_capability["output"]
        with pytest.raises(device_control.Rejected, match="^busy$"):
            await _output_command(c, hass, hass_owner_user)("off")
        with pytest.raises(HomeAssistantError, match="manual device"):
            c.set_load_enabled("first", True)

        reversal = asyncio.create_task(reverse())
        await asyncio.wait_for(reversal_started.wait(), 3)
        assert operation.superseded
        assert calls == [("turn_on", hass_admin_user.id)]
        if rejection == "unauthorized":
            _restricted(
                hass_admin_user, [items["first"]["entities"]["automation"], switch]
            )
        elif rejection == "not_available":
            er.async_get(hass).async_update_entity(
                switch, new_entity_id="switch.moved_out"
            )
        release_original.set()
        if rejection:
            with pytest.raises(device_control.Rejected, match=f"^{rejection}$"):
                await asyncio.wait_for(reversal, 3)
            assert calls == [("turn_on", hass_admin_user.id)]
        else:
            await asyncio.wait_for(reversal_entered.wait(), 3)
            hass.states.async_set(switch, "off")
            reported_at = hass.states.get(switch).last_reported.isoformat()
            assert await asyncio.wait_for(reversal, 3) == reported_at
            assert calls == [
                ("turn_on", hass_admin_user.id),
                ("turn_off", hass_admin_user.id),
            ]
        assert operation.finished.is_set()
        assert not c._device_control_pending
        assert not c._device_control_physical
        assert not c._device_control_outputs
    finally:
        hass_admin_user.groups = groups
        release_original.set()
        for task in (first, reversal):
            if task is not None and not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


@pytest.mark.parametrize(
    ("failure", "error"),
    [
        ("absent", "feedback_timeout"),
        ("assumed", "feedback_timeout"),
        ("restored", "feedback_timeout"),
        ("revoked", "feedback_timeout"),
        ("service", "service_failed"),
        ("unloaded", "not_loaded"),
        ("permission", "unauthorized"),
        ("binding", "not_available"),
    ],
)
async def test_manual_output_rejects_unconfirmed_or_invalid_feedback(
    controls, hass, hass_admin_user, monkeypatch, failure, error
):
    c, ws, send = controls
    assert (await send("automation", "off"))["success"]
    device = _index(await _read(ws))["first"]
    switch = "switch.first_out"
    entered = asyncio.Event()
    release_service = asyncio.Event()
    still_loaded = True
    operation = None
    calls = []
    expire = (
        _reschedulable_deadline(monkeypatch, "FEEDBACK_TIMEOUT_S", 15)
        if error == "feedback_timeout"
        else None
    )

    async def service(call):
        nonlocal still_loaded, operation
        operation = c._device_control_outputs["first"]
        calls.append(call.service)
        if failure != "absent":
            attributes = {
                "assumed": {"assumed_state": True},
                "restored": {"restored": True},
            }
            hass.states.async_set(switch, "on", attributes.get(failure))
        if failure == "revoked":
            hass.states.async_set(switch, "unavailable")
        if failure == "unloaded":
            still_loaded = False
        if failure == "permission":
            _restricted(hass_admin_user, [device["entities"]["automation"], switch])
        if failure == "binding":
            er.async_get(hass).async_update_entity(
                switch, new_entity_id="switch.moved_out"
            )
        entered.set()
        if failure == "service":
            raise HomeAssistantError("service refused after setting state")
        await release_service.wait()

    hass.services.async_register("switch", "turn_on", service)
    command = _output_command(
        c, hass, hass_admin_user, still_loaded=lambda: still_loaded
    )
    pending = asyncio.create_task(command("on"))
    groups = hass_admin_user.groups
    try:
        await asyncio.wait_for(entered.wait(), 3)
        assert operation is not None
        if expire is not None:
            assert not pending.done()
            expire()
        with pytest.raises(device_control.Rejected, match=f"^{error}$"):
            await asyncio.wait_for(pending, 3)
        if error == "feedback_timeout":
            assert c._device_control_pending == {"first"}
            assert c._device_control_physical == {"first"}
            assert not operation.finished.is_set()
        release_service.set()
        await asyncio.wait_for(operation.finished.wait(), 3)
        assert calls == ["turn_on"]
        assert not c._device_control_pending
        assert not c._device_control_physical
        assert not c._device_control_outputs
    finally:
        hass_admin_user.groups = groups
        release_service.set()
        if not pending.done():
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)


async def test_program_selection_only_for_idle_configured_appliance(controls, hass):
    c, ws, send = controls
    calls = []

    async def choose(call):
        calls.append(dict(call.data))
        hass.states.async_set(
            "select.program",
            call.data["option"],
            {"options": ["Eco", "Quick"]},
            context=call.context,
        )

    hass.services.async_register("select", "select_option", choose)
    assert not (await send("selected_program", "other", key="washer"))["success"]
    with patch.dict(c._appliance_started, {"washer": object()}):
        assert not (await send("selected_program", "Quick", key="washer"))["success"]
    for state in ("unknown", "Eco"):
        hass.states.async_set("select.program", state)
        assert not (await send("selected_program", "Quick", key="washer"))["success"]
    hass.states.async_set("select.program", "Eco", {"options": ["Eco", "Quick"]})
    for status in ("running", "unavailable", "delayedstart"):
        hass.states.async_set("sensor.activity", status)
        assert not (await send("selected_program", "Quick", key="washer"))["success"]
    hass.states.async_set("sensor.activity", "idle")
    assert (await send("selected_program", "Quick", key="washer"))["success"]
    assert calls == [{"entity_id": "select.program", "option": "Quick"}]
    er.async_get(hass).async_update_entity(
        "sensor.activity", new_entity_id="sensor.old_activity"
    )
    assert not (await send("selected_program", "Eco", key="washer"))["success"]
    assert len(calls) == 1


@pytest.mark.parametrize("controls", ["chain"], indirect=True)
async def test_manual_cascade_guards_the_entire_power_path(
    controls, hass, hass_admin_user
):
    c, ws, send = controls
    with patch.dict(c._cascade_state, {"chain": {"enabled": True}}):
        assert (await send("automation", "off"))["error"]["code"] == "cascade_managed"
    with patch.dict(c._cascade_state, {"chain": {"enabled": False, "phase": "idle"}}):
        with patch.dict(c.grid_charge.orders, {"second": object()}):
            assert (await send("automation", "off"))["error"]["code"] == "grid_charging"
        async with c.cascade_manager._locks.setdefault("chain", asyncio.Lock()):
            assert (await send("automation", "off"))["error"]["code"] == "busy"
        reply = await send("automation", "off")
        assert reply["success"], reply
        calls = []
        _feedback(hass, calls)
        lock = c.cascade_manager._locks["chain"]
        await lock.acquire()
        queued = asyncio.Event()

        async def activate():
            queued.set()
            await lock.acquire()

        activation = asyncio.create_task(activate())
        await queued.wait()
        device = next(d for d in hass.data[panel._BINDINGS].devices if d.id == "first")
        lock.release()
        try:
            with pytest.raises(device_control.Rejected, match="busy"):
                await device_control.execute(
                    c,
                    device,
                    "input",
                    "on",
                    True,
                    hass_admin_user,
                    Context(),
                    lambda: True,
                    lambda: None,
                )
        finally:
            await activation
            lock.release()
        assert calls == [] and not c._device_control_pending
        reply = await send("input", "on")
        assert reply["success"], reply
        assert not c.cascade_manager._locks["chain"].locked()
        assert len(calls) == 1 and calls[0][:2] == ("switch.first", "turn_on")


@pytest.mark.parametrize("controls", ["chain"], indirect=True)
@pytest.mark.parametrize("stop", ["request", "service_deadline", "unload"])
async def test_manual_output_keeps_reservations_on_cancel(
    controls, hass, hass_admin_user, monkeypatch, stop
):
    c, _, send = controls
    entered = asyncio.Event()
    release_service = asyncio.Event()
    service_finished = asyncio.Event()
    calls = []
    expire = (
        _reschedulable_deadline(monkeypatch, "OUTPUT_SERVICE_TIMEOUT_S", 60)
        if stop == "service_deadline"
        else None
    )

    async def service(call):
        calls.append(call.service)
        entered.set()
        try:
            await release_service.wait()
        finally:
            service_finished.set()

    hass.services.async_register("switch", "turn_on", service)
    with patch.dict(c._cascade_state, {"chain": {"enabled": False, "phase": "idle"}}):
        reply = await send("automation", "off")
        assert reply["success"], reply
        pending = asyncio.create_task(
            _output_command(
                c,
                hass,
                hass_admin_user,
                still_loaded=lambda: not c.actuation_stopped(),
            )("on")
        )
        try:
            await asyncio.wait_for(entered.wait(), 3)
            operation = c._device_control_outputs["first"]
            lock = c.cascade_manager._locks["chain"]
            assert lock.locked()
            if stop == "request":
                pending.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await pending
                assert lock.locked()
                assert c._device_control_physical == {"first"}
                assert c._device_control_pending == {"first"}
                assert not service_finished.is_set()
                release_service.set()
            elif expire is not None:
                expire()
                with pytest.raises(device_control.Rejected, match="^service_failed$"):
                    await asyncio.wait_for(pending, 3)
            else:
                assert await asyncio.wait_for(
                    hass.config_entries.async_unload(c.entry.entry_id), 3
                )
                with pytest.raises(device_control.Rejected, match="^not_loaded$"):
                    await asyncio.wait_for(pending, 3)
            await asyncio.wait_for(operation.finished.wait(), 3)
            assert service_finished.is_set()
            assert not lock.locked()
            assert not c._device_control_pending
            assert not c._device_control_physical
            assert not c._device_control_outputs
            assert calls == ["turn_on"]
        finally:
            release_service.set()
            if not pending.done():
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
