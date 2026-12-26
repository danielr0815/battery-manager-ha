import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { applianceFixture } from "./appliances-fixture.mjs";
const definitions = new Map();
const context = vm.createContext({
  URL,
  Intl,
  Date,
  console,
  HTMLElement: class {
    attachShadow() {
      this.shadowRoot = {
        innerHTML: "",
        querySelectorAll: () => [],
        getElementById: () => null,
      };
    }
  },
  ResizeObserver: class {
    observe() {}
    disconnect() {}
  },
  customElements: {
    get: (key) => definitions.get(key),
    define: (key, value) => definitions.set(key, value),
  },
  window: {},
});
vm.runInContext(
  readFileSync(
    new URL(
      "../../custom_components/battery_manager/frontend/battery-manager-forecast-card.js",
      import.meta.url,
    ),
    "utf8",
  ).replaceAll("import.meta.url", '"https://example.test/card.js"'),
  context,
);
const Card = definitions.get("battery-manager-appliances-card");
const flush = () => new Promise(setImmediate);
const clone = (value) => JSON.parse(JSON.stringify(value));
const state = (revision, extra = {}) => ({
  "sensor.washer_status": {
    state: "running",
    attributes: { entry_id: "plant", appliance_id: "washer", revision },
  },
  ...extra,
});
function card(callWS, config = {}, language = "en") {
  const value = new Card();
  value.setConfig({ entry_id: "plant", ...config });
  value.hass = {
    language,
    config: { time_zone: "Europe/Berlin" },
    states: state(1),
    callWS,
  };
  value.connectedCallback();
  return value;
}

test("appliance card renders inactive devices, observations and honest profile statistics", async () => {
  const c = card(async () => clone(applianceFixture));
  await flush();
  const html = c.shadowRoot.innerHTML;
  for (const text of [
    "Washing machine",
    "Dryer",
    "420 W",
    "480 Wh",
    "600 Wh",
    "Single observation",
    "Median",
    "No learned profile yet.",
    "Measurement gap",
    "Energy counter reset",
    "10:35",
  ])
    assert.ok(html.includes(text), text);
  assert.ok(!html.includes("<svg"));
  assert.ok(!html.includes("<strong>0 Wh</strong>"));
  assert.ok(html.includes("—"));
});

test("revision publications are coalesced and an obsolete in-flight payload is never shown", async () => {
  const requests = [];
  const resolvers = [];
  const c = card((request) => {
    requests.push(clone(request));
    return new Promise((resolve) => resolvers.push(resolve));
  });
  await flush();
  c.hass = { ...c._hass, states: state(2) };
  c.hass = { ...c._hass, states: state(3) };
  resolvers[0]({
    ...clone(applianceFixture),
    revision: 1,
    appliances: [{ id: "washer", name: "Obsolete response" }],
  });
  await flush();
  assert.equal(requests.length, 2);
  assert.ok(!c.shadowRoot.innerHTML.includes("Obsolete response"));
  resolvers[1]({ ...clone(applianceFixture), revision: 3 });
  await flush();
  assert.ok(c.shadowRoot.innerHTML.includes("Washing machine"));
  c.hass = {
    ...c._hass,
    states: state(3, { "sensor.unrelated": { state: "new" } }),
  };
  await flush();
  assert.equal(requests.length, 2);
});

test("configuration and disconnect invalidate pending responses, reconnect refetches", async () => {
  const requests = [],
    resolvers = [];
  const c = card((request) => {
    requests.push(clone(request));
    return new Promise((resolve) => resolvers.push(resolve));
  });
  await flush();
  c.setConfig({ entry_id: "other", appliance_ids: ["other_device"] });
  resolvers[0](clone(applianceFixture));
  await flush();
  assert.deepEqual(requests[1], {
    type: "battery_manager/appliances",
    entry_id: "other",
    appliance_ids: ["other_device"],
  });
  c.disconnectedCallback();
  resolvers[1]({
    entry_id: "other",
    revision: 1,
    appliances: [{ id: "other_device", name: "Disconnected response" }],
  });
  await flush();
  assert.ok(!c.shadowRoot.innerHTML.includes("Disconnected response"));
  c.connectedCallback();
  await flush();
  assert.equal(requests.length, 3);
  resolvers[2]({ entry_id: "other", revision: 2, appliances: [] });
  await flush();
  assert.ok(c.shadowRoot.innerHTML.includes("No appliances configured"));
});

test("an A to B to A publication never accepts the first A response", async () => {
  const resolvers = [];
  const c = card(() => new Promise((resolve) => resolvers.push(resolve)));
  await flush();
  c.hass = { ...c._hass, states: state(2) };
  c.hass = { ...c._hass, states: state(1) };
  resolvers[0]({
    ...clone(applianceFixture),
    appliances: [{ id: "washer", name: "Old A instance" }],
  });
  await flush();
  assert.equal(resolvers.length, 2);
  assert.ok(!c.shadowRoot.innerHTML.includes("Old A instance"));
  const fresh = clone(applianceFixture);
  fresh.appliances[0].name = "New A instance";
  resolvers[1](fresh);
  await flush();
  assert.ok(c.shadowRoot.innerHTML.includes("New A instance"));
});

test("unconfigured optional sources are neutral text and cannot open a null entity", async () => {
  const payload = clone(applianceFixture);
  payload.appliances[0].sources.push({
    kind: "remaining_time",
    entity_id: null,
    available: false,
    state: null,
    last_reported: null,
  });
  const c = card(async () => payload);
  await flush();
  assert.ok(c.shadowRoot.innerHTML.includes("Not configured"));
  assert.ok(!c.shadowRoot.innerHTML.includes('data-entity-id="null"'));
  assert.ok(
    c.shadowRoot.innerHTML.includes('data-entity-id="sensor.washer_power"'),
  );
});

test("configured source health retains its entity and distinguishes a frozen value from availability", async () => {
  const payload = clone(applianceFixture);
  payload.appliances[0].sources[0] = {
    kind: "power",
    entity_id: "sensor.washer_power",
    state: "0.5",
    value: 500,
    unit: "W",
    available: true,
    status: "stale",
    reported_at: "2026-09-05T08:00:00Z",
  };
  const c = card(async () => payload);
  await flush();
  assert.ok(c.shadowRoot.innerHTML.includes("Stale publication"));
  assert.ok(c.shadowRoot.innerHTML.includes("500 W"));
  assert.ok(
    c.shadowRoot.innerHTML.includes('data-entity-id="sensor.washer_power"'),
  );
});

test("fetch failures preserve last data with an explicit warning and retry recovers", async () => {
  let failed = false;
  const c = card(async () => {
    if (failed) throw new Error("offline");
    return clone(applianceFixture);
  });
  await flush();
  failed = true;
  c.hass = { ...c._hass, states: state(2) };
  await flush();
  assert.ok(c.shadowRoot.innerHTML.includes("last received data"));
  assert.ok(c.shadowRoot.innerHTML.includes("Washing machine"));
  failed = false;
  c._refresh();
  await flush();
  assert.ok(!c.shadowRoot.innerHTML.includes("could not be updated"));
});

test("device filtering, German labels and escaping apply to every diagnostics section", async () => {
  const payload = clone(applianceFixture);
  payload.appliances[0].name = '<img src=x onerror="alert(1)">';
  payload.appliances[0].learning.profiles[0].program =
    "<script>alert(1)</script>";
  const requests = [];
  const c = card(
    async (request) => {
      requests.push(clone(request));
      return payload;
    },
    { appliance_ids: ["washer"] },
    "de",
  );
  await flush();
  assert.deepEqual(requests[0].appliance_ids, ["washer"]);
  assert.ok(!c.shadowRoot.innerHTML.includes("Dryer"));
  for (const text of [
    "Einzelbeobachtung",
    "Beobachtete Laufenergie",
    "Messlücke",
  ]) {
    assert.ok(c.shadowRoot.innerHTML.includes(text), text);
  }
  assert.ok(c.shadowRoot.innerHTML.includes("&lt;img"));
  assert.ok(c.shadowRoot.innerHTML.includes("&lt;script&gt;"));
  assert.ok(!c.shadowRoot.innerHTML.includes("<script>"));
  assert.throws(() => c.setConfig({ entry_id: 4 }), /configuration/);
  assert.throws(
    () => c.setConfig({ entry_id: "plant", appliance_ids: "washer" }),
    /configuration/,
  );
});

test("the aggregate energy profile never presents an invented duration", async () => {
  const c = card(async () => clone(applianceFixture));
  await flush();
  const html = c._profile({ count: 1, energy_wh: 550, duration_h: 1.5 }, true);
  assert.ok(html.includes("Single observation"));
  assert.ok(html.includes("550 Wh"));
  assert.ok(!html.includes("90 min"));
  assert.ok(!html.includes("Duration"));
});

test("an integration reload may reset revisions without freezing the displayed data", async () => {
  let payload = { ...clone(applianceFixture), revision: 20 };
  const c = card(async () => payload);
  await flush();
  payload = { ...clone(applianceFixture), revision: 1 };
  payload.appliances[0].name = "After integration reload";
  c.hass = { ...c._hass, states: state(0) };
  await flush();
  assert.ok(c.shadowRoot.innerHTML.includes("After integration reload"));
});

test("picker labels follow the HA language and editor is registered separately", () => {
  context.document = { querySelector: () => ({ hass: { language: "de" } }) };
  const picker = context.window.customCards.find(
    (item) => item.type === "battery-manager-appliances-card",
  );
  assert.equal(picker.name, "Battery Manager · Haushaltsgeräte");
  assert.ok(definitions.has("battery-manager-appliances-card-editor"));
  delete context.document;
});

test("an invalid active cycle explains its learning exclusion before any history exists", async () => {
  const payload = clone(applianceFixture);
  payload.appliances[0].learning = {
    status: "invalid",
    sample_count: 0,
    profiles: [],
    history: [],
    reasons: ["missing_start"],
    warnings: ["invalid_duration"],
    device_profile: { count: 1, energy_wh: 550, selected: true },
  };
  const c = card(async () => payload);
  await flush();
  const html = c.shadowRoot.innerHTML;
  assert.ok(html.includes("Cycle start was not observed"));
  assert.ok(html.includes("Invalid observed duration"));
  assert.ok(html.includes("Used for planning"));
  assert.ok(html.includes("No observed cycles yet."));
  assert.ok(
    html.indexOf("Cycle start was not observed") <
      html.indexOf('data-view-key="history-washer"'),
  );
});

test("only idle appliances offer a start even if the previous plan still includes advice", async () => {
  for (const status of ["running", "paused", "finished", "unknown", "idle"]) {
    const payload = clone(applianceFixture);
    payload.appliances[0].status = status;
    const c = card(async () => payload, { appliance_ids: ["washer"] }, "de");
    await flush();
    const html = c.shadowRoot.innerHTML;
    assert.equal(
      html.includes("Ein Start wird aktuell nicht empfohlen"),
      status === "idle",
    );
    assert.equal(html.includes("zusätzlichen Netzbezug"), status === "idle");
    if (status === "running") {
      assert.match(html, /35 min/);
      assert.match(html, /10:35/);
      assert.match(html, /Vom Gerät gemeldet/);
    }
  }
});

test("late and renamed appliance signals follow entry registry changes without watching unrelated devices", async () => {
  let requests = 0;
  const c = card(async () => {
    requests++;
    return clone(applianceFixture);
  });
  await flush();
  const entry = { platform: "battery_manager", config_entry_id: "plant" };
  const entities = { "sensor.washer_status": entry, "sensor.future": entry };
  c.hass = { ...c._hass, entities };
  await flush();
  assert.equal(requests, 1);
  const added = {
    state: "idle",
    attributes: { entry_id: "plant", appliance_id: "dryer", revision: 1 },
  };
  c.hass = { ...c._hass, states: state(1, { "sensor.future": added }) };
  await flush();
  assert.equal(requests, 2);
  c.hass = {
    ...c._hass,
    entities: { "sensor.washer_status": entry, "sensor.renamed": entry },
    states: state(1, { "sensor.renamed": added }),
  };
  await flush();
  assert.equal(requests, 3);
  c.hass = {
    ...c._hass,
    states: state(1, {
      "sensor.renamed": added,
      "sensor.future": { ...added, state: "unknown" },
    }),
  };
  await flush();
  assert.equal(requests, 3);
});

test("same entity with a replacement appliance and equal revision invalidates the payload", async () => {
  let requests = 0;
  const c = card(async () => ({
    ...clone(applianceFixture),
    appliances: [{ id: "current", name: "Generation " + ++requests }],
  }));
  await flush();
  const entities = {
    "sensor.washer_status": {
      platform: "battery_manager",
      config_entry_id: "plant",
    },
  };
  c.hass = { ...c._hass, entities };
  await flush();
  assert.equal(requests, 1);
  const states = state(1);
  states["sensor.washer_status"].attributes.appliance_id = "replacement";
  c.hass = { ...c._hass, states };
  await flush();
  assert.equal(requests, 2);
  assert.match(c.shadowRoot.innerHTML, /Generation 2/);
});

test("legacy dashboards without an entity registry discover additional appliances", async () => {
  let requests = 0;
  const c = card(async () => {
    requests++;
    return clone(applianceFixture);
  });
  await flush();
  const extra = (id) => ({
    state: "idle",
    attributes: { entry_id: "plant", appliance_id: id, revision: 1 },
  });
  const states = state(1, { "sensor.dryer": extra("dryer") });
  c.hass = { ...c._hass, states };
  await flush();
  assert.equal(requests, 2);
  states["sensor.oven"] = extra("oven");
  c.hass = { ...c._hass, states };
  await flush();
  assert.equal(requests, 3);
  states["sensor.other"] = { state: "0", attributes: {} };
  c.hass = { ...c._hass, states };
  await flush();
  assert.equal(requests, 3);
});
