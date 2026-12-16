"""Short windows pair natural discharge with separately qualified support."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from homeassistant.util import dt as dt_util
from test_psu_net_discharge import (
    _DAY_INPUTS,
    _PV,
    _UNITS,
    _bind_grid_observation,
    _report,
)
from test_psu_net_discharge import runtime as runtime

from custom_components.battery_manager.core.model import (
    SupplyEstimate,
    SupportParams,
    SystemConfig,
)
from custom_components.battery_manager.core.psu_supply import _supported_power
from custom_components.battery_manager.gate_learning import GateLearner, GateSample
from custom_components.battery_manager.outlook_learning import OnWindow, OutlookLearning
from custom_components.battery_manager.soc_consistency import SocConsistencyMonitor
from custom_components.battery_manager.soc_outlook import (
    AC,
    VOLTAGE,
    ResidualWindow,
    _Reading,
)

_NOW = 10 * 86400
_SUPPORT = SupportParams(native48_base_w=35, psu48_max_power_w=57, psu48_eta=0.89)
_CONFIG = {AC: "sensor.intake"}


def _off(at, soc=22, watts=35, volts=49.4):
    return GateSample(at, soc, volts, watts / volts)


def _on(start, **changes):
    return replace(OnWindow(start, start, 22, 49.46, 49.5, 0, 0, 35), **changes)


@pytest.fixture
def history():
    monitor = SocConsistencyMonitor()
    monitor.bind("coordinate", initial_epoch=2)
    learner = GateLearner()
    learner.bind("coordinate", epoch=2)
    learner.samples = [_off(_NOW - seconds) for seconds in (6600, 6300, 6000)]
    learning = OutlookLearning()

    def update(w=None, config=_CONFIG, support=_SUPPORT, now=_NOW):
        return learning.update(now, w, config, support, monitor)

    def bands():
        return learning.bands(_NOW, learner, monitor, _SUPPORT, 49.56)

    assert update(_on(_NOW - 5400))
    assert update(_on(_NOW - 3600, ac_w=36))
    return SimpleNamespace(
        update=update, bands=bands, learning=learning, learner=learner, monitor=monitor
    )


@pytest.mark.parametrize(
    ("hours", "expected"),
    [(24, [24, 48, 72]), (24.01, [48, 72]), (48.01, [72]), (72, [72]), (72.01, [])],
)
def test_age_in_elapsed_hours_includes_oldest_off_observation(history, hours, expected):
    oldest = _NOW - hours * 3600
    history.learner.samples[0] = _off(oldest + 30)
    result = history.bands()
    assert [b.window_hours for b in result] == expected
    for band in result:
        assert band.valid_until == oldest + 72 * 3600
        assert (band.soc_min, band.soc_max) == (21.5, 22.5)
        assert (band.discharge_min_w, band.discharge_max_w) == pytest.approx((28, 42))
        assert band.voltage_v == 49.5
        assert band.delivery_w == pytest.approx(35 * 0.89)


def test_age_includes_start_of_on_window_and_load_ranges_intersect(history):
    history.learning.windows[0] = _on(_NOW - 48 * 3600 - 1)
    history.learner.samples[0] = _off(_NOW - 6600, watts=39)
    history.learner.samples[1] = _off(_NOW - 6300, watts=32)
    (band,) = history.bands()
    assert band.window_hours == 72
    assert band.valid_until == _NOW + 86400 - 1
    assert (band.discharge_min_w, band.discharge_max_w) == pytest.approx(
        (39 * 0.8, 32 * 1.2)
    )
    assert history.update(now=_NOW + 86400)
    assert not history.bands()


@pytest.mark.parametrize(
    "point",
    [
        _off(_NOW + 1),
        _off(_NOW - 6100),
        _off(_NOW - 6300),
        _off(_NOW - 6600, soc=23),
        _off(_NOW - 6600, watts=-35),
        _off(_NOW - 6600, watts=0),
        _off(_NOW - 6600, watts=12),
        _off(_NOW - 6600, watts=43),
        _off(_NOW - 6600, volts=49.2),
        _off(_NOW - 6600, volts=49.57),
    ],
)
def test_three_distinct_comparable_off_points_required(history, point):
    history.learner.samples[0] = point
    assert not history.bands()


@pytest.mark.parametrize(
    "conflict",
    [
        {"soc": 23},
        {"low_v": 49.35},
        {"low_v": 49.33, "high_v": 49.4},
        {"high_v": 49.57},
        {"ac_w": 22},
        {"ac_w": 70},
        {"draw_w": 2, "charge_w": 2},
    ],
)
def test_on_observations_cannot_cover_a_conflict(history, conflict):
    history.learning.windows[0] = _on(_NOW - 5400, **conflict)
    assert not history.bands()


def test_no_mixing_epochs_fingerprints_or_quarantined_observations(history):
    assert history.bands()
    history.monitor.phase = "settling"
    assert not history.bands()
    history.monitor.phase = "tracking"
    history.learner.fingerprint = "foreign"
    assert not history.bands()
    history.learner.fingerprint = "coordinate"
    history.learner.epoch = 3
    assert not history.bands()
    history.learner.epoch = 2
    history.learner.quarantine_active("hold")
    assert len(history.learner.history) == 3
    assert not history.bands()


def test_restored_history_is_bound_to_sensors_model_and_coordinate(history):
    learning = history.learning
    payload = learning.export()
    for change in (
        {"config": {AC: "sensor.other"}},
        {"support": replace(_SUPPORT, psu48_eta=0.9)},
        {},
    ):
        learning.restore(payload)
        assert history.bands()
        if not change:
            history.monitor.epoch += 1
        assert history.update(**change)
        assert not learning.windows
    for broken in (
        None,
        {},
        {"binding": "bad", "windows": []},
        {**payload, "windows": [None]},
        {**payload, "windows": payload["windows"] * 2},
        {**payload, "windows": [{**payload["windows"][0], "ac_w": float("nan")}]},
        {**payload, "windows": [{**payload["windows"][0], "ac_w": 0}]},
    ):
        learning.restore(payload)
        learning.restore(broken)
        assert not learning.windows


def test_disjoint_windows_never_count_publish_or_future_data_twice(history):
    assert not history.update(_on(_NOW - 3600))
    assert not history.update(_on(_NOW - 1801))
    assert not history.update(_on(_NOW - 1799))
    assert not history.update(_on(_NOW - 1800, ac_w=0))
    assert history.update(_on(_NOW - 1800, soc=23))
    assert len(history.learning.windows) == 3
    assert history.learning.invalidate(22.4)
    assert len(history.learning.windows) == 1
    assert not history.bands()
    assert not history.learning.invalidate(22)
    assert history.learning.invalidate(None)
    assert not history.learning.windows


def test_oldest_input_precedes_half_hour_and_limits_each_window(history):
    window = ResidualWindow()
    for series in (*window.samples.values(), *window.probes.values()):
        for at in (0, 30, 1820):
            value = (
                49.5
                if series is window.probes[VOLTAGE]
                else 22
                if series is window.probes["soc_entity"]
                else 35
                if series is window.samples[AC]
                else 0
            )
            series.append(_Reading(at, value))
    draw, intake, _ = window.average(1820)
    recorded = window.learned_window(1820, draw, intake)
    assert recorded.start == 20
    assert recorded.oldest == 0
    history.learning.windows[0] = replace(
        recorded, start=_NOW - 86400 + 10, oldest=_NOW - 86400 - 10
    )
    bands = history.bands()
    assert [b.window_hours for b in bands] == [48, 72]
    assert all(b.valid_until == _NOW + 48 * 3600 - 10 for b in bands)
    assert history.update(now=_NOW + 48 * 3600)
    assert [w.oldest for w in history.learning.windows] == [_NOW - 3600]


def test_voltage_spread_is_inclusive_despite_binary_rounding(history):
    history.learner.samples[0] = _off(_NOW - 6600, volts=49.3)
    history.learning.windows[0] = _on(_NOW - 5400, low_v=49.4, high_v=49.5)
    assert len(history.bands()) == 3


def test_high_natural_voltage_vetoes_current_and_older_supply_in_core(history):
    history.learner.samples = [
        _off(_NOW - seconds, volts=49.57) for seconds in (6600, 6300, 6000)
    ]
    history.learner.samples += [
        _off(_NOW - 90000 - seconds) for seconds in (6600, 6300, 6000)
    ]
    history.learning.windows = [
        _on(_NOW - seconds, low_v=49.54, high_v=49.55) for seconds in (5400, 3600)
    ]
    bands = history.bands()
    assert [b.window_hours for b in bands] == [24, 48, 72]
    assert all(b.voltage_v == 49.57 and b.delivery_w == 0 for b in bands)
    estimate = SupplyEstimate(
        _NOW, 1800, _NOW + 3600, 0, _NOW - 1800, 300, 0, support_bands=bands
    )
    config = SystemConfig(support=replace(_SUPPORT, psu48_output_voltage_v=49.56))
    for charged in (False, True):
        assert (
            _supported_power(
                config,
                estimate,
                22,
                35,
                35,
                datetime.fromtimestamp(_NOW + 300, UTC),
                1 / 12,
                charged,
            )
            == 0
        )
    history.learning.windows.clear()
    assert history.bands() == bands


def test_probe_loss_or_soc_change_skips_learning_only():
    window = ResidualWindow()
    assert window.learned_window(1800, 0, 35) is None
    window.probes[VOLTAGE].append(_Reading(0, 49))
    window.probes["soc_entity"].extend([_Reading(0, 22), _Reading(900, 23)])
    assert window.learned_window(1800, 0, 35) is None


@pytest.mark.parametrize("loss", ["voltage", "intake", "draw"])
async def test_live_disjoint_windows_revoke_and_persist(
    runtime, hass, freezer, monkeypatch, loss
):
    meter = _CONFIG[AC]
    monkeypatch.setitem(_UNITS, meter, "W")
    runtime.owner.voltage_gate = runtime
    runtime.owner._house_soc_stale = None
    runtime.owner._read_float = lambda entity: float(hass.states.get(entity).state)
    _bind_grid_observation(runtime, freezer, **_CONFIG)
    outlook = runtime.outlook
    inputs = SimpleNamespace(
        start_soc_percent=69,
        soc_coordinate=runtime.coordinate_snapshot(dt_util.utcnow()),
        slots=[SimpleNamespace(start=dt_util.utcnow(), duration=3)],
    )
    start = dt_util.utcnow().timestamp()
    runtime.learner.samples = [_off(start - i, soc=69) for i in (1200, 900, 600)]

    async def report(watts=-2, volts=49.5, intake=45):
        await _report(
            hass,
            freezer,
            watts=watts,
            voltage=volts,
            **(_DAY_INPUTS | {meter: intake, _PV: 0}),
        )

    for _ in range(61):
        await report()

    def capture():
        return outlook.capture(inputs, _SUPPORT, dt_util.utcnow())

    assert not capture().support_bands
    assert not capture().support_bands
    assert len(outlook.learning.windows) == 1
    for _ in range(60):
        await report()
    inputs.supply_estimate = capture()
    assert len(outlook.learning.windows) == 2
    assert all(w.draw_w == 2 and w.charge_w == 0 for w in outlook.learning.windows)
    bands = inputs.supply_estimate.support_bands
    assert [b.delivery_w for b in bands] == [33, 33, 33]
    payload = runtime.export()
    runtime.learner.samples.clear()
    assert (
        outlook.publish(
            inputs,
            SimpleNamespace(estimated_trajectory=None),
            _SUPPORT,
            dt_util.utcnow(),
        )["reason"]
        == "changed"
    )
    if loss == "voltage":
        await report(volts=49.6)
    elif loss == "intake":
        await report(intake=0)
    else:
        for _ in range(3):
            await report(watts=-8)
    assert not outlook.learning.windows
    assert capture() is None
    runtime.restore(payload)
    assert len(outlook.learning.windows) == 2
    assert capture() is None  # The previous episode itself never survives restart.


async def test_settling_without_capture_never_contributes_to_learning(
    runtime, hass, freezer, monkeypatch
):
    meter = _CONFIG[AC]
    monkeypatch.setitem(_UNITS, meter, "W")
    runtime.owner.voltage_gate = runtime
    runtime.owner._house_soc_stale = None
    runtime.owner._read_float = lambda entity: float(hass.states.get(entity).state)
    _bind_grid_observation(runtime, freezer, **_CONFIG)
    runtime.coordinate_snapshot(dt_util.utcnow())
    monkeypatch.setattr(runtime.monitor, "observe", lambda *args, **kwargs: False)
    runtime.monitor.phase = "settling"

    async def reports(n):
        for _ in range(n):
            await _report(hass, freezer, watts=0, **(_DAY_INPUTS | {meter: 45, _PV: 0}))

    await reports(23)
    runtime.monitor.phase = "tracking"
    runtime.monitor.generation += 1
    runtime._coordinate_transition((runtime.monitor.epoch, "settling"))
    await reports(38)
    now = dt_util.utcnow()
    inputs = SimpleNamespace(
        start_soc_percent=69,
        soc_coordinate=runtime.coordinate_snapshot(now),
        slots=[SimpleNamespace(start=now, duration=2)],
    )
    assert runtime.outlook.capture(inputs, _SUPPORT, now) is None
    assert not runtime.outlook.learning.windows
    assert runtime.outlook.reason == "warming"
    await reports(23)
    assert runtime.outlook.capture(inputs, _SUPPORT, dt_util.utcnow()) is not None
    assert len(runtime.outlook.learning.windows) == 1
