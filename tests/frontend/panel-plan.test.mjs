import { test } from "node:test";
import { dayBalance, dayValues } from "../../frontend/day-balance.js";
import assert from "node:assert/strict";
import {
  chargingPlans,
  HOUR,
  inSlot,
  planSeries,
  planWindows,
  selectionStops,
} from "../../frontend/panel-plan-model.js";

const start = Date.parse("2026-10-24T22:00:00Z");
const iso = (hours) => new Date(start + hours * HOUR).toISOString();
const forecast = [
  { t: iso(0), soc: 60 },
  { t: iso(0.5), soc: 58, feedin: 100 },
  { t: iso(1), soc: 50 },
];

test("the numeric outlook endpoint and ISO battery switch share a single microsecond stop", () => {
  const edge = "2026-12-29T22:21:00.562902Z";
  const t0 = "2026-12-29T22:00:00Z",
    t1 = "2026-12-29T23:00:00Z";
  const model = planSeries({
    state: "70",
    attributes: {
      forecast: [
        { t: t0, soc: 71 },
        { t: t1, soc: 70 },
      ],
      soc_outlook: {
        status: "estimated",
        soc: [71, 70.5],
        end_at: 1798582860.562902,
        end_soc: 70.96,
      },
      battery_power_forecast: [
        { start: t0, end: edge, charge_w: 0, discharge_w: 4.52 },
        { start: edge, end: t1, charge_w: 0, discharge_w: 36.08 },
      ],
    },
  });
  const stops = selectionStops(model, model, []);
  assert.deepEqual(stops, [
    Date.parse(t0),
    1798582860562902 / 1000,
    Date.parse(t1),
  ]);
  assert.equal(model.curve[1].time, stops[1]);
  assert.equal(inSlot(model.batteryPower, stops[1]).discharge_w, 36.08);
});

test("plan windows follow Berlin midnights across 23 and 25 hour days and cap elapsed horizons", () => {
  const hass = { config: { time_zone: "Europe/Berlin" } };
  for (const [first, duration] of [
    [start, 25],
    [Date.parse("2026-03-28T23:00:00Z"), 23],
  ]) {
    const bounds = { start: first, end: first + 30 * HOUR };
    const windows = planWindows(hass, bounds, false);
    assert.deepEqual(
      windows.map(({ id }) => id),
      ["today", "tomorrow", "24", "48"],
    );
    assert.equal(windows[0].end, first + duration * HOUR);
    assert.equal(windows[1].start, windows[0].end);
    assert.equal(windows[1].end, bounds.end);
    assert.equal(windows[2].end, first + 24 * HOUR);
    assert.equal(windows[3].end, bounds.end);
    assert.deepEqual(
      planWindows(hass, bounds, true).map((w) => w.id),
      ["24", "48"],
    );
  }
  assert.equal(
    planWindows(hass, { start, end: start + 168 * HOUR }, false).at(-1).id,
    "168",
  );
});

test("plan slots keep end-tagged feed-in independent of supply samples and price gaps", () => {
  const attributes = {
    forecast,
    soc_outlook: {
      status: "estimated",
      soc: [60, 59, 57],
      end_at: iso(0.25),
      end_soc: 59.5,
    },
    consumption_forecast: [
      {
        t: iso(0),
        duration_h: 0.5,
        ac_w: 12,
        loads_w: 10,
        dc24_w: 2,
        dc48_w: 4,
        pv_wh: 200,
        pv_p10_wh: 120,
        pv_p90_wh: 300,
        grid_import_wh: 15,
        grid_export_wh: 0,
      },
      {
        t: iso(0.5),
        duration_h: 0.5,
        pv_wh: 100,
        pv_p10_wh: null,
        pv_p90_wh: 200,
      },
    ],
    market_prices: [
      { start: iso(0), end: iso(0.25), eur_per_mwh: -8 },
      { start: iso(0.5), end: iso(1), eur_per_mwh: 0 },
    ],
  };
  const series = planSeries({ attributes });
  assert.deepEqual(
    series.curve.map((p) => p.soc),
    [60, 59.5, 59, 57],
  );
  assert.deepEqual(series.feedin, [
    { start, end: start + HOUR / 2, power_w: 100 },
  ]);
  const slot = inSlot(series.slots, start);
  assert.deepEqual(
    [slot.demand, slot.pv, slot.low, slot.high, slot.imported, slot.exported],
    [28, 400, 240, 600, 30, 0],
  );
  assert.equal(series.slots[1].low, undefined);
  assert.equal(series.slots[1].high, undefined);
  assert.equal(series.slots[1].demand, undefined);
  assert.equal(series.slots[1].imported, undefined);
  assert.equal(inSlot(series.prices, start).eur_per_mwh, -8);
  assert.equal(inSlot(series.prices, start + HOUR / 4), undefined);
  assert.equal(inSlot(series.prices, start + HOUR / 2).eur_per_mwh, 0);
  assert.deepEqual(
    selectionStops(series, series, [
      { schedule: [{ start: start + 300000, end: start + 600000 }] },
    ]).map((v) => (v - start) / 60000),
    [0, 5, 10, 15, 30, 60],
  );
  assert.equal(planSeries({ attributes, state: "unavailable" }), undefined);
  assert.equal(
    planSeries({ attributes: { forecast: [forecast[0], forecast[0]] } }),
    undefined,
  );
  assert.equal(
    planSeries({
      attributes: { forecast: [forecast[0], { t: iso(1), soc: null }] },
    }),
    undefined,
  );
  attributes.soc_outlook.soc[0] = 59;
  assert.deepEqual(
    planSeries({ attributes }).curve.map((p) => p.soc),
    [60, 58, 50],
  );
});

test("plan charge tracks use only active administrator-visible storage of the current entry", () => {
  const inventory = {
    entry_id: "plant",
    features: { grid_charge: true },
    devices: [
      { id: "B2", name: "Battery", entities: { grid_charge: "sensor.b2" } },
    ],
  };
  const interval = { start: iso(0.5), end: iso(1), power_w: 220 };
  const job = {
    entry_id: "plant",
    storage_id: "B2",
    active: true,
    intervals: [interval, { ...interval, power_w: 0 }],
  };
  const hass = {
    user: { is_admin: true },
    states: {
      "sensor.b2": { state: "waiting", attributes: { grid_charge: job } },
    },
  };
  assert.deepEqual(chargingPlans(hass, inventory), [
    {
      id: "B2",
      name: "Battery",
      schedule: [{ start: start + HOUR / 2, end: start + HOUR, power_w: 220 }],
    },
  ]);
  assert.deepEqual(
    chargingPlans({ ...hass, user: { is_admin: false } }, inventory),
    [],
  );
  assert.deepEqual(
    chargingPlans(hass, { ...inventory, entry_id: "other" }),
    [],
  );
  job.storage_id = "B1";
  assert.deepEqual(chargingPlans(hass, inventory), []);
  job.storage_id = "B2";
  job.active = false;
  assert.deepEqual(chargingPlans(hass, inventory), []);
});

test("today separates booked amounts from forecast, handles repeated local hours and never totals gaps", () => {
  const hass = { config: { time_zone: "Europe/Berlin" }, language: "de" };
  const grid = { actual_wh: 3250, coverage_hours: 3.5 };
  const day = {
    day: "2026-10-25",
    timezone: "Europe/Berlin",
    metrics: { grid_import: grid },
    gap_hours: 0,
  };
  const a = {
    forecast: [{ t: iso(3.5) }, { t: iso(25) }],
    daily: [
      {
        date: day.day,
        grid_import_kwh: 1.75,
        lost_surplus_kwh: 0.3,
        loads_kwh: 0.12,
      },
    ],
    realized: {
      date: day.day,
      lost_surplus_realized_kwh: 0.2,
      lost_surplus_today_kwh: 0.5,
    },
    operation_report: {
      days: [day],
      measured_until: iso(3.5),
      sources: { "load:one": "sensor.power" },
    },
  };
  const now = start + 4 * HOUR;
  const entry = (i) => dayValues(hass, a, now).entries[i];
  assert.deepEqual(entry(0), {
    label: "Netzbezug",
    past: 3.25,
    rest: 1.75,
    total: 5,
  });
  assert.equal(entry(1).total, undefined);
  a.loads = [{ load_id: "one" }];
  day.metrics["load:one"] = { actual_wh: 380, coverage_hours: 3.5 };
  assert.equal(entry(1).total, 0.5);
  a.loads.push({ load_id: "two" });
  a.operation_report.sources["load:two"] = "sensor.power";
  day.metrics["load:two"] = day.metrics["load:one"];
  assert.equal(entry(1).total, undefined);
  a.loads.pop();
  delete day.metrics["load:two"];
  a.cascades = [{ members: ["one"] }];
  assert.equal(entry(1).total, undefined);
  assert.equal(entry(2).total, 0.5);
  assert.match(dayBalance(hass, a, now), /Bisher.*Rest heute.*Gesamter Tag/);
  assert.equal(dayBalance(hass, a, start + 25 * HOUR), "");
  a.consumption_forecast = [
    { t: iso(3.5), duration_h: 0.5, grid_import_wh: 500 },
    { t: iso(4), duration_h: 21, grid_import_wh: 1250 },
  ];
  a.operation_report.measured_until = iso(3.5 + 1 / HOUR);
  grid.coverage_hours = 3.5 + 1 / HOUR;
  assert.ok(Math.abs(entry(0).total - (5 - 1 / HOUR)) < 1e-10);
  a.operation_report.measured_until = iso(3.75);
  grid.coverage_hours = 3.75;
  assert.equal(entry(0).rest, 1.5);
  assert.equal(entry(0).total, 4.75);
  grid.coverage_hours = 2.5;
  assert.equal(entry(0).past, undefined);
  assert.equal(entry(0).total, undefined);
  assert.equal(entry(0).rest, 1.75);
  a.realized.date = "2026-10-24";
  assert.equal(entry(2).total, undefined);
  a.realized.date = day.day;
  a.forecast[1].t = iso(24);
  assert.equal(entry(2).total, undefined);
  a.daily[0].date = "2026-10-26";
  assert.equal(dayBalance(hass, a, now), "");
});
