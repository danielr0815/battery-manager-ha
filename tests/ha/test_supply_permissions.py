"""R5 discharge permission must survive the service round trip in every mode."""

from datetime import timedelta

import pytest
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import BLOCK, DCDC, LIMIT, PSU24, PSU48, execute
from test_coordinated_actuation import rig as rig
from test_reserve_policy import configure

from custom_components.battery_manager.const import CONF_RESERVE_MODE
from custom_components.battery_manager.live_ac import LiveACEnvelope


@pytest.fixture(params=["active", "off", "shadow"])
def permission(rig, hass, request):
    c, calls, *_ = rig
    configure(c, hass, 80)
    c.raw_config[CONF_RESERVE_MODE] = request.param
    if request.param == "active":
        c._reserve_inverter_limit_w = 2300
        c.live_ac.envelope = LiveACEnvelope(
            c.build_system_config(), dt_util.utcnow() + timedelta(minutes=5), 10, False
        )
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")
    return c, calls


@pytest.mark.parametrize("flag", ["restored", "assumed_state"])
async def test_unconfirmed_off_waits_for_real_report(permission, hass, flag):
    c, calls = permission
    hass.states.async_set(PSU48, "off", {flag: True})
    await execute(c, inverter=True)
    assert calls == []
    assert not c.data["inverter_recommendation"]
    assert c._coordinated_support_diag["reason"] == "awaiting_confirmation"
    hass.states.async_set(PSU48, "off")
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 2300)]
    assert c.data["inverter_recommendation"]


@pytest.mark.parametrize("after", ["20", "unavailable"])
async def test_soc_loss_while_returning_to_battery(permission, hass, after):
    c, calls = permission
    hass.states.async_set("sensor.test_soc", "24")
    assert c._get_soc(dt_util.now()) == 24  # Prime the planner's historical cache.
    hass.states.async_set(PSU48, "on")
    switch = c._switch_entity.side_effect

    async def confirm(entity, on, **kwargs):
        confirmed = await switch(entity, on, **kwargs)
        if entity == PSU48 and not on:
            hass.states.async_set("sensor.test_soc", after)
        return confirmed

    c._switch_entity.side_effect = confirm
    await execute(c, inverter=True)
    assert (PSU48, False) in calls
    assert not any(e == LIMIT and value > 0 for e, value in calls)
    assert not c.data["inverter_recommendation"]
    assert c._inverter_limit_confirmed(True)


@pytest.mark.parametrize(
    ("entity", "changed"),
    [
        (PSU48, "on"),
        (DCDC, "off"),
        ("sensor.test_soc", "20"),
        ("sensor.test_soc", "unknown"),
    ],
)
async def test_release_revoked_during_number_confirmation(
    permission, hass, entity, changed
):
    c, calls = permission
    c._inverter_recommendation = True

    async def set_limit(call):
        target = call.data["value"]
        calls.append((LIMIT, target))
        if target > 0:
            hass.states.async_set(entity, changed)
        hass.states.async_set(LIMIT, str(target))
        hass.states.async_set(BLOCK, "on" if target == 0 else "off")

    hass.services.async_register("number", "set_value", set_limit)
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]
    assert c._inverter_limit_confirmed(True)
    assert not c.data["inverter_recommendation"]
    assert c.inverter_control_snapshot()["confirmed"]


async def test_floor_blocks_existing_permission_then_recovers(permission, hass):
    c, calls = permission
    hass.states.async_set(LIMIT, "2300")
    hass.states.async_set(BLOCK, "off")
    hass.states.async_set("sensor.test_soc", "20")
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 0)]
    assert not c.data["inverter_recommendation"]
    hass.states.async_set("sensor.test_soc", "80")
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 0), (LIMIT, 2300)]
    assert c.data["inverter_recommendation"]


@pytest.mark.parametrize("condition", ["stale", "restored", "assumed_state"])
async def test_cached_or_unconfirmed_soc_never_authorizes_ac(
    permission, hass, freezer, condition
):
    c, calls = permission
    assert c._get_soc(dt_util.now()) == 80
    if condition == "stale":
        freezer.tick(31)
        hass.states.async_set("binary_sensor.grid", "on", force_update=True)
    else:
        hass.states.async_set("sensor.test_soc", "80", {condition: True})
    await execute(c, inverter=True)
    assert calls == []
    assert not c.data["inverter_recommendation"]
    hass.states.async_set("sensor.test_soc", "80", force_update=True)
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 2300)]


@pytest.mark.parametrize("entity,changed", [(PSU48, "on"), ("sensor.test_soc", "20")])
async def test_old_zero_cannot_acknowledge_a_revoked_release(
    permission, hass, freezer, entity, changed
):
    c, calls = permission

    async def accept_without_feedback(call):
        target = call.data["value"]
        calls.append((LIMIT, target))
        if target:
            hass.states.async_set(entity, changed)

    hass.services.async_register("number", "set_value", accept_without_feedback)
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]
    assert not c.data["inverter_recommendation"]
    assert c.inverter_control_snapshot()["requested_limit_w"] == 0
    assert not c.inverter_control_snapshot()["confirmed"]
    assert not c._inverter_limit_confirmed(True)
    # Even a new plan at a recovered SOC cannot reuse either old report.
    hass.states.async_set(PSU48, "off")
    hass.states.async_set("sensor.test_soc", "80")
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 2300), (LIMIT, 0)]
    freezer.tick(1)
    hass.states.async_set(LIMIT, "0")
    assert not c.inverter_control_snapshot()["confirmed"]
    hass.states.async_set(BLOCK, "on")
    assert c._inverter_limit_confirmed(True)
    assert c.inverter_control_snapshot()["confirmed"]


async def test_late_positive_feedback_requires_another_zero(permission, hass):
    c, calls = permission

    async def accept_without_feedback(call):
        target = call.data["value"]
        calls.append((LIMIT, target))
        if target:
            hass.states.async_set("sensor.test_soc", "20")

    hass.services.async_register("number", "set_value", accept_without_feedback)
    await execute(c, inverter=True)
    hass.states.async_set(LIMIT, "2300")
    hass.states.async_set(BLOCK, "off")
    await execute(c, inverter=True)
    assert calls == [(LIMIT, 2300), (LIMIT, 0), (LIMIT, 0)]
    assert not c._inverter_limit_confirmed(True)
    hass.states.async_set(LIMIT, "0")
    hass.states.async_set(BLOCK, "on")
    assert c._inverter_limit_confirmed(True)


async def test_voltage_cannot_authorize_or_preserve_soc_permission(permission, hass):
    c, calls = permission
    assert c._get_soc(dt_util.now()) == 80
    assert c._reserve_grid_available() is True
    switch = c._switch_entity.side_effect

    async def confirm(entity, on, **kwargs):
        assert c._inverter_limit_confirmed(True)
        return await switch(entity, on, **kwargs)

    c._switch_entity.side_effect = confirm
    hass.states.async_set("sensor.test_soc", "52", {"unit_of_measurement": "V"})
    await execute(c, inverter=True)
    assert c._get_soc(dt_util.now()) is None
    assert not c._soc_permits_ac_release()
    assert calls == [(PSU24, True), (DCDC, False), (PSU48, True)]
    assert hass.states.is_state(LIMIT, "0")
    assert not c.data["inverter_recommendation"]


async def test_soc_unit_change_at_service_reply_revokes_permission(permission, hass):
    c, calls = permission
    hass.states.async_set("sensor.test_soc", "52", {"unit_of_measurement": "%"})
    assert c._get_soc(dt_util.now()) == 52
    assert c._reserve_grid_available() is True
    write = c._set_number_value

    async def unit_changed(entity, target, **kwargs):
        result = await write(entity, target, **kwargs)
        if target:
            hass.states.async_set("sensor.test_soc", "52", {"unit_of_measurement": "V"})
        return result

    c._set_number_value = unit_changed
    await execute(c, inverter=True)
    assert c._get_soc(dt_util.now()) is None
    assert not c._soc_permits_ac_release()
    assert calls == [
        (LIMIT, 2300),
        (LIMIT, 0),
        (PSU24, True),
        (DCDC, False),
        (PSU48, True),
    ]
    assert c._inverter_limit_confirmed(True)
    assert not c.data["inverter_recommendation"]
