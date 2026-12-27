import assert from "node:assert/strict";
import { test } from "node:test";
import { QualityDisplay } from "../../frontend/quality.js";
import { qualityLocale } from "../../frontend/quality-translations.js";

test("quality invalidates a numeric plan using the linked status before the numeric entity updates", () => {
  const display = new QualityDisplay();
  const forecast = {
    entity_id: "sensor.forecast",
    state: "50",
    attributes: {
      planning_status_entity: "sensor.planning",
      quality_entity: "sensor.quality",
    },
  };
  const hass = {
    states: {
      "sensor.planning": {
        state: "waiting",
        attributes: { reason: "soc_missing" },
      },
      "sensor.quality": {
        state: "unknown",
        attributes: {
          windows: { 24: { availability_pct: null } },
          supply: {
            estimated_power_w: 240,
            psu48_power_source: "estimate",
            deficit_total_wh: 50,
          },
        },
      },
    },
  };
  display.read(hass, forecast);
  assert.equal(display.plan(forecast).state, "unavailable");
  assert.equal(forecast.state, "50");
  assert.match(display.content(hass), /Battery charge reading unavailable/);
  assert.doesNotMatch(display.content(hass), /240 W|50 Wh/);
  assert.match(
    display.content(hass),
    /data-quality-metric="availability_pct"[^\n]*<td data-period="24 h">—<\/td>/,
  );
});

test("quality uses the appliance card entry ID before any forecast or device publishes", () => {
  const display = new QualityDisplay();
  const forecast = {
    entity_id: "sensor.entry_forecast",
    state: "unavailable",
    attributes: { quality_entry_id: "entry", quality_entity: "sensor.quality" },
  };
  const hass = {
    states: {
      "sensor.decoy": {
        entity_id: "sensor.decoy",
        attributes: {
          quality_entry_id: "other",
          quality_entity: "sensor.other_quality",
        },
      },
      "sensor.entry_forecast": forecast,
    },
  };
  assert.equal(display.applianceSource(hass, "entry"), forecast);
  assert.equal(
    display.applianceSource(hass, "other"),
    hass.states["sensor.decoy"],
  );
  assert.equal(display.applianceSource(hass, "unknown"), undefined);
});

test("missing and invalid linked diagnostics cannot revive the last plan", () => {
  const display = new QualityDisplay();
  const forecast = {
    state: "50",
    attributes: {
      planning_status_entity: "sensor.planning",
      quality_entity: "sensor.quality",
    },
  };
  const planning = { state: "valid", attributes: {} };
  const quality = {
    state: "unknown",
    attributes: {
      planning: { status: "valid" },
      supply: { psu48_power_source: "estimate", estimated_power_w: 240 },
    },
  };
  for (const states of [
    { "sensor.quality": quality },
    { "sensor.planning": planning },
    {
      "sensor.planning": { ...planning, state: "irrelevant" },
      "sensor.quality": quality,
    },
    {
      "sensor.planning": planning,
      "sensor.quality": { ...quality, state: "unavailable" },
    },
  ]) {
    const hass = { states };
    display.read(hass, forecast);
    assert.equal(display.plan(forecast).state, "unavailable");
    assert.doesNotMatch(display.content(hass), /240 W/);
  }
  const hass = {
    states: { "sensor.planning": planning, "sensor.quality": quality },
  };
  display.read(hass, forecast);
  assert.equal(display.plan(forecast), forecast);
  assert.match(display.content(hass), /240 W/);
});

test("quality translates shared supply reasons and planning sources in both languages", () => {
  const en = qualityLocale({ language: "en" });
  const de = qualityLocale({ language: "de" });
  assert.equal(en.code("forecast_ends"), "The plan ends here.");
  assert.equal(de.code("forecast_ends"), "Hier endet der Plan.");
  assert.equal(en.code("pv_hourly"), "Hourly PV evidence");
  assert.equal(de.code("pv_hourly"), "Stundennachweis für PV");
  assert.equal(en.code("standard"), "Standard planning");
  assert.equal(de.code("standard"), "Standardplanung");
  assert.equal(en.code("reserve"), "Reserve planning");
  assert.equal(de.code("reserve"), "Reserveplanung");
  for (const code of [
    "load_shadow",
    "baseline",
    "ess_import_target",
    "net_grid_topology_unavailable",
  ]) {
    assert.notEqual(en.code(code), code);
    assert.notEqual(de.code(code), code);
    assert.notEqual(de.code(code), en.code(code));
  }
});

test("quality accepts only corroborated publication timestamps and entry identities", () => {
  const first = "2026-09-26T08:00:00Z";
  const second = "2026-09-26T09:00:00Z";
  const display = new QualityDisplay();
  const plan = {
    entity_id: "sensor.plan",
    state: "51",
    attributes: {
      quality_entry_id: "plant",
      quality_entity: "sensor.quality",
      planning_status_entity: "sensor.planning",
      plan_metadata: { activated_at: first },
    },
  };
  const status = (at) => ({
    state: "valid",
    attributes: { last_valid_at: at },
  });
  const quality = (asOf, active, state = "100") => ({
    state,
    attributes: {
      as_of: asOf,
      planning: { status: "valid", last_valid_at: active },
      supply: { psu48_power_source: "estimate", estimated_power_w: 240 },
      windows: { 24: { availability_pct: -25 }, 72: { availability_pct: 120 } },
    },
  });
  const hass = {
    states: {
      "sensor.planning": status(second),
      "sensor.quality": quality(first, first),
    },
  };
  display.read(hass, plan);
  assert.equal(display.plan(plan).state, "unavailable");
  assert.doesNotMatch(display.content(hass), /240 W/);

  const revised = {
    ...plan,
    attributes: { ...plan.attributes, plan_metadata: { activated_at: second } },
  };
  for (const snapshot of [
    quality(second, first),
    quality(first, second),
    quality(second, second, "-25"),
    quality(second, second, "120"),
  ]) {
    hass.states["sensor.quality"] = snapshot;
    display.read(hass, revised);
    assert.equal(display.plan(revised).state, "unavailable");
  }
  hass.states["sensor.quality"] = quality(second, second);
  hass.entities = { "sensor.quality": { config_entry_id: "another-plant" } };
  display.read(hass, revised);
  assert.equal(display.plan(revised).state, "unavailable");
  delete hass.entities;
  display.read(hass, revised);
  assert.equal(display.plan(revised), revised);
  assert.match(display.content(hass), /240 W/);
  assert.doesNotMatch(display.content(hass), /-25 %|120 %/);
});

test("an appliance card remembers its linked entry when its plan entity disappears", () => {
  const display = new QualityDisplay();
  const plan = {
    state: "55",
    attributes: {
      quality_entry_id: "plant",
      planning_status_entity: "sensor.health",
      quality_entity: "sensor.quality",
    },
  };
  const hass = {
    states: {
      "sensor.plan": plan,
      "sensor.health": { state: "valid", attributes: {} },
      "sensor.quality": {
        state: "100",
        attributes: { planning: { status: "valid" } },
      },
    },
  };
  const read = (entry = "plant") =>
    display.read(hass, display.applianceSource(hass, entry));
  read();
  assert.equal(display.invalid, false);
  delete hass.states["sensor.plan"];
  read();
  assert.equal(display.invalid, true);
  hass.states["sensor.plan"] = plan;
  read();
  assert.equal(display.invalid, false);
  read("legacy");
  assert.equal(display.invalid, false);
});

test("an invalid update from either dedicated diagnosis vetoes the same published plan", () => {
  const display = new QualityDisplay();
  const at = "2026-09-26T08:00:00Z";
  const plan = {
    state: "50",
    attributes: {
      quality_entry_id: "plant",
      planning_status_entity: "sensor.health",
      quality_entity: "sensor.quality",
      plan_metadata: { activated_at: at },
    },
  };
  const valid = { status: "valid", last_valid_at: at };
  const expired = { ...valid, status: "expired", reason: "price_boundary" };
  const read = (planning, quality) => {
    const hass = {
      states: {
        "sensor.health": { state: planning.status, attributes: planning },
        "sensor.quality": {
          state: "100",
          attributes: {
            as_of: at,
            planning: quality,
            supply: { psu48_power_source: "estimate", estimated_power_w: 240 },
          },
        },
      },
    };
    display.read(hass, plan);
    return hass;
  };
  assert.match(display.content(read(valid, valid)), /240 W/);
  for (const [planning, quality] of [
    [valid, expired],
    [expired, valid],
  ]) {
    const output = display.content(read(planning, quality));
    assert.equal(display.plan(plan).state, "unavailable");
    assert.equal(display.info.status, "expired");
    assert.equal(display.info.planning.reason, "price_boundary");
    assert.doesNotMatch(output, /240 W/);
  }
});

test("explicitly empty modern references are unsafe but an unlinked legacy plan is usable", () => {
  const display = new QualityDisplay();
  const hass = {
    states: {
      "sensor.quality": {
        state: "100",
        attributes: {
          planning: { status: "valid" },
          supply: { psu48_power_source: "estimate", estimated_power_w: 240 },
        },
      },
    },
  };
  for (const attributes of [
    {
      quality_entry_id: "plant",
      planning_status_entity: null,
      quality_entity: "sensor.quality",
    },
    {
      quality_entry_id: "plant",
      planning_status_entity: "",
      quality_entity: null,
    },
    { quality_entry_id: "plant" },
    { planning_status_entity: null, quality_entity: undefined },
  ]) {
    const plan = { state: "50", attributes };
    display.read(hass, plan);
    assert.equal(display.plan(plan).state, "unavailable");
    assert.doesNotMatch(display.content(hass), /240 W/);
  }
  const legacy = {
    state: "50",
    attributes: { forecast: [{ t: "2026-09-26T08:00:00Z", soc: 50 }] },
  };
  display.read(hass, legacy);
  assert.equal(display.plan(legacy), legacy);
});

test("quality translates rejected price and consumption profile inputs in both languages", () => {
  const cases = {
    en: {
      price: [
        "Electricity price data changed or became unavailable during calculation",
        "Electricity price",
      ],
      profile: [
        "The consumption profile changed during calculation",
        "Consumption profile",
      ],
    },
    de: {
      price: [
        "Strompreisdaten haben sich während der Berechnung geändert oder sind nicht mehr verfügbar",
        "Strompreis",
      ],
      profile: [
        "Das Verbrauchsprofil hat während der Berechnung gewechselt",
        "Verbrauchsprofil",
      ],
    },
  };
  const plan = {
    state: "55",
    attributes: { planning_status_entity: "sensor.planning" },
  };
  for (const [language, labels] of Object.entries(cases)) {
    for (const [reason, input, [reasonLabel, inputLabel]] of [
      ["price_evidence", "market_price", labels.price],
      ["profile_evidence", "consumption_profile", labels.profile],
    ]) {
      const hass = {
        language,
        states: {
          "sensor.planning": {
            state: "recalculating",
            attributes: { reason, input },
          },
        },
      };
      const display = new QualityDisplay();
      display.read(hass, plan);
      const html = display.content(hass);
      assert.ok(
        html.includes(`<dd>${reasonLabel}</dd>`),
        `${language} ${reason}`,
      );
      assert.ok(
        html.includes(`<dd>${inputLabel}</dd>`),
        `${language} ${input}`,
      );
    }
  }
});

test("appliance discovery checks published and registry ownership independently before fallback", () => {
  const ids = [undefined, "plant", "foreign", "unrelated"];
  const devices = [[], ["plant"], ["foreign"], ["foreign", "plant"]];
  let checked = 0;
  for (const reported of ids)
    for (const direct of ids)
      for (const entries of devices) {
        const own =
          reported === "plant" ||
          direct === "plant" ||
          (entries.length === 1 && entries[0] === "plant");
        const foreign =
          reported && reported === direct && entries.includes(reported);
        if (!own && !foreign) continue;
        checked++;
        const hass = {
          states: {
            "sensor.plan": {
              state: "51",
              attributes: {
                quality_entry_id: reported,
                quality_entity: "sensor.quality",
                planning_status_entity: "sensor.planning",
              },
            },
            "sensor.quality": {
              state: "95",
              attributes: { planning: { status: "expired" } },
            },
            "sensor.planning": { state: "expired", attributes: {} },
          },
          entities: {
            "sensor.plan": { device_id: "owner", config_entry_id: direct },
          },
          devices: { owner: { config_entries: entries } },
        };
        for (const index of [undefined, ["sensor.plan"]]) {
          const display = new QualityDisplay();
          const plan = display.applianceSource(hass, "plant", index);
          const context = JSON.stringify({ reported, direct, entries, index });
          assert.equal(
            plan,
            own ? hass.states["sensor.plan"] : undefined,
            context,
          );
          display.read(hass, plan);
          assert.equal(display.invalid, own, context);
        }
      }
  assert.equal(checked, 39);
});
