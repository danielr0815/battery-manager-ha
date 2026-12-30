"""Operating evidence: chronological accounting, loss limits and replay."""

from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest

from custom_components.battery_manager import operation_history as module
from custom_components.battery_manager.core import (
    HourSlot,
    PlanInputs,
    SurplusLoad,
    SurplusLoadState,
    SystemConfig,
    plan,
)
from custom_components.battery_manager.operation_history import (
    OperationHistory,
    expected_interval,
    measured_value,
    replay_history,
    unpack_plan,
)

NOW = datetime(2026, 9, 8, 9, tzinfo=UTC)


def planned(now=NOW, power=300):
    config = SystemConfig(
        loads=(SurplusLoad("load", "Load", power, min_runtime_min=15),)
    )
    inputs = PlanInputs(
        now,
        95,
        (HourSlot(0, now, 1, now.hour, 1200, 100, 0),),
        load_states=(SurplusLoadState("load"),),
    )
    return config, inputs, plan(config, inputs)


def sample(at=NOW, power=300):
    return {
        "pv": {"state": "1200", "unit": "W", "reported_at": at.isoformat()},
        "load:load": {"state": str(power), "unit": "W", "reported_at": at.isoformat()},
        "soc": {"state": "70", "unit": "%", "reported_at": at.isoformat()},
    }


def test_replan_closes_previous_interval_and_replay_is_exact():
    history = OperationHistory()
    history.sample(NOW, sample(), {"load:load": True})
    original_plan = history.activate_plan(NOW, *planned(), "test")
    later = NOW + timedelta(minutes=5)
    history.sample(later, sample(later, 600), {"load:load": True})
    first = deepcopy(history.daily)
    replacement_plan = history.activate_plan(later, *planned(later, 600), "test2")
    end = later + timedelta(minutes=5)
    history.sample(end, sample(end), {"load:load": False})
    report = history.daily["2026-09-08"]
    assert first["2026-09-08"]["metrics"]["load:load"]["actual_wh"] == 25
    assert first["2026-09-08"]["metrics"]["load:load"]["planned_wh"] == 25
    assert report["metrics"]["load:load"]["actual_wh"] == 75
    assert report["metrics"]["load:load"]["planned_wh"] == 75
    assert report["loads"]["load"]["actual_run_hours"] == pytest.approx(1 / 6)
    assert report["loads"]["load"]["execution_error_wh"] + report["loads"]["load"][
        "power_error_wh"
    ] == pytest.approx(report["metrics"]["load:load"]["error_wh"])
    archive = history.export()
    assert original_plan != replacement_plan
    assert set(archive["plans"]) == {original_plan, replacement_plan}
    assert [(row["kind"], row["at"], row["plan_id"]) for row in archive["events"]] == [
        ("sample", NOW.isoformat(), None),
        ("plan", NOW.isoformat(), original_plan),
        ("sample", later.isoformat(), original_plan),
        ("plan", later.isoformat(), replacement_plan),
        ("sample", end.isoformat(), replacement_plan),
    ]
    replayed = replay_history(archive)
    assert replayed["daily_matches"] and all(replayed["exact_plans"].values())
    assert replayed["complete_event_history"]


@pytest.mark.parametrize(
    "state,unit,age",
    [
        ("unknown", "W", 0),
        ("nan", "W", 0),
        ("-1", "W", 0),
        ("10", "kWh", 0),
        ("10", "W", 301),
        ("10", "W", -1),
    ],
)
def test_missing_or_invalid_measurement_stays_unknown(state, unit, age):
    assert (
        measured_value(
            {
                "state": state,
                "unit": unit,
                "reported_at": (NOW - timedelta(seconds=age)).isoformat(),
            },
            NOW,
        )
        is None
    )


def test_units_and_soc_bounds():
    assert measured_value(None, NOW) is None
    assert measured_value({}, NOW) is None
    assert (
        measured_value({"state": 1, "unit": "kW", "reported_at": NOW.isoformat()}, NOW)
        == 1000
    )
    assert (
        measured_value({"state": 101, "reported_at": NOW.isoformat()}, NOW, power=False)
        is None
    )


def test_gap_is_not_integrated_and_restart_has_no_phantom_energy():
    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    history.sample(NOW, sample(), {"load:load": True})
    history.sample(
        NOW + timedelta(minutes=30),
        sample(NOW + timedelta(minutes=30)),
        {"load:load": True},
    )
    day = history.daily["2026-09-08"]
    assert day["metrics"]["load:load"]["actual_wh"] == 25
    assert day["gap_hours"] == pytest.approx(25 / 60)
    restored = OperationHistory()
    restored.restore(history.export())
    restored.break_observation(NOW + timedelta(hours=1), "startup")
    restored.sample(NOW + timedelta(hours=2), sample(NOW + timedelta(hours=2)), {})
    assert restored.daily["2026-09-08"]["metrics"]["load:load"]["actual_wh"] == 25
    assert replay_history(restored.export())["daily_matches"]


def power_outage(at=NOW):
    return {
        "pv": {
            "entity_id": "sensor.pv",
            "state": "unavailable",
            "unit": "W",
            "reported_at": at.isoformat(),
            "power_zero_after": (at + timedelta(minutes=3)).isoformat(),
        }
    }


def test_power_zero_fallback_is_separate_from_measured_plan_comparison():
    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    outage = power_outage()
    boundary = NOW + timedelta(minutes=3)
    history.sample(NOW, outage, {})
    history.sample(boundary, outage, {})
    report = history.daily["2026-09-08"]
    assert "power_zero_fallback" not in report
    recovered = NOW + timedelta(minutes=4)
    history.sample(recovered, sample(recovered), {})
    assert report["power_zero_fallback"]["pv"] == pytest.approx(
        {"hours": 1 / 60, "comparison_hours": 1 / 60, "planned_wh": 20}
    )
    assert "pv" not in report["metrics"]
    final = NOW + timedelta(minutes=5)
    history.sample(final, sample(final), {})
    assert report["metrics"]["pv"] == pytest.approx(
        {"coverage_hours": 1 / 60, "actual_wh": 20, "planned_wh": 20, "error_wh": 0}
    )
    assert report["power_zero_fallback"]["pv"]["hours"] == pytest.approx(1 / 60)
    assert replay_history(history.export())["daily_matches"]


def test_power_zero_fallback_respects_observation_and_restart_boundaries():
    history = OperationHistory()
    outage = power_outage()
    restored_at = NOW + timedelta(minutes=30)
    history.sample(NOW, outage, {})
    history.sample(restored_at, sample(restored_at), {})
    report = history.daily["2026-09-08"]
    assert "power_zero_fallback" not in report

    history.sample(restored_at, outage, {})
    restarted = restored_at + timedelta(minutes=1)
    history.break_observation(restarted, "startup")
    history.sample(restarted, outage, {})
    assert "power_zero_fallback" not in report

    next_sample = restarted + timedelta(minutes=30)
    history.sample(next_sample, outage, {})
    assert report["power_zero_fallback"]["pv"] == pytest.approx({"hours": 5 / 60})
    assert report["gap_hours"] == pytest.approx(50 / 60)
    assert replay_history(history.export())["daily_matches"]


@pytest.mark.parametrize(
    "updates",
    [
        {"power_zero_after": 123},
        {"power_zero_after": "2026-09-08T09:03:00"},
        {"power_zero_after": "9999-12-31T23:59:59+00:00"},
        {"entity_id": "switch.pv"},
        {"state": "1200"},
        {"unit": "kWh"},
    ],
)
def test_archive_rejects_malformed_power_fallback_provenance(updates):
    history = OperationHistory()
    history.sample(NOW, power_outage(), {})
    stored = history.export()
    stored["events"][0]["data"]["measurements"]["pv"].update(updates)
    with pytest.raises(ValueError, match="Invalid power fallback"):
        history.restore(stored)


def test_local_midnight_splits_the_same_plan_without_double_counting():
    now = datetime(2026, 9, 8, 21, 58, tzinfo=UTC)
    history = OperationHistory("Europe/Berlin")
    history.activate_plan(now, *planned(now), "test")
    history.sample(now, sample(now), {})
    history.sample(now + timedelta(minutes=4), sample(now + timedelta(minutes=4)), {})
    assert history.daily["2026-09-08"]["metrics"]["pv"]["actual_wh"] == 40
    assert history.daily["2026-09-09"]["metrics"]["pv"]["actual_wh"] == 40
    assert replay_history(history.export())["daily_matches"]


@pytest.mark.parametrize(
    "day,hours",
    [
        (datetime(2026, 3, 28, 23, tzinfo=UTC), 23),
        (datetime(2026, 10, 24, 22, tzinfo=UTC), 25),
    ],
)
def test_day_length_uses_elapsed_time_across_dst(day, hours):
    history = OperationHistory("Europe/Berlin")
    history.sample(day, {}, {})
    history.sample(day + timedelta(hours=hours), {}, {})
    report = history.daily[history._day(day)]
    assert report["gap_hours"] + report["observed_hours"] == pytest.approx(hours)


def test_commands_passive_changes_and_failures_are_separate():
    history = OperationHistory()
    history.event(NOW, "command_requested", {"entity_id": "switch.one"})
    history.event(NOW, "command_result", {"success": False})
    history.event(NOW, "command_result", {"success": True})
    history.event(NOW, "state_changed", {"old": "off", "new": "on"})
    history.event(NOW, "state_changed", {"old": "on", "new": "on"})
    day = history.daily["2026-09-08"]
    assert (day["switch_requests"], day["state_changes"], day["service_failures"]) == (
        1,
        1,
        1,
    )
    assert replay_history(history.export())["daily_matches"]


def test_retention_prunes_details_but_keeps_reports(monkeypatch):
    monkeypatch.setattr(module, "MAX_EVENTS", 3)
    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    for i in range(5):
        history.sample(
            NOW + timedelta(seconds=i), sample(NOW + timedelta(seconds=i)), {}
        )
    assert len(history.events) == 3 and history.dropped == 3
    assert not replay_history(history.export())["complete_event_history"]
    history.break_observation(NOW + timedelta(days=8), "startup")
    assert len(history.events) == 1 and not history.plans
    for i in range(35):
        history.event(NOW + timedelta(days=9 + i), "test", {})
    assert len(history.daily) == 30
    monkeypatch.setattr(module, "MAX_BYTES", 100)
    history.event(NOW + timedelta(days=44), "large", {"payload": "x" * 200})
    assert not history.events


def test_archive_validation_and_defensive_export(monkeypatch):
    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    data = history.export()
    data["events"][0]["data"]["version"] = "changed"
    assert history.events[0]["data"]["version"] == "test"
    with pytest.raises(ValueError):
        history.restore({"schema_version": 100})
    with pytest.raises(ValueError):
        replay_history({"schema_version": 100, "timezone": "UTC"})
    blob = next(iter(data["plans"].values()))
    with pytest.raises(ValueError):
        history.restore({**data, "plans": {"wrong": blob}})
    with pytest.raises(ValueError):
        replay_history({**data, "events": data["events"] * 2})
    monkeypatch.setattr(module, "MAX_PLAN_BYTES", 10)
    with pytest.raises(ValueError):
        unpack_plan(blob)
    with pytest.raises(ValueError):
        history.activate_plan(NOW, *planned(), "test")


def test_unknown_measurement_or_unplanned_interval_is_not_zero():
    history = OperationHistory()
    history.sample(NOW, sample(), {})
    history.sample(NOW + timedelta(minutes=5), sample(), {})
    assert history.daily["2026-09-08"]["metrics"] == {}
    history.activate_plan(NOW + timedelta(minutes=5), *planned(), "test")
    history.sample(
        NOW + timedelta(minutes=10),
        {"other": {"state": 5, "unit": "W", "reported_at": NOW.isoformat()}},
        {},
    )
    assert history.daily["2026-09-08"]["metrics"] == {}
    assert expected_interval(None, NOW, NOW) == {}


def test_runtime_without_power_and_clock_correction_do_not_invent_energy():
    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    history.sample(NOW, {}, {"load:load": True})
    history.sample(NOW - timedelta(seconds=30), {}, {"load:load": False})
    history.sample(NOW + timedelta(minutes=5), {}, {"load:load": None})
    history.sample(NOW + timedelta(minutes=10), {}, {"load:load": True})
    day = history.daily["2026-09-08"]
    assert day["loads"]["load"]["actual_run_hours"] == pytest.approx(1 / 12)
    assert day["loads"]["load"]["runtime_coverage_hours"] == pytest.approx(1 / 12)
    assert "execution_error_wh" not in day["loads"]["load"]
    assert day["metrics"] == {}
    assert replay_history(history.export())["daily_matches"]


@pytest.mark.parametrize(
    "damage",
    ["naive", "order", "counter", "reference", "payload", "report", "reports_type"],
)
def test_invalid_archive_is_rejected_atomically(damage):
    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    original = history.export()
    data = deepcopy(original)
    if damage == "naive":
        data["events"][0]["at"] = "2026-09-08T00:00:00"
    elif damage == "order":
        data["events"][0]["sequence"] = 0
    elif damage == "counter":
        data["sequence"] = 0
    elif damage == "reference":
        data["events"][0]["plan_id"] = "missing"
    elif damage == "payload":
        data["events"][0]["data"] = []
    elif damage == "report":
        data["daily"]["2026-09-08"]["day"] = "wrong"
    else:
        data["daily"] = []
    with pytest.raises(ValueError):
        history.restore(data)
    assert history.export() == original


def test_offline_operation_cli_replays_compares_and_detects_changed_reports(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path

    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    history.sample(NOW, sample(), {"load:load": True})
    history.sample(NOW + timedelta(minutes=5), sample(), {})
    path = tmp_path / "diagnostics.json"
    path.write_text(json.dumps({"data": {"operation_history": history.export()}}))
    command = [
        sys.executable,
        str(Path(__file__).parents[2] / "scripts/replay_operation.py"),
        str(path),
    ]
    result = subprocess.run(
        [*command, "--compare", str(path)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["daily_matches"]
    assert report["comparison"]["2026-09-08"]["metrics"]["pv"]["actual_wh_delta"] == 0
    data = history.export()
    data["daily"]["2026-09-08"]["switch_requests"] += 1
    path.write_text(json.dumps(data))
    result = subprocess.run(
        [*command, "--observations-only"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["exact_plans"] == {}


def test_partial_freshness_keeps_valid_minutes_and_soc_includes_latest_point():
    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "test")
    first = sample(NOW - timedelta(minutes=2))
    history.sample(NOW, first, {"load:load": True})
    end = NOW + timedelta(minutes=5)
    last = sample(end)
    last["soc"]["state"] = "80"
    history.sample(end, last, {"load:load": False})
    day = history.daily["2026-09-08"]
    assert day["metrics"]["load:load"]["actual_wh"] == 15  # three valid minutes
    assert day["metrics"]["load:load"]["coverage_hours"] == pytest.approx(0.05)
    assert day["loads"]["load"]["runtime_coverage_hours"] == pytest.approx(1 / 12)
    assert day["soc_min_percent"] == 70 and day["soc_max_percent"] == 80
    assert replay_history(history.export())["daily_matches"]


def test_byte_limit_releases_old_plan_before_discarding_new_evidence(monkeypatch):
    import json

    history = OperationHistory()
    history.activate_plan(NOW, *planned(), "one")
    first_key = history.events[-1]["plan_id"]
    initial_size = history._bytes
    monkeypatch.setattr(module, "MAX_BYTES", initial_size + 900)
    later = NOW + timedelta(minutes=5)
    history.activate_plan(later, *planned(later, 600), "two")
    history.sample(later, sample(later), {})
    assert first_key not in history.plans
    assert any(
        row["kind"] == "plan" and row["data"]["version"] == "two"
        for row in history.events
    )
    assert history.events[-1]["kind"] == "sample"
    assert history._bytes <= module.MAX_BYTES
    assert not replay_history(history.export())["complete_event_history"]
    monkeypatch.setattr(module, "MAX_BYTES", 100)
    history.event(later, "too_large", {"payload": "x" * 200})
    assert not history.events and not history.plans
    assert len(json.dumps({"events": history.events, "plans": history.plans})) < 100


@pytest.mark.parametrize(
    "section,value",
    [
        ("switch_requests", None),
        ("metrics", []),
        ("loads", {"load": {"actual_run_hours": "wrong"}}),
    ],
)
def test_damaged_report_cannot_poison_future_control_observations(section, value):
    history = OperationHistory()
    history.event(NOW, "test", {})
    original = history.export()
    damaged = deepcopy(original)
    damaged["daily"]["2026-09-08"][section] = value
    with pytest.raises(ValueError):
        history.restore(damaged)
    history.event(NOW, "command_requested", {})
    assert history.daily["2026-09-08"]["switch_requests"] == 1


def test_offline_compare_checks_the_second_archive_and_reports_invalid_input(tmp_path):
    import json
    import subprocess
    import sys
    from pathlib import Path

    history = OperationHistory()
    history.event(NOW, "state_changed", {"old": "off", "new": "on"})
    valid = tmp_path / "valid.json"
    other = tmp_path / "other.json"
    valid.write_text(json.dumps(history.export()))
    changed = history.export()
    changed["daily"]["2026-09-08"]["state_changes"] = 2
    other.write_text(json.dumps(changed))
    command = [
        sys.executable,
        str(Path(__file__).parents[2] / "scripts/replay_operation.py"),
        str(valid),
        "--compare",
        str(other),
    ]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 1
    data = json.loads(result.stdout)
    assert data["daily_matches"] and not data["comparison_replay"]["daily_matches"]
    assert data["comparison"]["2026-09-08"]["soc"]["left"]["soc_min_percent"] is None
    other.write_text('{"schema_version": 999}')
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 2 and "Invalid operating archive" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("position", [0, 1, 2])
def test_unreported_gap_never_counts_as_complete(position):
    history = OperationHistory()
    for minute in range(3):
        at = NOW + timedelta(minutes=minute)
        history.sample(at, sample(at), {})
    data = history.export()
    data["events"].pop(position)
    result = replay_history(data)
    assert not result["complete_event_history"]
    from scripts.replay_operation import replay_ok

    assert result["missing_events"] == result["unexplained_missing"] == 1
    assert not replay_ok(result)
    if position == 1:
        assert result["daily"]["2026-09-08"]["gap_hours"] == pytest.approx(2 / 60)
        assert result["daily"]["2026-09-08"]["observed_hours"] == 0


def test_segment_validation_and_migrated_comparison():
    from custom_components.battery_manager.operation_archive import OperationArchive
    from scripts.replay_operation import compare, replay_ok

    first = OperationHistory()
    first.event(NOW, "command_requested", {})
    legacy = first.export()
    archive = OperationArchive()
    archive.restore(legacy)
    migrated = archive.export()
    assert list(compare(legacy, migrated)) == [archive.segment_id]
    broken = deepcopy(legacy)
    broken["events"] = []
    broken["dropped_events"] = 1
    migrated["segments"].append(broken)
    migrated["segments"][0]["daily"]["2026-09-08"]["switch_requests"] += 7
    report = replay_history(migrated)
    assert not report["complete_event_history"]
    assert not replay_ok(report)


def test_counter_contradiction_does_not_hide_report_drift():
    from scripts.replay_operation import compare, replay_ok

    history = OperationHistory()
    history.event(NOW, "command_requested", {})
    data = history.export()
    data["dropped_events"] = 1
    data["daily"]["2026-09-08"]["switch_requests"] += 7
    report = replay_history(data)
    assert not report["counter_consistent"] and not replay_ok(report)
    archived = {"schema_version": 2, "segments": [dict(data, segment_id="s")]}
    other = deepcopy(archived)
    other["segments"][0]["daily"] = {}
    assert compare(archived, other) == {}


@pytest.mark.parametrize(
    "payload", ["null", "[]", '{"data":false}', '{"operation_history":0}']
)
def test_replay_cli_rejects_non_object_roots(tmp_path, payload):
    from scripts.replay_operation import read

    path = tmp_path / "example.json"
    path.write_text(payload)
    with pytest.raises(ValueError):
        read(path)


@pytest.mark.parametrize("unit,minimum", [("V", 70), ("%", 52), (None, 52), ("", 52)])
def test_soc_units_in_raw_events_daily_extrema_and_replay(unit, minimum):
    history = OperationHistory()
    for seconds, value, source_unit in ((0, "70", "%"), (1, "52", unit)):
        at = NOW + timedelta(seconds=seconds)
        raw = {"state": value, "unit": source_unit, "reported_at": at.isoformat()}
        history.sample(at, {"soc": raw, "soc:b1": raw}, {})
    data = history.export()
    assert data["events"][-1]["data"]["measurements"]["soc"] == raw
    day = history.daily["2026-09-08"]
    for row in (day, day["storage_soc"]["b1"]):
        assert (row["soc_min_percent"], row["soc_max_percent"]) == (minimum, 70)
    assert replay_history(data)["daily_matches"]
    if unit == "V":
        data["daily"]["2026-09-08"]["soc_min_percent"] = 52
        assert not replay_history(data)["daily_matches"]


def test_legacy_grid_estimates_follow_each_fresh_channel_through_reload():
    from dataclasses import replace

    config, inputs, result = planned()
    (flow,) = result.trajectory.flows
    legacy = replace(
        result,
        trajectory=replace(
            result.trajectory, flows=(replace(flow, grid_segments=None),)
        ),
    )
    history = OperationHistory()
    history.activate_plan(NOW, config, inputs, legacy, "legacy")
    measurements = sample()
    measurements["grid_import"] = sample()["pv"]
    measurements["grid_export"] = sample(NOW - timedelta(seconds=270))["pv"]
    history.sample(NOW, measurements, {})
    later = NOW + timedelta(minutes=1)
    history.sample(later, sample(later), {})
    restored = OperationHistory()
    restored.restore(history.export())
    metrics = restored.daily["2026-09-08"]["metrics"]
    assert metrics["grid_import"]["grid_estimated_h"] == pytest.approx(1 / 60)
    assert metrics["grid_export"]["grid_estimated_h"] == pytest.approx(1 / 120)
    assert "grid_estimated_h" not in metrics["pv"]
    # Explicit null is a modern recording. Its estimated duration is required.
    saved = restored.export()
    assert replay_history(saved, check_plans=False)["daily_matches"]
    del saved["daily"]["2026-09-08"]["metrics"]["grid_import"]["grid_estimated_h"]
    assert not replay_history(saved, check_plans=False)["daily_matches"]


@pytest.mark.parametrize("check_plans", [True, False])
def test_legacy_grid_replay_preserves_exact_values_after_followup(
    monkeypatch, check_plans
):
    original = module.recording

    def old_recording(*args):
        record = original(*args)
        for flow in record["result"]["fields"]["trajectory"]["fields"]["flows"][
            "tuple"
        ]:
            del flow["fields"]["grid_segments"]
        return record

    history = OperationHistory()
    with monkeypatch.context() as legacy:
        legacy.setattr(module, "recording", old_recording)
        history.activate_plan(NOW, *planned(), "0.80.0")
    history.sample(NOW, {"grid_import": sample()["pv"]}, {})
    later = NOW + timedelta(minutes=1)
    history.sample(later, {}, {})
    history.break_observation(later, "restart")
    archive = history.export()
    day = "2026-09-08"
    assert "grid_estimated_h" not in archive["daily"][day]["metrics"]["grid_import"]
    restored = OperationHistory()
    restored.restore(archive)
    restored.activate_plan(later, *planned(later), "current")
    restored.sample(later, {"grid_import": sample(later)["pv"]}, {})
    restored.sample(later + timedelta(minutes=2), {}, {})
    for saved in (archive, restored.export()):
        before = deepcopy(saved)
        result = replay_history(saved, check_plans=check_plans)
        assert result["daily_matches"] and result["complete_event_history"]
        assert all(result["exact_plans"].values())
        assert result["daily"][day]["metrics"]["grid_import"][
            "grid_estimated_h"
        ] == pytest.approx(1 / 60)
        assert saved == before
        for field in ("actual_wh", "planned_wh", "grid_estimated_h"):
            changed = deepcopy(saved)
            metric = changed["daily"][day]["metrics"]["grid_import"]
            metric[field] = metric.get(field, 0) + 1 / 120
            assert not replay_history(changed, check_plans=check_plans)["daily_matches"]
