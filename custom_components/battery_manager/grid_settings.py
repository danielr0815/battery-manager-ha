"""Explicit, independent opt-ins for paid charging and the Victron interlock."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from homeassistant.core import State
from homeassistant.helpers import selector

from .schema_compat import vol

SECTION = "grid_charge"
ENABLE = "grid_charge_enabled"
TAKEOVER = "grid_charge_takeover"
LIMIT = "grid_charge_limit_w"
POWER = "grid_charge_power_w"
BASELINE = "grid_charge_baseline_w"
TARIFF = "grid_charge_tariff"
SWITCH = "grid_charge_disable_switch"
CORRECTION = "grid_charge_correction"
BMS = "grid_charge_bms"
ACTOR = "feedin_setpoint_entity"
READBACK = "soc_expectation_grid_setpoint_entity"
BATTERY = "feedin_battery_power_entity"
AC_OUT = "live_ac_output_power_entity"
OPTIONAL = (SWITCH, CORRECTION, TARIFF, BMS, LIMIT, POWER)
MAIN = "main"


def grid_meter(cfg: Mapping[str, Any]) -> str | None:
    return cfg.get("live_ac_grid_power_entity") or cfg.get(
        "soc_expectation_grid_power_entity"
    )


def fields(current: Mapping[str, Any]) -> dict[Any, Any]:
    result: dict[Any, Any] = {
        vol.Optional(k, default=current.get(k, False)): selector.BooleanSelector()
        for k in (ENABLE, TAKEOVER)
    }
    result[vol.Optional(BASELINE, default=current.get(BASELINE) or 0)] = (
        selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
                unit_of_measurement="W",
            )
        )
    )
    for key in OPTIONAL:
        field = vol.Optional(key, description={"suggested_value": current.get(key)})
        if key in (LIMIT, POWER):
            result[field] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement="W",
                )
            )
        else:
            domain = {
                SWITCH: "switch",
                BMS: "binary_sensor",
            }.get(key, "sensor")
            result[field] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=domain)
            )
    return result


def baseline(cfg: Mapping[str, Any]) -> float:
    """Read the whole-watt import target. Invalid saved values fail closed."""
    value = cfg.get(BASELINE, 0)
    if isinstance(value, bool):
        return math.nan
    try:
        return float(value)
    except TypeError, ValueError, OverflowError:
        return math.nan


def baseline_supported(cfg: Mapping[str, Any], state: State | None) -> bool:
    """Check that the configured target is a legal step of the bound helper."""
    watts = baseline(cfg)
    if watts == 0:
        return True
    return whole_watt_target(watts, state)


def whole_watt_target(watts: float, state: State | None) -> bool:
    """Validate a helper target, including zero on the configured step grid."""
    if not (watts >= 0 and watts.is_integer()) or state is None:
        return False
    attrs = state.attributes
    unit = attrs.get("unit_of_measurement")
    if unit not in (None, "", "W", "kW"):
        return False
    value = watts / (1000 if unit == "kW" else 1)
    try:
        lower = float(attrs["min"])
        upper = float(attrs["max"])
        step = float(attrs["step"])
    except KeyError, TypeError, ValueError, OverflowError:
        return False
    if not (
        all(math.isfinite(bound) for bound in (lower, upper, step))
        and lower <= value <= upper
        and step > 0
    ):
        return False
    steps = (value - lower) / step
    return math.isfinite(steps) and math.isclose(
        steps, round(steps), rel_tol=0, abs_tol=1e-8
    )


def error(cfg: Mapping[str, Any]) -> str | None:
    watts = baseline(cfg)
    if not (watts >= 0 and watts.is_integer()):
        return "grid_charge_baseline"
    if cfg.get(CORRECTION) and cfg[CORRECTION] == cfg.get(READBACK):
        return "grid_charge_setpoint"
    if (cfg.get(ENABLE) or cfg.get(TAKEOVER)) and (
        not grid_meter(cfg) or not cfg.get(BATTERY)
    ):
        return "grid_charge_measurements"
    if cfg.get(TAKEOVER) and (not cfg.get(SWITCH) or not cfg.get(AC_OUT)):
        return "grid_charge_guard"
    if cfg.get(ENABLE):
        if not cfg.get("reserve_grid_available_entity") or not cfg.get(
            "inverter_discharge_limit_entity"
        ):
            return "grid_charge_protection"
        keys = (POWER, LIMIT) if cfg.get(TAKEOVER) else (LIMIT,)
        if any(not (0 < float(cfg.get(key) or 0) < math.inf) for key in keys):
            return "grid_charge_limit"
        if watts >= float(cfg[LIMIT]):
            return "grid_charge_baseline"
        if cfg.get(TAKEOVER) and (
            not cfg.get(ACTOR) or not cfg.get(READBACK) or cfg[ACTOR] == cfg[READBACK]
        ):
            return "grid_charge_setpoint"
    return None
