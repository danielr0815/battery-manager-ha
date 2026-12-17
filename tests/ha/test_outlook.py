"""Regression cases for time, data identity and conditional storage outlook."""

from collections import Counter
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from homeassistant.util import dt as dt_util
from test_psu_net_discharge import (
    _DAY_INPUTS,
    _PCC,
    _PSU48,
    _PV,
    _UNITS,
    _bind_grid_observation,
    _report,
)
from test_psu_net_discharge import (
    runtime as runtime,
)

from custom_components.battery_manager.const import CONF_SOC_ENTITY
from custom_components.battery_manager.coordinator import (
    BatteryManagerCoordinator,
    _profile_sources,
)
from custom_components.battery_manager.core.model import (
    OutlookBridge,
    SupplyEstimate,
    SupportParams,
)
from custom_components.battery_manager.sensor import BatteryManagerSocForecastSensor
from custom_components.battery_manager.soc_outlook import (
    AC,
    BATTERY,
    ResidualWindow,
    _Reading,
    _Transfer,
)
from custom_components.battery_manager.supply_forecast import read_supply_evidence


def test_pv_instant_identity_and_conflict():
    owner = object.__new__(BatteryManagerCoordinator)
    buckets = {
        "2026-12-10T12:00:00+01:00": 300,
        "2026-12-10T11:00:00Z": 300,
        "2026-12-10T11:15:00Z": 120,
    }
    state = SimpleNamespace(
        state="0.42",
        attributes={
            "unit_of_measurement": "kWh",
            "wh_period_ac": buckets,
            "wh_period_ac_p10": buckets,
        },
    )
    problems = Counter()

    def read():
        median, p10, _ = owner._pv_publication_curves(
            state, date(2026, 12, 10), problems
        )
        return sum(median.values()), sum(p10.values())

    assert read() == (420, 420)
    assert problems["duplicate_timestamp"] == 2
    buckets["2026-12-10T11:00:00Z"] = 400
    assert read() == (120, 120)
    assert problems["conflicting_timestamp"] == 2


def test_forecast_endpoint_uses_elapsed_hour_and_physical_sources():
    sensor = object.__new__(BatteryManagerSocForecastSensor)
    curve = [
        {"t": "2026-10-25T02:40:00+02:00", "soc": 80},
        {"t": "2026-10-25T02:45:00+02:00", "soc": 79.5},
        {"t": "2026-10-25T02:00:00+01:00", "soc": 78},
        {"t": "2026-10-25T03:00:00+01:00", "soc": 72},
    ]
    sensor.coordinator = SimpleNamespace(data={"soc_forecast": curve})
    assert sensor.native_value == 74
    curve.pop()
    assert sensor.native_value == 78
    sources = _profile_sources(
        [
            {
                "start": v["t"],
                "ac": {"source": source},
                "dc": {"source": "vacation_base"},
            }
            for v, source in zip(curve[::2], ["learned", "static"], strict=True)
        ]
    )
    assert sources[datetime.fromisoformat(curve[1]["t"]).replace(minute=0)] == "L/S"
    assert sources[datetime.fromisoformat(curve[2]["t"])] == "S/S"


@pytest.mark.parametrize("channel", [CONF_SOC_ENTITY, BATTERY])
@pytest.mark.parametrize(
    ("room_wh", "accepted"), [(0, False), (1e-12, False), (0.0001, True)]
)
def test_transfer_detects_rounded_saturation(channel, room_wh, accepted):
    capacity = 4608
    start_soc = 94.99
    target_wh = 0.95 * capacity - room_wh
    # Even the full 95% limit converts back to 94.99999999999999%.
    target_soc = target_wh / capacity * 100
    assert target_soc < 95
    watts = (target_wh - start_soc / 100 * capacity) * 120
    transfer = _Transfer(
        source=SupplyEstimate(1800, 1800, 7200, 0, 0, 70, 0),
        coordinate=None,
        energy=OutlookBridge(1800, 0, 0, False, 0, start_soc),
        samples={
            BATTERY: _Reading(1800, watts),
            CONF_SOC_ENTITY: _Reading(1800, start_soc),
        },
        capacity=capacity,
        charge_eta=1,
        discharge_eta=1,
        max_soc=95,
    )
    reading = _Reading(1830, target_soc if channel == CONF_SOC_ENTITY else 0)
    assert transfer.observe(channel, reading) is accepted


def test_residual_window_integrates_impulses_and_rejects_steps():
    window = ResidualWindow()
    for t, b, a in [(0, 4, 45), (900, -9, 45), (910, 15, 44), (1800, 8, 44)]:
        assert window.add(BATTERY, _Reading(t, b)) is None
        assert window.add(AC, _Reading(t, a)) is None
    assert window.average(1800) == pytest.approx(
        (0.05, (45 * 910 + 44 * 890) / 1800, 50 / 3600)
    )
    assert window.add(AC, _Reading(1810, 0)) == "ac_change"
    assert window.add(BATTERY, _Reading(1810, 15.01)) == "charging"
    assert window.add(BATTERY, _Reading(1820, -9)) is None
    assert window.add(BATTERY, _Reading(1851, 0)) == "sustained_draw"


async def test_conditional_scenario_from_original_reports_is_revoked(
    runtime, hass, freezer, monkeypatch
):
    meter = "sensor.psu_input"
    monkeypatch.setitem(_UNITS, meter, "W")
    runtime.owner.voltage_gate = runtime
    runtime.owner._house_soc_stale = None
    runtime.owner._read_float = lambda entity: float(hass.states.get(entity).state)
    _bind_grid_observation(runtime, freezer, **{AC: meter})
    outlook = runtime.outlook
    support = SupportParams(native48_base_w=35, psu48_max_power_w=57, psu48_eta=0.89)
    inputs = SimpleNamespace(
        start_soc_percent=69,
        soc_coordinate=None,
        psu48_supply=None,
        supply_estimate=None,
        slots=[
            SimpleNamespace(start=dt_util.utcnow() + timedelta(hours=47), duration=0.25)
        ],
    )

    def capture():
        return outlook.capture(inputs, support, dt_util.utcnow())

    async def report(watts=0, grid=200, voltage=49.5):
        await _report(
            hass,
            freezer,
            seconds=30,
            watts=watts,
            voltage=voltage,
            **(_DAY_INPUTS | {meter: 45, _PCC: grid}),
        )

    await report()
    assert capture() is None
    assert outlook.reason == "warming"
    for i in range(60):
        await report(-9 if i == 40 else 0)
    estimate = capture()
    assert estimate is not None
    assert estimate.power_w == pytest.approx(0.15)
    assert estimate.observed_seconds == 1800
    now = dt_util.utcnow()
    assert estimate.valid_until == inputs.slots[-1].start.timestamp() + 900
    assert estimate.valid_until > now.timestamp() + 24 * 3600
    result = SimpleNamespace(
        estimated_trajectory=None, estimate_stop="pv_window", estimate_until=None
    )

    def publish():
        return outlook.publish(inputs, result, support, dt_util.utcnow())

    assert publish()["reason"] == "changed"
    inputs.supply_estimate = estimate
    assert publish()["reason"] == "pv_window"
    result.estimated_trajectory = SimpleNamespace(
        min_soc_percent=68.9, flows=[SimpleNamespace(soc_end_percent=68.9)]
    )
    result.estimate_until = now.timestamp() + 3600
    result.estimate_end_soc = 68.9
    assert publish()["soc"] == [69, 68.9]
    inputs.slots[-1].start = now - timedelta(minutes=15)
    assert capture() is None
    assert outlook.reason == "changed"
    inputs.slots[-1].start = now + timedelta(hours=45)
    await report(-9)
    assert publish()["reason"] == "pulse"
    runtime.owner.data = {"soc_outlook": {"status": "estimated"}}
    updates = []
    runtime.owner.async_update_listeners = lambda: updates.append(True)
    await report(grid=0)
    assert updates == [True]
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert publish()["reason"] == "grid_margin"
    await report(watts=15.01)
    assert outlook.reason == "charging"
    await report(voltage=50)
    assert capture() is None
    await report()
    freezer.tick(32)
    assert capture() is None
    assert outlook.reason == "telemetry"
    await report()
    inputs.start_soc_percent = 30
    assert capture() is None
    assert outlook.reason == "coordinate_changed"
    hass.states.async_set(_PSU48, "off")
    await hass.async_block_till_done()
    assert outlook.reason == "topology_changed"
    outlook.start()
    assert len(outlook.unsub) == 2
    runtime.owner.raw_config[AC] = _PCC
    outlook.start()
    assert not outlook.unsub
    assert publish() is None


async def test_live_light_charge_supports_only_the_conditional_outlook(
    runtime, hass, freezer, monkeypatch
):
    meter = "sensor.psu_input"
    monkeypatch.setitem(_UNITS, meter, "W")
    runtime.owner.voltage_gate = runtime
    runtime.owner._house_soc_stale = None
    runtime.owner._read_float = lambda entity: float(hass.states.get(entity).state)
    _bind_grid_observation(runtime, freezer, **{AC: meter})
    outlook = runtime.outlook
    support = SupportParams(
        native48_base_w=35, psu48_max_power_w=56.994, psu48_eta=0.89
    )

    async def report(battery_w, ac_w, grid_w):
        await _report(
            hass,
            freezer,
            seconds=10,
            watts=battery_w,
            voltage=49.56,
            soc=11,
            **(_DAY_INPUTS | {meter: ac_w, _PCC: grid_w, _PV: 0}),
        )

    readings = [(4, 66.3, 239), (7, 66.4, 282), (14, 66.5, 325)]
    for i in range(180):
        await report(*readings[i % len(readings)])
    now = dt_util.utcnow()
    inputs = SimpleNamespace(
        start_soc_percent=11,
        soc_coordinate=runtime.coordinate_snapshot(now),
        slots=[SimpleNamespace(start=now, duration=1)],
    )
    assert outlook.capture(inputs, support, now) is None
    assert outlook.detail["observed_seconds"] == 1790
    await report(15, 66.5, 280)
    now = dt_util.utcnow()
    estimate = outlook.capture(inputs, support, now)
    assert estimate is not None
    assert estimate.observed_seconds == 1800
    assert estimate.power_w == 0
    assert outlook.detail["rest_w"] == 0
    assert outlook.detail["ac_w"] == 66.4
    assert outlook.detail["missing_w"] == 0
    assert outlook.scores.wh == pytest.approx((4 + 7 + 14) * 60 * 10 / 3600)
    strict, details = read_supply_evidence(runtime.owner, inputs, now)
    assert strict is None
    assert details["reason"] == "net_charging_detected"
    assert runtime.net_discharge_diagnostic(now, grid_only=True) == {
        "reason": "net_charging_detected"
    }

    runtime.owner.data = {"soc_outlook": {"status": "estimated"}}
    updates = []
    runtime.owner.async_update_listeners = lambda: updates.append(True)
    await report(15.01, 66.5, 280)
    assert outlook.capture(inputs, support, dt_util.utcnow()) is None
    assert outlook.last_stop == "charging"
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert updates == [True]
    assert outlook.scores.wh == pytest.approx((25 * 60 + 15) * 10 / 3600)
    assert outlook.scores.last == (dt_util.utcnow().timestamp(), 15.01)


def test_paired_validation_waits_for_real_targets_and_rejects_gaps():
    from datetime import UTC

    from custom_components.battery_manager.outlook_scores import OutlookScores

    scores = OutlookScores()
    curve = [
        {"t": datetime.fromtimestamp(i * 3600, UTC).isoformat(), "soc": 55 - i / 2}
        for i in (0, 2, 12, 24)
    ]
    outlook = {"soc": [55, 55, 50, 45], "end_at": 3600, "end_soc": 55}
    scores.record(curve, outlook, 5, 5000)
    assert not scores.targets
    scores.sample(0, 0, 0.97, 0.97)
    scores.mark(0)
    scores.record(curve, outlook, 5, 5000)
    assert len(scores.targets) == 4
    assert scores.report()["completed"] == {}
    for t in range(30, 3601, 30):
        scores.soc = t, 55
        scores.sample(t, 0, 0.97, 0.97)
    stable = scores.report()["completed"]["1h_stable"]
    assert stable == {
        "n": 1,
        "missing": 0,
        "abort_fraction": 0,
        "soc_n": 1,
        "mae_pp": 0,
        "guard_mae_pp": 0.5,
        "bias_pp": 0,
        "mae_wh": 0,
        "over_fraction": 0,
    }
    scores.generation += 1
    for t in range(3630, 21601, 30):
        scores.sample(t, 0, 0.97, 0.97)
    assert scores.report()["completed"]["6h_transition"] == {
        "n": 1,
        "mae_wh": 100,
        "missing": 0,
        "abort_fraction": 0,
    }
    restored = OutlookScores()
    restored.restore(scores.export())
    assert restored.report()["completed"]["12h_transition"]["abort_fraction"] == 1
    assert restored.report()["completed"]["1h_stable"] == stable
    scores.sample(21700, -5, 0.97, 0.97)
    assert not scores.targets
    assert scores.report()["completed"]["24h_transition"]["missing"] == 1
    other = OutlookScores({"soc_entity": "sensor.other_bms"})
    other.restore(scores.export())
    assert other.report()["completed"] == {}
    restored.restore(
        {"binding": restored.binding, "rows": {"1h_stable": {"n": "broken"}}}
    )
    assert restored.report()["completed"]["1h_stable"] == stable


def test_validation_handles_cutoff_and_out_of_range_targets():
    from custom_components.battery_manager.outlook_scores import OutlookScores

    scores = OutlookScores()
    scores.sample(0, 0, 1, 1)
    scores.mark(0)
    curve = [
        {"t": "1970-01-01T00:00:00Z", "soc": 20},
        {"t": "1970-01-01T02:00:00Z", "soc": 10},
    ]
    scores.record(curve, {"soc": [20, 17], "end_at": 900, "end_soc": 20}, 1, 5000)
    assert len(scores.targets) == 1
    assert scores.targets[0].estimate == pytest.approx(20 - 3 * 2700 / 6300)
    scores.mark(1)
    scores.record(curve, {}, 2, 5000)
    assert len(scores.targets) == 1


@pytest.mark.parametrize(
    ("ac_w", "eta", "cap", "native", "residual"),
    [
        (45, 0.89, 36, 35, None),
        (45, 0.89, 38.1, 45, None),
        (45, 0.89, 38.2, 45, 6.8),
        (45, 0.24, 10, 35, 25),
        (30, 0.89, 56.994, 35, 8.3),
        (66.4, 1, 63.3, 35, None),
    ],
    ids=[
        "counterexample",
        "outside-five-percent",
        "hardware-limited",
        "one-watt-floor",
        "insufficient-intake",
        "three-watt-ceiling",
    ],
)
async def test_conditional_power_budget(
    runtime, hass, freezer, monkeypatch, ac_w, eta, cap, native, residual
):
    meter = "sensor.intake"
    monkeypatch.setitem(_UNITS, meter, "W")
    runtime.owner.voltage_gate = runtime
    runtime.owner._house_soc_stale = None
    runtime.owner._read_float = lambda entity: float(hass.states.get(entity).state)
    _bind_grid_observation(runtime, freezer, **{AC: meter})
    for _ in range(61):
        await _report(hass, freezer, watts=0, **(_DAY_INPUTS | {meter: ac_w}))
    now = dt_util.utcnow()
    inputs = SimpleNamespace(
        start_soc_percent=69,
        soc_coordinate=runtime.coordinate_snapshot(now),
        slots=[SimpleNamespace(start=now, duration=1)],
    )
    support = SupportParams(
        native48_base_w=native, psu48_max_power_w=cap, psu48_eta=eta
    )
    outlook = runtime.outlook
    estimate = outlook.capture(inputs, support, now)
    if residual is None:
        assert estimate is None
        assert outlook.last_stop == "power_budget"
    else:
        assert estimate is not None
        assert estimate.power_w == pytest.approx(residual)
        assert outlook.detail["missing_w"] == pytest.approx(residual)


async def test_measurement_conflicts_and_unavailable_channels(
    runtime, hass, freezer, monkeypatch
):
    meter = "sensor.intake"
    monkeypatch.setitem(_UNITS, meter, "W")
    runtime.owner.voltage_gate = runtime
    runtime.owner._house_soc_stale = None
    runtime.owner._read_float = lambda entity: float(hass.states.get(entity).state)
    _bind_grid_observation(runtime, freezer, **{AC: meter})
    outlook = runtime.outlook
    await _report(hass, freezer, watts=0, **(_DAY_INPUTS | {meter: 45}))
    assert outlook.start_at is not None
    hass.states.async_set(
        meter, "45", {"unit_of_measurement": "W", "device_class": "voltage"}
    )
    await hass.async_block_till_done()
    assert outlook.reason == "telemetry"
    runtime.owner.raw_config["support_dc24_power_entity"] = meter
    outlook.start()
    assert outlook.topology is None


def test_window_has_finite_retention_and_overflow_fails_closed(monkeypatch):
    from custom_components.battery_manager import soc_outlook

    window = ResidualWindow()
    monkeypatch.setattr(soc_outlook, "_MAX_SAMPLES", 3)
    for t in (0, 10, 1810):
        assert window.add(BATTERY, _Reading(t, -2)) is None
    assert window.add(BATTERY, _Reading(1820, -2)) == "overflow"
    assert window.average(1810) == (2, 0, 0)
    assert window.add(BATTERY, _Reading(1820, -2)) is None


@pytest.mark.parametrize("silent", [True, False, None])
async def test_stale_channel_removes_published_curve_without_another_plan(
    runtime, hass, freezer, monkeypatch, silent
):
    from pytest_homeassistant_custom_component.common import (
        async_fire_time_changed_exact,
    )

    meter = "sensor.intake"
    monkeypatch.setitem(_UNITS, meter, "W")
    _bind_grid_observation(runtime, freezer, **{AC: meter})
    await _report(hass, freezer, watts=0, **(_DAY_INPUTS | {meter: 45}))
    assert runtime.outlook.start_at
    runtime.owner.data = {"soc_outlook": {"status": "estimated"}}
    updates = []
    runtime.owner.async_update_listeners = lambda: updates.append(True)
    if silent is None:
        runtime.request_fresh_plan = lambda: None
        runtime._coordinate_transition((runtime.monitor.epoch - 1, "tracking"))
        assert runtime.outlook.last_stop == "coordinate_changed"
    elif silent:
        freezer.tick(31)
        async_fire_time_changed_exact(hass, dt_util.utcnow())
        await hass.async_block_till_done()
    else:
        await _report(hass, freezer, seconds=20, watts=0, **_DAY_INPUTS)
        await _report(hass, freezer, seconds=11, watts=0, **_DAY_INPUTS)
    assert runtime.outlook.start_at is None
    assert runtime.owner.data["soc_outlook"]["status"] == "unavailable"
    assert updates == [True]


def test_one_hour_state_respects_end_of_qualified_supply_inside_slot():
    sensor = object.__new__(BatteryManagerSocForecastSensor)
    curve = [
        {"t": "2026-12-01T10:30:00Z", "soc": 70},
        {"t": "2026-12-01T11:00:00Z", "soc": 70},
        {"t": "2026-12-01T12:00:00Z", "soc": 68},
    ]
    sensor.coordinator = SimpleNamespace(
        data={
            "soc_forecast": curve,
            "soc_expectation": {
                "operating_forecast": True,
                "end_at": "2026-12-01T11:30:00Z",
                "end_soc": 70,
            },
        }
    )
    assert sensor.native_value == 70
    assert len(curve) == 3


def test_legacy_forecast_without_timestamps_preserves_first_prediction():
    sensor = object.__new__(BatteryManagerSocForecastSensor)
    sensor.coordinator = SimpleNamespace(
        data={"soc_forecast": [{"soc": 22}, {"soc": 21}, {"soc": 19}]}
    )
    assert sensor.native_value == 21


def test_cascade_soc_keeps_stale_flag_and_never_uses_another_battery():
    from custom_components.battery_manager.sensor import (
        CascadeModeSensor,
        CascadeSocSensor,
    )

    group = {
        "aggregate_soc_percent": 21.76,
        "aggregate_soc_stale": True,
        "members": ["house", "aux"],
        "phase": "recovering",
    }
    plans = {"storage": group, "other": {"aggregate_soc_percent": 85, "phase": "idle"}}
    coordinator = SimpleNamespace(data={"cascade_plans": plans})
    mode = object.__new__(CascadeModeSensor)
    soc = object.__new__(CascadeSocSensor)
    for sensor in (mode, soc):
        sensor.coordinator = coordinator
        sensor._subentry_id = "storage"
    assert mode.native_value == "recovering"
    assert mode.extra_state_attributes == group
    assert soc.native_value == 21.8
    assert soc.extra_state_attributes == {"members": ["house", "aux"], "stale": True}
    del plans["storage"]
    assert mode.native_value is None
    assert soc.native_value is None
    assert soc.extra_state_attributes == {"members": [], "stale": False}
