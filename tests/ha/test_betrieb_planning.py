"""Betriebsnachweis for unloading while the planning executor is still active."""

import asyncio
from threading import Event
from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry
from test_coordinator import ENTRY_DATA, _set_input_states

from custom_components.battery_manager import coordinator, planning
from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.core.planning_control import PlanningCancelled


async def test_entry_unload_waits_for_cancelled_cpu_worker(hass, monkeypatch):
    loop = asyncio.get_running_loop()
    started, draining = asyncio.Event(), asyncio.Event()
    release = Event()
    drained_workers = []

    def blocked_plan(*_):
        from custom_components.battery_manager.core.planning_control import (
            check_cancelled,
        )

        loop.call_soon_threadsafe(started.set)
        release.wait()
        check_cancelled()
        raise AssertionError("Unloading failed to signal cooperative cancellation")

    def observe_drain(worker):
        drained_workers.append(worker)
        draining.set()
        return asyncio.shield(worker)

    monkeypatch.setattr(coordinator, "plan", blocked_plan)
    monkeypatch.setattr(
        planning,
        "asyncio",
        SimpleNamespace(
            wait=asyncio.wait,
            current_task=asyncio.current_task,
            shield=observe_drain,
        ),
    )
    _set_input_states(hass)
    entry = MockConfigEntry(domain=DOMAIN, data=ENTRY_DATA, version=2)
    entry.add_to_hass(hass)
    unloading = None
    try:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await started.wait()
        assert entry.state is ConfigEntryState.LOADED
        unloading = asyncio.create_task(
            hass.config_entries.async_unload(entry.entry_id)
        )
        await draining.wait()
        assert len(drained_workers) == 1
        worker = drained_workers[0]
        assert not worker.done()
        assert not unloading.done()
    finally:
        release.set()
        if unloading is not None:
            assert await unloading
    assert isinstance(worker.exception(), PlanningCancelled)
    assert entry.state is ConfigEntryState.NOT_LOADED
