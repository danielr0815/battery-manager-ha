"""Passive bridge from published plans, journal and learner to diagnostics."""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import CoreState, Event, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_SOC_ENTITY,
    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY,
    CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY,
    DOMAIN,
)
from .net_discharge import _grid_source_watts, quality_grid_binding
from .operation_history import MAX_SAMPLE_S, measured_value
from .psu_observation import _MAX_AGE as GRID_MAX_AGE
from .psu_observation import _unconfirmed
from .quality_window import WINDOWS, ForecastComparison, QualityWindow, comparison_value

if TYPE_CHECKING:
    from .coordinator import BatteryManagerCoordinator

_LOGGER = logging.getLogger(__name__)


def _learning(learner, now: float) -> dict[str, dict]:
    """Reuse the learner's immutable pairs, including fractional and repeated hours."""
    result: dict[str, dict] = {str(h): {} for h in WINDOWS}
    for path in ("ac", "dc"):
        pairs = []
        for day in sorted(learner.data.get("daily_hours", {}))[-9:]:
            for _, prediction, actual, duration in learner._published_hour_pairs(
                day, path
            ):
                start = datetime.fromisoformat(prediction["hour_start"]).timestamp()
                end = start + duration * 3600
                if end <= now:
                    pairs.append((start, end, prediction["p50_w"] - actual / duration))
        for hours in WINDOWS:
            cutoff = now - hours * 3600
            samples = [((b - a) / 3600, error) for a, b, error in pairs if a >= cutoff]
            covered = sum(duration for duration, _ in samples)
            result[str(hours)][path] = {
                "samples": len(samples),
                "hours": covered,
                "coverage_pct": round(covered / hours * 100, 2),
                "mae_w": round(sum(d * abs(e) for d, e in samples) / covered, 2)
                if covered
                else None,
                "bias_w": round(sum(d * e for d, e in samples) / covered, 2)
                if covered
                else None,
            }
    return result


class _QualityStore(Store[dict]):
    """Track actual writes and fence pending quality writes at HA shutdown."""

    shutting_down = False
    write_completed = False

    def begin_ha_shutdown(self) -> None:
        self.shutting_down = True
        self._data = None
        self._async_cleanup_delay_listener()
        self._async_cleanup_final_write_listener()

    async def _async_write_data(self, data: dict) -> None:
        self.write_completed = False
        # HA may have queued this write behind its Store lock before closing.
        if self.shutting_down and self.hass.state is not CoreState.final_write:
            return
        await super()._async_write_data(data)
        self.write_completed = True


class OperatingQuality:
    """Observe events synchronously. No background jobs or control callbacks."""

    def __init__(self, owner: BatteryManagerCoordinator) -> None:
        self.owner = owner
        self.store = _QualityStore(
            owner.hass, 1, f"{DOMAIN}.quality.{owner.entry.entry_id}", private=True
        )
        self.history = QualityWindow()
        self.comparison = ForecastComparison(self.history, MAX_SAMPLE_S)
        self.storage_error: str | None = None
        self.observation_error: str | None = None
        self._loading = False
        self._flush_after_load = False
        self._cancel_final_write: Callable[[], None] | None = None
        self._writable = False
        self._next_save = 0.0
        self._unsubscribe: list[Callable[[], None]] = []
        self._meter_entities: dict[str, str] = {}
        self._signed_grid_entity: str | None = None
        self._gap = False
        self._valid = False
        self._presence: tuple[str, set[str]] | None = None
        self._cache: dict[str, Any] = {}
        self._cache_minute = -1.0
        self._supply: dict = {}
        self._learning: dict = {}
        self._learning_revision: tuple | None = None

    async def async_load(self) -> None:
        self._loading = True
        try:
            stored = await self.store.async_load()
            if stored is not None:
                restored = await self.owner.hass.async_add_executor_job(
                    QualityWindow.load, stored, dt_util.utcnow().timestamp()
                )
                self.comparison.adopt_restored(restored)
                self.history = restored
            self._writable = True
            self._cache = {}
        except Exception as err:
            self._cache = {}
            self.storage_error = type(err).__name__
            _LOGGER.warning("Quality store unavailable, preserving original: %s", err)
        finally:
            self._loading = False
            flush_after_load = self._flush_after_load
            self._flush_after_load = False
        hass = self.owner.hass
        if self.store.shutting_down and not hass.is_stopping:
            self._writable = False
        if flush_after_load and self._writable and hass.state is CoreState.final_write:
            # Join the active FINAL_WRITE drain after completing the load.
            await self.owner.entry.async_create_task(
                hass, self.async_flush(), "battery_manager_quality_final_save"
            )

    def start(self) -> None:
        """Observe physical state reports even when their value is unchanged."""
        cfg = self.owner.raw_config
        self._meter_entities = (
            {"soc": cfg[CONF_SOC_ENTITY]} if cfg.get(CONF_SOC_ENTITY) else {}
        )
        setpoints = {
            entity.lower()
            for key in (
                CONF_SOC_EXPECTATION_GRID_SETPOINT_ENTITY,
                CONF_FEEDIN_SETPOINT_ENTITY,
                CONF_INVERTER_LIMIT_ENTITY,
            )
            if (entity := cfg.get(key))
        }
        ac = cfg.get("operation_house_power_entity")
        if ac and ac.lower() not in setpoints:
            self._meter_entities["ac"] = ac
        grid = quality_grid_binding(self.owner)
        if cfg.get("operation_import_power_entity"):
            if grid is not None:
                self._meter_entities["grid"] = grid
        else:
            self._signed_grid_entity = grid
        entities = set(self._meter_entities.values())
        if self._signed_grid_entity is not None:
            entities.add(self._signed_grid_entity)
        if not entities:
            return

        @callback
        def published(_event: Event[Any]) -> None:
            if self._unsubscribe:
                self.observe("sample")

        hass = self.owner.hass
        self._unsubscribe = [
            async_track_state_change_event(hass, entities, published),
            async_track_state_report_event(hass, entities, published),
        ]
        self.observe("sample")

    def stop(self) -> None:
        while self._unsubscribe:
            self._unsubscribe.pop()()

    def begin_ha_shutdown(self) -> None:
        self.store.begin_ha_shutdown()

    async def _async_final_write(self, _event: Event) -> None:
        self._cancel_final_write = None
        await self.async_flush()

    async def async_flush(self) -> None:
        hass = self.owner.hass
        if self.store.shutting_down:
            if hass.state is CoreState.stopping:
                if self._loading or self._writable:
                    self._flush_after_load = self._loading
                    if self._cancel_final_write is None:
                        self._cancel_final_write = hass.bus.async_listen_once(
                            EVENT_HOMEASSISTANT_FINAL_WRITE, self._async_final_write
                        )
                return
            if hass.state is not CoreState.final_write:
                self._writable = False
                return
        if self._loading:
            self._flush_after_load = True
            return
        if not self._writable:
            return
        self._writable = False
        if self._cancel_final_write is not None:
            self._cancel_final_write()
            self._cancel_final_write = None
        try:
            self.comparison.advance(dt_util.utcnow().timestamp())
            snapshot = self.history.dump()
            self.store.write_completed = False
            await self.store.async_save(snapshot)
            stored = await self.store.async_load()
            if not self.store.write_completed or stored != snapshot:
                raise OSError("Unconfirmed quality history write")
        except Exception as err:
            self._cache = {}
            self.storage_error = type(err).__name__
            _LOGGER.warning("Could not save quality history: %s", err)

    def observe(self, kind: str, *args: Any) -> None:
        """A missing diagnostic must never fail actuation or journal persistence."""
        try:
            now = dt_util.utcnow().timestamp()
            self._record(now, kind, *args)
            if (
                self._writable
                and not self.store.shutting_down
                and now >= self._next_save
            ):
                self._next_save = now + 240
                self.store.async_delay_save(self.history.dump, 30)
        except Exception as err:
            if self.observation_error != type(err).__name__:
                self._cache = {}
                self.observation_error = type(err).__name__
                _LOGGER.exception("Incomplete quality observation for %s", kind)

    def _record(self, now: float, kind: str, *args: Any) -> None:
        if kind == "sample":
            self._sample(now)
        elif kind == "attempt":
            self._attempt(now, *args)
        elif kind == "fallback" and self._valid:
            self._publish(now, args[0])
        elif kind == "presence":
            state = args[0]["state"]
            ignored = set(args[0]["ignored"])
            if self._presence is not None:
                old, previous = self._presence
                self.history.add(
                    now,
                    absences=int(state == "away" and old != state),
                    visits=int(state == "visit" and old != state),
                    returns=int(
                        state == "home" and old in ("visit", "away", "vacation")
                    ),
                    ignored=len(ignored - previous),
                )
            self._presence = (state, ignored)
        elif kind == "archive":
            info = self.owner.operation_recorder.restore_diagnostics()
            if info["restore_status"] == "ready":
                self.history.add(
                    now,
                    archive_loads=1,
                    archive_ms=info["restore_total_ms"],
                )
                if (duration := info["restore_validate_ms"]) is not None:
                    self.history.add(now, validations=1, validate_ms=duration)
            if info["last_error"] or info["restore_status"] == "failed":
                self.history.add(now, archive_errors=1)
        elif kind == "archive_write_error":
            self.history.add(now, archive_write_errors=1)
        elif kind == "released":
            self.history.add(now, released_events=args[0])
        elif kind == "command_requested":
            self.history.add(now, requests=1)
        elif kind == "command_cancelled":
            self.history.add(now, cancellations=1)
        elif kind == "command_result" and args[0].get("success") is False:
            self.history.add(now, failures=1)
        elif kind == "switch":
            self.history.add(now, switches=1)
        self._cache = {}

    def _sample(self, now: float) -> None:
        measurements = {}
        at = dt_util.utc_from_timestamp(now)
        states = self.owner.hass.states
        for key, entity in self._meter_entities.items():
            if (state := states.get(entity)) is None or _unconfirmed(state):
                continue
            sample = {
                "state": state.state,
                "unit": state.attributes.get("unit_of_measurement"),
                "reported_at": state.last_reported.isoformat(),
            }
            if (
                value := measured_value(sample, at, power=key != "soc")
            ) is not None and comparison_value(key, value):
                measurements[key] = (value, state.last_reported.timestamp())
        if self._signed_grid_entity is not None:
            state = states.get(self._signed_grid_entity)
            report = None
            if (
                state is not None
                and 0 <= now - state.last_reported.timestamp() <= GRID_MAX_AGE
            ):
                watts = _grid_source_watts(
                    CONF_SOC_EXPECTATION_GRID_POWER_ENTITY, state
                )
                if watts is not None:
                    report = (max(0.0, watts), state.last_reported.timestamp())
            self.comparison.signed_grid(now, report, GRID_MAX_AGE)
        self.comparison.sample(now, measurements)

    def _attempt(self, now: float, data: dict | None, retry: bool) -> None:
        health = self.owner.plan_health
        if health.duration_ms is None:
            raise ValueError("Incomplete attempt")
        self.history.add(
            now,
            attempts=1,
            retries=int(retry),
            planning_ms=health.duration_ms,
            rejections=int(data is None),
        )
        if data is None:
            if self._valid:
                self.history.add(now, interruptions=1)
                self._gap = True
            self.comparison.publish(now, None)
            self._valid = False
            self._supply = {}
            # Live evidence remains useful even when there is no trajectory.
            self._supply = self.owner.dc24_stability.supply_diagnostics(now)
        else:
            if self._gap and health.recovery_s is not None:
                self.history.add(now, recoveries=1, recovery_s=health.recovery_s)
                self._gap = False
            self._publish(now, data)
        learner = self.owner.learner
        revision = (now // 3600, learner.data.get("computed_at"), id(learner.data))
        if self._learning_revision != revision:
            self._learning = _learning(learner, now)
            self._learning_revision = revision

    def _publish(self, now: float, data: dict) -> None:
        self._valid = True
        self.comparison.publish(now, data)
        supply = data.get("coordinated_support") or {}
        self._supply = {
            key: supply[key]
            for key in (
                "measurements",
                "feedback",
                "stability",
                "psu48_power_source",
                "deficit_total_wh",
                "deficit_intervals",
            )
            if key in supply
        }
        measurements = supply.get("measurements", {})
        feedback = supply.get("feedback", {}).get("psu48", {})
        if measurements:
            self.history.add(
                now,
                supply_samples=1,
                measurements_valid=int(
                    all(row["status"] == "valid" for row in measurements.values())
                ),
                source_confirmed=int(feedback.get("status") == "confirmed"),
            )
        if "deficit_total_wh" in supply:
            self.history.add(now, deficits=1, deficit_wh=supply["deficit_total_wh"])
        points = data.get("soc_forecast", [])
        if supply.get("psu48_power_source") == "estimate" and len(points) > 1:
            duration = (
                datetime.fromisoformat(points[1]["t"]).timestamp()
                - datetime.fromisoformat(points[0]["t"]).timestamp()
            )
            if duration > 0 and points[1].get("psu48_wh") is not None:
                watts = points[1]["psu48_wh"] * 3600 / duration
                self._supply["estimated_power_w"] = round(watts, 2)
                self.history.add(now, estimates=1, estimate_w=watts)

    def snapshot(self) -> dict[str, Any]:
        now = dt_util.utcnow()
        minute = now.timestamp() // 60
        if not self._cache or minute != self._cache_minute:
            self._cache_minute = minute
            self._cache = {
                "as_of": now.isoformat(),
                "windows": self.history.snapshot(now.timestamp()),
                "planning": self.owner.plan_health.snapshot(),
                "archive": self.owner.operation_recorder.restore_diagnostics(),
                "supply": {
                    **self._supply,
                    **self.owner.dc24_stability.supply_diagnostics(now.timestamp()),
                }
                if self._supply
                else {},
                "learning": self._learning,
                "storage_error": self.storage_error,
                "observation_error": self.observation_error,
            }
        return self._cache
