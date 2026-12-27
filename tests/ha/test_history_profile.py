"""Tests for the consumption-profile learner (docs/CONSUMPTION_FORECAST.md)."""

from datetime import timedelta

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager.const import (
    CONF_AC_LOAD_ENTITY,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_PSU48_OUTPUT_VOLTAGE_V,
    CONF_PV_FORECAST_DAY_AFTER,
    CONF_PV_FORECAST_TODAY,
    CONF_PV_FORECAST_TOMORROW,
    CONF_SOC_ENTITY,
    CONF_SUPPORT_DC48_POWER_W,
    CONF_SUPPORT_DC48_SWITCH,
    DOMAIN,
)
from custom_components.battery_manager.history_profile import (
    ProfileLearner,
    _day_series_zero_filled,
    _rows_to_hour_map,
)


@pytest.mark.parametrize("day,missing_duration", [("2026-03-29", 0), ("2026-10-25", 2)])
async def test_legacy_dst_migration_excludes_only_ambiguous_bin(
    hass, day, missing_duration
):
    await hass.config.async_set_time_zone("Europe/Berlin")
    learner = ProfileLearner(hass, _entry(hass))
    learner.data["daily_hours"] = {day: {"ac": [100.0] * 24}}
    learner.data["profiles"]["ac"] = {
        "weekend": {"p50": [100.0] * 24, "p80": [100.0] * 24}
    }
    learner.data["samples"]["ac"] = {"weekend": [4] * 24}
    learner._migrate_hour_durations(False)
    assert learner.data["daily_durations"][day]["ac"][2] == missing_duration
    assert learner.data["daily_hours"][day]["ac"][2] is None
    assert learner.data["profiles"]["ac"]["weekend"]["p50"][2] is None
    assert learner.data["samples"]["ac"]["weekend"][2] == 0
    assert learner.data["daily_hours"][day]["ac"][3] == 100
    assert learner.data["diagnostics"]["excluded_hours"][day]["ac"]["2"] == [
        "legacy_duration_unknown"
    ]
    learner._migrate_hour_durations(True)


async def test_folded_measurements_require_both_real_hours_and_ignore_duplicates(hass):
    from datetime import UTC, datetime

    from custom_components.battery_manager.history_profile import _day_series

    await hass.config.async_set_time_zone("Europe/Berlin")
    early = {"start": datetime(2026, 10, 25, 0, tzinfo=UTC), "mean": 80}
    late = {"start": datetime(2026, 10, 25, 1, tzinfo=UTC), "mean": 120}
    first = _rows_to_hour_map([early, early], {"has_sum": False})
    assert _day_series(first, "2026-10-25")[2] is None
    complete = _rows_to_hour_map([early, late, early], {"has_sum": False})
    assert complete[("2026-10-25", 2)] == 200
    assert complete.durations[("2026-10-25", 2)] == 2
    assert _day_series(complete, "2026-10-25")[2] == 200


async def test_coverage_denominators_distinguish_source_epoch_and_exclusions(
    hass, monkeypatch
):
    from datetime import UTC, datetime

    await hass.config.async_set_time_zone("UTC")
    learner = ProfileLearner(hass, _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.ac"}))
    monkeypatch.setattr(dt_util, "now", lambda: datetime(2026, 9, 2, tzinfo=UTC))
    learner._capture_configuration(learner._raw_config())
    learner.data["configuration_epochs"][0]["start"] = "2026-09-02T00:00:00+00:00"
    learner.data["diagnostics"]["excluded_hours"] = {
        "2026-09-02": {"ac": {"4": ["state_unavailable"], "5": ["measurement_missing"]}}
    }
    values = {"2026-09-02": [100.0] * 4 + [None] * 20}
    detail = learner._coverage_detail("ac", ["2026-09-01", "2026-09-02"], values, 4, {})
    assert detail["window_hours"] == 48
    assert detail["eligible_hours"] == 24
    assert detail["window_occupancy"] == 0.083
    assert detail["measurement_coverage"] == 0.167
    assert detail["excluded_hours"] == 1
    assert detail["missing_hours"] == 19


ENTRY_DATA = {
    CONF_SOC_ENTITY: "sensor.test_soc",
    CONF_PV_FORECAST_TODAY: "sensor.pv_today",
    CONF_PV_FORECAST_TOMORROW: "sensor.pv_tomorrow",
    CONF_PV_FORECAST_DAY_AFTER: "sensor.pv_day_after",
}

AC_BINS = {
    "weekday": {"p50": [100.0] * 24, "p80": [120.0] * 24},
    "weekend": {"p50": [80.0] * 24, "p80": [95.0] * 24},
    "absence": {"p50": [None] * 24, "p80": [None] * 24},
}


def _entry(hass, **extra):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={**ENTRY_DATA, **extra},
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    return entry


def _prime(learner, source_entities, computed_at=None):
    learner.data["profiles"] = {"ac": AC_BINS, "dc": None}
    learner._apply_source_binding(learner._sources())
    learner.data["source_entities"] = source_entities
    learner.data["computed_at"] = (computed_at or dt_util.now()).isoformat()


async def test_psu48_series_gated_by_lts_min_max(hass):
    """Rev. 4 (§9): the learner attributes the 48 V PSU by the hour's LTS
    min/max battery voltage — full when max < U_thr, none when min > U_thr, and
    the ambiguous clamp regime in between is EXCLUDED (None) rather than
    classified. Without a voltage sample the flat approximation is kept."""
    from datetime import datetime

    entry = _entry(
        hass,
        **{
            CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
            CONF_SUPPORT_DC48_POWER_W: 60.0,
            CONF_PSU48_OUTPUT_VOLTAGE_V: 49.56,
            CONF_BATTERY_VOLTAGE_ENTITY: "sensor.batt_v",
        },
    )
    learner = ProfileLearner(hass, entry)
    cfg = {
        CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
        CONF_SUPPORT_DC48_POWER_W: 60.0,
        CONF_PSU48_OUTPUT_VOLTAGE_V: 49.56,
    }
    day = "2026-01-15"
    fractions = {"switch.psu48": {(day, h): 1.0 for h in range(24)}}  # on all day
    coverage_start = {"switch.psu48": datetime(2026, 1, 1, tzinfo=dt_util.UTC)}
    tz = dt_util.get_default_time_zone()
    voltage_minmax = {
        (day, 10): (49.0, 49.4),  # max < U_thr  -> full delivery
        (day, 14): (49.7, 50.1),  # min > U_thr  -> gated off
        (day, 16): (49.4, 49.8),  # straddles U_thr -> clamp regime -> exclude
    }

    series = learner._psu48_series(
        day, cfg, fractions, coverage_start, tz, voltage_minmax
    )
    assert series[10] == 60.0  # bus below threshold all hour -> full attribution
    assert series[14] == 0.0  # bus above threshold all hour -> nothing attributed
    assert series[16] is None  # clamp regime -> hour excluded from learning
    assert series[3] == 60.0  # no voltage sample -> flat fallback


async def test_psu48_series_off_hour_is_learnable(hass):
    """An hour where the switch is OFF attributes 0 and stays learnable
    regardless of voltage (no exclusion)."""
    from datetime import datetime

    entry = _entry(hass, **{CONF_SUPPORT_DC48_SWITCH: "switch.psu48"})
    learner = ProfileLearner(hass, entry)
    cfg = {
        CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
        CONF_SUPPORT_DC48_POWER_W: 60.0,
        CONF_PSU48_OUTPUT_VOLTAGE_V: 49.56,
    }
    day = "2026-01-15"
    fractions = {"switch.psu48": {(day, 16): 0.0}}  # off at hour 16
    coverage_start = {"switch.psu48": datetime(2026, 1, 1, tzinfo=dt_util.UTC)}
    tz = dt_util.get_default_time_zone()
    voltage_minmax = {(day, 16): (49.4, 49.8)}  # would be clamp regime if on

    series = learner._psu48_series(
        day, cfg, fractions, coverage_start, tz, voltage_minmax
    )
    assert series[16] == 0.0  # off -> nothing attributed, hour NOT excluded


async def test_dst_fallback_sums_power_hour(hass):
    """Review #14: on the autumn DST fall-back two real clock hours fold into one
    local slot; a power sensor's Wh must be SUMMED, not averaged."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    await hass.config.async_set_time_zone("Europe/Berlin")
    utc = ZoneInfo("UTC")
    # 2025-10-26: 00:00Z (CEST) and 01:00Z (CET) both map to local hour 2.
    rows = [
        {"start": datetime(2025, 10, 26, 0, 0, tzinfo=utc), "mean": 100.0},
        {"start": datetime(2025, 10, 26, 1, 0, tzinfo=utc), "mean": 200.0},
    ]
    hmap = _rows_to_hour_map(rows, meta=None)  # power sensor (no has_sum)
    assert hmap[("2025-10-26", 2)] == 300.0  # summed, not averaged (=150)


async def test_profiles_for_planning_fresh_and_bound(hass):
    entry = _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house_load"})
    learner = ProfileLearner(hass, entry)
    _prime(learner, {"ac": ["sensor.house_load"], "dc": []})

    profiles = learner.profiles_for_planning()
    assert profiles is not None
    assert profiles["ac"]["weekday"]["p50"][0] == 100.0


async def test_profiles_for_planning_stale_returns_none(hass):
    """Older than learning_max_age_days (default 14) -> static fallback."""
    entry = _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house_load"})
    learner = ProfileLearner(hass, entry)
    _prime(
        learner,
        {"ac": ["sensor.house_load"], "dc": []},
        computed_at=dt_util.now() - timedelta(days=15),
    )

    assert learner.profiles_for_planning() is None


async def test_profiles_for_planning_binding_mismatch_returns_none(hass):
    """A profile learned from other entities must never be used (D-C6)."""
    entry = _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.new_load"})
    learner = ProfileLearner(hass, entry)
    _prime(learner, {"ac": ["sensor.old_load"], "dc": []})

    assert learner.profiles_for_planning() is None


async def test_run_learning_without_sources_clears_state(hass):
    """Opt-out: removing all measurement entities drops the learned state."""
    entry = _entry(hass)  # no learning entities configured
    learner = ProfileLearner(hass, entry)
    _prime(learner, {"ac": ["sensor.old_load"], "dc": []})

    await learner.async_run_learning()

    assert learner.data["profiles"] == {"ac": None, "dc": None}
    assert learner.data["computed_at"] is None
    assert learner.profiles_for_planning() is None


async def test_run_learning_failure_keeps_old_profile(hass, monkeypatch):
    """A failing nightly run must leave the previous profile valid (D-C6)."""
    from copy import deepcopy

    entry = _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house_load"})
    learner = ProfileLearner(hass, entry)
    # Capture a real epoch first. A legacy profile without one must not
    # query earlier days using today's wiring, so the failure would be skipped.
    learner._capture_configuration(learner._raw_config())
    _prime(learner, {"ac": ["sensor.house_load"], "dc": []})
    hass.config.components.add("recorder")

    previous = deepcopy(learner.profiles_for_planning())
    keys = ("profiles", "source_entities", "computed_at")
    stored = {key: deepcopy(learner.data[key]) for key in keys}
    attempted = False

    async def _boom(*args, **kwargs):
        nonlocal attempted
        attempted = True
        raise RuntimeError("recorder unavailable")

    monkeypatch.setattr(ProfileLearner, "_fetch_days", _boom)
    await learner.async_run_learning()  # must not raise

    assert attempted
    assert previous is not None and learner.profiles_for_planning() == previous
    assert {key: learner.data[key] for key in keys} == stored


async def test_cleaning_config_change_preserves_cached_days(hass, monkeypatch):
    """An upgrade cannot reinterpret cached days with today's configuration."""
    entry = _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house_load"})
    learner = ProfileLearner(hass, entry)
    _prime(learner, {"ac": ["sensor.house_load"], "dc": []})
    learner.data["cleaning_fingerprint"] = "outdated"
    day = (dt_util.now().date() - timedelta(days=1)).isoformat()
    learner.data["daily_hours"] = {day: {"ac": [100.0] * 24, "dc": None}}
    hass.config.components.add("recorder")

    fetched: dict = {}

    async def _fake_fetch(self, cfg, sources, days, missing):
        fetched["days"] = days

    monkeypatch.setattr(ProfileLearner, "_fetch_days", _fake_fetch)
    await learner.async_run_learning()

    assert fetched == {}
    assert learner.data["daily_hours"][day]["ac"] == [100.0] * 24
    assert learner.data["cleaning_fingerprint"] != "outdated"


async def test_run_learning_skips_without_recorder(hass):
    """No recorder integration -> warning + unchanged state, no crash."""
    entry = _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house_load"})
    learner = ProfileLearner(hass, entry)
    _prime(learner, {"ac": ["sensor.house_load"], "dc": []})

    await learner.async_run_learning()

    assert learner.profiles_for_planning() is not None


async def test_vacation_switch_toggles_learner(hass):
    """The vacation switch drives the learner's persisted state (D-C4)."""
    entry = _entry(hass)
    hass.states.async_set("sensor.test_soc", "55", {"unit_of_measurement": "%"})
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_vacation_mode"
    )
    assert entity_id is not None

    coordinator = hass.data[DOMAIN][entry.entry_id]
    assert coordinator.learner.vacation_active is False

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert coordinator.learner.vacation_active is True
    assert hass.states.get(entity_id).state == "on"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()
    assert coordinator.learner.vacation_active is False


async def test_v1_store_file_does_not_crash_setup(hass, hass_storage):
    """Regression: bumping the Store MAJOR version made HA's default
    migration raise NotImplementedError and killed the whole entry setup.
    The envelope stays at major 1; the inner version field discards v1."""
    entry = _entry(hass)
    hass_storage[f"battery_manager.learned_profiles.{entry.entry_id}"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"battery_manager.learned_profiles.{entry.entry_id}",
        "data": {"version": 1, "profiles": {"ac": {"weekday": [1] * 24}}},
    }
    hass.states.async_set("sensor.test_soc", "55", {"unit_of_measurement": "%"})
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][entry.entry_id]
    # v1 payload discarded -> fresh defaults (inner version 2, no profiles)
    assert coordinator.learner.data["version"] == 2
    assert coordinator.learner.data["profiles"] == {"ac": None, "dc": None}


def test_power_feedback_gaps_count_as_zero():
    """Unavailable = off (operator decision): gaps subtract 0 W, hours stay."""
    hour_map = {("2026-07-01", 12): 300.0}
    series = _day_series_zero_filled(hour_map, "2026-07-01")
    assert series[12] == 300.0
    assert series[0] == 0.0
    assert None not in series


@pytest.mark.parametrize("language", ["de", "en"])
async def test_export_learned_profiles_service(hass, language):
    """The export service follows the HA system language for readable tables."""
    hass.config.language = language
    from pathlib import Path

    entry = _entry(hass)
    hass.states.async_set("sensor.test_soc", "55", {"unit_of_measurement": "%"})
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.learner.data["profiles"] = {"ac": AC_BINS, "dc": None}
    coordinator.learner.data["samples"] = {
        "ac": {"weekday": [12] * 24, "weekend": [5] * 24, "absence": [0] * 24},
        "dc": None,
    }
    coordinator.learner.data["computed_at"] = dt_util.now().isoformat()
    coordinator.learner.data["window_days"] = 42

    # Exports are confined to <config>/battery_manager/ (security hardening
    # 2026-07-30): a config-root path like before is now refused.
    target = Path(hass.config.config_dir) / "battery_manager" / "bm_profiles_test.txt"
    await hass.services.async_call(
        DOMAIN,
        "export_learned_profiles",
        {"file_path": str(target)},
        blocking=True,
    )
    content = await hass.async_add_executor_job(target.read_text)
    assert ("Werktag P50" if language == "de" else "Weekday P50") in content
    assert ("[AC Pfad]" if language == "de" else "[AC path]") in content
    assert "100" in content  # learned weekday value
    assert (
        "statisches Profil aktiv" if language == "de" else "static profile active"
    ) in content  # DC has no learned profile


async def test_vacation_mode_uses_base_load_without_absence_bins(hass):
    """Vacation + empty absence bins -> base_w series, not the full profile."""
    entry = _entry(hass)
    hass.states.async_set("sensor.test_soc", "55", {"unit_of_measurement": "%"})
    for pv in ("sensor.pv_today", "sensor.pv_tomorrow", "sensor.pv_day_after"):
        hass.states.async_set(pv, "10.0", {"unit_of_measurement": "kWh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    coordinator = hass.data[DOMAIN][entry.entry_id]
    coordinator.learner.data["vacation_mode_active"] = True
    config = coordinator.build_system_config()

    ac_series, dc_series, _band, _active, diag = coordinator._learned_series(
        dt_util.now(), config, 3
    )
    assert diag["ac_source"] == "vacation_base"
    # base_w only — never base_w + variable_w (D-C4).
    assert set(ac_series) == {50.0}
    assert set(dc_series) == {50.0}


async def test_legacy_cascade_history_is_preserved_but_not_used(hass):
    """R3: migration retires uncertain AC evidence, preserving DC and history."""
    from copy import deepcopy

    from homeassistant.config_entries import ConfigSubentry

    from custom_components.battery_manager.const import SUBENTRY_TYPE_CASCADE

    entry = _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            subentry_id="chain",
            subentry_type=SUBENTRY_TYPE_CASCADE,
            title="Chain",
            unique_id=None,
            data={},
        ),
    )
    learner = ProfileLearner(hass, entry)
    _prime(learner, {"ac": ["sensor.house"], "dc": []})
    day = (dt_util.now().date() - timedelta(days=1)).isoformat()
    learner.data["daily_hours"] = {day: {"ac": [0.0] * 24, "dc": [50.0] * 24}}
    previous = deepcopy(learner.data["daily_hours"])
    assert learner._capture_configuration(learner._raw_config())
    assert learner.data["daily_hours"] == previous
    assert learner.data["profiles"]["ac"] is None
    assert learner.data["ac_valid_since"] is not None
    assert not learner._capture_configuration(learner._raw_config())
    assert len(learner.data["configuration_epochs"]) == 1


@pytest.mark.parametrize("offset", [0, 1, -121])
async def test_repair_rejects_dates_without_completed_history(hass, offset):
    """Explicit repair cannot reinterpret future or out-of-window days."""
    learner = ProfileLearner(
        hass, _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    )
    with pytest.raises(ValueError, match="learning window"):
        await learner.async_repair_history(
            dt_util.now().date() + timedelta(days=offset)
        )


async def test_repair_requires_ac_and_recorder(hass):
    learner = ProfileLearner(hass, _entry(hass))
    with pytest.raises(ValueError, match="Recorder"):
        await learner.async_repair_history(dt_util.now().date() - timedelta(days=1))


async def test_delayed_save_cannot_capture_partial_repair(hass):
    """Pending store callbacks persist their committed snapshot, not mutations."""
    from unittest.mock import patch

    learner = ProfileLearner(hass, _entry(hass))
    learner.data["daily_hours"] = {"2026-08-30": {"ac": [50.0] * 24, "dc": None}}
    with patch.object(learner._store, "async_delay_save") as save:
        learner._save()
        callback, delay = save.call_args.args
    learner.data["daily_hours"]["2026-08-30"]["ac"][0] = None
    assert callback()["daily_hours"]["2026-08-30"]["ac"] == [50.0] * 24
    assert delay == 10


async def test_configuration_history_prunes_without_configuration_change(hass):
    """The timeline stays bounded and retains the epoch covering window start."""
    from copy import deepcopy
    from unittest.mock import patch

    learner = ProfileLearner(hass, _entry(hass))
    now = dt_util.now()
    cfg = learner._raw_config()
    learner._capture_configuration(cfg)
    template = learner.data["configuration_epochs"][-1]
    learner.data["configuration_epochs"] = [
        {**deepcopy(template), "start": (now - timedelta(days=days)).isoformat()}
        for days in (200, 150, 100)
    ]
    with patch.object(dt_util, "now", return_value=now):
        assert not learner._capture_configuration(cfg)
    assert len(learner.data["configuration_epochs"]) == 2
    assert (
        learner.data["configuration_epochs"][0]["start"]
        == (now - timedelta(days=150)).isoformat()
    )


@pytest.mark.parametrize(
    "exclusions",
    [
        [],
        {"2026-09-28": []},
        {"2026-09-28": {"invalid": {}}},
        {"2026-09-28": {"ac": {"24": ["measurement_missing"]}}},
        {"2026-09-28": {"ac": {"8": "measurement_missing"}}},
    ],
)
async def test_malformed_exclusion_diagnostics_do_not_break_startup(hass, exclusions):
    """Untrusted persisted diagnostics are rejected like malformed profiles."""
    from unittest.mock import AsyncMock, patch

    learner = ProfileLearner(hass, _entry(hass))
    stored = {**learner.data, "diagnostics": {"excluded_hours": exclusions}}
    with patch.object(learner._store, "async_load", new=AsyncMock(return_value=stored)):
        await learner.async_load()
    assert "excluded_hours" not in learner.diagnostics()


async def test_recorder_fall_back_subtracts_twenty_minutes_from_folded_bin(
    hass, monkeypatch
):
    from datetime import UTC, datetime

    from homeassistant.core import State

    from custom_components.battery_manager.core.load_profile import on_fractions

    await hass.config.async_set_time_zone("Europe/Berlin")
    learner = ProfileLearner(
        hass, _entry(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    )
    zone = dt_util.get_default_time_zone()
    start = datetime(2026, 10, 25, tzinfo=zone)
    end = start + timedelta(days=1)
    day = start.date().isoformat()
    entity = "switch.fold_load"
    states = {
        entity: [
            State(entity, "off", last_updated=start.astimezone(UTC)),
            State(entity, "on", last_updated=datetime(2026, 10, 25, 0, 50, tzinfo=UTC)),
            State(
                entity, "off", last_updated=datetime(2026, 10, 25, 1, 10, tzinfo=UTC)
            ),
        ]
    }

    async def recorder(callback):
        if getattr(callback, "keywords", {}).get("entity_id") == entity:
            return states
        if not getattr(recorder, "metadata_sent", False):
            recorder.metadata_sent = True
            return [{"statistic_id": "sensor.house", "has_sum": False}]
        return {
            "sensor.house": [
                {"start": datetime(2026, 10, 25, hour, tzinfo=UTC), "mean": 250}
                for hour in range(3)
            ]
        }

    monkeypatch.setattr(learner, "_recorder_job", recorder)
    changes, first = await learner._state_changes(
        entity, start, end, lambda value: value == "on"
    )
    fractions = on_fractions(changes, start, end)
    assert first == start
    assert fractions == {(day, 2): pytest.approx(1 / 3)}

    cfg = learner._raw_config()
    cfg["_epoch"] = {
        "start": start.isoformat(),
        "appliances": [],
        "loads": [
            {
                "in_house": True,
                "power_entity": None,
                "control_switch": entity,
                "nominal_power_w": 300,
            },
        ],
    }
    cfg["_epoch_end"] = None
    await learner._fetch_days(cfg, learner._sources(), [day], {"ac": [day], "dc": []})
    assert learner.data["daily_durations"][day]["ac"][2] == 2
    values = learner.data["daily_hours"][day]["ac"]
    assert 500 - values[2] == pytest.approx(100)
    assert values[3] == pytest.approx(250)


@pytest.mark.parametrize(
    "old,new",
    [
        (
            {"ac_balance_in_entities": ["sensor.a", "sensor.b"]},
            {
                "ac_balance_in_entities": ["sensor.a"],
                "ac_balance_out_entities": ["sensor.b"],
            },
        ),
        ({"ac_balance_in_entities": ["sensor.a"]}, {CONF_AC_LOAD_ENTITY: "sensor.a"}),
    ],
)
async def test_profile_roles_survive_unsuccessful_learning_and_reload(hass, old, new):
    entry = _entry(hass)
    hass.config_entries.async_update_entry(entry, options=old)
    learner = ProfileLearner(hass, entry)
    learner._capture_configuration(learner._raw_config())
    _prime(learner, {"ac": learner._sources()["ac"]["all"], "dc": []})
    learner.data["cleaning_fingerprint"] = learner.data["configuration_epochs"][0][
        "fingerprint"
    ]
    assert learner.profiles_for_planning()["ac"] == AC_BINS
    hass.config_entries.async_update_entry(entry, options=new)
    assert learner.profiles_for_planning() is None
    await learner.async_run_learning()
    await learner.async_flush_presence()
    restored = ProfileLearner(hass, entry)
    await restored.async_load()
    assert restored.profiles_for_planning() is None
    hass.config_entries.async_update_entry(entry, options=old)
    assert restored.profiles_for_planning()["ac"] == AC_BINS
    del restored.data["learned_sources"]
    assert restored.profiles_for_planning()["ac"] == AC_BINS
    restored.data["configuration_epochs"].clear()
    assert restored.profiles_for_planning() is None


@pytest.mark.parametrize(
    "previous,latest,bias,covered,alert",
    [
        (1000, 100, 30, 24, False),
        (100, 1000, -100, 24, True),
        (100, 1000, 45, 1, False),
        (150, 1000, -110, 1, True),
    ],
)
async def test_watchdog_uses_energy_of_compared_hours(
    hass, previous, latest, bias, covered, alert
):
    from datetime import date

    await hass.config.async_set_time_zone("Europe/Berlin")
    learner = ProfileLearner(hass, _entry(hass))
    for offset in range(14):
        day = (date(2026, 10, 12) + timedelta(days=offset)).isoformat()
        watts, count = (previous, covered) if offset < 13 else (latest, 24)
        actual = [watts] * 24
        if offset == 13:
            actual[2] *= 2
        learner.data["daily_hours"][day] = {"ac": actual}
        start = learner._hour_start(day, 0)
        prediction = {"p50_w": watts + bias, "p80_w": None, "source": "static"}
        learner.record_forecasts(
            [
                {
                    "start": learner._hour_start(day, hour).isoformat(),
                    "daytype": "weekday",
                    "ac": prediction,
                    "dc": prediction,
                }
                for hour in range(count)
            ],
            start - timedelta(hours=1),
            None,
        )
        row = learner._recorded_validation(day, "ac")
        assert row["bias_w"] == bias
        assert row["actual_wh"] == watts * (25 if offset == 13 else count)
        learner._store_validation("ac", row)
    # A legacy row can recover its energy only while the pairs still exist.
    del learner.data["validation"]["ac"][-2]["actual_wh"]
    learner._save()
    await learner.async_flush_presence()
    restored = ProfileLearner(hass, learner.entry)
    await restored.async_load()
    assert len(restored.data["validation"]["ac"]) == 14
    assert restored.data["validation"]["ac"][-2]["actual_wh"] == previous * covered
    assert restored._bias_alert("ac") is alert
    del restored.data["validation"]["ac"][0]["actual_wh"]
    restored._save()
    await restored.async_flush_presence()
    incomplete = ProfileLearner(hass, learner.entry)
    await incomplete.async_load()
    assert "actual_wh" not in incomplete.data["validation"]["ac"][0]
    assert not incomplete._bias_alert("ac")
