import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { actions } from "../../frontend/panel-operations.js";
import { programLabel } from "../../frontend/program-label.js";
import { applianceFixture } from "./appliances-fixture.mjs";

test("all entity control roles have distinct localized labels", () => {
  const rows = [
    {
      id: "storage",
      kind: "load",
      displayName: "House & battery",
      entities: {
        reset: "button.reset",
        calibrate: "button.calibrate",
        takeover: "button.takeover",
        reset_fault: "button.reset_fault",
        manual24: "switch.manual24",
        manual48: "switch.manual48",
        feedin: "switch.feedin",
        automation: "switch.automation",
        vacation: "switch.vacation",
      },
    },
  ];
  rows[0].controls = Object.keys(rows[0].entities);
  const states = Object.fromEntries(
    Object.values(rows[0].entities).map((id) => [
      id,
      {
        entity_id: id,
        state: id.startsWith("switch.") ? "off" : "unknown",
        attributes: { friendly_name: "Unrelated HA entity title" },
      },
    ]),
  );
  for (const [language, labels] of Object.entries({
    de: [
      "Laufzeit zurücksetzen",
      "Verbraucher kalibrieren",
      "Eingang manuell übernehmen",
      "Störung quittieren",
      "Manuelle 24-V-Versorgung",
      "Manuelle 48-V-Versorgung",
      "Automatische Einspeisung",
      "Automatik für Geräte",
      "Urlaubsmodus",
    ],
    en: [
      "Reset runtime",
      "Calibrate load",
      "Take manual control of input",
      "Acknowledge fault",
      "Manual 24 V support",
      "Manual 48 V support",
      "Automatic feed-in",
      "Automatic device control",
      "Vacation mode",
    ],
  })) {
    const markup = actions(
      { hass: { states, language }, pending: new Map() },
      rows,
    );
    for (const label of labels)
      assert.equal(markup.split(`</small>${label}`).length, 2, label);
    assert.ok(markup.includes("House &amp; battery"));
    assert.ok(!markup.includes("Unrelated HA entity title"));
  }
});

test("program labels recognize known codes and preserve raw unknown or empty values", () => {
  assert.equal(programLabel("dishcare_dishwasher_program_eco50"), "Eco 50");
  assert.equal(
    programLabel("Dishcare.Dishwasher.Program.Intensiv70"),
    "Intensive 70",
  );
  assert.equal(
    programLabel("dishcare_dishwasher_program_prerinse", "de-DE"),
    "Vorspülen",
  );
  for (const value of [
    "dishcare_dishwasher_program_unreleased",
    "dishcare_dishwasher_program_constructor",
    "mein Favorit",
    null,
    undefined,
    "",
  ])
    assert.equal(programLabel(value), value);
});

test("appliance program is formatted in current status, history and profiles", () => {
  const definitions = new Map();
  vm.runInNewContext(
    readFileSync(
      new URL(
        "../../custom_components/battery_manager/frontend/battery-manager-forecast-card.js",
        import.meta.url,
      ),
      "utf8",
    ).replaceAll("import.meta.url", '"https://example.test/card.js"'),
    {
      URL,
      Intl,
      HTMLElement: class {},
      window: {},
      customElements: {
        get: (name) => definitions.get(name),
        define: (name, value) => definitions.set(name, value),
      },
    },
  );
  const Card = definitions.get("battery-manager-appliances-card");
  const card = Object.create(Card.prototype);
  card._hass = { language: "de", config: { time_zone: "UTC" } };
  card._quality = {};
  const [appliance] = structuredClone(applianceFixture.appliances);
  const program = "dishcare_dishwasher_program_eco50";
  appliance.program = program;
  appliance.learning.profiles[0].program = program;
  appliance.learning.history[0].program = program;
  appliance.learning.history[1].program = "<img onerror=alert(1)>";

  const markup = card._appliance(appliance);
  assert.equal(markup.match(/Eco 50/g).length, 3);
  assert.ok(!markup.includes(program));
  assert.ok(!markup.includes("<img"));
  assert.ok(markup.includes("&lt;img onerror=alert(1)&gt;"));
});
