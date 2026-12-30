import assert from "node:assert/strict";
import { test } from "node:test";
import {
  PlanHistory,
  displayedHistory,
  recordedAt,
  recordedSeries,
  todayWindow,
} from "../../frontend/plan-history.js";
import { planCharts } from "../../frontend/panel-plan-charts.js";

const hour = 3600000;
const day = Date.parse("2026-12-29T23:00:00Z");
const datum = (time, s, unit) => ({
  lu: time / 1000,
  s: String(s),
  a: { unit_of_measurement: unit },
});

test("whole today uses both Berlin midnights independently from forecast bounds", () => {
  const hass = { config: { time_zone: "Europe/Berlin" } };
  for (const [clock, start, hours] of [
    ["2026-10-25T10:00:00Z", "2026-10-24T22:00:00Z", 25],
    ["2026-03-29T10:00:00Z", "2026-03-28T23:00:00Z", 23],
    ["2026-12-30T14:00:00Z", "2026-12-29T23:00:00Z", 24],
  ]) {
    const from = Date.parse(start);
    assert.deepEqual(todayWindow(hass, Date.parse(clock)), {
      id: "today-full",
      start: from,
      end: from + hours * hour,
    });
  }
});

test("historical signals keep original intervals and gaps with independent signs and units", () => {
  const until = day + 50000;
  const samples = {
    net: [
      datum(day, 30, "W"),
      datum(day + 3210, -0.5, "kW"),
      datum(day + 7330, "unavailable", "W"),
      datum(day + 10900, "0", "W"),
      datum(day + 12000, "120", "Wh"),
    ],
    battery: [datum(day + 4000, -44, "W")],
    solar: [datum(day + 3000, 0, "W")],
    soc: [datum(day, 72.4, "%"), datum(day + 8000, 101, "%")],
    alien: [datum(day, 644, "W")],
  };
  const roles = { grid: "net", power: "battery", pv: "solar", soc: "soc" };
  const series = recordedSeries(samples, roles, day, until);
  assert.deepEqual(
    series.imported.map(({ start, value }) => [start - day, value]),
    [
      [0, 30],
      [3210, 0],
      [10900, 0],
    ],
  );
  assert.equal(recordedAt(series.exported, day + 3210), 500);
  assert.equal(recordedAt(series.imported, day + 7330), undefined);
  assert.equal(recordedAt(series.imported, day + 12000), undefined);
  assert.equal(recordedAt(series.batteryDischarge, day + 3999), undefined);
  assert.equal(recordedAt(series.batteryDischarge, day + 4000), 44);
  assert.equal(recordedAt(series.batteryCharge, until), undefined);
  assert.equal(recordedAt(series.pv, day + 3000), 0);
  assert.equal(recordedAt(series.soc, day + 7999), 72.4);
  assert.equal(recordedAt(series.soc, day + 8000), undefined);
  assert.equal(series.alien, undefined);
});

test("smoothing changes only closely spaced chart values and preserves gaps and dense extrema", () => {
  const range = { start: 0, end: 100000 };
  const short = [
    { start: 0, end: 1000, value: 0 },
    { start: 1000, end: 2000, value: 200 },
    { start: 2000, end: 24000, value: 0 },
    { start: 26000, end: 30000, value: 73 },
  ];
  const plot = displayedHistory(short, range);
  assert.equal(plot.length, 2);
  assert.equal(plot[0][1].value, 180);
  assert.equal(plot[1][0].value, 73);
  assert.equal(recordedAt(short, 1000), 200);
  assert.equal(recordedAt(short, 25000), undefined);

  const data = Array.from({ length: 8000 }, (_, i) => ({
    start: 2 * i,
    end: 2 * i + 2,
    value: i === 1235 ? 500 : 50,
  }));
  const [dense] = displayedHistory(data, range);
  assert.ok(dense.length < data.length);
  assert.ok(
    dense.some((sample) => sample.start === 2470 && sample.value > 400),
  );
  assert.equal(dense.at(-1).end, 16000);
});

test("today fetch discards outdated grants and extends history only while active", async (t) => {
  t.mock.timers.enable({ apis: ["Date", "setTimeout"], now: day + hour });
  const calls = [];
  const pending = [];
  const hass = {
    callWS: (message) =>
      new Promise((resolve) => {
        calls.push(message);
        pending.push(resolve);
      }),
  };
  const range = { id: "today-full", start: day, end: day + 24 * hour };
  const inventory = (ids) => ({ devices: [{ kind: "main", entities: ids }] });
  const first = inventory({ grid: "sensor.grid", demand: "sensor.private" });
  const current = inventory({ soc: "sensor.soc" });
  const view = new PlanHistory();
  let renders = 0;
  const render = () => renders++;
  try {
    assert.equal(view.watch(hass, first, range, render).status, "loading");
    assert.deepEqual(calls[0].entity_ids, ["sensor.grid"]);
    assert.equal(Date.parse(calls[0].start_time), day);
    view.watch(hass, current, range, render);
    pending[0]({ "sensor.grid": [datum(day, 999, "W")] });
    await Promise.resolve();
    assert.equal(renders, 0);
    pending[1]({ "sensor.soc": [datum(day, 50, "%")] });
    await Promise.resolve();
    assert.equal(renders, 1);
    assert.equal(recordedAt(view.data.series.soc, day), 50);
    t.mock.timers.tick(60000);
    assert.equal(Date.parse(calls[2].start_time), day + hour - 60000);
    assert.deepEqual(calls[2].entity_ids, ["sensor.soc"]);
    pending[2]({
      "sensor.soc": [
        datum(day + hour - 60000, 50, "%"),
        datum(day + hour, 55, "%"),
      ],
    });
    await Promise.resolve();
    assert.equal(recordedAt(view.data.series.soc, day), 50);
    assert.equal(recordedAt(view.data.series.soc, day + hour), 55);
    assert.deepEqual(
      view.data.series.soc.map((s) => s.start),
      [day, day + hour],
    );
    t.mock.timers.tick(60000);
    pending[3]({});
    await Promise.resolve();
    assert.equal(view.data.series.soc, undefined);
    const empty = inventory({});
    const untracked = view.watch(hass, empty, range, render);
    t.mock.timers.tick(60000);
    assert.equal(view.data.until, untracked.until + 60000);
    assert.equal(view.data.status, "missing");
    view.stop();
    t.mock.timers.tick(120000);
    assert.equal(calls.length, 4);
  } finally {
    view.stop();
  }
});

test("today plots measured and forecast geometry on the same axis without joining gaps", () => {
  const range = { start: 0, end: 1000 };
  const curve = [
    { time: 0, soc: 40 },
    { time: 1000, soc: 60 },
  ];
  const model = {
    curve,
    slots: [{ start: 0, end: 1000, imported: 120 }],
    prices: [],
    batteryPower: [],
  };
  const history = {
    until: 400,
    series: {
      soc: [
        { start: 100, end: 200, value: 35 },
        { start: 300, end: 400, value: 42 },
      ],
      imported: [{ start: 100, end: 200, value: 300 }],
    },
  };
  const plot = planCharts(
    { language: "en" },
    (key) => key,
    model,
    range,
    history,
  );
  assert.match(
    plot.soc(),
    /class="bp-stroke bp-projected"[^>]+points="400,52 1000,40"/,
  );
  assert.match(plot.soc(), /class="bp-observed" d="M100 65H200M300 58H400"/);
  assert.match(
    plot.imported(),
    /class="bp-area bp-projected" x="400" width="600"/,
  );
  assert.match(plot.imported(), /class="bp-observed" d="M100 0H200"/);
});
