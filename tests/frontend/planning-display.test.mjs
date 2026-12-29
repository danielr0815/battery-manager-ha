import { test } from "node:test";
import assert from "node:assert/strict";
import { remainingConsumption } from "../../frontend/compact-series.js";
import {
  balanceTotals,
  forecastWindow,
  HOUR,
  planInterval,
  planQuery,
  planSeries,
  planWindows,
  selectionStops,
} from "../../frontend/panel-plan-model.js";
import { switchingLanes } from "../../frontend/switching.js";
import { instantMs } from "../../frontend/time.js";

const hass = { config: { time_zone: "Europe/Berlin" } };
const first = "2026-12-29T21:53:39.759579+01:00";
const boundary = "2026-12-29T22:00:00+01:00";
const last = "2026-12-29T23:00:00+01:00";
const firstDuration = 0.10562233916666668;

test("consumption and planning join exact HA microsecond edges and preserve a one-microsecond gap", () => {
  const values = [first, boundary].map((t, i) => ({
    t,
    duration_h: i ? 1 : firstDuration,
    ac_w: 800,
    dc24_w: 100,
    dc48_w: 100,
    loads_w: 0,
  }));
  const attributes = {
    forecast: [first, boundary, last].map((t) => ({ t, soc: 51 })),
    consumption_forecast: values,
    switching_schedule: [{ start: first, end: boundary, inverter_on: true }],
  };
  const series = planSeries({ attributes });
  const switchLanes = switchingLanes(
    attributes,
    series.start,
    series.end,
    false,
    (key) => key,
    instantMs,
  );
  assert.equal(series.slots[0].end, series.slots[1].start);
  assert.deepEqual(selectionStops(series, series, switchLanes), [
    instantMs(first),
    instantMs(boundary),
    instantMs(last),
  ]);
  assert.equal(remainingConsumption(hass, values).power, 1000);
  assert.ok(
    Math.abs(remainingConsumption(hass, values).energy - (1 + firstDuration)) <
      1e-10,
  );

  values[1].t = "2026-12-29T22:00:00.000001+01:00";
  const withGap = planSeries({ attributes });
  assert.equal(remainingConsumption(hass, values).energy, undefined);
  assert.deepEqual(selectionStops(withGap, withGap, switchLanes), [
    instantMs(first),
    instantMs(boundary),
    instantMs(values[1].t),
    instantMs(last),
  ]);
});

test("balance integrates four independent plan flows on a complete clipped interval and keeps gaps unknown", () => {
  const at = Date.parse(boundary);
  const iso = (hours) => new Date(at + hours * HOUR).toISOString();
  const values = [
    {
      t: iso(0),
      duration_h: 0.5,
      grid_import_wh: 23,
      grid_export_wh: 3.6,
      grid_export_adjustment_wh: -3.6,
      feedin_wh: 0,
      battery_charge_wh: 90,
      battery_discharge_wh: 25,
    },
    {
      t: iso(0.5),
      duration_h: 1.5,
      grid_import_wh: 5e-10,
      grid_export_wh: 8,
      grid_export_adjustment_wh: -2,
      feedin_wh: 5,
      battery_charge_wh: 0,
      battery_discharge_wh: 45,
    },
  ];
  const attributes = {
    forecast: [0, 0.5, 2].map((hour) => ({ t: iso(hour), soc: 40 })),
    consumption_forecast: values,
  };
  const range = { start: at + HOUR / 4, end: at + HOUR };
  const { slots } = planSeries({ attributes });
  assert.deepEqual(
    [slots[0].batteryCharge, slots[0].batteryDischarge, slots[1].imported],
    [180, 50, 0],
  );
  assert.deepEqual(balanceTotals(slots, range), {
    imported: 0.0115,
    exported: (1.8 + 8 / 3) / 1000,
    batteryCharge: 0.045,
    batteryDischarge: 0.0275,
  });
  assert.deepEqual(balanceTotals(slots.slice(0, 1), range), {
    imported: undefined,
    exported: undefined,
    batteryCharge: undefined,
    batteryDischarge: undefined,
  });

  values[1].battery_charge_wh = null;
  const partlyKnown = planSeries({ attributes });
  assert.equal(
    balanceTotals(partlyKnown.slots, range).batteryCharge,
    undefined,
  );
  assert.equal(
    balanceTotals(partlyKnown.slots, range).batteryDischarge,
    0.0275,
  );
});

test("a compact custom hours window uses the same range in planning and caps at the available plan", () => {
  const start = instantMs(first);
  const plan = { start, end: start + 30 * HOUR };
  const custom = forecastWindow(plan, 25.5);
  assert.deepEqual(custom, { id: "25.5", start, end: start + 25.5 * HOUR });
  assert.deepEqual(
    planWindows(hass, plan, false, custom.id).find(
      ({ id }) => id === custom.id,
    ),
    custom,
  );
  const short = forecastWindow(plan, 48);
  assert.equal(short.end, plan.end);
  assert.equal(
    planWindows(hass, plan, false, "48").find(({ id }) => id === "48").end,
    short.end,
  );
  assert.equal(forecastWindow(plan, -2), undefined);
  assert.equal(planInterval("0"), null);
  assert.equal(planInterval("Infinity"), null);
  assert.equal(planInterval("tomorrow"), "tomorrow");
  assert.equal(planInterval("25.50"), "25.5");
  assert.equal(planQuery(start, custom.id), `?at=${start}&window=25.5`);
});

test("calendar plan windows retain fractional millisecond ends on either side of midnight", () => {
  const start = instantMs("2026-12-29T22:00:00.123456+01:00");
  const sameDayEnd = instantMs("2026-12-29T23:00:00.123456+01:00");
  const beforeMidnight = instantMs("2026-12-29T23:59:59.999999+01:00");
  const midnight = instantMs("2026-12-30T00:00:00+01:00");
  const nextDayEnd = instantMs("2026-12-30T12:00:00.123456+01:00");
  const days = (start, end) =>
    planWindows(hass, { start, end }, false).filter(({ id }) =>
      ["today", "tomorrow"].includes(id),
    );
  assert.deepEqual(days(start, sameDayEnd), [
    { id: "today", start, end: sameDayEnd },
  ]);
  assert.deepEqual(days(start, beforeMidnight), [
    { id: "today", start, end: beforeMidnight },
  ]);
  for (const dayStart of [start, beforeMidnight])
    assert.deepEqual(days(dayStart, nextDayEnd), [
      { id: "today", start: dayStart, end: midnight },
      { id: "tomorrow", start: midnight, end: nextDayEnd },
    ]);
});
