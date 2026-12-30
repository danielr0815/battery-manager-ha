"""Explicit meter normalization and read-only source quality diagnostics.

Publication age describes reports received by HA, not an inferred upstream
sampling cadence. State and cumulative counters therefore have no generic
expiry; callers opt into a power hold bound for their particular role.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Collection, Mapping
from datetime import datetime, timedelta
from typing import Any

POWER_SOURCE_MAX_AGE_S = 600
POWER_ABSENCE_DELAY = timedelta(minutes=3)
_UNITS = {
    "power": {"mW": 0.001, "W": 1.0, "kW": 1000.0, "MW": 1e6, "GW": 1e9},
    "energy": {"Wh": 1.0, "kWh": 1000.0, "MWh": 1e6},
}


def is_percent_unit(unit: object) -> bool:
    """Legacy percentage sources may have no unit, but never a conflicting one."""
    return unit in (None, "", "%")


def soc_unit_valid(state: Any) -> bool:
    return state is None or is_percent_unit(state.attributes.get("unit_of_measurement"))


def soc_percent(state: Any) -> float | None:
    if state is None or isinstance(state.state, bool) or not soc_unit_valid(state):
        return None
    try:
        value = float(state.state)
    except ValueError, TypeError:
        return None
    return value if 0 <= value <= 100 else None


def soc_source_sleeping(state: Any) -> bool:
    """Missing telemetry may be sleep. Invalid telemetry cannot establish it."""
    return state is None or (
        state.state in ("unknown", "unavailable")
        and soc_unit_valid(state)
        and not state.attributes.get("assumed_state")
        and not state.attributes.get("restored")
    )


def normalized_measurement(state, kind: str, *, signed: bool = False) -> float | None:
    """Return finite W/Wh with an explicit unit; never guess from entity names."""
    if state is None:
        return None
    factor = _UNITS[kind].get(state.attributes.get("unit_of_measurement"))
    try:
        value = float(state.state)
    except TypeError, ValueError:
        return None
    if factor is None or not math.isfinite(value) or (value < 0 and not signed):
        return None
    normalized = value * factor
    return normalized if math.isfinite(normalized) else None


def publication_age_s(state, now: datetime) -> float | None:
    """Separate the last actual HA publication from a local observation tick."""
    reported = getattr(state, "last_reported", None)
    if not isinstance(reported, datetime) or reported.tzinfo is None:
        return None
    return now.timestamp() - reported.timestamp()


def power_unit_valid(unit: object) -> bool:
    """A configured power role may lose its unit while it is unavailable."""
    return unit is None or (
        isinstance(unit, str) and (unit == "" or unit in _UNITS["power"])
    )


def power_zero_after(state) -> datetime | None:
    """Return the estimate's earliest time for a configured power source."""
    if state is None or state.state not in ("unknown", "unavailable"):
        return None
    attrs = state.attributes
    unit = attrs.get("unit_of_measurement")
    if (
        attrs.get("restored")
        or attrs.get("assumed_state")
        or attrs.get("stale")
        or attrs.get("device_class") not in (None, "power")
        or attrs.get("state_class") not in (None, "measurement")
        or not power_unit_valid(unit)
    ):
        return None
    changed = getattr(state, "last_changed", None)
    if not isinstance(changed, datetime) or changed.utcoffset() is None:
        return None
    return changed + POWER_ABSENCE_DELAY


def source_health(
    hass,
    bindings: Mapping[str, str | None],
    now: datetime,
    *,
    kinds: Mapping[str, str] | None = None,
    fallbacks: Mapping[str, str | None] | None = None,
    max_ages_s: Mapping[str, float | None] | None = None,
    boundaries: Mapping[str, str | None] | None = None,
    normalizers: Mapping[str, Callable[[Any], float | None]] | None = None,
    setpoint_roles: Collection[str] = (),
) -> list[dict[str, Any]]:
    """Describe explicitly wired roles without changing sources or HA state.

    Signed meters retain their sign for grid balance diagnostics. The caller
    supplies the measuring boundary and fallback rather than inferring either.
    """
    result = []
    for role, entity in bindings.items():
        state = hass.states.get(entity) if entity else None
        kind = (kinds or {}).get(role, "state")
        age = publication_age_s(state, now)
        normalize = (normalizers or {}).get(role)
        if state is None:
            value = None
        elif normalize is not None:
            value = normalize(state)
        elif kind in _UNITS:
            value = normalized_measurement(state, kind, signed=True)
        else:
            value = state.state
        maximum = (max_ages_s or {}).get(
            role, POWER_SOURCE_MAX_AGE_S if kind == "power" else None
        )
        status = (
            "not_configured"
            if not entity
            else "not_found"
            if state is None
            else state.state
            if state.state in {"unknown", "unavailable"}
            else "invalid"
            if value is None
            else "stale"
            if maximum is not None and (age is None or age < 0 or age > maximum)
            else "available"
        )
        zero_after = (
            power_zero_after(state)
            if kind == "power" and role not in setpoint_roles
            else None
        )
        result.append(
            {
                "role": role,
                "entity_id": entity,
                "status": status,
                "unit": ("W" if kind == "power" else "Wh")
                if kind in _UNITS
                else state.attributes.get("unit_of_measurement")
                if state
                else None,
                "native_unit": state.attributes.get("unit_of_measurement")
                if state
                else None,
                "value": value,
                "reported_at": state.last_reported.isoformat() if state else None,
                "publication_age_s": age,
                "coverage_start": None,
                "coverage_end": None,
                "fallback": (fallbacks or {}).get(role),
                **(
                    {"power_estimate": {"watts": 0.0, "source": "sensor_absence"}}
                    if zero_after is not None and zero_after <= now
                    else {}
                ),
                "boundary": (boundaries or {}).get(role),
                "error": status
                if status not in {"available", "not_configured"}
                else None,
            }
        )
    return result
