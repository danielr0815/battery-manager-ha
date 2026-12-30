"""Fresh, independent evidence can outlive losses of *grid margin* only."""

from types import SimpleNamespace

import pytest
from homeassistant.util import dt as dt_util
from test_psu_net_discharge import (
    _DAY_INPUTS,
    _PCC,
    _POWER,
    _PSU48,
    _PV,
    _SETPOINT,
    _UNITS,
    _bind_grid_observation,
    _report,
    _set,
)
from test_psu_net_discharge import runtime as runtime

from custom_components.battery_manager.core.model import SupportParams
from custom_components.battery_manager.soc_outlook import AC
from custom_components.battery_manager.supply_forecast import read_supply_evidence

_METER = "sensor.intake"
_SUPPORT = SupportParams(native48_base_w=35, psu48_max_power_w=57, psu48_eta=0.89)


@pytest.fixture
async def measurement(runtime, hass, freezer, monkeypatch):
    monkeypatch.setitem(_UNITS, _METER, "W")
    runtime.owner.voltage_gate = runtime
    runtime.owner._house_soc_stale = None
    runtime.owner._read_float = lambda entity: float(hass.states.get(entity).state)
    _bind_grid_observation(runtime, freezer, **{AC: _METER})
    outlook = runtime.outlook
    inputs = SimpleNamespace(
        start_soc_percent=69,
        soc_coordinate=runtime.coordinate_snapshot(dt_util.utcnow()),
        slots=[SimpleNamespace(start=dt_util.utcnow(), duration=24)],
        supply_estimate=None,
        psu48_supply=None,
    )

    async def reports(n=1, *, grid=38, watts=4, pv=0, ac=45, seconds=30, skip=()):
        for _ in range(n):
            await _report(
                hass,
                freezer,
                seconds=seconds,
                watts=watts,
                skip=skip,
                **(_DAY_INPUTS | {_METER: ac, _PCC: grid, _SETPOINT: 0, _PV: pv}),
            )

    def capture():
        return outlook.capture(inputs, _SUPPORT, dt_util.utcnow())

    return SimpleNamespace(
        report=reports, capture=capture, outlook=outlook, inputs=inputs
    )


@pytest.mark.parametrize("pv", [0, 100])
async def test_fluctuating_margin_needs_independent_source(measurement, runtime, pv):
    m = measurement
    for i in range(60):
        await m.report(grid=38 if i % 2 else 67, pv=pv)
    assert m.capture() is None
    assert m.outlook.detail["remaining_seconds"] == 30
    await m.report(grid=50, pv=pv)
    estimate = m.capture()
    assert m.outlook.detail["observed_seconds"] == 1800
    assert m.outlook.detail["grid_seconds"] == 0
    if pv:
        assert estimate is None
        assert m.outlook.reason == "grid_margin"
        assert not m.outlook.learning.windows
    else:
        assert estimate.kind == "reference"
        assert estimate.reference_w == 35
        assert estimate.power_w == 0
        assert m.outlook.detail["charge_w"] == 4
        assert m.outlook.detail["basis"] == "measured_zero_pv"
        assert len(m.outlook.learning.windows) == 1
    assert read_supply_evidence(runtime.owner, m.inputs, dt_util.utcnow())[0] is None
    await m.report(2, grid=50.01, pv=pv)
    m.capture()
    assert m.outlook.detail["grid_seconds"] == 30


async def test_reference_is_distinct_versioned_and_bound_to_configuration(
    measurement, runtime
):
    m = measurement
    await m.report(61, watts=-2)
    assert m.capture().reference_w == 33
    payload = runtime.export()
    runtime.restore(payload)
    assert m.capture() is None
    runtime.start_observing()
    await m.report(60, pv=100)
    assert m.capture() is None
    await m.report(pv=100)
    estimated = m.capture()
    assert estimated.reference_w == 33
    assert estimated.power_w == 2
    assert m.outlook.detail["basis"] == "reference"
    assert len(m.outlook.learning.windows) == 1
    runtime.owner.raw_config["battery_capacity_wh"] += 1
    assert m.capture() is None
    assert not m.outlook.learning.windows
    m.outlook.learning.restore({**payload["outlook_learning"], "version": 2})
    assert not m.outlook.learning.windows


async def test_darkness_and_no_pv_meter(measurement, freezer, runtime):
    m = measurement
    runtime.owner.raw_config.pop("operation_pv_power_entity")
    freezer.move_to("2026-11-19T00:00:00Z")
    runtime.start_observing()
    m.inputs.slots[0].start = dt_util.utcnow()
    await m.report(61)
    assert m.capture().reference_w == 35
    assert m.outlook.detail["basis"] == "darkness"


async def test_short_gap_excludes_whole_unclosed_interval_and_cannot_teach(
    measurement, hass, freezer, runtime
):
    m = measurement
    await m.report(60)
    owner = runtime.owner
    updates = []
    owner.data = {
        "soc_outlook": {"status": "estimated", "basis": "measured_zero_pv", "ac_w": 45}
    }
    owner.async_update_listeners = lambda: updates.append(True)
    freezer.tick(3)
    _set(hass, _METER, "unavailable")
    await hass.async_block_till_done()
    assert updates == [True]
    assert owner.data["soc_outlook"]["last_channel"] == _METER
    assert m.capture() is None
    await m.report(seconds=2)
    assert m.capture() is None
    assert m.outlook.detail["gap_seconds"] == 2
    assert m.outlook.detail["excluded_seconds"] == 5
    await m.report()
    assert m.capture().observed_seconds == 1800
    assert m.outlook.detail["ac_w"] == 45
    assert not m.outlook.learning.windows
    await m.report(60)
    assert m.capture().power_w == 0
    assert len(m.outlook.learning.windows) == 1


@pytest.mark.parametrize(
    "fault", ["age", "duration", "relay", "step", "battery", "budget"]
)
async def test_gap_cannot_heal_real_loss_or_noncomparable_samples(
    measurement, hass, freezer, fault
):
    m = measurement
    await m.report(2)
    if fault == "budget":
        for _ in range(2):
            freezer.tick(1)
            _set(hass, _METER, "unavailable")
            await hass.async_block_till_done()
            await m.report(seconds=2)
    freezer.tick(29 if fault == "age" else 1)
    _set(hass, _METER, "unavailable")
    await hass.async_block_till_done()
    if fault == "relay":
        _set(hass, _PSU48, "off")
        _set(hass, _PSU48, "on")
        await hass.async_block_till_done()
    await m.report(
        seconds=2.01 if fault == "duration" else 2,
        ac=47 if fault == "step" else 45,
        watts=2 if fault == "battery" else 4,
    )
    assert not m.outlook.gaps
    assert m.capture() is None
    assert (
        m.outlook.last_issue
        == {
            "age": "timeout",
            "duration": "gap_limit",
            "relay": None,
            "step": "gap_change",
            "battery": "gap_change",
            "budget": "gap_limit",
        }[fault]
    )


async def test_first_expired_or_invalid_channel_identified(measurement, hass, freezer):
    m = measurement
    await m.report()
    await m.report(seconds=30, skip=(_METER,))
    await m.report(seconds=0.01)
    assert m.outlook.last_channel == _METER
    assert m.outlook.last_issue == "timeout"
    assert m.outlook.age_seconds == 30.01
    await m.report(seconds=1)
    freezer.tick(1)
    _set(hass, _POWER, 0, unit_of_measurement="kWh")
    await hass.async_block_till_done()
    assert m.outlook.last_channel == _POWER
    assert m.outlook.last_issue == "unit"
    await m.report(seconds=1)
    await m.report(watts=15.01)
    assert m.outlook.last_channel is None
    assert m.outlook.last_issue is None


async def test_high_grid_to_independent_reference_rechecks_in_flight(
    measurement, runtime
):
    m = measurement
    await m.report(61, grid=67)
    m.inputs.supply_estimate = m.capture()
    assert m.inputs.supply_estimate.kind == "estimate"
    await m.report()
    result = SimpleNamespace(
        estimated_trajectory=None, estimate_stop="plan_end", estimate_until=None
    )

    def publish():
        return m.outlook.publish(m.inputs, result, _SUPPORT, dt_util.utcnow())

    assert publish()["reason"] == "changed"
    m.inputs.supply_estimate = m.capture()
    assert m.inputs.supply_estimate.kind == "reference"
    result.estimated_trajectory = SimpleNamespace(
        min_soc_percent=69, flows=[SimpleNamespace(soc_end_percent=69)]
    )
    result.estimate_end_soc = 69
    result.estimate_until = dt_util.utcnow().timestamp() + 3600
    published = publish()
    assert published["status"] == "estimated"
    assert published["soc"] == [69, 69]
    runtime.owner.data = {"soc_outlook": published}
    runtime.owner.async_update_listeners = lambda: None
    await m.report(pv=80)
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    await m.report(pv=80, ac=5)
    assert m.capture() is None


@pytest.mark.parametrize("failure", ["missing", "stale", "mixed"])
async def test_optional_pv_never_blocks_grid_proof_or_teaches_false_reference(
    measurement, failure
):
    m = measurement
    await m.report(
        30,
        grid=70,
        pv=100 if failure == "mixed" else 0,
        skip=(_PV,) if failure == "missing" else (),
    )
    await m.report(31, grid=70, skip=(_PV,) if failure != "mixed" else ())
    estimate = m.capture()
    assert estimate.kind == "estimate"
    assert m.outlook.detail["basis"] == "grid_import"
    assert not m.outlook.learning.windows
    await m.report(grid=38, pv=100)
    assert m.capture() is None
    assert m.outlook.reason == "grid_margin"
    assert m.outlook.detail["observed_seconds"] == 1830


@pytest.mark.parametrize("fault", ["voltage", "soc", "ac", "timeout", "unit"])
async def test_live_source_and_comparison_range_withdraw_without_another_plan(
    measurement, runtime, hass, freezer, fault
):
    m = measurement
    await m.report(61)
    m.inputs.supply_estimate = m.capture()
    if fault in ("voltage", "soc", "ac"):
        await m.report(pv=50)
        m.inputs.supply_estimate = m.capture()
        assert m.outlook.detail["basis"] == "reference"
    now = dt_util.utcnow()
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(min_soc_percent=69, flows=[]),
        estimate_stop="plan_end",
        estimate_until=now.timestamp() + 3600,
        estimate_end_soc=69,
    )
    runtime.owner.data = {
        "soc_outlook": m.outlook.publish(m.inputs, result, _SUPPORT, now)
    }
    assert runtime.owner.data["soc_outlook"]["status"] == "estimated"
    updates = []
    runtime.owner.async_update_listeners = lambda: updates.append(True)
    if fault == "timeout":
        await m.report(2, seconds=16, skip=(_PV,))
    else:
        freezer.tick(1)
        if fault == "voltage":
            _set(hass, "sensor.battery_voltage", 49.39)
        elif fault == "soc":
            _set(hass, "sensor.battery_soc", 70)
        elif fault == "ac":
            _set(hass, _METER, 39)
        else:
            _set(hass, _PV, 0, unit_of_measurement="kWh")
        await hass.async_block_till_done()
    assert updates == [True]
    reverted = runtime.owner.data["soc_outlook"]
    assert reverted["status"] == "unavailable"
    if fault in ("timeout", "unit"):
        assert reverted["last_channel"] == _PV
        assert reverted["last_issue"] == fault


async def test_no_unversioned_reference_or_standby_credit(measurement):
    m = measurement
    await m.report(61)
    assert m.capture().reference_w == 35
    legacy = m.outlook.learning.export()
    legacy.pop("version")
    assert len(legacy["windows"]) == 1
    m.outlook.learning.restore(legacy)
    assert not m.outlook.learning.windows
    await m.report(pv=15)
    assert m.capture() is None
    await m.report(62, ac=5)
    assert m.capture() is None
    assert m.outlook.reason == "power_budget"
    assert not m.outlook.learning.windows


async def test_mixed_flow_has_separate_means_but_cannot_teach(measurement):
    m = measurement
    await m.report(30, watts=-2)
    await m.report(31, watts=2)
    assert m.capture().power_w == 1
    assert m.outlook.detail["charge_w"] == 1
    assert not m.outlook.learning.windows


async def test_recovery_before_next_battery_report_still_requires_comparison(
    measurement, hass, freezer
):
    m = measurement
    await m.report(2)
    for ac in ("unavailable", 45):
        freezer.tick(1)
        _set(hass, _METER, ac)
        await hass.async_block_till_done()
    await m.report(seconds=1, watts=-2)
    assert m.outlook.last_issue == "gap_change"
    assert not m.outlook.gaps
    result = SimpleNamespace(estimated_trajectory=None)
    diagnostic = m.outlook.publish(m.inputs, result, _SUPPORT, dt_util.utcnow())
    assert diagnostic["interruptions"][-1]["last_channel"] == _POWER
    assert diagnostic["interruptions"][0]["last_channel"] == _METER


@pytest.mark.parametrize(("observed", "changed"), [(45, 36), (40, 38)])
async def test_live_intake_must_fit_both_reference_and_credited_delivery(
    measurement, runtime, observed, changed
):
    m = measurement
    await m.report(61, ac=observed)
    assert m.capture().reference_w == 35
    await m.report(61, pv=100, ac=40)
    m.inputs.supply_estimate = m.capture()
    now = dt_util.utcnow()
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(min_soc_percent=69, flows=[]),
        estimate_stop="plan_end",
        estimate_until=now.timestamp() + 3600,
        estimate_end_soc=69,
    )
    published = m.outlook.publish(m.inputs, result, _SUPPORT, now)
    assert published["basis"] == "reference"
    assert published["reference_w"] == 35
    assert published["reference_min_ac_w"] == max(
        observed - 5, 34.75 / _SUPPORT.psu48_eta
    )
    runtime.owner.data = {"soc_outlook": published}
    runtime.owner.async_update_listeners = lambda: None
    await m.report(pv=100, ac=changed)
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert runtime.owner.data["soc_outlook"]["reason"] == "ac_change"


@pytest.mark.parametrize(
    "fault", ["missing_before", "changed", "missing_after", "second_gap"]
)
async def test_gap_requires_unchanged_pv_before_and_after(
    measurement, hass, freezer, fault
):
    m = measurement
    await m.report(2, skip=(_PV,) if fault == "missing_before" else ())
    for ac in ("unavailable", 45):
        freezer.tick(1)
        _set(hass, _METER, ac)
        await hass.async_block_till_done()
    freezer.tick(1)
    if fault == "second_gap":
        _set(hass, _METER, "unavailable")
    else:
        _set(hass, _PV, "unavailable" if fault == "missing_after" else 10)
    await hass.async_block_till_done()
    assert m.outlook.start_at is None
    assert not m.outlook.gaps
    assert m.capture() is None


@pytest.mark.parametrize(
    ("month", "meter", "ac", "expected"),
    [
        (12, False, 61, True),
        (6, False, 61, False),
        (12, True, 61, False),
        (12, False, 38, False),
    ],
)
async def test_temporary_return_without_pv_meter(
    measurement, freezer, runtime, hass, month, meter, ac, expected
):
    m = measurement
    if not meter:
        runtime.owner.raw_config.pop("operation_pv_power_entity")
    hass.config.latitude = 52.5
    hass.config.longitude = 13.4
    freezer.move_to(f"2027-{month:02}-16T15:59:30Z")
    runtime.start_observing()
    m.inputs.slots[0].start = dt_util.utcnow()
    await m.report(61, grid=67, ac=ac, pv=80)
    estimate = m.capture()
    assert estimate.kind == "estimate"
    assert (estimate.return_evidence is not None) is expected
    if expected:
        assert m.outlook.detail["return_candidate"] == "twilight"
        assert estimate.return_evidence.delivery_w == 35
    assert not m.outlook.learning.windows


@pytest.mark.parametrize("already_published", [True, False])
async def test_return_requires_fresh_basis_even_on_grid_import(
    measurement, runtime, already_published
):
    m = measurement
    await m.report(61, grid=67)
    m.inputs.supply_estimate = m.capture()
    evidence = m.inputs.supply_estimate.return_evidence
    assert (evidence.soc_percent, evidence.voltage_v, evidence.delivery_w) == (
        69,
        49.5,
        35,
    )
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(
            return_support_used=True, min_soc_percent=69, flows=[]
        ),
        estimate_stop="plan_end",
        estimate_until=dt_util.utcnow().timestamp() + 3600,
        estimate_end_soc=69,
    )

    def publish():
        return m.outlook.publish(m.inputs, result, _SUPPORT, dt_util.utcnow())

    published = publish()
    assert published["return_basis"] == "measured_zero_pv"
    assert published["basis"] == "grid_import"
    runtime.owner.data = {"soc_outlook": published} if already_published else {}
    runtime.owner.async_update_listeners = lambda: None
    m.outlook.learning.windows.clear()
    await m.report(grid=67, pv=80)
    if already_published:
        assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
        return
    assert publish()["reason"] == "changed"
    result.estimated_trajectory.return_support_used = False
    assert publish()["status"] == "estimated"


async def test_restart_uses_existing_reference_until_full_window(measurement, runtime):
    m = measurement
    await m.report(61, watts=-2)
    assert m.capture().reference_w == 33
    history = runtime.export()
    runtime.restore(history)
    runtime.start_observing()

    await m.report(20, grid=67, watts=-1)
    await m.report(seconds=29, grid=67, watts=-1)
    assert m.capture() is None
    assert m.outlook.detail["observed_seconds"] == 599
    await m.report(seconds=1, grid=67, watts=-4)
    provisional = m.inputs.supply_estimate = m.capture()
    assert provisional.provisional and provisional.kind == "reference"
    assert provisional.observed_seconds == 600
    assert provisional.reference_w == provisional.return_evidence.delivery_w == 33
    assert provisional.power_w == 2
    assert m.outlook.detail["rest_w"] == 1
    assert m.outlook.detail["remaining_seconds"] == 1200
    assert read_supply_evidence(runtime.owner, m.inputs, dt_util.utcnow())[0] is None
    assert runtime.export()["outlook_learning"] == history["outlook_learning"]

    await m.report(39, grid=67, watts=-4)
    await m.report(seconds=29, grid=67, watts=-4)
    m.inputs.supply_estimate = m.capture()
    assert m.inputs.supply_estimate.provisional
    assert m.inputs.supply_estimate.observed_seconds == 1799
    assert runtime.export()["outlook_learning"] == history["outlook_learning"]
    await m.report(seconds=1, grid=67, watts=-4)
    regular = m.capture()
    assert regular.observed_seconds == 1800
    assert not regular.provisional and regular.kind == "estimate"
    # Both pre- and post-startup samples contribute to the first half hour.
    assert regular.power_w == 3
    assert [w.draw_w for w in m.outlook.learning.windows] == [2, 3]
    await m.report(seconds=1, grid=67, watts=-4)
    assert (
        m.outlook.publish(
            m.inputs,
            SimpleNamespace(estimated_trajectory=None),
            _SUPPORT,
            dt_util.utcnow(),
        )["reason"]
        == "changed"
    )


@pytest.mark.parametrize(
    "fault",
    ["absent", "binding", "low_margin", "standby", "mismatch", "mixed", "gap", "spike"],
)
async def test_startup_needs_continuous_grid_and_stable_reference(
    measurement, runtime, hass, freezer, fault
):
    m = measurement
    if fault != "absent":
        await m.report(61)
        assert m.capture().reference_w == 35
        runtime.restore(runtime.export())
        runtime.start_observing()
    if fault == "binding":
        runtime.owner.raw_config["battery_charge_efficiency"] = 0.9
    ac = {"standby": 5, "mismatch": 51, "spike": 48}.get(fault, 45)
    await m.report(10, grid=50 if fault == "low_margin" else 70, ac=ac)
    if fault == "spike":
        await m.report(grid=70, ac=51)
    if fault == "gap":
        for state in ("unavailable", ac):
            freezer.tick(1)
            _set(hass, _METER, state)
            await hass.async_block_till_done()
        await m.report(seconds=1, grid=70)
    await m.report(12, grid=70, ac=ac, watts=-2 if fault == "mixed" else 4)
    assert m.capture() is None
    assert m.outlook.detail["observed_seconds"] >= 600
    assert m.outlook.reason == "warming"
    assert len(m.outlook.learning.windows) == (
        0 if fault in ("absent", "binding") else 1
    )


@pytest.mark.parametrize("loss", ["margin", "meter", "relay", "draw"])
async def test_provisional_reference_withdraws_on_loss(
    measurement, runtime, hass, freezer, loss
):
    m = measurement
    await m.report(61)
    assert m.capture().reference_w == 35
    runtime.restore(runtime.export())
    runtime.start_observing()
    await m.report(21, grid=70, pv=100)
    m.inputs.supply_estimate = m.capture()
    now = dt_util.utcnow()
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(min_soc_percent=69, flows=[]),
        estimate_stop="plan_end",
        estimate_until=now.timestamp() + 3600,
        estimate_end_soc=69,
    )
    published = m.outlook.publish(m.inputs, result, _SUPPORT, now)
    assert published["status"] == "estimated" and published["provisional"]
    assert published["basis"] == "reference"
    runtime.owner.data = {"soc_outlook": published}
    runtime.owner.async_update_listeners = lambda: None
    freezer.tick(1)
    entity, value = {
        "margin": (_PCC, 50),
        "meter": (_METER, "unavailable"),
        "relay": (_PSU48, "off"),
        "draw": (_POWER, -10),
    }[loss]
    _set(hass, entity, value)
    await hass.async_block_till_done()
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert m.capture() is None


@pytest.mark.parametrize("intake", [45, 37])
async def test_margin_dip_during_planning_rechecks_actual_delivery(
    measurement, runtime, intake
):
    """The solver may finish between a short dip and the next grid report."""
    m = measurement
    await m.report(61, grid=110, pv=85, watts=0)
    m.inputs.supply_estimate = m.capture()
    assert m.inputs.supply_estimate.kind == "estimate"
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(
            min_soc_percent=69, flows=[SimpleNamespace(soc_end_percent=69)]
        ),
        estimate_stop="forecast_ends",
        estimate_until=dt_util.utcnow().timestamp() + 3600,
        estimate_end_soc=69,
    )
    await m.report(grid=46, pv=85, watts=0, seconds=1)
    await m.report(grid=46, pv=85, watts=0, ac=intake, seconds=1)
    published = m.outlook.publish(m.inputs, result, _SUPPORT, dt_util.utcnow())
    assert published["uncertainty_reason"] == "grid_dip"
    assert published["grid_seconds"] == 0
    assert published["grid_import_w"] == 46
    assert read_supply_evidence(runtime.owner, m.inputs, dt_util.utcnow())[0] is None
    if intake == 37:
        # 37 W AC cannot account for 35 W DC at the configured efficiency.
        assert published["status"] == "unavailable"
        assert published["reason"] == "changed"
        return
    assert published["status"] == "estimated"
    assert published["soc"] == [69, 69]
    runtime.owner.data = {"soc_outlook": published}
    runtime.owner.async_update_listeners = lambda: None
    await m.report(grid=46, pv=85, watts=0, ac=37, seconds=1)
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert runtime.owner.data["soc_outlook"]["last_stop"] == "ac_change"


async def test_late_meter_then_unavailable_cannot_exclude_the_same_interval_twice(
    measurement, hass, freezer
):
    m = measurement
    await m.report(61, grid=110, watts=0)
    assert m.capture().power_w == 0
    await m.report(seconds=20, grid=110, watts=0, skip=(_METER,))
    await m.report(seconds=11, grid=110, watts=0, skip=(_METER,))
    assert m.capture().power_w == 0
    assert m.outlook.detail["uncertainty_reason"] == "ac_gap"
    freezer.tick(0.1)
    _set(hass, _METER, "unavailable")
    await hass.async_block_till_done()
    freezer.tick(1)
    _set(hass, _METER, 45)
    await hass.async_block_till_done()
    await m.report(seconds=1, grid=110, watts=0)
    assert m.capture() is None
    assert m.outlook.last_issue == "unavailable"
    assert not m.outlook.gaps


@pytest.mark.parametrize(("draw", "overlap"), [(-35, False), (-80, False), (-70, True)])
async def test_discharge_ending_before_meter_timeout_is_not_erased(
    measurement, draw, overlap, hass, freezer
):
    m = measurement
    await m.report(61, grid=110, watts=0)
    assert m.capture().power_w == 0
    # The battery has recovered before the missing AC report is noticed.
    await m.report(seconds=5, grid=110, watts=draw, skip=(_METER,))
    if overlap:
        # The last reported battery value still applied at the AC boundary.
        freezer.tick(1)
        _set(hass, _METER, 45)
        await hass.async_block_till_done()
    await m.report(seconds=15, grid=110, watts=0, skip=(_METER,))
    await m.report(seconds=11, grid=110, watts=0, skip=(_METER,))
    await m.report(seconds=9, grid=110, watts=0)
    assert m.capture() is None
    assert not m.outlook.gaps


async def test_partial_then_full_loss_revokes_display_before_replanning(
    measurement, runtime
):
    m = measurement
    await m.report(61, grid=110, watts=0)
    assert m.capture().power_w == 0
    runtime.owner.data = {
        "soc_outlook": {"status": "estimated", "basis": "grid_import"}
    }
    runtime.owner.async_update_listeners = lambda: None
    await m.report(seconds=1, grid=110, watts=-6, skip=(_METER,))
    await m.report(seconds=1, grid=110, watts=-35, skip=(_METER,))
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert m.capture() is None


async def test_explicit_meter_outage_cannot_hide_a_completed_battery_pulse(
    measurement, hass, freezer
):
    m = measurement
    await m.report(61, grid=110, watts=0, pv=0)
    assert m.capture().power_w == 0
    await m.report(seconds=1, grid=110, watts=-70, skip=(_METER,))
    await m.report(seconds=19, grid=110, watts=0, skip=(_METER,))
    freezer.tick(1)
    _set(hass, _METER, "unavailable")
    await hass.async_block_till_done()
    await m.report(seconds=1, grid=110, watts=0)
    await m.report(seconds=10, grid=110, watts=0)
    # Even an independent zero-PV witness cannot erase 19 s of actual draw.
    assert m.capture() is None
    assert not m.outlook.gaps


@pytest.mark.parametrize("event", ["grid_dip", "charge_pulse"])
async def test_uncertainty_expires_at_the_common_measurement_endpoint(
    measurement, event
):
    m = measurement
    pv = 100 if event == "grid_dip" else 0
    steady = {"grid": 110, "pv": pv, "watts": 0}
    await m.report(61, **steady)
    assert m.capture().power_w == 0
    learned = tuple(m.outlook.learning.windows)
    disturbance = {"grid": 46} if event == "grid_dip" else {"watts": 20}
    await m.report(seconds=10, **(steady | disturbance))
    await m.report(seconds=5, **steady)
    await m.report(59, **steady)
    await m.report(seconds=15, **steady)
    # Wall time now reaches 1815 s, the meter only covers through 1800 s.
    await m.report(seconds=15, skip=(_METER,), **steady)
    assert m.capture().power_w == 0
    assert m.outlook.detail["uncertainty_reason"] == event
    assert tuple(m.outlook.learning.windows) == learned
    await m.report(seconds=1, **steady)
    assert m.capture().power_w == 0
    assert not m.outlook.detail["uncertain"]
    if pv == 0:
        assert len(m.outlook.learning.windows) > len(learned)


async def test_explicit_unavailability_ends_grid_continuation_even_if_ac_returns_first(
    measurement, hass, freezer
):
    m = measurement
    steady = {"grid": 110, "pv": 100, "watts": 0}
    await m.report(61, **steady)
    assert m.capture().power_w == 0
    await m.report(seconds=1, **(steady | {"grid": 46}))
    await m.report(seconds=2, **steady)
    assert m.capture().reference_w == 35
    freezer.tick(1)
    _set(hass, _METER, "unavailable")
    await hass.async_block_till_done()
    freezer.tick(1)
    _set(hass, _METER, 45)
    await hass.async_block_till_done()
    await m.report(seconds=1, **steady)
    assert m.capture() is None
    await m.report(seconds=1, **(steady | {"grid": 46}))
    assert m.capture() is None


@pytest.mark.parametrize("event", ["grid", "sustained", "range", "solar", "meter"])
async def test_low_draw_needs_independent_proof_and_revokes_between_plans(
    measurement, runtime, event
):
    """A continuous five-watt residual cannot qualify via pulse tolerance alone."""
    m = measurement
    await m.report(60, watts=-5, grid=110)
    assert m.capture() is None
    await m.report(watts=-5, grid=110)
    estimate = m.capture()
    assert estimate is not None, m.outlook.detail
    assert estimate.low_draw and estimate.power_w == 5
    assert estimate.return_evidence is None
    assert not m.outlook.learning.windows
    m.inputs.supply_estimate = estimate
    now = dt_util.utcnow()
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(
            min_soc_percent=68, flows=[SimpleNamespace(soc_end_percent=68)]
        ),
        estimate_until=now.timestamp() + 3600,
        estimate_end_soc=68,
        estimate_stop="forecast_ends",
    )
    runtime.owner.data = {
        "soc_outlook": m.outlook.publish(m.inputs, result, _SUPPORT, now)
    }
    assert runtime.owner.data["soc_outlook"]["status"] == "estimated"
    updates = []
    runtime.owner.async_update_listeners = lambda: updates.append(True)
    if event == "sustained":
        await m.report(2, watts=-6, grid=110, seconds=17)
        await m.report(watts=-6, grid=110, seconds=14)
    else:
        await m.report(
            seconds=1,
            watts=-10 if event == "range" else -5,
            grid=50 if event == "grid" else 110,
            ac=30 if event == "meter" else 45,
            pv=1 if event == "solar" else 0,
        )
    assert updates == [True]
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert m.capture() is None
    assert not m.outlook.learning.windows


@pytest.mark.parametrize(
    ("watts", "grid", "pv", "ac", "issue"),
    [
        (-5, 50, 0, 42, "draw_unconfirmed"),
        (-5, 80, 1, 42, "draw_unconfirmed"),
        (-5, 80, 0, 30, "ac_insufficient"),
        (-5, 80, 0, 70, "ac_limit"),
        (-9, 80, 0, 42, "draw_excess"),
    ],
)
async def test_low_draw_rejection_keeps_the_budget_diagnostic(
    measurement, watts, grid, pv, ac, issue
):
    m = measurement
    for i in range(61):
        await m.report(
            watts=0 if watts == -9 and not i % 2 else watts, grid=grid, pv=pv, ac=ac
        )
    assert m.capture() is None
    assert m.outlook.last_issue == issue
    await m.report(watts=-4, grid=110, ac=42)
    assert m.capture() is None
    assert m.outlook.reason == "warming"
    assert m.outlook.last_stop == "power_budget"
    budget = m.outlook.last_budget
    assert budget["ac_w"] == ac
    assert budget["modeled_dc_w"] == pytest.approx(ac * 0.89)
    assert budget["cap_w"] == 57
    assert not m.outlook.learning.windows


async def test_low_draw_waits_for_last_independent_report_and_rechecks_at_publication(
    measurement, runtime, monkeypatch
):
    """Arrival order cannot throw away the earlier AC window or renew stale proof."""
    m = measurement
    await m.report(61, watts=-5, grid=110)
    net = runtime.net_discharge_diagnostic(dt_util.utcnow())
    assert net["net_discharge_w"] == 5
    with monkeypatch.context() as patch:
        patch.setattr(
            runtime,
            "net_discharge_diagnostic",
            lambda now: {
                "reason": "net_episode_too_short",
                "observed_seconds": 1777.03,
            },
        )
        assert m.capture() is None
        assert m.outlook.detail["remaining_seconds"] == pytest.approx(22.97)
    await m.report(seconds=23, watts=-5, grid=110)
    m.inputs.supply_estimate = m.capture()
    assert m.inputs.supply_estimate.low_draw
    assert m.inputs.supply_estimate.observed_seconds == 1823
    with monkeypatch.context() as patch:
        patch.setattr(
            runtime,
            "net_discharge_diagnostic",
            lambda now: {**net, "net_discharge_w": 5.01},
        )
        result = SimpleNamespace(estimated_trajectory=None)
        published = m.outlook.publish(m.inputs, result, _SUPPORT, dt_util.utcnow())
        assert published["status"] == "unavailable"
        assert published["last_issue"] == "draw_unconfirmed"


@pytest.mark.parametrize(
    "event", ["standby", "pulse", "late_pv", "valid_pulse", "new_plan"]
)
async def test_low_draw_standby_and_closed_pulse_recheck_the_active_proof(
    measurement, runtime, hass, event
):
    """AC standby and conservative terminal energy each revoke independently."""
    m = measurement
    standby = event == "standby"
    ac = 6 if standby else 45
    watts = -4.5 if event == "valid_pulse" else -5
    support = (
        SupportParams(native48_base_w=9, psu48_max_power_w=57, psu48_eta=0.89)
        if standby
        else _SUPPORT
    )
    await m.report(61, watts=watts, ac=ac, grid=110)
    now = dt_util.utcnow()
    estimate = m.outlook.capture(m.inputs, support, now)
    assert estimate.low_draw
    m.inputs.supply_estimate = estimate
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(
            min_soc_percent=68, flows=[SimpleNamespace(soc_end_percent=68)]
        ),
        estimate_until=now.timestamp() + 3600,
        estimate_end_soc=68,
        estimate_stop="forecast_ends",
    )
    published = m.outlook.publish(m.inputs, result, support, now)
    assert published["status"] == "estimated"
    runtime.owner.data = {"soc_outlook": published}
    updates = []
    runtime.owner.async_update_listeners = lambda: updates.append(True)
    if standby:
        assert published["reference_min_ac_w"] < 5
        await m.report(seconds=1, watts=-5, grid=110, ac=5)
    else:
        await m.report(seconds=10, watts=-9, grid=110)
        assert not updates
        staggered = event in ("late_pv", "new_plan")
        await m.report(
            seconds=20, watts=watts, grid=110, skip=(_PV,) if staggered else ()
        )
        if staggered:
            assert not updates
            if event == "new_plan":
                replacement = {"status": "estimated", "basis": "grid_import"}
                runtime.owner.data["soc_outlook"] = replacement
            _set(hass, _PV, 0)
            await hass.async_block_till_done()
            if event == "new_plan":
                assert runtime.owner.data["soc_outlook"] is replacement
                assert not updates
                return
        if event == "valid_pulse":
            assert not updates
            assert runtime.owner.data["soc_outlook"] is published
            assert m.capture().power_w == pytest.approx((1800 * 4.5 + 30 * 9) / 1830)
            return
    assert updates == [True]
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert runtime.owner.data["soc_outlook"]["reason"] == (
        "ac_change" if standby else "power_budget"
    )
    assert m.outlook.capture(m.inputs, support, dt_util.utcnow()) is None
    # The independent operating observation still exists for the next plan.
    strict = runtime.net_discharge_diagnostic(dt_util.utcnow())
    assert strict["net_discharge_w"] == pytest.approx(
        5 if standby else (1800 * 5 + 30 * 9) / 1830
    )


@pytest.mark.parametrize("watts", [-5, -5.01])
async def test_low_draw_excess_selects_its_own_open_pulse_limit(
    measurement, runtime, watts
):
    m = measurement
    for i in range(180):
        await m.report(seconds=10, watts=-9 if i % 9 == 4 else -2, grid=110)
    await m.report(seconds=10, watts=watts, grid=110)
    assert m.outlook.window.sustained_at is None
    assert (
        runtime.net_discharge_diagnostic(dt_util.utcnow())["net_discharge_w"] == -watts
    )
    estimate = m.capture()
    if watts == -5:
        assert estimate.low_draw and estimate.power_w == 5
        assert m.outlook.detail["excess_wh"] == pytest.approx(0.278)
        assert m.outlook.detail["low_draw_excess_wh"] == pytest.approx(0.222)
    else:
        assert estimate is None
        assert m.outlook.reason == "pulse"
    assert not m.outlook.learning.windows


@pytest.mark.parametrize("seconds", [25, 28])
async def test_low_draw_closed_pulse_checks_rolling_energy_without_trimming(
    measurement, runtime, seconds
):
    """The strict episode mean stays valid on both sides of the 0.25 Wh limit."""
    m = measurement
    for i in range(181):
        await m.report(seconds=10, watts=-9 if i % 9 == 4 else -2, grid=110)
    now = dt_util.utcnow()
    m.inputs.supply_estimate = m.capture()
    assert m.inputs.supply_estimate.low_draw
    result = SimpleNamespace(
        estimated_trajectory=SimpleNamespace(
            min_soc_percent=68, flows=[SimpleNamespace(soc_end_percent=68)]
        ),
        estimate_until=now.timestamp() + 3600,
        estimate_end_soc=68,
        estimate_stop="forecast_ends",
    )
    published = m.outlook.publish(m.inputs, result, _SUPPORT, now)
    assert published["status"] == "estimated"
    assert published["low_draw_excess_wh"] == 0.222
    runtime.owner.data = {"soc_outlook": published}
    updates = []
    runtime.owner.async_update_listeners = lambda: updates.append(True)
    initial = {k: samples[0] for k, samples in m.outlook.window.samples.items()}
    await m.report(seconds=10, watts=-9, grid=110)
    assert not updates
    await m.report(seconds=seconds, watts=-2, grid=110)
    assert {k: samples[0] for k, samples in m.outlook.window.samples.items()} == initial
    strict = runtime.net_discharge_diagnostic(dt_util.utcnow())
    assert strict["net_discharge_w"] == pytest.approx(
        (1800 * 2 + 20 * 20 * 7 + (10 + seconds) * 9) / (1810 + seconds)
    )
    assert strict["net_discharge_w"] < 5
    if seconds == 25:
        assert not updates
        assert runtime.owner.data["soc_outlook"] is published
        assert m.capture().low_draw
        assert m.outlook.window.low_draw_excess_wh == pytest.approx(0.25)
    else:
        assert updates == [True]
        revoked = runtime.owner.data["soc_outlook"]
        assert revoked["status"] == "unavailable"
        assert revoked["last_issue"] == "draw_excess"
        assert revoked["last_budget"]["low_draw_excess_wh"] == 0.253
        assert m.capture() is None
    assert runtime.net_discharge_diagnostic(dt_util.utcnow()) == strict
