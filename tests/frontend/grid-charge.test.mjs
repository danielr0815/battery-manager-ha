import assert from "node:assert/strict";
import test from "node:test";

import {
  existingGridChargeTime,
  gridChargeTimeOptions,
} from "../../frontend/grid-charge-time.js";
import {
  gridChargePayload,
  gridChargeStorages,
} from "../../frontend/grid-charge.js";

const berlin = { language: "en", config: { time_zone: "Europe/Berlin" } };

test("grid charge resolves missing and repeated HA local times including half-hour clock changes", () => {
  assert.deepEqual(gridChargeTimeOptions(berlin, "2027-03-28T02:30"), []);
  assert.deepEqual(
    gridChargeTimeOptions(berlin, "2027-10-31T02:30").map(({ value }) => value),
    ["2027-10-31T00:30:00.000Z", "2027-10-31T01:30:00.000Z"],
  );
  const lordHowe = { config: { time_zone: "Australia/Lord_Howe" } };
  assert.deepEqual(
    gridChargeTimeOptions(lordHowe, "2027-04-04T01:45").map(
      ({ value }) => value,
    ),
    ["2027-04-03T14:45:00.000Z", "2027-04-03T15:15:00.000Z"],
  );
  assert.deepEqual(existingGridChargeTime(berlin, "2027-10-31T01:30:23Z"), {
    local: "2027-10-31T02:30",
    occurrence: "1",
  });
});

test("grid charge payload preserves exact existing boundaries and limits price choice to a window", () => {
  const storage = {
    active: true,
    max_soc: 91,
    start: "2027-10-31T00:30:40+00:00",
    end: "2027-10-31T01:22:05+00:00",
  };
  const draft = {
    timezone: "Europe/Berlin",
    active: true,
    target: "87.5",
    timing: "window",
    optimize: true,
    start: "2027-10-31T02:30",
    end: "2027-10-31T02:22",
    startOccurrence: "0",
    endOccurrence: "1",
  };
  assert.deepEqual(gridChargePayload(berlin, draft, storage), {
    data: {
      target_soc: 87.5,
      start: storage.start,
      end: storage.end,
      optimize: true,
    },
  });
  assert.deepEqual(
    gridChargePayload(berlin, { ...draft, timing: "now" }, storage),
    { data: { target_soc: 87.5, optimize: false } },
  );
  assert.deepEqual(
    gridChargePayload(berlin, { ...draft, endOccurrence: "0" }, storage),
    { error: "error_order" },
  );
  assert.deepEqual(
    gridChargePayload(berlin, { ...draft, startOccurrence: "" }, storage),
    { error: "error_fold" },
  );
  assert.deepEqual(
    gridChargePayload(berlin, { ...draft, target: 92 }, storage),
    { error: "error_soc" },
  );
  assert.deepEqual(
    gridChargePayload(berlin, draft, { ...storage, active: false }),
    { error: "error_changed" },
  );
});

test("grid charge discovery uses live sensor attributes and filters storage types", () => {
  const main = { entry_id: "instance", storage_id: "main", kind: "main" };
  const load = { ...main, storage_id: "individual", kind: "load" };
  const cascade = { ...main, storage_id: "cascade-member", kind: "cascade" };
  const states = {
    "sensor.renamed_load": { attributes: { grid_charge: load } },
    "sensor.main": { attributes: { grid_charge: main } },
    "sensor.cascade": { attributes: { grid_charge: cascade } },
    "sensor.stale": {
      state: "unavailable",
      attributes: { grid_charge: { ...load, storage_id: "old" } },
    },
    "sensor.plan": { attributes: { plan: { grid_charge: main } } },
  };
  assert.deepEqual(gridChargeStorages({ states }), [main, load, cascade]);
  assert.deepEqual(gridChargeStorages({ states }, "load"), [load]);
  assert.deepEqual(gridChargeStorages({ states }, "cascade"), [cascade]);
  assert.deepEqual(gridChargeStorages({ states: {} }), []);
});
