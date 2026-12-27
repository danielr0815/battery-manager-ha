"""BM-PRESENCE-01: door evidence, visit boundaries and HA ownership."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.const import EntityStateAttribute
from homeassistant.core import Event, State
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from test_history_recorder import _import, _power_meta, _power_rows

from custom_components.battery_manager.const import (
    CONF_AC_LOAD_ENTITY,
    CONF_LEARNING_WINDOW_DAYS,
    DOMAIN,
)
from custom_components.battery_manager.core import DAY_TYPE_ABSENCE
from custom_components.battery_manager.history_profile import _is_on
from custom_components.battery_manager.presence_history import (
    automatic_spans,
    merge_spans,
    on_spans,
)
from custom_components.battery_manager.presence_model import HANDOVER_REQUEST, evaluate
from custom_components.battery_manager.schema_compat import vol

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


async def setup_presence(hass, mode, *, data=None):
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
            **(data or {}),
        },
        options={**CONFIG, "presence_mode": mode},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


async def _presence_options(hass, entry, **changes):
    form = await hass.config_entries.options.async_init(entry.entry_id)
    payload = {}
    for key, group in form["data_schema"].schema.items():
        payload[str(key)] = {}
        for field in group.schema.schema:
            if field.default is not vol.UNDEFINED:
                payload[str(key)][str(field)] = field.default()
            elif (
                suggested := (field.description or {}).get("suggested_value")
            ) is not None:
                payload[str(key)][str(field)] = suggested
    payload["presence"].update(changes)
    result = await hass.config_entries.options.async_configure(form["flow_id"], payload)
    await hass.async_block_till_done()
    return result


async def _vacation_switch(hass, entry, active):
    switch = er.async_get(hass).async_get_entity_id(
        "switch", DOMAIN, f"{entry.entry_id}_vacation_mode"
    )
    await hass.services.async_call(
        "switch",
        "turn_on" if active else "turn_off",
        {"entity_id": switch},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_handover_options_preserve_manual_vacation_until_observed_edge(
    hass, freezer, hass_storage
):
    freezer.move_to("2026-01-03T10:00:00Z")
    entry = (await setup_presence(hass, "off")).entry
    await _vacation_switch(hass, entry, True)
    assert (await _presence_options(hass, entry, presence_mode="auto"))[
        "type"
    ] == "create_entry"
    controller = entry.runtime_data.presence
    assert controller.manual_vacation
    assert not controller.handover_waiting

    hass.states.async_set(DOOR, "on")
    await hass.async_block_till_done()
    result = await _presence_options(hass, entry, presence_handover_action="arm")
    assert result["type"] == "create_entry"
    assert "presence_handover_action" not in entry.options
    command = entry.options[HANDOVER_REQUEST]
    assert await hass.config_entries.async_reload(entry.entry_id)
    controller = entry.runtime_data.presence
    learner = entry.runtime_data.learner
    state_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_presence_state"
    )
    assert hass.states.get(state_id).attributes["presence"]["handover"] == "waiting"
    assert learner.data["presence"]["handover"] == {**command, "waiting": True}
    for value, attrs in (
        ("unavailable", {}),
        ("on", {}),
        ("off", {}),
        ("on", {EntityStateAttribute.RESTORED: True}),
        ("on", {}),
        ("off", {EntityStateAttribute.RESTORED: True}),
        ("on", {}),
        ("off", {}),
        ("on", {EntityStateAttribute.ASSUMED_STATE: True}),
        ("on", {}),
        ("off", {EntityStateAttribute.ASSUMED_STATE: True}),
        ("on", {}),
        ("off", {}),
    ):
        hass.states.async_set(DOOR, value, attrs)
        await hass.async_block_till_done()
        assert controller.snapshot()["source"] == "manual"
        assert learner.vacation_active
        assert controller.handover_waiting
    assert not controller.data.get("intervals")

    hass.states.async_set(PET, "on")
    hass.states.async_set(DOOR, "on")
    await hass.async_block_till_done()
    now = dt_util.utcnow().timestamp()
    assert controller.snapshot()["source"] == "automatic"
    assert controller.snapshot()["handover"] is None
    assert controller.snapshot()["visit_at"] is None
    assert learner.vacation_active
    assert controller.data["intervals"] == [
        {"start": now, "end": None, "kind": "vacation"}
    ]
    stored = hass_storage[learner._store.key]["data"]
    assert stored["presence"]["handover"] == {**command, "waiting": False}
    assert await hass.config_entries.async_reload(entry.entry_id)
    assert entry.runtime_data.presence.snapshot()["source"] == "automatic"
    assert not entry.runtime_data.presence.handover_waiting


class TestRecorderHandover:
    @pytest.fixture
    def mock_recorder_before_hass(self, recorder_db_url):
        """Set up the real recorder database before HA is initialized."""

    async def test_handover_reload_overlap_is_one_training_interval(
        self, hass, recorder_mock, freezer
    ):
        await hass.config.async_set_time_zone("UTC")
        start = datetime(2026, 12, 25, 0, 1, tzinfo=UTC)
        opened = start + timedelta(hours=2)
        finish = start + timedelta(hours=11)
        day = start.date().isoformat()
        meter = "sensor.handover_consumption"
        freezer.move_to(start - timedelta(minutes=1))
        entry = (
            await setup_presence(
                hass,
                "auto",
                data={CONF_AC_LOAD_ENTITY: meter, CONF_LEARNING_WINDOW_DAYS: 14},
            )
        ).entry
        freezer.move_to(start)
        await _vacation_switch(hass, entry, True)
        result = await _presence_options(hass, entry, presence_handover_action="arm")
        assert result["type"] == "create_entry"
        freezer.move_to(start + timedelta(hours=1))
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert entry.runtime_data.presence.handover_waiting

        freezer.move_to(opened)
        hass.states.async_set(DOOR, "on")
        await hass.async_block_till_done()
        assert entry.runtime_data.presence.snapshot()["source"] == "automatic"
        switch = er.async_get(hass).async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_vacation_mode"
        )
        assert hass.states.is_state(switch, "on")
        freezer.move_to(opened + timedelta(seconds=1))
        hass.states.async_set(DOOR, "off")
        await hass.async_block_till_done()
        await async_wait_recording_done(hass)

        freezer.move_to(finish)
        await _vacation_switch(hass, entry, False)
        assert hass.states.is_state(switch, "off")
        await async_wait_recording_done(hass)
        assert await hass.config_entries.async_reload(entry.entry_id)
        learner = entry.runtime_data.learner
        bounds = start.replace(minute=0), start.replace(minute=0) + timedelta(days=1)
        changes, _ = await learner._state_changes(switch, *bounds, _is_on)
        assert on_spans(changes, *bounds) == [(start.timestamp(), finish.timestamp())]
        assert automatic_spans(
            learner.data["presence"], "vacation", bounds[1].timestamp()
        ) == [(opened.timestamp(), finish.timestamp())]

        freezer.move_to(bounds[1] + timedelta(hours=2))
        await _import(hass, _power_meta(meter), _power_rows({(day, 6): 180}))
        await learner.async_run_learning()
        tag = learner.data["day_log"][day]
        assert not tag["vacation"]
        assert learner.data["daily_hours"][day]["ac"][6] == 180
        assert learner.data["samples"]["ac"][tag["daytype"]][6] == 1
        assert learner.data["samples"]["ac"][DAY_TYPE_ABSENCE][6] == 0


@pytest.mark.parametrize("lead", [-5, 5])
async def test_handover_counts_entry_and_inclusive_visit_limit(hass, freezer, lead):
    anchor = datetime(2026, 1, 3, 10, tzinfo=UTC)
    freezer.move_to(anchor - timedelta(seconds=60))
    entry = (await setup_presence(hass, "auto")).entry
    await _vacation_switch(hass, entry, True)
    await _presence_options(hass, entry, presence_handover_action="arm")
    controller = entry.runtime_data.presence

    async def at(offset, key=None, value=None):
        now = anchor + timedelta(seconds=offset)
        freezer.move_to(now)
        if key:
            hass.states.async_set(key, value)
        else:
            controller._tick(now)
        await hass.async_block_till_done()

    for offset, key in sorted(((lead, HALL), (0, DOOR))):
        await at(offset, key, "on")
    await at(6, DOOR, "off")
    assert controller.snapshot()["visit_at"] == anchor.isoformat()
    await at(1799, DOOR, "on")
    await at(1800, DOOR, "off")
    await at(1843, HALL, "off")
    await at(2742)
    assert controller.snapshot()["reason"] == "visit_exit"
    await at(2743)
    assert controller.snapshot()["state"] == "vacation"
    assert controller.snapshot()["source"] == "automatic"
    await at(3000, DOOR, "on")
    await at(3001, HALL, "on")
    await at(3002, DOOR, "off")
    await at(4800)
    assert entry.runtime_data.learner.vacation_active
    await at(4801)
    assert controller.snapshot()["state"] == "home"
    assert not entry.runtime_data.learner.vacation_active
    opened = anchor.timestamp()
    automatic = automatic_spans(controller.data, "vacation", opened + 5000)
    assert automatic == [(opened, opened + 3000)]
    # Recorder kept the same switch on throughout. The corresponding
    # learning periods have one continuous union with the automatic span.
    assert merge_spans(automatic + [(opened - 60, opened + 4801)]) == [
        (opened - 60, opened + 4801)
    ]


async def test_handover_door_does_not_pair_with_stale_activity(hass, freezer):
    anchor = datetime(2026, 1, 3, 10, tzinfo=UTC)
    freezer.move_to(anchor - timedelta(seconds=60))
    entry = (await setup_presence(hass, "auto")).entry
    await _vacation_switch(hass, entry, True)
    await _presence_options(hass, entry, presence_handover_action="arm")
    controller = entry.runtime_data.presence
    for offset, key, value in (
        (-6, HALL, "on"),
        (0, DOOR, "on"),
        (1, DOOR, "off"),
        (10, HALL, "off"),
    ):
        freezer.move_to(anchor + timedelta(seconds=offset))
        hass.states.async_set(key, value)
        await hass.async_block_till_done()
    now = anchor + timedelta(minutes=31)
    freezer.move_to(now)
    controller._tick(now)
    await hass.async_block_till_done()
    assert controller.snapshot()["state"] == "vacation"
    assert controller.snapshot()["source"] == "automatic"
    assert controller.snapshot()["visit_at"] is None


@pytest.mark.parametrize(
    "cancel", ["off", "on", "options", "door", "disable", "after_takeover"]
)
async def test_handover_can_be_revoked_and_does_not_rearm(hass, cancel):
    entry = (await setup_presence(hass, "auto")).entry
    await _vacation_switch(hass, entry, True)
    await _presence_options(hass, entry, presence_handover_action="arm")
    first = entry.options[HANDOVER_REQUEST]
    unchanged = await _presence_options(hass, entry)
    assert unchanged["data"][HANDOVER_REQUEST] == first
    assert entry.runtime_data.presence.handover_waiting
    if cancel == "options":
        await _presence_options(hass, entry, presence_handover_action="cancel")
    elif cancel == "door":
        await _presence_options(hass, entry, presence_door="binary_sensor.back_door")
    elif cancel == "disable":
        await _presence_options(hass, entry, presence_mode="off")
        assert entry.runtime_data.learner.vacation_active
        await _presence_options(hass, entry, presence_mode="auto")
    else:
        if cancel == "after_takeover":
            hass.states.async_set(DOOR, "on")
            await hass.async_block_till_done()
            assert entry.runtime_data.presence.snapshot()["source"] == "automatic"
        await _vacation_switch(hass, entry, cancel != "off")
    assert not entry.runtime_data.presence.handover_waiting
    if cancel == "off":
        assert not entry.runtime_data.learner.vacation_active
        await _vacation_switch(hass, entry, True)
    assert await hass.config_entries.async_reload(entry.entry_id)
    door = entry.options["presence_door"]
    hass.states.async_set(door, "off")
    hass.states.async_set(door, "on")
    await hass.async_block_till_done()
    assert not entry.runtime_data.presence.handover_waiting
    assert entry.runtime_data.presence.snapshot()["source"] == "manual"


async def test_handover_arm_requires_automatic_mode(hass):
    entry = (await setup_presence(hass, "observe")).entry
    await _vacation_switch(hass, entry, True)
    result = await _presence_options(hass, entry, presence_handover_action="arm")
    assert result["type"] == "form"
    assert (
        result["errors"]["presence_handover_action"]
        == "presence_handover_requires_manual_auto"
    )
    assert HANDOVER_REQUEST not in entry.options
    assert entry.runtime_data.presence.manual_vacation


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
        Event(
            "state_changed",
            data={
                "entity_id": key,
                "old_state": State(key, "on"),
                "new_state": State(key, "off"),
            },
            time_fired_timestamp=104 + elapsed,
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
        *[
            {"model": {"state": "home", "desired": False, field: "damaged"}}
            for field in (
                "visit_at",
                "entry_at",
                "exit_at",
                "quiet_at",
                "opened_at",
                "episode",
                "on_since",
            )
        ],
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


@pytest.mark.parametrize(
    "active,owned,expected",
    [(True, False, True), ("false", False, False), (True, True, False)],
)
async def test_broken_profile_keeps_manual_choice_and_consumed_handover(
    hass, active, owned, expected
):
    from custom_components.battery_manager.history_profile import ProfileLearner

    entry = MockConfigEntry(domain=DOMAIN, data={})
    learner = ProfileLearner(hass, entry)
    handover = {"id": "used", "door": DOOR, "waiting": False}
    learner.data["vacation_mode_active"] = active
    learner.data["presence"] = {
        "owned": owned,
        "handover": handover,
        "model": {"state": "home", "desired": False, "visit_at": "bad"},
    }
    learner.data["profiles"]["ac"] = {"weekday": {"p50": [120.0] * 23}}
    await learner._store.async_save(learner.data)
    for _ in range(2):
        restored = ProfileLearner(hass, entry)
        await restored.async_load()
        assert restored.vacation_active is expected
        assert restored.data["presence"] == {"handover": handover}
        assert restored.data["profiles"]["ac"] is None
        restored._save()
        await restored.async_flush_presence()


@pytest.mark.parametrize("waiting", [False, True, "false", None])
async def test_damaged_handover_cannot_rearm_same_command_after_reload(
    hass, hass_storage, waiting
):
    entry = (await setup_presence(hass, "auto")).entry
    await _vacation_switch(hass, entry, True)
    await _presence_options(hass, entry, presence_handover_action="arm")
    command = entry.options[HANDOVER_REQUEST]
    key = entry.runtime_data.learner._store.key
    assert await hass.config_entries.async_unload(entry.entry_id)
    receipt = hass_storage[key]["data"]["presence"]["handover"]
    assert receipt == {**command, "waiting": True}
    receipt["waiting"] = waiting
    if waiting is None:
        del receipt["door"]
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert await hass.config_entries.async_reload(entry.entry_id)
    controller = entry.runtime_data.presence
    assert controller.manual_vacation
    assert controller.handover_waiting is (waiting is True)
    hass.states.async_set(DOOR, "on")
    await hass.async_block_till_done()
    assert controller.snapshot()["source"] == (
        "automatic" if waiting is True else "manual"
    )
    if waiting is not True:
        hass.states.async_set(DOOR, "off")
        await hass.async_block_till_done()
        await _presence_options(hass, entry, presence_handover_action="arm")
        assert entry.options[HANDOVER_REQUEST]["id"] != command["id"]
        assert entry.runtime_data.presence.handover_waiting
        hass.states.async_set(DOOR, "on")
        await hass.async_block_till_done()
        assert entry.runtime_data.presence.snapshot()["source"] == "automatic"
