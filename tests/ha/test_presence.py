"""BM-PRESENCE-01: door evidence, visit boundaries and HA ownership."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager.const import DOMAIN
from custom_components.battery_manager.presence_model import evaluate

DOOR = "binary_sensor.door"
HALL = "binary_sensor.hall"
ROOM = "binary_sensor.room"
OTHER = "binary_sensor.other"
LOW = "binary_sensor.low"
PET = "binary_sensor.pet"
CONFIG = {
    "presence_mode": "auto",
    "presence_door": DOOR,
    "presence_high": [HALL],
    "presence_normal": [ROOM, OTHER],
    "presence_low": [LOW],
    "presence_support": [PET],
}
OFF = dict.fromkeys([DOOR, HALL, ROOM, OTHER, LOW, PET], "off")


class Trace:
    def __init__(self):
        self.data = {}
        self.states = OFF.copy()
        self.at(0)

    def at(self, t, changes=None, restart=False):
        self.states.update(changes or {})
        evaluate(self.data, CONFIG, self.states, t, restart=restart)
        return self.data["state"]

    def leave(self):
        self.at(1, {DOOR: "on"})
        assert self.at(10, {DOOR: "off"}) == "departing"
        assert self.at(909) == "departing"
        assert self.at(910) == "away"


def test_december_replay():
    """Replay relative timings, including detector tails, without calendar data."""
    trace = Trace()
    trace.at(53, {DOOR: "on", ROOM: "on", OTHER: "on"})
    trace.at(70, {DOOR: "off"})
    trace.at(183, {ROOM: "off", OTHER: "off"})
    assert trace.at(1083) == "away"
    trace.at(7431, {ROOM: "on"})
    assert trace.at(7552, {ROOM: "off"}) == "away"
    assert trace.at(43270) == "vacation"
    for start, stop in [(61597, 61717), (64199, 64319)]:
        trace.at(start, {PET: "on"})
        assert trace.at(stop, {PET: "off"}) == "vacation"
    trace.at(73321, {PET: "on"})
    trace.at(202809, {ROOM: "on"})
    trace.at(202810, {DOOR: "on", OTHER: "on"})
    assert trace.at(202825, {DOOR: "off", HALL: "on"}) == "visit"
    assert trace.data["ignored"] == [PET]
    assert HALL in trace.data["active"]
    trace.at(203014, {DOOR: "on"})
    trace.at(203035, {DOOR: "off"})
    trace.at(203144, {HALL: "off", ROOM: "off", OTHER: "off"})
    assert trace.at(204044) == "vacation"
    assert trace.data["since"] == 70


def test_thresholds_sleep_and_corroboration():
    t = Trace()
    assert t.at(86400) == "home"
    t.at(86401, {ROOM: "on", LOW: "on", PET: "on"})
    t.at(86581)
    assert t.data["active"] == []
    t.at(86582)
    assert t.data["active"] == sorted([LOW, ROOM])
    t.at(86583, {ROOM: "off"})
    assert t.data["active"] == []
    t.at(87001)
    assert t.data["active"] == [LOW]
    t.at(87002, {ROOM: "on", OTHER: "on"})
    assert t.data["active"] == sorted([ROOM, OTHER, LOW])
    t.at(87003, {LOW: "off", ROOM: "off", OTHER: "off", HALL: "on"})
    assert t.data["active"] == [HALL]
    assert t.at(87004, {PET: "unavailable"}) == "home"


@pytest.mark.parametrize("duration", [1799, 1800, 1801])
def test_visit_deadline_and_sensor_tail(duration):
    t = Trace()
    t.leave()
    t.at(50000)
    t.at(51000, {DOOR: "on", HALL: "on"})
    t.at(51005, {DOOR: "off"})
    t.at(51000 + duration - 5, {DOOR: "on"})
    t.at(51000 + duration, {DOOR: "off"})
    t.at(53000, {HALL: "off"})
    assert t.at(53900) == ("vacation" if duration <= 1800 else "home")
    assert t.data["desired"] == (duration <= 1800)


def test_gaps_and_restart_do_not_create_departure():
    t = Trace()
    t.at(1, {DOOR: "on"})
    assert t.at(2, {HALL: "unknown"}) == "unclear"
    assert t.at(3, {DOOR: "off", HALL: "off"}) == "home"
    t.at(4, {DOOR: "on"})
    t.at(5, {DOOR: "off"})
    assert t.at(60000, restart=True) == "home"
    t.at(60001, {DOOR: "on"})
    t.at(60002, {DOOR: "off"})
    assert t.at(60003, {HALL: "on"}) == "home"
    t.at(60004, {DOOR: "on"})
    t.at(60005, {DOOR: "off"})
    assert t.at(61000) == "home"
    t.at(61001, {HALL: "off"})
    assert t.at(120000) == "home"


def test_return_without_exit_and_persistent_pet():
    t = Trace()
    t.leave()
    assert t.at(50000, {PET: "on"}) == "vacation"
    assert t.at(51000, {DOOR: "unavailable"}) == "unclear"
    assert t.at(52000, {DOOR: "off"}, restart=True) == "vacation"
    assert t.at(53000, {DOOR: "on"}) == "vacation"
    assert t.at(53005, {DOOR: "off"}) == "vacation"
    assert t.at(53010, {HALL: "on"}) == "visit"
    # Ten seconds after opening is outside the correlation window. The
    # uninterrupted detector signal must now prove the entire stay.
    assert not t.data["visit_door"]
    assert t.at(54801) == "visit"
    assert t.at(54810) == "visit"
    assert t.at(54811) == "home"
    assert t.data["return_at"] == 53010


async def setup_presence(hass, mode):
    for key in OFF:
        hass.states.async_set(key, "off")
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={
            "soc_entity": "sensor.test_soc",
            "pv_forecast_today_entity": "sensor.pv_today",
            "pv_forecast_tomorrow_entity": "sensor.pv_tomorrow",
            "pv_forecast_day_after_entity": "sensor.pv_day_after",
        },
        options={**CONFIG, "presence_mode": mode},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


@pytest.mark.parametrize("mode", ["auto", "observe"])
async def test_runtime_switch_and_diagnostics(hass, mode, monkeypatch, caplog):
    c = await setup_presence(hass, mode)
    refresh = AsyncMock()
    monkeypatch.setattr(c, "async_request_refresh", refresh)
    p = c.presence

    def entity(key, platform="sensor"):
        return er.async_get(hass).async_get_entity_id(
            platform, DOMAIN, f"{c.entry.entry_id}_{key}"
        )

    switch = entity("vacation_mode", "switch")
    hass.states.async_set(DOOR, "on")
    hass.states.async_set(DOOR, "off")
    await hass.async_block_till_done()
    now = p.data["model"]["since"]
    assert now is not None
    clock = datetime.fromtimestamp(now, UTC) + timedelta(hours=12)
    monkeypatch.setattr(dt_util, "utcnow", lambda: clock)
    p._tick(clock)
    await hass.async_block_till_done()
    assert hass.states.get(entity("presence_state")).state == "vacation"
    assert hass.states.get(entity("presence_duration")).state == "720"
    assert hass.states.get(entity("presence_since")).state not in (
        "unknown",
        "unavailable",
    )
    assert hass.states.get(entity("presence_reason")).state == "long_absence"
    if mode == "observe":
        assert not c.learner.vacation_active
        assert not p.data.get("intervals")
        refresh.assert_not_awaited()
        return
    assert hass.states.get(switch).state == "on"
    assert p.snapshot()["source"] == "automatic"
    refresh.assert_awaited_once()
    assert p.data["intervals"] == [{"start": now, "end": None, "kind": "vacation"}]
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": switch}, blocking=True
    )
    p.update(now + 45000)
    assert not c.learner.vacation_active
    assert p.data["intervals"][0]["end"] == now + 43200
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    p.states[HALL] = "on"
    p.update(now + 46000)
    p.update(now + 48000)
    assert p.snapshot()["source"] == "manual"
    assert c.learner.vacation_active


async def test_short_absence_and_automatic_return(hass, monkeypatch):
    c = await setup_presence(hass, "auto")
    monkeypatch.setattr(c, "async_request_refresh", AsyncMock())
    p = c.presence
    for start, span in ((100, 4000), (10000, 50000)):
        p.states[DOOR] = "on"
        p.update(start)
        p.states[DOOR] = "off"
        p.update(start + 5)
        p.update(start + span)
        p.states[HALL] = "on"
        p.update(start + span + 10)
        p.update(start + span + 1811)
        p.states[HALL] = "off"
        p.update(start + span + 1820)
        assert not c.learner.vacation_active
    assert p.data["intervals"] == [
        {"start": 105, "end": 4110, "kind": "short"},
        {"start": 10005, "end": 60010, "kind": "vacation"},
    ]
    await hass.async_block_till_done()
    assert c.async_request_refresh.await_count == 2
    p.mode = "off"
    p.start()
    assert "model" not in p.data


async def test_historical_action_requires_target_and_passes_dates(hass, monkeypatch):
    c = await setup_presence(hass, "off")
    repair = AsyncMock()
    monkeypatch.setattr(c.learner, "async_correct_absence", repair)
    monkeypatch.setattr(c, "async_request_refresh", AsyncMock())
    data = {
        "entry_id": c.entry.entry_id,
        "start": "2025-02-11T14:30:00+01:00",
        "end": "2025-02-13T10:00:00+01:00",
    }
    await hass.services.async_call(DOMAIN, "correct_absence", data, blocking=True)
    repair.assert_awaited_once_with(
        datetime(2025, 2, 11, 13, 30, 0, tzinfo=UTC),
        datetime(2025, 2, 13, 9, tzinfo=UTC),
    )
    repair.side_effect = ValueError("Invalid interval")
    with pytest.raises(ServiceValidationError, match="Invalid interval"):
        await hass.services.async_call(DOMAIN, "correct_absence", data, blocking=True)
    c.async_request_refresh.assert_awaited_once()


def test_visit_without_entry_requires_continuous_presence():
    t = Trace()
    t.leave()
    t.at(50000)
    assert t.at(51000, {HALL: "on"}) == "visit"
    assert t.at(51240, {HALL: "off"}) == "vacation"
    assert t.at(53000) == "vacation"
    t.at(54000, {DOOR: "on", HALL: "on"})
    assert t.at(54005, {DOOR: "off"}) == "visit"
    assert t.at(60000, restart=True) == "visit"
    assert t.at(60001, {HALL: "off"}) == "vacation"
    t.at(61000, {DOOR: "on"})
    assert t.at(64000, {DOOR: "off"}) == "vacation"


def test_reopened_door_and_cancelled_visit_exit():
    t = Trace()
    t.at(1, {DOOR: "on"})
    t.at(2, {DOOR: "off"})
    assert t.at(3, {DOOR: "on"}) == "home"
    t.at(4, {DOOR: "off"})
    assert t.at(50000) == "vacation"
    t.at(51000, {DOOR: "on", HALL: "on"})
    t.at(51001, {DOOR: "off"})
    t.at(51200, {DOOR: "on"})
    t.at(51201, {DOOR: "off"})
    assert t.at(52200) == "visit"
    assert t.at(53000) == "home"


async def test_outage_and_observation_do_not_create_training_time(hass):
    c = await setup_presence(hass, "auto")
    p = c.presence
    p.states[DOOR] = "on"
    p.update(100)
    p.states[DOOR] = "off"
    p.update(110)
    p.update(1100)
    p.states[HALL] = "unavailable"
    p.update(1200)
    assert p.data["intervals"][0]["end"] == 1200
    p.states[HALL] = "off"
    p.update(50000)
    assert p.snapshot()["state"] == "away"
    assert p.data["intervals"][-1]["start"] == 50000
    assert not c.learner.vacation_active
    p.data["mode"] = "observe"
    assert await hass.config_entries.async_reload(c.entry.entry_id)
    await hass.async_block_till_done()
    current = hass.data[DOMAIN][c.entry.entry_id]
    assert current.presence.snapshot()["state"] == "home"
    assert not current.learner.vacation_active


@pytest.mark.parametrize("visit", [False, True])
async def test_restart_short_interval_excludes_unobserved_gap(hass, visit):
    c = await setup_presence(hass, "auto")
    p = c.presence
    p.states[DOOR] = "on"
    p.update(1)
    p.states[DOOR] = "off"
    p.update(10)
    p.update(910)
    if visit:
        p.states[HALL] = "on"
        p.update(920)
        p.states[HALL] = "off"
    p.update(50000, restart=True)
    assert p.data["intervals"][0]["end"] == (920 if visit else 910)
    assert p.data["intervals"][1]["start"] == 50000
    assert not c.learner.vacation_active


@pytest.mark.parametrize("key,elapsed", [(ROOM, 181), (LOW, 600)])
async def test_falling_edge_between_ticks(hass, key, elapsed):
    from types import SimpleNamespace

    c = await setup_presence(hass, "auto")
    p = c.presence
    p.states[DOOR] = "on"
    p.update(1)
    p.states[DOOR] = "off"
    p.update(10)
    p.states[key] = "on"
    p.update(104)
    p.update(104 + elapsed - 1)
    assert p.snapshot()["state"] == "departing"
    p._changed(
        SimpleNamespace(
            data={"entity_id": key, "new_state": SimpleNamespace(state="off")},
            time_fired=datetime.fromtimestamp(104 + elapsed, UTC),
        )
    )
    p.update(910)
    assert p.snapshot()["state"] == "home"


async def test_unload_stops_detector_before_final_save(hass, monkeypatch):
    c = await setup_presence(hass, "auto")
    p = c.presence

    async def flush():
        hass.states.async_set(DOOR, "on")
        await hass.async_block_till_done()
        assert p.states[DOOR] == "off"
        p.states[HALL] = "on"
        p._tick(dt_util.utcnow())
        assert not p.snapshot()["active"]

    monkeypatch.setattr(c.learner, "async_flush_presence", flush)
    assert await hass.config_entries.async_unload(c.entry.entry_id)


@pytest.mark.parametrize(
    "broken",
    [
        None,
        {"model": []},
        {"model": {"state": "away"}},
        {"intervals": [None]},
        {"checkpoint": "never"},
        {"model": {"state": "visit", "desired": True}},
    ],
)
async def test_bad_optional_state_preserves_manual_choice(hass, monkeypatch, broken):
    from custom_components.battery_manager.history_profile import ProfileLearner

    learner = ProfileLearner(hass, MockConfigEntry(domain=DOMAIN, data={}))
    stored = {
        **learner.data,
        "presence": broken,
        "vacation_mode_active": True,
        "day_log": {"2026-12-15": {"daytype": "weekday", "vacation": False}},
    }
    monkeypatch.setattr(learner._store, "async_load", AsyncMock(return_value=stored))
    await learner.async_load()
    assert learner.data["presence"] == {}
    assert learner.vacation_active
    assert learner.data["day_log"] == stored["day_log"]


async def test_live_presence_link_survives_plan_failure(hass):
    c = await setup_presence(hass, "observe")
    c.async_set_updated_data({"valid": False})
    registry = er.async_get(hass)
    plan = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{c.entry.entry_id}_soc_forecast"
    )
    state = hass.states.get(plan)
    assert state.state == "unavailable"
    presence = hass.states.get(state.attributes["presence_entity"])
    assert presence.attributes["presence"]["state"] == "home"


def test_sensitivity_change_and_low_sensor_with_confirmation():
    t = Trace()
    t.leave()
    t.at(50000, {PET: "on"})
    assert t.at(60000) == "vacation"
    config = {**CONFIG, "presence_support": [], "presence_high": [HALL, PET]}
    evaluate(t.data, config, t.states, 60001, restart=True)
    assert t.data["state"] == "visit"
    assert t.data["active"] == [PET]
    evaluate(t.data, config, t.states, 61802)
    assert t.data["state"] == "home"


async def test_manual_off_persists_until_a_new_trip(hass, monkeypatch):
    c = await setup_presence(hass, "auto")
    monkeypatch.setattr(c, "async_request_refresh", AsyncMock())
    p = c.presence
    p.states[DOOR] = "on"
    p.update(1)
    p.states[DOOR] = "off"
    p.update(10)
    p.update(910)
    p.manual(False)
    p.update(50000)
    assert not c.learner.vacation_active
    p.update(60000, restart=True)
    assert p.snapshot(60000)["blocked"] is True
    assert not c.learner.vacation_active
    p.states[HALL] = "on"
    p.update(61000)
    p.update(63000)
    assert p.snapshot(63000)["blocked"] is False
    p.states.update({HALL: "off", DOOR: "on"})
    p.update(64000)
    p.states[DOOR] = "off"
    p.update(64001)
    p.update(110000)
    assert c.learner.vacation_active
    await hass.async_block_till_done()


async def test_absence_action_fails_on_unwritten_store_then_can_be_retried(
    hass, freezer, monkeypatch
):
    from copy import deepcopy

    from homeassistant.exceptions import HomeAssistantError
    from homeassistant.util.file import WriteError

    from custom_components.battery_manager.history_profile import ProfileLearner

    freezer.move_to("2026-12-10T01:00:00Z")
    c = await setup_presence(hass, "off")
    previous = deepcopy(c.learner.data)
    await c.learner._store.async_save(previous)
    real_write = c.learner._store._async_write_data

    async def disk_full(data):
        raise WriteError("disk full")

    monkeypatch.setattr(c.learner._store, "_async_write_data", disk_full)
    payload = {
        "entry_id": c.entry.entry_id,
        "start": "2026-12-08T02:00:00Z",
        "end": "2026-12-08T14:00:00Z",
    }
    with pytest.raises(HomeAssistantError, match="Could not save"):
        await hass.services.async_call(
            DOMAIN, "correct_absence", payload, blocking=True, return_response=True
        )
    assert c.learner.data == previous
    assert c.learner._repairing is False
    restored = ProfileLearner(hass, c.entry)
    await restored.async_load()
    assert restored.data == previous
    monkeypatch.setattr(c.learner._store, "_async_write_data", real_write)
    saved = await hass.services.async_call(
        DOMAIN, "correct_absence", payload, blocking=True, return_response=True
    )
    assert saved["correction_id"]
    restored = ProfileLearner(hass, c.entry)
    await restored.async_load()
    assert saved["correction_id"] in restored.data["absence_entries"]
    await hass.services.async_call(
        DOMAIN,
        "revert_absence",
        {"entry_id": c.entry.entry_id, "correction_id": saved["correction_id"]},
        blocking=True,
        return_response=True,
    )
    assert not c.learner.data["absence_corrections"]


async def test_manual_vacation_survives_reload_without_presence_model(
    hass, hass_storage
):
    c = await setup_presence(hass, "off")
    entry = c.entry
    store_key = c.learner._store.key
    assert not c.learner.data["presence"]
    for enabled in (True, False):
        await c.learner.async_set_vacation(enabled)
        assert c.learner._store.write_pending()
        assert await hass.config_entries.async_reload(entry.entry_id)
        c = entry.runtime_data
        assert c.learner.vacation_active is enabled
        assert not c.learner.data["presence"]
    await c.learner.async_set_vacation(True)
    await hass.config_entries.async_remove(entry.entry_id)
    assert store_key not in hass_storage
    assert not c.learner._store.write_pending()


async def test_vacation_reload_retries_failed_delayed_store_write(hass, monkeypatch):
    from homeassistant.util.file import WriteError

    c = await setup_presence(hass, "off")
    await c.learner.async_set_vacation(True)
    store = c.learner._store
    real_write = store._async_write_data

    async def disk_full(data):
        raise WriteError("disk full")

    monkeypatch.setattr(store, "_async_write_data", disk_full)
    await store._async_handle_write_data()
    assert store._data is None  # The HA Store consumed the failed write.
    assert store.write_pending()
    monkeypatch.setattr(store, "_async_write_data", real_write)
    assert await hass.config_entries.async_reload(c.entry.entry_id)
    assert c.entry.runtime_data.learner.vacation_active
    assert not store.write_pending()


@pytest.mark.parametrize("lead", [-5, -1, 0, 1, 5])
def test_entry_order_counts_the_first_door_as_entry(lead):
    t = Trace()
    t.leave()
    t.at(50000)
    start = 51000
    for at, changes in sorted(
        [(start, {DOOR: "on"}), (start + lead, {HALL: "on"})], key=lambda item: item[0]
    ):
        t.at(at, changes)
    t.at(start + 10, {DOOR: "off"})
    t.at(start + 25, {HALL: "off"})
    assert t.data["visit_at"] == start
    assert t.at(start + 1800) == "visit"
    assert t.at(start + 1801) == "home"


@pytest.mark.parametrize("pause,final", [(300, "home"), (900, "visit"), (960, "visit")])
def test_followup_visit_starts_fresh_only_after_confirmed_quiet(pause, final):
    t = Trace()
    t.leave()
    t.at(50000)
    t.at(51000, {DOOR: "on", HALL: "on"})
    t.at(51002, {DOOR: "off"})
    t.at(51598, {DOOR: "on"})
    t.at(51600, {DOOR: "off", HALL: "off"})
    # No intervening tick: the next edge itself closes the previous quiet span.
    new_entry = 51600 + pause
    t.at(new_entry, {DOOR: "on", HALL: "on"})
    t.at(new_entry + 2, {DOOR: "off"})
    assert t.at(new_entry + 1350) == final
    assert t.data["desired"] == (pause >= 900)
    if pause >= 900:
        assert t.data["visit_at"] == new_entry


def test_short_high_impulse_can_precede_entry_but_not_prove_return_alone():
    for gap in (5, 6):
        t = Trace()
        t.leave()
        t.at(50000)
        t.at(51000, {HALL: "on"})
        t.at(51001, {HALL: "off"})
        t.at(51000 + gap, {DOOR: "on"})
        t.at(51006, {DOOR: "off"})
        assert t.at(53000) == ("home" if gap == 5 else "vacation")


async def test_presence_registry_cycle_only_removes_diagnostics(hass):
    c = await setup_presence(hass, "auto")
    entry = c.entry
    registry = er.async_get(hass)

    def diagnoses():
        return tuple(
            registry.async_get_entity_id(
                "sensor", DOMAIN, f"{entry.entry_id}_presence_{key}"
            )
            for key in ("state", "reason", "since", "duration")
        )

    original = diagnoses()
    assert all(original)
    for mode in ("off", "auto"):
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, "presence_mode": mode}
        )
        await hass.async_block_till_done()
        assert diagnoses() == ((None,) * 4 if mode == "off" else original)
        for entity in original:
            assert (hass.states.get(entity) is None) is (mode == "off")
        assert registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_vacation_mode"
        )


@pytest.mark.parametrize("delay", [5, 6, 1799])
def test_door_lead_requires_prompt_evidence(delay):
    t = Trace()
    t.leave()
    t.at(50000)
    t.at(51000, {DOOR: "on"})
    t.at(51001, {DOOR: "off"})
    t.at(51000 + delay, {HALL: "on"})
    t.at(51001 + delay, {HALL: "off"})
    assert t.at(53000) == ("home" if delay == 5 else "vacation")


@pytest.mark.parametrize("mode", ["auto", "observe"])
async def test_reasons_and_deadlines_use_current_evidence(hass, mode):
    c = await setup_presence(hass, mode)
    p = c.presence

    def event(t, **changes):
        p.states.update(changes)
        p.update(t)
        return p.snapshot(t)

    def deadline(snapshot):
        return snapshot["next_action"], datetime.fromisoformat(
            snapshot["next_at"]
        ).timestamp()

    initial = event(0)
    assert initial["reason"] == "no_departure"
    assert initial["profile"] == "regular" and not initial["blocked"]
    assert {row["entity_id"] for row in initial["sensors"]} == set(OFF)
    event(1, **{DOOR: "on"})
    assert deadline(event(10, **{DOOR: "off"})) == ("empty", 910)
    assert deadline(event(910)) == ("vacation", 43210)
    event(920, **{ROOM: "on", LOW: "on", PET: "on"})
    evidence = {row["entity_id"]: row for row in event(930)["sensors"]}
    assert evidence[PET]["reason"] == "support" and not evidence[PET]["counts"]
    assert evidence[HALL]["reason"] == "quiet"
    assert evidence[DOOR]["reason"] == "door"
    assert evidence[ROOM]["remaining_s"] == 170
    assert evidence[LOW]["remaining_s"] == 590
    event(931, **{ROOM: "off", LOW: "off"})
    vacation = event(43210)
    assert vacation["automatic_desired"]
    assert vacation["profile"] == ("vacation" if mode == "auto" else "regular")
    entered = event(50000, **{DOOR: "on", HALL: "on", ROOM: "on", LOW: "on"})
    assert deadline(entered) == ("return", 51800)
    evidence = {row["entity_id"]: row for row in entered["sensors"]}
    assert evidence[HALL]["reason"] == "active"
    assert evidence[ROOM]["reason"] == evidence[LOW]["reason"] == "corroborated"
    event(50001, **{DOOR: "off"})
    event(50100, **{DOOR: "on"})
    assert deadline(event(50101, **{DOOR: "off"})) == ("tail", 51001)
    assert deadline(event(50110, **{HALL: "off", ROOM: "off", LOW: "off"})) == (
        "empty",
        51010,
    )
    assert deadline(event(50111, **{HALL: "on"})) == ("return", 51800)
    assert event(50112, **{HALL: "unavailable"})["reason"] == "missing"
