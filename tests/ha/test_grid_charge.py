"""Grid orders exercised through Home Assistant services, state and storage."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import Context
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.battery_manager import grid_charge as gc
from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager.const import (
    ACTOR_CONFIRM_TIMEOUT_S,
    CONF_INVERTER_BLOCK_SWITCH,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CAPACITY_WH,
    CONF_LOAD_CHARGE_ENABLE,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_ENERGY_LIMITED,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_POWER_ENTITY,
    CONF_LOAD_POWER_W,
    CONF_LOAD_SOC_ENTITY,
    CONF_RESERVE_GRID_ENTITY,
    CONF_SOC_ENTITY,
    DOMAIN,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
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
PHASES = ("sensor.l1", "sensor.l2", "sensor.l3")
INHIBIT = "switch.ac_charge_disable"
ACTOR = "number.ess_setpoint"
READBACK = "sensor.ess_setpoint"
LIMIT = "number.inverter_limit"
LIMIT_FEEDBACK = "switch.discharge_disabled"
BMS = "binary_sensor.bms_charge_allowed"
AUTOMATION = "automation.ac_charge_disable"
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
            *PHASES,
            INHIBIT,
            ACTOR,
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
            if entity == ACTOR and self.current_readback:
                self.watts(READBACK, value)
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


@pytest.fixture
async def make_grid_charge(hass, freezer, hass_admin_user, hass_storage):
    freezer.move_to(NOW)
    rigs = []

    async def make(*, enabled=True, takeover=True, data=None, portable_data=None):
        config = {
            gs.ENABLE: enabled,
            gs.TAKEOVER: takeover,
            gs.SWITCH: INHIBIT,
            gs.AUTOMATION: AUTOMATION,
            gs.PHASES: PHASES,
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
            (AUTOMATION, "off"),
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
        for entity in (GRID, BATTERY, AC, READBACK, PORTABLE_WATTS, *PHASES):
            rig.watts(entity, 0)
        hass.states.async_set(
            ACTOR,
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
            rig.hass.states.async_set(AUTOMATION, "off")
            rig.watts(READBACK, 0)
            await rig.grid.close()
        await rig.c.async_cancel_actuation_tasks()
        rig.c.cleanup()
        await rig.c.async_shutdown()
    await hass.async_block_till_done()


async def test_services_preview_update_cancel_and_sensor_publication(
    make_grid_charge, hass_storage
):
    rig = await make_grid_charge()
    sensor = GridChargeSensor(rig.c, gs.MAIN)
    assert not sensor.available and sensor.native_value == "idle"
    start = NOW + timedelta(hours=1)
    end = start + timedelta(hours=2)
    order = {"target_soc": 65, "start": start.isoformat(), "end": end.isoformat()}
    preview = await rig.action(gc.START, preview=True, **order)
    assert preview["storage_id"] == gs.MAIN
    assert preview["planned_start"] == start.isoformat()
    assert preview["planned_end"] is not None
    assert not preview["active"] and preview["prices"] == []
    assert rig.calls == []
    assert rig.grid.store.key not in hass_storage

    booked = await rig.action(gc.START, **order)
    assert booked["status"] == "scheduled"
    assert sensor.available and sensor.native_value == "scheduled"
    assert sensor.extra_state_attributes["grid_charge"]["target_soc"] == 65
    with pytest.raises(ServiceValidationError, match="conflicting"):
        await rig.action(gc.START, **order)
    preview_update = await rig.action(
        gc.UPDATE, preview=True, **(order | {"target_soc": 70})
    )
    assert preview_update["target_soc"] == 70
    assert sensor.extra_state_attributes["grid_charge"]["target_soc"] == 65
    assert (
        await rig.action(gc.UPDATE, response=False, **(order | {"target_soc": 75}))
        is None
    )
    persisted = hass_storage[rig.grid.store.key]["data"]["orders"]
    assert [item["target_soc"] for item in persisted] == [75]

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
    rig.c.raw_config[gs.ENABLE] = False
    with pytest.raises(ServiceValidationError, match="conflicting"):
        await rig.action(gc.START, target_soc=60)
    assert rig.calls == []


async def test_portable_charge_waits_for_confirmed_discharge_block_and_stops_on_grid_loss(
    make_grid_charge, hass
):
    rig = await make_grid_charge(takeover=False)
    rig.defer_feedback = True
    row = await rig.action(gc.START, storage_id=PORTABLE, target_soc=70)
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


async def test_main_charge_completes_only_at_live_soc_then_restores_interlock(
    make_grid_charge, hass
):
    rig = await make_grid_charge()
    started = await rig.action(gc.START, target_soc=65)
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
    hass.states.async_set(SOC, "65", {"unit_of_measurement": "%", "restored": True})
    await rig.grid.tick()
    assert rig.grid.view[gs.MAIN]["status"] == "blocked"
    assert rig.grid.view[gs.MAIN]["reason"] == "measurements"
    assert gs.MAIN in rig.grid.orders

    hass.states.async_set(SOC, "65", {"unit_of_measurement": "%"})
    await rig.grid.tick()
    assert rig.calls[-2:] == [(ACTOR, 0), (INHIBIT, True)]
    assert rig.grid.view[gs.MAIN]["status"] == "completed"
    assert gs.MAIN not in rig.grid.orders
    hass.states.async_set(SOC, "60", {"unit_of_measurement": "%"})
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


async def test_start_restores_only_valid_bound_order_and_tracks_soc_events(
    make_grid_charge, hass, caplog
):
    rig = await make_grid_charge()
    now = NOW.isoformat()
    valid = {
        "storage_id": gs.MAIN,
        "target_soc": 65,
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
            ],
            "last": {gs.MAIN: "scheduled"},
            "charged": {gs.MAIN: 124},
        }
    )
    hass.states.async_set(GRID_AVAILABLE, "off")
    await rig.grid.start()
    assert "Ignored expired or invalid grid charge order" in caplog.text
    assert list(rig.grid.orders) == [gs.MAIN]
    assert rig.grid.view[gs.MAIN]["reason"] == "grid"
    assert rig.grid.view[gs.MAIN]["charged_wh"] == 124
    assert rig.calls == []

    hass.states.async_set(SOC, "65", {"unit_of_measurement": "%"})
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
    await rig.grid.store.async_save(
        {
            "binding": old_binding,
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
    await rig.grid.start()
    assert rig.grid.view[gs.MAIN]["status"] == "idle"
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
        ("automation", "conflict"),
        ("bms", "protection"),
        ("manual", "manual"),
        ("pending_export", "setpoint"),
    ],
)
async def test_main_order_respects_existing_safety_and_actor_ownership(
    make_grid_charge, hass, blocker, reason
):
    rig = await make_grid_charge()
    if blocker == "automation":
        hass.states.async_set(AUTOMATION, "on")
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


async def test_disabled_runtime_keeps_no_timer_or_actions(make_grid_charge):
    rig = await make_grid_charge(enabled=False, takeover=False)
    await rig.grid.start()
    assert await rig.grid.close()
    assert not rig.grid.view
    assert rig.calls == []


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
    rig = await make_grid_charge()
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
