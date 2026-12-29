import { test } from "node:test";
import assert from "node:assert/strict";
import { remainingConsumption } from "../../frontend/compact-series.js";
import { targets, summaryFor } from "../../frontend/compact-summary.js";

test("compact daily energy clips actual HA days and preserves gaps and unknown layers", () => {
  const hass = { config: { time_zone: "Europe/Berlin" } };
  const slot = (t, duration_h) => ({
    t,
    duration_h,
    ac_w: 600,
    dc24_w: 100,
    dc48_w: 100,
    loads_w: 200,
  });
  for (const [t, hours] of [
    ["2027-03-27T23:00:00Z", 23],
    ["2027-10-30T22:00:00Z", 25],
  ]) {
    assert.deepEqual(remainingConsumption(hass, [slot(t, 28)]), {
      energy: hours,
      power: 1000,
    });
  }
  const first = slot("2027-10-20T20:45:00Z", 0.5);
  const last = slot("2027-10-20T21:15:00Z", 1);
  assert.equal(remainingConsumption(hass, [first, last]).energy, 1.25);
  assert.equal(
    remainingConsumption(hass, [first, { ...last, t: "2027-10-20T21:30:00Z" }])
      .energy,
    undefined,
  );
  assert.equal(
    remainingConsumption(hass, [first, { ...last, loads_w: null }]).energy,
    undefined,
  );
  assert.equal(
    remainingConsumption(hass, [
      { ...first, ac_w: 0, loads_w: 0, dc24_w: 0, dc48_w: 0 },
    ]).energy,
    0,
  );
});

test("compact device selection preserves identities across duplicate names and hidden cascades", () => {
  const devices = [
    { kind: "cascade", id: "chain", members: ["b1", "b2"], terminal: "last" },
    { kind: "storage", id: "b1" },
    { kind: "storage", id: "b2" },
    { kind: "load", id: "last" },
    { kind: "storage", id: "foreign", cascade_managed: true },
    { kind: "load", id: "free" },
    ...Array.from({ length: 110 }, (_, i) => ({
      kind: "appliance",
      name: "Washer",
      id: `unit-${i}`,
    })),
  ];
  assert.deepEqual(
    targets("loads", devices).map((d) => d.id),
    ["free"],
  );
  assert.deepEqual(
    targets("cascade", devices).map((d) => d.id),
    ["chain", "b1", "b2", "last"],
  );
  assert.deepEqual(
    targets("appliances", devices, ["unit-109"]).map((d) => d.id),
    ["unit-109"],
  );
});

test("compact forecast separates measured SOC from the conditional minimum and stale plans", () => {
  const roles = { forecast: "sensor.prediction", soc: "sensor.actual" };
  const inventory = {
    entry_id: "plant",
    devices: [{ id: "main", name: "Main", kind: "main", entities: roles }],
  };
  const plan = {
    state: "89",
    attributes: {
      forecast: [
        { t: "2031-02-01T10:00:00Z", soc: 60 },
        { t: "2031-02-01T11:00:00Z", soc: 35 },
      ],
      soc_outlook: {
        status: "estimated",
        soc: [60, 48],
        end_at: "2031-02-01T10:50:00Z",
        end_soc: 42,
      },
    },
  };
  const hass = {
    language: "en",
    states: {
      [roles.soc]: { state: "67", attributes: { unit_of_measurement: "%" } },
    },
  };
  const quality = { invalid: false, info: {} };
  const summary = () =>
    summaryFor({
      kind: "forecast",
      hass,
      quality,
      inventory,
      roles,
      plan,
      devices: [],
      config: { hours: 48 },
    });
  assert.equal(summary().value, "SOC 67 %");
  assert.match(summary().lines[0], /Expected minimum 42 %/);
  assert.match(summary().chart, /polyline/);
  hass.states[roles.soc].attributes.restored = true;
  assert.equal(summary().value, "SOC —");
  delete hass.states[roles.soc];
  assert.equal(summary().value, "SOC —");
  quality.invalid = true;
  assert.equal(summary().chart, undefined);
  assert.equal(summary().lines.length, 0);
  assert.match(summary().warning, /No current plan/);
});
