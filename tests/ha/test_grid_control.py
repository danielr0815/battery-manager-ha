"""Grid charging controls confirmed ESS requests and the regular AC interlock."""

import asyncio
from datetime import UTC, datetime, timedelta
from types import MethodType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.core import Context

from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager.const import ACTOR_CONFIRM_TIMEOUT_S
from custom_components.battery_manager.coordinator import BatteryManagerCoordinator
from custom_components.battery_manager.grid_control import ChargeControl

NOW = datetime(2026, 12, 27, 21, tzinfo=UTC)
INHIBIT = "switch.ac_charge_disable"
AUTOMATION = "automation.ac_charge_disable"
GRID = "sensor.grid_w"
AC = "sensor.ac_output_w"
BATTERY = "sensor.battery_w"
CORRECTION = "sensor.external_ac_correction"
READBACK = "sensor.ess_setpoint"
ACTOR = "number.ess_setpoint"
REQUIRED = (GRID, AC, BATTERY, INHIBIT)


class DeviceReports(dict):
    def is_state(self, entity, expected):
        return entity in self and self[entity].state == expected


class ControlRig:
    def __init__(self):
        self.now = NOW
        self.states = DeviceReports()
        self.c = SimpleNamespace(
            raw_config={
                gs.TAKEOVER: True,
                gs.SWITCH: INHIBIT,
                gs.LIMIT: 600,
                gs.ACTOR: ACTOR,
                gs.READBACK: READBACK,
                gs.BATTERY: BATTERY,
                gs.AC_OUT: AC,
                "live_ac_grid_power_entity": GRID,
            },
            hass=SimpleNamespace(states=self.states),
            grid_charge=SimpleNamespace(
                save=AsyncMock(),
                authorized=Mock(return_value=True),
                enabled=False,
                setpoint=self,
            ),
            _feedin_lock=asyncio.Lock(),
            _feedin_last_written_w=0,
            _feedin_manual_owns=Mock(return_value=False),
            _pending_feedin_stops=Mock(return_value=False),
            _switch_entity=AsyncMock(side_effect=self.switch),
            _set_number_value=AsyncMock(side_effect=self.set_number),
            _feedin_setpoint_factor=BatteryManagerCoordinator._feedin_setpoint_factor,
            _entity_tristate=self.read_switch,
        )
        for name in (
            "_read_float",
            "_reserve_power",
            "_reserve_power_value",
            "_feedin_actual_power_w",
        ):
            setattr(
                self.c,
                name,
                MethodType(getattr(BatteryManagerCoordinator, name), self.c),
            )
        for entity in REQUIRED:
            self.report(entity, 100 if entity == GRID else 0)
        self.report(INHIBIT, "on")
        self.report(ACTOR, 0, unit_of_measurement="kW", max=1, step=0.1)
        self.report(READBACK, 0)
        self.control = ChargeControl(self.c)

    @property
    def baseline_w(self):
        return gs.baseline(self.c.raw_config)

    def applies(self, entity):
        return False

    def report(self, entity, value, *, context=None, **attributes):
        if entity in (GRID, AC, BATTERY, CORRECTION):
            attributes.setdefault("unit_of_measurement", "W")
        self.states[entity] = SimpleNamespace(
            entity_id=entity,
            last_reported=self.now,
            state=str(value),
            attributes=attributes,
            context=context or Context(),
        )

    def advance(self, seconds, *, without=()):
        self.now = NOW + timedelta(seconds=seconds)
        for entity in REQUIRED:
            if entity not in without and entity in self.states:
                self.report(entity, self.states[entity].state)

    def read_number(self, entity):
        return self.c._read_float(entity)

    def read_switch(self, entity):
        value = self.states[entity].state
        return {"on": True, "off": False}.get(value)

    async def switch(self, entity, blocked, *, actor_owner, context, may_dispatch):
        assert actor_owner == "grid_charge"
        if not may_dispatch():
            return False
        self.report(entity, "on" if blocked else "off", context=context)
        return True

    async def set_number(self, entity, value, *, actor_owner):
        assert actor_owner == "feedin"
        self.report(entity, value, **self.states[entity].attributes)
        return True


@pytest.fixture
def rig(monkeypatch):
    fixture = ControlRig()
    monkeypatch.setattr(
        "custom_components.battery_manager.grid_control.dt_util.utcnow",
        lambda: fixture.now,
    )
    return fixture


async def test_regular_guard_requires_fresh_observations_and_unbroken_thresholds(rig):
    control = rig.control
    rig.report(INHIBIT, "off")
    rig.report(GRID, 71)
    await control.regular()
    rig.advance(9)
    await control.regular()
    assert rig.c._switch_entity.await_count == 0
    rig.advance(10)
    await control.regular()
    assert rig.states.is_state(INHIBIT, "on")

    rig.advance(11)
    rig.report(GRID, -1)
    await control.regular()
    rig.advance(42, without=(GRID,))
    assert not control.observe(rig.now)
    assert rig.states.is_state(INHIBIT, "on")
    rig.advance(43)
    await control.regular()
    rig.advance(47)
    await control.regular()
    assert rig.states.is_state(INHIBIT, "on")
    rig.advance(48)
    await control.regular()
    assert rig.states.is_state(INHIBIT, "off")
    assert rig.c._switch_entity.await_count == 2


@pytest.mark.parametrize("observation", ["missing", "unavailable", "stale"])
async def test_regular_guard_holds_inhibit_without_valid_net_grid_power(
    rig, observation
):
    rig.report(GRID, -100)
    await rig.control.regular()
    if observation == "missing":
        rig.states.pop(GRID)
    elif observation == "unavailable":
        rig.report(GRID, "unavailable")
    else:
        rig.advance(31, without=(GRID,))
    await rig.control.regular()

    assert not rig.control.observe(rig.now)
    assert rig.states.is_state(INHIBIT, "on")
    rig.c._switch_entity.assert_not_awaited()


@pytest.mark.parametrize("gap", [30, 30.5])
async def test_regular_guard_restarts_dwell_after_report_gap(rig, gap):
    rig.report(GRID, -100)
    rig.advance(26, without=(GRID,))
    await rig.control.regular()
    rig.advance(30, without=(GRID,))
    await rig.control.regular()
    rig.advance(gap, without=(GRID,))
    rig.report(GRID, -101)
    # The next publication arrives without a tick seeing the old report stale.
    rig.control.observe(rig.now)
    rig.advance(31, without=(GRID,))
    await rig.control.regular()
    assert rig.states.is_state(INHIBIT, "on") is (gap > 30)
    if gap > 30:
        rig.advance(35.4, without=(GRID,))
        await rig.control.regular()
        assert rig.states.is_state(INHIBIT, "on")
        rig.advance(35.5, without=(GRID,))
        await rig.control.regular()
        assert rig.states.is_state(INHIBIT, "off")


async def test_main_import_waits_for_confirmed_interlock_and_corrected_ess_readback(
    rig,
):
    c = rig.c
    control = rig.control
    c.raw_config[gs.CORRECTION] = CORRECTION
    rig.report(CORRECTION, 120)
    rig.report(READBACK, -120)
    assert await control.drive(460) == "starting"
    assert rig.states.is_state(INHIBIT, "off")
    # Requests cross the helper in kW and get rounded down to its step.
    c._set_number_value.assert_awaited_once_with(ACTOR, 0.4, actor_owner="feedin")
    assert control.owns_import
    assert control.snapshot() == {
        "regular": True,
        "override": True,
        "helper": ACTOR,
        "readback": READBACK,
        "request_w": 400,
        "awaiting_ess": True,
        "switch": INHIBIT,
    }

    assert await control.drive(460) == "starting"
    rig.report(READBACK, 280)
    assert await control.drive(460) is None
    assert c._set_number_value.await_count == 1

    assert not await control.stop()
    assert control.owns_import and control.override
    c._set_number_value.assert_awaited_with(ACTOR, 0, actor_owner="feedin")
    assert rig.states.is_state(INHIBIT, "on")
    rig.report(READBACK, -120)
    assert await control.stop()
    assert rig.states.is_state(INHIBIT, "on")
    assert not control.owns_import and not control.override


@pytest.mark.parametrize(
    ("reading", "attributes"),
    [
        (None, {}),
        ("unavailable", {}),
        ("unknown", {}),
        ("invalid", {}),
        ("inf", {}),
        ("1e306", {"unit_of_measurement": "kW"}),
        (120, {"unit_of_measurement": "Wh"}),
        (120, {"restored": True}),
        (120, {"assumed_state": True}),
    ],
)
async def test_main_import_uses_zero_for_unusable_correction_and_waits_for_ess(
    rig, reading, attributes
):
    control = rig.control
    rig.c.raw_config[gs.CORRECTION] = CORRECTION
    if reading is not None:
        rig.report(CORRECTION, reading, **attributes)

    rig.report(READBACK, -120)
    assert await control.drive(300) == "setpoint"
    rig.c._set_number_value.assert_not_awaited()

    rig.report(READBACK, 0)
    assert await control.drive(300) == "starting"
    rig.c._set_number_value.assert_awaited_once_with(ACTOR, 0.3, actor_owner="feedin")

    rig.report(READBACK, 180)
    assert await control.drive(300) == "starting"
    rig.report(READBACK, 300)
    assert await control.drive(300) is None


async def test_main_import_applies_recovered_correction_until_it_expires(rig):
    control = rig.control
    rig.c.raw_config[gs.CORRECTION] = CORRECTION
    rig.report(CORRECTION, "unavailable")
    assert await control.drive(300) == "starting"
    rig.report(READBACK, 300)
    assert await control.drive(300) is None

    rig.report(CORRECTION, -0.12, unit_of_measurement="kW")
    assert await control.drive(300) == "setpoint"
    rig.report(READBACK, 420)
    assert await control.drive(300) is None

    rig.advance(30)
    assert await control.drive(300) is None
    rig.advance(30.001)
    assert await control.drive(300) == "setpoint"
    rig.report(READBACK, 300)
    assert await control.drive(300) is None
    rig.c._set_number_value.assert_awaited_once()


@pytest.mark.parametrize("unconfirmed", ["wrong_value", "unavailable", "stale"])
async def test_main_stop_with_failed_correction_requires_fresh_ess_zero(
    rig, unconfirmed
):
    control = rig.control
    rig.c.raw_config[gs.CORRECTION] = CORRECTION
    rig.report(CORRECTION, 120)
    rig.report(READBACK, -120)
    assert await control.drive(300) == "starting"
    rig.report(READBACK, 180)
    assert await control.drive(300) is None

    rig.report(CORRECTION, "unavailable")
    if unconfirmed == "unavailable":
        rig.report(READBACK, "unavailable")
    elif unconfirmed == "stale":
        rig.report(READBACK, 0)
        rig.advance(66)
    assert not await control.stop()
    rig.c._set_number_value.assert_awaited_with(ACTOR, 0, actor_owner="feedin")
    assert control.owns_import and control.override
    assert rig.states.is_state(INHIBIT, "on")

    rig.report(READBACK, 0)
    assert await control.stop()
    assert not control.owns_import and not control.override


async def test_regular_guard_does_not_dispatch_without_confirmed_handover(rig):
    rig.c.raw_config[gs.TAKEOVER] = False
    rig.report(INHIBIT, "off")
    rig.report(GRID, 71)
    await rig.control.regular()
    rig.advance(30)
    await rig.control.regular()
    rig.c._switch_entity.assert_not_awaited()


async def test_restart_recovers_stop_obligation_only_for_same_actors(rig):
    snapshot = {
        "regular": True,
        "override": True,
        "helper": ACTOR,
        "request_w": 350,
        "switch": INHIBIT,
    }
    rig.control.restore(snapshot)
    rig.report(ACTOR, 0.35, unit_of_measurement="kW")
    rig.report(INHIBIT, "off")
    rig.report(READBACK, 0)
    assert await rig.control.stop()
    assert rig.states.is_state(INHIBIT, "on")
    rig.c._set_number_value.assert_awaited_once_with(ACTOR, 0, actor_owner="feedin")

    rig.c.raw_config[gs.ACTOR] = "number.other_actor"
    rig.c.raw_config[gs.SWITCH] = "switch.other_inhibit"
    changed = ChargeControl(rig.c)
    changed.restore(snapshot)
    assert not changed.owns_import and not changed.override
    assert changed.snapshot()["regular"] is None


async def test_unconfirmed_interlock_never_dispatches_charge_and_limits_retry(rig):
    c = rig.c
    c._switch_entity.side_effect = None
    c._switch_entity.return_value = False
    assert await rig.control.drive(300) == "starting"
    assert await rig.control.drive(300) == "starting"
    assert c._switch_entity.await_count == 1
    c._set_number_value.assert_not_awaited()
    rig.advance(ACTOR_CONFIRM_TIMEOUT_S)
    rig.report(READBACK, 0)
    assert await rig.control.drive(300) == "starting"
    assert c._switch_entity.await_count == 2
    c._set_number_value.assert_not_awaited()


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("manual_helper", "manual"),
        ("manual_setpoint", "manual"),
        ("outstanding_export_stop", "setpoint"),
        ("unknown_readback", "setpoint"),
        ("stale_interlock_source", "protection"),
        ("revoked", "protection"),
        ("bad_helper_step", "setpoint"),
        ("below_helper_step", "limit"),
        ("failed_write", "setpoint"),
    ],
)
async def test_unsafe_or_unconfirmed_import_cannot_be_reported_as_running(
    rig, reason, expected
):
    c = rig.c
    demand = 300
    if reason == "manual_helper":
        c._feedin_manual_owns.return_value = True
    elif reason == "manual_setpoint":
        rig.report(ACTOR, 100)
    elif reason == "outstanding_export_stop":
        c._pending_feedin_stops.return_value = True
    elif reason == "unknown_readback":
        rig.report(READBACK, "unavailable")
    elif reason == "stale_interlock_source":
        rig.advance(31, without=(GRID,))
    elif reason == "revoked":
        c.grid_charge.authorized.return_value = False
    elif reason == "bad_helper_step":
        rig.report(ACTOR, 0, step=float("nan"), max=1000)
    elif reason == "below_helper_step":
        demand = 50
    elif reason == "failed_write":
        c._set_number_value.side_effect = None
        c._set_number_value.return_value = False
    assert await rig.control.drive(demand) == expected
    if reason == "failed_write":
        c._set_number_value.assert_awaited_once()
        assert rig.control.owns_import
    else:
        c._set_number_value.assert_not_awaited()


async def test_release_preserves_manual_owner_but_waits_on_unattributed_changes(rig):
    c = rig.c
    assert await rig.control.drive(300) == "starting"
    assert rig.control.owns_import
    rig.report(ACTOR, 500)
    assert not await rig.control.stop()
    assert rig.control.owns_import
    c._feedin_manual_owns.return_value = True
    assert await rig.control.stop()
    c._set_number_value.assert_awaited_once()
    assert rig.read_number(ACTOR) == 500
    assert not rig.control.owns_import


async def test_regular_restoration_ignores_legacy_automation_state(rig):
    control = rig.control
    rig.c.raw_config["grid_charge_automation"] = AUTOMATION
    rig.report(INHIBIT, "off")
    control.restore({"override": True, "regular": True, "switch": INHIBIT})
    rig.report(AUTOMATION, "on")
    assert await control.stop()
    assert rig.states.is_state(INHIBIT, "on")
    assert not control.override


async def test_unseen_import_is_countermanded_with_new_zero_reports(rig):
    c = rig.c
    control = rig.control
    # The service accepts the write, but neither the helper nor ESS publishes
    # until after the cancellation. Their existing zero belongs to the past.
    c._set_number_value.side_effect = None
    c._set_number_value.return_value = True
    assert await control.drive(300) == "starting"
    assert control.snapshot()["unseen_import"] is True
    assert rig.read_number(ACTOR) == 0
    assert not await control.stop()
    assert c._set_number_value.await_args_list == [
        ((ACTOR, 0.3), {"actor_owner": "feedin"}),
        ((ACTOR, 0), {"actor_owner": "feedin"}),
    ]
    assert control.owns_import and control.snapshot()["request_w"] == 300
    assert rig.states.is_state(INHIBIT, "on")

    rig.report(ACTOR, 0.3, unit_of_measurement="kW")
    rig.report(READBACK, 300)
    assert not await control.stop()
    c._set_number_value.assert_awaited_with(ACTOR, 0, actor_owner="feedin")
    assert c._set_number_value.await_count == 3
    assert control.owns_import and control.override
    rig.report(ACTOR, 0, unit_of_measurement="kW")
    assert not await control.stop()
    rig.report(READBACK, 0)
    assert await control.stop()
    assert not control.owns_import and not control.override


async def test_unseen_interlock_release_requires_a_new_blocked_report(rig):
    c = rig.c
    control = rig.control
    c._switch_entity.side_effect = None
    c._switch_entity.return_value = True
    assert await control.drive(300) == "starting"
    assert rig.states.is_state(INHIBIT, "on")
    assert control.snapshot()["unseen_release"] is True
    c._set_number_value.assert_not_awaited()

    assert not await control.stop()
    assert control.override
    assert [call.args for call in c._switch_entity.await_args_list] == [
        (INHIBIT, False),
        (INHIBIT, True),
    ]
    rig.report(INHIBIT, "on")
    assert await control.stop()
    assert not control.override and "unseen_release" not in control.snapshot()


@pytest.mark.parametrize("handover", ["direct", "restart", "next_drive"])
async def test_manual_interlock_block_survives_end_of_grid_override(rig, handover):
    control = rig.control
    rig.report(INHIBIT, "off")
    rig.report(GRID, 0)
    assert await control.drive(300) == "starting"
    rig.report(READBACK, 300)
    assert await control.drive(300) is None

    rig.report(INHIBIT, "on")
    if handover == "next_drive":
        assert await control.drive(300) == "manual"
    elif handover == "restart":
        restarted = ChargeControl(rig.c)
        restarted.restore(control.snapshot())
        control = restarted
    rig.report(READBACK, 0)
    assert await control.stop()
    await control.regular()
    assert rig.states.is_state(INHIBIT, "on")
    rig.c._switch_entity.assert_not_awaited()


async def test_own_protection_block_allows_regular_release_after_restart(rig):
    control = rig.control
    rig.report(INHIBIT, "off")
    rig.report(GRID, 0)
    assert await control.drive(300) == "starting"
    rig.report(READBACK, 300)
    assert await control.drive(300) is None

    assert not await control.stop()
    assert rig.states.is_state(INHIBIT, "on")
    restarted = ChargeControl(rig.c)
    restarted.restore(control.snapshot())
    rig.report(READBACK, 0)
    assert await restarted.stop()

    assert rig.states.is_state(INHIBIT, "off")
    assert not restarted.override
    assert [call.args for call in rig.c._switch_entity.await_args_list] == [
        (INHIBIT, True),
        (INHIBIT, False),
    ]


async def test_restart_preserves_unconfirmed_ess_zero_across_successive_restarts(rig):
    assert await rig.control.drive(300) == "starting"
    assert rig.read_number(ACTOR) == 0.3
    assert rig.read_number(READBACK) == 0

    snapshot = rig.control.snapshot()
    assert snapshot["awaiting_ess"] is True
    restarted = ChargeControl(rig.c)
    restarted.restore(snapshot)
    assert not await restarted.stop()
    assert restarted.owns_import and rig.read_number(ACTOR) == 0
    assert rig.states.is_state(INHIBIT, "on")

    restarted_again = ChargeControl(rig.c)
    restarted_again.restore(restarted.snapshot())
    assert not await restarted_again.stop()
    assert restarted_again.owns_import
    rig.report(READBACK, 0)
    assert await restarted_again.stop()
    assert not restarted_again.owns_import


@pytest.mark.parametrize("changed_scale", [False, True])
async def test_positive_baseline_returns_exact_kw_after_restart(rig, changed_scale):
    c = rig.c
    c.raw_config.update({gs.BASELINE: 20, gs.CORRECTION: CORRECTION})
    rig.report(CORRECTION, 10)
    rig.report(ACTOR, 0.02, unit_of_measurement="kW", min=-1, max=1, step=0.01)
    rig.report(READBACK, 10)
    assert await rig.control.drive(300) == "starting"
    rig.report(READBACK, 290)
    assert await rig.control.drive(300) is None
    snapshot = rig.control.snapshot()
    assert (snapshot["baseline_w"], snapshot["baseline_scale"]) == (20, 1000)
    # The acquired idle value belongs to the old request even after reconfiguration.
    c.raw_config[gs.BASELINE] = 0
    restarted = ChargeControl(c)
    restarted.restore(snapshot)
    if changed_scale:
        rig.report(ACTOR, 300, unit_of_measurement="W", min=-1000, max=1000, step=10)
    assert not await restarted.stop()
    if changed_scale:
        c._set_number_value.assert_awaited_once_with(ACTOR, 0.3, actor_owner="feedin")
        assert rig.read_number(ACTOR) == 300
        assert restarted.owns_import and rig.states.is_state(INHIBIT, "on")
    else:
        c._set_number_value.assert_awaited_with(ACTOR, 0.02, actor_owner="feedin")
        rig.report(READBACK, 10)
        assert await restarted.stop()
        assert not restarted.owns_import and rig.states.is_state(INHIBIT, "on")


async def test_positive_baseline_keeps_protection_until_independent_feedback(rig):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    rig.report(ACTOR, 20, min=-1000, max=1000, step=1)
    rig.report(READBACK, 20)
    assert await rig.control.drive(300) == "starting"
    # The ESS is unavailable after the helper took the 300 W request.
    rig.report(READBACK, "unavailable")

    assert not await rig.control.stop()
    c._set_number_value.assert_awaited_with(ACTOR, 20, actor_owner="feedin")
    assert rig.states.is_state(INHIBIT, "on") and rig.control.owns_import

    rig.report(READBACK, 20)
    assert await rig.control.stop()
    assert not rig.control.owns_import


@pytest.mark.parametrize(
    ("stage", "result"), [("release", "starting"), ("import", "protection")]
)
async def test_positive_baseline_preserves_setpoint_changed_during_booking(
    rig, stage, result
):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    rig.report(ACTOR, 20, min=-1000, max=1000, step=1)
    rig.report(READBACK, 20)

    async def external_write():
        if rig.control.unseen_release if stage == "release" else rig.control.request_w:
            rig.report(ACTOR, 300, min=-1000, max=1000, step=1)
            rig.report(READBACK, 300)

    c.grid_charge.save.side_effect = external_write
    assert await rig.control.drive(300) == result
    if stage == "release":
        c._switch_entity.assert_not_awaited()
    assert await rig.control.stop()
    c._set_number_value.assert_not_awaited()
    assert rig.read_number(ACTOR) == 300
    assert rig.states.is_state(INHIBIT, "on")


@pytest.mark.parametrize("demand", [10, 20, 29])
async def test_positive_baseline_does_not_dispatch_at_or_below_baseline(rig, demand):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    rig.report(ACTOR, 20, min=-1000, max=1000, step=10)
    rig.report(READBACK, 20)

    assert await rig.control.drive(demand) == "limit"

    c._switch_entity.assert_not_awaited()
    c._set_number_value.assert_not_awaited()
    assert not rig.control.owns_import and not rig.control.override


@pytest.mark.parametrize("stage", ["immediate", "next_tick", "restart"])
async def test_positive_baseline_does_not_restore_confirmed_modulation_predecessor(
    rig, stage
):
    c = rig.c
    control = rig.control
    c.raw_config[gs.BASELINE] = 20
    rig.report(ACTOR, 20, min=-1000, max=1000, step=1)
    rig.report(READBACK, 20)

    async def confirm(entity, value, *, actor_owner):
        written = await rig.set_number(entity, value, actor_owner=actor_owner)
        rig.report(READBACK, value)
        return written

    c._set_number_value.side_effect = confirm
    assert await control.drive(300) == "starting"
    assert await control.drive(600) == "starting"
    if stage == "next_tick":
        assert await control.drive(600) is None
    if stage == "restart":
        snapshot = control.snapshot()
        control = ChargeControl(c)
        control.restore(snapshot)

    rig.report(ACTOR, 300, min=-1000, max=1000, step=1)
    rig.report(READBACK, 300)
    assert await control.drive(600) == "manual"
    assert not await control.stop()
    assert rig.read_number(ACTOR) == 300
    assert c._set_number_value.await_count == 2
    assert rig.states.is_state(INHIBIT, "on")


async def test_positive_baseline_countermands_unseen_modulation_before_releasing_ess(
    rig,
):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    attrs = {"min": -1000, "max": 1000, "step": 1}
    rig.report(ACTOR, 20, **attrs)
    rig.report(READBACK, 20)
    assert await rig.control.drive(300) == "starting"
    rig.report(READBACK, 300)
    c._set_number_value.side_effect = None
    c._set_number_value.return_value = True
    assert await rig.control.drive(600) == "starting"
    assert rig.control.unseen_import

    assert not await rig.control.stop()
    assert rig.states.is_state(INHIBIT, "on")
    rig.report(ACTOR, 20, **attrs)
    assert not await rig.control.stop()
    rig.report(READBACK, 20)
    assert await rig.control.stop()
    assert not rig.control.owns_import
    assert c._set_number_value.await_args_list == [
        ((ACTOR, 300), {"actor_owner": "feedin"}),
        ((ACTOR, 600), {"actor_owner": "feedin"}),
        ((ACTOR, 20), {"actor_owner": "feedin"}),
    ]


@pytest.mark.parametrize("stage", ["release", "import"])
@pytest.mark.parametrize("change", ["export_stop", "step"])
async def test_positive_baseline_rechecks_export_stop_and_helper_steps_during_booking(
    rig, stage, change
):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    rig.report(ACTOR, 20, min=-1000, max=1000, step=1)
    rig.report(READBACK, 20)

    async def change_device():
        if rig.control.unseen_release if stage == "release" else rig.control.request_w:
            if change == "export_stop":
                c._pending_feedin_stops.return_value = True
            else:
                # The idle setpoint remains an admissible step, but 300 W is not.
                rig.report(ACTOR, 20, min=-1000, max=1000, step=60)

    c.grid_charge.save.side_effect = change_device
    result = await rig.control.drive(300)
    assert result == ("starting" if stage == "release" else "protection")
    if stage == "release":
        c._switch_entity.assert_not_awaited()
    else:
        assert await rig.control.stop()
    c._set_number_value.assert_not_awaited()
    assert rig.read_number(ACTOR) == 20
    assert rig.states.is_state(INHIBIT, "on")


async def test_positive_baseline_accepts_confirmed_external_zero_without_raising_it(
    rig,
):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    rig.report(ACTOR, 20, min=-1000, max=1000, step=1)
    rig.report(READBACK, 20)
    assert await rig.control.drive(300) == "starting"
    rig.report(READBACK, 300)
    assert await rig.control.drive(300) is None

    rig.report(ACTOR, 0, min=-1000, max=1000, step=1)
    assert not await rig.control.stop()
    assert rig.states.is_state(INHIBIT, "on") and rig.control.owns_import
    rig.report(READBACK, 0)
    assert await rig.control.stop()
    assert not rig.control.owns_import
    assert rig.read_number(ACTOR) == 0
    c._set_number_value.assert_awaited_once_with(ACTOR, 300, actor_owner="feedin")


async def test_positive_baseline_waits_for_new_zero_reports_after_unseen_import(rig):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    attrs = {"min": -1000, "max": 1000, "step": 1}
    rig.report(ACTOR, 20, **attrs)
    rig.report(READBACK, 20)
    c._set_number_value.side_effect = None
    c._set_number_value.return_value = True
    assert await rig.control.drive(300) == "starting"
    assert rig.control.unseen_import

    rig.report(ACTOR, 0, **attrs)
    rig.report(READBACK, 0)
    assert not await rig.control.stop()
    assert rig.states.is_state(INHIBIT, "on")
    rig.report(ACTOR, 0, **attrs)
    assert not await rig.control.stop()
    rig.report(READBACK, 0)
    assert await rig.control.stop()
    assert not rig.control.owns_import
    assert c._set_number_value.await_args_list == [
        ((ACTOR, 300), {"actor_owner": "feedin"}),
        ((ACTOR, 0), {"actor_owner": "feedin"}),
    ]


async def test_positive_baseline_restart_reduces_owned_setpoint_without_configured_readback(
    rig,
):
    c = rig.c
    c.raw_config[gs.BASELINE] = 20
    rig.report(ACTOR, 20, min=-1000, max=1000, step=1)
    rig.report(READBACK, 20)
    assert await rig.control.drive(300) == "starting"
    rig.report(READBACK, 300)
    assert await rig.control.drive(300) is None

    c.raw_config.pop(gs.READBACK)
    restarted = ChargeControl(c)
    restarted.restore(rig.control.snapshot())
    assert not await restarted.stop()
    c._set_number_value.assert_awaited_with(ACTOR, 20, actor_owner="feedin")
    assert restarted.owns_import and rig.states.is_state(INHIBIT, "on")


async def test_ess_readback_cannot_also_confirm_its_own_correction(rig):
    rig.c.raw_config[gs.CORRECTION] = READBACK
    rig.report(READBACK, 0)

    assert await rig.control.drive(300) == "setpoint"
    rig.c._switch_entity.assert_not_awaited()
    rig.c._set_number_value.assert_not_awaited()
