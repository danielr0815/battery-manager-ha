"""Grid orders and previews use dated data and distinguish planned energy."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from homeassistant.exceptions import ServiceValidationError

from custom_components.battery_manager import grid_inputs as inputs
from custom_components.battery_manager import grid_settings as gs
from custom_components.battery_manager.const import (
    CONF_CASCADE_MEMBER_IDS,
    CONF_LOAD_OUTPUT_OVERHEAD_W,
    CONF_LOAD_OUTPUT_SWITCH,
)
from custom_components.battery_manager.core.grid_charge import ChargeInterval
from custom_components.battery_manager.core.model import MarketPrice

NOW = datetime(2026, 12, 27, 21, tzinfo=UTC)
GRID = "sensor.grid_w"
BATTERY = "sensor.battery_w"
SOC = "sensor.house_soc"
TARIFF = "sensor.tariff"


def state(value, stamp=NOW, **attributes):
    return SimpleNamespace(state=str(value), last_reported=stamp, attributes=attributes)


@pytest.fixture
def make_input_rig(monkeypatch):
    monkeypatch.setattr(inputs.dt_util, "utcnow", lambda: NOW)

    def make():
        states = {GRID: state(150), BATTERY: state(200), SOC: state(50)}
        c = SimpleNamespace(
            data=None,
            raw_config={
                gs.TAKEOVER: True,
                gs.POWER: 1000,
                gs.LIMIT: 1000,
                gs.TARIFF: TARIFF,
                gs.BATTERY: BATTERY,
                "live_ac_grid_power_entity": GRID,
                "soc_entity": SOC,
                "battery_max_soc_percent": 90,
                "battery_capacity_wh": 3000,
                "charger_max_power_w": 800,
                "battery_charge_efficiency": 0.9,
                "charger_efficiency": 0.8,
            },
            hass=SimpleNamespace(states=states),
            entry=SimpleNamespace(title="House battery", subentries={}),
            _house_soc_stale=None,
            grid_storage=SimpleNamespace(owned=set()),
            grid_charge=SimpleNamespace(
                control=SimpleNamespace(owns_import=False, request_w=0)
            ),
            _reserve_power=lambda entity: float(states[entity].state),
            _read_float=lambda entity: float(states[entity].state),
        )
        return c, states

    return make


def test_immediate_and_explicit_orders_are_stored_as_utc_intervals():
    immediate = inputs.parse_order({"storage_id": "main", "target_soc": 65}, 90, NOW)
    assert immediate.dump() == {
        "storage_id": "main",
        "target_soc": 65,
        "start": NOW.isoformat(),
        "end": (NOW + timedelta(days=1)).isoformat(),
        "optimize": False,
    }
    start = datetime(2026, 10, 25, 2, 30, tzinfo=UTC)
    ordered = inputs.parse_order(
        {
            "storage_id": "b2",
            "target_soc": 70,
            "start": "2026-10-25T02:25:00+02:00",
            "end": "2026-10-25T02:35:00+01:00",
            "optimize": True,
        },
        90,
        start - timedelta(hours=4),
    )
    assert ordered.optimize is True
    assert ordered.start == datetime(2026, 10, 25, 0, 25, tzinfo=UTC)
    assert ordered.end - ordered.start == timedelta(minutes=70)


@pytest.mark.parametrize(
    ("updates", "error"),
    [
        ({"start": "garbage"}, "UTC offset"),
        ({"end": "2026-12-27T23:00:00"}, "UTC offset"),
        ({"start": NOW}, "end time"),
        ({"optimize": True}, "end time"),
        ({"end": NOW}, "Invalid charging window"),
        ({"target_soc": 0}, "target SOC"),
        ({"target_soc": 91}, "target SOC"),
    ],
)
def test_invalid_order_rejects_missing_dates_elapsed_end_and_excess_soc(updates, error):
    with pytest.raises(ServiceValidationError, match=error):
        inputs.parse_order({"storage_id": "main", "target_soc": 60} | updates, 90, NOW)


@pytest.mark.parametrize(
    ("measurement", "accepted"),
    [
        (state(100, NOW - timedelta(seconds=30)), 100),
        (state(100, NOW - timedelta(seconds=31)), None),
        (state(100, NOW + timedelta(seconds=1)), None),
        (state(100, restored=True), None),
        (state(100, assumed_state=True), None),
        (None, None),
    ],
)
def test_site_measurement_requires_recent_real_publication(
    make_input_rig, measurement, accepted
):
    c, states = make_input_rig()
    states[GRID] = measurement
    assert inputs.watts(c, GRID) == accepted
    assert inputs.watts(c, None) is None


def test_main_soc_requires_valid_range_and_no_stale_latch(make_input_rig):
    c, states = make_input_rig()
    assert inputs.main_soc(c) == 50
    c._house_soc_stale = 50
    assert inputs.main_soc(c) is None
    c._house_soc_stale = None
    states[SOC] = state(101)
    assert inputs.main_soc(c) is None


def test_headroom_counts_discharge_and_deducts_own_measured_loads_once(make_input_rig):
    c, states = make_input_rig()
    units = {"b2": inputs.Storage("B2", 90, 90, 1000, 300, 1, 50, 80)}
    states[BATTERY] = state(-300)
    assert inputs.site_base(c, units) == 450
    states[BATTERY] = state(200)
    c.grid_charge.control.owns_import = True
    c.grid_charge.control.request_w = 120
    c.grid_storage.owned.update(("b2", "unmapped"))
    assert inputs.site_base(c, units) == -50
    states[GRID] = None
    assert inputs.site_base(c, units) is None


def test_storage_mapping_keeps_device_maximum_and_reserves_largest_demand(
    make_input_rig, monkeypatch
):
    c, _ = make_input_rig()
    c.entry.subentries["b2"] = SimpleNamespace(data={"setting": "value"})
    station = SimpleNamespace(
        load_id="b2",
        name="B2",
        energy_limited=True,
        capacity_wh=1500,
        nominal_power_w=300,
        target_soc_percent=83,
        eta_charge=0.76,
        min_off_min=3,
        gate_stop_capable=False,
        min_runtime_min=5,
    )
    monkeypatch.setattr(
        inputs.system_config,
        "_loads",
        lambda entry: (SimpleNamespace(energy_limited=False), station),
    )
    monkeypatch.setattr(inputs.grid_storage, "power", lambda coordinator, key: 350)
    monkeypatch.setattr(inputs.grid_storage, "soc", lambda coordinator, key: 65)
    c.load_planning_power_diagnostics = Mock(return_value={"planning_power_w": 400})
    not_before = NOW + timedelta(minutes=3)
    c._load_not_before = Mock(return_value=not_before)
    assert inputs.storages(c, NOW) == {
        "main": inputs.Storage(
            "House battery", 90, 100, 3000, 800, pytest.approx(0.72), 50, 200
        ),
        "b2": inputs.Storage(
            "B2", 83, 83, 1500, 400, 0.76, 65, 350, not_before, 180, 300
        ),
    }
    c._load_not_before.assert_called_once_with("b2", {"setting": "value"}, NOW)
    c.grid_storage.owned.add("b2")
    c.raw_config[gs.TAKEOVER] = False
    assert list(inputs.storages(c, NOW)) == ["b2"]
    assert inputs.storages(c, NOW)["b2"].min_on_s == 0


def test_allocation_uses_selected_tariff_and_marks_unknown_or_unreachable_preview(
    make_input_rig, monkeypatch
):
    c, _ = make_input_rig()
    until = NOW + timedelta(hours=1)
    order = inputs.Order("main", 80, NOW, until, True)
    main = inputs.Storage("Main", 90, 100, 3000, 1200, 1, 50, None)
    b2 = inputs.Storage("B2", 90, 90, 1000, 300, 1, 50, None)
    units = {"main": main, "b2": b2, "unordered": b2}
    rates = (MarketPrice(NOW, until, 20),)
    read_prices = Mock(return_value=(rates, None))
    monkeypatch.setattr(inputs.market, "read_prices", read_prices)
    plans = inputs.allocation(
        c, units, {"main": order, "b2": replace(order, end=NOW)}, NOW
    )
    assert list(plans) == ["main"]
    assert read_prices.call_args.args[1][inputs.market.CONF_MARKET_ENTITY] == TARIFF
    preview = inputs.describe(main, order, plans["main"])
    assert preview == {
        **order.dump(),
        "planned_start": NOW.isoformat(),
        "planned_end": None,
        "intervals": [
            {
                "start": NOW.isoformat(),
                "end": until.isoformat(),
                "power_w": 850,
                "eur_per_mwh": 20,
            }
        ],
        "need_wh": 900,
        "remaining_wh": 50,
        "cost_eur": pytest.approx(0.017),
    }
    assert (
        inputs.describe(replace(main, soc=None), order, plans["main"])["cost_eur"]
        is None
    )
    reached = inputs.allocation(
        c, {"main": main}, {"main": replace(order, target_soc=50)}, NOW
    )["main"]
    assert inputs.describe(main, order, reached)["planned_start"] is None
    covered = inputs.allocation(
        c, {"main": main}, {"main": replace(order, target_soc=60)}, NOW
    )["main"]
    assert (
        inputs.describe(main, order, covered)["planned_end"]
        == covered.intervals[-1].end.isoformat()
    )


def test_consumption_forecast_uses_only_valid_utc_ac_intervals(make_input_rig):
    c, _ = make_input_rig()
    utc = datetime(2026, 10, 25, tzinfo=UTC)
    forecast = [
        {"t": "2026-10-25T02:00:00+01:00", "duration_h": 0.5, "ac_w": 500},
        {"t": "2026-10-25T02:30:00+02:00", "duration_h": 1, "ac_w": 9_000},
        {
            "t": "2026-10-25T02:00:00+02:00",
            "duration_h": 1,
            "ac_w": 350,
            "loads_w": 8_000,
            "dc24_w": 7_000,
        },
        {"t": "2026-10-25T03:00:00+01:00", "duration_h": 0.25, "ac_w": 0},
        {"t": "2026-10-25T03:00:00", "duration_h": 1, "ac_w": 500},
        {"t": "2026-10-32T03:00:00+01:00", "duration_h": 1, "ac_w": 500},
        {"t": "bad date", "duration_h": 1, "ac_w": 500},
        None,
        {"ac_w": 500},
    ]
    for fields in (
        {"duration_h": 0},
        {"duration_h": float("inf")},
        {"duration_h": 1e100},
        {"duration_h": 1e-14},
        {"ac_w": float("nan")},
        {"ac_w": -1},
        {"ac_w": None},
    ):
        forecast.append(
            {"t": "2026-10-25T04:00:00+01:00", "duration_h": 1, "ac_w": 500, **fields}
        )
    c.data = {"consumption_forecast": forecast}
    assert inputs._forecast_load(c) == (
        ChargeInterval(utc, utc + timedelta(hours=1), 350, None),
        ChargeInterval(utc + timedelta(hours=1), utc + timedelta(hours=1.5), 500, None),
        ChargeInterval(utc + timedelta(hours=2), utc + timedelta(hours=2.25), 0, None),
    )


def test_allocation_uses_expected_load_and_configured_fallback(make_input_rig):
    c, states = make_input_rig()
    c.raw_config.update({gs.LIMIT: 3000, "ac_base_load_w": 800})
    states[GRID] = state(2600)
    second = NOW + timedelta(hours=1)
    gap = NOW + timedelta(hours=2)
    end = NOW + timedelta(hours=3)
    c.data = {
        "consumption_forecast": [
            {"t": NOW.isoformat(), "duration_h": 1, "ac_w": 2600},
            {"t": second.isoformat(), "duration_h": 1, "ac_w": 400, "loads_w": 2500},
        ]
    }
    main = inputs.Storage("Main", 90, 100, 20000, 2300, 1, 50, None)
    order = inputs.Order(gs.MAIN, 80, NOW, end, True)
    rates = (
        MarketPrice(NOW, second, 10),
        MarketPrice(second, gap, 30),
        MarketPrice(gap, end, 20),
    )
    plan = inputs.allocation(c, {gs.MAIN: main}, {gs.MAIN: order}, NOW, rates)[gs.MAIN]
    assert plan.intervals == (
        ChargeInterval(NOW, second, 400, 10),
        ChargeInterval(second, gap, 2300, 30),
        ChargeInterval(gap, end, 2200, 20),
    )
    assert plan.remaining_wh == 1100
    assert plan.cost_eur == pytest.approx(0.117)


def test_active_passthrough_stays_in_house_demand_without_a_second_booking(
    make_input_rig, monkeypatch
):
    c, states = make_input_rig()
    # The 420 W meter already includes 200 W downstream passthrough.
    states[GRID] = state(420)
    states[BATTERY] = state(0)
    c.grid_storage.owned.update(("b1", "b2"))
    units = {
        "b1": inputs.Storage("B1", 90, 90, 2000, 300, 1, 50, None),
        "b2": inputs.Storage("B2", 90, 90, 2000, 500, 1, 50, None),
    }
    end = NOW + timedelta(hours=1)
    order = inputs.Order("b2", 75, NOW, end, False)
    monkeypatch.setattr(inputs.market, "read_prices", Mock(return_value=((), None)))
    assert inputs.site_base(c, units) == 420
    plans = inputs.allocation(c, units, {"b2": order}, NOW)
    assert list(plans) == ["b2"]
    (interval,) = plans["b2"].intervals
    assert (interval.start, interval.end, interval.power_w) == (NOW, end, 500)
    assert plans["b2"].remaining_wh == 0


def test_preview_price_series_respects_window_boundaries_and_retains_real_rates(
    make_input_rig, monkeypatch
):
    c, _ = make_input_rig()
    middle = NOW + timedelta(minutes=15)
    end = NOW + timedelta(minutes=30)
    tariffs = (
        MarketPrice(NOW - timedelta(minutes=15), NOW, 20),
        MarketPrice(NOW, middle, -5),
        MarketPrice(middle, end, 13),
        MarketPrice(end, end + timedelta(minutes=15), 99),
    )
    monkeypatch.setattr(
        inputs.market, "read_prices", Mock(return_value=(tariffs, None))
    )
    assert inputs.series(c, inputs.Order("b2", 60, NOW, end, True), NOW) == [
        {"start": NOW.isoformat(), "end": middle.isoformat(), "eur_per_mwh": -5},
        {"start": middle.isoformat(), "end": end.isoformat(), "eur_per_mwh": 13},
    ]


def test_new_b2_path_reserves_b1_overhead_before_the_site_meter_sees_it(
    make_input_rig, monkeypatch
):
    c, states = make_input_rig()
    states[GRID] = state(0)
    states[BATTERY] = state(0)
    outlet = "switch.b1_out"
    c.entry.subentries = {
        "b1": SimpleNamespace(
            data={
                CONF_LOAD_OUTPUT_OVERHEAD_W: 30,
                CONF_LOAD_OUTPUT_SWITCH: outlet,
            }
        ),
        "b2": SimpleNamespace(data={}),
        "chain": SimpleNamespace(data={CONF_CASCADE_MEMBER_IDS: ["b1", "b2"]}),
    }
    unit = inputs.Storage("B2", 90, 90, 2000, 500, 1, 50, None)
    order = inputs.Order("b2", 75, NOW, NOW + timedelta(hours=1), False)
    monkeypatch.setattr(inputs.market, "read_prices", Mock(return_value=((), None)))
    assert inputs.route_loads(c, "b2") == ((outlet, 30),)
    c.raw_config[gs.LIMIT] = 529
    below = inputs.allocation(c, {"b2": unit}, {"b2": order}, NOW)["b2"]
    assert below.intervals == () and below.remaining_wh == 500
    c.raw_config[gs.LIMIT] = 530
    exactly = inputs.allocation(c, {"b2": unit}, {"b2": order}, NOW)["b2"]
    assert len(exactly.intervals) == 1
    assert exactly.intervals[0].power_w == 500
    assert exactly.remaining_wh == 0

    # Ownership starts at wake, before B1 passthrough is reflected in the meter.
    c.grid_storage.owned.add("b2")
    states[GRID] = state(20)
    waking = inputs.allocation(c, {"b2": unit}, {"b2": order}, NOW)["b2"]
    assert waking.intervals == () and waking.remaining_wh == 500

    states[outlet] = state("on", NOW - timedelta(seconds=1))
    states[outlet].last_changed = NOW - timedelta(seconds=1)
    assert inputs.route_loads(c, "b2") == ()
    observed = inputs.allocation(c, {"b2": unit}, {"b2": order}, NOW)["b2"]
    assert observed.remaining_wh == 0


def test_forecast_reserves_shared_cascade_outputs_once(make_input_rig):
    c, states = make_input_rig()
    c.raw_config[gs.LIMIT] = 740
    states[GRID] = state(740)
    c.data = {
        "consumption_forecast": [
            {"t": NOW.isoformat(), "duration_h": 0.5, "ac_w": 100},
        ],
    }
    c.entry.subentries = {
        "chain": SimpleNamespace(data={CONF_CASCADE_MEMBER_IDS: ["b1", "b2", "b3"]}),
        "b3": SimpleNamespace(data={}),
    }
    for member, power in (("b1", 30), ("b2", 10)):
        output = f"switch.{member}_out"
        states[output] = state("on", NOW - timedelta(seconds=1))
        states[output].last_changed = NOW - timedelta(seconds=1)
        c.entry.subentries[member] = SimpleNamespace(
            data={CONF_LOAD_OUTPUT_OVERHEAD_W: power, CONF_LOAD_OUTPUT_SWITCH: output}
        )
    units = {
        key: inputs.Storage(key, 90, 90, 1500, 300, 1, 50, None) for key in ("b2", "b3")
    }
    end = NOW + timedelta(hours=1)
    orders = {key: inputs.Order(key, 70, NOW, end, False) for key in units}
    plans = inputs.allocation(c, units, orders, NOW, ())
    # Both chargers fit exactly during the profile then use the static fallback
    # for the uncovered half-hour, regardless of the live import reading.
    for plan in plans.values():
        assert plan.remaining_wh == 0
        assert plan.intervals[0].start == NOW
        assert plan.intervals[-1].end == end
        assert all(part.power_w == 300 for part in plan.intervals)

    c.raw_config[gs.LIMIT] = 739
    plans = inputs.allocation(c, units, orders, NOW, ())
    assert plans["b2"].remaining_wh == 0
    assert plans["b3"].remaining_wh == 150
