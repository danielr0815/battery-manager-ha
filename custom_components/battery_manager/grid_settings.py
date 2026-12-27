"""Explicit, independent opt-ins for paid charging and the Victron interlock."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from homeassistant.helpers import selector

from .schema_compat import vol

SECTION = "grid_charge"
ENABLE = "grid_charge_enabled"
TAKEOVER = "grid_charge_takeover"
LIMIT = "grid_charge_limit_w"
POWER = "grid_charge_power_w"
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


def error(cfg: Mapping[str, Any]) -> str | None:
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
        if cfg.get(TAKEOVER) and (
            not cfg.get(ACTOR) or not cfg.get(READBACK) or cfg[ACTOR] == cfg[READBACK]
        ):
            return "grid_charge_setpoint"
    return None
