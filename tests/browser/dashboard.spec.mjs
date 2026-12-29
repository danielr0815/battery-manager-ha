import { test, expect } from "@playwright/test";
import { applianceFixture } from "../frontend/appliances-fixture.mjs";

const start = "2026-09-26T08:00:00Z",
  end = "2026-09-26T10:00:00Z";
const block = { start, end, wh: 450, root_input_wh: 450, activities: [] };
const forecast = [
  { t: start, soc: 33 },
  { t: end, soc: 64, feedin: 123 },
];
const load = (i) => ({
  load_id: "L" + i,
  name: "Load " + i,
  active: false,
  schedule: [block],
});
const member = (i) => ({
  load_id: "B" + i,
  name: "Battery " + i,
  soc_forecast: forecast,
});
const cascade = (i) => ({
  cascade_id: "C" + i,
  name: "Chain " + i,
  terminal_load_id: "T" + i,
  terminal_name: "Pump",
  member_details: [member(1)],
  schedule: [block],
  activity_intervals: [
    {
      kind: "charge",
      load_id: "B1",
      start,
      end: "2026-09-26T09:00:00Z",
      exact: true,
    },
  ],
});
const attrs = {
  forecast,
  loads: [load(1)],
  cascades: [cascade(1)],
  consumption_forecast: [
    { t: start, ac_w: 100, ac_total_w: 100, duration_h: 1 },
    { t: "2026-09-26T09:00:00Z", ac_w: 300, ac_total_w: 300, duration_h: 1 },
  ],
  switching_schedule: [{ start, end, inverter_on: true }],
};

test.beforeEach(async ({ page }) => {
  await page.clock.setFixedTime(new Date(start));
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
});
async function mount(page, kind, attributes = attrs) {
  await page.evaluate(
    ({ kind, attributes }) => window.mount(kind, attributes),
    { kind, attributes },
  );
  await expect(page.locator("ha-card")).toBeVisible();
}
async function publish(page, attributes) {
  await page.evaluate((attributes) => {
    const hass = window.card._hass;
    window.card.hass = {
      ...hass,
      states: { "sensor.plan": { ...hass.states["sensor.plan"], attributes } },
    };
  }, attributes);
}

test("forecast replaces estimates with measured shares, handles partial ledgers and removes absent feed-in days", async ({
  page,
}) => {
  const daily = [
    {
      grid_import_kwh: 0,
      lost_surplus_kwh: 1.9,
      prevented_export_kwh: 2.1,
      planned_feedin_kwh: 4.9,
    },
    { lost_surplus_kwh: 0.3, planned_feedin_kwh: 8 },
  ];
  await mount(page, "forecast", { forecast, daily });
  const stats = page.locator(".stats");
  await expect(stats).toContainText(
    "planned feed-in Today 4.9 kWh · tomorrow 8.0 kWh",
  );
  await expect(stats).toContainText("lost surplus Today 1.9 kWh");
  await expect(stats).not.toContainText("measured");
  const realized = {
    lost_surplus_today_kwh: 2.5,
    lost_surplus_tomorrow_kwh: 0.4,
    lost_surplus_realized_kwh: 0.6,
    prevented_export_today_kwh: 3.3,
    prevented_export_realized_kwh: 1.2,
    early_feed_in_realized_kwh: 0.9,
  };
  await publish(page, { forecast, daily, realized });
  await expect(stats).toContainText(
    "lost surplus Today 2.5 kWh · tomorrow 0.4 kWh (measured 0.6 kWh)",
  );
  await expect(stats).toContainText(
    "prevented export Today 3.3 kWh · tomorrow 0.0 kWh (measured 1.2 kWh)",
  );
  await expect(stats).toContainText("early feed-in measured 0.9 kWh");
  await expect(stats).not.toContainText("1.9 kWh");
  await page.evaluate(() => {
    window.card.hass = { ...window.card._hass, language: "de" };
  });
  await expect(stats).toContainText("Heute 4,9 kWh · morgen 8,0 kWh");
  await expect(stats).toContainText("Heute 0,0 kWh · morgen —");
  await publish(page, {
    forecast: forecast.map(({ t, soc }) => ({ t, soc })),
    daily: daily.map(({ planned_feedin_kwh: _drop, ...day }) => day),
  });
  await expect(stats).not.toContainText(/Einspeisung|Ist/);
  await expect(page.locator(".lane-label")).not.toContainText("Einspeisung");
});

test("appliance card rejects the first entry response after switching A to B to A", async ({
  page,
}) => {
  await page.evaluate(() => {
    const card = document.createElement("battery-manager-appliances-card");
    card.setConfig({ view: "full", entry_id: "plant" });
    window.requests = [];
    card.hass = {
      language: "en",
      states: {},
      callWS: (req) =>
        new Promise((resolve) => window.requests.push({ req, resolve })),
    };
    document.querySelector("#host").append(card);
    window.card = card;
  });
  await page.waitForFunction(() => window.requests.length === 1);
  await page.evaluate((payload) => {
    window.card.setConfig({ view: "full", entry_id: "other" });
    window.card.setConfig({ view: "full", entry_id: "plant" });
    window.requests[0].resolve({
      ...payload,
      appliances: [{ id: "washer", name: "Obsolete washer" }],
    });
  }, applianceFixture);
  // Device requests are serialized. While the current A is pending, the
  // obsolete A must not even be used as a temporary result.
  await page.waitForFunction(() => window.requests.length === 2);
  await expect(page.locator("ha-card")).not.toContainText("Obsolete washer");
  expect(
    await page.evaluate(() => window.requests.map((r) => r.req.entry_id)),
  ).toEqual(["plant", "plant"]);
  await page.evaluate(
    (payload) => window.requests[1].resolve(payload),
    applianceFixture,
  );
  await expect(page.locator("ha-card")).toContainText("Washing machine");
});

test("activity axis and interval follow the same cascade through keyboard navigation, reorder and disappearance", async ({
  page,
}) => {
  await mount(page, "cascade", { cascades: [cascade(1), cascade(2)] });
  const first = page.locator(".cascade").filter({ hasText: "Chain 1" });
  const axis = first.locator(".activity-axis").first(),
    bar = axis.locator(".activity-bar");
  await axis.press("ArrowRight");
  await expect(
    first.locator(".activity-row [aria-live]").first(),
  ).toContainText("11:00");
  await publish(page, { cascades: [cascade(2), cascade(1)] });
  await expect(axis).toBeFocused();
  await axis.press("ArrowLeft");
  await expect(
    first.locator(".activity-row [aria-live]").first(),
  ).toContainText("10:00");
  await bar.focus();
  await publish(page, { cascades: [cascade(1), cascade(2)] });
  await expect(bar).toBeFocused();
  await publish(page, {
    cascades: [cascade(2), { ...cascade(1), activity_intervals: [] }],
  });
  await expect(axis).toBeFocused();
});

test("forecast keeps switching and feed-in above the lane limit and through filtering", async ({
  page,
}) => {
  await mount(page, "forecast", {
    forecast,
    loads: Array.from({ length: 13 }, (_, i) => load(i)),
  });
  await expect(page.locator(".lane-label")).toHaveCount(12);
  await expect(page.getByRole("status")).toContainText("15 total · 3 hidden");
  await page.getByRole("searchbox").fill("Load 12");
  await expect(page.locator(".lane-label")).toHaveCount(3);
  for (const name of ["Inverter", "early feed-in", "Load 12"])
    await expect(
      page.locator(".lane-label").filter({ hasText: name }),
    ).toHaveCount(1);
  await page.locator("#chart").press("Home");
  await expect(page.locator("#readout")).toContainText("246 Wh");
});

test("cascade and load filters reach the hidden device and preserve fault notices", async ({
  page,
}) => {
  const cascades = Array.from({ length: 21 }, (_, i) => ({
    ...cascade(i),
    member_details: [],
    schedule: [],
  }));
  cascades[20].fault = "unknown";
  cascades[20].member_details = Array.from({ length: 13 }, (_, i) => member(i));
  await mount(page, "cascade", {
    cascades,
    load_decisions: { T20: { waiting_for_confirmation: true } },
  });
  await expect(page.locator(".fault")).toContainText(
    /bestätigten Laststart|confirmed load start/,
  );
  await expect(page.locator(".cascade")).toHaveCount(20);
  await expect(page.locator(".fault")).toContainText("Chain 20");
  await page.getByRole("searchbox").first().fill("Chain 20");
  await expect(page.locator(".member")).toHaveCount(12);
  await page.getByRole("searchbox").last().fill("B12");
  await expect(page.locator(".member")).toHaveCount(1);
  await expect(page.locator(".member h3")).toHaveText("Battery 12");
  await page.evaluate(() => document.querySelector("#host").replaceChildren());
  const loads = Array.from({ length: 51 }, (_, i) => ({
    ...load(i),
    schedule: [],
  }));
  loads[50].soc_stale = true;
  await mount(page, "loads", { loads });
  await expect(page.locator(".cascade")).toHaveCount(50);
  await expect(page.locator(".fault")).toContainText("Load 50");
  await page.getByRole("searchbox").fill("L50");
  await expect(page.locator(".cascade h2")).toHaveText("Load 50");
});

test.describe("dashboard layout", () => {
  test.use({ hasTouch: true });
  for (const width of [320, 390, 768, 960, 1200]) {
    test(`all five cards fit ${width}px, light, dark and partial themes at 100% and 200% zoom`, async ({
      page,
    }, testInfo) => {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate(
        ({ attrs, payload }) => {
          document.body.style.padding = "0";
          const host = document.querySelector("#host");
          host.style.cssText = "height:auto;width:auto;overflow:visible";
          for (const kind of ["forecast", "consumption", "cascade", "loads"])
            window.mount(kind, attrs);
          const loads = window.card;
          const state = loads._hass.states["sensor.plan"];
          loads.hass = {
            ...loads._hass,
            states: {
              "sensor.plan": {
                ...state,
                state: "unavailable",
                attributes: {
                  ...attrs,
                  loads: [{ ...attrs.loads[0], available: false }],
                },
              },
            },
          };
          const card = document.createElement(
            "battery-manager-appliances-card",
          );
          card.setConfig({ view: "full", entry_id: "plant" });
          card.hass = {
            language: "de",
            states: {},
            callWS: async () => payload,
          };
          host.append(card);
        },
        {
          attrs: { ...attrs, soc_threshold_percent: 33 },
          payload: applianceFixture,
        },
      );
      await expect(page.locator(".appliance")).toHaveCount(2);
      const disclosure = page.locator(".measurements > summary");
      await expect(page.locator(".fault")).toBeVisible();
      await expect(page.locator(".warning")).toBeVisible();
      await disclosure.tap();
      await expect(page.locator(".measurements")).toHaveAttribute("open", "");
      for (const zoom of [1, 2]) {
        for (const theme of ["light", "dark", "partial"]) {
          await disclosure.focus();
          await disclosure.press("ArrowDown");
          await expect(disclosure).toBeFocused();
          const result = await page.evaluate(
            async ({ theme, zoom }) => {
              const host = document.querySelector("#host");
              document.body.style.zoom = String(zoom);
              host.style.colorScheme = "normal";
              const dark = theme === "dark";
              host.style.setProperty(
                "--primary-text-color",
                dark ? "#f2f2f2" : "#202020",
              );
              host.style.setProperty(
                "--card-background-color",
                dark ? "#1b1b1b" : "#fff",
              );
              if (theme === "partial")
                host.style.removeProperty("--secondary-background-color");
              else
                host.style.setProperty(
                  "--secondary-background-color",
                  dark ? "#333" : "#eee",
                );
              // ResizeObserver measures the CSS layout width. The shadow slot
              // and axis font pass settle on distinct animation frames.
              await new Promise((resolve) =>
                requestAnimationFrame(() =>
                  requestAnimationFrame(() => requestAnimationFrame(resolve)),
                ),
              );
              const issues = [];
              for (const card of host.children) {
                const root = card.shadowRoot,
                  frame = root.querySelector("ha-card");
                const check = (condition, detail) => {
                  if (!condition) issues.push(card.localName + " " + detail);
                };
                check(
                  frame.scrollWidth <= frame.clientWidth + 1,
                  `overflow ${frame.scrollWidth}>${frame.clientWidth}`,
                );
                for (const summary of root.querySelectorAll("summary")) {
                  if (summary.getClientRects().length)
                    check(
                      summary.getBoundingClientRect().height / zoom >= 43.5,
                      "small disclosure",
                    );
                }
                for (const svg of root.querySelectorAll("svg[role=img]")) {
                  if (!svg.getClientRects().length) continue;
                  const box = svg.getBoundingClientRect();
                  const labels = [...svg.querySelectorAll("text")].filter(
                    (n) => n.getClientRects().length,
                  );
                  for (const label of labels) {
                    const font =
                      (parseFloat(getComputedStyle(label).fontSize) *
                        box.width) /
                      svg.viewBox.baseVal.width /
                      zoom;
                    check(
                      font >= 11.7,
                      `small font ${font} on ${label.textContent}`,
                    );
                  }
                  if (
                    card.localName === "battery-manager-forecast-card" &&
                    svg.id === "chart"
                  ) {
                    const annotations = labels.filter((node) =>
                      node.textContent.includes("33 %"),
                    );
                    check(annotations.length === 2, "missing SOC or threshold");
                    if (annotations.length === 2) {
                      const [first, second] = annotations.map((label) =>
                        label.getBoundingClientRect(),
                      );
                      check(
                        first.right <= second.left ||
                          second.right <= first.left ||
                          first.bottom <= second.top ||
                          second.bottom <= first.top,
                        "overlapping SOC and threshold",
                      );
                    }
                  }
                  const ticks =
                    svg.id === "chart"
                      ? [...svg.querySelectorAll(".time-tick")]
                      : [...svg.querySelectorAll(".axis")].slice(2);
                  const visibleTicks = ticks.filter(
                    (label) => label.getClientRects().length,
                  );
                  check(visibleTicks.length >= 2, "missing start tick");
                  check(
                    visibleTicks.at(-1)?.textContent.includes("12:00"),
                    "missing visible end tick",
                  );
                  for (let i = 1; i < visibleTicks.length; i++) {
                    const previous =
                      visibleTicks[i - 1].getBoundingClientRect();
                    const current = visibleTicks[i].getBoundingClientRect();
                    check(
                      previous.right + 1 <= current.left,
                      `overlapping time ticks ${visibleTicks[i - 1].textContent}/${visibleTicks[i].textContent}`,
                    );
                  }
                  const last = labels.at(-1);
                  const tick =
                    [...svg.querySelectorAll(".time-tick")].at(-1) || last;
                  if (tick)
                    check(
                      tick.getBoundingClientRect().right <= box.right + 1,
                      "clipped right edge",
                    );
                  check(
                    svg.getAttribute("aria-label")?.includes("12:00"),
                    "missing end time",
                  );
                }
                for (const button of root.querySelectorAll(
                  "button[aria-pressed], .readout, .fault, .warning, .measurements > summary",
                )) {
                  const style = getComputedStyle(button);
                  const luminance = (color) => {
                    const ctx = document
                      .createElement("canvas")
                      .getContext("2d");
                    ctx.fillStyle = color;
                    ctx.fillRect(0, 0, 1, 1);
                    const pixels = ctx.getImageData(0, 0, 1, 1).data;
                    const numbers = Array.from(pixels.slice(0, 3))
                      .map((x) => x / 255)
                      .map((v) =>
                        v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4,
                      );
                    return (
                      numbers[0] * 0.2126 +
                      numbers[1] * 0.7152 +
                      numbers[2] * 0.0722
                    );
                  };
                  if (button.matches(".measurements > summary")) {
                    check(
                      button === root.activeElement &&
                        style.outlineStyle === "solid",
                      "missing focus indicator",
                    );
                    const ring = luminance(style.outlineColor);
                    const surface = luminance(
                      getComputedStyle(frame).backgroundColor,
                    );
                    check(
                      (Math.max(ring, surface) + 0.05) /
                        (Math.min(ring, surface) + 0.05) >=
                        3,
                      "low focus contrast",
                    );
                  }
                  const a = luminance(style.color);
                  const b = luminance(
                    style.backgroundColor === "rgba(0, 0, 0, 0)"
                      ? getComputedStyle(frame).backgroundColor
                      : style.backgroundColor,
                  );
                  check(
                    (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05) >= 4.5,
                    `${button.className} contrast ${style.color} / ${style.backgroundColor}`,
                  );
                }
              }
              return issues;
            },
            { theme, zoom },
          );
          expect.soft(result, `${width} px ${zoom}x ${theme}`).toEqual([]);
          if (theme === "partial" && width === 320 && zoom === 2)
            await page
              .locator(".member .plot")
              .first()
              .screenshot({ path: testInfo.outputPath("member-axis-200.png") });
          if (theme === "partial" && [320, 1200].includes(width))
            await page.screenshot({
              path: testInfo.outputPath("cards-" + zoom + ".png"),
              fullPage: true,
            });
        }
      }
      await disclosure.focus();
      await disclosure.press("Enter");
      await expect(disclosure).toBeFocused();
      await expect(disclosure).toHaveCSS("outline-style", "solid");
      await expect(page.locator(".measurements")).not.toHaveAttribute(
        "open",
        "",
      );
    });
  }
});

for (const kind of ["forecast", "consumption"]) {
  test(`${kind}: a report-only update keeps the chart and binds navigation once`, async ({
    page,
  }) => {
    const updated = {
      ...attrs,
      forecast: [
        forecast[0],
        { t: "2026-09-26T09:00:00Z", soc: 50 },
        forecast[1],
      ],
      consumption_forecast: [
        ...attrs.consumption_forecast,
        { t: end, ac_w: 330, duration_h: 1 },
      ],
    };
    await mount(page, kind, updated);
    const chart = page.locator("#chart");
    await expect(chart).toBeVisible();
    await chart.press("Home");
    await expect(page.locator("#hover-marker > *").first()).toBeAttached();
    await page.evaluate(() => {
      window.originalChart = window.card.shadowRoot.querySelector("#chart");
    });
    await publish(page, {
      ...updated,
      daily: [{ grid_import_kwh: 4.2 }],
      source_health: [{ entity_id: "sensor.input", status: "stale" }],
    });
    expect(
      await page.evaluate(
        () =>
          window.card.shadowRoot.querySelector("#chart") ===
          window.originalChart,
      ),
    ).toBe(true);
    await expect(chart).toBeFocused();
    await expect(page.locator("#hover-marker > *").first()).toBeAttached();
    await expect(page.locator("#readout")).toContainText("10:00");
    await chart.press("ArrowRight");
    await expect(page.locator("#readout")).toContainText("11:00");
  });
}

test("shrinking from three pages to two, one Previous click shows the first page and filtering preserves pending protection", async ({
  page,
}) => {
  const loads = Array.from({ length: 101 }, (_, i) => ({
    ...load(i),
    schedule: [],
  }));
  const load_decisions = {
    L50: {
      execution: {
        confirmation_pending: true,
        phase: "restart_reconciliation",
      },
    },
  };
  await mount(page, "loads", { loads, load_decisions });
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await page.getByRole("button", { name: "Next", exact: true }).click();
  await expect(page.locator(".cascade h2")).toHaveText("Load 100");
  await publish(page, { loads: loads.slice(0, 51), load_decisions });
  await expect(page.locator(".cascade h2")).toHaveText("Load 50");
  await page.getByRole("button", { name: "Previous", exact: true }).click();
  await expect(page.locator(".cascade h2").first()).toHaveText("Load 0");
  const fault = page.locator(".fault");
  await expect(fault).toBeVisible();
  await expect(fault).toContainText("Load 50");
  await expect(fault).toContainText("Device confirmation pending");
  await expect(fault).toContainText("reconciling state after restart");
  await page.getByRole("searchbox").fill("missing");
  await expect(page.getByRole("status")).toContainText("No matches");
  await expect(page.locator("ha-card")).not.toContainText("No loads outside");
  await expect(fault).toBeVisible();
});

test("common load comparison changes closed summaries and individual periods remain independent", async ({
  page,
}) => {
  const loads = [load(1), { ...load(2), schedule: [{ ...block, wh: 750 }] }];
  await mount(page, "loads", { loads });
  const all = page.getByRole("combobox", { name: "Compare all loads" });
  await expect(page.locator(".measurements[open]")).toHaveCount(0);
  await expect(page.locator(".comparison-energy")).toHaveText([
    /0\.45 kWh/,
    /0\.75 kWh/,
  ]);
  await all.selectOption("tomorrow");
  await expect(page.locator(".comparison-energy")).toHaveText([
    /Tomorrow.*0\.00 kWh/,
    /Tomorrow.*0\.00 kWh/,
  ]);
  await page.locator(".measurements > summary").first().press("Enter");
  await page
    .locator('button[data-action="period"][data-period="all"]')
    .first()
    .click();
  await expect(all.locator("option:checked")).toHaveText("Individual periods");
  await publish(page, { loads: loads.toReversed() });
  await expect(page.locator(".comparison-energy")).toHaveText([
    /Tomorrow.*0\.00 kWh/,
    /Full plan.*0\.45 kWh/,
  ]);
  await all.selectOption("all");
  await expect(page.locator(".comparison-energy")).toHaveText([
    /Full plan.*0\.75 kWh/,
    /Full plan.*0\.45 kWh/,
  ]);
});

test("forecast reports the hidden PSU transition and pending load confirmation even outside the lane page", async ({
  page,
}) => {
  const at = "2026-09-26T09:00:00Z";
  await mount(page, "forecast", {
    forecast,
    loads: Array.from({ length: 13 }, (_, i) => load(i)),
    load_decisions: {
      L12: {
        execution: {
          phase: "restart_reconciliation",
          confirmation_pending: true,
        },
      },
    },
    switching_schedule: [
      { start, end: at, inverter_on: true, dc24_on: false, dc48_on: false },
      { start: at, end, inverter_on: true, dc24_on: true, dc48_on: false },
    ],
  });
  await expect(page.locator('[data-switching="dc24_on"]')).toHaveCount(0);
  await expect(page.locator(".plan-summary")).toContainText(
    /Next planned change.*11:00.*24 V power supply on/,
  );
  await expect(page.locator(".fault")).toContainText(
    /Load 12.*confirmation pending.*after restart/,
  );
  await page.getByRole("searchbox").fill("missing");
  await expect(page.locator(".fault")).toBeVisible();
  await expect(page.getByRole("status")).toContainText("No matches");
});

test("repeated Berlin hour separates equal readings and Escape clears the shared cursor", async ({
  page,
}) => {
  const times = [
    "2026-10-25T00:00:00Z",
    "2026-10-25T01:00:00Z",
    "2026-10-25T02:00:00Z",
  ];
  await page.clock.setFixedTime(new Date("2026-10-24T23:50:00Z"));
  const schedule = times
    .slice(0, 2)
    .map((start, i) => ({ start, end: times[i + 1], wh: 250 }));
  await mount(page, "loads", {
    forecast: times.map((t) => ({ t, soc: 45 })),
    loads: [{ ...load(1), schedule }],
  });
  await page.locator(".measurements > summary").first().click();
  const plot = page.locator("#chart-0"),
    readout = page.locator("#readout-0");
  await plot.press("Home");
  await expect(readout).toContainText("GMT+2");
  await plot.press("ArrowRight");
  await expect(readout).toContainText("GMT+1");
  await expect(plot.locator("#marker-0 line")).toHaveCount(1);
  await plot.press("Escape");
  await expect(plot.locator("#marker-0")).toBeEmpty();
  await expect(readout).not.toContainText("250 W");
});

test("cascade forecast controls keep metric focus across reordered publications and close", async ({
  page,
}) => {
  await mount(page, "cascade", {
    ...attrs,
    cascades: [cascade(1), cascade(2)],
  });
  const buttons = page
    .locator(".cascade")
    .filter({ hasText: "Chain 1" })
    .locator('.metrics button[data-action="detail"]');
  await expect(buttons).toHaveCount(3);
  const target = buttons.nth(1);
  await target.focus();
  await publish(page, { ...attrs, cascades: [cascade(2), cascade(1)] });
  await expect(target).toBeFocused();
  expect(
    await buttons.evaluateAll(
      (items) =>
        new Set(items.map((item) => item.getAttribute("aria-label"))).size,
    ),
  ).toBe(3);
  await target.click();
  await page.locator('[data-action="close"]').click();
  await expect(target).toBeFocused();
});

test("forecast keeps long names within the frame and selects half-open load boundaries without SOC", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await page.addStyleTag({
    content:
      "body {padding:0} #host {width:100%;height:auto;overflow:visible;box-sizing:border-box}",
  });
  const name = "Warmwasserbereitung".repeat(4);
  const partial = {
    ...load(1),
    name,
    active: true,
    schedule: [{ start, end: "2026-09-26T08:30:00Z", wh: 125 }],
  };
  await mount(page, "forecast", {
    forecast,
    loads: [partial],
    switching_schedule: attrs.switching_schedule,
  });
  const chart = page.locator("#chart"),
    readout = page.locator("#readout");
  await chart.press("Home");
  await expect(readout).toContainText(name + " 125 Wh");
  expect(
    await page
      .locator("ha-card")
      .evaluate((card) => card.scrollWidth <= card.clientWidth + 1),
  ).toBe(true);
  await chart.press("ArrowRight");
  await expect(readout).toContainText("10:30");
  await expect(readout).not.toContainText(name);
  await expect(page.locator("#hover-marker circle")).toHaveCount(0);
  const box = await page.locator("#hover-target").boundingBox();
  for (const minute of [29, 45]) {
    await page.mouse.move(
      box.x + (box.width * minute) / 120,
      box.y + box.height - 10,
    );
    if (minute === 29) await expect(readout).toContainText("125 Wh");
    else await expect(readout).not.toContainText("125 Wh");
  }
  await expect(page.locator(".legend .active")).toHaveCount(1);
  await page.evaluate(() => {
    const card = window.card;
    card.hass = {
      ...card._hass,
      states: { "sensor.plan": { state: "unavailable", attributes: {} } },
    };
  });
  await expect(page.locator(".legend")).toContainText(name);
  await expect(page.locator(".legend")).toContainText("Last known plan");
  await expect(page.locator(".legend .active")).toHaveCount(0);
});

test("a single half-hour edge identifies its Berlin offset without a matching sample", async ({
  page,
}) => {
  const start = "2026-10-25T00:00:00Z",
    end = "2026-10-25T02:00:00Z";
  await mount(page, "forecast", {
    forecast: [
      { t: start, soc: 47 },
      { t: end, soc: 49 },
    ],
    loads: [
      {
        ...load(1),
        schedule: [{ start, end: "2026-10-25T00:30:00Z", wh: 125 }],
      },
    ],
  });
  const chart = page.locator("#chart");
  await chart.press("Home");
  await chart.press("ArrowRight");
  await expect(page.locator("#readout")).toContainText(/02:30.*GMT\+2/);
  await chart.press("End");
  await expect(page.locator("#readout")).not.toContainText("GMT");
});
