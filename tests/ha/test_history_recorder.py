"""Recorder integration tests for the consumption-profile learner.

Unlike tests/ha/test_history_profile.py (which stubs ``_fetch_days``), these
tests exercise the full recorder path against a real recorder database
(in-memory SQLite via the phacc ``recorder_mock`` fixture): long-term
statistics are seeded with ``async_import_statistics`` and switch histories
are recorded as real states, so ``_fetch_days``, ``_state_changes`` and the
cleaning orchestration run unmodified.

Determinism: the learning window is pinned to fixed days via
``patch.object(dt_util, "now")`` (pattern: tests/ha/test_coordinator.py) and
the local timezone is fixed to UTC, so local days/hours map 1:1 onto the
seeded statistic rows. ``history_profile._MIN_SAMPLES`` is lowered to 2 so a
four-day window produces bins — the recorder path itself is untouched.
"""

from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from freezegun import freeze_time
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.db_schema import RecorderRuns
from homeassistant.components.recorder.models.statistics import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import SupportsResponse
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.battery_manager import history_profile
from custom_components.battery_manager.const import (
    CONF_AC_BALANCE_IN,
    CONF_AC_BALANCE_OUT,
    CONF_AC_LOAD_ENTITY,
    CONF_APPLIANCE_DETECTION_ENTITY,
    CONF_APPLIANCE_ENERGY_ENTITY,
    CONF_APPLIANCE_OFFLINE_WHEN_OFF,
    CONF_APPLIANCE_POWER_ENTITY,
    CONF_APPLIANCE_POWER_THRESHOLD_W,
    CONF_APPLIANCE_SUSPEND_ON_MISSING,
    CONF_BATTERY_VOLTAGE_ENTITY,
    CONF_DC_BALANCE_IN,
    CONF_DC_BALANCE_OUT,
    CONF_DC_LOAD_ENTITY,
    CONF_DCDC_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LEARNING_WINDOW_DAYS,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_IN_HOUSE,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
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
    DOMAIN,
    SUBENTRY_TYPE_APPLIANCE,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.core import (
    DAY_TYPE_ABSENCE,
    DAY_TYPE_WEEKDAY,
    DAY_TYPE_WEEKEND,
)
from custom_components.battery_manager.history_profile import (
    ProfileLearner,
    _is_off,
)

UTC = dt_util.UTC
# Pinned "now" (a Wednesday): the 4-day learning window then always covers
# Sat 2026-07-11 .. Tue 2026-07-14 — 2 weekend + 2 weekday samples.
PINNED_NOW = datetime(2026, 7, 15, 12, 0, tzinfo=UTC)
DAYS = ["2026-07-11", "2026-07-12", "2026-07-13", "2026-07-14"]
WINDOW_DAYS = len(DAYS)


@pytest.fixture
def mock_recorder_before_hass(recorder_db_url):
    """Prepare the recorder DB before ``hass`` is created.

    phacc's ``hass`` fixture depends on this hook; without the override the
    autouse ``auto_enable_custom_integrations`` fixture creates ``hass``
    first and phacc's ``recorder_db_url`` assertion (``not
    hass_fixture_setup``) fails. This is the documented override point for
    tests that exercise the real recorder.
    """


@pytest.fixture(autouse=True)
async def _utc_timezone(hass, recorder_mock):
    """Real recorder per test; UTC so local days/hours map 1:1 onto rows.

    Depending on ``recorder_mock`` also enforces the setup order: the
    recorder database must exist before ``hass``-dependent fixtures run
    (phacc asserts this ordering in its recorder_db_url fixture).
    """
    await hass.config.async_set_time_zone("UTC")


@pytest.fixture
def _min_samples_2(monkeypatch):
    """Two samples per bin suffice (the window only has 2 days per type)."""
    monkeypatch.setattr(
        history_profile,
        "_MIN_SAMPLES",
        {DAY_TYPE_WEEKDAY: 2, DAY_TYPE_WEEKEND: 2, DAY_TYPE_ABSENCE: 2},
    )


def _at(day: str, hour: int, minute: int = 0) -> datetime:
    return datetime.fromisoformat(day).replace(hour=hour, minute=minute, tzinfo=UTC)


def _power_meta(statistic_id: str) -> dict:
    return {
        "mean_type": StatisticMeanType.ARITHMETIC,
        "has_sum": False,
        "name": None,
        "source": "recorder",
        "statistic_id": statistic_id,
        "unit_class": "power",
        "unit_of_measurement": "W",
    }


def _energy_meta(statistic_id: str) -> dict:
    return {
        "mean_type": StatisticMeanType.NONE,
        "has_sum": True,
        "name": None,
        "source": "recorder",
        "statistic_id": statistic_id,
        "unit_class": "energy",
        "unit_of_measurement": "kWh",
    }


def _power_rows(values: dict[tuple[str, int], float]) -> list[dict]:
    """Hourly mean-power rows for every (day, hour) in `values`."""
    return [
        {"start": _at(day, hour), "mean": mean, "min": mean, "max": mean}
        for (day, hour), mean in sorted(values.items())
    ]


def _counter_rows(
    increments: dict[tuple[str, int], float],
    skip: set[tuple[str, int]] | None = None,
) -> list[dict]:
    """Cumulative-sum rows (kWh) from per-hour increments.

    The first row's `change` equals its increment because no earlier sum
    exists (prev_sum defaults to 0), so increments must not rely on history
    before DAYS[0].
    """
    rows = []
    total = 0.0
    for key in sorted(increments):
        if skip and key in skip:
            continue
        total += increments[key]
        rows.append({"start": _at(*key), "sum": total, "state": total})
    return rows


def _all_hours(value: float) -> dict[tuple[str, int], float]:
    return {(day, hour): value for day in DAYS for hour in range(24)}


async def _import(hass, metadata: dict, rows: list[dict]) -> None:
    async_import_statistics(hass, metadata, rows)
    await async_wait_recording_done(hass)


def _learner(hass, subentries: list | None = None, **extra) -> ProfileLearner:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_LEARNING_WINDOW_DAYS: WINDOW_DAYS, **extra},
        title="Battery Manager",
        version=2,
        subentries_data=subentries or [],
    )
    entry.add_to_hass(hass)
    return ProfileLearner(hass, entry)


async def _run_pinned(learner: ProfileLearner) -> None:
    """Learning run with the window pinned to DAYS (see PINNED_NOW)."""
    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        await learner.async_run_learning()


def _assert_series(series: list, expected: list) -> None:
    assert len(series) == len(expected)
    for hour, want in enumerate(expected):
        if want is None:
            assert series[hour] is None, f"hour {hour}: expected None"
        else:
            assert series[hour] == pytest.approx(want, abs=1e-6), (
                f"hour {hour}: expected {want}, got {series[hour]}"
            )


async def test_fetch_days_learns_bins_from_real_statistics(hass, _min_samples_2):
    """Main path: hourly LTS power rows -> cleaned daily series -> bins.

    AC carries an hour-dependent load (100 + hour W) to prove the hour
    buckets; DC differs between the weekend (300 W) and weekdays (50 W) to
    prove the day-type attribution (D-C3).
    """
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            CONF_DC_LOAD_ENTITY: "sensor.dc_load",
        },
    )
    await _import(
        hass,
        _power_meta("sensor.ac_load"),
        _power_rows({(day, hour): 100.0 + hour for day in DAYS for hour in range(24)}),
    )
    await _import(
        hass,
        _power_meta("sensor.dc_load"),
        _power_rows(
            {
                (day, hour): 300.0 if day < "2026-07-13" else 50.0
                for day in DAYS
                for hour in range(24)
            }
        ),
    )

    await _run_pinned(learner)

    daily = learner.data["daily_hours"]
    assert set(daily) == set(DAYS)
    _assert_series(daily["2026-07-13"]["ac"], [100.0 + hour for hour in range(24)])
    _assert_series(daily["2026-07-11"]["dc"], [300.0] * 24)
    _assert_series(daily["2026-07-14"]["dc"], [50.0] * 24)

    profiles = learner.data["profiles"]
    samples = learner.data["samples"]
    assert profiles["ac"]["weekday"]["p50"][13] == 113.0
    assert profiles["ac"]["weekend"]["p50"][13] == 113.0
    assert profiles["dc"]["weekday"]["p50"][5] == 50.0
    assert profiles["dc"]["weekend"]["p50"][5] == 300.0
    assert samples["dc"]["weekday"][5] == 2
    assert samples["dc"]["weekend"][5] == 2

    assert learner.data["day_log"]["2026-07-11"] == {
        "daytype": "weekend",
        "vacation": False,
    }
    assert learner.data["day_log"]["2026-07-13"]["daytype"] == "weekday"
    assert learner.data["diagnostics"]["coverage"] == {"ac": 1.0, "dc": 1.0}
    assert learner.data["diagnostics"]["missing_statistics"] == []
    assert learner.data["computed_at"] == PINNED_NOW.isoformat()
    assert learner.data["window_days"] == WINDOW_DAYS
    # profiles_for_planning applies the D-C6 freshness check against
    # dt_util.now() — evaluate it at the pinned computation time.
    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        assert learner.profiles_for_planning() is not None

    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"learning_no_statistics_{learner.entry.entry_id}"
    )
    assert issue is None


async def test_fetch_days_balance_cleaning_and_completeness(hass, _min_samples_2):
    """D-C1/D-C2: counter balance, self-load subtraction, completeness rule.

    - energy counters (has_sum) use the hourly `change` x 1000 (kWh -> Wh);
    - an hour is only valid when EVERY balance entity has a row (the last
      day misses the out-counter row at hour 23 -> dropped);
    - a negative balance hour (counter noise, hour 22) is dropped, not
      learned as 0 W;
    - the in-house load's power feedback is subtracted (zero-filled gaps);
    - a residual below -10 Wh is counted as suspicious and clamped to 0;
    - the measured 24 V PSU feed is subtracted from the AC path.
    """
    last = DAYS[-1]
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_LOAD_IN_HOUSE: True,
                    CONF_LOAD_POWER_ENTITY: "sensor.heater_power",
                    CONF_LOAD_CONTROL_SWITCH: None,
                },
                subentry_type=SUBENTRY_TYPE_LOAD,
                title="Heater",
                unique_id=None,
            )
        ],
        **{
            CONF_AC_BALANCE_IN: ["sensor.energy_in"],
            CONF_AC_BALANCE_OUT: ["sensor.energy_out"],
            CONF_SUPPORT_DC24_POWER_ENTITY: "sensor.psu24_power",
        },
    )
    increments_in = {(day, hour): 0.6 for day in DAYS for hour in range(24)}
    increments_in[(last, 22)] = 0.05  # below the out-counter -> negative balance
    increments_out = {(day, hour): 0.1 for day in DAYS for hour in range(24)}
    await _import(hass, _energy_meta("sensor.energy_in"), _counter_rows(increments_in))
    await _import(
        hass,
        _energy_meta("sensor.energy_out"),
        _counter_rows(increments_out, skip={(last, 23)}),
    )
    heater = {
        (day, hour): 700.0 if hour == 9 else 200.0
        for day in DAYS
        for hour in (8, 9, 10, 11, 12)
    }
    await _import(hass, _power_meta("sensor.heater_power"), _power_rows(heater))
    await _import(
        hass, _power_meta("sensor.psu24_power"), _power_rows(_all_hours(40.0))
    )

    await _run_pinned(learner)

    # balance 600-100 = 500; minus PSU feed 40 -> 460; heater hours minus 200.
    expected = [460.0] * 24
    for hour in (8, 10, 11, 12):
        expected[hour] = 260.0
    expected[9] = 0.0  # 500 - 700 - 40 < -10 Wh -> clamped, counted
    daily = learner.data["daily_hours"]
    for day in DAYS[:3]:
        _assert_series(daily[day]["ac"], expected)
    expected_last = list(expected)
    expected_last[22] = None  # negative balance dropped
    expected_last[23] = None  # out-counter row missing -> hour incomplete
    _assert_series(daily[last]["ac"], expected_last)
    reasons = learner.diagnostics()["excluded_hours"][last]["ac"]
    assert reasons["22"] == ["negative_balance"]
    assert reasons["23"] == ["measurement_missing"]

    assert learner.data["diagnostics"]["negative_residuals"] == 4
    assert learner.data["diagnostics"]["missing_statistics"] == []
    profiles = learner.data["profiles"]
    assert profiles["ac"]["weekday"]["p50"][0] == 460.0
    assert learner.diagnostics()["bin_quality"]["ac"]["weekday"][0] == "mature"
    # A single clean comparison remains useful; the incomplete day is excluded.
    assert profiles["ac"]["weekday"]["p50"][22] == 460.0
    assert profiles["ac"]["weekday"]["p80"][22] is None
    assert learner.diagnostics()["bin_quality"]["ac"]["weekday"][22] == "provisional"
    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"learning_no_statistics_{learner.entry.entry_id}"
    )
    assert issue is None


async def test_missing_statistics_creates_repair_issue(hass, _min_samples_2):
    """A configured source without LTS rows raises learning_no_statistics.

    The workday entity is configured but the (uninstalled) workday
    integration's check_date action fails -> calendar fallback (empty
    future day types), proving the fail-safe branch.
    """
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_no_stats",
            CONF_WORKDAY_ENTITY: "binary_sensor.workday",
        },
    )

    await _run_pinned(learner)

    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"learning_no_statistics_{learner.entry.entry_id}"
    )
    assert issue is not None
    assert issue.translation_key == "learning_no_statistics"
    assert issue.translation_placeholders == {"entity_ids": "sensor.ac_no_stats"}
    assert learner.data["diagnostics"]["missing_statistics"] == ["sensor.ac_no_stats"]
    assert learner.data["profiles"]["ac"]["weekday"]["p50"][0] is None
    assert learner.data["diagnostics"]["coverage"]["ac"] == 0.0
    assert learner.data["computed_at"] == PINNED_NOW.isoformat()
    assert learner.data["future_daytypes"] == {}


async def test_state_changes_spans_weekly_chunks(hass, freezer):
    """_state_changes iterates 7-day chunks over the REAL state history.

    Changes on both sides of the first chunk boundary must be collected;
    the coverage start is the first known state row (the synthetic
    start-state row counts), never interpreted as "off".
    """
    learner = _learner(hass)
    t0 = datetime(2026, 7, 10, 12, 0, tzinfo=UTC)
    freezer.move_to(t0 - timedelta(days=2))
    hass.states.async_set("switch.dcdc", "off")
    await async_wait_recording_done(hass)
    freezer.move_to(t0 + timedelta(days=2))
    hass.states.async_set("switch.dcdc", "on")
    await async_wait_recording_done(hass)
    freezer.move_to(t0 + timedelta(days=9))
    hass.states.async_set("switch.dcdc", "off")
    await async_wait_recording_done(hass)

    start = t0 - timedelta(hours=1)
    end = start + timedelta(days=16)  # 3 weekly chunks
    changes, first_known = await learner._state_changes(
        "switch.dcdc", start, end, _is_off
    )

    # The synthetic start-state row of chunk 1 (state "off" predates the
    # window) carries the chunk-start timestamp and counts as coverage start.
    assert first_known == start
    # The two real changes straddle the first 7-day chunk boundary; each
    # later chunk prepends its own synthetic start-state row.
    assert set(changes) == {
        (start, True),
        (t0 + timedelta(days=2), False),
        (start + timedelta(days=7), False),
        (t0 + timedelta(days=9), True),
        (start + timedelta(days=14), True),
    }
    assert changes == sorted(changes, key=lambda item: item[0])


async def test_psu48_voltage_gate_end_to_end(hass, _min_samples_2):
    """Rev. 4 gate with real LTS min/max rows (docs/DC_TOPOLOGY.md §9).

    The 48 V PSU hour is fully attributed when max < U_thr (hour 10),
    dropped when min > U_thr (hour 14) and EXCLUDED in the clamp regime
    (hour 16) — on the AC path (minus) and the DC path (plus) alike. The
    measured 24 V PSU feed shifts energy between the paths as well.
    """
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            CONF_DC_LOAD_ENTITY: "sensor.dc_load",
            CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
            CONF_SUPPORT_DC48_POWER_W: 60.0,
            CONF_PSU48_OUTPUT_VOLTAGE_V: 49.56,
            CONF_BATTERY_VOLTAGE_ENTITY: "sensor.batt_v",
            CONF_SUPPORT_DC24_POWER_ENTITY: "sensor.psu24_power",
        },
    )
    await _import(hass, _power_meta("sensor.ac_load"), _power_rows(_all_hours(500.0)))
    await _import(hass, _power_meta("sensor.dc_load"), _power_rows(_all_hours(200.0)))
    await _import(
        hass, _power_meta("sensor.psu24_power"), _power_rows(_all_hours(40.0))
    )
    voltage_rows = [
        {
            "start": _at(day, hour),
            "mean": (lo + hi) / 2,
            "min": lo,
            "max": hi,
        }
        for day in DAYS
        for hour, lo, hi in ((10, 49.0, 49.4), (14, 49.7, 50.1), (16, 49.4, 49.8))
    ]
    await _import(
        hass,
        {
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "name": None,
            "source": "recorder",
            "statistic_id": "sensor.batt_v",
            "unit_class": "voltage",
            "unit_of_measurement": "V",
        },
        voltage_rows,
    )
    with freeze_time("2026-07-01 12:00:00+00:00"):  # before the window
        hass.states.async_set("switch.psu48", "on")
        await async_wait_recording_done(hass)

    await _run_pinned(learner)

    expected_ac = [400.0] * 24  # 500 - 60 (PSU) - 40 (PSU24)
    expected_ac[14] = 460.0  # gated off: 500 - 0 - 40
    expected_ac[16] = None  # clamp regime -> hour excluded
    expected_dc = [300.0] * 24  # 200 + 60 + 40
    expected_dc[14] = 240.0
    expected_dc[16] = None
    for day in DAYS:
        _assert_series(learner.data["daily_hours"][day]["ac"], expected_ac)
        _assert_series(learner.data["daily_hours"][day]["dc"], expected_dc)

    profiles = learner.data["profiles"]
    assert profiles["ac"]["weekday"]["p50"][0] == 400.0
    assert profiles["ac"]["weekday"]["p50"][16] is None
    assert profiles["dc"]["weekday"]["p50"][0] == 300.0
    assert profiles["dc"]["weekday"]["p50"][14] == 240.0
    assert learner.data["diagnostics"]["missing_statistics"] == []


async def test_measured_psu_input_and_output_learn_during_coordinated_operation(
    hass, _min_samples_2
):
    """Actual AC intake and DC delivery recover hours without voltage guesses."""
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            CONF_DC_LOAD_ENTITY: "sensor.dc_load",
            CONF_SUPPORT_DC24_SWITCH: "switch.psu24",
            CONF_DCDC_SWITCH: "switch.dcdc",
            CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
            CONF_INVERTER_LIMIT_ENTITY: "number.limit",
            CONF_SUPPORT_DC24_POWER_ENTITY: "sensor.p24_in",
            CONF_SUPPORT_DC24_OUTPUT_POWER_ENTITY: "sensor.p24_out",
            CONF_SUPPORT_DC48_POWER_ENTITY: "sensor.p48_in",
            CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY: "sensor.p48_out",
        },
    )
    for entity, watts in (
        ("ac_load", 500),
        ("dc_load", 200),
        ("p24_in", 40),
        ("p24_out", 32),
        ("p48_in", 80),
        ("p48_out", 60),
    ):
        values = _all_hours(watts)
        if entity == "p48_out":
            for day in DAYS:
                del values[(day, 16)]
                values[(day, 18)] = -10
        if entity == "p24_in":
            for day in DAYS:
                del values[(day, 17)]
        await _import(hass, _power_meta("sensor." + entity), _power_rows(values))
    with freeze_time("2026-07-01T12:00:00+00:00"):
        for entity, state in (
            ("switch.psu24", "on"),
            ("switch.psu48", "on"),
            ("switch.dcdc", "off"),
        ):
            hass.states.async_set(entity, state)
        await async_wait_recording_done(hass)
    await _run_pinned(learner)
    for day in DAYS:
        ac = learner.data["daily_hours"][day]["ac"]
        dc = learner.data["daily_hours"][day]["dc"]
        assert ac[0] == 380  # 500 - 40 - 80 actual AC intake
        assert dc[0] == 292  # 200 + 32 + 60 actual DC output, no PSU losses
        assert ac[16] == 380 and dc[16] is None
        assert ac[17] is None and dc[17] == 292
        assert dc[18] is None
    assert learner.data["diagnostics"]["missing_statistics"] == []


async def test_psu_learning_prefers_hourly_energy_and_falls_back_to_power(hass):
    """Keep measured AC Wh and ON coverage per rail even without load history."""
    day = DAYS[-1]
    learner = _learner(
        hass,
        **{
            CONF_SUPPORT_DC24_ENERGY_ENTITY: "sensor.e24",
            CONF_SUPPORT_DC24_POWER_ENTITY: "sensor.p24",
            CONF_SUPPORT_DC24_SWITCH: "switch.psu24",
            CONF_SUPPORT_DC48_ENERGY_ENTITY: "sensor.e48",
            CONF_SUPPORT_DC48_POWER_ENTITY: "sensor.p48",
            CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
        },
    )
    for entity, increments in (
        ("sensor.e24", {(day, 0): 0.08, (day, 1): 0.005, (day, 2): 0.0}),
        ("sensor.e48", {(day, 0): 0.12, (day, 1): 0.0}),
    ):
        await _import(
            hass, _energy_meta(entity), _counter_rows({(DAYS[-2], 23): 0, **increments})
        )
    for entity, means in (
        (
            "sensor.p24",
            {(day, 0): 300, (day, 2): 300, (day, 3): 45, (day, 4): 100, (day, 5): 50},
        ),
        ("sensor.p48", {(day, 0): 400, (day, 1): 400, (day, 2): -10}),
    ):
        await _import(hass, _power_meta(entity), _power_rows(means))
    for hour, minute, entity, state in (
        (0, 0, "switch.psu24", "on"),
        (0, 0, "switch.psu48", "off"),
        (1, 0, "switch.psu24", "off"),
        (3, 30, "switch.psu24", "on"),
        (5, 0, "switch.psu24", "unavailable"),
    ):
        with freeze_time(_at(day, hour, minute)):
            hass.states.async_set(entity, state)
            await async_wait_recording_done(hass)

    await _run_pinned(learner)

    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        diag = learner.diagnostics()["psu_learning"]
        rows = learner.export_snapshot()["support_hours"][day]
    assert diag["24"]["hours"] == 6
    assert diag["24"]["ac_wh"] == pytest.approx(280)
    assert diag["24"]["on_hours"] == 2.5
    assert diag["24"]["on_w"] == pytest.approx(90)
    assert diag["48"]["hours"] == 2
    assert diag["48"]["ac_wh"] == pytest.approx(120)
    assert diag["48"]["on_hours"] == 0
    assert diag["48"]["on_w"] is None
    _assert_series(rows["24"], [80, 5, 0, 45, 100, 50] + [None] * 18)
    _assert_series(rows["48"], [120, 0] + [None] * 22)
    assert rows["on24"][:6] == [1, 0, 0, 0.5, 1, None]


@pytest.mark.parametrize(
    ("use_direct_dc", "direct_output", "expected_dc_w"),
    [
        (False, False, 114),
        (True, False, 54),
        (True, True, None),
    ],
)
async def test_dc_estimate_uses_signed_raw_load_and_respects_output_meter(
    hass, use_direct_dc, direct_output, expected_dc_w
):
    """Derive a separate DC estimate from AC input and physical output caps."""
    day = DAYS[-1]
    config = {
        CONF_DC_BALANCE_IN: ["sensor.dc_in"],
        CONF_DC_BALANCE_OUT: ["sensor.dc_out"],
        CONF_SUPPORT_DC24_POWER_ENTITY: "sensor.p24",
        CONF_SUPPORT_DC48_POWER_ENTITY: "sensor.p48",
        CONF_SUPPORT_DC24_SWITCH: "switch.psu24",
        CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
        CONF_DCDC_SWITCH: "switch.dcdc",
        CONF_INVERTER_LIMIT_ENTITY: "number.limit",
        CONF_PSU24_EFFICIENCY: 0.8,
        CONF_PSU24_MAX_CURRENT_A: 1.0,
        CONF_PSU24_OUTPUT_VOLTAGE_V: 24.0,
        CONF_PSU48_EFFICIENCY: 0.9,
        CONF_PSU48_MAX_CURRENT_A: 1.0,
        CONF_PSU48_OUTPUT_VOLTAGE_V: 50.0,
    }
    if use_direct_dc:
        config[CONF_DC_LOAD_ENTITY] = "sensor.dc_shunt"
    if direct_output:
        config[CONF_SUPPORT_DC48_OUTPUT_POWER_ENTITY] = "sensor.p48_out"
    learner = _learner(hass, **config)
    for entity, watts in (
        ("sensor.p24", 50),
        ("sensor.p48", 100),
        ("sensor.dc_shunt", -20),
        ("sensor.p48_out", 35),
    ):
        await _import(
            hass,
            _power_meta(entity),
            _power_rows({(day, hour): watts for hour in range(3)}),
        )
    for entity, kwh in (("sensor.dc_in", 0.06), ("sensor.dc_out", 0.02)):
        await _import(
            hass,
            _energy_meta(entity),
            _counter_rows({(day, hour): kwh for hour in range(3)}),
        )
    with freeze_time(_at(DAYS[0], 0) - timedelta(days=1)):
        hass.states.async_set("switch.psu24", "on")
        hass.states.async_set("switch.psu48", "on")
        hass.states.async_set("switch.dcdc", "off")
        await async_wait_recording_done(hass)
    with freeze_time(_at(day, 1, 30)):
        hass.states.async_set("switch.dcdc", "on")
        await async_wait_recording_done(hass)
    with freeze_time(_at(day, 2)):
        hass.states.async_set("switch.dcdc", "off")
        hass.states.async_set("switch.psu48", "on", {"assumed_state": True})
        await async_wait_recording_done(hass)

    await _run_pinned(learner)

    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        diag = learner.diagnostics()["dc_estimate"]
        estimate = learner.export_snapshot()["support_hours"][day]["dc"]
    # At midnight the caps allow 24 + 50 W. At 01:30 the parallel 24 V
    # sources no longer establish which one supplies the rail. At 02:00
    # the 48 V relay state is assumed.
    _assert_series(estimate, [expected_dc_w] + [None] * 23)
    if expected_dc_w is None:
        assert diag["hours"] == 0
        assert diag.get("mean_w") is None
        assert diag["last_usable_at"] is None
    else:
        assert diag["hours"] == 1
        assert diag["mean_w"] == pytest.approx(expected_dc_w)
        assert diag["last_usable_at"] == _at(day, 0).isoformat()
        assert learner.export_snapshot()["daily_hours"][day]["dc"][0] is None


async def test_psu_learning_keeps_historical_attribution_through_source_change(hass):
    """Use the original meter for past hours and only compatible rows for the forecast."""
    day = DAYS[-1]
    learner = _learner(
        hass,
        **{
            CONF_SUPPORT_DC48_POWER_ENTITY: "sensor.old_psu",
            CONF_SUPPORT_DC48_SWITCH: "switch.psu48",
        },
    )
    for entity, watts in (("sensor.old_psu", 100), ("sensor.new_psu", 160)):
        await _import(
            hass,
            _power_meta(entity),
            _power_rows({(day, hour): watts for hour in range(9, 14)}),
        )
    with freeze_time(_at(DAYS[0], 0) - timedelta(days=1)):
        hass.states.async_set("switch.psu48", "on")
        await async_wait_recording_done(hass)
    with patch.object(dt_util, "now", return_value=_at(DAYS[0], 0)):
        learner._capture_configuration(learner._raw_config())
    with patch.object(dt_util, "now", return_value=_at(day, 10, 30)):
        hass.config_entries.async_update_entry(
            learner.entry,
            data={
                **learner.entry.data,
                CONF_SUPPORT_DC48_POWER_ENTITY: "sensor.new_psu",
            },
        )
        learner._capture_configuration(learner._raw_config())

    await _run_pinned(learner)

    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        diag = learner.diagnostics()["psu_learning"]["48"]
        rows = learner.export_snapshot()["support_hours"][day]["48"]
    _assert_series(rows, [None] * 9 + [100, None, 160, 160, 160] + [None] * 10)
    assert diag["hours"] == 3
    assert diag["ac_wh"] == pytest.approx(480)
    assert diag["on_w"] == pytest.approx(160)


@pytest.mark.parametrize(
    ("counter_unit", "has_power", "expected_ac", "expected_dc", "expected_intake"),
    [
        ("kWh", True, 420, 60, 80),
        ("kWh", False, 420, None, 80),
        ("m³", True, 480, 60, 20),
    ],
)
async def test_psu24_counter_feeds_ac_cleaning_without_becoming_dc_measurement(
    hass, counter_unit, has_power, expected_ac, expected_dc, expected_intake
):
    day = DAYS[-1]
    config = {
        CONF_AC_LOAD_ENTITY: "sensor.house",
        CONF_DC_LOAD_ENTITY: "sensor.dc_shunt",
        CONF_SUPPORT_DC24_ENERGY_ENTITY: "sensor.counter24",
        CONF_SUPPORT_DC24_SWITCH: "switch.psu24",
        CONF_DCDC_SWITCH: "switch.dcdc",
    }
    if has_power:
        config[CONF_SUPPORT_DC24_POWER_ENTITY] = "sensor.p24"
    learner = _learner(hass, **config)
    for entity, watts in (
        ("sensor.house", 500),
        ("sensor.dc_shunt", 40),
        ("sensor.p24", 20),
    ):
        await _import(hass, _power_meta(entity), _power_rows({(day, 0): watts}))
    counter = _energy_meta("sensor.counter24")
    if counter_unit != "kWh":
        counter.update(unit_class="volume", unit_of_measurement=counter_unit)
    await _import(
        hass,
        counter,
        _counter_rows({(DAYS[-2], 23): 0, (day, 0): 0.08}),
    )
    with freeze_time(_at(DAYS[0], 0) - timedelta(days=1)):
        hass.states.async_set("switch.psu24", "on")
        hass.states.async_set("switch.dcdc", "off")
        await async_wait_recording_done(hass)

    await _run_pinned(learner)

    snapshot = learner.export_snapshot()
    assert snapshot["support_hours"][day]["24"][0] == pytest.approx(expected_intake)
    assert snapshot["daily_hours"][day]["ac"][0] == pytest.approx(expected_ac)
    if expected_dc is None:
        assert snapshot["daily_hours"][day]["dc"][0] is None
    else:
        assert snapshot["daily_hours"][day]["dc"][0] == pytest.approx(expected_dc)


@pytest.mark.parametrize("damaged", [None, [], {"2026-07-14": {"24": [80]}}])
async def test_damaged_support_store_retains_primary_profile_and_history(
    hass, _min_samples_2, damaged
):
    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(125)))
    await _run_pinned(learner)
    stored = {**learner.data, "support_hours": damaged}
    loaded = ProfileLearner(hass, learner.entry)

    with patch.object(loaded._store, "async_load", AsyncMock(return_value=stored)):
        await loaded.async_load()

    assert loaded.data["support_hours"] == {}
    assert loaded.data["profiles"]["ac"]["weekday"]["p50"] == [125] * 24
    assert loaded.data["daily_hours"] == stored["daily_hours"]
    assert loaded.data["configuration_epochs"] == stored["configuration_epochs"]
    assert loaded.data["computed_at"] == stored["computed_at"]


async def test_appliance_exclusion_and_coverage_rule(hass, _min_samples_2):
    """Status-only appliance (no LTS): running hours are excluded (D-C2).

    Hours before the entity's first recorded state are UNKNOWN, not
    "off": the first day (no washer history at all) stays completely
    unlearned, and day 2 loses hour 0 (history starts at 00:30).
    """
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.washer",
                    CONF_APPLIANCE_POWER_THRESHOLD_W: 100.0,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            )
        ],
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            CONF_DC_LOAD_ENTITY: "sensor.dc_load",
        },
    )
    await _import(hass, _power_meta("sensor.ac_load"), _power_rows(_all_hours(500.0)))
    await _import(hass, _power_meta("sensor.dc_load"), _power_rows(_all_hours(86.0)))
    # Non-numeric running state exercises the APPLIANCE_RUNNING_STATES fallback.
    for moment, state in (
        ("2026-07-12 00:30:00+00:00", "0"),
        ("2026-07-13 05:10:00+00:00", "running"),
        ("2026-07-13 07:20:00+00:00", "0"),
    ):
        with freeze_time(moment):
            hass.states.async_set("sensor.washer", state)
            await async_wait_recording_done(hass)

    await _run_pinned(learner)

    daily = learner.data["daily_hours"]
    for day in DAYS:
        _assert_series(daily[day]["dc"], [86.0] * 24)
    _assert_series(daily["2026-07-11"]["ac"], [None] * 24)
    day2 = [500.0] * 24
    day2[0] = None  # uncovered: first state at 00:30
    _assert_series(daily["2026-07-12"]["ac"], day2)
    day3 = [500.0] * 24
    for hour in (5, 6, 7):  # running 05:10-07:20
        day3[hour] = None
    _assert_series(daily["2026-07-13"]["ac"], day3)
    _assert_series(daily["2026-07-14"]["ac"], [500.0] * 24)

    profiles = learner.data["profiles"]
    assert profiles["ac"]["weekday"]["p50"][8] == 500.0
    # Tuesday remains a provisional estimate; excluded Monday is not a zero.
    assert profiles["ac"]["weekday"]["p50"][5] == 500.0
    assert profiles["ac"]["weekday"]["p80"][5] is None
    assert learner.data["diagnostics"]["missing_statistics"] == []


async def test_support_path_exclusions_end_to_end(hass, _min_samples_2):
    """D-C2 step 3 with real switch histories: dead rail, unmeasured PSU
    feed and uncovered support-switch history all exclude their hours."""
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            CONF_SUPPORT_DC24_SWITCH: "switch.psu24",
            CONF_DCDC_SWITCH: "switch.dcdc",
        },
    )
    await _import(hass, _power_meta("sensor.ac_load"), _power_rows(_all_hours(500.0)))
    for entity, moment, state in (
        ("switch.psu24", "2026-07-01 12:00:00+00:00", "off"),
        ("switch.psu24", "2026-07-12 08:00:00+00:00", "on"),
        ("switch.psu24", "2026-07-12 10:00:00+00:00", "off"),
        # The DC/DC history starts INSIDE the window -> day 1 uncovered.
        ("switch.dcdc", "2026-07-12 00:00:00+00:00", "on"),
        ("switch.dcdc", "2026-07-12 08:00:00+00:00", "off"),
        ("switch.dcdc", "2026-07-12 09:00:00+00:00", "on"),
        ("switch.dcdc", "2026-07-12 10:00:00+00:00", "off"),
        ("switch.dcdc", "2026-07-12 12:00:00+00:00", "on"),
    ):
        with freeze_time(moment):
            hass.states.async_set(entity, state)
            await async_wait_recording_done(hass)

    await _run_pinned(learner)

    daily = learner.data["daily_hours"]
    _assert_series(daily["2026-07-11"]["ac"], [None] * 24)  # uncovered history
    day2 = [500.0] * 24
    day2[8] = None  # PSU feeds while DC/DC off, unmeasured -> excluded
    day2[10] = None  # DC/DC off without PSU -> dead rail
    day2[11] = None
    _assert_series(daily["2026-07-12"]["ac"], day2)
    _assert_series(daily["2026-07-13"]["ac"], [500.0] * 24)
    _assert_series(daily["2026-07-14"]["ac"], [500.0] * 24)


async def test_bias_watchdog_and_future_daytypes(hass, _min_samples_2):
    """D-C9 watchdog on real data + holiday tagging + workday.check_date.

    A one-sided bias over LEARNING_BIAS_ALERT_DAYS days raises the
    learning_bias repair issue; a full "off" day of the workday sensor
    tags the Monday as weekend (holiday, §5.3); upcoming day types come
    from the check_date action.
    """
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            CONF_WORKDAY_ENTITY: "binary_sensor.workday",
        },
    )
    await _import(hass, _power_meta("sensor.ac_load"), _power_rows(_all_hours(500.0)))
    for moment, state in (
        ("2026-07-01 12:00:00+00:00", "on"),
        ("2026-07-13 00:00:00+00:00", "off"),  # Monday fully off -> holiday
        ("2026-07-14 00:00:00+00:00", "on"),
    ):
        with freeze_time(moment):
            hass.states.async_set("binary_sensor.workday", state)
            await async_wait_recording_done(hass)

    def _check_date(call) -> dict:
        return {"workday": call.data["check_date"] != "2026-07-17"}

    hass.services.async_register(
        "workday", "check_date", _check_date, supports_response=SupportsResponse.ONLY
    )

    # Watchdog state: 13 days of one-sided bias; the run appends yesterday.
    seeded_bins = {
        day_type: {"p50": [100.0] * 24, "p80": [110.0] * 24}
        for day_type in ("weekday", "weekend", "absence")
    }
    learner.data["profiles"] = {"ac": seeded_bins, "dc": None}
    # Matching binding, otherwise _apply_source_binding discards the seeded
    # bins as "learned from other entities" before the watchdog sees them.
    learner.data["source_entities"] = {"ac": ["sensor.ac_load"], "dc": []}
    learner.data["validation"]["ac"] = [
        {
            "day": (date(2026, 6, 28) + timedelta(days=offset)).isoformat(),
            "actual_wh": 500 * 24,
            "bias_w": -100.0,
            "mae_w": 100.0,
            "hours": 24,
            "forecast_basis": "published_before_hour",
        }
        for offset in range(13)
    ]

    learner.record_forecasts(
        [
            {
                "start": _at(DAYS[-1], hour).isoformat(),
                "daytype": "weekday",
                "ac": {"p50_w": 100, "p80_w": 110, "source": "learned"},
                "dc": {"p50_w": 50, "p80_w": None, "source": "static"},
            }
            for hour in range(24)
        ],
        _at(DAYS[-2], 23),
        None,
    )

    await _run_pinned(learner)

    # Yesterday (Tuesday): bins 100 W vs. cleaned actuals 500 W.
    last_entry = learner.data["validation"]["ac"][-1]
    assert last_entry == {
        "day": "2026-07-14",
        "actual_wh": 500 * 24,
        "bias_w": -400.0,
        "mae_w": 400.0,
        "hours": 24,
        "learned_hours": 24,
        "static_fallback_hours": 0,
        "forecast_basis": "published_before_hour",
        "p80_hours": 24,
        "p80_covered_hours": 0,
    }
    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, f"learning_bias_{learner.entry.entry_id}"
    )
    assert issue is not None
    assert issue.translation_key == "learning_bias"

    assert learner.data["day_log"]["2026-07-13"] == {
        "daytype": "weekend",  # holiday counts as weekend
        "vacation": False,
    }
    assert learner.data["day_log"]["2026-07-14"]["daytype"] == "weekday"
    assert learner.data["future_daytypes"] == {
        "2026-07-15": "weekday",
        "2026-07-16": "weekday",
        "2026-07-17": "weekend",
        "2026-07-18": "weekday",
    }
    assert learner.planning_daytype(date(2026, 7, 17)) == "weekend"
    assert learner.planning_daytype(date(2026, 7, 20)) == "weekday"


def test_vacation_static_fallback_is_reconstruction_only(hass) -> None:
    """Sparse absence bins reconstruct base load without inventing validation."""
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            "ac_base_load_w": 100.0,
            "ac_variable_load_w": 75.0,
            "ac_variable_start_hour": 6,
            "ac_variable_end_hour": 20,
        },
    )
    yesterday = "2026-07-14"
    learner.data["daily_hours"][yesterday] = {
        "ac": [120.0] * 24,
        "dc": None,
    }
    learner.data["profiles"] = {"ac": None, "dc": None}

    learner._validate_yesterday(
        date(2026, 7, 15),
        {yesterday: DAY_TYPE_ABSENCE},
        learner._raw_config(),
    )

    assert learner.data["validation"]["ac"] == []
    assert learner.diagnostics()["validation"]["ac"] is None
    assert learner.export_snapshot()["reconstruction"]["ac"][-1] == {
        "forecast_basis": "reconstructed",
        "day": yesterday,
        "bias_w": -20.0,
        "mae_w": 20.0,
        "hours": 24,
        "learned_hours": 0,
        "static_fallback_hours": 24,
    }


def test_static_reconstruction_honours_window_across_midnight(hass) -> None:
    """Reconstruction shares the production fallback's wrapped-window semantics."""
    learner = _learner(
        hass,
        **{
            CONF_AC_LOAD_ENTITY: "sensor.ac_load",
            "ac_base_load_w": 100.0,
            "ac_variable_load_w": 50.0,
            "ac_variable_start_hour": 20,
            "ac_variable_end_hour": 6,
        },
    )
    yesterday = "2026-07-14"
    actual = [100.0] * 24
    for hour in (*range(0, 6), *range(20, 24)):
        actual[hour] = 150.0
    learner.data["daily_hours"][yesterday] = {"ac": actual, "dc": None}
    learner.data["profiles"] = {"ac": None, "dc": None}

    learner._validate_yesterday(
        date(2026, 7, 15),
        {yesterday: "weekday"},
        learner._raw_config(),
    )

    assert learner.data["validation"]["ac"] == []
    validation = learner.diagnostics()["reconstruction"]["ac"]
    assert validation["bias_w"] == 0.0
    assert validation["mae_w"] == 0.0
    assert validation["static_fallback_hours"] == 24


@pytest.mark.parametrize("root_in_house", [True, False])
async def test_cascade_learning_preserves_historical_attribution(
    hass, _min_samples_2, root_in_house
):
    """F-CASCADE-CONSUMPTION: rebuild actual recorder samples after topology changes.

    Exercise pass-through, a battery-fed terminal with root off, an unrelated
    load, and roots inside/outside the house measuring point.
    """
    from homeassistant.config_entries import ConfigSubentry

    from custom_components.battery_manager.const import (
        CONF_CASCADE_MEMBER_IDS,
        CONF_CASCADE_TERMINAL_LOAD_ID,
        SUBENTRY_TYPE_CASCADE,
    )

    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    for sid in ("b1", "b2", "terminal", "standalone"):
        assert hass.config_entries.async_add_subentry(
            learner.entry,
            ConfigSubentry(
                subentry_id=sid,
                subentry_type=SUBENTRY_TYPE_LOAD,
                title=sid,
                unique_id=None,
                data={
                    CONF_LOAD_POWER_ENTITY: f"sensor.{sid}",
                    CONF_LOAD_IN_HOUSE: root_in_house if sid == "b1" else True,
                },
            ),
        )
    house = _all_hours(510.0 if root_in_house else 56.0)
    root = _all_hours(454.0)
    for day in DAYS:
        house[(day, 10)] = 56.0
        root[(day, 10)] = 0.0
    for sid, values in (
        ("house", house),
        ("b1", root),
        ("b2", _all_hours(451.0)),
        ("terminal", _all_hours(451.0)),
        ("standalone", _all_hours(20.0)),
    ):
        await _import(hass, _power_meta(f"sensor.{sid}"), _power_rows(values))

    cascade = ConfigSubentry(
        subentry_id="chain",
        subentry_type=SUBENTRY_TYPE_CASCADE,
        title="Chain",
        unique_id=None,
        data={
            CONF_CASCADE_MEMBER_IDS: ["b1", "b2"],
            CONF_CASCADE_TERMINAL_LOAD_ID: "terminal",
        },
    )
    assert hass.config_entries.async_add_subentry(learner.entry, cascade)
    with patch.object(dt_util, "now", return_value=_at(DAYS[0], 0)):
        learner._capture_configuration(learner._raw_config())
    # Change wiring before the last day has been learned. The previous epoch
    # must still supply the old attribution for pending historical hours.
    assert hass.config_entries.async_remove_subentry(learner.entry, "chain")
    with patch.object(dt_util, "now", return_value=_at(DAYS[-1], 10, 30)):
        learner._capture_configuration(learner._raw_config())
    await _run_pinned(learner)
    for day in DAYS[:-1]:
        _assert_series(learner.data["daily_hours"][day]["ac"], [36.0] * 24)
    expected = [36.0] * 10 + [None] + [0.0] * 13
    _assert_series(learner.data["daily_hours"][DAYS[-1]]["ac"], expected)

    from copy import deepcopy

    previous = deepcopy(learner.data["daily_hours"])
    assert hass.config_entries.async_add_subentry(learner.entry, cascade)
    await _run_pinned(learner)
    assert learner.data["daily_hours"] == previous
    # The partial epoch boundary remains unknown even after a gap retry.
    assert learner.diagnostics()["excluded_hours"][DAYS[-1]]["ac"]["10"] == [
        "historical_context_missing"
    ]


async def test_explicit_repair_only_changes_confirmed_ac_days(hass, _min_samples_2):
    """R4: operator-confirmed history repairs AC only and survives reload."""
    from copy import deepcopy

    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(80.0)))
    await _run_pinned(learner)
    # Emulate erroneous old cleaning and independently learned DC history.
    for day in DAYS:
        learner.data["daily_hours"][day] = {"ac": [0.0] * 24, "dc": [51.0] * 24}
        learner.data["daily_durations"].setdefault(day, {})["dc"] = [1.0] * 24
    learner.data["profiles"]["dc"] = {"weekday": {"p50": [51.0] * 24}}
    learner.data["source_entities"]["dc"] = ["sensor.old_dc"]
    learner.data["learned_sources"]["dc"].update(
        direct="sensor.old_dc", active=True, all=["sensor.old_dc"]
    )
    learner.data["samples"]["dc"] = {"weekday": [4] * 24}
    learner.data["ac_valid_since"] = PINNED_NOW.isoformat()
    previous = deepcopy(learner.data)
    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        await learner.async_repair_history(date.fromisoformat(DAYS[2]))
    for day in DAYS[:2]:
        assert learner.data["daily_hours"][day] == previous["daily_hours"][day]
    for day in DAYS[2:]:
        assert learner.data["daily_hours"][day]["ac"] == [80.0] * 24
    for day in DAYS:
        assert learner.data["daily_hours"][day]["dc"] == [51.0] * 24
    assert learner.data["day_log"] == previous["day_log"]
    assert learner.data["configuration_epochs"] == previous["configuration_epochs"]
    assert learner.data["profiles"]["dc"] == previous["profiles"]["dc"]
    assert learner.data["learned_sources"]["dc"] == previous["learned_sources"]["dc"]
    assert learner.data["source_entities"]["dc"] == ["sensor.old_dc"]
    assert learner.data["profiles"]["ac"]["weekday"]["p50"] == [80.0] * 24
    reloaded = ProfileLearner(hass, learner.entry)
    await reloaded.async_load()
    assert reloaded.data == learner.data


@pytest.mark.parametrize("failure", ["timeout", "empty", "save"])
async def test_repair_failure_preserves_previous_state(hass, failure):
    """R4: failed/empty repairs never publish or persist partial replacement."""
    from copy import deepcopy
    from unittest.mock import AsyncMock

    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(80.0)))
    await _run_pinned(learner)
    previous = deepcopy(learner.data)
    if failure == "timeout":
        context = patch.object(learner, "_fetch_days", side_effect=TimeoutError)
        error = TimeoutError
    elif failure == "empty":
        context = patch.object(learner, "_fetch_days", new=AsyncMock())
        error = ValueError
    else:
        context = patch.object(learner._store, "async_save", side_effect=OSError)
        error = OSError
    with (
        patch.object(dt_util, "now", return_value=PINNED_NOW),
        context,
        pytest.raises(error),
    ):
        await learner.async_repair_history(date.fromisoformat(DAYS[2]))
    assert learner.data == previous
    assert learner._repairing is False


async def test_failed_second_epoch_retries_whole_missing_day(hass, _min_samples_2):
    """A recorder failure between epoch slices cannot freeze a partial day."""

    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(80.0)))
    with patch.object(dt_util, "now", return_value=_at(DAYS[0], 0)):
        learner._capture_configuration(learner._raw_config())
    hass.config_entries.async_update_entry(
        learner.entry, options={CONF_AC_LOAD_ENTITY: "sensor.other"}
    )
    await _import(hass, _power_meta("sensor.other"), _power_rows(_all_hours(120.0)))
    with patch.object(dt_util, "now", return_value=_at(DAYS[-1], 10, 30)):
        learner._capture_configuration(learner._raw_config())
    original = ProfileLearner._fetch_days
    calls = 0

    async def fail_second(worker, *args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise TimeoutError
        await original(worker, *args)

    with patch.object(ProfileLearner, "_fetch_days", new=fail_second):
        await _run_pinned(learner)
    assert learner.data["daily_hours"] == {}
    assert learner.data["day_log"] == {}
    await _run_pinned(learner)
    assert (
        learner.data["daily_hours"][DAYS[-1]]["ac"]
        == [80.0] * 10 + [None] + [120.0] * 13
    )


async def test_recent_gap_retry_recovers_late_statistics_without_rewriting_samples(
    hass,
):
    """Late recorder values repair holes, never rewrite accepted history."""
    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    values = _all_hours(80.0)
    del values[(DAYS[-1], 8)]
    await _import(hass, _power_meta("sensor.house"), _power_rows(values))
    await _run_pinned(learner)
    assert learner.data["daily_hours"][DAYS[-1]]["ac"][8] is None
    assert learner.diagnostics()["excluded_hours"][DAYS[-1]]["ac"]["8"] == [
        "measurement_missing"
    ]
    # The DB now contains the missing observation and a changed old observation.
    await _import(
        hass,
        _power_meta("sensor.house"),
        _power_rows(
            {
                (DAYS[-1], 8): 90.0,
                (DAYS[-1], 9): 999.0,
            }
        ),
    )
    await _run_pinned(learner)
    assert learner.data["daily_hours"][DAYS[-1]]["ac"][8:10] == [90.0, 80.0]
    assert "8" not in learner.diagnostics()["excluded_hours"][DAYS[-1]]["ac"]
    assert learner.diagnostics()["minimum_samples"]["weekday"] == 10
    # Once complete, the day no longer needs a history fetch.
    with (
        patch.object(learner, "_fetch_days", side_effect=AssertionError("refetch")),
        patch.object(dt_util, "now", return_value=PINNED_NOW),
    ):
        await learner._run_learning()


async def test_gap_retry_is_bounded_to_seven_local_days(hass):
    """A late sample seven days old is recoverable; eight days old is retained unknown."""
    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    values = _all_hours(80.0)
    for day in DAYS[:2]:
        del values[(day, 8)]
    await _import(hass, _power_meta("sensor.house"), _power_rows(values))
    await _run_pinned(learner)
    await _import(
        hass,
        _power_meta("sensor.house"),
        _power_rows({(day, 8): 90.0 for day in DAYS[:2]}),
    )
    # Keep both dates in the window, but only the second within the retry horizon.
    hass.config_entries.async_update_entry(
        learner.entry, options={CONF_LEARNING_WINDOW_DAYS: 8}
    )
    with patch.object(dt_util, "now", return_value=PINNED_NOW + timedelta(days=4)):
        await learner._run_learning()
    assert learner.data["daily_hours"][DAYS[0]]["ac"][8] is None
    assert learner.data["daily_hours"][DAYS[1]]["ac"][8] == 90.0
    assert DAYS[0] not in learner.diagnostics()["excluded_hours"]


async def test_meter_behind_switched_supply_only_cleans_proven_hours(hass):
    day = DAYS[1]
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.phase",
                    "power_entity": "sensor.plug",
                    "supply_switch": "switch.supply",
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            )
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.ac", CONF_DC_LOAD_ENTITY: "sensor.dc"},
    )
    for entity, value in (("sensor.ac", 500.0), ("sensor.dc", 125.0)):
        await _import(hass, _power_meta(entity), _power_rows(_all_hours(value)))
    # Row in hour 0 contradicts confirmed off. Hour 4 contains only a partial
    # meter report. Neither can be extrapolated across its full hour.
    await _import(
        hass,
        _power_meta("sensor.plug"),
        _power_rows({(day, 0): 5, (day, 4): 40, (day, 5): 40}),
    )
    for hour, minute, entity, state in (
        (0, 0, "switch.supply", "off"),
        (0, 0, "sensor.plug", "unavailable"),
        (2, 15, "switch.supply", "on"),
        (4, 15, "sensor.plug", "40"),
        (6, 0, "switch.supply", "unknown"),
        (6, 0, "sensor.plug", "unavailable"),
        # A positive value published before the off edge is held in HA.
        # Only the fresh post-edge report contradicts the respective off hour.
        (6, 50, "sensor.plug", "40"),
        (7, 0, "switch.supply", "off"),
        (8, 5, "sensor.plug", "2"),
        (8, 7, "sensor.plug", "unavailable"),
    ):
        with freeze_time(_at(day, hour, minute)):
            attrs = {"unit_of_measurement": "W"} if entity == "sensor.plug" else {}
            hass.states.async_set(entity, state, attrs)
            await async_wait_recording_done(hass)
    await _run_pinned(learner)
    daily = learner.data["daily_hours"]
    assert daily[DAYS[0]]["ac"] == [None] * 24
    assert daily[day]["ac"][:10] == [
        None,
        500,
        None,
        None,
        None,
        460,
        None,
        500,
        None,
        500,
    ]
    assert daily[day]["dc"] == [125] * 24
    assert daily[DAYS[0]]["dc"] == [125] * 24
    reasons = learner.data["diagnostics"]["excluded_hours"][day]
    assert reasons["ac"]["3"] == ["appliance_unresolved"]
    assert not reasons["dc"]


@pytest.mark.parametrize("strict", [False, True])
async def test_meter_gap_preserves_legacy_or_explicit_suspension(hass, strict):
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.program_status",
                    "power_entity": "sensor.appliance_power",
                    **({"suspend_on_missing": True} if strict else {}),
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Dishwasher",
                unique_id=None,
            )
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.ac", CONF_DC_LOAD_ENTITY: "sensor.dc"},
    )
    for entity, value in (("sensor.ac", 400), ("sensor.dc", 150)):
        await _import(hass, _power_meta(entity), _power_rows(_all_hours(value)))
    await _import(
        hass, _power_meta("sensor.appliance_power"), _power_rows({(DAYS[0], 0): 50})
    )
    # Reuse an existing configuration epoch in the pre-supply-switch format.
    # Its accepted attribution must survive an upgrade with unchanged bindings.
    if not strict:
        with patch.object(dt_util, "now", return_value=PINNED_NOW):
            learner._capture_configuration(learner._raw_config())
            epoch = learner.data["configuration_epochs"][0]
            epoch["appliances"] = [
                {"detection_entity": "sensor.appliance_power", "power_threshold_w": 10}
            ]
            epoch["fingerprint"] = "previous schema"
    await _run_pinned(learner)
    hour = learner.data["daily_hours"][DAYS[0]]
    assert hour["ac"][:2] == [350, None if strict else 400]
    assert hour["dc"][:2] == [150, 150]
    epoch = learner.data["configuration_epochs"][-1]
    assert epoch["appliances"][0]["suspend_on_missing"] is strict


async def test_ac_learns_when_zero_power_and_confirmed_off_cover_the_hour(hass):
    day = DAYS[0]
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.phase",
                    CONF_APPLIANCE_POWER_ENTITY: "sensor.plug",
                    "supply_switch": "switch.supply",
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            ),
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.house"},
    )
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(500)))
    for hour, minute, relay, watts in (
        (0, 0, "on", "0"),
        (0, 20, "off", "unavailable"),
        (1, 15, "on", None),
        (2, 0, None, "20"),
        (2, 20, "off", "unavailable"),
    ):
        with freeze_time(_at(day, hour, minute)):
            if relay is not None:
                hass.states.async_set("switch.supply", relay)
            if watts is not None:
                hass.states.async_set(
                    "sensor.plug", watts, {"unit_of_measurement": "W"}
                )
            await async_wait_recording_done(hass)
    await _run_pinned(learner)
    assert learner.data["daily_hours"][day]["ac"][:4] == [500, None, None, 500]


@pytest.mark.parametrize("suspend", [False, True])
async def test_offline_opt_in_requires_joint_explicit_shutdown_in_one_recorder_run(
    hass, suspend
):
    day = DAYS[0]
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.phase",
                    CONF_APPLIANCE_POWER_ENTITY: "sensor.plug",
                    CONF_APPLIANCE_OFFLINE_WHEN_OFF: True,
                    CONF_APPLIANCE_SUSPEND_ON_MISSING: suspend,
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            ),
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.house", CONF_DC_LOAD_ENTITY: "sensor.dc"},
    )
    recorder = get_instance(hass)

    def historical_runs():
        with recorder.get_session() as session:
            session.add_all(
                [
                    RecorderRuns(start=_at(day, 0), end=_at(day, 7)),
                    RecorderRuns(start=_at(day, 7, 15), end=_at(day, 12)),
                ]
            )
            session.commit()

    await recorder.async_add_executor_job(historical_runs)
    for entity, watts in (("sensor.house", 500), ("sensor.dc", 125)):
        await _import(hass, _power_meta(entity), _power_rows(_all_hours(watts)))
    await _import(hass, _power_meta("sensor.plug"), _power_rows({(day, 1): 40}))
    for hour, minute, phase, watts, unit in (
        (0, 5, "off", "0", "W"),
        (0, 30, "unavailable", "unavailable", "W"),
        (3, 5, "running", None, "W"),
        (3, 10, "unavailable", None, "W"),
        (4, 20, "power_off", "0", "V"),
        (4, 30, "unavailable", "unavailable", "V"),
        (5, 20, "power_off", "0", "kW"),
        (5, 30, "unavailable", "unavailable", "kW"),
        (9, 50, "power_off", "0", "W"),
        (10, 30, "unavailable", "unavailable", "W"),
        (11, 15, "power_off", "0", "W"),
    ):
        with freeze_time(_at(day, hour, minute)):
            hass.states.async_set("sensor.phase", phase)
            if watts is not None:
                hass.states.async_set(
                    "sensor.plug", watts, {"unit_of_measurement": unit}
                )
            await async_wait_recording_done(hass)
    await _run_pinned(learner)

    daily = learner.data["daily_hours"][day]
    assert daily["ac"][:11] == [
        None,
        None,
        None if suspend else 500,
        None,
        None,
        None,
        None if suspend else 500,
        None,
        None,
        None,
        None if suspend else 500,
    ]
    if not suspend:
        # A real zero publication can complete an offline hour, but it
        # cannot establish power past the recorded end of this run.
        assert daily["ac"][11:13] == [500, None]
    assert daily["dc"] == [125] * 24


async def test_appliance_counter_uses_adjacent_rows_within_its_binding(hass):
    day = DAYS[0]
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.phase",
                    CONF_APPLIANCE_ENERGY_ENTITY: "sensor.usage",
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            ),
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.house"},
    )
    previous_day = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(500)))
    await _import(
        hass,
        _energy_meta("sensor.usage"),
        [
            {"start": _at(previous_day, 23), "sum": 4.0, "state": 4.0},
            {"start": _at(day, 0), "sum": 4.0, "state": 4.0},
            {"start": _at(day, 1), "sum": 4.125, "state": 4.125},
            {"start": _at(day, 2), "sum": 4.125, "state": 4.125},
            {"start": _at(day, 4), "sum": 4.250, "state": 4.250},
            {"start": _at(day, 5), "sum": 4.375, "state": 0.125},
            {"start": _at(day, 6), "sum": 4.500, "state": 0.250},
            {"start": _at(day, 7), "sum": 4.500, "state": 0.250},
        ],
    )
    with freeze_time(_at(day, 7, 20)):
        hass.states.async_set("sensor.phase", "running")
        await async_wait_recording_done(hass)
    await _run_pinned(learner)
    _assert_series(
        learner.data["daily_hours"][day]["ac"][:8],
        [None, 375, 500, None, None, None, 375, None],
    )


@pytest.mark.parametrize(
    ("zero_source", "watts"),
    [
        ("counter", "unavailable"),
        ("counter", "0"),
        ("lts", None),
        ("history", "0"),
        ("relay", "unavailable"),
        ("below-threshold", None),
    ],
)
async def test_appliance_zero_energy_conflict_excludes_only_ac(
    hass, zero_source, watts
):
    day = DAYS[0]
    below_threshold = zero_source == "below-threshold"
    appliance = {
        CONF_APPLIANCE_DETECTION_ENTITY: "sensor.phase",
        CONF_APPLIANCE_SUSPEND_ON_MISSING: True,
    }
    if not below_threshold:
        appliance[CONF_APPLIANCE_POWER_ENTITY] = "sensor.plug"
    if zero_source in {"counter", "below-threshold"}:
        appliance[CONF_APPLIANCE_ENERGY_ENTITY] = "sensor.usage"
    if zero_source == "relay":
        appliance["supply_switch"] = "switch.supply"
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data=appliance,
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            ),
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.house", CONF_DC_LOAD_ENTITY: "sensor.dc"},
    )
    for entity, value in (("sensor.house", 500), ("sensor.dc", 125)):
        await _import(hass, _power_meta(entity), _power_rows(_all_hours(value)))
    if zero_source == "lts":
        await _import(
            hass, _power_meta("sensor.plug"), _power_rows({(day, 1): 0, (day, 2): 0})
        )
    if zero_source in {"counter", "below-threshold"}:
        await _import(
            hass,
            _energy_meta("sensor.usage"),
            _counter_rows(
                {
                    (day, hour): 0
                    for hour in range(3)
                    if hour != 1 or not below_threshold
                }
            ),
        )
    with freeze_time(_at(day, 0)):
        if watts is not None:
            hass.states.async_set("sensor.plug", watts, {"unit_of_measurement": "W"})
        if zero_source == "relay":
            hass.states.async_set("switch.supply", "off")
        await async_wait_recording_done(hass)
    attrs = {"unit_of_measurement": "W"} if below_threshold else {}
    with freeze_time(_at(day, 1, 15)):
        hass.states.async_set(
            "sensor.phase",
            "5" if below_threshold else "paused" if zero_source == "lts" else "running",
            attrs,
        )
        await async_wait_recording_done(hass)
    with freeze_time(_at(day, 1, 45)):
        hass.states.async_set("sensor.phase", "0" if below_threshold else "off", attrs)
        if zero_source == "lts":
            hass.states.async_set("sensor.plug", "0", {"unit_of_measurement": "W"})
        await async_wait_recording_done(hass)

    await _run_pinned(learner)

    daily = learner.data["daily_hours"][day]
    assert daily["ac"][1] is None
    assert daily["ac"][2] == 500
    assert daily["dc"] == [125] * 24
    assert learner.data["diagnostics"]["excluded_hours"][day]["ac"]["1"] == [
        "appliance_unresolved"
    ]


async def test_appliance_zero_statistics_require_timely_power_after_supply_edge(hass):
    day = DAYS[0]
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.phase",
                    CONF_APPLIANCE_POWER_ENTITY: "sensor.plug",
                    "supply_switch": "switch.supply",
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            ),
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.house"},
    )
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(500)))
    await _import(
        hass,
        _power_meta("sensor.plug"),
        _power_rows({(day, hour): 0 for hour in range(6)}),
    )
    for hour, minute, relay, watts in (
        (0, 0, "on", None),
        (0, 30, None, "0"),
        (2, 15, "off", None),
        (2, 45, "on", None),
        (4, 30, None, "0.0"),
    ):
        with freeze_time(_at(day, hour, minute)):
            if relay is not None:
                hass.states.async_set("switch.supply", relay)
            if watts is not None:
                hass.states.async_set(
                    "sensor.plug", watts, {"unit_of_measurement": "W"}
                )
            await async_wait_recording_done(hass)

    await _run_pinned(learner)

    assert learner.data["daily_hours"][day]["ac"][:6] == [
        None,
        500,
        None,
        None,
        None,
        500,
    ]


async def test_appliance_counter_rejects_adjusted_sum_disagreeing_with_register(hass):
    day = DAYS[0]
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_APPLIANCE_DETECTION_ENTITY: "sensor.phase",
                    CONF_APPLIANCE_ENERGY_ENTITY: "sensor.usage",
                },
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            ),
        ],
        **{CONF_AC_LOAD_ENTITY: "sensor.house"},
    )
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(500)))
    await _import(
        hass,
        {**_energy_meta("sensor.usage"), "unit_of_measurement": "Wh"},
        [
            {"start": _at(day, hour), "sum": total, "state": state}
            for hour, (total, state) in enumerate(
                [(10100, 100), (10300, 200), (10300, 250), (10375, 325), (10375, 325)]
            )
        ],
    )

    await _run_pinned(learner)

    _assert_series(
        learner.data["daily_hours"][day]["ac"][:5], [None, None, None, 425, 500]
    )


@pytest.mark.parametrize("with_power", [False, True])
async def test_psu_counter_gap_reset_and_zero_use_single_physical_hours(
    hass, with_power
):
    """Use only the immediately preceding UTC sum, including at the query edge."""
    day = DAYS[0]
    counter, power = "sensor.energy", "sensor.watts"
    learner = _learner(
        hass,
        **{
            CONF_SUPPORT_DC24_ENERGY_ENTITY: counter,
            CONF_SUPPORT_DC24_POWER_ENTITY: power if with_power else None,
            CONF_AC_LOAD_ENTITY: "sensor.house",
        },
    )
    rows = [
        {"start": _at(day, 0) + timedelta(hours=h), "sum": total, "state": state}
        for h, total, state in (
            (-1, 1000, 1000),
            (0, 1080, 1080),
            (1, 1180, 1180),
            # No 02 row. 03's change includes the previous missing hour.
            (3, 1380, 1380),
            (4, 1380, 1380),
            (5, 5, 5),
            (6, 65, 65),
            (7, 85, 20),
            (8, 105, 40),
        )
    ]
    await _import(hass, {**_energy_meta(counter), "unit_of_measurement": "Wh"}, rows)
    if with_power:
        await _import(
            hass,
            {**_power_meta(power), "unit_of_measurement": "kW"},
            _power_rows({(day, h): 0.1 for h in range(9)}),
        )
    await _import(
        hass,
        _power_meta("sensor.house"),
        _power_rows({(day, h): 500 for h in range(9)}),
    )
    await _run_pinned(learner)
    fallback = 100 if with_power else None
    expected = [80, 100, fallback, fallback, 0, fallback, 60, fallback, 20]
    _assert_series(learner.data["support_hours"][day]["24"][:9], expected)
    _assert_series(
        learner.data["daily_hours"][day]["ac"][:9],
        [500 - wh if wh is not None else None for wh in expected],
    )


async def test_psu_first_counter_reading_and_voltage_do_not_become_power(hass):
    day = DAYS[-1]
    learner = _learner(
        hass,
        **{
            CONF_SUPPORT_DC24_ENERGY_ENTITY: "sensor.counter",
            CONF_SUPPORT_DC24_POWER_ENTITY: "sensor.voltage",
            CONF_SUPPORT_DC48_POWER_ENTITY: "sensor.alt",
        },
    )
    await _import(
        hass,
        _energy_meta("sensor.counter"),
        _counter_rows({(day, 0): 20, (day, 1): 0.06}),
    )
    await _import(
        hass,
        {
            **_power_meta("sensor.voltage"),
            "unit_class": "voltage",
            "unit_of_measurement": "V",
        },
        _power_rows({(day, 0): 52, (day, 1): 52}),
    )
    await _import(hass, _power_meta("sensor.alt"), _power_rows({(day, 0): 45}))
    await _run_pinned(learner)
    measurements = learner.data["support_hours"][day]
    _assert_series(measurements["24"][:2], [None, 60])
    assert measurements["48"][0] == 45


@pytest.mark.parametrize(
    ("day", "hours", "expected"),
    [
        ("2026-03-29", (1, 2, 3), [80, None, 100]),
        ("2026-10-25", (2,), [180]),
    ],
)
async def test_psu_dst_uses_each_counter_or_power_row_once(hass, day, hours, expected):
    await hass.config.async_set_time_zone("Europe/Berlin")
    start = _at(day, 0)
    # First physical hour metered, second replaced by the 100 W mean.
    rows = [
        {"start": start - timedelta(hours=1), "sum": 2},
        {"start": start, "sum": 2.08},
    ]
    fallback = [{"start": start + timedelta(hours=h), "mean": 100} for h in (0, 1)]
    values = history_profile._rows_to_hour_map(
        rows,
        {"has_sum": True, "statistics_unit_of_measurement": "kWh"},
        fallback=fallback,
    )
    series = history_profile._day_series(values, day)
    _assert_series([series[h] for h in hours], expected)


@pytest.mark.parametrize("stage", ["fetch", "save", "fetch_error", "save_error"])
async def test_repair_owns_only_learning_fields_during_runtime_changes(
    hass, monkeypatch, stage
):
    """Both a repair and a rollback must retain independent switch changes."""
    learner = _learner(hass, **{CONF_AC_LOAD_ENTITY: "sensor.house"})
    await _import(hass, _power_meta("sensor.house"), _power_rows(_all_hours(80)))
    await _run_pinned(learner)
    day = DAYS[-1]
    learner.data["daily_hours"][day]["ac"] = [35] * 24
    old_tag = learner.data["day_log"][day].copy()
    snapshots = []
    save = learner._store.async_save
    fetch = ProfileLearner._fetch_days

    async def change():
        assert learner.data["daily_hours"][day]["ac"] == [35] * 24
        await learner.async_set_vacation(True)
        pred = {"p50_w": 100, "p80_w": None, "source": "static"}
        learner.record_forecasts(
            [
                {
                    "start": (PINNED_NOW + timedelta(hours=1)).isoformat(),
                    "daytype": "absence",
                    "ac": pred,
                    "dc": pred,
                }
            ],
            PINNED_NOW,
            None,
        )
        if stage.endswith("error"):
            raise OSError("injected repair failure")

    async def run_fetch(worker, *args):
        if stage.startswith("fetch"):
            await change()
        await fetch(worker, *args)

    async def run_save(data):
        if stage.startswith("save"):
            await change()
        await save(data)
        snapshots.clear()

    monkeypatch.setattr(
        learner._store,
        "async_delay_save",
        lambda retrieve, delay: snapshots.append(retrieve()),
    )
    monkeypatch.setattr(learner._store, "async_save", run_save)
    monkeypatch.setattr(ProfileLearner, "_fetch_days", run_fetch)
    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        if stage.endswith("error"):
            with pytest.raises(OSError):
                await learner.async_repair_history(date.fromisoformat(day))
        else:
            await learner.async_repair_history(date.fromisoformat(day))
    if snapshots:
        await save(snapshots[-1])
    restored = ProfileLearner(hass, learner.entry)
    await restored.async_load()
    for owner in (learner, restored):
        assert owner.vacation_active
        assert (
            owner.data["forecast_hours"]["2026-07-15"]["ac"]["13"]["daytype"]
            == "absence"
        )
        assert owner.data["day_log"][day] == old_tag
        assert (
            owner.data["daily_hours"][day]["ac"]
            == [35 if stage.endswith("error") else 80] * 24
        )


async def test_psu_prior_hour_preserves_household_balance_and_state_fallbacks(hass):
    """Only PSU counters may use the pre-window row as hourly evidence."""
    day = DAYS[0]
    prior = _at(day, 0) - timedelta(hours=1)
    learner = _learner(
        hass,
        subentries=[
            ConfigSubentryData(
                data={
                    CONF_LOAD_IN_HOUSE: True,
                    CONF_LOAD_POWER_ENTITY: "sensor.heater",
                    CONF_LOAD_CONTROL_SWITCH: "switch.heater",
                    CONF_LOAD_POWER_W: 120,
                },
                subentry_type=SUBENTRY_TYPE_LOAD,
                title="Heater",
                unique_id=None,
            ),
            ConfigSubentryData(
                data={CONF_APPLIANCE_DETECTION_ENTITY: "sensor.washer"},
                subentry_type=SUBENTRY_TYPE_APPLIANCE,
                title="Washer",
                unique_id=None,
            ),
        ],
        **{
            CONF_AC_BALANCE_IN: ["sensor.house"],
            CONF_SUPPORT_DC24_ENERGY_ENTITY: "sensor.psu",
        },
    )
    for entity in ("sensor.heater", "sensor.washer"):
        await _import(hass, _power_meta(entity), [{"start": prior, "mean": 250}])
    for entity, increment in (("sensor.house", 0.50), ("sensor.psu", 0.08)):
        await _import(
            hass,
            _energy_meta(entity),
            _counter_rows(
                {
                    (prior.date().isoformat(), 23): 50,
                    (day, 0): increment,
                    (day, 1): increment,
                }
            ),
        )
    with freeze_time(prior):
        hass.states.async_set("switch.heater", "on")
        hass.states.async_set("sensor.washer", "0")
        await async_wait_recording_done(hass)
    with freeze_time(_at(day, 1, 10)):
        hass.states.async_set("sensor.washer", "running")
        await async_wait_recording_done(hass)

    await _run_pinned(learner)

    # HA change uses the house meter's original baseline. The PSU subtracts
    # another 80 Wh, the nominal switched load 120 Wh. Running hour excluded.
    _assert_series(learner.data["support_hours"][day]["24"][:2], [80, 80])
    _assert_series(learner.data["daily_hours"][day]["ac"][:2], [300, None])


async def test_ac_repair_keeps_tags_then_regular_learning_reclassifies_both_paths(hass):
    day = DAYS[0]
    learner = _learner(
        hass, **{CONF_AC_LOAD_ENTITY: "sensor.ac", CONF_DC_LOAD_ENTITY: "sensor.dc"}
    )
    await _import(hass, _power_meta("sensor.ac"), _power_rows(_all_hours(80)))
    await _import(hass, _power_meta("sensor.dc"), _power_rows(_all_hours(50)))
    await _run_pinned(learner)
    expected_type = learner.data["day_log"][day]["daytype"]
    old_ac = learner.data["profiles"]["ac"][expected_type]["p50"].copy()
    old_dc = learner.data["profiles"]["dc"][expected_type]["p50"].copy()
    old_samples = learner.data["samples"]["dc"][expected_type].copy()
    learner.data["presence"]["intervals"] = [
        {
            "start": _at(day, 0).timestamp(),
            "end": _at(day, 12).timestamp(),
            "kind": "vacation",
        }
    ]
    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        await learner.async_repair_history(date.fromisoformat(DAYS[2]))
    assert learner.data["day_log"][day]["daytype"] == expected_type
    assert learner.data["profiles"]["ac"][expected_type]["p50"] == old_ac
    assert learner.data["profiles"]["dc"][expected_type]["p50"] == old_dc
    assert learner.data["samples"]["dc"][expected_type] == old_samples
    await _run_pinned(learner)
    assert learner.data["day_log"][day] == {"daytype": "absence", "vacation": True}
    assert learner.data["profiles"]["ac"]["absence"]["p50"] == [80] * 24
    assert learner.data["profiles"]["dc"]["absence"]["p50"] == [50] * 24
    assert learner.data["samples"]["ac"]["absence"] == [1] * 24
    assert learner.data["samples"]["dc"]["absence"] == [1] * 24


async def test_real_vacation_hour_compares_previously_published_base_to_recorder(hass):
    from copy import deepcopy

    day = DAYS[-1]
    learner = _learner(
        hass, **{CONF_AC_LOAD_ENTITY: "sensor.ac", CONF_DC_LOAD_ENTITY: "sensor.dc"}
    )
    learner.data["presence"]["intervals"] = [
        {
            "start": _at(day, 0).timestamp(),
            "end": _at(day, 12).timestamp(),
            "kind": "vacation",
        }
    ]
    learner.record_forecasts(
        [
            {
                "start": _at(day, 6).isoformat(),
                "daytype": "absence",
                "ac": {"p50_w": 100, "p80_w": None, "source": "vacation_base"},
                "dc": {"p50_w": 80, "p80_w": None, "source": "vacation_base"},
            }
        ],
        _at(day, 5, 59),
        None,
    )
    await _import(hass, _power_meta("sensor.ac"), _power_rows(_all_hours(125)))
    await _import(hass, _power_meta("sensor.dc"), _power_rows(_all_hours(70)))
    await _run_pinned(learner)
    forecast = deepcopy(learner.data["forecast_hours"][day])
    validation = {}
    for path, signed_error in [("ac", -25), ("dc", 10)]:
        row = learner.data["validation"][path][-1]
        assert row["day"] == day
        assert row["hours"] == 1
        assert row["bias_w"] == signed_error
        assert row["mae_w"] == abs(signed_error)
        assert row["forecast_basis"] == "published_before_hour"
        assert forecast[path]["6"]["source"] == "vacation_base"
        validation[path] = row.copy()
    with patch.object(dt_util, "now", return_value=PINNED_NOW):
        await learner.async_correct_absence(_at(day, 0), _at(day, 13))
    assert learner.data["forecast_hours"][day] == forecast
    assert {
        path: learner.data["validation"][path][-1] for path in validation
    } == validation
