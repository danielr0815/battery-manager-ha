"""Grid orders exercised through Home Assistant services, state and storage."""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import (
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STOP,
    EVENT_STATE_CHANGED,
)
from homeassistant.core import Context, CoreState, Event
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager import (
    _OWNER,
    async_remove_entry,
    grid_setpoint,
    grid_storage,
)
from custom_components.battery_manager import (
    coordinator as coordinator_module,
)
from custom_components.battery_manager import grid_charge as gc
from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager.const import (
    ACTOR_CONFIRM_TIMEOUT_S,
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_FEEDIN_ENABLED,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CHARGING_FEEDBACK_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_INPUT_OFF_POLICY,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_OVERHEAD_W,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_SOC_ENTITY,
    CONF_LOAD_TARGET_SOC,
    CONF_LOAD_WAKE_TIMEOUT_S,
    CONF_RESERVE_GRID_ENTITY,
    CONF_SOC_ENTITY,
    DOMAIN,
    INPUT_OFF_POLICY_ALWAYS,
    INPUT_OFF_POLICY_AUTO,
    LEARNED_STORE_KEY,
    LEARNED_STORE_MAJOR,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.entity import ensure_devices
from custom_components.battery_manager.load_actuation import (
    ActorRequest,
    reconcile_feedback,
)
from custom_components.battery_manager.runtime_restore import (
    load_ownership,
    pending_actions,
)
from custom_components.battery_manager.schema_compat import vol
from custom_components.battery_manager.sensor import (
    GridChargeSensor,
)
from custom_components.battery_manager.sensor import (
    async_setup_entry as async_setup_sensors,
)

NOW = datetime(2026, 12, 27, 21, tzinfo=UTC)
GRID = "sensor.grid_w"
GRID_AVAILABLE = "binary_sensor.grid_up"
SOC = "sensor.main_soc"
BATTERY = "sensor.battery_w"
AC = "sensor.ac_output_w"
INHIBIT = "switch.ac_charge_disable"
ACTOR = "number.ess_setpoint"
HELPER = "input_number.ess_setpoint"
READBACK = "sensor.ess_setpoint"
LIMIT = "number.inverter_limit"
LIMIT_FEEDBACK = "switch.discharge_disabled"
BMS = "binary_sensor.bms_charge_allowed"
AUTOMATION = "automation.ac_charge_disable"
LEGACY_KEY = "grid_charge_automation"
PLUG = "switch.portable_input"
GATE = "switch.portable_charge"
PORTABLE_SOC = "sensor.portable_soc"
PORTABLE_WATTS = "sensor.portable_power"
PORTABLE = "portable"


@dataclass
class GridRig:
    hass: object
    freezer: object
    c: BatteryManagerCoordinator
    admin: str
    calls: list[tuple[str, bool | float]] = field(default_factory=list)
    defer_feedback: bool = False
    grid_after_inverter_limit: float | None = None
    current_readback: bool = True

    @property
    def grid(self):
        return self.c.grid_charge

    @property
    def actor(self):
        return self.c.raw_config[gs.ACTOR]

    def direct(self, value, *, context=None, feedback=True):
        state = self.hass.states.get(self.actor)
        self.hass.states.async_set(
            self.actor,
            str(value),
            dict(state.attributes),
            context=context or Context(user_id=self.admin),
        )
        if feedback:
            unit = state.attributes["unit_of_measurement"]
            self.watts(READBACK, value * (1000 if unit == "kW" else 1))

    def watts(self, entity, value):
        self.hass.states.async_set(entity, str(value), {"unit_of_measurement": "W"})

    def time(self, seconds, *, without=()):
        self.freezer.move_to(NOW + timedelta(seconds=seconds))
        entities = (
            GRID,
            GRID_AVAILABLE,
            SOC,
            BATTERY,
            AC,
            INHIBIT,
            self.actor,
            READBACK,
            LIMIT,
            LIMIT_FEEDBACK,
            BMS,
            PORTABLE_SOC,
            PORTABLE_WATTS,
        )
        for entity in entities:
            if entity not in without:
                old = self.hass.states.get(entity)
                if old is not None:
                    self.hass.states.async_set(entity, old.state, dict(old.attributes))

    def register_device_services(self):
        async def change_number(call):
            entity = call.data["entity_id"]
            value = call.data["value"]
            self.calls.append((entity, value))
            previous = self.hass.states.get(entity)
            self.hass.states.async_set(
                entity,
                str(value),
                dict(previous.attributes),
                context=call.context,
            )
            if entity == self.actor and self.current_readback:
                unit = previous.attributes["unit_of_measurement"]
                self.watts(READBACK, value * (1000 if unit == "kW" else 1))
            if entity == LIMIT and not self.defer_feedback:
                if self.grid_after_inverter_limit is not None:
                    self.watts(GRID, self.grid_after_inverter_limit)
                self.hass.states.async_set(
                    LIMIT_FEEDBACK, "on" if value == 0 else "off"
                )

        def switch(on):
            async def accept(call):
                entity = call.data["entity_id"]
                self.calls.append((entity, on))
                self.hass.states.async_set(
                    entity, "on" if on else "off", context=call.context
                )

            return accept

        self.hass.services.async_register("number", "set_value", change_number)
        self.hass.services.async_register("input_number", "set_value", change_number)
        self.hass.services.async_register("homeassistant", "turn_on", switch(True))
        self.hass.services.async_register("homeassistant", "turn_off", switch(False))

    async def action(self, service, *, storage_id=gs.MAIN, response=True, **data):
        return await self.hass.services.async_call(
            DOMAIN,
            service,
            {"storage_id": storage_id, **data},
            blocking=True,
            return_response=response,
            context=Context(user_id=self.admin),
        )

    async def store_main_order(self, binding, *, control=None):
        await self.grid.store.async_save(
            {
                "binding": binding,
                "control": control or {},
                "orders": [
                    {
                        "storage_id": gs.MAIN,
                        "target_soc": 75,
                        "start": NOW.isoformat(),
                        "end": (NOW + timedelta(hours=1)).isoformat(),
                    }
                ],
            }
        )


@pytest.fixture
async def make_grid_charge(hass, freezer, hass_admin_user, hass_storage):
    freezer.move_to(NOW)
    rigs = []

    async def make(*, enabled=True, takeover=True, data=None, portable_data=None):
        config = {
            gs.ENABLE: enabled,
            gs.TAKEOVER: takeover,
            gs.SWITCH: INHIBIT,
            gs.POWER: 600,
            gs.LIMIT: 800,
            gs.ACTOR: ACTOR,
            gs.READBACK: READBACK,
            gs.BATTERY: BATTERY,
            gs.AC_OUT: AC,
            gs.BMS: BMS,
            CONF_SOC_ENTITY: SOC,
            CONF_RESERVE_GRID_ENTITY: GRID_AVAILABLE,
            CONF_INVERTER_LIMIT_ENTITY: LIMIT,
            CONF_INVERTER_BLOCK_SWITCH: LIMIT_FEEDBACK,
            "battery_capacity_wh": 3000,
            "battery_max_soc_percent": 90,
            "live_ac_grid_power_entity": GRID,
            **(data or {}),
        }
        entry = MockConfigEntry(
            domain=DOMAIN,
            title="House battery",
            data=config,
        )
        entry.add_to_hass(hass)
        assert hass.config_entries.async_add_subentry(
            entry,
            ConfigSubentry(
                subentry_id=PORTABLE,
                subentry_type=SUBENTRY_TYPE_LOAD,
                title="Portable storage",
                unique_id=None,
                data={
                    CONF_LOAD_CAPACITY_WH: 1000,
                    CONF_LOAD_ENERGY_LIMITED: True,
                    CONF_LOAD_POWER_W: 300,
                    CONF_LOAD_MIN_RUNTIME_MIN: 0,
                    CONF_LOAD_SOC_ENTITY: PORTABLE_SOC,
                    CONF_LOAD_POWER_ENTITY: PORTABLE_WATTS,
                    CONF_LOAD_CONTROL_SWITCH: PLUG,
                    CONF_LOAD_CHARGE_ENABLE: GATE,
                    **(portable_data or {}),
                },
            ),
        )
        for entity, state in (
            (GRID_AVAILABLE, "on"),
            (INHIBIT, "on"),
            (LIMIT_FEEDBACK, "off"),
            (BMS, "on"),
            (PLUG, "on"),
            (GATE, "off"),
        ):
            hass.states.async_set(entity, state)
        for entity in (SOC, PORTABLE_SOC):
            hass.states.async_set(entity, "50", {"unit_of_measurement": "%"})
        c = BatteryManagerCoordinator(hass, entry)
        entry.runtime_data = c
        rig = GridRig(hass, freezer, c, hass_admin_user.id)
        rigs.append(rig)
        for entity in (GRID, BATTERY, AC, READBACK, PORTABLE_WATTS):
            rig.watts(entity, 0)
        hass.states.async_set(
            rig.actor,
            "0",
            {
                "unit_of_measurement": "W",
                "min": -1500,
                "max": 1500,
                "step": 1,
            },
        )
        hass.states.async_set(
            LIMIT,
            "800",
            {
                "unit_of_measurement": "W",
                "min": 0,
                "max": 800,
                "step": 1,
            },
        )
        rig.register_device_services()
        hass.data[DOMAIN] = {entry.entry_id: c}
        gc.register(hass)
        # Keep the solar planner disconnected so the independent order clock
        # and entity publication prove the full path with no solar result.
        return rig

    yield make
    for rig in reversed(rigs):
        if not rig.grid.closed:
            rig.defer_feedback = False
            rig.current_readback = True
            rig.watts(READBACK, 0)
            await rig.grid.close()
        await rig.c.async_cancel_actuation_tasks()
        rig.c.cleanup()
        await rig.c.async_shutdown()
    await hass.async_block_till_done()


async def test_services_preview_update_cancel_and_sensor_publication(
    make_grid_charge, hass_storage
):
    rig = await make_grid_charge(data={"battery_max_soc_percent": 95})
    sensor = GridChargeSensor(rig.c, gs.MAIN)
    assert not sensor.available and sensor.native_value == "idle"
    start = NOW + timedelta(hours=1)
    end = start + timedelta(hours=6)
    order = {"target_soc": 97.5, "start": start.isoformat(), "end": end.isoformat()}
    with pytest.raises(vol.Invalid, match="at most 100"):
        await rig.action(gc.START, preview=True, **(order | {"target_soc": 100.01}))
    preview = await rig.action(gc.START, preview=True, **order)
    assert preview["storage_id"] == gs.MAIN
    assert preview["max_soc"] == 95
    assert preview["max_target_soc"] == 100
    assert preview["target_soc"] == 97.5
    assert preview["planned_start"] == start.isoformat()
    assert preview["planned_end"] is not None
    assert not preview["active"] and preview["prices"] == []
    assert rig.calls == []
    assert rig.grid.store.key not in hass_storage

    booked = await rig.action(gc.START, **order)
    assert booked["status"] == "scheduled"
    assert sensor.available and sensor.native_value == "scheduled"
    status = sensor.extra_state_attributes["grid_charge"]
    assert (status["max_soc"], status["max_target_soc"], status["target_soc"]) == (
        95,
        100,
        97.5,
    )
    with pytest.raises(ServiceValidationError, match="conflicting"):
        await rig.action(gc.START, **order)
    updated = order | {"target_soc": 100}
    preview_update = await rig.action(gc.UPDATE, preview=True, **updated)
    assert preview_update["target_soc"] == 100
    assert sensor.extra_state_attributes["grid_charge"]["target_soc"] == 97.5
    assert await rig.action(gc.UPDATE, response=False, **updated) is None
    persisted = hass_storage[rig.grid.store.key]["data"]["orders"]
    assert [item["target_soc"] for item in persisted] == [100]

    cancelled = await rig.action(gc.CANCEL)
    assert cancelled["status"] == "cancelled" and not cancelled["active"]
    assert sensor.native_value == "cancelled"
    assert hass_storage[rig.grid.store.key]["data"]["orders"] == []
    assert rig.calls == []


async def test_services_require_admin_enabled_storage_and_existing_order(
    make_grid_charge, hass, hass_read_only_user
):
    rig = await make_grid_charge()
    with pytest.raises(Unauthorized):
        await hass.services.async_call(
            DOMAIN,
            gc.START,
            {"storage_id": "main", "target_soc": 60, "preview": True},
            blocking=True,
            return_response=True,
            context=Context(user_id=hass_read_only_user.id),
        )
    with pytest.raises(ServiceValidationError, match="conflicting"):
        await rig.action(gc.UPDATE, target_soc=60)
    with pytest.raises(ServiceValidationError, match="conflicting"):
        await rig.action(gc.START, storage_id="unknown", target_soc=60)
    for preview in (True, False):
        rig.c._device_control_pending.add(PORTABLE)
        with pytest.raises(ServiceValidationError, match="automatic control"):
            await rig.action(
                gc.START, storage_id=PORTABLE, target_soc=60, preview=preview
            )
        rig.c._device_control_pending.clear()
        rig.c.set_load_enabled(PORTABLE, False)
        with pytest.raises(ServiceValidationError, match="automatic control"):
            await rig.action(
                gc.START, storage_id=PORTABLE, target_soc=60, preview=preview
            )
        rig.c.set_load_enabled(PORTABLE, True)
    assert not rig.grid.orders
    rig.c.raw_config[gs.ENABLE] = False
    with pytest.raises(ServiceValidationError, match="conflicting"):
        await rig.action(gc.START, target_soc=60)
    assert rig.calls == []


async def test_portable_charge_waits_for_confirmed_discharge_block_and_stops_on_grid_loss(
    make_grid_charge, hass
):
    rig = await make_grid_charge(
        takeover=False, portable_data={CONF_LOAD_TARGET_SOC: 70}
    )
    rig.defer_feedback = True
    with pytest.raises(ServiceValidationError, match="target SOC"):
        await rig.action(gc.START, storage_id=PORTABLE, target_soc=70.01, preview=True)
    assert not rig.grid.orders and rig.calls == []
    row = await rig.action(gc.START, storage_id=PORTABLE, target_soc=70)
    assert row["max_soc"] == row["max_target_soc"] == 70
    assert row["status"] == "waiting_device"
    assert rig.calls == [(LIMIT, 0)]
    assert rig.grid.block_discharge and rig.grid.block_export
    assert not rig.grid.authorized(PORTABLE)

    hass.states.async_set(LIMIT_FEEDBACK, "on")
    await rig.grid.tick()
    assert rig.calls == [(LIMIT, 0), (GATE, True)]
    assert rig.grid.authorized(PORTABLE)
    rig.time(10)
    rig.watts(PORTABLE_WATTS, 300)
    await rig.grid.tick()
    assert rig.grid.view[PORTABLE]["status"] == "charging"
    rig.time(20)
    await rig.grid.tick()
    assert rig.grid.view[PORTABLE]["charged_wh"] == pytest.approx(300 * 10 / 3600)

    hass.states.async_set(GRID_AVAILABLE, "off")
    await rig.grid.tick()
    assert rig.calls[-1] == (GATE, False)
    assert hass.states.is_state(PLUG, "on")
    assert rig.grid.view[PORTABLE]["status"] == "blocked"
    assert rig.grid.view[PORTABLE]["reason"] == "grid"
    assert not rig.grid.block_discharge and not rig.grid.block_export


@pytest.mark.parametrize("restored_target", [False, True])
async def test_main_charge_completes_only_at_live_soc_then_restores_interlock(
    make_grid_charge, hass, restored_target
):
    rig = await make_grid_charge(data={"battery_max_soc_percent": 95})
    started = await rig.action(gc.START, target_soc=100)
    assert started["status"] == "starting"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600)]
    assert rig.grid.block_export and not rig.grid.block_discharge

    rig.time(10)
    rig.watts(GRID, 600)
    rig.watts(BATTERY, 600)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "charging"
    rig.time(20)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["charged_wh"] == pytest.approx(600 * 10 / 3600)
    for level in ("95", "97.5"):
        hass.states.async_set(SOC, level, {"unit_of_measurement": "%"})
        await rig.grid.tick()
        assert rig.grid.view[gs.MAIN]["status"] == "charging"
        assert rig.grid.orders[gs.MAIN].target_soc == 100
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600)]

    if restored_target:
        hass.states.async_set(
            SOC, "100", {"unit_of_measurement": "%", "restored": True}
        )
        await rig.grid.tick()
        assert rig.grid.view[gs.MAIN]["status"] == "blocked"
        assert rig.grid.view[gs.MAIN]["reason"] == "measurements"
        assert gs.MAIN in rig.grid.orders

    hass.states.async_set(SOC, "100", {"unit_of_measurement": "%"})
    await rig.grid.tick()
    assert rig.calls[-2:] == [(ACTOR, 0), (INHIBIT, True)]
    assert rig.grid.view[gs.MAIN]["status"] == "completed"
    assert gs.MAIN not in rig.grid.orders
    hass.states.async_set(SOC, "97.5", {"unit_of_measurement": "%"})
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "completed"


async def test_main_order_faults_if_charger_power_never_appears(make_grid_charge):
    rig = await make_grid_charge()
    assert (await rig.action(gc.START, target_soc=65))["status"] == "starting"
    rig.time(ACTOR_CONFIRM_TIMEOUT_S)
    await rig.grid.tick()
    row = rig.grid.view[gs.MAIN]
    assert row["status"] == "fault" and row["reason"] == "timeout"
    assert not row["active"] and gs.MAIN not in rig.grid.orders
    assert rig.calls[-2:] == [(ACTOR, 0), (INHIBIT, True)]


async def test_finite_window_expires_at_its_exclusive_end(make_grid_charge, hass):
    rig = await make_grid_charge()
    hass.states.async_set(GRID_AVAILABLE, "off")
    end = NOW + timedelta(seconds=120)
    await rig.action(gc.START, target_soc=65, end=end.isoformat())
    rig.time(120)
    await rig.grid.tick()
    assert GridChargeSensor(rig.c, gs.MAIN).native_value == "expired"
    assert rig.calls == []
    assert not rig.grid.orders


async def test_price_window_waits_for_selected_tariff_and_limit_releases_without_pv(
    make_grid_charge, hass
):
    tariff = "sensor.selected_tariff"
    rig = await make_grid_charge(data={gs.TARIFF: tariff})
    cheap = NOW + timedelta(minutes=30)
    end = NOW + timedelta(hours=1)
    hass.states.async_set(
        tariff,
        "0.24",
        {
            "data": [
                {
                    "start_time": NOW.isoformat(),
                    "end_time": cheap.isoformat(),
                    "price_eur_per_mwh": 300,
                },
                {
                    "start_time": cheap.isoformat(),
                    "end_time": end.isoformat(),
                    "price_eur_per_mwh": 50,
                },
            ],
        },
    )
    row = await rig.action(gc.START, target_soc=55, optimize=True, end=end.isoformat())
    assert row["status"] == "waiting_price"
    assert row["tariff"] == "tariff" and row["planned_start"] == cheap.isoformat()
    assert [rate["eur_per_mwh"] for rate in row["prices"]] == [300, 50]
    assert rig.calls == []

    rig.time(1800)
    rig.watts(GRID, 800)
    await rig.grid._timer(cheap)
    assert rig.grid.view[gs.MAIN]["status"] == "waiting_limit"
    assert rig.calls == []
    rig.watts(GRID, 150)
    await rig.grid._timer(cheap)
    assert rig.grid.view[gs.MAIN]["status"] == "starting"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 750)]


async def test_sleeping_storage_soc_estimate_plans_only_the_cheap_top_up(
    make_grid_charge, hass
):
    tariff = "sensor.selected_tariff"
    rig = await make_grid_charge(takeover=False, data={gs.TARIFF: tariff})
    cheap = NOW + timedelta(minutes=5)
    end = NOW + timedelta(minutes=15)
    hass.states.async_set(
        tariff,
        "0.24",
        {
            "data": [
                {
                    "start_time": NOW.isoformat(),
                    "end_time": cheap.isoformat(),
                    "price_eur_per_mwh": 300,
                },
                {
                    "start_time": cheap.isoformat(),
                    "end_time": end.isoformat(),
                    "price_eur_per_mwh": 50,
                },
            ],
        },
    )
    hass.states.async_set(PORTABLE_SOC, "56.8", {"unit_of_measurement": "%"})
    order = {"target_soc": 60, "optimize": True, "end": end.isoformat()}
    preview = await rig.action(gc.START, storage_id=PORTABLE, preview=True, **order)
    assert preview["soc"] == 56.8 and "cached_soc" not in preview
    assert PORTABLE not in rig.c._load_soc_cache

    await rig.grid.tick()
    await rig.c.async_flush_persistent_state()
    rig.time(10, without=(PORTABLE_SOC,))
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    rig.c._load_soc_cache.clear()
    load_ownership(rig.c, await rig.c._store.async_load())

    preview = await rig.action(gc.START, storage_id=PORTABLE, preview=True, **order)
    booked = await rig.action(gc.START, storage_id=PORTABLE, **order)
    for row in (preview, booked):
        assert row["soc"] is None
        assert row["cached_soc"] == 56.8
        assert row["cached_soc_at"] == NOW.isoformat()
        assert row["need_wh"] == pytest.approx(32)
        assert row["remaining_wh"] == pytest.approx(0)
        assert row["cost_eur"] == pytest.approx(0.0016)
        assert row["planned_start"] == cheap.isoformat()
        assert row["planned_end"] == (cheap + timedelta(seconds=384)).isoformat()
        assert len(row["intervals"]) == 1
    assert booked["status"] == "waiting_price"
    assert rig.calls == []

    rig.time(300, without=(PORTABLE_SOC,))
    hass.states.async_set(PORTABLE_SOC, "55.5", {"unit_of_measurement": "%"})
    await rig.grid.tick()
    row = rig.grid.view[PORTABLE]
    assert row["soc"] == 55.5 and "cached_soc" not in row
    assert row["need_wh"] == pytest.approx(45)
    assert row["planned_end"] == (cheap + timedelta(seconds=540)).isoformat()
    assert rig.calls == [(LIMIT, 0), (GATE, True)]

    hass.states.async_set(PORTABLE_SOC, "60", {"unit_of_measurement": "%"})
    await rig.grid.tick()
    assert rig.grid.view[PORTABLE]["status"] == "completed"
    assert PORTABLE not in rig.grid.orders
    assert rig.calls[-1] == (GATE, False)


async def test_sleeping_storage_at_estimated_target_waits_for_live_soc(
    make_grid_charge, hass
):
    rig = await make_grid_charge(takeover=False)
    await rig.grid.tick()
    hass.states.async_remove(PORTABLE_SOC)
    order = {"target_soc": 50}
    preview = await rig.action(gc.START, storage_id=PORTABLE, preview=True, **order)
    booked = await rig.action(gc.START, storage_id=PORTABLE, **order)
    for row in (preview, booked):
        assert row["status"] == "waiting_device"
        assert row["soc"] is None and row["cached_soc"] == 50
        assert row["intervals"] == [] and row["need_wh"] == 0
    assert PORTABLE in rig.grid.orders
    assert rig.calls == []

    rig.time(1)
    hass.states.async_set(PORTABLE_SOC, "50", {"unit_of_measurement": "%"})
    await rig.grid.tick()
    row = rig.grid.view[PORTABLE]
    assert row["status"] == "completed" and not row["active"]
    assert row["soc"] == 50 and "cached_soc_at" not in row
    assert rig.calls == []


async def test_start_restores_only_valid_bound_order_and_tracks_soc_events(
    make_grid_charge, hass, caplog
):
    rig = await make_grid_charge(
        data={"battery_max_soc_percent": 95},
        portable_data={CONF_LOAD_TARGET_SOC: 85},
    )
    now = NOW.isoformat()
    valid = {
        "storage_id": gs.MAIN,
        "target_soc": 100,
        "start": now,
        "end": (NOW + timedelta(hours=1)).isoformat(),
        "optimize": False,
    }
    await rig.grid.store.async_save(
        {
            "binding": rig.grid.binding(),
            "orders": [
                valid | {"end": now},
                valid | {"storage_id": "missing"},
                valid,
                valid | {"target_soc": 100.01},
                valid | {"storage_id": PORTABLE, "target_soc": 85.01},
            ],
            "last": {gs.MAIN: "scheduled"},
            "charged": {gs.MAIN: 124},
        }
    )
    hass.states.async_set(GRID_AVAILABLE, "off")
    await rig.grid.start()
    assert "Ignored expired or invalid grid charge order" in caplog.text
    assert list(rig.grid.orders) == [gs.MAIN]
    assert rig.grid.orders[gs.MAIN].target_soc == 100
    assert rig.grid.view[gs.MAIN]["reason"] == "grid"
    assert rig.grid.view[gs.MAIN]["charged_wh"] == 124
    assert rig.calls == []

    hass.states.async_set(SOC, "100", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert rig.grid.view[gs.MAIN]["status"] == "completed"
    assert not rig.grid.orders
    assert rig.calls == []
    assert await rig.grid.close()
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "completed"


async def test_start_does_not_transfer_order_when_battery_binding_changes(
    make_grid_charge,
):
    rig = await make_grid_charge()
    old_binding = rig.grid.binding()
    old_binding["actors"][3] = "sensor.different_soc"
    await rig.store_main_order(old_binding)
    await rig.grid.start()
    assert rig.grid.view[gs.MAIN]["status"] == "idle"
    assert not rig.grid.orders and rig.calls == []


async def test_restored_order_accepts_legacy_automation_binding(make_grid_charge, hass):
    rig = await make_grid_charge()
    legacy = rig.grid.binding()
    del legacy["additional"]
    legacy["actors"].insert(6, AUTOMATION)
    await rig.store_main_order(legacy)
    hass.states.async_set(GRID_AVAILABLE, "off")

    await rig.grid.start()

    assert rig.grid.orders[gs.MAIN].target_soc == 75
    assert rig.grid.view[gs.MAIN]["reason"] == "grid"
    assert rig.calls == []
    assert (await rig.grid.store.async_load())["binding"] == rig.grid.binding()


async def test_restored_order_rejects_changed_legacy_device_binding(make_grid_charge):
    rig = await make_grid_charge()
    legacy = rig.grid.binding()
    del legacy["additional"]
    legacy["actors"].insert(6, AUTOMATION)
    legacy["actors"][7] = "sensor.different_battery_power"
    await rig.store_main_order(legacy)

    await rig.grid.start()

    assert rig.grid.view[gs.MAIN]["status"] == "idle"
    assert not rig.grid.orders and rig.calls == []


@pytest.mark.parametrize("role", ["ac-output", "load-power", "cascade-terminal"])
async def test_start_rejects_order_when_additional_binding_changes(
    make_grid_charge, hass, role
):
    rig = await make_grid_charge()
    assert hass.config_entries.async_add_subentry(
        rig.c.entry,
        ConfigSubentry(
            subentry_id="cascade",
            subentry_type=SUBENTRY_TYPE_CASCADE,
            title="Cascade",
            unique_id=None,
            data={CONF_CASCADE_TERMINAL_LOAD_ID: PORTABLE},
        ),
    )
    prior = rig.grid.binding()
    if role == "ac-output":
        prior["additional"]["ac_output"] = "sensor.different_ac_output"
    elif role == "load-power":
        prior["additional"]["loads"][PORTABLE][0] = "sensor.different_load_power"
    else:
        prior["additional"]["loads"]["cascade"][1] = "different_terminal"
    await rig.store_main_order(prior)

    await rig.grid.start()

    assert not rig.grid.orders and rig.calls == []


async def test_cancel_keeps_import_exclusive_until_ess_confirms_zero(make_grid_charge):
    rig = await make_grid_charge()
    await rig.action(gc.START, target_soc=65)
    rig.current_readback = False
    result = await rig.action(gc.CANCEL)
    assert result["status"] == "stopping" and result["reason"] == "cleanup"
    assert not result["active"]
    assert rig.grid.block_export and rig.grid.control.owns_import
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600), (ACTOR, 0), (INHIBIT, True)]
    assert not await rig.grid.close()

    rig.watts(READBACK, 0)
    assert await rig.grid.close()
    assert not rig.grid.block_export and not rig.grid.control.owns_import
    assert rig.calls[-1] == (INHIBIT, True)


async def test_restart_pays_down_prior_import_before_new_permission(make_grid_charge):
    rig = await make_grid_charge()
    await rig.grid.store.async_save(
        {
            "binding": rig.grid.binding(),
            "control": {
                "regular": True,
                "override": True,
                "helper": ACTOR,
                "request_w": 300,
                "switch": INHIBIT,
            },
        }
    )
    rig.watts(ACTOR, 300)
    rig.watts(READBACK, 300)
    rig.hass.states.async_set(INHIBIT, "off")
    await rig.grid.start()
    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
    assert not rig.grid.block_export and not rig.grid.control.owns_import


async def test_restart_cancels_active_main_order_after_manual_interlock_block(
    make_grid_charge, hass
):
    rig = await make_grid_charge()
    await rig.store_main_order(
        rig.grid.binding(),
        control={
            "regular": False,
            "override": True,
            "helper": ACTOR,
            "request_w": 300,
            "switch": INHIBIT,
        },
    )
    saved = await rig.grid.store.async_load()
    saved["orders"].append(
        {
            "storage_id": PORTABLE,
            "target_soc": 65,
            "start": (NOW + timedelta(minutes=30)).isoformat(),
            "end": (NOW + timedelta(hours=2)).isoformat(),
        }
    )
    await rig.grid.store.async_save(saved)
    hass.states.async_set(ACTOR, "300", dict(hass.states.get(ACTOR).attributes))
    rig.watts(READBACK, 300)
    hass.states.async_set(INHIBIT, "off")
    hass.states.async_set(INHIBIT, "on", context=Context(user_id=rig.admin))

    await rig.grid.start()
    await rig.grid.tick()

    assert rig.calls == [(ACTOR, 0)]
    assert hass.states.is_state(INHIBIT, "on")
    assert rig.grid.view[gs.MAIN]["status"] == "cancelled"
    assert set(rig.grid.orders) == {PORTABLE}
    saved = await rig.grid.store.async_load()
    assert saved["last"][gs.MAIN] == "cancelled"
    assert [order["storage_id"] for order in saved["orders"]] == [PORTABLE]
    assert not saved["control"]["override"]


async def test_restart_keeps_active_main_order_after_own_protection_block(
    make_grid_charge, hass
):
    rig = await make_grid_charge()
    context = Context()
    await rig.store_main_order(
        rig.grid.binding(),
        control={
            "regular": False,
            "override": True,
            "helper": ACTOR,
            "request_w": 300,
            "switch": INHIBIT,
            "protective_context": context.id,
        },
    )
    hass.states.async_set(ACTOR, "300", dict(hass.states.get(ACTOR).attributes))
    rig.watts(READBACK, 300)
    hass.states.async_set(INHIBIT, "off")
    hass.states.async_set(INHIBIT, "on", context=context)

    await rig.grid.start()

    assert rig.calls == [(ACTOR, 0), (INHIBIT, False), (ACTOR, 600)]
    assert rig.grid.view[gs.MAIN]["status"] == "starting"
    saved = await rig.grid.store.async_load()
    assert [order["storage_id"] for order in saved["orders"]] == [gs.MAIN]
    assert await rig.grid.close()


async def test_start_store_failure_rolls_back_order_without_actuation(
    make_grid_charge, monkeypatch
):
    rig = await make_grid_charge()
    with monkeypatch.context() as transient:
        transient.setattr(
            rig.grid.store, "async_save", AsyncMock(side_effect=OSError("store"))
        )
        with pytest.raises(OSError, match="store"):
            await rig.action(gc.START, target_soc=65)
    assert not rig.grid.orders and rig.calls == []
    assert (await rig.action(gc.START, target_soc=65))["active"]


async def test_read_only_grid_journal_blocks_a_new_order(
    make_grid_charge, monkeypatch, hass_storage
):
    rig = await make_grid_charge()
    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "_read_only", True)
        with pytest.raises(OSError, match="Grid charge journal was not written"):
            await rig.action(gc.START, target_soc=65)
    assert rig.calls == []
    assert not rig.grid.orders and not rig.grid.previous
    assert rig.grid.store.key not in hass_storage


@pytest.mark.parametrize("stage", ["attempt", "relay"])
async def test_probe_needs_confirmed_write_of_attempt_and_on_booking(
    make_grid_charge, hass, monkeypatch, hass_storage, caplog, stage
):
    tariff = "sensor.probe_failure_tariff"
    rig = await make_grid_charge(takeover=False, data={gs.TARIFF: tariff})
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    cheap = NOW + timedelta(minutes=10)
    end = cheap + timedelta(hours=1)
    hass.states.async_set(
        tariff,
        "0.29",
        {
            "data": [
                {
                    "start_time": start.isoformat(),
                    "end_time": finish.isoformat(),
                    "price_eur_per_mwh": price,
                }
                for start, finish, price in [(NOW, cheap, 290), (cheap, end, 50)]
            ]
        },
    )
    write = rig.grid.store._async_write_data
    rejected = []

    async def write_or_fail(envelope):
        payload = envelope["data"]
        pending = payload["storage"].get(PORTABLE, {}).get("pending", {})
        if (stage == "relay" and PLUG in pending) or (
            stage == "attempt" and PORTABLE in payload.get("probe_attempted", [])
        ):
            rejected.append(payload)
            raise WriteError(f"simulated disk failure at {stage}")
        await write(envelope)

    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "_async_write_data", write_or_fail)
        with pytest.raises(OSError, match="Grid charge journal was not written"):
            await rig.action(
                gc.START,
                storage_id=PORTABLE,
                target_soc=25,
                optimize=True,
                end=end.isoformat(),
            )
    assert rejected and f"simulated disk failure at {stage}" in caplog.text
    assert all(actor not in (PLUG, GATE) for actor, _ in rig.calls)
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    durable = hass_storage[rig.grid.store.key]["data"]
    assert durable == rig.grid.previous and durable not in rejected
    assert (PORTABLE in durable.get("probe_attempted", [])) is (stage == "relay")
    assert not any(path.get("pending") for path in durable["storage"].values())


async def test_manual_soc_refresh_reads_live_sensor_and_stops_without_an_order(
    make_grid_charge, hass, hass_storage
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "off")
    rig.c._remember_load_soc(PORTABLE, PORTABLE_SOC, 50, NOW - timedelta(minutes=10))
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    before = rig.grid.view[PORTABLE]
    assert before["soc_refresh_available"] and before["soc_refresh_timeout_s"] == 60
    assert before["cached_soc"] == 50 and before["soc"] is None

    data = {"entry_id": rig.c.entry.entry_id, "storage_id": PORTABLE}
    started = await rig.action(gc.REFRESH_SOC, **data)
    assert started["soc_refresh_pending"] and not started["soc_refresh_available"]
    assert not started["active"]
    assert rig.calls == [(LIMIT, 0), (PLUG, True)]
    assert hass.states.is_state(GATE, "off")
    assert rig.grid.block_discharge and hass.states.is_state(PLUG, "on")
    stored = hass_storage[rig.grid.store.key]["data"]
    assert stored["orders"] == []
    assert stored["storage"][PORTABLE]["probe"] is True
    assert stored["storage"][PORTABLE]["probe_context"]

    with pytest.raises(ServiceValidationError):
        await rig.action(gc.REFRESH_SOC, **data)
    with pytest.raises(ServiceValidationError):
        await rig.action(gc.START, storage_id=PORTABLE, target_soc=80)
    assert rig.calls == [(LIMIT, 0), (PLUG, True)]

    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "50", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    row = rig.grid.view[PORTABLE]
    assert row["soc"] == 50 and not row["soc_refresh_pending"]
    assert (
        rig.c._load_soc_cache[PORTABLE]["observed_at"]
        == (NOW + timedelta(seconds=10)).isoformat()
    )
    assert not rig.grid.block_discharge and not rig.grid.orders
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]
    assert hass.states.is_state(GATE, "off")
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}


async def test_manual_soc_refresh_timeout_is_bounded_and_does_not_repeat(
    make_grid_charge, hass
):
    rig = await make_grid_charge(
        takeover=False, portable_data={CONF_LOAD_WAKE_TIMEOUT_S: 240}
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    assert rig.grid.view[PORTABLE]["soc_refresh_timeout_s"] == 120

    await rig.action(gc.REFRESH_SOC, entry_id=rig.c.entry.entry_id, storage_id=PORTABLE)
    rig.time(119)
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")

    rig.time(120)
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    assert not rig.grid.view[PORTABLE]["soc_refresh_pending"]
    rig.time(121)
    await rig.grid.tick()
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]
    assert not rig.grid.orders


async def test_manual_soc_refresh_restart_only_restores_the_input_stop(
    make_grid_charge, hass, hass_storage
):
    rig = await make_grid_charge(takeover=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=rig.c.entry.entry_id, storage_id=PORTABLE)
    assert hass.states.is_state(PLUG, "on")

    # Simulate abrupt shutdown by restarting from the booking without close().
    rig.grid._unsubscribe()
    rig.c.grid_storage = grid_storage.StorageControl()
    rig.c._load_plug_owned.clear()
    rig.c._load_plug_owned_entities.clear()
    rig.c._load_actor_requests.clear()
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()

    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]
    assert not rig.grid.orders and not rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}


@pytest.mark.parametrize("reenabled", [False, True])
async def test_manual_soc_refresh_restart_honors_registry_handover(
    make_grid_charge, hass, hass_storage, reenabled
):
    rig = await make_grid_charge(takeover=False)
    entry = rig.c.entry
    ensure_devices(hass, entry, None)
    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, f"{entry.entry_id}_{PORTABLE}"), entry.entry_id
    )
    registry.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.USER)
    rig.c.start_load_device_monitor()
    if reenabled:
        registry.async_update_device(device.id, disabled_by=None)
        assert rig.c.load_bm_enabled(PORTABLE)
    context = Context()
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PLUG, "on", context=context)
    await rig.grid.store.async_save(
        {
            "storage": {
                PORTABLE: {
                    "members": [PORTABLE],
                    "actors": [PLUG, GATE],
                    "input_was_on": False,
                    "probe": True,
                    "soc_refresh": True,
                    "probe_context": context.id,
                }
            }
        }
    )
    await rig.grid.start()
    assert not rig.c.grid_storage.paths
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}

    # A later plan may restore authority for new commands, not the old probe.
    rig.c._load_device_reenable_pending.clear()
    await rig.grid.tick()
    assert (PLUG, False) not in rig.calls
    assert hass.states.is_state(PLUG, "on")


@pytest.mark.parametrize("legacy", [False, True])
async def test_manual_soc_refresh_restart_retains_previous_output_safety(
    make_grid_charge, hass, hass_storage, legacy
):
    output = "switch.previous_portable_output"
    feedback = "binary_sensor.previous_charge"
    rig = await make_grid_charge(takeover=False)
    context = Context()
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PLUG, "on", context=context)
    hass.states.async_set(output, "on")
    hass.states.async_set(feedback, "on")
    path = {
        "members": [PORTABLE],
        "actors": [PLUG, GATE],
        "input_was_on": False,
        "probe": True,
        "soc_refresh": True,
        "probe_context": context.id,
    }
    journal = {"storage": {PORTABLE: path}}
    if legacy:
        journal["binding"] = {
            "loads": {PORTABLE: [PLUG, GATE, PORTABLE_SOC, output, None, feedback]}
        }
    else:
        path["soc_refresh_binding"] = [output, feedback, INPUT_OFF_POLICY_AUTO]
    await rig.grid.store.async_save(journal)
    await rig.grid.start()
    assert rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert grid_storage.discharge_locked(rig.c)

    hass.states.async_set(feedback, "off")
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")
    assert (PLUG, False) not in rig.calls

    hass.states.async_set(output, "off")
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}


@pytest.mark.parametrize("journaled_command", [False, True])
async def test_manual_soc_refresh_restart_waits_without_confirmed_input_ownership(
    make_grid_charge, hass, hass_storage, journaled_command
):
    rig = await make_grid_charge(
        takeover=False,
        portable_data={CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_ALWAYS},
    )
    hass.states.async_set(PLUG, "unavailable")
    hass.states.async_set(GATE, "off")
    path = {
        "actors": [PLUG, GATE],
        "members": [PORTABLE],
        "input_was_on": False,
        "pending": {},
        "probe": True,
        "soc_refresh": True,
    }
    if journaled_command:
        path.update(probe_context=Context().id, pending={PLUG: NOW.isoformat()})
    await rig.grid.store.async_save({"storage": {PORTABLE: path}})
    await rig.grid.start()
    assert not [call for call in rig.calls if call[0] in (PLUG, GATE)]
    assert hass_storage[rig.grid.store.key]["data"]["storage"][PORTABLE]
    assert rig.grid.view[PORTABLE]["soc_refresh_pending"]

    hass.states.async_set(PLUG, "on")
    await rig.grid.tick()
    assert not [call for call in rig.calls if call[0] in (PLUG, GATE)]
    assert hass.states.is_state(PLUG, "on")
    assert not rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}


async def test_manual_soc_refresh_does_not_close_a_foreign_gate_during_feedback(
    make_grid_charge, hass
):
    rig = await make_grid_charge(takeover=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()

    async def report_with_foreign_gate(call):
        assert call.data["entity_id"] == PLUG
        rig.calls.append((PLUG, True))
        hass.states.async_set(GATE, "on", context=Context(user_id=rig.admin))
        hass.states.async_set(PLUG, "on", context=call.context)

    hass.services.async_register("homeassistant", "turn_on", report_with_foreign_gate)
    row = await rig.action(
        gc.REFRESH_SOC, entry_id=rig.c.entry.entry_id, storage_id=PORTABLE
    )
    await hass.async_block_till_done()
    assert row["soc_refresh_pending"] and row["soc_refresh_reason"] == "cleanup"
    assert hass.states.is_state(GATE, "on") and hass.states.is_state(PLUG, "on")
    assert rig.calls == [(LIMIT, 0), (PLUG, True)]

    hass.states.async_set(GATE, "off", context=Context(user_id=rig.admin))
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "off")
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]
    assert not rig.grid.orders and not rig.grid.view[PORTABLE]["soc_refresh_pending"]


async def test_manual_soc_refresh_requires_safe_cleanup_of_sleeping_output(
    make_grid_charge, hass
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={
            CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_ALWAYS,
            CONF_LOAD_OUTPUT_SWITCH: output,
        },
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    data = {"entry_id": rig.c.entry.entry_id, "storage_id": PORTABLE}

    assert rig.grid.view[PORTABLE]["soc_refresh_available"]
    await rig.action(gc.REFRESH_SOC, **data)
    rig.time(5)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert rig.grid.view[PORTABLE]["soc"] == 52
    assert hass.states.is_state(output, "unavailable")
    assert hass.states.is_state(GATE, "off")
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]


async def test_manual_soc_refresh_auto_obeys_the_five_minute_input_runtime(
    make_grid_charge, hass, hass_storage
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={
            CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_AUTO,
            CONF_LOAD_OUTPUT_SWITCH: output,
            CONF_LOAD_MIN_RUNTIME_MIN: 5,
            CONF_LOAD_WAKE_TIMEOUT_S: 120,
        },
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    before = rig.grid.view[PORTABLE]
    assert before["soc_refresh_available"]
    assert before["soc_refresh_min_runtime_min"] is None
    assert before["soc_refresh_timeout_s"] == 120
    data = {"entry_id": rig.c.entry.entry_id, "storage_id": PORTABLE}
    await rig.action(gc.REFRESH_SOC, **data)

    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    holding = rig.grid.view[PORTABLE]
    assert holding["soc"] == 52 and holding["soc_refresh_pending"]
    assert holding["soc_refresh_reason"] == "cleanup"
    assert holding["soc_refresh_min_runtime_min"] is None
    assert not rig.grid.block_discharge and not rig.grid.block_export
    assert hass_storage[rig.grid.store.key]["data"]["storage"][PORTABLE]["soc_refresh"]

    rig.time(11)
    hass.states.async_set(output, "on")
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")
    rig.time(12)
    hass.states.async_set(output, "off", {"assumed_state": True})
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")
    assert rig.calls == [(LIMIT, 0), (PLUG, True)]

    rig.time(20)
    hass.states.async_set(output, "off")
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]
    assert not rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}

    rig.time(30)
    await rig.action(gc.START, storage_id=PORTABLE, target_soc=85)
    assert hass.states.is_state(GATE, "on") and hass.states.is_state(PLUG, "on")
    rig.time(40)
    await rig.action(gc.CANCEL, storage_id=PORTABLE)
    assert hass.states.is_state(GATE, "off") and hass.states.is_state(PLUG, "on")
    rig.time(329)
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")
    rig.time(330)
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "off")


async def test_manual_soc_refresh_auto_waits_for_confirmed_output_without_blocking_ess(
    make_grid_charge, hass, hass_storage
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        portable_data={
            CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_AUTO,
            CONF_LOAD_OUTPUT_SWITCH: output,
            CONF_LOAD_MIN_RUNTIME_MIN: 5,
            CONF_LOAD_WAKE_TIMEOUT_S: 120,
        },
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=rig.c.entry.entry_id, storage_id=PORTABLE)

    rig.time(120)
    await rig.grid.tick()
    assert rig.grid.view[PORTABLE]["soc_refresh_reason"] == "cleanup"
    assert not rig.grid.block_export and not rig.grid.block_discharge
    assert not rig.grid.orders
    with pytest.raises(ServiceValidationError):
        await rig.action(gc.START, storage_id=PORTABLE, target_soc=80)

    # Keep the obligation across a restart with the output still unconfirmed.
    rig.grid._unsubscribe()
    rig.c.grid_storage = grid_storage.StorageControl()
    rig.c._load_plug_owned.clear()
    rig.c._load_plug_owned_entities.clear()
    rig.c._load_actor_requests.clear()
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()
    assert rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert not rig.grid.block_export and not rig.grid.block_discharge

    rig.watts(LIMIT, 800)
    hass.states.async_set(LIMIT_FEEDBACK, "off")
    rig.direct(-400, context=Context())
    hass.states.async_set(GATE, "unavailable")
    await rig.grid.tick()
    await hass.async_block_till_done()
    assert rig.grid.block_export and rig.grid.block_discharge
    assert rig.c._inverter_limit_confirmed(True)
    assert (LIMIT, 0) in rig.calls[2:]
    assert (rig.actor, 0) in rig.calls[2:]
    assert hass.states.is_state(PLUG, "on")
    hass.states.async_set(GATE, "off")
    await rig.grid.tick()
    assert not rig.grid.block_export and not rig.grid.block_discharge

    rig.time(121)
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")
    main = await rig.action(gc.START, target_soc=65)
    assert main["active"] and main["status"] in ("starting", "charging")
    assert rig.grid.view[PORTABLE]["soc_refresh_min_runtime_min"] is None
    assert hass.states.is_state(GATE, "off") and hass.states.is_state(PLUG, "on")
    assert hass_storage[rig.grid.store.key]["data"]["storage"][PORTABLE]["soc_refresh"]

    hass.states.async_set(output, "off", {"assumed_state": True})
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")
    hass.states.async_set(output, "on")
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "on")
    hass.states.async_set(output, "off")
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    assert (
        rig.grid.view[gs.MAIN]["active"]
        and not rig.grid.view[PORTABLE]["soc_refresh_pending"]
    )
    assert [call for call in rig.calls if call[0] in (PLUG, GATE)] == [
        (PLUG, True),
        (PLUG, False),
    ]


async def test_manual_soc_refresh_rechecks_output_at_input_off_dispatch(
    make_grid_charge, hass, monkeypatch
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=rig.c.entry.entry_id, storage_id=PORTABLE)
    switch = rig.c._switch_entity

    async def output_turns_on(entity_id, turn_on, **kwargs):
        if entity_id == PLUG and not turn_on:
            hass.states.async_set(output, "on")
        return await switch(entity_id, turn_on, **kwargs)

    with monkeypatch.context() as transient:
        transient.setattr(rig.c, "_switch_entity", output_turns_on)
        rig.time(10)
        hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
        await hass.async_block_till_done()
        assert rig.calls == [(LIMIT, 0), (PLUG, True)]
        assert hass.states.is_state(PLUG, "on")
        assert rig.grid.view[PORTABLE]["soc_refresh_reason"] == "cleanup"

    rig.time(80)
    hass.states.async_set(output, "off")
    await rig.grid.tick()
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]
    assert not rig.grid.view[PORTABLE]["soc_refresh_pending"]


@pytest.mark.parametrize(
    ("has_runtime", "settled_first"), [(True, False), (False, False), (True, True)]
)
async def test_manual_soc_refresh_keeps_pending_rollback_when_entry_is_removed(
    make_grid_charge, hass, hass_storage, monkeypatch, has_runtime, settled_first
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    entry = rig.c.entry
    hass.data[_OWNER] = entry.entry_id
    learned_key = f"{DOMAIN}.{LEARNED_STORE_KEY}.{entry.entry_id}"
    await Store(hass, LEARNED_STORE_MAJOR, learned_key).async_save({"profiles": {}})
    await rig.c._store.async_save(rig.c._persistent_payload())
    store_keys = (rig.c._store.key, learned_key, rig.grid.store.key)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=entry.entry_id, storage_id=PORTABLE)
    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert not rig.grid.block_export and rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert not await rig.grid.close()
    assert not rig.grid.closed and rig.grid._callbacks

    if settled_first:
        rig.time(300)
        hass.states.async_set(output, "off")
        await rig.grid._timer(NOW + timedelta(seconds=300))
        assert not rig.c.grid_storage.paths and not rig.grid.closed

    if not has_runtime:
        del entry.runtime_data
    regular = AsyncMock()
    monkeypatch.setattr(rig.grid.control, "regular", regular)
    await async_remove_entry(hass, entry)
    if settled_first:
        assert entry.entry_id not in hass.data.get(DOMAIN, {})
        assert _OWNER not in hass.data
        assert rig.c.actuation_stopped() and rig.grid.closed
        assert not rig.grid._callbacks and not any(
            key in hass_storage for key in store_keys
        )
        regular.assert_not_awaited()
        return
    assert hass_storage[rig.grid.store.key]["data"]["storage"][PORTABLE]
    assert all(key in hass_storage for key in store_keys)
    if has_runtime:
        assert entry.entry_id not in hass.data.get(DOMAIN, {})
        assert hass.data[_OWNER] == entry.entry_id
        assert rig.c.actuation_stopped() and rig.grid.retired

    rig.time(300)
    hass.states.async_set(output, "off")
    await rig.grid._timer(NOW + timedelta(seconds=300))
    await hass.async_block_till_done()
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    if has_runtime:
        regular.assert_not_awaited()
        assert rig.grid.closed and not rig.grid._callbacks
        assert _OWNER not in hass.data
        assert not any(key in hass_storage for key in store_keys)
    else:
        assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}
        assert await rig.grid.close()


async def test_manual_soc_refresh_removal_preserves_foreign_input_taken_during_unload(
    make_grid_charge, hass, monkeypatch
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    entry = rig.c.entry
    hass.data[_OWNER] = entry.entry_id
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=entry.entry_id, storage_id=PORTABLE)
    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert not await rig.grid.close()

    async def unload_with_foreign_on(_entry, _platforms):
        assert rig.c.actuation_stopped()
        rig.time(11)
        hass.states.async_set(PLUG, "off")
        hass.states.async_set(PLUG, "on")
        await hass.async_block_till_done()
        assert rig.c.grid_storage.paths[PORTABLE].probe_released
        return True

    monkeypatch.setattr(
        hass.config_entries, "async_unload_platforms", unload_with_foreign_on
    )
    await async_remove_entry(hass, entry)
    assert rig.grid.closed and _OWNER not in hass.data
    rig.time(300)
    hass.states.async_set(output, "off")
    await hass.async_block_till_done()
    assert hass.states.is_state(PLUG, "on")
    assert [call for call in rig.calls if call[0] == PLUG] == [(PLUG, True)]


async def test_manual_soc_refresh_removal_retries_failed_completion_write(
    make_grid_charge, hass, monkeypatch
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    entry = rig.c.entry
    hass.data[_OWNER] = entry.entry_id
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=entry.entry_id, storage_id=PORTABLE)
    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert not await rig.grid.close()
    rig.c.raw_config[gs.ENABLE] = False
    save = rig.grid.save
    fail = True
    attempted = False

    async def write(*, require_write=True):
        nonlocal attempted
        if require_write and not rig.c.grid_storage.paths and fail:
            attempted = True
            raise OSError("simulated failure to confirm the final write")
        await save(require_write=require_write)

    monkeypatch.setattr(rig.grid, "save", write)
    await async_remove_entry(hass, entry)
    rig.time(301)
    hass.states.async_set(output, "off")
    await rig.grid._timer(NOW + timedelta(seconds=301))
    await hass.async_block_till_done()
    assert attempted and not rig.c.grid_storage.paths
    assert not rig.grid.configured and rig.grid._callbacks
    assert not rig.grid.closed and hass.data[_OWNER] == entry.entry_id

    fail = False
    await rig.grid._timer(NOW + timedelta(seconds=301))
    assert rig.grid.closed and not rig.grid._callbacks and _OWNER not in hass.data


@pytest.mark.parametrize("feedback", ["context", "contextless", "foreign"])
async def test_manual_soc_refresh_removal_only_returns_the_owned_export(
    make_grid_charge, hass, monkeypatch, feedback
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        data={CONF_FEEDIN_ENABLED: True},
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    entry = rig.c.entry
    hass.data[_OWNER] = entry.entry_id
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=entry.entry_id, storage_id=PORTABLE)
    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()

    async def write(call):
        entity, value = call.data["entity_id"], call.data["value"]
        rig.calls.append((entity, value))
        state = hass.states.get(entity)
        context = Context() if feedback == "contextless" and value < 0 else call.context
        hass.states.async_set(entity, str(value), state.attributes, context=context)
        if entity == LIMIT:
            hass.states.async_set(LIMIT_FEEDBACK, "on" if value == 0 else "off")

    hass.services.async_register("number", "set_value", write)
    await rig.c._execute_feedin(400, "test forecast export")
    assert rig.c._feedin_read_power_w() == 400
    assert not await rig.grid.close()
    if feedback == "foreign":

        async def change_owner(_entry, _platforms):
            rig.direct(-325, context=Context())
            return True

        monkeypatch.setattr(hass.config_entries, "async_unload_platforms", change_owner)
    await async_remove_entry(hass, entry)

    hass.states.async_set(GATE, "unavailable")
    await rig.grid.tick()
    assert rig.c._feedin_read_power_w() == (325 if feedback == "foreign" else 0)
    assert [value for entity, value in rig.calls if entity == rig.actor] == (
        [-400] if feedback == "foreign" else [-400, 0]
    )
    assert rig.c._inverter_limit_confirmed(True)
    assert hass.states.is_state(PLUG, "on") and not rig.grid.closed

    rig.time(300)
    hass.states.async_set(GATE, "off")
    hass.states.async_set(output, "off")
    await rig.grid._timer(NOW + timedelta(seconds=300))
    await hass.async_block_till_done()
    assert rig.grid.closed and _OWNER not in hass.data


async def test_manual_soc_refresh_removal_returns_late_contextless_export(
    make_grid_charge, hass, hass_storage
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        data={CONF_FEEDIN_ENABLED: True},
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    entry = rig.c.entry
    hass.data[_OWNER] = entry.entry_id
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=entry.entry_id, storage_id=PORTABLE)
    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()

    async def write(call):
        entity, value = call.data["entity_id"], call.data["value"]
        rig.calls.append((entity, value))
        if value == 0:
            state = hass.states.get(entity)
            hass.states.async_set(entity, "0", state.attributes, context=call.context)

    hass.services.async_register("number", "set_value", write)
    await rig.c._execute_feedin(400, "test forecast export")
    assert rig.c._feedin_read_power_w() == 0
    assert rig.c._feedin_entity_export_open(rig.actor)
    assert not await rig.grid.close()
    await async_remove_entry(hass, entry)

    rig.time(300)
    hass.states.async_set(output, "off")
    await rig.grid._timer(NOW + timedelta(seconds=300))
    await hass.async_block_till_done()
    assert hass.states.is_state(PLUG, "off") and not rig.c.grid_storage.paths
    assert not rig.grid.closed and hass.data[_OWNER] == entry.entry_id
    assert rig.grid.store.key in hass_storage

    rig.direct(-400, context=Context())
    await hass.async_block_till_done()
    assert [value for entity, value in rig.calls if entity == rig.actor] == [-400, 0]
    assert rig.c._feedin_read_power_w() == 0
    assert not rig.c._feedin_entity_export_open(rig.actor)
    assert rig.grid.closed and _OWNER not in hass.data
    assert rig.grid.store.key not in hass_storage


@pytest.mark.freeze_time(real_asyncio=True)
async def test_manual_soc_refresh_lost_gate_protection_withdraws_inflight_export(
    make_grid_charge, hass
):
    output = "switch.portable_output"
    rig = await make_grid_charge(
        takeover=False,
        data={CONF_FEEDIN_ENABLED: True},
        portable_data={CONF_LOAD_OUTPUT_SWITCH: output, CONF_LOAD_MIN_RUNTIME_MIN: 5},
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(output, "unavailable")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    await rig.action(gc.REFRESH_SOC, entry_id=rig.c.entry.entry_id, storage_id=PORTABLE)
    rig.time(10)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert not rig.grid.block_export and rig.grid.view[PORTABLE]["soc_refresh_pending"]

    entered, finish, discharge_blocked = (
        asyncio.Event(),
        asyncio.Event(),
        asyncio.Event(),
    )

    async def delayed_export(call):
        key, value = call.data["entity_id"], call.data["value"]
        rig.calls.append((key, value))
        if key == rig.actor and value < 0:
            entered.set()
            await finish.wait()
        state = hass.states.get(key)
        hass.states.async_set(key, str(value), state.attributes, context=call.context)
        if key == LIMIT:
            hass.states.async_set(LIMIT_FEEDBACK, "on" if value == 0 else "off")
            discharge_blocked.set()

    hass.services.async_register("number", "set_value", delayed_export)
    task = hass.async_create_task(rig.c._execute_feedin(400, "test forecast export"))
    rig.c._feedin_task = task
    protect = None
    try:
        await asyncio.wait_for(entered.wait(), 2)
        rig.watts(LIMIT, 800)
        hass.states.async_set(LIMIT_FEEDBACK, "off")
        hass.states.async_set(GATE, "unavailable")
        protect = hass.async_create_task(rig.grid.tick())
        await asyncio.wait_for(discharge_blocked.wait(), 2)
        assert rig.c._inverter_limit_confirmed(True)
        assert rig.c.feedin_stop_diagnostic()["stop"]["needs_zero_report"]
        assert rig.c._feedin_read_power_w() == 0
    finally:
        finish.set()
        await task
        if protect is not None:
            await protect

    assert [value for key, value in rig.calls if key == rig.actor] == [-400, 0]
    assert rig.c._feedin_read_power_w() == 0
    assert not rig.c._feedin_open_exports
    assert hass.states.is_state(PLUG, "on")

    hass.states.async_set(GATE, "off")
    hass.states.async_set(output, "off")
    rig.time(300)
    await rig.grid.tick()
    assert hass.states.is_state(PLUG, "off")


@pytest.mark.parametrize("during", [False, True])
@pytest.mark.parametrize("value", ["-400", "unavailable"])
async def test_manual_soc_refresh_rejects_an_unconfirmed_or_exporting_setpoint(
    make_grid_charge, hass, during, value
):
    rig = await make_grid_charge(takeover=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    state = hass.states.get(rig.actor)
    if during:

        async def change_setpoint(call):
            rig.calls.append((LIMIT, call.data["value"]))
            rig.watts(LIMIT, 0)
            hass.states.async_set(LIMIT_FEEDBACK, "on")
            hass.states.async_set(rig.actor, value, state.attributes)

        hass.services.async_register("number", "set_value", change_setpoint)
    else:
        hass.states.async_set(rig.actor, value, state.attributes)

    with pytest.raises(ServiceValidationError):
        await rig.action(
            gc.REFRESH_SOC, entry_id=rig.c.entry.entry_id, storage_id=PORTABLE
        )
    assert rig.calls == ([(LIMIT, 0)] if during else [])
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")


async def test_manual_soc_refresh_preserves_the_confirmed_positive_baseline(
    make_grid_charge, hass
):
    rig = await make_grid_charge(takeover=False, data={gs.BASELINE: 20})
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    rig.direct(20, context=Context())
    await rig.grid.start()
    data = {"entry_id": rig.c.entry.entry_id, "storage_id": PORTABLE}
    row = await rig.action(gc.REFRESH_SOC, **data)
    assert row["soc_refresh_pending"]
    assert rig.c._feedin_read_power_w() == -20
    rig.time(1)
    hass.states.async_set(PORTABLE_SOC, "52", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert rig.c._feedin_read_power_w() == -20
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]


@pytest.mark.parametrize("during", [False, True])
async def test_manual_soc_refresh_withdraws_on_confirmed_charging_feedback(
    make_grid_charge, hass, during
):
    feedback = "binary_sensor.actual_charge"
    rig = await make_grid_charge(
        takeover=False,
        portable_data={CONF_LOAD_CHARGING_FEEDBACK_ENTITY: feedback},
    )
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    hass.states.async_set(feedback, "off" if during else "on")
    await rig.grid.start()
    data = {"entry_id": rig.c.entry.entry_id, "storage_id": PORTABLE}
    if not during:
        with pytest.raises(ServiceValidationError):
            await rig.action(gc.REFRESH_SOC, **data)
        assert rig.calls == []
        return

    await rig.action(gc.REFRESH_SOC, **data)
    rig.time(1)
    hass.states.async_set(feedback, "on")
    await hass.async_block_till_done()
    assert hass.states.is_state(PLUG, "off") and hass.states.is_state(GATE, "off")
    assert rig.calls == [(LIMIT, 0), (PLUG, True), (PLUG, False)]
    assert not rig.grid.view[PORTABLE]["soc_refresh_pending"]


@pytest.mark.parametrize(
    "blocker", ["admin", "gate", "plug", "sleep", "headroom", "store"]
)
async def test_manual_soc_refresh_blocks_unsafe_input_commands(
    make_grid_charge, hass, hass_read_only_user, monkeypatch, blocker
):
    rig = await make_grid_charge(takeover=False)
    if blocker != "plug":
        hass.states.async_set(PLUG, "off")
    if blocker != "sleep":
        hass.states.async_set(PORTABLE_SOC, "unavailable")
    if blocker == "gate":
        hass.states.async_set(GATE, "on")
    if blocker == "headroom":
        rig.watts(GRID, 550)
    await rig.grid.start()
    data = {"entry_id": rig.c.entry.entry_id, "storage_id": PORTABLE}
    if blocker == "admin":
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                gc.REFRESH_SOC,
                data,
                blocking=True,
                context=Context(user_id=hass_read_only_user.id),
            )
    elif blocker == "store":
        with monkeypatch.context() as transient:
            transient.setattr(rig.grid.store, "_read_only", True)
            with pytest.raises(OSError, match="Grid charge journal was not written"):
                await rig.action(gc.REFRESH_SOC, **data)
    else:
        with pytest.raises(ServiceValidationError):
            await rig.action(gc.REFRESH_SOC, **data)
    assert all(actor not in (PLUG, GATE) for actor, _ in rig.calls)
    assert not rig.grid.orders and not rig.c.grid_storage.owned


async def test_grid_journal_write_failure_preserves_main_protective_stop(
    make_grid_charge, hass, monkeypatch, caplog
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    await rig.action(gc.START, target_soc=65)
    assert rig.grid.control.owns_import and rig.calls[-1] == (HELPER, 600)
    previous = rig.grid.previous

    async def write_failure(_envelope):
        raise WriteError("simulated disk failure during stop")

    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "_async_write_data", write_failure)
        assert await rig.grid._release()
    assert "simulated disk failure during stop" in caplog.text
    assert rig.grid.previous is previous
    assert rig.calls[-2:] == [(HELPER, 0), (INHIBIT, True)]
    assert hass.states.is_state(INHIBIT, "on")


async def test_cancel_stops_running_grid_storage_despite_journal_write_failure(
    make_grid_charge, hass, monkeypatch, hass_storage
):
    rig = await make_grid_charge(takeover=False)
    await rig.action(gc.START, storage_id=PORTABLE, target_soc=65)
    assert hass.states.is_state(GATE, "on")
    previous = hass_storage[rig.grid.store.key]["data"]

    async def write_failure(_envelope):
        raise WriteError("simulated disk failure during cancellation")

    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "_async_write_data", write_failure)
        with pytest.raises(OSError, match="Grid charge journal was not written"):
            await rig.action(gc.CANCEL, storage_id=PORTABLE)
        assert PORTABLE not in rig.grid.orders
        assert hass.states.is_state(GATE, "off")
        await rig.grid.tick()
        assert rig.calls == [(LIMIT, 0), (GATE, True), (GATE, False)]
        assert hass_storage[rig.grid.store.key]["data"] == previous


@pytest.mark.parametrize("manual_pending", [False, True])
async def test_grid_shutdown_releases_and_defers_journal_to_ha_final_write(
    make_grid_charge, hass, hass_storage, manual_pending
):
    rig = await make_grid_charge(takeover=False, data={gs.ACTOR: HELPER})
    await rig.action(gc.START, storage_id=PORTABLE, target_soc=65)
    key = rig.grid.store.key
    before = hass_storage[key]["data"]
    assert before["storage"] and hass.states.is_state(GATE, "on")
    if manual_pending:
        helper = hass.states.get(HELPER)
        rig.grid.manual_input(
            HELPER, helper, gc.OperatorValue(0, 1, helper.context.id), True
        )
    after_grid_close = []

    async def stop(_event):
        assert await rig.grid.close()
        after_grid_close.append(True)

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, stop)
    hass.set_state(CoreState.stopping)
    try:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert after_grid_close == [True]
        assert rig.grid.closed and hass.states.is_state(GATE, "off")
        assert hass_storage[key]["data"] == before

        hass.set_state(CoreState.final_write)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
        final = hass_storage[key]["data"]
        assert final["storage"] == {}
        assert final["orders"] == ([] if manual_pending else before["orders"])
        if manual_pending:
            assert final["last"][PORTABLE] == "cancelled"
    finally:
        hass.set_state(CoreState.running)


async def test_grid_stop_state_does_not_confirm_a_new_on_booking(
    make_grid_charge, hass, hass_storage
):
    rig = await make_grid_charge()
    hass.set_state(CoreState.stopping)
    try:
        with pytest.raises(OSError, match="Grid charge journal was not written"):
            await rig.action(gc.START, target_soc=65)
        assert not rig.grid.orders and not rig.calls
        hass.set_state(CoreState.final_write)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
        assert rig.grid.store.key not in hass_storage
    finally:
        hass.set_state(CoreState.running)


async def test_grid_final_write_replaces_queued_intermediate_state(
    make_grid_charge, hass, hass_storage
):
    rig = await make_grid_charge()
    await rig.grid.tick()
    key = rig.grid.store.key
    before = hass_storage[key]["data"]
    hass.set_state(CoreState.stopping)
    try:
        rig.grid.last[PORTABLE] = "scheduled"
        await rig.grid.save(require_write=False)
        del rig.grid.last[PORTABLE]
        assert await rig.grid.close()
        hass.set_state(CoreState.final_write)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
        assert hass_storage[key]["data"] == before
    finally:
        hass.set_state(CoreState.running)


async def test_normal_unload_can_retry_unconfirmed_grid_journal(
    make_grid_charge, hass, monkeypatch, hass_storage
):
    rig = await make_grid_charge(takeover=False)
    await rig.action(gc.START, storage_id=PORTABLE, target_soc=65)
    assert hass.states.is_state(GATE, "on")

    async def write_failure(_envelope):
        raise WriteError("simulated disk failure during unload")

    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "_async_write_data", write_failure)
        with pytest.raises(OSError, match="Grid charge journal was not written"):
            await rig.grid.close()
        assert not rig.grid.closed
        assert hass.states.is_state(GATE, "off")
        assert hass_storage[rig.grid.store.key]["data"]["storage"]

    assert await rig.grid.close()
    assert rig.grid.closed
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}


async def test_cancelled_journal_write_drains_before_compensating_save(
    make_grid_charge, monkeypatch, hass_storage
):
    rig = await make_grid_charge()
    await rig.grid.tick()
    first_write = asyncio.Event()
    allow_first_write = asyncio.Event()
    retry_started = asyncio.Event()
    writes = []
    write = rig.grid.store._async_write_data

    async def write_in_order(envelope):
        status = envelope["data"]["last"][PORTABLE]
        if status == "scheduled":
            first_write.set()
            await allow_first_write.wait()
        await write(envelope)
        writes.append(status)

    async def retry():
        retry_started.set()
        await rig.grid.save()

    monkeypatch.setattr(rig.grid.store, "_async_write_data", write_in_order)
    rig.grid.last[PORTABLE] = "scheduled"
    original = asyncio.create_task(rig.grid.save())
    await first_write.wait()
    original.cancel()
    rig.grid.last[PORTABLE] = "cancelled"
    compensating = asyncio.create_task(retry())
    await retry_started.wait()
    assert not original.done() and writes == []
    allow_first_write.set()
    with pytest.raises(asyncio.CancelledError):
        await original
    await compensating
    assert writes == ["scheduled", "cancelled"]
    assert hass_storage[rig.grid.store.key]["data"]["last"][PORTABLE] == "cancelled"


async def test_manual_grid_cancellation_releases_even_from_action_with_unwritable_journal(
    make_grid_charge, hass, monkeypatch
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    await rig.action(gc.START, storage_id=PORTABLE, target_soc=65)
    assert hass.states.is_state(GATE, "on")
    helper = hass.states.get(HELPER)
    rig.grid.manual_input(
        HELPER,
        helper,
        gc.OperatorValue(0, 1, helper.context.id),
        True,
    )

    async def write_failure(_envelope):
        raise WriteError("simulated disk failure during manual takeover")

    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "_async_write_data", write_failure)
        with pytest.raises(OSError, match="Grid charge journal was not written"):
            await rig.action(gc.START, target_soc=65)
        assert PORTABLE not in rig.grid.orders
        assert hass.states.is_state(GATE, "off")


async def test_runtime_failure_withdraws_active_permission_and_clears_ess_request(
    make_grid_charge, monkeypatch, caplog
):
    rig = await make_grid_charge()
    await rig.action(gc.START, target_soc=65)
    assert rig.grid.authorized(gs.MAIN)
    with monkeypatch.context() as transient:

        def broken_tariff(*_args):
            raise RuntimeError("tariff adapter failed")

        transient.setattr(gc, "allocation", broken_tariff)
        await rig.grid.tick()
    assert "withdrawing permission" in caplog.text
    assert not rig.grid.authorized(gs.MAIN)
    assert rig.calls[-2:] == [(ACTOR, 0), (INHIBIT, True)]


@pytest.mark.parametrize(
    ("blocker", "reason"),
    [
        ("calibration", "conflict"),
        ("bms", "protection"),
        ("manual", "manual"),
        ("pending_export", "setpoint"),
    ],
)
async def test_main_order_respects_existing_safety_and_actor_ownership(
    make_grid_charge, hass, blocker, reason
):
    rig = await make_grid_charge()
    if blocker == "calibration":
        rig.c._load_power_calibration_id = PORTABLE
    elif blocker == "bms":
        hass.states.async_set(BMS, "off")
    elif blocker == "manual":
        rig.c._feedin_manual_until = NOW.date() + timedelta(days=1)
        rig.c._feedin_manual_entity = ACTOR
    else:
        rig.c._feedin_write_pending = True
    row = await rig.action(gc.START, target_soc=65)
    assert row["status"] == "blocked" and row["reason"] == reason
    assert rig.calls == []


async def test_main_order_ignores_legacy_automation_state(
    make_grid_charge, hass, monkeypatch
):
    rig = await make_grid_charge(data={LEGACY_KEY: AUTOMATION})
    hass.states.async_set(AUTOMATION, "off")
    await rig.grid.start()
    observe = Mock(wraps=rig.grid.control.observe)
    monkeypatch.setattr(rig.grid.control, "observe", observe)
    hass.states.async_set(AUTOMATION, "on")
    await hass.async_block_till_done()
    observe.assert_not_called()

    row = await rig.action(gc.START, target_soc=65)

    assert row["status"] == "starting"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600)]
    assert hass.states.is_state(AUTOMATION, "on")
    assert await rig.grid.close()


async def test_main_order_ignores_legacy_phase_bindings(
    make_grid_charge, hass, monkeypatch
):
    phases = ["sensor.l1", "sensor.l2", "sensor.l3"]
    rig = await make_grid_charge(data={"grid_charge_phases": phases})
    await rig.grid.start()
    observe = Mock(wraps=rig.grid.control.observe)
    monkeypatch.setattr(rig.grid.control, "observe", observe)
    hass.states.async_set(phases[0], "unavailable")
    await hass.async_block_till_done()
    observe.assert_not_called()

    row = await rig.action(gc.START, target_soc=65)

    assert row["status"] == "starting"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600)]
    assert await rig.grid.close()


async def test_start_restores_only_owned_interlock_without_takeover(
    make_grid_charge, hass
):
    rig = await make_grid_charge(takeover=False)
    hass.states.async_set(INHIBIT, "off")
    await rig.grid.store.async_save(
        {"control": {"regular": True, "override": True, "switch": INHIBIT}}
    )

    await rig.grid.start()

    assert rig.calls == [(INHIBIT, True)]
    assert not rig.grid.control.override
    assert gs.MAIN not in rig.grid.view
    rig.watts(GRID, -100)
    await hass.async_block_till_done()
    rig.time(6)
    await rig.grid.tick()
    assert rig.calls == [(INHIBIT, True)]


async def test_disabled_runtime_keeps_no_timer_or_actions(make_grid_charge):
    rig = await make_grid_charge(enabled=False, takeover=False)
    await rig.grid.start()
    assert await rig.grid.close()
    assert not rig.grid.view
    assert rig.calls == []
    assert await rig.grid.store.async_load() is None


async def test_disabled_runtime_discards_order_without_open_stop(make_grid_charge):
    rig = await make_grid_charge(enabled=False, takeover=False)
    old_binding = rig.grid.binding()
    old_binding["actors"][8:10] = [True, True]
    await rig.store_main_order(old_binding)

    await rig.grid.start()

    assert not rig.grid._callbacks and rig.calls == []
    assert (await rig.grid.store.async_load())["orders"] == []

    rig.c.raw_config[gs.ENABLE] = rig.c.raw_config[gs.TAKEOVER] = True
    await rig.grid.start()
    assert not rig.grid.orders and rig.calls == []
    assert await rig.grid.close()


async def test_disabled_runtime_recovers_journal_until_ess_confirms_zero(
    make_grid_charge, hass
):
    rig = await make_grid_charge(enabled=False, takeover=False)
    rig.current_readback = False
    rig.watts(ACTOR, 300)
    rig.watts(READBACK, 300)
    hass.states.async_set(INHIBIT, "off")
    await rig.grid.store.async_save(
        {
            "binding": rig.grid.binding(),
            "control": {
                "override": True,
                "switch": INHIBIT,
                "helper": ACTOR,
                "request_w": 300,
                "awaiting_ess": True,
            },
        }
    )

    await rig.grid.start()

    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
    assert rig.grid.block_export and rig.grid.control.owns_import
    assert rig.grid._callbacks
    assert not await rig.grid.close()
    with pytest.raises(ServiceValidationError, match="Unknown storage"):
        await rig.action(gc.START, target_soc=65)

    rig.watts(READBACK, 0)
    await hass.async_block_till_done()

    assert not rig.grid.block_export and not rig.grid.control.owns_import
    assert not rig.grid._callbacks
    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
    assert (await rig.grid.store.async_load())["control"]["helper"] is None
    assert await rig.grid.close()


async def test_disabled_grid_orders_still_withdraw_previous_import_with_read_only_journal(
    make_grid_charge, hass, hass_storage, monkeypatch
):
    rig = await make_grid_charge(enabled=False, takeover=False)
    rig.current_readback = False
    rig.watts(ACTOR, 300)
    rig.watts(READBACK, 300)
    hass.states.async_set(INHIBIT, "off")
    await rig.store_main_order(
        rig.grid.binding(),
        control={
            "override": True,
            "switch": INHIBIT,
            "helper": ACTOR,
            "request_w": 300,
            "awaiting_ess": True,
        },
    )
    store_key = rig.grid.store.key
    before = hass_storage[store_key]["data"]
    assert before["orders"]

    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "_read_only", True)
        await rig.grid.start()
        assert not rig.grid.orders
        assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
        assert rig.grid.block_export and rig.grid.control.owns_import
        assert rig.grid._callbacks

        rig.watts(READBACK, 0)
        await hass.async_block_till_done()
        assert not rig.grid.block_export and not rig.grid.control.owns_import
        assert not rig.grid._callbacks
        assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
        assert hass_storage[store_key]["data"] == before


@pytest.mark.parametrize("replacement", ["new", "missing"])
async def test_disabled_runtime_does_not_restore_journal_to_changed_actors(
    make_grid_charge, replacement
):
    switch = "switch.replacement" if replacement == "new" else None
    rig = await make_grid_charge(
        enabled=False,
        takeover=False,
        data={gs.SWITCH: switch, gs.ACTOR: "number.replacement"},
    )
    await rig.grid.store.async_save(
        {
            "control": {
                "override": True,
                "switch": INHIBIT if switch else None,
                "helper": ACTOR,
                "request_w": 300,
            },
        }
    )

    await rig.grid.start()

    assert not rig.grid.block_export and not rig.grid._callbacks
    assert rig.calls == []


async def test_disabled_runtime_retains_protective_stop_with_missing_readback(
    make_grid_charge, hass
):
    rig = await make_grid_charge(
        enabled=False, takeover=False, data={gs.READBACK: None}
    )
    rig.current_readback = False
    rig.watts(ACTOR, 300)
    hass.states.async_set(INHIBIT, "off")
    await rig.grid.store.async_save(
        {
            "control": {
                "override": True,
                "switch": INHIBIT,
                "helper": ACTOR,
                "readback": READBACK,
                "request_w": 300,
                "awaiting_ess": True,
            },
        }
    )

    await rig.grid.start()

    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
    assert rig.grid.block_export and await rig.grid.close() is False
    assert (await rig.grid.store.async_load())["control"]["awaiting_ess"] is True
    rig.watts("sensor.replacement", 0)
    rig.c.raw_config[gs.READBACK] = "sensor.replacement"
    assert not await rig.grid.close()
    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]

    rig.c.raw_config[gs.READBACK] = READBACK
    rig.time(1, without=(READBACK,))
    rig.watts(READBACK, 0)
    assert await rig.grid.close()


@pytest.mark.parametrize(
    ("enabled", "takeover", "expected"),
    [
        (True, True, {"main": None, PORTABLE: PORTABLE}),
        (True, False, {PORTABLE: PORTABLE}),
        (False, True, {}),
    ],
)
async def test_sensor_platform_places_order_entities_on_their_battery_device(
    make_grid_charge, hass, enabled, takeover, expected
):
    rig = await make_grid_charge(enabled=enabled, takeover=takeover)
    registered = {}

    def add_entities(entities, *, config_subentry_id=None):
        for entity in entities:
            if isinstance(entity, GridChargeSensor):
                registered[entity.key] = config_subentry_id

    await async_setup_sensors(hass, rig.c.entry, add_entities)
    assert registered == expected


async def test_existing_foreign_import_setpoint_is_neither_replaced_nor_zeroed(
    make_grid_charge, hass
):
    rig = await make_grid_charge()
    rig.watts(ACTOR, 275)
    rig.watts(READBACK, 275)
    preview = await rig.action(gc.START, target_soc=65, preview=True)
    assert preview["reason"] == "manual"
    result = await rig.action(gc.START, target_soc=65)
    assert result["status"] == "blocked" and result["reason"] == "manual"
    await rig.action(gc.CANCEL)
    assert float(hass.states.get(ACTOR).state) == 275
    assert rig.calls == []
    assert not rig.grid.control.owns_import


async def test_positive_baseline_allows_main_order_and_restores_after_ess_confirmation(
    make_grid_charge, hass
):
    rig = await make_grid_charge(data={gs.BASELINE: 20})
    rig.watts(READBACK, 20)
    hass.states.async_set(ACTOR, "20", dict(hass.states.get(ACTOR).attributes))

    started = await rig.action(gc.START, target_soc=65)
    assert started["status"] == "starting"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600)]

    rig.current_readback = False
    stopped = await rig.action(gc.CANCEL)
    assert stopped["status"] == "stopping"
    assert rig.calls[-2:] == [(ACTOR, 20), (INHIBIT, True)]
    assert rig.grid.block_export and rig.grid.control.owns_import

    rig.watts(READBACK, 0)
    await rig.grid.tick()
    assert rig.grid.block_export
    rig.watts(READBACK, 20)
    await rig.grid.tick()
    assert not rig.grid.block_export and not rig.grid.control.owns_import
    assert hass.states.get(ACTOR).state == "20.0"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600), (ACTOR, 20), (INHIBIT, True)]


@pytest.mark.parametrize("storage_id", [gs.MAIN, PORTABLE])
@pytest.mark.parametrize(
    ("idle", "manual", "status", "reason"),
    [
        (0, False, "blocked", "setpoint"),
        (21, False, "blocked", "manual"),
        (20, False, "scheduled", None),
        (20, True, "blocked", "manual"),
    ],
)
async def test_positive_baseline_gates_orders_without_rewriting_idle_setpoint(
    make_grid_charge, hass, storage_id, idle, manual, status, reason
):
    rig = await make_grid_charge(data={gs.BASELINE: 20})
    rig.watts(READBACK, idle)
    hass.states.async_set(ACTOR, str(idle), dict(hass.states.get(ACTOR).attributes))
    if manual:
        rig.c._feedin_manual_until = NOW.date() + timedelta(days=1)

    preview = await rig.action(
        gc.START, storage_id=storage_id, target_soc=65, preview=True
    )
    assert preview["status"] == status and preview["reason"] == reason
    assert rig.calls == []

    await rig.action(gc.START, storage_id=storage_id, target_soc=65)
    if reason:
        assert rig.calls == []
    elif storage_id == PORTABLE:
        assert (GATE, True) in rig.calls
    else:
        assert (ACTOR, 600) in rig.calls
    await rig.action(gc.CANCEL, storage_id=storage_id)
    assert float(hass.states.get(ACTOR).state) == idle
    if storage_id == PORTABLE:
        assert not any(entity == ACTOR for entity, _ in rig.calls)


async def test_positive_baseline_binding_change_discards_stored_order(make_grid_charge):
    rig = await make_grid_charge(data={gs.BASELINE: 20})
    previous = {**rig.grid.binding(), gs.BASELINE: 25}
    await rig.store_main_order(previous)

    await rig.grid.start()

    assert gs.MAIN not in rig.grid.orders
    assert rig.calls == []


async def test_preview_blocks_charge_if_ess_feedback_is_also_the_correction(
    make_grid_charge,
):
    rig = await make_grid_charge(data={gs.CORRECTION: READBACK})

    preview = await rig.action(gc.START, target_soc=65, preview=True)

    assert preview["status"] == "blocked" and preview["reason"] == "setpoint"
    assert rig.calls == []


async def test_revocation_after_durable_booking_preserves_prior_request_for_recovery(
    make_grid_charge, hass, monkeypatch
):
    rig = await make_grid_charge()
    await rig.action(gc.START, target_soc=65)
    assert rig.calls[-1] == (ACTOR, 600)
    rig.time(10)
    rig.watts(GRID, 700)
    rig.watts(BATTERY, 600)

    pending = []
    actual_save = rig.grid.store.async_save

    async def save_then_revoke(payload):
        await actual_save(payload)
        control = payload["control"]
        if control["request_w"] == 700:
            pending.append(payload)
            hass.states.async_set(BMS, "off")

    with monkeypatch.context() as transient:
        transient.setattr(rig.grid.store, "async_save", save_then_revoke)
        await rig.grid.tick()
    assert len(pending) == 1
    assert pending[0]["control"]["previous_w"] == 600
    assert rig.grid.view[gs.MAIN]["reason"] == "protection"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600), (ACTOR, 0), (INHIBIT, True)]

    # Simulate interruption after the newer booking but before it could be
    # dispatched. The previously committed value is still on the helper.
    rig.c.grid_charge = gc.GridCharge(rig.c)
    rig.watts(ACTOR, 600)
    rig.watts(READBACK, 600)
    hass.states.async_set(INHIBIT, "off")
    await rig.grid.store.async_save(pending[0])
    rig.calls.clear()
    await rig.grid.start()
    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
    assert not rig.grid.control.owns_import
    assert rig.grid.view[gs.MAIN]["reason"] == "protection"


async def test_parallel_orders_reserve_house_headroom_after_a_real_load_step(
    make_grid_charge, hass
):
    rig = await make_grid_charge(data={"ac_base_load_w": 100})
    rig.watts(GRID, 100)
    await rig.action(
        gc.START,
        storage_id=PORTABLE,
        target_soc=70,
        end=(NOW + timedelta(hours=1)).isoformat(),
    )
    assert rig.calls == [(LIMIT, 0), (GATE, True)]
    rig.time(10)
    rig.watts(PORTABLE_WATTS, 300)
    rig.watts(GRID, 400)
    row = await rig.action(gc.START, target_soc=65)
    assert row["intervals"][0]["power_w"] == 400
    assert row["status"] == "starting"
    assert rig.calls[-2:] == [(INHIBIT, False), (ACTOR, 800)]

    rig.time(20)
    rig.watts(GRID, 800)
    rig.watts(BATTERY, 400)
    await rig.grid.tick()
    assert rig.grid.view[PORTABLE]["status"] == "charging"
    assert rig.grid.view[gs.MAIN]["status"] == "charging"
    assert rig.calls[-1] == (ACTOR, 800)

    rig.time(25)
    # The house rises from 100 W to 500 W. ESS reduces battery draw to
    # zero at the current total setpoint, while the portable path draws 300 W.
    rig.watts(BATTERY, 0)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "waiting_limit"
    assert rig.grid.view[PORTABLE]["status"] == "charging"
    assert rig.calls[-2:] == [(ACTOR, 0), (INHIBIT, True)]
    assert hass.states.is_state(GATE, "on")
    assert rig.grid.block_discharge and rig.grid.block_export


async def test_house_load_step_limits_execution_without_changing_forecast(
    make_grid_charge, hass
):
    rig = await make_grid_charge(
        data={
            gs.LIMIT: 3000,
            gs.POWER: 2300,
            "charger_max_power_w": 2300,
            "ac_base_load_w": 400,
        }
    )
    hass.states.async_set(
        ACTOR, "0", {"unit_of_measurement": "W", "min": -3000, "max": 3000, "step": 1}
    )
    rig.c.data = {
        "consumption_forecast": [
            {"t": NOW.isoformat(), "duration_h": 1, "ac_w": 400},
        ]
    }
    rig.watts(GRID, 2600)
    window = {"target_soc": 80, "end": (NOW + timedelta(hours=1)).isoformat()}
    preview = await rig.action(gc.START, preview=True, **window)
    assert preview["intervals"][0]["power_w"] == 2300
    assert rig.calls == []

    row = await rig.action(gc.START, **window)
    assert row["intervals"] == preview["intervals"]
    assert rig.grid._reserved == {gs.MAIN: 400}
    assert rig.calls == [(INHIBIT, False), (ACTOR, 3000)]

    rig.time(10)
    rig.watts(GRID, 3000)
    rig.watts(BATTERY, 400)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "charging"
    assert rig.calls == [(INHIBIT, False), (ACTOR, 3000)]

    rig.time(20)
    rig.watts(BATTERY, 0)
    await rig.grid.tick()
    row = rig.grid.view[gs.MAIN]
    assert row["status"] == "waiting_limit" and row["reason"] == "limit"
    assert row["intervals"][0]["power_w"] == 2300
    assert rig.calls[-2:] == [(ACTOR, 0), (INHIBIT, True)]

    rig.time(25)
    rig.watts(GRID, 400)
    await rig.grid.tick()
    assert rig.grid._reserved == {gs.MAIN: 2300}
    assert rig.calls == [
        (INHIBIT, False),
        (ACTOR, 3000),
        (ACTOR, 0),
        (INHIBIT, True),
        (INHIBIT, False),
        (ACTOR, 2700),
    ]


@pytest.mark.parametrize(
    ("portable_first", "measured_w", "selected"),
    [
        (False, 600, {gs.MAIN: 400}),
        (True, 600, {PORTABLE: 300, gs.MAIN: 100}),
        (True, 800, {gs.MAIN: 200}),
    ],
)
async def test_live_headroom_keeps_deadline_priority_and_full_portable_power(
    make_grid_charge, hass, portable_first, measured_w, selected
):
    rig = await make_grid_charge(data={gs.LIMIT: 1000})
    start = NOW + timedelta(seconds=10)
    end = NOW + timedelta(hours=1)
    await rig.action(
        gc.START,
        storage_id=PORTABLE,
        target_soc=70,
        start=start.isoformat(),
        end=(end - timedelta(minutes=5) if portable_first else end).isoformat(),
    )
    await rig.action(
        gc.START, target_soc=65, start=start.isoformat(), end=end.isoformat()
    )
    assert rig.calls == []

    rig.time(10)
    rig.watts(GRID, measured_w)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["intervals"][0]["power_w"] == 600
    assert rig.grid.view[PORTABLE]["intervals"][0]["power_w"] == 300
    assert rig.grid._reserved == selected
    assert hass.states.is_state(GATE, "on" if PORTABLE in selected else "off")
    assert rig.calls == ([(LIMIT, 0), (GATE, True)] if PORTABLE in selected else []) + [
        (INHIBIT, False),
        # A newly opened gate may not appear in the meter until next cycle.
        (ACTOR, 1000),
    ]


@pytest.mark.parametrize("observed", [False, True])
async def test_live_dispatch_reserves_shared_cascade_outputs_once(
    make_grid_charge, hass, monkeypatch, observed
):
    rig = await make_grid_charge(takeover=False, data={gs.LIMIT: 740})
    for key, subentry_type, data in (
        ("chain", SUBENTRY_TYPE_CASCADE, {CONF_CASCADE_MEMBER_IDS: ["b1", "b2", "b3"]}),
        (
            "b1",
            SUBENTRY_TYPE_LOAD,
            {
                CONF_LOAD_OUTPUT_SWITCH: "switch.b1_out",
                CONF_LOAD_OUTPUT_OVERHEAD_W: 30,
            },
        ),
        (
            "b2",
            SUBENTRY_TYPE_LOAD,
            {
                CONF_LOAD_OUTPUT_SWITCH: "switch.b2_out",
                CONF_LOAD_OUTPUT_OVERHEAD_W: 10,
            },
        ),
        ("b3", SUBENTRY_TYPE_LOAD, {}),
    ):
        assert hass.config_entries.async_add_subentry(
            rig.c.entry,
            ConfigSubentry(
                subentry_id=key,
                subentry_type=subentry_type,
                title=key,
                unique_id=None,
                data=data,
            ),
        )
    rig.c._device_control_pending.add("b1")
    assert grid_storage.manual_control_pending(rig.c, "b2")
    assert not grid_storage.manual_control_pending(rig.c, PORTABLE)
    rig.c._device_control_pending.clear()
    if observed:
        hass.states.async_set("switch.b1_out", "on")
        rig.time(1)
    rig.watts(GRID, 130 if observed else 100)
    units = {
        key: gc.Storage(key, 90, 90, 1500, 300, 1, 50, None) for key in ("b2", "b3")
    }
    end = NOW + timedelta(hours=1)
    rig.grid.orders = {key: gc.Order(key, 70, NOW, end, False) for key in units}
    rig.grid.allowed = dict.fromkeys(units, end)
    rows = {key: rig.grid._row(key, unit) for key, unit in units.items()}
    monkeypatch.setattr(gc.grid_storage, "can_start", lambda *_args: True)
    checked = {}

    async def verify_dispatch(coordinator, targets, authorized):
        checked.update((key, authorized(key)) for key in targets)

    monkeypatch.setattr(gc.grid_storage, "apply", verify_dispatch)
    await rig.grid._dispatch(dict.fromkeys(units, 300), units, rows)

    assert checked == {"b2": True, "b3": True}
    assert rig.grid._reserved == {"b2": 300 if observed else 330, "b3": 310}


async def test_restart_with_active_order_waits_for_confirmed_ess_zero(
    make_grid_charge, hass
):
    rig = await make_grid_charge()
    rig.current_readback = False
    await rig.grid.store.async_save(
        {
            "binding": rig.grid.binding(),
            "control": {
                "regular": True,
                "override": True,
                "helper": ACTOR,
                "request_w": 300,
                "switch": INHIBIT,
            },
            "orders": [
                {
                    "storage_id": gs.MAIN,
                    "target_soc": 65,
                    "start": NOW.isoformat(),
                    "end": (NOW + timedelta(hours=1)).isoformat(),
                }
            ],
        }
    )
    rig.watts(ACTOR, 300)
    rig.watts(READBACK, 300)
    hass.states.async_set(INHIBIT, "off")
    await rig.grid.start()
    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
    assert rig.grid.view[gs.MAIN]["reason"] == "cleanup"
    assert gs.MAIN in rig.grid.orders
    assert not rig.grid.authorized(gs.MAIN)
    rig.time(20)
    await rig.grid._timer(NOW + timedelta(seconds=20))
    assert rig.calls == [(ACTOR, 0), (INHIBIT, True)]
    assert rig.grid.block_export

    await rig.action(gc.CANCEL)
    rig.watts(READBACK, 0)
    assert await rig.grid.close()


async def test_external_zero_ends_the_paid_order_without_another_start_request(
    make_grid_charge,
):
    rig = await make_grid_charge()
    await rig.action(gc.START, target_soc=65)
    rig.time(10)
    rig.watts(GRID, 600)
    rig.watts(BATTERY, 600)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "charging"

    rig.watts(ACTOR, 0)
    rig.watts(READBACK, 0)
    rig.watts(GRID, 0)
    rig.watts(BATTERY, 0)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "cancelled"
    assert rig.grid.view[gs.MAIN]["reason"] == "manual"
    assert not rig.grid.orders
    rig.time(20)
    await rig.grid.tick()
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600), (INHIBIT, True)]


async def test_confirmed_charge_modulation_does_not_trigger_start_timeout(
    make_grid_charge,
):
    rig = await make_grid_charge()
    assert (await rig.action(gc.START, target_soc=65))["status"] == "starting"
    rig.time(ACTOR_CONFIRM_TIMEOUT_S)
    rig.watts(GRID, 700)
    rig.watts(BATTERY, 600)
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "charging"
    assert rig.grid.view[gs.MAIN]["active"]
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600), (ACTOR, 700)]


async def test_house_load_step_at_discharge_confirmation_prevents_gate_start(
    make_grid_charge, hass
):
    rig = await make_grid_charge(takeover=False)
    rig.watts(GRID, 450)
    rig.grid_after_inverter_limit = 650
    result = await rig.action(gc.START, storage_id=PORTABLE, target_soc=70)
    assert result["status"] == "waiting_device"
    assert hass.states.is_state(LIMIT_FEEDBACK, "on")
    assert hass.states.is_state(GATE, "off")
    assert rig.calls == [(LIMIT, 0)]
    assert not rig.grid.authorized(PORTABLE)
    assert not rig.grid.block_discharge


@pytest.mark.parametrize(
    ("changed_entity", "value", "key", "reason"),
    [
        (GRID_AVAILABLE, "off", gs.MAIN, "grid"),
        (BMS, "off", gs.MAIN, "protection"),
        (GRID, "800", gs.MAIN, "limit"),
        (PORTABLE_SOC, "unavailable", PORTABLE, "measurements"),
    ],
)
async def test_preview_identifies_live_obstacles_without_scheduling_or_actuating(
    make_grid_charge, hass, changed_entity, value, key, reason
):
    rig = await make_grid_charge()
    old = hass.states.get(changed_entity)
    hass.states.async_set(changed_entity, value, dict(old.attributes))
    result = await rig.action(gc.START, storage_id=key, target_soc=65, preview=True)
    assert result["status"] == "blocked" and result["reason"] == reason
    assert not result["active"]
    assert not rig.grid.orders and rig.calls == []


async def test_manual_gate_stop_faults_and_removes_portable_order(
    make_grid_charge, hass, hass_storage
):
    rig = await make_grid_charge(takeover=False)
    await rig.action(gc.START, storage_id=PORTABLE, target_soc=70)
    assert rig.calls == [(LIMIT, 0), (GATE, True)]
    hass.states.async_set(GATE, "off")
    await rig.grid.tick()
    row = rig.grid.view[PORTABLE]
    assert row["status"] == "fault" and row["reason"] == "device"
    assert not row["active"] and PORTABLE not in rig.grid.orders
    assert hass_storage[rig.grid.store.key]["data"]["orders"] == []
    await rig.grid.tick()
    assert rig.calls == [(LIMIT, 0), (GATE, True)]
    assert not rig.grid.block_discharge


async def test_recommendation_only_storage_does_not_inhibit_house_discharge(
    make_grid_charge, hass
):
    rig = await make_grid_charge(
        takeover=False, portable_data={CONF_LOAD_CONTROL_SWITCH: None}
    )
    row = await rig.action(gc.START, storage_id=PORTABLE, target_soc=70)
    assert row["status"] == "waiting_device" and row["reason"] == "device"
    assert rig.calls == []
    assert not rig.grid.block_discharge and not rig.grid.block_export
    assert hass.states.is_state(LIMIT_FEEDBACK, "off")


async def test_failed_portable_stop_still_withdraws_main_ess_request(
    make_grid_charge, monkeypatch
):
    rig = await make_grid_charge()
    await rig.action(
        gc.START,
        storage_id=PORTABLE,
        target_soc=70,
        end=(NOW + timedelta(hours=1)).isoformat(),
    )
    rig.watts(PORTABLE_WATTS, 300)
    rig.watts(GRID, 300)
    await rig.action(gc.START, target_soc=65)
    assert rig.grid.control.owns_import
    assert rig.c.grid_storage.owned == {PORTABLE}

    async def failed_storage_stop(_coordinator, targets, _authorized):
        assert targets == {}
        raise OSError("portable stop failed")

    with monkeypatch.context() as transient:
        transient.setattr(gc.grid_storage, "apply", failed_storage_stop)
        with pytest.raises(OSError, match="portable stop failed"):
            await rig.grid.close()
    assert rig.calls[-2:] == [(ACTOR, 0), (INHIBIT, True)]
    assert not rig.grid.control.owns_import
    assert rig.grid.block_discharge and rig.grid.block_export
    assert await rig.grid.close()


@pytest.mark.timeout(5, method="signal")
async def test_delayed_ess_zero_with_open_order_resumes_without_event_chatter(
    make_grid_charge, hass
):
    rig = await make_grid_charge()
    await rig.grid.start()
    await rig.action(gc.START, target_soc=65)
    assert rig.grid.control.owns_import
    rig.current_readback = False
    async with rig.grid.lock:
        hass.states.async_set(GRID_AVAILABLE, "off")
    await rig.grid.tick()
    assert rig.grid.recovering and gs.MAIN in rig.grid.orders
    assert rig.calls == [(INHIBIT, False), (ACTOR, 600), (ACTOR, 0), (INHIBIT, True)]

    # Keep the same order open and deliver ESS=0 through the real listener.
    async with rig.grid.lock:
        hass.states.async_set(GRID_AVAILABLE, "on")
    rig.current_readback = True
    rig.watts(READBACK, 0)
    await hass.async_block_till_done()
    await rig.grid._timer(NOW)
    await hass.async_block_till_done()
    assert not rig.grid.recovering and gs.MAIN in rig.grid.orders
    assert rig.calls == [
        (INHIBIT, False),
        (ACTOR, 600),
        (ACTOR, 0),
        (INHIBIT, True),
        (INHIBIT, False),
        (ACTOR, 600),
    ]
    await rig.action(gc.CANCEL)
    assert await rig.grid.close()


async def test_direct_helper_baseline_round_trip_and_restart(
    make_grid_charge, hass_storage
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    await rig.hass.async_block_till_done()

    from custom_components.battery_manager.sensor import BatteryManagerSocForecastSensor

    assert rig.grid.setpoint.baseline_w == 20
    sensor = BatteryManagerSocForecastSensor(rig.c)
    assert sensor.extra_state_attributes["grid_baseline_w"] == 20
    assert gs.BASELINE not in rig.c.raw_config
    assert rig.calls == []
    assert (
        hass_storage[rig.grid.store.key]["data"]["setpoint"]["learned"]["watts"] == 20
    )
    assert (await rig.action(gc.START, target_soc=65))["status"] == "starting"

    rig.current_readback = False
    await rig.action(gc.CANCEL)
    assert rig.calls[-2:] == [(HELPER, 20), (INHIBIT, True)]
    assert rig.grid.control.owns_import
    rig.watts(READBACK, 20)
    await rig.grid.tick()
    assert not rig.grid.control.owns_import

    assert await rig.grid.close()
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()
    assert rig.grid.setpoint.baseline_w == 20


async def test_direct_helper_baseline_survives_enabling_paid_orders(make_grid_charge):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    await rig.hass.async_block_till_done()

    assert await rig.grid.close()
    rig.c.raw_config[gs.ENABLE] = True
    rig.c.raw_config[gs.LIMIT] = 1000
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()
    assert rig.grid.setpoint.baseline_w == 20
    assert (await rig.action(gc.START, target_soc=65))["status"] == "starting"
    await rig.action(gc.CANCEL)
    assert [call for call in rig.calls if call[0] == HELPER] == [
        (HELPER, 600),
        (HELPER, 20),
    ]


@pytest.mark.parametrize(
    "release", ["midnight", "explicit", "zero", "foreign", "restart"]
)
async def test_direct_helper_temporary_export_hands_back_only_owned_value(
    make_grid_charge, release
):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()
    assert rig.grid.setpoint.baseline_w == 20
    assert rig.grid.setpoint.manual_owns(HELPER)
    assert rig.calls == []
    rig.direct(-400)
    await rig.hass.async_block_till_done()
    assert rig.grid.setpoint.manual_owns(HELPER)

    if release == "explicit":
        rig.grid.setpoint.end_manual()
    elif release == "zero":
        rig.direct(0)
    elif release == "foreign":
        rig.direct(-200, context=Context())
        # A matching numerical value does not undo a foreign edit.
        rig.direct(-400, context=Context())
    elif release == "restart":
        assert await rig.grid.close()
        rig.direct(-300, context=Context())
        rig.c.grid_charge = gc.GridCharge(rig.c)
        await rig.grid.start()
        assert rig.grid.setpoint.manual_owns(HELPER)
    if release != "explicit":
        if release == "midnight":
            rig.time(4 * 3600)  # UTC has rolled over; the fixture's local day has not.
            await rig.grid.tick()
            assert rig.grid.setpoint.manual_owns(HELPER)
        rig.time(12 * 3600)
    await rig.hass.async_block_till_done()
    await rig.grid.tick()
    assert not rig.grid.setpoint.manual_owns(HELPER)
    assert rig.grid.setpoint.baseline_w == (0 if release == "zero" else 20)
    assert [call for call in rig.calls if call[0] == HELPER] == (
        [(HELPER, 20)] if release in ("midnight", "explicit") else []
    )


@pytest.mark.parametrize(
    ("enabled", "takeover", "unit", "value", "parent", "expected", "manual"),
    [
        (True, False, "kW", 0.029, False, 29, False),
        (True, True, "kW", 0.8, False, 0, True),
        (True, True, "kW", 0.0205, False, 0, True),
        (True, True, "W", 20, True, 0, False),
        (True, True, "W", 2000, False, 0, True),
        (False, False, "W", 20, False, 0, False),
    ],
)
async def test_direct_helper_rejects_bad_provenance_and_targets(
    make_grid_charge, enabled, takeover, unit, value, parent, expected, manual
):
    rig = await make_grid_charge(
        enabled=enabled, takeover=takeover, data={gs.ACTOR: HELPER}
    )
    attrs = {"unit_of_measurement": unit, "min": -1.5, "max": 1.5, "step": 0.001}
    if unit == "W":
        attrs.update(min=-1500, max=1500, step=1)
    rig.hass.states.async_set(HELPER, "0", attrs)
    await rig.grid.start()
    rig.direct(
        value,
        context=Context(user_id=rig.admin, parent_id=Context().id if parent else None),
    )
    await rig.hass.async_block_till_done()

    assert rig.grid.setpoint.baseline_w == expected
    assert rig.grid.setpoint.manual_owns(HELPER) is manual
    assert rig.calls == []


@pytest.mark.parametrize("portable_active", [False, True])
async def test_direct_helper_cancels_started_orders_preserves_future_window(
    make_grid_charge, hass_storage, portable_active
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER, gs.LIMIT: 1000})
    await rig.grid.start()
    await rig.action(gc.START, target_soc=65)
    if portable_active:
        await rig.action(gc.START, storage_id=PORTABLE, target_soc=65)
        assert rig.c.grid_storage.owned == {PORTABLE}
    else:
        start = NOW + timedelta(hours=1)
        await rig.action(
            gc.START,
            storage_id=PORTABLE,
            target_soc=65,
            start=start.isoformat(),
            end=(start + timedelta(hours=1)).isoformat(),
        )

    calls = [call for call in rig.calls if call[0] == HELPER]
    assert calls and calls[0] == (HELPER, 600)
    rig.direct(0)
    await rig.hass.async_block_till_done()

    assert rig.grid.view[gs.MAIN]["status"] == "cancelled"
    assert rig.grid.view[gs.MAIN]["reason"] == "manual"
    assert [call for call in rig.calls if call[0] == HELPER] == calls
    assert not rig.c.grid_storage.owned
    assert not rig.grid.block_export
    assert list(rig.grid.orders) == ([] if portable_active else [PORTABLE])
    journal = hass_storage[rig.grid.store.key]["data"]
    assert [order["storage_id"] for order in journal["orders"]] == list(rig.grid.orders)
    if portable_active:
        assert (GATE, False) in rig.calls
        assert rig.grid.view[PORTABLE]["status"] == "cancelled"


async def test_direct_helper_during_delayed_import_repairs_only_own_echo(
    make_grid_charge, hass_storage
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    await rig.hass.async_block_till_done()
    waiting = asyncio.Event()
    release = asyncio.Event()

    async def write(call):
        value = call.data["value"]
        rig.calls.append((HELPER, value))
        if value == 600:
            waiting.set()
            await release.wait()
        state = rig.hass.states.get(HELPER)
        rig.hass.states.async_set(
            HELPER, str(value), dict(state.attributes), context=call.context
        )
        rig.watts(READBACK, value)

    rig.hass.services.async_register("input_number", "set_value", write)
    buying = asyncio.create_task(rig.action(gc.START, target_soc=65))
    await waiting.wait()
    try:
        rig.direct(0)
        assert not rig.grid.authorized(gs.MAIN)
        # Flush through the independent journal lock while the service is stuck.
        await rig.grid.save()
        assert hass_storage[rig.grid.store.key]["data"]["orders"] == []
    finally:
        release.set()
        await buying
    await rig.hass.async_block_till_done()

    assert [call for call in rig.calls if call[0] == HELPER] == [
        (HELPER, 600),
        (HELPER, 0),
    ]
    assert rig.grid.setpoint.baseline_w == 0
    assert not rig.grid.block_export
    assert rig.grid.view[gs.MAIN]["status"] == "cancelled"


async def test_direct_helper_edit_before_start_preserves_existing_journal(
    make_grid_charge, hass_storage
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    future = NOW + timedelta(hours=1)
    stored = {
        "orders": [
            {
                "storage_id": key,
                "target_soc": 65,
                "optimize": False,
                "start": start.isoformat(),
                "end": (future + timedelta(hours=1)).isoformat(),
            }
            for key, start in ((gs.MAIN, NOW), (PORTABLE, future))
        ],
        "binding": rig.grid.binding(),
        "setpoint": {
            "baseline_binding": {gs.ACTOR: HELPER, gs.BASELINE: 0},
            "learned": {"watts": 20, "scale": 1, "context": Context().id},
        },
    }
    await rig.grid.store.async_save(stored)
    previous = rig.hass.states.get(HELPER)
    rig.direct(-300)
    state = rig.hass.states.get(HELPER)
    assert rig.grid.setpoint.observe(HELPER, state, previous)
    assert rig.grid.setpoint.observe(HELPER, state, previous)
    await rig.hass.async_block_till_done()
    assert hass_storage[rig.grid.store.key]["data"] == stored

    await rig.grid.start()
    assert rig.grid.setpoint.baseline_w == 20
    assert rig.grid.setpoint.manual_owns(HELPER)
    assert list(rig.grid.orders) == [PORTABLE]
    assert rig.grid.view[gs.MAIN]["status"] == "cancelled"
    assert hass_storage[rig.grid.store.key]["data"]["orders"] == [stored["orders"][1]]


async def test_direct_helper_ignores_startup_and_non_numeric_reports(make_grid_charge):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    await rig.grid.start()
    attributes = dict(rig.hass.states.get(HELPER).attributes)
    rig.hass.states.async_remove(HELPER)
    rig.hass.states.async_set(
        HELPER, "200", attributes, context=Context(user_id=rig.admin)
    )
    rig.hass.states.async_set(
        HELPER, "bad", attributes, context=Context(user_id=rig.admin)
    )
    rig.direct(30)
    rig.hass.states.async_set(
        HELPER,
        "20",
        attributes | {"restored": True},
        context=Context(user_id=rig.admin),
    )
    rig.hass.states.async_set(
        HELPER,
        "40",
        attributes | {"unit_of_measurement": "kW"},
        context=Context(user_id=rig.admin),
    )
    await rig.hass.async_block_till_done()

    assert rig.grid.setpoint.baseline_w == 0
    assert not rig.grid.setpoint.manual_owns(HELPER)
    assert rig.calls == []


@pytest.mark.parametrize("damage", ["value", "date", "binding"])
async def test_direct_helper_discards_invalid_manual_journal(make_grid_charge, damage):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()
    assert await rig.grid.close()
    raw = await rig.grid.store.async_load()
    snapshot = raw["setpoint"]
    if damage == "value":
        snapshot["manual"]["scale"] = 42
    elif damage == "date":
        snapshot["until"] = "missing"
    else:
        snapshot["baseline_binding"][gs.ACTOR] = "input_number.different"
    await rig.grid.store.async_save(raw)
    rig.c.grid_charge = gc.GridCharge(rig.c)

    await rig.grid.start()
    assert not rig.grid.setpoint.manual_owns(HELPER)
    assert rig.grid.setpoint.baseline_w == (0 if damage == "binding" else 20)
    assert rig.calls == []


async def test_direct_helper_holds_automation_until_return_echo(make_grid_charge):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()
    requests = []

    async def defer(call):
        requests.append(call)

    rig.hass.services.async_register("input_number", "set_value", defer)
    rig.grid.setpoint.end_manual()
    await rig.hass.async_block_till_done()
    await rig.grid.tick()
    assert rig.grid.setpoint.manual_owns(HELPER)
    (request,) = requests

    rig.direct(20, context=request.context)
    await rig.hass.async_block_till_done()
    assert not rig.grid.setpoint.manual_owns(HELPER)
    assert rig.grid.setpoint.baseline_w == 20


async def test_direct_helper_rechecks_ownership_after_booking_return(
    make_grid_charge, monkeypatch
):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()
    save = rig.grid.store.async_save

    async def replace(payload):
        await save(payload)
        if payload.get("setpoint", {}).get("return_command"):
            rig.direct(0, context=Context())

    monkeypatch.setattr(rig.grid.store, "async_save", replace)
    rig.grid.setpoint.end_manual()
    await rig.hass.async_block_till_done()

    assert not rig.grid.setpoint.manual_owns(HELPER)
    assert rig.grid.setpoint.baseline_w == 20
    assert rig.hass.states.get(HELPER).state == "0"
    assert rig.calls == []


@pytest.mark.parametrize(
    ("manual", "target", "fail_once"),
    [(-300, 0, False), (25, 25, False), (25, 25, True)],
)
async def test_direct_helper_late_import_after_manual_ess_feedback(
    make_grid_charge, manual, target, fail_once
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    await rig.hass.async_block_till_done()
    pending = []
    repair = []

    async def write(call):
        value = call.data["value"]
        rig.calls.append((HELPER, value))
        if value == 600:
            pending.append(call)
        else:
            repair.append(call.context.id)
            if fail_once:
                if len(repair) == 1:
                    raise RuntimeError("helper has not yet accepted the correction")
            else:
                rig.direct(value, context=call.context)

    rig.hass.services.async_register("input_number", "set_value", write)
    await rig.action(gc.START, target_soc=65)
    (request,) = pending
    rig.direct(manual)
    await rig.hass.async_block_till_done()

    assert gs.MAIN not in rig.grid.orders
    assert rig.grid.control.owns_import and rig.grid.block_export
    assert [call for call in rig.calls if call[0] == HELPER] == [(HELPER, 600)]

    rig.direct(600, context=request.context)
    await rig.hass.async_block_till_done()
    if fail_once:
        assert rig.grid.control.owns_import and rig.grid.block_export
        rig.time(ACTOR_CONFIRM_TIMEOUT_S + 1)
        await rig.grid.tick()
        await rig.grid.tick()
        assert rig.grid.control.owns_import
        assert len(repair) == 2 and repair[0] == repair[1]
        rig.direct(target, context=Context(id=repair[-1]))
        await rig.hass.async_block_till_done()
    assert [call for call in rig.calls if call[0] == HELPER] == [
        (HELPER, 600),
        *([(HELPER, target)] * (2 if fail_once else 1)),
    ]
    assert not rig.grid.control.owns_import and not rig.grid.block_export
    assert rig.grid.setpoint.baseline_w == (20 if manual < 0 else manual)


@pytest.mark.parametrize("timing", ["after_service", "inside_service", "before_manual"])
async def test_direct_helper_new_zero_survives_late_return_echo(
    make_grid_charge, hass_storage, timing
):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()
    pending = []

    async def write(call):
        value = call.data["value"]
        rig.calls.append((HELPER, value))
        if value == 20:
            if timing == "after_service":
                pending.append(call)
            elif timing == "inside_service":
                rig.direct(0)
                rig.direct(20, context=call.context)
            else:
                rig.direct(20, context=call.context)
                rig.direct(0)
        else:
            rig.direct(value, context=call.context)

    rig.hass.services.async_register("input_number", "set_value", write)
    rig.grid.setpoint.end_manual()
    await rig.hass.async_block_till_done()
    if timing == "after_service":
        (request,) = pending
        rig.direct(0)
        await rig.hass.async_block_till_done()

        journal = hass_storage[rig.grid.store.key]["data"]["setpoint"]
        assert journal["learned"]["watts"] == 0
        assert journal["return_command"]["watts"] == 20
        assert journal["return_revoked"] is True

        rig.direct(20, context=request.context)
        await rig.hass.async_block_till_done()

    assert rig.calls == (
        [(HELPER, 20)] if timing == "before_manual" else [(HELPER, 20), (HELPER, 0)]
    )
    assert float(rig.hass.states.get(HELPER).state) == 0
    assert rig.grid.setpoint.baseline_w == 0
    assert not rig.grid.setpoint.manual_owns(HELPER)


@pytest.mark.parametrize(
    ("restart_process", "unit"), [(False, "W"), (True, "W"), (False, "kW")]
)
async def test_direct_helper_external_zero_clears_old_control_after_restart(
    make_grid_charge, monkeypatch, restart_process, unit
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    command = 600
    if unit == "kW":
        rig.hass.states.async_set(
            HELPER,
            "0",
            {"unit_of_measurement": unit, "min": -1.5, "max": 1.5, "step": 0.001},
        )
        command = 0.6
    await rig.grid.start()
    if unit == "W":
        rig.direct(20)
    await rig.hass.async_block_till_done()

    pending = []

    async def defer(call):
        rig.calls.append((HELPER, call.data["value"]))
        if call.data["value"] == command:
            pending.append(call)
        else:
            rig.direct(call.data["value"], context=call.context)

    rig.hass.services.async_register("input_number", "set_value", defer)
    await rig.action(gc.START, target_soc=65)
    if unit == "kW":
        rig.direct(0.02)
    rig.direct(0)
    await rig.hass.async_block_till_done()
    assert rig.grid.control.owns_import

    rig.grid._unsubscribe()
    state = rig.hass.states.get(HELPER)
    rig.hass.states.async_set(
        HELPER, "0.0", dict(state.attributes), context=Context(), force_update=True
    )
    if restart_process:
        monkeypatch.setattr(grid_setpoint, "HA_PROCESS_ID", "new-process")
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()
    assert rig.grid.control.owns_import

    rig.time(1)
    await rig.grid.tick()
    if not restart_process:
        assert rig.grid.control.owns_import
        (request,) = pending
        rig.direct(command, context=request.context)
        await rig.hass.async_block_till_done()
    assert not rig.grid.control.owns_import
    assert rig.grid.setpoint.baseline_w == 0
    assert [call for call in rig.calls if call[0] == HELPER] == (
        [(HELPER, command)] if restart_process else [(HELPER, command), (HELPER, 0)]
    )
    assert await rig.grid.close()


async def test_direct_helper_retries_failed_return_with_same_command(make_grid_charge):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()
    contexts = []

    async def write(call):
        assert call.data["value"] == 20
        contexts.append(call.context.id)
        if len(contexts) == 1:
            raise RuntimeError("helper temporarily unavailable")

    rig.hass.services.async_register("input_number", "set_value", write)
    rig.grid.setpoint.end_manual()
    await rig.hass.async_block_till_done()
    await rig.grid.tick()
    assert rig.grid.setpoint.manual_owns(HELPER)
    assert len(contexts) == 1
    assert await rig.grid.close()
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()
    assert len(contexts) == 1

    rig.time(ACTOR_CONFIRM_TIMEOUT_S + 1)
    await rig.grid.tick()
    await rig.grid.tick()
    assert rig.grid.setpoint.manual_owns(HELPER)
    assert len(contexts) == 2 and contexts[0] == contexts[1]
    rig.direct(20, context=Context(id=contexts[-1]))
    await rig.hass.async_block_till_done()
    assert not rig.grid.setpoint.manual_owns(HELPER)
    assert rig.hass.states.get(HELPER).state == "20"


async def test_direct_helper_pending_return_does_not_resume_after_ha_restart(
    make_grid_charge, monkeypatch
):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()

    async def defer(call):
        rig.calls.append((HELPER, call.data["value"]))

    rig.hass.services.async_register("input_number", "set_value", defer)
    rig.grid.setpoint.end_manual()
    await rig.hass.async_block_till_done()
    rig.direct(0)
    await rig.hass.async_block_till_done()
    assert rig.grid.setpoint.manual_owns(HELPER)

    assert await rig.grid.close()
    monkeypatch.setattr(grid_setpoint, "HA_PROCESS_ID", "new-process")
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()

    assert rig.grid.setpoint.baseline_w == 0
    assert rig.calls == [(HELPER, 20)]
    assert not rig.grid.setpoint.manual_owns(HELPER)


async def test_direct_helper_revokes_unsent_import_booking_without_stale_owner(
    make_grid_charge, monkeypatch
):
    rig = await make_grid_charge(data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    await rig.hass.async_block_till_done()
    save = rig.grid.store.async_save
    edited = False

    async def edit_on_booking(payload):
        nonlocal edited
        await save(payload)
        if not edited and payload["control"]["request_w"] > 0:
            edited = True
            rig.direct(30)

    monkeypatch.setattr(rig.grid.store, "async_save", edit_on_booking)
    await rig.action(gc.START, target_soc=65)
    await rig.hass.async_block_till_done()
    assert [call for call in rig.calls if call[0] == HELPER] == []
    assert rig.grid.view[gs.MAIN]["status"] == "cancelled"

    rig.direct(40)
    await rig.hass.async_block_till_done()
    await rig.action(gc.START, target_soc=65)
    await rig.action(gc.CANCEL)
    assert [call for call in rig.calls if call[0] == HELPER] == [
        (HELPER, 600),
        (HELPER, 40),
    ]


async def test_direct_helper_expiry_respects_withdrawn_permission(make_grid_charge):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()

    rig.grid.invalidated = True
    rig.grid.setpoint.end_manual()
    await rig.hass.async_block_till_done()

    assert rig.calls == []
    assert rig.hass.states.get(HELPER).state == "-300"
    assert not rig.grid.setpoint.manual_owns(HELPER)


@pytest.mark.parametrize("timing", ["unseen", "foreign_zero", "confirmed", "multiple"])
async def test_direct_helper_edit_before_start_revokes_journalled_return(
    make_grid_charge, timing
):
    rig = await make_grid_charge(enabled=False, data={gs.ACTOR: HELPER})
    await rig.grid.start()
    rig.direct(20)
    rig.direct(-300)
    await rig.hass.async_block_till_done()
    pending = []

    async def write(call):
        value = call.data["value"]
        rig.calls.append((HELPER, value))
        if value == 20:
            pending.append(call)
        else:
            rig.direct(value, context=call.context)

    rig.hass.services.async_register("input_number", "set_value", write)
    rig.grid.setpoint.end_manual()
    await rig.hass.async_block_till_done()
    (request,) = pending
    assert await rig.grid.close()

    rig.c.grid_charge = gc.GridCharge(rig.c)
    if timing in ("confirmed", "multiple"):
        previous = rig.hass.states.get(HELPER)
        rig.direct(20, context=request.context)
        assert not rig.grid.setpoint.observe(
            HELPER, rig.hass.states.get(HELPER), previous
        )
    if timing == "multiple":
        previous = rig.hass.states.get(HELPER)
        rig.direct(-200)
        assert rig.grid.setpoint.observe(HELPER, rig.hass.states.get(HELPER), previous)

    previous = rig.hass.states.get(HELPER)
    rig.direct(30 if timing == "foreign_zero" else 0)
    assert rig.grid.setpoint.observe(HELPER, rig.hass.states.get(HELPER), previous)
    if timing == "foreign_zero":
        previous = rig.hass.states.get(HELPER)
        rig.direct(0, context=Context())
        assert not rig.grid.setpoint.observe(
            HELPER, rig.hass.states.get(HELPER), previous
        )
    await rig.grid.start()
    assert rig.grid.setpoint.baseline_w == (30 if timing == "foreign_zero" else 0)
    pending = timing in ("unseen", "foreign_zero")
    assert rig.grid.setpoint.manual_owns(HELPER) is pending

    if pending:
        rig.direct(20, context=request.context)
        await rig.hass.async_block_till_done()
    assert rig.calls == ([(HELPER, 20), (HELPER, 0)] if pending else [(HELPER, 20)])
    assert not rig.grid.setpoint.manual_owns(HELPER)


async def _start_unconfirmed_manual_soc_refresh(make_grid_charge, hass, monkeypatch):
    rig = await make_grid_charge(takeover=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()

    async def accept_without_feedback(call):
        assert call.data["entity_id"] == PLUG
        rig.calls.append((PLUG, True))

    hass.services.async_register("homeassistant", "turn_on", accept_without_feedback)
    monkeypatch.setattr(
        coordinator_module,
        "confirm_state",
        AsyncMock(side_effect=lambda *_args: _args[2] is False),
    )
    row = await rig.action(
        gc.REFRESH_SOC, storage_id=PORTABLE, entry_id=rig.c.entry.entry_id
    )
    request = rig.c._load_actor_requests[PLUG]
    assert request.sent and rig.calls == [(LIMIT, 0), (PLUG, True)]
    assert row["soc_refresh_pending"] and rig.grid.block_discharge
    assert PLUG not in rig.c._persistent_payload()["load_actor_requests"]
    assert PORTABLE in rig.c.grid_storage.paths
    return rig, request


@pytest.mark.parametrize("restart", [False, True])
async def test_manual_soc_refresh_retires_correlated_start_after_same_off_report(
    make_grid_charge, hass, hass_storage, monkeypatch, restart
):
    rig, request = await _start_unconfirmed_manual_soc_refresh(
        make_grid_charge, hass, monkeypatch
    )
    if restart:
        # Simulate the duplicate runtime booking written before this update.
        runtime = rig.c._persistent_payload()
        runtime["legacy_migration_evidence"] = {"unrelated": ["retained"]}
        runtime["load_actor_requests"][PLUG] = {
            "desired": True,
            "requested_at": request.requested_at.isoformat(),
            "state": request.state,
            "owner": request.owner,
            "sent": True,
            "context_id": request.context_id,
        }
        await rig.c._store.async_save(runtime)
        rig.grid._unsubscribe()
        rig.c.grid_storage = grid_storage.StorageControl()
        rig.c._load_actor_requests.clear()
        pending_actions(rig.c, runtime)
        rig.c.grid_charge = gc.GridCharge(rig.c)
        await rig.grid.prepare_soc_refresh_startup(runtime)
        assert PLUG not in rig.c._load_actor_requests
        assert hass_storage[rig.c._store.key]["data"]["legacy_migration_evidence"] == {
            "unrelated": ["retained"]
        }
        reconcile_feedback(rig.c)
        assert not rig.c.live_ac.revoked_load_starts
        await rig.grid.start()
    rig.time(61)
    await rig.grid.tick()
    assert rig.c._load_actor_requests.get(PLUG) is (None if restart else request)
    assert rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert rig.grid.block_discharge

    if not restart:
        rig.c.async_set_updated_data(
            {
                "load_plans": {
                    PORTABLE: {
                        "execution": {
                            "actor_requests": {
                                PLUG: {
                                    "requested_at": request.requested_at.isoformat(),
                                    "desired": True,
                                    "state": request.state,
                                },
                            }
                        }
                    }
                }
            }
        )
    state = hass.states.get(PLUG)
    old_changed, old_reported = state.last_changed, state.last_reported
    hass.states.async_set(PLUG, "off", {})
    assert hass.states.get(PLUG) is state
    assert state.last_changed == old_changed
    assert state.last_reported > old_reported
    await rig.grid.tick()

    assert PLUG not in rig.c._load_actor_requests
    if not restart:
        assert not rig.c.data["load_plans"][PORTABLE]["execution"]["actor_requests"]
    assert not rig.grid.block_discharge
    assert rig.grid.view[PORTABLE]["soc_refresh_available"]
    assert not rig.grid.view[PORTABLE]["soc_refresh_pending"]
    assert rig.calls == [(LIMIT, 0), (PLUG, True)]
    assert hass_storage[rig.grid.store.key]["data"]["storage"] == {}
    if restart:
        assert PLUG not in hass_storage[rig.c._store.key]["data"]["load_actor_requests"]


@pytest.mark.parametrize("different", ["context", "owner", "newer", "newer_on"])
async def test_manual_soc_refresh_off_leaves_other_start_requests_intact(
    make_grid_charge, hass, monkeypatch, different
):
    rig, request = await _start_unconfirmed_manual_soc_refresh(
        make_grid_charge, hass, monkeypatch
    )
    rig.time(61)
    competing = ActorRequest(
        True,
        NOW + timedelta(seconds=1)
        if different.startswith("newer")
        else request.requested_at,
        owner="load:other" if different == "owner" else request.owner,
        context_id=Context().id if different == "context" else request.context_id,
        sent=True,
    )
    rig.c._load_actor_requests[PLUG] = competing
    if different == "newer_on":
        hass.states.async_set(PLUG, "on", context=Context(id=request.context_id))
    else:
        hass.states.async_set(PLUG, "off")
    await rig.grid.tick()
    assert rig.c._load_actor_requests[PLUG] is competing
    assert rig.calls == [(LIMIT, 0), (PLUG, True)]
    if different == "newer_on":
        assert PORTABLE in rig.c.grid_storage.paths
        rig.c._load_actor_requests.pop(PLUG)
        await rig.grid.tick()
        assert rig.calls[-1] == (PLUG, False)
    assert PORTABLE not in rig.c.grid_storage.paths


@pytest.mark.parametrize("origin", ["own", "foreign", "neutral", "own_then_neutral"])
async def test_manual_soc_refresh_restart_handles_late_on_in_grid_journal_only(
    make_grid_charge, hass, monkeypatch, origin
):
    rig, request = await _start_unconfirmed_manual_soc_refresh(
        make_grid_charge, hass, monkeypatch
    )
    rig.grid._unsubscribe()
    rig.c.grid_storage = grid_storage.StorageControl()
    runtime = rig.c._persistent_payload()
    runtime["load_actor_requests"][PLUG] = {
        "desired": True,
        "requested_at": request.requested_at.isoformat(),
        "state": request.state,
        "owner": request.owner,
        "sent": True,
        "context_id": request.context_id,
    }
    await rig.c._store.async_save(runtime)
    pending_actions(rig.c, runtime)
    rig.c.grid_charge = gc.GridCharge(rig.c)
    if origin == "own_then_neutral":
        # Old journals could already have observed ON and dropped pending.
        journal = await rig.grid.store.async_load()
        old_path = {
            k: v
            for k, v in journal["storage"][PORTABLE].items()
            if k not in ("pending", "probe_requested_at")
        }
        await rig.grid.store.async_save({**journal, "storage": {PORTABLE: old_path}})
    await rig.grid.prepare_soc_refresh_startup(runtime)
    assert PLUG not in rig.c._load_actor_requests
    if origin != "own_then_neutral":
        await rig.grid.start()

    rig.time(61)
    context = (
        Context(id=request.context_id)
        if origin.startswith("own")
        else Context(user_id=rig.admin)
        if origin == "foreign"
        else Context()
    )
    old_state = hass.states.get(PLUG)
    hass.states.async_set(PLUG, "on", context=context)
    state = hass.states.get(PLUG)
    reconcile_feedback(
        rig.c,
        Event(
            EVENT_STATE_CHANGED,
            {"entity_id": PLUG, "old_state": old_state, "new_state": state},
        ),
    )
    if origin == "own_then_neutral":
        assert (
            rig.c.grid_storage.paths[PORTABLE].probe_confirmed_at == state.last_changed
        )
        assert (PLUG, False) not in rig.calls
        rig.time(62)
        hass.states.async_set(PLUG, "on", {"other": True})
        assert hass.states.get(PLUG).last_changed == state.last_changed
        await rig.grid.start()
    await rig.grid.tick()
    assert PORTABLE not in rig.c.live_ac.revoked_load_starts
    assert PORTABLE not in rig.c.grid_storage.paths
    assert hass.states.is_state(GATE, "off")
    extra = [(PLUG, False)] if origin.startswith("own") else []
    assert rig.calls == [(LIMIT, 0), (PLUG, True), *extra]


async def test_manual_soc_refresh_discards_start_rejected_before_dispatch(
    make_grid_charge, hass, monkeypatch
):
    rig = await make_grid_charge(takeover=False)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    await rig.grid.start()
    original = grid_storage.prepare_start

    async def after_booking(c, owner, actor, permitted):
        return await original(c, owner, actor, lambda: False)

    with monkeypatch.context() as transient:
        transient.setattr(grid_storage, "prepare_start", after_booking)
        with pytest.raises(ServiceValidationError):
            await rig.action(
                gc.REFRESH_SOC, storage_id=PORTABLE, entry_id=rig.c.entry.entry_id
            )

    assert PLUG not in rig.c._load_actor_requests
    assert PORTABLE not in rig.c.grid_storage.paths
    assert rig.calls == [(LIMIT, 0)]
    assert rig.grid.view[PORTABLE]["soc_refresh_available"]
    row = await rig.action(
        gc.REFRESH_SOC, storage_id=PORTABLE, entry_id=rig.c.entry.entry_id
    )
    assert row["soc_refresh_pending"]
    assert rig.calls == [(LIMIT, 0), (PLUG, True)]


@pytest.mark.parametrize("phase", ["early", "prepared", "late_on"])
async def test_manual_soc_refresh_shutdown_during_setup_preserves_journal(
    make_grid_charge, hass, hass_storage, phase
):
    rig = await make_grid_charge(takeover=False)
    hass.states.async_set(PLUG, "off")
    await rig.action(
        gc.START,
        storage_id=PORTABLE,
        target_soc=65,
        start=(NOW + timedelta(hours=1)).isoformat(),
        end=(NOW + timedelta(hours=2)).isoformat(),
    )
    journal = await rig.grid.store.async_load()
    context = Context()
    journal = {
        **journal,
        "storage": {
            PORTABLE: {
                "members": [PORTABLE],
                "actors": [PLUG, GATE],
                "input_was_on": False,
                "pending": {PLUG: NOW.isoformat()},
                "probe": True,
                "probe_context": context.id,
                "soc_refresh": True,
            }
        },
    }
    await rig.grid.store.async_save(journal)
    rig.c.grid_charge = gc.GridCharge(rig.c)
    if phase == "early":
        rig.c._control_ready = False
        before_close = hass_storage[rig.grid.store.key]["data"]
    else:
        await rig.grid.prepare_soc_refresh_startup(None)
        if phase == "late_on":
            hass.states.async_set(PLUG, "on", context=context)

    hass.set_state(CoreState.stopping)
    try:
        assert await rig.grid.close()
        hass.set_state(CoreState.final_write)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
        await hass.async_block_till_done()
        persisted = hass_storage[rig.grid.store.key]["data"]
        assert persisted["orders"] == journal["orders"]
        if phase == "late_on":
            assert persisted["storage"] == {}
            assert (PLUG, False) in rig.calls
            assert (GATE, False) not in rig.calls
        else:
            assert persisted["storage"][PORTABLE]["pending"] == {PLUG: NOW.isoformat()}
            assert (PLUG, False) not in rig.calls
        assert (PLUG, True) not in rig.calls
        if phase == "early":
            assert persisted == before_close
            assert rig.calls == []
    finally:
        hass.set_state(CoreState.running)
