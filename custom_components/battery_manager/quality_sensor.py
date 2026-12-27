"""Small recorder-friendly diagnostic states, plus one detailed card source."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPower, UnitOfTime

from .coordinator import BatteryManagerCoordinator
from .entity import BatteryManagerEntity

# Each scalar is useful independently in history and HA templates. Only the
# availability entity carries the full, deliberately non-recorded comparison.
QUALITY_SENSORS: dict[str, tuple[str, str, str | None]] = {
    "quality": ("24", "availability_pct", PERCENTAGE),
    "soc_error": ("24", "soc_mae_pp", "pp"),
    "consumption_error": ("24", "ac_mae_w", UnitOfPower.WATT),
    "import_error": ("24", "grid_mae_w", UnitOfPower.WATT),
    "measurement_coverage": ("24", "measurement_pct", PERCENTAGE),
    "planning_duration": ("planning", "duration_ms", UnitOfTime.MILLISECONDS),
    "plan_rejections": ("24", "rejections", None),
    "last_valid_plan": ("planning", "last_valid_at", None),
    "archive_duration": ("archive", "restore_total_ms", UnitOfTime.MILLISECONDS),
    "archive_status": ("archive", "restore_status", None),
}


class QualitySensor(BatteryManagerEntity, SensorEntity):
    """Remain visible even when the last numerical forecast was rejected."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _unrecorded_attributes = frozenset(
        {"windows", "archive", "supply", "learning", "planning", "as_of"}
    )

    def __init__(self, coordinator: BatteryManagerCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._quality_group, self.metric, self._attr_native_unit_of_measurement = (
            QUALITY_SENSORS[key]
        )
        if key == "last_valid_plan":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP
        if key == "archive_status":
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = ["idle", "pending", "ready", "failed", "cancelled"]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.plan_health.subscribe(self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> Any:
        snapshot = self.coordinator.quality.snapshot()
        source = (
            snapshot["windows"]["24"]
            if self._quality_group == "24"
            else snapshot[self._quality_group]
        )
        value = source.get(self.metric)
        if self.metric == "last_valid_at" and value:
            return datetime.fromisoformat(value)
        return value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.metric == "availability_pct":
            return self.coordinator.quality.snapshot()
        return None
