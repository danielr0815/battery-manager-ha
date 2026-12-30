"""Disposable loopback HA for the sidebar test, with only synthetic states."""

import asyncio
import logging
import os
import signal
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from types import MappingProxyType

from homeassistant import loader
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.bootstrap import async_load_base_functionality
from homeassistant.components.http.config import (
    HTTP_STORAGE_SCHEMA,
    async_get_and_load_store,
)
from homeassistant.components.http.server import async_verify_can_bind
from homeassistant.components.onboarding import (
    STORAGE_KEY,
    STORAGE_VERSION,
    OnboardingStorage,
)
from homeassistant.components.onboarding.const import STEPS
from homeassistant.config_entries import (
    SOURCE_USER,
    ConfigEntries,
    ConfigEntry,
    ConfigEntryState,
)
from homeassistant.core import HomeAssistant
from homeassistant.core_config import async_process_ha_core_config
from homeassistant.helpers.recorder import async_initialize_recorder
from homeassistant.setup import async_setup_component

HOST = "127.0.0.1"
DOMAIN = "battery_manager"


async def start(hass: HomeAssistant, port: int, password: str) -> None:
    config = {
        "homeassistant": {
            "name": "Panel demo",
            "time_zone": "Europe/Berlin",
            "unit_system": "metric",
        },
        "frontend": {},
    }
    loader.async_setup(hass)
    hass.config.skip_pip = True
    hass.config_entries = ConfigEntries(hass, config)
    await loader.async_get_custom_components(hass)
    if not await async_load_base_functionality(hass):
        raise RuntimeError("Core initialization failed")
    await async_process_ha_core_config(hass, config["homeassistant"])
    await OnboardingStorage(
        hass, STORAGE_VERSION, STORAGE_KEY, private=True
    ).async_save({"done": list(STEPS)})
    store = await async_get_and_load_store(hass)
    listener = HTTP_STORAGE_SCHEMA({"server_host": [HOST], "server_port": port})
    await async_verify_can_bind(hass, listener)
    await store.async_set_pending(listener)
    await store.async_promote_pending()
    async_initialize_recorder(hass)
    # HA awaits recorder/info and brands/access_token before mounting panels.
    for domain in ("homeassistant", "recorder", "brands", "frontend"):
        if not await async_setup_component(hass, domain, config):
            raise RuntimeError(f"Setup failed for {domain}")
    provider = hass.auth.get_auth_provider("homeassistant", None)
    await provider.async_add_auth("operator", password)
    credentials = await provider.async_get_or_create_credentials(
        {"username": "operator"}
    )
    user = await hass.auth.async_create_user("Operator", group_ids=[GROUP_ID_ADMIN])
    await hass.auth.async_link_user(user, credentials)
    hass.states.async_set(
        "sensor.house_soc",
        "62",
        {"unit_of_measurement": "%", "device_class": "battery"},
    )
    data = {"soc_entity": "sensor.house_soc"}
    for role, watts in (
        ("operation_pv_power", 420),
        ("display_ac_house_power", 740),
        ("live_ac_grid_power", 20),
        ("feedin_battery_power", -300),
    ):
        entity_id = f"sensor.{role}"
        data[f"{role}_entity"] = entity_id
        hass.states.async_set(
            entity_id, str(watts), {"unit_of_measurement": "W", "device_class": "power"}
        )
    for day in ("today", "tomorrow", "day_after"):
        data[f"pv_forecast_{day}_entity"] = f"sensor.pv_{day}"
        hass.states.async_set(f"sensor.pv_{day}", "10", {"unit_of_measurement": "kWh"})
    entry = ConfigEntry(
        domain=DOMAIN,
        version=2,
        minor_version=1,
        title="Battery Manager",
        source=SOURCE_USER,
        data=data,
        options={},
        discovery_keys=MappingProxyType({}),
        unique_id=None,
        subentries_data=None,
    )
    await hass.config_entries.async_add(entry)
    if entry.state is not ConfigEntryState.LOADED:
        raise RuntimeError(f"Battery Manager setup failed: {entry.state}")
    await hass.async_start()
    await hass.async_block_till_done()


async def run() -> None:
    password = os.environ.pop("BM_TEST_PASSWORD")
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    done = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(name, done.set)
    with TemporaryDirectory(prefix="bm-panel-") as directory:
        components = Path(directory) / "custom_components"
        components.mkdir()
        (components / DOMAIN).symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components" / DOMAIN
        )
        hass = HomeAssistant(directory)
        try:
            async with asyncio.timeout(45):
                await start(hass, port, password)
            print(f"READY http://{HOST}:{port}", flush=True)
            await done.wait()
        finally:
            await hass.async_stop(force=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(run())
