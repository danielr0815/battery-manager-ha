"""Grid charging preserves unrelated power paths and leaves stop obligations."""

from asyncio import gather
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import ATTR_ASSUMED_STATE, ATTR_RESTORED
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager import grid_storage, load_decision, load_safety
from custom_components.battery_manager.const import (
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_MAX_CHARGE_POWER_W,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_WAKE_TIMEOUT_S,
    DOMAIN,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator

NOW = datetime(2026, 12, 27, 21, tzinfo=UTC)
ROOT = "switch.grid_input"
B1_GATE = "switch.grid_b1_charge"
B2_GATE = "switch.grid_b2_charge"
B1_OUTPUT = "switch.grid_b1_output"
B2_OUTPUT = "switch.grid_b2_output"
ORDINARY = "switch.ordinary_load"


@dataclass
class Rig:
    hass: object
    coordinator: BatteryManagerCoordinator
    calls: list[tuple[str, bool]] = field(default_factory=list)
    denied: set[str] = field(default_factory=set)
    failed: set[tuple[str, bool]] = field(default_factory=set)
    revoke_on: str | None = None

    async def apply(self, **targets):
        return await grid_storage.apply(
            self.coordinator, targets, lambda load_id: load_id not in self.denied
        )

    async def switch(self, entity_id, turn_on, **_kwargs):
        self.calls.append((entity_id, turn_on))
        if (entity_id, turn_on) in self.failed:
            return False
        self.hass.states.async_set(entity_id, "on" if turn_on else "off")
        if turn_on and self.revoke_on == entity_id:
            self.denied.update(("b1", "b2"))
        return True

    def state(self, entity_id):
        return self.hass.states.get(entity_id).state


@pytest.fixture
def make_grid_rig(hass, monkeypatch, freezer, request):
    freezer.move_to(NOW)

    def make(*, cascade=False, ordinary=False, **settings):
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={"live_ac_grid_power_entity": "sensor.grid_w"},
            title="Grid charge tests",
        )
        entry.add_to_hass(hass)

        def add(load_id, data, subentry_type=SUBENTRY_TYPE_LOAD):
            assert hass.config_entries.async_add_subentry(
                entry,
                ConfigSubentry(
                    subentry_id=load_id,
                    subentry_type=subentry_type,
                    title=load_id,
                    data=data,
                    unique_id=None,
                ),
            )

        def battery(load_id, gate, output):
            return {
                CONF_LOAD_ENERGY_LIMITED: True,
                CONF_LOAD_CAPACITY_WH: 1000,
                CONF_LOAD_POWER_W: 300,
                CONF_LOAD_MIN_RUNTIME_MIN: 0,
                CONF_LOAD_SOC_ENTITY: f"sensor.{load_id}_soc",
                CONF_LOAD_POWER_ENTITY: f"sensor.{load_id}_input_w",
                CONF_LOAD_OUTPUT_POWER_ENTITY: f"sensor.{load_id}_output_w",
                CONF_LOAD_CHARGE_ENABLE: gate,
                CONF_LOAD_OUTPUT_SWITCH: output,
                CONF_LOAD_WAKE_TIMEOUT_S: 60,
            }

        add(
            "b1",
            {
                **battery("b1", B1_GATE, B1_OUTPUT),
                CONF_LOAD_CONTROL_SWITCH: ROOT,
                **settings,
            },
        )
        if cascade:
            add("b2", battery("b2", B2_GATE, B2_OUTPUT))
            add("leaf", {})
            add(
                "chain",
                {
                    CONF_CASCADE_MEMBER_IDS: ["b1", "b2"],
                    CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
                },
                SUBENTRY_TYPE_CASCADE,
            )
        if ordinary:
            add(
                "ordinary", {CONF_LOAD_POWER_W: 300, CONF_LOAD_CONTROL_SWITCH: ORDINARY}
            )
            hass.states.async_set(ORDINARY, "on")
        for switch in (ROOT, B1_GATE, B2_GATE, B1_OUTPUT, B2_OUTPUT):
            hass.states.async_set(switch, "off")
        for load_id in ("b1", "b2"):
            hass.states.async_set(f"sensor.{load_id}_soc", "45")
            hass.states.async_set(f"sensor.{load_id}_output_w", "0")
            hass.states.async_set(f"sensor.{load_id}_input_w", "300")
        hass.states.async_set("sensor.grid_w", "300", {"unit_of_measurement": "W"})
        c = BatteryManagerCoordinator(hass, entry)
        request.addfinalizer(c.cleanup)
        monkeypatch.setattr(c.grid_charge, "save", AsyncMock())
        monkeypatch.setattr(c, "_save_persistent_state", lambda: None)
        rig = Rig(hass, c)
        monkeypatch.setattr(c, "_switch_entity", rig.switch)
        return rig

    return make


async def test_selected_storage_charges_on_foreign_passthrough_and_stops_at_target(
    make_grid_rig, hass
):
    rig = make_grid_rig(ordinary=True)
    c = rig.coordinator
    hass.states.async_set(ROOT, "on")
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(B1_GATE, True)]
    c.grid_charge.save.assert_awaited()
    assert grid_storage.power(c, "b1") == 300
    hass.states.async_set(B1_OUTPUT, "on")
    assert grid_storage.power(c, "b1") is None
    hass.states.async_set(B1_OUTPUT, "off")

    # Both ordinary paths continue to enforce measured import. Only the
    # authorized charging gate is excluded from that stop.
    assert load_safety.grid_guard_diagnostic(c)["active"]
    actions = load_decision.collect(
        c, SimpleNamespace(load_plans=()), NOW, (), 0, {}, None
    )
    assert [(action.load_id, action.activate) for action in actions] == [
        ("ordinary", False)
    ]
    await gather(*(await load_safety.stop_unsafe_loads(c)))
    assert rig.calls == [(B1_GATE, True), (ORDINARY, False)]
    assert rig.state(B1_GATE) == "on"

    hass.states.async_set("sensor.b1_soc", "60")
    assert await rig.apply(b1=60) == set()
    assert rig.calls == [(B1_GATE, True), (ORDINARY, False), (B1_GATE, False)]
    assert rig.state(ROOT) == "on"
    assert grid_storage.power(c, "b1") is None


async def test_revocation_during_gate_confirmation_immediately_closes_it(
    make_grid_rig, hass
):
    rig = make_grid_rig()
    hass.states.async_set(ROOT, "on")
    rig.revoke_on = B1_GATE
    assert await rig.apply(b1=60) == set()
    assert rig.calls == [(B1_GATE, True), (B1_GATE, False)]
    assert rig.state(ROOT) == "on"


async def test_stop_obligation_survives_restart_and_waits_for_confirmed_off(
    make_grid_rig, hass, freezer
):
    rig = make_grid_rig()
    c = rig.coordinator
    hass.states.async_set(ROOT, "on")
    assert await rig.apply(b1=60) == {"b1"}
    rig.failed.add((B1_GATE, False))
    assert await rig.apply() == {"b1"}
    snapshot = c.grid_storage.snapshot()
    assert snapshot
    assert rig.state(B1_GATE) == "on"

    c.grid_storage = grid_storage.StorageControl()
    c.grid_storage.restore(snapshot)
    freezer.move_to(NOW + timedelta(seconds=61))
    assert await rig.apply() == {"b1"}
    assert rig.state(B1_GATE) == "on"

    rig.failed.clear()
    freezer.move_to(NOW + timedelta(seconds=122))
    assert await rig.apply() == set()
    assert rig.calls == [
        (B1_GATE, True),
        (B1_GATE, False),
        (B1_GATE, False),
        (B1_GATE, False),
    ]
    assert rig.state(ROOT) == "on"
    assert not c.grid_storage.snapshot()


@pytest.mark.parametrize(
    ("soc", "attributes"),
    [
        ("unavailable", {}),
        ("nan", {}),
        ("-1", {}),
        ("101", {}),
        ("45", {ATTR_ASSUMED_STATE: True}),
        ("45", {"unit_of_measurement": "V"}),
        ("45", {ATTR_RESTORED: True}),
    ],
)
async def test_unsafe_soc_does_not_authorize_an_existing_input(
    make_grid_rig, hass, soc, attributes
):
    rig = make_grid_rig()
    hass.states.async_set(ROOT, "on")
    hass.states.async_set("sensor.b1_soc", soc, attributes)
    assert grid_storage.soc(rig.coordinator, "b1") is None
    assert await rig.apply(b1=60) == set()
    assert rig.calls == []


@pytest.mark.parametrize(
    ("cache_patch", "state", "attributes", "latch", "expected"),
    [
        ({}, "unknown", {}, None, (56.8, NOW - timedelta(hours=168))),
        ({"observed_at": None}, "unavailable", {}, None, (56.8, None)),
        ({"observed_at": NOW.isoformat()}, "unavailable", {}, None, (56.8, NOW)),
        ({"entity_id": "sensor.other"}, "unavailable", {}, None, None),
        ({"soc": True}, "unavailable", {}, None, None),
        ({"observed_at": "2026-02-31T12:00:00+00:00"}, "unknown", {}, None, None),
        (
            {"observed_at": (NOW - timedelta(hours=168, seconds=1)).isoformat()},
            "unknown",
            {},
            None,
            None,
        ),
        (
            {"observed_at": (NOW + timedelta(seconds=1)).isoformat()},
            "unknown",
            {},
            None,
            None,
        ),
        ({}, "unavailable", {"unit_of_measurement": "V"}, None, None),
        ({}, "unavailable", {ATTR_ASSUMED_STATE: True}, None, None),
        ({}, "unknown", {ATTR_RESTORED: True}, None, None),
        ({}, "nan", {}, None, None),
        ({}, "unknown", {}, "soc", None),
        ({}, "unknown", {}, "telemetry", None),
    ],
)
async def test_grid_cache_requires_sleep_and_a_valid_publication_from_same_source(
    make_grid_rig, hass, cache_patch, state, attributes, latch, expected
):
    rig = make_grid_rig()
    c = rig.coordinator
    entity = "sensor.b1_soc"
    hass.states.async_set(entity, state, attributes)
    item = {
        "entity_id": entity,
        "soc": 56.8,
        "ts": NOW.isoformat(),
        "observed_at": (NOW - timedelta(hours=168)).isoformat(),
        **cache_patch,
    }
    c._load_soc_cache["b1"] = item.copy()
    if latch == "soc":
        c._load_soc_stale["b1"] = 56.8
    elif latch == "telemetry":
        c._load_freeze_stale.add("b1")
    assert grid_storage.cached_soc(c, "b1", NOW) == expected
    assert grid_storage.soc(c, "b1") is None
    assert c._load_soc_cache["b1"] == item


async def test_wake_requires_new_soc_and_times_out_with_the_gate_closed(
    make_grid_rig, hass, freezer
):
    rig = make_grid_rig()
    hass.states.async_set("sensor.b1_soc", "unavailable")
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(ROOT, True)]

    freezer.move_to(NOW + timedelta(seconds=59))
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(ROOT, True)]
    freezer.move_to(NOW + timedelta(seconds=60))
    assert await rig.apply(b1=60) == set()
    assert rig.calls == [(ROOT, True), (ROOT, False)]
    assert rig.state(B1_GATE) == "off"
    assert rig.coordinator.grid_storage.interrupted == {"b1"}
    freezer.move_to(NOW + timedelta(seconds=61))
    assert await rig.apply(b1=60) == set()
    assert rig.calls == [(ROOT, True), (ROOT, False)]


async def test_wake_starts_charging_only_after_a_post_command_soc_report(
    make_grid_rig, hass, freezer
):
    rig = make_grid_rig()
    hass.states.async_set("sensor.b1_soc", "unavailable")
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(ROOT, True)]
    freezer.move_to(NOW + timedelta(seconds=1))
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(ROOT, True)]
    hass.states.async_set("sensor.b1_soc", "46")
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(ROOT, True), (B1_GATE, True)]
    assert await rig.apply() == set()
    assert rig.calls[-2:] == [(B1_GATE, False), (ROOT, False)]


async def test_single_charge_respects_minimum_off_and_calibration(
    make_grid_rig, hass, freezer
):
    rig = make_grid_rig(**{CONF_LOAD_MIN_OFF_MIN: 2})
    hass.states.async_set(ROOT, "on")
    c = rig.coordinator
    c._last_load_switch["b1"] = NOW
    assert await rig.apply(b1=60) == set()
    freezer.move_to(NOW + timedelta(minutes=2))
    hass.states.async_set("sensor.b1_soc", "46")
    c._load_power_calibration_id = "b1"
    assert await rig.apply(b1=60) == set()
    assert rig.calls == []
    c._load_power_calibration_id = None
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(B1_GATE, True)]


async def test_downstream_grid_charge_requires_real_feedback_at_each_stage(
    make_grid_rig, hass, freezer
):
    rig = make_grid_rig(cascade=True)
    rig.coordinator.cascade_manager._state("chain")["enabled"] = True
    grid_storage.remember_live_soc(rig.coordinator, NOW)
    hass.states.async_set("sensor.b2_soc", "unavailable")
    assert await rig.apply(b2=60) == {"b2"}
    assert rig.calls == [(ROOT, True)]
    freezer.move_to(NOW + timedelta(seconds=1))
    assert await rig.apply(b2=60) == {"b2"}
    assert rig.calls == [(ROOT, True)]
    hass.states.async_set("sensor.b1_soc", "46")
    assert await rig.apply(b2=60) == {"b2"}
    assert rig.calls == [(ROOT, True), (B1_OUTPUT, True)]
    freezer.move_to(NOW + timedelta(seconds=2))
    hass.states.async_set("sensor.b2_input_w", "310")
    assert grid_storage.cached_soc(rig.coordinator, "b2", NOW) == (45, NOW)
    assert await rig.apply(b2=60) == {"b2"}
    assert rig.calls == [(ROOT, True), (B1_OUTPUT, True)]
    hass.states.async_set("sensor.b2_soc", "46")
    assert await rig.apply(b2=60) == {"b2"}
    assert rig.calls == [(ROOT, True), (B1_OUTPUT, True), (B2_GATE, True)]

    assert await rig.apply() == set()
    assert rig.calls == [
        (ROOT, True),
        (B1_OUTPUT, True),
        (B2_GATE, True),
        (B2_GATE, False),
        (B1_OUTPUT, False),
        (ROOT, False),
    ]
    assert rig.state(B1_GATE) == "off"


@pytest.mark.parametrize(
    ("member", "supply", "gate", "with_baseline"),
    [
        ("b1", ROOT, B1_GATE, True),
        ("b2", B1_OUTPUT, B2_GATE, True),
        ("b2", B1_OUTPUT, B2_GATE, False),
    ],
)
async def test_grid_gate_rejects_soc_reported_before_supply_command(
    make_grid_rig, hass, freezer, member, supply, gate, with_baseline
):
    rig = make_grid_rig(cascade=True)
    c = rig.coordinator
    c.cascade_manager._state("chain")["enabled"] = True
    grid_storage.remember_live_soc(c, NOW)
    entity = f"sensor.{member}_soc"
    hass.states.async_set(entity, "unavailable")
    if not with_baseline:
        hass.states.async_remove(f"sensor.{member}_input_w")
        hass.states.async_remove(f"sensor.{member}_output_w")
    target = {member: 60}
    published_before_command = False

    async def publish_during_journal_write():
        nonlocal published_before_command
        path = c.grid_storage.paths.get("chain")
        if path and supply in path.pending and not published_before_command:
            published_before_command = True
            freezer.move_to(NOW + timedelta(seconds=2))
            hass.states.async_set(entity, "46")
            freezer.move_to(NOW + timedelta(seconds=3))

    c.grid_charge.save.side_effect = publish_during_journal_write
    assert await rig.apply(**target) == {member}
    if member == "b2":
        freezer.move_to(NOW + timedelta(seconds=1))
        hass.states.async_set("sensor.b1_soc", "46")
        assert await rig.apply(**target) == {member}
    assert published_before_command
    assert rig.calls[-1] == (supply, True)

    freezer.move_to(NOW + timedelta(seconds=4))
    assert grid_storage.soc(c, member) == 46
    assert await rig.apply(**target) == {member}
    assert rig.calls[-1] == (supply, True)
    assert rig.state(gate) == "off"

    hass.states.async_set(entity, "46")
    assert await rig.apply(**target) == {member}
    assert rig.calls[-1] == (gate, True)
    assert rig.state(gate) == "on"


@pytest.fixture
async def restored_faulted_cascade(make_grid_rig):
    rig = make_grid_rig(cascade=True)
    c = rig.coordinator
    state = c.cascade_manager._state("chain")
    state["enabled"] = True
    assert await rig.apply(b2=60) == {"b2"}
    assert rig.calls == [(ROOT, True)]

    snapshot = c.grid_storage.snapshot()
    c.grid_storage = grid_storage.StorageControl()
    c.grid_storage.restore(snapshot)
    state.update(
        enabled=False,
        phase="fault",
        fault="root_transition_failed",
        fault_safe_off_complete=False,
    )
    rig.calls.clear()
    return rig


@pytest.mark.parametrize("changed", ["current", "retained"])
async def test_restored_cascade_shutdown_keeps_changed_actors_untouched(
    restored_faulted_cascade, hass, changed
):
    rig = restored_faulted_cascade
    c = rig.coordinator
    replacement = "switch.replacement_input"
    hass.states.async_set(replacement, "on")
    original = c.entry.subentries["b1"].data
    assert hass.config_entries.async_update_subentry(
        c.entry,
        c.entry.subentries["b1"],
        data={**original, CONF_LOAD_CONTROL_SWITCH: replacement},
    )
    if changed == "retained":
        manager = c.cascade_manager
        manager._state("chain")["actor_topology"] = manager._topology("chain")
        assert hass.config_entries.async_update_subentry(
            c.entry, c.entry.subentries["b1"], data=original
        )

    assert await rig.apply() == {"b2"}
    assert rig.calls == []
    assert rig.state(replacement) == "on"
    assert rig.state(ROOT) == "on"
    assert "chain" in c.grid_storage.snapshot()

    hass.states.async_set(ROOT, "off")
    assert await rig.apply() == set()
    assert rig.calls == []
    assert rig.state(replacement) == "on"
    assert c.grid_storage.snapshot() == {}


async def test_restored_cascade_shutdown_retries_matching_actors(
    restored_faulted_cascade,
):
    rig = restored_faulted_cascade
    assert await rig.apply() == {"b2"}
    assert rig.calls == [(ROOT, False)]
    assert rig.state(ROOT) == "off"
    assert await rig.apply() == set()
    assert rig.calls == [(ROOT, False)]
    assert rig.coordinator.grid_storage.snapshot() == {}


async def test_start_requires_a_durable_stop_obligation(make_grid_rig, hass):
    rig = make_grid_rig()
    hass.states.async_set(ROOT, "on")
    rig.coordinator.grid_charge.save.side_effect = OSError("store unavailable")
    with pytest.raises(OSError, match="store unavailable"):
        await rig.apply(b1=60)
    assert rig.calls == []
    assert rig.state(B1_GATE) == "off"
    assert not rig.coordinator.grid_storage.snapshot()


async def test_gate_off_does_not_clear_still_active_charging_feedback(
    make_grid_rig, hass
):
    feedback = "binary_sensor.actual_charge"
    rig = make_grid_rig(**{CONF_LOAD_CHARGING_FEEDBACK_ENTITY: feedback})
    hass.states.async_set(ROOT, "on")
    hass.states.async_set(feedback, "on")
    assert await rig.apply(b1=60) == {"b1"}
    assert await rig.apply() == {"b1"}
    assert rig.state(B1_GATE) == "off"
    assert rig.state(ROOT) == "on"
    assert rig.coordinator.grid_storage.snapshot()
    hass.states.async_set(feedback, "off")
    assert await rig.apply() == set()


@pytest.mark.parametrize("reason", ["disabled", "fault", "hands_off", "running"])
async def test_grid_charge_cannot_take_over_a_protected_cascade(make_grid_rig, reason):
    rig = make_grid_rig(cascade=True)
    state = rig.coordinator.cascade_manager._state("chain")
    state["enabled"] = reason != "disabled"
    if reason in ("fault", "hands_off"):
        state[reason] = True
    if reason == "running":
        state["phase"] = reason
    assert await rig.apply(b2=60) == set()
    assert rig.calls == []
    assert not rig.coordinator.grid_storage.snapshot()


async def test_late_gate_feedback_is_stopped_after_authorization_is_withdrawn(
    make_grid_rig, hass, freezer
):
    rig = make_grid_rig()
    hass.states.async_set(ROOT, "on")
    rig.failed.add((B1_GATE, True))
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(B1_GATE, True)]
    assert rig.state(B1_GATE) == "off"
    assert await rig.apply() == {"b1"}
    freezer.move_to(NOW + timedelta(seconds=1))
    hass.states.async_set(B1_GATE, "on")

    assert await rig.apply() == set()
    assert rig.calls == [(B1_GATE, True), (B1_GATE, False)]
    assert rig.state(B1_GATE) == "off"
    assert rig.state(ROOT) == "on"


async def test_manual_gate_off_during_charge_interrupts_the_order(make_grid_rig, hass):
    rig = make_grid_rig()
    hass.states.async_set(ROOT, "on")
    assert await rig.apply(b1=60) == {"b1"}
    hass.states.async_set(B1_GATE, "off")
    assert await rig.apply(b1=60) == set()
    assert rig.coordinator.grid_storage.interrupted == {"b1"}
    assert not grid_storage.can_start(rig.coordinator, "b1", 60)
    assert await rig.apply(b1=60) == set()
    assert rig.calls == [(B1_GATE, True)]
    assert rig.state(ROOT) == "on"


async def test_released_input_keeps_cleanup_obligation_until_both_actors_report_off(
    make_grid_rig, hass
):
    rig = make_grid_rig()
    assert await rig.apply(b1=60) == {"b1"}
    assert rig.calls == [(B1_GATE, True), (ROOT, True)]
    rig.coordinator._load_bm_enabled["b1"] = False
    hass.states.async_set(B1_GATE, "off")
    assert await rig.apply() == {"b1"}
    assert rig.state(ROOT) == "on"
    hass.states.async_set(ROOT, "off")
    assert await rig.apply() == set()
    assert rig.calls == [(B1_GATE, True), (ROOT, True)]


def test_invalid_storage_journal_never_creates_a_cleanup_claim():
    control = grid_storage.StorageControl()
    control.restore(None)
    assert control.owned == set()
    control.restore(
        {
            "malformed": {"members": ["b1"], "actors": [None], "input_was_on": False},
            "wrong_flag": {
                "members": ["b1"],
                "actors": [B1_GATE],
                "input_was_on": "on",
            },
        }
    )
    assert control.snapshot() == {}


@pytest.mark.parametrize(("cap", "allowed"), [(299, False), (300, True)])
async def test_binary_single_charger_requires_full_device_capacity(
    make_grid_rig, hass, cap, allowed
):
    rig = make_grid_rig(**{CONF_LOAD_MAX_CHARGE_POWER_W: cap})
    hass.states.async_set(ROOT, "on")
    assert grid_storage.can_start(rig.coordinator, "b1", 60) is allowed
    assert rig.calls == []
    rig.coordinator.grid_charge.save.assert_not_awaited()
    assert await rig.apply(b1=60) == ({"b1"} if allowed else set())
    assert rig.calls == ([(B1_GATE, True)] if allowed else [])


async def test_detected_draw_above_device_capacity_interrupts_active_grid_charge(
    make_grid_rig, hass
):
    rig = make_grid_rig(**{CONF_LOAD_MAX_CHARGE_POWER_W: 350})
    hass.states.async_set(ROOT, "on")
    assert await rig.apply(b1=60) == {"b1"}
    hass.states.async_set("sensor.b1_input_w", "399", {"unit_of_measurement": "W"})
    assert await rig.apply(b1=60) == set()
    assert rig.coordinator.grid_storage.interrupted == {"b1"}
    assert rig.calls == [(B1_GATE, True), (B1_GATE, False)]


async def test_cascade_readiness_distinguishes_disabled_route_from_enabled_route(
    make_grid_rig,
):
    rig = make_grid_rig(cascade=True)
    assert not grid_storage.can_start(rig.coordinator, "b2", 60)
    rig.coordinator.cascade_manager._state("chain")["enabled"] = True
    assert grid_storage.can_start(rig.coordinator, "b2", 60)
    assert rig.calls == []
    rig.coordinator.grid_charge.save.assert_not_awaited()


@pytest.mark.parametrize("fail_save", [False, True])
async def test_undispatched_gate_is_removed_from_pending_edges_if_receipt_fails(
    make_grid_rig, hass, fail_save
):
    rig = make_grid_rig()
    hass.states.async_set(ROOT, "on")
    c = rig.coordinator
    prepared = []

    async def save():
        pending = c.grid_storage.snapshot()["b1"]["pending"]
        if B1_GATE in pending:
            prepared.append(pending[B1_GATE])
            if fail_save:
                raise OSError("edge journal unavailable")
            rig.denied.add("b1")

    c.grid_charge.save.side_effect = save
    if fail_save:
        with pytest.raises(OSError, match="edge journal unavailable"):
            await rig.apply(b1=60)
        assert c.grid_storage.snapshot()["b1"]["pending"] == {}
    else:
        assert await rig.apply(b1=60) == set()
    assert len(prepared) == 1
    assert rig.calls == []
    assert rig.state(B1_GATE) == "off"
    assert await rig.apply() == set()
    assert not c.grid_storage.snapshot()


@pytest.mark.parametrize("outcome", ["fresh", "silent", "error", "missing", "other"])
async def test_quiet_matter_input_needs_a_real_report_after_manual_wake(
    make_grid_rig, hass, monkeypatch, freezer, outcome
):
    import sys

    rig = make_grid_rig()
    c = rig.coordinator
    path = grid_storage.GridPath(
        ("b1",),
        (ROOT, B1_GATE),
        False,
        stopping=True,
        probe=True,
        soc_refresh=True,
        pending={ROOT: NOW.isoformat()},
        probe_context="manual-wake",
    )
    c.grid_storage.paths["b1"] = path
    hass.states.async_remove(ROOT)
    registry = grid_storage.er.async_get(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=c.entry.entry_id, identifiers={("matter", "test-plug")}
    )
    registry.async_get_or_create(
        "switch",
        "other" if outcome == "other" else "matter",
        "plug",
        suggested_object_id="grid_input",
        device_id=device.id,
    )
    hass.states.async_set(ROOT, "off")
    hass.config.components.add("matter")

    async def read(*, node_id):
        assert node_id == 42
        if outcome == "error":
            raise TimeoutError
        if outcome == "fresh":
            hass.states.async_set(ROOT, "off")

    interview = AsyncMock(side_effect=read)
    helpers = SimpleNamespace(
        get_matter=lambda _: SimpleNamespace(
            matter_client=SimpleNamespace(interview_node=interview)
        ),
        node_from_ha_device_id=lambda _, key: (
            SimpleNamespace(node_id=42)
            if key == device.id and outcome != "missing"
            else None
        ),
    )
    monkeypatch.setitem(sys.modules, "homeassistant.components.matter.helpers", helpers)
    freezer.move_to(NOW + timedelta(seconds=59))
    await rig.apply()
    interview.assert_not_awaited()
    assert ROOT in path.pending

    freezer.move_to(NOW + timedelta(seconds=60))
    await rig.apply()
    await hass.async_block_till_done(wait_background_tasks=True)
    await rig.apply()
    await hass.async_block_till_done(wait_background_tasks=True)
    if outcome in ("other", "missing"):
        interview.assert_not_awaited()
    else:
        interview.assert_awaited_once_with(node_id=42)
    assert not rig.calls
    assert hass.states.get(ROOT).last_changed == NOW
    if outcome == "fresh":
        assert not c.grid_storage.paths
    else:
        assert c.grid_storage.paths["b1"].pending == {ROOT: NOW.isoformat()}


async def test_manual_wake_losing_dispatch_ownership_leaves_no_phantom_command(
    make_grid_rig, hass, monkeypatch
):
    rig = make_grid_rig()
    c = rig.coordinator
    hass.states.async_set("sensor.b1_soc", "unavailable")
    ownership = []

    def lost_ownership(entity_id, turn_on, actor_owner):
        ownership.append((entity_id, turn_on, actor_owner))
        assert ROOT in c.grid_storage.paths["b1"].pending
        return False

    monkeypatch.setattr(c, "_switch_entity_owned", lost_ownership)
    monkeypatch.setattr(c, "async_request_refresh", AsyncMock())
    await grid_storage.apply(
        c, {"b1": 100}, lambda _: True, probe=True, soc_refresh=True
    )
    assert ownership == [(ROOT, True, "load:b1")]
    assert not rig.calls
    assert ROOT not in c._load_actor_requests
    assert not c.grid_storage.snapshot()
