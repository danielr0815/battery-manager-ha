"""BM-PRESENCE-01 learning contracts for elapsed-time absence evidence."""

import asyncio
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager.const import (
    CONF_AC_LOAD_ENTITY,
    CONF_LEARNING_WINDOW_DAYS,
    DOMAIN,
)
from custom_components.battery_manager.history_profile import ProfileLearner
from custom_components.battery_manager.presence_history import (
    automatic_spans,
    on_spans,
    stored_spans,
)


def learner_for(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_AC_LOAD_ENTITY: "sensor.ac", CONF_LEARNING_WINDOW_DAYS: 7},
    )
    entry.add_to_hass(hass)
    return ProfileLearner(hass, entry)


def utc(raw):
    return datetime.fromisoformat(raw).replace(tzinfo=UTC)


def add_day(learner, day, watts, kind="weekday"):
    learner.data["day_log"][day] = {"daytype": kind, "vacation": False}
    learner.data["daily_hours"][day] = {"ac": [watts] * 24}
    learner.data["daily_durations"][day] = {"ac": [1.0] * 24}


@pytest.mark.parametrize(
    ("local_day", "start", "switch_on", "passes"),
    [
        ("2026-03-29", "2026-03-28T23:00", "2026-03-29T10:00", False),
        ("2026-10-25", "2026-10-24T22:00", "2026-10-25T10:00", True),
    ],
)
async def test_vacation_union_at_elapsed_12_hours_on_dst_days(
    hass, local_day, start, switch_on, passes
):
    await hass.config.async_set_time_zone("Europe/Berlin")
    learner = learner_for(hass)
    start, switch_on = utc(start), utc(switch_on)
    stop = start + timedelta(hours=12 if passes else 11)
    day = datetime.fromisoformat(local_day).date()
    add_day(learner, local_day, 100, "weekend")
    # Recorder already covered the last two elapsed hours. Duplicate evidence
    # (including a repeated recorder chunk) cannot push a shorter day over 12h.
    recorder_start = stop - timedelta(hours=2)
    learner._record_vacation_day(
        local_day, [(recorder_start.timestamp(), stop.timestamp())] * 2
    )
    learner.data["presence"]["intervals"] = [
        {"start": start.timestamp(), "end": switch_on.timestamp(), "kind": "vacation"}
    ]
    learner._retag_presence_days(day + timedelta(days=1), [local_day])
    assert learner.data["day_log"][local_day]["vacation"] is passes
    assert learner.data["day_log"][local_day]["daytype"] == (
        "absence" if passes else "weekend"
    )


async def test_operator_correction_reuses_hours_and_rebuilds_only_affected_bins(
    hass, monkeypatch
):
    await hass.config.async_set_time_zone("UTC")
    now = utc("2026-12-10T01:00")
    monkeypatch.setattr(dt_util, "now", lambda: now)
    learner = learner_for(hass)
    add_day(learner, "2026-12-08", 12)
    add_day(learner, "2026-12-09", 200)
    add_day(learner, "2026-12-06", 90, "weekend")
    learner.data["daily_hours"]["2026-12-08"]["ac"][1] = None
    learner.data["daily_hours"]["2026-12-09"]["ac"][1] = None
    cfg = learner._raw_config()
    today, days = learner._learning_days(cfg)
    learner._aggregate_profiles(cfg, today, days)
    # Retained bins from uninvolved days remain unchanged by the historical action.
    learner.data["profiles"]["ac"]["weekend"]["p50"][0] = 123
    learner.data["profiles"]["ac"]["weekday"]["p50"][1] = 100
    hours = deepcopy(learner.data["daily_hours"])
    durations = deepcopy(learner.data["daily_durations"])
    start = utc("2026-12-08T02:00")
    end = start + timedelta(hours=12)
    await learner.async_correct_absence(start, end)
    await learner.async_correct_absence(start, end)
    assert learner.data["absence_corrections"] == [[start.timestamp(), end.timestamp()]]
    assert learner.data["daily_hours"] == hours
    assert learner.data["daily_durations"] == durations
    assert learner.data["day_log"]["2026-12-08"]["daytype"] == "absence"
    assert learner.data["day_log"]["2026-12-09"]["daytype"] == "weekday"
    assert learner.data["profiles"]["ac"]["absence"]["p50"] == [12, None] + [12] * 22
    assert learner.data["profiles"]["ac"]["weekday"]["p50"] == [200, 100] + [200] * 22
    assert learner.data["profiles"]["ac"]["weekend"]["p50"][0] == 123
    assert learner.data["samples"]["ac"]["absence"] == [1, 0] + [1] * 22

    restored = ProfileLearner(hass, learner.entry)
    await restored.async_load()
    assert restored.data == learner.data


@pytest.mark.parametrize(
    ("start", "end", "naive"),
    [
        ("2026-12-08T02:00", "2026-12-08T14:00", True),
        ("2026-12-02T00:00", "2026-12-08T14:00", False),
        ("2026-12-08T14:00", "2026-12-08T14:00", False),
        ("2026-12-08T02:00", "2026-12-10T02:00", False),
    ],
)
async def test_operator_correction_rejects_outside_completed_window(
    hass, monkeypatch, start, end, naive
):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    before = deepcopy(learner.data)
    begin = datetime.fromisoformat(start) if naive else utc(start)
    with pytest.raises(ValueError, match="Absence"):
        await learner.async_correct_absence(begin, utc(end))
    assert learner.data == before


async def test_operator_correction_unions_legacy_recorder_overlap(hass, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    hass.config.components.add("recorder")
    monkeypatch.setattr(learner, "_vacation_entity_id", lambda: "switch.test_vacation")
    day = "2026-12-08"
    add_day(learner, day, 42)

    async def read_history(entity, start, end, predicate):
        assert entity == "switch.test_vacation"
        assert start == utc("2026-12-08T00:00")
        assert end == utc("2026-12-09T00:00")
        assert predicate("on")
        switch_on = utc("2026-12-08T05:30")
        return [(switch_on, True), (utc("2026-12-08T12:00"), False)], switch_on

    monkeypatch.setattr(learner, "_state_changes", read_history)
    await learner.async_correct_absence(
        utc("2026-12-08T00:00"), utc("2026-12-08T05:00")
    )
    assert learner.data["day_log"][day]["daytype"] == "weekday"
    await learner.async_correct_absence(
        utc("2026-12-08T04:30"), utc("2026-12-08T06:00")
    )
    assert learner.data["day_log"][day]["daytype"] == "absence"


async def test_runtime_presence_updates_survive_correction_and_flush(hass, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    entered, finish = asyncio.Event(), asyncio.Event()
    real_save = learner._store.async_save

    async def hold(snapshot):
        entered.set()
        await finish.wait()
        await real_save(snapshot)

    monkeypatch.setattr(learner._store, "async_save", hold)
    task = asyncio.create_task(
        learner.async_correct_absence(utc("2026-12-08T02:00"), utc("2026-12-08T14:00"))
    )
    await entered.wait()
    now = dt_util.now().timestamp()
    model = {"state": "departing", "desired": False, "since": now, "episode": now}
    learner.data["presence"]["model"] = model
    finish.set()
    await task
    await learner.async_flush_presence()

    restored = ProfileLearner(hass, learner.entry)
    await restored.async_load()
    assert restored.data["presence"] == {"model": model}
    assert restored.data["absence_corrections"] == learner.data["absence_corrections"]


async def test_short_absence_diagnostics_compare_once_per_published_hour(
    hass, monkeypatch
):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    day = "2026-12-08"
    add_day(learner, day, 50)
    for begin, end in [("02:30", "03:30"), ("03:00", "04:30")]:
        learner.data["presence"].setdefault("intervals", []).append(
            {
                "start": utc(f"{day}T{begin}").timestamp(),
                "end": utc(f"{day}T{end}").timestamp(),
                "kind": "short",
            }
        )
    forecasts = [
        {
            "start": utc(f"{day}T0{hour}:00").isoformat(),
            "daytype": "weekday",
            "ac": {"p50_w": 90, "p80_w": None, "source": "static"},
            "dc": {"p50_w": 20, "p80_w": None, "source": "static"},
        }
        for hour in (2, 3)
    ]
    learner.record_forecasts(forecasts, utc(f"{day}T01:00"), None)
    previous = deepcopy(learner.data)
    rows = learner.diagnostics()["short_absence"]
    assert [(row["path"], row["overlap_h"], row["deviation_w"]) for row in rows] == [
        ("ac", 0.5, -40),
        ("ac", 1.0, -40),
    ]
    assert learner.data == previous


def test_span_readers_ignore_invalid_rows_and_clip_open_intervals():
    presence = {
        "intervals": [
            None,
            {"start": 10, "end": None, "kind": "vacation"},
            {"start": True, "end": 18, "kind": "vacation"},
            {"start": 14, "end": float("inf"), "kind": "vacation"},
            {"start": 20, "end": 21, "kind": "vacation"},
            {"start": 0, "end": None, "kind": "short"},
        ]
    }
    assert automatic_spans(presence, "vacation", 18) == [(10, 18)]
    assert automatic_spans({"intervals": "invalid"}, "vacation", 18) == []
    assert stored_spans([[7, 9], [9, 7], [float("inf"), 10], None, [False, 1]]) == [
        (7, 9)
    ]
    start = utc("2026-12-08T10:00")
    end = start + timedelta(hours=3)
    assert on_spans(
        [
            (start - timedelta(hours=1), True),
            (start + timedelta(hours=1), None),
            (start + timedelta(hours=2), True),
            (end, False),
        ],
        start,
        end,
    ) == [
        (start.timestamp(), start.timestamp() + 3600),
        (end.timestamp() - 3600, end.timestamp()),
    ]


async def test_nightly_learning_uses_vacation_confirmed_during_run(hass, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    now = utc("2026-12-10T01:00")
    monkeypatch.setattr(dt_util, "now", lambda: now)
    learner = learner_for(hass)
    hass.config.components.add("recorder")
    cfg = learner._raw_config()
    _, days = learner._learning_days(cfg)
    for day in days:
        add_day(learner, day, 100)
    start = utc("2026-12-09T08:00")
    day = start.date().isoformat()
    entered, finish = asyncio.Event(), asyncio.Event()

    async def hold(_worker, _cfg, _today):
        entered.set()
        await finish.wait()

    monkeypatch.setattr(ProfileLearner, "_update_future_daytypes", hold)
    task = asyncio.create_task(learner.async_run_learning())
    await entered.wait()
    learner.data["presence"]["intervals"] = [
        {"start": start.timestamp(), "end": None, "kind": "vacation"}
    ]
    finish.set()
    await task

    assert learner.data["day_log"][day] == {"daytype": "absence", "vacation": True}
    assert learner.data["samples"]["ac"]["absence"] == [1] * 24
    assert learner.data["samples"]["ac"]["weekday"] == [len(days) - 1] * 24
    assert learner.data["daily_hours"][day]["ac"] == [100] * 24


@pytest.mark.parametrize("confirm_during_run", [False, True])
async def test_new_vacation_day_keeps_damping_and_unmeasured_bins(
    hass, monkeypatch, confirm_during_run
):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    hass.config.components.add("recorder")
    cfg = learner._raw_config()
    today, days = learner._learning_days(cfg)
    departure, weekday = "2026-12-09", "2026-12-08"
    learner._aggregate_profiles(cfg, today, days)
    previous = learner.data["profiles"]["ac"]
    for daytype in ("weekday", "absence"):
        previous[daytype]["p50"][:2] = [100, 100]

    def confirm():
        learner.data["presence"]["intervals"] = [
            {
                "start": utc(f"{departure}T10:00").timestamp(),
                "end": None,
                "kind": "vacation",
            }
        ]

    if not confirm_during_run:
        confirm()

    async def fetch(worker, missing, _missing_by_path):
        assert departure in missing
        for day in (weekday, departure):
            add_day(worker, day, 500)
            worker.data["daily_hours"][day]["ac"][1] = None
        worker._record_vacation_day(
            departure,
            [
                (
                    utc(f"{departure}T22:00").timestamp(),
                    utc("2026-12-10T00:00").timestamp(),
                )
            ],
        )

    async def update_future(_worker, _cfg, _today):
        if confirm_during_run:
            confirm()

    monkeypatch.setattr(ProfileLearner, "_fetch_configuration_epochs", fetch)
    monkeypatch.setattr(ProfileLearner, "_update_future_daytypes", update_future)
    await learner.async_run_learning()

    assert learner.data["day_log"][departure] == {
        "daytype": "absence",
        "vacation": True,
    }
    for daytype in ("weekday", "absence"):
        assert learner.data["profiles"]["ac"][daytype]["p50"][:2] == [120, 100]
        assert learner.data["samples"]["ac"][daytype][:2] == [1, 0]


async def test_manual_correction_only_changes_contributing_hours_and_can_be_reversed(
    hass, monkeypatch
):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    day = "2026-12-08"
    add_day(learner, day, 40)
    add_day(learner, "2026-12-09", 200)
    learner.data["daily_hours"][day]["ac"][1] = None
    cfg = learner._raw_config()
    learner._aggregate_profiles(cfg, *learner._learning_days(cfg))
    learner.data["profiles"]["ac"]["weekday"]["p50"][1] = 100
    before = deepcopy(learner.data)

    start = utc(f"{day}T01:00")
    end = start + timedelta(hours=12)
    preview = await learner.async_correct_absence(start, end, preview=True)
    assert learner.data == before
    assert preview["days"] == [
        {
            "day": day,
            "before": "weekday",
            "after": "absence",
            "hours": {"ac": [0, *range(2, 24)], "dc": []},
        }
    ]

    first = await learner.async_correct_absence(start, end)
    second = await learner.async_correct_absence(
        start + timedelta(hours=1), end + timedelta(hours=1)
    )
    repeated = await learner.async_correct_absence(start, end)
    assert repeated["correction_id"] == first["correction_id"]
    assert second["correction_id"] != first["correction_id"]
    assert learner.data["profiles"]["ac"]["weekday"]["p50"][1] == 100
    assert learner.data["samples"]["ac"]["weekday"][1] == 1

    learner = ProfileLearner(hass, learner.entry)
    await learner.async_load()
    await learner.async_revert_absence(first["correction_id"])
    assert learner.data["day_log"][day]["daytype"] == "absence"
    preview = await learner.async_revert_absence(second["correction_id"], preview=True)
    assert learner.data["day_log"][day]["daytype"] == "absence"
    assert preview["days"][0]["after"] == "weekday"
    await learner.async_revert_absence(second["correction_id"])
    for key in ("day_log", "profiles", "samples", "daily_hours", "daily_durations"):
        assert learner.data[key] == before[key]
    assert not learner.data["absence_corrections"]
    assert not learner.data["absence_entries"]


async def test_reverting_new_correction_preserves_unattributed_legacy_absence(
    hass, monkeypatch
):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    day = "2026-12-08"
    add_day(learner, day, 50, "absence")
    learner.data["day_log"][day]["vacation"] = True
    legacy = [[utc(f"{day}T01:00").timestamp(), utc(f"{day}T13:00").timestamp()]]
    learner.data["absence_corrections"] = legacy.copy()
    result = await learner.async_correct_absence(
        utc(f"{day}T02:00"), utc(f"{day}T14:00")
    )
    await learner.async_revert_absence(result["correction_id"])
    assert learner.data["absence_corrections"] == legacy
    assert learner.data["day_log"][day] == {"daytype": "absence", "vacation": True}


@pytest.mark.parametrize("portion", [0.5, 1])
async def test_manual_vacation_excludes_short_absence_overlap(
    hass, monkeypatch, portion
):
    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    day = "2026-12-08"
    add_day(learner, day, 50)
    start = utc(f"{day}T02:00")
    learner.data["presence"]["intervals"] = [
        {
            "start": start.timestamp(),
            "end": (start + timedelta(hours=1)).timestamp(),
            "kind": "short",
        }
    ]
    learner.record_forecasts(
        [
            {
                "start": start.isoformat(),
                "daytype": "weekday",
                "ac": {"p50_w": 90, "source": "static"},
                "dc": {"p50_w": 20, "source": "static"},
            }
        ],
        start - timedelta(minutes=5),
        None,
    )
    before = learner.data["samples"].copy()
    end = start + timedelta(hours=portion)
    first = await learner.async_correct_absence(start, end)
    assert (await learner.async_correct_absence(start, end))["correction_id"] == first[
        "correction_id"
    ]
    assert [row["overlap_h"] for row in learner._short_absence_diagnostics()] == (
        [0.5] if portion == 0.5 else []
    )
    assert learner.data["samples"] == before
    await learner.async_revert_absence(first["correction_id"])
    assert [row["overlap_h"] for row in learner._short_absence_diagnostics()] == [1]


async def test_reverting_later_correction_restores_post_learning_estimates(
    hass, monkeypatch
):
    from unittest.mock import AsyncMock

    await hass.config.async_set_time_zone("UTC")
    monkeypatch.setattr(dt_util, "now", lambda: utc("2026-12-10T01:00"))
    learner = learner_for(hass)
    hass.config.components.add("recorder")
    add_day(learner, "2026-12-07", 10)
    add_day(learner, "2026-12-08", 200)
    cfg = learner._raw_config()
    learner._aggregate_profiles(cfg, *learner._learning_days(cfg))
    first = await learner.async_correct_absence(
        utc("2026-12-07T01:00"), utc("2026-12-07T13:00")
    )

    add_day(learner, "2026-12-09", 500)
    monkeypatch.setattr(learner, "_fetch_configuration_epochs", AsyncMock())
    await learner.async_run_learning()
    before = deepcopy(learner.data)
    assert before["profiles"]["ac"]["weekday"]["p50"][0] == 240
    second = await learner.async_correct_absence(
        utc("2026-12-08T01:00"), utc("2026-12-08T13:00")
    )
    assert learner.data["profiles"]["ac"]["weekday"]["p50"][0] == 500

    restored = ProfileLearner(hass, learner.entry)
    await restored.async_load()
    await restored.async_revert_absence(second["correction_id"])
    for key in ("profiles", "samples", "day_log"):
        assert restored.data[key] == before[key]
    assert set(restored.data["absence_entries"]) == {first["correction_id"]}
