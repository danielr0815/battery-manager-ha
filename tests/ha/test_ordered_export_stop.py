"""D3 export restart with delayed writes, obsolete feedback and operator takeover."""

import asyncio

import pytest
from homeassistant.core import Context
from test_feedin import (
    MORNING,
    SETPOINT,
    _result,
    _setup_feedin,
    _unload_entries_after_test,  # noqa: F401 - shared autouse fixture
)

from custom_components.battery_manager.core.model import HourSlot, PlanInputs


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("operator_takes_over", [False, True], ids=["auto", "manual"])
async def test_ordered_stop_after_old_export_feedback(
    hass, freezer, operator_takes_over
):
    freezer.move_to(MORNING)
    calls = []
    coordinator, _ = await _setup_feedin(hass, calls)
    dispatched = asyncio.Queue()
    release_old, release_new = asyncio.Event(), asyncio.Event()

    def publish(value, context):
        hass.states.async_set(SETPOINT, str(value), context=context, force_update=True)
        state = hass.states.get(SETPOINT)
        coordinator._observe_feedin_feedback(SETPOINT, state)
        return state

    async def set_value(call):
        entity_id = call.data["entity_id"]
        value = float(call.data["value"])
        calls.append((entity_id, value, call.context))
        if value == -500:
            dispatched.put_nowait(call.context)
            await release_old.wait()
        elif value == -670 and operator_takes_over:
            dispatched.put_nowait(call.context)
            await release_new.wait()
        elif value != 0:
            publish(value, call.context)

    async def apply(watts, soc=55):
        # A stable plan isolates D3 from the independent stability brake.
        coordinator._feedin_plan_trace.clear()
        inputs = PlanInputs(
            MORNING,
            soc,
            (HourSlot(0, MORNING, 1, MORNING.hour, 0, 100, 60),),
            pv_daily_credit=((MORNING.date(), 8),),
        )
        result = _result(watts)
        result.feedin_current_day_proven = False
        await coordinator._apply_feedin(
            result, coordinator.build_system_config(), soc, MORNING, inputs=inputs
        )

    def writes():
        return [(entity, value) for entity, value, _ in calls]

    def diagnostic():
        return coordinator.feedin_stop_diagnostic()

    hass.services.async_register("input_number", "set_value", set_value)
    initial_zero = hass.states.get(SETPOINT)
    await apply(500)
    old_task = coordinator._feedin_task
    try:
        old_context = await asyncio.wait_for(dispatched.get(), timeout=5)
        await apply(500, soc=25)
        await apply(670)
        assert hass.states.get(SETPOINT) is initial_zero
        assert writes() == [(SETPOINT, -500)]
        assert diagnostic()["stop"]["reason"].startswith("SOC 25")
        assert diagnostic()["stop"]["entity_id"] == SETPOINT
        assert [order["context_id"] for order in diagnostic()["open_exports"]] == [
            old_context.id
        ]
    finally:
        release_old.set()
        await old_task

    # Both services returned. Even an attributable zero report cannot close
    # the stop while the older export could still take effect.
    assert writes() == [(SETPOINT, -500), (SETPOINT, 0)]
    assert diagnostic()["stop"]["needs_zero_report"]
    first_zero = calls[-1][2]
    publish(0, first_zero)
    await apply(670)
    await coordinator._feedin_task
    assert writes() == [(SETPOINT, -500), (SETPOINT, 0)]
    assert diagnostic()["stop"]["needs_zero_report"]

    old_export_state = publish(-500, old_context)
    await coordinator._feedin_task
    assert writes() == [(SETPOINT, -500), (SETPOINT, 0), (SETPOINT, 0)]
    assert diagnostic()["open_exports"] == []
    assert diagnostic()["stop"]["needs_zero_report"]
    settled_zero = calls[-1][2]
    assert settled_zero.id != first_zero.id
    settled_zero_state = publish(0, settled_zero)
    assert diagnostic()["stop"] is None

    # The first eligible pass runs at the same frozen instant as the stop.
    await apply(670)
    new_task = coordinator._feedin_task
    if operator_takes_over:
        try:
            new_context = await asyncio.wait_for(dispatched.get(), timeout=5)
            assert new_context.id != old_context.id
            publish(-500, old_context)
            assert diagnostic()["stop"]["reason"] == "obsolete export setpoint reported"
            publish(-850, Context(user_id="operator"))
            assert coordinator.feedin_manual()
            assert diagnostic()["manual_entity"] == SETPOINT
        finally:
            release_new.set()
            await new_task
        await apply(820)
        await apply(820, soc=25)
        await coordinator._feedin_task
        assert coordinator.feedin_manual()
        assert float(hass.states.get(SETPOINT).state) == -850
        assert [order["context_id"] for order in diagnostic()["open_exports"]] == [
            new_context.id
        ]
        assert writes() == [
            (SETPOINT, -500),
            (SETPOINT, 0),
            (SETPOINT, 0),
            (SETPOINT, -670),
        ]
        return

    await new_task
    assert writes()[-1] == (SETPOINT, -670)
    assert calls[-1][2].id != old_context.id
    confirmed_new_export = hass.states.get(SETPOINT)
    coordinator._observe_feedin_feedback(SETPOINT, old_export_state)
    assert hass.states.get(SETPOINT) is confirmed_new_export
    assert float(confirmed_new_export.state) == -670
    assert diagnostic()["stop"] is None
    assert len(calls) == 4

    publish(-500, old_context)
    await apply(820)
    await coordinator._feedin_task
    assert diagnostic()["stop"]["reason"] == "obsolete export setpoint reported"
    assert diagnostic()["stop"]["needs_zero_report"]
    assert writes()[4:] == [(SETPOINT, 0)]
    coordinator._observe_feedin_feedback(SETPOINT, settled_zero_state)
    assert diagnostic()["stop"]["needs_zero_report"]
    publish(0, calls[-1][2])
    assert diagnostic()["stop"] is None

    await apply(820)
    await coordinator._feedin_task
    assert writes()[4:] == [(SETPOINT, 0), (SETPOINT, -820)]
    assert float(hass.states.get(SETPOINT).state) == -820
