import { test } from "node:test";
import assert from "node:assert/strict";
import {
  authorizedHass,
  subscribeInventory,
} from "../../frontend/panel-data.js";
import { deviceRows, powerFlow, upcoming } from "../../frontend/panel-model.js";

test("inventory sharing discards obsolete responses, disconnected data and earlier permissions", async () => {
  const ready = [];
  let refresh,
    unsubscribed = 0;
  const connection = new EventTarget();
  connection.subscribeMessage = async (callback) => {
    refresh = callback;
    return () => {
      unsubscribed++;
    };
  };
  const hass = {
    connection,
    user: { id: "a", is_admin: true },
    callWS: () => new Promise((resolve) => ready.push(resolve)),
  };
  const responses = [];
  hass.states = { plan: {}, presence: {}, quality: {} };
  const allowed = {
    devices: [
      {
        entities: {
          forecast: "plan",
          presence: "presence",
          quality: "quality",
        },
      },
    ],
  };
  assert.equal(
    authorizedHass(hass, allowed).states.quality,
    hass.states.quality,
  );
  allowed.devices[0].entities = { forecast: "plan" };
  assert.deepEqual(Object.keys(authorizedHass(hass, allowed).states), ["plan"]);
  const first = subscribeInventory(hass, (value) =>
    responses.push(value?.entry_id),
  );
  const other = subscribeInventory(hass, (value) =>
    responses.push(value?.entry_id),
  );
  await Promise.resolve();
  assert.equal(ready.length, 1);
  const updated = refresh();
  ready[1]({ entry_id: "active", devices: [] });
  await updated;
  ready[0]({ entry_id: "old", devices: [] });
  await Promise.resolve();
  assert.deepEqual(responses, ["active", "active"]);
  connection.dispatchEvent(new Event("disconnected"));
  assert.deepEqual(responses.slice(-2), [undefined, undefined]);
  connection.dispatchEvent(new Event("ready"));
  const restricted = subscribeInventory(
    { ...hass, user: { id: "a", is_admin: false } },
    (value) => responses.push(value?.entry_id),
  );
  await Promise.resolve();
  first();
  other();
  ready[2]({ entry_id: "private", devices: [] });
  ready[3]({ entry_id: "public", devices: [] });
  await Promise.resolve();
  restricted();
  assert.deepEqual(responses, [
    "active",
    "active",
    undefined,
    undefined,
    "public",
  ]);
  assert.equal(unsubscribed, 2);
});
test("power flow uses measured signed watts once and withholds stale or assumed data", () => {
  const main = {
    entities: {
      grid_import: "import",
      grid_export: "export",
      grid: "meter",
      power: "battery",
      house: "load",
      pv: "solar",
    },
  };
  const value = (n, unit = "W") => ({
    state: String(n),
    last_updated: new Date().toISOString(),
    attributes: { unit_of_measurement: unit },
  });
  const hass = {
    states: {
      import: value(40),
      export: value(100),
      meter: value(-65),
      battery: value(-0.2, "kW"),
      load: value(300),
      solar: value(94, "Wh"),
    },
  };
  const attributes = {
    source_health: [{ entity_id: "load", status: "stale" }],
  };
  assert.deepEqual(powerFlow(hass, main, attributes), {
    grid: -65,
    grid_import: 40,
    grid_export: 100,
    power: -200,
  });
  const reported = Date.parse(hass.states.battery.last_updated);
  assert.equal(powerFlow(hass, main, attributes, reported + 30000).power, -200);
  assert.equal(
    powerFlow(hass, main, attributes, reported + 30001).power,
    undefined,
  );
  hass.states.meter.attributes.assumed_state = true;
  assert.equal(powerFlow(hass, main, attributes).grid, -60);
  delete hass.states.export;
  assert.equal(powerFlow(hass, main, attributes).grid, undefined);
});
test("sleeping battery observations stay distinct from live SOC, forecasts and another order", () => {
  const start = "2026-10-25T02:25:00Z";
  const charge = {
    entry_id: "house",
    storage_id: "B2",
    cached_soc: 52,
    cached_soc_at: start,
    active: true,
    planned_start: start,
  };
  const hass = {
    language: "en",
    states: {
      plan: { state: "94" },
      sensor: { state: "0", attributes: { unit_of_measurement: "%" } },
      job: { state: "waiting", attributes: { grid_charge: charge } },
    },
  };
  const inventory = {
    entry_id: "house",
    devices: [
      {
        kind: "main",
        id: "main",
        entities: { soc: "sensor", forecast: "plan" },
      },
      {
        kind: "storage",
        id: "B2",
        name: "B2",
        entities: { grid_charge: "job" },
      },
    ],
  };
  const rows = deviceRows(hass, inventory);
  assert.equal(rows[0].level, 0);
  assert.equal(rows[1].level, 52);
  assert.match(rows[1].storedText, /Last reading/);
  assert.equal(upcoming(hass, rows, {}, Date.parse(start) - 1)[0].title, "B2");
  assert.deepEqual(upcoming(hass, rows, {}, Date.parse(start)), []);
  charge.storage_id = "B1";
  assert.equal(deviceRows(hass, inventory)[1].level, undefined);
});
