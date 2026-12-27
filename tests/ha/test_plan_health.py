"""F-080 rejects unconfirmed plans and bounds immediate HA recalculation."""

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from test_cascade_manager import _shared_pv_start_rig
from test_coordinated_actuation import LIMIT, PSU48
from test_coordinated_actuation import rig as rig
from test_coordinator import ENTRY_DATA, _set_input_states
from test_feedin import BATT_POWER, SETPOINT
from test_presence import CONFIG as PRESENCE_CONFIG
from test_presence import DOOR, HALL, OFF
from test_pv_actuation_evidence import _export, _lose_tomorrow
from test_reserve_policy import configure
from test_soc_coordinate_runtime import transition

from custom_components.battery_manager import cascade_manager as cascade_manager_module
from custom_components.battery_manager import coordinator as coordinator_module
from custom_components.battery_manager.const import (
    CONF_AC_LOAD_ENTITY,
    CONF_FEEDIN_ENABLED,
    CONF_FEEDIN_MIN_SOC,
    CONF_INVERTER_LIMIT_ENTITY,
    CONF_LOAD_CONTROL_SWITCH,
    CONF_LOAD_POWER_W,
    CONF_SUPPORT_DC48_SWITCH,
    DOMAIN,
    ENTITY_GRID_IMPORT_FORECAST,
    ENTITY_SOC_FORECAST_CURVE,
    ENTITY_SOC_THRESHOLD,
    SUBENTRY_TYPE_LOAD,
)
from custom_components.battery_manager.coordinated_supply import (
    capture_supply_request,
    execute_coordinated_support,
)
from custom_components.battery_manager.core.live_ac import LIVE_AC_PLAN_MAX_AGE_S
from custom_components.battery_manager.core.model import MarketPrice
from custom_components.battery_manager.load_actuation import (
    LoadAction,
    _coordinate_action_allowed,
)
from custom_components.battery_manager.market import CONF_MARKET_ENTITY
from custom_components.battery_manager.planning import feedin_inputs, planning_boundary

CAPTURE = datetime(2026, 12, 26, 10, 5, tzinfo=UTC)
FOLD_CAPTURE = datetime(2026, 10, 25, 0, 59, tzinfo=UTC)
pytestmark = pytest.mark.freeze_time(real_asyncio=True)


@pytest.fixture
async def setup(hass, freezer):
    entries = []

    async def start(now=CAPTURE, *, data=None, zone="UTC", missing_soc=False, loads=()):
        freezer.move_to(now)
        await hass.config.async_set_time_zone(zone)
        _set_input_states(hass)
        if missing_soc:
            hass.states.async_set("sensor.test_soc", STATE_UNAVAILABLE)
        entry = MockConfigEntry(
            domain=DOMAIN,
            data={**ENTRY_DATA, **(data or {})},
            version=2,
            subentries_data=loads,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        entries.append(entry)
        coordinator = entry.runtime_data
        # Leave HA refresh and entity listeners live. Isolate the follow-up from
        # the ordinary refresh that source publications can independently arm.
        coordinator._unsub_state_listener()
        coordinator._unsub_state_listener = None
        return coordinator

    yield start

    for entry in entries:
        if entry.state is ConfigEntryState.LOADED:
            assert await hass.config_entries.async_unload(entry.entry_id)


def at(value):
    return datetime.fromisoformat(value).astimezone(UTC)


@pytest.mark.parametrize(
    ("reason", "source", "status"),
    [
        ("soc_threshold", "soc", "recalculating"),
        ("feedin_threshold", "soc", "recalculating"),
        ("soc_drift", "soc", "recalculating"),
        ("time_boundary", "slot", "expired"),
        ("price_boundary", "market_price", "expired"),
        ("pv_forecast", "pv_daily_credit", "recalculating"),
    ],
)
async def test_real_refresh_rejects_stale_input_and_immediately_recovers(
    setup, hass, monkeypatch, freezer, reason, source, status
):
    capture = FOLD_CAPTURE if reason == "time_boundary" else CAPTURE
    data = (
        {CONF_FEEDIN_ENABLED: True, CONF_FEEDIN_MIN_SOC: 55.2}
        if reason == "feedin_threshold"
        else None
    )
    c = await setup(
        capture, data=data, zone="Europe/Berlin" if reason == "time_boundary" else "UTC"
    )
    accepted = c._last_planner_recording
    original_revision = c.live_ac.plan_revision
    original = c._planning.async_run
    before = c.plan_health.snapshot()
    edge = capture + timedelta(minutes=1)
    started_again, allow_retry = asyncio.Event(), asyncio.Event()
    attempts = []
    active = 0

    if reason == "price_boundary":
        read_prices = coordinator_module.read_prices

        def prices(*args):
            _, diagnostic = read_prices(*args)
            end = edge if dt_util.utcnow() < edge else edge + timedelta(hours=1)
            return (MarketPrice(end - timedelta(hours=1), end, 100),), diagnostic

        monkeypatch.setattr(coordinator_module, "read_prices", prices)

    async def work(hass, planner, phase, config, inputs, protect):
        nonlocal active
        assert active == 0
        active += 1
        attempts.append(inputs)
        try:
            if len(attempts) == 2:
                started_again.set()
                await allow_retry.wait()
            result = await original(hass, planner, phase, config, inputs, protect)
            if len(attempts) == 1:
                freezer.move_to(edge)
                if reason == "soc_threshold":
                    hass.states.async_set("sensor.test_soc", "5")
                elif reason == "feedin_threshold":
                    hass.states.async_set("sensor.test_soc", "55.3")
                elif reason == "soc_drift":
                    hass.states.async_set("sensor.test_soc", "60")
                elif reason == "pv_forecast":
                    hass.states.async_set("sensor.pv_tomorrow", "0.01")
            return result
        finally:
            active -= 1

    monkeypatch.setattr(c._planning, "async_run", work)
    await c.async_refresh()
    try:
        await asyncio.wait_for(started_again.wait(), timeout=5)
        assert not c.last_update_success
        assert len(attempts) == 2
        assert (
            c._last_planner_recording is accepted or c._last_planner_recording is None
        )
        assert c.live_ac.plan_revision <= original_revision + (reason == "pv_forecast")
        rejected = c.plan_health.snapshot()
        expected_reason = "soc_threshold" if reason == "feedin_threshold" else reason
        assert (rejected["status"], rejected["reason"], rejected["input"]) == (
            status,
            expected_reason,
            source,
        )
        assert rejected["last_valid_at"] == before["last_valid_at"]
        last = rejected["last_rejection"]
        assert last["phase"] == "standard"
        assert at(last["captured_at"]) == capture
        assert at(last["rejected_at"]) == edge
        assert rejected["duration_ms"] >= 0
        if status == "expired":
            assert at(last["boundary"]) == edge
    finally:
        allow_retry.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    recovered = c.plan_health.snapshot()
    assert recovered["status"] == "valid"
    assert recovered["reason"] is None
    assert recovered["attempts"] - before["attempts"] == 2
    assert recovered["retries"] - before["retries"] == 1
    assert recovered["rejections"] - before["rejections"] == 1
    assert recovered["last_rejection"] == last
    assert at(recovered["last_valid_at"]) == at(recovered["recovered_at"]) == edge
    assert at(c.data["plan_metadata"]["captured_at"]) == edge
    assert c._last_planner_recording[1] is attempts[1]
    assert c.last_update_success


async def test_second_discard_stops_and_independent_entity_remains_available(
    setup, hass, monkeypatch, freezer
):
    c = await setup()
    registry = er.async_get(hass)
    forecast_id = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{c.entry.entry_id}_{ENTITY_SOC_FORECAST_CURVE}"
    )
    forecast = hass.states.get(forecast_id)
    status_id = forecast.attributes["planning_status_entity"]
    assert hass.states.get(status_id).state == "valid"
    before = c.plan_health.snapshot()
    original = c._planning.async_run
    captures = []

    async def unstable(hass, planner, phase, config, inputs, protect):
        captures.append(inputs.start_soc_percent)
        result = await original(hass, planner, phase, config, inputs, protect)
        freezer.tick(10)
        hass.states.async_set("sensor.test_soc", str(inputs.start_soc_percent + 5))
        return result

    with monkeypatch.context() as patch:
        patch.setattr(c._planning, "async_run", unstable)
        await c.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert captures == [55, 60]
    assert not c.last_update_success
    forecast = hass.states.get(forecast_id)
    assert forecast.state == STATE_UNAVAILABLE
    assert forecast.attributes["planning_status_entity"] == status_id
    diagnostic = hass.states.get(status_id)
    assert diagnostic.state == "recalculating"
    assert diagnostic.attributes["reason"] == "soc_drift"
    assert at(diagnostic.attributes["rejected_at"]) == CAPTURE + timedelta(seconds=20)
    assert diagnostic.attributes["rejections"] - before["rejections"] == 2
    assert diagnostic.attributes["retries"] - before["retries"] == 1
    assert at(diagnostic.attributes["last_valid_at"]) == CAPTURE
    assert c.data["plan_metadata"]["activated_at"] == before["last_valid_at"]

    freezer.tick(15)
    await c.async_refresh()
    diagnostic = hass.states.get(status_id)
    assert diagnostic.state == "valid"
    assert diagnostic.attributes["recovery_s"] == 25
    assert at(diagnostic.attributes["recovered_at"]) == CAPTURE + timedelta(seconds=35)
    assert hass.states.get(forecast_id).state != STATE_UNAVAILABLE


@pytest.mark.parametrize(
    ("reason", "status"), [("soc_missing", "waiting"), ("unexpected", "error")]
)
async def test_missing_soc_and_unexpected_failure_do_not_spin(
    setup, hass, monkeypatch, reason, status
):
    c = await setup()
    before = c.plan_health.snapshot()
    original = c._planning.async_run

    async def fail(hass, planner, phase, config, inputs, protect):
        if reason == "unexpected":
            raise RuntimeError("synthetic planner failure")
        result = await original(hass, planner, phase, config, inputs, protect)
        # A transient unavailable report on the same percent channel may use
        # the historical SOC. An incompatible binding disallows that fallback.
        hass.states.async_set(
            "sensor.test_soc", STATE_UNAVAILABLE, {"unit_of_measurement": "W"}
        )
        return result

    with monkeypatch.context() as patch:
        patch.setattr(c._planning, "async_run", fail)
        await c.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    failed = c.plan_health.snapshot()
    assert (failed["status"], failed["reason"]) == (status, reason)
    assert failed["attempts"] == before["attempts"] + 1
    assert failed["retries"] == before["retries"]
    assert not c.last_update_success

    hass.states.async_set("sensor.test_soc", "50")
    await c.async_refresh()
    assert c.last_update_success
    assert c.plan_health.snapshot()["status"] == "valid"


@pytest.mark.parametrize("coordinated", [False, True])
async def test_manual_supply_handover_discards_candidate_before_authority(
    setup, hass, monkeypatch, coordinated
):
    data = {CONF_SUPPORT_DC48_SWITCH: "switch.psu48"}
    if coordinated:
        data[CONF_INVERTER_LIMIT_ENTITY] = "number.discharge_limit"
    c = await setup(data=data)
    hass.states.async_set("number.discharge_limit", "0")
    hass.states.async_set("switch.psu48", "off")

    async def turn_on(call):
        hass.states.async_set(call.data["entity_id"], "on")

    hass.services.async_register("homeassistant", "turn_on", turn_on)
    original = c._planning.async_run
    attempts = []

    async def work(hass, planner, phase, config, inputs, protect):
        first_phase = phase in ("baseline", "standard")
        if first_phase:
            attempts.append(inputs)
        result = await original(hass, planner, phase, config, inputs, protect)
        if first_phase and len(attempts) == 1:
            await c.async_set_support_manual("dc48", True)
        return result

    monkeypatch.setattr(c._planning, "async_run", work)
    await c.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    if coordinated:
        assert c.support_handed_over("dc48")
    else:
        assert hass.states.is_state("switch.psu48", "on")
    assert len(attempts) == 2
    health = c.plan_health.snapshot()
    assert health["status"] == "valid"
    assert health["retries"] == 1
    assert health["last_rejection"]["reason"] == "source_change"
    assert health["last_rejection"]["phase"] == "authority"
    assert c._last_planner_recording[1] == attempts[1]


async def test_unload_drains_retry_before_another_capture(setup, hass, monkeypatch):
    c = await setup()
    before = c.plan_health.snapshot()
    original = c._planning.async_run
    refresh = c.async_refresh
    queued, stopped = asyncio.Event(), asyncio.Event()

    async def work(hass, planner, phase, config, inputs, protect):
        result = await original(hass, planner, phase, config, inputs, protect)
        hass.states.async_set("sensor.test_soc", "60")
        return result

    async def blocked_retry():
        queued.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(c._planning, "async_run", work)
    monkeypatch.setattr(c, "async_refresh", blocked_retry)
    await refresh()
    await asyncio.wait_for(queued.wait(), timeout=5)
    assert not c.last_update_success
    assert await hass.config_entries.async_unload(c.entry.entry_id)
    assert stopped.is_set()
    after = c.plan_health.snapshot()
    assert after["attempts"] - before["attempts"] == 1
    assert after["retries"] == before["retries"]
    assert after["last_rejection"]["reason"] == "soc_drift"


async def test_late_pv_withdrawal_revokes_tentative_authority_before_retry(
    setup, hass, monkeypatch, freezer
):
    c = await setup()
    original = c._update_tank_forecast
    former = c._last_planner_recording
    revision = c.live_ac.plan_revision
    rejected = []

    async def lose_evidence(result, now):
        await original(result, now)
        if not rejected:
            tentative = c._last_planner_recording
            assert tentative is not former
            assert c.live_ac.plan_revision == revision + 1
            rejected.append(tentative)
            freezer.tick(1)
            hass.states.async_set("sensor.pv_tomorrow", "0.01")
        else:
            assert c._last_planner_recording is not rejected[0]
            assert c.live_ac.plan_revision >= revision + 3

    monkeypatch.setattr(c, "_update_tank_forecast", lose_evidence)
    await c.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c.last_update_success
    health = c.plan_health.snapshot()
    assert health["retries"] == 1
    assert health["last_rejection"]["reason"] == "pv_forecast"
    assert health["last_rejection"]["phase"] == "actuation"
    assert health["last_valid_at"] == (CAPTURE + timedelta(seconds=1)).isoformat()
    assert c._last_planner_recording is not rejected[0]


async def test_retained_today_export_record_cannot_fund_new_pv_starts(
    hass, monkeypatch, freezer
):
    c, calls, power = await _export(hass, freezer, hourly=True)
    original_plan = c._async_plan
    original_tank = c._update_tank_forecast
    retry_started, resume = asyncio.Event(), asyncio.Event()
    revoked = []

    async def hold_retry(phase, config, inputs):
        if revoked:
            retry_started.set()
            await resume.wait()
        return await original_plan(phase, config, inputs)

    async def change_after_actuation(result, now):
        await original_tank(result, now)
        if not revoked:
            record = c._last_planner_recording
            assert record[2].feedin_current_day_proven
            assert not c.authority_revoked(record[1])
            revoked.append(record)
            _lose_tomorrow(hass, freezer)

    monkeypatch.setattr(c, "_async_plan", hold_retry)
    monkeypatch.setattr(c, "_update_tank_forecast", change_after_actuation)
    await c.async_refresh()
    try:
        await asyncio.wait_for(retry_started.wait(), timeout=5)
        (rejected,) = revoked
        config, inputs, _ = rejected
        assert c._last_planner_recording is rejected
        assert c.authority_revoked(inputs)
        assert not c.pv_plan_evidence_valid(config, inputs)
        assert c.pv_plan_evidence_valid(config, inputs, today_only=True)
        assert c._feedin_read_power_w() == pytest.approx(power, abs=0.1)
        assert calls == []
        assert not c.last_update_success

        await assert_pv_start_revoked(c, monkeypatch, config, inputs)
    finally:
        resume.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert c.last_update_success
    assert c.authority_revoked(inputs)
    assert not c.authority_revoked(c._last_planner_recording[1])


async def assert_pv_start_revoked(c, monkeypatch, config, inputs):
    actor_owner, manager = _shared_pv_start_rig()
    actor_owner.authority_revoked = c.authority_revoked
    actor_owner.pv_plan_evidence_valid = c.pv_plan_evidence_valid
    direct_pv = Mock(return_value=True)
    monkeypatch.setattr(actor_owner.live_ac, "reserve_pv_start", direct_pv)
    request = LoadAction(
        "generic",
        dict(actor_owner.entry.subentries["generic"].data),
        True,
        False,
        soc_coordinate=inputs.soc_coordinate,
        coordinate_captured=True,
        pv_plan=(config, inputs),
    )
    assert not _coordinate_action_allowed(actor_owner, request)
    stamp = cascade_manager_module._COORDINATE_SNAPSHOT.set((inputs.soc_coordinate,))
    plan = cascade_manager_module._PV_PLAN.set((config, inputs))
    try:
        with pytest.raises(cascade_manager_module._PvPlanPermissionPending):
            await manager._actor("chain", "switch.input", True)
    finally:
        cascade_manager_module._PV_PLAN.reset(plan)
        cascade_manager_module._COORDINATE_SNAPSHOT.reset(stamp)
    direct_pv.assert_not_called()
    assert actor_owner.calls == []


async def test_two_replaced_captures_cannot_fund_waiting_pv_actors(setup, monkeypatch):
    c = await setup()
    first = c._last_planner_recording
    await c.async_refresh()
    second = c._last_planner_recording
    await c.async_refresh()
    active = c._last_planner_recording
    assert first[1].now == second[1].now == active[1].now
    assert first[1].soc_coordinate is not second[1].soc_coordinate
    assert second[1].soc_coordinate is not active[1].soc_coordinate
    assert c.pv_plan_evidence_valid(active[0], active[1])
    assert not c.authority_revoked(active[1])

    for config, original, result in (first, second):
        delayed = add_first_period(original, result, "load_prefixes", 30)
        copied = feedin_inputs(original, delayed)
        assert copied is not original
        assert copied.soc_coordinate is original.soc_coordinate
        assert c.authority_revoked(original)
        assert c.authority_revoked(copied)
        await assert_pv_start_revoked(c, monkeypatch, config, copied)


def add_first_period(inputs, result, field, seconds, *, power=500.0):
    length = seconds / 3600
    assert length < inputs.slots[0].duration
    flows = result.trajectory.flows
    changed = replace(flows[0], **{field: ((length, power),)})
    return replace(
        result, trajectory=replace(result.trajectory, flows=(changed, *flows[1:]))
    )


async def test_feed_in_copy_cannot_exceed_today_proof_after_pv_returns(
    hass, monkeypatch, freezer
):
    c, calls, _ = await _export(hass, freezer, hourly=True)
    config, inputs, result = c._last_planner_recording
    capped = add_first_period(inputs, result, "feedin_segments", 30)
    c._last_planner_recording = (config, inputs, capped)
    copied = feedin_inputs(inputs, capped)
    assert copied is not inputs
    assert c.pv_plan_evidence_valid(config, copied)
    await c._apply_feedin(
        capped,
        config,
        inputs.start_soc_percent,
        dt_util.now(),
        inputs=inputs,
        trim=False,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c._feedin_read_power_w() == pytest.approx(500, abs=0.1)
    calls.clear()

    _lose_tomorrow(hass, freezer)
    assert not await c._withdraw_invalid_pv_authority(dt_util.now())
    freezer.tick(1)
    hass.states.async_set("sensor.pv_tomorrow", "8")
    hass.states.async_set(BATT_POWER, "200")
    assert c.pv_evidence_valid(inputs.pv_daily_credit)
    assert c.authority_revoked(copied)
    assert c.pv_plan_evidence_valid(config, copied, today_only=True)
    assert not c.pv_plan_evidence_valid(config, copied)

    monkeypatch.setattr(c, "_schedule_replan", Mock())
    await c._apply_feedin(
        capped, config, inputs.start_soc_percent, dt_util.now(), inputs=inputs
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert c._feedin_read_power_w() == pytest.approx(500, abs=0.1)
    assert all(power >= -500 for entity, power in calls if entity == SETPOINT)


@pytest.mark.parametrize(
    "case",
    [
        "old_limit",
        "new_average",
        "new_first_period",
        "increase",
        "unknown_actual",
        "no_record",
        "foreign_capture",
        "new_deadline",
        "new_no_export",
        "new_evidence",
    ],
)
async def test_retired_export_can_only_reduce_with_both_plans(
    hass, monkeypatch, freezer, case
):
    c, calls, power = await _export(hass, freezer, hourly=True, first_hour=800)
    old_config, old_inputs, old_result = c._last_planner_recording
    old_limit = old_result.feedin_schedule_w[0]
    actual = old_limit + 100
    request = old_limit + 40
    assert 0 < old_limit - 50 < old_limit < actual <= old_config.feedin.max_w
    assert power == pytest.approx(old_limit, abs=0.1)
    await c._execute_feedin(
        actual,
        "previous adjustment",
        plan=(old_config, old_inputs),
        independent_limit_w=old_limit,
    )
    assert c._feedin_read_power_w() == pytest.approx(actual, abs=0.1)
    if case != "foreign_capture":
        _lose_tomorrow(hass, freezer)
        assert not c.pv_plan_evidence_valid(old_config, old_inputs)
        # Stage a retired capture with an older order still in flight. The
        # direct PV-loss path is exercised separately with a real reduction.
        c._authority.revoke(old_inputs, True)
        assert c.authority_revoked(old_inputs)
        # Until the successor is installed, export stays bounded by the
        # independently proved portion of the old plan.
        old_bound = (old_config, feedin_inputs(old_inputs, old_result))
        assert c._permitted_feedin_power(request, old_bound, old_limit) == old_limit
        freezer.tick(1)
        hass.states.async_set("sensor.pv_tomorrow", "8")
    calls.clear()

    calculate = c._async_plan
    installed, release = asyncio.Event(), asyncio.Event()
    new_limit = old_limit + 80 if case != "new_average" else old_limit - 50

    async def bound_replacement(phase, config, inputs):
        result = await calculate(phase, config, inputs)
        flow, *rest = result.trajectory.flows
        flow = replace(flow, feedin_segments=(), load_prefixes=())
        schedule = (new_limit, *result.feedin_schedule_w[1:])
        if case in ("new_first_period", "new_deadline"):
            flow = replace(flow, feedin_segments=((2 / 3600, old_limit - 50),))
        if case == "new_no_export":
            schedule = ()
        return replace(
            result,
            feedin_schedule_w=schedule,
            feedin_current_day_proven=case != "new_evidence",
            trajectory=replace(result.trajectory, flows=(flow, *rest)),
        )

    async def hold_actuation(*args, **kwargs):
        installed.set()
        await release.wait()

    monkeypatch.setattr(c, "_async_plan", bound_replacement)
    monkeypatch.setattr(c, "_apply_feedin", hold_actuation)
    refresh = asyncio.create_task(c.async_refresh())
    try:
        await asyncio.wait_for(installed.wait(), timeout=5)
        new_record = c._last_planner_recording
        assert new_record[1] is not old_inputs
        assert c.authority_revoked(old_inputs)
        old_plan = old_config, feedin_inputs(old_inputs, old_result)
        assert c._authority.pending_reduction(old_plan[1]) == (
            case != "foreign_capture"
        )
        assert c._permitted_feedin_power(0, old_plan, old_limit) == 0
        if case == "increase":
            request = actual + 1
        elif case == "unknown_actual":
            hass.states.async_set(SETPOINT, STATE_UNAVAILABLE)
            assert c._feedin_read_power_w() is None
        elif case == "no_record":
            monkeypatch.setattr(c, "_last_planner_recording", None)
        elif case == "new_deadline":
            edge = planning_boundary(feedin_inputs(new_record[1], new_record[2]))
            freezer.move_to(edge)
            assert c._authority.expired(new_record[1])
            assert not c._feedin_plan_expired(old_plan[1])
        elif case == "new_evidence":
            _lose_tomorrow(hass, freezer)
            assert c.pv_plan_evidence_valid(*old_plan, today_only=True)
            assert not c.pv_plan_evidence_valid(new_record[0], new_record[1])

        permitted = c._permitted_feedin_power(request, old_plan, old_limit)
        if case == "old_limit":
            assert permitted == old_limit
        elif case in ("new_average", "new_first_period"):
            assert permitted == pytest.approx(old_limit - 50, abs=0.1)
        else:
            assert permitted == 0

        if case not in ("unknown_actual", "no_record"):
            await c._execute_feedin(
                request,
                "queued handover reduction",
                plan=old_plan,
                independent_limit_w=old_limit,
            )
            assert calls == [(SETPOINT, pytest.approx(-permitted, abs=0.1))]
    finally:
        release.set()
        await refresh
        await hass.async_block_till_done(wait_background_tasks=True)


async def test_authority_expires_for_live_capture_and_each_copy_at_the_same_instant(
    setup, freezer
):
    c = await setup()
    _, inputs, result = c._last_planner_recording
    copied = replace(inputs)
    edge = planning_boundary(feedin_inputs(inputs, result))
    assert copied is not inputs
    freezer.move_to(edge - timedelta(microseconds=1))
    assert not c._authority.expired(inputs)
    assert not c.authority_revoked(copied)
    freezer.move_to(edge)
    assert c._authority.expired(inputs)
    assert c._authority.expired(copied)
    assert c.authority_revoked(copied)


@pytest.mark.parametrize("field", ["load_prefixes", "feedin_segments"])
@pytest.mark.parametrize("phase", ["calculate", "actuation"])
async def test_first_physical_period_limits_publication(
    setup, hass, monkeypatch, freezer, field, phase
):
    c = await setup()
    calculate = c._planning.async_run
    tank_forecast = c._update_tank_forecast
    deadline = CAPTURE + timedelta(seconds=15)
    late = CAPTURE + timedelta(seconds=30)
    captures = []
    tasks = []

    async def work(hass, planner, worker_phase, config, inputs, protect):
        captures.append(inputs)
        tasks.append(asyncio.current_task().get_name())
        if len(captures) == 2:
            recording = c._last_planner_recording
            assert recording is None or recording[1] is not captures[0]
        result = await calculate(hass, planner, worker_phase, config, inputs, protect)
        if len(captures) == 1:
            if phase == "calculate":
                freezer.move_to(late)
            return add_first_period(inputs, result, field, 15)
        return result

    async def finish_tank(*args):
        await tank_forecast(*args)
        if phase == "actuation" and len(captures) == 1:
            freezer.move_to(late)

    monkeypatch.setattr(c._planning, "async_run", work)
    monkeypatch.setattr(c, "_update_tank_forecast", finish_tank)
    await c.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(captures) == 2, tasks
    assert c._last_planner_recording[1] is captures[1]
    snapshot = c.plan_health.snapshot()
    rejected = snapshot["last_rejection"]
    assert rejected["reason"] == "time_boundary"
    assert at(rejected["boundary"]) == deadline
    assert at(rejected["rejected_at"]) == late
    assert at(snapshot["last_valid_at"]) == late
    assert c.last_update_success


async def test_waiting_ha_boundary_refresh_supersedes_immediate_retry(
    setup, hass, monkeypatch, freezer
):
    capture = CAPTURE.replace(minute=59, second=50)
    boundary = capture + timedelta(seconds=10)
    c = await setup(capture)
    assert at(c.data["plan_metadata"]["captured_at"]) == capture
    assert c._plan_boundary_at == boundary
    before = c.plan_health.snapshot()
    calculate = c._planning.async_run
    original_refresh = c.async_refresh
    running, queued, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
    captures = []

    async def work(hass, planner, phase, config, inputs, protect):
        captures.append(inputs.now)
        if len(captures) == 1:
            running.set()
            await release.wait()
        return await calculate(hass, planner, phase, config, inputs, protect)

    async def boundary_refresh():
        queued.set()
        await original_refresh()

    monkeypatch.setattr(c._planning, "async_run", work)
    monkeypatch.setattr(c, "async_refresh", boundary_refresh)
    task = asyncio.create_task(original_refresh())
    try:
        await asyncio.wait_for(running.wait(), timeout=5)
        freezer.move_to(boundary)
        async_fire_time_changed(hass, boundary)
        await asyncio.wait_for(queued.wait(), timeout=5)
        assert captures == [capture]
    finally:
        release.set()
        await task
        await hass.async_block_till_done(wait_background_tasks=True)

    assert captures == [capture, boundary]
    assert c.last_update_success
    after = c.plan_health.snapshot()
    assert after["rejections"] == before["rejections"] + 1
    assert after["retries"] == before["retries"]
    assert at(after["last_valid_at"]) == boundary


@pytest.mark.parametrize("newer", ["unexpected", "rejected"])
async def test_late_retry_preserves_newer_ha_failure(setup, hass, monkeypatch, newer):
    c = await setup()
    calculate = c._planning.async_run
    refresh = c.async_refresh
    retry_waiting, release = asyncio.Event(), asyncio.Event()
    replacement_error = RuntimeError("newer HA refresh failed")
    baseline = c.plan_health.snapshot()
    captures = []

    async def work(hass, planner, phase, config, inputs, protect):
        captures.append(inputs.start_soc_percent)
        if len(captures) == 2 and newer == "unexpected":
            raise replacement_error
        outcome = await calculate(hass, planner, phase, config, inputs, protect)
        hass.states.async_set("sensor.test_soc", "60" if len(captures) == 1 else "65")
        return outcome

    async def hold_retry():
        retry_waiting.set()
        await release.wait()
        await refresh()

    monkeypatch.setattr(c._planning, "async_run", work)
    monkeypatch.setattr(c, "async_refresh", hold_retry)
    await refresh()
    try:
        await asyncio.wait_for(retry_waiting.wait(), timeout=5)
        original_error = c.last_exception
        assert c._retry_error is original_error
        assert not c.last_update_success
        await refresh()
        later = c.last_exception
        if newer == "unexpected":
            assert later is replacement_error
        else:
            assert later is not original_error
            assert later.reason == "soc_drift"
        assert c._retry_error is original_error
    finally:
        release.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert captures == [55, 60]
    assert c._retry_error is None
    assert c.last_exception is later
    assert not c.last_update_success
    end = c.plan_health.snapshot()
    assert end["attempts"] - baseline["attempts"] == 2
    assert end["retries"] == baseline["retries"]
    assert end["reason"] == ("unexpected" if newer == "unexpected" else "soc_drift")


async def test_pending_coordinate_hides_numeric_forecasts_even_with_broken_listener(
    setup, hass, monkeypatch, caplog
):
    c = await setup()
    registry = er.async_get(hass)
    forecast_ids = [
        registry.async_get_entity_id("sensor", DOMAIN, f"{c.entry.entry_id}_{key}")
        for key in (
            ENTITY_SOC_FORECAST_CURVE,
            ENTITY_SOC_THRESHOLD,
            ENTITY_GRID_IMPORT_FORECAST,
        )
    ]
    (soc, *_) = forecast_ids
    status_id = hass.states.get(soc).attributes["planning_status_entity"]
    assert all(
        hass.states.get(entity).state != STATE_UNAVAILABLE for entity in forecast_ids
    )
    cause = RuntimeError("broken diagnostic listener")
    diagnostic = Mock(side_effect=cause)
    healthy = Mock()
    stop_broken = c.plan_health.subscribe(diagnostic)
    stop_healthy = c.plan_health.subscribe(healthy)
    calculate = c._planning.async_run
    previous = c._last_planner_recording

    async def work(*args):
        outcome = await calculate(*args)
        transition(c, "reconciling", new_epoch=True)
        return outcome

    try:
        with monkeypatch.context() as patch:
            patch.setattr(c._planning, "async_run", work)
            refresh = Mock()
            patch.setattr(c, "_schedule_replan", refresh)
            await c.async_refresh()
            refresh.assert_called_once()
        assert c.last_update_success
        assert c.data["planning_pending"] == "soc_coordinate_update"
        assert c._last_planner_recording is previous
        for entity in forecast_ids:
            assert hass.states.get(entity).state == STATE_UNAVAILABLE
        status = hass.states.get(status_id)
        assert status.attributes["reason"] == "soc_coordinate"
        assert status.state != STATE_UNAVAILABLE
        diagnostic.assert_called_once()
        healthy.assert_called_once()
        assert "Plan diagnostic subscriber failed" in caplog.text

        transition(c, "tracking")
        await c.async_refresh()
        assert "planning_pending" not in c.data
        assert c.last_update_success
        assert all(
            hass.states.get(entity).state != STATE_UNAVAILABLE
            for entity in forecast_ids
        )
        assert hass.states.get(status_id).state == "valid"
    finally:
        stop_broken()
        stop_healthy()


@pytest.mark.parametrize("reason", ["soc_threshold", "source_change"])
async def test_late_input_loss_rejects_queued_supply_on(
    rig, hass, monkeypatch, freezer, reason
):
    freezer.move_to(CAPTURE)
    c, calls, *_ = rig
    configure(c, hass, 80, sun=8)
    await c.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    revision = c.live_ac.plan_revision
    initial = c.plan_health.snapshot()
    original_plan = c._async_plan
    original_tank = c._update_tank_forecast
    retry_started, resume = asyncio.Event(), asyncio.Event()
    queued = []

    async def hold_retry(phase, config, inputs):
        if queued and phase == "baseline":
            retry_started.set()
            await resume.wait()
        return await original_plan(phase, config, inputs)

    async def change_after_actuation(result, now):
        await original_tank(result, now)
        if queued:
            return
        envelope = c.live_ac.envelope
        assert envelope is not None
        assert c.live_ac.plan_revision == revision + 1
        desired = {"dc24": False, "dc48": True}
        request = capture_supply_request(c, desired, True, now)
        config, inputs, _ = c._last_planner_recording
        assert c.pv_plan_evidence_valid(config, inputs, today_only=True)
        queued.append((desired, envelope, request, config, inputs))
        freezer.tick(1)
        if reason == "source_change":
            await c.async_set_support_manual("dc48", True)
        else:
            hass.states.async_set("sensor.test_soc", "19")

    monkeypatch.setattr(c, "_async_plan", hold_retry)
    monkeypatch.setattr(c, "_update_tank_forecast", change_after_actuation)
    await c.async_refresh()
    try:
        await asyncio.wait_for(retry_started.wait(), timeout=5)
        assert not c.last_update_success
        assert c._last_planner_recording is None
        assert c.live_ac.envelope is None
        assert c.live_ac.plan_revision == revision + 2
        assert c.data["plan_metadata"]["activated_at"] == initial["last_valid_at"]
        rejected = c.plan_health.snapshot()["last_rejection"]
        assert (rejected["reason"], rejected["phase"]) == (reason, "actuation")

        calls.clear()
        ((desired, stale, request, config, inputs),) = queued
        assert c.authority_revoked(inputs)
        assert not c.pv_plan_evidence_valid(config, inputs, today_only=True)
        await execute_coordinated_support(
            c,
            desired,
            True,
            c.build_system_config(),
            dt_util.now(),
            request=request,
            expected_envelope=stale,
        )
        assert (PSU48, True) not in calls
        assert all(entity != LIMIT or value == 0 for entity, value in calls)
    finally:
        resume.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    assert c.last_update_success
    assert c.plan_health.snapshot()["status"] == "valid"
    assert c.authority_revoked(inputs)


async def test_startup_waiting_becomes_valid_on_first_soc_report(setup, hass):
    c = await setup(missing_soc=True)
    waiting = c.plan_health.snapshot()
    assert waiting["status"] == "waiting"
    assert waiting["reason"] == "soc_missing"
    assert waiting["last_valid_at"] is None
    assert waiting["retries"] == 0
    assert c._last_planner_recording is None

    hass.states.async_set("sensor.test_soc", "55")
    await c.async_refresh()
    valid = c.plan_health.snapshot()
    assert valid["status"] == "valid"
    assert valid["recovered_at"] == valid["last_valid_at"]
    assert c.last_update_success


async def test_midnight_without_fresh_pv_data_waits_for_publication(
    setup, hass, monkeypatch, freezer
):
    capture = CAPTURE.replace(hour=23, minute=59)
    boundary = capture + timedelta(minutes=1)
    c = await setup(capture)
    original = c._planning.async_run
    before = c.plan_health.snapshot()

    async def finish_after_midnight(*args):
        result = await original(*args)
        freezer.move_to(boundary)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(c._planning, "async_run", finish_after_midnight)
        await c.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    waiting = c.plan_health.snapshot()
    assert (waiting["status"], waiting["reason"]) == ("waiting", "pv_missing")
    assert at(waiting["rejected_at"]) == boundary
    assert waiting["retries"] == before["retries"]
    assert c._last_planner_recording is None
    assert not c.last_update_success

    hass.states.async_set("sensor.pv_today", "9", {"unit_of_measurement": "kWh"})
    await c.async_refresh()
    assert c.last_update_success
    assert at(c.plan_health.snapshot()["recovered_at"]) == boundary


async def test_reserve_age_limit_rejects_before_the_next_slot(
    rig, hass, monkeypatch, freezer
):
    freezer.move_to(CAPTURE)
    c, *_ = rig
    configure(c, hass, 80)
    original = c._planning.async_run
    finished = []

    async def work(hass, planner, phase, config, inputs, protect):
        result = await original(hass, planner, phase, config, inputs, protect)
        if phase == "reserve":
            assert result.trajectory.reserve_decision is not None
            finished.append(inputs)
            if len(finished) == 1:
                freezer.tick(LIVE_AC_PLAN_MAX_AGE_S)
        return result

    monkeypatch.setattr(c._planning, "async_run", work)
    await c.async_refresh()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(finished) == 2
    assert c._last_planner_recording[1] is finished[1]
    health = c.plan_health.snapshot()
    assert health["status"] == "valid"
    assert health["retries"] == 1
    rejection = health["last_rejection"]
    assert (rejection["reason"], rejection["input"]) == ("plan_expired", "plan_age")
    deadline = CAPTURE + timedelta(seconds=LIVE_AC_PLAN_MAX_AGE_S)
    assert at(rejection["boundary"]) == at(rejection["rejected_at"]) == deadline
    assert at(health["last_valid_at"]) == deadline


async def _refresh_with_inflight_evidence_change(
    c, hass, monkeypatch, change_evidence, reason, source, phase
):
    """Observe the genuine HA failure and the separately scheduled retry."""
    calculate = c._planning.async_run
    tank_forecast = c._update_tank_forecast
    record_forecasts = Mock(wraps=c.learner.record_forecasts)
    monkeypatch.setattr(c.learner, "record_forecasts", record_forecasts)
    original_recording = c._last_planner_recording
    before = c.plan_health.snapshot()
    retry_ready, allow_retry = asyncio.Event(), asyncio.Event()
    captures = []

    async def work(hass, planner, worker_phase, config, inputs, protect):
        captures.append(inputs)
        if len(captures) == 2:
            retry_ready.set()
            await allow_retry.wait()
        result = await calculate(hass, planner, worker_phase, config, inputs, protect)
        if len(captures) == 1 and phase == "calculate":
            await change_evidence()
        return result

    async def finish_tank(*args):
        await tank_forecast(*args)
        if len(captures) == 1:
            await change_evidence()

    monkeypatch.setattr(c._planning, "async_run", work)
    if phase == "actuation":
        monkeypatch.setattr(c, "_update_tank_forecast", finish_tank)

    try:
        await c.async_refresh()
        if reason is not None:
            assert not c.last_update_success
            await asyncio.wait_for(retry_ready.wait(), timeout=5)
            rejected = c.plan_health.snapshot()
            assert (rejected["status"], rejected["reason"], rejected["input"]) == (
                "recalculating",
                reason,
                source,
            )
            assert rejected["last_valid_at"] == before["last_valid_at"]
            assert c._last_planner_recording in (original_recording, None)
            assert record_forecasts.call_count == 0
    finally:
        allow_retry.set()
        await hass.async_block_till_done(wait_background_tasks=True)

    retried = reason is not None
    assert len(captures) == (2 if retried else 1)
    assert c.last_update_success
    assert c._last_planner_recording[1] is captures[-1]
    after = c.plan_health.snapshot()
    assert after["status"] == "valid"
    assert after["attempts"] - before["attempts"] == len(captures)
    assert after["rejections"] - before["rejections"] == int(retried)
    assert after["retries"] - before["retries"] == int(retried)
    assert record_forecasts.call_count == 1
    return captures


@pytest.mark.parametrize(
    ("change", "phase"),
    [
        ("unavailable", "calculate"),
        ("unavailable_changed", "calculate"),
        ("changed", "calculate"),
        ("changed", "actuation"),
        ("equivalent", "calculate"),
    ],
)
async def test_market_price_evidence_is_revalidated_before_plan_acceptance(
    setup, hass, monkeypatch, freezer, change, phase
):
    freezer.move_to(CAPTURE)
    entity = "sensor.f080_market_prices"
    interval_start = CAPTURE.replace(minute=0)

    def publish(state, price):
        hass.states.async_set(
            entity,
            state,
            {
                "data": [
                    {
                        "start_time": (
                            interval_start + timedelta(hours=offset)
                        ).isoformat(),
                        "end_time": (
                            interval_start + timedelta(hours=offset + 1)
                        ).isoformat(),
                        "price_eur_per_mwh": value,
                    }
                    for offset, value in enumerate((120, price))
                ],
                "unit_of_measurement": "EUR/MWh",
            },
        )

    publish("120", 250)
    c = await setup(data={CONF_MARKET_ENTITY: entity})
    initial = c._last_planner_recording[1].market_prices
    assert [price.eur_per_mwh for price in initial] == [120, 250]

    async def change_evidence():
        freezer.tick(2)
        publish(
            STATE_UNAVAILABLE if change.startswith("unavailable") else "121",
            400 if "changed" in change else 250,
        )

    captures = await _refresh_with_inflight_evidence_change(
        c,
        hass,
        monkeypatch,
        change_evidence,
        None if change == "equivalent" else "price_evidence",
        "market_price",
        phase,
    )
    assert captures[0].market_prices == initial
    final_prices = captures[-1].market_prices
    if change.startswith("unavailable"):
        assert not final_prices
    else:
        assert [price.eur_per_mwh for price in final_prices] == [
            120,
            250 if change == "equivalent" else 400,
        ]


@pytest.mark.parametrize("change", ["vacation_switch", "automatic_return", "learned"])
async def test_presence_or_profile_change_discards_inflight_plan(
    setup, hass, monkeypatch, freezer, change
):
    anchor = CAPTURE
    power_entity = "sensor.f080_profile_power"
    data = {}
    if change == "automatic_return":
        anchor -= timedelta(hours=13)
        for entity in OFF:
            hass.states.async_set(entity, "off")
        data.update(PRESENCE_CONFIG)
    if change == "learned":
        data[CONF_AC_LOAD_ENTITY] = power_entity

    c = await setup(anchor, data=data)
    # Isolate the bounded rejection retry from the ordinary presence refresh.
    monkeypatch.setattr(c, "async_request_refresh", AsyncMock())

    async def publish_profile(watts):
        worker = c.learner._working_copy()
        worker.data["source_entities"] = {"ac": [power_entity], "dc": []}
        worker.data["computed_at"] = dt_util.utcnow().isoformat()
        worker.data["profiles"]["ac"] = {
            day: {"p50": [watts] * 24, "p80": [watts] * 24}
            for day in ("weekday", "weekend")
        }
        await c.learner._commit_working_copy(worker)

    if change == "automatic_return":

        async def report(at_time, entity, state):
            freezer.move_to(at_time)
            hass.states.async_set(entity, state)
            await hass.async_block_till_done()

        await report(anchor + timedelta(seconds=1), DOOR, "on")
        await report(anchor + timedelta(seconds=5), DOOR, "off")
        freezer.move_to(CAPTURE - timedelta(minutes=35))
        c.presence._tick(dt_util.utcnow())
        assert c.learner.vacation_active
        await report(CAPTURE - timedelta(seconds=1798), HALL, "on")
        assert c.presence.snapshot()["state"] == "visit"
        freezer.move_to(CAPTURE)
        _set_input_states(hass)
        # Re-arm normal HA refresh deadlines after the 13-hour fixture jump.
        await hass.async_block_till_done()
        await c.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    elif change == "learned":
        await publish_profile(180)
        assert not c.learner.vacation_active
        assert c.learner.profiles_for_planning()["ac"]["weekend"]["p50"][0] == 180

    async def change_evidence():
        freezer.tick(3)
        if change == "vacation_switch":
            entity = er.async_get(hass).async_get_entity_id(
                "switch", DOMAIN, f"{c.entry.entry_id}_vacation_mode"
            )
            await hass.services.async_call(
                "switch", "turn_on", {"entity_id": entity}, blocking=True
            )
            assert c.learner.vacation_active
        elif change == "automatic_return":
            c.presence._tick(dt_util.utcnow())
            assert c.presence.snapshot()["state"] == "home"
            assert not c.learner.vacation_active
        else:
            await publish_profile(350)

    captures = await _refresh_with_inflight_evidence_change(
        c,
        hass,
        monkeypatch,
        change_evidence,
        "profile_evidence",
        "consumption_profile",
        "calculate",
    )
    first, second = [
        candidate.slots[0].ac_wh / candidate.slots[0].duration for candidate in captures
    ]
    if change == "learned":
        assert (first, second) == pytest.approx((180, 350))
    elif change == "vacation_switch":
        assert second < first
    else:
        assert first < second


@pytest.mark.parametrize("change", ["price_lost", "homecoming", "price_unchanged"])
async def test_waiting_load_rechecks_plan_evidence_during_cascade(
    setup, hass, monkeypatch, freezer, change
):
    plug = "switch.waiting_plan_load"
    market = "sensor.f080_waiting_market"
    data = {CONF_LOAD_CONTROL_SWITCH: plug, CONF_LOAD_POWER_W: 300}
    load = ConfigSubentryData(
        data=data,
        subentry_type=SUBENTRY_TYPE_LOAD,
        title="Waiting load",
        unique_id=None,
    )
    hass.states.async_set(plug, "off")
    received = []

    async def handle_on(call):
        received.append(call.data["entity_id"])
        hass.states.async_set(plug, "on", context=call.context)

    hass.services.async_register("homeassistant", "turn_on", handle_on)
    if change == "homecoming":
        anchor = CAPTURE - timedelta(hours=13)
        for entity in OFF:
            hass.states.async_set(entity, "off")
        c = await setup(anchor, data=PRESENCE_CONFIG, loads=[load])
        monkeypatch.setattr(c, "async_request_refresh", AsyncMock())
        for at_time, entity, state in (
            (anchor + timedelta(seconds=1), DOOR, "on"),
            (anchor + timedelta(seconds=5), DOOR, "off"),
            (CAPTURE - timedelta(seconds=1798), HALL, "on"),
        ):
            freezer.move_to(at_time)
            if entity == HALL:
                c.presence._tick(CAPTURE - timedelta(minutes=35))
            hass.states.async_set(entity, state)
            await hass.async_block_till_done()
        assert c.presence.snapshot()["state"] == "visit"
        assert c.learner.vacation_active
        freezer.move_to(CAPTURE)
        _set_input_states(hass)
        await hass.async_block_till_done()
        await c.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    else:
        freezer.move_to(CAPTURE)
        interval = {
            "data": [
                {
                    "start_time": CAPTURE.replace(minute=0).isoformat(),
                    "end_time": (
                        CAPTURE.replace(minute=0) + timedelta(hours=1)
                    ).isoformat(),
                    "price_eur_per_mwh": 120,
                }
            ],
            "unit_of_measurement": "EUR/MWh",
        }
        hass.states.async_set(market, "120", interval)
        c = await setup(data={CONF_MARKET_ENTITY: market}, loads=[load])
        assert c._last_planner_recording[1].market_prices

    load_id = next(iter(c.entry.subentries))
    hass.states.async_set(plug, "off")
    c._last_load_switch.clear()
    c._load_actor_requests.clear()
    c._load_charging_active.clear()
    received.clear()
    held, resume = asyncio.Event(), asyncio.Event()
    real_cascade = c.cascade_manager.async_apply

    async def wait_on_cascade(*args, **kwargs):
        if not held.is_set():
            held.set()
            await resume.wait()
        return await real_cascade(*args, **kwargs)

    monkeypatch.setattr(c.cascade_manager, "async_apply", wait_on_cascade)
    monkeypatch.setattr(c, "_apply_load_switching", AsyncMock())
    before = c.plan_health.snapshot()
    refresh = asyncio.create_task(c.async_refresh())
    try:
        async with asyncio.timeout(5):
            await held.wait()
            config, inputs, _ = c._last_planner_recording
            command = LoadAction(
                load_id,
                dict(c.entry.subentries[load_id].data),
                True,
                False,
                pv_plan=(config, inputs),
            )
            queued = c._execute_load_switching([command])
            freezer.tick(3)
            if change == "homecoming":
                c.presence._tick(dt_util.utcnow())
                assert c.presence.snapshot()["state"] == "home"
                assert not c.learner.vacation_active
            else:
                hass.states.async_set(
                    market,
                    STATE_UNAVAILABLE if change == "price_lost" else "121",
                    interval,
                )
            await queued
            assert received == ([plug] if change == "price_unchanged" else [])
            assert not refresh.done()
    finally:
        resume.set()
        await refresh
        await hass.async_block_till_done(wait_background_tasks=True)
    health = c.plan_health.snapshot()
    assert health["status"] == "valid"
    if change == "price_unchanged":
        assert health["attempts"] - before["attempts"] == 1
        assert health["retries"] == before["retries"]
    else:
        assert health["attempts"] - before["attempts"] == 2
        assert health["retries"] - before["retries"] == 1
        assert health["last_rejection"]["reason"] == (
            "profile_evidence" if change == "homecoming" else "price_evidence"
        )
        assert health["last_rejection"]["phase"] == "actuation"
