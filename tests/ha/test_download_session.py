"""The HA access token expires independently of the private download."""

import json
import time
from datetime import timedelta
from unittest.mock import patch

import pytest
from aiohttp import ClientWSTimeout, WSMsgType
from aiohttp.web import WebSocketResponse
from freezegun import freeze_time
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.components.websocket_api.const import URL
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import CLIENT_ID
from test_export_services import HOURLY_DETAILS, _coordinator, _setup_entry
from test_export_services import hass_config_dir as hass_config_dir

from custom_components.battery_manager import downloads
from custom_components.battery_manager.const import (
    DOMAIN,
    SERVICE_EXPORT_HOURLY_DETAILS,
)


@pytest.fixture
def download_clock(hass):
    # HA binds loop.time on the instance, bypassing freezegun's class patch.
    monotonic = time.monotonic
    with (
        freeze_time(ignore=["aiohttp"]) as freezer,
        patch.object(hass.loop, "time", monotonic),
    ):
        yield freezer


@pytest.fixture
def download_timers():
    schedule = downloads.async_call_later
    cancellations = []

    def track_timer(*args):
        cancel = schedule(*args)
        cancellations.append(cancel)
        return cancel

    with patch.object(downloads, "async_call_later", track_timer):
        yield
    for cancel in cancellations:
        cancel()


@pytest.fixture
def websocket_transport(monkeypatch):
    # aiohttp can re-arm its heartbeat when the rejected client acknowledges
    # the close frame. Heartbeats are unrelated to the authentication probe.
    def without_heartbeat(*, heartbeat, **kwargs):
        return WebSocketResponse(**kwargs)

    monkeypatch.setattr(
        "homeassistant.components.websocket_api.http.web.WebSocketResponse",
        without_heartbeat,
    )


async def test_private_download_denies_expired_ha_access_token(
    hass, hass_client_no_auth, download_clock, download_timers, websocket_transport
):
    assert await async_setup_component(hass, "websocket_api", {})
    entry = await _setup_entry(hass)
    _coordinator(hass, entry).data = {"hourly_details": HOURLY_DETAILS}
    registry = hass.data[downloads.KEY]
    owner = await hass.auth.async_create_user(
        "Export owner", group_ids=[GROUP_ID_ADMIN]
    )
    client = await hass_client_no_auth()
    timeout = ClientWSTimeout(ws_receive=5)

    async def authenticate(websocket, token):
        assert (await websocket.receive_json())["type"] == "auth_required"
        await websocket.send_json({"type": "auth", "access_token": token})
        return await websocket.receive_json()

    async def read_download(websocket, key, message_id):
        await websocket.send_json(
            {"id": message_id, "type": "battery_manager/download", "key": key}
        )
        reply = await websocket.receive_json()
        assert reply["id"] == message_id
        assert reply["success"] is True
        return reply["result"]

    refresh_token = await hass.auth.async_create_refresh_token(owner, CLIENT_ID)
    old_token = hass.auth.async_create_access_token(refresh_token)
    async with client.ws_connect(URL, timeout=timeout) as websocket:
        assert (await authenticate(websocket, old_token))["type"] == "auth_ok"
        await websocket.send_json(
            {
                "id": 1,
                "type": "call_service",
                "domain": DOMAIN,
                "service": SERVICE_EXPORT_HOURLY_DETAILS,
                "service_data": {"download": True, "as_table": False},
            }
        )
        reply = await websocket.receive_json()
        assert reply["id"] == 1
        assert reply["success"] is True
        (key,) = registry.entries
        original_item = registry.entries[key].copy()
        assert original_item["user"] == owner.id
        original_download = await read_download(websocket, key, 2)
        assert (
            original_download["name"] == f"battery_manager_hourly_{entry.entry_id}.txt"
        )
        assert json.loads(original_download["content"]) == HOURLY_DETAILS[0]

    # Advance beyond HA's token-expiration leeway while the export is live.
    download_clock.tick(refresh_token.access_token_expiration + timedelta(seconds=30))
    assert owner.is_active
    assert hass.auth.async_get_refresh_token(refresh_token.id) is refresh_token
    assert dt_util.utcnow().timestamp() < original_item["expires"]
    async with client.ws_connect(URL, timeout=timeout) as websocket:
        rejected = await authenticate(websocket, old_token)
        assert rejected["type"] == "auth_invalid"
        assert "result" not in rejected
        assert (await websocket.receive()).type is WSMsgType.CLOSE

    new_refresh_token = await hass.auth.async_create_refresh_token(owner, CLIENT_ID)
    assert new_refresh_token.id != refresh_token.id
    new_token = hass.auth.async_create_access_token(new_refresh_token)
    async with client.ws_connect(URL, timeout=timeout) as websocket:
        assert (await authenticate(websocket, new_token))["type"] == "auth_ok"
        assert await read_download(websocket, key, 1) == original_download
    assert registry.entries[key] == original_item
