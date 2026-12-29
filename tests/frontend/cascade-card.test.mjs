import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";
const sourcePath =
  process.env.CASCADE_CARD_SOURCE ||
  new URL(
    "../../custom_components/battery_manager/frontend/battery-manager-forecast-card.js",
    import.meta.url,
  );
const definitions = new Map();
const context = vm.createContext({
  URL,
  Intl,
  Date,
  console,
  CustomEvent: class {
    constructor(type, options) {
      this.type = type;
      Object.assign(this, options);
    }
  },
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
    get: (k) => definitions.get(k),
    define: (k, v) => definitions.set(k, v),
  },
  window: {},
});
vm.runInContext(
  readFileSync(sourcePath, "utf8").replaceAll(
    "import.meta.url",
    '"https://example.test/card.js"',
  ),
  context,
);
const Card = definitions.get("battery-manager-cascade-card");
const card = () => {
  const c = new Card();
  c._config = { view: "full", hours: 48 };
  c._hass = {
    language: "de",
    config: { time_zone: "Europe/Berlin" },
    states: {},
  };
  return c;
};
const start = Date.parse("2026-09-05T22:00:00Z");
const block = (a, b, root = 100, activities = []) => ({
  start: new Date(start + a * 3600000).toISOString(),
  end: new Date(start + b * 3600000).toISOString(),
  root_input_wh: root,
  activities,
});
const activity = (kind, energy, extra = {}) => ({
  kind,
  load_id: "b1",
  name: "Speicher <script>",
  energy_wh: energy,
  ...extra,
});

test("partial slots produce watts, exact cumulative energy and correct boundary values", () => {
  const c = card(),
    cascade = { schedule: [block(0, 0.5, 150), block(1, 2, 200)] };
  const power = c._series(cascade, "root", null, "all", "power");
  assert.equal(c._valueAt(power, start + 15 * 60000), 300);
  assert.equal(c._valueAt(power, start + 30 * 60000), 0);
  assert.equal(c._valueAt(power, start + 60 * 60000), 200);
  const energy = c._series(cascade, "root", null, "all", "energy");
  assert.equal(c._valueAt(energy, start + 15 * 60000), 0.075);
  assert.equal(c._valueAt(energy, start + 45 * 60000), 0.15);
  assert.equal(c._valueAt(energy, start + 120 * 60000), 0.35);
});

test("HA timezone day boundaries include both DST transitions", () => {
  const c = card();
  assert.equal(
    c._dayStart("2026-03-30") - c._dayStart("2026-03-29"),
    23 * 3600000,
  );
  assert.equal(
    c._dayStart("2026-10-26") - c._dayStart("2026-10-25"),
    25 * 3600000,
  );
  assert.equal(c._day(Date.parse("2026-09-05T22:30:00Z")), "2026-09-06");
});

test("day clipping prorates energy without changing power", () => {
  const c = card();
  c._window = () => [start + 15 * 60000, start + 45 * 60000];
  const cascade = { schedule: [block(0, 1, 400)] };
  assert.equal(c._total(c._blocks(cascade, "today"), "root"), 200);
  const power = c._series(cascade, "root", null, "today", "power");
  assert.equal(c._valueAt(power, start + 30 * 60000), 400);
});

test("configured horizon limits graphs and energy totals", () => {
  const c = card();
  c._config.hours = 6;
  const cascade = { schedule: [block(0, 12, 1200)] };
  assert.equal(c._total(c._blocks(cascade), "root"), 600);
  assert.equal(
    c._series(cascade, "root", null, "all", "energy").points.at(-1).value,
    0.6,
  );
});

test("charge, stored energy, withdrawal and terminal delivery remain separate", () => {
  const c = card(),
    cascade = {
      schedule: [
        block(0, 1, 120, [
          activity("charge", 100, { stored_energy_wh: 90 }),
          activity("discharge", 60),
          activity("terminal", 40, {
            source: "aux",
            source_load_id: "b1",
            source_name: "Speicher <script>",
            name: "Endlast",
          }),
          activity("terminal", 20, { source: "root", name: "Endlast" }),
          activity("output", undefined),
        ]),
      ],
    };
  const blocks = c._blocks(cascade);
  assert.equal(c._total(blocks, "charge", "b1"), 100);
  assert.equal(c._total(blocks, "charge", "b1", "stored_energy_wh"), 90);
  assert.equal(c._total(blocks, "discharge", "b1"), 60);
  assert.equal(c._total(blocks, "terminal"), 60);
  assert.equal(c._total(blocks, "aux"), 40);
  const html = c._flowList(blocks, cascade);
  assert.ok(html.includes("Eingang → Speicher &lt;script&gt;"));
  assert.ok(html.includes("Speicher &lt;script&gt; → Endlast"));
  assert.ok(!html.includes("<script>"));
});

test("missing energies and missing SOC stay unknown", () => {
  const c = card(),
    cascade = {
      member_details: [{ load_id: "b1", soc_percent: 30 }],
      schedule: [block(0, 1, undefined, [activity("charge", 100)])],
    };
  delete cascade.schedule[0].root_input_wh;
  assert.equal(c._total(c._blocks(cascade), "root"), null);
  assert.equal(c._kwh(null), null);
  assert.equal(
    c._total(c._blocks(cascade), "charge", "b1", "stored_energy_wh"),
    null,
  );
  assert.equal(c._series(cascade, "soc", "b1", "all").points.length, 0);
  assert.equal(
    c._series(cascade, "root", null, "all", "power").points.length,
    0,
  );
});

test("SOC interpolation agrees with the drawn curve and never extrapolates", () => {
  const c = card();
  const points = [
    { time: start, value: 20 },
    { time: start + 3600000, value: 40 },
  ];
  assert.equal(c._socAt(points, start + 1800000), 30);
  assert.equal(c._socAt(points, start - 1), null);
  assert.equal(c._socAt(points, start + 3600001), null);
});

test("render supports empty, malformed and escaped inputs without creating fake forecasts", () => {
  const c = card();
  c._config.entity = "sensor.test";
  c._hass.states["sensor.test"] = {
    attributes: {
      cascades: [
        {
          name: "<img src=x onerror=alert(1)>",
          schedule: [null, { start: "bad", end: "bad" }],
          member_details: [{ load_id: "x", name: "<script>" }],
        },
      ],
    },
  };
  c._render();
  assert.ok(c.shadowRoot.innerHTML.includes("&lt;img"));
  assert.ok(!c.shadowRoot.innerHTML.includes("<img src=x"));
  assert.ok(c.shadowRoot.innerHTML.includes("Keine Prognose"));
});

test("naive backend times use HA timezone instead of the browser timezone", () => {
  const c = card();
  assert.equal(c._timestamp("2026-09-06T00:00:00"), start);
  assert.equal(c._timestamp("2026-09-06T00:00:00+02:00"), start);
  assert.equal(c._timestamp(null), NaN);
});

test("agenda merges identical phases but preserves changing source and power", () => {
  const c = card(),
    cascade = {
      schedule: [
        block(0, 1, 100, [activity("terminal", 100, { source: "root" })]),
        block(1, 2, 100, [activity("terminal", 100, { source: "root" })]),
        block(2, 3, 200, [activity("terminal", 200, { source: "root" })]),
        block(3, 4, 0, [
          activity("terminal", 200, { source: "aux", source_load_id: "b1" }),
        ]),
      ],
    };
  const groups = c._groups(c._blocks(cascade));
  assert.equal(groups.length, 3);
  assert.equal(groups[0].end, start + 2 * 3600000);
  assert.equal(c._total(groups[0].blocks, "terminal"), 200);
});

test("SOC cannot leak beyond configured horizon into a later day", () => {
  const c = card();
  c._config.hours = 6;
  c._window = () => [start + 24 * 3600000, start + 48 * 3600000];
  const cascade = {
    member_details: [
      {
        load_id: "b1",
        soc_forecast: [
          { t: new Date(start).toISOString(), soc: 20 },
          { t: new Date(start + 48 * 3600000).toISOString(), soc: 80 },
        ],
      },
    ],
  };
  assert.equal(c._series(cascade, "soc", "b1", "tomorrow").points.length, 0);
});

test("fractional seconds survive HA-local conversion", () => {
  const c = card();
  assert.equal(c._timestamp("2026-09-06T00:00:00.123"), start + 123);
});

test("unknown terminal energy cannot be relabelled as AC overhead", () => {
  const c = card(),
    cascade = {
      schedule: [
        block(0, 1, 300, [activity("terminal", undefined, { source: "root" })]),
      ],
    };
  assert.ok(!c._flowList(c._blocks(cascade), cascade).includes("Rundungsrest"));
});

test("pointer selection stays aligned when charts are scaled or horizontally scrolled", () => {
  for (const [width, left] of [
    [894, 30],
    [594, 30],
    [300, -70],
  ]) {
    const c = card(),
      listeners = {};
    const series = c._series(
      { schedule: [block(0, 1, 100), block(1, 2, 200)] },
      "root",
      null,
      "all",
      "power",
    );
    c._plot(series, "Root", "blue");
    c.shadowRoot.getElementById = () => ({
      getBoundingClientRect: () => ({ width, left }),
      addEventListener: (name, handler) => {
        listeners[name] = handler;
      },
    });
    let selected;
    c._showTime = (time) => {
      selected = time;
    };
    c._bindCharts();
    // The time-axis midpoint must select the slot boundary at every CSS
    // size, including an SVG shifted by horizontal scrolling.
    listeners.pointermove({
      clientX: left + (width * (48 + (600 - 48 - 16) / 2)) / 600,
    });
    assert.equal(selected, start + 3600000);
    assert.equal(c._valueAt(series, selected), 200);
    listeners.pointerdown({ clientX: left });
    assert.equal(selected, start);
    listeners.pointerdown({ clientX: left + width });
    assert.equal(selected, start + 7200000);
  }
});

test("shared period selector precedes every chart and the planned sequence", () => {
  const c = card(),
    cascade = { name: "Test", schedule: [block(0, 1, 100)] };
  const view = c._ui(cascade, 0);
  view.period = "all";
  view.detail = { kind: "root" };
  const html = c._renderCascade(cascade, 0);
  const selector = html.indexOf('<div class="period">');
  assert.ok(selector >= 0);
  for (const section of [
    '<div class="members">',
    '<article class="terminal">',
    '<section class="details"',
    '<ol class="agenda">',
  ]) {
    assert.ok(html.indexOf(section) > selector, section);
  }
  assert.equal((html.match(/data-action="period"/g) || []).length, 3);
  assert.match(
    html,
    /data-action="period" data-period="all" aria-pressed="true"/,
  );
});

test("all cards react to a UI language change without a sensor update", () => {
  for (const [type, de, en] of [
    [
      "battery-manager-forecast-card",
      "Warte auf eine gültige Planung",
      "Waiting for a valid plan",
    ],
    [
      "battery-manager-consumption-card",
      "Keine Verbrauchsprognose",
      "No consumption forecast",
    ],
    [
      "battery-manager-cascade-card",
      "Wiederaufladung ausstehend",
      "recharge pending",
    ],
  ]) {
    const c = new (definitions.get(type))();
    c.setConfig({ view: "full", entity: "sensor.test" });
    const states = {
      "sensor.test": {
        attributes: {
          cascades: [{ phase: "recovering", schedule: [block(0, 1, 100)] }],
        },
      },
    };
    const hass = {
      language: "de-DE",
      config: { time_zone: "Europe/Berlin" },
      states,
    };
    c.hass = hass;
    assert.ok(c.shadowRoot.innerHTML.includes(de), type);
    c.hass = { ...hass, language: "en-GB" };
    assert.ok(c.shadowRoot.innerHTML.includes(en), type);
    assert.ok(!c.shadowRoot.innerHTML.includes(de), type);
    c.hass = { ...hass, language: "de" };
    assert.ok(c.shadowRoot.innerHTML.includes(de), type);
  }
});

test("cascade title, root details and every backend phase are bilingual", () => {
  const translations = Object.fromEntries(
    ["de", "en"].map((lang) => [
      lang,
      JSON.parse(
        readFileSync(
          new URL(
            `../../custom_components/battery_manager/translations/${lang}.json`,
            import.meta.url,
          ),
          "utf8",
        ),
      ),
    ]),
  );
  for (const language of ["de", "en"]) {
    const c = card();
    c._config.entity = "sensor.test";
    c._hass.language = language;
    const cascade = {
      phase: "recovering",
      schedule: [block(0, 1, 100)],
      member_details: [],
    };
    c._hass.states["sensor.test"] = { attributes: { cascades: [cascade] } };
    const view = c._ui(cascade, 0);
    view.period = "all";
    view.detail = { kind: "root" };
    c._render();
    assert.ok(
      c.shadowRoot.innerHTML.includes(
        language === "de"
          ? "Battery Manager Kaskaden"
          : "Battery Manager Cascades",
      ),
    );
    assert.ok(
      c.shadowRoot.innerHTML.includes(
        language === "de" ? "Eingang → Kaskade" : "Root → cascade",
      ),
    );
    assert.ok(
      !c.shadowRoot.innerHTML.includes(
        language === "de" ? "charging storage" : "Root → Kaskade",
      ),
    );
    for (const phase of Object.keys(
      translations[language].entity.sensor.cascade_mode.state,
    )) {
      cascade.phase = phase;
      c._render();
      assert.ok(!c.shadowRoot.innerHTML.includes("cascade_phase_"), phase);
      assert.ok(
        !c.shadowRoot.innerHTML.includes(
          language === "de" ? "Status unbekannt" : "unknown status",
        ),
        phase,
      );
    }
    cascade.fault = "safe_off_failed:some technical reason";
    c._render();
    assert.ok(
      c.shadowRoot.innerHTML.includes(
        language === "de"
          ? "Sicherheitsabschaltung fehlgeschlagen"
          : "Safety shutdown failed",
      ),
    );
    assert.ok(!c.shadowRoot.innerHTML.includes("some technical reason"));
    c._config.title = "My own title";
    c._render();
    assert.ok(c.shadowRoot.innerHTML.includes('header="My own title"'));
  }
});

test("picker and editor labels follow HA language rather than browser language", () => {
  context.navigator = { language: "en-US" };
  for (const language of ["de", "en"]) {
    context.document = { querySelector: () => ({ hass: { language } }) };
    const names = context.window.customCards.map((c) => c.name);
    assert.ok(
      names.includes(
        language === "de"
          ? "Battery Manager Kaskaden"
          : "Battery Manager Cascades",
      ),
    );
    for (const kind of ["forecast", "consumption", "cascade", "loads"]) {
      const Card = definitions.get(`battery-manager-${kind}-card`);
      const form = Card.getConfigForm();
      assert.equal(
        form.computeLabel({ name: "hours" }),
        language === "de"
          ? "Prognosezeitraum (Stunden)"
          : "Forecast horizon (hours)",
      );
    }
  }
  delete context.document;
  delete context.navigator;
});

test("frontend dictionaries have matching keys and unsupported languages use English", () => {
  const strings = vm.runInContext("STRINGS", context);
  assert.deepEqual(
    Object.keys(strings.de).sort(),
    Object.keys(strings.en).sort(),
  );
  assert.equal(
    vm.runInContext('localize({language:"fr"},"card_cascade")', context),
    "Battery Manager Cascades",
  );
});

test("consumption horizon clips boundary and partial slots without adding an hour", () => {
  const C = definitions.get("battery-manager-consumption-card");
  for (const hours of [0.25, 6]) {
    const c = new C();
    c._config = { view: "full", hours };
    c._width = 800;
    c._hass = { language: "en", config: { time_zone: "UTC" } };
    const base = Date.parse("2026-09-05T08:30:00Z");
    const points = Array.from({ length: 12 }, (_, i) => ({
      t: new Date(base + (i === 0 ? 0 : i - 0.5) * 3600000).toISOString(),
      ac_w: 1000,
      duration_h: i === 0 ? 0.5 : 1,
    }));
    c._renderChart(
      { attributes: { consumption_forecast: points } },
      (key) => key,
    );
    assert.equal((c._chartMeta.t1 - c._chartMeta.t0) / 3600000, hours);
    assert.ok(c._statsText.includes(`${hours.toFixed(1)} kWh · tomorrow —`));
  }
});

test("consumption day totals follow HA timezone across the repeated autumn hour", () => {
  const C = definitions.get("battery-manager-consumption-card");
  const c = new C();
  c._config = { view: "full", hours: 48 };
  c._width = 800;
  c._hass = { language: "en", config: { time_zone: "Europe/Berlin" } };
  const base = Date.parse("2026-10-24T22:00:00Z");
  const points = Array.from({ length: 48 }, (_, i) => ({
    t: new Date(base + i * 3600000).toISOString(),
    ac_w: 1000,
    duration_h: 1,
  }));
  c._renderChart(
    { attributes: { consumption_forecast: points } },
    (key) => key,
  );
  assert.ok(c._statsText.includes("25.0 kWh · tomorrow 23.0 kWh"));
});

test("consumption day totals mark missing intervals and skip dates beyond tomorrow", () => {
  const C = definitions.get("battery-manager-consumption-card");
  const c = new C();
  c._config = { view: "full", hours: 96 };
  c._hass = { language: "en", config: { time_zone: "UTC" } };
  const start = Date.parse("2026-09-26T22:00:00Z");
  const slot = (offset, duration) => ({
    t: new Date(start + offset * 3600000).toISOString(),
    duration_h: duration,
    ac_w: 1000,
  });
  const render = (points) =>
    c._renderChart(
      { attributes: { consumption_forecast: points } },
      (key) => key,
    );
  render([slot(0, 1), slot(26, 1)]);
  assert.match(c._statsText, /Today — · tomorrow —/);
  render([slot(0, 2), slot(26, 1)]);
  assert.match(c._statsText, /Today 2\.0 kWh · tomorrow —/);
  render([slot(0, 3)]);
  assert.match(c._statsText, /Today 2\.0 kWh · tomorrow 1\.0 kWh/);
});

test("rounded partial slots merge without hiding actual power changes or gaps", () => {
  const c = card();
  // 492 W / 450 W, first two minutes rounded independently to 0.1 Wh.
  const cascade = {
    schedule: [
      block(0, 1 / 30, 16.4, [activity("terminal", 15, { source: "root" })]),
      block(1 / 30, 31 / 30, 491.7, [
        activity("terminal", 450, { source: "root" }),
      ]),
      block(31 / 30, 61 / 30, 510, [
        activity("terminal", 468, { source: "root" }),
      ]),
      block(3, 4, 510, [activity("terminal", 468, { source: "root" })]),
    ],
  };
  const groups = c._groups(c._blocks(cascade));
  assert.equal(groups.length, 3);
  assert.equal(groups[0].blocks.length, 2);
  assert.equal(c._total(groups[0].blocks, "terminal"), 465);
  const unknown = c._blocks({ schedule: [block(0, 1, 10), block(1, 2, 10)] });
  unknown[0].root_input_wh = null;
  assert.equal(c._groups(unknown).length, 2);
});

test("history uses the configured entity and never opens an invented entity", () => {
  const c = card();
  c._hass.states = {
    "sensor.soc": { attributes: { friendly_name: "Battery SOC" } },
    "sensor.out": { attributes: {} },
  };
  const cascade = {
    member_details: [
      {
        load_id: "b1",
        history_entities: { soc: "sensor.soc", output: "sensor.out" },
      },
    ],
  };
  assert.equal(c._historyEntity(cascade, "soc", "b1"), "sensor.soc");
  assert.equal(c._historyEntity(cascade, "discharge", "b1"), "sensor.out");
  assert.equal(c._historyEntity(cascade, "root"), null);
  const events = [];
  c.dispatchEvent = (e) => events.push(e);
  c._openHistory("sensor.soc");
  c._openHistory("sensor.missing");
  assert.equal(events.length, 1);
  assert.equal(events[0].type, "hass-more-info");
  assert.equal(events[0].detail.entityId, "sensor.soc");
  assert.equal(events[0].composed, true);
  assert.match(
    c._historyButton("sensor.soc", "48 %"),
    /data-history="sensor.soc"/,
  );
});

test("cursor outside a new forecast shows its valid period rather than a missing SOC", () => {
  const c = card(),
    marker = { innerHTML: "old" },
    readout = { textContent: "" };
  c._plot(
    {
      points: [
        { time: start, value: 48 },
        { time: start + 3600000, value: 60 },
      ],
      unit: "%",
      label: "SOC",
    },
    "B1",
    "blue",
  );
  c.shadowRoot.getElementById = (id) =>
    id.startsWith("marker") ? marker : readout;
  c._showTime(start - 1);
  assert.equal(marker.innerHTML, "");
  assert.ok(!readout.textContent.includes("—"));
  c._showTime(start + 1800000);
  assert.match(readout.textContent, /54,0/);
});

test("activity tracks preserve partial intervals, merge contiguous bars and clip to the selected period", () => {
  const c = card(),
    cascade = {
      schedule: [block(0, 2)],
      activity_intervals: [
        {
          kind: "charge",
          load_id: "b1",
          start: new Date(start).toISOString(),
          end: new Date(start + 15 * 60000).toISOString(),
          exact: true,
        },
        {
          kind: "charge",
          load_id: "b1",
          start: new Date(start + 15 * 60000).toISOString(),
          end: new Date(start + 30 * 60000).toISOString(),
          exact: true,
        },
        {
          kind: "output",
          load_id: "b1",
          start: new Date(start + 3600000).toISOString(),
          end: new Date(start + 7200000).toISOString(),
          exact: false,
        },
      ],
    };
  const html = c._activityTracks(cascade, "b1", "all");
  assert.match(html, /width:25%/);
  assert.match(html, /switching|Schaltzeiten unbekannt/);
  assert.equal((html.match(/class="activity-bar /g) || []).length, 2);
  c._window = () => [start + 3600000, start + 7200000];
  assert.equal(
    (
      c
        ._activityTracks(cascade, "b1", "today")
        .match(/class="activity-bar /g) || []
    ).length,
    1,
  );
});

test("small residuals use Wh and member details exclude unrelated energy flows", () => {
  const c = card(),
    cascade = {
      schedule: [
        block(0, 1, 105, [
          activity("charge", 50, { stored_energy_wh: 45 }),
          activity("charge", 50, {
            load_id: "b2",
            name: "Other",
            stored_energy_wh: 45,
          }),
        ]),
      ],
    };
  const all = c._flowList(c._blocks(cascade), cascade);
  assert.match(all, /5,0 Wh/);
  assert.match(all, /<details data-view-key="balance-/);
  const member = c._flowList(c._blocks(cascade), cascade, "b1");
  assert.ok(!member.includes("Other"));
  assert.ok(!member.includes("Bilanzrest"));
});

test("diagram click and Enter open history while arrow keys keep selecting forecast time", () => {
  const c = card(),
    listeners = {};
  c._hass.states["sensor.soc"] = { attributes: {} };
  const cascade = {
    member_details: [
      {
        load_id: "b1",
        history_entities: { soc: "sensor.soc" },
        soc_forecast: [
          { t: new Date(start).toISOString(), soc: 48 },
          { t: new Date(start + 3600000).toISOString(), soc: 60 },
        ],
      },
    ],
  };
  c._plot(c._series(cascade, "soc", "b1", "all"), "B1", "blue");
  c.shadowRoot.getElementById = () => ({
    getBoundingClientRect: () => ({ width: 600, left: 0 }),
    addEventListener: (name, handler) => (listeners[name] = handler),
  });
  const opened = [];
  let selected;
  c._openHistory = (id) => opened.push(id);
  c._showTime = (t) => (selected = t);
  c._bindCharts();
  listeners.click();
  listeners.keydown({ key: "Enter", preventDefault() {} });
  assert.deepEqual(opened, ["sensor.soc", "sensor.soc"]);
  listeners.keydown({ key: "ArrowRight", preventDefault() {} });
  assert.equal(selected, start + 3600000);
  assert.equal(opened.length, 2);
});

test("narrow grid charts keep twelve physical pixels for axis text", () => {
  const c = card();
  c._charts = [{ width: 600 }];
  const label = { style: {} };
  c.shadowRoot.getElementById = () => ({
    getBoundingClientRect: () => ({ width: 300 }),
    querySelectorAll: () => [label],
  });
  c._sizeAxes();
  assert.equal(label.style.fontSize, "24px");
});

test("forecast explains a rejected start and pending confirmation without injecting HTML", () => {
  const c = new (definitions.get("battery-manager-forecast-card"))();
  c.setConfig({ view: "full", entity: "sensor.test" });
  c.hass = {
    language: "de",
    config: { time_zone: "Europe/Berlin" },
    states: {
      "sensor.test": {
        attributes: {
          forecast: [
            { t: new Date(start).toISOString(), soc: 50 },
            { t: new Date(start + 3600000).toISOString(), soc: 60 },
          ],
          loads: [
            {
              name: "Entfeuchter <script>",
              feedin_waiting_for_confirmation: true,
              not_before: new Date(start + 2700000).toISOString(),
              rejected_candidates: [
                { start: new Date(start).toISOString(), reason: "daily_peak" },
              ],
              schedule: [],
            },
          ],
        },
      },
    },
  };
  assert.ok(
    c.shadowRoot.innerHTML.includes(
      "Einspeisung wartet auf bestätigten Laststart",
    ),
  );
  assert.ok(
    c.shadowRoot.innerHTML.includes("Frühester Start nach Mindestpause"),
  );
  assert.ok(c.shadowRoot.innerHTML.includes("Batterie-Tagesziel"));
  assert.ok(c.shadowRoot.innerHTML.includes("geprüfter Start verworfen"));
  assert.ok(!c.shadowRoot.innerHTML.includes("<script>"));
});

test("each activity hint shares the full axis and preserves its accessible description", () => {
  const c = card(),
    cascade = {
      schedule: [block(0, 2)],
      activity_intervals: [
        {
          kind: "output",
          load_id: "b1",
          start: new Date(start).toISOString(),
          end: new Date(start + 600000).toISOString(),
          exact: true,
        },
        {
          kind: "output",
          load_id: "b1",
          start: new Date(start + 6600000).toISOString(),
          end: new Date(start + 7200000).toISOString(),
          exact: false,
        },
      ],
    };
  const html = c._activityTracks(cascade, "b1", "all");
  const pairs = [
    ...html.matchAll(
      /aria-label="([^"]+)"><\/span><span class="activity-tip" aria-hidden="true">([^<]+)<\/span>/g,
    ),
  ];
  assert.equal(pairs.length, 2);
  for (const [, label, hint] of pairs) {
    assert.equal(hint, label);
    assert.match(label, /AC-Ausgang/);
  }
  assert.notEqual(pairs[0][1], pairs[1][1]);
});

test("cascade decisions include only own loads, translate reasons and escape text", () => {
  const c = card();
  c._config.entity = "sensor.test";
  c._hass.states["sensor.test"] = {
    attributes: {
      load_decisions: {
        b1: {
          name: "Akku <script>",
          rejected_candidates: [
            { start: new Date(start).toISOString(), reason: "daily_peak" },
          ],
        },
        leaf: {
          name: "Endlast",
          waiting_for_confirmation: true,
          rejected_candidates: [
            { start: "invalid", reason: "additional_import" },
          ],
        },
        unrelated: { name: "Fremd", waiting_for_confirmation: true },
      },
    },
  };
  const html = c._decisions({
    member_details: [{ load_id: "b1" }],
    terminal_load_id: "leaf",
  });
  assert.match(html, /Planungsgründe/);
  assert.match(html, /Batterie-Tagesziel/);
  assert.match(html, /Einspeisung wartet auf bestätigten Laststart/);
  assert.match(html, /Akku &lt;script&gt;/);
  assert.ok(!html.includes("<script>"));
  assert.ok(!html.includes("Fremd"));
  assert.ok(!html.includes("Invalid Date"));
  assert.equal(c._decisions({ terminal_load_id: "missing" }), "");
});

test("slot-average discharge can precede switching; shared cursor shows the actual planned state", () => {
  const c = card(),
    cascade = {
      schedule: [block(0, 1, 0, [activity("discharge", 230)])],
      activity_intervals: [
        {
          kind: "discharge",
          load_id: "b1",
          start: new Date(start + 30 * 60000).toISOString(),
          end: new Date(start + 3600000).toISOString(),
          exact: true,
        },
        {
          kind: "output",
          load_id: "b1",
          start: new Date(start).toISOString(),
          end: new Date(start + 3600000).toISOString(),
          exact: false,
        },
      ],
    };
  const series = c._series(cascade, "discharge", "b1", "all", "power");
  c._plot(series, "Battery", "orange");
  const html = c._activityTracks(cascade, "b1", "all");
  assert.equal((html.match(/class="activity-marker"/g) || []).length, 3);
  const elements = new Map();
  c.shadowRoot.getElementById = (id) => {
    if (!elements.has(id))
      elements.set(id, { style: {}, textContent: "", innerHTML: "" });
    return elements.get(id);
  };
  c._showTime(start + 15 * 60000);
  assert.equal(c._valueAt(series, start + 15 * 60000), 230);
  for (let i = 0; i < 3; i++)
    assert.equal(elements.get(`activity-marker-${i}`).style.left, "25%");
  assert.match(elements.get("activity-readout-0").textContent, /aus/);
  assert.match(elements.get("activity-readout-1").textContent, /aus/);
  assert.match(elements.get("activity-readout-2").textContent, /unbekannt/);
  assert.match(elements.get("readout-0").textContent, /230 W/);
  c._showTime(start + 30 * 60000);
  assert.match(elements.get("activity-readout-1").textContent, /ein/);
  c._showTime(start + 3600000);
  assert.equal(elements.get("activity-marker-1").hidden, true);
  assert.equal(elements.get("activity-readout-1").textContent, "");
  c._showTime(start - 1);
  for (let i = 0; i < 3; i++)
    assert.equal(elements.get(`activity-marker-${i}`).hidden, true);
});

test("activity axes drive the shared cursor with scaled pointer positions and keyboard boundaries", () => {
  for (const [width, left] of [
    [536, 48],
    [268, -50],
  ]) {
    const c = card(),
      cascade = {
        schedule: [block(0, 1)],
        activity_intervals: [
          {
            kind: "discharge",
            load_id: "b1",
            start: new Date(start + 30 * 60000).toISOString(),
            end: new Date(start + 45 * 60000).toISOString(),
            exact: true,
          },
        ],
      };
    c._activityTracks(cascade, "b1", "all");
    const listeners = {};
    c.shadowRoot.getElementById = (id) =>
      id === "activity-axis-1"
        ? {
            getBoundingClientRect: () => ({ width, left }),
            addEventListener: (name, fn) => {
              listeners[name] = fn;
            },
          }
        : null;
    c._bindCharts();
    listeners.pointermove({ clientX: left + width / 2 });
    assert.equal(c._cursorTime, start + 30 * 60000);
    listeners.keydown({ key: "ArrowRight", preventDefault() {} });
    assert.equal(c._cursorTime, start + 45 * 60000);
    listeners.keydown({ key: "ArrowLeft", preventDefault() {} });
    assert.equal(c._cursorTime, start + 30 * 60000);
    listeners.keydown({ key: "Home", preventDefault() {} });
    assert.equal(c._cursorTime, start);
    listeners.keydown({ key: "End", preventDefault() {} });
    assert.equal(c._cursorTime, start + 3600000);
    listeners.pointerdown({ clientX: left - 10 });
    assert.equal(c._cursorTime, start);
    listeners.pointerdown({ clientX: left + width + 10 });
    assert.equal(c._cursorTime, start + 3600000);
  }
});

test("fine chart schedules retain more than 100 events and show zero power in leading and trailing pauses", () => {
  const c = card(),
    cascade = {
      schedule: [block(0, 6, 1200)],
      chart_resolution: "activity",
      chart_schedule: Array.from({ length: 120 }, (_, i) =>
        block(0.5 + i / 30, 0.5 + (i + 1) / 30, 10),
      ),
      member_details: [
        {
          load_id: "b1",
          soc_forecast: [
            { t: new Date(start).toISOString(), soc: 50 },
            { t: new Date(start + 6 * 3600000).toISOString(), soc: 50 },
          ],
        },
      ],
    };
  const power = c._series(cascade, "root", null, "all", "power");
  const energy = c._series(cascade, "root", null, "all", "energy");
  assert.equal(power.blocks.length, 120);
  assert.equal(c._valueAt(power, start), 0);
  assert.equal(c._valueAt(power, start + 5 * 3600000), 0);
  assert.equal(c._valueAt(power, start + 6 * 3600000), 0);
  assert.equal(c._valueAt(energy, start + 6 * 3600000), 1.2);
  assert.equal(power.points[0].time, start);
  assert.equal(power.points.at(-1).time, start + 6 * 3600000);
  assert.equal(power.points.at(-1).value, 0);
  assert.equal(power.label, "Geplante Leistung");
});

test("cascade decisions show precise release time and translated minimum pause", () => {
  const c = card();
  c._config = { view: "full", entity: "sensor.test" };
  c._hass.states["sensor.test"] = {
    attributes: {
      load_decisions: {
        leaf: {
          name: "Endlast",
          not_before: "2026-09-08T07:45:12Z",
          rejected_candidates: [
            {
              start: "2026-09-08T07:00:00Z",
              reason: "waiting for runtime release",
            },
          ],
        },
      },
    },
  };
  const html = c._decisions({ terminal_load_id: "leaf" });
  assert.match(html, /Frühester Start nach Mindestpause/);
  assert.match(html, /09:45:12/);
  assert.match(html, /Mindestpause noch nicht abgelaufen/);
});

test("daily report keeps missing data, boundaries and runtime coverage visible in both cards", () => {
  for (const type of [
    "battery-manager-forecast-card",
    "battery-manager-cascade-card",
  ]) {
    const c = new (definitions.get(type))();
    c.setConfig({ view: "full", entity: "sensor.test" });
    const report = {
      days: [
        null,
        {
          day: "2026-09-08",
          switch_requests: 3,
          state_changes: 2,
          gap_hours: 0.5,
          metrics: {
            pv: {
              planned_wh: 1000,
              actual_wh: 900,
              error_wh: -100,
              coverage_hours: 2,
            },
            "cascade_input:b1": {
              planned_wh: 500,
              actual_wh: 400,
              coverage_hours: 1,
            },
          },
          loads: {
            b1: {
              actual_run_hours: 2,
              planned_run_hours: 1,
              runtime_coverage_hours: 3,
            },
          },
          storage_soc: { b1: { soc_min_percent: 50, soc_max_percent: 70 } },
        },
      ],
      load_names: { b1: "B1 <script>" },
      dropped_events: 2,
      last_error: "ValueError",
    };
    c.hass = {
      language: "de",
      config: { time_zone: "Europe/Berlin" },
      states: {
        "sensor.test": {
          attributes: { operation_report: report, cascades: [], forecast: [] },
        },
      },
    };
    assert.ok(c.shadowRoot.innerHTML.includes("Tagesvergleich"), type);
    assert.ok(
      c.shadowRoot.innerHTML.includes('data-view-key="operation-report"'),
      type,
    );
    assert.ok(
      c.shadowRoot.innerHTML.includes(
        'data-view-key="operation-day-legacy-2026-09-08"',
      ),
      type,
    );
    assert.ok(c.shadowRoot.innerHTML.includes("Durchleitung"), type);
    assert.ok(c.shadowRoot.innerHTML.includes("B1 &lt;script&gt;"), type);
    assert.ok(!c.shadowRoot.innerHTML.includes("<script>"), type);
    assert.ok(c.shadowRoot.innerHTML.includes("—"), type);
    assert.ok(
      c.shadowRoot.innerHTML.includes("Abdeckung Aktorzeit/Energie"),
      type,
    );
    assert.ok(
      c.shadowRoot.innerHTML.includes("Aufzeichnungsfehler aufgetreten"),
      type,
    );
    c.hass = { ...c._hass, language: "en" };
    assert.ok(c.shadowRoot.innerHTML.includes("Daily comparison"), type);
  }
});

test("execution constraints distinguish deadlines, proposals and unconfirmed restart in both languages", () => {
  const c = card();
  c._config = { view: "full", entity: "sensor.test" };
  const execution = {
    minimum_run_until: "2026-09-08T07:45:12Z",
    predrain_not_before: "2026-09-08T08:00:00Z",
    check_at: "2026-09-08T08:01:00Z",
    phase: "waiting_stability",
    stable_plans: 2,
    required_stable_plans: 3,
    confirmation_pending: true,
  };
  c._hass.states["sensor.test"] = {
    attributes: {
      load_decisions: { leaf: { name: "Endlast <script>", execution } },
    },
  };
  const html = c._decisions({ terminal_load_id: "leaf" });
  assert.match(html, /09:45:12/);
  assert.match(html, /2 \/ 3/);
  assert.match(html, /Gerätebestätigung/);
  assert.match(html, /Endlast &lt;script&gt;/);
  assert.ok(!html.includes("<script>"));
  execution.phase = "restart_reconciliation";
  assert.match(
    c._decisions({ terminal_load_id: "leaf" }),
    /Zustandsabgleich nach Neustart/,
  );
  c._hass.language = "en";
  const english = c._decisions({ terminal_load_id: "leaf" });
  assert.match(english, /reconciling state after restart/);
  assert.match(english, /Check deadline, not a promised start/);
});

test("both cards explain actual feed-in decisions, grouping adjacent reasons and escaping unknown codes", () => {
  for (const type of [
    "battery-manager-forecast-card",
    "battery-manager-cascade-card",
  ]) {
    const c = new (definitions.get(type))();
    c.setConfig({ view: "full", entity: "sensor.test" });
    const decisions = [
      { start: "2026-09-08T07:00:00Z", reason: "feature_disabled" },
      { start: "2026-09-08T07:30:00Z", reason: "feature_disabled" },
      { start: "invalid", reason: "manual_setpoint" },
      null,
      { start: "2026-09-08T08:00:00Z", reason: "<script>" },
    ];
    c.hass = {
      language: "de",
      config: { time_zone: "Europe/Berlin" },
      states: {
        "sensor.test": {
          attributes: {
            feedin_decisions: decisions,
            cascades: [],
            forecast: [],
          },
        },
      },
    };
    assert.match(c.shadowRoot.innerHTML, /Einspeisungsgründe/);
    assert.equal(
      c.shadowRoot.innerHTML.split("Vorzeitige Einspeisung deaktiviert")
        .length - 1,
      1,
    );
    assert.match(c.shadowRoot.innerHTML, /09:00/);
    assert.match(c.shadowRoot.innerHTML, /&lt;script&gt;/);
    assert.ok(!c.shadowRoot.innerHTML.includes("<script>"));
    c.hass = { ...c._hass, language: "en" };
    assert.match(c.shadowRoot.innerHTML, /Early feed-in disabled/);
  }
});

test("refresh retains nested disclosures by identity, focus and scrolling despite reordered days", () => {
  const make = (id, open = false) => ({
    dataset: { viewKey: id },
    open,
    querySelector: () => ({
      focus: (options) => {
        focused = id;
        assert.equal(options.preventScroll, true);
      },
    }),
  });
  let focused = null;
  const old = [
    make("operation-report", true),
    make("operation-day-legacy-2026-09-08", true),
    make("feedin-decisions", false),
  ];
  const fresh = [
    make("feedin-decisions", true),
    make("operation-report"),
    make("operation-day-2026-09-09"),
    make("operation-day-legacy-2026-09-08"),
  ];
  const oldTable = {
    dataset: { scrollKey: "operation-table-2026-09-08" },
    scrollTop: 0,
    scrollLeft: 95,
  };
  const newTable = {
    dataset: { scrollKey: "operation-table-2026-09-08" },
    scrollTop: 0,
    scrollLeft: 0,
  };
  const host = { scrollTop: 420, scrollLeft: 0 };
  let updated = false;
  const root = {
    activeElement: { tagName: "SUMMARY", parentElement: old[1] },
    querySelectorAll(selector) {
      if (selector === "details[data-view-key]") return updated ? fresh : old;
      if (selector === "[data-scroll-key]")
        return [updated ? newTable : oldTable];
      return [];
    },
    set innerHTML(value) {
      assert.equal(value, "new values");
      updated = true;
      host.scrollTop = 0;
    },
  };
  context.refreshCard = { shadowRoot: root, parentNode: host };
  vm.runInContext('replaceCardHTML(refreshCard, "new values")', context);
  assert.equal(fresh[0].open, false);
  assert.equal(fresh[1].open, true);
  assert.equal(fresh[2].open, false);
  assert.equal(fresh[3].open, true);
  assert.equal(focused, "operation-day-legacy-2026-09-08");
  assert.equal(host.scrollTop, 420);
  assert.equal(newTable.scrollLeft, 95);
  delete context.refreshCard;
});

test("visible day remains anchored when refreshed content above it grows", () => {
  let updated = false;
  const node = (top) => ({
    dataset: { viewKey: "operation-day-legacy-2026-09-08" },
    getBoundingClientRect: () => ({ top, bottom: top + 500 }),
  });
  const old = node(80),
    fresh = node(150);
  const host = {
    scrollTop: 400,
    scrollLeft: 0,
    scrollHeight: 2000,
    clientHeight: 600,
  };
  const root = {
    querySelectorAll(selector) {
      return selector === "[data-view-key], [data-scroll-key]"
        ? [updated ? fresh : old]
        : [];
    },
    set innerHTML(_) {
      updated = true;
    },
  };
  context.refreshCard = { shadowRoot: root, parentNode: host };
  vm.runInContext('replaceCardHTML(refreshCard, "new values")', context);
  assert.equal(host.scrollTop, 470);
  delete context.refreshCard;
});

test("refresh reuses the rendered HA frame while updating its content and attributes", () => {
  const attributes = new Map([
    ["header", "Old"],
    ["obsolete", "yes"],
  ]);
  const frame = {
    get attributes() {
      return [...attributes].map(([name, value]) => ({ name, value }));
    },
    removeAttribute: (name) => attributes.delete(name),
    setAttribute: (name, value) => attributes.set(name, value),
    replaceChildren(...nodes) {
      this.children = nodes;
    },
  };
  const nextFrame = {
    attributes: [{ name: "header", value: "New" }],
    childNodes: [{ textContent: "Updated plan" }],
    replaceWith(node) {
      assert.equal(node, frame);
    },
  };
  const template = { content: { querySelector: () => nextFrame } };
  const root = {
    querySelector: () => frame,
    querySelectorAll: () => [],
    replaceChildren(content) {
      assert.equal(content, template.content);
    },
    set innerHTML(_) {
      assert.fail(
        "Replacing the rendered HA frame collapses its height until Lit updates",
      );
    },
  };
  context.refreshCard = {
    shadowRoot: root,
    ownerDocument: { createElement: () => template },
  };
  vm.runInContext('replaceCardHTML(refreshCard, "new markup")', context);
  assert.equal(template.innerHTML, "new markup");
  assert.deepEqual([...attributes], [["header", "New"]]);
  assert.equal(frame.children[0].textContent, "Updated plan");
  delete context.refreshCard;
});

test("slotted scroll host is restored before anchoring after a browser scroll clamp", () => {
  let updated = false;
  const host = {
    scrollTop: 400,
    scrollLeft: 15,
    scrollHeight: 2000,
    clientHeight: 600,
  };
  const anchor = {
    dataset: { viewKey: "day" },
    getBoundingClientRect: () => ({
      top: 480 + (updated ? 70 : 0) - host.scrollTop,
      bottom: 900 - host.scrollTop,
    }),
  };
  const root = {
    querySelectorAll: (selector) =>
      selector === "[data-view-key], [data-scroll-key]" ? [anchor] : [],
    set innerHTML(_) {
      updated = true;
      host.scrollTop = 0;
      host.scrollLeft = 0;
    },
  };
  context.refreshCard = {
    shadowRoot: root,
    parentNode: {},
    assignedSlot: { parentNode: host },
  };
  vm.runInContext('replaceCardHTML(refreshCard, "new markup")', context);
  assert.equal(host.scrollTop, 470);
  assert.equal(host.scrollLeft, 15);
  delete context.refreshCard;
});

// F-STANDALONE-LOADS-CARD: exercise the registered card, not a copied renderer.
const LoadsCard = definitions.get("battery-manager-loads-card");
const loadsCard = (loads, cascades = []) => {
  const c = new LoadsCard();
  c.setConfig({ view: "full", entity: "sensor.forecast", hours: 48 });
  c.hass = {
    language: "de",
    config: { time_zone: "Europe/Berlin" },
    states: { "sensor.forecast": { attributes: { loads, cascades } } },
  };
  return c;
};
test("standalone card registration, exclusions and exact partial-slot energy", () => {
  const c = loadsCard(
    [
      {
        load_id: "one",
        name: "Heizung <script>",
        planning_power_w: 300,
        planning_power_source: "learned",
        active: true,
        schedule: [
          { ...block(0, 0.5), wh: 150 },
          { ...block(1, 2), wh: 200 },
        ],
      },
      { load_id: "member" },
      { load_id: "terminal" },
      { load_id: "flagged", managed_by_cascade: "c1" },
    ],
    [{ members: ["member"], terminal_load_id: "terminal" }],
  );
  const loads = c._cascades();
  assert.equal(loads.length, 1);
  assert.equal(
    c._valueAt(
      c._series(loads[0], "root", null, "all", "power"),
      start + 15 * 60000,
    ),
    300,
  );
  assert.equal(
    c._valueAt(
      c._series(loads[0], "root", null, "all", "power"),
      start + 45 * 60000,
    ),
    0,
  );
  assert.equal(
    c._valueAt(
      c._series(loads[0], "root", null, "all", "energy"),
      start + 120 * 60000,
    ),
    0.35,
  );
  assert.match(c.shadowRoot.innerHTML, /Heizung &lt;script&gt;/);
  assert.match(c.shadowRoot.innerHTML, /Empfehlung: ein/);
  assert.match(c.shadowRoot.innerHTML, /300 W · gelernt/);
  assert.ok(!c.shadowRoot.innerHTML.includes("<script>"));
  const picker = context.window.customCards.find(
    (v) => v.type === "battery-manager-loads-card",
  );
  assert.equal(picker.preview, true);
  assert.ok(LoadsCard.getConfigForm().schema.some((v) => v.name === "entity"));
});
test("standalone card preserves period by load identity and reports missing data", () => {
  const c = loadsCard([
    { load_id: "a", name: "A" },
    { load_id: "b", name: "B" },
  ]);
  c._ui(c._cascades()[0], 0).period = "all";
  c.hass = {
    ...c._hass,
    states: {
      "sensor.forecast": {
        attributes: {
          loads: [
            { load_id: "b", name: "B" },
            {
              load_id: "a",
              name: "A",
              available: false,
              soc_stale: true,
              target_soc_percent: 90,
            },
          ],
        },
      },
    },
  };
  assert.equal(c._ui(c._cascades()[1], 1).period, "all");
  assert.match(c.shadowRoot.innerHTML, /— W/);
  assert.match(c.shadowRoot.innerHTML, /— % \/ 90,0 %/);
  assert.match(c.shadowRoot.innerHTML, /Nicht verfügbar/);
  assert.match(c.shadowRoot.innerHTML, /Keine Laufzeit/);
  assert.match(loadsCard([]).shadowRoot.innerHTML, /Keine Lasten außerhalb/);
});
test("standalone clipping keeps energy and absent Wh stays unknown", () => {
  const c = loadsCard([
    { load_id: "a", schedule: [{ ...block(0, 1), wh: 400 }] },
  ]);
  c._window = () => [start + 15 * 60000, start + 45 * 60000];
  const load = c._cascades()[0];
  assert.equal(c._total(c._blocks(load, "today"), "root"), 200);
  assert.equal(
    c._valueAt(
      c._series(load, "root", null, "today", "power"),
      start + 30 * 60000,
    ),
    400,
  );
  const missing = loadsCard([{ load_id: "m", schedule: [block(0, 1)] }]);
  assert.equal(
    missing._total(missing._blocks(missing._cascades()[0]), "root"),
    null,
  );
});

test("reserve report explains the physical headroom policy without inventing a hold target", () => {
  const render = vm.runInContext("reserveReport", context);
  for (const mode of ["active", "shadow"]) {
    const html = render(
      { language: "de", config: { time_zone: "Europe/Berlin" } },
      {
        mode,
        hold_soc_percent: 88,
        hold_shortfall_wh: 999,
        hold_achievable: false,
        actual_soc_percent: 70,
        headroom_wh: 1000,
        unavoidable_export_wh: 250,
        inverter_limit_w: 125,
        decision_reason: "pv_headroom_preparation",
        preparation_horizon_end: "2026-09-28T22:00:00Z",
        preparation_start: "<script>",
        upper_pv_factor: 1.2,
      },
    );
    assert.match(html, /gesamten verfügbaren Prognosehorizont/);
    assert.match(html, /zusätzlichen Freiraum im Speicher/);
    assert.match(html, /Inverterfreigabe im Plan/);
    assert.match(html, /125 W/);
    assert.match(html, /Unvermeidbare prognostizierte Einspeisung/);
    assert.match(html, /250 Wh/);
    assert.match(html, /29\.09\.2026, 00:00/);
    assert.match(html, /Ist-SOC/);
    assert.doesNotMatch(html, /Halteziel|Fehlende Reserve|88|999|<script>/);
    if (mode === "shadow")
      assert.match(html, /bisherige Steuerung bleibt aktiv/);
  }
  assert.equal(render({}, { mode: "off" }), "");
});

function reserveForecastCard(mode, language = "en") {
  const c = new (definitions.get("battery-manager-forecast-card"))();
  c.setConfig({ view: "full", entity: "sensor.reserve" });
  c.hass = {
    language,
    config: { time_zone: "Europe/Berlin" },
    states: {
      "sensor.reserve": {
        attributes: {
          soc_threshold_percent: 73,
          battery_min_soc_percent: 5,
          battery_max_soc_percent: 95,
          inverter_min_soc_percent: 20,
          soc_buffer_percent: 8,
          reserve: { mode, decision_reason: "no_preparation_needed" },
          forecast: [
            { t: "2026-09-27T10:00:00+02:00", soc: 50 },
            { t: "2026-09-27T11:00:00+02:00", soc: 55 },
          ],
        },
      },
    },
  };
  return c;
}

test("active reserve omits the inverter floor and legacy threshold from summary, SVG, accessibility and hover", () => {
  for (const language of ["de", "en"]) {
    const c = reserveForecastCard("active", language);
    const floor =
      language === "de" ? "Inverter-Untergrenze" : "Inverter lower limit";
    const html = c.shadowRoot.innerHTML;
    assert.doesNotMatch(html, /T\*|threshold 73|Schwelle 73/);
    assert.ok(!html.includes(floor));
    assert.doesNotMatch(html, /data-marker="inverter-floor/);
    assert.deepEqual(html.match(/data-soc-curve="[^"]+"/g), [
      'data-soc-curve="expected"',
    ]);
    const marker = {},
      readout = {};
    c.shadowRoot.getElementById = (id) => (id === "readout" ? readout : marker);
    c._showSlot(0);
    assert.ok(!readout.innerHTML.includes(floor));
    assert.doesNotMatch(readout.innerHTML, /T\*|73/);
  }
});

test("off and shadow preserve the legacy threshold while the active policy does not", () => {
  for (const mode of ["off", "shadow"]) {
    const html = reserveForecastCard(mode).shadowRoot.innerHTML;
    assert.match(html, /threshold 73 %/);
    assert.match(html, /aria-label="[^"]*threshold 73 %/);
  }
});

test("reserve horizon follows HA local midnight across both DST transitions", () => {
  const render = vm.runInContext("reserveReport", context);
  for (const [timestamp, date] of [
    ["2026-03-29T22:00:00Z", "30.03.2026"],
    ["2026-10-25T23:00:00Z", "26.10.2026"],
  ]) {
    const html = render(
      { language: "de", config: { time_zone: "Europe/Berlin" } },
      { mode: "active", preparation_horizon_end: timestamp },
    );
    assert.ok(html.includes(`${date}, 00:00`));
    assert.match(html, /Kein Entscheidungsgrund verfügbar/);
  }
});

test("reserve decisions expose concrete bilingual reasons and unknown codes stay diagnostic", () => {
  const render = vm.runInContext("reserveReport", context);
  const cases = [
    [
      "no_preparation_needed",
      "No additional AC discharge for PV preparation is needed now",
      "Aktuell ist keine zusätzliche AC-Entladung",
    ],
    ["pv_headroom_preparation", "Forecast PV requires", "erwartete PV-Energie"],
    [
      "dc_support_protection",
      "DC supply protection",
      "Schutz der DC-Versorgung",
    ],
    [
      "manual_support",
      "Manual PSU support",
      "Manuell angeforderte Netzteilstützung",
    ],
    ["no_ac_demand", "No usable AC demand", "kein nutzbarer AC-Verbrauch"],
    [
      "dc_reserve_holding",
      "DC power supplies preserve",
      "DC-Netzteile erhalten",
    ],
  ];
  for (const [reason, en, de] of cases)
    for (const [language, text] of [
      ["en", en],
      ["de", de],
    ]) {
      assert.ok(
        render(
          { language },
          { mode: "active", decision_reason: reason },
        ).includes(text),
      );
    }
  const unknown = render(
    { language: "en" },
    { mode: "active", decision_reason: "<img src=x>" },
  );
  assert.match(unknown, /No decision reason available/);
  assert.doesNotMatch(unknown, /<img/);
});

test("reserve with zero current headroom can still announce preparation later", () => {
  const render = vm.runInContext("reserveReport", context);
  for (const [language, reason, label] of [
    [
      "en",
      "No additional AC discharge for PV preparation is needed now.",
      "Additional headroom needed now",
    ],
    [
      "de",
      "Aktuell ist keine zusätzliche AC-Entladung zur PV-Vorbereitung nötig.",
      "Jetzt zusätzlich benötigter Freiraum",
    ],
  ]) {
    const html = render(
      { language, config: { time_zone: "Europe/Berlin" } },
      {
        mode: "active",
        decision_reason: "no_preparation_needed",
        headroom_wh: 0,
        inverter_limit_w: 0,
        preparation_start: "2026-09-28T04:00:00Z",
        preparation_horizon_end: "2026-09-28T22:00:00Z",
      },
    );
    assert.ok(html.includes(reason));
    assert.ok(html.includes(label));
    assert.match(html, /06:00/);
    assert.doesNotMatch(
      html,
      /No additional PV headroom is needed today or tomorrow|Heute und morgen wird kein zusätzlicher PV-Freiraum benötigt/,
    );
  }
});

test("reserve report identifies the actual 24 V transfer block", () => {
  const render = vm.runInContext("reserveReport", context);
  for (const language of ["de", "en"]) {
    const blocked = render(
      { language },
      { mode: "active", dc24_transfer_verified: false },
    );
    assert.match(blocked, /data-reserve-transfer="unverified"/);
    const cleared = render(
      { language },
      { mode: "active", dc24_transfer_verified: true },
    );
    assert.doesNotMatch(cleared, /data-reserve-transfer/);
  }
});

test("market report separates preferred windows from mandatory operation and personal savings", () => {
  const render = vm.runInContext("reserveReport", context);
  const hass = { language: "de", config: { time_zone: "Europe/Berlin" } };
  const html = render(hass, {
    mode: "active",
    market: {
      enabled: true,
      status: "available",
      avoided_grid_import_wh: 125,
      preferred_intervals: [
        { start: "2026-10-02T17:00:00Z", end: "2026-10-02T18:00:00Z" },
      ],
    },
  });
  assert.match(html, /EPEX verfügbar/);
  assert.match(html, /keine Pflichtlaufzeit/);
  assert.match(html, /19:00/);
  assert.match(html, /20:00/);
  assert.match(html, /125 Wh/);
  assert.doesNotMatch(html, /Ersparnis|€|EUR/);
  const fallback = render(hass, {
    mode: "active",
    market: { enabled: true, status: "invalid" },
  });
  assert.match(fallback, /Keine nutzbare EPEX-Zeitreihe/);
  const disabled = render(hass, { mode: "active", market: { enabled: false } });
  assert.match(disabled, /Deaktiviert/);
});

test("market report joins adjacent quarter-hours without mutating telemetry", () => {
  const render = vm.runInContext("reserveReport", context);
  const intervals = [
    { start: "2026-10-02T17:00:00Z", end: "2026-10-02T17:15:00Z" },
    { start: "2026-10-02T17:15:00Z", end: "2026-10-02T17:30:00Z" },
    null,
  ];
  const html = render(
    { language: "en", config: { time_zone: "UTC" } },
    {
      mode: "active",
      market: {
        enabled: true,
        status: "available",
        preferred_intervals: intervals,
      },
    },
  );
  assert.match(html, /17:00/);
  assert.match(html, /17:30/);
  assert.doesNotMatch(html, /17:15/);
  assert.equal(intervals[0].end, "2026-10-02T17:15:00Z");
});

for (const [language, cached, unknown, label] of [
  ["en", "Cached value", "Unknown", "SOC read for this plan"],
  [
    "de",
    "Zwischengespeicherter Wert",
    "Unbekannt",
    "SOC-Ablesung für diesen Plan",
  ],
]) {
  test(`SOC provenance and publication age are explicit and escaped (${language})`, () => {
    const c = loadsCard([]);
    c._hass.language = language;
    const observation = {
      source: "cached",
      soc_percent: 64.8,
      observed_at: "2026-10-28T10:00:00Z",
      age_seconds: 41 * 3600,
    };
    const html = c._socObservation({ soc_observation: observation });
    assert.ok(html.includes(cached));
    assert.ok(html.includes(label));
    assert.match(html, /41[.,]0 h/);
    assert.match(html, /64[.,]8/);
    assert.ok(html.includes(`aria-label="${label}"`));
    for (const bad of [
      undefined,
      null,
      {},
      { ...observation, observed_at: null },
      { ...observation, age_seconds: null },
      { ...observation, age_seconds: -1 },
      { ...observation, age_seconds: 8 * 24 * 3600 },
      { ...observation, age_seconds: "0" },
      { ...observation, source: "toString" },
      { ...observation, source: "__proto__" },
    ]) {
      const result = c._socObservation({ soc_observation: bad });
      assert.ok(result.includes(unknown));
      assert.doesNotMatch(result, /0[.,]0 h/);
    }
    const malicious = c._socObservation({
      soc_observation: {
        ...observation,
        source: '<img src=x onerror="alert(1)">',
        observed_at: '<img src=x onerror="alert(1)">',
        soc_percent: "<img>",
      },
    });
    assert.doesNotMatch(malicious, /<img|onerror/);
    assert.ok(malicious.includes(unknown));
    const live = c._socObservation({
      soc_observation: { ...observation, source: "live-source" },
    });
    assert.ok(
      live.includes(
        language === "en"
          ? "device freshness unconfirmed"
          : "Geräteaktualität unbestätigt",
      ),
    );
  });
}
