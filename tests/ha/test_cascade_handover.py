"""Revocation and independent cascade stops across task cancellation."""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from custom_components.battery_manager.cascade_manager import CascadeManager
from custom_components.battery_manager.const import SUBENTRY_TYPE_CASCADE
from tests.ha.test_cascade_manager import _Coordinator, _root_plan


@pytest.mark.parametrize("cancel", [False, True])
async def test_disable_during_leaf_confirmation_prevents_next_gate_start(cancel):
    """BM-LAST-043: a queued disable withdraws starts before taking the lock."""
    now = datetime(2026, 2, 3, 12)
    owner = _Coordinator(now)
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    for actor in ("switch.input", "switch.output"):
        owner.hass.states.get(actor).state = "on"
        state["claims"][actor] = True
    manager.async_reconcile_topologies = AsyncMock()
    item = _root_plan(now)
    item.cascade_id = "chain"
    sent, ack, waiting = asyncio.Event(), asyncio.Event(), asyncio.Event()
    switch = owner._switch_entity

    async def delayed(entity, on, **kwargs):
        if on and not sent.is_set():
            assert entity == "switch.leaf"
            sent.set()
            await ack.wait()
        return await switch(entity, on, **kwargs)

    class ObservedLock(asyncio.Lock):
        async def acquire(self):
            if self.locked():
                waiting.set()
            return await super().acquire()

    owner._switch_entity = delayed
    manager._locks["chain"] = ObservedLock()
    async with asyncio.timeout(2):
        applying = asyncio.create_task(
            manager.async_apply(
                SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),)),
                SimpleNamespace(cascade_plans=(item,)),
                (),
                now,
            )
        )
        await sent.wait()
        disabling = asyncio.create_task(manager.async_set_enabled("chain", False))
        await waiting.wait()
        assert not manager.terminal_test_available("chain")
        with pytest.raises(HomeAssistantError, match="Retry"):
            await manager.async_set_enabled("chain", True)
        if cancel:
            disabling.cancel()
            with pytest.raises(asyncio.CancelledError):
                await disabling
            disabling = manager._disable_tasks["chain"]
        ack.set()
        await applying
        assert await disabling
    assert owner.calls == [
        ("switch.leaf", True),
        ("switch.leaf", False),
        ("switch.output", False),
        ("switch.input", False),
    ]
    assert not manager.enabled("chain") and owner.flushed == 1


@pytest.mark.parametrize("outcome", ["retry", "missing", "unload", "member"])
async def test_cancelled_disable_retains_one_tracked_stop(outcome, caplog):
    """BM-LAST-044: losing the caller cannot revoke the chain's stop."""
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state["enabled"] = True
    entered, finish = asyncio.Event(), asyncio.Event()
    owner.hass.states.get("switch.leaf").state = "on"
    switch = owner._switch_entity

    async def send(entity, on, **kwargs):
        entered.set()
        await finish.wait()
        return await switch(entity, on, **kwargs)

    owner._switch_entity = send
    owner.async_book_terminal_test = AsyncMock(return_value=outcome != "missing")
    async with asyncio.timeout(2):
        caller = asyncio.create_task(manager.async_set_enabled("chain", False))
        await entered.wait()
        caller.cancel()
        with pytest.raises(asyncio.CancelledError):
            await caller
        stop = manager._disable_tasks["chain"]
        assert not stop.done()
        if outcome == "unload":
            await manager.async_shutdown()
            assert stop.cancelled() and not manager._disable_tasks
            assert not state["enabled"]
            return
        if outcome == "member":
            owner._load_bm_enabled = {"b1": False}
            manager.release_member_control("b1")
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await stop
            assert owner.calls == [("switch.leaf", False)]
            return
        if outcome == "retry":
            retry = asyncio.create_task(manager.async_set_enabled("chain", False))
        finish.set()
        if outcome == "missing":
            with pytest.raises(HomeAssistantError, match="handover"):
                await stop
            assert "disable failed" in caplog.text
            with pytest.raises(HomeAssistantError, match="Retry"):
                await manager.async_set_enabled("chain", True)
        else:
            assert await retry
        owner.async_book_terminal_test.assert_awaited_once()
        assert owner.calls == [("switch.leaf", False)]
        assert not manager._disable_tasks


@pytest.mark.parametrize("unload", [False, True])
async def test_terminal_cleanup_only_blocks_its_own_safety_stop(unload):
    """BM-LAST-023/047: a peer path stops before test cleanup finishes."""
    now = dt_util.utcnow()
    owner = _Coordinator(now)
    manager = CascadeManager(owner)
    owner.entry.subentries["peer"] = SimpleNamespace(
        subentry_type=SUBENTRY_TYPE_CASCADE, data={}, title="peer"
    )
    for cid in ("chain", "peer"):
        manager._state(cid)["enabled"] = True
    started, cleaning, finish, peer_off = (asyncio.Event() for _ in range(4))
    stopped = []

    async def terminal():
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            cleaning.set()
            await finish.wait()

    async def stop(cid, *_):
        stopped.append(cid)
        if cid == "peer":
            peer_off.set()
        return True

    manager.async_safety_off = stop
    async with asyncio.timeout(2):
        test = manager._terminal_test_tasks["chain"] = asyncio.create_task(terminal())
        await started.wait()
        shed = asyncio.create_task(manager.async_safety_off_active("stale", now))
        await cleaning.wait()
        await peer_off.wait()
        assert stopped == ["peer"]
        await manager.async_safety_off_active("retry", now)
        assert not test.done() and "chain" not in stopped
        if unload:
            owner._actuation_shutdown = True
            shed.cancel()
            await manager.async_shutdown()
            with pytest.raises(asyncio.CancelledError):
                await shed
        else:
            finish.set()
            await shed
            assert stopped.count("chain") == 1
        assert test.done() and not manager._safety_stops
