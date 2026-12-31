import assert from "node:assert/strict";
import { test } from "node:test";
import { protectionNotices } from "../../frontend/collection.js";
import { summaryFor } from "../../frontend/compact-summary.js";
import { deviceRows, powerFlow } from "../../frontend/panel-model.js";
import { executionLines } from "../../frontend/reports.js";

const idle = {
  name: "Unit",
  load_id: "one",
  active: false,
  observed_power_w: null,
  input_control: { input_on: false, charge_enable: false, meter_w: null },
  execution: { phase: "idle", confirmation_pending: true, actor_requests: {} },
};
const device = { kind: "storage", id: "one", name: "Unit", entities: {} };
const hass = { language: "de", states: {} };
function summary(kind, devices, states, loads) {
  return summaryFor({
    kind,
    devices,
    hass: { ...hass, states },
    inventory: { devices },
    plan: { attributes: { loads } },
    quality: { info: {} },
    config: {},
  });
}
function row(load) {
  return deviceRows(
    hass,
    { entry_id: "plant", devices: [device] },
    { loads: [load] },
  )[0];
}

test("idle off storage is quiet without clearing genuine protection or changing feed-in readiness", () => {
  assert.equal(row(idle).problem, "");
  assert.equal(protectionNotices(hass, [idle]), "");
  assert.equal(summary("loads", [device], {}, [idle]).warning, "");
  assert.deepEqual(executionLines(hass, idle.execution, idle), []);
  assert.equal(idle.execution.confirmation_pending, true);
  for (const change of [
    { active: true },
    { observed_power_w: 30 },
    { input_control: { ...idle.input_control, meter_w: 200 } },
    { input_control: { input_on: null } },
    { execution: { ...idle.execution, phase: "waking" } },
    { execution: { ...idle.execution, check_at: "2030-01-01T10:00:00Z" } },
    { execution: { ...idle.execution, actor_requests: { input: false } } },
    { execution: { ...idle.execution, actor_requests: undefined } },
  ]) {
    const running = { ...idle, ...change };
    assert.match(row(running).problem, /bestätigung/i);
    assert.match(protectionNotices(hass, [running]), /bestätigung/i);
    assert.match(summary("loads", [device], {}, [running]).warning, /Unit/);
    assert.match(
      executionLines(hass, running.execution, running).join(" "),
      /bestätigung/i,
    );
  }
  assert.match(
    protectionNotices(hass, [{ ...idle, soc_stale: true }]),
    /Telemetrie/,
  );
  assert.match(
    protectionNotices(hass, [idle], {
      one: { waiting_for_confirmation: true },
    }),
    /Einspeisung wartet auf bestätigten Laststart/,
  );
});

test("an inactive missing meter is information, a running loss or a measured deviation remains a warning", () => {
  const absent = {
    ...idle,
    power_warning: true,
    expected_power_w: null,
    measured_power_w: null,
    execution: { ...idle.execution, confirmation_pending: false },
  };
  assert.equal(row(absent).problem, "");
  assert.equal(row(absent).label, "Keine Leistungsmessung");
  assert.equal(protectionNotices(hass, [absent]), "");
  assert.equal(summary("loads", [device], {}, [absent]).warning, "");
  const loss = { ...absent, active: true };
  assert.match(protectionNotices(hass, [loss]), /Keine Leistungsmessung/);
  assert.equal(row(loss).problem, "Keine Leistungsmessung");
  for (const meter_w of [0, 200]) {
    const manual = {
      ...absent,
      input_control: { ...absent.input_control, meter_w },
    };
    assert.match(row(manual).problem, /Gespeicherte Leistungswarnung/);
    assert.match(
      protectionNotices(hass, [manual]),
      /Gespeicherte Leistungswarnung/,
    );
  }
  const diagnostic = { ...absent, expected_power_w: 200, measured_power_w: 0 };
  assert.match(
    row(diagnostic).problem,
    /Keine Leistungsmessung · frühere Abweichung/,
  );
  const measured = {
    ...diagnostic,
    active: true,
    input_control: { ...idle.input_control, meter_w: 0 },
  };
  assert.equal(row(measured).problem, "Abweichende Leistung");
  assert.match(
    protectionNotices(hass, [measured]),
    /Soll 200 W · bei Prüfung 0 W · Differenz -200 W/,
  );
  const request = {
    ...idle,
    execution: {
      ...idle.execution,
      actor_requests: { "switch.plug": { state: "waiting", desired: true } },
    },
  };
  assert.match(
    protectionNotices(hass, [request]),
    /switch.plug → Ein · HA prüft/,
  );
  request.execution.actor_requests["switch.plug"].state = "coordinate_changed";
  const notice = protectionNotices(hass, [request]);
  assert.match(
    notice,
    /switch.plug · Frühere Anforderung „Ein“ ist nicht mehr gültig/,
  );
  assert.doesNotMatch(notice, /→ Ein/);
  assert.match(
    protectionNotices({ ...hass, language: "en" }, [request]),
    /Previous request “On” is no longer valid/,
  );
  assert.match(summary("loads", [device], {}, [measured]).warning, /Unit/);
});

test("intentionally disabled loads have a neutral status and leave other warnings visible", () => {
  const unavailable = {
    ...idle,
    available: false,
    active: true,
    observed_power_w: 10,
    power_warning: true,
    planned_energy_kwh: 1,
  };
  const manual = {
    ...idle,
    available: false,
    manual_control: true,
    sources_available: true,
    input_control: { input_on: true },
  };
  assert.equal(protectionNotices(hass, [manual]), "");
  assert.equal(summary("loads", [device], {}, [manual]).warning, "");
  assert.match(
    protectionNotices(hass, [{ ...manual, sources_available: false }]),
    /Nicht verfügbar/,
  );
  assert.match(
    protectionNotices(hass, [
      {
        ...manual,
        execution: { ...idle.execution, check_at: "2026-12-31T12:00:00Z" },
      },
    ]),
    /bestätigung/i,
  );
  assert.match(
    protectionNotices(hass, [{ ...manual, soc_stale: true }]),
    /veraltet/i,
  );
  const disabled = { ...unavailable, device_disabled: true };
  const shown = row(disabled);
  assert.equal(shown.label, "In Home Assistant deaktiviert");
  assert.equal(shown.problem, "");
  assert.equal(shown.active, false);
  assert.equal(shown.planned, false);
  assert.equal(summary("loads", [device], {}, [disabled]).warning, "");
  assert.equal(protectionNotices(hass, [disabled]), "");

  const other = { ...unavailable, name: "Other", load_id: "two" };
  const notice = protectionNotices(hass, [disabled, other]);
  assert.doesNotMatch(notice, /Unit/);
  assert.match(notice, /Other.*Nicht verfügbar/);
  assert.match(protectionNotices(hass, [unavailable]), /Unit.*Nicht verfügbar/);
});

test("two explicitly offline appliance sources differ from lost running telemetry and a device error", () => {
  const washer = {
    ...device,
    kind: "appliance",
    entities: {
      status: "s",
      power: "p",
      detection: "d",
      remaining: "r",
      expected_end: "e",
      remaining_time: "t",
    },
  };
  const states = {
    s: {
      state: "unknown",
      attributes: {
        observation_block: null,
        recommendation: { reasons: ["disabled"] },
      },
    },
    r: { state: "unknown" },
    e: { state: "unknown" },
    t: { state: "unavailable" },
    p: { state: "unavailable" },
    d: { state: "unavailable" },
  };
  const compact = (extra) =>
    summary("appliances", [washer], { ...states, ...extra }, []);
  const item = deviceRows(
    { ...hass, states },
    { entry_id: "plant", devices: [washer] },
  )[0];
  const same = { ...washer, entities: { ...washer.entities, detection: "p" } };
  assert.match(summary("appliances", [same], states, []).warning, /Unit/);
  assert.match(item.label, /Offline/);
  assert.equal(compact({}).warning, "");
  assert.equal(compact({}).value, "—");
  for (const extra of [
    { s: { state: "error" } },
    {
      s: {
        state: "unknown",
        attributes: {
          ...states.s.attributes,
          observation_block: "observation_suspended",
        },
      },
    },
    {
      s: {
        state: "unknown",
        attributes: { recommendation: { reasons: ["observation_suspended"] } },
      },
    },
    {
      s: {
        state: "unknown",
        attributes: { recommendation: { reasons: ["supply_conflict"] } },
      },
    },
    { t: { state: "120" } },
    { r: undefined },
    { e: undefined },
    { p: { state: "120" } },
    { r: { state: "45" } },
    { d: undefined },
  ])
    assert.match(compact(extra).warning, /Unit/);
});

test("AC load requires distinct fresh signed sources and explicitly metered AC generation", () => {
  const now = Date.parse("2030-01-01T12:00:00Z");
  const reading = (state, unit = "W", age = 0) => ({
    state: String(state),
    attributes: { unit_of_measurement: unit },
    last_updated: new Date(now - age).toISOString(),
  });
  const entities = {
    grid: "g",
    ac_grid: "g",
    ac_input: "in",
    ac_output: "out",
    pv_generation: "sun",
    psu24: "ac",
    dc24: "dc",
  };
  const states = {
    g: reading(300),
    in: reading(-10),
    out: reading(-25),
    sun: reading(0.1, "kW"),
    ac: reading(55),
    dc: reading(48),
  };
  const flow = (roles = {}, meters = {}, attributes = {}) =>
    powerFlow(
      { states: { ...states, ...meters } },
      { entities: { ...entities, ...roles } },
      attributes,
      now,
    );
  const live = flow();
  assert.equal(live.acTotal, undefined);
  assert.equal(live.house, undefined);
  assert.equal(live.pv, 100);
  assert.equal(live.psu24, 55);
  assert.equal(live.dc24, 48);
  const confirmed = { ac_pv: "sun" };
  assert.equal(flow(confirmed).acTotal, 385);
  assert.equal(
    flow(confirmed, { g: reading(-50), in: reading(0), out: reading(0) })
      .acTotal,
    50,
  );
  assert.equal(
    flow(confirmed, { g: reading(-130), in: reading(0), out: reading(0) })
      .acTotal,
    undefined,
  );
  assert.equal(flow({ ...confirmed, ac_input: "out" }).acTotal, undefined);
  assert.equal(flow({ ...confirmed, ac_grid: undefined }).acTotal, undefined);
  assert.equal(
    flow({ ...confirmed, ac_house: "direct" }, { direct: reading(275) })
      .acTotal,
    275,
  );
  assert.equal(flow({ ...confirmed, ac_house: "direct" }).acTotal, undefined);
  assert.equal(
    flow(confirmed, { out: reading(30, "W", 30001) }).acTotal,
    undefined,
  );
  assert.equal(flow(confirmed, { in: reading(25, "Wh") }).acTotal, undefined);
  assert.equal(flow({}, { sun: reading(6, "W", 60001) }).pv, undefined);
  assert.equal(
    flow(
      confirmed,
      {},
      { source_health: [{ entity_id: "out", status: "stale" }] },
    ).acTotal,
    undefined,
  );
  const twoSolarMeters = flow(
    { ...confirmed, pv: "plant" },
    { plant: reading(350) },
  );
  assert.equal(twoSolarMeters.pv, 350);
  assert.equal(twoSolarMeters.acTotal, 385);
  assert.equal(
    flow(confirmed, { sun: reading(6, "W", 30001) }).acTotal,
    undefined,
  );
});
