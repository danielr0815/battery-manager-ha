import { readFileSync } from "node:fs";
import { test, expect } from "@playwright/test";
const attributes = {
  soc_threshold_percent: 20,
  plan_metadata: { captured_at: "2026-09-26T08:00:00Z" },
  forecast: [
    { t: "2026-09-26T10:00:00+02:00", soc: 40 },
    { t: "2026-09-26T11:00:00+02:00", soc: 60 },
    { t: "2026-09-26T12:00:00+02:00", soc: 50 },
  ],
  consumption_forecast: [
    { t: "2026-09-26T10:00:00+02:00", ac_w: 100, duration_h: 1 },
    { t: "2026-09-26T11:00:00+02:00", ac_w: 200, duration_h: 1 },
  ],
  loads: [],
  cascades: [],
};
test.beforeEach(async ({ page }) => {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
});
async function mount(page, kind, attrs = attributes) {
  await page.evaluate(
    ([kind, attrs]) => window.mount(kind, attrs),
    [kind, attrs],
  );
}
async function refresh(page, attrs) {
  await page.evaluate((attrs) => {
    const previous = window.card._hass;
    window.card.hass = {
      ...previous,
      states: {
        "sensor.plan": {
          ...previous.states["sensor.plan"],
          attributes: attrs || { ...previous.states["sensor.plan"].attributes },
        },
      },
    };
  }, attrs);
}

async function singleSocCurve(page) {
  const curve = page.locator("[data-soc-curve]");
  await expect(curve).toHaveCount(1);
  await expect(curve).toHaveAttribute("data-soc-curve", "expected");
  expect(await curve.getAttribute("stroke-dasharray")).toBeNull();
  await expect(page.locator("[data-soc-curve-legend]")).toHaveCount(0);
  return curve;
}

test("the published operating forecast stays flat to the measured endpoint", async ({
  page,
}) => {
  const at = "2026-09-26T10:30:00+02:00";
  const expectation = {
    operating_forecast: true,
    status: "available",
    observed_seconds: 1837,
    end_at: at,
    end_soc: 68,
    stop_reason: "supply_evidence_ends",
  };
  const plan = {
    ...attributes,
    forecast: attributes.forecast.map((point, i) => ({
      ...point,
      soc: [68, 67.65, 66.95][i],
      safety_soc: [68, 67.3, 66.6][i],
    })),
    soc_expectation: {
      ...expectation,
      basis: "battery_net",
      net_discharge_w: 0,
    },
  };
  await mount(page, "forecast", plan);
  const operating = await singleSocCurve(page);
  const op = (await operating.getAttribute("points"))
    .split(" ")
    .map((p) => p.split(",").map(Number));
  expect(op).toHaveLength(4);
  expect(op[1][0]).toBeCloseTo((op[0][0] + op[2][0]) / 2, 0);
  expect(op[0][1]).toBe(op[1][1]);
  expect(op[2][1]).toBeGreaterThan(op[1][1]);
  const note = page.locator("[data-soc-curve-explanation]");
  await expect(note).toContainText("10:30:00");
  await expect(note).toContainText(
    "Net battery discharge from terminal readings 0 W",
  );
  await expect(note).toContainText("Measurement span 30 min 37 s");
  const chart = page.locator("#chart");
  await chart.focus();
  await chart.press("Home");
  await chart.press("ArrowRight");
  await expect(page.locator("#readout")).toContainText("10:30");
  await expect(page.locator("#readout")).toContainText("Expected SOC 68 %");
  await chart.press("ArrowRight");
  await expect(page.locator("#readout")).toContainText("Expected SOC 67.65 %");
  await expect(page.locator("#readout")).not.toContainText("67.3 %");
  await chart.press("End");
  await expect(page.locator("#readout")).toContainText("Expected SOC 66.95 %");
  await refresh(page, {
    ...plan,
    soc_expectation: {
      ...expectation,
      delivery_w: 35.5,
    },
  });
  await expect(note).toContainText("Minimum measured 48 V DC output 35.5 W");
  await expect(note).toContainText("Measurement span 30 min 37 s");
  await expect(note).not.toContainText("Net battery discharge");
});

test("the published partial-hour SOC stays consistent across inputs until supply is revoked", async ({
  page,
}) => {
  const { entity_id, before, after } = JSON.parse(
    readFileSync(
      new URL("../fixtures/soc-partial-snapshot.json", import.meta.url),
      "utf8",
    ),
  );
  const primary = before[entity_id];
  const safety = after[entity_id];
  const estimated = primary.attributes.soc_outlook;
  const cutoff = estimated.end_at * 1000;
  const cutoffHover = new Date(cutoff + 5 * 60_000).toISOString();
  const eligible =
    /Supply estimate valid until.*09:15:00 PM.*The qualified observation ends here/;
  const expectedSoc = (value) => `Expected SOC ${Number(value)} %`;

  await mount(page, "forecast", {});
  await page.evaluate(
    (entity) => window.card.setConfig({ view: "full", entity, hours: 96 }),
    entity_id,
  );
  const publish = (states) =>
    page.evaluate((states) => {
      const card = window.card;
      card.hass = {
        ...card._hass,
        config: { time_zone: "UTC" },
        states,
      };
    }, states);

  await publish(before);
  const chart = page.locator("#chart");
  const readout = page.locator("#readout");
  const explanation = page.locator("[data-soc-curve-explanation]");
  const curve = await singleSocCurve(page);
  await expect(explanation).toBeVisible();
  await expect(explanation).toContainText(eligible);
  await expect(chart).toHaveAccessibleDescription(eligible);
  await expect(curve).toHaveAttribute("stroke", "url(#soc-outlook-fade)");
  expect((await curve.getAttribute("points")).split(" ")).toHaveLength(
    primary.attributes.forecast.length + 1,
  );
  // The validity boundary falls inside the second slot, between samples.
  const endPoint = await curve.evaluate((line, at) => {
    const meta = window.card._chartMeta;
    const point = line.points.getItem(2);
    return {
      x: point.x,
      expectedX: meta.x(at),
      soc: 100 * (1 - (point.y - meta.margin.top) / meta.plotH),
    };
  }, cutoff);
  expect(endPoint.x).toBeCloseTo(endPoint.expectedX, 1);
  expect(endPoint.soc).toBeCloseTo(Number(primary.state), 1);

  const pointer = await pointAt(page, cutoffHover);
  await page.mouse.move(pointer.x, pointer.y);
  await expect(readout).toContainText("09:15 PM");
  await expect(readout).toContainText(expectedSoc(primary.state));
  await expect(readout).toContainText("Forecast lead time 1 h");
  await chart.focus();
  await chart.press("Home");
  await chart.press("ArrowRight");
  await expect(readout).toContainText("Forecast lead time 0.75 h");
  await expect(readout).toContainText(
    expectedSoc(primary.attributes.forecast[1].soc),
  );
  await chart.press("ArrowRight");
  await expect(readout).toContainText("09:15 PM");
  await expect(readout).toContainText(expectedSoc(estimated.end_soc));
  await chart.press("End");
  await expect(readout).toContainText("Forecast lead time 51.75 h");
  await expect(readout).toContainText(
    expectedSoc(primary.attributes.forecast.at(-1).soc),
  );
  await chart.press("Home");
  await chart.press("ArrowRight");
  await chart.press("ArrowRight");

  await publish(after);
  await expect(chart).toBeFocused();
  await expect(explanation).toContainText("Conservative forecast.");
  await expect(chart).toHaveAccessibleDescription(
    /Conservative forecast.*Sensor unavailable/,
  );
  await expect(explanation).not.toContainText(
    /Supply estimate valid until|Residual battery demand|09:15:00 PM/,
  );
  await expect(chart).not.toHaveAccessibleDescription(eligible);
  await expect(readout).not.toContainText("09:15 PM");
  await singleSocCurve(page);
  await expect(curve).not.toHaveAttribute("stroke", "url(#soc-outlook-fade)");
  expect((await curve.getAttribute("points")).split(" ")).toHaveLength(
    safety.attributes.forecast.length,
  );
  // The safety line crosses the one-hour instant between two cursor slots.
  const plottedOneHourSoc = await curve.evaluate((line, at) => {
    const meta = window.card._chartMeta;
    const left = line.points.getItem(1);
    const right = line.points.getItem(2);
    const fraction = (meta.x(at) - left.x) / (right.x - left.x);
    const height = left.y + (right.y - left.y) * fraction;
    return 100 * (1 - (height - meta.margin.top) / meta.plotH);
  }, cutoff);
  // SVG coordinates are rounded to tenths of a pixel.
  expect(plottedOneHourSoc).toBeCloseTo(Number(safety.state), 1);

  const sameTime = await pointAt(page, cutoffHover);
  await page.mouse.move(sameTime.x, sameTime.y);
  await expect(readout).toContainText("09:00 PM");
  await expect(readout).toContainText(
    expectedSoc(safety.attributes.forecast[1].soc),
  );
  await expect(readout).not.toContainText(expectedSoc(primary.state));
  await chart.press("Home");
  await chart.press("ArrowRight");
  await expect(readout).toContainText(
    expectedSoc(safety.attributes.forecast[1].soc),
  );
  await chart.press("ArrowRight");
  await expect(readout).toContainText("10:00 PM");
  await expect(readout).toContainText(
    expectedSoc(safety.attributes.forecast[2].soc),
  );
});

test("legacy grid-import overlays keep the complete published forecast", async ({
  page,
}) => {
  const at = "2026-09-26T10:30:00+02:00";
  const attrs = {
    ...attributes,
    soc_expectation: {
      basis: "battery_net",
      evidence_mode: "grid_import",
      status: "available",
      observed_seconds: 1800,
      net_discharge_w: 0,
      grid_import_w: 288,
      grid_setpoint_w: 0,
      grid_margin_w: 50,
      points: [
        { t: attributes.forecast[0].t, expected_soc: 40 },
        { t: at, expected_soc: 40 },
      ],
    },
  };
  await mount(page, "forecast", attrs);
  const curve = await singleSocCurve(page);
  const points = await curve.getAttribute("points");
  expect(points.split(" ")).toHaveLength(3);
  const explanation = page.locator("[data-soc-curve-explanation]");
  await expect(explanation).toHaveCount(0);
  const chart = page.locator("#chart");
  await chart.focus();
  await chart.press("Home");
  await chart.press("ArrowRight");
  await expect(page.locator("#readout")).toContainText("Expected SOC 60 %");
  await chart.press("End");
  await expect(page.locator("#readout")).toContainText("Expected SOC 50 %");
  await refresh(page, {
    ...attrs,
    soc_expectation: {
      ...attrs.soc_expectation,
      status: "unqualified",
      reason: "net_grid_margin_not_met",
    },
  });
  await expect(curve).toHaveAttribute("points", points);
  await expect(explanation).toContainText("too close");
});

test("normal SOC adjustment stays informative and preserves its open diagnostic on refresh", async ({
  page,
}) => {
  const attrs = {
    ...attributes,
    reserve: { mode: "active", upper_pv_factor: 1.2 },
    gate_calibration: {
      adaptive: {
        source: "configured_fallback",
        sample_count: 1518,
        bands: [],
        coordinate: { phase: "reconciling", level: "info" },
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
          ],
        },
      },
    },
  };
  await mount(page, "forecast", attrs);
  const reserve = page.locator('details[data-view-key="reserve-policy"]');
  await reserve.locator(":scope > summary").click();
  const diagnostic = page.locator('details[data-view-key="soc-coordinate"]');
  await diagnostic.locator(":scope > summary").click();
  await expect(diagnostic).toContainText("SOC coordinate is being adjusted");
  await expect(diagnostic).toContainText(
    "Older and newer SOC observations disagree",
  );
  await expect(diagnostic).toContainText("Conservative SOC forecast");
  await expect(diagnostic.locator('[role="alert"]')).toHaveCount(0);
  const updated = structuredClone(attrs);
  updated.gate_calibration.adaptive.coordinate.phase = "settling";
  await refresh(page, updated);
  await expect(diagnostic).toHaveAttribute("open", "");
  await expect(diagnostic).toContainText(
    "Collecting stable observations after adjustment",
  );
});
async function pointAt(page, time) {
  // ResizeObserver can replace the chart before HA publishes its shadow slot.
  // Wait for the current measured width and visible target before using raw
  // coordinates; an old element handle can detach during a resize.
  await page.waitForFunction(() => {
    const card = window.card;
    const target = card.shadowRoot.getElementById("hover-target");
    const rect = target?.getBoundingClientRect();
    return (
      card._width > 0 &&
      Math.abs(card._width - card.getBoundingClientRect().width) <= 4 &&
      rect?.width > 0 &&
      rect?.height > 0
    );
  });
  const point = await page.evaluate((time) => {
    const card = window.card,
      meta = card._chartMeta;
    const svg = card.shadowRoot.getElementById("chart");
    const rect = svg.getBoundingClientRect();
    return {
      x:
        rect.left +
        (meta.x(Date.parse(time)) / svg.viewBox.baseVal.width) * rect.width,
      y:
        rect.top +
        ((meta.margin.top + 20) / svg.viewBox.baseVal.height) * rect.height,
    };
  }, time);
  return point;
}

for (const kind of ["forecast", "consumption"]) {
  test(`${kind}: chart focus and selected time survive a new HA publication`, async ({
    page,
  }) => {
    await mount(page, kind);
    const chart = page.locator("#chart");
    await chart.focus();
    await chart.press("Home");
    await chart.press("ArrowRight");
    await expect(page.locator("#readout")).toContainText("11:00");
    await refresh(page);
    await expect(chart).toBeFocused();
    await expect(page.locator("#readout")).toContainText("11:00");
    await chart.press("ArrowLeft");
    await expect(page.locator("#readout")).toContainText("10:00");
  });
  test(`${kind}: unavailable entities retain old charts with an explicit warning`, async ({
    page,
  }) => {
    await mount(page, kind);
    await page.evaluate(() => {
      const old = window.card._hass;
      window.card.hass = {
        ...old,
        states: {
          "sensor.plan": {
            ...old.states["sensor.plan"],
            state: "unavailable",
            // HA's unavailable publication drops custom attributes entirely.
            attributes: { friendly_name: "Plan", unit_of_measurement: "%" },
          },
        },
      };
    });
    await expect(page.locator("#chart")).toBeVisible();
    await expect(page.getByRole("status")).toContainText("last known plan");
    await expect(page.getByRole("status")).toContainText("Last plan captured");
    await page.evaluate(
      (attrs) => {
        const old = window.card._hass;
        window.card.hass = {
          ...old,
          states: { "sensor.plan": { state: "50", attributes: attrs } },
        };
      },
      {
        ...attributes,
        forecast: attributes.forecast.map((p) => ({ ...p, soc: 80 })),
        consumption_forecast: attributes.consumption_forecast.map((p) => ({
          ...p,
          ac_w: 800,
        })),
      },
    );
    await expect(page.locator("[data-state-warning]")).toHaveCount(0);
    await page.locator("#chart").focus();
    await page.locator("#chart").press("Home");
    await expect(page.locator("#readout")).toContainText(
      kind === "forecast" ? "80 %" : "800 W",
    );
  });
  test(`${kind}: no cached plan is fabricated on startup or an entity change`, async ({
    page,
  }) => {
    await mount(page, kind);
    await page.evaluate(() => {
      const old = window.card._hass;
      window.card.hass = {
        ...old,
        states: {
          ...old.states,
          "sensor.other": { state: "unavailable", attributes: {} },
        },
      };
      window.card.setConfig({ view: "full", entity: "sensor.other" });
    });
    await expect(page.locator("#chart")).toHaveCount(0);
    await expect(page.getByRole("status")).toContainText("No last known plan");
    await page.reload();
    await page.waitForFunction(() => window.ready);
    await mount(page, kind, {});
    await page.evaluate(() => {
      window.card.hass = {
        ...window.card._hass,
        states: {
          "sensor.plan": { state: "unavailable", attributes: {} },
        },
      };
    });
    await expect(page.locator("#chart")).toHaveCount(0);
    await expect(page.getByRole("status")).toContainText("No last known plan");
  });
  test(`${kind}: HA timezone updates even if the sensor object is unchanged`, async ({
    page,
  }) => {
    await mount(page, kind);
    await expect(page.locator("#chart")).toHaveAttribute("aria-label", /11:00/);
    await page.evaluate(() => {
      window.card.hass = {
        ...window.card._hass,
        config: { time_zone: "America/New_York" },
      };
    });
    await expect(page.locator("#chart")).toHaveAttribute("aria-label", /05:00/);
    await expect(page.locator("#chart")).not.toHaveAttribute(
      "aria-label",
      /11:00/,
    );
  });
}

test("a removed selected slot has an explicit fallback instead of a fabricated cursor", async ({
  page,
}) => {
  await mount(page, "consumption");
  const chart = page.locator("#chart");
  await chart.focus();
  await chart.press("Home");
  await refresh(page, {
    ...attributes,
    consumption_forecast: [
      ...attributes.consumption_forecast.slice(1),
      { t: "2026-09-26T12:00:00+02:00", ac_w: 300, duration_h: 1 },
    ],
  });
  await expect(chart).toBeFocused();
  await expect(page.locator("#readout")).toContainText("no longer");
});

test("consumption hover selects the containing interval and exposes gaps", async ({
  page,
}) => {
  await mount(page, "consumption");
  let point = await pointAt(page, "2026-09-26T10:45:00+02:00");
  await page.mouse.move(point.x, point.y);
  await expect(page.locator("#readout")).toContainText("100 W");
  await expect(page.locator("#readout")).not.toContainText("200 W");
  await refresh(page, {
    ...attributes,
    consumption_forecast: [
      { t: "2026-09-26T10:00:00+02:00", ac_w: 100, duration_h: 0.5 },
      { t: "2026-09-26T11:00:00+02:00", ac_w: 200, duration_h: 1 },
    ],
  });
  point = await pointAt(page, "2026-09-26T10:45:00+02:00");
  await page.mouse.move(point.x, point.y);
  await expect(page.locator("#readout")).toContainText("No forecast value");
  await expect(page.locator("#readout")).not.toContainText(/100 W|200 W/);
});

test.describe("touch selection", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  for (const kind of ["forecast", "consumption"])
    test(`${kind}: a touch tap exposes details and they survive refresh`, async ({
      page,
    }) => {
      await mount(page, kind);
      await page
        .locator("#host")
        .evaluate((host) => (host.style.width = "340px"));
      const point = await pointAt(page, "2026-09-26T10:15:00+02:00");
      await page.touchscreen.tap(point.x, point.y);
      await expect(page.locator("#readout")).toContainText("10:00");
      await refresh(page);
      await expect(page.locator("#readout")).toContainText("10:00");
      await expect(page.locator("#chart")).toHaveCSS("touch-action", "pan-y");
    });
});

const load = (id) => ({
  load_id: id,
  name: id,
  target_soc_percent: 80,
  soc_percent: null,
  planned_energy_kwh: 0.2,
  schedule: [
    { start: "2026-09-26T08:00:00Z", end: "2026-09-26T10:00:00Z", wh: 200 },
  ],
});
test("loads: a focused period follows its load identity through refresh and reordering", async ({
  page,
}) => {
  await mount(page, "loads", {
    ...attributes,
    loads: [load("b1"), load("b2")],
  });
  await page.locator(".measurements > summary").first().click();
  const button = page
    .locator('button[data-action="period"][data-period="all"]')
    .first();
  await button.click();
  await expect(button).toBeFocused();
  await expect(page.locator("[data-tentative-plan]").first()).toContainText(
    "wake-up",
  );
  await refresh(page, { ...attributes, loads: [load("b2"), load("b1")] });
  await expect(
    page.locator('button[data-action="period"][data-period="all"]').nth(1),
  ).toBeFocused();
  await page.evaluate(
    () =>
      (window.card.hass = {
        ...window.card._hass,
        config: { time_zone: "America/New_York" },
      }),
  );
  await expect(page.locator(".agenda").last()).toContainText("04:00");
});

test("plan zero and confirmed live 2300 W display separately in the card", async ({
  page,
}) => {
  await mount(page, "forecast", {
    ...attributes,
    reserve: { mode: "active", inverter_limit_w: 0 },
    live_ac: { limit_w: 2300, confirmed: true, reason: "measured_ac_demand" },
    inverter_control: {
      requested_limit_w: 2300,
      observed_limit_w: 2300,
      confirmed: true,
      observed_at: "2026-09-26T08:01:00Z",
      requested_at: "2026-09-26T08:00:55Z",
    },
    plan_metadata: {
      captured_at: "2026-09-26T08:00:00Z",
      activated_at: "2026-09-26T08:00:10Z",
    },
  });
  const report = page.locator('[data-view-key="inverter-control"]');
  await report.locator("summary").click();
  await expect(report).toContainText("Inverter permission in the plan");
  await expect(report).toContainText("0 W");
  await expect(report).toContainText("2,300 W");
  await expect(report).toContainText("Confirmed");
  await expect(report).toContainText("Measured AC demand");
});

test("empty history errors and source quality remain accessible without chart data", async ({
  page,
}) => {
  await mount(page, "forecast", {
    ...attributes,
    operation_report: { days: [], last_error: "corrupt" },
    source_health: [
      {
        role: "ac",
        entity_id: "sensor.house",
        status: "stale",
        value: 0,
        unit: "W",
        reported_at: "2026-09-26T07:30:00Z",
      },
    ],
  });
  await page.locator('[data-view-key="operation-report"] summary').click();
  await expect(page.locator("[data-history-error]")).toBeVisible();
  await expect(
    page.locator('[data-view-key="operation-report"]'),
  ).toContainText("No recorded daily reports");
  await page.locator('[data-view-key="source-health"] summary').click();
  await expect(page.locator('[data-view-key="source-health"]')).toContainText(
    "Stale publication",
  );
  await expect(page.locator('[data-view-key="source-health"]')).toContainText(
    "0 W",
  );
});

for (const kind of ["cascade", "loads"]) {
  test(`${kind}: stripped HA publications preserve the received schedule`, async ({
    page,
  }) => {
    const attrs = {
      ...attributes,
      loads: [load("retained-load")],
      cascades: [
        {
          ...load("retained-cascade"),
          cascade_id: "retained-cascade",
          members: [],
        },
      ],
    };
    await mount(page, kind, attrs);
    await expect(page.locator(".cascade")).toBeVisible();
    await page.evaluate(() => {
      window.card.hass = {
        ...window.card._hass,
        states: {
          "sensor.plan": {
            state: "unavailable",
            attributes: { friendly_name: "Plan" },
          },
        },
      };
    });
    await expect(page.locator(".cascade")).toBeVisible();
    await expect(page.getByRole("status")).toContainText("last known plan");
    await expect(page.getByRole("status")).toContainText("Last plan captured");
  });
}

test("grid guard reports whether it has usable net connection measurements", async ({
  page,
}) => {
  await mount(page, "forecast");
  const guard = page.locator("[data-load-grid-guard]");
  const publish = (load_grid_guard) =>
    refresh(page, { ...attributes, load_grid_guard });
  const baseline = {
    active: false,
    status: "unconfigured",
    grid_import_w: null,
    measured_w: null,
    age_seconds: null,
    threshold_w: 50,
    entity_id: null,
  };
  await expect(guard).toHaveCount(0);
  await publish(baseline);
  await expect(guard).toContainText("Grid import guard inactive");
  await expect(guard).toContainText("No grid meter configured");
  await expect(guard).toContainText("Cutoff above 50 W");

  const configured = { ...baseline, entity_id: "sensor.net_grid_power" };
  await publish({ ...configured, status: "unavailable" });
  await expect(guard).toContainText("Grid reading unavailable");
  await expect(guard).toContainText("sensor.net_grid_power");
  await expect(guard).not.toContainText("0 W ·");
  await publish({ ...configured, status: "invalid", age_seconds: 2 });
  await expect(guard).toContainText("Invalid grid reading");
  await expect(guard).toContainText("Age at check 2 s");
  await publish({
    ...configured,
    status: "stale",
    measured_w: 2000,
    age_seconds: 301,
  });
  await expect(guard).toContainText("Grid import guard inactive");
  await expect(guard).toContainText("Stale grid reading 2,000 W");
  await expect(guard).toContainText("Age at check 301 s");

  for (const [watts, active] of [
    [25, false],
    [50, false],
    [50.01, true],
  ]) {
    await publish({
      ...configured,
      status: "fresh",
      active,
      grid_import_w: watts,
      measured_w: watts,
      age_seconds: 0,
    });
    await expect(guard).toContainText(
      `Grid import guard ${active ? "active" : "inactive"}`,
    );
    await expect(guard).toContainText(`Fresh grid reading ${watts} W`);
    await expect(guard).toContainText("Age at check 0 s");
  }

  await page.evaluate(() => {
    window.card.hass = { ...window.card._hass, language: "de" };
  });
  await expect(guard).toContainText("Netzbezugsschutz aktiv");
  await expect(guard).toContainText("Aktueller Netzleistungswert 50,01 W");
  await expect(guard).toContainText("Schaltschwelle über 50 W");
  await page.evaluate(() => {
    const hass = window.card._hass;
    window.card.hass = {
      ...hass,
      states: { "sensor.plan": { state: "unavailable", attributes: {} } },
    };
  });
  await expect(page.locator("#chart")).toBeVisible();
  await expect(guard).toHaveCount(0);
});

for (const [language, message] of [
  [
    "en",
    {
      age: "Age at check",
      fresh: "Fresh grid reading",
      stale: "Stale grid reading",
    },
  ],
  [
    "de",
    {
      age: "Alter bei Prüfung",
      fresh: "Aktueller Netzleistungswert",
      stale: "Veralteter Netzleistungswert",
    },
  ],
]) {
  test(`grid guard shows the 30-second freshness boundary (${language})`, async ({
    page,
  }) => {
    const guard = {
      active: false,
      status: "fresh",
      grid_import_w: 20,
      measured_w: 20,
      age_seconds: 30,
      max_age_seconds: 30,
      threshold_w: 50,
    };
    await mount(page, "forecast", { ...attributes, load_grid_guard: guard });
    await page.evaluate((language) => {
      window.card.hass = { ...window.card._hass, language };
    }, language);
    const report = page.locator("[data-load-grid-guard]");
    await expect(report).toContainText(message.fresh);
    await expect(report).toContainText(`${message.age} 30 s`);
    await refresh(page, {
      ...attributes,
      load_grid_guard: {
        ...guard,
        status: "stale",
        grid_import_w: null,
        age_seconds: 30.001,
      },
    });
    await expect(report).toContainText(message.stale);
    await expect(report).toContainText(`${message.age} > 30 s`);
  });
}

for (const [language, copy] of [
  [
    "en",
    {
      inactive: "Grid import guard inactive",
      current: "Fresh grid reading 0 W",
      lastStop: "Last stop request by grid import guard",
      decisionAt: "Decision at",
      previous: "Grid reading at decision 2,000 W",
      age: "Age at check 2 s",
      short:
        "The DC readings do not cover the whole first matching plan interval.",
      limit:
        "A positive, finite DC power limit is required to validate the readings. Check the configured output voltage and maximum current.",
      topology:
        "The configured measurement cannot isolate the 48 V power supply’s DC output.",
    },
  ],
  [
    "de",
    {
      inactive: "Netzbezugsschutz inaktiv",
      current: "Aktueller Netzleistungswert 0 W",
      lastStop: "Letzte Abschaltanforderung des Netzbezugsschutzes",
      decisionAt: "Entscheidung um",
      previous: "Netzleistungswert bei Entscheidung 2.000 W",
      age: "Alter bei Prüfung 2 s",
      short:
        "Die DC-Messwerte decken das erste passende Planintervall nur teilweise ab.",
      limit:
        "Zur Plausibilitätsprüfung ist eine positive, endliche DC-Leistungsgrenze erforderlich. Ausgangsspannung und Maximalstrom prüfen.",
      topology:
        "Die konfigurierte Messung kann die DC-Abgabe des 48-V-Netzteils nicht eindeutig erfassen.",
    },
  ],
]) {
  test(`grid guard separates the stop request from the current reading (${language})`, async ({
    page,
  }) => {
    const reading = {
      active: false,
      status: "fresh",
      grid_import_w: 0,
      measured_w: 0,
      age_seconds: 0,
      entity_id: "sensor.net_grid_power",
      threshold_w: 50,
      max_age_seconds: 30,
    };
    const decision = {
      ...reading,
      action: "stop_requested",
      path: "plan",
      active: true,
      decided_at: "2026-09-26T08:00:02Z",
      measured_at: "2026-09-26T08:00:00Z",
      measured_w: 2000,
      age_seconds: 2,
      load_ids: ["load-a"],
    };
    await mount(page, "forecast", {
      ...attributes,
      load_grid_guard: {
        ...reading,
        last_action: {
          ...decision,
          requested_at: "2026-09-26T08:00:07Z",
        },
      },
    });
    await page.evaluate((language) => {
      window.card.hass = { ...window.card._hass, language };
    }, language);
    const latest = page.locator("[data-load-grid-last-action]");
    const current = page.locator("[data-load-grid-guard]");
    await expect(current).toContainText(copy.inactive);
    await expect(current).toContainText(copy.current);
    await expect(current).not.toContainText(copy.previous);
    await expect(latest).toContainText(
      new RegExp(`${copy.lastStop}[^·]*·[^·]*10:00:07`),
    );
    await expect(latest).toContainText(copy.previous);
    await expect(latest).toContainText(copy.age);
    await expect(latest).toContainText(
      new RegExp(`${copy.decisionAt}[^·]*10:00:02`),
    );
    // The earlier diagnostic payload carried only the decision timestamp.
    await refresh(page, {
      ...attributes,
      load_grid_guard: { ...reading, last_action: decision },
    });
    await expect(latest).toContainText(
      new RegExp(`${copy.lastStop}\\s*·\\s*${copy.decisionAt}[^·]*10:00:02`),
    );
    await refresh(page, { ...attributes, load_grid_guard: reading });
    await expect(latest).toHaveCount(0);
  });

  test(`PSU explanation distinguishes insufficient projection and plausibility evidence (${language})`, async ({
    page,
  }) => {
    await mount(page, "forecast", {
      ...attributes,
      soc_expectation: {
        status: "no_window",
        reason: "observation_shorter_than_plan_interval",
        delivery_w: 35,
        observed_seconds: 1800,
      },
    });
    await page.evaluate((language) => {
      window.card.hass = { ...window.card._hass, language };
    }, language);
    const explanation = page.locator("[data-soc-curve-explanation]");
    await expect(explanation).toContainText(copy.short);
    await singleSocCurve(page);
    await refresh(page, {
      ...attributes,
      soc_expectation: {
        status: "unqualified",
        reason: "missing_dc_power_limit",
        relay_confirmed_on: true,
      },
    });
    await expect(explanation).toContainText(copy.limit);
    await expect(explanation).not.toContainText(copy.topology);
    await refresh(page, {
      ...attributes,
      soc_expectation: {
        status: "unqualified",
        reason: "invalid_dc_topology",
        relay_confirmed_on: true,
      },
    });
    await expect(explanation).toContainText(copy.topology);
    await expect(explanation).not.toContainText(copy.limit);
  });
}

test("legacy PSU overlays preserve the published SOC", async ({ page }) => {
  const attrs = {
    ...attributes,
    forecast: attributes.forecast.map((point, index) =>
      index < 2 ? { ...point, expected_soc: [40, 65][index] } : point,
    ),
    soc_expectation: { status: "available", delivery_w: 35 },
  };
  await mount(page, "forecast", attrs);
  const curve = await singleSocCurve(page);
  const points = await curve.getAttribute("points");
  expect(points.split(" ")).toHaveLength(3);
  const explanation = page.locator("[data-soc-curve-explanation]");
  await expect(explanation).toHaveCount(0);
  const chart = page.locator("#chart");
  const readout = page.locator("#readout");
  await chart.focus();
  await chart.press("Home");
  await chart.press("ArrowRight");
  await expect(readout).toContainText("Expected SOC 60 %");
  await chart.press("Home");
  await expect(readout).toContainText("Expected SOC 40 %");
  const { x, y } = await pointAt(page, attributes.forecast[1].t);
  await page.mouse.move(x, y);
  await expect(readout).toContainText("Expected SOC 60 %");
  await chart.press("End");
  await expect(readout).toContainText("Expected SOC 50 %");
  await refresh(page, {
    ...attributes,
    soc_expectation: { status: "unqualified" },
  });
  await expect(curve).toHaveAttribute("points", points);
  await expect(explanation).toContainText(
    "30 minutes of continuous 48 V DC readings",
  );
  await refresh(page, {
    ...attributes,
    soc_expectation: {
      status: "unqualified",
      reason: "missing_dc_meter",
      relay_confirmed_on: true,
    },
  });
  await expect(curve).toHaveAttribute("points", points);
  await expect(explanation).toContainText(
    "No 48 V DC output meter is configured.",
  );
  await refresh(page, {
    ...attributes,
    soc_expectation: {
      status: "unqualified",
      reason: "episode_too_short",
      relay_confirmed_on: true,
      observed_seconds: 1799.9,
    },
  });
  await expect(curve).toHaveAttribute("points", points);
  await expect(explanation).toContainText("Fewer than 30 minutes");
  await refresh(page, {
    ...attributes,
    soc_expectation: {
      status: "no_window",
      reason: "no_matching_plan_window",
      delivery_w: 35,
      observed_seconds: 1800,
    },
  });
  await expect(curve).toHaveAttribute("points", points);
  await expect(explanation).toContainText(
    "The plan has no comparable supply interval.",
  );
  await refresh(page, attributes);
  await expect(explanation).toHaveCount(0);
  await expect(curve).toHaveAttribute("points", points);
});

for (const [language, copy] of [
  [
    "en",
    {
      reasons: {
        no_matching_plan_window: "The plan has no comparable supply interval.",
        observation_shorter_than_plan_interval:
          "measured net discharge span is shorter",
        projection_unsupported: "cannot support this net discharge scenario",
        net_discharge_exceeds_native_load:
          "exceeds the planned native 48 V load",
        net_storage_limit: "The battery reaches its discharge floor.",
        net_window_ends_before_interval:
          "night window ends before the first matching plan interval",
        net_episode_too_short:
          "Fewer than 30 minutes of stable net discharge readings",
        net_publication_unconfirmed:
          "measurements for the current plan publication are not yet confirmed",
        net_mode_unconfirmed: "inverter or configured grid source",
        net_ac_flow_incompatible:
          "The AC readings do not confirm grid pass-through for this period.",
        net_plan_outside_observation:
          "The measured supply period started after this plan.",
      },
    },
  ],
  [
    "de",
    {
      reasons: {
        no_matching_plan_window:
          "Im Plan fehlt ein vergleichbarer Versorgungsabschnitt.",
        observation_shorter_than_plan_interval:
          "Messspanne der Netto-Entladung ist kürzer",
        projection_unsupported:
          "reicht für dieses Netto-Entladungsszenario nicht aus",
        net_discharge_exceeds_native_load:
          "übersteigt die geplante native 48-V-Last",
        net_storage_limit: "Die Batterie erreicht ihre Entladeuntergrenze.",
        net_window_ends_before_interval:
          "Nachtfenster endet vor dem Ende des ersten passenden Planintervalls",
        net_episode_too_short:
          "weniger als 30 Minuten stabiler Messwerte zur Netto-Entladung",
        net_publication_unconfirmed:
          "Messwerte zum aktuellen veröffentlichten Plan sind noch nicht bestätigt",
        net_mode_unconfirmed:
          "Wechselrichter oder die konfigurierte Netzquellen-Rückmeldung",
        net_ac_flow_incompatible:
          "Die AC-Messwerte bestätigen für diesen Zeitraum keine reine Netzdurchleitung.",
        net_plan_outside_observation:
          "Der belegte Versorgungsabschnitt begann nach diesem Plan.",
      },
    },
  ],
]) {
  test(`Net battery discharge reasons retain the published SOC (${language})`, async ({
    page,
  }) => {
    await mount(page, "forecast", attributes);
    await page.evaluate((language) => {
      window.card.hass = { ...window.card._hass, language };
    }, language);
    const curve = await singleSocCurve(page);
    const points = await curve.getAttribute("points");
    const explanation = page.locator("[data-soc-curve-explanation]");

    for (const [reason, message] of Object.entries(copy.reasons)) {
      const status = [
        "net_episode_too_short",
        "net_publication_unconfirmed",
        "net_mode_unconfirmed",
        "net_ac_flow_incompatible",
      ].includes(reason)
        ? "unqualified"
        : "no_window";
      await refresh(page, {
        ...attributes,
        soc_expectation: {
          basis: "battery_net",
          status,
          reason,
          observed_seconds: 1500,
        },
      });
      await expect(curve).toHaveAttribute("points", points);
      await expect(explanation).toContainText(message);
    }

    await refresh(page, attributes);
    await expect(explanation).toHaveCount(0);
    await expect(curve).toHaveAttribute("points", points);
  });
}

test("the expected SOC becomes the primary curve on older payloads and expires on a source change", async ({
  page,
}) => {
  const plan = {
    ...attributes,
    soc_expectation: {
      status: "unqualified",
      basis: "battery_net",
      reason: "net_episode_too_short",
    },
    soc_outlook: {
      status: "estimated",
      soc: [40, 40, 40],
      observed_seconds: 1830,
      end_at: Date.parse("2026-09-26T11:30:00+02:00") / 1000,
      end_soc: 40,
      min_soc: 40,
      reason: "topology_changed",
      residual_w: 0,
    },
  };
  await mount(page, "forecast", plan);
  const note = page.locator("[data-soc-curve-explanation]");
  await expect(note).toContainText("Supply estimate valid until");
  await expect(note).toContainText("Residual battery demand 0 W");
  await expect(note).toContainText("Measurement span 30 min 30 s");
  const expected = await singleSocCurve(page);
  const estimatedPoints = await expected.getAttribute("points");
  expect(estimatedPoints.split(" ")).toHaveLength(4);
  const chart = page.locator("#chart");
  const readout = page.locator("#readout");
  await chart.focus();
  await chart.press("End");
  await expect(readout).toContainText("Expected SOC 40 %");
  await refresh(page, {
    ...plan,
    soc_outlook: {
      status: "unavailable",
      reason: "topology_changed",
      remaining_seconds: 1780,
    },
  });
  await expect(note).toContainText("Supply state changed");
  const fallback = await singleSocCurve(page);
  const fallbackPoints = await fallback.getAttribute("points");
  expect(fallbackPoints.split(" ")).toHaveLength(3);
  expect(fallbackPoints).not.toBe(estimatedPoints);
  await chart.focus();
  await chart.press("End");
  await expect(readout).toContainText("Expected SOC 50 %");
});

test("the outlook supersedes the published operating forecast and retains its final point", async ({
  page,
}) => {
  await mount(page, "forecast", {
    ...attributes,
    forecast: attributes.forecast.map((p, i) => ({
      ...p,
      soc: [40, 45, 46][i],
      safety_soc: 40 - i,
    })),
    soc_expectation: {
      operating_forecast: true,
      status: "available",
      end_at: "2026-09-26T11:00:00+02:00",
      end_soc: 45,
      stop_reason: "supply_evidence_ends",
    },
    soc_outlook: {
      status: "estimated",
      soc: [40, 44, 49],
      end_at: Date.parse("2026-09-26T11:30:00+02:00") / 1000,
      end_soc: 47,
      min_soc: 40,
      reason: "topology_changed",
      residual_w: 52.5,
    },
  });
  const expected = await singleSocCurve(page);
  const coords = await expected.getAttribute("points");
  expect(coords.split(" ")).toHaveLength(4);
  const fill = (await page.locator("#chart > polygon").getAttribute("points"))
    .split(" ")
    .slice(1, -1)
    .join(" ");
  expect(fill).toBe(coords);
  await expect(expected).toHaveAttribute("stroke", "url(#soc-outlook-fade)");
  await expect(page.locator("#soc-outlook-fade stop").last()).toHaveAttribute(
    "stop-opacity",
    "0.5",
  );
  const note = page.locator("[data-soc-curve-explanation]");
  await expect(note).not.toContainText("Safety minimum");
  await expect(note).toContainText("Residual battery demand 52.5 W");
  await expect(note).toContainText("more uncertain farther into the future");
  await expect(note).toContainText("Supply state changed");
  await expect(note).not.toContainText("The qualified observation ends here");
  const chart = page.locator("#chart");
  await expect(chart).toHaveAttribute("aria-label", /Maximum 49 %/i);
  await expect(chart).not.toHaveAttribute("aria-label", /38 %/);
  await chart.focus();
  await chart.press("Home");
  await chart.press("ArrowRight");
  await chart.press("ArrowRight");
  const readout = page.locator("#readout");
  await expect(readout).toContainText("Expected SOC 47 %");
  await expect(readout).toContainText("Forecast lead time 1.5 h");
  await expect(readout).not.toContainText("safety curve");
  await expect(page.locator("#hover-marker circle")).toHaveCount(1);
  await chart.press("ArrowRight");
  await expect(readout).toContainText("Expected SOC 49 %");
  await expect(readout).not.toContainText("38 %");
  await expect(readout).toContainText("Forecast lead time 2 h");
});

test("the outlook reaches a plan end beyond 24 hours and falls back for invalid data", async ({
  page,
}) => {
  const end = "2026-09-27T13:00:00+02:00";
  const plan = {
    ...attributes,
    forecast: attributes.forecast.map((p, i) => ({
      ...p,
      t: i === 2 ? end : p.t,
      safety_soc: 40 - i,
    })),
    soc_expectation: {
      operating_forecast: true,
      status: "available",
      end_at: "2026-09-26T11:00:00+02:00",
      end_soc: 60,
      stop_reason: "supply_evidence_ends",
    },
    soc_outlook: {
      status: "estimated",
      soc: [40, 61, 52],
      end_at: Date.parse(end) / 1000,
      end_soc: 52,
      min_soc: 40,
      reason: "forecast_ends",
    },
  };
  await mount(page, "forecast", plan);
  const note = page.locator("[data-soc-curve-explanation]");
  await expect(note).toContainText("The plan ends here.");
  await expect(note).toContainText("01:00:00 PM");
  const expected = await singleSocCurve(page);
  const points = await expected.getAttribute("points");
  expect(points.split(" ")).toHaveLength(3);
  const chart = page.locator("#chart");
  await chart.focus();
  await chart.press("End");
  await expect(page.locator("#readout")).toContainText(
    "Forecast lead time 27 h",
  );
  await expect(page.locator("#readout")).toContainText("Expected SOC 52 %");
  await refresh(page, {
    ...plan,
    soc_outlook: { ...plan.soc_outlook, soc: [40, 60] },
  });
  await expect(expected).not.toHaveAttribute("points", points);
  await singleSocCurve(page);
  await chart.focus();
  await chart.press("End");
  await expect(page.locator("#readout")).toContainText("Expected SOC 50 %");
  await expect(note).toContainText("The qualified observation ends here.");
  await expect(note).not.toContainText("The plan ends here.");
});

test("one SOC line explains a low-import fallback and its recovery", async ({
  page,
}) => {
  const fallback = {
    ...attributes,
    soc_outlook: {
      status: "unavailable",
      reason: "grid_margin",
      last_stop: "telemetry",
      last_channel: "sensor.ac_48",
      last_issue: "unavailable",
    },
  };
  await mount(page, "forecast", fallback);
  const note = page.locator("[data-soc-curve-explanation]");
  await expect(note).toContainText("Conservative forecast");
  await expect(note).toContainText("sensor.ac_48 · Sensor unavailable");
  await singleSocCurve(page);
  await refresh(page, {
    ...attributes,
    soc_outlook: {
      status: "estimated",
      basis: "reference",
      soc: [40, 40, 40],
      end_at: Date.parse("2026-09-26T11:30:00+02:00") / 1000,
      end_soc: 40,
      residual_w: 0,
      reason: "forecast_ends",
    },
  });
  await expect(note).toContainText("recent comparable measurements");
  await expect(note).not.toContainText("Conservative forecast");
  await singleSocCurve(page);
});

test("forecast shows the same localized market gap and expiry in both reports", async ({
  page,
}) => {
  const { expired } = JSON.parse(
    readFileSync(
      new URL("../fixtures/market-coverage.json", import.meta.url),
      "utf8",
    ),
  );
  const market = {
    entity_id: "sensor.prices",
    status: "expired",
    coverage_intervals: expired,
  };
  await mount(page, "forecast", {
    ...attributes,
    reserve: { mode: "active", market: { enabled: true, ...market } },
    source_health: [{ role: "market", ...market }],
  });
  const reports = ["reserve-policy", "source-health"].map((key) =>
    page.locator(`[data-view-key="${key}"]`),
  );
  for (const report of reports) {
    await report.locator("summary").click();
    await expect(report).toContainText("Coverage expired");
    await expect(report).toContainText(
      /Coverage.*09:00.*10:00.*Price gap.*10:00.*11:00.*Coverage.*11:00.*12:00/s,
    );
  }
  await page.evaluate(() => {
    window.card.hass = { ...window.card._hass, language: "de" };
  });
  for (const report of reports) {
    await expect(report).toContainText("Abdeckung abgelaufen");
    await expect(report).toContainText(
      /Abdeckung.*09:00.*10:00.*Preislücke.*10:00.*11:00.*Abdeckung.*11:00.*12:00/s,
    );
    await expect(report.getByText(/Preislücke/).first()).toBeVisible();
  }
});
