"""Private, expiring exports. The browser only gets bytes after HA authentication."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from homeassistant.components import persistent_notification, websocket_api
from homeassistant.components.panel_custom import async_register_panel
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .localization import message
from .schema_compat import vol

_LOGGER = logging.getLogger(__name__)
KEY = f"{DOMAIN}.downloads"
PANEL = "battery-manager-download"
TTL = 3600


class _PrivateStore(Store):
    """HA logs write failures. A link must only be issued after actual success."""

    committed = False

    async def _async_write_data(self, data: dict) -> None:
        await super()._async_write_data(data)
        self.committed = True


class Downloads:
    """One serialized private registry. Never infer ownership from a filename."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = _PrivateStore(hass, 1, KEY, private=True, atomic_writes=True)
        self.entries: dict[str, dict[str, Any]] = {}
        self.lock = asyncio.Lock()

    async def restore(self) -> None:
        stored = await self.store.async_load()
        self.entries = {}
        if not isinstance(stored, dict):
            return
        now = dt_util.utcnow().timestamp()
        for key, item in stored.items():
            # A bounded timestamp also excludes NaN, infinity and oversized integers.
            if not (
                isinstance(key, str)
                and re.fullmatch(r"[a-f0-9]{32}", key)
                and isinstance(item, dict)
                and isinstance(item.get("user"), str)
                and item["user"]
                and isinstance(item.get("name"), str)
                and item["name"]
                and isinstance(item.get("content"), str)
                and isinstance(expires := item.get("expires"), (int, float))
                and not isinstance(expires, bool)
                and 0 < expires <= now + TTL
            ):
                continue
            if expires > now:
                self.entries[key] = item
            self._schedule(key, expires)

    def _schedule(self, key: str, expires: float) -> None:
        async def cleanup(_now: Any) -> None:
            await asyncio.shield(self.hass.async_create_task(expire()))

        async def expire() -> None:
            async with self.lock:
                keep = self.entries.copy()
                keep.pop(key, None)
                try:
                    await self._commit(keep)
                except OSError:
                    _LOGGER.warning("Retrying removal of expired private export")
                    async_call_later(self.hass, 60, cleanup)
                persistent_notification.async_dismiss(self.hass, f"{PANEL}-{key}")

        delay = max(0, expires - dt_util.utcnow().timestamp())
        async_call_later(self.hass, delay, cleanup)

    async def _commit(self, entries: dict) -> None:
        self.store.committed = False
        await self.store.async_save(entries)
        if not self.store.committed:
            raise OSError("Private download registry write failed")
        self.entries = entries

    async def create(self, user_id: str, name: str, content: str) -> str:
        # A cancelled service cannot stop a dispatched file write. Keep the
        # lock, registry and expiry timer in one tracked transaction.
        return await asyncio.shield(
            self.hass.async_create_task(self._publish(user_id, name, content))
        )

    async def _publish(self, user_id: str, name: str, content: str) -> str:
        key = uuid4().hex
        async with self.lock:
            expires = dt_util.utcnow().timestamp() + TTL
            item = {
                "user": user_id,
                "name": name,
                "content": content,
                "expires": expires,
            }
            await self._commit({**self.entries, key: item})
            self._schedule(key, expires)
        persistent_notification.async_create(
            self.hass,
            message(self.hass, "download", url=f"/{PANEL}/{key}"),
            title=message(self.hass, "export_title"),
            notification_id=f"{PANEL}-{key}",
        )
        return key


@websocket_api.websocket_command(
    {vol.Required("type"): "battery_manager/download", vol.Required("key"): str}
)
@callback
def read_download(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    registry: Downloads = hass.data[KEY]
    item = registry.entries.get(msg["key"])
    if (
        item is None
        or item["user"] != connection.user.id
        or not connection.user.is_active
        or dt_util.utcnow().timestamp() >= item["expires"]
    ):
        connection.send_error(msg["id"], "not_found", "Download unavailable")
        return
    connection.send_result(
        msg["id"], {"name": item["name"], "content": item["content"]}
    )


async def setup_downloads(hass: HomeAssistant, module_url: str) -> None:
    registry = Downloads(hass)
    await registry.restore()
    websocket_api.async_register_command(hass, read_download)
    await async_register_panel(
        hass, PANEL, PANEL, module_url=module_url, trust_external=True
    )
    hass.data[KEY] = registry

    # Old versions did not record ownership. Alert the operator without
    # enumerating private names, following symlinks or deleting unrelated files.
    legacy = Path(hass.config.config_dir) / "www" / DOMAIN

    def has_legacy_files() -> bool:
        return legacy.is_symlink() or (legacy.is_dir() and any(legacy.iterdir()))

    if await hass.async_add_executor_job(has_legacy_files):
        persistent_notification.async_create(
            hass,
            message(hass, "legacy_exports"),
            title=message(hass, "export_title"),
            notification_id=f"{PANEL}-legacy",
        )
    else:
        persistent_notification.async_dismiss(hass, f"{PANEL}-legacy")
