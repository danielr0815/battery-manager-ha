"""Focused regressions for the documented HA boundaries."""

from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from homeassistant.core import Context
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_get_persistent_notifications,
)
from test_archive_storage import _history
from test_coordinated_actuation import DCDC, PSU24
from test_coordinated_actuation import rig as rig
from test_dc24_stability import (
    GRID,
    MIN_RUN,
    OVERLAP_SECONDS,
    PV_REASON,
    STATUS48,
    ess_config,
    ess_power,
    propose,
    tick,
)
from test_export_services import HOURLY_DETAILS, _coordinator, _setup_entry
from test_export_services import hass_config_dir as hass_config_dir

from custom_components.battery_manager import downloads
from custom_components.battery_manager.archive_storage import ArchiveStorage
from custom_components.battery_manager.const import (
    CONF_SUPPORT_SWITCH_DELAY_S,
    DOMAIN,
    FEEDIN_BOOKING_STORE_KEY,
    LEARNED_STORE_KEY,
    LEARNED_STORE_MAJOR,
    SERVICE_EXPORT_HOURLY_DETAILS,
    STORAGE_VERSION,
    SUPPORT_HANDOVER_STORE_KEY,
)


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize("ac_in", [-250, 1], ids=["qualified", "grid-draw"])
async def test_ess_positive_ac_in_revokes_dc24_overlap(rig, hass, freezer, ac_in):
    coordinator, calls, _, _ = rig
    ess_config(coordinator, hass)
    coordinator.raw_config[CONF_SUPPORT_SWITCH_DELAY_S] = OVERLAP_SECONDS
    coordinator._get_soc = lambda _: 64
    coordinator._schedule_replan = Mock()
    stability = coordinator.dc24_stability
    stability.start()
    try:
        tick(freezer, MIN_RUN)
        hass.states.async_set(STATUS48, "off")
        ess_power(hass, grid=0)
        for _ in range(5):
            tick(freezer, 60)
            ess_power(hass, grid=0)
        assert stability.qualification == "qualified"
        hass.states.async_set(GRID, "on")
        overlapped = []

        async def change_ac_input(seconds):
            assert seconds == OVERLAP_SECONDS
            assert stability.admitted is not None
            assert [
                (entity, on) for entity, on in calls if entity in (PSU24, DCDC)
            ] == [(DCDC, True)]
            assert hass.states.is_state(PSU24, "on")
            assert hass.states.is_state(DCDC, "on")
            tick(freezer, seconds / 2)
            ess_power(hass, ac_in=ac_in, grid=0)
            tick(freezer, seconds / 2)
            overlapped.append(seconds)

        with patch(
            "custom_components.battery_manager.rail_transfer.asyncio.sleep",
            change_ac_input,
        ):
            await propose(coordinator, False, PV_REASON)
        assert overlapped == [OVERLAP_SECONDS]
        rail_calls = [call for call in calls if call[0] in (PSU24, DCDC)]
        if ac_in > 0:
            assert rail_calls == [(DCDC, True)]
            assert hass.states.is_state(PSU24, "on")
            assert coordinator._support_state["dc24"] is True
            assert coordinator._coordinated_support_diag["dc24_stability"] == (
                "overlap_evidence_lost"
            )
        else:
            assert rail_calls == [(DCDC, True), (PSU24, False)]
            assert hass.states.is_state(PSU24, "off")
            assert coordinator._support_state["dc24"] is False
    finally:
        stability.stop()


@pytest.fixture
async def download_timers(hass):
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    cancellations = []

    def schedule(hass, delay, action):
        cancel = async_call_later(hass, delay, action)
        cancellations.append(cancel)
        return cancel

    try:
        with patch.object(downloads, "async_call_later", schedule):
            yield cancellations
    finally:
        for cancel in cancellations:
            cancel()
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def _export_key(hass, user_id):
    registry = hass.data[downloads.KEY]
    before = set(registry.entries)
    await hass.services.async_call(
        DOMAIN,
        SERVICE_EXPORT_HOURLY_DETAILS,
        {"download": True, "as_table": False},
        blocking=True,
        context=Context(user_id=user_id),
    )
    (key,) = registry.entries.keys() - before
    return key


async def test_private_download_denies_deactivated_owner(
    hass, hass_owner_user, download_timers
):
    user = await hass.auth.async_create_user("Download account")
    key = await _export_key(hass, user.id)
    response = Mock()
    connection = SimpleNamespace(
        user=user, send_error=response.send_error, send_result=response.send_result
    )

    downloads.read_download(hass, connection, {"id": 1, "key": key})
    exported = response.send_result.call_args.args[1]
    assert "55" in exported["content"]
    response.send_error.assert_not_called()
    response.reset_mock()

    # HA invalidates sessions on deactivation. Exercise the same command with
    # the original identity to prove the handler's independent active check.
    await hass.auth.async_deactivate_user(user)
    assert not user.is_active
    assert key in hass.data[downloads.KEY].entries
    downloads.read_download(hass, connection, {"id": 2, "key": key})
    response.send_error.assert_called_once_with(2, "not_found", "Download unavailable")
    response.send_result.assert_not_called()


@pytest.mark.freeze_time(real_asyncio=True)
async def test_private_download_keeps_original_expiry_after_restore(
    hass, hass_ws_client, hass_admin_user, freezer, download_timers
):
    (refresh_token,) = hass_admin_user.refresh_tokens.values()

    async def read(key):
        access_token = hass.auth.async_create_access_token(refresh_token)
        async with await hass_ws_client(hass, access_token=access_token) as websocket:
            await websocket.send_json_auto_id(
                {"type": "battery_manager/download", "key": key}
            )
            return await websocket.receive_json()

    async def advance(seconds):
        freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(hass, dt_util.utcnow())
        await hass.async_block_till_done()

    start = dt_util.utcnow().timestamp()
    first = await _export_key(hass, hass_admin_user.id)
    assert len(download_timers) == 1
    await advance(1800)
    # A new registry owns cleanup after startup, with only the saved deadline.
    download_timers[0]()
    restored = downloads.Downloads(hass)
    await restored.restore()
    hass.data[downloads.KEY] = restored
    assert restored.entries[first]["expires"] == start + 3600
    second = await _export_key(hass, hass_admin_user.id)
    assert second != first
    assert restored.entries[second]["expires"] == start + 5400
    note = f"{downloads.PANEL}-{first}"
    second_note = f"{downloads.PANEL}-{second}"
    assert note in async_get_persistent_notifications(hass)

    await advance(1799)
    assert (await read(first))["success"]
    await advance(1)
    result = await read(first)
    assert not result["success"]
    assert result["error"]["code"] == "not_found"
    assert (await read(second))["success"]
    assert first not in restored.entries
    assert note not in async_get_persistent_notifications(hass)
    assert second_note in async_get_persistent_notifications(hass)
    saved = await downloads.Downloads(hass).store.async_load()
    assert set(saved) == {second}
    assert saved[second]["expires"] == start + 5400
    await advance(1799)
    assert (await read(second))["success"]
    await advance(1)
    assert not (await read(second))["success"]
    assert second_note not in async_get_persistent_notifications(hass)
    assert await downloads.Downloads(hass).store.async_load() == {}


@pytest.mark.freeze_time(real_asyncio=True)
@pytest.mark.parametrize(
    "with_runtime", [False, True], ids=["without-runtime", "with-runtime"]
)
async def test_remove_entry_clears_owned_stores(
    hass, hass_storage, freezer, with_runtime
):
    entry = await _setup_entry(hass)
    coordinator = _coordinator(hass, entry)
    entry_id = entry.entry_id
    versions = {
        DOMAIN: STORAGE_VERSION,
        f"{DOMAIN}.quality": 1,
        f"{DOMAIN}.{FEEDIN_BOOKING_STORE_KEY}": STORAGE_VERSION,
        f"{DOMAIN}.{SUPPORT_HANDOVER_STORE_KEY}": 1,
        f"{DOMAIN}.{LEARNED_STORE_KEY}": LEARNED_STORE_MAJOR,
    }
    owned = {f"{prefix}.{entry_id}" for prefix in versions}
    other = {f"{prefix}.other-entry" for prefix in versions}

    learned_profile = {"weekend": {"p50": [100.0] * 24, "p80": [125.0] * 24}}
    coordinator.learner.data["profiles"]["ac"] = learned_profile
    coordinator._load_runtime_seconds["test-load"] = 120.0
    await coordinator.async_flush_final_state()
    learning_key = f"{DOMAIN}.{LEARNED_STORE_KEY}.{entry_id}"
    await coordinator.learner._store.async_save(coordinator.learner.data)
    runtime_key = f"{DOMAIN}.{entry_id}"
    assert hass_storage[learning_key]["data"]["profiles"]["ac"] == learned_profile
    assert hass_storage[runtime_key]["data"]["load_runtime_seconds"] == {
        "test-load": 120.0
    }
    assert await hass.config_entries.async_reload(entry_id)
    await hass.async_block_till_done()
    assert hass_storage[learning_key]["data"]["profiles"]["ac"] == learned_profile
    assert hass_storage[runtime_key]["data"]["load_runtime_seconds"] == {
        "test-load": 120.0
    }

    reloaded = _coordinator(hass, entry)
    assert reloaded is not coordinator
    assert reloaded.learner.data["profiles"]["ac"] == learned_profile
    assert reloaded.load_runtime_minutes("test-load") == 2.0
    assert await hass.config_entries.async_unload(entry_id)
    for prefix, version in versions.items():
        key = f"{prefix}.{entry_id}"
        if key not in hass_storage:
            await Store(hass, version, key).async_save({"owned": entry_id})
        await Store(hass, version, f"{prefix}.other-entry").async_save(
            {"foreign": True}
        )
    assert owned <= hass_storage.keys()
    foreign_storage = {key: deepcopy(hass_storage[key]) for key in other}

    archive = ArchiveStorage(hass, entry_id)
    foreign_archive = ArchiveStorage(hass, "other-entry")
    history = _history()
    await archive.async_flush(history.snapshot())
    await foreign_archive.async_flush(history.snapshot())
    assert await archive.async_load() == history.export()
    assert await foreign_archive.async_load() == history.export()

    assert not hasattr(entry, "runtime_data")
    if with_runtime:
        # Exercise the integration's alternate removal path for a teardown
        # that still provides the already stopped coordinator.
        entry.runtime_data = reloaded
    assert await hass.config_entries.async_remove(entry_id) == {
        "require_restart": False
    }
    assert hass.config_entries.async_get_entry(entry_id) is None
    assert not (owned & hass_storage.keys())
    assert not archive.path.exists()

    freezer.tick(timedelta(minutes=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert not (owned & hass_storage.keys())
    assert not archive.path.exists()
    assert {key: hass_storage[key] for key in other} == foreign_storage
    assert await foreign_archive.async_load() == history.export()
