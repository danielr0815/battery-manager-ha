"""Config flow for the Battery Manager integration (v2, with subentries)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import uuid4

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import selector

from . import grid_settings, panel
from .actor_ownership import (
    LOAD_ACTOR_KEYS,
    SUPPLY_ACTOR_KEYS,
    actor_claims,
    actor_conflicts,
)
from .const import (
    ACTOR_CONFIRM_TIMEOUT_S,
    ACTOR_MODES,
    CONF_AC_BALANCE_IN,
    CONF_AC_BALANCE_OUT,
    CONF_AC_LOAD_ENTITY,
    CONF_APPLIANCE_DETECTION_ENTITY,
    CONF_APPLIANCE_ENERGY_ENTITY,
    CONF_APPLIANCE_NAME,
    CONF_APPLIANCE_OFF_THRESHOLD_W,
    CONF_APPLIANCE_OFFLINE_WHEN_OFF,
    CONF_APPLIANCE_OPPORTUNISTIC,
    CONF_APPLIANCE_POWER_ENTITY,
    CONF_APPLIANCE_POWER_THRESHOLD_W,
    CONF_APPLIANCE_PROGRAM_ENTITY,
    CONF_APPLIANCE_REMAINING_TIME_ENTITY,
    CONF_APPLIANCE_RUN_DURATION_H,
    CONF_APPLIANCE_RUN_ENERGY_WH,
    CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY,
    CONF_APPLIANCE_SUPPLY_SWITCH,
    CONF_APPLIANCE_SUSPEND_ON_MISSING,
    CONF_APPLIANCE_TOTAL_TIME_ENTITY,
    CONF_BATTERY_CELLS_SERIES,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_BUFFER_MAX_PERCENT,
    CONF_BUFFER_MIN_PERCENT,
    CONF_CASCADE_ACTOR_TIMEOUT_S,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_DC24_MEASURE_EFFICIENCY,
    CONF_DC24_SHARE_PERCENT,
    CONF_DC_BALANCE_IN,
    CONF_DC_BALANCE_OUT,
    CONF_DC_LOAD_ENTITY,
    CONF_DCDC_EFFICIENCY,
    CONF_DCDC_MAX_CURRENT_A,
    CONF_DCDC_OUTPUT_VOLTAGE_V,
    CONF_DCDC_SWITCH,
    CONF_EXPORT_METER_ENTITY,
    CONF_FEEDIN_BATTERY_POWER_ENTITY,
    CONF_FEEDIN_DEADLINE_HOUR,
    CONF_FEEDIN_ENABLED,
    CONF_FEEDIN_MAX_W,
    CONF_FEEDIN_MIN_SOC,
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_GATE_SOC_PERCENT,
    CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC,
    CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC,
    CONF_HOUSE_SOC_STALE_EDGE_PERCENT,
    CONF_HOUSE_SOC_STALE_MID_PERCENT,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LEARNING_MAX_AGE_DAYS,
    CONF_LEARNING_WINDOW_DAYS,
    CONF_LOAD_AVAILABILITY_ENTITY,
    CONF_LOAD_BATTERY_TOLERANCE,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_DISCHARGE_FLOOR_SOC,
    CONF_LOAD_ENERGY_ENTITY,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_ETA_CHARGE,
    CONF_LOAD_ETA_DISCHARGE,
    CONF_LOAD_GATE_ACTOR_MODE,
    CONF_LOAD_HANDOVER_MIN_POWER_W,
    CONF_LOAD_HANDOVER_TIMEOUT_S,
    CONF_LOAD_IDLE_DURATION_MIN,
    CONF_LOAD_IDLE_POWER_W,
    CONF_LOAD_IN_HOUSE,
    CONF_LOAD_INPUT_ACTOR_MODE,
    CONF_LOAD_INPUT_OFF_POLICY,
    CONF_LOAD_INPUT_POWER_ENTITY,
    CONF_LOAD_MAX_CHARGE_POWER_W,
    CONF_LOAD_MAX_OUTPUT_POWER_W,
    CONF_LOAD_MAX_PASSTHROUGH_POWER_W,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_NAME,
    CONF_LOAD_OUTPUT_ACTOR_MODE,
    CONF_LOAD_OUTPUT_OVERHEAD_W,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_POWER_WARNING_DWELL_MIN,
    CONF_LOAD_POWER_WARNING_PCT,
    CONF_LOAD_PRIORITY,
    CONF_LOAD_RECOVERY_SOC,
    CONF_LOAD_REQUIRE_POWER_FEEDBACK,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_TANK_FULL_RUNTIME_MIN,
    CONF_LOAD_TARGET_SOC,
    CONF_LOAD_WAKE_TIMEOUT_S,
    CONF_NATIVE48_BASE_W,
    CONF_PREDRAIN_PV_CONFIDENCE,
    CONF_PROFILE_HALF_LIFE_DAYS,
    CONF_PSU24_EFFICIENCY,
    CONF_PSU24_MAX_CURRENT_A,
    CONF_PSU24_OUTPUT_VOLTAGE_V,
    CONF_PSU48_CTRL_LOG_ONLY,
    CONF_PSU48_EFFICIENCY,
    CONF_PSU48_MAX_CURRENT_A,
    CONF_PSU48_OFF_VOLTAGE_V,
    CONF_PSU48_ON_VOLTAGE_V,
    CONF_PSU48_OUTPUT_VOLTAGE_V,
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_MODE,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_PV_WINDOW_END_HOUR,
    CONF_RAIL24_VOLTAGE_ENTITY,
    CONF_RESERVE_GRID_ENTITY,
    CONF_RESERVE_MODE,
    CONF_RESERVE_TRANSFER_VERIFIED,
    CONF_RESERVE_UPPER_FACTOR,
    CONF_SOC_ENTITY,
    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY,
    CONF_STRONG_PV_CUTOFF_W,
    CONF_SUPPORT_DC24_ACTIVATE_SOC,
    CONF_SUPPORT_DC24_RECOVERY_SOC,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_ACTIVATE_SOC,
    CONF_SUPPORT_DC48_POWER_W,
    CONF_SUPPORT_DC48_RECOVERY_SOC,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_SWITCH_DELAY_S,
    CONF_UPPER_PV_RESERVE,
    CONF_WARNING_NOTIFY_ON_RESOLVE,
    CONF_WARNING_NOTIFY_TARGETS,
    CONF_WORKDAY_ENTITY,
    DEFAULT_APPLIANCE_CONFIG,
    DEFAULT_CONFIG,
    DEFAULT_LOAD_CONFIG,
    DISPLAY_SENSOR_SOURCES,
    DOMAIN,
    INPUT_OFF_POLICIES,
    INPUT_OFF_POLICY_AUTO,
    INPUT_OFF_POLICY_KEEP,
    LIVE_AC_POWER_KEYS,
    OPERATION_POWER_SOURCES,
    PV_FORECAST_MODES,
    RESERVE_MODES,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
    SUPPORT_POWER_ENTITY_KEYS,
)
from .consumption_projection import conflicting_meters
from .coordinator import ordered_load_subentries
from .dc24_stability import ESS_MODE, ESS_OVERRIDE, PSU48_FEEDBACK, RAIL_UPPER_W
from .dc24_stability import POWER_KEYS as DC24_STABILITY_POWER_KEYS
from .market import CONF_MARKET_ENABLED, CONF_MARKET_ENTITY
from .presence_model import HANDOVER_REQUEST, valid_handover_request
from .rail_feedback import RAIL_FEEDBACK_KEYS, eligible_feedback, valid_binding
from .schema_compat import vol
from .source_health import soc_unit_valid
from .support_meter import compatible_meter

# Collapsible section groups for the options flow (visual grouping only;
# their fields are nested under the section key in the submitted data and
# flattened again by _flatten_sections).
# battery/pv/power are the base plant dimensions the setup wizard collects
# into entry.data; stored via options they override entry.data in the
# coordinator's raw_config merge ({**DEFAULT_CONFIG, **entry.data,
# **entry.options}), so the plant can be re-dimensioned WITHOUT deleting the
# entry (which would lose subentries and learned state).
SECTION_BATTERY = "battery"
SECTION_PV = "pv"
SECTION_POWER = "power"
SECTION_TUNING = "planner_tuning"
SECTION_PROFILE = "consumption_profile"
SECTION_LEARNING = "consumption_learning"
SECTION_PRESENCE = "presence"
SECTION_SUPPORT = "support_paths"
SECTION_FEEDIN = "early_feed_in"
SECTION_SURPLUS_ACCOUNTING = "surplus_accounting"
SECTION_DEVICES = "dc_devices"
SECTION_NOTIFY = "notifications"
_OPTION_SECTIONS = (
    grid_settings.SECTION,
    SECTION_BATTERY,
    SECTION_PV,
    SECTION_POWER,
    SECTION_TUNING,
    SECTION_PROFILE,
    SECTION_LEARNING,
    SECTION_PRESENCE,
    SECTION_SUPPORT,
    SECTION_FEEDIN,
    SECTION_SURPLUS_ACCOUNTING,
    SECTION_DEVICES,
    SECTION_NOTIFY,
)


def _flatten_sections(user_input: dict[str, Any]) -> dict[str, Any]:
    """Merge collapsible section groups back into a flat dict.

    HA nests each section's fields under the section key in the submitted
    data; the rest of the integration reads a flat config, so undo it.
    """
    flat: dict[str, Any] = {}
    for key, value in user_input.items():
        if key in _OPTION_SECTIONS and isinstance(value, dict):
            flat.update(value)
        else:
            flat[key] = value
    return flat


def _number(minimum: float, maximum: float, step: float = 1.0, unit: str | None = None):
    config = selector.NumberSelectorConfig(
        min=minimum,
        max=maximum,
        step=step,
        mode=selector.NumberSelectorMode.BOX,
    )
    if unit is not None:
        # unit_of_measurement=None fails the selector's config validation
        # (vol.Invalid surfaces as a bare "400: Bad Request" on flow load).
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(config)


def _entity(domain: str | list[str] | None = None, multiple: bool = False):
    config = selector.EntitySelectorConfig(multiple=multiple)
    if domain:
        config["domain"] = domain
    return selector.EntitySelector(config)


def _energy_sensor():
    """Selector for a monotone kWh energy counter (F-REALIZED-SURPLUS):
    the export meter and the per-load energy counters."""
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain="sensor", device_class="energy")
    )


def _support_sensor(key: str):
    if key == CONF_RAIL24_VOLTAGE_ENTITY:
        units = ["V", "mV"]
    else:
        units = ["Wh", "kWh"] if key.endswith("_energy_entity") else ["W", "kW"]
    return selector.EntitySelector(
        selector.EntitySelectorConfig(
            filter={"domain": "sensor", "unit_of_measurement": units}
        )
    )


def _display_meter_valid(hass: HomeAssistant, entity: str, *, voltage: bool) -> bool:
    """The picker filters the UI only. Reject counters even if currently offline."""
    if not entity.startswith("sensor."):
        return False
    units = ("V", "mV") if voltage else ("W", "kW")
    kind = "voltage" if voltage else "power"
    state = hass.states.get(entity)
    if state is not None:
        attrs = state.attributes
        return (
            attrs.get("unit_of_measurement") in units
            and all(
                attrs.get(key) in (None, kind) for key in ("unit_class", "device_class")
            )
            and attrs.get(
                "statistics_unit_of_measurement", attrs.get("unit_of_measurement")
            )
            in units
            and attrs.get("state_class") in (None, "measurement")
        )
    row = er.async_get(hass).async_get(entity)
    return row is None or (
        row.unit_of_measurement in (None, *units)
        and (row.device_class or row.original_device_class) in (None, kind)
        and (row.capabilities or {}).get("state_class") in (None, "measurement")
    )


def _support_meter_errors(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, str]:
    errors: dict[str, str] = {}
    for key in SUPPORT_POWER_ENTITY_KEYS:
        if not (entity := data.get(key)):
            continue
        # A temporarily absent sensor is checked again when it reports.
        state = hass.states.get(entity)
        if state is not None and not compatible_meter(
            state.attributes, energy=key.endswith("_energy_entity")
        ):
            errors[key] = "invalid_support_meter"
    conflicts = panel.display_conflicts(hass, data)
    for key, role in DISPLAY_SENSOR_SOURCES.items():
        if not (entity := data.get(key)):
            continue
        voltage = key == CONF_RAIL24_VOLTAGE_ENTITY
        if not _display_meter_valid(hass, entity, voltage=voltage):
            errors[key] = (
                "invalid_display_voltage" if voltage else "invalid_display_meter"
            )
        elif role in conflicts:
            errors[key] = "display_meter_conflict"
    return errors


def _validate_support_meters(hass: HomeAssistant, data: dict[str, Any]) -> str | None:
    return next(iter(_support_meter_errors(hass, data).values()), None)


def _notify_services(hass) -> list[str]:
    """Registered `notify` service names, minus the ones that are not push
    targets: `send_message` needs an entity_id (would raise) and the
    persistent_notification dispatcher is not a phone."""
    services = hass.services.async_services_for_domain("notify")
    return sorted(
        name
        for name in services
        if name not in ("send_message", "persistent_notification")
    )


def _notify_targets(options: list[str]):
    """Multi-select of notify service names. custom_value keeps a stored
    target that isn't registered right now (e.g. a phone offline at setup)."""
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=options,
            multiple=True,
            custom_value=True,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _d(config: dict[str, Any], key: str) -> Any:
    if key == CONF_RESERVE_MODE and key not in config:
        return "active" if config.get(CONF_INVERTER_LIMIT_ENTITY) else "off"
    return config.get(key, DEFAULT_CONFIG.get(key))


_SUPPORT_SWITCH_KEYS = (
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_DCDC_SWITCH,
)

# Learned-consumption measurement sources (docs/CONSUMPTION_FORECAST.md §4.1)
_OPERATION_POWER_KEYS = tuple(OPERATION_POWER_SOURCES)
_LEARNING_SINGLE_KEYS = (CONF_AC_LOAD_ENTITY, CONF_DC_LOAD_ENTITY)
_LEARNING_MULTI_KEYS = (
    CONF_AC_BALANCE_IN,
    CONF_AC_BALANCE_OUT,
    CONF_DC_BALANCE_IN,
    CONF_DC_BALANCE_OUT,
)
_PRESENCE_SENSOR_KEYS = (
    "presence_high",
    "presence_normal",
    "presence_low",
    "presence_support",
)
_PRESENCE_DELAYS = {
    "presence_empty_minutes": (15, "min"),
    "presence_vacation_hours": (12, "h"),
    "presence_visit_minutes": (30, "min"),
}
_PRESENCE_KEYS = (
    "presence_mode",
    "presence_door",
    *_PRESENCE_SENSOR_KEYS,
    *_PRESENCE_DELAYS,
)
_HANDOVER_ACTION = "presence_handover_action"


def _presence_schema_fields(
    current: dict[str, Any], *, manual_vacation: bool, handover_waiting: bool
) -> dict[Any, Any]:
    fields = {
        vol.Required(
            "presence_mode", default=current.get("presence_mode", "off")
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=["off", "observe", "auto"],
                translation_key="presence_mode",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(
            "presence_door",
            description={"suggested_value": current.get("presence_door")},
        ): _entity("binary_sensor"),
    }
    if manual_vacation or _HANDOVER_ACTION in current:
        actions = ["keep", "cancel"] if handover_waiting else ["keep", "arm"]
        fields[
            vol.Optional(
                _HANDOVER_ACTION, default=current.get(_HANDOVER_ACTION, "keep")
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=actions,
                translation_key=_HANDOVER_ACTION,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
    for key in _PRESENCE_SENSOR_KEYS:
        fields[
            vol.Optional(key, description={"suggested_value": current.get(key) or []})
        ] = _entity("binary_sensor", multiple=True)
    for key, (default, unit) in _PRESENCE_DELAYS.items():
        fields[vol.Required(key, default=current.get(key, default))] = (
            selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    step=1,
                    unit_of_measurement=unit,
                    mode=selector.NumberSelectorMode.BOX,
                )
            )
        )
    return fields


def _presence_errors(data: dict[str, Any]) -> dict[str, str]:
    """Mark both ends of a conflict so users can move a sensor in one edit."""
    errors: dict[str, str] = {}
    for key in _PRESENCE_DELAYS:
        value = data[key]
        if value <= 0 or not float(value).is_integer():
            errors[key] = "presence_invalid_delay"
    door = data.get("presence_door")
    if data["presence_mode"] != "off":
        if not door:
            errors["presence_door"] = "presence_sources_required"
        if not (data.get("presence_high") or data.get("presence_normal")):
            errors["presence_high"] = errors["presence_normal"] = (
                "presence_sources_required"
            )
    sources = {door: "presence_door"} if door else {}
    for key in _PRESENCE_SENSOR_KEYS:
        for entity in data[key]:
            if entity in sources:
                errors[sources[entity]] = errors[key] = "presence_sources_not_distinct"
            sources[entity] = key
    return errors


# The eight static profile values stay the fallback profile (D-C6) and are
# editable in the options flow as well.
_PROFILE_KEYS = (
    "ac_base_load_w",
    "ac_variable_load_w",
    "ac_variable_start_hour",
    "ac_variable_end_hour",
    "dc_base_load_w",
    "dc_variable_load_w",
    "dc_variable_start_hour",
    "dc_variable_end_hour",
)


def _validate_learning_sources(data: dict[str, Any]) -> str | None:
    """A counter balance needs at least one inflow entity (D-C1)."""
    if conflicting_meters(data):
        return "support_meter_conflict"
    for in_key, out_key in (
        (CONF_AC_BALANCE_IN, CONF_AC_BALANCE_OUT),
        (CONF_DC_BALANCE_IN, CONF_DC_BALANCE_OUT),
    ):
        if data.get(out_key) and not data.get(in_key):
            return "balance_out_without_in"
    return None


def _validate_buffer_clamps(data: dict[str, Any]) -> str | None:
    """min >= max would silently pin the dynamic buffer to the max (D-C8)."""
    low = data.get(CONF_BUFFER_MIN_PERCENT)
    high = data.get(CONF_BUFFER_MAX_PERCENT)
    if low is not None and high is not None and float(low) >= float(high):
        return "buffer_min_above_max"
    return None


def _validate_soc_bounds(data: dict[str, Any]) -> str | None:
    """min >= max would leave the planner zero usable SOC window (the setup
    wizard's battery step rejects the same inversion)."""
    low = data.get("battery_min_soc_percent")
    high = data.get("battery_max_soc_percent")
    if low is not None and high is not None and float(low) >= float(high):
        return "min_soc_above_max"
    # Inverted stale bands would silently turn the whole SOC range into the
    # tight mid band (or all of it into the loose edge band).
    edge_low = data.get(CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC)
    edge_high = data.get(CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC)
    if (
        edge_low is not None
        and edge_high is not None
        and float(edge_low) >= float(edge_high)
    ):
        return "stale_edge_low_not_below_high"
    return None


def _validate_pv_windows(data: dict[str, Any]) -> str | None:
    """The two PV windows must be strictly ordered
    (morning_start < morning_end < afternoon_end); a mis-ordered/degenerate
    window would otherwise silently discard a fixed fraction of every day's
    forecast (the core also renormalizes defensively)."""
    ms = data.get("pv_morning_start_hour")
    me = data.get("pv_morning_end_hour")
    ae = data.get("pv_afternoon_end_hour")
    if (
        ms is not None
        and me is not None
        and ae is not None
        and not (int(ms) < int(me) < int(ae))
    ):
        return "pv_windows_out_of_order"
    return None


def _validate_controller_voltages(data: dict[str, Any]) -> str | None:
    """The R2 controller needs off_voltage strictly above on_voltage, else
    the hysteresis band collapses and it would chatter (docs/DC_TOPOLOGY §6)."""
    on = data.get(CONF_PSU48_ON_VOLTAGE_V)
    off = data.get(CONF_PSU48_OFF_VOLTAGE_V)
    if on is not None and off is not None and float(off) <= float(on):
        return "controller_off_below_on"
    return None


def _validate_support_hysteresis(data: dict[str, Any]) -> str | None:
    """The four absolute escalation SOC thresholds must form a sane hysteresis
    ladder (D-A9): each stage needs activate < recovery for a real dead band,
    and the deeper 48 V last-resort stage must sit at or below the 24 V stage
    (both its activate and its recovery), so it engages no later and releases
    no later than the 24 V support.
    """
    a24 = data.get(CONF_SUPPORT_DC24_ACTIVATE_SOC)
    r24 = data.get(CONF_SUPPORT_DC24_RECOVERY_SOC)
    a48 = data.get(CONF_SUPPORT_DC48_ACTIVATE_SOC)
    r48 = data.get(CONF_SUPPORT_DC48_RECOVERY_SOC)
    if a24 is None or r24 is None or a48 is None or r48 is None:
        return None
    a24, r24, a48, r48 = float(a24), float(r24), float(a48), float(r48)
    if a24 >= r24:
        return "support_dc24_recovery_not_above_activate"
    if a48 >= r48:
        return "support_dc48_recovery_not_above_activate"
    if a48 > a24:
        return "support_dc48_activate_above_dc24"
    if r48 > r24:
        return "support_dc48_recovery_above_dc24"
    return None


def _battery_dimension_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """Battery base dimensions, editable after setup (options flow only).

    Capacity + SOC bounds with the same selector bounds as the wizard's
    battery step. The charge/discharge efficiencies deliberately stay
    wizard-only: they are a hardware property of the battery itself, not a
    site dimension that is retuned in operation.
    """
    return {
        vol.Required(
            "battery_capacity_wh", default=_d(current, "battery_capacity_wh")
        ): _number(100, 1_000_000, 100, "Wh"),
        vol.Required(
            "battery_min_soc_percent", default=_d(current, "battery_min_soc_percent")
        ): _number(0, 100, 1, "%"),
        vol.Required(
            "battery_max_soc_percent", default=_d(current, "battery_max_soc_percent")
        ): _number(0, 100, 1, "%"),
        # House-SOC stale watchdog (const.py HOUSE_SOC_STALE_*): unexplained
        # expected SOC drift before the reading is treated as stale — mid band
        # vs. the plateau-prone edge bands.
        vol.Required(
            CONF_HOUSE_SOC_STALE_MID_PERCENT,
            default=_d(current, CONF_HOUSE_SOC_STALE_MID_PERCENT),
        ): _number(0.5, 50.0, 0.5, "%"),
        vol.Required(
            CONF_HOUSE_SOC_STALE_EDGE_PERCENT,
            default=_d(current, CONF_HOUSE_SOC_STALE_EDGE_PERCENT),
        ): _number(0.5, 50.0, 0.5, "%"),
        # ... and the SOC bounds of those edge bands (the BMS/Victron
        # calibration plateaus live there; _validate_soc_bounds keeps low <
        # high).
        vol.Required(
            CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC,
            default=_d(current, CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC),
        ): _number(0.0, 100.0, 1.0, "%"),
        vol.Required(
            CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC,
            default=_d(current, CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC),
        ): _number(0.0, 100.0, 1.0, "%"),
    }


def _pv_schema_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """PV base dimensions (shared: pv step + options flow)."""
    return {
        vol.Required("pv_max_power_w", default=_d(current, "pv_max_power_w")): _number(
            0, 100_000, 50, "W"
        ),
        vol.Required(
            "pv_morning_start_hour", default=_d(current, "pv_morning_start_hour")
        ): _number(0, 23),
        vol.Required(
            "pv_morning_end_hour", default=_d(current, "pv_morning_end_hour")
        ): _number(0, 23),
        vol.Required(
            "pv_afternoon_end_hour", default=_d(current, "pv_afternoon_end_hour")
        ): _number(0, 23),
        vol.Required(
            "pv_morning_ratio", default=_d(current, "pv_morning_ratio")
        ): _number(0.0, 1.0, 0.05),
    }


def _power_schema_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """Charger/inverter base dimensions (shared: power step + options flow)."""
    return {
        vol.Required(
            "charger_max_power_w", default=_d(current, "charger_max_power_w")
        ): _number(0, 50_000, 50, "W"),
        vol.Required(
            "charger_efficiency", default=_d(current, "charger_efficiency")
        ): _number(0.1, 1.0, 0.01),
        vol.Required(
            "charger_standby_power_w", default=_d(current, "charger_standby_power_w")
        ): _number(0, 500, 1, "W"),
        vol.Required(
            "inverter_max_power_w", default=_d(current, "inverter_max_power_w")
        ): _number(0, 50_000, 50, "W"),
        vol.Required(
            "inverter_efficiency", default=_d(current, "inverter_efficiency")
        ): _number(0.1, 1.0, 0.01),
        vol.Required(
            "inverter_standby_power_w",
            default=_d(current, "inverter_standby_power_w"),
        ): _number(0, 500, 1, "W"),
        vol.Required(
            "inverter_min_soc_percent", default=_d(current, "inverter_min_soc_percent")
        ): _number(0, 100, 1, "%"),
    }


def _device_param_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """F-N3 two-bus device parameters (docs/DC_TOPOLOGY.md, phase 2).

    Shared by the base control step and the options flow. Neutral defaults
    (share 100 %, efficiency 1.0, 0 A = uncapped) leave planning unchanged
    until the operator enters real nameplate values.
    """
    schema: dict[Any, Any] = {
        vol.Optional(
            CONF_BATTERY_VOLTAGE_ENTITY,
            description={"suggested_value": current.get(CONF_BATTERY_VOLTAGE_ENTITY)},
        ): _entity("sensor"),
        vol.Required(
            CONF_NATIVE48_BASE_W, default=_d(current, CONF_NATIVE48_BASE_W)
        ): _number(0, 10_000, 1, "W"),
        vol.Required(
            CONF_DC24_SHARE_PERCENT, default=_d(current, CONF_DC24_SHARE_PERCENT)
        ): _number(0, 100, 5, "%"),
    }
    for volt_key, eta_key, amp_key, amp_max in (
        (
            CONF_DCDC_OUTPUT_VOLTAGE_V,
            CONF_DCDC_EFFICIENCY,
            CONF_DCDC_MAX_CURRENT_A,
            100,
        ),
        (
            CONF_PSU24_OUTPUT_VOLTAGE_V,
            CONF_PSU24_EFFICIENCY,
            CONF_PSU24_MAX_CURRENT_A,
            100,
        ),
        (
            CONF_PSU48_OUTPUT_VOLTAGE_V,
            CONF_PSU48_EFFICIENCY,
            CONF_PSU48_MAX_CURRENT_A,
            20,
        ),
    ):
        schema[vol.Required(volt_key, default=_d(current, volt_key))] = _number(
            0, 60, 0.01, "V"
        )
        schema[vol.Required(eta_key, default=_d(current, eta_key))] = _number(
            0.5, 1.0, 0.01
        )
        schema[vol.Required(amp_key, default=_d(current, amp_key))] = _number(
            0, amp_max, 0.05, "A"
        )
    schema[
        vol.Required(
            CONF_BATTERY_CELLS_SERIES, default=_d(current, CONF_BATTERY_CELLS_SERIES)
        )
    ] = _number(4, 20, 1)
    schema[
        vol.Required(CONF_GATE_SOC_PERCENT, default=_d(current, CONF_GATE_SOC_PERCENT))
    ] = _number(0, 100, 1, "%")
    # R2 voltage controller for the manual 48 V mode (docs/DC_TOPOLOGY.md §6).
    schema[
        vol.Required(
            CONF_PSU48_ON_VOLTAGE_V, default=_d(current, CONF_PSU48_ON_VOLTAGE_V)
        )
    ] = _number(40, 60, 0.01, "V")
    schema[
        vol.Required(
            CONF_PSU48_OFF_VOLTAGE_V, default=_d(current, CONF_PSU48_OFF_VOLTAGE_V)
        )
    ] = _number(40, 60, 0.01, "V")
    schema[
        vol.Required(
            CONF_PSU48_CTRL_LOG_ONLY, default=_d(current, CONF_PSU48_CTRL_LOG_ONLY)
        )
    ] = selector.BooleanSelector()
    return schema


def _predrain_schema_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """F-PREDRAIN two-buffer pre-drain tuning (docs/F-PREDRAIN.md §3).

    Shared by the base control step and the options flow, appended to the
    planner-tuning section. The recommended live values live in DEFAULT_CONFIG
    (resolved via _d), so the form default and the coordinator absent-key
    fallback resolve to the SAME value — a no-change reconfigure keeps the
    pre-drain behaviour unchanged (v0.7.15 review trap). pv_window_end_hour has
    no default: cleared/empty = derive the window end from the forecast shape.
    """
    return {
        **{
            vol.Optional(
                key, description={"suggested_value": current.get(key)}
            ): _entity("sensor")
            for key in DC24_STABILITY_POWER_KEYS
        },
        vol.Optional(
            RAIL_UPPER_W, description={"suggested_value": current.get(RAIL_UPPER_W)}
        ): _number(1, 20000, 1, "W"),
        vol.Optional(
            ESS_MODE, default=current.get(ESS_MODE, False)
        ): selector.BooleanSelector(),
        vol.Optional(
            CONF_DC24_MEASURE_EFFICIENCY,
            default=current.get(CONF_DC24_MEASURE_EFFICIENCY, False),
        ): selector.BooleanSelector(),
        vol.Optional(
            ESS_OVERRIDE, description={"suggested_value": current.get(ESS_OVERRIDE)}
        ): _entity(["sensor", "number"]),
        vol.Optional(
            PSU48_FEEDBACK, description={"suggested_value": current.get(PSU48_FEEDBACK)}
        ): selector.TextSelector(),
        vol.Required(
            CONF_MARKET_ENABLED, default=current.get(CONF_MARKET_ENABLED, True)
        ): selector.BooleanSelector(),
        vol.Optional(
            CONF_MARKET_ENTITY,
            description={"suggested_value": current.get(CONF_MARKET_ENTITY)},
        ): _entity("sensor"),
        vol.Required(
            CONF_RESERVE_MODE, default=_d(current, CONF_RESERVE_MODE)
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=RESERVE_MODES,
                translation_key="reserve_mode",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(
            CONF_RESERVE_GRID_ENTITY,
            description={"suggested_value": current.get(CONF_RESERVE_GRID_ENTITY)},
        ): _entity(["binary_sensor", "sensor"]),
        vol.Required(
            CONF_RESERVE_TRANSFER_VERIFIED,
            default=_d(current, CONF_RESERVE_TRANSFER_VERIFIED),
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_RESERVE_UPPER_FACTOR, default=_d(current, CONF_RESERVE_UPPER_FACTOR)
        ): _number(1.0, 1.5, 0.05),
        vol.Required(
            CONF_PV_FORECAST_MODE, default=_d(current, CONF_PV_FORECAST_MODE)
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=PV_FORECAST_MODES,
                translation_key="pv_forecast_mode",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
        # import_trade_ratio was retired by F-STRICT-SURPLUS R1 (2026-07-19):
        # loads may never buy grid import, so there is nothing left to tune.
        vol.Required(
            CONF_PREDRAIN_PV_CONFIDENCE,
            default=_d(current, CONF_PREDRAIN_PV_CONFIDENCE),
        ): _number(0.2, 1.0, 0.05),
        vol.Required(
            CONF_UPPER_PV_RESERVE, default=_d(current, CONF_UPPER_PV_RESERVE)
        ): _number(1.0, 1.5, 0.05),
        vol.Required(
            CONF_STRONG_PV_CUTOFF_W, default=_d(current, CONF_STRONG_PV_CUTOFF_W)
        ): _number(50, 1000, 10, "W"),
        # suggested_value (not default) keeps the optional override clearable.
        vol.Optional(
            CONF_PV_WINDOW_END_HOUR,
            description={"suggested_value": current.get(CONF_PV_WINDOW_END_HOUR)},
        ): _number(10, 20, 1, "h"),
    }


def _feedin_schema_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """F-FEEDIN early grid feed-in (docs/F-FEEDIN.md), options flow only.

    The toggle plus the two wiring entities (AC setpoint input_number, battery
    power sensor) and the three planner parameters. The recommended live
    defaults live in DEFAULT_CONFIG (resolved via _d), so the form default and
    the coordinator absent-key fallback resolve to the SAME value. The entity
    fields use suggested_value (not default) so they stay clearable.
    """
    return {
        vol.Required(
            CONF_FEEDIN_ENABLED, default=_d(current, CONF_FEEDIN_ENABLED)
        ): selector.BooleanSelector(),
        vol.Optional(
            CONF_FEEDIN_SETPOINT_ENTITY,
            description={"suggested_value": current.get(CONF_FEEDIN_SETPOINT_ENTITY)},
        ): _entity("input_number"),
        vol.Optional(
            CONF_FEEDIN_BATTERY_POWER_ENTITY,
            description={
                "suggested_value": current.get(CONF_FEEDIN_BATTERY_POWER_ENTITY)
            },
        ): _entity("sensor"),
        vol.Required(
            CONF_FEEDIN_MAX_W, default=_d(current, CONF_FEEDIN_MAX_W)
        ): _number(0, 2000, 50, "W"),
        vol.Required(
            CONF_FEEDIN_MIN_SOC, default=_d(current, CONF_FEEDIN_MIN_SOC)
        ): _number(0, 100, 1, "%"),
        vol.Required(
            CONF_FEEDIN_DEADLINE_HOUR, default=_d(current, CONF_FEEDIN_DEADLINE_HOUR)
        ): _number(0, 12, 1, "h"),
    }


def _surplus_accounting_schema_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """F-REALIZED-SURPLUS surplus accounting (docs/F-REALIZED-SURPLUS.md),
    options flow only.

    Just the export meter: the measured day counters (lost/prevented surplus
    realized, corrected true export) exist only while it is configured. The
    per-load energy counters live on the surplus-load subentries. The entity
    field uses suggested_value (not default) so it stays clearable.
    """
    return {
        vol.Optional(
            CONF_EXPORT_METER_ENTITY,
            description={"suggested_value": current.get(CONF_EXPORT_METER_ENTITY)},
        ): _energy_sensor(),
    }


def _validate_feedin(data: dict[str, Any]) -> str | None:
    """F-FEEDIN section consistency: enabled requires both wiring entities,
    a usable power cap and a SOC floor ABOVE the battery minimum — else the
    planner would book feed-in the executor can never deliver (or feed-in
    would fight the battery's deep-discharge floor)."""
    if not data.get(CONF_FEEDIN_ENABLED):
        return None
    if not data.get(CONF_FEEDIN_SETPOINT_ENTITY) or not data.get(
        CONF_FEEDIN_BATTERY_POWER_ENTITY
    ):
        return "feedin_entities_required"
    max_w = data.get(CONF_FEEDIN_MAX_W)
    if max_w is not None and not 0.0 < float(max_w) <= 2000.0:
        return "feedin_max_w_out_of_range"
    min_soc = data.get(CONF_FEEDIN_MIN_SOC)
    soc_min = data.get("battery_min_soc_percent")
    if min_soc is not None and soc_min is not None and float(min_soc) <= float(soc_min):
        return "feedin_min_soc_not_above_battery_min"
    return None


def _profile_schema_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """Static fallback-profile fields (shared: consumers step + options)."""
    hours = {
        "ac_variable_start_hour",
        "ac_variable_end_hour",
        "dc_variable_start_hour",
        "dc_variable_end_hour",
    }
    return {
        vol.Required(key, default=_d(current, key)): (
            _number(0, 23) if key in hours else _number(0, 10_000, 5, "W")
        )
        for key in _PROFILE_KEYS
    }


def _learning_schema_fields(current: dict[str, Any]) -> dict[Any, Any]:
    """Measurement-source fields (shared: consumers step + options)."""
    schema: dict[Any, Any] = {}
    for key in (
        *_LEARNING_SINGLE_KEYS,
        *_OPERATION_POWER_KEYS,
        *LIVE_AC_POWER_KEYS,
        CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    ):
        # suggested_value (not default) keeps the field clearable in the UI.
        schema[vol.Optional(key, description={"suggested_value": current.get(key)})] = (
            _entity("sensor")
        )
    key = CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY
    schema[vol.Optional(key, description={"suggested_value": current.get(key)})] = (
        _entity(["sensor", "number"])
    )
    for key in _LEARNING_MULTI_KEYS:
        schema[
            vol.Optional(key, description={"suggested_value": current.get(key) or []})
        ] = _entity("sensor", multiple=True)
    schema[
        vol.Optional(
            CONF_WORKDAY_ENTITY,
            description={"suggested_value": current.get(CONF_WORKDAY_ENTITY)},
        )
    ] = _entity("binary_sensor")
    return schema


def _validate_load_control(data: dict[str, Any]) -> str | None:
    """Reject charging-path combinations that cannot work (LOAD_CONTROL.md §7)."""
    if data.get(CONF_LOAD_INPUT_OFF_POLICY) == INPUT_OFF_POLICY_KEEP and not data.get(
        CONF_LOAD_CHARGE_ENABLE
    ):
        return "keep_on_requires_enable"
    if (
        data.get(CONF_LOAD_INPUT_OFF_POLICY, INPUT_OFF_POLICY_AUTO)
        == INPUT_OFF_POLICY_AUTO
        and data.get(CONF_LOAD_OUTPUT_SWITCH)
        and not data.get(CONF_LOAD_CHARGE_ENABLE)
    ):
        return "auto_output_requires_enable"
    control = data.get(CONF_LOAD_CONTROL_SWITCH)
    if control and control == data.get(CONF_LOAD_CHARGE_ENABLE):
        return "control_entities_not_distinct"
    return None


def _rail_feedback_fields(current: dict[str, Any]) -> dict[Any, Any]:
    return {
        vol.Optional(
            key, description={"suggested_value": current.get(key)}
        ): selector.TextSelector()
        for key in RAIL_FEEDBACK_KEYS.values()
    }


def _feedback_errors(
    data: dict[str, Any], hass: HomeAssistant | None
) -> dict[str, str]:
    values = [data[key] for key in RAIL_FEEDBACK_KEYS.values() if data.get(key)]
    return {
        key: "invalid_rail_feedback"
        for actor, key in RAIL_FEEDBACK_KEYS.items()
        if (value := data.get(key))
        and (
            not valid_binding(value)
            or values.count(value) > 1
            or (
                hass is not None and not eligible_feedback(hass, data.get(actor), value)
            )
        )
    }


def _source_errors(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, str]:
    """Report each affected channel, even if a different section failed first."""
    errors = _feedback_errors(data, hass)
    errors.update(_support_meter_errors(hass, data))
    conflicts = conflicting_meters(data)
    for key in (*SUPPORT_POWER_ENTITY_KEYS, *_LEARNING_SINGLE_KEYS):
        if data.get(key) in conflicts:
            errors.setdefault(key, "support_meter_conflict")
    for key in _LEARNING_MULTI_KEYS:
        if conflicts.intersection(data.get(key) or []):
            errors[key] = "support_meter_conflict"
    for incoming, outgoing in (
        (CONF_AC_BALANCE_IN, CONF_AC_BALANCE_OUT),
        (CONF_DC_BALANCE_IN, CONF_DC_BALANCE_OUT),
    ):
        if data.get(outgoing) and not data.get(incoming):
            errors.setdefault(incoming, "balance_out_without_in")
            errors.setdefault(outgoing, "balance_out_without_in")
    return errors


def _validate_support_entities(
    data: dict[str, Any], hass: HomeAssistant | None = None
) -> str | None:
    """The three support switches must point to distinct entities.

    A shared entity would make the make-before-break sequence switch the
    rail's only supply off (review finding, docs/ALGORITHM.md D-A9).
    """
    if conflicting_meters(data):
        return "support_meter_conflict"
    if _feedback_errors(data, hass):
        return "invalid_rail_feedback"
    chosen = [data.get(key) for key in SUPPLY_ACTOR_KEYS if data.get(key)]
    if len(chosen) != len(set(chosen)):
        return "support_entities_not_distinct"
    if data.get(CONF_RESERVE_MODE, "off") != "off" and not data.get(
        CONF_INVERTER_LIMIT_ENTITY
    ):
        return "reserve_requires_coordinated_support"
    if data.get(CONF_INVERTER_LIMIT_ENTITY):
        if data.get(CONF_SUPPORT_DC24_SWITCH) and not data.get(CONF_DCDC_SWITCH):
            return "coordinated_requires_dc24_transfer"
        if (
            data.get(CONF_SUPPORT_DC48_SWITCH)
            and float(_d(data, CONF_PSU48_MAX_CURRENT_A)) <= 0
        ):
            return "coordinated_requires_psu48_current"
        if not (
            float(_d(data, "battery_min_soc_percent"))
            < float(_d(data, CONF_SUPPORT_DC48_ACTIVATE_SOC))
            <= float(_d(data, CONF_SUPPORT_DC24_ACTIVATE_SOC))
            < float(_d(data, "inverter_min_soc_percent"))
        ):
            return "coordinated_invalid_reserve_order"
    return None


_INVALID_FIELDS = {
    "min_soc_above_max": ("battery_min_soc_percent", "battery_max_soc_percent"),
    "stale_edge_low_not_below_high": (
        CONF_HOUSE_SOC_STALE_EDGE_LOW_SOC,
        CONF_HOUSE_SOC_STALE_EDGE_HIGH_SOC,
    ),
    "pv_windows_out_of_order": (
        "pv_morning_start_hour",
        "pv_morning_end_hour",
        "pv_afternoon_end_hour",
    ),
    "buffer_min_above_max": (CONF_BUFFER_MIN_PERCENT, CONF_BUFFER_MAX_PERCENT),
    "controller_off_below_on": (CONF_PSU48_ON_VOLTAGE_V, CONF_PSU48_OFF_VOLTAGE_V),
    "support_dc24_recovery_not_above_activate": (
        CONF_SUPPORT_DC24_ACTIVATE_SOC,
        CONF_SUPPORT_DC24_RECOVERY_SOC,
    ),
    "support_dc48_recovery_not_above_activate": (
        CONF_SUPPORT_DC48_ACTIVATE_SOC,
        CONF_SUPPORT_DC48_RECOVERY_SOC,
    ),
    "support_dc48_activate_above_dc24": (
        CONF_SUPPORT_DC48_ACTIVATE_SOC,
        CONF_SUPPORT_DC24_ACTIVATE_SOC,
    ),
    "support_dc48_recovery_above_dc24": (
        CONF_SUPPORT_DC48_RECOVERY_SOC,
        CONF_SUPPORT_DC24_RECOVERY_SOC,
    ),
    "feedin_max_w_out_of_range": (CONF_FEEDIN_MAX_W,),
    "feedin_entities_required": (
        CONF_FEEDIN_SETPOINT_ENTITY,
        CONF_FEEDIN_BATTERY_POWER_ENTITY,
    ),
    "feedin_min_soc_not_above_battery_min": (
        CONF_FEEDIN_MIN_SOC,
        "battery_min_soc_percent",
    ),
    "invalid_export_unit": (CONF_FEEDIN_SETPOINT_ENTITY,),
    "reserve_requires_coordinated_support": (
        CONF_INVERTER_LIMIT_ENTITY,
        CONF_RESERVE_MODE,
    ),
    "coordinated_requires_dc24_transfer": (CONF_DCDC_SWITCH,),
    "coordinated_requires_psu48_current": (CONF_PSU48_MAX_CURRENT_A,),
    "coordinated_invalid_reserve_order": (
        CONF_SUPPORT_DC24_ACTIVATE_SOC,
        CONF_SUPPORT_DC48_ACTIVATE_SOC,
        "battery_min_soc_percent",
        "inverter_min_soc_percent",
    ),
}


def _field_errors(*problems: str | None) -> dict[str, str]:
    """Preserve the first summary while collecting errors across sections."""
    errors: dict[str, str] = {}
    for problem in problems:
        if problem:
            errors.setdefault("base", problem)
            for key in _INVALID_FIELDS.get(problem, ()):
                errors.setdefault(key, problem)
    return errors


class BatteryManagerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Multi-step base configuration."""

    VERSION = 2
    # 2.5: the physical 48 V voltage-gate proxy defaults to 40 % SOC instead of
    # the old behaviour-neutral 100 % value.
    MINOR_VERSION = 5

    def __init__(self) -> None:
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return BatteryManagerOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {
            SUBENTRY_TYPE_LOAD: SurplusLoadSubentryFlow,
            SUBENTRY_TYPE_APPLIANCE: ApplianceSubentryFlow,
            SUBENTRY_TYPE_CASCADE: CascadeSubentryFlow,
        }

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Input entities."""
        # One site = one battery system: a second entry would run a second
        # planner against the same hardware, and both coordinators would
        # fight over the same switches.
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        errors = self._base_errors(user_input)
        if user_input is not None and not errors:
            self._data.update(user_input)
            return await self.async_step_battery()

        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(key): _entity("sensor")
                        for key in (
                            CONF_SOC_ENTITY,
                            CONF_PV_FORECAST_TODAY,
                            CONF_PV_FORECAST_TOMORROW,
                            CONF_PV_FORECAST_DAY_AFTER,
                        )
                    }
                ),
                user_input,
            ),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Repoint the four base entities (SOC + the three PV forecast sources)
        without re-adding the entry (F-RECONFIGURE-PV). Only these keys change;
        every other data key (battery, control, support, DC) and all load
        subentries — which live in `entry.subentries`, not `entry.data` — are
        preserved, so a PV-source cutover keeps the loads' priorities, learned
        power and runtime counters. Fields are pre-filled with the current pick
        via `suggested_value` (not `default`, so the field stays clearable)."""
        entry = self._get_reconfigure_entry()
        errors = self._base_errors(user_input)
        if user_input is not None and not errors:
            return self.async_update_reload_and_abort(
                entry, data={**entry.data, **user_input}
            )
        current = user_input or entry.data
        return self.async_show_form(
            step_id="reconfigure",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(
                        key,
                        description={"suggested_value": current.get(key)},
                    ): _entity("sensor")
                    for key in (
                        CONF_SOC_ENTITY,
                        CONF_PV_FORECAST_TODAY,
                        CONF_PV_FORECAST_TOMORROW,
                        CONF_PV_FORECAST_DAY_AFTER,
                    )
                }
            ),
        )

    def _base_errors(self, data: dict[str, Any] | None) -> dict[str, str]:
        if data and not soc_unit_valid(self.hass.states.get(data[CONF_SOC_ENTITY])):
            return {CONF_SOC_ENTITY: "invalid_soc_unit"}
        return {}

    async def async_step_battery(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            error = _validate_soc_bounds(user_input)
            if error is not None:
                return self.async_show_form(
                    step_id="battery",
                    data_schema=self._battery_schema(user_input),
                    errors=_field_errors(error),
                )
            self._data.update(user_input)
            return await self.async_step_pv()
        return self.async_show_form(
            step_id="battery", data_schema=self._battery_schema()
        )

    def _battery_schema(self, submitted: dict[str, Any] | None = None) -> vol.Schema:
        d = {**self._data, **(submitted or {})}
        return vol.Schema(
            {
                vol.Required(
                    "battery_capacity_wh", default=_d(d, "battery_capacity_wh")
                ): _number(100, 1_000_000, 100, "Wh"),
                vol.Required(
                    "battery_min_soc_percent", default=_d(d, "battery_min_soc_percent")
                ): _number(0, 100, 1, "%"),
                vol.Required(
                    "battery_max_soc_percent", default=_d(d, "battery_max_soc_percent")
                ): _number(0, 100, 1, "%"),
                vol.Required(
                    "battery_charge_efficiency",
                    default=_d(d, "battery_charge_efficiency"),
                ): _number(0.1, 1.0, 0.01),
                vol.Required(
                    "battery_discharge_efficiency",
                    default=_d(d, "battery_discharge_efficiency"),
                ): _number(0.1, 1.0, 0.01),
            }
        )

    async def async_step_pv(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            error = _validate_pv_windows(user_input)
            if error is not None:
                return self.async_show_form(
                    step_id="pv",
                    data_schema=self._pv_schema(user_input),
                    errors=_field_errors(error),
                )
            self._data.update(user_input)
            return await self.async_step_consumers()
        return self.async_show_form(step_id="pv", data_schema=self._pv_schema())

    def _pv_schema(self, submitted: dict[str, Any] | None = None) -> vol.Schema:
        return vol.Schema(_pv_schema_fields({**self._data, **(submitted or {})}))

    async def async_step_consumers(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _flatten_sections(user_input)
            error = _validate_learning_sources(data)
            if error is None:
                self._data.update(data)
                return await self.async_step_power()
            errors = {"base": error, **_source_errors(self.hass, data)}
        # On a validation error, re-render with the just-entered values.
        d = {**self._data, **(_flatten_sections(user_input) if user_input else {})}
        return self.async_show_form(
            step_id="consumers",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(SECTION_PROFILE): section(
                        vol.Schema(_profile_schema_fields(d)), {"collapsed": False}
                    ),
                    vol.Required(SECTION_LEARNING): section(
                        vol.Schema(_learning_schema_fields(d)),
                        {"collapsed": not errors},
                    ),
                }
            ),
        )

    async def async_step_power(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._data.update(user_input)
            return await self.async_step_control()
        return self.async_show_form(
            step_id="power",
            data_schema=vol.Schema(_power_schema_fields(self._data)),
        )

    async def async_step_control(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = _flatten_sections(user_input)
            error = (
                _validate_support_entities({**self._data, **data}, self.hass)
                or _validate_support_meters(self.hass, {**self._data, **data})
                or _validate_controller_voltages(data)
                or _validate_support_hysteresis(data)
            )
            if error is None:
                self._data.update(data)
                return self.async_create_entry(title="Battery Manager", data=self._data)
            errors = _field_errors(error)
            issues = _source_errors(self.hass, {**self._data, **data})
            errors.update(
                {
                    key: value
                    for key, value in issues.items()
                    if key not in _LEARNING_SINGLE_KEYS + _LEARNING_MULTI_KEYS
                }
            )
        d = {**self._data, **(_flatten_sections(user_input) if user_input else {})}
        tuning = {
            vol.Required(
                "soc_buffer_percent", default=_d(d, "soc_buffer_percent")
            ): _number(0, 30, 1, "%"),
            vol.Required(
                "hysteresis_percent", default=_d(d, "hysteresis_percent")
            ): _number(0, 10, 0.5, "%"),
            vol.Required(
                "threshold_inertia_percent",
                default=_d(d, "threshold_inertia_percent"),
            ): _number(0, 10, 0.5, "%"),
            vol.Required(
                "min_switch_interval_s", default=_d(d, "min_switch_interval_s")
            ): _number(0, 3600, 10, "s"),
        }
        tuning.update(_predrain_schema_fields(d))  # F-PREDRAIN pre-drain (WP3)
        support = {
            vol.Optional(CONF_INVERTER_LIMIT_ENTITY): _entity("number"),
            vol.Optional(CONF_INVERTER_BLOCK_SWITCH): _entity("switch"),
            vol.Optional(CONF_SUPPORT_DC48_SWITCH): _entity("switch"),
            vol.Required(
                CONF_SUPPORT_DC48_POWER_W, default=_d(d, CONF_SUPPORT_DC48_POWER_W)
            ): _number(0, 1000, 5, "W"),
            vol.Optional(CONF_SUPPORT_DC24_SWITCH): _entity("switch"),
            vol.Optional(CONF_DCDC_SWITCH): _entity("switch"),
            vol.Required(
                CONF_SUPPORT_SWITCH_DELAY_S, default=_d(d, CONF_SUPPORT_SWITCH_DELAY_S)
            ): _number(1, 30, 1, "s"),
            vol.Required(
                CONF_SUPPORT_DC24_ACTIVATE_SOC,
                default=_d(d, CONF_SUPPORT_DC24_ACTIVATE_SOC),
            ): _number(0, 100, 0.5, "%"),
            vol.Required(
                CONF_SUPPORT_DC24_RECOVERY_SOC,
                default=_d(d, CONF_SUPPORT_DC24_RECOVERY_SOC),
            ): _number(0, 100, 0.5, "%"),
            vol.Required(
                CONF_SUPPORT_DC48_ACTIVATE_SOC,
                default=_d(d, CONF_SUPPORT_DC48_ACTIVATE_SOC),
            ): _number(0, 100, 0.5, "%"),
            vol.Required(
                CONF_SUPPORT_DC48_RECOVERY_SOC,
                default=_d(d, CONF_SUPPORT_DC48_RECOVERY_SOC),
            ): _number(0, 100, 0.5, "%"),
        }
        support.update(_rail_feedback_fields(d))
        support.update(
            {
                vol.Optional(
                    key, description={"suggested_value": d.get(key)}
                ): _support_sensor(key)
                for key in (*SUPPORT_POWER_ENTITY_KEYS, *DISPLAY_SENSOR_SOURCES)
            }
        )
        return self.async_show_form(
            step_id="control",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(SECTION_TUNING): section(
                        vol.Schema(tuning), {"collapsed": False}
                    ),
                    vol.Required(SECTION_SUPPORT): section(
                        vol.Schema(support), {"collapsed": not errors}
                    ),
                    vol.Required(SECTION_DEVICES): section(
                        vol.Schema(_device_param_fields(d)), {"collapsed": True}
                    ),
                }
            ),
        )


class BatteryManagerOptionsFlow(OptionsFlow):
    """Adjust the base plant dimensions, planner tuning and support paths
    after setup — without losing subentries or learned state (options win
    over entry.data in the coordinator's raw_config merge)."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        coordinator = getattr(self.config_entry, "runtime_data", None)
        presence = coordinator.presence if coordinator else None
        manual_vacation = presence is not None and presence.manual_vacation
        handover_waiting = presence is not None and presence.handover_waiting
        if user_input is not None:
            data = _flatten_sections(user_input)
            current = {**self.config_entry.data, **self.config_entry.options}
            data.pop(HANDOVER_REQUEST, None)
            if grid_settings.BASELINE in current:
                data.setdefault(grid_settings.BASELINE, current[grid_settings.BASELINE])
            if grid_settings.SECTION in user_input:
                for key in grid_settings.OPTIONAL:
                    data.setdefault(key, None)
            else:
                for key in (
                    *grid_settings.OPTIONAL,
                    grid_settings.ENABLE,
                    grid_settings.TAKEOVER,
                ):
                    if key in current:
                        data[key] = current[key]
            has_presence_input = SECTION_PRESENCE in user_input
            if has_presence_input:
                data.setdefault("presence_door", None)
                for key in _PRESENCE_SENSOR_KEYS:
                    data.setdefault(key, [])
            else:
                # Clients submitting an older form did not edit these options.
                data.update(
                    (key, self.config_entry.options[key])
                    for key in _PRESENCE_KEYS
                    if key in self.config_entry.options
                )
            for actor_key, feedback_key in RAIL_FEEDBACK_KEYS.items():
                if data.get(actor_key) != current.get(actor_key) and data.get(
                    feedback_key
                ) == current.get(feedback_key):
                    data.pop(feedback_key, None)
            errors = _field_errors(
                _validate_soc_bounds(data),
                _validate_pv_windows(data),
                _validate_support_entities(data, self.hass),
                _validate_support_meters(self.hass, data),
                _validate_learning_sources(data),
                _validate_buffer_clamps(data),
                _validate_controller_voltages(data),
                _validate_support_hysteresis(data),
                _validate_feedin(data),
            )
            errors.update(_source_errors(self.hass, data))
            if has_presence_input and (issues := _presence_errors(data)):
                errors.setdefault("base", next(iter(issues.values())))
                errors.update(issues)
            handover_action = data.get(_HANDOVER_ACTION)
            mode = data.get("presence_mode", current.get("presence_mode"))
            door = data.get("presence_door", current.get("presence_door"))
            if handover_action == "arm" and not (
                has_presence_input and manual_vacation and mode == "auto" and door
            ):
                errors.setdefault("base", "presence_handover_requires_manual_auto")
                errors[_HANDOVER_ACTION] = "presence_handover_requires_manual_auto"
            if helper := data.get(CONF_FEEDIN_SETPOINT_ENTITY):
                state = self.hass.states.get(helper)
                if state and state.attributes.get("unit_of_measurement") not in (
                    None,
                    "",
                    "W",
                    "kW",
                ):
                    errors.setdefault("base", "invalid_export_unit")
                    errors[CONF_FEEDIN_SETPOINT_ENTITY] = "invalid_export_unit"
            if issue := grid_settings.error(data):
                errors.setdefault("base", issue)
            elif not grid_settings.baseline_supported(
                data, self.hass.states.get(helper) if helper else None
            ):
                errors.setdefault("base", "grid_charge_baseline")
                errors[grid_settings.BASELINE] = "grid_charge_baseline"
            proposed = {**self.config_entry.data, **self.config_entry.options, **data}
            for key in (
                *SUPPLY_ACTOR_KEYS,
                CONF_FEEDIN_SETPOINT_ENTITY,
                grid_settings.SWITCH,
            ):
                proposed[key] = data.get(key)
            conflicts = actor_conflicts(
                actor_claims(proposed, self.config_entry.subentries)
            )
            for key in (
                *SUPPLY_ACTOR_KEYS,
                CONF_FEEDIN_SETPOINT_ENTITY,
                grid_settings.SWITCH,
            ):
                if proposed.get(key) in conflicts:
                    errors.setdefault("base", "actor_in_use")
                    errors.setdefault(key, "actor_in_use")
            # Cleared selector fields are absent from the input. Store an
            # explicit None/[] so the options override the value still
            # present in entry.data (raw_config merges data + options).
            for key in (
                *_SUPPORT_SWITCH_KEYS,
                *RAIL_FEEDBACK_KEYS.values(),
                *SUPPORT_POWER_ENTITY_KEYS,
                *DISPLAY_SENSOR_SOURCES,
                CONF_BATTERY_VOLTAGE_ENTITY,
                # F-FEEDIN: cleared = feature unwired (the executor writes
                # the setpoint 0 once before going idle).
                CONF_FEEDIN_SETPOINT_ENTITY,
                CONF_FEEDIN_BATTERY_POWER_ENTITY,
                # F-REALIZED-SURPLUS: cleared = forecast-only again (the
                # realized sensors are dropped from the registry).
                CONF_EXPORT_METER_ENTITY,
                CONF_RESERVE_GRID_ENTITY,
                *DC24_STABILITY_POWER_KEYS,
                RAIL_UPPER_W,
                ESS_OVERRIDE,
                PSU48_FEEDBACK,
                CONF_MARKET_ENTITY,
                # Cleared = unset the site override so the window end derives
                # from the forecast again (F-PREDRAIN F4).
                CONF_PV_WINDOW_END_HOUR,
                *_LEARNING_SINGLE_KEYS,
                *_OPERATION_POWER_KEYS,
                *LIVE_AC_POWER_KEYS,
                CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
                CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY,
                CONF_WORKDAY_ENTITY,
            ):
                data.setdefault(key, None)
            data.setdefault(ESS_MODE, False)
            data.setdefault(CONF_DC24_MEASURE_EFFICIENCY, False)
            for key in (*_LEARNING_MULTI_KEYS, CONF_WARNING_NOTIFY_TARGETS):
                data.setdefault(key, [])
            if not errors:
                if has_presence_input:
                    for key in _PRESENCE_DELAYS:
                        data[key] = int(data[key])
                data.pop(_HANDOVER_ACTION, None)
                previous = current.get(HANDOVER_REQUEST)
                if handover_action == "arm":
                    data[HANDOVER_REQUEST] = {"id": uuid4().hex, "door": door}
                elif (
                    handover_action != "cancel"
                    and mode == "auto"
                    and valid_handover_request(previous)
                    and previous["door"] == door
                ):
                    data[HANDOVER_REQUEST] = previous
                return self.async_create_entry(title="", data=data)
        # On a validation error, re-render with the just-entered values.
        current = {
            **self.config_entry.data,
            **self.config_entry.options,
            **(data if user_input is not None else {}),
        }

        tuning = {
            vol.Required(
                "soc_buffer_percent", default=_d(current, "soc_buffer_percent")
            ): _number(0, 30, 1, "%"),
            vol.Required(
                "hysteresis_percent", default=_d(current, "hysteresis_percent")
            ): _number(0, 10, 0.5, "%"),
            vol.Required(
                "threshold_inertia_percent",
                default=_d(current, "threshold_inertia_percent"),
            ): _number(0, 10, 0.5, "%"),
            vol.Required(
                "min_switch_interval_s", default=_d(current, "min_switch_interval_s")
            ): _number(0, 3600, 10, "s"),
        }
        tuning.update(_predrain_schema_fields(current))  # F-PREDRAIN pre-drain (WP3)

        support: dict[Any, Any] = {
            vol.Required(
                CONF_SUPPORT_DC48_POWER_W,
                default=_d(current, CONF_SUPPORT_DC48_POWER_W),
            ): _number(0, 1000, 5, "W"),
            vol.Required(
                CONF_SUPPORT_SWITCH_DELAY_S,
                default=_d(current, CONF_SUPPORT_SWITCH_DELAY_S),
            ): _number(1, 30, 1, "s"),
            vol.Required(
                CONF_SUPPORT_DC24_ACTIVATE_SOC,
                default=_d(current, CONF_SUPPORT_DC24_ACTIVATE_SOC),
            ): _number(0, 100, 0.5, "%"),
            vol.Required(
                CONF_SUPPORT_DC24_RECOVERY_SOC,
                default=_d(current, CONF_SUPPORT_DC24_RECOVERY_SOC),
            ): _number(0, 100, 0.5, "%"),
            vol.Required(
                CONF_SUPPORT_DC48_ACTIVATE_SOC,
                default=_d(current, CONF_SUPPORT_DC48_ACTIVATE_SOC),
            ): _number(0, 100, 0.5, "%"),
            vol.Required(
                CONF_SUPPORT_DC48_RECOVERY_SOC,
                default=_d(current, CONF_SUPPORT_DC48_RECOVERY_SOC),
            ): _number(0, 100, 0.5, "%"),
        }
        support.update(_rail_feedback_fields(current))
        for key in _SUPPORT_SWITCH_KEYS:
            # suggested_value (not default) keeps the field clearable in the UI.
            support[
                vol.Optional(key, description={"suggested_value": current.get(key)})
            ] = _entity("number" if key == CONF_INVERTER_LIMIT_ENTITY else "switch")
        for key in (*SUPPORT_POWER_ENTITY_KEYS, *DISPLAY_SENSOR_SOURCES):
            support[
                vol.Optional(key, description={"suggested_value": current.get(key)})
            ] = _support_sensor(key)

        learning = dict(_learning_schema_fields(current))
        learning[
            vol.Required(
                CONF_LEARNING_WINDOW_DAYS,
                default=_d(current, CONF_LEARNING_WINDOW_DAYS),
            )
        ] = _number(14, 120, 1, "d")
        learning[
            vol.Required(
                CONF_LEARNING_MAX_AGE_DAYS,
                default=_d(current, CONF_LEARNING_MAX_AGE_DAYS),
            )
        ] = _number(3, 60, 1, "d")
        learning[
            vol.Required(
                CONF_PROFILE_HALF_LIFE_DAYS,
                default=_d(current, CONF_PROFILE_HALF_LIFE_DAYS),
            )
        ] = _number(7, 120, 1, "d")
        learning[
            vol.Required(
                CONF_BUFFER_MIN_PERCENT, default=_d(current, CONF_BUFFER_MIN_PERCENT)
            )
        ] = _number(0, 10, 0.5, "%")
        learning[
            vol.Required(
                CONF_BUFFER_MAX_PERCENT, default=_d(current, CONF_BUFFER_MAX_PERCENT)
            )
        ] = _number(5, 30, 0.5, "%")

        # Push notifications for load power warnings (operator wish 2026-07-12):
        # a single global list of notify targets + a resolve-ping toggle.
        notify = {
            vol.Optional(
                CONF_WARNING_NOTIFY_TARGETS,
                description={
                    "suggested_value": current.get(CONF_WARNING_NOTIFY_TARGETS)
                },
            ): _notify_targets(_notify_services(self.hass)),
            vol.Required(
                CONF_WARNING_NOTIFY_ON_RESOLVE,
                default=_d(current, CONF_WARNING_NOTIFY_ON_RESOLVE),
            ): selector.BooleanSelector(),
        }

        # Grouped into collapsible sections for readability (F-N UX request).
        # The three base-dimension sections come first: they re-dimension the
        # plant in place (previously only possible via delete + re-add).
        schema = {
            vol.Required(SECTION_BATTERY): section(
                vol.Schema(_battery_dimension_fields(current)), {"collapsed": True}
            ),
            vol.Required(SECTION_PV): section(
                vol.Schema(_pv_schema_fields(current)), {"collapsed": True}
            ),
            vol.Required(SECTION_POWER): section(
                vol.Schema(_power_schema_fields(current)), {"collapsed": True}
            ),
            vol.Required(SECTION_TUNING): section(
                vol.Schema(tuning), {"collapsed": False}
            ),
            vol.Required(SECTION_PROFILE): section(
                vol.Schema(_profile_schema_fields(current)), {"collapsed": True}
            ),
            vol.Required(SECTION_LEARNING): section(
                vol.Schema(learning), {"collapsed": True}
            ),
            vol.Optional(SECTION_PRESENCE): section(
                vol.Schema(
                    _presence_schema_fields(
                        current,
                        manual_vacation=manual_vacation,
                        handover_waiting=handover_waiting,
                    )
                ),
                {"collapsed": True},
            ),
            vol.Required(SECTION_SUPPORT): section(
                vol.Schema(support), {"collapsed": True}
            ),
            vol.Optional(grid_settings.SECTION): section(
                vol.Schema(grid_settings.fields(current)), {"collapsed": True}
            ),
            vol.Required(SECTION_FEEDIN): section(
                vol.Schema(_feedin_schema_fields(current)), {"collapsed": True}
            ),
            vol.Required(SECTION_SURPLUS_ACCOUNTING): section(
                vol.Schema(_surplus_accounting_schema_fields(current)),
                {"collapsed": True},
            ),
            vol.Required(SECTION_DEVICES): section(
                vol.Schema(_device_param_fields(current)), {"collapsed": True}
            ),
            vol.Required(SECTION_NOTIFY): section(
                vol.Schema(notify), {"collapsed": True}
            ),
        }
        for group in schema.values():
            if any(str(key) in errors for key in group.schema.schema):
                group.options["collapsed"] = False
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(schema), errors=errors
        )


class SurplusLoadSubentryFlow(ConfigSubentryFlow):
    """Add or reconfigure a surplus load (Fossibot, dehumidifier, ...).

    Two steps: the storage fields — capacity, target SOC, SOC sensor and
    the whole charging-path block (input switch, charge enable, input-off
    policy, docs/LOAD_CONTROL.md §2/§3) — only appear when the load is
    energy-limited. For continuous consumers like a dehumidifier they are
    meaningless (operator wish, 2026-07-05).
    """

    _basic: dict[str, Any]
    _existing: dict[str, Any]
    _is_reconfigure: bool

    # Storage-step keys, preserved across the dialog when the step is
    # skipped so toggling "energy limited" off and on keeps the values.
    _STORAGE_KEYS = (
        CONF_LOAD_CAPACITY_WH,
        CONF_LOAD_TARGET_SOC,
        CONF_LOAD_DISCHARGE_FLOOR_SOC,
        CONF_LOAD_RECOVERY_SOC,
        CONF_LOAD_WAKE_TIMEOUT_S,
        CONF_LOAD_HANDOVER_MIN_POWER_W,
        CONF_LOAD_HANDOVER_TIMEOUT_S,
        CONF_LOAD_INPUT_ACTOR_MODE,
        CONF_LOAD_GATE_ACTOR_MODE,
        CONF_LOAD_OUTPUT_ACTOR_MODE,
        CONF_LOAD_ETA_CHARGE,
        CONF_LOAD_ETA_DISCHARGE,
        CONF_LOAD_OUTPUT_OVERHEAD_W,
    )
    _STORAGE_ENTITY_KEYS = (
        CONF_LOAD_SOC_ENTITY,
        CONF_LOAD_CHARGE_ENABLE,
        CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
        CONF_LOAD_INPUT_POWER_ENTITY,
        CONF_LOAD_OUTPUT_SWITCH,
        CONF_LOAD_OUTPUT_POWER_ENTITY,
        CONF_LOAD_MAX_CHARGE_POWER_W,
        CONF_LOAD_MAX_OUTPUT_POWER_W,
        CONF_LOAD_MAX_PASSTHROUGH_POWER_W,
        CONF_LOAD_IDLE_POWER_W,
        CONF_LOAD_IDLE_DURATION_MIN,
    )

    def _basic_schema(self, data: dict[str, Any]) -> vol.Schema:
        def dv(key):
            return data.get(key, DEFAULT_LOAD_CONFIG.get(key))

        # F-LOAD-PRIORITY R2: the selector range is honest — 1..N over all load
        # subentries, counting the one this flow is about to create. Default:
        # the CURRENT effective position (reconfigure, injected by
        # async_step_reconfigure) or N (create — new loads append, exactly the
        # pre-v0.8.2 semantics).
        n_loads = sum(
            1
            for sub in self._get_entry().subentries.values()
            if sub.subentry_type == SUBENTRY_TYPE_LOAD
        ) + (0 if self._is_reconfigure else 1)
        schema: dict[Any, Any] = {
            vol.Required(CONF_LOAD_NAME, default=data.get(CONF_LOAD_NAME, "")): str,
            vol.Required(
                CONF_LOAD_PRIORITY,
                default=int(data.get(CONF_LOAD_PRIORITY, n_loads)),
            ): _number(1, max(n_loads, 1), 1),
            vol.Required(CONF_LOAD_POWER_W, default=dv(CONF_LOAD_POWER_W)): _number(
                1, 10_000, 10, "W"
            ),
            vol.Required(
                CONF_LOAD_BATTERY_TOLERANCE, default=dv(CONF_LOAD_BATTERY_TOLERANCE)
            ): _number(0, 50, 1, "%"),
            vol.Required(
                CONF_LOAD_MIN_RUNTIME_MIN, default=dv(CONF_LOAD_MIN_RUNTIME_MIN)
            ): _number(0, 240, 5, "min"),
            vol.Required(
                # Back-compat: a pre-0.7.15 load lacks the key — mirror the
                # coordinator fallback (min_off == min_runtime) so a no-change
                # reconfigure never silently shortens the OFF dwell.
                CONF_LOAD_MIN_OFF_MIN,
                default=data.get(
                    CONF_LOAD_MIN_OFF_MIN,
                    data.get(
                        CONF_LOAD_MIN_RUNTIME_MIN,
                        DEFAULT_LOAD_CONFIG[CONF_LOAD_MIN_OFF_MIN],
                    ),
                ),
            ): _number(0, 240, 5, "min"),
            vol.Required(
                CONF_LOAD_ENERGY_LIMITED, default=dv(CONF_LOAD_ENERGY_LIMITED)
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_LOAD_IN_HOUSE, default=dv(CONF_LOAD_IN_HOUSE)
            ): selector.BooleanSelector(),
            vol.Required(
                CONF_LOAD_POWER_WARNING_PCT, default=dv(CONF_LOAD_POWER_WARNING_PCT)
            ): _number(0, 200, 5, "%"),
            vol.Required(
                CONF_LOAD_POWER_WARNING_DWELL_MIN,
                default=dv(CONF_LOAD_POWER_WARNING_DWELL_MIN),
            ): _number(0, 240, 5, "min"),
            # V6 (F-TANK): opt-in consumable-tank runtime. 0 = off (default);
            # only meaningful for a load with power feedback. A generous upper
            # bound (a large dehumidifier tank can be many hours of runtime).
            vol.Required(
                CONF_LOAD_TANK_FULL_RUNTIME_MIN,
                default=dv(CONF_LOAD_TANK_FULL_RUNTIME_MIN),
            ): _number(0, 6000, 15, "min"),
        }
        for key, domain in (
            (CONF_LOAD_POWER_ENTITY, "sensor"),
            (CONF_LOAD_AVAILABILITY_ENTITY, None),
        ):
            # suggested_value (not default) keeps the field clearable in the UI.
            schema[
                vol.Optional(key, description={"suggested_value": data.get(key)})
            ] = _entity(domain)
        schema[
            vol.Required(
                CONF_LOAD_REQUIRE_POWER_FEEDBACK,
                default=dv(CONF_LOAD_REQUIRE_POWER_FEEDBACK),
            )
        ] = selector.BooleanSelector()
        # F-REALIZED-SURPLUS: optional kWh energy counter of the load (e.g. a
        # Fritz!Powerline energy sensor) — measured consumption for the
        # realized surplus accounting and the export-meter correction.
        schema[
            vol.Optional(
                CONF_LOAD_ENERGY_ENTITY,
                description={"suggested_value": data.get(CONF_LOAD_ENERGY_ENTITY)},
            )
        ] = _energy_sensor()
        # The control switch and its off policy apply to ANY controlled load
        # (a continuous consumer like a dehumidifier is switched by BM too), so
        # they live on the basic step; the charge-enable gate stays on the
        # storage step (only energy-limited powerstations gate charging).
        schema[
            vol.Optional(
                CONF_LOAD_CONTROL_SWITCH,
                description={"suggested_value": data.get(CONF_LOAD_CONTROL_SWITCH)},
            )
        ] = _entity("switch")
        schema[
            vol.Required(
                CONF_LOAD_INPUT_OFF_POLICY, default=dv(CONF_LOAD_INPUT_OFF_POLICY)
            )
        ] = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=INPUT_OFF_POLICIES,
                translation_key="input_off_policy",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        return vol.Schema(schema)

    def _storage_schema(self, data: dict[str, Any]) -> vol.Schema:
        def dv(key):
            return data.get(key, DEFAULT_LOAD_CONFIG.get(key))

        schema: dict[Any, Any] = {
            vol.Required(
                CONF_LOAD_CAPACITY_WH, default=dv(CONF_LOAD_CAPACITY_WH)
            ): _number(0, 100_000, 100, "Wh"),
            vol.Required(
                CONF_LOAD_TARGET_SOC, default=dv(CONF_LOAD_TARGET_SOC)
            ): _number(0, 100, 1, "%"),
            vol.Required(
                CONF_LOAD_DISCHARGE_FLOOR_SOC,
                default=dv(CONF_LOAD_DISCHARGE_FLOOR_SOC),
            ): _number(0, 99, 1, "%"),
            vol.Optional(
                CONF_LOAD_RECOVERY_SOC,
                description={"suggested_value": data.get(CONF_LOAD_RECOVERY_SOC, 50.0)},
            ): _number(1, 100, 1, "%"),
            vol.Required(
                CONF_LOAD_WAKE_TIMEOUT_S, default=dv(CONF_LOAD_WAKE_TIMEOUT_S)
            ): _number(1, 1800, 1, "s"),
            vol.Required(
                CONF_LOAD_HANDOVER_MIN_POWER_W,
                default=dv(CONF_LOAD_HANDOVER_MIN_POWER_W),
            ): _number(0, 10_000, 1, "W"),
            vol.Required(
                CONF_LOAD_HANDOVER_TIMEOUT_S,
                default=dv(CONF_LOAD_HANDOVER_TIMEOUT_S),
            ): _number(60, 3600, 1, "s"),
            vol.Required(
                CONF_LOAD_ETA_CHARGE, default=dv(CONF_LOAD_ETA_CHARGE)
            ): _number(0.01, 1.0, 0.01),
            vol.Required(
                CONF_LOAD_ETA_DISCHARGE, default=dv(CONF_LOAD_ETA_DISCHARGE)
            ): _number(0.01, 1.0, 0.01),
            vol.Required(
                CONF_LOAD_OUTPUT_OVERHEAD_W,
                default=dv(CONF_LOAD_OUTPUT_OVERHEAD_W),
            ): _number(0, 1000, 1, "W"),
        }
        for key, domain in (
            (CONF_LOAD_SOC_ENTITY, "sensor"),
            (CONF_LOAD_CHARGING_FEEDBACK_ENTITY, "binary_sensor"),
            (CONF_LOAD_INPUT_POWER_ENTITY, "sensor"),
            (CONF_LOAD_CHARGE_ENABLE, ["input_boolean", "switch"]),
            (CONF_LOAD_OUTPUT_SWITCH, "switch"),
            (CONF_LOAD_OUTPUT_POWER_ENTITY, "sensor"),
        ):
            schema[
                vol.Optional(key, description={"suggested_value": data.get(key)})
            ] = _entity(domain)
        actor_selector = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(ACTOR_MODES),
                translation_key="cascade_actor_mode",
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
        for key in (
            CONF_LOAD_INPUT_ACTOR_MODE,
            CONF_LOAD_GATE_ACTOR_MODE,
            CONF_LOAD_OUTPUT_ACTOR_MODE,
        ):
            schema[vol.Required(key, default=dv(key))] = actor_selector
        for key, maximum, unit in (
            (CONF_LOAD_MAX_CHARGE_POWER_W, 10_000, "W"),
            (CONF_LOAD_MAX_OUTPUT_POWER_W, 10_000, "W"),
            (CONF_LOAD_MAX_PASSTHROUGH_POWER_W, 10_000, "W"),
            (CONF_LOAD_IDLE_POWER_W, 1000, "W"),
            (CONF_LOAD_IDLE_DURATION_MIN, 1440, "min"),
        ):
            schema[
                vol.Optional(key, description={"suggested_value": data.get(key)})
            ] = _number(0.1, maximum, 0.1, unit)
        return vol.Schema(schema)

    def _finish(self, storage_input: dict[str, Any]) -> SubentryFlowResult:
        # Preserved storage values (add: defaults) underlie the new input,
        # so a load toggled to unlimited keeps them for a later toggle back.
        data = {
            key: self._existing.get(key, DEFAULT_LOAD_CONFIG.get(key))
            for key in self._STORAGE_KEYS
        }
        for key in self._STORAGE_ENTITY_KEYS:
            if not self._basic.get(CONF_LOAD_ENERGY_LIMITED) and key in self._existing:
                data[key] = self._existing[key]
        data.update(self._basic)
        data.update(storage_input)
        # The suggestion is not a persisted default; omission disables recovery.
        data.pop(CONF_LOAD_RECOVERY_SOC, None)
        if CONF_LOAD_RECOVERY_SOC in storage_input:
            data[CONF_LOAD_RECOVERY_SOC] = storage_input[CONF_LOAD_RECOVERY_SOC]
        elif (
            not self._basic.get(CONF_LOAD_ENERGY_LIMITED)
            and CONF_LOAD_RECOVERY_SOC in self._existing
        ):
            data[CONF_LOAD_RECOVERY_SOC] = self._existing[CONF_LOAD_RECOVERY_SOC]
        if self._is_reconfigure:
            # Reject incompatible type/actor changes before any sibling writes.
            entry = self._get_entry()
            edited = self._get_reconfigure_subentry()
            proposed = SimpleNamespace(
                subentries={
                    **entry.subentries,
                    edited.subentry_id: SimpleNamespace(
                        subentry_type=SUBENTRY_TYPE_LOAD, data=data
                    ),
                }
            )
            for cascade_id, cascade in entry.subentries.items():
                if cascade.subentry_type != SUBENTRY_TYPE_CASCADE:
                    continue
                if edited.subentry_id not in (
                    *cascade.data.get(CONF_CASCADE_MEMBER_IDS, []),
                    cascade.data.get(CONF_CASCADE_TERMINAL_LOAD_ID),
                ):
                    continue
                error = CascadeSubentryFlow._validate_entry(
                    proposed,
                    {**cascade.data, CONF_LOAD_NAME: cascade.title},
                    cascade_id,
                )
                if error is not None:
                    storage = bool(self._basic.get(CONF_LOAD_ENERGY_LIMITED))
                    return self.async_show_form(
                        step_id="storage" if storage else "reconfigure",
                        data_schema=self._storage_schema(data)
                        if storage
                        else self._basic_schema(data),
                        errors={"base": error},
                    )
        entry = self._get_entry()
        edited_id = (
            self._get_reconfigure_subentry().subentry_id
            if self._is_reconfigure
            else "<new-load>"
        )
        proposed_subs = {
            **entry.subentries,
            edited_id: SimpleNamespace(subentry_type=SUBENTRY_TYPE_LOAD, data=data),
        }
        config = {**getattr(entry, "data", {}), **getattr(entry, "options", {})}
        conflicts = actor_conflicts(actor_claims(config, proposed_subs))
        if any(data.get(key) in conflicts for key in LOAD_ACTOR_KEYS):
            storage = bool(self._basic.get(CONF_LOAD_ENERGY_LIMITED))
            return self.async_show_form(
                step_id="storage"
                if storage
                else "reconfigure"
                if self._is_reconfigure
                else "user",
                data_schema=self._storage_schema(data)
                if storage
                else self._basic_schema(data),
                errors={"base": "actor_in_use"},
            )
        title = data.pop(CONF_LOAD_NAME)
        data[CONF_LOAD_PRIORITY] = self._renumber_siblings(
            int(data[CONF_LOAD_PRIORITY])
        )
        if self._is_reconfigure:
            return self.async_update_and_abort(
                self._get_entry(),
                self._get_reconfigure_subentry(),
                title=title,
                data=data,
            )
        return self.async_create_entry(title=title, data=data)

    def _renumber_siblings(self, priority: int) -> int:
        """Insert-shift renumber (F-LOAD-PRIORITY R4): place the edited load at
        `priority` within the effective order of its SIBLINGS, renumber all
        loads densely 1..N, and return the edited load's clamped position.

        Only siblings whose EFFECTIVE priority (stored value, else the R3
        insertion fallback) actually changes are written: every sibling write
        reloads the entry, and a create at the default position (R5) or an
        untouched re-save of a dense state (R6) must stay write-free. The
        flow's own update/create afterwards carries the edited load's value and
        triggers the final reload that picks everything up.
        """
        entry = self._get_entry()
        edited_id = (
            self._get_reconfigure_subentry().subentry_id
            if self._is_reconfigure
            else None
        )
        # R3 insertion fallback per sibling: its position among ALL load
        # subentries (a created load appends after them, so positions hold).
        insertion_pos = {
            subentry_id: pos
            for pos, subentry_id in enumerate(
                sid
                for sid, sub in entry.subentries.items()
                if sub.subentry_type == SUBENTRY_TYPE_LOAD
            )
        }
        siblings = [
            (subentry_id, sub)
            for subentry_id, sub in ordered_load_subentries(entry)
            if subentry_id != edited_id
        ]
        position = max(1, min(priority, len(siblings) + 1))
        for index, (subentry_id, sub) in enumerate(siblings):
            new_priority = index + 1 if index + 1 < position else index + 2
            current = int(
                sub.data.get(CONF_LOAD_PRIORITY, insertion_pos[subentry_id] + 1)
            )
            if current != new_priority:
                self.hass.config_entries.async_update_subentry(
                    entry, sub, data={**sub.data, CONF_LOAD_PRIORITY: new_priority}
                )
        return position

    async def _handle_basic(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        if user_input is not None:
            # The name becomes the subentry title; a blank one would create a
            # nameless entry the operator cannot tell apart in the UI.
            if not str(user_input.get(CONF_LOAD_NAME, "")).strip():
                return self.async_show_form(
                    step_id=step_id,
                    data_schema=self._basic_schema(user_input),
                    errors={CONF_LOAD_NAME: "name_required"},
                )
            if user_input.get(CONF_LOAD_REQUIRE_POWER_FEEDBACK) and not user_input.get(
                CONF_LOAD_POWER_ENTITY
            ):
                return self.async_show_form(
                    step_id=step_id,
                    data_schema=self._basic_schema(user_input),
                    errors={CONF_LOAD_POWER_ENTITY: "required_power_feedback_missing"},
                )
            self._basic = user_input
            if user_input.get(CONF_LOAD_ENERGY_LIMITED):
                # charge-enable is captured on the storage step -> validate there.
                return await self.async_step_storage()
            # Continuous load: no storage step, so the charging-path rules
            # (control switch + off policy, no charge-enable) are validated here.
            error = _validate_load_control(user_input)
            if error is None:
                return self._finish({})
            return self.async_show_form(
                step_id=step_id,
                data_schema=self._basic_schema(user_input),
                errors={"base": error},
            )
        return self.async_show_form(
            step_id=step_id, data_schema=self._basic_schema(self._existing)
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if not hasattr(self, "_existing"):
            self._existing = {}
            self._is_reconfigure = False
        return await self._handle_basic("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if not hasattr(self, "_existing"):
            subentry = self._get_reconfigure_subentry()
            # F-LOAD-PRIORITY R2: the form default is the CURRENT effective
            # position — not the raw stored value, which can differ in a
            # legacy/mixed state (R7) — so an untouched save keeps the order.
            position = next(
                index + 1
                for index, (subentry_id, _sub) in enumerate(
                    ordered_load_subentries(self._get_entry())
                )
                if subentry_id == subentry.subentry_id
            )
            self._existing = {
                **subentry.data,
                CONF_LOAD_NAME: subentry.title,
                CONF_LOAD_PRIORITY: position,
            }
            self._is_reconfigure = True
        return await self._handle_basic("reconfigure", user_input)

    async def async_step_storage(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            # Validate the FULL charging path: control switch + off policy come
            # from the basic step, charge-enable from this one.
            combined = {**self._basic, **user_input}
            error = _validate_load_control(combined)
            recovery = combined.get(CONF_LOAD_RECOVERY_SOC)
            target = float(combined.get(CONF_LOAD_TARGET_SOC, 100.0))
            if (
                error is None
                and recovery is not None
                and not 0.0 < float(recovery) <= target
            ):
                error = "cascade_soc_order"
            idle_power = combined.get(CONF_LOAD_IDLE_POWER_W)
            idle_duration = combined.get(CONF_LOAD_IDLE_DURATION_MIN)
            if error is None and (idle_power is None) != (idle_duration is None):
                error = "cascade_idle_pair"
            if error is None:
                return self._finish(user_input)
            errors["base"] = error
        data = user_input if user_input is not None else self._existing
        return self.async_show_form(
            step_id="storage",
            data_schema=self._storage_schema(data),
            errors=errors,
        )


class ApplianceSubentryFlow(ConfigSubentryFlow):
    """Add or reconfigure a household appliance (washer, dishwasher)."""

    def _schema(self, data: dict[str, Any]) -> vol.Schema:
        def dv(key):
            return data.get(key, DEFAULT_APPLIANCE_CONFIG.get(key))

        schema: dict[Any, Any] = {
            vol.Required(
                CONF_APPLIANCE_NAME, default=data.get(CONF_APPLIANCE_NAME, "")
            ): str,
        }
        schema[
            vol.Required(
                CONF_APPLIANCE_DETECTION_ENTITY,
                description={
                    "suggested_value": data.get(CONF_APPLIANCE_DETECTION_ENTITY)
                },
            )
        ] = _entity()
        schema[
            vol.Optional(
                CONF_APPLIANCE_SUPPLY_SWITCH,
                description={"suggested_value": data.get(CONF_APPLIANCE_SUPPLY_SWITCH)},
            )
        ] = _entity("switch")
        for option in (
            CONF_APPLIANCE_SUSPEND_ON_MISSING,
            CONF_APPLIANCE_OFFLINE_WHEN_OFF,
        ):
            schema[
                vol.Optional(
                    option, description={"suggested_value": data.get(option, False)}
                )
            ] = selector.BooleanSelector()
        for key in (
            CONF_APPLIANCE_POWER_ENTITY,
            CONF_APPLIANCE_ENERGY_ENTITY,
            CONF_APPLIANCE_TOTAL_TIME_ENTITY,
            CONF_APPLIANCE_REMAINING_TIME_ENTITY,
        ):
            schema[
                vol.Optional(key, description={"suggested_value": data.get(key)})
            ] = _entity("sensor")
        for key in (
            CONF_APPLIANCE_PROGRAM_ENTITY,
            CONF_APPLIANCE_SELECTED_PROGRAM_ENTITY,
        ):
            schema[
                vol.Optional(key, description={"suggested_value": data.get(key)})
            ] = _entity(["sensor", "select", "input_select"])
        schema.update(
            {
                vol.Required(
                    CONF_APPLIANCE_POWER_THRESHOLD_W,
                    default=dv(CONF_APPLIANCE_POWER_THRESHOLD_W),
                ): _number(1, 3000, 1, "W"),
                vol.Required(
                    # Back-compat: a pre-0.7.15 appliance lacks the key — mirror
                    # the coordinator fallback (off == on threshold = no
                    # hysteresis) so a no-change reconfigure keeps run-end
                    # detection unchanged.
                    CONF_APPLIANCE_OFF_THRESHOLD_W,
                    default=data.get(
                        CONF_APPLIANCE_OFF_THRESHOLD_W,
                        data.get(
                            CONF_APPLIANCE_POWER_THRESHOLD_W,
                            DEFAULT_APPLIANCE_CONFIG[CONF_APPLIANCE_OFF_THRESHOLD_W],
                        ),
                    ),
                ): _number(0, 3000, 1, "W"),
                vol.Required(
                    CONF_APPLIANCE_RUN_ENERGY_WH,
                    default=dv(CONF_APPLIANCE_RUN_ENERGY_WH),
                ): _number(10, 10_000, 10, "Wh"),
                vol.Required(
                    CONF_APPLIANCE_RUN_DURATION_H,
                    default=dv(CONF_APPLIANCE_RUN_DURATION_H),
                ): _number(0.25, 12, 0.25, "h"),
                vol.Required(
                    CONF_APPLIANCE_OPPORTUNISTIC,
                    default=dv(CONF_APPLIANCE_OPPORTUNISTIC),
                ): selector.BooleanSelector(),
            }
        )
        return vol.Schema(schema)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if user_input is not None:
            # The name becomes the subentry title; a blank one would create a
            # nameless entry the operator cannot tell apart in the UI.
            if not str(user_input.get(CONF_APPLIANCE_NAME, "")).strip():
                return self.async_show_form(
                    step_id="user",
                    data_schema=self._schema(user_input),
                    errors={CONF_APPLIANCE_NAME: "name_required"},
                )
            title = user_input.pop(CONF_APPLIANCE_NAME)
            return self.async_create_entry(title=title, data=user_input)
        return self.async_show_form(step_id="user", data_schema=self._schema({}))

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        if user_input is not None:
            if not str(user_input.get(CONF_APPLIANCE_NAME, "")).strip():
                return self.async_show_form(
                    step_id="reconfigure",
                    data_schema=self._schema(user_input),
                    errors={CONF_APPLIANCE_NAME: "name_required"},
                )
            title = user_input.pop(CONF_APPLIANCE_NAME)
            return self.async_update_and_abort(
                self._get_entry(), subentry, title=title, data=user_input
            )
        data = {**subentry.data, CONF_APPLIANCE_NAME: subentry.title}
        return self.async_show_form(
            step_id="reconfigure", data_schema=self._schema(data)
        )


class CascadeSubentryFlow(ConfigSubentryFlow):
    """Configure a disjoint, ordered storage-output cascade."""

    def _load_options(self, energy_limited: bool) -> list[selector.SelectOptionDict]:
        return [
            {"value": subentry_id, "label": subentry.title}
            for subentry_id, subentry in self._get_entry().subentries.items()
            if subentry.subentry_type == SUBENTRY_TYPE_LOAD
            and bool(subentry.data.get(CONF_LOAD_ENERGY_LIMITED, False))
            is energy_limited
        ]

    def _schema(self, data: dict[str, Any]) -> vol.Schema:
        storage_options = self._load_options(True)
        terminal_options = self._load_options(False)
        return vol.Schema(
            {
                vol.Required(CONF_LOAD_NAME, default=data.get(CONF_LOAD_NAME, "")): str,
                vol.Required(
                    CONF_CASCADE_MEMBER_IDS,
                    default=data.get(CONF_CASCADE_MEMBER_IDS, []),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=storage_options,
                        multiple=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_CASCADE_TERMINAL_LOAD_ID,
                    default=data.get(
                        CONF_CASCADE_TERMINAL_LOAD_ID,
                        terminal_options[0]["value"] if terminal_options else "",
                    ),
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=terminal_options,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Required(
                    CONF_CASCADE_ACTOR_TIMEOUT_S,
                    default=data.get(
                        CONF_CASCADE_ACTOR_TIMEOUT_S, ACTOR_CONFIRM_TIMEOUT_S
                    ),
                ): _number(1, 1800, 1, "s"),
            }
        )

    def _validate(self, data: dict[str, Any], edited_id: str | None) -> str | None:
        return self._validate_entry(self._get_entry(), data, edited_id)

    @staticmethod
    def _validate_entry(
        entry: ConfigEntry | SimpleNamespace,
        data: dict[str, Any],
        edited_id: str | None,
    ) -> str | None:
        member_ids = list(data.get(CONF_CASCADE_MEMBER_IDS, []))
        terminal_id = data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
        if not str(data.get(CONF_LOAD_NAME, "")).strip():
            return "name_required"
        if not member_ids:
            return "cascade_members_required"
        if len(member_ids) != len(set(member_ids)) or terminal_id in member_ids:
            return "cascade_duplicate_member"

        loads = {
            subentry_id: subentry
            for subentry_id, subentry in entry.subentries.items()
            if subentry.subentry_type == SUBENTRY_TYPE_LOAD
        }
        terminal = loads.get(terminal_id or "")
        if terminal is None or terminal.data.get(CONF_LOAD_ENERGY_LIMITED, False):
            return "cascade_terminal_invalid"

        used: set[str] = set()
        used_actors: set[str] = set()
        for subentry_id, subentry in entry.subentries.items():
            if (
                subentry.subentry_type != SUBENTRY_TYPE_CASCADE
                or subentry_id == edited_id
            ):
                continue
            used.update(subentry.data.get(CONF_CASCADE_MEMBER_IDS, []))
            other_terminal = subentry.data.get(CONF_CASCADE_TERMINAL_LOAD_ID)
            if other_terminal:
                used.add(other_terminal)
            for load_id in [
                *subentry.data.get(CONF_CASCADE_MEMBER_IDS, []),
                other_terminal,
            ]:
                load = loads.get(load_id)
                if load is None:
                    continue
                for key in (
                    CONF_LOAD_CONTROL_SWITCH,
                    CONF_LOAD_CHARGE_ENABLE,
                    CONF_LOAD_OUTPUT_SWITCH,
                ):
                    if load.data.get(key):
                        used_actors.add(load.data[key])
        if used.intersection((*member_ids, terminal_id)):
            return "cascade_member_in_use"

        actors: list[str] = []
        for index, member_id in enumerate(member_ids):
            member_entry = loads.get(member_id)
            if member_entry is None or not member_entry.data.get(
                CONF_LOAD_ENERGY_LIMITED, False
            ):
                return "cascade_member_invalid"
            values = member_entry.data
            if not all(
                values.get(key)
                for key in (
                    CONF_LOAD_SOC_ENTITY,
                    CONF_LOAD_CHARGE_ENABLE,
                    CONF_LOAD_OUTPUT_SWITCH,
                    CONF_LOAD_OUTPUT_POWER_ENTITY,
                )
            ):
                return "cascade_member_incomplete"
            if index == 0 and not values.get(CONF_LOAD_CONTROL_SWITCH):
                return "cascade_root_input_required"
            if index > 0 and values.get(CONF_LOAD_CONTROL_SWITCH):
                return "cascade_nonroot_input_forbidden"
            floor = float(values.get(CONF_LOAD_DISCHARGE_FLOOR_SOC, 20.0))
            recovery_value = values.get(CONF_LOAD_RECOVERY_SOC)
            if recovery_value is None:
                return "cascade_member_incomplete"
            recovery = float(recovery_value)
            target = float(values.get(CONF_LOAD_TARGET_SOC, 100.0))
            if not 0.0 <= floor < recovery <= target <= 100.0:
                return "cascade_soc_order"
            if float(values.get(CONF_LOAD_HANDOVER_TIMEOUT_S, 180)) < 60.0:
                return "cascade_handover_timeout"
            for key in (
                CONF_LOAD_CONTROL_SWITCH,
                CONF_LOAD_CHARGE_ENABLE,
                CONF_LOAD_OUTPUT_SWITCH,
            ):
                actor = values.get(key)
                if actor:
                    actors.append(actor)
        leaf_actor = terminal.data.get(CONF_LOAD_CONTROL_SWITCH)
        if leaf_actor:
            actors.append(leaf_actor)
        if len(actors) != len(set(actors)) or used_actors.intersection(actors):
            return "cascade_actor_in_use"
        proposed_subs = {
            **entry.subentries,
            edited_id or "<new-cascade>": SimpleNamespace(
                subentry_type=SUBENTRY_TYPE_CASCADE, data=data
            ),
        }
        config = {**getattr(entry, "data", {}), **getattr(entry, "options", {})}
        conflicts = actor_conflicts(actor_claims(config, proposed_subs))
        if any(actor in conflicts for actor in actors):
            return "actor_in_use"
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            error = self._validate(user_input, None)
            if error is None:
                title = str(user_input.pop(CONF_LOAD_NAME)).strip()
                return self.async_create_entry(title=title, data=user_input)
            errors["base"] = error
        return self.async_show_form(
            step_id="user",
            data_schema=self._schema(user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            error = self._validate(user_input, subentry.subentry_id)
            if error is None:
                title = str(user_input.pop(CONF_LOAD_NAME)).strip()
                return self.async_update_and_abort(
                    self._get_entry(), subentry, title=title, data=user_input
                )
            errors["base"] = error
        data = (
            user_input
            if user_input is not None
            else {**subentry.data, CONF_LOAD_NAME: subentry.title}
        )
        return self.async_show_form(
            step_id="reconfigure", data_schema=self._schema(data), errors=errors
        )
