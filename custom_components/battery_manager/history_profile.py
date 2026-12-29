"""Nightly learning of consumption profiles from recorder history.

Implements the HA side of docs/CONSUMPTION_FORECAST.md Stufe 1: fetch
long-term statistics and switch histories (recorder executor), clean out
self-controlled loads (D-C2), aggregate day-type/hour medians (D-C3) and
persist them per config entry. The math lives in core/load_profile.py.

The learner never blocks the planning cycle: the coordinator only reads
the persisted result; a failing learning run leaves the previous profile
in place until it expires (D-C6).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
from collections.abc import Callable
from contextlib import suppress
from copy import copy, deepcopy
from datetime import date, datetime, time, timedelta, tzinfo
from functools import partial
from statistics import median
from typing import Any
from uuid import uuid4

from homeassistant.components.recorder import get_instance, history
from homeassistant.components.recorder.db_schema import RecorderRuns
from homeassistant.components.recorder.statistics import (
    list_statistic_ids,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ASSUMED_STATE, ATTR_RESTORED, STATE_UNAVAILABLE
from homeassistant.core import CoreState, HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from sqlalchemy import or_, select

from .appliance_learning import confirmed_state, measurement
from .const import (
    APPLIANCE_RUNNING_STATES,
    CONF_AC_BALANCE_IN,
    CONF_AC_BALANCE_OUT,
    CONF_AC_LOAD_ENTITY,
    CONF_APPLIANCE_DETECTION_ENTITY,
    CONF_APPLIANCE_ENERGY_ENTITY,
    CONF_APPLIANCE_OFFLINE_WHEN_OFF,
    CONF_APPLIANCE_POWER_ENTITY,
    CONF_APPLIANCE_POWER_THRESHOLD_W,
    CONF_APPLIANCE_SUPPLY_SWITCH,
    CONF_APPLIANCE_SUSPEND_ON_MISSING,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_DC_BALANCE_IN,
    CONF_DC_BALANCE_OUT,
    CONF_DC_LOAD_ENTITY,
    CONF_DCDC_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LEARNING_MAX_AGE_DAYS,
    CONF_LEARNING_WINDOW_DAYS,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_IN_HOUSE,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_PROFILE_HALF_LIFE_DAYS,
    CONF_PSU24_EFFICIENCY,
    CONF_PSU24_MAX_CURRENT_A,
    CONF_PSU24_OUTPUT_VOLTAGE_V,
    CONF_PSU48_EFFICIENCY,
    CONF_PSU48_MAX_CURRENT_A,
    CONF_PSU48_OUTPUT_VOLTAGE_V,
    CONF_SUPPORT_DC24_ENERGY_ENTITY,
    CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC24_POWER_ENTITY,
    CONF_SUPPORT_DC24_SWITCH,
    CONF_SUPPORT_DC48_ENERGY_ENTITY,
    CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY,
    CONF_SUPPORT_DC48_POWER_ENTITY,
    CONF_SUPPORT_DC48_POWER_W,
    CONF_SUPPORT_DC48_SWITCH,
    CONF_WORKDAY_ENTITY,
    DEFAULT_CONFIG,
    DOMAIN,
    ENTITY_VACATION_MODE,
    LEARNED_STORE_KEY,
    LEARNED_STORE_MAJOR,
    LEARNED_STORE_VERSION,
    LEARNING_BIAS_ALERT_DAYS,
    LEARNING_BIAS_ALERT_SHARE,
    LEARNING_CLAMP_AC_W,
    LEARNING_CLAMP_DC_W,
    LEARNING_HOLIDAY_MIN_HOURS,
    LEARNING_MIN_SAMPLES,
    LEARNING_MIN_SAMPLES_ABSENCE,
    LEARNING_NEGATIVE_RESIDUAL_WH,
    LEARNING_RATE_LIMIT,
    LEARNING_RUN_HOUR,
    LEARNING_VACATION_MIN_HOURS,
    RECORDER_TIMEOUT_S,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
    SUPPORT_POWER_ENTITY_KEYS,
    VALIDATION_HISTORY_DAYS,
)
from .consumption_projection import conflicting_meters
from .core import (
    DAY_TYPE_ABSENCE,
    DAY_TYPE_WEEKDAY,
    DAY_TYPE_WEEKEND,
    LoadProfile,
    aggregate_bins,
    balance_day,
    clean_day,
    day_type,
    on_fractions,
    profile_value,
)
from .core.load_profile import Bins, local_hour_durations
from .presence_history import (
    Span,
    automatic_spans,
    clipped_spans,
    merge_spans,
    on_spans,
    stored_spans,
    subtract_spans,
)
from .presence_model import HANDOVER_REQUEST, valid_handover_request, valid_presence
from .support_meter import compatible_meter

_LOGGER = logging.getLogger(__name__)

_PATHS = ("ac", "dc")
_CLAMPS = {"ac": LEARNING_CLAMP_AC_W, "dc": LEARNING_CLAMP_DC_W}
_MIN_SAMPLES = {
    DAY_TYPE_WEEKDAY: LEARNING_MIN_SAMPLES,
    DAY_TYPE_WEEKEND: LEARNING_MIN_SAMPLES,
    DAY_TYPE_ABSENCE: LEARNING_MIN_SAMPLES_ABSENCE,
}


class HourMap(dict[tuple[str, int], float]):
    """Hourly energy plus its observed real duration; duplicate rows add no time."""

    def __init__(self) -> None:
        super().__init__()
        self.durations: dict[tuple[str, int], float] = {}


# Part of the cleaning fingerprint: bump when the D-C2 cleaning SEMANTICS
# change, so cached days computed under the old rules are refetched.
# v2: statistic gaps of power-feedback sensors count as 0 W.
# v3: support paths corrected arithmetically instead of excluded.
# v4: 48 V PSU attribution gated by LTS hourly min/max battery voltage — full
#     delivery when max < U_thr, none when min > U_thr, hour excluded in the
#     clamp regime in between (Rev. 4, docs/DC_TOPOLOGY.md §9).
# v5: cascade pass-through is removed only at its root input (2026-09-09).
# v6: retain historical attribution; changes open a new configuration epoch.
_CLEANING_RULES_VERSION = 8

# Reaggregate after an algorithm upgrade without changing historical attribution.
_AGGREGATION_POLICY = "measured_p50_v1"


# Retry recent gaps while recorder switch history is still likely present.
# Accepted measurements remain immutable across retries.
_GAP_RETRY_DAYS = 7
_SUPPORT_VERSION = 2
_INPUT_KEYS = {
    "24": CONF_SUPPORT_DC24_POWER_ENTITY,
    "48": CONF_SUPPORT_DC48_POWER_ENTITY,
}
_ENERGY_KEYS = {
    "24": CONF_SUPPORT_DC24_ENERGY_ENTITY,
    "48": CONF_SUPPORT_DC48_ENERGY_ENTITY,
}
_INTAKE_KEYS = (*_INPUT_KEYS.values(), *_ENERGY_KEYS.values())
_SWITCH_KEYS = {"24": CONF_SUPPORT_DC24_SWITCH, "48": CONF_SUPPORT_DC48_SWITCH}
_PSU_PARAMS = {
    "24": (
        CONF_PSU24_EFFICIENCY,
        CONF_PSU24_OUTPUT_VOLTAGE_V,
        CONF_PSU24_MAX_CURRENT_A,
    ),
    "48": (
        CONF_PSU48_EFFICIENCY,
        CONF_PSU48_OUTPUT_VOLTAGE_V,
        CONF_PSU48_MAX_CURRENT_A,
    ),
}
_SUPPORT_SERIES = ("24", "48", "on24", "on48", "dc", "missing_eta", "duration")


# Original forecasts survive recent recorder retries; never invent old bands
# from today's profile. Seven past days plus at most four future days are kept.
_FORECAST_HISTORY_DAYS = 7
_FORECAST_FUTURE_DAYS = 4
_MEASUREMENT_STALE_HOURS = 48


def _default_data() -> dict[str, Any]:
    return {
        "version": LEARNED_STORE_VERSION,
        "computed_at": None,
        # Last run attempt that aborted WITHOUT producing a profile (today:
        # recorder integration missing). Lets async_schedule suppress the
        # reload catch-up loop; computed_at stays reserved for real results.
        "attempted_at": None,
        "window_days": None,
        "cleaning_fingerprint": None,
        "configuration_epochs": [],
        "ac_valid_since": None,
        "source_entities": {"ac": [], "dc": []},
        "vacation_mode_active": False,
        "presence": {},
        "absence_corrections": [],
        "absence_legacy_corrections": None,
        "absence_entries": {},
        "absence_day_originals": {},
        "absence_bin_originals": {},
        "recorder_vacation": {},
        "day_log": {},  # date -> {"daytype": ..., "vacation": bool}
        "daily_hours": {},  # date -> {"ac": [24 x Wh|None]|None, "dc": ...}
        "daily_durations": {},  # date -> path -> 24 real-hour durations
        "hour_duration_version": 1,
        "support_hours": {},  # recent Wh and elapsed ON hours, never planner evidence
        "support_version": None,
        "profiles": {"ac": None, "dc": None},
        "samples": {"ac": None, "dc": None},
        # Daily watchdog entries (D-C9): [{day, bias_w, mae_w, hours, actual_wh}]
        "validation": {"ac": [], "dc": []},
        "reconstruction": {"ac": [], "dc": []},
        "forecast_hours": {},
        # Planning-side day types for the horizon (workday.check_date cache)
        "future_daytypes": {},
        "diagnostics": {
            "negative_residuals": 0,
            "coverage": {"ac": 0.0, "dc": 0.0},
            "missing_statistics": [],
        },
    }


def _stored_datetime(raw: str) -> datetime:
    value = dt_util.parse_datetime(raw)
    if value is None:
        raise ValueError("Invalid stored timestamp")
    return value


def _valid_learned_data(data: Any) -> bool:
    """Reject damaged reconstructible state before it can reach planner consumers."""
    if not isinstance(data, dict):
        return False

    def finite_tree(value: Any) -> bool:
        if isinstance(value, float):
            return math.isfinite(value)
        if isinstance(value, dict):
            return all(
                isinstance(key, str) and finite_tree(item)
                for key, item in value.items()
            )
        if isinstance(value, list):
            return all(finite_tree(item) for item in value)
        return value is None or isinstance(value, (str, bool, int))

    if not finite_tree(data):
        return False
    defaults = _default_data()
    for key, default in defaults.items():
        value = data.get(key, default)
        if isinstance(default, dict) and not isinstance(value, dict):
            return False
        if isinstance(default, list) and not isinstance(value, list):
            return False
    for key in ("computed_at", "attempted_at", "ac_valid_since"):
        value = data.get(key)
        if value is not None and (
            not isinstance(value, str)
            or (parsed := dt_util.parse_datetime(value)) is None
            or parsed.tzinfo is None
        ):
            return False
    for values in data.get("source_entities", {}).values():
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            return False
    previous_epoch: datetime | None = None
    for epoch in data.get("configuration_epochs", []):
        if not isinstance(epoch, dict) or not isinstance(epoch.get("start"), str):
            return False
        started = dt_util.parse_datetime(epoch["start"])
        if (
            started is None
            or started.tzinfo is None
            or (previous_epoch is not None and started <= previous_epoch)
            or not isinstance(epoch.get("config"), dict)
            or not isinstance(epoch.get("fingerprint"), str)
        ):
            return False
        previous_epoch = started
        for collection in ("loads", "appliances"):
            values = epoch.get(collection)
            if not isinstance(values, list) or not all(
                isinstance(v, dict) for v in values
            ):
                return False
        sources = epoch.get("sources")
        if not isinstance(sources, dict):
            return False
        for path in _PATHS:
            source = sources.get(path)
            if not isinstance(source, dict) or not isinstance(
                source.get("active"), bool
            ):
                return False
            if any(
                not isinstance(source.get(key), list)
                or not all(isinstance(item, str) for item in source[key])
                for key in ("in", "out", "all")
            ):
                return False

    def series(value: Any) -> bool:
        return (
            isinstance(value, list)
            and len(value) == 24
            and all(
                v is None
                or (
                    isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and math.isfinite(v)
                    and v >= 0
                )
                for v in value
            )
        )

    for day, rows in data.get("support_hours", {}).items():
        try:
            date.fromisoformat(day)
        except ValueError, TypeError:
            return False
        if not isinstance(rows, dict) or not all(
            series(rows.get(key)) for key in _SUPPORT_SERIES
        ):
            return False
    for profile in data.get("profiles", {}).values():
        if profile is None:
            continue
        if not isinstance(profile, dict):
            return False
        for bins in profile.values():
            if not isinstance(bins, dict) or not all(series(v) for v in bins.values()):
                return False
    for day, paths in data.get("daily_hours", {}).items():
        try:
            date.fromisoformat(day)
        except ValueError, TypeError:
            return False
        if not isinstance(paths, dict) or not all(
            v is None or series(v) for v in paths.values()
        ):
            return False
    for counts in data.get("samples", {}).values():
        if counts is not None and (
            not isinstance(counts, dict)
            or not all(series(values) for values in counts.values())
        ):
            return False
    for day, paths in data.get("daily_durations", {}).items():
        if day not in data.get("daily_hours", {}) or not isinstance(paths, dict):
            return False
        if any(
            path not in _PATHS
            or not series(values)
            or any(v is None or v > 2 for v in values)
            for path, values in paths.items()
        ):
            return False
    for day, entry in data.get("day_log", {}).items():
        try:
            date.fromisoformat(day)
        except ValueError, TypeError:
            return False
        if (
            not isinstance(entry, dict)
            or entry.get("daytype") not in _MIN_SAMPLES
            or not isinstance(entry.get("vacation", False), bool)
        ):
            return False
    for rows in (
        *data.get("validation", {}).values(),
        *data.get("reconstruction", {}).values(),
    ):
        if not isinstance(rows, list):
            return False
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("day"), str):
                return False
            if any(
                not isinstance(row.get(key), (float, int))
                for key in ("bias_w", "mae_w", "hours")
            ):
                return False
    for day, paths in data.get("forecast_hours", {}).items():
        if not isinstance(day, str):
            return False
        try:
            date.fromisoformat(day)
        except ValueError:
            return False
        if not isinstance(paths, dict):
            return False
        for path, hours in paths.items():
            if path not in _PATHS or not isinstance(hours, dict):
                return False
            for hour, row in hours.items():
                if (
                    not isinstance(hour, str)
                    or hour not in {str(h) for h in range(24)}
                    or not isinstance(row, dict)
                ):
                    return False
                if (
                    isinstance(row.get("p50_w"), bool)
                    or not isinstance(row.get("p50_w"), (int, float))
                    or row["p50_w"] < 0
                ):
                    return False
                p80 = row.get("p80_w")
                if p80 is not None and (
                    isinstance(p80, bool)
                    or not isinstance(p80, (int, float))
                    or p80 < row["p50_w"]
                ):
                    return False
                if (
                    row.get("source") not in ("learned", "static", "vacation_base")
                    or row.get("daytype") not in _MIN_SAMPLES
                ):
                    return False
                for key in ("published_at", "hour_start"):
                    raw = row.get(key)
                    if (
                        not isinstance(raw, str)
                        or (parsed := dt_util.parse_datetime(raw)) is None
                        or parsed.tzinfo is None
                    ):
                        return False
                if _stored_datetime(row["published_at"]) >= _stored_datetime(
                    row["hour_start"]
                ):
                    return False
                raw = row.get("profile_computed_at")
                if raw is not None and (
                    not isinstance(raw, str)
                    or (parsed := dt_util.parse_datetime(raw)) is None
                    or parsed.tzinfo is None
                ):
                    return False
    diagnostics = data.get("diagnostics", defaults["diagnostics"])
    exclusions = diagnostics.get("excluded_hours", {})
    if not isinstance(exclusions, dict):
        return False
    for day, paths in exclusions.items():
        if not isinstance(day, str) or not isinstance(paths, dict):
            return False
        for path, hours in paths.items():
            if path not in _PATHS or not isinstance(hours, dict):
                return False
            for hour, reasons in hours.items():
                if (
                    hour not in {str(h) for h in range(24)}
                    or not isinstance(reasons, list)
                    or not all(isinstance(reason, str) for reason in reasons)
                ):
                    return False
    return (
        isinstance(diagnostics.get("negative_residuals", 0), (int, float))
        and isinstance(diagnostics.get("coverage", {}), dict)
        and isinstance(diagnostics.get("missing_statistics", []), list)
    )


def _valid_absence_provenance(data: dict[str, Any]) -> bool:
    entries = data.get("absence_entries", {})
    tags = data.get("absence_day_originals", {})
    bins = data.get("absence_bin_originals", {})
    legacy = data.get("absence_legacy_corrections")
    return (
        isinstance(entries, dict)
        and all(
            isinstance(key, str) and stored_spans([row]) for key, row in entries.items()
        )
        and isinstance(tags, dict)
        and all(
            isinstance(tag, dict)
            and tag.get("daytype") in (DAY_TYPE_WEEKDAY, DAY_TYPE_WEEKEND)
            and tag.get("vacation") is False
            for tag in tags.values()
        )
        and isinstance(bins, dict)
        and all(
            isinstance(markers, dict)
            and all(
                isinstance(digest, str)
                and len(digest) == 64
                and isinstance(row, list)
                and len(row) == 3
                and all(
                    value is None
                    or (
                        type(value) in (int, float)
                        and math.isfinite(value)
                        and value >= 0
                    )
                    for value in row[:2]
                )
                and type(row[2]) is int
                and row[2] >= 0
                for digest, row in markers.items()
            )
            for markers in bins.values()
        )
        and (
            legacy is None
            or (isinstance(legacy, list) and len(legacy) == len(stored_spans(legacy)))
        )
    )


class _LearnedProfileStore(Store):
    """Learner store whose migration can never crash the entry setup.

    HA's default ``_async_migrate_func`` raises NotImplementedError for any
    envelope mismatch; ``Store.async_load`` swallows that only for a
    same-major minor diff, so a major diff (the incident behind the
    LEARNED_STORE_MAJOR pin in const.py) killed the whole entry setup after
    an update. The learned profile is always re-derivable from recorder
    history, so any combination we do not explicitly migrate is discarded
    with a warning instead of raising.
    """

    _checking: dict[str, Any] | None = None
    _checked: bool = False
    _unconfirmed: dict[str, Any] | None = None

    def write_pending(self) -> bool:
        return self._unconfirmed is not None or self._write_lock.locked()

    def async_stage(self, snapshot: dict[str, Any]) -> None:
        # HA consumes its pending slot even when the file write fails.
        self._unconfirmed = snapshot
        self.async_delay_save(lambda: snapshot, 10)

    def async_stage_presence(self, data: dict[str, Any]) -> None:
        revision: dict[str, Any] = {}
        self._unconfirmed = revision

        def snapshot() -> dict[str, Any]:
            revision.update(deepcopy(data))
            return revision

        self.async_delay_save(snapshot, 10)

    async def async_save_checked(self, snapshot: dict[str, Any]) -> None:
        """A returned async_save can hide a serialization or file error."""
        pending_before = self._unconfirmed
        self._checking = snapshot
        self._checked = False
        try:
            await self.async_save(snapshot)
            if not self._checked:
                # The Store can leave a deferred write at HA shutdown.
                # Failed transactions must never publish through that slot.
                if self._data is not None and self._data.get("data") is snapshot:
                    self._data = None
                raise OSError("Could not save consumption history")
            if self._unconfirmed is pending_before:
                self._unconfirmed = None
        finally:
            self._checking = None

    async def _async_write_data(self, data: dict) -> None:
        await super()._async_write_data(data)
        if self._unconfirmed is not None and data.get("data") is self._unconfirmed:
            self._unconfirmed = None
        if self._checking is not None and data.get("data") is self._checking:
            self._checked = True

    async def async_remove(self) -> None:
        async with self._write_lock:
            self._data = None
            self._unconfirmed = None
            await super().async_remove()

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: Any
    ) -> Any:
        if old_major_version == LEARNED_STORE_MAJOR:
            # Same envelope major: minor diffs are compatible — unknown
            # inner fields are handled by the _default_data() merge and the
            # inner data["version"] check in ProfileLearner.async_load.
            return old_data
        _LOGGER.warning(
            "Discarding learned consumption profiles: unsupported store "
            "envelope version %s.%s (expected major %s); the window is "
            "relearned from recorder history",
            old_major_version,
            old_minor_version,
            LEARNED_STORE_MAJOR,
        )
        return None


class ProfileLearner:
    """Owns the learned-profile store and the nightly learning run."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store = _LearnedProfileStore(
            hass,
            LEARNED_STORE_MAJOR,
            f"{DOMAIN}.{LEARNED_STORE_KEY}.{entry.entry_id}",
            atomic_writes=True,
        )
        self.data: dict[str, Any] = _default_data()
        self._lock = asyncio.Lock()
        self._repairing = False
        self._closed = False
        self._runtime_owner: ProfileLearner | None = None
        self._unsub_nightly: Callable[[], None] | None = None

    # ------------------------------------------------------------------
    # Persistence & lifecycle
    # ------------------------------------------------------------------

    async def async_load(self) -> None:
        # A store that cannot be read at all (e.g. an envelope major version
        # NEWER than this code, which HA refuses before the migrate callback
        # runs) must not break the entry setup either — same rationale as the
        # _LearnedProfileStore migration: the data is always re-derivable.
        try:
            stored = await self._store.async_load()
        except Exception:  # noqa: BLE001 - learning must never break setup
            _LOGGER.exception(
                "Discarding learned consumption profiles: the store could "
                "not be read; the window is relearned from recorder history"
            )
            return
        if isinstance(stored, dict) and stored.get("version") == LEARNED_STORE_VERSION:
            presence = stored.get("presence", {})
            active = stored.get("vacation_mode_active") is True
            if isinstance(presence, dict):
                receipt = presence.get("handover")
                # A known command with a damaged receipt is consumed. Removing
                # its ID would let the unchanged options arm it again on boot.
                if isinstance(receipt, dict) and not valid_presence(
                    {"handover": receipt}
                ):
                    request = self.entry.options.get(HANDOVER_REQUEST)
                    if valid_handover_request(receipt):
                        presence = {
                            **presence,
                            "handover": {
                                "id": receipt["id"],
                                "door": receipt["door"],
                                "waiting": False,
                            },
                        }
                    elif (
                        valid_handover_request(request)
                        and receipt.get("id") == request["id"]
                    ):
                        presence = {
                            **presence,
                            "handover": {**request, "waiting": False},
                        }
            if not valid_presence(presence):
                _LOGGER.warning("Discarding malformed presence state")
                # Never turn automatic ownership into a permanent manual ON.
                if isinstance(presence, dict):
                    active = active and presence.get("owned", False) is False
                    handover = {"handover": presence.get("handover")}
                    presence = handover if valid_presence(handover) else {}
                else:
                    presence = {}
            stored = {**stored, "presence": presence, "vacation_mode_active": active}
            # Switch and detector have their own lifetime, even when the
            # reconstructible measurement cache below has to be discarded.
            self.data["vacation_mode_active"] = active
            self.data["presence"] = presence
        if isinstance(stored, dict) and not _valid_absence_provenance(stored):
            _LOGGER.warning(
                "Preserving vacation evidence without invalid correction provenance"
            )
            stored = {
                **stored,
                "absence_legacy_corrections": None,
                "absence_entries": {},
                "absence_day_originals": {},
                "absence_bin_originals": {},
            }
        if (
            isinstance(stored, dict)
            and "support_hours" in stored
            and not _valid_learned_data({"support_hours": stored["support_hours"]})
        ):
            # A damaged optional observation must not erase the original
            # configuration timeline and let today's wiring rewrite history.
            stored = {**stored, "support_hours": {}, "support_version": None}
        if stored and (
            not isinstance(stored, dict)
            or (
                stored.get("version") == LEARNED_STORE_VERSION
                and not _valid_learned_data(stored)
            )
        ):
            _LOGGER.warning(
                "Discarding malformed learned consumption profiles; relearning from recorder history"
            )
            return
        if stored and stored.get("version") == LEARNED_STORE_VERSION:
            merged = _default_data()
            merged.update(stored)
            self.data = merged
            # Legacy watchdog rows without a publication marker compared
            # actuals with a reconstruction from the bins available on retry.
            for path, rows in merged["validation"].items():
                for row in list(rows):
                    if row.get("forecast_basis") != "published_before_hour":
                        self._store_validation(
                            path, {**row, "forecast_basis": "reconstructed"}
                        )
                        rows.remove(row)
            if merged["support_version"] != _SUPPORT_VERSION:
                # Earlier versions accepted voltages and multi-hour changes.
                # Only this bounded cache is relearned, using the original epochs.
                merged["support_hours"] = {}
            self._migrate_hour_durations(stored.get("hour_duration_version") == 1)
            for path, rows in merged["validation"].items():
                for row in rows:
                    day = row["day"]
                    if "actual_wh" not in row and day in merged["forecast_hours"]:
                        # Only reuse a complete match. Historical pairs may
                        # already have aged out or changed during a repair.
                        paired = self._recorded_validation(day, path)
                        if paired and all(
                            paired[key] == row[key]
                            for key in ("hours", "bias_w", "mae_w")
                        ):
                            row["actual_wh"] = paired["actual_wh"]
        elif stored:
            # Was silently dropped before; surface it — an unexpected inner
            # version means the data came from a different schema.
            _LOGGER.warning(
                "Discarding learned consumption profiles: unsupported inner "
                "store version %s (expected %s); the window is relearned "
                "from recorder history",
                stored.get("version"),
                LEARNED_STORE_VERSION,
            )

    def stage_presence(self) -> None:
        """Coalesce sensor bursts. HA resolves data_func in the event loop.

        A repair always works on an isolated learner. Once it commits it
        merges the latest runtime state and re-stages any concurrent changes.
        """
        if self._repairing or self._closed:
            return
        self._store.async_stage_presence(self.data)

    def _save(self) -> None:
        if not self._repairing and not self._closed:
            # A pending save may fire while a manual repair awaits Recorder.
            # Capture the committed state so it cannot persist partial work.
            snapshot = deepcopy(self.data)
            self._store.async_stage(snapshot)

    def _migrate_hour_durations(self, already_current: bool) -> None:
        """Never reinterpret old folded Wh as W without their observation basis."""
        zone = dt_util.get_default_time_zone()
        for day, paths in self.data["daily_hours"].items():
            durations = local_hour_durations(date.fromisoformat(day), zone)
            stored = self.data["daily_durations"].setdefault(day, {})
            for path, values in paths.items():
                if path not in _PATHS or values is None or path in stored:
                    continue
                stored[path] = durations.copy()
                for hour, duration in enumerate(durations):
                    if duration == 1 or (already_current and duration > 0):
                        continue
                    if values[hour] is not None:
                        values[hour] = None
                        self.data["diagnostics"].setdefault(
                            "excluded_hours", {}
                        ).setdefault(day, {}).setdefault(path, {})[str(hour)] = [
                            "legacy_duration_unknown"
                        ]
                        for quantiles in (
                            self.data["profiles"].get(path) or {}
                        ).values():
                            for bins in quantiles.values():
                                bins[hour] = None
                        for counts in (self.data["samples"].get(path) or {}).values():
                            counts[hour] = 0
        self.data["hour_duration_version"] = 1

    def async_schedule(self) -> None:
        """Register the nightly run; catch up when stale or reconfigured.

        A changed source binding must trigger a run even when learning is
        no longer configured at all — only a run reaches the branch that
        drops the stale learned state (opt-out).
        """
        if self._unsub_nightly is None:
            self._unsub_nightly = async_track_time_change(
                self.hass,
                self._handle_nightly,
                hour=LEARNING_RUN_HOUR,
                minute=0,
                second=0,
            )
        computed = self._computed_at()
        stale = computed is None or dt_util.now() - computed > timedelta(hours=24)
        cfg = self._raw_config()
        window_changed = self.data.get("window_days") != int(
            cfg[CONF_LEARNING_WINDOW_DAYS]
        )
        changed = self._capture_configuration(cfg)
        cleaning_changed = changed or self.data.get(
            "cleaning_fingerprint"
        ) != self._cleaning_fingerprint(cfg)
        support_pending = self.data.get("support_version") != _SUPPORT_VERSION and any(
            cfg.get(key) for key in _INTAKE_KEYS
        )
        aggregation_changed = (
            self.data["diagnostics"].get("aggregation_policy") != _AGGREGATION_POLICY
        )
        # Reload-loop guard: a run that recently aborted because the recorder
        # integration is missing stamps attempted_at — without this check the
        # catch-up conditions above stay true forever (no run can ever
        # complete), so every entry reload would re-run and re-warn. The
        # nightly timer retries daily regardless, and once the recorder is
        # back the marker is ignored so the catch-up runs right away.
        attempted = self._attempted_at()
        aborted_recently = (
            attempted is not None
            and dt_util.now() - attempted <= timedelta(hours=24)
            and "recorder" not in self.hass.config.components
        )
        if not aborted_recently and (
            self._binding_changed()
            or (
                self._learning_configured()
                and (
                    stale
                    or window_changed
                    or cleaning_changed
                    or aggregation_changed
                    or support_pending
                )
            )
        ):
            self._start_run()

    def async_unschedule(self) -> None:
        if self._unsub_nightly is not None:
            self._unsub_nightly()
            self._unsub_nightly = None

    @callback
    def _handle_nightly(self, _now: datetime) -> None:
        # @callback: async_track_time_change would otherwise run a plain
        # function in an executor thread, where creating the background
        # task is not thread-safe.
        self._start_run()

    def _start_run(self) -> None:
        self.entry.async_create_background_task(
            self.hass, self.async_run_learning(), name="battery_manager_learning"
        )

    # ------------------------------------------------------------------
    # Vacation mode (D-C4)
    # ------------------------------------------------------------------

    @property
    def vacation_active(self) -> bool:
        return bool(self.data.get("vacation_mode_active"))

    async def async_set_vacation(self, active: bool) -> None:
        self.data["vacation_mode_active"] = bool(active)
        self._save()

    async def async_flush_presence(self) -> None:
        """Finish queued learning and manual-vacation writes before reload."""
        if self.hass.state is CoreState.stopping:
            # HA drains its own Store final-write listeners during shutdown.
            if self._store.write_pending():
                self._store.async_stage(deepcopy(self.data))
            return
        async with self._lock:
            if self._store.write_pending():
                await self._store.async_save_checked(deepcopy(self.data))

    def close(self) -> None:
        """Invalidate callbacks queued before the final flush."""
        self.async_unschedule()
        self._closed = True

    async def async_remove(self) -> None:
        """Remove the store while keeping its delayed writers serialized."""
        async with self._lock:
            await self._store.async_remove()

    async def _commit_working_copy(self, worker: ProfileLearner) -> None:
        """Publish after durable success, even if the caller leaves mid-write."""
        self._merge_runtime_state(worker)
        snapshot = deepcopy(worker.data)
        self._repairing = True

        async def commit() -> None:
            try:
                await self._store.async_save_checked(snapshot)
                self._merge_runtime_state(worker)
                self.data = worker.data
            finally:
                self._repairing = False
                if self.data != snapshot:
                    self._save()

        task = asyncio.create_task(commit())
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            while not task.done():
                with suppress(asyncio.CancelledError, Exception):
                    await asyncio.shield(task)
            if not task.cancelled():
                with suppress(Exception):
                    task.result()
            raise

    # ------------------------------------------------------------------
    # Read access for the coordinator
    # ------------------------------------------------------------------

    def _raw_config(self) -> dict[str, Any]:
        return {**DEFAULT_CONFIG, **self.entry.data, **self.entry.options}

    def _computed_at(self) -> datetime | None:
        raw = self.data.get("computed_at")
        return dt_util.parse_datetime(raw) if raw else None

    def _attempted_at(self) -> datetime | None:
        raw = self.data.get("attempted_at")
        return dt_util.parse_datetime(raw) if raw else None

    def profiles_for_planning(self) -> dict[str, Bins | None] | None:
        """Return the learned bins per path, or None if absent/stale (D-C6).

        A profile learned from other source entities than the currently
        configured ones is never used — after a reconfiguration the planner
        falls back to the static profile until the next learning run.
        """
        computed = self._computed_at()
        if computed is None:
            return None
        max_age = timedelta(days=float(self._raw_config()[CONF_LEARNING_MAX_AGE_DAYS]))
        if dt_util.now() - computed > max_age:
            return None
        if self._binding_changed():
            return None
        profiles = self.data.get("profiles") or {}
        if not any(profiles.get(path) for path in _PATHS):
            return None
        return profiles

    def _binding_changed(self) -> bool:
        stored = self.data.get("source_entities") or {}
        sources = self._sources()
        if any((stored.get(path) or []) != sources[path]["all"] for path in _PATHS):
            return True
        learned = self._learned_sources()
        return (
            learned != sources
            if learned is not None
            else any(source["active"] for source in sources.values())
        )

    def _learned_sources(self) -> dict[str, Any] | None:
        if "learned_sources" in self.data:
            value = self.data["learned_sources"]
            return value if isinstance(value, dict) else None
        # The fingerprint is committed only on success. A later unsuccessful
        # attempt may already have appended an epoch, even at the same time.
        computed = self._computed_at()
        for epoch in reversed(self.data["configuration_epochs"]):
            if (
                computed
                and _stored_datetime(epoch["start"]) <= computed
                and epoch["fingerprint"] == self.data.get("cleaning_fingerprint")
            ):
                return epoch["sources"]
        return None

    def diagnostics(self) -> dict[str, Any]:
        diag = dict(self.data.get("diagnostics") or {})
        diag["computed_at"] = self.data.get("computed_at")
        diag["ac_valid_since"] = self.data.get("ac_valid_since")
        diag["configuration_epochs"] = [
            e["start"] for e in self.data["configuration_epochs"]
        ]
        diag["samples"] = self.data.get("samples")
        diag["minimum_samples"] = dict(_MIN_SAMPLES)
        diag["gap_retry_days"] = _GAP_RETRY_DAYS
        # The learned bins themselves (W per day type and hour): visible in
        # the developer tools and usable by dashboard cards/templates.
        diag["profiles"] = self.data.get("profiles")
        # Derived metadata needs no store migration. Zero observations with a
        # retained estimate must remain distinguishable from fresh evidence.
        diag["bin_quality"] = {
            path: {
                daytype: [
                    "fallback"
                    if profile_value(bins, daytype, hour) is None
                    else "retained"
                    if counts[hour] == 0
                    else "provisional"
                    if counts[hour] < minimum
                    else "mature"
                    for hour in range(24)
                ]
                for daytype, minimum in _MIN_SAMPLES.items()
                for counts in [
                    (self.data["samples"].get(path) or {}).get(daytype, [0] * 24)
                ]
            }
            for path, bins in self.data["profiles"].items()
        }
        # Latest watchdog entry per path (full history in the export).
        for key in ("validation", "reconstruction"):
            diag[key] = {
                path: (entries[-1] if entries else None)
                for path, entries in self.data[key].items()
            }
        diag["short_absence"] = self._short_absence_diagnostics()
        diag["measurement_freshness"] = self._measurement_freshness()
        diag["psu_learning"], diag["dc_estimate"] = self._support_diagnostics()
        return diag

    def export_snapshot(self) -> dict[str, Any]:
        """Learned state for the export service (docs/CONSUMPTION_FORECAST.md)."""
        return {
            "computed_at": self.data.get("computed_at"),
            "window_days": self.data.get("window_days"),
            "profiles": self.data.get("profiles"),
            "samples": self.data.get("samples"),
            "diagnostics": self.data.get("diagnostics"),
            "validation": self.data.get("validation"),
            "reconstruction": self.data["reconstruction"],
            "day_log": self.data.get("day_log"),
            "ac_valid_since": self.data.get("ac_valid_since"),
            "daily_durations": self.data.get("daily_durations"),
            "hour_duration_version": self.data.get("hour_duration_version"),
            "configuration_epochs": self.data.get("configuration_epochs"),
            "daily_hours": self.data.get("daily_hours"),
            "support_hours": self.data["support_hours"],
            "support_version": self.data["support_version"],
            "forecast_hours": self.data.get("forecast_hours"),
            "measurement_freshness": self._measurement_freshness(),
        }

    def _measurement_freshness(self) -> dict[str, Any]:
        """A successful computation does not prove recent usable measurements."""
        now = dt_util.now()
        days = [
            (now.date() - timedelta(days=offset)).isoformat()
            for offset in range(7, 0, -1)
        ]
        result = {}
        for path in _PATHS:
            usable: list[datetime] = []
            daily = {}
            for day, paths in self.data["daily_hours"].items():
                values = paths.get(path) or [None] * 24
                durations = (
                    self.data["daily_durations"]
                    .get(day, {})
                    .get(
                        path,
                        local_hour_durations(
                            date.fromisoformat(day), dt_util.get_default_time_zone()
                        ),
                    )
                )
                valid = 0.0
                for hour, value in enumerate(values):
                    start = self._hour_start(day, hour)
                    if (
                        value is None
                        or durations[hour] <= 0
                        or (
                            path == "ac"
                            and self.data.get("ac_valid_since")
                            and start < _stored_datetime(self.data["ac_valid_since"])
                        )
                    ):
                        continue
                    end = dt_util.as_utc(start) + timedelta(hours=durations[hour])
                    if end > dt_util.as_utc(now):
                        continue
                    usable.append(end)
                    valid += durations[hour]
                daily[day] = valid
            last = max(usable) if usable else None
            age = (
                max(0.0, (dt_util.as_utc(now) - last).total_seconds() / 3600)
                if last
                else None
            )
            recent = {day: daily.get(day, 0.0) for day in days}
            configured = self._sources()[path]["active"]
            result[path] = {
                "configured": configured,
                "last_usable_at": last.isoformat() if last else None,
                "age_hours": round(age, 1) if age is not None else None,
                "stale": bool(
                    configured and (age is None or age >= _MEASUREMENT_STALE_HOURS)
                ),
                "yesterday_empty": bool(configured and not recent[days[-1]]),
                "recent_valid_hours": sum(recent.values()),
                "recent_window_hours": sum(
                    sum(
                        local_hour_durations(
                            date.fromisoformat(day), dt_util.get_default_time_zone()
                        )
                    )
                    for day in days
                ),
                "daily_valid_hours": recent,
            }
        return result

    def record_forecasts(
        self,
        predictions: list[dict[str, Any]],
        published_at: datetime,
        profile_computed_at: str | None,
    ) -> None:
        """Keep the last actually published prediction BEFORE each full hour."""
        cutoff = (
            dt_util.as_local(published_at).date()
            - timedelta(days=_FORECAST_HISTORY_DAYS)
        ).isoformat()
        if profile_computed_at is not None and dt_util.as_utc(
            _stored_datetime(profile_computed_at)
        ) > dt_util.as_utc(published_at):
            return
        forecasts = self.data["forecast_hours"]
        changed = False
        for prediction in predictions:
            start = dt_util.parse_datetime(prediction["start"])
            assert start is not None
            local = dt_util.as_local(start)
            hour_start = self._hour_start(local.date().isoformat(), local.hour)
            if dt_util.as_utc(hour_start) <= dt_util.as_utc(published_at) or (
                local.date()
                > dt_util.as_local(published_at).date()
                + timedelta(days=_FORECAST_FUTURE_DAYS)
            ):
                continue
            paths = forecasts.setdefault(local.date().isoformat(), {})
            for path in _PATHS:
                paths.setdefault(path, {})[str(local.hour)] = {
                    **prediction[path],
                    "published_at": published_at.isoformat(),
                    "hour_start": hour_start.isoformat(),
                    "profile_computed_at": profile_computed_at,
                    "daytype": prediction["daytype"],
                }
                changed = True
        expired = [day for day in forecasts if day < cutoff]
        for day in expired:
            del forecasts[day]
        if changed or expired:
            self._save()

    def _published_hour_pairs(
        self, day: str, path: str
    ) -> list[tuple[int, dict[str, Any], float, float]]:
        """Pair accepted measurements with forecasts frozen before the hour."""
        actuals = self.data["daily_hours"].get(day, {}).get(path) or [None] * 24
        forecasts = self.data["forecast_hours"].get(day, {}).get(path, {})
        durations = self.data["daily_durations"].get(day, {}).get(path)
        if durations is None:
            durations = local_hour_durations(
                date.fromisoformat(day), dt_util.get_default_time_zone()
            )
        return [
            (hour, forecast, float(value), durations[hour])
            for hour, value in enumerate(actuals)
            if value is not None
            and durations[hour] > 0
            and (forecast := forecasts.get(str(hour))) is not None
            and _stored_datetime(forecast["published_at"])
            < _stored_datetime(forecast["hour_start"])
            and (
                (computed := forecast.get("profile_computed_at")) is None
                or _stored_datetime(computed)
                <= _stored_datetime(forecast["published_at"])
            )
            and dt_util.as_utc(_stored_datetime(forecast["hour_start"]))
            == dt_util.as_utc(self._hour_start(day, hour))
        ]

    def _short_absence_diagnostics(self) -> list[dict[str, Any]]:
        now = dt_util.now().timestamp()
        spans = automatic_spans(self.data["presence"], "short", now)
        if not spans:
            return []
        vacation = merge_spans(
            automatic_spans(self.data["presence"], "vacation", now)
            + stored_spans(self.data["absence_corrections"])
            + [
                span
                for rows in self.data["recorder_vacation"].values()
                for span in stored_spans(rows)
            ]
        )
        spans = subtract_spans(spans, vacation)
        rows = []
        for day in sorted(self.data["forecast_hours"]):
            if not clipped_spans(spans, *self._day_span(day)):
                continue
            for path in _PATHS:
                for hour, forecast, actual, duration in self._published_hour_pairs(
                    day, path
                ):
                    start = self._hour_start(day, hour).timestamp()
                    overlap = clipped_spans(spans, start, start + duration * 3600)
                    if overlap:
                        actual_w = actual / duration
                        p50_w = forecast["p50_w"]
                        rows.append(
                            {
                                "hour_start": forecast["hour_start"],
                                "path": path,
                                "duration_h": duration,
                                "overlap_h": sum(end - begin for begin, end in overlap)
                                / 3600,
                                "actual_w": round(actual_w, 1),
                                "p50_w": p50_w,
                                "deviation_w": round(actual_w - p50_w, 1),
                                "forecast_source": forecast["source"],
                            }
                        )
        return rows

    def _recorded_validation(self, day: str, path: str) -> dict[str, Any] | None:
        """Re-evaluate repaired actual hours against their immutable forecasts."""
        pairs = [
            (row, actual, duration)
            for _, row, actual, duration in self._published_hour_pairs(day, path)
        ]
        if not pairs:
            return None
        hours = sum(duration for _, _, duration in pairs)
        return {
            "day": day,
            "bias_w": round(
                sum(row["p50_w"] * duration - actual for row, actual, duration in pairs)
                / hours,
                1,
            ),
            "mae_w": round(
                sum(
                    abs(row["p50_w"] * duration - actual)
                    for row, actual, duration in pairs
                )
                / hours,
                1,
            ),
            "hours": hours,
            "actual_wh": sum(actual for _, actual, _ in pairs),
            "learned_hours": sum(
                duration for row, _, duration in pairs if row["source"] == "learned"
            ),
            "static_fallback_hours": sum(
                duration for row, _, duration in pairs if row["source"] != "learned"
            ),
            "p80_hours": sum(
                duration for row, _, duration in pairs if row.get("p80_w") is not None
            ),
            "p80_covered_hours": sum(
                duration
                for row, actual, duration in pairs
                if row.get("p80_w") is not None and actual <= row["p80_w"] * duration
            ),
            "forecast_basis": "published_before_hour",
        }

    def _store_validation(self, path: str, entry: dict[str, Any]) -> None:
        key = (
            "validation"
            if entry["forecast_basis"] == "published_before_hour"
            else "reconstruction"
        )
        history_list = self.data[key].setdefault(path, [])
        history_list[:] = [row for row in history_list if row["day"] != entry["day"]]
        history_list.append(entry)
        history_list.sort(key=lambda row: row["day"])
        del history_list[:-VALIDATION_HISTORY_DAYS]

    # ------------------------------------------------------------------
    # Source configuration
    # ------------------------------------------------------------------

    def _sources(self) -> dict[str, dict[str, Any]]:
        cfg = self._raw_config()
        keys = {
            "ac": (CONF_AC_LOAD_ENTITY, CONF_AC_BALANCE_IN, CONF_AC_BALANCE_OUT),
            "dc": (CONF_DC_LOAD_ENTITY, CONF_DC_BALANCE_IN, CONF_DC_BALANCE_OUT),
        }
        sources: dict[str, dict[str, Any]] = {}
        for path, (direct_key, in_key, out_key) in keys.items():
            direct = cfg.get(direct_key) or None
            inflows = list(cfg.get(in_key) or [])
            outflows = list(cfg.get(out_key) or [])
            # The direct sensor takes precedence over the balance (§2.2).
            if direct:
                inflows, outflows = [], []
            sources[path] = {
                "direct": direct,
                "in": inflows,
                "out": outflows,
                "active": bool(direct or inflows),
                "all": ([direct] if direct else []) + inflows + outflows,
            }
        return sources

    def _learning_configured(self) -> bool:
        cfg = self._raw_config()
        return any(src["active"] for src in self._sources().values()) or any(
            cfg.get(key) for key in _INTAKE_KEYS
        )

    # ------------------------------------------------------------------
    # Learning run
    # ------------------------------------------------------------------

    async def async_run_learning(self) -> None:
        try:
            async with self._lock:
                if not self._closed:
                    await self._run_learning()
        except TimeoutError:
            # A hung recorder DB must surface, not stall silently: one
            # warning per timed-out run plus an idempotent repair issue that
            # the next successful run clears again (_run_learning tail). The
            # `async with` above has already released the lock, so later runs
            # are not blocked by this failure.
            _LOGGER.warning(
                "Consumption-profile learning timed out after %s s waiting "
                "for the recorder; the next run retries",
                RECORDER_TIMEOUT_S,
            )
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"learning_recorder_timeout_{self.entry.entry_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="learning_recorder_timeout",
            )
        except Exception:  # noqa: BLE001 - learning must never break setup
            _LOGGER.exception("Consumption-profile learning run failed")

    def _working_copy(self) -> ProfileLearner:
        # Share HA services but keep incomplete profiles out of readers and
        # delayed saves, even during a manual repair.
        worker = copy(self)
        worker.data = deepcopy(self.data)
        worker._repairing = True
        worker._runtime_owner = self
        return worker

    def _merge_runtime_state(self, worker: ProfileLearner) -> None:
        # These fields belong to the switch and planner. Both can change
        # while a Recorder query or the final storage write is pending.
        for key in ("forecast_hours", "vacation_mode_active", "presence"):
            worker.data[key] = self.data[key]

    async def _run_learning(self) -> None:
        worker = self._working_copy()
        await worker._run_learning_working_copy()
        self._merge_runtime_state(worker)
        self.data = worker.data
        self._save()

    async def _run_learning_working_copy(
        self, repair_since: date | None = None
    ) -> None:
        cfg = self._raw_config()
        self._capture_configuration(cfg)
        sources = self._sources()
        if not self._learning_configured():
            # Nothing configured: drop learned state, planner stays static.
            self.data["profiles"] = {"ac": None, "dc": None}
            self.data["samples"] = {"ac": None, "dc": None}
            self.data["computed_at"] = None
            self._apply_source_binding(sources)
            self._save()
            return

        if "recorder" not in self.hass.config.components:
            # Report once per incident (idempotent repair issue), not on
            # every run: the nightly timer fires daily and entries reload
            # often, so a per-run warning would be logspam. attempted_at
            # marks the attempt so async_schedule does not immediately
            # re-run after a reload; computed_at stays untouched because no
            # profile was computed (D-C6 freshness must not be faked).
            issue_id = f"learning_no_recorder_{self.entry.entry_id}"
            if ir.async_get(self.hass).async_get_issue(DOMAIN, issue_id) is None:
                _LOGGER.warning(
                    "Consumption-profile learning requires the recorder"
                    " integration; skipping run"
                )
            else:
                _LOGGER.debug(
                    "Recorder integration still missing; skipping learning run"
                )
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="learning_no_recorder",
            )
            self.data["attempted_at"] = dt_util.now().isoformat()
            self._save()
            return

        today, wanted_days = self._learning_days(cfg)

        daily_hours: dict[str, dict[str, Any]] = self.data["daily_hours"]
        missing: dict[str, list[str]] = {
            path: [
                day
                for day in wanted_days
                if sources[path]["active"]
                and (
                    (daily_hours.get(day) or {}).get(path) is None
                    or (
                        day >= (today - timedelta(days=_GAP_RETRY_DAYS)).isoformat()
                        and None in daily_hours[day][path]
                    )
                    or any(
                        "legacy_duration_unknown" in reasons
                        for reasons in self.data["diagnostics"]
                        .get("excluded_hours", {})
                        .get(day, {})
                        .get(path, {})
                        .values()
                    )
                )
            ]
            for path in _PATHS
        }
        # A complete primary measurement says nothing about the presence of
        # separate PSU observations. Revisit only the last seven closed days.
        recent = wanted_days[-_GAP_RETRY_DAYS:]
        self.data["support_hours"] = {
            day: values
            for day, values in self.data["support_hours"].items()
            if day in recent
        }
        missing["support"] = recent if any(cfg.get(key) for key in _INTAKE_KEYS) else []
        if repair_since is not None:
            missing = {
                "ac": [day for day in missing["ac"] if day >= repair_since.isoformat()],
                "dc": [],
                "support": [],
            }
        all_missing = sorted(
            set(missing["ac"]) | set(missing["dc"]) | set(missing["support"])
        )
        # Per-run metric (not accumulated forever): suspicious residuals of
        # the days fetched in THIS run.
        self.data["diagnostics"]["negative_residuals"] = 0
        if all_missing:
            cached_hours = deepcopy(self.data["daily_hours"])
            cached_durations = deepcopy(self.data["daily_durations"])
            cached_tags = deepcopy(self.data["day_log"])
            try:
                await self._fetch_configuration_epochs(all_missing, missing)
            except BaseException:
                # A later epoch may fail after an earlier one wrote its slice.
                # Retry the complete missing day, never freeze a partial result.
                self.data["daily_hours"] = cached_hours
                self.data["daily_durations"] = cached_durations
                self.data["day_log"] = cached_tags
                raise

        # Prune outside the window, then aggregate (D-C3).
        self.data["daily_hours"] = {
            day: value
            for day, value in self.data["daily_hours"].items()
            if day in set(wanted_days)
        }
        self.data["daily_durations"] = {
            day: value
            for day, value in self.data["daily_durations"].items()
            if day in set(wanted_days)
        }
        self.data["day_log"] = {
            day: value
            for day, value in self.data["day_log"].items()
            if day in set(wanted_days)
        }

        self.data["recorder_vacation"] = {
            day: value
            for day, value in self.data["recorder_vacation"].items()
            if day in wanted_days
        }
        boundary = self._hour_start(wanted_days[0], 0).timestamp()
        if repair_since is None:
            self._refresh_absence_union(boundary)
            if not self.data["absence_entries"]:
                self.data["absence_bin_originals"].clear()

        # Bounded additive diagnostics: legacy gaps have no invented reasons.
        reasons = self.data["diagnostics"].get("excluded_hours", {})
        self.data["diagnostics"]["excluded_hours"] = {
            day: value
            for day, value in reasons.items()
            if day >= (today - timedelta(days=_GAP_RETRY_DAYS)).isoformat()
            and day in wanted_days
        }

        for day, values in self.data["daily_hours"].items():
            if day < (today - timedelta(days=_GAP_RETRY_DAYS)).isoformat():
                continue
            day_reasons = self.data["diagnostics"]["excluded_hours"].setdefault(day, {})
            for path in _PATHS:
                if not sources[path]["active"]:
                    continue
                reasons_by_hour = day_reasons.setdefault(path, {})
                for hour, value in enumerate(values.get(path) or [None] * 24):
                    if value is None:
                        reasons_by_hour.setdefault(
                            str(hour), ["historical_context_missing"]
                        )
                    else:
                        reasons_by_hour.pop(str(hour), None)

        await self._update_future_daytypes(cfg, today)
        owner = self._runtime_owner
        if owner is not None:
            owner._merge_runtime_state(self)
        changed = {}
        if repair_since is None:
            await self._load_vacation_history(today, wanted_days)
            if owner is not None:
                owner._merge_runtime_state(self)
            changed = self._retag_presence_days(today, wanted_days)

        day_types = {
            day: entry.get("daytype", DAY_TYPE_WEEKDAY)
            for day, entry in self.data["day_log"].items()
        }
        # Repairs can fill old gaps. Compare against frozen predictions only.
        # Yesterday's optional reconstruction still uses the previous bins.
        for day in sorted(self.data["forecast_hours"]):
            if day >= (today - timedelta(days=1)).isoformat():
                continue
            for path in _PATHS:
                if (entry := self._recorded_validation(day, path)) is not None:
                    self._store_validation(path, entry)
        self._validate_yesterday(today, day_types, cfg)

        self._aggregate_profiles(
            cfg,
            today,
            wanted_days,
            reclassified=changed,
            prior=owner.data if owner else None,
            only_changed_bins=repair_since is not None,
        )
        self.data["diagnostics"]["aggregation_policy"] = _AGGREGATION_POLICY
        self.data["support_version"] = _SUPPORT_VERSION
        self._apply_source_binding(sources)
        self.data["computed_at"] = dt_util.now().isoformat()
        self.data["window_days"] = len(wanted_days)
        # Only now (successful run) does the fingerprint become current.
        self.data["cleaning_fingerprint"] = self._cleaning_fingerprint(cfg)
        self._save()
        # A completed run proves the recorder path healthy again: resolve the
        # idempotent issues from earlier aborted attempts (timeout / missing
        # recorder integration).
        ir.async_delete_issue(
            self.hass, DOMAIN, f"learning_recorder_timeout_{self.entry.entry_id}"
        )
        ir.async_delete_issue(
            self.hass, DOMAIN, f"learning_no_recorder_{self.entry.entry_id}"
        )
        _LOGGER.info(
            "Consumption profiles updated (coverage ac=%.0f%% dc=%.0f%%)",
            self.data["diagnostics"]["coverage"].get("ac", 0.0) * 100,
            self.data["diagnostics"]["coverage"].get("dc", 0.0) * 100,
        )

    @staticmethod
    def _learning_days(cfg: dict[str, Any]) -> tuple[date, list[str]]:
        today = dt_util.now().date()
        window_days = int(cfg[CONF_LEARNING_WINDOW_DAYS])
        return today, [
            (today - timedelta(days=offset)).isoformat()
            for offset in range(window_days, 0, -1)
        ]

    @classmethod
    def _day_span(cls, day: str) -> Span:
        start = cls._hour_start(day, 0)
        return start.timestamp(), (start + timedelta(days=1)).timestamp()

    def _confirmed_vacations(self, today: date) -> list[Span]:
        until = self._hour_start(today.isoformat(), 0).timestamp()
        return merge_spans(
            automatic_spans(self.data["presence"], "vacation", until)
            + stored_spans(self.data["absence_corrections"])
        )

    def _record_vacation_day(self, day: str, spans: list[Span]) -> list[Span]:
        known = stored_spans(self.data["recorder_vacation"].get(day))
        combined = merge_spans(known + clipped_spans(spans, *self._day_span(day)))
        self.data["recorder_vacation"][day] = [list(span) for span in combined]
        return combined

    async def _load_vacation_history(self, today: date, days: list[str]) -> None:
        """Look up Recorder coverage for already cached days affected by a new interval."""
        entity = self._vacation_entity_id()
        if not entity or "recorder" not in self.hass.config.components:
            return
        spans = self._confirmed_vacations(today)
        tags = self.data["day_log"]
        missing = [
            day
            for day in days
            if day in tags
            and not tags[day].get("vacation")
            and day not in self.data["recorder_vacation"]
            and clipped_spans(spans, *self._day_span(day))
        ]
        if missing:
            start = self._hour_start(missing[0], 0)
            end = self._hour_start(missing[-1], 0) + timedelta(days=1)
            changes, _ = await self._state_changes(entity, start, end, _is_on)
            known = on_spans(changes, start, end)
            for day in missing:
                self._record_vacation_day(day, known)

    def _refresh_absence_union(self, boundary: float) -> None:
        # Legacy merged intervals have no recoverable identity or prior tag.
        # Keep them as independent evidence when newer corrections are removed.
        legacy = self.data["absence_legacy_corrections"]
        if legacy is None:
            legacy = self.data["absence_corrections"]
        self.data["absence_legacy_corrections"] = [
            [max(start, boundary), end]
            for start, end in stored_spans(legacy)
            if end > boundary
        ]
        entries = self.data["absence_entries"]
        self.data["absence_entries"] = {
            key: row for key, row in entries.items() if row[1] > boundary
        }
        self.data["absence_corrections"] = [
            list(span)
            for span in merge_spans(
                stored_spans(self.data["absence_legacy_corrections"])
                + [
                    (max(start, boundary), end)
                    for start, end in self.data["absence_entries"].values()
                ]
            )
        ]
        self.data["absence_day_originals"] = {
            day: tag
            for day, tag in self.data["absence_day_originals"].items()
            if day in self.data["day_log"]
        }

    def _retag_presence_days(self, today: date, days: list[str]) -> dict[str, str]:
        until = self._hour_start(today.isoformat(), 0).timestamp()
        legacy = self.data["absence_legacy_corrections"]
        independent = automatic_spans(
            self.data["presence"], "vacation", until
        ) + stored_spans(self.data["absence_corrections"] if legacy is None else legacy)
        spans = self._confirmed_vacations(today)
        originals = self.data["absence_day_originals"]
        changed: dict[str, str] = {}
        threshold = LEARNING_VACATION_MIN_HOURS * 3600
        for day in days:
            entry = self.data["day_log"].get(day)
            if entry is None:
                continue
            recorder = stored_spans(self.data["recorder_vacation"].get(day))
            bounds = self._day_span(day)
            original = originals.get(day)
            if entry.get("vacation") and original is None:
                continue
            without_manual = merge_spans(recorder + clipped_spans(independent, *bounds))
            with_manual = merge_spans(recorder + clipped_spans(spans, *bounds))
            natural_vacation = (
                sum(end - start for start, end in without_manual) >= threshold
            )
            vacation = sum(end - start for start, end in with_manual) >= threshold
            if original is not None and natural_vacation:
                originals.pop(day)
            elif original is not None and not vacation:
                changed[day] = entry["daytype"]
                self.data["day_log"][day] = originals.pop(day)
            elif not entry.get("vacation") and vacation:
                changed[day] = entry["daytype"]
                if not natural_vacation:
                    originals[day] = entry.copy()
                entry.update(daytype=DAY_TYPE_ABSENCE, vacation=True)
        return changed

    async def async_correct_absence(
        self, start: datetime, end: datetime, *, preview: bool = False
    ) -> dict[str, Any]:
        """Preview or add an independently removable historical correction."""
        if start.utcoffset() is None or end.utcoffset() is None:
            raise ValueError("Absence timestamps must include a time zone")
        return await self._adjust_absence(
            [start.timestamp(), end.timestamp()], None, preview
        )

    async def async_revert_absence(
        self, correction_id: str, *, preview: bool = False
    ) -> dict[str, Any]:
        """Preview or undo a correction with known provenance."""
        return await self._adjust_absence(None, correction_id, preview)

    async def _adjust_absence(
        self,
        interval: list[float] | None,
        correction_id: str | None,
        preview: bool,
    ) -> dict[str, Any]:
        async with self._lock:
            if self._closed:
                raise ValueError("Consumption history is unloading")
            cfg = self._raw_config()
            today, days = self._learning_days(cfg)
            earliest = self._hour_start(days[0], 0).timestamp()
            worker = self._working_copy()
            worker._refresh_absence_union(earliest)
            entries = worker.data["absence_entries"]
            response: dict[str, Any] = {"source": "manual", "days": []}
            if interval is None:
                if correction_id not in entries:
                    raise ValueError("No current vacation correction has this ID")
                interval = entries.pop(correction_id)
            else:
                begin, stop = interval
                if not earliest <= begin < stop <= dt_util.now().timestamp():
                    raise ValueError(
                        "Absence must be a completed interval in the learning window"
                    )
                for existing, row in entries.items():
                    if interval == row:
                        return {**response, "correction_id": existing}
                correction_id = uuid4().hex if not preview else None
                entries[correction_id] = interval
            worker._refresh_absence_union(earliest)
            begin, stop = interval
            affected = [
                day
                for day in days
                if clipped_spans([(begin, stop)], *self._day_span(day))
            ]
            await worker._load_vacation_history(today, affected)
            self._merge_runtime_state(worker)
            changed = worker._retag_presence_days(today, affected)
            for day in affected:
                observations = worker._observations(day, worker.data)
                response["days"].append(
                    {
                        "day": day,
                        "before": self.data["day_log"].get(day, {}).get("daytype"),
                        "after": worker.data["day_log"].get(day, {}).get("daytype"),
                        "hours": {
                            path: [hour for hour, _, _ in observations[path]]
                            if day in changed
                            else []
                            for path in _PATHS
                        },
                    }
                )
            if not preview:
                if changed:
                    worker._aggregate_profiles(
                        cfg,
                        today,
                        days,
                        prior=self.data,
                        only_changed_bins=True,
                        save_absence_originals=True,
                    )
                if not worker.data["absence_entries"]:
                    worker.data["absence_bin_originals"].clear()
                await self._commit_working_copy(worker)
            return {**response, "correction_id": correction_id}

    def _aggregate_profiles(
        self,
        cfg: dict[str, Any],
        today: date,
        wanted_days: list[str],
        *,
        reclassified: dict[str, str] | None = None,
        prior: dict[str, Any] | None = None,
        only_changed_bins: bool = False,
        save_absence_originals: bool = False,
    ) -> None:
        day_types = {
            day: entry.get("daytype", DAY_TYPE_WEEKDAY)
            for day, entry in self.data["day_log"].items()
        }
        sources = self._sources()
        # Recency weighting (D-C7): the drift/season model.
        half_life = max(1.0, float(cfg[CONF_PROFILE_HALF_LIFE_DAYS]))
        weights = {
            day: 0.5 ** ((today - date.fromisoformat(day)).days / half_life)
            for day in self.data["daily_hours"]
        }

        coverage: dict[str, float] = {}
        for path in _PATHS:
            if not sources[path]["active"]:
                self.data["profiles"][path] = None
                self.data["samples"][path] = None
                coverage[path] = 0.0
                self.data["diagnostics"].setdefault("coverage_detail", {})[path] = (
                    self._coverage_detail(path, wanted_days, {}, 0.0, {})
                )
                continue
            per_day = {
                day: value[path]
                for day, value in self.data["daily_hours"].items()
                if day in wanted_days and value.get(path) is not None
            }
            if path == "ac" and (since := self.data.get("ac_valid_since")):
                boundary = _stored_datetime(since)
                per_day = {
                    day: [
                        value if self._hour_start(day, hour) >= boundary else None
                        for hour, value in enumerate(series)
                    ]
                    for day, series in per_day.items()
                }
            previous = self.data["profiles"].get(path)
            if previous and reclassified and prior:
                previous = self._without_misclassified_hours(
                    previous, reclassified, prior, path
                )
            bins, samples = aggregate_bins(
                per_day,
                day_types,
                _MIN_SAMPLES,
                # Damping and retained estimates remain valid for bins
                # that used correctly classified measurements.
                None if only_changed_bins else previous,
                LEARNING_RATE_LIMIT,
                _CLAMPS[path],
                weights=weights,
                durations={
                    day: values.get(
                        path,
                        local_hour_durations(
                            date.fromisoformat(day), dt_util.get_default_time_zone()
                        ),
                    )
                    for day, values in self.data["daily_durations"].items()
                },
            )
            if only_changed_bins and prior is not None:
                self._retain_unchanged_bins(
                    path, wanted_days, bins, samples, prior, save_absence_originals
                )
            self.data["profiles"][path] = bins
            self.data["samples"][path] = samples
            valid_hours = sum(
                self.data["daily_durations"]
                .get(day, {})
                .get(
                    path,
                    local_hour_durations(
                        date.fromisoformat(day), dt_util.get_default_time_zone()
                    ),
                )[hour]
                for day, series in per_day.items()
                for hour, value in enumerate(series)
                if value is not None
            )
            detail = self._coverage_detail(
                path, wanted_days, per_day, valid_hours, samples
            )
            coverage[path] = detail["window_occupancy"]
            self.data["diagnostics"].setdefault("coverage_detail", {})[path] = detail

        self.data["diagnostics"]["coverage"] = coverage

    def _observations(
        self, day: str, data: dict[str, Any]
    ) -> dict[str, list[tuple[int, float, float]]]:
        observations: dict[str, list[tuple[int, float, float]]] = {}
        since = data.get("ac_valid_since")
        boundary = _stored_datetime(since) if since else None
        for path in _PATHS:
            values = data["daily_hours"].get(day, {}).get(path) or []
            durations = data["daily_durations"].get(day, {}).get(path)
            if durations is None:
                durations = local_hour_durations(
                    date.fromisoformat(day), dt_util.get_default_time_zone()
                )
            observations[path] = [
                (hour, float(value), float(durations[hour]))
                for hour, value in enumerate(values)
                if value is not None
                and durations[hour] > 0
                and (
                    path != "ac"
                    or boundary is None
                    or self._hour_start(day, hour) >= boundary
                )
            ]
        return observations

    def _bin_observations(
        self, path: str, days: list[str], data: dict[str, Any]
    ) -> dict[tuple[str, int], list[tuple[str, float, float]]]:
        result: dict[tuple[str, int], list[tuple[str, float, float]]] = {}
        for day in days:
            tag = data["day_log"].get(day, {}).get("daytype", DAY_TYPE_WEEKDAY)
            for hour, value, duration in self._observations(day, data)[path]:
                result.setdefault((tag, hour), []).append((day, value, duration))
        return result

    def _retain_unchanged_bins(
        self,
        path: str,
        days: list[str],
        bins: Bins,
        samples: dict[str, list[int]],
        prior: dict[str, Any],
        save_absence_originals: bool,
    ) -> None:
        before = self._bin_observations(path, days, prior)
        after = self._bin_observations(path, days, self.data)
        previous = prior["profiles"][path]
        previous_samples = prior["samples"][path] or {}
        originals = self.data["absence_bin_originals"]
        for tag, estimates in bins.items():
            for hour in range(24):
                old = before.get((tag, hour), [])
                new = after.get((tag, hour), [])
                count = previous_samples.get(tag, [0] * 24)[hour]
                p50 = profile_value(previous, tag, hour)
                p80 = profile_value(previous, tag, hour, "p80")
                if old != new:
                    if not save_absence_originals:
                        continue
                    key = f"{path}/{tag}/{hour}"
                    old_digest = hashlib.sha256(json.dumps(old).encode()).hexdigest()
                    new_digest = hashlib.sha256(json.dumps(new).encode()).hexdigest()
                    markers = originals.setdefault(key, {})
                    markers[old_digest] = [p50, p80, count]
                    if new_digest not in markers:
                        continue
                    p50, p80, count = markers.pop(new_digest)
                estimates["p50"][hour] = p50
                estimates["p80"][hour] = p80
                samples[tag][hour] = count

    def _without_misclassified_hours(
        self,
        previous: Bins,
        reclassified: dict[str, str],
        prior: dict[str, Any],
        path: str,
    ) -> Bins:
        """Remove a bin's prior only when an old observation is being removed."""
        previous = deepcopy(previous)
        samples = prior["samples"].get(path) or {}
        since = prior.get("ac_valid_since") if path == "ac" else None
        boundary = _stored_datetime(since) if since else None
        for day in reclassified:
            old_type = prior["day_log"].get(day, {}).get("daytype", DAY_TYPE_WEEKDAY)
            series = prior["daily_hours"].get(day, {}).get(path)
            if series is None or old_type not in previous or old_type not in samples:
                continue
            durations = prior["daily_durations"].get(day, {}).get(path)
            if durations is None:
                durations = local_hour_durations(
                    date.fromisoformat(day), dt_util.get_default_time_zone()
                )
            for hour, value in enumerate(series):
                if (
                    value is not None
                    and durations[hour] > 0
                    and samples[old_type][hour] > 0
                    and (boundary is None or self._hour_start(day, hour) >= boundary)
                ):
                    for estimates in previous[old_type].values():
                        estimates[hour] = None
        return previous

    def _coverage_detail(
        self,
        path: str,
        days: list[str],
        actuals: dict[str, list],
        valid_hours: float,
        samples: dict,
    ) -> dict[str, Any]:
        """Separate the configured window from known source epochs and bin maturity."""
        zone = dt_util.get_default_time_zone()
        window_hours = sum(
            sum(local_hour_durations(date.fromisoformat(day), zone)) for day in days
        )
        epochs = self.data["configuration_epochs"]
        periods = []
        if self._sources()[path]["active"]:
            for index, epoch in enumerate(epochs):
                if epoch["sources"][path]["active"]:
                    periods.append(
                        (
                            dt_util.as_utc(_stored_datetime(epoch["start"])),
                            dt_util.as_utc(_stored_datetime(epochs[index + 1]["start"]))
                            if index + 1 < len(epochs)
                            else None,
                        )
                    )
            observed = [
                dt_util.as_utc(self._hour_start(day, hour))
                for day, values in actuals.items()
                for hour, value in enumerate(values)
                if value is not None
            ]
            # Preserved legacy measurements prove an earlier observation period;
            # an upgrade's first configuration epoch must not hide those samples.
            if observed and (
                not epochs
                or min(observed) < dt_util.as_utc(_stored_datetime(epochs[0]["start"]))
            ):
                periods.append(
                    (
                        min(observed),
                        dt_util.as_utc(_stored_datetime(epochs[0]["start"]))
                        if epochs
                        else None,
                    )
                )
        boundary = (
            _stored_datetime(self.data["ac_valid_since"])
            if path == "ac" and self.data.get("ac_valid_since")
            else None
        )
        eligible = excluded = 0.0
        reasons = self.data["diagnostics"].get("excluded_hours", {})
        for day in days:
            for hour, duration in enumerate(
                local_hour_durations(date.fromisoformat(day), zone)
            ):
                begin = dt_util.as_utc(self._hour_start(day, hour))
                end = begin + timedelta(hours=duration)
                value = (actuals.get(day) or [None] * 24)[hour]
                covered = value is not None or any(
                    begin >= start and (stop is None or end <= stop)
                    for start, stop in periods
                )
                if (
                    not duration
                    or not covered
                    or (boundary is not None and begin < dt_util.as_utc(boundary))
                ):
                    continue
                eligible += duration
                codes = reasons.get(day, {}).get(path, {}).get(str(hour), [])
                if value is None and any(
                    code not in {"measurement_missing", "historical_context_missing"}
                    for code in codes
                ):
                    excluded += duration
        maturity = {
            daytype: sum(
                count >= _MIN_SAMPLES[daytype] for count in samples.get(daytype, [])
            )
            for daytype in _MIN_SAMPLES
        }
        return {
            "window_occupancy": round(valid_hours / window_hours, 3)
            if window_hours
            else 0.0,
            "measurement_coverage": round(valid_hours / eligible, 3)
            if eligible
            else 0.0,
            "valid_hours": valid_hours,
            "eligible_hours": eligible,
            "window_hours": window_hours,
            "excluded_hours": excluded,
            "missing_hours": max(0.0, eligible - valid_hours - excluded),
            "mature_bins": sum(maturity.values()),
            "total_bins": 24 * len(_MIN_SAMPLES),
            "mature_bins_by_daytype": maturity,
        }

    def _validate_yesterday(
        self, today: date, day_types: dict[str, str], cfg: dict[str, Any]
    ) -> None:
        """Daily watchdog (D-C9): P50 forecast vs. cleaned actuals.

        Only archived forecasts qualify for the watchdog. A retrospective
        comparison is reported separately. A one-sided bias over
        LEARNING_BIAS_ALERT_DAYS days beyond LEARNING_BIAS_ALERT_SHARE of
        the mean load raises a repair issue instead of learning on silently
        (measuring-point / cleaning errors surface here).
        """
        yesterday = (today - timedelta(days=1)).isoformat()
        actuals = self.data["daily_hours"].get(yesterday) or {}
        dt_key = day_types.get(yesterday, DAY_TYPE_WEEKDAY)
        alert = False
        for path in _PATHS:
            series = actuals.get(path)
            bins = (self.data.get("profiles") or {}).get(path)
            if not series:
                continue
            if self.data["forecast_hours"].get(yesterday, {}).get(path):
                if (entry := self._recorded_validation(yesterday, path)) is not None:
                    self._store_validation(path, entry)
                    alert |= self._bias_alert(path)
                continue
            base_w = float(cfg.get(f"{path}_base_load_w", 50.0))
            variable_w = float(cfg.get(f"{path}_variable_load_w", 0.0))
            variable_start = int(cfg.get(f"{path}_variable_start_hour", 0))
            variable_end = int(cfg.get(f"{path}_variable_end_hour", 0))
            static_profile = LoadProfile(
                base_w=base_w,
                variable_w=variable_w,
                variable_start_hour=variable_start,
                variable_end_hour=variable_end,
            )
            pairs: list[tuple[float, float, float]] = []
            learned_hours = 0.0
            static_fallback_hours = 0.0
            durations = (
                self.data["daily_durations"]
                .get(yesterday, {})
                .get(
                    path,
                    local_hour_durations(
                        date.fromisoformat(yesterday), dt_util.get_default_time_zone()
                    ),
                )
            )
            for hour in range(min(24, len(series))):
                actual = series[hour]
                duration = durations[hour]
                if actual is None or duration <= 0:
                    continue
                forecast = profile_value(bins, dt_key, hour, "p50") if bins else None
                if forecast is None:
                    # Use the exact same static fallback as the coordinator,
                    # including absence suppression and windows crossing
                    # midnight. This reconstruction is never a forecast.
                    forecast = (
                        static_profile.base_w
                        if dt_key == DAY_TYPE_ABSENCE
                        else static_profile.power_w(hour)
                    )
                    static_fallback_hours += duration
                else:
                    learned_hours += duration
                pairs.append((float(forecast), float(actual), duration))
            if not pairs:
                continue
            hours = sum(duration for _, _, duration in pairs)
            bias = sum(p * duration - a for p, a, duration in pairs) / hours
            mae = sum(abs(p * duration - a) for p, a, duration in pairs) / hours
            self._store_validation(
                path,
                {
                    "day": yesterday,
                    "bias_w": round(bias, 1),
                    "mae_w": round(mae, 1),
                    "hours": hours,
                    "learned_hours": learned_hours,
                    "static_fallback_hours": static_fallback_hours,
                    "forecast_basis": "reconstructed",
                },
            )
        issue_id = f"learning_bias_{self.entry.entry_id}"
        if alert:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="learning_bias",
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    def _bias_alert(self, path: str) -> bool:
        entries = (self.data.get("validation") or {}).get(path) or []
        if len(entries) < LEARNING_BIAS_ALERT_DAYS:
            return False
        recent = entries[-LEARNING_BIAS_ALERT_DAYS:]
        values = [float(entry["bias_w"]) for entry in recent]
        # Old rows without energy are refreshed from archived pairs during
        # learning. Missing evidence cannot be replaced by the newest day.
        if any(
            type(row.get("actual_wh")) not in (int, float)
            or not 0 <= row["actual_wh"] < math.inf
            or type(row["hours"]) not in (int, float)
            or not 0 < row["hours"] <= 25
            for row in recent
        ):
            return False
        mean_load = sum(row["actual_wh"] for row in recent) / sum(
            row["hours"] for row in recent
        )
        threshold = LEARNING_BIAS_ALERT_SHARE * max(mean_load, 1.0)
        return all(v > threshold for v in values) or all(v < -threshold for v in values)

    async def _update_future_daytypes(self, cfg: dict[str, Any], today: date) -> None:
        """Holiday-aware day types for the horizon (§5.3).

        The workday sensor only shows ONE day, so upcoming days are asked
        via the workday.check_date action once per run and cached; on any
        failure the plain calendar rule applies (fail-safe).
        """
        workday_entity = cfg.get(CONF_WORKDAY_ENTITY)
        future: dict[str, str] = {}
        if workday_entity:
            for offset in range(4):
                day = today + timedelta(days=offset)
                try:
                    response = await self.hass.services.async_call(
                        "workday",
                        "check_date",
                        {
                            "entity_id": workday_entity,
                            "check_date": day.isoformat(),
                        },
                        blocking=True,
                        return_response=True,
                    )
                except Exception:  # noqa: BLE001 - calendar rule as fallback
                    _LOGGER.warning(
                        "workday.check_date failed; using the calendar rule"
                    )
                    future = {}
                    break
                workday_flag = _extract_bool(response)
                if workday_flag is None:
                    future = {}
                    break
                future[day.isoformat()] = (
                    DAY_TYPE_WEEKDAY if workday_flag else DAY_TYPE_WEEKEND
                )
        self.data["future_daytypes"] = future

    def planning_daytype(self, day: date) -> str:
        """Day type for a horizon day: workday cache, else calendar."""
        cached = (self.data.get("future_daytypes") or {}).get(day.isoformat())
        if cached in (DAY_TYPE_WEEKDAY, DAY_TYPE_WEEKEND):
            return cached
        return day_type(day, False)

    def _apply_source_binding(self, sources: dict[str, dict[str, Any]]) -> None:
        """Track current meters without rewriting historical consumption."""
        # Cached hours describe the physical consumption observed at that time.
        # Changing today's meter must not reinterpret yesterday's measurements.
        self.data["source_entities"] = {path: sources[path]["all"] for path in _PATHS}
        self.data["learned_sources"] = deepcopy(sources)

    def _cleaning_fingerprint(self, cfg: dict[str, Any]) -> str:
        """Effective attribution rules; changes apply prospectively only."""
        loads, appliances = self._subentries()
        parts: list[Any] = [
            _CLEANING_RULES_VERSION,
            self._sources(),
            cfg.get(CONF_WORKDAY_ENTITY),
            sorted(loads, key=str),
            sorted(appliances, key=str),
        ]
        parts.extend(
            cfg.get(key)
            for key in (
                CONF_SUPPORT_DC48_SWITCH,
                CONF_SUPPORT_DC48_POWER_W,
                CONF_INVERTER_LIMIT_ENTITY,
                CONF_SUPPORT_DC24_SWITCH,
                *(
                    key
                    for key in SUPPORT_POWER_ENTITY_KEYS
                    if key not in _ENERGY_KEYS.values()
                ),
                CONF_DCDC_SWITCH,
                # Gate attribution is also pinned to the hour's configuration.
                CONF_BATTERY_VOLTAGE_ENTITY,
                CONF_PSU48_OUTPUT_VOLTAGE_V,
            )
        )
        # Empty optional counter bindings preserve pre-upgrade fingerprints.
        parts.extend((key, cfg[key]) for key in _ENERGY_KEYS.values() if cfg.get(key))
        return repr(parts)

    def _capture_configuration(self, cfg: dict[str, Any]) -> bool:
        """Persist a bounded attribution timeline before any recorder work.

        Reloads observe changes even when recording is temporarily unavailable.
        Existing hours are immutable; snapshots only attribute missing hours.
        """
        fingerprint = self._cleaning_fingerprint(cfg)
        epochs = self.data["configuration_epochs"]
        now = dt_util.now()
        cutoff = now - timedelta(days=int(cfg[CONF_LEARNING_WINDOW_DAYS]))
        pruned = False
        while len(epochs) > 1 and _stored_datetime(epochs[1]["start"]) <= cutoff:
            epochs.pop(0)
            pruned = True
        # Earlier fingerprints did not include conversion parameters. Compare
        # the historical snapshot directly to avoid a spurious upgrade epoch.
        if (
            epochs
            and epochs[-1]["fingerprint"] == fingerprint
            and all(
                epochs[-1]["config"].get(key) == cfg.get(key)
                for params in _PSU_PARAMS.values()
                for key in params
            )
        ):
            if pruned:
                self._save()
            return False
        legacy = not epochs and bool(
            self.data.get("computed_at") or self.data["daily_hours"]
        )
        # A fresh installation can bootstrap its explicitly configured history.
        # An upgrade has no old configuration snapshot: never backfill it with
        # today's wiring, even when old recorder statistics still exist.
        start = (
            now
            if epochs or legacy
            else datetime.combine(
                now.date() - timedelta(days=int(cfg[CONF_LEARNING_WINDOW_DAYS])),
                datetime.min.time(),
                now.tzinfo,
            )
        )
        loads, appliances = self._subentries()
        epochs.append(
            {
                "start": start.isoformat(),
                "fingerprint": fingerprint,
                "config": deepcopy(cfg),
                "sources": self._sources(),
                "loads": loads,
                "appliances": appliances,
            }
        )
        if legacy and any(
            sub.subentry_type == SUBENTRY_TYPE_CASCADE
            for sub in self.entry.subentries.values()
        ):
            # We know the old cascade cleaning was unsound, but do not know
            # when its wiring changed. Preserve evidence; retire AC samples
            # from planning instead of inventing corrected historical loads.
            self.data["ac_valid_since"] = now.isoformat()
            self.data["profiles"]["ac"] = None
            self.data["samples"]["ac"] = None
        self._save()
        return True

    async def async_repair_history(self, since: date) -> None:
        """Explicit operator confirmation of unchanged wiring since a date.

        Only AC cleaning is repaired. Recorder measurements, older daily
        values, DC history and previously observed day types are retained.
        """
        async with self._lock:
            if self._closed:
                raise ValueError("Consumption history is unloading")
            now = dt_util.now()
            cfg = self._raw_config()
            earliest = now.date() - timedelta(days=int(cfg[CONF_LEARNING_WINDOW_DAYS]))
            if since < earliest or since >= now.date():
                raise ValueError(
                    "Start date must be within the current learning window"
                )
            if (
                not self._sources()["ac"]["active"]
                or "recorder" not in self.hass.config.components
            ):
                raise ValueError("AC measurement and Recorder must be available")
            worker = self._working_copy()
            await worker._repair_working_copy(since, cfg, now, self.data)
            await self._commit_working_copy(worker)

    async def _repair_working_copy(
        self, since: date, cfg: dict[str, Any], now: datetime, previous: dict[str, Any]
    ) -> None:
        previous_sources = self._learned_sources()
        self._capture_configuration(cfg)
        start = self._hour_start(since.isoformat(), 0)
        epoch = deepcopy(self.data["configuration_epochs"][-1])
        epoch["start"] = start.isoformat()
        self.data["configuration_epochs"] = [
            e
            for e in self.data["configuration_epochs"]
            if _stored_datetime(e["start"]) < start
        ] + [epoch]
        for day, values in self.data["daily_hours"].items():
            if day >= since.isoformat():
                values["ac"] = None
        if self.data.get("ac_valid_since"):
            self.data["ac_valid_since"] = min(
                start, _stored_datetime(self.data["ac_valid_since"])
            ).isoformat()
        # A correction must not be damped by the known-bad old bins.
        self.data["profiles"]["ac"] = None
        await self._run_learning_working_copy(repair_since=since)
        repaired = [
            value
            for day, values in self.data["daily_hours"].items()
            if day >= since.isoformat()
            for value in (values.get("ac") or [])
            if value is not None
        ]
        if not repaired:
            raise ValueError("No usable AC history in the selected period")
        # The action repairs AC only; do not change DC attribution or
        # historical DC profiles as a side effect of a manual rebuild.
        for key in ("daily_hours", "daily_durations"):
            for day, values in previous[key].items():
                replacement = self.data[key].setdefault(day, {})
                if day < since.isoformat():
                    self.data[key][day] = values
                elif "dc" in values:
                    replacement["dc"] = values["dc"]
        self.data["day_log"].update(previous["day_log"])
        if previous["profiles"]["dc"]:
            self.data["source_entities"]["dc"] = previous["source_entities"].get(
                "dc", []
            )
            self.data["learned_sources"]["dc"] = (previous_sources or {}).get("dc")
        self.data["profiles"]["dc"] = previous["profiles"]["dc"]
        self.data["samples"]["dc"] = previous["samples"]["dc"]
        self.data["validation"] = previous["validation"]
        self.data["reconstruction"] = previous["reconstruction"]
        for key in ("support_hours", "support_version"):
            self.data[key] = previous[key]
        # Keep the ordinary timeline. The explicit exception applies
        # only to this AC repair, not to future missing DC history.
        self.data["configuration_epochs"] = previous["configuration_epochs"] or [
            {**epoch, "start": now.isoformat()}
        ]

    @staticmethod
    def _hour_start(day: str, hour: int) -> datetime:
        return datetime.combine(
            date.fromisoformat(day),
            datetime.min.time(),
            dt_util.get_default_time_zone(),
        ).replace(hour=hour)

    async def _fetch_configuration_epochs(
        self,
        days: list[str],
        missing: dict[str, list[str]],
    ) -> None:
        epochs = self.data["configuration_epochs"]
        for index, epoch in enumerate(epochs):
            start = _stored_datetime(epoch["start"])
            end = (
                dt_util.parse_datetime(epochs[index + 1]["start"])
                if index + 1 < len(epochs)
                else None
            )
            selected = [
                day
                for day in days
                if self._hour_start(day, 0) + timedelta(days=1) > start
                and (end is None or self._hour_start(day, 0) < end)
            ]
            if not selected:
                continue
            cfg = {**epoch["config"], "_epoch": epoch, "_epoch_end": end}
            await self._fetch_days(cfg, epoch["sources"], selected, missing)

    # ------------------------------------------------------------------
    # History fetching & cleaning (D-C1/D-C2)
    # ------------------------------------------------------------------

    async def _recorder_job(self, job: Callable[[], Any]) -> Any:
        """Recorder executor job with a hard timeout (RECORDER_TIMEOUT_S).

        A hung recorder DB (worn SD card, locked SQLite file) would
        otherwise block the learning run forever — and with it self._lock,
        silently stalling every future nightly run. The timeout raises
        TimeoutError, which async_run_learning turns into a repair
        issue. Cancelling the await does not stop the executor thread, but
        it frees the run (and the lock).
        """
        recorder = get_instance(self.hass)
        return await asyncio.wait_for(
            recorder.async_add_executor_job(job), RECORDER_TIMEOUT_S
        )

    async def _fetch_days(
        self,
        cfg: dict[str, Any],
        sources: dict[str, dict[str, Any]],
        days: list[str],
        missing: dict[str, list[str]],
    ) -> None:
        tz = dt_util.get_default_time_zone()
        start_local = datetime.combine(
            date.fromisoformat(days[0]), datetime.min.time(), tz
        )
        end_local = datetime.combine(
            date.fromisoformat(days[-1]) + timedelta(days=1),
            datetime.min.time(),
            tz,
        )

        # --- Long-term statistics (measurement sources + power feedback) ---
        stat_ids: set[str] = set()
        for path in _PATHS:
            if sources[path]["active"]:
                stat_ids.update(sources[path]["all"])
        epoch = cfg["_epoch"]
        loads, appliances = epoch["loads"], epoch["appliances"]
        for load in loads:
            if load["in_house"] and load["power_entity"]:
                stat_ids.add(load["power_entity"])
        for appliance in appliances:
            stat_ids.add(appliance["detection_entity"])
        appliance_counters = {
            entity
            for appliance in appliances
            if (entity := appliance.get("energy_entity"))
            # A counter must describe one appliance, without repeating
            # a household, support or separately modelled load meter.
            and entity not in stat_ids
            and sum(item.get("energy_entity") == entity for item in appliances) == 1
            and entity not in (cfg.get(key) for key in SUPPORT_POWER_ENTITY_KEYS)
        }
        stat_ids.update(appliance_counters)
        stat_ids.update(cfg[key] for key in SUPPORT_POWER_ENTITY_KEYS if cfg.get(key))
        # Battery voltage is fetched (when configured) as the 48 V gate signal:
        # the PSU self-gates above its output voltage, so its energy is
        # attributed by the hour's LTS min/max voltage (Rev. 4, §9).
        voltage_entity = cfg.get(CONF_BATTERY_VOLTAGE_ENTITY)
        if voltage_entity:
            stat_ids.add(voltage_entity)

        metadata = await self._recorder_job(
            lambda: list_statistic_ids(self.hass, stat_ids)
        )
        meta_by_id = {item["statistic_id"]: item for item in metadata}
        self._report_missing_statistics(sources, meta_by_id, loads)

        available = stat_ids & set(meta_by_id)
        stats: dict[str, list[dict[str, Any]]] = {}
        if available:
            stats = await self._recorder_job(
                lambda: statistics_during_period(
                    self.hass,
                    dt_util.as_utc(start_local),
                    dt_util.as_utc(end_local),
                    available,
                    "hour",
                    {"energy": "kWh", "power": "W"},
                    {"mean", "min", "max", "change", "sum", "state", "last_reset"},
                )
            )
        # A lone reading before the window must not suppress a load's
        # switch fallback or an appliance's state history. Dedicated counters
        # need a preceding physical hour to establish their first delta.
        counters = {
            cfg[k] for k in _ENERGY_KEYS.values() if cfg.get(k) in stats
        } | appliance_counters
        prior: dict[str, list[dict[str, Any]]] = {}
        if counters:
            prior = await self._recorder_job(
                lambda: statistics_during_period(
                    self.hass,
                    dt_util.as_utc(start_local) - timedelta(hours=1),
                    dt_util.as_utc(start_local),
                    counters,
                    "hour",
                    {"energy": "kWh"},
                    {"sum", "state", "last_reset"},
                )
            )
        # Keep household balance semantics independent of PSU assignments.
        hour_maps = {
            entity_id: _rows_to_hour_map(
                rows, meta_by_id.get(entity_id), household=True
            )
            for entity_id, rows in stats.items()
        }
        psu_maps = hour_maps.copy()
        epoch_start = _stored_datetime(epoch["start"])
        appliance_energy = {
            entity: _rows_to_hour_map(
                [
                    row
                    for stamp, row in _physical_rows(
                        [*prior.get(entity, []), *stats[entity]]
                    ).items()
                    if stamp >= epoch_start.timestamp()
                ],
                meta_by_id[entity],
                require_state_agreement=True,
            )
            for entity in appliance_counters & stats.keys()
            if meta_by_id[entity].get("has_sum")
            and compatible_meter(meta_by_id[entity], energy=True)
        }
        conflicts = conflicting_meters(cfg)
        # Recorder returns the requested W/kWh, regardless of the native
        # unit in metadata. Reject a wrong quantity before using any row.
        for key in SUPPORT_POWER_ENTITY_KEYS:
            if not (entity := cfg.get(key)):
                continue
            meta = meta_by_id.get(entity)
            energy = key in _ENERGY_KEYS.values()
            if (
                entity in conflicts
                or not meta
                or bool(meta.get("has_sum")) != energy
                or not compatible_meter(meta, energy=energy)
            ):
                psu_maps.pop(entity, None)
            elif not energy:
                psu_maps[entity] = _rows_to_hour_map(stats.get(entity, []), meta)
        for rail, key in _ENERGY_KEYS.items():
            if (entity := cfg.get(key)) in psu_maps:
                power = cfg.get(_INPUT_KEYS[rail])
                psu_maps[entity] = _rows_to_hour_map(
                    [*prior.get(entity, []), *stats[entity]],
                    meta_by_id[entity],
                    fallback=stats.get(power, []) if power in psu_maps else [],
                )
        # Hourly min/max of the battery voltage (gauge): a DST-folded local hour
        # takes the min-of-mins and max-of-maxes. Used to gate 48 V PSU energy
        # attribution (Rev. 4, §9).
        voltage_minmax = (
            _rows_to_minmax_map(stats.get(voltage_entity, []))
            if voltage_entity in available
            else {}
        )

        # One fold above the threshold cannot establish gating for both
        # occurrences of a repeated local hour. Require complete min/max rows.
        voltage_coverage = (
            _rows_to_hour_map(
                [
                    {"start": row.get("start"), "mean": row["min"]}
                    for row in stats.get(voltage_entity, [])
                    if row.get("min") is not None and row.get("max") is not None
                ],
                None,
            )
            if voltage_entity
            else HourMap()
        )

        # --- Switch/state histories (on-fractions) ---
        switch_specs: list[tuple[str, Callable[[str], bool]]] = []
        for load in loads:
            # Nominal-power fallback whenever there is no usable power
            # feedback (no power_entity, or one without statistics).
            if (
                load["in_house"]
                and load["control_switch"]
                and load["power_entity"] not in hour_maps
            ):
                switch_specs.append((load["control_switch"], _is_on))
        for key in (CONF_SUPPORT_DC48_SWITCH, CONF_SUPPORT_DC24_SWITCH):
            if cfg.get(key):
                switch_specs.append((cfg[key], _is_on))
        if cfg.get(CONF_DCDC_SWITCH):
            # Inverted: the DC/DC converter is ON in normal operation; its
            # OFF phase means the 24 V rail is fed past the measuring point.
            switch_specs.append((cfg[CONF_DCDC_SWITCH], _is_off))
        vacation_entity = self._vacation_entity_id()
        if vacation_entity:
            switch_specs.append((vacation_entity, _is_on))
        workday_entity = cfg.get(CONF_WORKDAY_ENTITY)
        if workday_entity:
            # Workday sensor: on = workday; its OFF share tags holidays.
            switch_specs.append((workday_entity, _is_off))

        # Coverage rule (D-C2): hours before an entity's first recorded
        # state are UNKNOWN, not "off" — they must never be cleaned with 0.
        fractions: dict[str, dict[tuple[str, int], float]] = {}
        coverage_start: dict[str, datetime | None] = {}
        unknown_fractions: dict[str, dict[tuple[str, int], float]] = {}
        support_switches = {
            cfg.get(key)
            for key in (
                CONF_SUPPORT_DC24_SWITCH,
                CONF_SUPPORT_DC48_SWITCH,
                CONF_DCDC_SWITCH,
            )
        }

        recorder_vacation: list[Span] = []
        for entity_id, predicate in switch_specs:
            changes, first_known = await self._state_changes(
                entity_id,
                start_local,
                end_local,
                predicate,
                confirmed=entity_id in support_switches,
            )
            fractions[entity_id] = on_fractions(
                [(at, value is True) for at, value in changes], start_local, end_local
            )
            unknown_fractions[entity_id] = on_fractions(
                [(at, value is None) for at, value in changes], start_local, end_local
            )
            coverage_start[entity_id] = first_known
            if entity_id == vacation_entity:
                recorder_vacation = on_spans(changes, start_local, end_local)

        # --- Day tagging (D-C4, holidays §5.3) ---
        holiday_fr = fractions.get(workday_entity or "", {})
        for day in days:
            spans = self._record_vacation_day(day, recorder_vacation)
            vacation_hours = sum(end - start for start, end in spans) / 3600
            vacation = vacation_hours >= LEARNING_VACATION_MIN_HOURS
            daytype = day_type(date.fromisoformat(day), vacation)
            if not vacation and daytype == DAY_TYPE_WEEKDAY and workday_entity:
                holiday_hours = sum(
                    holiday_fr.get((day, hour), 0.0) for hour in range(24)
                )
                if holiday_hours >= LEARNING_HOLIDAY_MIN_HOURS:
                    daytype = DAY_TYPE_WEEKEND  # holiday counts as weekend
            self.data["day_log"].setdefault(
                day,
                {
                    "daytype": daytype,
                    "vacation": vacation,
                },
            )

        # --- Support-path corrections & exclusions (D-C2 step 3) ---
        # Active support paths SHIFT power between the paths instead of
        # invalidating them (winter can run on grid PSUs for months):
        #   48 V PSU: draws its configured power from the house AC net and
        #     injects it into the battery bus -> AC minus, DC plus.
        #   24 V PSU (DC/DC off): the whole 24 V rail moves from the DC to
        #     the AC measurement -> shifted back exactly via the PSU's
        #     power sensor; without that sensor the hour stays unlearnable.
        # Only unresolvable states (unmeasured PSU feed, dead rail,
        # uncovered switch history) still exclude the hour.
        appliance_series = (
            await self._appliance_subtractions(
                appliances,
                days,
                start_local,
                end_local,
                hour_maps,
                {
                    entity
                    for entity, meta in meta_by_id.items()
                    if not meta.get("has_sum") and compatible_meter(meta)
                },
                appliance_energy,
                epoch_start,
            )
            if missing["ac"]
            else {}
        )
        negatives = 0
        for day in days:
            durations = local_hour_durations(date.fromisoformat(day), tz)
            day_value = self.data["daily_hours"].setdefault(
                day, {"ac": None, "dc": None}
            )
            day_durations = self.data["daily_durations"].setdefault(day, {})
            start = dt_util.as_utc(_stored_datetime(epoch["start"]))
            end = cfg["_epoch_end"]
            valid_hours = {
                hour
                for hour in range(24)
                if dt_util.as_utc(self._hour_start(day, hour)) >= start
                and (
                    end is None
                    or dt_util.as_utc(self._hour_start(day, hour))
                    + timedelta(hours=durations[hour])
                    <= dt_util.as_utc(end)
                )
            }
            psu48_legacy = self._psu48_series(
                day, cfg, fractions, coverage_start, tz, voltage_minmax
            )
            meters = {
                key: self._psu_meter_series(
                    day, cfg, key, switch, psu_maps, fractions, coverage_start, tz
                )
                for key, switch in (
                    (CONF_SUPPORT_DC24_POWER_ENTITY, CONF_SUPPORT_DC24_SWITCH),
                    (CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY, CONF_SUPPORT_DC24_SWITCH),
                    (CONF_SUPPORT_DC48_POWER_ENTITY, CONF_SUPPORT_DC48_SWITCH),
                    (CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY, CONF_SUPPORT_DC48_SWITCH),
                )
            }
            # A required cleaning source that went unavailable after its first
            # row is not evidence of an inactive device. Drop every affected hour.
            unknown_by_entity = {
                entity: {hour for hour in range(24) if values.get((day, hour), 0.0) > 0}
                for entity, values in unknown_fractions.items()
                if entity not in (vacation_entity, workday_entity)
            }
            if day in missing.get("support", []):
                self._record_support_day(
                    day,
                    valid_hours,
                    durations,
                    cfg,
                    sources["dc"],
                    psu_maps,
                    fractions,
                    coverage_start,
                    unknown_by_entity,
                    tz,
                    {
                        h
                        for h in valid_hours
                        if voltage_coverage.durations.get((day, h)) == durations[h]
                        and voltage_minmax[(day, h)][0]
                        > cfg.get(CONF_PSU48_OUTPUT_VOLTAGE_V, math.inf)
                    },
                )
            appliances_today = appliance_series.get(day, [])
            appliance_excluded = {
                hour
                for values in appliances_today
                for hour, value in enumerate(values)
                if value is None
            }
            reasons = self.data["diagnostics"].setdefault("excluded_hours", {})
            day_reasons = reasons.setdefault(day, {})
            for path in _PATHS:
                if day not in missing[path]:
                    continue
                load_series = self._load_series(day, sources[path], hour_maps)
                p24_series = (
                    meters[CONF_SUPPORT_DC24_POWER_ENTITY]
                    if path == "ac"
                    else meters[CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY]
                    if cfg.get(CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY)
                    # Preserve the legacy W correction without promoting
                    # the newly configured AC counter to measured DC output.
                    else self._psu_meter_series(
                        day,
                        cfg,
                        CONF_SUPPORT_DC24_POWER_ENTITY,
                        CONF_SUPPORT_DC24_SWITCH,
                        psu_maps,
                        fractions,
                        coverage_start,
                        tz,
                        include_counter=False,
                    )
                )
                psu48_key = (
                    CONF_SUPPORT_DC48_POWER_ENTITY
                    if path == "ac"
                    else CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY
                )
                psu48_draw = (
                    meters[psu48_key] if meters[psu48_key] is not None else psu48_legacy
                )
                unknown_hours = set().union(
                    *(
                        hours
                        for entity, hours in unknown_by_entity.items()
                        if path == "ac" or entity in support_switches
                    )
                )
                support_excluded = (
                    self._unresolvable_support_hours(
                        day, cfg, fractions, coverage_start, tz, p24_series is not None
                    )
                    | unknown_hours
                )
                subtract: list[list[float | None]] = []
                excluded = support_excluded
                if path == "ac":
                    subtract = self._subtractions(
                        day, loads, hour_maps, fractions, coverage_start, tz
                    )
                    subtract.extend(appliances_today)
                    if psu48_draw is not None:
                        subtract.append(psu48_draw)
                    if p24_series is not None:
                        subtract.append([value for value in p24_series])
                    excluded = support_excluded | appliance_excluded
                else:
                    # DC additions = negative subtractions (clean_day sums).
                    if psu48_draw is not None:
                        subtract.append([None if v is None else -v for v in psu48_draw])
                    if p24_series is not None:
                        subtract.append([None if v is None else -v for v in p24_series])
                cleaned, day_negatives = clean_day(
                    load_series,
                    subtract,
                    excluded | (set(range(24)) - valid_hours),
                    _CLAMPS[path],
                    LEARNING_NEGATIVE_RESIDUAL_WH,
                    durations=durations,
                )
                negatives += day_negatives
                series = day_value[path]
                if series is None:
                    series = day_value[path] = [None] * 24
                day_durations[path] = durations.copy()
                path_reasons = day_reasons.setdefault(path, {})
                for hour in valid_hours:
                    if series[hour] is not None:
                        continue
                    series[hour] = cleaned[hour]
                    codes = []
                    if load_series[hour] is None:
                        complete = all(
                            hour_maps.get(entity, HourMap()).get((day, hour))
                            is not None
                            for entity in sources[path]["all"]
                        )
                        codes.append(
                            "negative_balance" if complete else "measurement_missing"
                        )
                    if hour in unknown_hours:
                        codes.append("state_unavailable")
                    if hour in support_excluded - unknown_hours:
                        codes.append("support_unresolved")
                    if path == "ac" and hour in appliance_excluded:
                        codes.append("appliance_unresolved")
                    if psu48_draw is not None and psu48_draw[hour] is None:
                        codes.append("psu48_unresolved")
                    if any(values[hour] is None for values in subtract) and not codes:
                        codes.append("subtraction_missing")
                    if codes:
                        path_reasons[str(hour)] = codes
                    else:
                        path_reasons.pop(str(hour), None)

        self.data["diagnostics"]["negative_residuals"] = (
            int(self.data["diagnostics"].get("negative_residuals", 0)) + negatives
        )

    def _support_diagnostics(self) -> tuple[dict[str, Any], dict[str, Any]]:
        """Only use observations from the current uninterrupted meter binding."""
        instant = dt_util.now()
        now = instant.date()
        stale_before = dt_util.as_utc(instant) - timedelta(
            hours=_MEASUREMENT_STALE_HOURS
        )
        cfg = self._raw_config()
        epochs = self.data["configuration_epochs"]
        cutoffs: dict[str, datetime] = {}
        bindings: dict[str, tuple[str, ...]] = {
            rail: (key, _ENERGY_KEYS[rail], _SWITCH_KEYS[rail])
            for rail, key in _INPUT_KEYS.items()
        }
        bindings["24"] = (*bindings["24"], CONF_DCDC_SWITCH)
        dc_source = self._sources()["dc"]
        for path, keys in {
            **bindings,
            "dc": (
                *SUPPORT_POWER_ENTITY_KEYS,
                *_SWITCH_KEYS.values(),
                CONF_DCDC_SWITCH,
                CONF_BATTERY_VOLTAGE_ENTITY,
                *_PSU_PARAMS["24"],
                *_PSU_PARAMS["48"],
            ),
        }.items():
            for epoch in reversed(epochs):
                if any(epoch["config"].get(k) != cfg.get(k) for k in keys) or (
                    path == "dc" and epoch["sources"]["dc"] != dc_source
                ):
                    break
                cutoffs[path] = _stored_datetime(epoch["start"])

        psu: dict[str, Any] = {
            rail: {"hours": 0.0, "ac_wh": 0.0, "on_hours": 0.0, "stale": True}
            for rail in _INPUT_KEYS
        }
        bins: dict[str, list[list[float]]] = {
            rail: [[] for _ in range(24)] for rail in psu
        }
        exposure = {rail: [0.0] * 24 for rail in psu}
        dc_wh = [0.0] * 24
        dc_hours = [0.0] * 24
        missing_eta = 0.0
        last = None
        stale = True
        for day, rows in sorted(self.data["support_hours"].items()):
            if not 1 <= (now - date.fromisoformat(day)).days <= _GAP_RETRY_DAYS:
                continue
            for hour, duration in enumerate(rows["duration"]):
                if not duration:
                    continue
                at = self._hour_start(day, hour)
                end = dt_util.as_utc(at) + timedelta(hours=duration)
                for rail, totals in psu.items():
                    energy = rows[rail][hour]
                    if energy is None or rail not in cutoffs or at < cutoffs[rail]:
                        continue
                    totals["hours"] += duration
                    totals["ac_wh"] += energy
                    # A short switching edge can turn a standby component
                    # into arbitrarily high W. Only learn a rate from at
                    # least half an hour of observed operation.
                    on = rows["on" + rail][hour]
                    if on is not None and on >= 0.5:
                        totals["on_hours"] += on
                        totals["stale"] = end <= stale_before
                        exposure[rail][hour] += on
                        bins[rail][hour].append(energy / on)
                if (
                    "dc" in cutoffs
                    and at >= cutoffs["dc"]
                    and rows["missing_eta"][hour]
                ):
                    missing_eta += duration
                if (
                    "dc" in cutoffs
                    and at >= cutoffs["dc"]
                    and (estimate := rows["dc"][hour]) is not None
                ):
                    dc_wh[hour] += estimate
                    dc_hours[hour] += duration
                    last = at.isoformat()
                    stale = end <= stale_before
        for rail, totals in psu.items():
            samples = [value for values in bins[rail] for value in values]
            totals["on_w"] = median(samples) if samples else None
            totals["on_w_by_hour"] = [
                median(values) if exposure[rail][hour] >= 3 else None
                for hour, values in enumerate(bins[rail])
            ]
        hours = sum(dc_hours)
        return psu, {
            "hours": hours,
            "last_usable_at": last,
            "stale": stale,
            "missing_efficiency_hours": missing_eta,
            "mean_w": sum(dc_wh) / hours if hours else None,
            "mean_w_by_hour": [
                wh / duration if duration else None
                for wh, duration in zip(dc_wh, dc_hours, strict=True)
            ],
        }

    def _record_support_day(
        self,
        day: str,
        valid_hours: set[int],
        durations: list[float],
        cfg: dict[str, Any],
        source: dict[str, Any],
        hour_maps: dict[str, HourMap],
        fractions: dict[str, dict[tuple[str, int], float]],
        coverage_start: dict[str, datetime | None],
        unknown: dict[str, set[int]],
        tz: tzinfo,
        gated_hours: set[int],
    ) -> None:
        """Learn AC intake independently; never put inferred delivery into DC bins."""
        rows = self.data["support_hours"].setdefault(
            day, {name: [None] * 24 for name in _SUPPORT_SERIES}
        )
        series = {
            entity: _day_series(hour_maps.get(entity, HourMap()), day)
            for entity in (
                *source["all"],
                *(cfg.get(k) for k in SUPPORT_POWER_ENTITY_KEYS),
            )
            if entity
        }
        switches = [
            cfg[k] for k in (*_SWITCH_KEYS.values(), CONF_DCDC_SWITCH) if cfg.get(k)
        ]
        meters = [cfg[k] for k in SUPPORT_POWER_ENTITY_KEYS if cfg.get(k)]
        unambiguous = len(set(meters + source["all"])) == len(meters) + len(
            source["all"]
        ) and len(set(switches)) == len(switches)

        def known(entity: str, hour: int) -> bool:
            return _hour_covered(coverage_start.get(entity), day, hour, tz) and (
                hour not in unknown.get(entity, set())
            )

        for hour in valid_hours:
            duration = durations[hour]
            if not duration:
                continue
            rows["duration"][hour] = duration
            switch24 = cfg.get(CONF_SUPPORT_DC24_SWITCH) or ""
            dcdc = cfg.get(CONF_DCDC_SWITCH) or ""
            on24 = fractions.get(switch24, {}).get((day, hour), 0.0)
            off = fractions.get(dcdc, {}).get((day, hour), 0.0)
            for rail, key in _INPUT_KEYS.items():
                wh = next(
                    (
                        sample
                        for k in (_ENERGY_KEYS[rail], key)
                        if (meter := cfg.get(k))
                        and meters.count(meter) == 1
                        and (sample := series[meter][hour]) is not None
                        and sample >= 0
                    ),
                    None,
                )
                if wh is None:
                    continue
                # Preserve actual OFF readings, including standby. A missing
                # meter row remains missing even if the relay was off.
                if rows[rail][hour] is None:
                    rows[rail][hour] = wh
                switch = cfg.get(_SWITCH_KEYS[rail])
                # With both 24 V sources energized, AC standby cannot teach
                # us the draw of the PSU supplying the rail on its own.
                if (
                    rail == "24"
                    and dcdc
                    and on24
                    and (not known(dcdc, hour) or off != duration)
                ):
                    continue
                if switch and known(switch, hour) and rows["on" + rail][hour] is None:
                    rows["on" + rail][hour] = fractions[switch].get((day, hour), 0.0)
            if (
                rows["dc"][hour] is not None
                or not source["active"]
                or not unambiguous
                or cfg.get(CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY)
                or not rows["on48"][hour]
                or not all(known(switch, hour) for switch in switches)
                or any(series[meter][hour] is None for meter in source["all"])
            ):
                continue
            # A signed raw balance can go negative when the PSU charges the
            # battery. Reject negative residuals only AFTER adding delivery.
            raw = sum(
                (-value if m in source["out"] else value)
                for m in source["all"]
                if (value := series[m][hour]) is not None
            )
            # Equal partial shares cannot prove that the relay and converter
            # were complementary. Require a stable 24 V supply topology.
            if (dcdc and (on24 != off or off not in (0, duration))) or (
                not on24 and rows["24"][hour]
            ):
                continue
            total = raw
            for rail in ("48", "24") if on24 else ("48",):
                if rail == "24" and (
                    output := cfg.get(CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY)
                ):
                    value = series[output][hour]
                    if value is None or value < 0:
                        break
                    total += value
                    continue
                intake = rows[rail][hour]
                if intake is None:
                    break
                if rail == "48" and hour in gated_hours:
                    # An energized but gated PSU may still draw AC standby.
                    continue
                eta_key, voltage_key, current_key = _PSU_PARAMS[rail]
                eta = cfg.get(eta_key)
                if not isinstance(eta, (int, float)) or not 0 < eta <= 1:
                    rows["missing_eta"][hour] = 1.0
                    break
                delivery = intake * eta
                current = cfg.get(current_key, 0)
                if current:
                    voltage = cfg.get(voltage_key)
                    if (
                        not isinstance(voltage, (float, int))
                        or voltage <= 0
                        or current < 0
                    ):
                        break
                    delivery = min(
                        delivery,
                        current
                        * voltage
                        * (on24 if rail == "24" else rows["on48"][hour]),
                    )
                total += delivery
            else:
                if 0 <= total <= LEARNING_CLAMP_DC_W * duration:
                    rows["dc"][hour] = total

    def _psu_meter_series(
        self,
        day: str,
        cfg: dict[str, Any],
        key: str,
        switch_key: str,
        hour_maps: dict[str, HourMap],
        fractions: dict[str, dict[tuple[str, int], float]],
        coverage_start: dict[str, datetime | None],
        tz: tzinfo,
        *,
        include_counter: bool = True,
    ) -> list[float | None] | None:
        """Measured intake/output Wh; missing ON measurements remain unknown.

        A confirmed whole-hour OFF proves zero without a meter sample. An
        accepted service or a partial ON hour cannot provide that evidence.
        """
        entity = cfg.get(key)
        counter = next(
            (
                cfg.get(_ENERGY_KEYS[rail])
                for rail, power_key in _INPUT_KEYS.items()
                if include_counter and key == power_key
            ),
            None,
        )
        if not entity and not counter:
            return None
        values = _day_series(hour_maps.get(entity or "", HourMap()), day)
        if counter:
            for hour, energy in enumerate(
                _day_series(hour_maps.get(counter, HourMap()), day)
            ):
                if energy is not None and energy >= 0:
                    values[hour] = energy
        switch = cfg.get(switch_key)
        for hour, value in enumerate(values):
            if value is not None and value < 0:
                values[hour] = None
            if (
                switch
                and _hour_covered(coverage_start.get(switch), day, hour, tz)
                and fractions.get(switch, {}).get((day, hour), 0.0) <= 0
            ):
                values[hour] = 0.0
        return values

    def _psu48_series(
        self,
        day: str,
        cfg: dict[str, Any],
        fractions: dict[str, dict[tuple[str, int], float]],
        coverage_start: dict[str, datetime | None],
        tz: tzinfo,
        voltage_minmax: dict[tuple[str, int], tuple[float, float]] | None = None,
    ) -> list[float | None] | None:
        """48 V PSU energy per hour: configured power x switch on-fraction.

        Subtracted from the AC measurement (PSU draw) and added to the DC
        measurement (injection into the battery bus). Gate-aware via the hour's
        LTS min/max battery voltage (Rev. 4, docs/DC_TOPOLOGY.md §9): the real
        PSU self-gates above its output voltage, so
          - ``max < U_thr``  => the bus stayed below the threshold all hour
                                => full delivery (power x on-fraction);
          - ``min > U_thr``  => the bus stayed above it all hour => ~0 delivered;
          - otherwise         => the clamp regime (bus crossed the threshold, the
                                PSU delivered exactly the bus load) cannot be
                                cleanly attributed => the hour is EXCLUDED (None).
        Attributing full nameplate in the gated/clamp regimes would over-correct
        the learned AC/DC split. Without a voltage signal the flat approximation
        (power x on-fraction) is kept. None = hour dropped (uncovered switch
        history, or the clamp regime).
        """
        switch = cfg.get(CONF_SUPPORT_DC48_SWITCH)
        if not switch:
            return None
        on_fr = fractions.get(switch, {})
        covered_from = coverage_start.get(switch)
        power = float(cfg.get(CONF_SUPPORT_DC48_POWER_W, 60.0))
        threshold_v = float(cfg.get(CONF_PSU48_OUTPUT_VOLTAGE_V, 49.56))
        vminmax = voltage_minmax or {}

        def _hour(hour: int) -> float | None:
            if not _hour_covered(covered_from, day, hour, tz):
                return None
            on = on_fr.get((day, hour), 0.0)
            if on <= 0.0:
                return 0.0  # PSU off this hour: nothing to attribute, learnable
            minmax = vminmax.get((day, hour))
            if cfg.get(CONF_INVERTER_LIMIT_ENTITY):
                # Coordinated operation can current-limit, regulate, or charge.
                # Switch state and an hourly voltage envelope cannot determine
                # its energy: learn only provably gated/off hours (R6).
                return 0.0 if minmax is not None and minmax[0] > threshold_v else None
            if minmax is None:
                return power * on  # no voltage signal: flat approximation
            vmin, vmax = minmax
            if vmax < threshold_v:
                return power * on  # bus below threshold all hour: full delivery
            if vmin > threshold_v:
                return 0.0  # bus above threshold all hour: gated off
            return None  # clamp regime: exclude the hour rather than classify

        return [_hour(hour) for hour in range(24)]

    def _unresolvable_support_hours(
        self,
        day: str,
        cfg: dict[str, Any],
        fractions: dict[str, dict[tuple[str, int], float]],
        coverage_start: dict[str, datetime | None],
        tz: tzinfo,
        p24_measured: bool,
    ) -> set[int]:
        """Hours where the 24 V rail state cannot be resolved (D-C2 step 3).

        Unlearnable on both paths: PSU-fed rail without a PSU power sensor
        (the DC->AC shift is unknown), a dead rail (DC/DC off without PSU),
        or uncovered switch history. With a measured PSU the corrections
        handle everything and nothing is excluded here.
        """
        dc24_switch = cfg.get(CONF_SUPPORT_DC24_SWITCH)
        dcdc_switch = cfg.get(CONF_DCDC_SWITCH)
        if not dc24_switch and not dcdc_switch:
            return set()
        f24 = fractions.get(dc24_switch or "", {})
        f_off = fractions.get(dcdc_switch or "", {})
        excluded: set[int] = set()
        for hour in range(24):
            for entity in (dc24_switch, dcdc_switch):
                if entity and not _hour_covered(
                    coverage_start.get(entity), day, hour, tz
                ):
                    excluded.add(hour)
                    break
            if hour in excluded:
                continue
            off = f_off.get((day, hour), 0.0) if dcdc_switch else 0.0
            on24 = f24.get((day, hour), 0.0) if dc24_switch else 0.0
            if dcdc_switch and off > on24 + 1e-9:
                excluded.add(hour)  # rail (partly) dead: abnormal state
                continue
            psu_feeding = min(on24, off) if dcdc_switch else on24
            if psu_feeding > 0.0 and not p24_measured:
                excluded.add(hour)  # unmeasured DC->AC shift
        return excluded

    def _load_series(
        self,
        day: str,
        source: dict[str, Any],
        hour_maps: dict[str, HourMap],
    ) -> list[float | None]:
        if source["direct"]:
            return _day_series(hour_maps.get(source["direct"], HourMap()), day)
        inflows = [
            _day_series(hour_maps.get(entity, HourMap()), day)
            for entity in source["in"]
        ]
        outflows = [
            _day_series(hour_maps.get(entity, HourMap()), day)
            for entity in source["out"]
        ]
        return balance_day(inflows, outflows)

    async def _appliance_subtractions(
        self,
        appliances: list[dict[str, Any]],
        days: list[str],
        start: datetime,
        end: datetime,
        hour_maps: dict[str, HourMap],
        power_statistics: set[str],
        energy_maps: dict[str, HourMap],
        epoch_start: datetime,
    ) -> dict[str, list[list[float | None]]]:
        """Subtract measured energy or use an explicitly witnessed full idle/off hour."""
        result: dict[str, list[list[float | None]]] = {day: [] for day in days}
        for appliance in appliances:
            entity = appliance["detection_entity"]
            phase = appliance.get("phase_entity")
            power = appliance.get("power_entity")
            switch = appliance.get("supply_switch")
            offline_mode = (
                appliance.get("offline_when_off")
                and not switch
                and not appliance.get("suspend_on_missing")
            )
            energy_entity = appliance.get("energy_entity")
            counter = energy_maps.get(energy_entity) if energy_entity else None
            guarded = bool(
                switch
                or appliance.get("suspend_on_missing")
                or offline_mode
                or energy_entity
            )
            if not guarded and entity in hour_maps:
                # Historical opt-in contract for statistics-backed household
                # devices that go offline when idle (operator rule 2026-07-04).
                # Existing bindings and earlier epochs retain their cleaning.
                for day in days:
                    result[day].append(
                        [
                            value
                            for value in _day_series_zero_filled(hour_maps[entity], day)
                        ]
                    )
                continue
            metered = guarded and (bool(power) or entity in power_statistics)
            history_start = (
                max(
                    dt_util.as_utc(epoch_start),
                    dt_util.as_utc(start) - timedelta(days=_GAP_RETRY_DAYS),
                )
                if switch
                else start
            )
            changes, _ = await self._state_changes(
                entity,
                history_start,
                end,
                _positive_power
                if metered
                else _running_predicate(
                    None if guarded else appliance["power_threshold_w"]
                ),
                confirmed=True,
                valid_power=bool(power),
                recorded_only=bool(switch),
            )
            switch_changes: list[tuple[datetime, bool | None]] = []
            if switch:
                switch_changes, _ = await self._state_changes(
                    switch, history_start, end, _is_off, confirmed=True
                )
            off_spans = on_spans(switch_changes, start, end)
            off = _span_hours(off_spans, start, end)
            # A pre-switch reading cannot prove consumption after power returns.
            measurement_changes: list[tuple[datetime, bool | None]] = sorted(
                [(at, None) for at, state in switch_changes if state is not True]
                + changes,
                key=lambda item: item[0].timestamp(),
            )
            if offline_mode and phase and power:
                known_idle, known_measurements = await self._appliance_offline_evidence(
                    phase, power, start, end, epoch_start
                )
            else:
                known_idle = on_spans(
                    [(at, active is False) for at, active in measurement_changes],
                    start,
                    end,
                )
                known_measurements = on_spans(
                    [(at, active is not None) for at, active in measurement_changes],
                    start,
                    end,
                )
            zero_hours = _span_hours(merge_spans([*off_spans, *known_idle]), start, end)
            # Carrying an old power level across a supply edge does not
            # constitute another measurement. Keep the actual report hour.
            positive_reports = {
                (at.date().isoformat(), at.hour)
                for at, active in changes
                if active is True and at.timestamp() >= start.timestamp()
            }
            measured_hours = _span_hours(known_measurements, start, end)
            running = on_fractions(
                [(at, active is True) for at, active in changes], start, end
            )
            phase_running = {}
            if phase:
                phase_changes, _ = await self._state_changes(
                    phase,
                    start,
                    end,
                    _running_predicate(None),
                    confirmed=True,
                )
                phase_running = on_fractions(
                    [(at, active is True) for at, active in phase_changes], start, end
                )
            for day in days:
                series = _day_series(
                    hour_maps.get(entity, HourMap())
                    if entity in power_statistics
                    else HourMap(),
                    day,
                )
                energy = (
                    _day_series(counter, day) if counter is not None else [None] * 24
                )
                durations = local_hour_durations(
                    date.fromisoformat(day), dt_util.get_default_time_zone()
                )
                for hour, duration in enumerate(durations):
                    key = (day, hour)
                    measured = series[hour]
                    measured_counter = energy[hour]
                    off_hours = off.get(key, 0.0)
                    can_be_zero = (
                        measured in (None, 0.0)
                        and key not in positive_reports
                        and _full_hour(zero_hours.get(key, 0.0), duration)
                    )
                    if _full_hour(off_hours, duration):
                        # Keep power and counter contradictions visible.
                        series[hour] = (
                            0.0
                            if can_be_zero and measured_counter in (None, 0.0)
                            else None
                        )
                    elif measured_counter is not None:
                        # A zero counter cannot erase another source's run.
                        series[hour] = (
                            None
                            if measured_counter == 0.0
                            and (
                                running.get(key, 0.0) > 0 or measured not in (None, 0.0)
                            )
                            else measured_counter
                        )
                    elif can_be_zero:
                        series[hour] = 0.0
                    elif (
                        not metered
                        or off_hours > 0
                        or measured is not None
                        and measured <= 0
                        or (measurement_changes or offline_mode)
                        and not _full_hour(measured_hours.get(key, 0.0), duration)
                    ):
                        # A zero mean cannot establish coverage. Positive LTS
                        # is usable without raw history unless we can see a gap.
                        series[hour] = None
                    if series[hour] == 0.0 and phase_running.get(key, 0.0) > 0:
                        # Every zero source conflicts with a witnessed cycle,
                        # including an apparently flat independent counter.
                        series[hour] = None
                result[day].append(series)
        return result

    async def _appliance_offline_evidence(
        self,
        phase: str,
        power: str,
        start: datetime,
        end: datetime,
        epoch_start: datetime,
    ) -> tuple[list[Span], list[Span]]:
        """Bound each measured and witnessed idle interval to one recorder run."""
        lookback = max(
            dt_util.as_utc(epoch_start),
            dt_util.as_utc(start) - timedelta(days=_GAP_RETRY_DAYS),
        )
        stop = dt_util.as_utc(end)
        recorder = get_instance(self.hass)

        def fetch() -> tuple[list[Span], list[Span]]:
            idle: list[Span] = []
            measured: list[Span] = []
            with recorder.get_session() as session:
                runs = session.scalars(
                    select(RecorderRuns)
                    .where(
                        RecorderRuns.start < stop,
                        or_(RecorderRuns.end.is_(None), RecorderRuns.end > lookback),
                        RecorderRuns.closed_incorrect.is_(False),
                    )
                    .order_by(RecorderRuns.start)
                ).all()
                for run in runs:
                    # SQLite/MySQL may deserialize Recorder UTC as naive.
                    left = max(
                        lookback,
                        run.start.replace(tzinfo=run.start.tzinfo or dt_util.UTC),
                    )
                    right = (
                        min(stop, run.end.replace(tzinfo=run.end.tzinfo or dt_util.UTC))
                        if run.end
                        else stop
                    )
                    states = history.get_full_significant_states_with_session(
                        self.hass,
                        session,
                        left,
                        right,
                        entity_ids=[phase, power],
                        include_start_time_state=False,
                        significant_changes_only=False,
                    )
                    idle.extend(
                        _reported_offline_spans(states, phase, power, left, right)
                    )
                    readings = [
                        (
                            state.last_updated,
                            measurement(state, "power")
                            if confirmed_state(state) is not None
                            else None,
                        )
                        for state in states.get(power, [])
                    ]
                    idle.extend(
                        on_spans(
                            [(at, watts == 0.0) for at, watts in readings], left, right
                        )
                    )
                    measured.extend(
                        on_spans(
                            [(at, watts is not None) for at, watts in readings],
                            left,
                            right,
                        )
                    )
            return idle, merge_spans(measured)

        return await self._recorder_job(fetch)

    def _subtractions(
        self,
        day: str,
        loads: list[dict[str, Any]],
        hour_maps: dict[str, HourMap],
        fractions: dict[str, dict[tuple[str, int], float]],
        coverage_start: dict[str, datetime | None],
        tz: tzinfo,
    ) -> list[list[float | None]]:
        """Remove in-house surplus loads using their feedback or nominal power."""
        result: list[list[float | None]] = []
        for load in loads:
            if not load["in_house"]:
                continue
            if load["power_entity"] in hour_maps:
                result.append(
                    [
                        value
                        for value in _day_series_zero_filled(
                            hour_maps[load["power_entity"]], day
                        )
                    ]
                )
            elif load["control_switch"]:
                switch = load["control_switch"]
                on_fr = fractions.get(switch, {})
                covered_from = coverage_start.get(switch)
                result.append(
                    [
                        (
                            on_fr.get((day, hour), 0.0) * load["nominal_power_w"]
                            if _hour_covered(covered_from, day, hour, tz)
                            else None
                        )
                        for hour in range(24)
                    ]
                )
            # Loads without any signal cannot be cleaned; they are planned
            # separately, so we deliberately do not drop the whole day.
        return result

    def _subentries(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        loads: list[dict[str, Any]] = []
        appliances: list[dict[str, Any]] = []
        # F-CASCADE-CONSUMPTION R1: downstream inputs and the terminal repeat
        # energy already metered at the root, including battery-fed episodes
        # with no house consumption. Subtracting them learned 0 W at 09-15 h.
        downstream = set()
        for cascade in self.entry.subentries.values():
            if cascade.subentry_type != SUBENTRY_TYPE_CASCADE:
                continue
            members = cascade.data.get(CONF_CASCADE_MEMBER_IDS, [])
            if members:
                downstream.update(members[1:])
                downstream.add(cascade.data.get(CONF_CASCADE_TERMINAL_LOAD_ID))
        for subentry_id, subentry in self.entry.subentries.items():
            data = subentry.data
            if subentry.subentry_type == SUBENTRY_TYPE_LOAD:
                if subentry_id in downstream:
                    continue
                loads.append(
                    {
                        "in_house": bool(data.get(CONF_LOAD_IN_HOUSE, True)),
                        "power_entity": data.get(CONF_LOAD_POWER_ENTITY),
                        "control_switch": data.get(CONF_LOAD_CONTROL_SWITCH),
                        "nominal_power_w": float(data.get(CONF_LOAD_POWER_W, 0.0)),
                    }
                )
            elif subentry.subentry_type == SUBENTRY_TYPE_APPLIANCE and data.get(
                CONF_APPLIANCE_DETECTION_ENTITY
            ):
                phase = data[CONF_APPLIANCE_DETECTION_ENTITY]
                power = data.get(CONF_APPLIANCE_POWER_ENTITY)
                switch = data.get(CONF_APPLIANCE_SUPPLY_SWITCH)
                suspend = bool(data.get(CONF_APPLIANCE_SUSPEND_ON_MISSING))
                energy = data.get(CONF_APPLIANCE_ENERGY_ENTITY)
                offline = bool(
                    data.get(CONF_APPLIANCE_OFFLINE_WHEN_OFF)
                    and power
                    and power != phase
                )
                appliances.append(
                    {
                        "supply_switch": switch,
                        "suspend_on_missing": suspend,
                        "power_entity": power,
                        "detection_entity": power or phase,
                        "power_threshold_w": float(
                            data.get(CONF_APPLIANCE_POWER_THRESHOLD_W, 10.0)
                        ),
                        **(
                            {"phase_entity": phase}
                            if power
                            and power != phase
                            and (switch or suspend or energy or offline)
                            else {}
                        ),
                        **({"offline_when_off": True} if offline else {}),
                        **({"energy_entity": energy} if energy else {}),
                    }
                )
        return loads, appliances

    def _vacation_entity_id(self) -> str | None:
        registry = er.async_get(self.hass)
        return registry.async_get_entity_id(
            "switch", DOMAIN, f"{self.entry.entry_id}_{ENTITY_VACATION_MODE}"
        )

    async def _state_changes(
        self,
        entity_id: str,
        start_local: datetime,
        end_local: datetime,
        predicate: Callable[[str], bool | None],
        *,
        confirmed: bool = False,
        valid_power: bool = False,
        recorded_only: bool = False,
    ) -> tuple[list[tuple[datetime, bool | None]], datetime | None]:
        """Predicate changes in weekly chunks, plus the coverage start.

        The coverage start is the timestamp of the first known state row
        (the synthetic start-state row counts); None means the recorder has
        no history at all for this entity in the window — callers must not
        interpret that as "off".
        """
        changes: list[tuple[datetime, bool | None]] = []
        cursor = start_local
        while cursor < end_local:
            chunk_end = min(cursor + timedelta(days=7), end_local)
            # HA gives the synthetic start row the query timestamp. Fetch
            # one microsecond earlier to distinguish a real edge at the hour
            # boundary. Later chunks already have an initial state.
            query_start = dt_util.as_utc(cursor)
            if confirmed:
                query_start -= timedelta(microseconds=1)
            # A relay may keep the same state while HA marks its value
            # assumed or restored. State-only history hides that loss of proof.
            states = await self._recorder_job(
                partial(
                    history.get_significant_states,
                    self.hass,
                    query_start,
                    dt_util.as_utc(chunk_end),
                    entity_ids=[entity_id],
                    include_start_time_state=not recorded_only,
                    significant_changes_only=False,
                )
                if confirmed
                else partial(
                    history.state_changes_during_period,
                    self.hass,
                    query_start,
                    dt_util.as_utc(chunk_end),
                    entity_id=entity_id,
                    no_attributes=False,
                )
            )
            for state in states.get(entity_id, []):
                if (
                    confirmed
                    and cursor != start_local
                    and state.last_updated <= query_start
                ):
                    continue
                raw = confirmed_state(state) if confirmed else state.state
                if raw in (None, "unknown", "unavailable", ""):
                    active = None
                elif valid_power or state.attributes.get("unit_of_measurement") in (
                    "W",
                    "kW",
                ):
                    watts = measurement(state, "power")
                    active = predicate(str(watts)) if watts is not None else None
                else:
                    assert raw is not None
                    active = predicate(raw)
                changes.append((dt_util.as_local(state.last_updated), active))
            cursor = chunk_end
        # During the autumn fold a later instant can have an earlier local
        # wall time. Keep local dates but order transitions by elapsed time.
        changes.sort(key=lambda item: dt_util.as_utc(item[0]))
        return changes, (changes[0][0] if changes else None)

    def _report_missing_statistics(
        self,
        sources: dict[str, dict[str, Any]],
        meta_by_id: dict[str, Any],
        loads: list[dict[str, Any]],
    ) -> None:
        """Repair issue for configured entities without long-term statistics.

        Covers the measurement sources AND the power-feedback sensors of
        in-house loads: a power_entity without statistics would otherwise
        silently drop every hour of the AC learning (subtraction unknown).
        The 24 V PSU power sensor counts too — without its statistics every
        PSU-fed hour is unlearnable (D-C2 step 3).
        """
        cfg = self._raw_config()
        missing = sorted(
            {
                entity_id
                for path in _PATHS
                if sources[path]["active"]
                for entity_id in sources[path]["all"]
                if entity_id not in meta_by_id
            }
            | {
                load["power_entity"]
                for load in loads
                if load["in_house"]
                and load["power_entity"]
                and load["power_entity"] not in meta_by_id
            }
            | {
                cfg[key]
                for key in SUPPORT_POWER_ENTITY_KEYS
                if cfg.get(key) and cfg[key] not in meta_by_id
            }
        )
        self.data["diagnostics"]["missing_statistics"] = missing
        issue_id = f"learning_no_statistics_{self.entry.entry_id}"
        if missing:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="learning_no_statistics",
                translation_placeholders={"entity_ids": ", ".join(missing)},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)


# ----------------------------------------------------------------------
# Module helpers (no self-state)
# ----------------------------------------------------------------------


def _full_hour(coverage: float, duration: float) -> bool:
    return duration > 0 and math.isclose(coverage, duration, rel_tol=0, abs_tol=1e-12)


def _span_hours(
    spans: list[Span], start: datetime, end: datetime
) -> dict[tuple[str, int], float]:
    return on_fractions(
        [
            (dt_util.as_local(dt_util.utc_from_timestamp(edge)), active)
            for left, right in spans
            for edge, active in ((left, True), (right, False))
        ],
        start,
        end,
    )


def _reported_offline_spans(
    states: dict[str, list[State]],
    phase: str,
    power: str,
    start: datetime,
    end: datetime,
) -> list[Span]:
    changes = sorted(
        (
            (state.last_updated, entity, state)
            for entity, rows in states.items()
            for state in rows
        ),
        key=lambda item: item[0].timestamp(),
    )
    certified_idle: set[str] = set()
    offline: set[str] = set()
    spans: list[tuple[datetime, bool | None]] = []
    for at, entity, state in changes:
        if (
            state.state == STATE_UNAVAILABLE
            and not state.attributes.get(ATTR_RESTORED)
            and not state.attributes.get(ATTR_ASSUMED_STATE)
            and entity in certified_idle
        ):
            offline.add(entity)
        else:
            offline.discard(entity)
            raw = confirmed_state(state)
            if raw is not None and (
                raw.casefold() in {"off", "power_off"}
                if entity == phase
                else measurement(state, "power") == 0.0
            ):
                certified_idle.add(entity)
            else:
                # Another dropout, an active cycle, or an unconfirmed report
                # ends the attribution episode for both telemetry sources.
                certified_idle.clear()
                offline.clear()
        spans.append((at, phase in offline and power in offline))
    return on_spans(spans, start, end)


def _is_on(state: str) -> bool:
    return state == "on"


def _is_off(state: str) -> bool:
    # Explicit "off" only: unknown/unavailable must not read as "off".
    return state == "off"


def _extract_bool(response: Any) -> bool | None:
    """First boolean in a service response (workday.check_date)."""
    if isinstance(response, bool):
        return response
    if isinstance(response, dict):
        for value in response.values():
            found = _extract_bool(value)
            if found is not None:
                return found
    return None


def _hour_covered(
    coverage_start: datetime | None, day: str, hour: int, tz: tzinfo
) -> bool:
    if coverage_start is None:
        return False
    hour_start = datetime.combine(date.fromisoformat(day), time(hour=hour), tz)
    return hour_start >= coverage_start


def _positive_power(state: str) -> bool | None:
    try:
        watts = float(state)
    except ValueError:
        # A detector can have older numeric statistics and now report a
        # cycle phase. Its running report still contradicts a zero delta.
        return True if state.lower() in APPLIANCE_RUNNING_STATES else None
    return watts > 0 if math.isfinite(watts) and watts >= 0 else None


def _running_predicate(threshold_w: float | None) -> Callable[[str], bool | None]:
    def _running(state: str) -> bool | None:
        try:
            watts = float(state)
        except ValueError:
            phase = state.lower()
            if phase in APPLIANCE_RUNNING_STATES or phase in {
                "pause",
                "paused",
                "rinse_hold",
                "actionrequired",
            }:
                return True
            if phase in {
                "off",
                "end",
                "finished",
                "power_off",
                "sleep",
                "standby",
                "ready",
                "inactive",
                "initial",
                "delayedstart",
                "reserved",
                "idle",
            }:
                return False
            return None
        if not math.isfinite(watts) or watts < 0:
            return None
        # A cycle start threshold is not a measurement of zero consumption.
        return watts > 0 if threshold_w is None else watts >= threshold_w

    return _running


def _finite_reading(value: Any) -> float | None:
    try:
        reading = float(value)
    except TypeError, ValueError, OverflowError:
        return None
    return reading if math.isfinite(reading) else None


def _physical_rows(rows: list[dict[str, Any]]) -> dict[float, dict[str, Any]]:
    indexed: dict[float, dict[str, Any]] = {}
    for row in rows:
        start = row.get("start")
        stamp = start.timestamp() if isinstance(start, datetime) else start
        if isinstance(stamp, (int, float)) and math.isfinite(stamp):
            indexed.setdefault(stamp, row)
    return indexed


def _counter_wh(
    row: dict[str, Any],
    prior: dict[str, Any] | None,
    *,
    require_state_agreement: bool = False,
) -> float | None:
    # HA's change spans any gap back to the last available sum and uses
    # zero before the first one. Neither is a measured single-hour delta.
    if prior is None or row.get("last_reset") != prior.get("last_reset"):
        return None
    before, after = _finite_reading(prior.get("sum")), _finite_reading(row.get("sum"))
    if before is None or after is None or after < before:
        return None
    # A reset of a total_increasing meter may be hidden by HA's adjusted sum.
    old, new = _finite_reading(prior.get("state")), _finite_reading(row.get("state"))
    if old is not None and new is not None and new < old:
        return None
    change = after - before
    if require_state_agreement and (
        old is None
        or new is None
        or not math.isclose(change, new - old, rel_tol=1e-9, abs_tol=1e-9)
    ):
        # A reset can be hidden even when the new register value is greater.
        return None
    return change * 1000


def _rows_to_hour_map(
    rows: list[dict[str, Any]],
    meta: dict[str, Any] | None,
    *,
    household: bool = False,
    fallback: list[dict[str, Any]] | None = None,
    require_state_agreement: bool = False,
) -> HourMap:
    """Choose one W/kWh sample per physical hour, then fold local Wh."""
    counter = bool(meta and meta.get("has_sum"))
    sums = HourMap()
    if (
        not household
        and meta
        and "statistics_unit_of_measurement" in meta
        and not compatible_meter(meta, energy=counter)
    ):
        return sums
    by_time = _physical_rows(rows)
    power = _physical_rows(fallback or [])
    for stamp in by_time.keys() | power.keys():
        row = by_time.get(stamp, {})
        if counter and not household:
            wh = _counter_wh(
                row,
                by_time.get(stamp - 3600),
                require_state_agreement=require_state_agreement,
            )
            if wh is None:
                wh = _finite_reading(power.get(stamp, {}).get("mean"))
        elif counter:
            change = _finite_reading(row.get("change"))
            wh = change * 1000 if change is not None else None
        else:
            wh = _finite_reading(row.get("mean"))
        if wh is None or not math.isfinite(wh) or (not household and wh < 0):
            continue
        local = dt_util.as_local(dt_util.utc_from_timestamp(stamp))
        key = (local.date().isoformat(), local.hour)
        sums[key] = sums.get(key, 0.0) + wh
        sums.durations[key] = sums.durations.get(key, 0.0) + 1.0
    return sums


def _rows_to_minmax_map(
    rows: list[dict[str, Any]],
) -> dict[tuple[str, int], tuple[float, float]]:
    """Map LTS min/max rows to (min, max) per local (date, hour).

    For a gauge sensor (e.g. battery voltage). A DST-folded local hour combines
    the two real hours conservatively — min of the mins, max of the maxes — so
    the widest observed band is used. A row missing either statistic is skipped.
    """
    out: dict[tuple[str, int], tuple[float, float]] = {}
    for row in rows:
        lo, hi = row.get("min"), row.get("max")
        if lo is None or hi is None:
            continue
        start = row.get("start")
        if not isinstance(start, (datetime, int, float)):
            continue
        local = dt_util.as_local(
            dt_util.utc_from_timestamp(start)
            if isinstance(start, (int, float))
            else start
        )
        key = (local.date().isoformat(), local.hour)
        lo_f, hi_f = float(lo), float(hi)
        if key in out:
            prev_lo, prev_hi = out[key]
            out[key] = (min(prev_lo, lo_f), max(prev_hi, hi_f))
        else:
            out[key] = (lo_f, hi_f)
    return out


def _day_series(hour_map: HourMap, day: str) -> list[float | None]:
    durations = local_hour_durations(
        date.fromisoformat(day), dt_util.get_default_time_zone()
    )
    return [
        hour_map.get((day, hour))
        if not isinstance(hour_map, HourMap)
        or hour_map.durations.get((day, hour), 0.0) == duration
        else None
        for hour, duration in enumerate(durations)
    ]


def _day_series_zero_filled(hour_map: HourMap, day: str) -> list[float]:
    """Day series for subtraction sources: missing hours count as 0 W.

    Used for power-feedback sensors of devices that report unavailable
    while switched off — a statistics gap means "not consuming".
    """
    return [hour_map.get((day, hour), 0.0) for hour in range(24)]
