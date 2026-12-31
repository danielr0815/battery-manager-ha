"""Small, permission-filtered bindings for the panel and compact cards."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import dc24_stability, device_control, grid_settings
from .appliance_api import readable_appliances
from .appliance_runtime import SOURCE_KEYS
from .appliance_sensor import APPLIANCE_SENSORS
from .const import (
    CONF_AC_LOAD_ENTITY,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_DC_LOAD_ENTITY,
    CONF_DCDC_EFFICIENCY,
    CONF_DCDC_SWITCH,
    CONF_EXPORT_METER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_FEEDIN_ENABLED,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_INPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_SOC_ENTITY,
    CONF_PSU24_EFFICIENCY,
    CONF_PSU48_EFFICIENCY,
    CONF_RAIL24_VOLTAGE_ENTITY,
    CONF_SOC_ENTITY,
    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    CONF_SUPPORT_DC24_ENERGY_ENTITY,
    CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC24_POWER_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_ENERGY_ENTITY,
    CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC48_POWER_ENTITY,
    CONF_SUPPORT_DC48_SWITCH,
    DISPLAY_POWER_SOURCES,
    DISPLAY_SENSOR_SOURCES,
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
    LIVE_AC_POWER_KEYS,
    OPERATION_POWER_SOURCES,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_CASCADE,
    SUPPORT_POWER_ENTITY_KEYS,
)
from .market import CONF_MARKET_ENABLED
from .rail_feedback import RAIL_FEEDBACK_KEYS, valid_binding
from .system_config import ordered_load_subentries

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator


_SUPPLY_PATHS = {
    "psu24": (CONF_SUPPORT_DC24_SWITCH, ("psu24", "dc24")),
    "psu48": (CONF_SUPPORT_DC48_SWITCH, ("psu48", "dc48")),
    "dcdc": (CONF_DCDC_SWITCH, ("dcdc_input", "dcdc_output")),
}
_SUPPLY_EFFICIENCY = {
    "psu24": CONF_PSU24_EFFICIENCY,
    "psu48": CONF_PSU48_EFFICIENCY,
    "dcdc": CONF_DCDC_EFFICIENCY,
}
_DISPLAY_BOUNDARIES = (
    *SUPPORT_POWER_ENTITY_KEYS,
    *OPERATION_POWER_SOURCES,
    *LIVE_AC_POWER_KEYS,
    *dc24_stability.POWER_KEYS,
    # ESS_SETPOINT uses the existing SOC-expectation setpoint setting.
    dc24_stability.ESS_SETPOINT,
    dc24_stability.ESS_OVERRIDE,
    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_AC_LOAD_ENTITY,
)
_METER_ROLES = {
    "grid",
    "grid_import",
    "grid_export",
    "ac_grid",
    "ac_input",
    "ac_output",
    "pv",
    "pv_generation",
    "house",
    "power",
    "voltage48",
    *DISPLAY_SENSOR_SOURCES.values(),
    *(role for _, meters in _SUPPLY_PATHS.values() for role in meters),
}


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
    # Keep permission checks separate from serializable measurement roles.
    guards: dict[str, str | None] = field(default_factory=dict)
    control_config: Mapping[str, Any] | None = None
    control_binding: str = field(default_factory=lambda: uuid4().hex)

    def tracked_sources(self) -> dict[str, str | None]:
        return {**self.sources, **self.guards}

    def aliases(self, registry: er.EntityRegistry) -> dict[str, str]:
        """Resolve captured identities even for reserved, non-displayed meters."""
        return {
            source: row.entity_id
            for role, source in self.tracked_sources().items()
            if source
            and (identity := self.registry_ids.get(role))
            and (row := registry.async_get(identity))
            and row.entity_id != source
        }


def _victron_dc_system(row: er.RegistryEntry | None) -> bool:
    """Only this signed system meter identifies the battery-side DC boundary."""
    return bool(
        row
        and row.domain == "sensor"
        and row.platform == "victron"
        and row.unique_id.endswith("system_system_power")
        and (row.device_class or row.original_device_class) == "power"
        and (row.capabilities or {}).get("state_class") == "measurement"
        and row.unit_of_measurement == "W"
    )


def display_conflicts(
    cfg: Mapping[str, Any], aliases: Mapping[str, str] | None = None
) -> set[str]:
    """Keep distinct physical boundaries in forms and previously stored entries."""

    def meter(key: str) -> str | None:
        source = cfg.get(key)
        return aliases.get(source, source) if aliases and source else source

    generation_keys = {"operation_pv_power_entity", dc24_stability.PV_ENTITY}
    reserved = {meter(key) for key in _DISPLAY_BOUNDARIES}
    non_pv = {meter(key) for key in _DISPLAY_BOUNDARIES if key not in generation_keys}
    shunt = meter(CONF_DC_LOAD_ENTITY)
    selected = {role: meter(key) for key, role in DISPLAY_POWER_SOURCES.items()}
    if source := ac_pv_source(cfg):
        selected["ac_pv"] = aliases.get(source, source) if aliases else source
    # A misbound converter must not displace a valid automatic DC-system meter.
    selected["dc_exchange"] = selected["dc_exchange"] or shunt
    conflicts = {
        role
        for role, source in selected.items()
        if source
        and (
            source in (non_pv if role == "ac_pv" else reserved)
            or (role != "dc_exchange" and source == shunt)
            or (source != shunt and list(selected.values()).count(source) > 1)
        )
    }
    if (voltage24 := meter(CONF_RAIL24_VOLTAGE_ENTITY)) and (
        voltage24 in reserved
        or voltage24 in selected.values()
        or voltage24 == shunt
        or voltage24 == meter(CONF_BATTERY_VOLTAGE_ENTITY)
    ):
        conflicts.add("voltage24")
    return conflicts


def ac_pv_source(cfg: Mapping[str, Any]) -> str | None:
    """Prefer a dedicated AC meter, otherwise use the declared ESS topology."""
    if source := cfg.get("display_ac_pv_power_entity"):
        return source
    if cfg.get(dc24_stability.ESS_MODE) is True:
        return cfg.get(dc24_stability.PV_ENTITY)
    return None


def _supply_paths(
    device: Device, roles: dict[str, str], readable: set[str], cfg: Mapping[str, Any]
) -> dict[str, Any]:
    """Expose authorized branches without leaking actuator or witness IDs."""
    supply = []
    feedback = []
    complete = inputs_complete = True
    for path, (_, meters) in _SUPPLY_PATHS.items():
        actor, counter = f"{path}_actor", f"{path}_counter"
        if not (
            device.guards.get(actor)
            or device.guards.get(counter)
            or any(device.sources[key] for key in meters)
        ):
            continue
        # A hidden PSU must never turn into a fictitious household consumer.
        if path != "dcdc" and path not in roles:
            inputs_complete = False
        if actor in readable or counter in readable or any(k in roles for k in meters):
            supply.append(path)
        else:
            complete = False
        if "quality" in roles and actor in readable and f"{path}_feedback" in readable:
            feedback.append(path)
    result: dict[str, Any] = {
        "supply": supply,
        "supply_feedback": feedback,
        "supply_complete": complete,
        "psu_inputs_complete": inputs_complete,
    }
    efficiency = {
        path: value
        for path in supply
        if isinstance(value := cfg.get(_SUPPLY_EFFICIENCY[path]), (float, int))
        and 0.5 <= value < 1
    }
    if efficiency:
        result["supply_efficiency"] = efficiency
    return result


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
            "voltage48": cfg.get(CONF_BATTERY_VOLTAGE_ENTITY),
            **{role: cfg.get(key) for key, role in DISPLAY_SENSOR_SOURCES.items()},
        },
        guards={
            "dc_load": cfg.get(CONF_DC_LOAD_ENTITY),
            "psu24_counter": cfg.get(CONF_SUPPORT_DC24_ENERGY_ENTITY),
            "psu48_counter": cfg.get(CONF_SUPPORT_DC48_ENERGY_ENTITY),
        },
    )
    main.sources["ac_pv"] = ac_pv_source(cfg)
    # Some boundaries (e.g. the live 24 V controller's battery meter)
    # are not panel roles. Their identity still rules out reusing the meter.
    tracked = {
        value
        for role, value in main.tracked_sources().items()
        if role not in DISPLAY_SENSOR_SOURCES.values()
    }
    for key in _DISPLAY_BOUNDARIES:
        if (meter := cfg.get(key)) and meter not in tracked:
            main.guards[key] = meter
    for path, (key, _) in _SUPPLY_PATHS.items():
        actor = cfg.get(key)
        main.guards[f"{path}_actor"] = actor
        binding = cfg.get(RAIL_FEEDBACK_KEYS.get(key, dc24_stability.PSU48_FEEDBACK))
        # A KNX group has no HA entity permission. Its actor is the witness
        # for authorization. Never pass a bus address to check_entity().
        if not binding or (valid_binding(binding) and "@" in binding):
            main.guards[f"{path}_feedback"] = actor
        elif valid_binding(binding):
            main.guards[f"{path}_feedback"] = binding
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
            control_config=dict(data),
        )
        if data.get(CONF_LOAD_CONTROL_SWITCH):
            device.roles["takeover"] = ("button", f"load_input_takeover_{key}")
        # A conversion back to a normal load can retain old storage settings.
        if storage:
            device.sources.update(
                soc=data.get(CONF_LOAD_SOC_ENTITY),
                charging=data.get(CONF_LOAD_CHARGING_FEEDBACK_ENTITY),
                charge_enable=data.get(CONF_LOAD_CHARGE_ENABLE),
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
                    control_config=dict(sub.data),
                )
            )
    # The current storage view excludes retired registry rows and applies both
    # the system opt-in and the separate main-battery takeover requirement.
    registry = er.async_get(c.hass)
    for device in result:
        for role, meter in device.tracked_sources().items():
            if meter and (registered := registry.async_get(meter)):
                device.registry_ids[role] = registered.id
        if c.grid_charge.enabled and device.id in c.grid_charge.view:
            device.roles["grid_charge"] = ("sensor", f"grid_charge_{device.id}")
    return result


_DEVICE_SOURCE_ROLES = {
    "main": ("soc", "power", "voltage48"),
    "storage": ("soc", "charge_enable", "charging", "output", "input", "power"),
    "load": ("input", "power"),
    "appliance": ("detection", "selected_program", "active_program", "power"),
}


def _device_id(
    c: BatteryManagerCoordinator,
    device: Device,
    roles: Mapping[str, str],
    registry: er.EntityRegistry,
    devices: dr.DeviceRegistry,
) -> str | None:
    for role in _DEVICE_SOURCE_ROLES.get(device.kind, ()):
        entity_id = roles.get(role)
        if (
            entity_id
            and (row := registry.async_get(entity_id))
            and row.platform != DOMAIN
            and row.device_id
            and (physical := devices.async_get(row.device_id))
            and not physical.disabled
        ):
            return physical.id
    # The integration registers a stable device for every configured subentry.
    entry_id = c.entry.entry_id
    key = entry_id if device.kind == "main" else f"{entry_id}_{device.id}"
    row_device = devices.async_get_device_by_identifier((DOMAIN, key), entry_id)
    return row_device.id if row_device is not None else None


def view(
    c: BatteryManagerCoordinator, bindings: list[Device], user: User
) -> dict[str, Any] | None:
    """Resolve renamed entities and authorized control roles at read time."""
    registry = er.async_get(c.hass)
    entry_id = c.entry.entry_id
    device_registry = dr.async_get(c.hass)
    details = readable_appliances(c, user)
    visible: dict[str, dict[str, Any]] = {}
    can = user.permissions.check_entity
    for device in bindings:
        roles = {}
        controls = []
        for role, (domain, _) in device.roles.items():
            row = device_control.owned_entity(c, device, role)
            if row is None or not can(row.entity_id, POLICY_READ):
                continue
            roles[role] = row.entity_id
            if domain in ("button", "switch") and can(row.entity_id, POLICY_CONTROL):
                controls.append(role)
        # Permission for a raw meter alone grants no device/configuration data.
        if not roles:
            continue
        renamed = False
        readable: set[str] = set()
        for role, source in device.tracked_sources().items():
            if not source:
                continue
            current = source
            actual = None
            if registry_id := device.registry_ids.get(role):
                # Never attach to a different device reusing an old ID.
                actual = registry.async_get(registry_id)
                if actual is None or actual.disabled:
                    continue
                current = actual.entity_id
            if not can(current, POLICY_READ):
                continue
            if role == "dc_load":
                if device.sources["dc_exchange"] or not _victron_dc_system(actual):
                    continue
                role = "dc_exchange"
            elif role in device.guards:
                # Feedback still refers to the controller's original binding.
                # A renamed actor cannot vouch for a replacement at the old ID.
                if current == source:
                    readable.add(role)
                continue
            # Legacy or API-created entries can bypass the sensor picker.
            # An actuator must never become a meter or a report-time source.
            if (
                device.kind == "main"
                and role in _METER_ROLES
                and not current.startswith("sensor.")
            ):
                continue
            roles[role] = current
            renamed |= current != source
        item: dict[str, Any] = {
            "id": device.id,
            "kind": device.kind,
            "name": device.name,
            "entities": roles,
            "controls": controls,
        }
        if device.kind == "main":
            for role in display_conflicts(c.raw_config, device.aliases(registry)):
                roles.pop(role, None)
            item.update(_supply_paths(device, roles, readable, c.raw_config))
        if registry_device_id := _device_id(
            c, device, roles, registry, device_registry
        ):
            item["device_id"] = registry_device_id
        if device.control_config is not None:
            item["control_binding"] = device.control_binding
            capabilities = device_control.capabilities(c, device, user)
            item["capabilities"] = capabilities
            if (
                "output" in capabilities
                and (output := roles.get("output"))
                and (state := c.hass.states.get(output))
            ):
                capabilities["output"]["reported_at"] = state.last_reported.isoformat()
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


def power_reports(
    c: BatteryManagerCoordinator, inventory: dict[str, Any]
) -> dict[str, Any]:
    """Provide report times only for the caller's current main meter roles."""
    main: dict[str, str] = next(
        (row["entities"] for row in inventory["devices"] if row["kind"] == "main"),
        {},
    )
    return {
        "entry_id": inventory["entry_id"],
        "power_reports": {
            role: {
                "entity_id": entity_id,
                "last_updated": state.last_updated.isoformat(),
                # Identical samples advance this property without invalidating
                # the cached state dictionary used by ordinary subscriptions.
                "last_reported": state.last_reported.isoformat(),
            }
            for role, entity_id in main.items()
            if role in _METER_ROLES and (state := c.hass.states.get(entity_id))
        },
    }
