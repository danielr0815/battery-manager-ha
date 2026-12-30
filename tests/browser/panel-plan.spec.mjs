import { test, expect } from "@playwright/test";

const start = Date.parse("2026-10-25T00:00:00Z");
const at = (minutes) => start + minutes * 60000;

test.use({ hasTouch: true });
test.beforeEach(async ({ page }) => {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
  // Load this view without the HA router. CSS has the same text-module API
  // as the release build, so tests exercise actual styles and layout.
  await page.route("**/styles/panel-plan.css", async (route) => {
    const css = await (await route.fetch()).text();
    await route.fulfill({
      contentType: "application/javascript",
      body: "export default " + JSON.stringify(css),
    });
  });
  await page.evaluate(async (start) => {
    const { PanelPlan } = await import("/frontend/panel-plan.js");
    const host = document.querySelector("#host");
    host.style.cssText =
      "width:100%;height:auto;overflow:visible;box-sizing:border-box;--bm-accent:#007e76;--bm-surface:white;--bm-text:#142326;--bm-muted:#45565b;--bm-divider:#ccdce0;--bm-control:#eef2f4;--bm-error:#ac2222";
    window.view = new PanelPlan(host, (path) => {
      window.link = path;
    });
    const iso = (minutes) => new Date(start + minutes * 60000).toISOString();
    const span = (start, end) => ({ start: iso(start), end: iso(end) });
    window.site = {
      entry_id: "plant",
      features: { market: true, support24: true, grid_charge: true },
      devices: [
        {
          id: "main",
          kind: "main",
          name: "B1",
          entities: {
            support24: "binary_sensor.rail",
            grid_charge: "sensor.order",
          },
        },
        ...Array.from({ length: 8 }, (_, i) => ({
          id: "L" + i,
          kind: "load",
          name: "Heater",
          entities: {},
        })),
      ],
    };
    window.hass = {
      user: { is_admin: true },
      config: { time_zone: "Europe/Berlin" },
      language: "en",
      states: {
        "binary_sensor.rail": { state: "off" },
        "sensor.order": {
          state: "waiting",
          attributes: {
            grid_charge: {
              entry_id: "plant",
              storage_id: "main",
              active: true,
              intervals: [{ ...span(5, 30), power_w: 310 }],
            },
          },
        },
      },
    };
    window.plan = {
      state: "48",
      attributes: {
        forecast: [
          { t: iso(0), soc: 50 },
          { t: iso(30), soc: 48, feedin: 112 },
          { t: iso(60), soc: 44 },
          { t: iso(120), soc: 57 },
        ],
        consumption_forecast: [0, 30, 60, 90].map((m, i) => ({
          t: iso(m),
          duration_h: 0.5,
          ac_w: 120,
          loads_w: i * 15,
          dc24_w: 10,
          dc48_w: 20,
          pv_wh: 200 + i * 50,
          pv_p10_wh: i === 0 ? 100 : null,
          pv_p90_wh: 260,
          grid_import_wh: i * 60,
          grid_export_wh: 0,
        })),
        switching_schedule: [
          { ...span(0, 5), inverter_on: true, dc24_on: false },
          { ...span(5, 120), inverter_on: false, dc24_on: true },
        ],
        market_prices: [
          { ...span(0, 30), eur_per_mwh: -8 },
          { ...span(60, 120), eur_per_mwh: 20 },
        ],
        battery_min_soc_percent: 15,
        soc_threshold_percent: 28,
        daily: [
          {
            date: "2026-10-25",
            grid_import_kwh: 0.36,
            lost_surplus_kwh: 0,
            loads_kwh: 0.045,
          },
        ],
        loads: Array.from({ length: 8 }, (_, i) => ({
          load_id: "L" + i,
          name: "Heater",
          schedule: [{ ...span(30, 60), wh: 50, pass: 1 }],
          execution: { confirmation_pending: i === 7 },
        })),
      },
    };
    window.publish = (section = "soc", at = null) =>
      window.view.update(window.hass, window.site, section, at, window.plan);
    window.publish();
  }, start);
});

test("plan cursor synchronizes partial slots, charging edges, DST and deep links without fabricating samples", async ({
  page,
}) => {
  const slider = page.getByRole("slider");
  const readout = (id) => page.locator(`[data-track="${id}"] [data-readout]`);
  await expect(slider).toHaveAttribute("aria-valuetext", /GMT\+2/);
  await expect(readout("price")).toHaveText("-8 €/MWh");
  await expect(readout("pv")).toHaveText(
    "400 W · PV range P10 to P90 200–520 W",
  );
  await slider.press("ArrowRight");
  await expect(slider).toHaveAttribute("aria-valuenow", String(at(5)));
  await expect(readout("soc")).toHaveText("—");
  await expect(readout("lane-1")).toHaveText(/on · Reported now off/i);
  await expect(readout("lane-3")).toHaveText("310 W");
  await slider.press("ArrowRight");
  await expect(readout("lane-3")).toHaveText("—");
  await expect(readout("demand")).toHaveText("165 W");
  await expect(readout("price")).toHaveText("—");
  await expect(readout("pv")).toHaveText("500 W");
  await slider.press("ArrowRight");
  await expect(slider).toHaveAttribute("aria-valuetext", /GMT\+1/);
  await expect(readout("soc")).toHaveText("44 %");
  await expect(readout("price")).toHaveText("20 €/MWh");
  await page.evaluate(() => {
    window.plan = structuredClone(window.plan);
    window.publish();
  });
  await expect(slider).toBeFocused();
  await expect(slider).toHaveAttribute("aria-valuenow", String(at(60)));
  await page.getByRole("link", { name: "Balance" }).click();
  expect(await page.evaluate(() => window.link)).toBe(
    "/battery-manager/plan/balance?at=" + at(60) + "&window=24",
  );
  await page.evaluate((at) => window.publish("balance", at), at(60));
  await expect(readout("imported")).toHaveText("240 W");
  await expect(page.locator("[data-slot]")).toContainText("120 Wh");
  await expect(page.locator(".bp-days")).toContainText("0.36 kWh");
  await slider.press("End");
  await expect(readout("pv")).toHaveText("—");
  await expect(readout("soc")).toHaveText("57 %");
});

test("plan filter preserves protection and matching devices while touch, rights and unavailable plans change", async ({
  page,
}) => {
  const search = page.getByRole("searchbox");
  await search.fill("L0");
  await expect(search).toBeFocused();
  await expect(
    page.locator(".bp-slim .bp-legend").filter({ hasText: "Heater" }),
  ).toHaveCount(1);
  await expect(page.locator(".fault")).toContainText("Heater · L7");
  await expect(
    page.locator(".bp-slim").filter({ hasText: "Grid charging" }),
  ).toHaveCount(1);
  await page.evaluate(() => {
    window.hass = { ...window.hass, user: { is_admin: false } };
    window.publish();
  });
  await expect(search).toHaveValue("L0");
  await expect(
    page.locator(".bp-slim").filter({ hasText: "Grid charging" }),
  ).toHaveCount(0);
  await page.locator('[data-track="pv"] .bp-plot').tap();
  await expect(page.getByRole("slider")).toHaveAttribute(
    "aria-valuenow",
    String(at(60)),
  );
  await expect(page.getByRole("link", { name: /Heater · L0/ })).toHaveAttribute(
    "href",
    "/battery-manager/devices/item/L0?at=" + at(60),
  );
  await page.evaluate(() => {
    window.plan = undefined;
    window.publish();
  });
  await expect(page.getByRole("status")).toHaveText(
    "No valid plan is available.",
  );
  await expect(page.locator("[data-track]")).toHaveCount(0);
});

test("balance distinguishes paired grid flows, simultaneous main battery directions and export correction", async ({
  page,
}) => {
  await page.evaluate(() => {
    window.plan.attributes.grid_baseline_w = 20;
    const slots = window.plan.attributes.consumption_forecast;
    for (const slot of slots)
      Object.assign(slot, { battery_charge_wh: 0, battery_discharge_wh: 0 });
    Object.assign(slots[0], {
      battery_charge_wh: 100,
      battery_discharge_wh: 25,
      grid_export_wh: 3.6,
      grid_export_adjustment_wh: -3.6,
      feedin_wh: 0,
    });
    Object.assign(slots[1], {
      battery_discharge_wh: 75,
      grid_export_wh: 8,
      grid_export_adjustment_wh: -2,
      feedin_wh: 5,
    });
    window.publish("balance", null);
  });
  const detail = page.locator("[data-slot]");
  const totals = page.locator(".bp-balance");
  const fact = (section, label) =>
    section.locator("dl > div").filter({ hasText: label });
  const readout = (key) => page.locator(`[data-track="${key}"] [data-readout]`);
  const maximum = (key) =>
    page.locator(`[data-track="${key}"] .bp-scale span`).first();
  await expect(maximum("imported")).toHaveText("360");
  await expect(maximum("exported")).toHaveText("360");
  await expect(readout("exported")).toHaveText("7.2 W");
  await expect(fact(detail, "Grid export")).toContainText("7.2 W · 3.6 Wh");
  await expect(fact(detail, "Main battery charging")).toContainText(
    "200 W · 100 Wh",
  );
  await expect(fact(detail, "Main battery discharging")).toContainText(
    "50 W · 25 Wh",
  );
  await expect(fact(totals, "Main battery charging")).toContainText("0.1 kWh");
  await expect(fact(totals, "Main battery discharging")).toContainText(
    "0.1 kWh",
  );
  await expect(fact(totals, "Grid export")).toContainText("0.012 kWh");
  await expect(detail).toContainText(
    "Higher power supply consumption reduces forecast grid export by 3.6 Wh.",
  );
  await expect(detail).toContainText(
    "This adjustment does not schedule grid export.",
  );
  await expect(
    page.getByRole("link", { name: /Grid charging order · B1/ }),
  ).toBeVisible();
  await expect(page.getByText(/Grid control baseline/)).toContainText(
    "Grid control baseline +20 W · Control uses this target. Planned grid import may be lower.",
  );

  const slider = page.getByRole("slider");
  await slider.press("ArrowRight");
  await slider.press("ArrowRight");
  await expect(detail).toContainText(
    "Higher power supply consumption reduces forecast grid export by 2 Wh.",
  );
  await expect(detail).toContainText("Planned advance export · 5 Wh");
  await expect(detail).not.toContainText(
    "This adjustment does not schedule grid export.",
  );
  await page.evaluate(() => {
    window.plan = structuredClone(window.plan);
    window.plan.attributes.grid_baseline_w = 0;
    window.plan.attributes.consumption_forecast.pop();
    window.publish("balance", null);
  });
  for (const flow of [
    "Grid import",
    "Grid export",
    "Main battery charging",
    "Main battery discharging",
  ])
    await expect(fact(totals, flow)).toContainText("—");
  await expect(page.getByText(/Grid control baseline/)).toHaveCount(0);
});

test("German planning and overview fit narrow layouts and keep their absolute minimum and selection", async ({
  page,
}) => {
  await page.evaluate(() => {
    window.hass.language = "de";
    window.publish("consumption");
  });
  for (const [width, zoom] of [
    [320, 1],
    [390, 1],
    [768, 2],
    [1920, 1],
  ]) {
    await page.setViewportSize({ width, height: 800 });
    await page.evaluate((zoom) => {
      document.documentElement.style.zoom = String(zoom);
    }, zoom);
    await expect(
      page.getByRole("link", { name: "Verbrauch & Solar" }),
    ).toHaveAttribute("aria-current", "page");
    expect(
      await page
        .locator("#host")
        .evaluate((node) => node.scrollWidth <= node.clientWidth + 1),
    ).toBe(true);
  }
  await page.evaluate((at) => window.publish("overview", at), at(30));
  await expect(page.locator("[data-track]")).toHaveCount(1);
  await expect(page.locator(".bp-summary")).toContainText(
    /Minimum 44 %.*02:00.*GMT\+1/,
  );
  await expect(
    page.getByRole("link", { name: /Planung öffnen/ }),
  ).toHaveAttribute(
    "href",
    "/battery-manager/plan?at=" + at(30) + "&window=24",
  );
  await expect(page.getByRole("button", { name: "7 Tage" })).toHaveCount(0);
  await page.evaluate(() => window.view.destroy());
  await expect(page.locator(".bm-plan")).toHaveCount(0);
});

test("SoC tracks follow a mid-slot battery boundary and end without a fictitious reading", async ({
  page,
}) => {
  await page.evaluate((start) => {
    const stamp = (m) => new Date(start + m * 60000).toISOString();
    window.plan.attributes.battery_power_forecast = [
      { start: stamp(0), end: stamp(17), charge_w: 0, discharge_w: 4.52 },
      { start: stamp(17), end: stamp(120), charge_w: 0, discharge_w: 36.08 },
    ];
    window.view.update(
      window.hass,
      window.site,
      "soc",
      start,
      window.plan,
      "entire",
    );
  }, start);
  const readout = (name) =>
    page.locator(`[data-track="${name}"] [data-readout]`);
  await expect(readout("discharge_w")).toHaveText(/4[.,]52 W/);
  await expect(readout("charge_w")).toHaveText("0 W");
  const slider = page.getByRole("slider");
  await slider.press("ArrowRight");
  await slider.press("ArrowRight");
  await expect(slider).toHaveAttribute("aria-valuenow", String(at(17)));
  await expect(readout("discharge_w")).toHaveText(/36[.,]08 W/);
  await slider.press("End");
  await expect(readout("discharge_w")).toHaveText("—");
});
