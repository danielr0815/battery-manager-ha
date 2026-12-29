"""Small, permission-filtered bindings for the panel and compact cards."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.helpers import entity_registry as er

from . import dc24_stability, grid_settings
from .appliance_api import readable_appliances
from .appliance_runtime import SOURCE_KEYS
from .appliance_sensor import APPLIANCE_SENSORS
from .const import (
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_EXPORT_METER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_FEEDIN_ENABLED,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_INPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_SOC_ENTITY,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC24_POWER_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC48_POWER_ENTITY,
    CONF_SUPPORT_DC48_SWITCH,
    DOMAIN,
    ENTITY_FEEDIN_MODE,
    ENTITY_FEEDIN_SWITCH,
    ENTITY_INVERTER_STATUS,
    ENTITY_SOC_FORECAST_CURVE,
    ENTITY_SUPPORT_DC24,
    ENTITY_SUPPORT_DC24_MANUAL,
    ENTITY_SUPPORT_DC48,
    ENTITY_SUPPORT_DC48_MANUAL,
    ENTITY_VACATION_MODE,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_CASCADE,
)
from .market import CONF_MARKET_ENABLED
from .system_config import ordered_load_subentries

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


@dataclass(slots=True)
class Device:
    """Capture only loaded bindings. HA mutates subentries before a reload."""

    id: str
    kind: str
    name: str
    roles: dict[str, tuple[str, str]]
    sources: dict[str, str | None] = field(default_factory=dict)
    members: tuple[str, ...] = ()
    terminal: str | None = None
    managed: bool = False
    registry_ids: dict[str, str] = field(default_factory=dict)


def devices(c: BatteryManagerCoordinator) -> list[Device]:
    """Build the equipment list independently of any successful plan."""
    cfg = c.raw_config
    main = Device(
        "main",
        "main",
        c.entry.title,
        {
            "forecast": ("sensor", ENTITY_SOC_FORECAST_CURVE),
            "quality": ("sensor", "quality"),
            "planning": ("sensor", "planning_status"),
            "vacation": ("switch", ENTITY_VACATION_MODE),
            "inverter": ("binary_sensor", ENTITY_INVERTER_STATUS),
        },
        {
            "soc": cfg.get(CONF_SOC_ENTITY),
            "power": cfg.get(CONF_FEEDIN_BATTERY_POWER_ENTITY),
            "pv": cfg.get("operation_pv_power_entity"),
            "house": cfg.get("operation_house_power_entity"),
            "grid": grid_settings.grid_meter(cfg),
            "grid_import": cfg.get("operation_import_power_entity"),
            "grid_export": cfg.get("operation_export_power_entity"),
            # Source boundaries matter: AC solar and PSU intake are not DC telemetry.
            "pv_generation": cfg.get(dc24_stability.PV_ENTITY),
            "ac_grid": cfg.get("live_ac_grid_power_entity"),
            "psu24": cfg.get(CONF_SUPPORT_DC24_POWER_ENTITY),
            "psu48": cfg.get(CONF_SUPPORT_DC48_POWER_ENTITY),
            "ac_input": cfg.get("live_ac_input_power_entity"),
            "ac_output": cfg.get("live_ac_output_power_entity"),
            "dc24": cfg.get(CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY),
            "dc48": cfg.get(CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY),
        },
    )
    if c.presence.mode != "off":
        main.roles["presence"] = ("sensor", "presence_state")
    if cfg.get(CONF_FEEDIN_ENABLED):
        main.roles["feedin"] = ("switch", ENTITY_FEEDIN_SWITCH)
        main.roles["feedin_mode"] = ("sensor", ENTITY_FEEDIN_MODE)
    for rail, source, status, manual in (
        (
            "24",
            CONF_SUPPORT_DC24_SWITCH,
            ENTITY_SUPPORT_DC24,
            ENTITY_SUPPORT_DC24_MANUAL,
        ),
        (
            "48",
            CONF_SUPPORT_DC48_SWITCH,
            ENTITY_SUPPORT_DC48,
            ENTITY_SUPPORT_DC48_MANUAL,
        ),
    ):
        if cfg.get(source):
            main.roles[f"support{rail}"] = ("binary_sensor", status)
            main.roles[f"manual{rail}"] = ("switch", manual)
    result = [main]
    managed = c.cascade_manager.managed_load_ids()
    for key, sub in ordered_load_subentries(c.entry):
        data = sub.data
        storage = bool(data.get(CONF_LOAD_ENERGY_LIMITED))
        device = Device(
            key,
            "storage" if storage else "load",
            sub.title,
            {
                "recommendation": ("binary_sensor", f"load_{key}"),
                "warning": ("binary_sensor", f"load_power_warning_{key}"),
                "runtime": ("sensor", f"load_runtime_{key}"),
                "planning_power": ("sensor", f"load_planning_power_{key}"),
                "automation": ("switch", f"load_control_{key}"),
                "reset": ("button", f"load_runtime_reset_{key}"),
                "calibrate": ("button", f"load_power_calibrate_{key}"),
            },
            {
                "power": data.get(CONF_LOAD_POWER_ENTITY),
                "input": data.get(CONF_LOAD_CONTROL_SWITCH),
            },
            managed=key in managed,
        )
        if data.get(CONF_LOAD_CONTROL_SWITCH):
            device.roles["takeover"] = ("button", f"load_input_takeover_{key}")
        # A conversion back to a normal load can retain old storage settings.
        if storage:
            device.sources.update(
                soc=data.get(CONF_LOAD_SOC_ENTITY),
                charging=data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY),
                input_power=data.get(CONF_LOAD_INPUT_POWER_ENTITY),
                output_power=data.get(CONF_LOAD_OUTPUT_POWER_ENTITY),
                output=data.get(CONF_LOAD_OUTPUT_SWITCH),
            )
        result.append(device)
    for key, sub in c.entry.subentries.items():
        if sub.subentry_type == SUBENTRY_TYPE_CASCADE:
            result.append(
                Device(
                    key,
                    "cascade",
                    sub.title,
                    {
                        "phase": ("sensor", f"cascade_mode_{key}"),
                        "soc": ("sensor", f"cascade_soc_{key}"),
                        "recommendation": ("binary_sensor", f"cascade_{key}"),
                        "fault": ("binary_sensor", f"cascade_fault_{key}"),
                        "automation": ("switch", f"cascade_automation_{key}"),
                        "reset_fault": ("button", f"cascade_fault_reset_{key}"),
                    },
                    members=tuple(sub.data.get(CONF_CASCADE_MEMBER_IDS, ())),
                    terminal=sub.data.get(CONF_CASCADE_TERMINAL_LOAD_ID),
                )
            )
        elif sub.subentry_type == SUBENTRY_TYPE_APPLIANCE:
            result.append(
                Device(
                    key,
                    "appliance",
                    sub.title,
                    {
                        **{
                            role: ("sensor", f"appliance_{role}_{key}")
                            for role, *_ in APPLIANCE_SENSORS
                        },
                        "window": ("binary_sensor", f"appliance_{key}"),
                    },
                    {
                        role: sub.data.get(source)
                        for role, source in SOURCE_KEYS.items()
                    },
                )
            )
    # The current storage view excludes retired registry rows and applies both
    # the system opt-in and the separate main-battery takeover requirement.
    registry = er.async_get(c.hass)
    for device in result:
        for role, meter in device.sources.items():
            if meter and (registered := registry.async_get(meter)):
                device.registry_ids[role] = registered.id
        if c.grid_charge.enabled and device.id in c.grid_charge.view:
            device.roles["grid_charge"] = ("sensor", f"grid_charge_{device.id}")
    return result


def view(
    c: BatteryManagerCoordinator, bindings: list[Device], user: User
) -> dict[str, Any] | None:
    """Resolve renamed entities at read time. Never expose raw actuator control."""
    registry = er.async_get(c.hass)
    entry_id = c.entry.entry_id
    details = readable_appliances(c, user)
    visible: dict[str, dict[str, Any]] = {}
    can = user.permissions.check_entity
    for device in bindings:
        roles = {}
        controls = []
        for role, (domain, key) in device.roles.items():
            entity_id = registry.async_get_entity_id(
                domain, DOMAIN, f"{entry_id}_{key}"
            )
            if not entity_id or not can(entity_id, POLICY_READ):
                continue
            row = registry.async_get(entity_id)
            if (
                not row
                or row.disabled
                or row.config_entry_id != entry_id
                or row.config_subentry_id
                != (None if device.kind == "main" else device.id)
            ):
                continue
            roles[role] = entity_id
            if domain in ("button", "switch") and can(entity_id, POLICY_CONTROL):
                controls.append(role)
        # Permission for a raw meter alone grants no device/configuration data.
        if not roles:
            continue
        renamed = False
        for role, source in device.sources.items():
            if not source:
                continue
            current = source
            if registry_id := device.registry_ids.get(role):
                # Never attach to a different device reusing an old ID.
                actual = registry.async_get(registry_id)
                if actual is None or actual.disabled:
                    continue
                current = actual.entity_id
            if can(current, POLICY_READ):
                roles[role] = current
                renamed |= current != source
        item: dict[str, Any] = {
            "id": device.id,
            "kind": device.kind,
            "name": device.name,
            "entities": roles,
            "controls": controls,
        }
        if device.managed:
            item["cascade_managed"] = True
        if renamed:
            item["source_renamed"] = True
        if device.kind == "appliance":
            item["details"] = details is None or device.id in details
        visible[device.id] = item
    if not visible:
        return None
    for device in bindings:
        if device.kind == "cascade" and device.id in visible:
            item = visible[device.id]
            item["members"] = [key for key in device.members if key in visible]
            if device.terminal in visible:
                item["terminal"] = device.terminal
            item["path_complete"] = bool(
                device.members
                and len(item["members"]) == len(device.members)
                and "terminal" in item
            )
    main = visible.get("main", {}).get("entities", {})
    return {
        "entry_id": entry_id,
        "title": visible.get("main", {}).get("name"),
        "version": c.integration_version,
        "devices": list(visible.values()),
        "features": {
            "grid_charge": any(
                "grid_charge" in row["entities"] for row in visible.values()
            ),
            "presence": "presence" in main,
            "feedin": "feedin" in main,
            "support24": "support24" in main,
            "support48": "support48" in main,
            "market": "forecast" in main
            and bool(c.raw_config.get(CONF_MARKET_ENABLED, True)),
            "coordinated": "forecast" in main
            and bool(c.raw_config.get(CONF_INVERTER_LIMIT_ENTITY)),
            "realized": "forecast" in main
            and bool(c.raw_config.get(CONF_EXPORT_METER_ENTITY)),
        },
    }
