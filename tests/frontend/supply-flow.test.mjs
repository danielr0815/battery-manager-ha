import assert from "node:assert/strict";
import { test } from "node:test";
import { meterHealth, powerFlow } from "../../frontend/panel-model.js";
import { supplyFlow } from "../../frontend/supply-flow.js";

const now = Date.parse("2030-07-01T10:00:00Z");
const at = (age) => new Date(now - age).toISOString();
const reading = (value, unit = "W", age = 0, attrs = {}) => ({
  state: String(value),
  attributes: { unit_of_measurement: unit, ...attrs },
  last_updated: at(age),
});
const confirmed = (state, age = 0) => ({
  state,
  status: "confirmed",
  reported_at: (now - age) / 1000,
  age_seconds: age / 1000,
});
const paths = ["psu24", "psu48", "dcdc"];

function site() {
  const states = {
    grid: reading(201),
    ac_pv: reading(0),
    ac_input: reading(12),
    ac_output: reading(29),
    power: reading(0),
    dc_exchange: reading(-0.015, "kW"),
    psu24: reading(47),
    psu48: reading(0.051, "kW"),
    dc24: reading(41),
    dc48: reading(46),
    dcdc_input: reading(0),
    dcdc_output: reading(0),
    quality: {
      state: "95",
      attributes: {
        supply: {
          feedback: {
            psu24: confirmed(true),
            psu48: confirmed(true),
            dcdc: confirmed(false),
          },
          psu48_power_source: "estimate",
          estimated_power_w: 960,
        },
      },
    },
  };
  const entities = Object.fromEntries(
    Object.keys(states).map((id) => [id, id]),
  );
  entities.ac_grid = "grid";
  const main = {
    entities,
    supply: [...paths],
    supply_feedback: [...paths],
    psu_inputs_complete: true,
    supply_complete: true,
  };
  const hass = { states, batteryManagerInventory: { entry_id: "plant" } };
  const powers = (attributes = {}, time = now, expire) =>
    powerFlow(hass, main, attributes, time, expire);
  const flow = (values = powers(), time = now, expire) =>
    supplyFlow(hass, main, values, time, expire);
  return {
    states,
    main,
    hass,
    reports: states.quality.attributes.supply.feedback,
    powers,
    flow,
  };
}

test("supply balances separate the signed shunt from battery power and split both PSU inputs once", () => {
  const { states, main, powers, flow, reports } = site();
  const values = powers();
  assert.equal(values.acTotal, 218);
  assert.equal(values.power, 0);
  assert.equal(values.dc_exchange, -15);
  assert.deepEqual(flow(), {
    psu24: { on: true, input: 47, output: 41 },
    psu48: { on: true, input: 51, output: 46 },
    dcdc: { on: false, input: 0, output: 0 },
    otherAc: 120,
    load48: 31,
    load24: 41,
  });

  // During physical overlap both 24 V sources can be confirmed on.
  reports.dcdc = confirmed(true);
  states.dcdc_input = reading(0.05, "kW");
  states.dcdc_output = reading(0.045, "kW");
  states.dc_exchange = reading(26);
  states.power = reading(-120);
  main.entities.ac_house = "house";
  states.house = reading(98);
  assert.equal(powers().acTotal, 98);
  assert.deepEqual(flow(), {
    psu24: { on: true, input: 47, output: 41 },
    psu48: { on: true, input: 51, output: 46 },
    dcdc: { on: true, input: 50, output: 45 },
    otherAc: 0,
    load48: 22,
    load24: 86,
  });
});

test("partial paths never use a switch or an hourly estimate as a missing meter", () => {
  const { states, flow, reports } = site();
  delete states.dcdc_output;
  assert.deepEqual(flow().dcdc, { on: false, input: 0 });
  assert.equal(flow().load24, 41);
  assert.equal(flow().load24Estimated, true);
  assert.equal(flow().load48, 31);
  delete states.dcdc_input;
  reports.dcdc = confirmed(true);
  assert.deepEqual(flow().dcdc, { on: true });
  assert.equal(flow().load48, undefined);
  delete states.dc48;
  assert.deepEqual(flow().psu48, { on: true, input: 51 });
  assert.equal(flow().otherAc, 120);
  delete states.psu24;
  assert.equal(flow().otherAc, undefined);
  assert.deepEqual(flow().psu24, { on: true, output: 41 });
  delete states.quality;
  assert.deepEqual(flow().psu24, { output: 41 });
  assert.deepEqual(flow().dcdc, {});
});

test("power and feedback expire on their own clocks and reject invalid evidence", () => {
  const { states, reports, powers, flow } = site();
  const expires = [];
  const values = powers({}, now + 30000, (when) => expires.push(when));
  for (const key of [
    "dc_exchange",
    "dcdc_input",
    "dcdc_output",
    "psu24",
    "psu48",
    "dc24",
    "dc48",
  ]) {
    assert.ok(Number.isFinite(values[key]));
    assert.equal(powers({}, now + 30001)[key], undefined);
  }
  assert.equal(Math.min(...expires), now + 30001);
  const deadlines = [];
  flow({}, now, (when) => deadlines.push(when));
  assert.deepEqual(deadlines.sort(), [
    now + 900001,
    now + 3900001,
    now + 3900001,
  ]);
  for (const path of paths) {
    const age = (path === "psu48" ? 15 : 65) * 60000;
    assert.equal(flow({}, now + age)[path].on, path !== "dcdc");
    assert.equal(flow({}, now + age + 1)[path].on, undefined);
  }
  for (const change of [
    { status: "unconfirmed" },
    { status: "stale" },
    { reason: "actor_disagrees" },
    { state: "on" },
    { state: 1 },
    { assumed_state: true },
    { restored: true },
    { reported_at: null },
    { reported_at: now },
    { reported_at: (now + 1) / 1000 },
    { age_seconds: -1 },
    { age_seconds: 901 },
  ]) {
    reports.psu48 = { ...confirmed(true), ...change };
    assert.deepEqual(flow().psu48, { input: 51, output: 46 });
  }
  reports.psu48 = confirmed(true);
  const quality = states.quality;
  for (const change of [
    { entity_id: "another" },
    { last_reported: at(-1) },
    { last_updated: "not a time" },
    { attributes: { ...quality.attributes, as_of: at(-1) } },
  ]) {
    states.quality = { ...quality, ...change };
    assert.equal(flow().psu48.on, undefined);
  }
  states.quality = quality;
  for (const flag of ["assumed_state", "restored", "stale"]) {
    quality.attributes[flag] = true;
    assert.equal(flow().psu48.on, undefined);
    delete quality.attributes[flag];
  }
  for (const state of ["unavailable", "unknown"]) {
    quality.state = state;
    assert.equal(flow().psu48.on, undefined);
  }
});

test("filtered inventories hide removed branches and preserve independent authorized measurements", () => {
  const { states, main, hass, powers, flow } = site();
  const before = powers();
  main.supply_feedback = ["dcdc"];
  assert.deepEqual(flow().psu24, { input: 47, output: 41 });
  assert.equal(flow().dcdc.on, false);
  main.psu_inputs_complete = false;
  main.supply_complete = false;
  main.supply = ["psu24", "dcdc"];
  assert.equal(powers().psu48, undefined);
  assert.equal(powers().dc48, undefined);
  assert.deepEqual(flow(before), {
    psu24: { input: 47, output: 41 },
    dcdc: { on: false, input: 0, output: 0 },
  });
  main.supply = [];
  assert.deepEqual(flow(before), {});
  main.supply = ["psu24"];
  main.psu_inputs_complete = true;
  assert.equal(flow().otherAc, 171);
  delete main.entities.ac_output;
  assert.equal(flow(before).otherAc, undefined);
  delete main.entities.psu24;
  assert.deepEqual(flow(before), { psu24: { output: 41 } });

  main.supply_feedback = ["psu24"];
  hass.entities = { quality: { config_entry_id: "other" } };
  assert.equal(flow().psu24.on, undefined);
  delete hass.entities;
  delete main.entities.quality;
  assert.equal(flow().psu24.on, undefined);
  // A legacy inventory only knows the remaining roles. A quality sensor alone
  // grants no authority to expose the actor or its commands.
  const legacy = {
    entities: { quality: "quality", dc24: "dc24", support48: "status" },
  };
  states.status = { state: "on" };
  assert.deepEqual(supplyFlow(hass, legacy, before, now), {
    psu24: { output: 41 },
    psu48: {},
  });
  assert.deepEqual(supplyFlow(hass, undefined, before, now), {});
});

test("conflicting directions, duplicate meters and impossible sums isolate only the affected paths", () => {
  const { states, main, reports, powers, flow } = site();
  states.dcdc_input = reading(12);
  assert.deepEqual(flow().dcdc, {
    input: 12,
    output: 0,
    on: false,
    conflict: true,
  });
  assert.equal(flow().load48, undefined);
  assert.equal(flow().otherAc, 120);
  reports.dcdc = confirmed(true);
  states.dcdc_output = reading(-2);
  assert.equal(powers().dcdc_output, undefined);
  assert.deepEqual(flow().dcdc, { input: 12, on: true, conflict: true });
  states.dcdc_output = reading(13);
  assert.equal(flow().dcdc.conflict, true);
  states.dcdc_output = reading(11);
  reports.dcdc.status = "contradictory";
  assert.deepEqual(flow().dcdc, { input: 12, output: 11, conflict: true });
  reports.dcdc = confirmed(true);

  states.grid = reading(40);
  states.dc_exchange = reading(-40);
  const invalid = flow();
  assert.equal(invalid.conflict, true);
  assert.equal(invalid.acConflict, true);
  assert.equal(invalid.dcConflict, true);
  assert.equal(invalid.otherAc, undefined);
  assert.equal(invalid.load48, undefined);
  assert.equal(invalid.load24, 52);
  assert.equal(invalid.psu48.conflict, undefined);
  main.entities.dc_exchange = "power";
  assert.equal(powers().dc_exchange, undefined);
  assert.equal(powers().power, 0);
  main.entities.dcdc_output = "dcdc_input";
  assert.deepEqual(flow().dcdc, { on: true, conflict: true });
  main.entities.psu24 = "psu48";
  assert.equal(powers().psu24, undefined);
  assert.equal(powers().psu48, undefined);
  assert.equal(flow().otherAc, undefined);
  assert.equal(flow().psu48.conflict, true);
});

test("AC readings and balances reject reused meters except for grid and PV aliases", () => {
  const {
    states,
    main: { entities },
    powers,
    flow,
  } = site();
  states.grid = reading(218);
  states.ac_input = reading(0);
  states.ac_output = reading(0);
  states.power = reading(33);
  states.sun = reading(86);
  entities.pv = entities.pv_generation = "sun";
  assert.equal(powers().pv, 86);
  assert.equal(powers().grid, 218);
  assert.equal(powers().acTotal, 218);
  assert.equal(flow().otherAc, 120);

  for (const port of ["ac_input", "ac_output"]) {
    for (const id of ["power", "sun", "dc24", "dcdc_input"]) {
      entities[port] = id;
      assert.equal(powers()[port], undefined);
      assert.equal(powers().acTotal, undefined);
      assert.equal(flow().otherAc, undefined);
      assert.equal(powers().power, 33);
    }
    entities[port] = port;
  }
  entities.ac_house = "grid";
  assert.equal(powers().ac_house, undefined);
  assert.equal(powers().grid, undefined);
  assert.equal(powers().acTotal, undefined);
  assert.equal(flow().otherAc, undefined);
  entities.ac_house = "sun";
  assert.equal(powers().pv, undefined);
  assert.equal(powers().pv_generation, undefined);
  assert.equal(flow().otherAc, undefined);
  delete entities.grid;
  delete entities.ac_grid;
  entities.grid_import = "power";
  entities.grid_export = "grid";
  assert.equal(powers().grid_import, undefined);
  assert.equal(powers().grid, undefined);
});

test("only current independent power publications can restore a rejected DC measurement", () => {
  const { states, main, hass, powers } = site();
  for (const value of [
    { ...reading(8), entity_id: "another" },
    reading(1, "Wh"),
    reading(1, "kWh"),
    reading(1, "V"),
    reading("unavailable"),
    reading("unknown"),
    reading(" "),
    reading(Infinity),
    reading(1e308, "kW"),
    reading(10, "W", -1),
    reading(10, "W", 30001),
    ...[
      { stale: true },
      { assumed_state: true },
      { restored: true },
      { device_class: "energy" },
      { state_class: "total" },
    ].map((attrs) => reading(42, "W", 0, attrs)),
  ]) {
    states.dc_exchange = value;
    assert.equal(powers().dc_exchange, undefined);
  }
  states.dc_exchange = reading(35, "W", 100, {
    device_class: "power",
    state_class: "measurement",
  });
  const source = {
    attributes: {
      source_health: [
        { entity_id: "dc_exchange", status: "invalid", reported_at: at(100) },
        { entity_id: "dc_exchange", status: "available", reported_at: at(100) },
      ],
    },
  };
  let health = meterHealth(hass, main, source);
  health = meterHealth(hass, main, undefined, health);
  const attributes = { source_health: [...health.values()] };
  assert.equal(powers(attributes).dc_exchange, undefined);
  states.dc_exchange.last_reported = at(99);
  assert.equal(powers(attributes).dc_exchange, 35);
  delete main.entities.dc_exchange;
  assert.equal(meterHealth(hass, main, source, health).size, 0);
  assert.equal(powers(attributes).dc_exchange, undefined);
});

test("unchanged HA readings require a recent report for the same role, entity and state version", () => {
  const { states, powers } = site();
  states.dc_exchange = reading(-15, "W", 120000);
  const report = {
    entity_id: "dc_exchange",
    last_updated: "2030-07-01T11:58:00+02:00",
    last_reported: at(2000),
  };
  const power_reports = { dc_exchange: report };
  const health = (status, age) => ({
    source_health: [{ entity_id: "dc_exchange", status, reported_at: at(age) }],
    power_reports,
  });
  const deadlines = [];
  assert.equal(powers().dc_exchange, undefined);
  assert.equal(
    powers({ power_reports }, now, (value) => deadlines.push(value))
      .dc_exchange,
    -15,
  );
  assert.equal(Math.min(...deadlines), now + 28001);
  assert.equal(powers({ power_reports }, now + 28000).dc_exchange, -15);
  assert.equal(powers({ power_reports }, now + 28001).dc_exchange, undefined);
  assert.equal(powers(health("available", 120000)).dc_exchange, -15);
  assert.equal(powers(health("stale", 2001)).dc_exchange, -15);
  assert.equal(powers(health("invalid", 2000)).dc_exchange, undefined);
  assert.equal(powers(health("unavailable", 1999)).dc_exchange, undefined);
  assert.equal(
    powers({ power_reports: { power: report } }).dc_exchange,
    undefined,
  );
  for (const change of [
    { entity_id: "power" },
    { last_updated: at(119999) },
    { last_updated: at(120001) },
    { last_updated: null },
    { last_reported: at(-1) },
    { last_reported: at(120001) },
    { last_reported: "missing" },
    { last_reported: at(30001) },
  ]) {
    assert.equal(
      powers({ power_reports: { dc_exchange: { ...report, ...change } } })
        .dc_exchange,
      undefined,
    );
  }
  states.dc_exchange.attributes.assumed_state = true;
  assert.equal(powers({ power_reports }).dc_exchange, undefined);
  states.dc_exchange = reading(32);
  assert.equal(powers({ power_reports }).dc_exchange, 32);
});

test("decimal balance roundoff cannot create a fictitious flow or conceal a real deficit", () => {
  const { states, main, reports, powers, flow } = site();
  main.entities.ac_house = "house";
  states.house = reading(98.3);
  states.psu24 = reading(47.1);
  states.psu48 = reading(51.2);
  states.dc_exchange = reading(-15.3);
  states.dc48 = reading(46.4);
  states.dcdc_input = reading(31.1);
  reports.dcdc = confirmed(true);
  assert.equal(flow().otherAc, 0);
  assert.equal(flow().load48, 0);
  assert.equal(flow().conflict, undefined);
  states.house = reading(98.299999);
  states.dcdc_input = reading(31.100001);
  assert.equal(flow().acConflict, true);
  assert.equal(flow().dcConflict, true);
  assert.equal(flow().load48, undefined);
  assert.equal(flow().otherAc, undefined);
  states.psu24 = reading(10.2);
  states.dc24 = reading(0.0102, "kW");
  assert.equal(flow().psu24.conflict, undefined);
  states.dc24 = reading(0.010200001, "kW");
  assert.equal(flow().psu24.conflict, true);
  delete main.entities.ac_house;
  states.grid = reading(0.1);
  states.ac_output = reading(0.2);
  states.ac_input = reading(0.3);
  assert.equal(powers().acTotal, 0);
  states.ac_input = reading(0.299999);
  assert.ok(powers().acTotal > 0);
});

test("DC load estimates respect independent inputs, confirmed off paths and measured zero", () => {
  const { states, main, reports, flow } = site();
  states.grid = reading(178);
  states.ac_output = reading(-108);
  states.ac_input = reading(-88);
  states.ac_pv = reading(108);
  states.power = reading(-44);
  states.dc_exchange = reading(30);
  states.psu24 = reading(34);
  delete states.dc24;
  delete states.psu48;
  delete states.dc48;
  delete states.dcdc_input;
  delete states.dcdc_output;
  reports.psu48 = confirmed(false);
  main.supply_efficiency = { psu24: 0.9, dcdc: 0.9 };

  assert.deepEqual(flow(), {
    psu24: { on: true, input: 34 },
    psu48: { on: false },
    dcdc: { on: false },
    load48: 30,
    load48Estimated: true,
    load24: 30.6,
    load24Estimated: true,
  });
  assert.equal(flow().otherAc, undefined);
  states.psu48 = reading(0);
  assert.equal(flow().otherAc, 232);

  states.dc24 = reading(0);
  states.dcdc_output = reading(0);
  assert.equal(flow().load24, 0);
  assert.equal(flow().load24Estimated, undefined);
  states.dc24 = reading(31);
  states.dcdc_output = reading(18);
  reports.dcdc = confirmed(true);
  assert.equal(flow().load24, 49);
  assert.equal(flow().load48, 10);
  assert.equal(flow().load48Estimated, true);

  main.supply_efficiency.dcdc = 1;
  assert.equal(flow().load48, undefined);
  main.supply_feedback = ["psu24", "dcdc"];
  main.supply_efficiency.dcdc = 0.9;
  assert.equal(flow().load48, undefined);
  reports.dcdc = confirmed(false);
  assert.equal(flow().load24, undefined);
  assert.equal(flow().conflict, true);
});

test("rail voltage uses fresh independent measurements and converts millivolts", () => {
  const { states, main, powers, flow } = site();
  main.entities.voltage24 = "rail";
  main.entities.voltage48 = "battery";
  states.rail = reading(24300, "mV", 0, { device_class: "voltage" });
  states.battery = reading(49.9, "V");

  assert.equal(powers().voltage24, 24.3);
  assert.equal(powers().voltage48, 49.9);
  assert.equal(powers({}, now + 30000).voltage48, 49.9);
  assert.equal(powers({}, now + 30001).voltage48, undefined);
  assert.equal(flow().load48, 31);
  states.rail = reading(0, "V");
  assert.equal(powers().voltage24, 0);
  for (const invalid of [
    reading(-1, "V"),
    reading(24, "W"),
    reading(24, "V", 0, { restored: true }),
    reading(24, "V", 0, { device_class: "power" }),
    reading(24, "V", 0, { unit_class: "power" }),
    reading(24, "V", 0, { statistics_unit_of_measurement: "W" }),
    reading("unavailable", "V"),
  ]) {
    states.rail = invalid;
    assert.equal(powers().voltage24, undefined);
  }
  main.entities.voltage24 = "psu24";
  assert.equal(powers().voltage24, undefined);
  assert.equal(powers().psu24, 47);

  main.entities.voltage24 = "rail";
  states.rail = reading(24, "V", 31000);
  const power_reports = {
    voltage24: {
      entity_id: "rail",
      last_updated: at(31000),
      last_reported: at(0),
    },
  };
  assert.equal(powers().voltage24, undefined);
  assert.equal(powers({ power_reports }).voltage24, 24);
  assert.equal(
    powers({
      source_health: [
        { entity_id: "rail", status: "available", reported_at: at(0) },
      ],
      power_reports: {
        voltage24: { ...power_reports.voltage24, last_updated: at(100) },
      },
    }).voltage24,
    undefined,
  );
  delete main.entities.voltage24;
  assert.equal(powers({ power_reports }).voltage24, undefined);
});
