"""F-080 compares already published forecasts against bounded UTC observations."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.battery_manager.quality_window import (
    ForecastComparison,
    QualityWindow,
)

BERLIN = ZoneInfo("Europe/Berlin")
FOLD = datetime(2026, 10, 25, 0, 59, 50, tzinfo=UTC)


def test_rolling_window_counts_both_dst_folds_and_excludes_the_left_edge():
    at = datetime(2026, 10, 26, 1, 15, 20, tzinfo=UTC)
    anchor = at.replace(second=0)
    edge = anchor - timedelta(hours=24)
    first_fold = datetime(2026, 10, 25, 2, 16, tzinfo=BERLIN)
    second_fold = first_fold.replace(fold=1)
    assert second_fold.timestamp() - first_fold.timestamp() == 3600
    rows = (
        (anchor - timedelta(hours=168, minutes=1), 128),
        (anchor - timedelta(hours=168), 64),
        (anchor - timedelta(hours=168) + timedelta(minutes=1), 32),
        (anchor - timedelta(hours=72), 16),
        (first_fold, 8),
        (edge + timedelta(seconds=59), 4),
        (second_fold, 2),
        (at, 1),
    )
    window = QualityWindow()
    for when, attempts in rows:
        window.add(when.timestamp(), attempts=attempts, planning_ms=attempts * 2)
    totals = window.snapshot(at.timestamp())
    assert list(totals) == ["24", "72", "168"]
    assert [row["attempts"] for row in totals.values()] == [3, 15, 63]
    assert [row["planning_avg_ms"] for row in totals.values()] == [2, 2, 2]
    assert all(row["availability_pct"] is None for row in totals.values())
    assert str(int(rows[0][0].timestamp() // 60)) not in window.dump()


def test_bounded_store_roundtrip_rebuilds_partial_and_full_hour_totals():
    start = datetime(2026, 12, 19, 10, 20, tzinfo=UTC).timestamp()
    minute = int(start // 60)
    now = start + 168 * 3600 + 60
    original = QualityWindow()
    for offset in range(168 * 60 + 2):
        original.add(start + offset * 60, requests=1, observed_s=60, unavailable_s=0)
    stored = original.dump()
    assert len(stored) == 168 * 60 + 1
    assert str(minute) not in stored
    stored[str(minute - 1)] = {"requests": 10}
    stored.pop(str(minute + 1))
    restored = QualityWindow.load(dict(reversed(tuple(stored.items()))), now)
    assert restored.snapshot(now) == original.snapshot(now)
    assert str(minute - 1) not in restored.dump()
    assert [row["requests"] for row in restored.snapshot(now).values()] == [
        1440,
        4320,
        10080,
    ]
    assert restored.snapshot(now + 7 * 86400)["168"]["requests"] == 0


@pytest.mark.parametrize(
    "stored",
    [
        [],
        {str(index): {} for index in range(10082)},
        {"01": {}},
        {"unparseable": {}},
        {"100": []},
        {"100": {"personal_events": 1}},
        {"100": {"requests": True}},
        {"100": {"requests": "1"}},
        {"100": {"requests": float("nan")}},
        {"100": {"requests": float("inf")}},
        {"100": {"requests": -1}},
        {"100": {"ac_wh": 1e15}},
        {"100": {"observed_s": 61}},
        {"100": {"observed_s": 10, "unavailable_s": 30}},
        {"100": {"observed_s": 10, "ac_s": 60}},
        {"100": {"observed_s": 10, "grid_s": 60}},
        {"100": {"observed_s": 30, "unavailable_s": 20, "ac_s": 15}},
        {"100": {"observed_s": 30, "unavailable_s": 20, "grid_s": 15}},
        {"100": {"observed_s": 10}},
        {"100": {"planning_ms": 1}},
        {"100": {"attempts": 1}},
        {"100": {"archive_ms": 0, "archive_loads": 1, "validations": True}},
        {"100": {"soc_samples": 1, "soc_error": 400, "soc_absolute": 400}},
        {
            "100": {
                "observed_s": 10,
                "unavailable_s": 0,
                "grid_s": 10,
                "grid_wh": 400,
                "grid_abs_wh": 400,
            }
        },
        {"100": {"observed_s": 10, "unavailable_s": 0, "ac_s": 10, "ac_abs_wh": 0}},
        {"100": {"soc_samples": 1, "soc_error": -3, "soc_absolute": 2}},
        {"100": {"grid_abs_wh": 10}},
        {"100": {"supply_samples": 1, "measurements_valid": 2}},
        {"100": {"archive_loads": 1, "validations": 2}},
    ],
)
def test_store_rejects_bad_envelopes_minute_keys_and_measurements(stored):
    with pytest.raises(ValueError):
        QualityWindow.load(stored, 6000)


def test_rolling_ratios_use_sample_counts_and_observation_seconds():
    window = QualityWindow()
    at = FOLD.timestamp()
    window.add(at - 60, attempts=1, planning_ms=900, observed_s=30, unavailable_s=30)
    window.add(
        at,
        attempts=3,
        planning_ms=300,
        observed_s=60,
        unavailable_s=0,
        recoveries=2,
        recovery_s=30,
        supply_samples=4,
        measurements_valid=3,
        source_confirmed=2,
        estimates=2,
        estimate_w=300,
        deficits=3,
        deficit_wh=27,
        archive_loads=2,
        archive_ms=60,
        validations=2,
        validate_ms=30,
        archive_errors=1,
        released_events=4,
        absences=1,
        visits=2,
        returns=3,
        ignored=7,
    )
    for row in window.snapshot(at).values():
        assert row["planning_avg_ms"] == 300
        assert row["availability_pct"] == 66.667
        assert row["recovery_avg_s"] == 15
        assert row["measurement_pct"] == 75
        assert row["confirmation_pct"] == 50
        assert row["estimate_avg_w"] == 150
        assert row["deficit_avg_wh"] == 9
        assert row["restore_avg_ms"] == 30
        assert row["validation_avg_ms"] == 15
        assert (row["archive_errors"], row["released_events"]) == (1, 4)
        assert (row["absences"], row["visits"], row["returns"], row["ignored"]) == (
            1,
            2,
            3,
            7,
        )
        assert row["ac_mae_w"] is None
        assert row["ac_coverage_pct"] == 0
        assert row["soc_mae_pp"] is None


def forecast(at):
    points = [
        {
            "t": (at + timedelta(seconds=offset)).astimezone(BERLIN).isoformat(),
            "soc": soc,
        }
        for offset, soc in ((0, 60), (20, 64), (40, 68))
    ]
    slots = [
        {"ac_consumption_wh": ac * 20 / 3600, "grid_import_wh": grid * 20 / 3600}
        for ac, grid in ((600, 240), (300, 60))
    ]
    return {"soc_forecast": points, "hourly_details": slots}


def test_forecast_power_errors_reconcile_each_report_through_dst_and_a_gap():
    history = QualityWindow()
    comparison = ForecastComparison(history, max_gap_s=30)
    at = FOLD.timestamp()
    comparison.publish(at, forecast(FOLD))
    initial = {"ac": (300, at), "grid": (120, at)}
    comparison.sample(at, initial | {"soc": (56, at)})
    comparison.sample(at + 5, initial | {"soc": (60, at + 5)})
    comparison.sample(
        at + 15, {"ac": (900, at + 15), "grid": (300, at + 15), "soc": (66, at + 15)}
    )
    comparison.sample(at + 30, {"ac": (150, at + 30), "soc": (0, at + 35)})
    comparison.publish(at + 45, None)
    comparison.advance(at + 60)
    comparison.advance(at + 120)
    row = history.snapshot(at + 120)["24"]
    assert (row["observed_s"], row["unavailable_s"], row["availability_pct"]) == (
        60,
        15,
        75,
    )
    assert (row["soc_samples"], row["soc_bias_pp"], row["soc_mae_pp"]) == (2, -1, 2)
    assert (row["ac_s"], row["ac_bias_w"], row["ac_mae_w"]) == (40, -37.5, 337.5)
    assert row["ac_coverage_pct"] == 66.667
    assert (row["grid_s"], row["grid_bias_w"], row["grid_mae_w"]) == (30, -30, 150)
    assert row["grid_coverage_pct"] == 50
    minute = int(at // 60)
    stored = history.dump()
    assert stored[str(minute)]["observed_s"] == 10
    assert stored[str(minute + 1)]["observed_s"] == 50


def test_soc_reports_are_compared_once_and_must_follow_current_publication():
    history = QualityWindow()
    comparison = ForecastComparison(history, max_gap_s=40)
    at = FOLD.timestamp()
    comparison.sample(at, {"soc": (50, at)})
    comparison.publish(at + 1, forecast(FOLD))
    comparison.sample(at + 2, {"soc": (50, at + 1)})
    comparison.sample(at + 3, {"soc": (60, at + 2)})
    comparison.sample(at + 4, {"soc": (50, at + 2)})
    comparison.publish(at + 5, forecast(FOLD))
    comparison.sample(at + 6, {"soc": (50, at + 4)})
    comparison.sample(at + 25, {"soc": (66, at + 25)})
    comparison.sample(at + 41, {"soc": (50, at + 41)})
    row = history.snapshot(at + 41)["24"]
    assert row["soc_samples"] == 2
    assert row["soc_bias_pp"] == -0.3
    assert row["soc_mae_pp"] == 0.7


def test_power_coverage_ends_at_freshness_or_last_forecast_boundary():
    history = QualityWindow()
    comparison = ForecastComparison(history, max_gap_s=15)
    at = FOLD.timestamp()
    data = forecast(FOLD)
    data["soc_forecast"].insert(0, data["soc_forecast"][0])
    data["hourly_details"].insert(0, {"ac_consumption_wh": 0, "grid_import_wh": 0})
    comparison.publish(at, data)
    comparison.sample(at + 5, {"ac": (600, at - 5), "grid": (0, at - 40)})
    comparison.advance(at + 15)
    comparison.sample(at + 20, {"ac": (300, at + 20), "grid": (60, at + 20)})
    comparison.advance(at + 30)
    comparison.sample(at + 32, {"ac": (300, at + 32), "grid": (60, at + 32)})
    comparison.advance(at + 44)
    row = history.snapshot(at + 44)["24"]
    assert row["observed_s"] == 44
    assert row["ac_s"] == 25
    assert row["grid_s"] == 20
    assert row["ac_mae_w"] == row["grid_mae_w"] == 0


def test_same_instant_publication_keeps_the_meter_and_does_not_rewrite_old_energy():
    history = QualityWindow()
    comparison = ForecastComparison(history, max_gap_s=30)
    at = FOLD.timestamp()
    comparison.publish(at, forecast(FOLD))
    comparison.sample(at, {"ac": (300, at)})
    newer = forecast(FOLD)
    newer["hourly_details"][0]["ac_consumption_wh"] *= 2
    comparison.publish(at + 10, newer)
    comparison.publish(at + 10, newer)
    comparison.advance(at + 20)
    row = history.snapshot(at + 20)["24"]
    assert row["ac_s"] == 20
    assert row["ac_bias_w"] == row["ac_mae_w"] == 600


def test_meter_before_first_forecast_slot_is_observed_but_not_compared():
    history = QualityWindow()
    comparison = ForecastComparison(history, max_gap_s=30)
    at = FOLD.timestamp()
    comparison.publish(at, forecast(FOLD + timedelta(seconds=5)))
    comparison.sample(at, {"ac": (300, at)})
    comparison.advance(at + 4)
    early = history.snapshot(at + 4)["24"]
    assert early["observed_s"] == 4
    assert early["ac_s"] == 0
    assert early["ac_bias_w"] is None

    comparison.advance(at + 9)
    row = history.snapshot(at + 9)["24"]
    assert row["observed_s"] == 9
    assert row["ac_s"] == 4
    assert row["ac_bias_w"] == row["ac_mae_w"] == 300


def test_ac_forecast_subtracts_loads_outside_the_house_meter_boundary():
    history = QualityWindow()
    comparison = ForecastComparison(history, max_gap_s=30)
    at = FOLD.timestamp()
    data = forecast(FOLD)
    data["hourly_details"][0]["surplus_load_wh"] = 200 * 20 / 3600
    comparison.publish(at, data)
    comparison.sample(at, {"ac": (400, at), "grid": (240, at)})
    comparison.advance(at + 20)
    row = history.snapshot(at + 20)["24"]
    assert (row["ac_s"], row["ac_bias_w"], row["ac_mae_w"]) == (20, 0, 0)
    assert (row["grid_s"], row["grid_bias_w"], row["grid_mae_w"]) == (20, 0, 0)


def test_late_minute_order_keeps_eight_days_of_observations_reloadable():
    history = QualityWindow()
    anchor = FOLD.replace(second=0).timestamp()
    compare = ForecastComparison(history, max_gap_s=300)
    compare.advance(anchor)
    for offset in range(1, 8 * 1440 + 1):
        instant = anchor + offset * 60
        history.add(instant, attempts=1, planning_ms=5)
        compare.advance(instant)
    expected = history.snapshot(instant)
    first_saved = history.dump()
    assert len(first_saved) == 7 * 1440 + 1
    assert expected["168"]["attempts"] == 7 * 1440
    assert expected["168"]["observed_s"] == (7 * 1440 - 1) * 60
    assert QualityWindow.load(first_saved, instant).snapshot(instant) == expected

    minute = str(int(instant // 60))
    history.add(instant, attempts=1, planning_ms=5)
    assert first_saved[minute]["attempts"] == 1
    second_saved = history.dump()
    assert second_saved[minute]["attempts"] == 2
    prior_minute = str(int(instant // 60) - 1)
    assert first_saved[prior_minute] is second_saved[prior_minute]


def test_backward_clock_and_reload_never_count_observed_seconds_twice():
    history = QualityWindow()
    compare = ForecastComparison(history, max_gap_s=300)
    for instant in (600, 650, 610, 655):
        compare.advance(instant)
    assert history.snapshot(655)["24"]["observed_s"] == 55

    restored = QualityWindow.load(history.dump(), 590)
    assert restored.snapshot(590)["24"]["observed_s"] == 0
    assert restored.snapshot(655)["24"]["observed_s"] == 55
    compare = ForecastComparison(restored, max_gap_s=300)
    for instant in (590, 650, 655, 665):
        compare.advance(instant)
    assert restored.snapshot(665)["24"]["observed_s"] == 60


@pytest.mark.parametrize("adopt_at", [55, 65], ids=["overlap", "after_overlap"])
def test_adopting_restored_history_preserves_independent_startup_counters(adopt_at):
    base = FOLD.replace(second=0)
    at = base.timestamp()
    startup = QualityWindow()
    startup.add(at - 60, requests=1)
    startup.add(at, requests=1, switches=1)
    active = ForecastComparison(startup, max_gap_s=30)
    active.publish(at + 50, forecast(base + timedelta(seconds=50)))
    active.sample(at + 55, {"soc": (60, at + 55), "ac": (100, at + 55)})
    next_report = {"soc": (60, at + 65), "ac": (100, at + 65)}
    if adopt_at == 65:
        active.sample(at + 65, next_report)

    original = QualityWindow()
    original.add(
        at,
        requests=4,
        switches=3,
        observed_s=45,
        unavailable_s=0,
        ac_s=45,
        ac_wh=0,
        ac_abs_wh=0,
        soc_samples=1,
        soc_error=3,
        soc_absolute=3,
    )
    stored = QualityWindow.load(original.dump(), at + adopt_at)
    active.adopt_restored(stored)
    if adopt_at == 55:
        active.sample(at + 65, next_report)
    active.sample(at + 80, next_report)

    row = stored.snapshot(at + 80)["24"]
    assert (row["requests"], row["switches"]) == (6, 4)
    assert (row["observed_s"], row["ac_s"], row["unavailable_s"]) == (65, 65, 0)
    assert (row["soc_samples"], row["soc_mae_pp"], row["ac_wh"]) == (2, 3, 1.944)
    saved = stored.dump()
    assert saved[str(int(at // 60) - 1)] == {"requests": 1}
    assert saved[str(int(at // 60))]["requests"] == 5
    assert QualityWindow.load(saved, at + 80).snapshot(at + 80)["24"] == row


def test_old_archive_validation_totals_without_a_sample_count_stay_unknown():
    history = QualityWindow.load(
        {"100": {"archive_loads": 4, "archive_ms": 80, "validate_ms": 12}}, 6000
    )
    row = history.snapshot(6000)["24"]
    assert row["restore_avg_ms"] == 20
    assert row["validation_avg_ms"] is None
    assert row["validations"] == 0


def test_missing_validation_duration_is_unknown_but_measured_zero_is_preserved():
    incomplete = {"100": {"archive_loads": 1, "archive_ms": 20, "validations": 1}}
    history = QualityWindow.load(incomplete, 6000)
    unknown = history.snapshot(6000)["24"]
    assert unknown["validation_avg_ms"] is None
    assert unknown["restore_avg_ms"] == 20
    history.add(6060, archive_loads=1, archive_ms=30, validations=1, validate_ms=0)
    replayed = QualityWindow.load(history.dump(), 6060)
    known = replayed.snapshot(6060)["24"]
    assert known["validation_avg_ms"] == 0
    assert known["validations"] == 1
    assert known["restore_avg_ms"] == 25


def test_invalid_live_totals_cannot_change_a_reloadable_minute():
    history = QualityWindow()
    history.add(6000, observed_s=10, unavailable_s=0, ac_s=10, ac_wh=0, ac_abs_wh=0)
    before = history.dump()
    with pytest.raises(ValueError, match="Invalid comparison total"):
        history.add(6000, ac_wh=1e10, ac_abs_wh=1e10)
    with pytest.raises(ValueError, match="Invalid observed duration"):
        history.add(6000 + 8 * 86400, observed_s=65, unavailable_s=0)
    assert history.dump() == before
    history.add(6060, requests=1)
    assert history.dump() == {**before, "101": {"requests": 1}}
    assert QualityWindow.load(history.dump(), 6060).snapshot(6060) == history.snapshot(
        6060
    )


def test_qualified_soc_turn_changes_soc_only_preserving_power_slot_alignment():
    history = QualityWindow()
    compare = ForecastComparison(history, max_gap_s=30)
    at = FOLD.timestamp()
    data = forecast(FOLD)
    data["soc_forecast"][0]["soc"] = data["soc_forecast"][1]["soc"] = 50
    data["soc_expectation"] = {
        "operating_forecast": True,
        "end_at": (FOLD + timedelta(seconds=10)).isoformat(),
        "end_soc": 51,
    }
    compare.publish(at, data)
    compare.sample(at, {"ac": (600, at)})
    compare.sample(at + 10, {"soc": (51, at + 10), "ac": (600, at)})
    compare.advance(at + 20)
    row = history.snapshot(at + 20)["24"]
    assert (row["soc_samples"], row["soc_bias_pp"], row["soc_mae_pp"]) == (1, 0, 0)
    assert (row["ac_s"], row["ac_bias_w"], row["ac_mae_w"]) == (20, 0, 0)
