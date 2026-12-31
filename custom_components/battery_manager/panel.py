"""Entry-scoped sidebar ownership and panel WebSockets."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.auth import EVENT_USER_UPDATED
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.core import Event, EventStateReportedData, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_track_state_report_event
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from . import device_control, panel_inventory
from .const import DISPLAY_SENSOR_SOURCES, DOMAIN, INTEGRATION_NAME
from .schema_compat import vol

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)
PATH = "battery-manager"
_CHANGED = "battery_manager/inventory_changed"


@dataclass(slots=True)
class _Bindings:
    coordinator: BatteryManagerCoordinator
    devices: list[panel_inventory.Device]
    sources: set[str] = field(default_factory=set)

    late_reports: dict[str, Callable[[], None]] = field(default_factory=dict)

    @callback
    def watch_late_output(self, device: panel_inventory.Device) -> None:
        # HA's normal entity stream skips unchanged values. After a timeout
        # only the next identical report needs an extra inventory refresh.
        row = device_control.physical_entity(self.coordinator, device, "output")
        if row is None or device.id in self.late_reports:
            return
        hass = self.coordinator.hass

        @callback
        def reported(event: Event[EventStateReportedData]) -> None:
            if remove := self.late_reports.pop(device.id, None):
                remove()
                async_dispatcher_send(hass, _CHANGED)

        self.late_reports[device.id] = async_track_state_report_event(
            hass, row.entity_id, reported
        )

    def refresh_sources(self) -> None:
        """Watch configured and currently resolved IDs, dropping retired meters."""
        registry = er.async_get(self.coordinator.hass)
        self.sources.clear()
        for device in self.devices:
            self.sources.update(
                source for source in device.tracked_sources().values() if source
            )
            for identity in device.registry_ids.values():
                if row := registry.async_get(identity):
                    self.sources.add(row.entity_id)


_BINDINGS: HassKey[_Bindings] = HassKey("battery_manager.panel_bindings")


def display_conflicts(hass: HomeAssistant, cfg: dict[str, Any]) -> set[str]:
    """Apply the same loaded registry identities in options as in the inventory."""
    current = hass.data.get(_BINDINGS)
    aliases = current.devices[0].aliases(er.async_get(hass)) if current else {}
    return panel_inventory.display_conflicts(cfg, aliases)


@callback
def update_display(c: BatteryManagerCoordinator, changed: set[str]) -> None:
    """Rebind only edited meters. Preserve all other captured registry identities."""
    current = c.hass.data.get(_BINDINGS)
    if current is None or current.coordinator is not c:
        return
    main = current.devices[0]
    registry = er.async_get(c.hass)
    for key in changed:
        role = DISPLAY_SENSOR_SOURCES[key]
        source = c.raw_config.get(key)
        main.registry_ids.pop(role, None)
        if role == "ac_pv" and not source:
            source = panel_inventory.ac_pv_source(c.raw_config)
            if source and (identity := main.registry_ids.get("pv_generation")):
                main.registry_ids[role] = identity
        elif source and (row := registry.async_get(source)):
            main.registry_ids[role] = row.id
        main.sources[role] = source
    current.refresh_sources()
    async_dispatcher_send(c.hass, _CHANGED)


@callback
def async_register_api(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, inventory)
    websocket_api.async_register_command(hass, inventory_changed)
    websocket_api.async_register_command(hass, device_control_command)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "battery_manager/inventory",
        vol.Optional("power_reports"): bool,
    }
)
@callback
def inventory(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Only serve the same fully initialized coordinator as the HA actions."""
    current = hass.data.get(_BINDINGS)
    if (
        current is None
        or hass.data.get(DOMAIN, {}).get(current.coordinator.entry.entry_id)
        is not current.coordinator
        or current.coordinator.actuation_stopped()
    ):
        connection.send_error(msg["id"], "not_loaded", "Battery Manager is not loaded")
        return
    user = connection.user
    result = (
        panel_inventory.view(current.coordinator, current.devices, user)
        if user.is_active
        else None
    )
    if result is None:
        connection.send_error(
            msg["id"], websocket_api.ERR_UNAUTHORIZED, "Not authorized"
        )
        return
    if msg.get("power_reports"):
        result = panel_inventory.power_reports(current.coordinator, result)
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "battery_manager/device_control",
        vol.Required("entry_id"): str,
        vol.Required("device_id"): str,
        vol.Required("binding"): str,
        vol.Required("role"): vol.In(device_control.ROLES),
        vol.Required("value"): str,
        vol.Required("confirmed"): bool,
    }
)
@websocket_api.async_response
async def device_control_command(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Operate only the authenticated user's current configured binding."""
    user = await hass.auth.async_get_user(connection.user.id)
    current = hass.data.get(_BINDINGS)

    def still_loaded() -> bool:
        return bool(
            current is not None
            and hass.data.get(_BINDINGS) is current
            and current.coordinator.entry.entry_id == msg["entry_id"]
            and hass.data.get(DOMAIN, {}).get(msg["entry_id"]) is current.coordinator
            and not current.coordinator.actuation_stopped()
            and not hass.is_stopping
        )

    device = None
    try:
        if current is None or not still_loaded():
            raise device_control.Rejected("not_loaded")
        if user is None or not user.is_active:
            raise device_control.Rejected("unauthorized")
        device = next(
            (row for row in current.devices if row.id == msg["device_id"]), None
        )
        if device is None or device.control_binding != msg["binding"]:
            raise device_control.Rejected("not_available")
        output_reported_at = await device_control.execute(
            current.coordinator,
            device,
            msg["role"],
            msg["value"],
            msg["confirmed"],
            user,
            connection.context(msg),
            still_loaded,
            lambda: async_dispatcher_send(hass, _CHANGED),
        )
    except device_control.Rejected as err:
        if (
            str(err) == "feedback_timeout"
            and msg["role"] == "output"
            and current is not None
            and device is not None
            and still_loaded()
        ):
            # A matching report can arrive before the first browser refresh.
            # Capture the cutoff now without exposing any entity state.
            reply = websocket_api.error_message(
                msg["id"], str(err), "Device control rejected"
            )
            reply["error"]["output_timeout_at"] = dt_util.utcnow().isoformat()
            current.watch_late_output(device)
            connection.send_message(reply)
            return
        connection.send_error(msg["id"], str(err), "Device control rejected")
    else:
        result = {"state": msg["value"]}
        if output_reported_at is not None:
            result["output_reported_at"] = output_reported_at
        connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): _CHANGED})
@callback
def inventory_changed(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Signal invalidation only. Each subsequent read rechecks the caller's grants."""

    @callback
    def invalidate() -> None:
        connection.send_event(msg["id"], {})

    @callback
    def user_updated(event: Event) -> None:
        if event.data["user_id"] == connection.user.id:
            invalidate()

    unsubscribe = async_dispatcher_connect(hass, _CHANGED, invalidate)
    unwatch = hass.bus.async_listen(EVENT_USER_UPDATED, user_updated)

    @callback
    def remove() -> None:
        unsubscribe()
        unwatch()

    connection.subscriptions[msg["id"]] = remove
    connection.send_result(msg["id"])


async def async_setup_entry(c: BatteryManagerCoordinator, module_url: str) -> None:
    """Capture loaded topology once. Look up current entity IDs on demand."""
    hass, entry = c.hass, c.entry
    bindings = panel_inventory.devices(c)
    registry = er.async_get(hass)
    tracked = {
        row.entity_id
        for row in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    current = _Bindings(c, bindings)
    current.refresh_sources()
    sources = current.sources

    @callback
    def changed(event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        data = event.data
        entity_id = data["entity_id"]
        old_id = data.get("old_entity_id", entity_id)
        if (
            data["action"] == "update"
            and old_id == entity_id
            and not (
                {
                    "disabled_by",
                    "config_entry_id",
                    "config_subentry_id",
                    "area_id",
                    "device_id",
                    "unique_id",
                    "capabilities",
                    "device_class",
                    "original_device_class",
                    "unit_of_measurement",
                }
                & data["changes"].keys()
            )
        ):
            return
        row = registry.async_get(entity_id)
        ours = row is not None and row.config_entry_id == entry.entry_id
        if (
            not ours
            and old_id not in tracked
            and old_id not in sources
            and entity_id not in sources
        ):
            return
        tracked.discard(old_id)
        if ours:
            tracked.add(entity_id)
        if row and (old_id in sources or entity_id in sources):
            # Sources can first register after our config entry has loaded.
            # Follow their immutable identity only for the read-only UI.
            for binding in bindings:
                for role, configured in binding.tracked_sources().items():
                    if configured in (old_id, entity_id):
                        binding.registry_ids.setdefault(role, row.id)
            current.refresh_sources()
        async_dispatcher_send(hass, _CHANGED)

    @callback
    def area_changed(event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        # HA can grant access by area. Moving a device (even the parent of
        # a source meter) need not change its entity registry row or state.
        data = event.data
        if data["action"] != "update" or "area_id" not in data["changes"]:
            return
        devices = dr.async_get(hass)
        for entity_id in tracked | sources:
            row = registry.async_get(entity_id)
            if not row or not row.device_id:
                continue
            # Child devices inherit their parent's area on newer HA versions.
            # HA 2026.8 only has ordinary devices.
            owner = devices.async_get(row.device_id)
            if data["device_id"] in (
                row.device_id,
                getattr(owner, "parent_device_id", None),
            ):
                async_dispatcher_send(hass, _CHANGED)
                return

    @callback
    def clear() -> None:
        for remove in current.late_reports.values():
            remove()
        current.late_reports.clear()
        hass.data.pop(_BINDINGS, None)
        async_dispatcher_send(hass, _CHANGED)

    entry.async_on_unload(
        hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, changed)
    )
    entry.async_on_unload(
        hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, area_changed)
    )
    entry.async_on_unload(clear)
    hass.data[_BINDINGS] = current
    async_dispatcher_send(hass, _CHANGED)

    if frontend.async_panel_exists(hass, PATH):
        _LOGGER.warning("Sidebar path /%s already in use", PATH)
        return
    await panel_custom.async_register_panel(
        hass,
        PATH,
        "battery-manager-panel",
        sidebar_title=INTEGRATION_NAME,
        sidebar_icon="mdi:battery-charging",
        module_url=module_url,
        trust_external=True,
    )
    owned = hass.data[frontend.DATA_PANELS][PATH]

    @callback
    def remove_panel() -> None:
        # Another integration can replace or reclaim the path during our lifetime.
        if hass.data.get(frontend.DATA_PANELS, {}).get(PATH) is owned:
            frontend.async_remove_panel(hass, PATH)

    entry.async_on_unload(remove_panel)
