"""A pre-slot wake samples SOC through the normal grid protection path."""

from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import ATTR_ASSUMED_STATE, ATTR_RESTORED
from homeassistant.core import Context, Event
from test_grid_charge import (
    GATE,
    GRID,
    GRID_AVAILABLE,
    HELPER,
    LIMIT,
    NOW,
    PLUG,
    PORTABLE,
    PORTABLE_SOC,
    PORTABLE_WATTS,
)
from test_grid_charge import (
    make_grid_charge as make_grid_charge,
)
from test_grid_storage import (
    B1_GATE,
    B1_OUTPUT,
    B2_GATE,
    ROOT,
)
from test_grid_storage import (
    make_grid_rig as make_grid_rig,
)

from custom_components.battery_manager import grid_charge as gc
from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager import grid_storage
from custom_components.battery_manager.const import (
    CONF_CASCADE_MEMBER_IDS,
    CONF_CASCADE_TERMINAL_LOAD_ID,
    CONF_LOAD_INPUT_OFF_POLICY,
    CONF_LOAD_MIN_OFF_MIN,
    CONF_LOAD_MIN_RUNTIME_MIN,
    CONF_LOAD_OUTPUT_SWITCH,
    CONF_LOAD_POWER_W,
    INPUT_OFF_POLICY_ALWAYS,
    INPUT_OFF_POLICY_KEEP,
    SUBENTRY_TYPE_CASCADE,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.load_actuation import reconcile_feedback

TARIFF = "sensor.probe_tariff"
OUTPUT = "switch.portable_output"
CHEAP = NOW + timedelta(minutes=30)
END = CHEAP + timedelta(hours=3)


async def prepare(make, hass, **data):
    rig = await make(data={gs.TARIFF: TARIFF, **data.pop("config", {})}, **data)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(PORTABLE_SOC, "unavailable")
    hass.states.async_set(
        TARIFF,
        "0.28",
        {
            "data": [
                {"start_time": start, "end_time": end, "price_eur_per_mwh": price}
                for start, end, price in (
                    (NOW.isoformat(), CHEAP.isoformat(), 290),
                    *(
                        (
                            (CHEAP + timedelta(hours=hour)).isoformat(),
                            (CHEAP + timedelta(hours=hour + 1)).isoformat(),
                            50,
                        )
                        for hour in range(3)
                    ),
                )
            ]
        },
    )
    return rig


async def order(rig, service=gc.START, **kwargs):
    return await rig.action(
        service,
        storage_id=PORTABLE,
        **({"target_soc": 60, "end": END.isoformat(), "optimize": True} | kwargs),
    )


def edges(rig):
    return [(actor, value) for actor, value in rig.calls if actor in (PLUG, GATE)]


async def test_probe_journals_before_on_and_replans_on_the_new_soc(
    make_grid_charge, hass, hass_storage, monkeypatch
):
    rig = await prepare(make_grid_charge, hass)
    payloads = []
    save = rig.grid.store.async_save

    async def record(payload):
        await save(payload)
        if payload.get("probe_attempted"):
            payloads.append((payload, edges(rig)))

    monkeypatch.setattr(rig.grid.store, "async_save", record)
    preview = await order(rig, preview=True)
    assert preview["planned_start"] == CHEAP.isoformat()
    assert rig.calls == [] and rig.grid.store.key not in hass_storage

    row = await order(rig)
    assert row["status"] == "waiting_device"
    assert row["planned_start"] == CHEAP.isoformat()
    assert rig.calls[:2] == [(LIMIT, 0), (PLUG, True)]
    assert payloads[0][0]["probe_attempted"] == [PORTABLE]
    assert payloads[0][1] == []
    assert any(
        payload["storage"][PORTABLE]["pending"] and not calls
        for payload, calls in payloads
        if PORTABLE in payload["storage"]
    )

    rig.time(1)
    hass.states.async_set(PORTABLE_SOC, "55")
    await rig.grid.tick()
    row = rig.grid.view[PORTABLE]
    assert row["soc"] == 55 and row["status"] == "waiting_price"
    assert preview["need_wh"] is None and 0 < row["need_wh"] < 100
    assert edges(rig) == [(PLUG, True), (PLUG, False)]
    assert not rig.grid.block_discharge


async def test_probe_feedback_during_input_command_cannot_open_gate(
    make_grid_charge, hass
):
    rig = await prepare(make_grid_charge, hass)

    async def report(call):
        assert call.data["entity_id"] == PLUG
        rig.calls.append((PLUG, True))
        rig.time(1)
        hass.states.async_set(PLUG, "on", context=call.context)
        hass.states.async_set(PORTABLE_SOC, "62")

    hass.services.async_register("homeassistant", "turn_on", report)
    row = await order(rig)
    assert row["status"] == "completed" and row["soc"] == 62
    assert edges(rig) == [(PLUG, True), (PLUG, False)]


async def test_timeout_and_update_keep_the_regular_wake_opportunity(
    make_grid_charge, hass, hass_storage
):
    rig = await prepare(make_grid_charge, hass)
    await order(rig)
    rig.time(59)
    await rig.grid.tick()
    assert edges(rig) == [(PLUG, True)]
    rig.time(60)
    await rig.grid.tick()
    assert edges(rig) == [(PLUG, True), (PLUG, False)]
    assert rig.grid.view[PORTABLE]["status"] == "waiting_price"
    await order(rig, gc.UPDATE, target_soc=58)
    assert edges(rig) == [(PLUG, True), (PLUG, False)]
    assert hass_storage[rig.grid.store.key]["data"]["probe_attempted"] == [PORTABLE]

    rig.time(1800)
    await rig.grid.tick()
    assert edges(rig)[-1] == (PLUG, True)
    rig.time(1801)
    hass.states.async_set(PORTABLE_SOC, "55")
    await rig.grid.tick()
    assert edges(rig)[-1] == (GATE, True)


@pytest.mark.parametrize("foreign", [False, True])
async def test_probe_restart_reconciles_input_without_another_attempt(
    make_grid_charge, hass, hass_storage, foreign
):
    rig = await prepare(make_grid_charge, hass)
    await order(rig)
    saved = hass_storage[rig.grid.store.key]["data"]["storage"][PORTABLE]
    assert saved["pending"] == {}
    assert saved["probe_context"] == hass.states.get(PLUG).context.id
    assert saved["probe_confirmed_at"]
    # Loss of the delayed HA runtime save must not erase the proven grid edge.
    rig.c._load_plug_owned.clear()
    rig.c._load_plug_owned_entities.clear()
    rig.c._load_input_on_since.clear()
    rig.c._load_actor_requests.clear()
    if foreign:
        rig.time(1)
        hass.states.async_set(PLUG, "off", context=Context(user_id=rig.admin))
        hass.states.async_set(PLUG, "on", context=Context(user_id=rig.admin))
    else:
        rig.time(1)
        hass.states.async_set(PLUG, "on", {"device_restart": True})
        assert saved["probe_context"] != hass.states.get(PLUG).context.id
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()
    assert edges(rig) == ([(PLUG, True)] if foreign else [(PLUG, True), (PLUG, False)])
    assert rig.grid.view[PORTABLE]["status"] == "waiting_price"
    assert hass_storage[rig.grid.store.key]["data"]["probe_attempted"] == [PORTABLE]
    assert not rig.c.grid_storage.owned


async def test_moving_the_order_out_of_its_window_stops_an_active_probe(
    make_grid_charge, hass
):
    rig = await prepare(make_grid_charge, hass)
    await order(rig)
    row = await order(rig, gc.UPDATE, start=(NOW + timedelta(seconds=5)).isoformat())
    assert row["status"] == "scheduled"
    assert edges(rig) == [(PLUG, True), (PLUG, False)]
    rig.time(5)
    await rig.grid.tick()
    assert edges(rig) == [(PLUG, True), (PLUG, False)]


@pytest.mark.parametrize(
    ("state", "attributes"),
    [
        ("nan", {}),
        ("unavailable", {"unit_of_measurement": "V"}),
        ("unknown", {ATTR_ASSUMED_STATE: True}),
        ("unknown", {ATTR_RESTORED: True}),
    ],
)
async def test_invalid_signal_never_starts_probe(
    make_grid_charge, hass, state, attributes
):
    rig = await prepare(make_grid_charge, hass)
    hass.states.async_set(PORTABLE_SOC, state, attributes)
    await order(rig)
    assert rig.calls == []
    assert not rig.grid._probe_attempted


@pytest.mark.parametrize("cached", [40, 65])
async def test_cached_soc_never_starts_probe(make_grid_charge, hass, cached):
    rig = await prepare(make_grid_charge, hass)
    rig.c._remember_load_soc(PORTABLE, PORTABLE_SOC, cached, NOW)
    row = await order(rig)
    assert row["cached_soc"] == cached
    assert row["status"] == ("waiting_price" if cached < 60 else "waiting_device")
    assert rig.calls == []


@pytest.mark.parametrize(
    "blocking", ["grid", "reserve", "min_off", "keep", "output_on", "future"]
)
async def test_probe_requires_protection_and_device_permission(
    make_grid_charge, hass, blocking
):
    rig = await prepare(
        make_grid_charge,
        hass,
        portable_data={CONF_LOAD_MIN_OFF_MIN: 1}
        if blocking == "min_off"
        else {CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_KEEP}
        if blocking == "keep"
        else {CONF_LOAD_OUTPUT_SWITCH: OUTPUT}
        if blocking == "output_on"
        else {},
    )
    if blocking == "grid":
        hass.states.async_set(GRID_AVAILABLE, "off")
    elif blocking == "reserve":
        rig.watts(GRID, 700)
    elif blocking == "min_off":
        rig.c._last_load_switch[PORTABLE] = NOW
    elif blocking == "output_on":
        hass.states.async_set(OUTPUT, "on")
    await order(rig, **({"start": CHEAP.isoformat()} if blocking == "future" else {}))
    assert rig.calls == []
    assert not rig.grid._probe_attempted


async def test_wake_can_measure_with_sleeping_output_and_protects_later_passthrough(
    make_grid_charge, hass
):
    rig = await prepare(
        make_grid_charge, hass, portable_data={CONF_LOAD_OUTPUT_SWITCH: OUTPUT}
    )
    hass.states.async_set(OUTPUT, "unavailable")
    hass.states.async_set(PORTABLE_WATTS, "unavailable", {"unit_of_measurement": "W"})
    await order(rig)
    assert edges(rig) == [(PLUG, True)]
    hass.states.async_set(OUTPUT, "on", context=Context(user_id=rig.admin))
    hass.states.async_set(PORTABLE_SOC, "59")
    await rig.grid.tick()
    assert rig.grid.view[PORTABLE]["soc"] == 59
    assert edges(rig) == [(PLUG, True)]
    assert hass.states.get(OUTPUT).state == "on"
    assert hass.states.get(GATE).state == "off"


async def test_auto_with_sleeping_output_and_long_input_dwell_skips_early_probe(
    make_grid_charge, hass
):
    rig = await prepare(
        make_grid_charge,
        hass,
        portable_data={CONF_LOAD_OUTPUT_SWITCH: OUTPUT, CONF_LOAD_MIN_RUNTIME_MIN: 30},
    )
    hass.states.async_set(OUTPUT, "unavailable")
    await order(rig)
    assert edges(rig) == []
    assert not rig.grid._probe_attempted
    rig.time(1800)
    await rig.grid.tick()
    assert edges(rig) == [(PLUG, True)]


async def test_a_probe_cannot_create_cascade_dwell_overlapping_the_regular_slot(
    make_grid_charge, hass
):
    rig = await prepare(
        make_grid_charge,
        hass,
        portable_data={CONF_LOAD_OUTPUT_SWITCH: OUTPUT, CONF_LOAD_MIN_OFF_MIN: 30},
    )
    for key, kind, data in (
        ("leaf", SUBENTRY_TYPE_LOAD, {CONF_LOAD_POWER_W: 10}),
        (
            "chain",
            SUBENTRY_TYPE_CASCADE,
            {
                CONF_CASCADE_MEMBER_IDS: [PORTABLE],
                CONF_CASCADE_TERMINAL_LOAD_ID: "leaf",
            },
        ),
    ):
        assert hass.config_entries.async_add_subentry(
            rig.c.entry,
            ConfigSubentry(
                subentry_id=key,
                subentry_type=kind,
                title=key,
                data=data,
                unique_id=None,
            ),
        )
    hass.states.async_set(OUTPUT, "off")
    rig.c.cascade_manager._state("chain")["enabled"] = True
    row = await order(rig)
    assert row["planned_start"] == CHEAP.isoformat()
    assert edges(rig) == []
    assert not rig.grid._probe_attempted
    rig.time(1800)
    await rig.grid.tick()
    assert edges(rig) == [(PLUG, True)]


async def test_manual_setpoint_revokes_active_probe(
    make_grid_charge, hass, hass_storage
):
    rig = await prepare(make_grid_charge, hass, config={gs.ACTOR: HELPER})
    await rig.grid.start()
    await order(rig)
    rig.direct(20)
    await hass.async_block_till_done()
    assert edges(rig) == [(PLUG, True), (PLUG, False)]
    assert rig.grid.view[PORTABLE]["status"] == "cancelled"
    assert not hass_storage[rig.grid.store.key]["data"]["orders"]


async def test_manual_input_off_does_not_repeat_the_probe(make_grid_charge, hass):
    rig = await prepare(make_grid_charge, hass)
    await order(rig)
    rig.time(1)
    hass.states.async_set(PLUG, "off", context=Context(user_id=rig.admin))
    await rig.grid.tick()
    assert edges(rig) == [(PLUG, True)]
    assert rig.grid.view[PORTABLE]["status"] == "waiting_price"
    assert not rig.c.grid_storage.owned


@pytest.mark.parametrize("input_only", [False, True])
async def test_manual_handover_survives_restart_without_a_state_change(
    make_grid_charge, hass, hass_storage, input_only
):
    rig = await prepare(make_grid_charge, hass)
    await order(rig)
    rig.c._control_ready = True
    await rig.c.async_release_load(PORTABLE, input_only=input_only)
    assert hass_storage[rig.grid.store.key]["data"]["storage"][PORTABLE][
        "probe_released"
    ]
    if not input_only:
        rig.c.set_load_enabled(PORTABLE, True)
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.start()
    assert edges(rig) == [(PLUG, True)]
    assert hass.states.get(PLUG).state == "on"
    assert not rig.c.grid_storage.owned


async def test_observed_off_then_neutral_on_does_not_restore_probe_ownership(
    make_grid_charge, hass
):
    rig = await prepare(make_grid_charge, hass)
    await order(rig)
    rig.time(1)
    old = hass.states.get(PLUG)
    hass.states.async_set(PLUG, "off")
    off = hass.states.get(PLUG)
    hass.states.async_set(PLUG, "on")
    reconcile_feedback(
        rig.c,
        Event(
            "state_changed",
            {"entity_id": PLUG, "old_state": old, "new_state": off},
        ),
    )
    await rig.grid.tick()
    assert edges(rig) == [(PLUG, True)]
    assert hass.states.get(PLUG).state == "on"
    assert not rig.c.grid_storage.owned


@pytest.mark.parametrize(
    "confirmed_at", [None, "2026-02-31T12:00:00+00:00", "2027-01-01T10:00:00+00:00"]
)
async def test_probe_without_valid_confirmation_cannot_claim_a_neutral_on(
    make_grid_charge, hass, hass_storage, confirmed_at
):
    rig = await prepare(
        make_grid_charge,
        hass,
        portable_data={CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_ALWAYS},
    )
    await order(rig)
    journal = hass_storage[rig.grid.store.key]["data"]
    path = journal["storage"][PORTABLE]
    if confirmed_at is None:
        del path["probe_confirmed_at"]
    else:
        path["probe_confirmed_at"] = confirmed_at
    path["pending"][PLUG] = NOW.isoformat()
    rig.c._load_plug_owned.clear()
    rig.c._load_plug_owned_entities.clear()
    rig.c._load_actor_requests.clear()
    rig.time(1)
    hass.states.async_set(PLUG, "on", {"device_restart": True})
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.store.async_save(journal)
    await rig.grid.start()
    assert edges(rig) == [(PLUG, True)]
    assert hass.states.get(PLUG).state == "on"
    assert not rig.c.grid_storage.owned


async def test_probe_booking_without_an_on_command_never_stops_a_foreign_input(
    make_grid_charge, hass, monkeypatch
):
    rig = await prepare(
        make_grid_charge,
        hass,
        portable_data={CONF_LOAD_INPUT_OFF_POLICY: INPUT_OFF_POLICY_ALWAYS},
    )
    initial_bookings = []
    save = rig.grid.store.async_save

    async def record_then_replace_input(payload):
        await save(payload)
        path = payload["storage"].get(PORTABLE)
        if path and not path.get("probe_context"):
            initial_bookings.append(payload)
            assert path["probe"] and path["pending"] == {}
            hass.states.async_set(PLUG, "on", {"foreign_supply": True})

    monkeypatch.setattr(rig.grid.store, "async_save", record_then_replace_input)
    await order(rig)
    assert len(initial_bookings) == 1
    rig.c.grid_charge = gc.GridCharge(rig.c)
    await rig.grid.store.async_save(initial_bookings[0])
    await rig.grid.start()
    assert edges(rig) == []
    assert hass.states.get(PLUG).state == "on"
    assert not rig.c.grid_storage.owned


async def test_regular_order_preempts_an_active_probe(make_grid_charge, hass):
    rig = await prepare(make_grid_charge, hass, config={gs.LIMIT: 1000})
    await order(rig)
    await rig.action(gc.START, target_soc=55)
    assert edges(rig) == [(PLUG, True), (PLUG, False)]
    assert rig.grid.control.owns_import
    assert rig.grid.view[PORTABLE]["status"] == "waiting_price"


async def test_probe_journal_failure_never_enables_input(
    make_grid_charge, hass, monkeypatch
):
    rig = await prepare(make_grid_charge, hass)
    save = rig.grid.store.async_save

    async def fail_once(payload):
        if payload.get("probe_attempted"):
            monkeypatch.setattr(rig.grid.store, "async_save", save)
            raise OSError("probe journal write failed")
        await save(payload)

    monkeypatch.setattr(rig.grid.store, "async_save", fail_once)
    with pytest.raises(OSError, match="probe journal"):
        await order(rig)
    await rig.grid.tick()
    assert edges(rig) == []
    assert rig.grid.view[PORTABLE]["status"] == "waiting_price"


async def test_downstream_probe_uses_only_the_required_supply_actors(
    make_grid_rig, hass, freezer
):
    rig = make_grid_rig(cascade=True)
    c = rig.coordinator
    c.cascade_manager._state("chain")["enabled"] = True
    hass.states.async_set("sensor.b2_soc", "unavailable")

    async def apply():
        return await grid_storage.apply(
            c, {"b2": 60}, lambda key: grid_storage.soc(c, key) is None, probe=True
        )

    assert await apply() == {"b2"}
    assert rig.calls == [(ROOT, True)]
    freezer.move_to(NOW + timedelta(seconds=1))
    hass.states.async_set("sensor.b1_soc", "46")
    assert await apply() == {"b2"}
    assert rig.calls == [(ROOT, True), (B1_OUTPUT, True)]
    freezer.move_to(NOW + timedelta(seconds=2))
    hass.states.async_set("sensor.b2_soc", "46")
    assert await apply() == set()
    assert rig.calls == [
        (ROOT, True),
        (B1_OUTPUT, True),
        (B1_OUTPUT, False),
        (ROOT, False),
    ]
    assert rig.state(B1_GATE) == rig.state(B2_GATE) == "off"


@pytest.mark.parametrize("partial", [False, True])
async def test_cascade_probe_restart_never_switches_a_foreign_gate(
    make_grid_rig, hass, monkeypatch, partial
):
    rig = make_grid_rig(cascade=True)
    c = rig.coordinator
    c.cascade_manager._state("chain")["enabled"] = True
    hass.states.async_set("sensor.b2_soc", "unavailable")
    snapshots = []

    async def record():
        snapshots.append(c.grid_storage.snapshot())

    monkeypatch.setattr(c.grid_charge, "save", record)
    assert await grid_storage.apply(c, {"b2": 60}, lambda _: True, probe=True) == {"b2"}
    assert rig.calls == [(ROOT, True)]
    initial = next(snapshot for snapshot in snapshots if "chain" in snapshot)
    assert initial["chain"]["probe"] and "probe_actor_contexts" not in initial["chain"]
    if partial:
        restored = c.grid_storage.snapshot()
        assert set(restored["chain"]["probe_actor_contexts"]) == {ROOT}
        assert set(restored["chain"]["probe_actor_confirmed_at"]) == {ROOT}
        c.cascade_manager._state("chain")["claims"].clear()
        hass.states.async_set(ROOT, "on", {"device_restart": True})
    else:
        restored = initial
        hass.states.async_set(ROOT, "off")
    hass.states.async_set(B2_GATE, "on")
    c.grid_storage = grid_storage.StorageControl()
    c.grid_storage.restore(restored)
    await grid_storage.apply(c, {}, lambda _: False)
    assert rig.calls == [(ROOT, True)]
    assert rig.state(B2_GATE) == "on"
    assert c.grid_storage.owned == ({"b2"} if partial else set())
    if partial:
        hass.states.async_set(B2_GATE, "off")
        assert await grid_storage.apply(c, {}, lambda _: False) == set()
        assert rig.calls == [(ROOT, True), (ROOT, False)]
