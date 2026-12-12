"""Common measurement contract for PSU selectors, observations and statistics."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def compatible_meter(attributes: Mapping[str, Any], *, energy: bool = False) -> bool:
    """Require a suitable unit and reject any contradictory class declaration."""
    quantity = "energy" if energy else "power"
    unit = attributes.get(
        "statistics_unit_of_measurement", attributes.get("unit_of_measurement")
    )
    return unit in (("Wh", "kWh") if energy else ("W", "kW")) and all(
        attributes.get(key) in (None, quantity)
        for key in ("unit_class", "device_class")
    )
