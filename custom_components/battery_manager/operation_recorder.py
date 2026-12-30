"""Read-only Home Assistant boundary for the local operating journal."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from copy import deepcopy
from datetime import timedelta
from time import perf_counter

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .archive_storage import ArchiveStorage
from .const import (
    CONF_DCDC_SWITCH,
    CONF_FEEDIN_SETPOINT_ENTITY,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_SOC_ENTITY,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_SWITCH,
    OPERATION_POWER_SOURCES,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from .operation_archive import OperationArchive, _RecorderSnapshot
from .source_health import power_zero_after

_LOGGER = logging.getLogger(__name__)


class OperationRecorder:
    """Collect separate observation events; never request a control replan."""

    def __init__(self, coordinator) -> None:
        self.coordinator = coordinator
        self.history = OperationArchive(
            coordinator.hass.config.time_zone, recorder_owned=True
        )
        self._cancel: Callable[[], None] | None = None
        self._switch_ids: set[str] = set()
        self._saved_at = None
        self.last_error: str | None = None
        self._decisions: dict[str, tuple] = {}
        self.storage = ArchiveStorage(coordinator.hass, coordinator.entry.entry_id)
        self.legacy_backup: dict | None = None
        # Sensor callbacks already run while setup awaits disk/executor work.
        # Publishing their empty startup journal would replace the archive
        # being loaded (OOM recovery incident, 2026-10-08).
        self._restore_task: asyncio.Task[None] | None = None
        self._restore_status = "idle"
        self._restore_ms: float | None = None
        self._read_ms: float | None = None
        self._validate_ms: float | None = None
        self._startup_sequence = self._startup_offset = 0

    def _safe(self, action, *args):
        try:
            return action(*args)
        except Exception as err:
            self.last_error = type(err).__name__
            _LOGGER.warning("Operating history unavailable: %s", err)
            return None

    def restore(self, data):
        if data is not None:
            self._safe(self.history.restore, data)

    def start_restore(self, data) -> None:
        """Observe immediately while HA continues setup and initial planning."""
        self.start()
        self._restore_task = self.coordinator.entry.async_create_background_task(
            self.coordinator.hass,
            self.async_restore(data),
            "battery_manager_archive_restore",
        )

    @property
    def restore_task(self) -> asyncio.Task[None] | None:
        return self._restore_task

    async def async_wait_restored(self) -> None:
        """Wait for the background restore without transferring cancellation."""
        if self._restore_task is not None:
            await asyncio.shield(self._restore_task)

    async def async_restore(self, data) -> None:
        """Publish the complete journal only after the last startup row is owned."""
        self._restore_status = "pending"
        started = perf_counter()
        try:
            restored = await self._async_load(data)
            if restored is not None and restored is not self.history:
                await self._async_append_startup(restored)
        except asyncio.CancelledError:
            self._restore_status = "cancelled"
            raise
        except Exception as err:
            self.last_error = type(err).__name__
            _LOGGER.warning("Operating history unavailable: %s", err)
            restored = None

        if self.coordinator._actuation_shutdown:
            self._restore_status = "cancelled"
            return
        if restored is None:
            self._restore_status = "failed"
        else:
            # No yield between the final sequence check and adoption.
            self.history = restored
            self._restore_status = "ready"
            if restored.legacy_unexplained_missing:
                _LOGGER.warning(
                    "Operating history includes %s unexplained legacy event gaps",
                    restored.legacy_unexplained_missing,
                )
            # A startup save may already have passed while persistence was gated.
            if self._cancel:
                self._safe(self.schedule_storage)
        self._restore_ms = (perf_counter() - started) * 1000
        self._observe("archive")
        self._safe(self.coordinator.async_update_listeners)

    async def _async_load(self, data: dict | None) -> OperationArchive | None:
        self.legacy_backup = data
        start = perf_counter()
        try:
            stored = await self.storage.async_load()
        except Exception as err:
            self.storage.last_error = type(err).__name__
            raise
        finally:
            self._read_ms = (perf_counter() - start) * 1000
        if stored is not None:
            data = stored
        elif self.storage.last_error is not None:
            # Even a valid fallback in the runtime store must not overwrite
            # an unreadable archive that may contain newer evidence.
            return None
        elif data is None:
            return self.history  # first start
        else:
            self.storage.legacy_backup = data

        restored = OperationArchive(self.history.timezone, recorder_owned=True)

        def verify() -> None:
            with self.storage.restore_timing.measure("verify_ms"):
                if stored is not None:
                    self.storage._restore_recorded(restored, stored)
                else:
                    restored.restore(data)

        start = perf_counter()
        try:
            await self.storage.async_restore_job(verify)
        finally:
            self._validate_ms = (perf_counter() - start) * 1000
        if self.coordinator._actuation_shutdown:
            return None
        if stored is not None and self.storage.last_error is None:
            try:
                await self.storage.async_mark_restored()
            except OSError as err:
                # The committed manifest remains authoritative. Retry obsolete
                # backup cleanup on the next boot.
                self.last_error = type(err).__name__
                _LOGGER.warning("Deferred archive backup cleanup: %s", err)
        return restored

    async def _async_append_startup(self, restored: OperationArchive) -> None:
        if not self.history.sequence:
            return
        offset = restored.sequence
        baseline = deepcopy(restored.daily)
        consumed = self.history.sequence
        with self.history.capture_handoff_plans() as plans:
            startup = self.history.startup_delta(0)
            await self.storage.async_restore_job(
                lambda: restored.append_startup(startup, offset, baseline)
            )
            # A further worker round would require a quiet interval on a busy
            # installation. Only the new suffix remains, with live plan models.
            if self.history.sequence > consumed:
                restored.append_delta(
                    self.history.startup_delta(consumed), offset, baseline, plans
                )
            self._startup_sequence = self.history.sequence
            self._startup_offset = offset

    def _sources(self):
        c = self.coordinator
        sources = {
            metric: c.raw_config.get(key)
            for key, metric in OPERATION_POWER_SOURCES.items()
        }
        sources["soc"] = c.raw_config.get(CONF_SOC_ENTITY)
        members = {
            lid
            for entry in c.entry.subentries.values()
            if entry.subentry_type == SUBENTRY_TYPE_CASCADE
            for lid in entry.data.get("member_load_ids", [])
        }
        for lid, entry in c.entry.subentries.items():
            if entry.subentry_type == SUBENTRY_TYPE_LOAD:
                role = "cascade_input" if lid in members else "load"
                sources[f"{role}:{lid}"] = entry.data.get(CONF_LOAD_POWER_ENTITY)
                if entity := entry.data.get(CONF_LOAD_SOC_ENTITY):
                    sources[f"soc:{lid}"] = entity
        return sources

    def _actor_ids(self):
        return {
            entity
            for entry in self.coordinator.entry.subentries.values()
            if entry.subentry_type == SUBENTRY_TYPE_LOAD
            for key in (
                CONF_LOAD_CONTROL_SWITCH,
                CONF_LOAD_CHARGE_ENABLE,
                CONF_LOAD_OUTPUT_SWITCH,
            )
            if (entity := entry.data.get(key))
        }

    def start(self):
        self.stop()
        self._switch_ids = self._actor_ids()
        self._switch_ids.update(
            self.coordinator.raw_config.get(key)
            for key in (
                CONF_SUPPORT_DC24_SWITCH,
                CONF_SUPPORT_DC48_SWITCH,
                CONF_DCDC_SWITCH,
                CONF_FEEDIN_SETPOINT_ENTITY,
                CONF_INVERTER_LIMIT_ENTITY,
                CONF_INVERTER_BLOCK_SWITCH,
            )
        )
        self._switch_ids.discard(None)
        ids = set(self._sources().values()) | self._switch_ids
        ids.discard(None)
        if ids:
            self._cancel = async_track_state_change_event(
                self.coordinator.hass, ids, self._changed
            )
        self._safe(self.history.break_observation, dt_util.utcnow(), "startup")
        self.sample()

    def stop(self):
        if self._restore_task is not None and not self._restore_task.done():
            self._restore_task.cancel()
        if self._cancel:
            self._cancel()
            self._cancel = None

    def _schedule_save(self):
        now = dt_util.utcnow()
        if self._cancel and (
            self._saved_at is None or now - self._saved_at >= timedelta(seconds=60)
        ):
            self._saved_at = now
            self._safe(self.coordinator._save_persistent_state)

    @callback
    def _changed(self, event):
        data = event.data
        old, new = data.get("old_state"), data.get("new_state")
        self.event(
            "state_changed",
            {
                "entity_id": data["entity_id"],
                "old": old.state if old else None,
                "new": new.state if new else None,
                "reported_at": new.last_reported.isoformat() if new else None,
                "context_id": new.context.id if new else None,
            },
        )
        self.sample()

    def _observe(self, kind, *args):
        if quality := getattr(self.coordinator, "quality", None):
            quality.observe(kind, *args)

    def event(self, kind, data):
        # A dispatch can straddle adoption. New requests are strictly above
        # the entire startup range, even when the previous segment was empty.
        if (
            kind in ("command_result", "command_cancelled")
            and isinstance(request := data.get("request"), int)
            and request <= self._startup_sequence
        ):
            data = {**data, "request": request + self._startup_offset}
        number = self._safe(self.history.event, dt_util.utcnow(), kind, data)
        if number is None:
            return None
        if kind.startswith("command_"):
            self._observe(kind, data)
        elif (
            kind == "state_changed"
            and {data.get("old"), data.get("new")} == {"on", "off"}
            and data.get("entity_id") in self._switch_ids
        ):
            self._observe("switch")
        self._schedule_save()
        return number

    def decision(self, source: str, diagnostic: dict) -> None:
        """Record changes, retaining the budget without every five-second tick."""
        keys = ("reason", "limit_w", "planned_limit_w")
        signature = tuple(diagnostic.get(key) for key in keys)
        if self._decisions.get(source) == signature:
            return
        number = self.event(
            "controller_decision",
            {
                "source": source,
                **diagnostic,
                "plan_metadata": dict(self.coordinator._plan_metadata),
            },
        )
        if number is not None:
            self._decisions[source] = signature

    def command_context(self) -> dict:
        c = self.coordinator
        return {
            "plan_metadata": dict(c._plan_metadata),
            "floor_guard_active": bool(c._floor_guard_active),
            "coordinated_support": dict(c._coordinated_support_diag),
            "source_phases": c.source_phases.diagnostic(dt_util.utcnow()),
            "live_ac": {
                key: value
                for key, value in c.live_ac.diagnostics.items()
                if key != "curve"
            },
        }

    def sample(self):
        c = self.coordinator
        measurements = {}
        for metric, entity in self._sources().items():
            state = c.hass.states.get(entity) if entity else None
            sample = measurements[metric] = {
                "entity_id": entity,
                "state": state.state if state else None,
                "unit": state.attributes.get("unit_of_measurement") if state else None,
                "reported_at": state.last_reported.isoformat() if state else None,
            }
            if (
                entity
                and entity.startswith("sensor.")
                and metric != "soc"
                and not metric.startswith("soc:")
                and (replacement_at := power_zero_after(state)) is not None
            ):
                sample["power_zero_after"] = replacement_at.isoformat()
        actors = {}
        for lid, entry in c.entry.subentries.items():
            if entry.subentry_type != SUBENTRY_TYPE_LOAD:
                continue
            data = entry.data
            ids = [
                data.get(CONF_LOAD_CONTROL_SWITCH),
                data.get(CONF_LOAD_CHARGE_ENABLE),
            ]
            # A terminal without its own plug is supplied by the last output.
            for chain in c.entry.subentries.values():
                members = (
                    chain.data.get("member_load_ids", [])
                    if chain.subentry_type == SUBENTRY_TYPE_CASCADE
                    else []
                )
                if lid in members and members.index(lid) > 0:
                    upstream = c.entry.subentries.get(members[members.index(lid) - 1])
                    if upstream:
                        ids.append(upstream.data.get(CONF_LOAD_OUTPUT_SWITCH))
                if (
                    chain.subentry_type == SUBENTRY_TYPE_CASCADE
                    and chain.data.get("terminal_load_id") == lid
                ):
                    members = chain.data.get("member_load_ids", [])
                    member = c.entry.subentries.get(members[-1]) if members else None
                    if member:
                        ids.append(member.data.get(CONF_LOAD_OUTPUT_SWITCH))
            states = [c.hass.states.get(entity) for entity in ids if entity]
            values = [state.state if state else None for state in states]
            actors[f"load:{lid}"] = (
                False
                if "off" in values
                else True
                if values and all(value == "on" for value in values)
                else None
            )
        self._observe("sample", measurements)
        self._safe(self.history.sample, dt_util.utcnow(), measurements, actors)
        self._schedule_save()

    def plan(self, config, inputs, result):
        self.sample()  # close the old plan at actual activation time, not forecast time
        key = self._safe(
            self.history.activate_plan,
            dt_util.utcnow(),
            config,
            inputs,
            result,
            self.coordinator.integration_version,
        )
        if key is None:
            # A failed recording cannot attribute the new controller decision
            # to the previously captured plan.
            self._safe(
                self.history.break_observation,
                dt_util.utcnow(),
                "plan_recording_failed",
            )
        self._schedule_save()

    def reserve(self, diagnostic):
        # The linked plan contains the original forecast, bands and factor.
        # Scalar shadow evidence is small enough for the existing bounded log.
        self._safe(
            self.history.event,
            dt_util.utcnow(),
            "reserve_policy",
            {key: value for key, value in diagnostic.items() if key != "curve"},
        )
        self._schedule_save()

    def restore_diagnostics(self):
        timing = self.storage.restore_timing
        return {
            "restore_total_ms": self._restore_ms,
            "last_error": self.last_error or self.storage.last_error,
            "archive_generation": self.storage.generation,
            "persistence_ready": self._restore_status == "ready",
            "restore_status": self._restore_status,
            "restore_read_ms": self._read_ms,
            "restore_validate_ms": self._validate_ms,
            "restore_queue_ms": timing.queue_ms,
            "restore_io_ms": timing.io_ms,
            "restore_decode_ms": timing.decode_ms,
            "restore_reconstruct_ms": timing.reconstruct_ms,
            "restore_verify_ms": timing.verify_ms,
            "restore_cpu_ms": timing.cpu_ms,
            "legacy_unexplained_missing": self.history.legacy_unexplained_missing,
        }

    def summary(self, *, include_power_zero_fallback: bool = False):
        days = deepcopy(self.history.reports())
        if not include_power_zero_fallback:
            for day in days:
                # The forecast sensor has no per-user input permission context.
                day.pop("power_zero_fallback", None)
        return {
            **self.restore_diagnostics(),
            "schema_version": 1,
            "days": days,
            "measured_until": self.history.measured_until,
            "dropped_events": self.history.dropped_events,
            "sources": self._sources(),
            "retention": self.history.retention(),
            "load_names": {
                lid: entry.title
                for lid, entry in self.coordinator.entry.subentries.items()
                if entry.subentry_type == SUBENTRY_TYPE_LOAD
            },
        }

    def export(self):
        if self._restore_status not in ("idle", "ready"):
            return {"restore_status": self._restore_status}
        return self.history.export()

    def apply_storage_retention(self, manifest: dict) -> None:
        """Retire evicted rows from the committed snapshot only."""
        released = 0
        histories = dict(self.history._past)
        histories[self.history.segment_id] = self.history
        self.legacy_backup = None
        for segment, sequences in manifest.get("evicted_sequences", {}).items():
            if history := histories.get(segment):
                released += history.drop_events(sequences)
        if released:
            self._observe("released", released)

    def _storage_write_error(self) -> None:
        self._observe("archive_write_error")

    def schedule_storage(self) -> None:
        if self._restore_status != "ready":
            return
        self.storage.schedule(
            self.history._storage_snapshot(),
            self.apply_storage_retention,
            self._storage_write_error,
        )

    async def async_flush(self) -> None:
        if self._restore_status != "ready":
            return
        await self.storage.async_flush(
            self.history._storage_snapshot(),
            self.apply_storage_retention,
            self._storage_write_error,
        )

    async def async_export(self) -> dict:
        if self._restore_status not in ("idle", "ready"):
            return {"restore_status": self._restore_status}
        snapshot = self.history._storage_snapshot()
        if isinstance(snapshot, _RecorderSnapshot):
            return await self.coordinator.hass.async_add_executor_job(snapshot.export)
        return await self.coordinator.hass.async_add_executor_job(deepcopy, snapshot)
