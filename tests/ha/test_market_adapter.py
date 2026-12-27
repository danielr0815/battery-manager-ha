"""Optional EPEX series through HA configuration, planning and diagnostics."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from homeassistant.util import dt as dt_util
from test_coordinated_actuation import rig as rig
from test_reserve_policy import configure, update

from custom_components.battery_manager.market import (
    CONF_MARKET_ENABLED,
    CONF_MARKET_ENTITY,
    price_entity,
    read_prices,
)
from custom_components.battery_manager.sensor import BatteryManagerSocForecastSensor

ENTITY = "sensor.epex_spot_data_price"


def rows(now, field="price_eur_per_mwh", values=(100, 300, 100)):
    return [
        {
            "start_time": (now + timedelta(hours=i)).isoformat(),
            "end_time": (now + timedelta(hours=i + 1)).isoformat(),
            field: value,
        }
        for i, value in enumerate(values)
    ]


def publish(hass, data, state="100", entity=ENTITY):
    hass.states.async_set(
        entity, state, {"unit_of_measurement": "EUR/MWh", "data": data}
    )


@pytest.mark.parametrize(
    "field,values",
    [
        ("price_eur_per_mwh", (100, 300, -100)),
        ("price_ct_per_kwh", (10, 30, -10)),
        ("price_per_kwh", (0.1, 0.3, -0.1)),
    ],
)
async def test_units_negative_prices_and_automatic_source(hass, field, values):
    now = dt_util.now()
    publish(hass, rows(now, field, values))
    prices, diag = read_prices(hass, {}, now)
    assert [p.eur_per_mwh for p in prices] == [100, 300, -100]
    assert diag["entity_id"] == ENTITY
    assert diag["status"] == "available"
    assert len(diag["preferred_intervals"]) == 1
    assert diag["preferred_intervals"][0]["eur_per_mwh"] == 300


async def test_explicit_source_disable_and_ambiguous_autodiscovery(hass):
    now = dt_util.now()
    publish(hass, rows(now))
    publish(hass, rows(now), entity="sensor.epex_spot_other")
    assert price_entity(hass, {}) is None
    prices, diag = read_prices(hass, {}, now)
    assert not prices
    assert diag["status"] == "ambiguous"
    assert diag["coverage_intervals"] == diag["source"]["coverage_intervals"] == []
    assert diag["source"]["value"] is None
    assert read_prices(hass, {CONF_MARKET_ENTITY: ENTITY}, now)[0]
    assert not read_prices(
        hass, {CONF_MARKET_ENABLED: False, CONF_MARKET_ENTITY: ENTITY}, now
    )[0]


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        [],
        [{}],
        [None],
        list(range(401)),
        [{"start_time": "bad", "end_time": "bad"}],
        [
            {
                "start_time": "2026-10-02T10:00:00",
                "end_time": "2026-10-02T11:00:00",
                "price_per_kwh": 0.1,
            }
        ],
    ],
)
async def test_malformed_series_falls_back_without_failing_planning(hass, data):
    now = dt_util.now()
    publish(hass, data)
    prices, diag = read_prices(hass, {}, now)
    assert not prices
    assert diag["status"] in ("invalid", "unavailable")
    assert diag["coverage_intervals"] == diag["source"]["coverage_intervals"] == []
    assert diag["source"]["value"] is None
    _, explicit = read_prices(hass, {CONF_MARKET_ENTITY: ENTITY}, now)
    assert explicit["source"]["value"] is None
    assert explicit["coverage_intervals"] == []


@pytest.mark.parametrize(
    "variant",
    ["nan", "infinite", "overlap", "reversed", "long", "missing_end", "missing_price"],
)
async def test_reject_ambiguous_or_nonfinite_intervals(hass, variant):
    now = dt_util.now()
    data = rows(now)
    if variant in ("nan", "infinite"):
        data[0]["price_eur_per_mwh"] = float("nan" if variant == "nan" else "inf")
    elif variant == "overlap":
        data[1] = data[0].copy()
    elif variant == "reversed":
        data[0]["end_time"] = (now - timedelta(hours=1)).isoformat()
    elif variant == "long":
        data[0]["end_time"] = (now + timedelta(hours=2)).isoformat()
    elif variant == "missing_end":
        del data[0]["end_time"]
    else:
        del data[0]["price_eur_per_mwh"]
    publish(hass, data)
    prices, diag = read_prices(hass, {}, now)
    assert not prices
    assert diag["status"] == "invalid"


@pytest.mark.parametrize("offset", [-48, 96])
async def test_expired_or_unrelated_future_series_is_not_used(hass, offset):
    now = dt_util.now()
    publish(hass, rows(now + timedelta(hours=offset)))
    prices, diag = read_prices(hass, {}, now)
    assert not prices
    assert diag["status"] == "expired"
    assert price_entity(hass, {}, now) is None
    assert diag["automatic_candidates"] == diag["preferred_intervals"] == []
    assert diag["source"]["value"] is None
    assert diag["source"]["fallback"] == "energy_only"
    assert diag["source"]["coverage_intervals"] == diag["coverage_intervals"]
    if offset < 0:
        assert diag["entity_id"] == diag["source"]["entity_id"] == ENTITY
        assert len(diag["coverage_intervals"]) == 1
        assert (
            datetime.fromisoformat(diag["coverage_start"]).timestamp()
            == (now + timedelta(hours=offset)).timestamp()
        )
        assert (
            datetime.fromisoformat(diag["coverage_end"]).timestamp()
            == (now + timedelta(hours=offset + 3)).timestamp()
        )
        publish(hass, rows(now - timedelta(days=1)), entity="sensor.epex_spot_other")
        prices, diag = read_prices(hass, {}, now)
        assert not prices
        assert diag["entity_id"] is diag["source"]["entity_id"] is None
        assert diag["coverage_intervals"] == []
    else:
        assert diag["coverage_intervals"] == []
        prices, explicit = read_prices(hass, {CONF_MARKET_ENTITY: ENTITY}, now)
        assert not prices
        assert explicit["source"]["value"] is None
        assert explicit["coverage_intervals"] == []


@pytest.mark.parametrize("state", ["unknown", "unavailable"])
async def test_unavailable_sensor_attributes_cannot_keep_stale_prices_alive(
    hass, state
):
    now = dt_util.now()
    publish(hass, rows(now), state)
    assert read_prices(hass, {}, now)[0] == ()


async def test_gaps_remain_unknown_and_out_of_order_series_is_sorted(hass):
    now = dt_util.now()
    data = rows(now)
    publish(hass, [data[2], data[0]])
    prices, diag = read_prices(hass, {}, now)
    assert diag["status"] == "available"
    assert prices[0].end < prices[1].start


@pytest.mark.parametrize("series", ["gap", "expired"])
async def test_market_coverage_source_and_economic_fallback(rig, hass, freezer, series):
    freezer.move_to("2026-10-02T08:30:00Z")
    now = dt_util.utcnow()
    c, *_ = rig
    configure(c, hass, 80, sun=1)
    c.raw_config[CONF_MARKET_ENTITY] = ENTITY
    start = now - timedelta(hours=1, minutes=30)
    if series == "expired":
        start -= timedelta(days=1)
    first, _, last = rows(start, values=(100, 200, 300))
    publish(hass, [last, first])

    prices, diagnosis = read_prices(hass, c.raw_config, now)
    await update(c)
    attributes = BatteryManagerSocForecastSensor(c).extra_state_attributes
    market = attributes["reserve"]["market"]
    assert [row for row in attributes["source_health"] if row["role"] == "market"] == [
        market["source"]
    ]
    assert c._last_planner_recording[1].market_prices == prices
    expected = json.loads(
        (Path(__file__).parents[1] / "fixtures" / "market-coverage.json").read_text()
    )[series]

    def instants(intervals):
        return [
            {
                key: datetime.fromisoformat(value).timestamp()
                for key, value in item.items()
            }
            for item in intervals
        ]

    for report in (diagnosis, market, diagnosis["source"], market["source"]):
        assert report["entity_id"] == ENTITY
        assert report["status"] == ("available" if series == "gap" else "expired")
        assert instants(report["coverage_intervals"]) == instants(expected)
        assert report.get("coverage_start") is report.get("coverage_end") is None
    assert diagnosis["source"]["value"] is market["source"]["value"] is None

    if series == "gap":
        assert [price.eur_per_mwh for price in prices] == [100, 300]
        assert prices[0].end < now < prices[1].start
        assert prices[0].start == start
        assert prices[1].end == start + timedelta(hours=3)
    else:
        assert (
            diagnosis["source"]["fallback"]
            == market["source"]["fallback"]
            == "energy_only"
        )
        assert not prices


async def test_coordinator_captures_prices_and_publishes_market_diagnostics(
    rig, hass, freezer
):
    freezer.move_to("2026-10-02T08:00:00Z")
    c, *_ = rig
    configure(c, hass, 80, sun=1)
    publish(hass, rows(dt_util.now()))
    assert ENTITY in c._tracked_entities()
    result = await update(c)
    assert result["reserve"]["market"]["status"] == "available"
    assert result["reserve"]["market"]["avoided_grid_import_wh"] >= 0
    assert c._last_planner_recording[1].market_prices[1].eur_per_mwh == 300
    # Disabling affects both the next immutable input snapshot and listeners.
    c.raw_config[CONF_MARKET_ENABLED] = False
    assert ENTITY not in c._tracked_entities()
    result = await update(c)
    assert not c._last_planner_recording[1].market_prices
    assert not result["reserve"]["market"]["enabled"]


@pytest.mark.parametrize("gap", [False, True])
async def test_market_coverage_across_repeated_hour(hass, gap):
    await hass.config.async_set_time_zone("Europe/Berlin")
    start = datetime.fromisoformat("2026-10-24T23:30:00Z")
    first, middle, last = rows(start)
    publish(hass, [last, first] if gap else [last, middle, first])
    boundary = start + timedelta(hours=1)
    prices, diag = read_prices(hass, {}, boundary)
    assert len(prices) == (2 if gap else 3)
    assert diag["source"]["value"] == (None if gap else "100")
    intervals = diag["coverage_intervals"]
    assert intervals == diag["source"]["coverage_intervals"]
    if gap:
        assert len(intervals) == 2
        assert intervals[0]["end"] == "2026-10-25T02:30:00+02:00"
        assert intervals[1]["start"] == "2026-10-25T02:30:00+01:00"
    else:
        assert intervals == [
            {
                "start": "2026-10-25T01:30:00+02:00",
                "end": "2026-10-25T03:30:00+01:00",
            }
        ]
        for report in (diag, diag["source"]):
            assert report["coverage_start"] == intervals[0]["start"]
            assert report["coverage_end"] == intervals[0]["end"]
    prices, expired = read_prices(hass, {}, start + timedelta(hours=3))
    assert not prices
    assert expired["status"] == "expired"
    assert expired["coverage_intervals"] == intervals
    assert expired["source"]["value"] is None
