"""Authenticated, read-only appliance views without recording large HA attributes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .appliance_sensor import APPLIANCE_SENSORS
from .const import DOMAIN, SUBENTRY_TYPE_APPLIANCE
from .schema_compat import vol

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


def readable_appliances(
    coordinator: BatteryManagerCoordinator, user: User
) -> set[str] | None:
    """Return authorized detail IDs, or None for unrestricted read access.

    The historical payload includes complete programs, learning history and
    raw source states. A grant for just a compact sensor must not expose it.
    Check the sources of the actual snapshot, including during a reconfigure.
    """
    if user.is_admin or user.permissions.access_all_entities(POLICY_READ):
        return None
    registry = er.async_get(coordinator.hass)
    entry = coordinator.entry
    allowed = set()
    for key, subentry in entry.subentries.items():
        if subentry.subentry_type != SUBENTRY_TYPE_APPLIANCE:
            continue
        if not all(
            (
                entity_id := registry.async_get_entity_id(
                    "sensor", DOMAIN, f"{entry.entry_id}_appliance_{role}_{key}"
                )
            )
            and user.permissions.check_entity(entity_id, POLICY_READ)
            for role, *_ in APPLIANCE_SENSORS
        ):
            continue
        snapshot = coordinator.appliances.entity_snapshot(key)
        if snapshot and all(
            user.permissions.check_entity(source["entity_id"], POLICY_READ)
            for source in snapshot["sources"]
            if source.get("entity_id")
        ):
            allowed.add(key)
    return allowed


@callback
def async_register_appliance_api(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, appliance_snapshot)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "battery_manager/appliances",
        vol.Optional("entry_id"): str,
        vol.Optional("appliance_ids"): [str],
    }
)
@callback
def appliance_snapshot(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    user = connection.user
    if not user.is_active:
        connection.send_error(
            msg["id"], websocket_api.ERR_UNAUTHORIZED, "Not authorized"
        )
        return
    coordinators = hass.data.get(DOMAIN, {})
    entry_id = msg.get("entry_id")
    if entry_id is None:
        connection.send_result(
            msg["id"],
            {
                "entries": [
                    {"entry_id": key, "title": coordinator.entry.title}
                    for key, coordinator in coordinators.items()
                    if not coordinator._actuation_shutdown
                    and readable_appliances(coordinator, user) != set()
                ]
            },
        )
        return
    coordinator = coordinators.get(entry_id)
    if coordinator is None or coordinator._actuation_shutdown:
        connection.send_error(
            msg["id"], "not_loaded", "Battery Manager entry is not loaded"
        )
        return
    allowed = readable_appliances(coordinator, user)
    ids = msg.get("appliance_ids")
    if allowed is not None and not allowed:
        connection.send_error(
            msg["id"], "not_loaded", "Battery Manager entry is not loaded"
        )
        return
    if ids is not None and any(
        (allowed is not None and key not in allowed)
        or coordinator.appliances.entity_snapshot(key) is None
        for key in set(ids)
    ):
        connection.send_error(
            msg["id"], "not_found", "Household appliance does not belong to this entry"
        )
        return
    if allowed is not None and ids is None:
        ids = list(allowed)
    payload = coordinator.appliances.payload(ids)
    if allowed is not None:
        # A global revision also changes when an inaccessible appliance runs.
        payload["revision"] = sum(row["revision"] for row in payload["appliances"])
    connection.send_result(msg["id"], payload)
