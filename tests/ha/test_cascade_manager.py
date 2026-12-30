"""Central cascade actor ordering and proof-window tests."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import Context, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager import cascade_manager as cascade_manager_module
from custom_components.battery_manager.binary_sensor import CascadeRecommendationSensor
from custom_components.battery_manager.cascade_manager import CascadeManager
from custom_components.battery_manager.const import (
    ACTOR_MODE_SHARED,
    CASCADE_ACTOR_JOURNAL_LIMIT,
    CASCADE_OFF_CONFIRM_GRACE_S,
    CASCADE_SAFE_OFF_RECOVERY_S,
    CONF_CASCADE_ACTOR_TIMEOUT_S,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_GATE_ACTOR_MODE,
    CONF_LOAD_INPUT_ACTOR_MODE,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_OUTPUT_ACTOR_MODE,
    CONF_LOAD_OUTPUT_POWER_ENTITY,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_WAKE_TIMEOUT_S,
    DOMAIN,
    SERVICE_TEST_CASCADE_TERMINAL,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.core import (
    CascadeMember,
    CascadeMemberFlow,
    CascadeSlotFlow,
    CascadeSourceSegment,
    HourSlot,
    LoadCascade,
    PlanInputs,
    SurplusLoad,
    SurplusLoadState,
    SystemConfig,
    plan,
)
from custom_components.battery_manager.entity import ensure_devices
from custom_components.battery_manager.sensor import CascadeModeSensor
from custom_components.battery_manager.switch import CascadeAutomationSwitch


async def test_latched_cascade_terminal_without_power_reading_books_no_aux(
    hass, freezer, request, monkeypatch
):
    now = datetime(2026, 11, 18, 5, tzinfo=UTC)
    freezer.move_to(now)
    entry = MockConfigEntry(domain=DOMAIN, data={}, title="Battery Manager", version=2)
    entry.add_to_hass(hass)
    for subentry_id, subentry_type, data in (
        (
            "storage",
            SUBENTRY_TYPE_LOAD,
            {
                CONF_LOAD_ENERGY_LIMITED: True,
                CONF_LOAD_CAPACITY_WH: 2000,
                CONF_LOAD_POWER_W: 300.0,
                CONF_LOAD_SOC_ENTITY: "sensor.storage_soc",
            },
        ),
        (
            "terminal",
            SUBENTRY_TYPE_LOAD,
            {
                CONF_LOAD_POWER_W: 300.0,
                CONF_LOAD_POWER_ENTITY: "sensor.terminal_power",
            },
        ),
        (
            "chain",
            SUBENTRY_TYPE_CASCADE,
            {
                CONF_CASCADE_MEMBER_IDS: ["storage"],
                CONF_CASCADE_TERMINAL_LOAD_ID: "terminal",
            },
        ),
    ):
        assert hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                subentry_id=subentry_id,
                subentry_type=subentry_type,
                title=subentry_id,
                data=data,
                unique_id=None,
            ),
        )
    hass.states.async_set("sensor.storage_soc", "90")
    hass.states.async_set("sensor.terminal_power", "unavailable")
    coordinator = BatteryManagerCoordinator(hass, entry)
    request.addfinalizer(coordinator.cleanup)
    monkeypatch.setattr(coordinator, "_save_persistent_state", lambda: None)
    coordinator._cascade_state["chain"] = {"enabled": True}
    coordinator._load_power_warning["terminal"] = True
    coordinator._load_learned_power_w["terminal"] = 300.0
    config = coordinator.build_system_config()
    states = coordinator._get_load_states(now)
    terminal = next(state for state in states if state.load_id == "terminal")
    assert terminal.available and terminal.saturated_power_w == 0.0
    storage = next(state for state in states if state.load_id == "storage")
    assert storage.available and storage.soc_percent == 90.0
    local_now = storage.soc_observed_at
    assert local_now is not None
    slots = tuple(
        HourSlot(
            i, local_now + timedelta(hours=i), 1.0, local_now.hour + i, 0.0, 0.0, 0.0
        )
        for i in range(2)
    )

    (cascade,) = plan(config, PlanInputs(local_now, 5.0, slots, states)).cascade_plans

    assert len(cascade.flows) == 2
    assert cascade.planned_aux_energy_wh == 0.0
    assert cascade.schedule == (False, False)
    assert all(not flow.segments for flow in cascade.flows)


class _States:
    def __init__(self, now: datetime) -> None:
        self.values = {
            "switch.input": SimpleNamespace(state="off", attributes={}),
            "switch.gate": SimpleNamespace(state="off", attributes={}),
            "switch.output": SimpleNamespace(state="off", attributes={}),
            "switch.leaf": SimpleNamespace(state="off", attributes={}),
            "sensor.soc": SimpleNamespace(
                state="90",
                attributes={},
                last_updated=now,
                last_reported=now,
            ),
            "sensor.output_power": SimpleNamespace(
                state="300",
                attributes={},
                last_updated=now,
                last_reported=now,
            ),
            "sensor.input_power": SimpleNamespace(
                state="0",
                attributes={},
                last_updated=now,
                last_reported=now,
            ),
        }

    def get(self, entity_id):
        return self.values.get(entity_id)


class _Coordinator:
    def __init__(
        self,
        now: datetime,
        *,
        shared: bool = False,
        shared_input: bool = False,
    ) -> None:
        storage_data = {
            CONF_LOAD_SOC_ENTITY: "sensor.soc",
            CONF_LOAD_CONTROL_SWITCH: "switch.input",
            CONF_LOAD_CHARGE_ENABLE: "switch.gate",
            CONF_LOAD_OUTPUT_SWITCH: "switch.output",
            CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.output_power",
            CONF_LOAD_POWER_ENTITY: "sensor.input_power",
        }
        if shared:
            storage_data[CONF_LOAD_OUTPUT_ACTOR_MODE] = ACTOR_MODE_SHARED
        if shared_input:
            storage_data[CONF_LOAD_INPUT_ACTOR_MODE] = ACTOR_MODE_SHARED
        self.entry = SimpleNamespace(
            entry_id="entry",
            subentries={
                "b1": SimpleNamespace(
                    subentry_type=SUBENTRY_TYPE_LOAD,
                    data=storage_data,
                    title="B1",
                ),
                "leaf": SimpleNamespace(
                    subentry_type=SUBENTRY_TYPE_LOAD,
                    data={CONF_LOAD_CONTROL_SWITCH: "switch.leaf"},
                    title="Leaf",
                ),
                "chain": SimpleNamespace(
                    subentry_type=SUBENTRY_TYPE_CASCADE,
                    data={
                        CONF_CASCADE_MEMBER_IDS: ["b1"],
                        CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
                    },
                    title="Chain",
                ),
            },
        )
        self.hass = SimpleNamespace(states=_States(now))
        self._cascade_state = {}
        self.calls = []
        self.saved = 0
        self.flushed = 0
        self.listener_updates = 0

    def authority_revoked(self, _inputs):
        return False

    def _read_float(self, entity_id):
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        return float(state.state)

    def _read_power_w(self, entity_id):
        return BatteryManagerCoordinator._read_power_w(self, entity_id)

    def _entity_is_on(self, entity_id):
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == "on"

    def _entity_tristate(self, entity_id):
        return BatteryManagerCoordinator._entity_tristate(self, entity_id)

    def _charging_is_active(self, data):
        return BatteryManagerCoordinator._charging_is_active(self, data)

    async def _switch_entity(
        self, entity_id, turn_on, *, actor_owner=None, context=None
    ):
        self.calls.append((entity_id, turn_on))
        self.hass.states.values[entity_id].state = "on" if turn_on else "off"
        return True

    def _save_persistent_state(self):
        self.saved += 1

    async def async_book_terminal_test(self, cascade_id, snapshot):
        await self.async_flush_persistent_state()
        return True

    async def async_flush_persistent_state(self):
        self.flushed += 1

    def async_update_listeners(self):
        self.listener_updates += 1

    @staticmethod
    def _load_standby_bar(data):
        return max(10.0, 0.1 * float(data["power_w"]))

    def load_bm_enabled(self, load_id):
        return getattr(self, "_load_bm_enabled", {}).get(load_id, True)

    def released_load_actors(self):
        return {
            sub.data[key]
            for load_id, sub in self.entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE_LOAD
            and not self.load_bm_enabled(load_id)
            for key in (
                CONF_LOAD_CONTROL_SWITCH,
                CONF_LOAD_CHARGE_ENABLE,
                CONF_LOAD_OUTPUT_SWITCH,
            )
            if sub.data.get(key)
        }


class _LiveIncidentCoordinator(_Coordinator):
    """Exact actor topology from the 2026-09-01 Bad cascade incident."""

    def __init__(self, now: datetime) -> None:
        super().__init__(now, shared_input=True)
        self.entry.subentries = {
            "b1": SimpleNamespace(
                subentry_type=SUBENTRY_TYPE_LOAD,
                data={
                    CONF_LOAD_SOC_ENTITY: "sensor.b1_soc",
                    CONF_LOAD_CONTROL_SWITCH: "switch.bad_waschmaschine",
                    CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge_b1",
                    CONF_LOAD_INPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                    CONF_LOAD_OUTPUT_SWITCH: "switch.b1_output",
                    CONF_LOAD_OUTPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                    CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.b1_output_power",
                    CONF_LOAD_POWER_ENTITY: "sensor.b1_input_power",
                    "wake_timeout_s": 60,
                },
                title="Fossibot F2400-B",
            ),
            # B2's input is deliberately transparent: the live subentry has no
            # control_switch_entity.  It only contributes its output actor.
            "b2": SimpleNamespace(
                subentry_type=SUBENTRY_TYPE_LOAD,
                data={
                    CONF_LOAD_SOC_ENTITY: "sensor.b2_soc",
                    CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge_b2",
                    CONF_LOAD_OUTPUT_SWITCH: "switch.b2_output",
                    CONF_LOAD_OUTPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                    CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.b2_output_power",
                    CONF_LOAD_POWER_ENTITY: "sensor.b2_input_power",
                    "wake_timeout_s": 60,
                },
                title="Fossibot F2400-B2",
            ),
            # The terminal dehumidifier is recommendation-only in production.
            "leaf": SimpleNamespace(
                subentry_type=SUBENTRY_TYPE_LOAD,
                data={},
                title="Entfeuchter Keller",
            ),
            "chain": SimpleNamespace(
                subentry_type=SUBENTRY_TYPE_CASCADE,
                data={
                    CONF_CASCADE_MEMBER_IDS: ["b1", "b2"],
                    CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
                },
                title="Bad",
            ),
        }
        for entity_id in (
            "switch.bad_waschmaschine",
            "input_boolean.charge_b1",
            "switch.b1_output",
            "input_boolean.charge_b2",
            "switch.b2_output",
        ):
            self.hass.states.values[entity_id] = SimpleNamespace(
                state="off", attributes={}
            )
        for entity_id, value in (
            ("sensor.b1_soc", "89.4"),
            ("sensor.b1_input_power", "0"),
            ("sensor.b1_output_power", "0"),
            ("sensor.b2_soc", "89.1"),
            ("sensor.b2_input_power", "0"),
            ("sensor.b2_output_power", "0"),
        ):
            self.hass.states.values[entity_id] = SimpleNamespace(
                state=value,
                attributes={},
                last_updated=now,
                last_reported=now,
            )


async def test_reverse_handover_wakes_recursive_supply_before_output():
    """Bad 00:14: a sleeping B2 behind sleeping B1 must be supplied in order."""
    now = datetime(2026, 9, 6, 0, 14, tzinfo=UTC)
    coordinator = _LiveIncidentCoordinator(now - timedelta(minutes=6))
    # Add a running B3 so the requested B2 and its predecessor are both asleep.
    b3 = SimpleNamespace(
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="B3",
        data={
            **coordinator.entry.subentries["b2"].data,
            CONF_LOAD_SOC_ENTITY: "sensor.b3_soc",
            CONF_LOAD_OUTPUT_SWITCH: "switch.b3_output",
            CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge_b3",
            CONF_LOAD_POWER_ENTITY: "sensor.b3_input_power",
            CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.b3_output_power",
        },
    )
    coordinator.entry.subentries["b3"] = b3
    coordinator.entry.subentries["chain"].data[CONF_CASCADE_MEMBER_IDS].append("b3")
    for entity in ("switch.b3_output", "input_boolean.charge_b3"):
        coordinator.hass.states.values[entity] = SimpleNamespace(
            state="on" if entity.endswith("output") else "off", attributes={}
        )
    for entity in ("sensor.b3_soc", "sensor.b3_input_power", "sensor.b3_output_power"):
        coordinator.hass.states.values[entity] = SimpleNamespace(
            state="50", attributes={}, last_updated=now, last_reported=now
        )
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        enabled=True, phase="running", source="b3", claims={"switch.b3_output": True}
    )
    assert await manager._handover("chain", "b2", now)
    assert coordinator.calls == [("switch.bad_waschmaschine", True)]
    assert state["wake_member_index"] == 0
    topology = manager._topology("chain")
    idle = SimpleNamespace(flows=())
    assert await manager._continue_member_wake(
        "chain", topology, idle, now + timedelta(seconds=5)
    )
    assert coordinator.calls == [("switch.bad_waschmaschine", True)]
    _publish_soc(coordinator, "sensor.b1_soc", "48", now + timedelta(seconds=10))
    assert await manager._continue_member_wake(
        "chain", topology, idle, now + timedelta(seconds=10)
    )
    assert coordinator.calls[-1] == ("switch.b1_output", True)
    assert state["wake_member_index"] == 1
    _publish_soc(coordinator, "sensor.b2_soc", "70", now + timedelta(seconds=20))
    assert await manager._continue_member_wake(
        "chain", topology, idle, now + timedelta(seconds=20)
    )
    assert coordinator.calls[-1] == ("switch.b2_output", True)
    _publish_soc(coordinator, "sensor.b3_soc", "50", now + timedelta(seconds=30))
    assert await manager._continue_member_wake(
        "chain", topology, idle, now + timedelta(seconds=30)
    )
    assert state["phase"] == "proving"
    assert state["source"] == "b2"
    assert coordinator.calls[-2:] == [
        ("switch.b1_output", False),
        ("switch.bad_waschmaschine", False),
    ]
    assert ("switch.b3_output", False) not in coordinator.calls
    assert coordinator.hass.states.get("switch.b3_output").state == "on"
    assert state["fault"] is None


async def test_reverse_handover_missing_wake_evidence_stops_within_deadline():
    """Missing Root-wake telemetry must never result in an output ON command."""
    now = datetime(2026, 9, 6, 0, 14, tzinfo=UTC)
    coordinator = _LiveIncidentCoordinator(now - timedelta(minutes=6))
    coordinator.hass.states.get("switch.b2_output").state = "on"
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        enabled=True, phase="running", source="b2", claims={"switch.b2_output": True}
    )
    assert await manager._handover("chain", "b1", now)
    assert coordinator.calls == [("switch.bad_waschmaschine", True)]
    live = (
        SurplusLoadState("b1", soc_percent=70),
        SurplusLoadState("b2", soc_percent=50),
        SurplusLoadState("leaf"),
    )
    await manager._apply_one("chain", _aux_plan(now), live, now + timedelta(seconds=61))
    assert ("switch.b1_output", True) not in coordinator.calls
    assert coordinator.hass.states.get("switch.b2_output").state == "off"
    assert coordinator.hass.states.get("switch.bad_waschmaschine").state == "off"
    assert state["retry_used"] is True
    assert state["retry_at"] is not None


async def test_reverse_handover_uses_awake_powered_member_directly():
    """An already powered, freshly reporting member needs no Root wake."""
    now = datetime(2026, 9, 6, 0, 14, tzinfo=UTC)
    coordinator = _LiveIncidentCoordinator(now)
    coordinator.hass.states.get("switch.b1_output").state = "on"
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, phase="running", source="b1")
    assert await manager._handover("chain", "b2", now)
    assert coordinator.calls == [
        ("switch.b2_output", True),
        ("switch.b1_output", False),
    ]
    assert state["phase"] == "proving"


def _live_incident_plan(
    manager: CascadeManager, now: datetime
) -> tuple[SystemConfig, PlanInputs, object]:
    """Plan the live 89.25 % two-Fossibot topology at 22:29."""
    config = SystemConfig(
        loads=(
            SurplusLoad(
                "b1", "Fossibot F2400-B", 250, 0.05, 5, 5, True, 2000, 90, True
            ),
            SurplusLoad(
                "b2", "Fossibot F2400-B2", 499, 0.05, 5, 5, True, 2000, 90, True
            ),
            SurplusLoad("leaf", "Entfeuchter Keller", 426.1, 0.15, 15, 15, False),
        ),
        cascades=(
            LoadCascade(
                "chain",
                (
                    CascadeMember("b1", 20, 50, 0.9, 0.9, output_overhead_w=20),
                    CascadeMember("b2", 20, 50, 1, 1, output_overhead_w=20),
                ),
                "leaf",
            ),
        ),
    )
    # The first slot is the 31-minute remainder at 22:29; two complete night
    # slots follow.  This recreates the live immediate 0.6-kWh Aux booking.
    slots = tuple(
        HourSlot(
            index,
            now + timedelta(hours=index),
            31 / 60 if index == 0 else 1.0,
            (22 + index) % 24,
            0.0,
            0.0,
            0.0,
        )
        for index in range(3)
    )
    inputs = PlanInputs(
        now,
        75.0,
        slots,
        (
            SurplusLoadState(
                "b1", soc_percent=89.4, soc_source="live", soc_observed_at=now
            ),
            SurplusLoadState(
                "b2", soc_percent=89.1, soc_source="live", soc_observed_at=now
            ),
            SurplusLoadState("leaf"),
        ),
        cascade_runtime_states=(manager.runtime_state("chain"),),
    )
    return config, inputs, plan(config, inputs)


def _aux_plan(
    now: datetime,
    *,
    soc_start_percent: float = 90.0,
    soc_end_percent: float = 85.0,
):
    segment = CascadeSourceSegment(0, 0.0, 0.5, "aux", "b1", False, 150.0)
    return SimpleNamespace(
        flows=(
            CascadeSlotFlow(
                segments=(segment,),
                member_flows=(
                    CascadeMemberFlow(
                        "b1",
                        soc_start_percent,
                        soc_end_percent,
                        battery_discharge_wh=160,
                    ),
                ),
            ),
        ),
        provisional_live_soc_required=False,
        recovery_deadline=now + timedelta(hours=6),
        aggregate_soc_percent=90.0,
        aggregate_soc_stale=False,
        planned_root_energy_wh=0.0,
        planned_aux_energy_wh=150.0,
    )


def _root_plan(now: datetime):
    segment = CascadeSourceSegment(0, 0.0, 1.0, "direct_pv", None, True, 300.0)
    return SimpleNamespace(
        flows=(
            CascadeSlotFlow(
                root_input_wh=600.0,
                segments=(segment,),
                member_flows=(
                    CascadeMemberFlow(
                        "b1",
                        50,
                        60,
                        own_charge_input_wh=300,
                        battery_charge_wh=270,
                    ),
                ),
            ),
        ),
        provisional_live_soc_required=False,
        recovery_deadline=now + timedelta(hours=6),
    )


def _publish_soc(
    coordinator: _Coordinator,
    entity_id: str,
    value: str,
    observed_at: datetime,
) -> None:
    state = coordinator.hass.states.values[entity_id]
    state.state = value
    state.last_updated = observed_at
    state.last_reported = observed_at


def test_automation_switch_exposes_hands_off_reason() -> None:
    entity = SimpleNamespace(
        coordinator=SimpleNamespace(
            data={
                "cascade_plans": {
                    "chain": {
                        "phase": "hands_off",
                        "hands_off": True,
                        "fault": None,
                    }
                }
            }
        ),
        _subentry_id="chain",
    )

    attrs = CascadeAutomationSwitch.extra_state_attributes.fget(entity)

    assert attrs == {
        "phase": "hands_off",
        "hands_off": True,
        "fault": None,
        "fault_detail": None,
        "activation_blocked_reason": None,
        "activation_blocked_actors": [],
        "restart_reconcile_pending": False,
        "restart_reconcile_actors": [],
    }


async def test_automation_switch_only_publishes_accepted_ownership_changes() -> None:
    """Cascade activation is fail-closed: a rejected takeover must not be
    rendered as ON, while disable always publishes the resulting safe state."""
    coordinator = SimpleNamespace(
        async_set_cascade_enabled=AsyncMock(side_effect=[False, True, True])
    )
    entity = SimpleNamespace(
        coordinator=coordinator,
        _subentry_id="chain",
        async_write_ha_state=Mock(),
    )

    await CascadeAutomationSwitch.async_turn_on(entity)
    assert entity.async_write_ha_state.call_count == 0
    await CascadeAutomationSwitch.async_turn_on(entity)
    await CascadeAutomationSwitch.async_turn_off(entity)

    assert coordinator.async_set_cascade_enabled.await_args_list == [
        (("chain", True),),
        (("chain", True),),
        (("chain", False),),
    ]
    assert entity.async_write_ha_state.call_count == 2


def test_root_recommendation_is_off_when_cascade_automation_is_off() -> None:
    """A hypothetical Root plan is never an operational recommendation."""
    plan_payload = {
        "enabled": False,
        "planned_root_energy_kwh": 7.8,
    }
    entity = SimpleNamespace(
        _plan=lambda: plan_payload,
    )

    assert CascadeRecommendationSensor.is_on.fget(entity) is False

    plan_payload["enabled"] = True
    assert CascadeRecommendationSensor.is_on.fget(entity) is True


def test_disabled_cascade_cannot_reserve_energy_in_operational_plan() -> None:
    """Automation OFF is planner OFF, not a global commissioning preview."""
    now = datetime(2026, 9, 2, 22, 30)
    coordinator = _LiveIncidentCoordinator(now)
    coordinator.raw_config = {}
    manager = CascadeManager(coordinator)
    config, inputs, _preview = _live_incident_plan(manager, now)

    blocked = manager.planning_blocked_load_ids()
    assert blocked == {"b1", "b2", "leaf"}
    disabled_inputs = replace(
        inputs,
        load_states=tuple(
            replace(state, available=False) if state.load_id in blocked else state
            for state in inputs.load_states
        ),
    )

    disabled = plan(config, disabled_inputs)
    no_cascade = plan(replace(config, cascades=()), disabled_inputs)

    assert disabled.cascade_plans[0].planned_root_energy_wh == 0.0
    assert disabled.cascade_plans[0].planned_aux_energy_wh == 0.0
    assert all(item.planned_energy_wh == 0.0 for item in disabled.load_plans)
    assert disabled.trajectory == no_cascade.trajectory

    manager._state("chain")["enabled"] = True
    assert manager.planning_blocked_load_ids() == set()


def test_bulky_cascade_timelines_are_not_recorded() -> None:
    assert CascadeRecommendationSensor._unrecorded_attributes == {
        "member_details",
        "schedule",
    }
    assert CascadeModeSensor._unrecorded_attributes == {
        "member_details",
        "schedule",
    }


async def test_wake_order_and_two_sample_power_proof() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True

    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )
    assert coordinator.calls == [("switch.input", True)]
    assert manager._state("chain")["phase"] == "waking_members"

    _publish_soc(coordinator, "sensor.soc", "90", now + timedelta(seconds=1))
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now + timedelta(seconds=1),
    )
    assert coordinator.calls == [
        ("switch.input", True),
        ("switch.output", True),
        ("switch.leaf", True),
        ("switch.input", False),
    ]
    assert manager._state("chain")["phase"] == "proving"
    coordinator.hass.states.get("sensor.output_power").last_reported = now + timedelta(
        seconds=1
    )

    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )
    power = coordinator.hass.states.get("sensor.output_power")
    power.last_updated = now + timedelta(seconds=61)
    power.state = "310"
    await manager._apply_one(
        "chain",
        _aux_plan(now + timedelta(seconds=61)),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now + timedelta(seconds=61),
    )
    state = manager._state("chain")
    assert state["phase"] == "running"
    assert state["episode_day"] == "2026-08-23"
    assert state["recovery_pending"] == []


async def test_power_proof_tracks_forecast_recovery_below_fifty_percent(
    monkeypatch,
) -> None:
    """A future below-target slot creates recovery debt before SOC falls."""
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    deep_plan = _aux_plan(now, soc_start_percent=90.0, soc_end_percent=40.0)
    live = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))

    await manager._apply_one("chain", deep_plan, live, now)
    _publish_soc(coordinator, "sensor.soc", "90", now + timedelta(seconds=1))
    await manager._apply_one("chain", deep_plan, live, now + timedelta(seconds=1))
    coordinator.hass.states.get("sensor.output_power").last_reported = now + timedelta(
        seconds=1
    )
    await manager._apply_one("chain", deep_plan, live, now + timedelta(seconds=1))
    power = coordinator.hass.states.get("sensor.output_power")
    power.last_updated = now + timedelta(seconds=61)
    power.state = "310"
    await manager._apply_one("chain", deep_plan, live, now + timedelta(seconds=61))

    assert manager._state("chain")["phase"] == "running"
    assert manager._state("chain")["recovery_pending"] == ["b1"]
    assert (
        manager._state("chain")["recovery_deadline"]
        == (now + timedelta(hours=6)).isoformat()
    )

    monkeypatch.setattr(cascade_manager_module.ir, "async_delete_issue", Mock())
    # A fulfilled recovery marker must not erase the accepted running state
    # and start another Root wake while the actual SOC is still above target.
    coordinator.calls.clear()
    await manager._apply_one("chain", deep_plan, live, now + timedelta(seconds=72))
    assert manager._state("chain")["phase"] == "running"
    assert coordinator.calls == []
    assert coordinator.hass.states.get("switch.output").state == "on"


async def test_sleeping_member_wakes_before_terminal_is_energised() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    coordinator.hass.states.values["sensor.soc"].state = "unavailable"
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    states = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _aux_plan(now), states, now)
    state = manager._state("chain")
    assert state["phase"] == "waking_members"
    assert coordinator.calls == [("switch.input", True)]

    _publish_soc(coordinator, "sensor.soc", "90", now + timedelta(seconds=30))
    await manager._apply_one(
        "chain", _aux_plan(now), states, now + timedelta(seconds=30)
    )
    assert state["phase"] == "proving"
    assert coordinator.calls[-2:] == [
        ("switch.leaf", True),
        ("switch.input", False),
    ]


async def test_fresh_numeric_power_telemetry_proves_member_awake() -> None:
    """A slow unchanged SOC must not hide otherwise live Fossibot telemetry."""
    now = datetime(2026, 9, 1, 7, 48)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    states = (SurplusLoadState("b1", soc_percent=85), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _aux_plan(now), states, now)
    assert coordinator.calls == [("switch.input", True)]

    # Live incident: total-input resumed publishing after Root-ON while SOC's
    # own last_reported remained on its slower cadence.
    _publish_soc(
        coordinator,
        "sensor.input_power",
        "0",
        now + timedelta(seconds=8),
    )
    await manager._apply_one(
        "chain", _aux_plan(now), states, now + timedelta(seconds=10)
    )

    assert ("switch.output", True) in coordinator.calls
    assert manager._state("chain")["phase"] == "proving"


async def test_live_root_wake_retries_output_until_station_is_command_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reproduce the 2026-09-03 Bad wake without waiting real minutes.

    The Fossibot published input power roughly 15 seconds after Root-ON, but
    accepted its AC-output command only after the first 30-second actor
    confirmation window.  Root must remain powered and the output command must
    be retried inside the member's wake window instead of hard-faulting the
    otherwise safe wake prefix.
    """
    now = datetime(2026, 9, 3, 8, 0, 5)
    coordinator = _LiveIncidentCoordinator(now)
    coordinator.entry.subentries["chain"].data[CONF_CASCADE_ACTOR_TIMEOUT_S] = 0.01
    coordinator.entry.subentries["b1"].data[CONF_LOAD_WAKE_TIMEOUT_S] = 60
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (
        SurplusLoadState("b1", soc_percent=20.4),
        SurplusLoadState("b2", soc_percent=21.1),
        SurplusLoadState("leaf"),
    )
    output_attempts = 0
    scheduled: dict[str, object] = {}
    refreshes = 0

    async def request_refresh() -> None:
        nonlocal refreshes
        refreshes += 1

    def create_task(coro, _name=None):
        return asyncio.create_task(coro)

    def call_later(_hass, delay_s, action):
        scheduled.update(delay_s=delay_s, action=action, cancelled=False)

        def cancel() -> None:
            scheduled["cancelled"] = True

        return cancel

    async def delayed_output(
        entity_id: str, turn_on: bool, *, actor_owner: str | None = None
    ) -> bool:
        nonlocal output_attempts
        coordinator.calls.append((entity_id, turn_on))
        if entity_id == "switch.b1_output" and turn_on:
            output_attempts += 1
            if output_attempts == 1:
                # The service call completed, but the still-booting Fossibot
                # neither applied nor confirmed this first command.
                return True
        coordinator.hass.states.values[entity_id].state = "on" if turn_on else "off"
        return True

    coordinator._switch_entity = delayed_output
    coordinator.async_request_refresh = request_refresh
    coordinator.hass.async_create_task = create_task
    monkeypatch.setattr(cascade_manager_module, "async_call_later", call_later)
    # Model the end of the real 30-second actor-confirmation attempt.  The
    # final retry timer must target the absolute member wake deadline, not add
    # another full timeout from this late point.
    monkeypatch.setattr(
        cascade_manager_module.dt_util,
        "now",
        lambda: now + timedelta(seconds=45),
    )
    monkeypatch.setattr(
        cascade_manager_module.ir, "async_create_issue", lambda *a, **k: None
    )

    await manager._apply_one("chain", _root_plan(now), live, now)
    _publish_soc(
        coordinator,
        "sensor.b1_input_power",
        "0",
        now + timedelta(seconds=15),
    )
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=15)
    )

    assert output_attempts == 1
    assert state["phase"] == "waking_members"
    assert state["fault"] is None
    assert state["enabled"] is True
    assert coordinator.hass.states.get("switch.bad_waschmaschine").state == "on"
    assert coordinator.hass.states.get("switch.b1_output").state == "off"
    assert state["wake_actor_entity"] == "switch.b1_output"
    assert state["wake_actor_attempts"] == 1
    assert scheduled["delay_s"] == pytest.approx(15.0)

    # The live SOC publication arrived around 50 seconds after Root-ON.  Model
    # the worst case where its normal refresh was swallowed by the active
    # refresh/debounce: only our absolute-deadline callback requests the next
    # update, and that update must perform the bounded second attempt.
    _publish_soc(coordinator, "sensor.b1_soc", "20.5", now + timedelta(seconds=50))
    scheduled["action"](now + timedelta(seconds=60))
    await asyncio.sleep(0)
    assert refreshes == 1
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=60)
    )

    assert output_attempts == 2
    assert state["phase"] == "waking_members"
    assert state["wake_member_index"] == 1
    assert state["fault"] is None
    assert coordinator.hass.states.get("switch.bad_waschmaschine").state == "on"
    assert coordinator.hass.states.get("switch.b1_output").state == "on"
    assert "wake_actor_entity" not in state

    _publish_soc(coordinator, "sensor.b2_soc", "21.1", now + timedelta(seconds=65))
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=65)
    )

    assert state["phase"] == "root"
    assert state["fault"] is None
    assert coordinator.hass.states.get("switch.b2_output").state == "on"


async def test_root_wake_actor_retry_faults_only_after_member_wake_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An actually unreachable output remains bounded and fails closed."""
    now = datetime(2026, 9, 3, 8)
    coordinator = _Coordinator(now)
    coordinator.entry.subentries["b1"].data[CONF_LOAD_WAKE_TIMEOUT_S] = 60
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))
    monkeypatch.setattr(
        cascade_manager_module.ir, "async_create_issue", lambda *a, **k: None
    )

    real_actor = manager._actor

    async def unconfirmed_output(
        cascade_id: str, entity_id: str | None, turn_on: bool
    ) -> bool:
        if entity_id == "switch.output" and turn_on:
            state["last_actor_error"] = {
                "entity_id": entity_id,
                "target_state": "on",
                "observed_state": "off",
                "kind": "confirmation_timeout",
            }
            return False
        return await real_actor(cascade_id, entity_id, turn_on)

    monkeypatch.setattr(manager, "_actor", unconfirmed_output)
    await manager._apply_one("chain", _root_plan(now), live, now)
    _publish_soc(coordinator, "sensor.input_power", "0", now + timedelta(seconds=1))
    await manager._apply_one("chain", _root_plan(now), live, now + timedelta(seconds=1))

    assert state["fault"] is None
    assert state["phase"] == "waking_members"
    assert coordinator.hass.states.get("switch.input").state == "on"

    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=62)
    )

    assert state["fault"] == "root_transition_failed"
    assert state["fault_detail"]["kind"] == "wake_actor_timeout"
    assert state["fault_detail"]["attempts"] == 2
    assert state["fault_safe_off_complete"] is True
    assert state["enabled"] is False


async def test_aux_wake_retry_survives_refreshes_before_episode_day_exists() -> None:
    """A timed-out wake waits 15 minutes instead of cycling Root each refresh."""
    now = datetime(2026, 9, 1, 7, 48)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=85), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _aux_plan(now), live, now)
    await manager._apply_one("chain", _aux_plan(now), live, now + timedelta(seconds=61))
    assert state["phase"] == "idle"
    assert state["retry_used"] is True
    retry_at = state["retry_at"]
    coordinator.calls.clear()

    await manager._apply_one("chain", _aux_plan(now), live, now + timedelta(seconds=70))

    assert state["retry_used"] is True
    assert state["retry_at"] == retry_at
    assert coordinator.calls == []


def test_aux_member_wake_is_reported_as_a_continuing_episode() -> None:
    """Latest-first replans must keep an accepted Aux wake in slot zero."""
    now = datetime(2026, 9, 1, 19, 2)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "phase": "waking_members",
            "source": "b1",
            "wake_mode": "aux",
        }
    )

    runtime = manager.runtime_state("chain")

    assert runtime.phase == "proving"
    assert runtime.active_source_id == "b1"


async def test_aux_member_wake_is_atomic_across_a_withdrawn_rolling_plan() -> None:
    """A rolling replan cannot power-cycle Root during an accepted wake."""
    now = datetime(2026, 9, 1, 19, 2)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=89), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _aux_plan(now), live, now)
    wake_deadline = state["wake_deadline"]
    coordinator.calls.clear()
    withdrawn = SimpleNamespace(
        flows=(CascadeSlotFlow(),),
        recovery_deadline=None,
    )

    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=10))

    assert coordinator.calls == []
    assert state["phase"] == "waking_members"
    assert state["source"] == "b1"
    assert state["wake_deadline"] == wake_deadline
    assert state["retry_used"] is False

    # The same temporarily withdrawn plan must not prevent the already powered
    # member from completing the bounded wake once fresh telemetry arrives.
    _publish_soc(coordinator, "sensor.input_power", "0", now + timedelta(seconds=20))
    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=20))

    assert coordinator.calls == [
        ("switch.output", True),
        ("switch.leaf", True),
        ("switch.input", False),
    ]
    assert state["phase"] == "proving"


async def test_root_member_wake_survives_withdrawn_plan_until_evidence() -> None:
    """A transient replan cannot cut Root before the member wake boundary."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))
    withdrawn = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)

    await manager._apply_one("chain", _root_plan(now), live, now)
    wake_deadline = state["wake_deadline"]
    coordinator.calls.clear()

    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=20))

    assert coordinator.calls == []
    assert coordinator.hass.states.get("switch.input").state == "on"
    assert state["phase"] == "waking_members"
    assert state["wake_mode"] == "root"
    assert state["wake_deadline"] == wake_deadline
    assert state["fault"] is None


@pytest.mark.parametrize("replacement", ["withdrawn", "aux"])
async def test_withdrawn_root_wake_stops_at_fresh_member_evidence(
    replacement: str,
) -> None:
    """A withdrawn or Aux replan is honoured at the next safe wake boundary."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _root_plan(now), live, now)
    coordinator.calls.clear()
    _publish_soc(coordinator, "sensor.input_power", "0", now + timedelta(seconds=40))
    next_plan = (
        SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)
        if replacement == "withdrawn"
        else _aux_plan(now)
    )

    await manager._apply_one("chain", next_plan, live, now + timedelta(seconds=40))

    assert coordinator.calls == [("switch.input", False)]
    assert coordinator.hass.states.get("switch.output").state == "off"
    assert coordinator.hass.states.get("switch.gate").state == "off"
    assert coordinator.hass.states.get("switch.leaf").state == "off"
    assert state["phase"] == "idle"
    assert state["enabled"] is True
    assert state["fault"] is None
    assert "wake_mode" not in state


async def test_root_plan_can_return_before_member_evidence() -> None:
    """A one-cycle Root withdrawal does not prevent the original wake."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))
    withdrawn = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)

    await manager._apply_one("chain", _root_plan(now), live, now)
    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=20))
    _publish_soc(coordinator, "sensor.input_power", "0", now + timedelta(seconds=40))
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=40)
    )

    assert coordinator.calls == [
        ("switch.input", True),
        ("switch.output", True),
        ("switch.leaf", True),
        ("switch.gate", True),
    ]
    assert state["phase"] == "root"
    assert state["fault"] is None


async def test_withdrawn_root_wake_still_faults_at_absolute_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Plan churn cannot make an unreachable member's wake unbounded."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))
    withdrawn = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)
    monkeypatch.setattr(
        cascade_manager_module.ir, "async_create_issue", lambda *a, **k: None
    )

    await manager._apply_one("chain", _root_plan(now), live, now)
    deadline = state["wake_deadline"]
    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=61))

    assert state["fault"] == "root_transition_failed"
    assert state["fault_detail"]["kind"] == "wake_timeout"
    assert state["fault_safe_off_complete"] is True
    assert state["enabled"] is False
    assert state.get("wake_deadline") is None
    assert deadline == (now + timedelta(seconds=60)).isoformat()


async def test_silent_member_arms_refresh_at_absolute_wake_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A silent station cannot leave Root on until the five-minute poll."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _Coordinator(now)
    scheduled: dict[str, object] = {}
    refreshes = 0

    async def request_refresh() -> None:
        nonlocal refreshes
        refreshes += 1

    def create_task(coro, _name=None):
        return asyncio.create_task(coro)

    def call_later(_hass, delay_s, action):
        scheduled.update(delay_s=delay_s, action=action, cancelled=False)

        def cancel() -> None:
            scheduled["cancelled"] = True

        return cancel

    coordinator.async_request_refresh = request_refresh
    coordinator.hass.async_create_task = create_task
    monkeypatch.setattr(cascade_manager_module, "async_call_later", call_later)
    monkeypatch.setattr(
        cascade_manager_module.ir, "async_create_issue", lambda *a, **k: None
    )
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))
    withdrawn = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)

    await manager._apply_one("chain", _root_plan(now), live, now)

    assert scheduled["delay_s"] == pytest.approx(60.0)
    assert scheduled["cancelled"] is False
    scheduled["action"](now + timedelta(seconds=60))
    await asyncio.sleep(0)
    assert refreshes == 1

    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=60))

    assert state["fault"] == "root_transition_failed"
    assert state["fault_detail"]["kind"] == "wake_timeout"
    assert state["fault_safe_off_complete"] is True
    assert coordinator.hass.states.get("switch.input").state == "off"


async def test_withdrawn_root_wake_holds_any_confirmed_upstream_prefix() -> None:
    """The same safe boundary applies while an arbitrary member wakes."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _LiveIncidentCoordinator(now)
    coordinator.raw_config = {}
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (
        SurplusLoadState("b1", soc_percent=20),
        SurplusLoadState("b2", soc_percent=20),
        SurplusLoadState("leaf"),
    )
    withdrawn = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)

    await manager._apply_one("chain", _root_plan(now), live, now)
    _publish_soc(
        coordinator,
        "sensor.b1_input_power",
        "0",
        now + timedelta(seconds=20),
    )
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=20)
    )
    assert state["wake_member_index"] == 1
    assert coordinator.hass.states.get("switch.bad_waschmaschine").state == "on"
    assert coordinator.hass.states.get("switch.b1_output").state == "on"
    coordinator.calls.clear()

    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=30))

    assert coordinator.calls == []
    assert coordinator.hass.states.get("switch.bad_waschmaschine").state == "on"
    assert coordinator.hass.states.get("switch.b1_output").state == "on"
    assert coordinator.hass.states.get("switch.b2_output").state == "off"
    assert state["wake_member_index"] == 1

    _publish_soc(
        coordinator,
        "sensor.b2_input_power",
        "0",
        now + timedelta(seconds=40),
    )
    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=40))

    assert coordinator.calls == [
        ("switch.b1_output", False),
        ("switch.bad_waschmaschine", False),
    ]
    assert coordinator.hass.states.get("switch.b2_output").state == "off"
    assert state["phase"] == "idle"
    assert state["fault"] is None


async def test_withdrawn_root_wake_preserves_recovery_phase() -> None:
    """Safe withdrawal must not erase an existing recovery obligation."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "recovery_pending": ["b1"]})
    live = (
        SurplusLoadState("b1", soc_percent=20, soc_source="live"),
        SurplusLoadState("leaf"),
    )
    withdrawn = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)

    await manager._apply_one("chain", _root_plan(now), live, now)
    _publish_soc(coordinator, "sensor.input_power", "0", now + timedelta(seconds=20))
    await manager._apply_one("chain", withdrawn, live, now + timedelta(seconds=20))

    assert state["phase"] == "recovering"
    assert state["recovery_pending"] == ["b1"]
    assert state["enabled"] is True
    assert state["fault"] is None


async def test_global_safety_interrupts_root_wake_before_member_evidence() -> None:
    """Atomic wake never outranks an explicit global safety decision."""
    now = datetime(2026, 9, 4, 7, 0, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _root_plan(now), live, now)
    coordinator.calls.clear()
    await manager._apply_one(
        "chain",
        _root_plan(now),
        live,
        now + timedelta(seconds=20),
        safety_reason="G4 floor guard",
    )

    assert coordinator.calls == [("switch.input", False)]
    assert state["phase"] == "idle"
    assert state["enabled"] is True
    assert state["fault"] is None
    assert "wake_mode" not in state


async def test_live_two_fossibot_wake_does_not_cycle_root_every_ten_seconds() -> None:
    """Reproduce the live 22:29 topology and five rolling refreshes 1:1.

    B1 is the sole Root actor, B2 has a transparent input, the terminal has no
    actor, both SOCs stay at their pre-wake publication, and every refresh uses
    a fresh plan with the manager's current runtime state.  The observed bug
    issued Root OFF then ON on each cycle while it remained in waking_members.
    """
    started = datetime(2026, 9, 1, 22, 29, 34)
    coordinator = _LiveIncidentCoordinator(started)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True

    config, inputs, result = _live_incident_plan(manager, started)
    cascade = result.cascade_plans[0]
    assert cascade.aggregate_soc_percent == pytest.approx(89.25)
    # Today's episode stays fixed; tomorrow may now use the remaining SOC.
    assert sum(
        flow.aux_terminal_wh
        for slot, flow in zip(inputs.slots, cascade.flows, strict=True)
        if slot.start.date() == started.date()
    ) == pytest.approx(646.513, abs=1.0)
    assert cascade.flows[0].segments[0].source_load_id == "b1"

    await manager.async_apply(config, result, inputs.load_states, started)
    assert coordinator.calls == [("switch.bad_waschmaschine", True)]
    assert state["phase"] == "waking_members"
    wake_deadline = state["wake_deadline"]

    coordinator.calls.clear()
    for elapsed_s in (10, 20, 30, 40, 50):
        cycle_now = started + timedelta(seconds=elapsed_s)
        rolling_inputs = replace(
            inputs,
            now=cycle_now,
            cascade_runtime_states=(manager.runtime_state("chain"),),
        )
        rolling_result = plan(config, rolling_inputs)
        await manager.async_apply(
            config, rolling_result, rolling_inputs.load_states, cycle_now
        )

    assert coordinator.calls == []
    assert coordinator.hass.states.get("switch.bad_waschmaschine").state == "on"
    assert coordinator.hass.states.get("switch.b1_output").state == "off"
    assert state["phase"] == "waking_members"
    assert state["wake_deadline"] == wake_deadline


async def test_prior_day_manual_reenable_root_wake_does_not_cycle() -> None:
    """A stale prior-day Aux marker cannot restart Root every refresh.

    This recreates the 2026-09-02 Bad cascade: both Fossibots are at their
    20 % floor, the operator enables the all-OFF cascade after midnight, and
    the fresh plan wakes B1 through the shared Root actor.  The prior day's
    completed Aux marker must be retired before that wake becomes transient.
    """
    started = datetime(2026, 9, 2, 6, 15, 21)
    coordinator = _LiveIncidentCoordinator(started)
    for entity_id in ("sensor.b1_soc", "sensor.b2_soc"):
        coordinator.hass.states.values[entity_id].state = "20"
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "idle",
            "episode_day": "2026-09-01",
        }
    )
    live = (
        SurplusLoadState("b1", soc_percent=20, soc_source="live"),
        SurplusLoadState("b2", soc_percent=20, soc_source="live"),
        SurplusLoadState("leaf"),
    )

    await manager._apply_one("chain", _root_plan(started), live, started)
    wake_deadline = state["wake_deadline"]
    await manager._apply_one(
        "chain", _root_plan(started), live, started + timedelta(seconds=10)
    )

    assert coordinator.calls == [("switch.bad_waschmaschine", True)]
    assert state["phase"] == "waking_members"
    assert state["wake_deadline"] == wake_deadline
    assert state["episode_day"] is None


async def test_live_two_fossibot_full_switch_pass_has_one_root_owner(hass) -> None:
    """Run the exact plan through generic switching and CascadeManager.

    This includes the production order in `_async_update_data`: first the
    detached generic load pass is queued, then the cascade pass applies its
    actor transition.  B1 carries stale historical plug ownership as it did on
    the live system, so any ownership leak would reproduce Root OFF -> ON.
    """
    started = datetime(2026, 9, 1, 22, 29, 34)
    entry = MockConfigEntry(domain=DOMAIN, data={}, title="Battery Manager", version=2)
    entry.add_to_hass(hass)

    subentries = (
        ConfigSubentry(
            data={
                CONF_LOAD_SOC_ENTITY: "sensor.b1_soc",
                CONF_LOAD_CONTROL_SWITCH: "switch.bad_waschmaschine",
                CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge_b1",
                CONF_LOAD_INPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                CONF_LOAD_OUTPUT_SWITCH: "switch.b1_output",
                CONF_LOAD_OUTPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.b1_output_power",
                CONF_LOAD_POWER_ENTITY: "sensor.b1_input_power",
                "power_w": 250,
                "energy_limited": True,
                "capacity_wh": 2000,
                "target_soc_percent": 90,
                "min_runtime_min": 5,
                "min_off_min": 5,
                "input_off_policy": "auto",
                "wake_timeout_s": 60,
            },
            subentry_id="b1",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Fossibot F2400-B",
            unique_id=None,
        ),
        ConfigSubentry(
            data={
                CONF_LOAD_SOC_ENTITY: "sensor.b2_soc",
                CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge_b2",
                CONF_LOAD_OUTPUT_SWITCH: "switch.b2_output",
                CONF_LOAD_OUTPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.b2_output_power",
                CONF_LOAD_POWER_ENTITY: "sensor.b2_input_power",
                "power_w": 499,
                "energy_limited": True,
                "capacity_wh": 2000,
                "target_soc_percent": 90,
                "min_runtime_min": 5,
                "min_off_min": 5,
                "wake_timeout_s": 60,
            },
            subentry_id="b2",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Fossibot F2400-B2",
            unique_id=None,
        ),
        ConfigSubentry(
            data={
                "power_w": 426.1,
                "energy_limited": False,
                "min_runtime_min": 15,
                "min_off_min": 15,
            },
            subentry_id="leaf",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Entfeuchter Keller",
            unique_id=None,
        ),
        ConfigSubentry(
            data={
                CONF_CASCADE_MEMBER_IDS: ["b1", "b2"],
                CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
            },
            subentry_id="chain",
            subentry_type=SUBENTRY_TYPE_CASCADE,
            title="Bad",
            unique_id=None,
        ),
    )
    for subentry in subentries:
        assert hass.config_entries.async_add_subentry(entry, subentry)

    calls: list[tuple[str, str]] = []

    async def turn_on(call) -> None:
        entity_id = call.data["entity_id"]
        calls.append(("turn_on", entity_id))
        hass.states.async_set(entity_id, "on")

    async def turn_off(call) -> None:
        entity_id = call.data["entity_id"]
        calls.append(("turn_off", entity_id))
        hass.states.async_set(entity_id, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    for entity_id in (
        "switch.bad_waschmaschine",
        "input_boolean.charge_b1",
        "switch.b1_output",
        "input_boolean.charge_b2",
        "switch.b2_output",
    ):
        hass.states.async_set(entity_id, "off")
    for entity_id, value in (
        ("sensor.b1_soc", "89.4"),
        ("sensor.b1_input_power", "0"),
        ("sensor.b1_output_power", "0"),
        ("sensor.b2_soc", "89.1"),
        ("sensor.b2_input_power", "0"),
        ("sensor.b2_output_power", "0"),
    ):
        hass.states.async_set(entity_id, value)

    coordinator = BatteryManagerCoordinator(hass, entry)
    # This test drives refreshes explicitly; do not let actor feedback schedule
    # an additional real `_async_update_data` with intentionally absent inputs.
    coordinator._listeners_setup = False
    if coordinator._unsub_state_listener is not None:
        coordinator._unsub_state_listener()
        coordinator._unsub_state_listener = None
    coordinator._cascade_state["chain"] = {"enabled": True, "phase": "idle"}
    coordinator._load_plug_owned["b1"] = True

    config, inputs, result = _live_incident_plan(coordinator.cascade_manager, started)
    durations = tuple(slot.duration for slot in inputs.slots)
    await coordinator._apply_load_switching(result, started, durations)
    await hass.async_block_till_done(wait_background_tasks=False)
    await coordinator.cascade_manager.async_apply(
        config, result, inputs.load_states, started
    )

    assert calls == [("turn_on", "switch.bad_waschmaschine")]
    calls.clear()
    for elapsed_s in (10, 20, 30, 40, 50):
        cycle_now = started + timedelta(seconds=elapsed_s)
        rolling_inputs = replace(
            inputs,
            now=cycle_now,
            cascade_runtime_states=(
                coordinator.cascade_manager.runtime_state("chain"),
            ),
        )
        rolling_result = plan(config, rolling_inputs)
        await coordinator._apply_load_switching(
            rolling_result,
            cycle_now,
            tuple(slot.duration for slot in rolling_inputs.slots),
        )
        await hass.async_block_till_done(wait_background_tasks=False)
        await coordinator.cascade_manager.async_apply(
            config, rolling_result, rolling_inputs.load_states, cycle_now
        )

    assert calls == []
    assert hass.states.get("switch.bad_waschmaschine").state == "on"
    coordinator.cleanup()


def _two_storage_entry(hass):
    """Build the two-storage installation with the initially idle washing machine."""
    from custom_components.battery_manager.const import (
        CONF_LOAD_CAPACITY_WH,
        CONF_LOAD_ENERGY_LIMITED,
        CONF_LOAD_ETA_CHARGE,
        CONF_LOAD_ETA_DISCHARGE,
        CONF_LOAD_INPUT_OFF_POLICY,
        CONF_LOAD_MIN_OFF_MIN,
        CONF_LOAD_MIN_RUNTIME_MIN,
        CONF_LOAD_OUTPUT_OVERHEAD_W,
        CONF_LOAD_POWER_W,
        CONF_LOAD_TARGET_SOC,
        CONF_PV_FORECAST_DAY_AFTER,
        CONF_PV_FORECAST_TODAY,
        CONF_PV_FORECAST_TOMORROW,
        CONF_SOC_ENTITY,
        INPUT_OFF_POLICY_AUTO,
    )

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_SOC_ENTITY: "sensor.house_soc",
            CONF_PV_FORECAST_TODAY: "sensor.pv_today",
            CONF_PV_FORECAST_TOMORROW: "sensor.pv_tomorrow",
            CONF_PV_FORECAST_DAY_AFTER: "sensor.pv_day_after",
        },
        title="Battery Manager",
        version=2,
    )
    entry.add_to_hass(hass)
    subentries = (
        ConfigSubentry(
            data={
                CONF_LOAD_SOC_ENTITY: "sensor.b1_soc",
                CONF_LOAD_CONTROL_SWITCH: "switch.bad_waschmaschine",
                CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge_b1",
                CONF_LOAD_INPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                CONF_LOAD_OUTPUT_SWITCH: "switch.b1_output",
                CONF_LOAD_OUTPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.b1_output_power",
                CONF_LOAD_POWER_ENTITY: "sensor.b1_input_power",
                CONF_LOAD_POWER_W: 250.0,
                CONF_LOAD_ENERGY_LIMITED: True,
                CONF_LOAD_CAPACITY_WH: 2000.0,
                CONF_LOAD_TARGET_SOC: 90.0,
                CONF_LOAD_MIN_RUNTIME_MIN: 5,
                CONF_LOAD_MIN_OFF_MIN: 5,
                CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_AUTO,
                CONF_LOAD_OUTPUT_OVERHEAD_W: 20.0,
                CONF_LOAD_ETA_CHARGE: 0.9,
                CONF_LOAD_ETA_DISCHARGE: 0.9,
                "wake_timeout_s": 60,
            },
            subentry_id="b1",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Fossibot F2400-B",
            unique_id=None,
        ),
        ConfigSubentry(
            data={
                CONF_LOAD_SOC_ENTITY: "sensor.b2_soc",
                CONF_LOAD_CHARGE_ENABLE: "input_boolean.charge_b2",
                CONF_LOAD_OUTPUT_SWITCH: "switch.b2_output",
                CONF_LOAD_OUTPUT_ACTOR_MODE: ACTOR_MODE_SHARED,
                CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.b2_output_power",
                CONF_LOAD_POWER_ENTITY: "sensor.b2_input_power",
                CONF_LOAD_POWER_W: 499.0,
                CONF_LOAD_ENERGY_LIMITED: True,
                CONF_LOAD_CAPACITY_WH: 2000.0,
                CONF_LOAD_TARGET_SOC: 90.0,
                CONF_LOAD_MIN_RUNTIME_MIN: 5,
                CONF_LOAD_MIN_OFF_MIN: 5,
                CONF_LOAD_OUTPUT_OVERHEAD_W: 20.0,
                "wake_timeout_s": 60,
            },
            subentry_id="b2",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Fossibot F2400-B2",
            unique_id=None,
        ),
        ConfigSubentry(
            data={
                CONF_LOAD_POWER_ENTITY: "sensor.b2_output_power",
                CONF_LOAD_POWER_W: 426.1,
                CONF_LOAD_ENERGY_LIMITED: False,
                CONF_LOAD_MIN_RUNTIME_MIN: 15,
                CONF_LOAD_MIN_OFF_MIN: 15,
            },
            subentry_id="leaf",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Entfeuchter Keller",
            unique_id=None,
        ),
        ConfigSubentry(
            data={
                CONF_CASCADE_MEMBER_IDS: ["b1", "b2"],
                CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
                CONF_CASCADE_ACTOR_TIMEOUT_S: 30,
            },
            subentry_id="chain",
            subentry_type=SUBENTRY_TYPE_CASCADE,
            title="Bad",
            unique_id=None,
        ),
    )
    for subentry in subentries:
        assert hass.config_entries.async_add_subentry(entry, subentry)

    for entity_id in (
        "switch.bad_waschmaschine",
        "input_boolean.charge_b1",
        "switch.b1_output",
        "input_boolean.charge_b2",
        "switch.b2_output",
    ):
        hass.states.async_set(entity_id, "off")
    for entity_id, value in (
        ("sensor.house_soc", "75"),
        ("sensor.pv_today", "0"),
        ("sensor.pv_tomorrow", "0"),
        ("sensor.pv_day_after", "0"),
        ("sensor.b1_soc", "89.4"),
        ("sensor.b1_input_power", "0"),
        ("sensor.b1_output_power", "0"),
        ("sensor.b2_soc", "89.1"),
        ("sensor.b2_input_power", "0"),
        ("sensor.b2_output_power", "0"),
    ):
        hass.states.async_set(entity_id, value)

    return entry


@pytest.mark.parametrize("disabled_load", ["b2", "leaf"])
def test_registry_disabled_load_blocks_cascade_but_not_independent_load(
    hass, freezer, request, monkeypatch, disabled_load
):
    now = datetime(2026, 9, 2, 12, tzinfo=UTC)
    freezer.move_to(now)
    entry = _two_storage_entry(hass)
    assert hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            subentry_id="independent",
            subentry_type=SUBENTRY_TYPE_LOAD,
            title="Independent load",
            data={CONF_LOAD_POWER_W: 400.0},
            unique_id=None,
        ),
    )
    coordinator = BatteryManagerCoordinator(hass, entry)
    request.addfinalizer(coordinator.cleanup)
    monkeypatch.setattr(coordinator, "_save_persistent_state", lambda: None)
    monkeypatch.setattr(coordinator, "_schedule_replan", lambda: None)
    coordinator._cascade_state["chain"] = {"enabled": True}
    ensure_devices(hass, entry, None)
    coordinator.start_load_device_monitor()
    assert all(state.available for state in coordinator._get_load_states(now))

    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, f"{entry.entry_id}_{disabled_load}"), entry.entry_id
    )
    registry.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    states = coordinator._get_load_states(now)
    assert {state.load_id for state in states if state.available} == {"independent"}

    slots = tuple(
        HourSlot(i, now + timedelta(hours=i), 1.0, now.hour + i, 3000.0, 0.0, 0.0)
        for i in range(2)
    )
    result = plan(
        coordinator.build_system_config(), PlanInputs(now, 95.0, slots, states)
    )
    (cascade,) = result.cascade_plans
    assert cascade.planned_root_energy_wh == cascade.planned_aux_energy_wh == 0.0
    assert {
        load.load_id for load in result.load_plans if load.planned_energy_wh > 0
    } == {"independent"}


async def test_registry_reenabled_terminal_blocks_test_and_grid_until_fresh_plan(
    hass, freezer, request, monkeypatch
):
    now = datetime(2026, 9, 2, 12, tzinfo=UTC)
    freezer.move_to(now)
    entry = _two_storage_entry(hass)
    coordinator = BatteryManagerCoordinator(hass, entry)
    request.addfinalizer(coordinator.cleanup)
    monkeypatch.setattr(coordinator, "_save_persistent_state", lambda: None)
    monkeypatch.setattr(coordinator, "_schedule_replan", lambda: None)
    manager = coordinator.cascade_manager
    state = manager._state("chain")
    state["enabled"] = True
    ensure_devices(hass, entry, None)
    coordinator.start_load_device_monitor()

    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, f"{entry.entry_id}_leaf"), entry.entry_id
    )
    registry.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    registry.async_update_device(device.id, disabled_by=None)

    assert manager.planning_blocked_load_ids() == set()
    assert not manager.terminal_test_available("chain")
    assert not manager.grid_ready("chain")
    assert not coordinator._switch_entity_owned(
        "switch.bad_waschmaschine", True, "chain"
    )
    with pytest.raises(HomeAssistantError, match="Terminal test needs"):
        await manager.async_test_terminal("chain")
    assert state["fault"] is None
    assert state["claims"] == {}

    await coordinator.async_refresh()
    assert coordinator.data["valid"]
    assert manager.terminal_test_available("chain")
    assert manager.grid_ready("chain")
    assert coordinator._switch_entity_owned("switch.bad_waschmaschine", True, "chain")


def _observe_root_commands(hass, entry, request, started):
    """Observe the real owner and service layers independently, including stale claims."""
    service_calls: list[tuple[str, str]] = []

    async def turn_on(call) -> None:
        entity_id = call.data["entity_id"]
        service_calls.append(("turn_on", entity_id))
        hass.states.async_set(entity_id, "on")

    async def turn_off(call) -> None:
        entity_id = call.data["entity_id"]
        service_calls.append(("turn_off", entity_id))
        hass.states.async_set(entity_id, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    coordinator = BatteryManagerCoordinator(hass, entry)
    request.addfinalizer(coordinator.cleanup)
    # 570 s wake/actor/proof + four OFF graces + nine actor recovery windows.
    assert coordinator.build_system_config().cascades[0].startup_transition_s == 960.0
    # Persistence timing is covered separately. Avoid registering a delayed
    # Store final-write hook so this timing simulation remains entirely
    # in-memory and deterministic.
    coordinator._save_persistent_state = lambda: None
    actor_calls: list[tuple[str, bool, str | None]] = []
    real_switch_entity = coordinator._switch_entity

    async def observed_switch_entity(
        entity_id: str,
        turn_on: bool,
        *,
        actor_owner: str | None = None,
        context: Context | None = None,
    ) -> bool:
        actor_calls.append((entity_id, turn_on, actor_owner))
        return await real_switch_entity(
            entity_id, turn_on, actor_owner=actor_owner, context=context
        )

    coordinator._switch_entity = observed_switch_entity
    state = coordinator.cascade_manager._state("chain")
    state["enabled"] = True
    # Recreate the stale generic ownership/deadline left by a former normal
    # B1 charge.  Both survived the live setup history and used to make a
    # detached OFF plausible while the cascade was waking the same Root.
    coordinator._load_plug_owned["b1"] = True
    coordinator._load_run_deadline["b1"] = started - timedelta(seconds=1)

    return coordinator, service_calls, actor_calls, state


@pytest.mark.parametrize("window_short", [False, True])
async def test_live_two_fossibot_real_refreshes_keep_root_stable(
    hass, monkeypatch, request, freezer, window_short
) -> None:
    """Drive the incident topology through complete coordinator refreshes.

    Unlike the smaller regression above, this leaves the production state
    listeners active and calls ``_async_update_data`` through ``async_refresh``.
    The actor feedback therefore arms the same debounced follow-up refreshes as
    the live entities did.  Time itself is virtual: the five observed rolling
    updates are advanced in ten-second steps without sleeping for real.
    """
    # Plan-boundary timers use the same virtual clock as this replay. Their
    # callback behavior is covered separately in test_planning_time.py.
    monkeypatch.setattr(
        "custom_components.battery_manager.coordinator.async_track_point_in_time",
        Mock(return_value=Mock()),
    )
    # Move the observed 22:29 state to the nearest deterministic feasibility
    # edge: the initial horizon contains the conservative 16-minute startup
    # budget plus the real 15-minute terminal dwell. Once that transition is
    # accepted, rolling replans report it as ``proving`` and must not reserve
    # the startup a second time or withdraw Aux while the actors wake.
    started = datetime(2026, 9, 1, 23, 29, 0, tzinfo=UTC)
    if window_short:
        started += timedelta(seconds=1)
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(started)
    entry = _two_storage_entry(hass)
    coordinator, service_calls, actor_calls, state = _observe_root_commands(
        hass, entry, request, started
    )
    clock = {"now": started}
    monkeypatch.setattr(dt_util, "now", lambda: clock["now"])
    await coordinator.async_refresh()
    if coordinator._load_switch_task is not None:
        await coordinator._load_switch_task

    cascade_plan = coordinator.data["cascade_plans"]["chain"]
    assert cascade_plan["aggregate_soc_percent"] == pytest.approx(89.25)
    aux_kwh = (
        sum(
            row["terminal_energy_wh"]
            for row in cascade_plan["schedule"]
            if row["start"].startswith(started.date().isoformat())
            and "aux" in row["sources"]
        )
        / 1000
    )
    if window_short:
        # One second less than transition + dwell must not start a phase that
        # cannot deliver its promised 15-minute terminal run after slow OFF.
        assert aux_kwh == 0
        assert service_calls == []
        assert state["phase"] == "idle"
        return
    assert aux_kwh == pytest.approx(0.107, abs=0.001)
    assert state["phase"] == "waking_members"
    assert service_calls == [("turn_on", "switch.bad_waschmaschine")]
    assert actor_calls[-1][:2] == ("switch.bad_waschmaschine", True)
    assert coordinator._debounce_task is not None
    coordinator._debounce_task.cancel()

    service_calls.clear()
    wake_deadline = state["wake_deadline"]
    for elapsed_s in (10, 20, 30, 40, 50):
        clock["now"] = started + timedelta(seconds=elapsed_s)
        freezer.move_to(clock["now"])
        await coordinator.async_refresh()
        if coordinator._load_switch_task is not None:
            await coordinator._load_switch_task

    assert service_calls == []
    assert hass.states.get("switch.bad_waschmaschine").state == "on"
    assert state["phase"] == "waking_members"
    assert state["wake_deadline"] == wake_deadline

    # The operator then woke both Fossibots manually and the development PC
    # disappeared.  Model that as fresh device telemetry while HA keeps
    # running without any client: each publication advances one ordered wake
    # boundary. Root is switched OFF exactly once for the intended Aux
    # handover, by the cascade owner, and never cycles back ON.
    clock["now"] = started + timedelta(seconds=51)
    freezer.move_to(clock["now"])
    hass.states.async_set("sensor.b1_input_power", "0")
    await coordinator.async_refresh()
    clock["now"] = started + timedelta(seconds=52)
    freezer.move_to(clock["now"])
    hass.states.async_set("sensor.b2_input_power", "0")
    await coordinator.async_refresh()

    assert service_calls == [
        ("turn_on", "switch.b1_output"),
        ("turn_on", "switch.b2_output"),
        ("turn_off", "switch.bad_waschmaschine"),
    ]
    assert actor_calls[-1][:2] == ("switch.bad_waschmaschine", False)
    assert state["phase"] == "proving"

    service_calls.clear()
    for elapsed_s in (62, 72):
        clock["now"] = started + timedelta(seconds=elapsed_s)
        freezer.move_to(clock["now"])
        await coordinator.async_refresh()
    assert service_calls == []
    assert hass.states.get("switch.bad_waschmaschine").state == "off"
    assert state["phase"] == "proving"

    # Bad 2026-09-08: the old regression stopped during proof and missed the
    # first running replan. Real OFF dwell must not withdraw the Aux path.
    for elapsed_s in (73, 134, 145, 180):
        clock["now"] = started + timedelta(seconds=elapsed_s)
        freezer.move_to(clock["now"])
        hass.states.async_set("sensor.b1_soc", "89.4")
        hass.states.async_set("sensor.b2_soc", "89.1")
        hass.states.async_set("sensor.b1_input_power", "0")
        hass.states.async_set("sensor.b2_input_power", "0")
        hass.states.async_set("sensor.b1_output_power", "450")
        hass.states.async_set("sensor.b2_output_power", "426.1")
        await coordinator.async_refresh()
    assert state["phase"] == "running"
    assert service_calls == []
    assert hass.states.get("switch.b1_output").state == "on"
    assert hass.states.get("switch.b2_output").state == "on"
    assert (
        coordinator.cascade_manager.load_not_before("leaf", clock["now"]) > clock["now"]
    )

    # Reaching B1's real target hands over to B2. B1's newly started OFF pause
    # must not interrupt B2, while the terminal output stays continuously ON.
    for elapsed_s in (190, 200, 261, 275):
        clock["now"] = started + timedelta(seconds=elapsed_s)
        freezer.move_to(clock["now"])
        hass.states.async_set("sensor.b1_soc", "50")
        hass.states.async_set("sensor.b2_soc", "89.1")
        hass.states.async_set("sensor.b2_input_power", "0")
        hass.states.async_set("sensor.b2_output_power", "426.1")
        await coordinator.async_refresh()
    assert state["source"] == "b2"
    assert state["phase"] == "running"
    assert hass.states.get("switch.b2_output").state == "on"
    assert service_calls == [("turn_off", "switch.b1_output")]

    clock["now"] = started + timedelta(seconds=285)
    freezer.move_to(clock["now"])
    hass.states.async_set("sensor.b2_soc", "50")
    await coordinator.async_refresh()
    assert hass.states.get("switch.b2_output").state == "off"
    assert state["phase"] == "complete"
    coordinator.cleanup()
    await coordinator.async_shutdown()


async def test_live_root_rejects_generic_off_at_entity_boundary(
    hass, monkeypatch
) -> None:
    """Reproduce the live Root OFF even if the load-ID guard is missed.

    The 2026-09-01 trace proves that a generic OFF reached the shared B1 Root
    while the cascade remained in ``waking_members``.  Recreate that exact
    last-boundary condition: the earlier load-ID ownership filter misses the
    action, but the physical entity is still a configured cascade actor.  The
    service boundary itself must remain fail-closed.
    """
    now = datetime(2026, 9, 1, 22, 29, 44)
    coordinator = _LiveIncidentCoordinator(now)
    coordinator.raw_config = {}
    manager = CascadeManager(coordinator)
    coordinator.cascade_manager = manager
    coordinator._switch_lock = asyncio.Lock()
    coordinator._cascade_actor_block_warned = set()
    coordinator._floor_guard_active = False
    coordinator._stale_shed_active = False
    coordinator._load_plug_owned = {"b1": True}
    coordinator._load_plug_owned_entities = {"b1": "switch.bad_waschmaschine"}
    coordinator._load_input_on_since = {}
    coordinator._load_action_generation = {}
    coordinator._load_control_generation = {}
    coordinator._load_charging_active = {"b1": True}
    coordinator._last_load_switch = {}
    coordinator._load_last_off = {}
    coordinator._load_latch_hold = set()
    coordinator._load_run_deadline = {}
    coordinator._load_power_calibration_release = set()
    coordinator._load_off_timer = {}
    coordinator._last_load_grid_action = None
    coordinator.data = None
    coordinator.async_update_listeners = lambda: None
    coordinator._cancel_off_timer = lambda _load_id: None

    async def switch_entity(entity_id: str, turn_on: bool, **kwargs) -> bool:
        return await BatteryManagerCoordinator._switch_entity(
            coordinator, entity_id, turn_on, **kwargs
        )

    coordinator._switch_entity = switch_entity
    coordinator._load_actor_requests = {}

    async def switch_load_entity(entity_id: str, turn_on: bool, **kwargs) -> bool:
        return await BatteryManagerCoordinator._switch_load_entity(
            coordinator, entity_id, turn_on, **kwargs
        )

    coordinator._switch_load_entity = switch_load_entity
    coordinator.hass.services = hass.services
    hass.states.async_set("switch.bad_waschmaschine", "on")
    hass.states.async_set("input_boolean.charge_b1", "off")
    # Keep the lightweight topology and real HA states in sync for the central
    # ownership check and for the service handler below.
    coordinator.hass.states = hass.states
    calls: list[tuple[str, str]] = []

    async def turn_on(call) -> None:
        entity_id = call.data["entity_id"]
        calls.append(("turn_on", entity_id))
        hass.states.async_set(entity_id, "on")

    async def turn_off(call) -> None:
        entity_id = call.data["entity_id"]
        calls.append(("turn_off", entity_id))
        hass.states.async_set(entity_id, "off")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    hass.services.async_register("homeassistant", "turn_off", turn_off)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "waking_members",
            "source": "b1",
            "wake_mode": "aux",
        }
    )
    # Model the observed ownership leak before v0.34.3: the generic executor's
    # load-ID guard misses B1 even though its actor entity remains in topology.
    monkeypatch.setattr(manager, "managed_load_ids", lambda: set())

    await BatteryManagerCoordinator._execute_load_switching(
        coordinator,
        [
            (
                "b1",
                coordinator.entry.subentries["b1"].data,
                False,
                True,
                0.0,
                False,
                "plan off",
            )
        ],
        now,
    )

    assert calls == []
    assert hass.states.get("switch.bad_waschmaschine").state == "on"
    assert state["phase"] == "waking_members"


async def test_root_passthrough_and_safe_off_order() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now,
    )
    assert manager._state("chain")["phase"] == "waking_members"
    _publish_soc(coordinator, "sensor.soc", "50", now + timedelta(seconds=1))
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now + timedelta(seconds=1),
    )
    assert ("switch.input", True) in coordinator.calls
    assert ("switch.output", True) in coordinator.calls
    assert ("switch.gate", True) in coordinator.calls
    assert ("switch.leaf", True) in coordinator.calls

    coordinator.calls.clear()
    assert await manager.async_safe_off("chain", "test")
    assert coordinator.calls == [
        ("switch.leaf", False),
        ("switch.gate", False),
        ("switch.output", False),
        ("switch.input", False),
    ]


async def test_root_start_waits_for_delayed_output_confirmation() -> None:
    """Delayed Fossibot feedback is our transition, not an external override."""
    now = datetime(2026, 8, 29, 23)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True

    async def delayed_switch(
        entity_id: str, turn_on: bool, *, actor_owner: str | None = None
    ) -> bool:
        coordinator.calls.append((entity_id, turn_on))
        entity = coordinator.hass.states.values[entity_id]
        if entity_id == "switch.output" and turn_on:
            asyncio.get_running_loop().call_later(0.02, setattr, entity, "state", "on")
        else:
            entity.state = "on" if turn_on else "off"
        return True

    coordinator._switch_entity = delayed_switch
    live = (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _root_plan(now), live, now)
    _publish_soc(coordinator, "sensor.soc", "50", now + timedelta(seconds=1))
    await manager._apply_one("chain", _root_plan(now), live, now + timedelta(seconds=1))
    # A second immediate pass used to see output=off against claim=True and
    # hard-fault the exclusive actor before its delayed state publication.
    await manager._apply_one("chain", _root_plan(now), live, now)

    assert state["fault"] is None
    assert state["enabled"]
    assert state["phase"] == "root"
    assert state["claims"]["switch.output"] is True


async def test_root_wakes_each_member_before_its_output_is_enabled() -> None:
    """B2 cannot receive its AC-output command while it is still asleep."""
    now = datetime(2026, 8, 31, 9)
    coordinator = _Coordinator(now)
    coordinator.entry.subentries["b2"] = SimpleNamespace(
        subentry_type=SUBENTRY_TYPE_LOAD,
        data={
            CONF_LOAD_SOC_ENTITY: "sensor.soc_b2",
            CONF_LOAD_CHARGE_ENABLE: "switch.gate_b2",
            CONF_LOAD_OUTPUT_SWITCH: "switch.output_b2",
            CONF_LOAD_OUTPUT_POWER_ENTITY: "sensor.output_power_b2",
        },
        title="B2",
    )
    coordinator.entry.subentries["chain"].data[CONF_CASCADE_MEMBER_IDS] = [
        "b1",
        "b2",
    ]
    coordinator.hass.states.values.update(
        {
            "sensor.soc_b2": SimpleNamespace(
                state="50",
                attributes={},
                last_updated=now,
                last_reported=now,
            ),
            "switch.gate_b2": SimpleNamespace(state="off", attributes={}),
            "switch.output_b2": SimpleNamespace(state="off", attributes={}),
            "sensor.output_power_b2": SimpleNamespace(
                state="0", attributes={}, last_updated=now
            ),
        }
    )
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (
        SurplusLoadState("b1", soc_percent=50),
        SurplusLoadState("b2", soc_percent=50),
        SurplusLoadState("leaf"),
    )

    await manager._apply_one("chain", _root_plan(now), live, now)
    assert coordinator.calls == [("switch.input", True)]

    _publish_soc(coordinator, "sensor.soc", "50", now + timedelta(seconds=1))
    await manager._apply_one("chain", _root_plan(now), live, now + timedelta(seconds=1))
    assert coordinator.calls[-1] == ("switch.output", True)
    assert ("switch.output_b2", True) not in coordinator.calls
    assert state["wake_member_index"] == 1

    _publish_soc(coordinator, "sensor.soc_b2", "50", now + timedelta(seconds=2))
    await manager._apply_one("chain", _root_plan(now), live, now + timedelta(seconds=2))
    assert ("switch.output_b2", True) in coordinator.calls
    assert coordinator.calls.index(("switch.output", True)) < coordinator.calls.index(
        ("switch.output_b2", True)
    )
    assert state["phase"] == "root"


async def test_root_wake_timeout_faults_without_real_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 8, 31, 9)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    monkeypatch.setattr(
        cascade_manager_module.ir, "async_create_issue", lambda *a, **k: None
    )

    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now,
    )
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now + timedelta(seconds=61),
    )

    assert state["fault"] == "root_transition_failed"
    assert state["fault_detail"] == {
        "entity_id": "sensor.soc",
        "target_state": "fresh_numeric_publication",
        "observed_state": "90",
        "kind": "wake_timeout",
    }
    assert state["fault_safe_off_complete"] is True
    assert not state["enabled"]


async def test_completed_fault_safe_off_releases_actors_for_manual_use() -> None:
    """A latched fault diagnoses the chain but does not fight the operator."""
    now = datetime(2026, 8, 31, 10)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": False,
            "phase": "fault",
            "fault": "root_transition_failed",
            "fault_safe_off_complete": False,
        }
    )
    coordinator.hass.states.values["switch.input"].state = "on"

    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now,
    )
    assert coordinator.hass.states.values["switch.input"].state == "off"
    assert state["fault_safe_off_complete"] is True

    coordinator.calls.clear()
    coordinator.hass.states.values["switch.input"].state = "on"
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now + timedelta(seconds=15),
    )

    assert coordinator.calls == []
    assert coordinator.hass.states.values["switch.input"].state == "on"
    assert state["fault"] == "root_transition_failed"


async def test_repeated_safe_off_does_not_rewrite_confirmed_off_actors() -> None:
    """Inactive refreshes cannot turn a toggle-like output into an ON/OFF loop."""
    now = datetime(2026, 8, 29, 23)
    coordinator = _Coordinator(now)
    coordinator.hass.states.values["switch.output"].state = "on"
    manager = CascadeManager(coordinator)

    assert await manager.async_safe_off("chain", "first")
    assert await manager.async_safe_off("chain", "second")

    assert coordinator.calls == [("switch.output", False)]
    assert coordinator.hass.states.values["switch.output"].state == "off"


async def test_actor_requires_confirmation_before_claiming() -> None:
    now = datetime(2026, 8, 29, 23)
    coordinator = _Coordinator(now)
    coordinator.entry.subentries["chain"].data[CONF_CASCADE_ACTOR_TIMEOUT_S] = 0.01
    manager = CascadeManager(coordinator)

    async def unconfirmed_switch(
        entity_id: str, turn_on: bool, *, actor_owner: str | None = None
    ) -> bool:
        coordinator.calls.append((entity_id, turn_on))
        return True

    coordinator._switch_entity = unconfirmed_switch

    assert not await manager._actor("chain", "switch.output", True)
    assert "switch.output" not in manager._state("chain")["claims"]
    assert manager._state("chain")["last_actor_error"] == {
        "entity_id": "switch.output",
        "target_state": "on",
        "observed_state": "off",
        "kind": "confirmation_timeout",
    }


async def test_root_fault_exposes_failed_actor_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 8, 29, 23)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    monkeypatch.setattr(
        cascade_manager_module.ir, "async_create_issue", lambda *a, **k: None
    )

    async def fail_gate(
        entity_id: str, turn_on: bool, *, actor_owner: str | None = None
    ) -> bool:
        coordinator.calls.append((entity_id, turn_on))
        if entity_id == "switch.gate" and turn_on:
            return False
        coordinator.hass.states.values[entity_id].state = "on" if turn_on else "off"
        return True

    coordinator._switch_entity = fail_gate
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now,
    )
    _publish_soc(coordinator, "sensor.soc", "50", now + timedelta(seconds=1))
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now + timedelta(seconds=1),
    )

    assert state["fault"] == "root_transition_failed"
    assert state["fault_detail"] == {
        "entity_id": "switch.gate",
        "target_state": "on",
        "observed_state": "off",
        "kind": "service_failed",
    }


async def test_shared_actor_allows_manager_owned_state_transition() -> None:
    """A new plan may intentionally reverse the manager's previous claim."""
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now, shared_input=True)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True

    assert await manager.async_safe_off("chain", "test setup")
    assert state["claims"]["switch.input"] is False
    coordinator.calls.clear()

    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now,
    )
    _publish_soc(coordinator, "sensor.soc", "50", now + timedelta(seconds=1))
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now + timedelta(seconds=1),
    )

    assert state["enabled"]
    assert not state["hands_off"]
    assert state["fault"] is None
    assert state["phase"] == "root"
    assert state["claims"]["switch.input"] is True
    assert ("switch.input", True) in coordinator.calls


async def test_shared_foreign_change_enters_hands_off() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now, shared=True)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    state["claims"] = {"switch.output": False}
    coordinator.hass.states.values["switch.output"].state = "on"

    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )
    assert state["hands_off"]
    assert not state["enabled"]
    assert state["phase"] == "hands_off"
    assert coordinator.calls == []

    # Hands-off is a lasting ownership handover.  A later coordinator refresh
    # must not roll the operator's Shared-ON back to Safe-OFF.
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now + timedelta(seconds=15),
    )
    assert coordinator.hass.states.values["switch.output"].state == "on"
    assert coordinator.calls == []


async def test_shared_auto_off_is_adopted_when_fresh_plan_is_idle() -> None:
    """A zero-power plug's expected OFF is convergence, not a takeover."""
    now = datetime(2026, 8, 29, 23, 28)
    coordinator = _Coordinator(now, shared_input=True)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    state["phase"] = "root"
    state["claims"] = {"switch.input": True}
    coordinator.hass.states.values["switch.input"].state = "off"
    idle_plan = SimpleNamespace(
        flows=(CascadeSlotFlow(),),
        recovery_deadline=None,
    )

    await manager._apply_one(
        "chain",
        idle_plan,
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert state["enabled"]
    assert not state["hands_off"]
    assert state["phase"] == "idle"
    assert state["claims"]["switch.input"] is False
    assert coordinator.calls == []


async def test_running_shared_auto_off_converges_when_plan_is_withdrawn() -> None:
    """A stale runtime phase cannot turn a fresh Safe-OFF plan into hands-off."""
    now = datetime(2026, 8, 30, 0, 8)
    coordinator = _Coordinator(now, shared=True)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "running",
            "source": "b1",
            "episode_day": now.date().isoformat(),
            "recovery_pending": ["b1"],
            "claims": {"switch.output": True},
        }
    )
    # The external zero-power automation was faster than the coordinator; the
    # fresh plan agrees that the chain is now idle.
    coordinator.hass.states.values["switch.output"].state = "off"
    idle_plan = SimpleNamespace(
        flows=(CascadeSlotFlow(),),
        recovery_deadline=now + timedelta(hours=6),
    )

    await manager._apply_one(
        "chain",
        idle_plan,
        (SurplusLoadState("b1", soc_percent=40), SurplusLoadState("leaf")),
        now,
    )

    assert state["enabled"]
    assert not state["hands_off"]
    assert state["phase"] == "recovering"
    assert state["claims"]["switch.output"] is False


async def test_enable_requires_all_off_and_fresh_soc() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain").update(hands_off=True, terminal_handover_save_pending=True)
    coordinator.hass.states.values["sensor.soc"].state = "unavailable"
    assert not await manager.async_set_enabled("chain", True)
    coordinator.hass.states.values["sensor.soc"].state = "90"
    coordinator.hass.states.values["switch.output"].state = "on"
    assert not await manager.async_set_enabled("chain", True)
    assert manager._state("chain")["activation_blocked_reason"] == "actors_not_off"
    assert manager._state("chain")["activation_blocked_actors"] == ["switch.output"]
    coordinator.hass.states.values["switch.output"].state = "unavailable"
    assert not await manager.async_set_enabled("chain", True)
    assert manager._state("chain")["activation_blocked_actors"] == ["switch.output"]
    coordinator.hass.states.values["switch.output"].state = "off"
    assert await manager.async_set_enabled("chain", True)
    assert manager.enabled("chain")
    assert "terminal_handover_save_pending" not in manager._state("chain")
    assert manager._state("chain")["activation_blocked_reason"] is None

    assert await manager.async_set_enabled("chain", False)
    assert not manager.enabled("chain")

    coordinator.calls.clear()
    coordinator.hass.states.values["switch.output"].state = "on"
    state = manager._state("chain")
    state["episode_day"] = now.date().isoformat()
    state["phase"] = "running"
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now + timedelta(days=1),
    )
    assert coordinator.hass.states.values["switch.output"].state == "on"
    assert coordinator.calls == []
    assert manager._state("chain")["fault"] is None


async def test_enable_discards_stale_wake_state_before_fresh_takeover() -> None:
    """Live 2026-09-01: OFF -> ON must not resume an old waking_members FSM."""
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": False,
            "phase": "waking_members",
            "source": "b1",
            "claims": {"switch.input": True},
            "retry_used": True,
            "retry_at": (now + timedelta(minutes=15)).isoformat(),
            "wake_mode": "root",
            "wake_member_index": 0,
            "wake_telemetry_reported_at": now.isoformat(),
            "wake_deadline": (now + timedelta(seconds=60)).isoformat(),
        }
    )

    assert await manager.async_set_enabled("chain", True)

    assert state["enabled"] is True
    assert state["phase"] == "idle"
    assert state["source"] is None
    assert state["claims"] == {}
    assert state["retry_used"] is False
    assert state["retry_at"] is None
    assert "wake_mode" not in state
    assert "wake_deadline" not in state


async def test_redundant_enable_during_root_wake_does_not_restart_episode() -> None:
    """Reproduce the 2026-09-02 Bad Root deadline loop.

    Live, Root was switched briefly OFF and the already-ON automation received
    another ON request before the next cascade pass.  Treating that redundant
    request as a fresh OFF -> ON takeover cleared ``waking_members`` and moved
    its deadline every ~10 s.  The following pass then switched Root ON again.
    An ON request for an already enabled cascade must be idempotent; the normal
    Shared-actor check owns the observed external OFF and enters hands-off.
    """
    now = datetime(2026, 9, 2, 6, 53, 5)
    coordinator = _Coordinator(now, shared_input=True)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=20.1), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _root_plan(now), live, now)
    assert coordinator.calls == [("switch.input", True)]
    assert state["phase"] == "waking_members"
    wake_deadline = state["wake_deadline"]
    claims = dict(state["claims"])

    # The live Root was OFF for about 100 ms before the next ON.  Recreate the
    # state seen by a concurrent/repeated automation-ON request in that window.
    coordinator.hass.states.values["switch.input"].state = "off"
    assert await manager.async_set_enabled("chain", True)

    assert state["phase"] == "waking_members"
    assert state["wake_deadline"] == wake_deadline
    assert state["claims"] == claims

    coordinator.calls.clear()
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=10)
    )

    assert state["hands_off"] is True
    assert state["enabled"] is False
    assert state["phase"] == "hands_off"
    assert coordinator.calls == []


async def test_restored_aux_state_is_adopted_without_switching() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "waking_members",
            "source": "b1",
            "claims": {"switch.input": True, "switch.output": True},
            "wake_mode": "root",
            "wake_member_index": 0,
            "wake_deadline": (now + timedelta(seconds=60)).isoformat(),
        }
    )
    for entity_id in ("switch.output", "switch.leaf"):
        coordinator.hass.states.values[entity_id].state = "on"

    manager.normalize_restored_state()

    assert state["phase"] == "idle"
    assert state["restart_reconcile_pending"] is True
    assert state["restart_source_hint"] == "b1"
    runtime = manager.runtime_state("chain")
    assert runtime.phase == "proving"
    assert runtime.active_source_id == "b1"
    assert "wake_mode" not in state
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )
    assert coordinator.calls == []
    assert state["enabled"] is True
    assert state["phase"] == "proving"
    assert state["source"] == "b1"
    assert state["claims"] == {
        "switch.input": False,
        "switch.gate": False,
        "switch.output": True,
        "switch.leaf": True,
    }
    assert "restart_reconcile_pending" not in state


async def test_restored_root_wake_continues_without_power_cycle() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "waking_members"})
    coordinator.hass.states.values["switch.input"].state = "on"

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert coordinator.calls == []
    assert state["phase"] == "waking_members"
    assert state["wake_mode"] == "root"
    assert state["wake_member_index"] == 0
    assert "restart_reconcile_pending" not in state


async def test_restored_aux_wake_waits_for_fresh_telemetry_without_power_cycle() -> (
    None
):
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "waking_members", "source": "b1"})
    coordinator.hass.states.values["switch.input"].state = "on"

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert coordinator.calls == []
    assert state["phase"] == "waking_members"
    assert state["wake_mode"] == "aux"
    assert state["wake_member_index"] == 0
    _publish_soc(coordinator, "sensor.soc", "90", now + timedelta(seconds=1))
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now + timedelta(seconds=1),
    )

    assert coordinator.calls == [
        ("switch.output", True),
        ("switch.leaf", True),
        ("switch.input", False),
    ]
    assert state["phase"] == "proving"


async def test_restored_aux_break_side_finishes_without_full_safe_off() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "proving", "source": "b1"})
    for entity_id in ("switch.input", "switch.output", "switch.leaf"):
        coordinator.hass.states.values[entity_id].state = "on"

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert coordinator.calls == [("switch.input", False)]
    assert state["phase"] == "proving"
    assert state["source"] == "b1"


async def test_restored_safe_off_vector_replans_without_reconciliation_cycle() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "idle"})

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert coordinator.calls == [("switch.input", True)]
    assert state["phase"] == "waking_members"
    assert "restart_reconcile_pending" not in state


async def test_restored_complete_root_vector_is_adopted_without_switching() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "root"})
    for entity_id in (
        "switch.input",
        "switch.gate",
        "switch.output",
        "switch.leaf",
    ):
        coordinator.hass.states.values[entity_id].state = "on"

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _root_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert coordinator.calls == []
    assert state["phase"] == "root"
    assert state["claims"] == {
        "switch.input": True,
        "switch.gate": True,
        "switch.output": True,
        "switch.leaf": True,
    }


async def test_incoherent_restored_actor_vector_falls_back_to_safe_off() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "proving", "source": "b1"})
    coordinator.hass.states.values["switch.gate"].state = "on"
    coordinator.hass.states.values["switch.output"].state = "on"

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert coordinator.calls == [
        ("switch.gate", False),
        ("switch.output", False),
    ]
    assert state["phase"] == "idle"
    assert state["claims"] == {
        "switch.input": False,
        "switch.gate": False,
        "switch.output": False,
        "switch.leaf": False,
    }


async def test_restart_waits_for_actor_states_before_safe_off_fallback() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "running", "source": "b1"})
    coordinator.hass.states.values["switch.input"].state = "unavailable"
    coordinator.hass.states.values["switch.output"].state = "on"

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert coordinator.calls == []
    assert state["restart_reconcile_actors"] == ["switch.input"]
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now + timedelta(seconds=61),
    )

    assert coordinator.calls == [
        ("switch.output", False),
        ("switch.input", False),
    ]
    assert state["phase"] == "idle"
    assert "restart_reconcile_pending" not in state


async def test_restart_adopts_actor_states_published_during_grace_period() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "running", "source": "b1"})
    coordinator.hass.states.values["switch.input"].state = "unavailable"
    coordinator.hass.states.values["switch.output"].state = "on"
    coordinator.hass.states.values["switch.leaf"].state = "on"

    manager.normalize_restored_state()
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )
    coordinator.hass.states.values["switch.input"].state = "off"
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now + timedelta(seconds=10),
    )

    assert coordinator.calls == []
    assert state["phase"] == "proving"
    assert "restart_reconcile_actors" not in state


def test_persistent_snapshot_strips_inflight_wake_evidence() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain").update(
        {
            "enabled": True,
            "phase": "proving",
            "source": "b1",
            "claims": {"switch.output": True},
            "wake_mode": "aux",
            "wake_deadline": (now + timedelta(seconds=60)).isoformat(),
            "wake_actor_entity": "switch.output",
            "wake_actor_started_at": now.isoformat(),
            "wake_actor_deadline": (now + timedelta(seconds=180)).isoformat(),
            "wake_actor_attempts": 1,
            "wake_actor_last_error": {"kind": "confirmation_timeout"},
            "last_actor_error": {"kind": "old"},
        }
    )

    saved = manager.persistent_state_snapshot()["chain"]

    assert saved["phase"] == "idle"
    assert saved["source"] is None
    assert saved["restart_reconcile_pending"] is True
    assert saved["restart_source_hint"] == "b1"
    assert saved["claims"] == {"switch.output": True}
    assert "wake_mode" not in saved
    assert "wake_deadline" not in saved
    assert "wake_actor_entity" not in saved
    assert "wake_actor_deadline" not in saved
    assert "wake_actor_attempts" not in saved
    assert "wake_actor_last_error" not in saved
    assert "last_actor_error" not in saved


async def test_manual_disable_waits_for_cascade_actor_lock() -> None:
    now = datetime(2026, 9, 1, 10, 49)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["enabled"] = True
    lock = manager._locks.setdefault("chain", asyncio.Lock())
    await lock.acquire()
    task = asyncio.create_task(manager.async_set_enabled("chain", False))
    await asyncio.sleep(0)

    assert not task.done()
    assert state["enabled"] is True

    lock.release()
    assert await task
    assert state["enabled"] is False


async def test_running_integrates_aux_then_stops_at_target() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "running",
            "source": "b1",
            "episode_day": now.date().isoformat(),
        }
    )
    live = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))
    await manager._apply_one("chain", _aux_plan(now), live, now)
    await manager._apply_one("chain", _aux_plan(now), live, now + timedelta(minutes=5))
    assert state["aux_today_wh"] == 25.0

    target = (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf"))
    await manager._apply_one(
        "chain", _aux_plan(now), target, now + timedelta(minutes=6)
    )
    assert state["phase"] == "complete"
    assert state["source"] is None


async def test_running_uses_export_backed_slot_target_below_recovery_soc() -> None:
    """The executor follows the planned target while retaining the hard floor."""
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "running",
            "source": "b1",
            "episode_day": now.date().isoformat(),
            "recovery_pending": ["b1"],
        }
    )
    deep_plan = _aux_plan(now, soc_start_percent=45.0, soc_end_percent=40.0)

    await manager._apply_one(
        "chain",
        deep_plan,
        (SurplusLoadState("b1", soc_percent=45), SurplusLoadState("leaf")),
        now,
    )
    assert state["phase"] == "running"

    await manager._apply_one(
        "chain",
        deep_plan,
        (SurplusLoadState("b1", soc_percent=40), SurplusLoadState("leaf")),
        now + timedelta(minutes=1),
    )
    assert state["phase"] == "recovering"
    assert state["source"] is None


async def test_day_rollover_preserves_below_target_recovery_debt() -> None:
    """Midnight stops Aux but cannot erase the promised recovery."""
    now = datetime(2026, 8, 24, 0, 1)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "running",
            "source": "b1",
            "episode_day": "2026-08-23",
            "recovery_pending": ["b1"],
            "recovery_deadline": (now + timedelta(hours=12)).isoformat(),
        }
    )
    idle_plan = SimpleNamespace(
        flows=(CascadeSlotFlow(),),
        recovery_deadline=None,
    )

    await manager._apply_one(
        "chain",
        idle_plan,
        (SurplusLoadState("b1", soc_percent=40), SurplusLoadState("leaf")),
        now,
    )

    assert state["phase"] == "recovering"
    assert state["episode_day"] == "2026-08-24"
    assert state["recovery_pending"] == ["b1"]
    assert state["recovery_deadline"] == (now + timedelta(hours=12)).isoformat()


async def test_day_rollover_without_recovery_is_consumed_once() -> None:
    """A wake spanning midnight may restart once, never on every refresh."""
    now = datetime(2026, 8, 24, 0, 1)
    coordinator = _Coordinator(now, shared_input=True)
    coordinator.hass.states.values["switch.input"].state = "on"
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "waking_members",
            "episode_day": "2026-08-23",
            "wake_mode": "root",
            "wake_member_index": 0,
            "wake_telemetry_reported_at": now.isoformat(),
            "wake_deadline": (now + timedelta(seconds=50)).isoformat(),
        }
    )
    live = (SurplusLoadState("b1", soc_percent=20), SurplusLoadState("leaf"))

    await manager._apply_one("chain", _root_plan(now), live, now)
    wake_deadline = state["wake_deadline"]
    assert coordinator.calls == [
        ("switch.input", False),
        ("switch.input", True),
    ]
    assert state["episode_day"] is None

    coordinator.calls.clear()
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=10)
    )

    assert coordinator.calls == []
    assert state["wake_deadline"] == wake_deadline


async def test_recovery_finishing_after_midnight_accepts_new_proven_episode(
    monkeypatch,
) -> None:
    """A fresh current-day Aux plan may start after old recovery completes."""
    now = datetime(2026, 8, 24, 10)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    monkeypatch.setattr(
        "custom_components.battery_manager.cascade_manager.ir.async_delete_issue",
        lambda *_args, **_kwargs: None,
    )
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "recovering",
            "episode_day": "2026-08-23",
            "recovery_pending": ["b1"],
            "recovery_deadline": (now + timedelta(hours=6)).isoformat(),
        }
    )
    # The Core plan is the fresh full-day proof. The old episode marker is not
    # a one-episode-per-day lock after its recovery debt has been cleared.
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now,
    )

    assert state["phase"] == "waking_members"
    assert state["episode_day"] == "2026-08-24"
    assert state["recovery_pending"] == []
    assert state["recovery_deadline"] is None
    assert state["source"] == "b1"
    assert coordinator.calls == [("switch.input", True)]


async def test_persisted_recovery_deadline_survives_withdrawn_plan(
    monkeypatch,
) -> None:
    """A rolling plan without Aux cannot erase an overdue recovery promise."""
    now = datetime(2026, 8, 24, 18)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    created = []
    monkeypatch.setattr(
        "custom_components.battery_manager.cascade_manager.ir.async_create_issue",
        lambda *_args, **kwargs: created.append(kwargs),
    )
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "recovering",
            "episode_day": now.date().isoformat(),
            "recovery_pending": ["b1"],
            "recovery_deadline": (now - timedelta(minutes=1)).isoformat(),
        }
    )
    idle_plan = SimpleNamespace(
        flows=(CascadeSlotFlow(),),
        recovery_deadline=None,
    )

    await manager._apply_one(
        "chain",
        idle_plan,
        (SurplusLoadState("b1", soc_percent=40), SurplusLoadState("leaf")),
        now,
    )

    assert state["phase"] == "recovering"
    assert state["recovery_pending"] == ["b1"]
    assert created[0]["translation_key"] == "cascade_recovery_missed"


async def test_running_path_is_stopped_when_aux_plan_is_withdrawn() -> None:
    """A completed wake must not outlive the fresh plan that requested it."""
    now = datetime(2026, 8, 30, 0, 8)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "running",
            "source": "b1",
            "episode_day": now.date().isoformat(),
            "recovery_pending": ["b1"],
            "claims": {
                "switch.output": True,
                "switch.leaf": True,
            },
        }
    )
    coordinator.hass.states.values["switch.output"].state = "on"
    coordinator.hass.states.values["switch.leaf"].state = "on"
    idle_plan = SimpleNamespace(
        flows=(CascadeSlotFlow(),),
        recovery_deadline=now + timedelta(hours=6),
    )
    below_recovery = (
        SurplusLoadState("b1", soc_percent=40),
        SurplusLoadState("leaf"),
    )

    await manager._apply_one("chain", idle_plan, below_recovery, now)

    assert state["phase"] == "recovering"
    assert state["source"] is None
    assert coordinator.calls[:2] == [
        ("switch.leaf", False),
        ("switch.output", False),
    ]


async def test_complete_phase_still_enforces_safe_off() -> None:
    """Complete is a diagnosis, never permission for stale outputs to stay on."""
    now = datetime(2026, 8, 30, 0, 8)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "complete",
            "claims": {
                "switch.output": True,
                "switch.leaf": True,
            },
        }
    )
    coordinator.hass.states.values["switch.output"].state = "on"
    coordinator.hass.states.values["switch.leaf"].state = "on"
    idle_plan = SimpleNamespace(
        flows=(CascadeSlotFlow(),),
        recovery_deadline=None,
    )

    await manager._apply_one(
        "chain",
        idle_plan,
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )

    assert state["phase"] == "complete"
    assert state["source"] is None
    assert coordinator.calls[:2] == [
        ("switch.leaf", False),
        ("switch.output", False),
    ]


async def test_stationary_telemetry_loss_gets_ten_minute_grace() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    coordinator.hass.states.values["sensor.output_power"].state = "unavailable"
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "enabled": True,
            "phase": "running",
            "source": "b1",
            "episode_day": now.date().isoformat(),
        }
    )
    live = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))
    await manager._apply_one("chain", _aux_plan(now), live, now)
    assert state["phase"] == "running"
    await manager._apply_one("chain", _aux_plan(now), live, now + timedelta(minutes=10))
    assert state["phase"] == "recovering"
    assert state["warning"] == "telemetry_unavailable"


async def test_payload_runtime_and_parallel_apply_contract() -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        {
            "episode_day": "not-a-date",
            "phase": "transient",
            "fault": "demo",
            "hands_off": True,
            "retry_at": now.isoformat(),
            "aux_today_wh": 125.0,
            "wake_mode": "aux",
            "wake_member_index": 0,
            "wake_telemetry_reported_at": now.isoformat(),
            "wake_deadline": (now + timedelta(minutes=1)).isoformat(),
            "wake_evidence_entity": "sensor.input_power",
            "wake_evidence_at": (now + timedelta(seconds=8)).isoformat(),
            "wake_actor_entity": "switch.output",
            "wake_actor_deadline": (now + timedelta(minutes=3)).isoformat(),
            "wake_actor_attempts": 1,
            "wake_actor_last_error": {"kind": "confirmation_timeout"},
        }
    )
    runtime = manager.runtime_state("chain")
    assert runtime.episode_day is None
    assert runtime.phase == "idle"

    state["phase"] = "proving"
    runtime = manager.runtime_state("chain")
    assert runtime.phase == "proving"

    assert manager.planning_blocked_load_ids() == {"b1", "leaf"}
    assert manager.managed_load_ids() == {"b1", "leaf"}

    core_cascade = LoadCascade("chain", (CascadeMember("b1", 20, 50),), "leaf")
    cascade_plan = _aux_plan(now)
    cascade_plan.cascade_id = "chain"
    result = SimpleNamespace(cascade_plans=(cascade_plan,))
    config = SimpleNamespace(
        cascades=(core_cascade,),
        loads=(SimpleNamespace(load_id="b1", capacity_wh=3200),),
    )
    coordinator.hass.states.values["switch.input"].attributes["assumed_state"] = True
    slots = (HourSlot(0, now, 1.0, 6, 0.0, 0.0, 0.0),)
    payload = manager.payload(result, config, slots)["chain"]
    assert payload["fault"] == "demo"
    assert payload["fault_detail"] is None
    assert payload["source_name"] is None
    assert payload["planned_root_energy_kwh"] == 0.0
    assert payload["today_kwh"] == 0.0
    assert payload["tomorrow_kwh"] == 0.0
    assert payload["daily"] == []
    assert payload["planned_aux_energy_kwh"] == 0.0
    assert payload["actual_aux_energy_kwh"] == 0.125
    assert payload["aggregate_soc_percent"] == 90.0
    assert payload["members"] == ["b1"]
    assert payload["member_details"] == [
        {
            "load_id": "b1",
            "name": "B1",
            "soc_percent": 90.0,
            "history_entities": {
                "soc": "sensor.soc",
                "charge": "sensor.input_power",
                "output": "sensor.output_power",
                "terminal": "sensor.input_power",
            },
            "target_soc_percent": 50,
            "soc_forecast": [],
        }
    ]
    assert payload["terminal_name"] == "Leaf"
    assert payload["assumed_state_actors"] == ["switch.input"]
    assert payload["wake_mode"] == "aux"
    assert payload["wake_member_index"] == 0
    assert payload["wake_baseline_at"] == now.isoformat()
    assert payload["wake_deadline"] == (now + timedelta(minutes=1)).isoformat()
    assert payload["wake_evidence_entity"] == "sensor.input_power"
    assert payload["wake_evidence_at"] == (now + timedelta(seconds=8)).isoformat()
    assert payload["wake_actor_entity"] == "switch.output"
    assert payload["wake_actor_deadline"] == (now + timedelta(minutes=3)).isoformat()
    assert payload["wake_actor_attempts"] == 1
    assert payload["wake_actor_last_error"] == {"kind": "confirmation_timeout"}
    assert payload["schedule"] == []
    state["fault"] = None
    state["hands_off"] = False
    disabled_payload = manager.payload(result, config, slots)["chain"]
    assert disabled_payload["enabled"] is False
    assert disabled_payload["planned_root_energy_kwh"] == 0.0
    assert disabled_payload["planned_aux_energy_kwh"] == 0.0
    assert disabled_payload["daily"] == []
    assert disabled_payload["recovery_deadline"] is None
    assert disabled_payload["member_details"][0]["soc_forecast"] == []
    assert disabled_payload["schedule"] == []

    state["enabled"] = True
    active_payload = manager.payload(result, config, slots)["chain"]
    assert active_payload["member_details"][0]["soc_forecast"] == [
        {"t": now.isoformat(), "soc": 90.0},
        {"t": (now + timedelta(minutes=30)).isoformat(), "soc": 85.0},
        {"t": (now + timedelta(hours=1)).isoformat(), "soc": 85.0},
    ]
    assert manager._schedule_payload(core_cascade, cascade_plan, slots) == [
        {
            "start": now.isoformat(),
            "end": (now + timedelta(hours=1)).isoformat(),
            "root_input_wh": 0.0,
            "terminal_energy_wh": 150.0,
            "transition_minutes": 0.0,
            "sources": ["aux"],
            "activities": [
                {
                    "kind": "discharge",
                    "load_id": "b1",
                    "name": "B1",
                    "energy_wh": 160.0,
                    "soc_start_percent": 90.0,
                    "soc_end_percent": 85.0,
                    "source": "aux",
                },
                {
                    "kind": "terminal",
                    "load_id": "leaf",
                    "name": "Leaf",
                    "energy_wh": 150.0,
                    "source": "aux",
                    "source_load_id": "b1",
                    "source_name": "B1",
                },
                {
                    "kind": "output",
                    "load_id": "b1",
                    "name": "B1",
                    "sources": ["aux"],
                },
            ],
        }
    ]

    root_schedule = manager._schedule_payload(core_cascade, _root_plan(now), slots)
    assert root_schedule[0]["sources"] == ["root"]
    assert root_schedule[0]["root_input_wh"] == 600.0
    assert root_schedule[0]["activities"] == [
        {
            "kind": "charge",
            "load_id": "b1",
            "name": "B1",
            "energy_wh": 300.0,
            "stored_energy_wh": 270.0,
            "soc_start_percent": 50.0,
            "soc_end_percent": 60.0,
            "source": "root",
        },
        {
            "kind": "terminal",
            "load_id": "leaf",
            "name": "Leaf",
            "energy_wh": 300.0,
            "source": "root",
            "source_load_id": None,
            "source_name": None,
        },
        {
            "kind": "output",
            "load_id": "b1",
            "name": "B1",
            "sources": ["root"],
        },
    ]

    # Inactive/faulted apply still evaluates the central safe-off contract and
    # exercises the per-chain parallel lock/gather wrapper. Actors already
    # confirmed OFF receive no redundant service calls.
    state["enabled"] = False
    await manager.async_apply(
        config,
        result,
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
    )
    assert coordinator.calls == []


def test_root_energy_is_split_into_today_tomorrow_and_daily() -> None:
    """The black-box Root lane has the same daily contract as normal loads."""
    today = datetime(2026, 8, 31, 23)
    tomorrow = today + timedelta(hours=1)
    day_after = tomorrow + timedelta(days=1)
    slots = tuple(
        HourSlot(index, start, 1.0, start.hour, 0.0, 0.0, 0.0)
        for index, start in enumerate((today, tomorrow, day_after))
    )
    plan = SimpleNamespace(
        flows=tuple(
            CascadeSlotFlow(root_input_wh=root_wh) for root_wh in (100.0, 350.0, 225.0)
        )
    )

    assert CascadeManager._root_per_day_kwh(plan, slots) == {
        "today_kwh": 0.1,
        "tomorrow_kwh": 0.35,
        "daily": [
            {"date": "2026-08-31", "kwh": 0.1},
            {"date": "2026-09-01", "kwh": 0.35},
            {"date": "2026-09-02", "kwh": 0.225},
        ],
    }


async def test_global_safety_gate_safe_offs_active_but_not_manual_cascade() -> None:
    now = datetime(2026, 8, 30, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update({"enabled": True, "phase": "running", "source": "b1"})
    for entity_id in ("switch.input", "switch.gate", "switch.output", "switch.leaf"):
        coordinator.hass.states.values[entity_id].state = "on"

    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf")),
        now,
        safety_reason="G4 floor guard",
    )

    assert coordinator.calls == [
        ("switch.leaf", False),
        ("switch.gate", False),
        ("switch.output", False),
        ("switch.input", False),
    ]
    assert state["enabled"] is True
    assert state["phase"] == "complete"
    assert state["episode_day"] == now.date().isoformat()

    coordinator.calls.clear()
    state.update({"enabled": False, "phase": "idle", "episode_day": None})
    coordinator.hass.states.values["switch.output"].state = "on"
    await manager.async_safety_off_active("stale-data load shed", now)
    assert coordinator.calls == []
    assert coordinator.hass.states.values["switch.output"].state == "on"


def test_schedule_payload_exposes_two_member_output_path() -> None:
    """The card receives the real B1→B2 path instead of guessing from Wh."""
    now = datetime(2026, 8, 30, 10)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    cascade = LoadCascade(
        "chain",
        (CascadeMember("b1", 20, 50), CascadeMember("b2", 20, 50)),
        "leaf",
    )
    slots = (HourSlot(0, now, 1.0, 10, 0.0, 0.0, 0.0),)

    # Charging B2 from Root only needs B1's upstream AC output.
    charge_plan = SimpleNamespace(
        flows=(
            CascadeSlotFlow(
                root_input_wh=300,
                member_flows=(
                    CascadeMemberFlow(
                        "b2",
                        50,
                        55,
                        own_charge_input_wh=300,
                        battery_charge_wh=270,
                    ),
                ),
            ),
        )
    )
    charge_activities = manager._schedule_payload(cascade, charge_plan, slots)[0][
        "activities"
    ]
    assert [
        item["load_id"] for item in charge_activities if item["kind"] == "output"
    ] == ["b1"]

    # B1 as Aux source feeds through both B1 and B2 before the terminal load.
    transition = CascadeSourceSegment(
        0,
        0.0,
        0.1,
        "aux",
        "b1",
        False,
        0.0,
        transition_hours=0.1,
    )
    segment = CascadeSourceSegment(0, 0.1, 0.5, "aux", "b1", False, 150)
    aux_plan = SimpleNamespace(
        flows=(
            CascadeSlotFlow(
                segments=(transition, segment),
                member_flows=(
                    CascadeMemberFlow(
                        "b1",
                        90,
                        85,
                        battery_discharge_wh=160,
                    ),
                ),
            ),
        )
    )
    aux_payload = manager._schedule_payload(cascade, aux_plan, slots)[0]
    aux_activities = aux_payload["activities"]
    assert aux_payload["transition_minutes"] == 6.0
    assert next(item for item in aux_activities if item["kind"] == "transition") == {
        "kind": "transition",
        "source": "aux",
        "source_load_id": "b1",
        "minutes": 6.0,
    }
    assert [item["load_id"] for item in aux_activities if item["kind"] == "output"] == [
        "b1",
        "b2",
    ]


async def test_terminal_tool_action_without_sensor_holds_then_restores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A recommendation-only leaf starts with the last output for exactly 60 s."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    coordinator.entry.subentries["leaf"].data = {}
    wake = AsyncMock()
    sleep = AsyncMock()
    monkeypatch.setattr(manager, "_wait_for_fresh_member", wake)
    monkeypatch.setattr(cascade_manager_module.asyncio, "sleep", sleep)

    await manager.async_test_terminal("chain")

    wake.assert_awaited_once()
    sleep.assert_awaited_once_with(60.0)
    assert coordinator.calls == [
        ("switch.input", True),
        ("switch.output", True),
        ("switch.output", False),
        ("switch.input", False),
    ]
    assert manager._state("chain")["terminal_test"]["state"] == "successful"
    assert manager._state("chain")["phase"] == "idle"
    assert coordinator.flushed == 2


async def test_terminal_tool_action_wakes_every_live_cascade_member(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The real Bad topology reaches B2 before its recommendation-only leaf."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _LiveIncidentCoordinator(now)
    coordinator.raw_config = {}
    manager = CascadeManager(coordinator)
    seen: list[str] = []

    async def fresh_member(data, _baseline):
        seen.append(data[CONF_LOAD_SOC_ENTITY])

    monkeypatch.setattr(manager, "_wait_for_fresh_member", fresh_member)
    monkeypatch.setattr(cascade_manager_module.asyncio, "sleep", AsyncMock())

    await manager.async_test_terminal("chain")

    assert seen == ["sensor.b1_soc", "sensor.b2_soc"]
    assert coordinator.calls[:3] == [
        ("switch.bad_waschmaschine", True),
        ("switch.b1_output", True),
        ("switch.b2_output", True),
    ]
    assert coordinator.calls[-3:] == [
        ("switch.b2_output", False),
        ("switch.b1_output", False),
        ("switch.bad_waschmaschine", False),
    ]


async def test_terminal_tool_retries_output_after_cached_wake_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A publishing Fossibot may need another command before AC output responds."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _LiveIncidentCoordinator(now)
    coordinator.raw_config = {}
    manager = CascadeManager(coordinator)
    real_actor = manager._actor
    b2_attempts = 0

    async def delayed_b2_output(
        cascade_id: str, entity_id: str | None, turn_on: bool
    ) -> bool:
        nonlocal b2_attempts
        if entity_id == "switch.b2_output" and turn_on:
            b2_attempts += 1
            if b2_attempts == 1:
                # Live 2026-09-04: the connector published numeric cached
                # telemetry while its command channel was not ready yet.
                coordinator.calls.append((entity_id, turn_on))
                manager._state(cascade_id)["last_actor_error"] = {
                    "entity_id": entity_id,
                    "target_state": "on",
                    "observed_state": "off",
                    "kind": "confirmation_timeout",
                }
                return False
        return await real_actor(cascade_id, entity_id, turn_on)

    monkeypatch.setattr(manager, "_actor", delayed_b2_output)
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(cascade_manager_module.asyncio, "sleep", AsyncMock())

    await manager.async_test_terminal("chain")

    assert b2_attempts == 2
    assert coordinator.calls.count(("switch.b2_output", True)) == 2
    assert manager._state("chain")["terminal_test"]["state"] == "successful"
    assert all(
        coordinator.hass.states.values[entity_id].state == "off"
        for entity_id in (
            "switch.bad_waschmaschine",
            "switch.b1_output",
            "switch.b2_output",
        )
    )


async def test_terminal_tool_output_retry_is_bounded_and_retains_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unreachable output fails closed with actionable retry evidence."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    coordinator.entry.subentries["b1"].data[CONF_LOAD_WAKE_TIMEOUT_S] = 0
    manager = CascadeManager(coordinator)
    real_actor = manager._actor

    async def unreachable_output(
        cascade_id: str, entity_id: str | None, turn_on: bool
    ) -> bool:
        if entity_id == "switch.output" and turn_on:
            coordinator.calls.append((entity_id, turn_on))
            manager._state(cascade_id)["last_actor_error"] = {
                "entity_id": entity_id,
                "target_state": "on",
                "observed_state": "off",
                "kind": "confirmation_timeout",
            }
            return False
        return await real_actor(cascade_id, entity_id, turn_on)

    monkeypatch.setattr(manager, "_actor", unreachable_output)
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())

    with pytest.raises(
        HomeAssistantError,
        match=r"output 1 within 0 seconds after 1 attempt.*confirmation_timeout",
    ):
        await manager.async_test_terminal("chain")

    result = manager._state("chain")["terminal_test"]
    assert result["state"] == "failed"
    assert result["member_index"] == 0
    assert result["output_entity"] == "switch.output"
    assert result["attempts"] == 1
    assert result["last_actor_error"]["kind"] == "confirmation_timeout"
    assert coordinator.hass.states.get("switch.input").state == "off"


async def test_terminal_tool_action_requires_fresh_running_power_and_restores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A configured sensor must newly publish above the shared standby bar."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    terminal = coordinator.entry.subentries["leaf"].data
    terminal.update(
        {
            CONF_LOAD_POWER_ENTITY: "sensor.leaf_power",
            "power_w": 400.0,
            CONF_LOAD_WAKE_TIMEOUT_S: 5,
        }
    )
    coordinator.hass.states.values["sensor.leaf_power"] = SimpleNamespace(
        state="0",
        attributes={},
        last_updated=now,
        last_reported=now,
    )
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())

    async def publish_running(_delay):
        power = coordinator.hass.states.values["sensor.leaf_power"]
        power.state = "100"
        power.last_updated = now + timedelta(seconds=1)
        power.last_reported = now + timedelta(seconds=1)

    monkeypatch.setattr(cascade_manager_module.asyncio, "sleep", publish_running)

    await manager.async_test_terminal("chain")

    assert ("switch.leaf", True) in coordinator.calls
    assert coordinator.calls[-3:] == [
        ("switch.leaf", False),
        ("switch.output", False),
        ("switch.input", False),
    ]
    assert manager._state("chain")["terminal_test"]["state"] == "successful"


async def test_terminal_tool_action_restores_nonidle_vector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The test is observational: Root/gate/output/terminal states round-trip."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, phase="root", source=None)
    for entity_id in ("switch.input", "switch.gate", "switch.output", "switch.leaf"):
        coordinator.hass.states.values[entity_id].state = "on"
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(cascade_manager_module.asyncio, "sleep", AsyncMock())

    state["terminal_test_restore"] = {
        "actors": {},
        "phase": "running",
        "source": "b1",
    }
    runtime = manager.runtime_state("chain")
    assert runtime.phase == "running"
    assert runtime.active_source_id == "b1"
    state.pop("terminal_test_restore")

    await manager.async_test_terminal("chain")

    assert {
        entity_id: coordinator.hass.states.values[entity_id].state
        for entity_id in ("switch.input", "switch.gate", "switch.output", "switch.leaf")
    } == {
        "switch.input": "on",
        "switch.gate": "on",
        "switch.output": "on",
        "switch.leaf": "on",
    }
    assert state["phase"] == "root"
    assert state["terminal_test"]["state"] == "successful"


async def test_terminal_tool_action_failure_and_restart_restore_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Failures restore immediately; a persisted interrupted test does likewise."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    monkeypatch.setattr(
        manager,
        "_wait_for_fresh_member",
        AsyncMock(side_effect=HomeAssistantError("silent member")),
    )

    with pytest.raises(HomeAssistantError, match="silent member"):
        await manager.async_test_terminal("chain")
    assert all(
        coordinator.hass.states.values[entity_id].state == "off"
        for entity_id in ("switch.input", "switch.gate", "switch.output", "switch.leaf")
    )
    assert manager._state("chain")["terminal_test"]["state"] == "failed"

    snapshot = {
        "actors": {
            "switch.input": True,
            "switch.gate": False,
            "switch.output": True,
            "switch.leaf": False,
        },
        "phase": "root",
        "source": None,
    }
    manager._state("chain")["terminal_test_restore"] = snapshot
    await manager.async_recover_terminal_tests()
    assert coordinator.hass.states.values["switch.input"].state == "on"
    assert coordinator.hass.states.values["switch.output"].state == "on"
    assert manager._state("chain")["phase"] == "root"
    assert manager._state("chain")["terminal_test"]["state"] == "recovered"


async def test_terminal_tool_action_rejects_unsafe_start_and_can_be_cancelled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["fault"] = "latched"
    with pytest.raises(HomeAssistantError, match="non-faulted"):
        await manager.async_test_terminal("chain")
    state["fault"] = None

    entered = asyncio.Event()

    async def wait_forever(_data, _baseline):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(manager, "_wait_for_fresh_member", wait_forever)
    running = asyncio.create_task(manager.async_test_terminal("chain"))
    await entered.wait()
    await manager.async_test_terminal("chain")
    with pytest.raises(asyncio.CancelledError):
        await running
    assert manager._state("chain")["terminal_test"]["state"] == "aborted"
    assert coordinator.hass.states.values["switch.input"].state == "off"


async def test_terminal_tool_action_timeout_and_snapshot_validation() -> None:
    """Fresh evidence and confirmed starting actors are hard requirements."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    topology = manager._topology("chain")
    assert topology is not None

    coordinator.hass.states.values["switch.input"].state = "unknown"
    with pytest.raises(HomeAssistantError, match="no confirmed ON/OFF"):
        manager._terminal_test_snapshot(topology)
    coordinator.hass.states.values["switch.input"].state = "off"
    assert manager._reported_at(None) is None

    data = dict(topology["members"][0][1])
    data[CONF_LOAD_WAKE_TIMEOUT_S] = 0
    with pytest.raises(HomeAssistantError, match="fresh telemetry"):
        await manager._wait_for_fresh_member(data, now + timedelta(seconds=1))
    await manager._wait_for_fresh_member(data, None)

    terminal = {
        CONF_LOAD_POWER_ENTITY: "sensor.leaf_power",
        "power_w": 400.0,
        CONF_LOAD_WAKE_TIMEOUT_S: 0,
    }
    coordinator.hass.states.values["sensor.leaf_power"] = SimpleNamespace(
        state="0",
        attributes={},
        last_updated=now,
        last_reported=now,
    )
    with pytest.raises(HomeAssistantError, match="running power"):
        await manager._wait_for_terminal_proof(terminal, now)


@pytest.mark.parametrize(
    ("actor_results", "message"),
    [
        ([False], "charge gate"),
        ([True, False], "root input"),
        ([True, True, False], "output 1"),
        ([True, True, True, False], "terminal load"),
    ],
)
async def test_terminal_tool_action_reports_every_actor_boundary(
    monkeypatch: pytest.MonkeyPatch,
    actor_results: list[bool],
    message: str,
) -> None:
    """No failed make/break boundary may be skipped or reported successful."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    coordinator.entry.subentries["b1"].data[CONF_LOAD_WAKE_TIMEOUT_S] = 0
    manager = CascadeManager(coordinator)
    monkeypatch.setattr(manager, "_actor", AsyncMock(side_effect=actor_results))
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(
        manager, "_restore_terminal_test_snapshot", AsyncMock(return_value=True)
    )

    with pytest.raises(HomeAssistantError, match=message):
        await manager._run_terminal_test_locked("chain")


async def test_terminal_tool_action_restore_failure_faults_and_safe_offs(
    hass, monkeypatch: pytest.MonkeyPatch
) -> None:
    from custom_components.battery_manager import _register_services

    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    coordinator.cascade_manager = manager
    hass.data[DOMAIN] = {coordinator.entry.entry_id: coordinator}
    _register_services(hass)
    monkeypatch.setattr(manager, "_actor", AsyncMock(return_value=True))
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(cascade_manager_module.asyncio, "sleep", AsyncMock())
    monkeypatch.setattr(
        manager, "_restore_terminal_test_snapshot", AsyncMock(return_value=False)
    )
    fault = AsyncMock()
    safe_off = AsyncMock(return_value=True)
    monkeypatch.setattr(manager, "_fault", fault)
    monkeypatch.setattr(manager, "async_safe_off", safe_off)

    with pytest.raises(
        HomeAssistantError, match="Previous actor state could not be restored"
    ):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_TEST_CASCADE_TERMINAL,
            {"cascade_id": "chain"},
            blocking=True,
        )

    fault.assert_awaited_once_with("chain", "terminal_test_restore_failed")
    safe_off.assert_awaited_once_with("chain", "terminal test restore failure")
    assert manager._state("chain")["terminal_test"]["state"] == "failed"


async def test_terminal_tool_action_global_cancel_and_failed_recovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    entered = asyncio.Event()

    async def wait_forever(_data, _baseline):
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(manager, "_wait_for_fresh_member", wait_forever)
    running = asyncio.create_task(manager.async_test_terminal("chain"))
    await entered.wait()
    await manager.async_cancel_terminal_tests()
    assert running.cancelled()
    assert manager._state("chain")["terminal_test"]["state"] == "aborted"

    # No marker is an intentional no-op.
    await manager.async_recover_terminal_tests()
    manager._state("chain")["terminal_test_restore"] = {
        "actors": {},
        "phase": "idle",
        "source": None,
    }
    monkeypatch.setattr(
        manager, "_restore_terminal_test_snapshot", AsyncMock(return_value=False)
    )
    fault = AsyncMock()
    safe_off = AsyncMock(return_value=True)
    monkeypatch.setattr(manager, "_fault", fault)
    monkeypatch.setattr(manager, "async_safe_off", safe_off)

    await manager.async_recover_terminal_tests()

    fault.assert_awaited_once_with("chain", "terminal_test_recovery_failed")
    safe_off.assert_awaited_once_with("chain", "terminal test recovery")


async def test_terminal_tool_action_defensive_internal_contracts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Defensive impossible-at-service-boundary branches remain explicit."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    current = asyncio.current_task()
    assert current is not None
    manager._terminal_test_tasks["chain"] = current
    await manager.async_test_terminal("chain")
    manager._terminal_test_tasks.clear()

    monkeypatch.setattr(manager, "_topology", lambda _cascade_id: None)
    with pytest.raises(HomeAssistantError, match="topology is invalid"):
        await manager._run_terminal_test_locked("chain")


async def test_handover_power_edge_cases_and_fault_reset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 8, 23, 6)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")

    assert manager._power_proven("chain", now) is False
    state["source"] = "b1"
    coordinator.hass.states.values["sensor.output_power"].state = "unavailable"
    assert manager._power_proven("chain", now) is None
    coordinator.hass.states.values["sensor.output_power"].state = "5"
    assert manager._power_proven("chain", now) is None
    assert manager._power_proven("chain", now) is None
    power = coordinator.hass.states.values["sensor.output_power"]
    power.last_updated = now + timedelta(seconds=30)
    assert manager._power_proven("chain", now + timedelta(seconds=30)) is None
    power.last_updated = now + timedelta(seconds=61)
    assert manager._power_proven("chain", now + timedelta(seconds=61)) is False

    assert await manager._handover("chain", "b1")
    assert state["phase"] == "proving"
    assert state["source"] == "b1"

    state["hands_off"] = True
    state["fault"] = "demo"
    assert not await manager.async_set_enabled("chain", True)
    # A rejected activation is atomic: it must not silently clear hands-off.
    assert state["hands_off"]
    assert state["activation_blocked_reason"] == "fault"

    deleted = []
    monkeypatch.setattr(
        cascade_manager_module.ir,
        "async_delete_issue",
        lambda *args: deleted.append(args),
    )
    assert await manager.async_reset_fault("chain")
    assert state["fault"] is None
    assert not state["enabled"]
    assert deleted


def test_defensive_topology_wake_and_ownership_contracts() -> None:
    """Invalid stored references and ambiguous telemetry must fail closed; these
    branches are operational contracts for upgrades and temporarily unavailable
    HA entities, not unreachable coverage exceptions."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)

    assert manager._topology("b1") is None  # load is not a cascade
    chain = coordinator.entry.subentries["chain"]
    original_chain_data = dict(chain.data)
    chain.data = {
        CONF_CASCADE_MEMBER_IDS: ["missing"],
        CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
    }
    assert manager._topology("chain") is None
    # Even an invalid topology reserves every still-resolvable physical actor.
    chain.data = {
        CONF_CASCADE_MEMBER_IDS: ["b1", "missing"],
        CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
    }
    assert manager.actor_owner("switch.input") == "chain"
    assert manager.actor_owner("switch.leaf") == "chain"
    chain.data = {CONF_CASCADE_MEMBER_IDS: [], CONF_CASCADE_TERMINAL_LOAD_ID: "leaf"}
    assert manager._topology("chain") is None
    chain.data = original_chain_data
    topology = manager._topology("chain")
    assert topology is not None

    assert manager._recovery_deadline({"recovery_deadline": "not-a-date"}, None) is None
    state = manager._state("chain")
    state["wake_member_index"] = -1
    assert manager._member_woke("chain", topology) is False
    state["wake_member_index"] = 0
    coordinator.hass.states.values["sensor.soc"].state = "unavailable"
    coordinator.hass.states.values["sensor.input_power"].state = "unavailable"
    coordinator.hass.states.values["sensor.output_power"].state = "unavailable"
    assert manager._member_woke("chain", topology) is False

    _publish_soc(coordinator, "sensor.soc", "90", now)
    state.pop("wake_telemetry_reported_at", None)
    state.pop("wake_soc_reported_at", None)
    assert manager._member_woke("chain", topology) is True
    assert state["wake_evidence_entity"] == "sensor.soc"
    state["wake_telemetry_reported_at"] = object()
    assert manager._member_woke("chain", topology) is False

    cancelled = Mock()
    manager._wake_deadline_cancel["chain"] = cancelled
    manager._clear_wake_actor("chain")
    cancelled.assert_called_once_with()
    # Duplicate and malformed retry requests must not arm extra timers.
    manager._wake_deadline_cancel["chain"] = Mock()
    manager._schedule_wake_deadline_refresh("chain", now)
    assert len(manager._wake_deadline_cancel) == 1
    manager._wake_deadline_cancel.clear()
    state.pop("wake_deadline", None)
    manager._schedule_wake_deadline_refresh("chain", now)
    assert manager._wake_deadline_cancel == {}

    all_off = {
        "switch.input": False,
        "switch.gate": False,
        "switch.output": False,
        "switch.leaf": False,
    }
    assert manager._all_actors_off(topology)
    terminal_on = {**all_off, "switch.input": True, "switch.leaf": True}
    assert manager._is_ordered_wake_prefix(topology, terminal_on) is False
    gate_on = {**all_off, "switch.input": True, "switch.gate": True}
    assert manager._is_ordered_wake_prefix(topology, gate_on) is False

    # A two-member output gap (off followed by on) is never a safe wake prefix.
    second = SimpleNamespace(
        subentry_type=SUBENTRY_TYPE_LOAD,
        data={
            **coordinator.entry.subentries["b1"].data,
            CONF_LOAD_CONTROL_SWITCH: None,
            CONF_LOAD_CHARGE_ENABLE: "switch.gate2",
            CONF_LOAD_OUTPUT_SWITCH: "switch.output2",
        },
        title="B2",
    )
    coordinator.entry.subentries["b2"] = second
    coordinator.hass.states.values["switch.gate2"] = SimpleNamespace(
        state="off", attributes={}
    )
    coordinator.hass.states.values["switch.output2"] = SimpleNamespace(
        state="on", attributes={}
    )
    chain.data = {
        CONF_CASCADE_MEMBER_IDS: ["b1", "b2"],
        CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
    }
    topology2 = manager._topology("chain")
    assert topology2 is not None
    gap = {
        **all_off,
        "switch.input": True,
        "switch.gate2": False,
        "switch.output2": True,
    }
    assert manager._is_ordered_wake_prefix(topology2, gap) is False
    assert (
        manager._can_finish_aux(topology2, {**gap, "switch.gate": True}, "b1") is False
    )

    state["claims"] = {"switch.input": True}
    coordinator.hass.states.values["switch.input"].state = "unknown"
    assert manager._foreign_override("chain", topology2) is None
    coordinator.hass.states.values["switch.input"] = SimpleNamespace(
        state="off", attributes={"assumed_state": True}
    )
    assert manager._foreign_override("chain", topology2) is None
    state["enabled"] = False
    manager._adopt_shared_safe_off("chain", topology2, SimpleNamespace(flows=()))
    assert state["claims"] == {"switch.input": True}


async def test_actor_and_safe_off_failure_contracts(monkeypatch) -> None:
    """Every failed or unavailable actor boundary aborts the ordered transition;
    global safety touches active cascades but deliberately leaves manual ones."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    topology = manager._topology("chain")
    assert topology is not None

    assert await manager._actor("chain", None, True) is True

    topology_method = manager._topology
    fault = AsyncMock()
    monkeypatch.setattr(manager, "_fault", fault)
    monkeypatch.setattr(manager, "_topology", lambda _cid: None)
    assert await manager.async_safe_off("missing", "test") is False
    fault.assert_awaited_with("missing", "invalid_topology")

    monkeypatch.setattr(manager, "_topology", topology_method)
    actor = AsyncMock(return_value=False)
    monkeypatch.setattr(manager, "_actor", actor)
    fault.reset_mock()
    assert await manager.async_safe_off("chain", "actor failure") is False
    fault.assert_awaited_with("chain", "safe_off_failed:actor failure")

    state = manager._state("chain")
    state.update(fault="latched", fault_safe_off_complete=True)
    assert await manager.async_safety_off("chain", "global") is True
    state.update(fault=None, fault_safe_off_complete=False, enabled=False)
    assert await manager.async_safety_off("chain", "global") is True

    state["enabled"] = True
    safety = AsyncMock(return_value=True)
    monkeypatch.setattr(manager, "async_safety_off", safety)
    await manager.async_safety_off_active("floor guard", now)
    safety.assert_awaited_once_with("chain", "floor guard", now)


async def test_ordered_transition_substeps_abort_on_first_failed_actor(
    monkeypatch,
) -> None:
    """Wake, Root, finish and handover routines must never continue past an
    unconfirmed actor, preserving make-before-break under device failures."""
    now = datetime(2026, 9, 4, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    topology = manager._topology("chain")
    assert topology is not None
    root_plan = _root_plan(now)

    topology_method = manager._topology
    monkeypatch.setattr(manager, "_topology", lambda _cid: None)
    assert await manager._finish_wake("chain", "b1") is False
    assert await manager._handover("chain", "b1") is False
    fault = AsyncMock()
    monkeypatch.setattr(manager, "_fault", fault)
    assert await manager._wake("chain", "b1", now) is False
    fault.assert_awaited_with("chain", "invalid_topology")
    assert await manager._apply_root("chain", SimpleNamespace(flows=()), now) is False

    monkeypatch.setattr(manager, "_topology", topology_method)
    monkeypatch.setattr(manager, "_actor", AsyncMock(return_value=False))
    assert await manager._finish_wake("chain", "b1") is False
    assert await manager._wake("chain", "b1", now) is False
    assert (
        await manager._resume_aux_after_restart("chain", topology, "b1", now) is False
    )
    assert await manager._finish_root("chain", topology, root_plan) is False
    assert await manager._apply_root("chain", root_plan, now) is False
    assert await manager._handover("chain", "b1") is False

    # Later failures are equally terminal: terminal enable and Root power-on
    # may not be skipped after earlier actors succeeded.
    monkeypatch.setattr(manager, "_actor", AsyncMock(side_effect=[True, False]))
    assert (
        await manager._resume_aux_after_restart("chain", topology, "b1", now) is False
    )
    monkeypatch.setattr(manager, "_actor", AsyncMock(side_effect=[True, False]))
    assert await manager._finish_root("chain", topology, root_plan) is False
    monkeypatch.setattr(manager, "_actor", AsyncMock(side_effect=[True, False]))
    assert await manager._wake("chain", "b1", now) is False

    state = manager._state("chain")
    state.update(
        wake_member_index=0,
        wake_deadline="invalid",
        wake_mode="unsupported",
    )
    monkeypatch.setattr(manager, "_member_woke", Mock(return_value=True))
    assert (
        await manager._continue_member_wake("chain", topology, root_plan, now) is False
    )


@pytest.mark.parametrize("removed", ["leaf", "b1", "chain"])
async def test_removed_topology_stops_persisted_actors_after_reload(
    removed, monkeypatch
):
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    now = datetime(2026, 9, 5, 8)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    await manager.async_reconcile_topologies()
    snapshot = manager.persistent_state_snapshot()
    for entity in ("switch.input", "switch.gate", "switch.output", "switch.leaf"):
        coordinator.hass.states.values[entity].state = "on"
    del coordinator.entry.subentries[removed]
    coordinator._cascade_state = snapshot
    manager = CascadeManager(coordinator)
    await manager.async_apply(
        SystemConfig(), SimpleNamespace(cascade_plans=()), (), now
    )
    assert coordinator.calls == [
        ("switch.leaf", False),
        ("switch.gate", False),
        ("switch.output", False),
        ("switch.input", False),
    ]
    assert manager._state("chain")["fault_safe_off_complete"]


async def test_missing_legacy_terminal_still_stops_surviving_output(monkeypatch):
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    now = datetime(2026, 9, 5, 8)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    coordinator.hass.states.values["switch.output"].state = "on"
    del coordinator.entry.subentries["leaf"]
    await manager.async_apply(
        SystemConfig(), SimpleNamespace(cascade_plans=()), (), now
    )
    assert coordinator.hass.states.get("switch.output").state == "off"
    assert manager._state("chain")["fault"] == "invalid_topology"


async def test_equal_power_publications_prove_output_and_schedule_refresh(monkeypatch):
    now = datetime(2026, 9, 5, 8)
    coordinator = _Coordinator(now)
    coordinator.hass.loop = object()
    coordinator.async_request_refresh = AsyncMock()
    manager = CascadeManager(coordinator)
    manager._state("chain").update(enabled=True, source="b1", phase="proving")
    timer = Mock(return_value=Mock())
    monkeypatch.setattr(cascade_manager_module, "async_call_later", timer)
    assert manager._power_proven("chain", now) is None
    assert timer.call_args.args[1] == 60
    await timer.call_args.args[2](now + timedelta(seconds=60))
    coordinator.async_request_refresh.assert_awaited_once()
    power = coordinator.hass.states.get("sensor.output_power")
    power.last_reported = now + timedelta(seconds=60)
    assert power.last_updated == now
    assert manager._power_proven("chain", now + timedelta(seconds=60)) is True
    manager.cleanup()


@pytest.mark.parametrize("reading", ["unavailable", "300"])
async def test_power_proof_timeout_stops_terminal_without_fresh_feedback(
    reading, monkeypatch
):
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    now = datetime(2026, 9, 5, 8)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, phase="proving", source="b1")
    coordinator.hass.states.values["switch.output"].state = "on"
    coordinator.hass.states.values["switch.leaf"].state = "on"
    coordinator.hass.states.values["sensor.output_power"].state = reading
    states = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))
    await manager._apply_one("chain", _aux_plan(now), states, now)
    await manager._apply_one(
        "chain", _aux_plan(now), states, now + timedelta(seconds=180)
    )
    assert state["phase"] != "proving"
    assert coordinator.hass.states.get("switch.leaf").state == "off"
    assert coordinator.hass.states.get("switch.output").state == "off"


async def test_real_unknown_soc_payload_cannot_draw_fabricated_charge(hass):
    import json
    import subprocess
    from pathlib import Path

    from custom_components.battery_manager.core.series import build_slots

    now = datetime(2026, 9, 5, 8, tzinfo=UTC)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    config = SystemConfig(
        loads=(
            SurplusLoad("b1", "B1", 300, 0, 30, 30, True, 2000, 90, True),
            SurplusLoad("leaf", "Leaf", 300, 0, 30, 30, False),
        ),
        cascades=(LoadCascade("chain", (CascadeMember("b1", 20, 50),), "leaf"),),
    )
    inputs = build_slots(
        config,
        now,
        50,
        [0],
        load_states=(
            SurplusLoadState(
                "b1", soc_percent=None, soc_source="missing", available=False
            ),
            SurplusLoadState("leaf", available=False),
        ),
    )
    result = plan(config, inputs)
    payload = manager.payload(result, config, inputs.slots)["chain"]
    assert payload["member_details"][0]["soc_percent"] is None
    script = Path(__file__).parents[1] / "frontend" / "backend-contract.mjs"
    rendered = await hass.async_add_executor_job(
        lambda: subprocess.run(
            ["node", str(script)],
            input=json.dumps({"cascade": payload}),
            text=True,
            capture_output=True,
            check=False,
        )
    )
    assert rendered.returncode == 0, rendered.stderr


def test_cascade_fault_entity_reports_configuration_cleanup_failure():
    from custom_components.battery_manager.binary_sensor import CascadeFaultSensor

    coordinator = SimpleNamespace(
        data={
            "cascade_plans": {
                "chain": {
                    "fault": "invalid_topology",
                    "fault_detail": {"entity_id": "switch.leaf"},
                    "hands_off": False,
                }
            }
        }
    )
    entity = SimpleNamespace(coordinator=coordinator, _subentry_id="chain")
    assert CascadeFaultSensor.is_on.fget(entity) is True
    attributes = CascadeFaultSensor.extra_state_attributes.fget(entity)
    assert attributes["reason"] == "invalid_topology"
    assert attributes["detail"] == {"entity_id": "switch.leaf"}
    coordinator.data = None
    assert CascadeFaultSensor.is_on.fget(entity) is False


async def test_failed_topology_cleanup_retains_old_actor_ownership_for_retry(
    monkeypatch,
):
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    now = datetime(2026, 9, 5, 8)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    await manager.async_reconcile_topologies()
    coordinator.hass.states.values["switch.leaf"].state = "on"
    del coordinator.entry.subentries["leaf"]
    original = coordinator._switch_entity

    async def fail_terminal(entity, turn_on, **kwargs):
        if entity == "switch.leaf":
            return False
        return await original(entity, turn_on, **kwargs)

    monkeypatch.setattr(coordinator, "_switch_entity", fail_terminal)
    await manager.async_reconcile_topologies()
    assert manager.actor_owner("switch.leaf") == "chain"
    assert coordinator.hass.states.get("switch.leaf").state == "on"
    assert (
        manager._state("chain")["actor_topology"]["terminal"][CONF_LOAD_CONTROL_SWITCH]
        == "switch.leaf"
    )
    monkeypatch.setattr(coordinator, "_switch_entity", original)
    await manager.async_reconcile_topologies()
    assert coordinator.hass.states.get("switch.leaf").state == "off"
    assert manager._state("chain")["fault_safe_off_complete"]
    assert not manager._state("chain")["enabled"]
    count = len(coordinator.calls)
    await manager.async_reconcile_topologies()
    assert len(coordinator.calls) == count


async def test_shutdown_cancels_unavailable_actor_without_persisting_fault() -> None:
    """Bad 05 September: stop a pending confirmation before device teardown."""
    now = datetime(2026, 9, 5, 11, 47, 50, tzinfo=UTC)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, claims={"switch.input": True})
    coordinator.hass.states.get("switch.input").state = "unavailable"
    entered = asyncio.Event()

    async def pending(*args, **kwargs):
        entered.set()
        await asyncio.Future()

    coordinator._switch_entity = pending
    idle = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)
    task = asyncio.create_task(manager._apply_one("chain", idle, (), now))
    await entered.wait()
    coordinator._actuation_shutdown = True
    await manager.async_shutdown()
    assert task.cancelled()
    assert state["enabled"] is True
    assert state["fault"] is None
    assert state["claims"]["switch.input"] is True
    manager.normalize_restored_state()
    assert state["restart_reconcile_pending"] is True
    await manager._apply_one("chain", idle, (), now)
    with pytest.raises(asyncio.CancelledError):
        await manager._actor("chain", "switch.input", True)
    with pytest.raises(asyncio.CancelledError):
        await manager._fault("chain", "safe_off_failed:test")
    assert state["fault"] is None


@pytest.mark.parametrize("restart", [False, True])
async def test_root_minimum_off_survives_replans_and_restart(freezer, restart) -> None:
    """Bad 05 September: a 20-second replan must not bypass a five-minute pause."""
    now = datetime(2026, 9, 5, 10, tzinfo=UTC)
    freezer.move_to(now)
    coordinator = _Coordinator(now)
    coordinator.entry.subentries["b1"].data.update(min_runtime_min=5, min_off_min=5)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        enabled=True, phase="root", claims={"switch.input": True, "switch.gate": True}
    )
    for actor in ("switch.input", "switch.gate"):
        coordinator.hass.states.get(actor).state = "on"
    live = (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf"))
    idle = SimpleNamespace(flows=(CascadeSlotFlow(),), recovery_deadline=None)
    # Plan withdrawal stays immediate, even inside the configured minimum run.
    await manager._apply_one("chain", idle, live, now)
    assert coordinator.calls == [("switch.gate", False), ("switch.input", False)]
    original = dict(state["actor_off_since"])
    if restart:
        manager = CascadeManager(coordinator)
        manager.normalize_restored_state()
    coordinator.calls.clear()
    for seconds in (20, 299):
        freezer.move_to(now + timedelta(seconds=seconds))
        await manager._apply_one(
            "chain", _root_plan(now), live, now + timedelta(seconds=seconds)
        )
        assert coordinator.calls == []
        assert state["fault"] is None
        assert state["actor_off_since"] == original
    freezer.move_to(now + timedelta(seconds=300))
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=300)
    )
    assert coordinator.calls == [("switch.input", True)]
    assert state["phase"] == "waking_members"


async def test_direct_terminal_minimum_off_blocks_aux_before_root_wake(freezer) -> None:
    """A terminal without its own switch is protected by the final AC output."""
    now = datetime(2026, 9, 5, 12, tzinfo=UTC)
    freezer.move_to(now)
    coordinator = _Coordinator(now)
    coordinator.entry.subentries["leaf"].data = {"min_off_min": 15}
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, claims={"switch.output": True})
    coordinator.hass.states.get("switch.output").state = "on"
    await manager.async_safe_off("chain", "plan withdrawn")
    coordinator.calls.clear()
    live = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))
    freezer.move_to(now + timedelta(minutes=14))
    await manager._apply_one("chain", _aux_plan(now), live, now + timedelta(minutes=14))
    assert coordinator.calls == []
    assert state["fault"] is None
    freezer.move_to(now + timedelta(minutes=15))
    await manager._apply_one("chain", _aux_plan(now), live, now + timedelta(minutes=15))
    assert coordinator.calls == [("switch.input", True)]


def test_cascade_learning_uses_owned_isolated_charge_path() -> None:
    """Compatibility OFF must not suppress learning; passthrough must not train it."""
    coordinator = _Coordinator(datetime(2026, 9, 5, tzinfo=UTC))
    manager = coordinator.cascade_manager = CascadeManager(coordinator)
    coordinator._load_charging_active = {"b1": False, "leaf": False}
    state = manager._state("chain")
    state.update(enabled=True, claims={"switch.input": True, "switch.gate": True})
    for actor in ("switch.input", "switch.gate"):
        coordinator.hass.states.get(actor).state = "on"
    assert BatteryManagerCoordinator._bm_load_active(coordinator, "b1") is True
    assert manager.load_is_active("leaf") is False
    coordinator.hass.states.get("switch.gate").state = "off"
    assert manager.load_is_active("b1") is False
    coordinator.hass.states.get("switch.gate").state = "on"
    coordinator.hass.states.get("switch.output").state = "on"
    assert manager.load_is_active("b1") is False  # total input includes downstream
    state["claims"].update({"switch.output": True, "switch.leaf": True})
    coordinator.hass.states.get("switch.leaf").state = "on"
    assert BatteryManagerCoordinator._bm_load_active(coordinator, "leaf") is True
    state["enabled"] = False
    assert manager.load_is_active("leaf") is False
    state["enabled"] = True
    coordinator.entry.subentries["leaf"].data = {}
    assert manager.load_is_active("leaf") is True
    assert manager.load_is_active("missing") is False


async def test_real_subentry_topology_is_serializable_and_stable_after_restore(
    monkeypatch,
):
    """Live 0.36.2: HA mappingproxy data must survive snapshot and JSON restore."""
    import json
    from types import MappingProxyType

    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    coordinator = _Coordinator(datetime(2026, 9, 5, tzinfo=UTC))
    for sid, sub in tuple(coordinator.entry.subentries.items()):
        coordinator.entry.subentries[sid] = ConfigSubentry(
            data=MappingProxyType(sub.data),
            subentry_type=sub.subentry_type,
            title=sub.title,
            unique_id=None,
            subentry_id=sid,
        )
    assert isinstance(coordinator.entry.subentries["b1"].data, MappingProxyType)
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    await manager.async_reconcile_topologies()
    snapshot = manager.persistent_state_snapshot()
    assert (
        snapshot["chain"]["actor_topology"]["members"][0][1][CONF_LOAD_CONTROL_SWITCH]
        == "switch.input"
    )
    coordinator._cascade_state = json.loads(json.dumps(snapshot))
    manager = CascadeManager(coordinator)
    flushes = coordinator.flushed
    await manager.async_reconcile_topologies()
    assert coordinator.flushed == flushes
    assert coordinator.calls == []
    # A later removal still uses the independently saved physical actor path.
    coordinator.hass.states.get("switch.leaf").state = "on"
    del coordinator.entry.subentries["chain"]
    await manager.async_reconcile_topologies()
    assert coordinator.calls == [("switch.leaf", False)]
    assert "actor_topology" not in manager._state("chain")


def test_activity_intervals_preserve_partial_charge_aux_and_transition_times():
    now = datetime(2026, 9, 6, 8, tzinfo=UTC)
    cascade = LoadCascade(
        "chain", (CascadeMember("b1", 20, 50), CascadeMember("b2", 20, 50)), "leaf"
    )
    slots = (HourSlot(0, now, 1.0, 8, 0.0, 0.0, 0.0),)
    flows = (
        CascadeSlotFlow(
            member_flows=(
                CascadeMemberFlow("b1", 50, 50),
                CascadeMemberFlow(
                    "b2", 50, 60, own_charge_input_wh=100, charge_hours=0.25
                ),
            ),
            segments=(
                CascadeSourceSegment(0, 0.5, 0.1, "aux", "b1", False, 0, 0.1),
                CascadeSourceSegment(0, 0.6, 0.4, "aux", "b1", False, 120),
            ),
        ),
    )
    intervals = CascadeManager._activity_intervals(
        cascade, SimpleNamespace(flows=flows), slots
    )

    def periods(kind, load_id):
        return [
            (item["start"], item["end"])
            for item in intervals
            if item["kind"] == kind and item["load_id"] == load_id
        ]

    def stamp(minutes):
        return (now + timedelta(minutes=minutes)).isoformat()

    assert periods("charge", "b2") == [(stamp(0), stamp(15))]
    assert periods("discharge", "b1") == [(stamp(36), stamp(60))]
    assert periods("terminal", "leaf") == [(stamp(36), stamp(60))]
    assert periods("transition", "b1") == [(stamp(30), stamp(36))]
    assert periods("output", "b1") == [(stamp(0), stamp(15)), (stamp(36), stamp(60))]
    assert periods("output", "b2") == [(stamp(36), stamp(60))]
    assert all(item["exact"] for item in intervals)
    assert CascadeManager._activity_intervals(cascade, None, slots) == []
    legacy = SimpleNamespace(
        flows=(
            CascadeSlotFlow(
                member_flows=(CascadeMemberFlow("b1", 50, 60, own_charge_input_wh=10),)
            ),
        )
    )
    assert (
        CascadeManager._activity_intervals(cascade, legacy, slots)[0]["exact"] is False
    )


def _root_transition_case(now, count, mask):
    """Independent physical fixture: bit N denotes the terminal, lower bits charging."""
    coordinator = _LiveIncidentCoordinator(now)
    for index in range(3, count + 1):
        load_id = f"b{index}"
        coordinator.entry.subentries[load_id] = SimpleNamespace(
            title=load_id,
            subentry_type=SUBENTRY_TYPE_LOAD,
            data={
                CONF_LOAD_SOC_ENTITY: f"sensor.{load_id}_soc",
                CONF_LOAD_CHARGE_ENABLE: f"input_boolean.charge_{load_id}",
                CONF_LOAD_OUTPUT_SWITCH: f"switch.{load_id}_output",
                CONF_LOAD_OUTPUT_POWER_ENTITY: f"sensor.{load_id}_output_power",
                CONF_LOAD_POWER_ENTITY: f"sensor.{load_id}_input_power",
            },
        )
        for entity, value in [
            (f"sensor.{load_id}_soc", "50"),
            (f"sensor.{load_id}_input_power", "0"),
            (f"sensor.{load_id}_output_power", "0"),
            (f"switch.{load_id}_output", "off"),
            (f"input_boolean.charge_{load_id}", "off"),
        ]:
            coordinator.hass.states.values[entity] = SimpleNamespace(
                state=value, attributes={}, last_updated=now, last_reported=now
            )
    coordinator.entry.subentries["chain"].data[CONF_CASCADE_MEMBER_IDS] = [
        f"b{i}" for i in range(1, count + 1)
    ]
    for i in range(1, count + 1):
        coordinator.entry.subentries[f"b{i}"].data["min_off_min"] = 5
    coordinator.entry.subentries["leaf"].data["min_off_min"] = 15
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, phase="root" if mask else "idle")
    expected = _root_transition_vector(count, mask)
    for actor, on in expected.items():
        coordinator.hass.states.get(actor).state = "on" if on else "off"
    state["claims"] = dict(expected)
    state["actor_off_since"] = {
        actor: (now - timedelta(minutes=20)).isoformat()
        for actor, on in expected.items()
        if not on
    }
    return coordinator, manager


def _root_transition_vector(count, mask):
    # A load needs every output physically before it, never its own output.
    terminal = bool(mask & (1 << count))
    result = {"switch.bad_waschmaschine": bool(mask)}
    for i in range(count):
        result[f"input_boolean.charge_b{i + 1}"] = bool(mask & (1 << i))
        result[f"switch.b{i + 1}_output"] = terminal or any(
            mask & (1 << j) for j in range(i + 1, count)
        )
    return result


def _root_transition_plan(now, count, mask):
    terminal = bool(mask & (1 << count))
    charges = [bool(mask & (1 << i)) for i in range(count)]
    return SimpleNamespace(
        flows=(
            CascadeSlotFlow(
                root_input_wh=300 * (sum(charges) + terminal),
                member_flows=tuple(
                    CascadeMemberFlow(
                        f"b{i + 1}",
                        50,
                        60 if charging else 50,
                        own_charge_input_wh=300 if charging else 0,
                    )
                    for i, charging in enumerate(charges)
                ),
                segments=(CascadeSourceSegment(0, 0, 1, "direct_pv", None, True, 300),)
                if terminal
                else (),
            ),
        ),
        recovery_deadline=now + timedelta(hours=6),
        provisional_live_soc_required=False,
    )


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize(
    "count,before,after",
    [
        (n, a, b)
        for n in (2, 3)
        for a in range(1 << (n + 1))
        for b in range(1 << (n + 1))
    ],
)
async def test_root_transition_matrix_preserves_retained_actors(
    freezer, count, before, after, restart
):
    """Every Root consumer combination converges without OFF/ON of retained loads."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, count, before)
    if restart:
        manager.normalize_restored_state()
    live = tuple(
        SurplusLoadState(f"b{i + 1}", soc_percent=50) for i in range(count)
    ) + (SurplusLoadState("leaf"),)
    target = _root_transition_plan(now, count, after)
    await manager._apply_one("chain", target, live, now)
    for step in range(1, count + 2):
        if manager._state("chain")["phase"] != "waking_members":
            break
        instant = now + timedelta(seconds=step)
        freezer.move_to(instant)
        for i in range(count):
            _publish_soc(c, f"sensor.b{i + 1}_soc", "50", instant)
        await manager._apply_one("chain", target, live, instant)
    expected = _root_transition_vector(count, after)
    assert {actor: c._entity_is_on(actor) for actor in expected} == expected
    assert manager._state("chain")["fault"] is None
    assert manager._state("chain")["enabled"] is True
    old = _root_transition_vector(count, before)
    assert all(not (old[actor] and expected[actor] and not on) for actor, on in c.calls)
    assert len(c.calls) == len({actor for actor, _ in c.calls})
    # Every output being removed is confirmed before its upstream output.
    off_outputs = [
        actor for actor, on in c.calls if not on and actor.endswith("_output")
    ]
    assert off_outputs == sorted(off_outputs, reverse=True)


@pytest.mark.parametrize(
    ("after", "off_actors"),
    [
        pytest.param(14, ("input_boolean.charge_b1",), id="one-gate"),
        pytest.param(
            2,
            (
                "input_boolean.charge_b1",
                "input_boolean.charge_b3",
                "switch.b3_output",
                "switch.b2_output",
            ),
            id="terminal-withdrawn",
        ),
        pytest.param(
            0,
            (
                "input_boolean.charge_b1",
                "input_boolean.charge_b2",
                "input_boolean.charge_b3",
                "switch.b3_output",
                "switch.b2_output",
                "switch.b1_output",
                "switch.bad_waschmaschine",
            ),
            id="no-consumer",
        ),
    ],
)
async def test_root_withdrawal_keeps_only_the_confirmed_supply_path(
    freezer, after, off_actors
):
    """A smaller Root plan withdraws gates before their outputs."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    count = 3
    all_on = 15
    c, manager = _root_transition_case(now, count, all_on)
    all_actors = _root_transition_vector(count, all_on)
    live = (
        SurplusLoadState("b1", soc_percent=50),
        SurplusLoadState("b2", soc_percent=50),
        SurplusLoadState("b3", soc_percent=50),
        SurplusLoadState("leaf"),
    )

    await manager._apply_one(
        "chain", _root_transition_plan(now, count, after), live, now
    )

    assert c.calls == [(actor, False) for actor in off_actors]
    assert {actor for actor in all_actors if c._entity_is_on(actor)} == (
        set(all_actors) - set(off_actors)
    )
    state = manager._state("chain")
    assert set(state["actor_off_since"]) == set(off_actors)
    assert state["phase"] == ("root" if after else "idle")
    assert state["enabled"] is True
    assert state["fault"] is None


async def test_waiting_charge_does_not_stop_retained_root_consumers(freezer):
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 2, 5)  # B1 charging + terminal.
    state = manager._state("chain")
    state["actor_off_since"]["input_boolean.charge_b2"] = now.isoformat()
    live = (
        SurplusLoadState("b1", soc_percent=50),
        SurplusLoadState("b2", soc_percent=50),
        SurplusLoadState("leaf"),
    )
    for seconds in (0, 299):
        freezer.move_to(now + timedelta(seconds=seconds))
        await manager._apply_one(
            "chain",
            _root_transition_plan(now, 2, 7),
            live,
            now + timedelta(seconds=seconds),
        )
        assert c.calls == []
        assert state["phase"] == "root"
    freezer.move_to(now + timedelta(seconds=300))
    await manager._apply_one(
        "chain", _root_transition_plan(now, 2, 7), live, now + timedelta(seconds=300)
    )
    assert c.calls == [("input_boolean.charge_b2", True)]
    assert state["fault"] is None


async def test_blocked_upstream_removes_dependents_but_keeps_own_charge(freezer):
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 2, 1)
    manager._state("chain")["actor_off_since"]["switch.b1_output"] = now.isoformat()
    live = (
        SurplusLoadState("b1", soc_percent=50),
        SurplusLoadState("b2", soc_percent=50),
        SurplusLoadState("leaf"),
    )
    await manager._apply_one("chain", _root_transition_plan(now, 2, 7), live, now)
    assert c.calls == []
    assert c._entity_is_on("input_boolean.charge_b1")
    assert not c._entity_is_on("input_boolean.charge_b2")
    assert not c._entity_is_on("switch.b2_output")


@pytest.mark.parametrize("reason", ["target", "telemetry"])
async def test_failed_stop_retains_fault_phase(monkeypatch, reason):
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    c = _Coordinator(now)
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(
        enabled=True, phase="running", source="b1", episode_day=now.date().isoformat()
    )
    c.hass.states.get("switch.output").state = "on"
    monkeypatch.setattr(
        cascade_manager_module.ir, "async_create_issue", lambda *a, **kw: None
    )
    c._switch_entity = AsyncMock(return_value=False)
    if reason == "telemetry":
        c.hass.states.get("sensor.output_power").state = "unavailable"
        manager._telemetry_unknown_since["chain"] = now - timedelta(minutes=11)
    await manager._apply_one(
        "chain",
        _aux_plan(now),
        (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
        now,
    )
    assert state["phase"] == "fault"
    assert state["enabled"] is False
    assert state["fault"].startswith("safe_off_failed:")
    assert state["fault_detail"]["entity_id"] == "switch.output"


async def test_late_off_confirmation_is_adopted_at_end_of_break(monkeypatch, freezer):
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c = _Coordinator(now)
    manager = CascadeManager(c)
    state = manager._state("chain")
    for actor in ("switch.input", "switch.output"):
        c.hass.states.get(actor).state = "on"
        state["claims"][actor] = True
    real_actor = manager._actor

    async def late_off(cid, actor, on):
        if actor == "switch.output" and c._entity_is_on(actor):
            state["last_actor_error"] = {
                "entity_id": actor,
                "kind": "confirmation_timeout",
                "target_state": "off",
                "observed_state": "on",
            }
            return False
        if actor == "switch.input":
            c.hass.states.get("switch.output").state = "off"
        return await real_actor(cid, actor, on)

    monkeypatch.setattr(manager, "_actor", late_off)
    assert await manager.async_safe_off("chain", "test")
    assert state["fault"] is None
    assert state["claims"]["switch.output"] is False
    assert "switch.output" in state["actor_off_since"]
    assert c.calls == [("switch.input", False)]


async def test_adopted_shared_off_preserves_minimum_off_clock(freezer):
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c = _Coordinator(now, shared_input=True)
    c.entry.subentries["b1"].data["min_off_min"] = 5
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, phase="root", claims={"switch.input": True})
    c.hass.states.get("switch.input").last_changed = now
    idle = SimpleNamespace(flows=(), recovery_deadline=None)
    live = (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf"))
    await manager._apply_one("chain", idle, live, now)
    stamp = state["actor_off_since"]["switch.input"]
    freezer.move_to(now + timedelta(seconds=20))
    await manager._apply_one(
        "chain", _root_plan(now), live, now + timedelta(seconds=20)
    )
    assert c.calls == []
    assert state["actor_off_since"]["switch.input"] == stamp
    assert not state["hands_off"]


async def test_waiting_charge_does_not_energise_unused_output(freezer):
    """A blocked new charge is no permission to power its otherwise idle supply."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 2, 1)
    manager._state("chain")["actor_off_since"]["input_boolean.charge_b2"] = (
        now.isoformat()
    )
    await manager._apply_one(
        "chain",
        _root_transition_plan(now, 2, 3),
        (
            SurplusLoadState("b1", soc_percent=50),
            SurplusLoadState("b2", soc_percent=50),
            SurplusLoadState("leaf"),
        ),
        now,
    )
    assert c.calls == []
    assert manager._state("chain")["phase"] == "root"
    assert not c._entity_is_on("switch.b1_output")


@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("source", ["b1", "b2"])
@pytest.mark.parametrize("mask", [4, 7])
async def test_aux_to_root_preserves_still_needed_outputs(
    freezer, restart, source, mask
):
    """Changing supply must not stop the terminal or start its 15-minute OFF dwell."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 2, 4)
    state = manager._state("chain")
    old = _root_transition_vector(2, 4)
    old["switch.bad_waschmaschine"] = False
    old["switch.b1_output"] = source == "b1"
    for actor, on in old.items():
        c.hass.states.get(actor).state = "on" if on else "off"
        if not on:
            state["actor_off_since"][actor] = (now - timedelta(minutes=20)).isoformat()
    state.update(
        phase="running",
        source=source,
        claims=old.copy(),
        episode_day=now.date().isoformat(),
    )
    manager._aux_tick["chain"] = (now - timedelta(seconds=30), 300)
    if restart:
        manager.normalize_restored_state()
    target = _root_transition_plan(now, 2, mask)
    live = (
        SurplusLoadState("b1", soc_percent=50),
        SurplusLoadState("b2", soc_percent=50),
        SurplusLoadState("leaf"),
    )
    await manager._apply_one("chain", target, live, now)
    assert state["source"] is None
    assert "chain" not in manager._aux_tick
    for seconds in (1, 2):
        instant = now + timedelta(seconds=seconds)
        freezer.move_to(instant)
        for i in (1, 2):
            _publish_soc(c, f"sensor.b{i}_soc", "50", instant)
        await manager._apply_one("chain", target, live, instant)
    expected = _root_transition_vector(2, mask)
    assert {actor: c._entity_is_on(actor) for actor in expected} == expected
    assert not any(not on and old[actor] for actor, on in c.calls)
    assert "switch.b2_output" not in state["actor_off_since"]
    assert state["phase"] == "root"
    assert state["fault"] is None


async def test_aux_to_root_respects_blocked_input(freezer):
    """Withdrawing Aux cannot override Root dwell to keep a terminal running."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 2, 4)
    state = manager._state("chain")
    c.hass.states.get("switch.bad_waschmaschine").state = "off"
    state["claims"]["switch.bad_waschmaschine"] = False
    state["actor_off_since"]["switch.bad_waschmaschine"] = now.isoformat()
    state.update(phase="running", source="b1", episode_day=now.date().isoformat())
    await manager._apply_one(
        "chain",
        _root_transition_plan(now, 2, 4),
        (
            SurplusLoadState("b1", soc_percent=50),
            SurplusLoadState("b2", soc_percent=50),
            SurplusLoadState("leaf"),
        ),
        now,
    )
    assert c.calls == [("switch.b2_output", False), ("switch.b1_output", False)]
    assert state["phase"] == "idle"
    assert state["fault"] is None


async def test_root_to_aux_keeps_terminal_powered(freezer):
    """Ordered Aux preparation withdraws charging but retains the existing outputs."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 2, 7)
    live = (
        SurplusLoadState("b1", soc_percent=90),
        SurplusLoadState("b2", soc_percent=90),
        SurplusLoadState("leaf"),
    )
    target = _aux_plan(now)
    await manager._apply_one("chain", target, live, now)
    for seconds in (1, 2):
        instant = now + timedelta(seconds=seconds)
        freezer.move_to(instant)
        for i in (1, 2):
            _publish_soc(c, f"sensor.b{i}_soc", "90", instant)
        await manager._apply_one("chain", target, live, instant)
    assert c.calls == [
        ("input_boolean.charge_b1", False),
        ("input_boolean.charge_b2", False),
        ("switch.bad_waschmaschine", False),
    ]
    assert manager._state("chain")["phase"] == "proving"
    assert c._entity_is_on("switch.b1_output")
    assert c._entity_is_on("switch.b2_output")


async def test_handover_checks_all_dwell_before_mutating(freezer):
    """A blocked final output rejects even the direct handover before a write."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 2, 2)
    manager._state("chain")["actor_off_since"]["switch.b2_output"] = now.isoformat()
    with pytest.raises(cascade_manager_module._MinimumOffPending):
        await manager._handover("chain", "b2", now)
    assert c.calls == []
    assert c._entity_is_on("switch.b1_output")


async def test_awake_handover_gap_does_not_skip_sleeping_downstream_member(freezer):
    """Fresh B2 telemetry cannot prove B3 is awake behind B2's OFF output."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c, manager = _root_transition_case(now, 3, 0)
    state = manager._state("chain")
    state.update(phase="running", source="b1")
    c.hass.states.get("switch.b1_output").state = "on"
    state["claims"]["switch.b1_output"] = True
    assert await manager._handover("chain", "b2", now)
    assert c.calls == []
    assert state["wake_member_index"] == 1
    instant = now + timedelta(seconds=1)
    freezer.move_to(instant)
    _publish_soc(c, "sensor.b2_soc", "50", instant)
    target = _aux_plan(now)
    assert await manager._continue_member_wake(
        "chain", manager._topology("chain"), target, instant
    )
    assert c.calls == [("switch.b2_output", True)]
    assert state["wake_member_index"] == 2
    assert not c._entity_is_on("switch.b3_output")
    instant += timedelta(seconds=1)
    freezer.move_to(instant)
    _publish_soc(c, "sensor.b3_soc", "50", instant)
    assert await manager._continue_member_wake(
        "chain", manager._topology("chain"), target, instant
    )
    assert c.calls == [
        ("switch.b2_output", True),
        ("switch.b3_output", True),
        ("switch.b1_output", False),
    ]
    assert state["phase"] == "proving"
    assert state["source"] == "b2"


async def test_stopped_aux_does_not_count_energy_during_pause(freezer):
    """The first sample of a later episode must not integrate a stopped interval."""
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    freezer.move_to(now)
    c = _Coordinator(now)
    manager = CascadeManager(c)
    state = manager._state("chain")
    live = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))
    for actor in ("switch.output", "switch.leaf"):
        c.hass.states.get(actor).state = "on"
    state.update(
        enabled=True, phase="running", source="b1", episode_day=now.date().isoformat()
    )
    await manager._apply_one("chain", _aux_plan(now), live, now)
    assert state["aux_today_wh"] == 0
    assert await manager.async_safe_off("chain", "episode completed")
    later = now + timedelta(minutes=5)
    freezer.move_to(later)
    # The next episode has completed its own wake/proof. Its first power
    # sample is a new baseline, not 25 Wh of phantom energy during the pause.
    for actor in ("switch.output", "switch.leaf"):
        c.hass.states.get(actor).state = "on"
        state["claims"][actor] = True
    state.update(phase="running", source="b1")
    await manager._apply_one("chain", _aux_plan(later), live, later)
    assert state["aux_today_wh"] == 0
    freezer.move_to(later + timedelta(seconds=60))
    await manager._apply_one(
        "chain", _aux_plan(later), live, later + timedelta(seconds=60)
    )
    assert state["aux_today_wh"] == pytest.approx(5)


class _ActorConfirmationClock:
    """Virtual timeout scopes exercise command/feedback timing without real delays."""

    def __init__(self):
        self.elapsed = 0.0
        self.deadlines = []
        self.timeouts = []
        self.events = []
        self.pause_at = None
        self.paused = asyncio.Event()

    @asynccontextmanager
    async def timeout(self, seconds):
        self.timeouts.append(seconds)
        self.deadlines.append(self.elapsed + seconds)
        try:
            yield
        finally:
            self.deadlines.pop()

    async def sleep(self, seconds):
        deadline = min(self.deadlines)
        self.elapsed = round(min(self.elapsed + seconds, deadline), 6)
        for instant, callback in list(self.events):
            if instant <= self.elapsed:
                self.events.remove((instant, callback))
                callback()
        if self.pause_at is not None and self.elapsed >= self.pause_at:
            self.paused.set()
            await asyncio.Future()
        if self.elapsed >= deadline:
            raise TimeoutError


@pytest.fixture
def actor_confirmation_clock(monkeypatch):
    clock = _ActorConfirmationClock()
    # Patch this executor's namespace only; HA fixture shutdown still owns
    # real asyncio timeout contexts and must not inherit the virtual clock.
    actor_asyncio = SimpleNamespace(**vars(asyncio))
    actor_asyncio.timeout = clock.timeout
    actor_asyncio.sleep = clock.sleep
    monkeypatch.setattr(cascade_manager_module, "asyncio", actor_asyncio)
    return clock


def test_off_confirmation_grace_duration_contract():
    assert CASCADE_OFF_CONFIRM_GRACE_S == 30.0


@pytest.mark.parametrize("path", ["root_plan", "safe_off", "aux_break"])
@pytest.mark.parametrize("feedback_after", [29.9, 30.1, 43.0, 59.9])
async def test_delayed_off_confirmation_does_not_latch_fault(
    monkeypatch, actor_confirmation_clock, path, feedback_after
):
    """The incident's 43 s OFF is accepted before any caller latches a fault."""
    clock = actor_confirmation_clock
    now = datetime(2026, 9, 6, 10, tzinfo=UTC)
    c = _Coordinator(now)
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    for actor in ("switch.input", "switch.output", "switch.leaf", "switch.gate"):
        on = actor != "switch.gate" or path == "root_plan"
        c.hass.states.get(actor).state = "on" if on else "off"
        state["claims"][actor] = on
    delayed_actor = "switch.input" if path == "aux_break" else "switch.output"
    entity = c.hass.states.get(delayed_actor)
    clock.events.append((feedback_after, lambda: setattr(entity, "state", "off")))
    create_issue = Mock()
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", create_issue)

    async def switch(entity_id, on, **kwargs):
        c.calls.append((entity_id, on))
        if entity_id != delayed_actor:
            c.hass.states.get(entity_id).state = "on" if on else "off"
        return True

    c._switch_entity = switch
    if path == "root_plan":
        charging = SimpleNamespace(
            flows=(
                CascadeSlotFlow(
                    root_input_wh=300,
                    member_flows=(
                        CascadeMemberFlow("b1", 50, 60, own_charge_input_wh=300),
                    ),
                ),
            ),
            recovery_deadline=None,
        )
        await manager._apply_one(
            "chain",
            charging,
            (SurplusLoadState("b1", soc_percent=50), SurplusLoadState("leaf")),
            now,
        )
        assert state["phase"] == "root"
        assert c._entity_is_on("switch.input")
        assert c._entity_is_on("switch.gate")
    elif path == "safe_off":
        assert await manager.async_safe_off("chain", "delayed OFF regression")
        assert manager._all_actors_off(manager._topology("chain"))
    else:
        assert await manager._finish_wake("chain", "b1", now)
        assert state["phase"] == "proving"
        assert c._entity_is_on("switch.output")
        assert c._entity_is_on("switch.leaf")
    assert clock.elapsed == pytest.approx(feedback_after)
    assert c.calls.count((delayed_actor, False)) == 1
    assert state["claims"][delayed_actor] is False
    assert state["fault"] is None
    assert state["enabled"] is True
    create_issue.assert_not_called()


@pytest.mark.parametrize("observed", ["on", "unavailable"])
async def test_missing_off_feedback_faults_after_fixed_grace(
    monkeypatch, actor_confirmation_clock, observed
):
    """Repeated publications cannot extend grace or the single recovery."""
    clock = actor_confirmation_clock
    c = _Coordinator(datetime(2026, 9, 6, 10, tzinfo=UTC))
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, claims={"switch.output": True})
    entity = c.hass.states.get("switch.output")
    entity.state = observed
    for at in (31, 40, 50, 59):
        clock.events.append((at, lambda: setattr(entity, "state", observed)))
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    c._switch_entity = AsyncMock(return_value=True)
    assert not await manager.async_safe_off("chain", "missing OFF regression")
    assert clock.elapsed == 90
    assert clock.timeouts == [30, 30, 30, 30]
    c._switch_entity.assert_awaited_once_with(
        "switch.output", False, actor_owner="chain"
    )
    assert state["phase"] == "fault"
    assert state["enabled"] is False
    assert not state["fault_safe_off_complete"]
    assert state["fault_detail"]["observed_state"] == observed
    assert state["fault_detail"]["kind"] == "confirmation_timeout"


async def test_on_recovery_without_refresh_service_keeps_original_deadline(
    actor_confirmation_clock,
):
    c = _Coordinator(datetime(2026, 9, 6, 10, tzinfo=UTC))
    manager = CascadeManager(c)
    c._switch_entity = AsyncMock(return_value=True)
    assert not await manager._actor("chain", "switch.output", True)
    assert actor_confirmation_clock.elapsed == 30
    assert actor_confirmation_clock.timeouts == [30, 30]
    assert "switch.output" not in manager._state("chain")["claims"]


async def test_off_service_failure_with_unavailable_recovery(actor_confirmation_clock):
    c = _Coordinator(datetime(2026, 9, 6, 10, tzinfo=UTC))
    c.hass.states.get("switch.output").state = "on"
    manager = CascadeManager(c)
    c._switch_entity = AsyncMock(return_value=False)
    assert not await manager._actor("chain", "switch.output", False)
    assert actor_confirmation_clock.elapsed == 0
    assert actor_confirmation_clock.timeouts == [30, 30]
    assert manager._state("chain")["last_actor_error"]["kind"] == "service_failed"


@pytest.mark.parametrize("feedback", [True, False])
async def test_timed_out_off_service_needs_physical_confirmation(
    actor_confirmation_clock, feedback
):
    """A timed-out service may have acted; assumed ON alone cannot prove OFF."""
    clock = actor_confirmation_clock
    c = _Coordinator(datetime(2026, 9, 6, 10, tzinfo=UTC))
    entity = c.hass.states.get("switch.output")
    entity.state = "on"
    entity.attributes["assumed_state"] = True
    if feedback:
        clock.events.append((43, lambda: setattr(entity, "state", "off")))
    manager = CascadeManager(c)

    async def slow_service(*args, **kwargs):
        await clock.sleep(90)
        return True

    c._switch_entity = AsyncMock(side_effect=slow_service)
    assert await manager._actor("chain", "switch.output", False) is feedback
    assert clock.elapsed == (43 if feedback else 60)
    assert c._switch_entity.await_count == 1


async def test_off_grace_adds_once_to_configured_timeout(actor_confirmation_clock):
    clock = actor_confirmation_clock
    c = _Coordinator(datetime(2026, 9, 6, 10, tzinfo=UTC))
    c.entry.subentries["chain"].data[CONF_CASCADE_ACTOR_TIMEOUT_S] = 7
    entity = c.hass.states.get("switch.output")
    entity.state = "on"
    clock.events.append((25, lambda: setattr(entity, "state", "off")))
    c._switch_entity = AsyncMock(return_value=True)
    assert await CascadeManager(c)._actor("chain", "switch.output", False)
    assert clock.timeouts == [7, 30]
    assert clock.elapsed == 25


async def test_shutdown_cancels_off_grace_without_fault(actor_confirmation_clock):
    clock = actor_confirmation_clock
    clock.pause_at = 31
    c = _Coordinator(datetime(2026, 9, 6, 10, tzinfo=UTC))
    c.hass.states.get("switch.output").state = "on"
    c._switch_entity = AsyncMock(return_value=True)
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, claims={"switch.output": True})
    task = asyncio.create_task(manager.async_safe_off("chain", "shutdown regression"))
    await clock.paused.wait()
    c._actuation_shutdown = True
    await manager.async_shutdown()
    assert task.cancelled()
    assert state["fault"] is None
    assert state["enabled"] is True
    assert state["claims"]["switch.output"] is True
    assert not manager._actor_tasks
    assert c._switch_entity.await_count == 1


@pytest.mark.parametrize(
    "feedback_after,refresh_fails", [(90, False), (105, False), (119.9, True)]
)
async def test_safe_off_recovery_refreshes_once_and_preserves_enable(
    monkeypatch, actor_confirmation_clock, feedback_after, refresh_fails
):
    clock = actor_confirmation_clock
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    for actor in ("switch.input", "switch.output", "switch.gate", "switch.leaf"):
        c.hass.states.get(actor).state = "on"
        state["claims"][actor] = True

    async def switch(entity_id, on, **kwargs):
        c.calls.append((entity_id, on))
        if entity_id != "switch.output":
            c.hass.states.get(entity_id).state = "on" if on else "off"
        return True

    c._switch_entity = switch

    async def refresh(*args, **kwargs):
        assert not c._entity_is_on("switch.gate")
        if isinstance(args[2]["entity_id"], str):
            return
        assert not c._entity_is_on("switch.input")
        if refresh_fails:
            raise HomeAssistantError("refresh unavailable")
        if feedback_after == 90:
            c.hass.states.get("switch.output").state = "off"

    c.hass.services = SimpleNamespace(async_call=AsyncMock(side_effect=refresh))
    if feedback_after > 90:
        clock.events.append(
            (
                feedback_after,
                lambda: setattr(c.hass.states.get("switch.output"), "state", "off"),
            )
        )
    issue = Mock()
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", issue)
    assert await manager.async_safe_off("chain", "no active cascade segment")
    assert clock.elapsed == pytest.approx(feedback_after)
    assert state["enabled"] and state["fault"] is None
    assert state["off_recovery"]["status"] == "succeeded"
    assert manager._all_actors_off(manager._topology("chain"))
    assert c.calls.count(("switch.output", False)) == 1
    assert all(not on for _, on in c.calls)
    assert c.hass.services.async_call.await_count == 2
    issue.assert_not_called()
    events = [row["event"] for row in state["actor_journal"]]
    assert events.index("command_started") < events.index("service_returned")
    assert "confirmation_failed" in events
    assert events[-1] == "off_recovery_succeeded"
    assert state["actor_journal"][-1]["snapshot"]["switch.input"]["state"] == "off"
    assert "sensor.output_power" in state["actor_journal"][-1]["snapshot"]
    assert (
        manager.persistent_state_snapshot()["chain"]["actor_journal"]
        == state["actor_journal"]
    )


async def test_shutdown_cancels_recovery_without_reissuing_commands(
    actor_confirmation_clock,
):
    clock = actor_confirmation_clock
    clock.pause_at = 61
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    c.hass.states.get("switch.output").state = "on"
    c._switch_entity = AsyncMock(return_value=True)
    c.hass.services = SimpleNamespace(async_call=AsyncMock())
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, claims={"switch.output": True})
    task = asyncio.create_task(manager.async_safe_off("chain", "shutdown"))
    await clock.paused.wait()
    c._actuation_shutdown = True
    await manager.async_shutdown()
    assert task.cancelled()
    assert state["actor_recovery"]["status"] == "interrupted"
    assert state["fault"] is None
    assert c._switch_entity.await_count == 1
    assert not manager._actor_tasks


def test_actor_journal_is_bounded_and_survives_restoration():
    assert CASCADE_SAFE_OFF_RECOVERY_S == 30
    assert CASCADE_ACTOR_JOURNAL_LIMIT == 200
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    manager = CascadeManager(c)
    for i in range(205):
        manager._actor_event("chain", f"event-{i}", "missing.actor", "off")
    saved = manager.persistent_state_snapshot()
    rows = saved["chain"]["actor_journal"]
    assert len(rows) == 200
    assert rows[0]["event"] == "event-5"
    assert rows[-1]["snapshot"]["missing.actor"]["state"] is None
    c._cascade_state = saved
    manager.normalize_restored_state()
    assert c._cascade_state["chain"]["actor_journal"] == rows


@pytest.mark.parametrize("turn_on", [True, False])
@pytest.mark.parametrize("initial_failure", ["service", "confirmation"])
async def test_actor_recovery_adopts_refreshed_physical_state_without_rewrite(
    actor_confirmation_clock, turn_on, initial_failure
):
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    entity = c.hass.states.get("switch.output")
    entity.state = "off" if turn_on else "on"
    c._switch_entity = AsyncMock(return_value=initial_failure != "service")

    async def refresh(*args, **kwargs):
        entity.state = "on" if turn_on else "off"

    c.hass.services = SimpleNamespace(async_call=AsyncMock(side_effect=refresh))
    manager = CascadeManager(c)
    assert await manager._actor("chain", "switch.output", turn_on)
    state = manager._state("chain")
    assert state["claims"]["switch.output"] is turn_on
    assert "last_actor_error" not in state
    assert state["actor_recovery"]["status"] == "succeeded"
    assert not state["actor_recovery"]["command_retried"]
    assert c._switch_entity.await_count == 1
    assert actor_confirmation_clock.elapsed == (
        0 if initial_failure == "service" else 30 if turn_on else 60
    )


@pytest.mark.parametrize("turn_on", [True, False])
@pytest.mark.parametrize(
    "outcome", ["success", "failed", "unknown", "hands_off", "fault"]
)
async def test_helper_retry_is_single_bounded_and_respects_protection(
    actor_confirmation_clock, turn_on, outcome
):
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    entity_id = "input_boolean.charge"
    entity = SimpleNamespace(state="off" if turn_on else "on", attributes={})
    c.hass.states.values[entity_id] = entity
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, hands_off=outcome == "hands_off")
    if outcome == "fault":
        state["fault"] = "safety"

    async def refresh(*args, **kwargs):
        if outcome == "unknown":
            entity.state = "unavailable"

    async def switch(*args, **kwargs):
        if c._switch_entity.await_count == 2 and outcome == "success":
            entity.state = "on" if turn_on else "off"
            return True
        return False

    c._switch_entity = AsyncMock(side_effect=switch)
    c.hass.services = SimpleNamespace(async_call=AsyncMock(side_effect=refresh))
    assert await manager._actor("chain", entity_id, turn_on) is (outcome == "success")
    retried = outcome in ("success", "failed") or (outcome == "fault" and not turn_on)
    assert c._switch_entity.await_count == (2 if retried else 1)
    assert state["actor_recovery"]["command_retried"] is retried
    assert actor_confirmation_clock.elapsed == (0 if outcome == "success" else 30)
    assert state["actor_recovery"]["status"] == (
        "succeeded" if outcome == "success" else "failed"
    )


async def test_unconfirmed_physical_recovery_is_bounded_before_fault(
    actor_confirmation_clock, monkeypatch
):
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    c.hass.services = SimpleNamespace(async_call=AsyncMock())
    c._switch_entity = AsyncMock(return_value=False)
    manager = CascadeManager(c)
    state = manager._state("chain")
    state["enabled"] = True
    issue = Mock()
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", issue)
    assert not await manager._actor("chain", "switch.output", True)
    assert actor_confirmation_clock.elapsed == 30
    assert state["enabled"] and state["fault"] is None
    await manager._fault("chain", "root_transition_failed")
    assert state["fault"] == "root_transition_failed"
    assert state["enabled"] is False
    assert state["fault_detail"]["kind"] == "service_failed"
    assert c._switch_entity.await_count == 1
    issue.assert_called_once()


async def test_safe_off_withdraws_all_gates_before_upstream_outputs():
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    manager = CascadeManager(c)
    topology = manager._topology("chain")
    topology["members"].append(
        (
            "b2",
            {
                CONF_LOAD_CHARGE_ENABLE: "switch.gate2",
                CONF_LOAD_OUTPUT_SWITCH: "switch.output2",
            },
        )
    )
    state = manager._state("chain")
    state["actor_topology"] = topology
    actors = (
        "switch.input",
        "switch.gate",
        "switch.gate2",
        "switch.output",
        "switch.output2",
        "switch.leaf",
    )
    for entity in actors:
        c.hass.states.values[entity] = SimpleNamespace(state="on", attributes={})
    assert await manager.async_safe_off("chain", "order regression")
    assert c.calls == [
        (entity, False)
        for entity in (
            "switch.leaf",
            "switch.gate",
            "switch.gate2",
            "switch.output2",
            "switch.output",
            "switch.input",
        )
    ]


def test_restart_marks_unfinished_recoveries_interrupted():
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(
        actor_recovery={"status": "running"}, off_recovery={"status": "running"}
    )
    manager.normalize_restored_state()
    assert state["actor_recovery"]["status"] == "interrupted"
    assert state["off_recovery"]["status"] == "interrupted"


async def test_failed_refresh_still_accepts_later_push(actor_confirmation_clock):
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    c._switch_entity = AsyncMock(return_value=False)
    c.hass.services = SimpleNamespace(
        async_call=AsyncMock(side_effect=HomeAssistantError("poll failed"))
    )
    entity = c.hass.states.get("switch.output")
    actor_confirmation_clock.events.append((15, lambda: setattr(entity, "state", "on")))
    manager = CascadeManager(c)
    assert await manager._actor("chain", "switch.output", True)
    assert actor_confirmation_clock.elapsed == 15
    assert manager._state("chain")["actor_recovery"]["refresh_error"] == "poll failed"
    c._switch_entity.assert_awaited_once()


async def test_shutdown_cancels_final_safe_off_observation(actor_confirmation_clock):
    clock = actor_confirmation_clock
    clock.pause_at = 91
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    c.hass.states.get("switch.output").state = "on"
    c._switch_entity = AsyncMock(return_value=True)
    c.hass.services = SimpleNamespace(async_call=AsyncMock())
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, claims={"switch.output": True})
    task = asyncio.create_task(manager.async_safe_off("chain", "shutdown"))
    await clock.paused.wait()
    c._actuation_shutdown = True
    await manager.async_shutdown()
    assert task.cancelled()
    assert state["off_recovery"]["status"] == "interrupted"
    assert state["fault"] is None
    assert c._switch_entity.await_count == 1
    assert not manager._actor_tasks


async def test_later_recovery_does_not_hide_failed_safe_off_actor(
    actor_confirmation_clock, monkeypatch
):
    c = _Coordinator(datetime(2026, 9, 7, 11, tzinfo=UTC))
    for entity in ("switch.gate", "switch.output"):
        c.hass.states.get(entity).state = "on"
    c._switch_entity = AsyncMock(return_value=False)

    async def refresh(domain, service, data, **kwargs):
        if data["entity_id"] == "switch.output":
            c.hass.states.get("switch.output").state = "off"

    c.hass.services = SimpleNamespace(async_call=AsyncMock(side_effect=refresh))
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    manager = CascadeManager(c)
    manager._state("chain")["enabled"] = True
    assert not await manager.async_safe_off("chain", "preserve failed gate")
    state = manager._state("chain")
    assert state["actor_recovery"]["status"] == "succeeded"
    assert state["fault_detail"]["entity_id"] == "switch.gate"
    assert state["fault_detail"]["observed_state"] == "on"
    assert actor_confirmation_clock.elapsed == 30


def _chart_timing_case():
    """Charge, Root service, Aux handover and pauses within one hour."""
    now = datetime(2026, 9, 7, 21, tzinfo=UTC)
    cascade = LoadCascade(
        "chain",
        (
            CascadeMember("b1", 20, 50, output_overhead_w=10),
            CascadeMember("b2", 20, 50, output_overhead_w=20),
        ),
        "leaf",
    )
    config = SystemConfig(
        loads=(
            SurplusLoad("b1", "B1", 400, 0, 0, 0, True, 1000, 90, True),
            SurplusLoad("b2", "B2", 400, 0, 0, 0, True, 1000, 90, True),
            SurplusLoad("leaf", "Leaf", 300, 0, 0, 0, False),
        ),
        cascades=(cascade,),
    )
    flow = CascadeSlotFlow(
        root_input_wh=157.5,
        member_flows=(
            CascadeMemberFlow("b1", 60, 52, battery_discharge_wh=80, charge_hours=0),
            CascadeMemberFlow(
                "b2",
                50,
                55,
                own_charge_input_wh=100,
                battery_charge_wh=90,
                battery_discharge_wh=40,
                charge_hours=0.25,
            ),
        ),
        segments=(
            CascadeSourceSegment(0, 0, 0.25, "direct_pv", None, True, 50),
            CascadeSourceSegment(0, 0.5, 0.25, "aux", "b1", False, 75),
            CascadeSourceSegment(0, 0.75, 0.125, "aux", "b2", False, 0, 0.125),
            CascadeSourceSegment(0, 0.875, 0.125, "aux", "b2", False, 35),
        ),
    )
    forecast = _aux_plan(now)
    forecast.cascade_id = "chain"
    forecast.flows = (flow,)
    forecast.planned_root_energy_wh = 157.5
    forecast.planned_aux_energy_wh = 110
    slots = (HourSlot(0, now, 1, 23, 0, 0, 0),)
    return config, forecast, slots


def test_chart_slots_follow_activity_and_conserve_energy_and_soc():
    config, forecast, slots = _chart_timing_case()
    original = forecast.flows
    pieces, exact = CascadeManager._chart_slots(
        config.cascades[0], forecast, slots, config
    )
    assert exact
    assert [(s.start - slots[0].start).total_seconds() / 60 for s, _ in pieces] == [
        0,
        15,
        30,
        45,
        52.5,
    ]
    assert [f.root_input_wh for _, f in pieces] == [157.5, 0, 0, 0, 0]
    for index, expected_soc in enumerate(([60, 60, 52, 52, 52], [59, 59, 59, 59, 55])):
        assert [
            f.member_flows[index].soc_end_percent for _, f in pieces
        ] == expected_soc
        for field in (
            "own_charge_input_wh",
            "battery_charge_wh",
            "battery_discharge_wh",
        ):
            assert sum(
                getattr(f.member_flows[index], field) for _, f in pieces
            ) == pytest.approx(getattr(original[0].member_flows[index], field))
    assert [sum(s.terminal_energy_wh for s in f.segments) for _, f in pieces] == [
        50,
        0,
        75,
        0,
        35,
    ]
    assert sum(s.transition_hours for _, f in pieces for s in f.segments) == 0.125
    assert forecast.flows == original


@pytest.mark.parametrize("missing", ["duration", "discharge", "root"])
def test_chart_slots_keep_slot_fallback_when_timing_is_unavailable(missing):
    config, forecast, slots = _chart_timing_case()
    flow = forecast.flows[0]
    if missing == "duration":
        flow = replace(
            flow,
            member_flows=(
                flow.member_flows[0],
                replace(flow.member_flows[1], charge_hours=None),
            ),
        )
    elif missing == "discharge":
        flow = replace(flow, segments=())
    else:
        flow = CascadeSlotFlow(root_input_wh=100)
    forecast.flows = (flow,)
    pieces, exact = CascadeManager._chart_slots(
        config.cascades[0], forecast, slots, config
    )
    assert not exact
    assert pieces == [(slots[0], flow)]


async def test_chart_payload_drives_frontend_power_soc_and_energy_at_switching_times(
    hass,
):
    import json
    import subprocess
    from pathlib import Path

    config, forecast, slots = _chart_timing_case()
    manager = CascadeManager(_LiveIncidentCoordinator(slots[0].start))
    manager._state("chain")["enabled"] = True
    result = SimpleNamespace(cascade_plans=(forecast,))
    payload = manager.payload(result, config, slots)["chain"]
    assert payload["chart_resolution"] == "activity"
    assert len(payload["schedule"]) == 1
    assert len(payload["chart_schedule"]) == 4  # the entirely idle quarter is omitted
    assert [p["soc"] for p in payload["member_details"][0]["soc_forecast"]] == [
        60,
        60,
        60,
        52,
        52,
        52,
    ]
    assert [p["soc"] for p in payload["member_details"][1]["soc_forecast"]] == [
        50,
        59,
        59,
        59,
        59,
        55,
    ]
    script = Path(__file__).parents[1] / "frontend" / "backend-contract.mjs"
    rendered = await hass.async_add_executor_job(
        lambda: subprocess.run(
            ["node", str(script)],
            input=json.dumps({"timed_cascade": payload}),
            text=True,
            capture_output=True,
            check=False,
        )
    )
    assert rendered.returncode == 0, rendered.stderr
    manager._state("chain")["enabled"] = False
    disabled = manager.payload(result, config, slots)["chain"]
    assert disabled["chart_schedule"] == []
    assert disabled["member_details"][0]["soc_forecast"] == []


def test_chart_soc_preserves_charge_then_discharge_with_zero_net_slot_change():
    config, forecast, slots = _chart_timing_case()
    flow = forecast.flows[0]
    forecast.flows = (
        replace(
            flow,
            member_flows=(
                flow.member_flows[0],
                replace(
                    flow.member_flows[1],
                    battery_discharge_wh=90,
                    soc_end_percent=50,
                ),
            ),
        ),
    )
    pieces, exact = CascadeManager._chart_slots(
        config.cascades[0], forecast, slots, config
    )
    assert exact
    assert [f.member_flows[1].soc_end_percent for _, f in pieces] == [
        59,
        59,
        59,
        59,
        50,
    ]


@pytest.mark.parametrize("minute", [15, 30, 45])
async def test_late_aux_segment_does_not_wake_before_its_start(minute):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    c = _Coordinator(now)
    manager = CascadeManager(c)
    state = manager._state("chain")
    state["enabled"] = True
    segment = CascadeSourceSegment(0, minute / 60, 0.25, "aux", "b1", False, 75)
    item = SimpleNamespace(
        flows=(CascadeSlotFlow(segments=(segment,)),), recovery_deadline=None
    )
    await manager._apply_one(
        "chain",
        item,
        (SurplusLoadState("b1", soc_percent=80), SurplusLoadState("leaf")),
        now,
    )
    assert c.calls == []
    assert state["phase"] == "idle"


def test_cascade_planning_and_execution_share_terminal_pause(monkeypatch):
    now = datetime(2026, 9, 8, 9, tzinfo=UTC)
    c = _Coordinator(now)
    c.entry.subentries["leaf"].data["min_off_min"] = 15
    manager = CascadeManager(c)
    state = manager._state("chain")
    state["actor_off_since"] = {"switch.output": now.isoformat()}
    monkeypatch.setattr(cascade_manager_module.dt_util, "utcnow", lambda: now)
    assert manager.load_not_before("leaf", now) == now + timedelta(minutes=15)
    assert manager._minimum_off_blockers("chain", {"switch.output": True}) == {
        "switch.output"
    }
    assert manager.load_not_before("b1", now) is None
    assert manager.load_not_before("other", now) is None
    assert manager.load_not_before("leaf", now + timedelta(minutes=15)) is None


def _assert_measured_day(
    history,
    *,
    actual_leaf_wh,
    grid_import_wh,
    grid_export_wh,
    command_count,
    disturbed,
    delayed_off,
    clock,
    minimum,
):
    """Compare the archived day to independent meter integrals and observed calls."""
    day = history.daily["2026-09-08"]
    assert actual_leaf_wh > 500
    assert day["metrics"]["grid_import"]["actual_wh"] == pytest.approx(grid_import_wh)
    assert day["metrics"]["grid_export"]["actual_wh"] == pytest.approx(grid_export_wh)
    assert day["soc_min_percent"] < day["soc_max_percent"]
    assert command_count > 0
    assert day["switch_requests"] == command_count
    assert day["loads"]["leaf"]["runtime_coverage_hours"] == pytest.approx(24)
    metric = day["metrics"]["load:leaf"]
    if not disturbed:
        assert metric["actual_wh"] == pytest.approx(actual_leaf_wh)
        assert metric["coverage_hours"] == pytest.approx(24)
    else:
        assert delayed_off and clock.elapsed >= 43
        assert metric["coverage_hours"] == pytest.approx(23.5)
        assert day["loads"]["leaf"]["power_error_wh"] < 0
    assert minimum >= 900  # Discrete 5-minute plant must retain the configured reserve.


def _sample_physical_day(c, now, step, disturbed, house_soc, energy):
    """Provide unforecast cloud, household peaks and an optional meter outage."""
    import math

    sunlight = (
        max(0, math.sin((now.hour + now.minute / 60 - 6) * math.pi / 12))
        if now.hour < 19
        else 0
    )
    pv = 1200 * sunlight * (0.45 if disturbed and step % 7 == 0 else 1)
    house = 800 if disturbed and 144 <= step < 150 else 100
    terminal_on = c._entity_is_on("switch.output") and c._entity_is_on("switch.leaf")
    leaf_power = (2 if disturbed and 13 <= now.hour < 15 else 300) if terminal_on else 0
    measurements = {
        key: {"state": str(value), "unit": "W", "reported_at": now.isoformat()}
        for key, value in {"pv": pv, "ac": house, "load:leaf": leaf_power}.items()
    }
    measurements["soc"] = {
        "state": str(house_soc),
        "reported_at": now.isoformat(),
    }
    measurements["soc:b1"] = {
        "state": str(energy / 20),
        "reported_at": now.isoformat(),
    }
    if disturbed and 120 <= step < 126:
        measurements["load:leaf"]["state"] = "unavailable"
    return pv, house, terminal_on, leaf_power, measurements


def _rolling_day_forecast(now, house_soc, energy, manager):
    """Use a six-hour forecast independent from the virtual meter."""
    states = (
        SurplusLoadState(
            "b1", soc_percent=energy / 20, soc_source="live", soc_observed_at=now
        ),
        SurplusLoadState("leaf"),
    )
    # Recompute from current storage and actual runtime, plus a six-hour forecast.
    inputs = PlanInputs(
        now,
        house_soc,
        tuple(
            HourSlot(
                i,
                now + timedelta(hours=i),
                1,
                (now.hour + i) % 24,
                1000 if 8 <= (now.hour + i) % 24 < 17 else 0,
                100,
                0,
            )
            for i in range(6)
        ),
        states,
        cascade_runtime_states=(manager.runtime_state("chain"),),
    )
    return states, inputs


@pytest.mark.parametrize("disturbed", [False, True])
async def test_closed_operation_day_with_feedback_restart_and_telemetry(
    monkeypatch, actor_confirmation_clock, disturbed
):
    """F-OPERATION-HISTORY: real planner/executor, a feedback-driven physical day.

    The plant computes energy from confirmed switches, never from plan energy.
    Clouds, a house peak and a saturated tank deliberately disagree with forecasts.
    A mid-day reload preserves evidence but cannot invent the unobserved interval.
    """
    from copy import deepcopy

    from custom_components.battery_manager.operation_history import (
        OperationHistory,
        replay_history,
    )

    now = datetime(2026, 9, 8, tzinfo=UTC)
    monkeypatch.setattr(cascade_manager_module.dt_util, "utcnow", lambda: now)
    c = _Coordinator(now)
    history = OperationHistory()
    delete_issue = Mock()
    monkeypatch.setattr(cascade_manager_module.ir, "async_delete_issue", delete_issue)
    c.operation_recorder = SimpleNamespace(
        event=lambda kind, data: history.event(now, kind, data)
    )
    manager = CascadeManager(c)
    manager._state("chain")["enabled"] = True
    config = SystemConfig(
        loads=(
            SurplusLoad("b1", "B1", 300, 0, 15, 15, True, 2000, 90, True),
            SurplusLoad("leaf", "Leaf", 300, 0, 15, 15, False),
        ),
        cascades=(LoadCascade("chain", (CascadeMember("b1", 20, 50),), "leaf"),),
    )
    house_energy = config.battery.capacity_wh * 0.95
    grid_import_wh = grid_export_wh = 0.0
    energy = 1400.0
    actual_leaf_wh = 0.0
    command_count = 0
    delayed_off = False
    clock = actor_confirmation_clock

    async def switch(entity_id, on, **kwargs):
        nonlocal command_count, delayed_off
        command_count += 1
        request = history.event(
            now, "command_requested", {"entity_id": entity_id, "on": on}
        )
        entity = c.hass.states.get(entity_id)
        old = entity.state

        def feedback():
            entity.state = "on" if on else "off"
            history.event(
                now,
                "state_changed",
                {"entity_id": entity_id, "old": old, "new": entity.state},
            )

        if (
            disturbed
            and not delayed_off
            and entity_id == "switch.output"
            and not on
            and old == "on"
        ):
            # The real OFF/recovery path waits on feedback with virtual time.
            delayed_off = True
            clock.events.append((clock.elapsed + 43, feedback))
        else:
            feedback()
        history.event(now, "command_result", {"request": request, "success": True})
        c.calls.append((entity_id, on))
        return True

    c._switch_entity = switch
    minimum = energy
    last_power = 0.0
    for step in range(289):
        now = datetime(2026, 9, 8, tzinfo=UTC) + timedelta(minutes=step * 5)
        house_soc = 100 * house_energy / config.battery.capacity_wh
        pv, house, terminal_on, leaf_power, measurements = _sample_physical_day(
            c, now, step, disturbed, house_soc, energy
        )
        history.sample(now, measurements, {"load:leaf": terminal_on})
        if step:
            actual_leaf_wh += last_power / 12
        if step == 288:
            break
        if step == 144:
            saved = history.export()
            history = OperationHistory()
            history.restore(saved)
            history.break_observation(now, "startup")
            restored_state = deepcopy(c._cascade_state)
            manager = CascadeManager(c)
            c._cascade_state = restored_state
            history.sample(now, measurements, {"load:leaf": terminal_on})
        for name in ("sensor.soc", "sensor.input_power", "sensor.output_power"):
            entity = c.hass.states.get(name)
            entity.last_updated = entity.last_reported = now
        c.hass.states.get("sensor.soc").state = str(energy / 20)
        c.hass.states.get("sensor.output_power").state = str(leaf_power)
        c.hass.states.get("sensor.input_power").state = str(
            leaf_power if c._entity_is_on("switch.input") else 0
        )
        states, inputs = _rolling_day_forecast(now, house_soc, energy, manager)
        result = plan(config, inputs)
        history.activate_plan(now, config, inputs, result, "day-test")
        await manager.async_apply(config, result, states, now)
        if manager._state("chain")["phase"] == "proving":
            # Device publications and the executor's proof refresh happen inside
            # the coarse energy step, before its 180-second absolute deadline.
            for second in (1, 61):
                observed = now + timedelta(seconds=second)
                output = c.hass.states.get("sensor.output_power")
                output.state = "300" if c._entity_is_on("switch.output") else "0"
                output.last_reported = observed
                await manager.async_apply(config, result, states, observed)
        terminal_on = c._entity_is_on("switch.output") and c._entity_is_on(
            "switch.leaf"
        )
        last_power = (
            (2 if disturbed and 13 <= now.hour < 15 else 300) if terminal_on else 0
        )
        # Publish the newly confirmed operating point at the same timestamp.
        measurements["load:leaf"]["state"] = (
            str(last_power) if not (disturbed and 120 <= step < 126) else "unavailable"
        )
        # Ideal bus/storage balance is independent of the planner's prediction:
        # clouds and house peaks alter physical SOC and hence the next plan.
        root_on = c._entity_is_on("switch.input")
        charge_w = (
            min(300, max(0, (2000 - energy) * 12))
            if root_on and c._entity_is_on("switch.gate")
            else 0
        )
        root_w = charge_w + (last_power + 20 if terminal_on else 0) if root_on else 0
        net_wh = (pv - house - root_w) / 12
        candidate = house_energy + net_wh
        ceiling = config.battery.capacity_wh * 0.95
        floor = config.battery.capacity_wh * 0.20
        imported = max(0, floor - candidate)
        exported = max(0, candidate - ceiling)
        house_energy = min(ceiling, max(floor, candidate))
        grid_import_wh += imported
        grid_export_wh += exported
        for metric, watts in (
            ("grid_import", imported * 12),
            ("grid_export", exported * 12),
        ):
            measurements[metric] = {
                "state": str(watts),
                "unit": "W",
                "reported_at": now.isoformat(),
            }
        history.sample(now, measurements, {"load:leaf": terminal_on})
        if c._entity_is_on("switch.input"):
            energy = min(2000, energy + charge_w / 12)
        elif terminal_on:
            energy = max(0, energy - (last_power + 20) / 12)
        minimum = min(minimum, energy)
        assert not manager._state("chain").get("fault"), manager._state("chain")
    delete_issue.assert_any_call(c.hass, DOMAIN, "cascade_recovery_entry_chain")
    _assert_measured_day(
        history,
        actual_leaf_wh=actual_leaf_wh,
        grid_import_wh=grid_import_wh,
        grid_export_wh=grid_export_wh,
        command_count=command_count,
        disturbed=disturbed,
        delayed_off=delayed_off,
        clock=clock,
        minimum=minimum,
    )
    exported = history.export()
    replayed = replay_history(exported)
    assert replayed["daily_matches"]
    assert all(replayed["exact_plans"].values())


@pytest.mark.parametrize("phase", ["waking_members", "proving", "running"])
@pytest.mark.parametrize("source", ["b1", "b2"])
def test_accepted_aux_projects_only_required_output_pauses(monkeypatch, phase, source):
    """Root/gate/upstream OFF dwell must not block the live Aux supply path."""
    from homeassistant.util import dt as dt_util

    from custom_components.battery_manager.core.series import fixed_local_time

    now = datetime(2026, 9, 9, 19, 17, 40, tzinfo=UTC)
    c = _LiveIncidentCoordinator(now)
    for member in ("b1", "b2"):
        c.entry.subentries[member].data["min_off_min"] = 5
    c.entry.subentries["leaf"].data["min_off_min"] = 15
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(phase=phase, source=source, wake_mode="aux")
    # Root and gates just went OFF, while all outputs required by this source
    # are physically ON. B1 may already be OFF when B2 is the source.
    for actor in (
        "switch.bad_waschmaschine",
        "input_boolean.charge_b1",
        "input_boolean.charge_b2",
        "switch.b1_output",
        "switch.b2_output",
    ):
        state.setdefault("actor_off_since", {})[actor] = now.isoformat()
    c.hass.states.get("switch.b1_output").state = "on" if source == "b1" else "off"
    c.hass.states.get("switch.b2_output").state = "on"
    monkeypatch.setattr(dt_util, "utcnow", lambda: now)
    assert manager.load_not_before("leaf", now) == now + timedelta(minutes=5)
    assert manager.runtime_state("chain").aux_path_releases == ()
    assert manager._minimum_off_blockers("chain", {"switch.bad_waschmaschine": True})

    # A real loss of the terminal supply retains the full compressor pause,
    # including while resuming a persisted episode after a restart.
    c.hass.states.get("switch.b2_output").state = "off"
    release = fixed_local_time(dt_util.as_local(now + timedelta(minutes=15)))
    assert manager.runtime_state("chain").aux_path_releases == (release,)
    assert manager._minimum_off_blockers("chain", {"switch.b2_output": True})
    state.update(
        phase="idle", restart_reconcile_pending=True, restart_source_hint=source
    )
    assert manager.runtime_state("chain").aux_path_releases == (release,)
    state.pop("restart_source_hint")
    assert manager.runtime_state("chain").aux_path_releases is None


@pytest.mark.parametrize("released", ["b1", "leaf"])
@pytest.mark.parametrize("initial", ["on", "off"])
async def test_member_release_keeps_manual_actors_and_stops_only_claimed_enabled_path(
    released, initial
):
    """0.64.0 relinquishes every disabled actor, including cascade Safe-OFF."""
    now = datetime(2026, 10, 30, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    topology = manager._topology("chain")
    state.update(enabled=True, phase="running", source="b1", actor_topology=topology)
    state["claims"] = {actor: True for actor in manager._off_order(topology)}
    for actor in state["claims"]:
        coordinator.hass.states.values[actor].state = "on"
    coordinator._load_bm_enabled = {released: False}
    protected = coordinator.released_load_actors()
    for actor in protected:
        coordinator.hass.states.values[actor].state = initial
    manager._proof["chain"] = {"source": "b1"}
    manager.release_member_control(released)
    assert state["source"] is None
    assert "chain" not in manager._proof
    assert not protected.intersection(state["claims"])
    assert await manager.async_safe_off("chain", "manual release")
    assert all(actor not in protected for actor, _ in coordinator.calls)
    assert {actor for actor, _ in coordinator.calls} == set(
        manager._off_order(topology)
    ) - protected
    for actor in protected:
        assert coordinator.hass.states.get(actor).state == initial
        assert not await manager._actor("chain", actor, False)
        assert not await manager._actor("chain", actor, True)
    assert state["phase"] == "idle"
    assert not state.get("fault")
    coordinator.calls.clear()
    await manager.async_safe_off("chain", "repeat")
    assert coordinator.calls == []


async def test_cascade_late_confirmation_cannot_reclaim_after_member_off_on():
    """An already dispatched ON may arrive, but its old sequence is revoked."""
    coordinator = _Coordinator(datetime(2026, 10, 30, 12))
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(
        enabled=True, phase="running", actor_topology=manager._topology("chain")
    )
    sent = asyncio.Event()
    feedback = asyncio.Event()

    async def delayed_command(entity, desired, **kwargs):
        sent.set()
        await feedback.wait()
        coordinator.hass.states.values[entity].state = "on"
        return True

    coordinator._switch_entity = delayed_command
    task = asyncio.create_task(manager._actor("chain", "switch.output", True))
    await sent.wait()
    coordinator._load_bm_enabled = {"b1": False}
    manager.release_member_control("b1")
    coordinator._load_bm_enabled["b1"] = True
    feedback.set()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert "switch.output" not in state["claims"]
    assert state["source"] is None
    assert coordinator.hass.states.get("switch.output").state == "on"


@pytest.mark.parametrize("boundary", ["refresh", "observation"])
async def test_recovery_off_on_cannot_retry_helper_or_adopt_late_feedback(
    monkeypatch, boundary
):
    """The recovery invocation retains its epoch across refresh and observation."""
    now = datetime(2026, 10, 30, 12)
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    actor = "input_boolean.recovery_gate"
    coordinator.entry.subentries["b1"].data[CONF_LOAD_CHARGE_ENABLE] = actor
    coordinator.hass.states.values[actor] = SimpleNamespace(state="off", attributes={})
    state = manager._state("chain")
    state.update(enabled=True, last_actor_error={"kind": "service_failed"})
    entered, resume = asyncio.Event(), asyncio.Event()

    async def pause():
        entered.set()
        await resume.wait()

    async def refresh(*args, **kwargs):
        if boundary == "refresh":
            await pause()

    async def observe(*args, **kwargs):
        await pause()
        coordinator.hass.states.values[actor].state = "on"

    coordinator.hass.services = SimpleNamespace(async_call=refresh)
    if boundary == "observation":
        coordinator.hass.states.values[actor].state = "on"
        monkeypatch.setattr(manager, "_wait_actor_state", observe)
    running = asyncio.create_task(manager._recover_actor("chain", actor, True))
    await entered.wait()
    coordinator._load_bm_enabled = {"b1": False}
    manager.release_member_control("b1")
    coordinator._load_bm_enabled["b1"] = True
    resume.set()
    await asyncio.gather(running, return_exceptions=True)
    assert running.cancelled()
    assert coordinator.calls == []
    assert actor not in state["claims"]
    assert not state["actor_recovery"]["command_retried"]
    assert not state.get("fault")


@pytest.mark.parametrize("reason", ["manual_release", "global_protection"])
@pytest.mark.parametrize(
    "boundary", ["flush", "fresh_member", "proof", "retry", "restore"]
)
async def test_terminal_release_invalidates_whole_invocation_and_snapshot(
    monkeypatch, boundary, reason
):
    """OFF revokes waiting tests and shielded restores, even after immediate ON."""
    coordinator = _Coordinator(datetime(2026, 10, 30, 12))
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    entered, resume, restored_done = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def pause(*args, **kwargs):
        entered.set()
        await resume.wait()

    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(manager, "_wait_for_terminal_proof", AsyncMock())
    if boundary == "flush":
        original_flush = coordinator.async_flush_persistent_state
        first = True

        async def flush():
            nonlocal first
            if first:
                first = False
                await pause()
            await original_flush()

        coordinator.async_flush_persistent_state = flush
    elif boundary == "fresh_member":
        monkeypatch.setattr(manager, "_wait_for_fresh_member", pause)
    elif boundary == "proof":
        monkeypatch.setattr(manager, "_wait_for_terminal_proof", pause)
    elif boundary == "retry":
        original_actor = manager._actor

        async def failed_output(cid, actor, desired):
            if actor == "switch.output" and desired:
                return False
            return await original_actor(cid, actor, desired)

        monkeypatch.setattr(manager, "_actor", failed_output)
        monkeypatch.setattr(cascade_manager_module.asyncio, "sleep", pause)
    else:
        original_restore = manager._restore_terminal_test_snapshot

        async def restore(*args):
            try:
                await pause()
                return await original_restore(*args)
            finally:
                restored_done.set()

        monkeypatch.setattr(manager, "_restore_terminal_test_snapshot", restore)
    running = asyncio.create_task(manager.async_test_terminal("chain"))
    await entered.wait()
    snapshot = state.get("terminal_test_restore")
    coordinator.calls.clear()
    if reason == "global_protection":
        await asyncio.gather(
            manager.async_safety_off_active("grid unavailable", dt_util.now()),
            manager.async_safety_off_active("protection repeated", dt_util.now()),
        )
    else:
        coordinator._load_bm_enabled = {"b1": False}
        manager.release_member_control("b1")
        coordinator._load_bm_enabled["b1"] = True
    resume.set()
    await asyncio.gather(running, return_exceptions=True)
    if boundary == "restore":
        await restored_done.wait()
    assert running.cancelled()
    assert all(not desired for _, desired in coordinator.calls)
    assert snapshot["revoked"]
    assert "terminal_test_restore" not in state
    assert state["terminal_test"]["state"] == "aborted"
    assert not state.get("fault")
    # A stale snapshot cannot regain validity on a later integration restart.
    coordinator.calls.clear()
    state["terminal_test_restore"] = snapshot
    await manager.async_recover_terminal_tests()
    assert "terminal_test_restore" not in state
    assert coordinator.calls == []
    assert not state.get("fault")


@pytest.mark.parametrize(
    "kind", ["plan", "terminal", "safety", "topology", "restart", "enable", "reset"]
)
async def test_cascade_lock_queue_drops_old_invocation_after_member_off_on(
    monkeypatch, kind
):
    coordinator = _Coordinator(datetime(2026, 10, 30, 12))
    manager = CascadeManager(coordinator)
    manager._state("chain")["enabled"] = True
    for actor in manager._off_order(manager._topology("chain")):
        coordinator.hass.states.values[actor].state = "on"
    acquired = asyncio.Event()
    lock = asyncio.Lock()
    await lock.acquire()

    class ObservedLock:
        async def __aenter__(self):
            acquired.set()
            await lock.acquire()

        async def __aexit__(self, *args):
            lock.release()

    manager._locks["chain"] = ObservedLock()
    if kind != "topology":
        monkeypatch.setattr(manager, "async_reconcile_topologies", AsyncMock())
    if kind == "plan":
        config = SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),))
        queued_plan = _root_plan(datetime(2026, 10, 30, 12))
        queued_plan.cascade_id = "chain"
        result = SimpleNamespace(cascade_plans=(queued_plan,))
        invocation = manager.async_apply(config, result, (), datetime(2026, 10, 30, 12))
    elif kind == "terminal":
        invocation = manager.async_test_terminal("chain")
    elif kind == "safety":
        invocation = manager.async_safety_off_active(
            "stale", datetime(2026, 10, 30, 12)
        )
    elif kind == "topology":
        monkeypatch.setattr(manager, "_topology", lambda _cid: None)
        invocation = manager.async_reconcile_topologies()
    elif kind == "restart":
        manager._state("chain")["terminal_test_restore"] = (
            manager._terminal_test_snapshot(manager._topology("chain"))
        )
        invocation = manager.async_recover_terminal_tests()
    elif kind == "enable":
        invocation = manager.async_set_enabled("chain", False)
    else:
        invocation = manager.async_reset_fault("chain")
    running = asyncio.create_task(invocation)
    await acquired.wait()
    coordinator._load_bm_enabled = {"b1": False}
    manager.release_member_control("b1")
    coordinator._load_bm_enabled["b1"] = True
    lock.release()
    await asyncio.gather(running, return_exceptions=True)
    assert running.cancelled()
    assert coordinator.calls == []
    assert not manager._state("chain").get("fault")


@pytest.mark.parametrize("released", ["b1", "leaf"])
@pytest.mark.parametrize("direct", [False, True])
async def test_new_terminal_test_rejects_already_released_member(released, direct):
    """Manual authority forbids entering a new test or creating restore debt."""
    coordinator = _Coordinator(datetime(2026, 10, 30, 12))
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    coordinator._load_bm_enabled = {released: False}
    manager.release_member_control(released)
    assert not manager.terminal_test_available("chain")
    invocation = (
        manager._run_terminal_test_locked if direct else manager.async_test_terminal
    )
    with pytest.raises(HomeAssistantError, match="Terminal test"):
        await invocation("chain")
    assert coordinator.calls == []
    assert "terminal_test_restore" not in state
    assert state["phase"] == "idle"
    assert not state.get("fault")


@pytest.mark.parametrize("known_topology", [False, True])
async def test_member_release_does_not_command_unmapped_legacy_claim(
    monkeypatch, known_topology
):
    """Unknown historical bindings cannot establish authority over a device."""
    coordinator = _Coordinator(datetime(2026, 10, 30, 12))
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    topology = manager._topology("chain")
    state.update(
        enabled=True,
        source="b1",
        claims={"switch.leaf": True, "switch.unmapped_old_device": True},
    )
    coordinator.hass.states.values["switch.leaf"].state = "on"
    coordinator.hass.states.values["switch.unmapped_old_device"] = SimpleNamespace(
        state="on", attributes={}
    )
    if known_topology:
        state["actor_topology"] = topology
    else:
        monkeypatch.setattr(manager, "_topology", lambda _cid: None)
    coordinator._load_bm_enabled = {"b1": False}
    manager.release_member_control("b1")
    assert await manager.async_safe_off("chain", "manual release")
    assert coordinator.calls == [("switch.leaf", False)]
    assert coordinator.hass.states.get("switch.unmapped_old_device").state == "on"
    assert state["source"] is None
    assert not state.get("fault")


async def test_coordinate_hold_does_not_start_root_or_report_actor_fault(monkeypatch):
    from custom_components.battery_manager.core.model import SocCoordinateSnapshot

    now = datetime(2026, 2, 3, 12)
    c = _Coordinator(now)
    c.voltage_gate = SimpleNamespace(
        coordinate_permission_valid=lambda snapshot, **kw: False
    )
    c.live_ac = SimpleNamespace(load_pv_permission=lambda power: False)
    manager = CascadeManager(c)
    manager._state("chain")["enabled"] = True
    monkeypatch.setattr(manager, "async_reconcile_topologies", AsyncMock())
    item = _root_plan(now)
    item.cascade_id = "chain"
    result = SimpleNamespace(
        cascade_plans=(item,), soc_coordinate=SocCoordinateSnapshot(1, "settling", 2)
    )
    await manager.async_apply(
        SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),)),
        result,
        (),
        now,
    )
    assert ("switch.input", True) not in c.calls
    assert manager._state("chain")["coordinate_reason"] == "soc_coordinate_hold"
    assert not manager._state("chain").get("fault")


async def test_root_coordinate_changed_during_ack_does_not_start_charge_gate(
    monkeypatch,
):
    from custom_components.battery_manager.core.model import SocCoordinateSnapshot

    now = datetime(2026, 2, 3, 12)
    c = _Coordinator(now)
    permission = {"current": True}
    c.voltage_gate = SimpleNamespace(
        coordinate_permission_valid=lambda snapshot, **kw: permission["current"]
    )
    c.live_ac = SimpleNamespace(load_pv_permission=lambda power: False)
    original = c._switch_entity

    async def late_ack(entity, on, **kw):
        result = await original(entity, on, **kw)
        if entity == "switch.input" and on:
            permission["current"] = False
        return result

    c._switch_entity = late_ack
    manager = CascadeManager(c)
    manager._state("chain")["enabled"] = True
    monkeypatch.setattr(manager, "async_reconcile_topologies", AsyncMock())
    item = _root_plan(now)
    item.cascade_id = "chain"
    result = SimpleNamespace(
        cascade_plans=(item,), soc_coordinate=SocCoordinateSnapshot(0, "tracking", 0)
    )
    await manager.async_apply(
        SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),)),
        result,
        (),
        now,
    )
    assert ("switch.input", True) in c.calls
    assert ("switch.gate", True) not in c.calls
    assert not manager._state("chain").get("fault")


async def test_root_late_confirmation_cannot_use_withdrawn_forecast(monkeypatch):
    now = datetime(2026, 2, 3, 12)
    c = _Coordinator(now)
    evidence = True
    c.voltage_gate = SimpleNamespace(
        coordinate_permission_valid=lambda *args, **kw: True
    )
    c.pv_plan_evidence_valid = lambda *_: evidence
    c.live_ac = SimpleNamespace(reserve_pv_start=lambda *args, **kw: False)
    original = c._switch_entity

    async def accept_on(entity, on, **kw):
        if entity == "switch.input" and on:
            c.calls.append((entity, on))
            return True
        return await original(entity, on, **kw)

    async def confirm_actor(entity, target, **kw):
        nonlocal evidence
        if entity == "switch.input" and target == "on":
            evidence = False
            c.hass.states.values[entity] = SimpleNamespace(state="on", attributes={})

    c._switch_entity = accept_on
    manager = CascadeManager(c)
    manager._state("chain")["enabled"] = True
    monkeypatch.setattr(manager, "_wait_actor_state", confirm_actor)
    monkeypatch.setattr(manager, "async_reconcile_topologies", AsyncMock())
    item = _root_plan(now)
    item.cascade_id = "chain"
    result = SimpleNamespace(cascade_plans=(item,))
    config = SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),))
    await manager.async_apply(config, result, (), now, pv_plan=(config, object()))

    assert ("switch.input", True) in c.calls
    assert ("switch.gate", True) not in c.calls
    assert ("switch.input", False) in c.calls
    assert not manager._state("chain").get("fault")


async def test_forecast_withdrawal_preserves_paid_aux_actor_start():
    now = datetime(2026, 2, 3, 12)
    c = _Coordinator(now)
    c.voltage_gate = SimpleNamespace(coordinate_permission_valid=lambda *a, **kw: True)
    c.pv_plan_evidence_valid = lambda *_: False
    manager = CascadeManager(c)
    state = manager._state("chain")
    state.update(enabled=True, phase="aux", source="b1")
    c.hass.states.values["switch.output"] = SimpleNamespace(state="on", attributes={})
    plan_token = cascade_manager_module._PV_PLAN.set((object(), object()))
    coordinate_token = cascade_manager_module._COORDINATE_SNAPSHOT.set((None,))
    try:
        assert c._entity_tristate("switch.input") is False
        assert await manager._actor("chain", "switch.leaf", True)
    finally:
        cascade_manager_module._COORDINATE_SNAPSHOT.reset(coordinate_token)
        cascade_manager_module._PV_PLAN.reset(plan_token)
    assert c.calls == [("switch.leaf", True)]


def _shared_pv_start_rig():
    from custom_components.battery_manager.const import (
        CONF_DC_LOAD_ENTITY,
        CONF_LOAD_POWER_W,
    )
    from custom_components.battery_manager.live_ac import LiveACEnvelope, LiveACRuntime

    now = datetime(2026, 2, 3, 12, tzinfo=UTC)
    c = _Coordinator(now)
    c.raw_config = {
        "soc_entity": "sensor.soc",
        "operation_pv_power_entity": "sensor.shared_pv",
        "operation_house_power_entity": "sensor.shared_house",
        CONF_DC_LOAD_ENTITY: "sensor.shared_dc",
    }
    for entity, value in (
        ("sensor.shared_pv", 600),
        ("sensor.shared_house", 100),
        ("sensor.shared_dc", 80),
    ):
        c.hass.states.values[entity] = SimpleNamespace(
            state=str(value), last_reported=now, attributes={"unit_of_measurement": "W"}
        )
    c._reserve_power = lambda entity: (
        float(c.hass.states.get(entity).state) if c.hass.states.get(entity) else None
    )
    c._reserve_grid_available = lambda: True
    c._get_soc = lambda at: 80
    c._load_actor_requests = {}
    c._load_learned_power_w = {}
    c._last_planner_recording = None
    c.data = {}
    c.voltage_gate = SimpleNamespace(
        coordinate_permission_valid=lambda snapshot, *, direct_pv_proven=False: (
            direct_pv_proven
        )
    )
    c.entry.subentries["b1"].data[CONF_LOAD_POWER_W] = 150
    c.entry.subentries["leaf"].data[CONF_LOAD_POWER_W] = 150
    second_data = dict(c.entry.subentries["b1"].data)
    second_data.update(
        {
            CONF_LOAD_CONTROL_SWITCH: "switch.input2",
            CONF_LOAD_CHARGE_ENABLE: "switch.gate2",
            CONF_LOAD_OUTPUT_SWITCH: "switch.output2",
        }
    )
    c.entry.subentries["b2"] = SimpleNamespace(
        data=second_data, subentry_type=SUBENTRY_TYPE_LOAD, title="Second storage"
    )
    c.entry.subentries["leaf2"] = SimpleNamespace(
        data={CONF_LOAD_CONTROL_SWITCH: "switch.leaf2", CONF_LOAD_POWER_W: 150},
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Second terminal",
    )
    c.entry.subentries["chain2"] = SimpleNamespace(
        data={CONF_CASCADE_MEMBER_IDS: ["b2"], CONF_CASCADE_TERMINAL_LOAD_ID: "leaf2"},
        subentry_type=SUBENTRY_TYPE_CASCADE,
        title="Second chain",
    )
    c.entry.subentries["generic"] = SimpleNamespace(
        data={CONF_LOAD_CONTROL_SWITCH: "switch.generic", CONF_LOAD_POWER_W: 300},
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Other consumer",
    )
    for entity in (
        "switch.input2",
        "switch.gate2",
        "switch.output2",
        "switch.leaf2",
        "switch.generic",
    ):
        c.hass.states.values[entity] = SimpleNamespace(state="off", attributes={})
    c.live_ac = LiveACRuntime(c)
    c.live_ac.envelope = LiveACEnvelope(
        SystemConfig(), now + timedelta(minutes=5), 100, False
    )
    manager = CascadeManager(c)
    manager._state("chain")["enabled"] = True
    manager._state("chain2")["enabled"] = True
    return c, manager


@pytest.mark.parametrize(
    "first,second", [("chain", "chain2"), ("generic", "chain"), ("chain", "generic")]
)
async def test_cascade_and_generic_starts_share_one_prepublication_pv_budget(
    first, second, monkeypatch
):
    from custom_components.battery_manager.core.model import SocCoordinateSnapshot
    from custom_components.battery_manager.load_actuation import (
        LoadAction,
        _coordinate_action_allowed,
    )

    c, manager = _shared_pv_start_rig()
    # Match HA time to the fixed physical publications, without real delays.
    monkeypatch.setattr(
        cascade_manager_module.dt_util,
        "utcnow",
        lambda: datetime(2026, 2, 3, 12, tzinfo=UTC),
    )
    stamp = SocCoordinateSnapshot(1, "settling", 2)
    token = cascade_manager_module._COORDINATE_SNAPSHOT.set((stamp,))

    async def start(owner):
        if owner == "generic":
            return _coordinate_action_allowed(
                c,
                LoadAction(
                    "generic",
                    dict(c.entry.subentries["generic"].data),
                    True,
                    False,
                    soc_coordinate=stamp,
                    coordinate_captured=True,
                ),
            )
        root = "switch.input" if owner == "chain" else "switch.input2"
        return await manager._actor(owner, root, True)

    try:
        assert await start(first)
        if second == "generic":
            assert not await start(second)
        else:
            with pytest.raises(cascade_manager_module._CoordinatePermissionPending):
                await start(second)
            assert (
                ("switch.input" if second == "chain" else "switch.input2"),
                True,
            ) not in c.calls
    finally:
        cascade_manager_module._COORDINATE_SNAPSHOT.reset(token)


@pytest.mark.parametrize("source", ["learned", "planning"])
async def test_shared_start_proof_uses_larger_effective_power_than_nominal(
    source, monkeypatch
):
    from custom_components.battery_manager.core.model import SocCoordinateSnapshot
    from custom_components.battery_manager.load_actuation import (
        LoadAction,
        _coordinate_action_allowed,
    )

    c, _ = _shared_pv_start_rig()
    monkeypatch.setattr(
        cascade_manager_module.dt_util,
        "utcnow",
        lambda: datetime(2026, 2, 3, 12, tzinfo=UTC),
    )
    c.entry.subentries["generic"].data["power_w"] = 100
    if source == "learned":
        c._load_learned_power_w["generic"] = 450
    else:
        c.data = {"load_plans": {"generic": {"planning_power_w": 450}}}
    assert not _coordinate_action_allowed(
        c,
        LoadAction(
            "generic",
            dict(c.entry.subentries["generic"].data),
            True,
            False,
            soc_coordinate=SocCoordinateSnapshot(1, "settling", 2),
            coordinate_captured=True,
        ),
    )


@pytest.mark.parametrize("mode", ["exclusive", "shared"])
@pytest.mark.parametrize(
    "reply",
    [
        "immediate",
        "late",
        "linked",
        "after_window",
        "operator",
        "republished_operator",
        "stale",
    ],
)
async def test_root_charge_ack_after_soc_revocation_stops_only_new_gate(
    monkeypatch, mode, reply
):
    from custom_components.battery_manager import cascade_manager
    from custom_components.battery_manager.core.model import SocCoordinateSnapshot

    now = datetime(2026, 2, 3, 12, tzinfo=UTC)
    processing_time = now
    monkeypatch.setattr(cascade_manager.dt_util, "utcnow", lambda: processing_time)
    c = _Coordinator(now)
    permission = True
    c.voltage_gate = SimpleNamespace(
        coordinate_permission_valid=lambda snapshot, **kw: permission
    )
    c.live_ac = SimpleNamespace(load_pv_permission=lambda power: False)
    manager = CascadeManager(c)
    monkeypatch.setattr(manager, "async_reconcile_topologies", AsyncMock())
    monkeypatch.setattr(cascade_manager.ir, "async_create_issue", Mock())
    c.entry.subentries["b1"].data[CONF_LOAD_GATE_ACTOR_MODE] = mode
    state = manager._state("chain")
    state["enabled"] = True
    passthrough = ("switch.input", "switch.output", "switch.leaf")
    for actor in passthrough:
        c.hass.states.values[actor].state = "on"
        state["claims"][actor] = True
    state["claims"]["switch.gate"] = False
    original = c._switch_entity
    wait = manager._wait_actor_state
    origin = None

    async def late_ack(entity, on, **kw):
        nonlocal permission, origin
        if entity == "switch.gate" and on:
            permission = False
            origin = kw.get("context")
            if reply != "immediate":
                c.calls.append((entity, on))
                return True
        return await original(entity, on, **kw)

    async def confirm(entity, target, **kw):
        if reply != "immediate" and entity == "switch.gate" and target == "on":
            raise TimeoutError
        return await wait(entity, target, **kw)

    c._switch_entity = late_ack
    monkeypatch.setattr(manager, "_wait_actor_state", confirm)
    item = _root_plan(now)
    item.cascade_id = "chain"
    result = SimpleNamespace(
        cascade_plans=(item,), soc_coordinate=SocCoordinateSnapshot(0, "tracking", 0)
    )
    config = SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),))

    await manager.async_apply(config, result, (), now)
    manual = reply in ("operator", "republished_operator")
    if reply != "immediate":
        assert c.calls == [("switch.gate", True)]
        edge = now + timedelta(seconds=-5 if reply == "stale" else 5)
        origin = origin if reply == "linked" else None
        gate = State(
            "switch.gate",
            "on",
            last_changed=edge,
            last_updated=now + timedelta(seconds=5),
            context=Context(user_id="operator") if manual else origin,
        )
        if reply == "republished_operator":
            manager.observe_actor_feedback(
                SimpleNamespace(
                    data={
                        "old_state": c.hass.states.values["switch.gate"],
                        "new_state": gate,
                    }
                )
            )
            gate = State(
                "switch.gate",
                "on",
                {"updated": True},
                last_changed=edge,
                last_updated=now + timedelta(seconds=6),
                context=Context(),
            )
        # The hardware test double mutates its reporting object in place.
        c.hass.states.values["switch.gate"] = SimpleNamespace(
            state=gate.state,
            attributes=gate.attributes,
            last_changed=gate.last_changed,
            last_updated=gate.last_updated,
            last_reported=gate.last_updated,
            context=gate.context,
        )
        processing_time += timedelta(seconds=31 if reply == "after_window" else 6)
        await manager.async_apply(config, result, (), processing_time)
    if manual or reply == "stale":
        if mode == "exclusive":
            assert state["fault"] == "exclusive_actor_changed_externally"
            assert all(
                not c._entity_is_on(actor) for actor in (*passthrough, "switch.gate")
            )
        else:
            assert state["hands_off"]
            assert c.calls == [("switch.gate", True)]
            assert c._entity_is_on("switch.gate")
        return
    assert c.calls == [("switch.gate", True), ("switch.gate", False)]
    assert not c._charging_is_active(c.entry.subentries["b1"].data)
    await manager.async_apply(config, result, (), now)
    assert c.calls == [("switch.gate", True), ("switch.gate", False)]
    assert all(c._entity_is_on(actor) for actor in passthrough)
    assert not state.get("fault")
    assert not state.get("hands_off")

    # Once the old command has settled, actual foreign ON is still a
    # deviation from the owned OFF in both modes.
    c.hass.states.values["switch.gate"].state = "on"
    await manager.async_apply(config, result, (), now)
    if mode == "exclusive":
        assert state["fault"] == "exclusive_actor_changed_externally"
        assert not c._entity_is_on("switch.gate")
    else:
        assert state["hands_off"]
        assert c._entity_is_on("switch.gate")


@pytest.mark.parametrize("recovery", [False, True])
@pytest.mark.parametrize(
    ("actor", "mode", "reply"),
    [
        ("switch.gate", "shared", "operator"),
        ("switch.gate", "exclusive", "operator"),
        ("switch.gate", "shared", "republished_operator"),
        ("switch.input", "shared", "operator"),
        ("switch.output", "shared", "operator"),
        ("switch.leaf", "exclusive", "operator"),
        ("switch.gate", "shared", "device"),
        ("switch.gate", "exclusive", "linked"),
    ],
)
async def test_cascade_confirmed_on_retains_original_edge_ownership(
    monkeypatch, recovery, actor, mode, reply
):
    from custom_components.battery_manager.core.model import SocCoordinateSnapshot

    now = datetime(2026, 2, 3, 12, tzinfo=UTC)
    instant = now
    monkeypatch.setattr(cascade_manager_module.dt_util, "utcnow", lambda: instant)
    c = _Coordinator(now)
    c.voltage_gate = SimpleNamespace(
        coordinate_permission_valid=lambda snapshot, **kw: True
    )
    c.live_ac = SimpleNamespace(note_start_power=Mock())
    manager = CascadeManager(c)
    monkeypatch.setattr(manager, "async_reconcile_topologies", AsyncMock())
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    mode_key = {
        "switch.gate": CONF_LOAD_GATE_ACTOR_MODE,
        "switch.input": CONF_LOAD_INPUT_ACTOR_MODE,
        "switch.output": CONF_LOAD_OUTPUT_ACTOR_MODE,
    }
    if actor != "switch.leaf":
        c.entry.subentries["b1"].data[mode_key[actor]] = mode
    actors = ("switch.input", "switch.output", "switch.leaf", "switch.gate")
    state = manager._state("chain")
    state["enabled"] = True
    state["phase"] = "root"
    for entity in actors:
        c.hass.states.values[entity].state = "off" if entity == actor else "on"
        state["claims"][entity] = entity != actor

    original = c._switch_entity
    wait = manager._wait_actor_state
    request_context = None

    def publish():
        nonlocal instant
        edge_time = now + timedelta(seconds=31 if recovery else 1)
        instant = edge_time
        context = (
            Context(user_id="operator")
            if reply.endswith("operator")
            else Context(parent_id=request_context.id)
            if reply == "linked"
            else Context()
        )
        edge = State(actor, "on", last_changed=edge_time, context=context)
        manager.observe_actor_feedback(
            SimpleNamespace(
                data={"old_state": c.hass.states.values[actor], "new_state": edge}
            )
        )
        if reply == "republished_operator":
            instant += timedelta(microseconds=1)
            edge = State(
                actor,
                "on",
                {"power": 300},
                last_changed=edge_time,
                last_updated=instant,
                context=Context(),
            )
        c.hass.states.values[actor] = SimpleNamespace(
            state=edge.state,
            attributes=edge.attributes,
            context=edge.context,
            last_changed=edge.last_changed,
            last_updated=edge.last_updated,
            last_reported=edge.last_updated,
        )

    async def command(entity, turn_on, **kwargs):
        nonlocal request_context
        if entity == actor and turn_on:
            request_context = kwargs["context"]
            c.calls.append((entity, True))
            return True
        return await original(entity, turn_on, **kwargs)

    async def confirm(entity, target, **kwargs):
        if entity == actor and target == "on" and kwargs["accept_assumed"]:
            if recovery:
                raise TimeoutError
            publish()
        return await wait(entity, target, **kwargs)

    async def refresh(domain, service, data, *, blocking):
        assert (domain, service, data, blocking) == (
            "homeassistant",
            "update_entity",
            {"entity_id": actor},
            True,
        )
        publish()

    c._switch_entity = command
    c.hass.services = SimpleNamespace(async_call=refresh)
    monkeypatch.setattr(manager, "_wait_actor_state", confirm)
    item = _root_plan(now)
    item.cascade_id = "chain"
    result = SimpleNamespace(
        cascade_plans=(item,), soc_coordinate=SocCoordinateSnapshot(0, "tracking", 0)
    )
    config = SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),))

    await manager.async_apply(config, result, (), now)
    if actor == "switch.output":
        # Root keeps its supply while this member waits for a fresh report.
        assert state["phase"] == "waking_members"
        instant = now + timedelta(seconds=1)
        _publish_soc(c, "sensor.soc", "90", instant)
        await manager.async_apply(config, result, (), instant)
    assert c.calls[0] == (actor, True)
    if reply.endswith("operator"):
        assert not any(
            event["event"] == "target_confirmed"
            and event["entity_id"] == actor
            and event["target"] == "on"
            for event in state["actor_journal"]
        )
        assert not state["enabled"]
    else:
        assert state["claims"][actor]
    await manager.async_apply(config, result, (), instant)
    if not reply.endswith("operator"):
        assert state["claims"][actor]
        assert state["enabled"]
        assert c.calls == [(actor, True)]
        assert all(c._entity_is_on(entity) for entity in actors)
    elif mode == "shared":
        assert state["hands_off"] and not state["enabled"]
        assert state["claims"] == {}
        assert not state.get("fault")
        assert c.calls == [(actor, True)]
        assert all(c._entity_is_on(entity) for entity in actors)
    else:
        assert state["fault"] == "exclusive_actor_changed_externally"
        assert state["fault_safe_off_complete"]
        assert all(not c._entity_is_on(entity) for entity in actors)


@pytest.mark.parametrize("witness_owner", ["b1", "leaf"])
async def test_explicit_load_outage_revokes_accepted_wake_and_recovers(witness_owner):
    from custom_components.battery_manager.const import CONF_LOAD_AVAILABILITY_ENTITY
    from custom_components.battery_manager.load_safety import (
        queue_unavailable_load_stop,
    )

    now = datetime(2026, 9, 1, 12, tzinfo=UTC)
    c = _Coordinator(now)
    manager = CascadeManager(c)
    c.cascade_manager = manager
    c._load_power_calibration_id = None
    c._load_safety_tasks = {}
    c._actuation_shutdown = False
    c.entry.async_create_background_task = lambda _hass, coro, **kw: (
        asyncio.create_task(coro)
    )
    witness = "sensor.always_powered_meter"
    data = c.entry.subentries[witness_owner].data
    data[CONF_LOAD_AVAILABILITY_ENTITY] = witness
    c.hass.states.values[witness] = SimpleNamespace(state="0", attributes={})
    state = manager._state("chain")
    state["enabled"] = True
    live = (SurplusLoadState("b1", soc_percent=89), SurplusLoadState("leaf"))
    await manager._apply_one("chain", _aux_plan(now), live, now)
    assert state["phase"] == "waking_members"
    c.calls.clear()
    c.hass.states.values[witness].state = "unavailable"
    if witness_owner == "b1":
        queue_unavailable_load_stop(c, witness_owner, data)
        await c._load_safety_tasks[witness_owner]
    else:
        await manager._apply_one("chain", _aux_plan(now), live, now)
    assert c.calls == [("switch.input", False)]
    assert state["safe_off_reason"] == "load unavailable"
    assert state["enabled"] and not state["fault"]
    c.calls.clear()
    await manager._apply_one("chain", _aux_plan(now), live, now)
    assert not c.calls
    c.hass.states.values[witness].state = "0"
    later = now + timedelta(hours=1)
    await manager._apply_one("chain", _aux_plan(later), live, later)
    assert c.calls == [("switch.input", True)]
    assert state["phase"] == "waking_members"


async def test_cascade_source_lost_during_root_on_never_opens_next_gate(monkeypatch):
    from custom_components.battery_manager.const import CONF_LOAD_AVAILABILITY_ENTITY

    now = datetime(2026, 2, 3, 12, tzinfo=UTC)
    c = _Coordinator(now)
    meter = "sensor.availability"
    c.entry.subentries["leaf"].data[CONF_LOAD_AVAILABILITY_ENTITY] = meter
    c.hass.states.values[meter] = SimpleNamespace(state="0", attributes={})
    manager = CascadeManager(c)
    state = manager._state("chain")
    state["enabled"] = True
    switch = c._switch_entity

    async def lose_witness(entity, on, **kwargs):
        result = await switch(entity, on, **kwargs)
        if entity == "switch.input" and on:
            c.hass.states.values[meter].state = "unknown"
        return result

    c._switch_entity = lose_witness
    monkeypatch.setattr(manager, "async_reconcile_topologies", AsyncMock())
    item = _root_plan(now)
    item.cascade_id = "chain"
    await manager.async_apply(
        SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),)),
        SimpleNamespace(cascade_plans=(item,)),
        (),
        now,
    )
    assert c.calls == [("switch.input", True), ("switch.input", False)]
    assert state["enabled"] and not state["fault"]


@pytest.mark.parametrize("witness_owner", ["b2", "leaf"])
@pytest.mark.parametrize("outage_at_start", [True, False])
async def test_root_recovery_ignores_unneeded_load_witness(
    witness_owner, outage_at_start
):
    from custom_components.battery_manager.const import CONF_LOAD_AVAILABILITY_ENTITY

    now = datetime(2026, 11, 27, 12, tzinfo=UTC)
    c = _LiveIncidentCoordinator(now)
    manager = CascadeManager(c)
    state = manager._state("chain")
    state["enabled"] = True
    meter = SimpleNamespace(
        state="unavailable" if outage_at_start else "0", attributes={}
    )
    c.entry.subentries[witness_owner].data[CONF_LOAD_AVAILABILITY_ENTITY] = (
        "sensor.witness"
    )
    c.hass.states.values["sensor.witness"] = meter
    item = _root_plan(now)
    item.cascade_id = "chain"
    item.flows = (replace(item.flows[0], segments=(), root_input_wh=300),)
    config = SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),))
    result = SimpleNamespace(cascade_plans=(item,))

    await manager.async_apply(config, result, (), now)
    assert state["phase"] == "waking_members"
    assert c.calls == [("switch.bad_waschmaschine", True)]
    meter.state = "unavailable"
    await manager.async_stop_if_unavailable("chain")
    assert c.calls == [("switch.bad_waschmaschine", True)]

    later = now + timedelta(seconds=1)
    _publish_soc(c, "sensor.b1_soc", "40", later)
    await manager.async_apply(config, result, (), later)
    await manager.async_stop_if_unavailable("chain")
    assert c.calls == [
        ("switch.bad_waschmaschine", True),
        ("input_boolean.charge_b1", True),
    ]
    assert state["phase"] == "root"
    assert state["enabled"] and not state["fault"]


@pytest.mark.parametrize("witness_owner", ["b1", "b2"])
async def test_root_supply_for_downstream_charge_requires_both_member_witnesses(
    witness_owner,
):
    from custom_components.battery_manager.const import CONF_LOAD_AVAILABILITY_ENTITY

    now = datetime(2026, 11, 27, 12, tzinfo=UTC)
    c = _LiveIncidentCoordinator(now)
    manager = CascadeManager(c)
    state = manager._state("chain")
    state["enabled"] = True
    meter = SimpleNamespace(state="unavailable", attributes={})
    c.entry.subentries[witness_owner].data[CONF_LOAD_AVAILABILITY_ENTITY] = (
        "sensor.witness"
    )
    c.hass.states.values["sensor.witness"] = meter
    item = _root_plan(now)
    item.cascade_id = "chain"
    item.flows = (
        replace(
            item.flows[0],
            segments=(),
            root_input_wh=300,
            member_flows=(replace(item.flows[0].member_flows[0], load_id="b2"),),
        ),
    )
    config = SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),))
    result = SimpleNamespace(cascade_plans=(item,))

    await manager.async_apply(config, result, (), now)
    assert not c.calls
    meter.state = "0"
    await manager.async_apply(config, result, (), now)
    assert state["phase"] == "waking_members"
    assert c.calls == [("switch.bad_waschmaschine", True)]
    meter.state = "unavailable"
    await manager.async_stop_if_unavailable("chain")
    assert c.calls == [
        ("switch.bad_waschmaschine", True),
        ("switch.bad_waschmaschine", False),
    ]
    assert state["safe_off_reason"] == "load unavailable"
    assert state["enabled"] and not state["fault"]


@pytest.mark.parametrize("paused_actor", ["switch.gate", "switch.leaf"])
@pytest.mark.parametrize("offset_s", [-1, 0, 1])
async def test_terminal_test_restart_respects_configured_minimum_off(
    monkeypatch, freezer, paused_actor, offset_s
):
    """The diagnostic restore is recoverable on both sides of the production pause."""
    from custom_components.battery_manager.const import DEFAULT_LOAD_CONFIG

    now = dt_util.utcnow()
    minimum_off = timedelta(minutes=DEFAULT_LOAD_CONFIG[CONF_LOAD_MIN_OFF_MIN])
    coordinator = _Coordinator(now)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    load_id = "b1" if paused_actor == "switch.gate" else "leaf"
    coordinator.entry.subentries[load_id].data[CONF_LOAD_MIN_OFF_MIN] = (
        DEFAULT_LOAD_CONFIG[CONF_LOAD_MIN_OFF_MIN]
    )
    for actor in ("switch.input", "switch.output", paused_actor):
        coordinator.hass.states.values[actor].state = "on"
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(manager, "_wait_for_terminal_proof", AsyncMock())

    with pytest.raises(HomeAssistantError, match="waiting for its minimum off"):
        await manager.async_test_terminal("chain")

    assert coordinator.hass.states.values[paused_actor].state == "off"
    assert state["terminal_test"]["state"] == "waiting_for_minimum_off"
    deadline = now + minimum_off
    assert (
        dt_util.parse_datetime(state["terminal_test_restore"]["not_before"]) == deadline
    )
    assert manager._terminal_test_tasks == {}
    coordinator._cascade_state = manager.persistent_state_snapshot()
    restart = CascadeManager(coordinator)
    freezer.move_to(deadline + timedelta(seconds=offset_s))
    coordinator.calls.clear()
    await restart.async_recover_terminal_tests()
    restored = coordinator._cascade_state["chain"]
    if offset_s < 0:
        assert coordinator.calls == []
        assert restored["terminal_test"]["state"] == "waiting_for_minimum_off"
        assert (
            dt_util.parse_datetime(restored["terminal_test_restore"]["not_before"])
            == deadline
        )
        freezer.move_to(deadline)
        await restart.async_recover_terminal_tests()
    assert (paused_actor, True) in coordinator.calls
    assert coordinator.hass.states.values[paused_actor].state == "on"
    assert "terminal_test_restore" not in restored
    assert restored["terminal_test"]["state"] == "recovered"
    assert restored["phase"] == "root"


@pytest.mark.parametrize("old_handover", [True, False])
async def test_restart_consumes_confirmed_terminal_test_protection_marker(old_handover):
    coordinator = _Coordinator(datetime(2026, 12, 26, 12))
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state["terminal_test_safety_pending"] = True
    if old_handover:
        state["terminal_handover_save_pending"] = True
    coordinator.hass.states.values["switch.input"].state = "on"
    await manager.async_recover_terminal_tests()
    assert coordinator.calls == [("switch.input", False)]
    assert "terminal_test_safety_pending" not in state
    await manager.async_recover_terminal_tests()
    assert coordinator.calls == [("switch.input", False)]


async def test_deferred_terminal_restore_respects_external_shared_actor(
    monkeypatch, freezer
):
    """External changes during the deferred restoration end its ownership."""
    coordinator = _Coordinator(dt_util.utcnow(), shared=True)
    manager = CascadeManager(coordinator)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    coordinator.entry.subentries["b1"].data[CONF_LOAD_MIN_OFF_MIN] = 30
    for actor in ("switch.input", "switch.gate", "switch.output"):
        coordinator.hass.states.values[actor].state = "on"
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(manager, "_wait_for_terminal_proof", AsyncMock())
    with pytest.raises(HomeAssistantError, match="waiting for its minimum off"):
        await manager.async_test_terminal("chain")

    coordinator.calls.clear()
    coordinator.hass.states.values["switch.output"].state = "off"
    freezer.tick(timedelta(minutes=30))
    await manager.async_recover_terminal_tests()
    assert coordinator.calls == []
    assert state["hands_off"]
    assert state["terminal_test"]["state"] == "aborted"
    assert "terminal_test_restore" not in state


@pytest.mark.parametrize("failed_write", [False, True])
async def test_cut_after_gate_off_requires_new_durable_pause(
    hass, hass_storage, freezer, monkeypatch, failed_write
):
    """Simulate power loss at the physical gate before its OFF was persisted."""
    from homeassistant.util.file import WriteError

    from custom_components.battery_manager.coordinator import _RuntimeStore

    now = dt_util.utcnow()
    owner = _Coordinator(now)
    owner.entry.subentries["b1"].data[CONF_LOAD_MIN_OFF_MIN] = 15
    store_key = "battery_manager.pause"
    owner._control_ready = True
    owner._store = _RuntimeStore(hass, 1, store_key, atomic_writes=True)
    owner.async_book_terminal_test = (
        BatteryManagerCoordinator.async_book_terminal_test.__get__(owner)
    )
    owner._persistent_payload = lambda: {
        "cascade_state": owner.cascade_manager.persistent_state_snapshot()
    }
    manager = owner.cascade_manager = CascadeManager(owner)
    for actor in ("switch.input", "switch.gate"):
        owner.hass.states.values[actor].state = "on"
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    switched = owner._switch_entity
    interrupted = asyncio.Event()
    release = asyncio.Event()

    async def lose_power(entity, desired, **kwargs):
        result = await switched(entity, desired, **kwargs)
        if entity == "switch.gate" and not desired:
            interrupted.set()
            await release.wait()
        return result

    owner._switch_entity = lose_power
    running = asyncio.create_task(manager.async_test_terminal("chain"))
    await interrupted.wait()
    durable = await _RuntimeStore(hass, 1, store_key, atomic_writes=True).async_load()
    assert durable["cascade_state"]["chain"]["terminal_test_restore"]["actors"][
        "switch.gate"
    ]
    assert owner.hass.states.values["switch.gate"].state == "off"
    owner._actuation_shutdown = True
    running.cancel()
    release.set()
    await asyncio.gather(running, return_exceptions=True)
    owner._actuation_shutdown = False
    owner._cascade_state = durable["cascade_state"]
    owner.calls.clear()
    new = owner.cascade_manager = CascadeManager(owner)
    owner._store = _RuntimeStore(hass, 1, store_key, atomic_writes=True)
    if failed_write:

        async def reject(_data):
            raise WriteError("simulated disk full")

        monkeypatch.setattr(owner._store, "_async_write_data", reject)
    await new.async_recover_terminal_tests()
    assert not any(desired for _, desired in owner.calls)
    if failed_write:
        assert new._state("chain")["terminal_test"]["state"] == "failed"
        assert new._state("chain").get("terminal_test_safety_pending")
        return
    deadline = now + timedelta(minutes=15)
    on_disk = await _RuntimeStore(hass, 1, store_key, atomic_writes=True).async_load()
    saved = on_disk["cascade_state"]["chain"]
    assert saved["terminal_test_restore"]["not_before"] == deadline.isoformat()
    freezer.move_to(deadline)
    await new.async_recover_terminal_tests()
    assert owner.calls.count(("switch.gate", True)) == 1


@pytest.mark.parametrize("fail_at", ["finish", "revoke", "stopped"])
async def test_terminal_test_write_receipt_controls_recovery(fail_at, monkeypatch):
    """Missing receipts must not silently complete a test or prevent Safe-OFF."""
    owner = _Coordinator(dt_util.utcnow())
    manager = owner.cascade_manager = CascadeManager(owner)
    state = manager._state("chain")
    receipts = []

    async def record(_cid, snapshot):
        marker = bool(state.get("terminal_test_safety_pending"))
        receipts.append((marker, snapshot is not None))
        if fail_at == "finish" and snapshot is None:
            raise OSError("disk unavailable")
        return (fail_at, marker) not in (("revoke", True), ("stopped", False))

    owner.async_book_terminal_test = record
    if fail_at == "finish":
        monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
        monkeypatch.setattr(manager, "_wait_for_terminal_proof", AsyncMock())
        with pytest.raises(HomeAssistantError, match="Could not save terminal test"):
            await manager.async_test_terminal("chain")
        assert receipts == [(False, True), (False, False)]
    else:
        state["terminal_test_restore"] = manager._terminal_test_snapshot(
            manager._topology("chain")
        )
        owner.hass.states.values["switch.input"].state = "on"
        await manager.async_safety_off_active("guard", dt_util.utcnow())
        assert ("switch.input", False) in owner.calls
        assert receipts == [(True, False), (False, False)]
        if fail_at == "revoke":
            assert not state.get("terminal_test_safety_pending")
            return
    assert state["terminal_test_safety_pending"]
    assert state["terminal_test"]["state"] == "failed"
    assert not manager.terminal_test_available("chain")


@pytest.mark.parametrize("shared", [False, True])
async def test_external_pulse_during_terminal_pause_invalidates_restore(
    shared, monkeypatch, freezer
):
    """The final vector alone cannot prove continuity of the OFF interval."""
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", Mock())
    from homeassistant.core import State

    owner = _Coordinator(dt_util.utcnow(), shared=shared)
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    owner.entry.subentries["b1"].data[CONF_LOAD_MIN_OFF_MIN] = 15
    for actor in ("switch.input", "switch.gate", "switch.output"):
        owner.hass.states.values[actor].state = "on"
    monkeypatch.setattr(manager, "_wait_for_fresh_member", AsyncMock())
    monkeypatch.setattr(manager, "_wait_for_terminal_proof", AsyncMock())
    with pytest.raises(HomeAssistantError, match="waiting for its minimum off"):
        await manager.async_test_terminal("chain")
    owner.calls.clear()
    actor = "switch.output" if shared else "switch.gate"
    for delay, value in [
        (897, "off" if shared else "on"),
        (2, "on" if shared else "off"),
    ]:
        freezer.tick(timedelta(seconds=delay))
        old = owner.hass.states.values[actor]
        new = owner.hass.states.values[actor] = State(actor, value)
        manager.observe_actor_feedback(
            SimpleNamespace(data={"old_state": old, "new_state": new})
        )
    freezer.tick(timedelta(seconds=1))
    await manager.async_recover_terminal_tests()
    assert not any(desired for _, desired in owner.calls)
    assert "terminal_test_restore" not in state
    if shared:
        assert state["hands_off"]
        assert not owner.calls
    else:
        assert state["fault"]


@pytest.mark.parametrize(
    "event",
    [
        "crash",
        "during",
        "own",
        "shared_crash",
        "recovered",
        "rebound",
        "attribute",
        "cold",
        "cold_unknown",
        "cold_marker",
        "cold_rejected",
        "cold_raised",
        "loss",
        "removed",
        "mixed",
    ],
)
async def test_live_terminal_edges_compete_with_pending_restore(
    hass, hass_storage, freezer, monkeypatch, event
):
    """Restart from disk or deliver an external pulse during the root service."""
    from homeassistant.helpers.event import async_track_state_change_event

    from custom_components.battery_manager.coordinator import _RuntimeStore

    shared = event in (
        "shared_crash",
        "attribute",
        "mixed",
        "loss",
        "removed",
    ) or event.startswith("cold")
    owner = _Coordinator(
        dt_util.utcnow(), shared=shared, shared_input=event in ("recovered", "rebound")
    )
    owner.hass = hass
    owner.entry.subentries["b1"].data[CONF_LOAD_MIN_OFF_MIN] = 15
    manager = owner.cascade_manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    topology = manager._topology("chain")
    actors = manager._terminal_test_actors(topology)
    for actor in actors:
        hass.states.async_set(
            actor, "on" if shared and actor == "switch.output" else "off"
        )
    await hass.async_block_till_done()
    snapshot = manager._terminal_test_snapshot(topology)
    manager._prepare_restore_vector(snapshot)
    if event in ("recovered", "rebound"):
        snapshot["actors"]["switch.output"] = True
    snapshot["actors"].update({"switch.input": True, "switch.gate": True})
    deadline = dt_util.utcnow() + timedelta(minutes=15)
    snapshot["not_before"] = deadline.isoformat()
    state["terminal_test_restore"] = snapshot
    state["actor_off_since"] = dict.fromkeys(actors, dt_util.utcnow().isoformat())
    owner._control_ready = True
    key = "battery_manager.competing_edges"
    owner._store = _RuntimeStore(hass, 1, key, atomic_writes=True)
    owner._persistent_payload = lambda: {
        "cascade_state": owner.cascade_manager.persistent_state_snapshot()
    }
    owner.async_book_terminal_test = (
        BatteryManagerCoordinator.async_book_terminal_test.__get__(owner)
    )
    assert await owner.async_book_terminal_test("chain", snapshot)

    async def pulse():
        actor = "switch.output" if shared else "switch.gate"
        hass.states.async_set(actor, "off" if shared else "on")
        await hass.async_block_till_done()
        freezer.tick(timedelta(seconds=2))
        hass.states.async_set(actor, "on" if shared else "off")
        await hass.async_block_till_done()

    async def send(entity, desired, **kwargs):
        owner.calls.append((entity, desired))
        hass.states.async_set(
            entity, "on" if desired else "off", context=kwargs.get("context")
        )
        await hass.async_block_till_done()
        if event in ("removed", "loss") and entity == "switch.input" and desired:
            if event == "removed":
                hass.states.async_remove("switch.output")
            else:
                hass.states.async_set("switch.output", "unavailable")
            await hass.async_block_till_done()
        if event == "during" and entity == "switch.input" and desired:
            await pulse()
        if desired and event == "recovered" and entity == "switch.input":
            return False  # Device acted, service reported failure.
        if desired and (event, entity) in (
            ("recovered", "switch.gate"),
            ("rebound", "switch.input"),
        ):
            hass.states.async_set("switch.input", "off")
            await hass.async_block_till_done()
        return True

    owner._switch_entity = send
    if event == "rebound":
        monkeypatch.setattr(
            manager, "_wait_actor_state", AsyncMock(side_effect=TimeoutError)
        )
    cancel = async_track_state_change_event(
        hass, list(actors), manager.observe_actor_feedback
    )
    try:
        if event == "mixed":
            freezer.move_to(deadline - timedelta(seconds=3))
            hass.states.async_set("switch.input", "on")
            await hass.async_block_till_done()
            await pulse()
        if event in ("crash", "shared_crash", "attribute") or event.startswith("cold"):
            freezer.move_to(deadline - timedelta(seconds=3))
            if event == "attribute":
                hass.states.async_set("switch.output", "on", {"power": 1})
                await hass.async_block_till_done()
            elif not event.startswith("cold"):
                await pulse()
            owner._store = _RuntimeStore(hass, 1, key, atomic_writes=True)
            owner._cascade_state = (await owner._store.async_load())["cascade_state"]
            if event == "cold_unknown":
                hass.states.async_set("switch.input", "unavailable")
                await hass.async_block_till_done()
            if event == "cold_marker":
                owner._cascade_state["chain"]["terminal_test_restore"][
                    "foreign_actor"
                ] = "switch.input"
            if event.startswith("cold"):
                owner._cascade_state["chain"]["terminal_test_restore"][
                    "prepared_session"
                ] = "expired"
            cancel()
            manager = owner.cascade_manager = CascadeManager(owner)
            cancel = async_track_state_change_event(
                hass, list(actors), manager.observe_actor_feedback
            )
            monkeypatch.setattr(manager, "_schedule_proof_refresh", Mock())
        if event in ("cold_rejected", "cold_raised"):
            book = owner.async_book_terminal_test

            async def fail_handover(cid, pending):
                if pending is not None:
                    return await book(cid, pending)
                if event == "cold_raised":
                    raise OSError("Temporary storage failure")
                return False

            owner.async_book_terminal_test = fail_handover
            await manager.async_recover_terminal_tests()
            assert manager._state("chain")["hands_off"]
            assert not owner.calls
            assert manager._state("chain")["terminal_handover_save_pending"]
            assert not manager._state("chain").get("terminal_test_safety_pending")
            owner.async_book_terminal_test = book
        freezer.move_to(deadline)
        await manager.async_recover_terminal_tests()
        if event in ("own", "attribute"):
            assert owner.calls == [("switch.input", True), ("switch.gate", True)]
            assert manager._state("chain")["terminal_test"]["state"] == "recovered"
        elif shared or event in ("recovered", "rebound"):
            expected = (
                []
                if shared and event not in ("loss", "removed")
                else [("switch.input", True)]
            )
            if event == "recovered":
                expected.append(("switch.gate", True))
                assert (
                    manager._state("chain")["actor_recovery"]["status"] == "succeeded"
                )
            assert owner.calls == expected
            assert manager._state("chain")["hands_off"]
            assert "terminal_test_restore" not in manager._state("chain")
            stored = (
                await _RuntimeStore(hass, 1, key, atomic_writes=True).async_load()
            )["cascade_state"]["chain"]
            assert stored["hands_off"]
            assert "terminal_test_restore" not in stored
            assert "terminal_handover_save_pending" not in stored
        elif event == "during":
            assert ("switch.gate", True) not in owner.calls
            assert manager._state("chain")["fault"]
        else:
            assert owner.calls == []
            blocked = manager._state("chain")["terminal_test_restore"]
            assert dt_util.parse_datetime(
                blocked["not_before"]
            ) >= deadline + timedelta(seconds=899)
    finally:
        cancel()


@pytest.mark.parametrize(
    ("change", "result", "fault"),
    [
        ("unavailable", "failed", "terminal_test_recovery_failed"),
        ("on", "aborted", "exclusive_actor_changed_externally"),
        ("revoked", "aborted", None),
        ("generation", "aborted", None),
    ],
)
async def test_exclusive_restore_rechecks_prepared_vector_and_rights(
    monkeypatch, change, result, fault
):
    """No other actor may start when one exclusive target loses authority."""
    notify = Mock()
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", notify)
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    snapshot = manager._terminal_test_snapshot(manager._topology("chain"))
    manager._prepare_restore_vector(snapshot)
    snapshot["actors"]["switch.input"] = True
    state["terminal_test_restore"] = snapshot
    if change == "revoked":
        snapshot["revoked"] = True
    elif change == "generation":
        state["control_generation"] = 1
    else:
        owner.hass.states.values["switch.gate"].state = change

    await manager.async_recover_terminal_tests()
    assert state["terminal_test"]["state"] == result
    if fault:
        assert (
            notify.call_args_list[0].kwargs["translation_key"]
            == f"cascade_fault_{fault}"
        )
    else:
        notify.assert_not_called()
    assert state.get("fault") == fault
    assert "terminal_test_restore" not in state
    assert not any(desired for _, desired in owner.calls)
    if change == "on":
        assert ("switch.gate", False) in owner.calls
    owner.calls.clear()
    await manager.async_recover_terminal_tests()
    assert owner.calls == []


@pytest.mark.parametrize(
    "interruption", ["topology", "vector", "stop", "permission", "missing"]
)
async def test_restart_revalidates_legacy_terminal_recovery(monkeypatch, interruption):
    """The pre-checkpoint format has no prepared edges after power loss."""
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    notify = Mock()
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", notify)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    snapshot = manager._terminal_test_snapshot(manager._topology("chain"))
    snapshot["actors"]["switch.input"] = True
    state["terminal_test_restore"] = snapshot
    if interruption == "topology":
        owner.entry.subentries.pop("leaf")
    elif interruption == "vector":
        snapshot["actors"].pop("switch.gate")
    elif interruption == "stop":
        owner.hass.states.values["switch.leaf"].state = "on"
        owner._switch_entity = AsyncMock(return_value=False)
        monkeypatch.setattr(
            manager, "_wait_actor_state", AsyncMock(side_effect=TimeoutError)
        )
    elif interruption == "permission":

        async def operator_release(_cid, _snapshot):
            owner._load_bm_enabled = {"b1": False}
            return True

        owner.async_book_terminal_test = operator_release
        with pytest.raises(asyncio.CancelledError):
            await manager.async_recover_terminal_tests()
        assert owner.calls == []
        return
    else:
        owner.hass.states.values["switch.input"].state = "unavailable"
        await manager.async_recover_terminal_tests()
        assert state["terminal_test_restore"] is snapshot
        assert owner.calls == []
        owner.hass.states.values["switch.input"].state = "on"
        await manager.async_recover_terminal_tests()
        assert state["terminal_test"]["state"] == "recovered"
        assert not any(desired for _, desired in owner.calls)
        return
    await manager.async_recover_terminal_tests()
    assert state["terminal_test"]["state"] == "failed"
    assert "terminal_test_restore" not in state
    assert (
        notify.call_args_list[0].kwargs["translation_key"]
        == "cascade_fault_terminal_test_recovery_failed"
    )
    assert not any(desired for _, desired in owner.calls)
    if interruption == "stop":
        assert owner._switch_entity.await_args_list
        assert all(not call.args[1] for call in owner._switch_entity.await_args_list)


@pytest.mark.parametrize("existing_protection", [False, True])
async def test_global_protection_distinguishes_queued_test_from_switch_authority(
    existing_protection,
):
    """A test waiting for the actor lock has not taken physical ownership."""
    now = dt_util.utcnow()
    owner = _Coordinator(now, shared=True)
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=False, phase="idle")
    owner.hass.states.values["switch.output"].state = "on"

    await manager.async_safety_off_active("grid unavailable", now)
    assert owner.calls == []

    waiting = asyncio.Event()

    class ObservedLock(asyncio.Lock):
        async def acquire(self):
            if self.locked():
                waiting.set()
            return await super().acquire()

    lock = manager._locks["chain"] = ObservedLock()
    async with lock:
        terminal_test = asyncio.create_task(manager.async_test_terminal("chain"))
        await waiting.wait()
        assert "terminal_test_restore" not in state
        assert state["claims"] == {}
        if existing_protection:
            state["terminal_test_safety_pending"] = True
        safety = asyncio.create_task(
            manager.async_safety_off_active("grid unavailable", now)
        )
        with pytest.raises(asyncio.CancelledError):
            await terminal_test
    await safety

    assert manager._terminal_test_tasks == {}
    assert "terminal_test_restore" not in state
    assert "terminal_test_safety_pending" not in state
    assert owner.calls == ([("switch.output", False)] if existing_protection else [])
    output = owner.hass.states.get("switch.output")
    assert output.state == ("off" if existing_protection else "on")


@pytest.mark.parametrize("final_receipt", [False, True])
async def test_disable_revokes_recovery_before_next_actor_command(final_receipt):
    """Wait for an already dispatched ON, then stop it without restarting peers."""
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    snapshot = manager._terminal_test_snapshot(manager._topology("chain"))
    snapshot["actors"].update({"switch.input": True, "switch.gate": True})
    state["terminal_test_restore"] = snapshot
    dispatched, revoked = asyncio.Event(), asyncio.Event()
    receipts = []
    switch = owner._switch_entity

    def save():
        if snapshot.get("revoked"):
            revoked.set()

    async def book(_cid, pending):
        safety_pending = bool(state.get("terminal_test_safety_pending"))
        receipts.append((pending is not None, safety_pending))
        return pending is not None or safety_pending or final_receipt

    async def send(entity, desired, **kwargs):
        if entity == "switch.input" and desired:
            dispatched.set()
            await revoked.wait()
        return await switch(entity, desired, **kwargs)

    owner._save_persistent_state = save
    owner.async_book_terminal_test = book
    owner._switch_entity = send
    recovery = asyncio.create_task(manager.async_recover_terminal_tests())
    await dispatched.wait()
    deactivation = asyncio.create_task(manager.async_set_enabled("chain", False))
    with pytest.raises(asyncio.CancelledError):
        await recovery
    assert await deactivation is final_receipt

    assert snapshot["revoked"]
    assert owner.calls == [("switch.input", True), ("switch.input", False)]
    assert owner.hass.states.get("switch.input").state == "off"
    assert owner.hass.states.get("switch.gate").state == "off"
    assert receipts == [
        (True, False),
        (False, True),
        (False, False),
        (False, not final_receipt),
    ]
    assert not state["enabled"]
    assert "terminal_test_restore" not in state
    assert bool(state.get("terminal_test_safety_pending")) is not final_receipt
    assert state["terminal_test"]["state"] == ("aborted" if final_receipt else "failed")


async def test_prepared_restore_rechecks_shared_edge_after_last_confirmation(
    hass, freezer
):
    """The final pull check detects a common output pulse without its listener."""
    owner = _Coordinator(dt_util.utcnow(), shared=True)
    owner.hass = hass
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    for actor, actual in (
        ("switch.input", "on"),
        ("switch.gate", "off"),
        ("switch.output", "on"),
        ("switch.leaf", "off"),
    ):
        hass.states.async_set(actor, actual)
    snapshot = manager._terminal_test_snapshot(manager._topology("chain"))
    snapshot["actors"]["switch.leaf"] = True
    manager._prepare_restore_vector(snapshot)
    state["terminal_test_restore"] = snapshot

    async def send(entity, desired, **kwargs):
        owner.calls.append((entity, desired))
        hass.states.async_set(
            entity, "on" if desired else "off", context=kwargs.get("context")
        )
        if entity == "switch.leaf" and desired:
            freezer.tick(timedelta(seconds=1))
            hass.states.async_set("switch.output", "off")
            freezer.tick(timedelta(seconds=1))
            hass.states.async_set("switch.output", "on")
        return True

    owner._switch_entity = send
    await manager.async_recover_terminal_tests()
    assert owner.calls == [("switch.leaf", True)]
    assert state["hands_off"]
    assert not state["enabled"]
    assert state["terminal_test"]["state"] == "aborted"
    assert "terminal_test_restore" not in state
    assert "terminal_test_safety_pending" not in state
    assert hass.states.get("switch.output").state == "on"
    await manager.async_recover_terminal_tests()
    assert owner.calls == [("switch.leaf", True)]


@pytest.mark.parametrize(
    ("failure", "targets", "initially_on", "minimum_off"),
    [
        (("switch.gate", False), ("switch.input",), ("switch.gate",), 0),
        (("switch.input", False), ("switch.gate",), ("switch.input",), 15),
        (("switch.input", True), ("switch.input", "switch.gate"), (), 0),
        (("switch.gate", True), ("switch.gate", "switch.output"), (), 0),
    ],
)
async def test_legacy_recovery_stops_at_unconfirmed_actor(
    monkeypatch, freezer, failure, targets, initially_on, minimum_off
):
    """A missing break or make confirmation blocks all following ON commands."""
    notify = Mock()
    monkeypatch.setattr(cascade_manager_module.ir, "async_create_issue", notify)
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root")
    owner.entry.subentries["b1"].data[CONF_LOAD_MIN_OFF_MIN] = minimum_off
    for actor in targets:
        owner.hass.states.get(actor).state = "on"
    snapshot = manager._terminal_test_snapshot(manager._topology("chain"))
    state["terminal_test_restore"] = snapshot
    for actor in set(targets) | set(initially_on):
        owner.hass.states.get(actor).state = "on" if actor in initially_on else "off"
    switch = owner._switch_entity

    async def send(entity, desired, **kwargs):
        if not owner.calls and (entity, desired) == failure:
            owner.calls.append(failure)
            return False
        return await switch(entity, desired, **kwargs)

    async def refresh(*args, **kwargs):
        raise OSError("Actor gateway unavailable during refresh")

    owner._switch_entity = send
    owner.hass.services = SimpleNamespace(async_call=refresh)
    await manager.async_recover_terminal_tests()
    assert owner.calls[0] == failure
    assert all(not desired for _, desired in owner.calls[1:])
    assert all(owner.hass.states.get(actor).state == "off" for actor in initially_on)
    assert state["terminal_test"]["state"] == "failed"
    assert state["fault"] == "terminal_test_recovery_failed"
    assert "terminal_test_restore" not in state
    assert notify.call_args.kwargs["translation_key"] == (
        "cascade_fault_terminal_test_recovery_failed"
    )


@pytest.mark.parametrize("blocked_by", ["minimum_off", "write_rejected", "write_error"])
async def test_terminal_test_requires_starting_permission_before_actor_writes(
    freezer, blocked_by
):
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root", source="pv")
    receipts = []

    async def book(_cid, snapshot):
        receipts.append(snapshot is not None)
        if snapshot is not None and blocked_by == "write_error":
            raise OSError("Terminal snapshot disk unavailable")
        return snapshot is None

    owner.async_book_terminal_test = book
    if blocked_by == "minimum_off":
        owner.entry.subentries["b1"].data[CONF_LOAD_MIN_OFF_MIN] = 15
        state["actor_off_since"] = {"switch.input": dt_util.utcnow().isoformat()}
    expected_error = {
        "minimum_off": "minimum off interval",
        "write_rejected": "could not persist its actor snapshot",
        "write_error": "Terminal snapshot disk unavailable",
    }
    with pytest.raises(HomeAssistantError, match=expected_error[blocked_by]):
        await manager.async_test_terminal("chain")
    assert receipts == ([] if blocked_by == "minimum_off" else [True, False])
    assert owner.calls == []
    assert state["phase"] == "root"
    assert state["source"] == "pv"
    assert "terminal_test_restore" not in state
    assert "terminal_test_safety_pending" not in state
    assert manager._terminal_test_tasks == {}


async def test_manual_abort_waits_for_current_terminal_restore(freezer):
    """A second diagnostic request waits for the already authorised break path."""
    now = dt_util.utcnow()
    owner = _Coordinator(now)
    manager = CascadeManager(owner)
    owner.entry.subentries["leaf"].data.update(
        {CONF_LOAD_POWER_ENTITY: "sensor.leaf_power", CONF_LOAD_POWER_W: 400.0}
    )
    states = owner.hass.states.values
    states["sensor.leaf_power"] = SimpleNamespace(
        state="0", attributes={}, last_updated=now, last_reported=now
    )
    restoring, resume = asyncio.Event(), asyncio.Event()
    switch = owner._switch_entity

    def publish(sensor, value):
        freezer.tick(timedelta(seconds=1))
        telemetry = states[sensor]
        telemetry.state = value
        telemetry.last_updated = telemetry.last_reported = dt_util.utcnow()

    async def send(entity, desired, **kwargs):
        if entity == "switch.leaf" and not desired:
            restoring.set()
            await resume.wait()
        confirmed = await switch(entity, desired, **kwargs)
        if entity == "switch.input" and desired:
            publish("sensor.soc", "91")
        elif entity == "switch.leaf" and desired:
            publish("sensor.leaf_power", "200")
        return confirmed

    owner._switch_entity = send
    test = asyncio.create_task(manager.async_test_terminal("chain"))
    await restoring.wait()
    asyncio.get_running_loop().call_soon(resume.set)
    await manager.async_test_terminal("chain")
    assert test.cancelled()
    assert owner.calls == [
        ("switch.input", True),
        ("switch.output", True),
        ("switch.leaf", True),
        ("switch.leaf", False),
        ("switch.output", False),
        ("switch.input", False),
    ]
    state = manager._state("chain")
    assert state["terminal_test"]["state"] == "aborted"
    assert state["phase"] == "idle"
    assert "terminal_test_restore" not in state
    assert "terminal_test_safety_pending" not in state


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("cleanup_receipt", [False, True])
async def test_protection_during_first_terminal_booking_keeps_prior_authority(
    enabled, cleanup_receipt
):
    """Cancel the locked test before its first receipt and retry only storage."""
    now = dt_util.utcnow()
    owner = _Coordinator(now, shared=True)
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=enabled, phase="idle", source="pv")
    owner.hass.states.values["switch.output"].state = "on"
    initial_write = asyncio.Event()
    receipts = []

    async def book(_cid, snapshot):
        receipts.append(snapshot is not None)
        if snapshot is not None:
            initial_write.set()
            await asyncio.Future()
        return cleanup_receipt

    owner.async_book_terminal_test = book
    test = asyncio.create_task(manager.async_test_terminal("chain"))
    await initial_write.wait()
    snapshot = state["terminal_test_restore"]
    assert state["claims"] == {}
    assert owner.calls == []

    await manager.async_safety_off_active("grid unavailable", now)

    assert test.cancelled()
    assert snapshot["revoked"]
    assert owner.calls == ([("switch.output", False)] if enabled else [])
    assert receipts == [True, False]
    assert "terminal_test_restore" not in state
    assert "terminal_test_safety_pending" not in state
    assert state["phase"] == "idle"
    if not enabled:
        assert state["source"] == "pv"

    assert manager.terminal_test_available("chain") is cleanup_receipt
    expected_receipts = [True, False] if cleanup_receipt else [True, False, False]
    cleanup_receipt = True
    calls = owner.calls.copy()
    await manager.async_recover_terminal_tests()
    assert owner.calls == calls
    assert manager.terminal_test_available("chain")
    assert receipts == expected_receipts


async def test_unstarted_terminal_cleanup_retries_through_normal_safety_plan(
    hass, hass_storage, monkeypatch
):
    """An interrupted initial write and failed removal leave only a storage debt."""
    from homeassistant.util.file import WriteError

    from custom_components.battery_manager.coordinator import _RuntimeStore

    now = dt_util.utcnow()
    owner = _Coordinator(now, shared=True)
    manager = owner.cascade_manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root", source="pv")
    owner.hass.states.values["switch.output"].state = "on"
    key = "battery_manager.unstarted_cleanup"
    owner._control_ready = True
    owner._store = _RuntimeStore(hass, 1, key, atomic_writes=True)
    owner._persistent_payload = lambda: {
        "cascade_state": manager.persistent_state_snapshot()
    }
    owner.async_book_terminal_test = (
        BatteryManagerCoordinator.async_book_terminal_test.__get__(owner)
    )
    initial_write, release = asyncio.Event(), asyncio.Event()
    cleanup_write, finish_cleanup = asyncio.Event(), asyncio.Event()
    writes = []
    write = owner._store._async_write_data

    async def write_with_failed_removal(data):
        stored = data["data"]["cascade_state"]["chain"]
        writes.append("terminal_test_restore" in stored)
        if len(writes) == 1:
            initial_write.set()
            await release.wait()
        if len(writes) == 2:
            raise WriteError("simulated failure to remove initial booking")
        if len(writes) == 3:
            cleanup_write.set()
            await finish_cleanup.wait()
        await write(data)

    monkeypatch.setattr(owner._store, "_async_write_data", write_with_failed_removal)
    test = asyncio.create_task(manager.async_test_terminal("chain"))
    await initial_write.wait()
    asyncio.get_running_loop().call_soon(release.set)
    await manager.async_test_terminal("chain")
    assert test.cancelled()
    assert owner.calls == []
    assert state["source"] == "pv"
    assert state["phase"] == "root"
    assert not manager.terminal_test_available("chain")
    assert "terminal_test_safety_pending" not in state
    durable = await _RuntimeStore(hass, 1, key, atomic_writes=True).async_load()
    assert "terminal_test_restore" in durable["cascade_state"]["chain"]

    state.update(phase="running", source="b1", claims={"switch.output": True})
    owner.hass.states.get("switch.leaf").state = "on"
    state["claims"]["switch.leaf"] = True
    plan = _aux_plan(now)
    plan.cascade_id = "chain"
    config = SimpleNamespace(cascades=(SimpleNamespace(cascade_id="chain"),))
    result = SimpleNamespace(cascade_plans=(plan,))
    loads = (SurplusLoadState("b1", soc_percent=90), SurplusLoadState("leaf"))
    applying = asyncio.create_task(manager.async_apply(config, result, loads, now))
    await cleanup_write.wait()
    try:
        assert owner.calls == []
        assert not manager.terminal_test_available("chain")
        with pytest.raises(HomeAssistantError, match="Terminal test needs"):
            await manager.async_test_terminal("chain")
        await manager.async_safety_off_active("grid unavailable", now)
        assert owner.calls == [("switch.leaf", False), ("switch.output", False)]
        assert not applying.done()
    finally:
        finish_cleanup.set()
        await applying
    assert writes == [True, False, False]
    assert manager.terminal_test_available("chain")
    durable = await _RuntimeStore(hass, 1, key, atomic_writes=True).async_load()
    saved = durable["cascade_state"]["chain"]
    assert "terminal_test_cleanup_pending" not in saved
    assert "terminal_test_restore" not in saved


async def test_first_terminal_receipt_does_not_restore_released_generation():
    """A late receipt must preserve the newer manual source and phase."""
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="root", source="pv")
    initial_write, release = asyncio.Event(), asyncio.Event()
    receipts = []

    async def book(_cid, snapshot):
        receipts.append(snapshot is not None)
        if snapshot is not None:
            initial_write.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
        return True

    owner.async_book_terminal_test = book
    test = asyncio.create_task(manager.async_test_terminal("chain"))
    await initial_write.wait()
    owner._load_bm_enabled = {"b1": False}
    manager.release_member_control("b1")
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await test

    assert receipts == [True, False]
    assert state["control_generation"] == 1
    assert state["phase"] == "idle"
    assert state["source"] is None
    assert state["terminal_test"]["state"] == "aborted"
    assert "terminal_test_restore" not in state
    assert "terminal_test_safety_pending" not in state
    assert owner.calls == []


@pytest.mark.parametrize("storage_debt", [False, True])
async def test_active_aux_plan_withdrawal_survives_terminal_cleanup_failure(
    storage_debt,
):
    now = dt_util.utcnow()
    owner = _Coordinator(now, shared=True)
    manager = CascadeManager(owner)
    state = manager._state("chain")
    state.update(enabled=True, phase="running", source="b1")
    for actor in ("switch.output", "switch.leaf"):
        owner.hass.states.get(actor).state = "on"
        state["claims"][actor] = True
    owner.hass.states.get("sensor.soc").state = "10"
    receipts = []

    async def reject(_cid, snapshot):
        receipts.append(snapshot is not None)
        return False

    if storage_debt:
        owner.async_book_terminal_test = reject
        with pytest.raises(HomeAssistantError, match="Could not save terminal test"):
            await manager.async_test_terminal("chain")
        assert not manager.terminal_test_available("chain")
    assert owner.calls == []
    loads = (SurplusLoadState("b1", soc_percent=10), SurplusLoadState("leaf"))
    cascade = SimpleNamespace(cascade_id="chain", flows=())
    config = SimpleNamespace(cascades=(cascade,))
    result = SimpleNamespace(cascade_plans=(cascade,))
    await manager.async_apply(config, result, loads, now)
    assert owner.calls == [("switch.leaf", False), ("switch.output", False)]
    assert state["phase"] == "complete"
    await manager.async_apply(config, result, loads, now)
    assert owner.calls == [("switch.leaf", False), ("switch.output", False)]
    assert receipts == ([True, False, False, False] if storage_debt else [])


@pytest.mark.parametrize("restart_receipt", [False, True])
async def test_restart_discards_unchanged_unstarted_terminal_vector_without_claiming(
    hass, hass_storage, monkeypatch, restart_receipt
):
    from homeassistant.util.file import WriteError

    from custom_components.battery_manager.coordinator import _RuntimeStore

    owner = _Coordinator(dt_util.utcnow(), shared=True)
    manager = owner.cascade_manager = CascadeManager(owner)
    for actor in ("switch.output", "switch.leaf"):
        owner.hass.states.get(actor).state = "on"
    key = "battery_manager.initial_vector"
    owner._control_ready = True
    owner._store = _RuntimeStore(hass, 1, key, atomic_writes=True)
    owner._persistent_payload = lambda: {
        "cascade_state": owner.cascade_manager.persistent_state_snapshot()
    }
    owner.async_book_terminal_test = (
        BatteryManagerCoordinator.async_book_terminal_test.__get__(owner)
    )
    stored, release = asyncio.Event(), asyncio.Event()
    write = owner._store._async_write_data

    async def interrupted_write(data):
        if stored.is_set():
            raise WriteError("simulated failure to remove initial booking")
        await write(data)
        stored.set()
        await release.wait()

    monkeypatch.setattr(owner._store, "_async_write_data", interrupted_write)
    test = asyncio.create_task(manager.async_test_terminal("chain"))
    await stored.wait()
    # The store drains its running write on cancellation before compensating.
    asyncio.get_running_loop().call_soon(release.set)
    await manager.async_test_terminal("chain")
    assert test.cancelled()
    assert owner.calls == []

    owner._store = _RuntimeStore(hass, 1, key, atomic_writes=True)
    owner._cascade_state = (await owner._store.async_load())["cascade_state"]
    restart = owner.cascade_manager = CascadeManager(owner)
    state = restart._state("chain")
    assert state["terminal_test_restore"]["actors"]["switch.leaf"]
    assert not state["enabled"]

    async def reject(_data):
        raise WriteError("simulated restart cleanup failure")

    if not restart_receipt:
        monkeypatch.setattr(owner._store, "_async_write_data", reject)
    await restart.async_recover_terminal_tests()
    assert owner.calls == []
    assert state["claims"] == {}
    assert all(
        owner.hass.states.get(actor).state == "on"
        for actor in ("switch.output", "switch.leaf")
    )
    assert "terminal_test_restore" not in state
    assert "terminal_test_safety_pending" not in state
    assert restart.terminal_test_available("chain") is restart_receipt


async def test_cancelled_terminal_cleanup_keeps_the_storage_only_retry():
    now = dt_util.utcnow()
    owner = _Coordinator(now, shared=True)
    manager = CascadeManager(owner)
    state = manager._state("chain")
    owner.hass.states.get("switch.output").state = "on"
    initial_write, cleanup_write = asyncio.Event(), asyncio.Event()
    receipts = []

    async def book(_cid, snapshot):
        receipts.append(snapshot is not None)
        if len(receipts) <= 2:
            (initial_write if snapshot is not None else cleanup_write).set()
            await asyncio.Future()
        return True

    owner.async_book_terminal_test = book
    test = asyncio.create_task(manager.async_test_terminal("chain"))
    await initial_write.wait()
    abort = asyncio.create_task(manager.async_test_terminal("chain"))
    await cleanup_write.wait()
    assert test in manager._terminal_cleanup_writes
    async with asyncio.timeout(2):
        await manager.async_safety_off_active("grid unavailable", now)
        await abort
    assert test.cancelled()
    assert not manager._terminal_cleanup_writes
    assert state["terminal_test_cleanup_pending"]
    assert not manager.terminal_test_available("chain")
    assert not state.get("terminal_test_safety_pending")
    assert "terminal_test_restore" not in state
    assert owner.calls == []

    await manager.async_recover_terminal_tests()
    assert receipts == [True, False, False]
    assert manager.terminal_test_available("chain")
    assert owner.calls == []


async def test_queued_terminal_diagnosis_rechecks_start_conditions_at_lock():
    owner = _Coordinator(dt_util.utcnow())
    manager = CascadeManager(owner)
    state = manager._state("chain")
    waiting = asyncio.Event()

    class ObservedLock(asyncio.Lock):
        async def acquire(self):
            if self.locked():
                waiting.set()
            return await super().acquire()

    lock = manager._locks["chain"] = ObservedLock()
    async with lock:
        test = asyncio.create_task(manager.async_test_terminal("chain"))
        await waiting.wait()
        state["terminal_test_cleanup_pending"] = True

    with pytest.raises(HomeAssistantError, match="Terminal test needs"):
        await test
    assert owner.calls == []
    assert state["terminal_test_cleanup_pending"]
    assert "terminal_test_restore" not in state
