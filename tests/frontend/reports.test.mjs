import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  inverterControlReport,
  operationReport,
  outlookExplanation,
  sourceHealthReport,
  stateNotice,
  reserveReport,
  inputControlReport,
  storageReport,
  rechargeReport,
  socCoordinateReport,
  psuObservationReport,
} from "../../frontend/reports.js";
import { selectionTime } from "../../frontend/time.js";
const hass = { language: "en", config: { time_zone: "Europe/Berlin" } };

test("normal SOC reconciliation explains BMS change and measured energy separately", () => {
  const html = socCoordinateReport(hass, {
    coordinate: {
      phase: "reconciling",
      level: "info",
      last_event: { at: Date.parse("2026-02-03T11:34:00Z") / 1000 },
      residual: {
        observed_soc_delta_percent: 9,
        energy_equivalent_soc_delta_percent: 1.5,
        residual_percent: 7.5,
        covered_seconds: 300,
      },
    },
  });
  assert.match(html, /SOC coordinate is being adjusted/);
  assert.match(html, /Change reported by the BMS<\/dt><dd>9 %/);
  assert.match(html, /measured energy change<\/dt><dd>1.5 %/);
  assert.match(html, /linear energy estimate<\/dt><dd>7.5 %/);
  assert.match(html, /12:34:00/);
  assert.match(html, /not itself a device fault/);
  assert.match(html, /Conservative SOC forecast/);
  assert.doesNotMatch(html, /role="alert"|data-history-error/);
});

test("many stored points do not conceal conflicting delivery coordinates", () => {
  const html = socCoordinateReport(
    { ...hass, language: "de" },
    {
      sample_count: 1518,
      coordinate: { phase: "settling" },
      qualification: {
        query_current_a: 0.706,
        current_covered: false,
        roles: [
          {
            role: "delivery",
            reason: "conflicting_coordinates",
            near_count: 12,
            span_seconds: 1800,
            spread_percent: 9,
          },
          {
            role: "off",
            reason: "insufficient_span",
            near_count: 4,
            span_seconds: 920,
            spread_percent: 0,
          },
        ],
      },
    },
  );
  assert.match(html, /Stabile Beobachtungen nach der Nachführung sammeln/);
  assert.match(html, /Ältere und neuere SOC-Ablesungen widersprechen sich/);
  assert.match(html, /Beobachtungszeitspanne zu kurz/);
  assert.match(html, /12 nahe Beobachtungen/);
  assert.match(html, /Streuung: 9 %/);
  assert.match(html, /0,7 A/);
  assert.match(html, /eingeschaltetes Netzteil garantiert keine zukünftige/);
});

test("coordinate diagnostics preserve unknown values and escape unexpected phases", () => {
  const html = socCoordinateReport(hass, {
    coordinate: { phase: "<script>", last_event: { at: Number.NaN } },
    qualification: {
      query_current_a: null,
      reason: "out_of_current_range",
      roles: [
        { role: "delivery", reason: "expired" },
        { role: "<img>", reason: "qualified" },
      ],
    },
  });
  assert.match(html, /Unknown observation/);
  assert.match(html, /outside the observed range/);
  assert.match(html, /Evidence has expired/);
  assert.match(html, /— A/);
  assert.doesNotMatch(html, /<script>|<img>|NaN|>null</);
});

test("legacy payloads do not invent coordinate evidence or a measured SOC", () => {
  assert.equal(socCoordinateReport(hass, undefined), "");
  assert.equal(socCoordinateReport(hass, { bands: [] }), "");
  const html = socCoordinateReport(hass, {
    coordinate: {
      phase: "tracking",
      residual: {
        observed_soc_delta_percent: 0,
        energy_equivalent_soc_delta_percent: 0,
        covered_seconds: 60,
      },
    },
  });
  assert.match(html, /BMS<\/dt><dd>0 %/);
  assert.match(html, /measured energy change<\/dt><dd>0 %/);
  assert.match(html, /does not independently determine absolute SOC/);
});

test("PSU ON and missing measurements never manufacture present or future delivery", () => {
  const html = psuObservationReport(hass, [
    {
      source_id: "dc48",
      quality: "unknown",
      confirmed_on: true,
      ac_input_w: null,
      dc_output_w: null,
      present_delivery_w: null,
      efficiency: null,
      channel_reasons: {
        ac_input: "not_configured",
        dc_output: "not_configured",
      },
    },
  ]);
  assert.match(html, /Confirmed switch state<\/dt><dd>On/);
  assert.match(html, /present DC delivery<\/dt><dd>— W/);
  assert.match(html, /Not configured/);
  assert.match(html, /do not establish future delivery/);
  assert.doesNotMatch(html, /<dd>0 W/);
});

test("PSU observation shows actual zero and refuses a fabricated efficiency", () => {
  const html = psuObservationReport({ ...hass, language: "de" }, [
    {
      source_id: "dc24",
      quality: "measured",
      confirmed_on: false,
      ac_input_w: 0,
      dc_output_w: 0,
      present_delivery_w: 0,
      efficiency: 1.4,
    },
    { source_id: "<script>" },
  ]);
  assert.match(html, /Bestätigter Schaltzustand<\/dt><dd>Aus/);
  assert.match(html, /Status<\/dt><dd>Messung vorhanden/);
  assert.match(html, /Beobachtete DC-Abgabe<\/dt><dd>0 W/);
  assert.match(html, /überdeckten Messungen<\/dt><dd>—/);
  assert.doesNotMatch(html, /140|<script>/);
  assert.equal(psuObservationReport(hass, undefined), "");
  assert.equal(psuObservationReport(hass, [{ source_id: "unknown" }]), "");
});

test("PSU observation displays only finite DC estimates separately from measurements", () => {
  for (const [language, label] of [
    ["en", "Estimated DC output from AC"],
    ["de", "Geschätzte DC-Abgabe aus AC"],
  ]) {
    const render = (estimated_dc_output_w) =>
      psuObservationReport({ ...hass, language }, [
        {
          source_id: "dc24",
          ac_input_w: 100,
          dc_output_w: null,
          estimated_dc_output_w,
        },
      ]);
    assert.ok(render(81).includes(`<dt>${label}</dt><dd>81 W</dd>`));
    assert.ok(render(0).includes(`<dt>${label}</dt><dd>0 W</dd>`));
    assert.match(render(81), /<dd>100 W<\/dd>.*<dd>— W<\/dd>/s);
    for (const missing of [undefined, null, "81", Infinity, NaN])
      assert.ok(!render(missing).includes(label));
  }
});

test("PSU quality codes match actual runtime vocabulary in both languages", () => {
  for (const [language, expected] of [
    [
      "en",
      ["Measurement available", "Source state is not confirmed", "invalid"],
    ],
    [
      "de",
      ["Messung vorhanden", "Quellenzustand ist nicht bestätigt", "ungültig"],
    ],
  ]) {
    for (const [index, quality] of [
      "measured",
      "unconfirmed",
      "incompatible",
    ].entries()) {
      const html = psuObservationReport({ ...hass, language }, [
        {
          source_id: "dc48",
          quality,
          confirmed_on: true,
          dc_output_w: 40,
          present_delivery_w: quality === "measured" ? 40 : null,
          channel_reasons: { ac_input: "previous_source_generation" },
        },
      ]);
      assert.ok(html.includes(expected[index]));
      assert.doesNotMatch(html, /psu_quality_|psu_channel_/);
    }
  }
});

test("actual PSU channel reasons distinguish measurement, limits and missing evidence", () => {
  const reasons = [
    "measured",
    "missing",
    "incompatible",
    "hardware_limit",
    "unconfirmed",
    "stale",
    "previous_source_generation",
  ];
  for (const language of ["en", "de"]) {
    const rows = reasons.map((reason) =>
      psuObservationReport({ ...hass, language }, [
        {
          source_id: "dc48",
          quality: "unknown",
          channel_reasons: { dc_output: reason },
        },
      ]),
    );
    assert.equal(new Set(rows).size, reasons.length);
    for (const html of rows) {
      assert.doesNotMatch(
        html,
        /psu_channel_|Unknown observation|Unbekannte Beobachtung/,
      );
    }
  }
});

test("missing covered or band intervals stay unknown while an actual zero remains zero", () => {
  const html = socCoordinateReport(hass, {
    coordinate: { phase: "tracking", residual: { covered_seconds: null } },
    qualification: {
      roles: [
        { role: "on", reason: "insufficient_samples", span_seconds: null },
        { role: "off", reason: "insufficient_span", span_seconds: 0 },
      ],
    },
  });
  assert.match(html, /Covered comparison interval<\/dt><dd>— min/);
  assert.match(
    html,
    /Too few comparable observations · — nearby observations · — min/,
  );
  assert.match(
    html,
    /Observation span is too short · — nearby observations · 0 min/,
  );
});

test("inverter permission distinguishes the captured plan, command and physical feedback", () => {
  const attributes = {
    reserve: { mode: "active", inverter_limit_w: 0 },
    live_ac: { limit_w: 2300, confirmed: true, reason: "measured_ac_demand" },
    plan_metadata: {
      captured_at: "2026-10-02T08:00:00Z",
      activated_at: "2026-10-02T08:00:10Z",
    },
    inverter_control: {
      requested_limit_w: 2300,
      observed_limit_w: 0,
      confirmed: false,
      requested_at: "2026-10-02T08:01:00Z",
      observed_at: "2026-10-02T07:55:00Z",
    },
  };
  const html = inverterControlReport(hass, attributes, "50");
  assert.match(html, /Inverter permission in the plan<\/dt><dd>0 W/);
  assert.match(html, /Requested inverter limit<\/dt><dd>2,300 W/);
  assert.match(html, /Reported device limit<\/dt><dd>0 W/);
  assert.match(html, /Device confirmation pending/);
  assert.match(html, /10:00:00/);
  assert.match(html, /10:01:00/);
  assert.match(html, /09:55:00/);
  assert.match(html, /Measured AC demand/);
  assert.match(html, /not measured inverter power/);
  const stale = inverterControlReport(hass, attributes, "unavailable");
  assert.match(stale, /Last known inverter/);

  const confirmed = inverterControlReport(
    hass,
    {
      ...attributes,
      inverter_control: {
        ...attributes.inverter_control,
        observed_limit_w: 2300,
        confirmed: true,
      },
    },
    "50",
  );
  assert.match(confirmed, /Inverter permission in the plan<\/dt><dd>0 W<\/dd>/);
  assert.match(confirmed, /Requested inverter limit<\/dt><dd>2,300 W<\/dd>/);
  assert.match(confirmed, /Reported device limit<\/dt><dd>2,300 W<\/dd>/);
  assert.match(confirmed, /Device confirmation<\/dt><dd>Confirmed<\/dd>/);
  assert.doesNotMatch(confirmed, /Device confirmation pending/);
});

test("SOC coordinate hold is explained as waiting for a fresh plan in both languages", () => {
  for (const [language, expected] of [
    ["en", "Waiting for SOC coordinate stabilization and a fresh plan"],
    ["de", "Warte auf stabilisierte SOC-Koordinate und frischen Plan"],
  ]) {
    const html = inverterControlReport(
      { ...hass, language },
      {
        live_ac: { limit_w: 0, reason: "soc_coordinate_hold" },
      },
    );
    assert.ok(html.includes(expected));
    assert.doesNotMatch(html, /live_ac_reason_soc_coordinate_hold/);
  }
});

test("old diagnostics cannot manufacture a confirmed device limit from live permission", () => {
  const html = inverterControlReport(hass, {
    reserve: { mode: "active", inverter_limit_w: 0 },
    live_ac: { limit_w: 2300, confirmed: true },
  });
  assert.match(html, /Requested inverter limit<\/dt><dd>— W/);
  assert.match(html, /Reported device limit<\/dt><dd>— W/);
  assert.doesNotMatch(html, /Confirmed<\/dd>/);
});

test("an empty archive preserves its error and zero measurement coverage remains unknown", () => {
  assert.match(
    operationReport(hass, { days: [], last_error: "corrupt" }),
    /data-history-error/,
  );
  assert.match(
    operationReport(hass, { days: [], last_error: "corrupt" }),
    /No recorded daily reports/,
  );
  assert.match(
    operationReport(hass, {
      days: [
        {
          day: "2026-10-02",
          metrics: {
            grid_import: {
              planned_wh: 0,
              actual_wh: 0,
              error_wh: 0,
              coverage_hours: 0,
            },
          },
        },
      ],
    }),
    /Grid import<\/th><td>—<\/td><td>—<\/td><td>—<\/td><td>0 h/,
  );
});

test("source roles retain unavailable, stale and unconfigured distinctions without inferring freshness", () => {
  const html = sourceHealthReport(hass, [
    {
      role: "ac",
      entity_id: "sensor.house",
      status: "stale",
      value: 0,
      unit: "W",
      reported_at: "2026-10-02T07:00:00Z",
      fallback: "static",
    },
    { role: "pv", entity_id: null, status: "not_configured" },
    {
      role: "grid_import",
      entity_id: "sensor.grid_import",
      status: "unavailable",
    },
    {
      role: "grid_export",
      entity_id: "sensor.grid_export",
      status: "stale",
    },
    { role: "market", entity_id: "sensor.missing", status: "not_found" },
    {
      role: "washer_power",
      entity_id: "sensor.washer",
      status: "supply_conflict",
      value: 30,
      unit: "W",
    },
    {
      role: "dryer_power",
      entity_id: "sensor.dryer",
      status: "expected_offline",
    },
    { role: "<img>", status: "invalid", error: "<script>" },
  ]);
  assert.match(
    html,
    /Stale publication<br>Fallback: static<\/td><td>0 W<\/td>/,
  );
  assert.match(
    html,
    /PV power<br>Not configured<\/th><td>Not configured<\/td><td>—<\/td>/,
  );
  assert.match(
    html,
    /Grid import<br>[^<]*<button[^>]*>sensor\.grid_import<\/button><\/th><td>Unavailable<\/td><td>—<\/td>/,
  );
  assert.match(
    html,
    /Grid export<br>[^<]*<button[^>]*>sensor\.grid_export<\/button><\/th><td>Stale publication<\/td><td>—<\/td>/,
  );
  assert.match(html, /Entity not found/);
  assert.match(html, /Power reported while the supply is off/);
  assert.match(html, /30 W/);
  assert.match(html, /Offline while supply is off/);
  assert.match(html, /&lt;img&gt;/);
  assert.doesNotMatch(html, /<img>|<script>|>null</);
});

test("market fallback includes source and coverage while unavailable forecasts are marked stale", () => {
  const fallback = {
    mode: "active",
    market: {
      enabled: true,
      status: "expired",
      entity_id: "sensor.prices",
      coverage_start: "2026-10-02T05:30:00Z",
      coverage_end: "2026-10-02T07:00:00Z",
    },
  };
  const html = reserveReport(hass, fallback);
  assert.match(html, /Market data source<\/dt><dd>sensor\.prices<\/dd>/);
  assert.match(html, /Coverage expired/);
  assert.match(
    html,
    /Coverage<\/dt><dd>10\/02\/2026, 07:30 GMT\+2 – 10\/02\/2026, 09:00 GMT\+2<\/dd>/,
  );
  const endOnly = reserveReport(hass, {
    ...fallback,
    market: { ...fallback.market, coverage_start: null },
  });
  assert.match(
    endOnly,
    /Coverage<\/dt><dd>— – 10\/02\/2026, 09:00 GMT\+2<\/dd>/,
  );
  assert.match(stateNotice(hass, { state: "unavailable" }), /role="status"/);
  assert.equal(stateNotice(hass, { state: "50" }), "");
  assert.match(
    stateNotice(hass, { state: "unknown", attributes: {} }),
    /No last known plan/,
  );
});

test("repeated DST readouts disclose distinct offsets while ordinary hours stay concise", () => {
  const times = [
    Date.parse("2026-10-25T02:00:00+02:00"),
    Date.parse("2026-10-25T02:00:00+01:00"),
  ];
  assert.match(selectionTime(hass, times[0]), /GMT\+2/);
  assert.match(selectionTime(hass, times[1]), /GMT\+1/);
  assert.match(selectionTime(hass, times[0] + 30 * 60000), /GMT\+2/);
  assert.match(selectionTime(hass, times[1] + 30 * 60000), /GMT\+1/);
  assert.doesNotMatch(selectionTime(hass, times[1] + 3600000), /GMT/);
});

test("DC reserve reports PV and peak decisions with finite discharge budgets", () => {
  for (const [reason, text] of [
    ["dc_pv_supply", /PV surplus supplies the DC consumers/],
    ["dc_market_supply", /Already permitted DC battery energy/],
    ["dc_reserve_holding", /no battery discharge budget/],
  ]) {
    const html = reserveReport(hass, {
      mode: "active",
      decision_reason: reason,
      dc_budget_wh: 120,
      dc_shifted_wh: 40,
    });
    assert.match(html, text);
    assert.match(html, /Available DC discharge budget/);
    assert.match(html, /120 Wh/);
    assert.match(html, /40 Wh/);
    const german = reserveReport(
      { ...hass, language: "de" },
      {
        mode: "active",
        decision_reason: reason,
        dc_budget_wh: 120,
        dc_shifted_wh: 40,
      },
    );
    assert.match(german, /DC-Entnahmebudget/);
    assert.doesNotMatch(german, /Kein Entscheidungsgrund verfügbar/);
  }
});

test("measured PV source requests distinguish confirmed and pending transitions", () => {
  for (const [reason, text] of [
    ["settled", /PV supply confirmed/],
    ["pv_permission_expired", /PV source transition pending/],
  ]) {
    const html = reserveReport(
      hass,
      { mode: "active", decision_reason: "dc_reserve_holding" },
      { pv_priority: true, reason },
    );
    assert.match(html, text);
    assert.match(html, /no battery discharge budget/);
  }
});

test("48 V report distinguishes gated OFF, protective readiness and learned SOC", () => {
  const reserve = { mode: "active" };
  const html = reserveReport(
    { ...hass, language: "de" },
    reserve,
    { voltage_gate: { reason: "above_off_voltage", voltage_v: 49.89 } },
    {
      adaptive: {
        source: "learned",
        sample_count: 7,
        bands: [
          {
            current_min_a: 0.25,
            current_max_a: 1,
            on_soc: 71,
            spread_percent: 2,
          },
        ],
      },
    },
  );
  assert.match(html, /Aus: Spannung oberhalb der Ausschaltgrenze/);
  assert.match(html, /71 %/);
  assert.match(html, /Streuung: 2 %/);
  const fallback = reserveReport(
    hass,
    reserve,
    { voltage_gate: { reason: "voltage_unavailable", voltage_v: null } },
    { adaptive: { source: "configured_fallback", sample_count: 0, bands: [] } },
  );
  assert.match(fallback, /Protective readiness/);
  assert.match(fallback, /no assured power/);
  assert.doesNotMatch(fallback, /NaN|undefined/);
});

test("joint market diagnostics show all economic hours in descending actual-price order", () => {
  const intervals = Array.from({ length: 7 }, (_, index) => ({
    start: `2026-10-02T${String(index + 8).padStart(2, "0")}:00:00Z`,
    end: `2026-10-02T${String(index + 9).padStart(2, "0")}:00:00Z`,
    eur_per_mwh: index * 10 - 20,
    avoided_import_wh: 25,
    allocated_battery_wh: 35,
    avoided_total_grid_import_wh: 30,
  }));
  const reserve = {
    mode: "active",
    market: {
      enabled: true,
      status: "available",
      joint: {
        joint_status: "accepted",
        joint_budget_wh: 410,
        unavoidable_dc_draw_wh: 125,
        joint_shifted_wh: 175,
        economic_intervals: intervals,
        economic_daily_hours: { "2026-10-02": 7 },
        reference_grid_import_wh: 800,
        actual_grid_import_wh: 800,
        reference_grid_export_wh: 0,
        actual_grid_export_wh: 0,
        reference_battery_draw_wh: 535,
        actual_battery_draw_wh: 535,
        reference_end_soc_percent: 48,
        actual_end_soc_percent: 48,
      },
    },
  };
  const html = reserveReport(hass, reserve);
  assert.match(html, /Shared AC\/DC discharge budget/);
  assert.match(html, /Selected hours · 2026-10-02<\/dt><dd>7 h/);
  assert.match(html, /Total battery discharge budget<\/dt><dd>410 Wh/);
  assert.match(html, /Unavoidable DC battery draw<\/dt><dd>125 Wh/);
  assert.match(html, /Allocated battery energy/);
  assert.match(html, /Battery draw<\/th><td>535 Wh<\/td><td>535 Wh/);
  assert.match(html, /Grid export<\/th><td>0 Wh<\/td><td>0 Wh/);
  const table = html.split('data-scroll-key="joint-intervals"')[1];
  assert.equal((table.match(/25 Wh/g) || []).length, 7);
  assert.ok(table.indexOf("<td>40</td>") < table.indexOf("<td>-20</td>"));
  assert.match(table, /EUR\/MWh/);
  const german = reserveReport({ ...hass, language: "de" }, reserve);
  assert.match(german, /Gemeinsames AC\/DC-Entnahmebudget/);
  assert.match(german, /Ausgewählte Stunden · 2026-10-02<\/dt><dd>7 h/);
});

test("joint diagnostics preserve unknown values and distinguish bounded comparisons from impossibility", () => {
  const html = reserveReport(hass, {
    mode: "active",
    market: {
      joint: {
        joint_status: "search_limit",
        joint_rejection_reasons: [
          "extra_import",
          "source_unavailable",
          "phase",
          "construction_limit",
          "unsearched_alternatives",
          "<img>",
        ],
        economic_intervals: [
          null,
          { start: "invalid", end: "invalid", eur_per_mwh: 999 },
          { start: "2026-10-02T08:00:00Z", end: "2026-10-02T07:00:00Z" },
          {
            start: "2026-10-02T08:00:00Z",
            end: "2026-10-02T09:00:00Z",
            eur_per_mwh: null,
          },
        ],
        economic_daily_hours: { "<script>": 7, "2026-10-02": null },
      },
    },
  });
  assert.match(html, /better allocation may still exist/);
  assert.match(html, /proposal construction limit/);
  assert.match(html, /Other combinations remain unsearched/);
  assert.match(html, /rejection reasons describe individual proposals/);
  assert.match(html, /Would increase total grid import/);
  assert.match(html, /Required supply source is unavailable/);
  assert.match(html, /fixed supply phase prevents/);
  assert.match(html, /Total battery discharge budget<\/dt><dd>— Wh/);
  assert.match(html, /Grid import<\/th><td>— Wh<\/td><td>— Wh/);
  assert.match(html, /Selected hours · 2026-10-02<\/dt><dd>— h/);
  assert.match(html, /<td>—<\/td><td>— Wh/);
  assert.doesNotMatch(html, /<img>|<script>|NaN|undefined/);
  for (const joint of [undefined, null]) {
    const legacy = reserveReport(hass, {
      mode: "active",
      market: { enabled: true, status: "available", joint },
    });
    assert.doesNotMatch(legacy, /data-joint-market|Reference plan/);
    assert.match(legacy, /Preferred market windows/);
  }
});

test("physical rejection reasons explain the protected energy and supply boundaries in both languages", () => {
  const reasons = [
    "dc_service",
    "extra_psu_charge",
    "source_inverter_loop",
    "reserve_floor",
    "energy_budget",
    "window_end_energy",
    "extra_export",
    "unknown_price",
    "uncertainty_dc_service",
    "uncertainty_import",
    "uncertainty_reserve",
  ];
  for (const language of ["en", "de"]) {
    const html = reserveReport(
      { ...hass, language },
      {
        mode: "active",
        market: {
          joint: {
            joint_status: "no_improvement",
            joint_rejection_reasons: reasons,
          },
        },
      },
    );
    const explanations = html
      .split(
        language === "en"
          ? "Reasons alternatives were rejected"
          : "Gründe für verworfene Alternativen",
      )[1]
      .split("</dd>")[0];
    assert.doesNotMatch(
      explanations,
      /No decision reason available|Kein Entscheidungsgrund verfügbar|report_joint_reason_/,
    );
  }
});

test("already allocated economic energy remains visible with zero reference change", () => {
  const html = reserveReport(hass, {
    mode: "active",
    market: {
      joint: {
        joint_status: "no_improvement",
        unavoidable_dc_draw_wh: null,
        economic_daily_hours: { "2026-10-02": 6 },
        economic_intervals: [
          {
            start: "2026-10-02T08:00:00Z",
            end: "2026-10-02T14:00:00Z",
            eur_per_mwh: 90,
            allocated_battery_wh: 80,
            avoided_total_grid_import_wh: 70,
            avoided_import_wh: 0,
          },
        ],
      },
    },
  });
  assert.match(html, /Unavoidable DC battery draw<\/dt><dd>— Wh/);
  assert.match(html, /Selected hours · 2026-10-02<\/dt><dd>6 h/);
  assert.match(html, /<td>90<\/td><td>80 Wh<\/td><td>70 Wh<\/td><td>0 Wh/);
});

test("joint target observations separate screening, proof and unsearched exact spans", () => {
  const joint = {
    joint_status: "accepted",
    target_diagnostics_truncated: true,
    target_diagnostics: [
      {
        start: "2026-10-19T07:20:00Z",
        end: "2026-10-19T08:00:00Z",
        eur_per_mwh: 300,
        variant: "paired_dc",
        attempted: 2,
        local_rejections: {},
        proof_rejections: { extra_import: 1 },
        proved_improvements: 1,
        not_searched: false,
      },
      {
        start: "2026-10-19T07:00:00Z",
        end: "2026-10-19T08:00:00Z",
        variant: "ac_dc",
        attempted: 0,
        not_searched: true,
      },
      { start: "bad", end: "bad" },
    ],
  };
  const reserve = {
    mode: "active",
    market: { enabled: true, status: "available", joint },
  };
  const html = reserveReport(hass, reserve);
  assert.match(html, /DC in a paired exchange/);
  assert.match(html, /09:20/);
  assert.match(html, /Rejected in local screening/);
  assert.match(html, /Rejected after complete check/);
  assert.match(html, /Validated improvements/);
  assert.match(html, /No recorded candidate/);
  assert.match(html, /does not establish global optimality/);
  assert.match(html, /further intervals or outcomes are omitted/);
  const german = reserveReport({ ...hass, language: "de" }, reserve);
  assert.match(german, /DC im gekoppelten Tausch/);
  assert.match(german, /Nach vollständiger Prüfung abgelehnt/);
  assert.doesNotMatch(
    reserveReport(hass, {
      ...reserve,
      market: { ...reserve.market, joint: { joint_status: "accepted" } },
    }),
    /data-joint-targets/,
  );
});

test("input report separates energized input, denied permission and stopped charging", () => {
  const html = inputControlReport(hass, {
    input_on: true,
    charge_enable: false,
    charging: false,
    output_on: true,
    output_power_w: 0,
    owned: true,
    reason: "held_passthrough",
    paused_input_power_w: 6,
  });
  assert.match(html, /Input switch<\/dt><dd>On/);
  assert.match(html, /Charging permission<\/dt><dd>Off/);
  assert.match(html, /Reported battery charging<\/dt><dd>Off/);
  assert.match(html, /AC output is on/);
  assert.match(html, /6 W/);
  assert.match(html, /24-hour estimate/);
  const unknown = inputControlReport(hass, {
    input_on: null,
    reason: "unrecognized",
  });
  assert.match(unknown, /Input switch<\/dt><dd>—/);
  assert.match(unknown, /Reported battery charging<\/dt><dd>—/);
  const kept = inputControlReport(hass, {
    input_on: true,
    charge_enable: false,
    output_on: false,
    reason: "held_policy",
  });
  assert.match(kept, /Input retained by keep_on policy/);
  assert.doesNotMatch(kept, /AC output is on/);
  assert.equal(inputControlReport(hass, null), "");
});

test("storage report uses AC bookings and carries stored energy to a local day SOC", () => {
  const html = storageReport(hass, {
    target_soc_percent: 50,
    initial_deficit_wh: 600,
    recovery_planned_wh: 500,
    topup_planned_wh: 100,
    capacity_wh: 2000,
    reasons: ["recovery_target_unmet", "house_supply_priority"],
    day_end_energy_wh: [
      ["2026-10-27", 800],
      ["2026-10-28", 1200],
    ],
  });
  assert.match(html, /Recovery AC energy<\/dt><dd>500 Wh/);
  assert.match(html, /Recovery target remains unmet/);
  assert.match(
    html,
    /House supply and its repayment commitments take priority/,
  );
  assert.doesNotMatch(html, /unreachable|impossible/);
  assert.match(html, /2026-10-27/);
  assert.match(html, /40 %/);
  assert.match(html, /200 Wh/);
  assert.match(html, /60 %/);
  assert.equal(storageReport(hass, null), "");
});

test("recharge report shows fixed anchors and cannot turn missing evidence into zero credit", () => {
  const html = rechargeReport(hass, {
    status: "search_limit",
    validations: 32,
    rejection_reasons: ["anchor_energy", "uncertainty_import", "unrecognized"],
    certificates: [
      { anchor: "2026-10-27T12:00:00Z", kind: "dc24", battery_draw_wh: 137 },
    ],
  });
  assert.match(html, /Search limit reached/);
  assert.match(html, /137 Wh/);
  assert.match(html, /01:00:00 PM/);
  assert.match(html, /does not prove/);
  assert.match(html, /fixed solar deadline/);
  assert.match(html, /increase grid import under the lower PV forecast/);
  assert.match(html, /No complete proof/);
  assert.doesNotMatch(html, /unrecognized/);
  assert.match(
    rechargeReport(hass, {
      status: "manual_feed_in",
      rejection_reasons: ["manual_feed_in"],
    }),
    /Additional battery draw is paused while positive manual feed-in is active/,
  );
  assert.match(
    rechargeReport(hass, { status: "accepted" }),
    /Certified extra DCDC battery draw<\/dt><dd>— Wh/,
  );
  assert.match(
    rechargeReport(hass, {
      certificates: [{ kind: "dc24", battery_draw_wh: null }],
    }),
    /Certified extra DCDC battery draw<\/dt><dd>— Wh/,
  );
  assert.equal(rechargeReport(hass, null), "");
});

test("the SOC note identifies the evidence and the interrupted sensor", () => {
  const de = { ...hass, language: "de" };
  for (const [basis, label] of Object.entries({
    grid_import: "Batteriemessung bei Netzbezug",
    darkness: "bei Dunkelheit",
    measured_zero_pv: "ohne PV-Erzeugung",
    reference: "Vergleichsmessungen",
  })) {
    const text = outlookExplanation(de, {
      status: "estimated",
      basis,
      residual_w: 0,
    });
    assert.ok(text.includes(label));
    assert.match(text, /Restlast am Akku 0 W/);
  }
  const note = outlookExplanation(de, {
    status: "unavailable",
    reason: "warming",
    remaining_seconds: 61,
    last_stop: "telemetry",
    last_channel: "sensor.ac_48",
    last_issue: "timeout",
  });
  assert.match(note, /Noch erforderliche Messzeit 2 min/);
  assert.match(note, /sensor\.ac_48 · Messwert überfällig/);
});

test("only an active preliminary SOC estimate carries the warm-up label", () => {
  const de = { ...hass, language: "de" };
  const estimate = {
    status: "estimated",
    provisional: true,
    basis: "reference",
  };
  assert.match(
    outlookExplanation(de, estimate),
    /^Vorläufige Prognose.*Vergleichsmessungen/,
  );
  assert.match(outlookExplanation(hass, estimate), /^Preliminary forecast/);
  assert.doesNotMatch(
    outlookExplanation(de, { ...estimate, provisional: false }),
    /Vorläufige/,
  );
  assert.doesNotMatch(
    outlookExplanation(de, { ...estimate, status: "unavailable" }),
    /Vorläufige/,
  );
});

test("the SOC note distinguishes carried support from fresh grid evidence", () => {
  const de = { ...hass, language: "de" };
  for (const [uncertainty_reason, expected] of Object.entries({
    grid_dip: /niedrigen Netzbezug/,
    ac_gap: /verspäteten 48-V-Leistungswert/,
    charge_pulse: /kurzer Batterieladung/,
    unknown: /unterbrochene Messungen/,
  })) {
    const estimate = {
      status: "estimated",
      basis: "grid_import",
      uncertain: true,
      uncertainty_reason,
      residual_w: 0,
    };
    const note = outlookExplanation(de, estimate);
    assert.match(note, expected);
    assert.match(note, /Restlast am Akku 0 W/);
    assert.doesNotMatch(note, /Batteriemessung bei Netzbezug/);
    assert.match(outlookExplanation(hass, estimate), /^Less certain forecast/);
    assert.doesNotMatch(
      outlookExplanation(de, { ...estimate, status: "unavailable" }),
      /Prognose unsicherer/,
    );
  }
});

const marketCoverage = JSON.parse(
  readFileSync(
    new URL("../fixtures/market-coverage.json", import.meta.url),
    "utf8",
  ),
);

function marketReports(row, language = "en") {
  const ha = { ...hass, language };
  return [
    reserveReport(ha, { mode: "active", market: { enabled: true, ...row } }),
    sourceHealthReport(ha, [{ role: "market", ...row }]),
  ].map((html) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " "));
}

test("both market reports order price coverage and gaps in HA time and retain expired periods", () => {
  for (const [status, periods, day] of [
    ["available", marketCoverage.gap, "02"],
    ["expired", marketCoverage.expired, "01"],
  ]) {
    const reports = marketReports({
      status,
      entity_id: "sensor.prices",
      coverage_intervals: [...periods].reverse(),
    });
    for (const text of reports) {
      const at = (hour) => `10/${day}/2026, ${hour}:00 GMT+2`;
      assert.ok(text.includes(`${at("09")} – ${at("10")}`));
      assert.ok(text.includes(`${at("10")} – ${at("11")}`));
      assert.ok(text.includes(`${at("11")} – ${at("12")}`));
      assert.match(text, /Coverage.*09:00.*Price gap.*10:00.*Coverage.*11:00/);
      assert.ok(!text.includes(`${at("09")} – ${at("12")}`));
      assert.match(text, /sensor\.prices/);
      if (status === "expired") assert.match(text, /Coverage expired/);
    }
    if (status === "expired") assert.match(reports[0], /No usable EPEX series/);
  }
});

test("market reports distinguish the repeated hour by offset and absolute order", () => {
  for (const text of marketReports(
    {
      status: "available",
      coverage_intervals: [
        {
          start: "2026-10-25T02:00:00+01:00",
          end: "2026-10-25T03:00:00+01:00",
        },
        {
          start: "2026-10-25T02:15:00+02:00",
          end: "2026-10-25T02:45:00+02:00",
        },
      ],
    },
    "de",
  )) {
    assert.match(
      text,
      /Abdeckung.*02:15 GMT\+2.*Preislücke.*02:45 GMT\+2.*02:00 GMT\+1.*Abdeckung.*03:00 GMT\+1/,
    );
  }
});

test("invalid market coverage never falls back to legacy outer bounds", () => {
  const [first, last] = marketCoverage.gap;
  const legacy = { coverage_start: first.start, coverage_end: last.end };
  for (const text of marketReports(legacy))
    assert.match(text, /Coverage.*09:00.*12:00/);
  for (const coverage_intervals of [
    null,
    {},
    [],
    [null],
    [first, first],
    [first, { ...last, end: "<script>" }],
    [{ ...first, start: "2026-10-02T07:00:00" }],
    [{ ...first, start: "2026-02-30T07:00:00Z" }],
    [{ ...first, end: first.start }],
  ]) {
    for (const text of marketReports({ ...legacy, coverage_intervals }))
      assert.doesNotMatch(text, /Coverage|Price gap|09:00|12:00/);
  }
});

test("market reports preserve subsecond gaps down to a microsecond in HA time", () => {
  for (const [language, fraction, expected] of [
    ["de", "000500", "10:00:00,0005"],
    ["en", "500000", "10:00:00.5"],
    ["en", "000001", "10:00:00.000001"],
  ]) {
    const [first, last] = marketCoverage.gap;
    for (const text of marketReports(
      {
        status: "available",
        coverage_intervals: [
          { ...last, start: `2026-10-02T08:00:00.${fraction}Z` },
          first,
        ],
      },
      language,
    )) {
      const gap = text.split(language === "de" ? "Preislücke" : "Price gap")[1];
      assert.ok(gap);
      const range = gap.split(language === "de" ? "Abdeckung" : "Coverage")[0];
      assert.ok(range.includes("10:00:00 GMT+2 – "));
      assert.ok(range.endsWith(`${expected} GMT+2 `));
    }
  }
});

test("source report retains a late market diagnosis within the 100 row limit", () => {
  const sources = Array.from({ length: 100 }, (_, i) => ({
    role: "ac",
    entity_id: `sensor.ac_${i}`,
  }));
  const market = {
    role: "market",
    entity_id: "sensor.prices",
    status: "expired",
    coverage_intervals: marketCoverage.expired,
  };
  for (const health of [
    Object.freeze([...sources, market]),
    Object.freeze([market, ...sources]),
  ]) {
    const html = sourceHealthReport(hass, health);
    assert.equal(html.match(/<tr><th scope="row">/g).length, 100);
    assert.equal(html.match(/data-entity-id="sensor.prices"/g).length, 1);
    assert.match(html, /Coverage expired.*Price gap.*10:00.*11:00/);
    assert.match(html, /sensor\.ac_98/);
    assert.doesNotMatch(html, /sensor\.ac_99/);
  }
});
