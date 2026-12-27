import { expect, test } from "@playwright/test";

const idle = {
  entry_id: "battery-system",
  storage_id: "main",
  name: "House battery",
  kind: "main",
  status: "idle",
  reason: null,
  active: false,
  soc: 41,
  max_soc: 90,
  power_w: null,
  charged_wh: null,
  limit_w: 2000,
  tariff: "spot",
};

const start = "2027-10-31T00:30:00.000Z";
const midpoint = "2027-10-31T01:00:00.000Z";
const end = "2027-10-31T01:30:00.000Z";
const plan = {
  ...idle,
  start,
  end,
  status: "blocked",
  reason: "measurements",
  target_soc: 75,
  planned_start: midpoint,
  planned_end: null,
  need_wh: 500,
  remaining_wh: 250,
  cost_eur: null,
  prices: [
    { start, end: midpoint, eur_per_mwh: 75 },
    { start: midpoint, end, eur_per_mwh: -10 },
  ],
  intervals: [{ start: midpoint, end, power_w: 600, eur_per_mwh: -10 }],
};

async function mount(page, kind) {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
  await page.evaluate((kind) => {
    window.card?.remove();
    window.mount(kind, {});
    window.grids = [];
  }, kind);
}

async function publish(page, storages, language) {
  await page.evaluate(
    ({ storages, language }) => {
      window.card.hass = {
        ...window.card._hass,
        language: language ?? window.card._hass.language,
        states: Object.fromEntries(
          storages.map((storage) => [
            `sensor.custom_${storage.storage_id}`,
            { state: storage.status, attributes: { grid_charge: storage } },
          ]),
        ),
      };
    },
    { storages, language },
  );
}

async function fakeService(page, response) {
  await page.evaluate((response) => {
    window.card.hass = {
      ...window.card._hass,
      callWS: async (request) => {
        window.grids.push(request);
        if (window.gridError) throw new Error(window.gridError);
        return { response: { ...response, ...request.service_data } };
      },
    };
  }, response);
}

const calls = (page) => page.evaluate(() => window.grids);

test("grid charge cards filter renamed live sensors independently of forecast publication", async ({
  page,
}) => {
  const battery = {
    ...idle,
    storage_id: "B1",
    name: "Single battery",
    kind: "load",
  };
  const member = {
    ...idle,
    storage_id: "B2",
    name: "Cascade battery",
    kind: "cascade",
  };
  for (const [kind, names] of [
    ["forecast", [idle.name, battery.name, member.name]],
    ["loads", [battery.name]],
    ["cascade", [member.name]],
  ]) {
    await mount(page, kind);
    await expect(
      page.getByRole("heading", { name: "Grid charging" }),
    ).toHaveCount(0);
    await publish(page, [battery, member, idle]);
    await expect(page.locator(".grid-charge h3")).toHaveText(names);
    await publish(page, [
      battery,
      member,
      { ...idle, status: "charging", soc: 54 },
    ]);
    if (kind === "forecast") {
      const main = page.locator(".grid-charge-storage").first();
      await expect(main.locator(".grid-charge-condition")).toHaveText(
        "Charging",
      );
      await expect(main.locator(".grid-charge-soc-label")).toContainText(
        "54 %",
      );
    }
    await publish(page, []);
    await expect(
      page.getByRole("heading", { name: "Grid charging" }),
    ).toHaveCount(0);
  }
});

test("grid charge preview distinguishes scheduled prices and energy from live readings before submitting a DST window", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 800 });
  await mount(page, "forecast");
  await page.locator("#host").evaluate((host) => {
    host.style.width = "100%";
  });
  await publish(page, [idle], "de");
  await fakeService(page, plan);
  await page.getByRole("button", { name: "Ladeziel festlegen" }).focus();
  await page.keyboard.press("Enter");
  const target = page.getByRole("spinbutton", { name: "Ladeziel (%)" });
  await expect(target).toBeFocused();
  await target.fill("75");
  await publish(page, [{ ...idle, soc: 43, charged_wh: 120, power_w: 85 }]);
  await expect(target).toBeFocused();
  await expect(target).toHaveValue("75");
  await expect(page.locator(".grid-charge-reading")).toContainText("0,12 kWh");
  await page.getByLabel("Startmodus").selectOption("window");
  await page
    .getByLabel("Beginn des Zeitfensters", { exact: true })
    .fill("2027-03-28T02:30");
  await page
    .getByLabel("Ende des Zeitfensters", { exact: true })
    .fill("2027-03-28T03:30");
  const preview = page.getByRole("button", { name: "Vorschau", exact: true });
  await preview.click();
  await expect(page.getByRole("alert")).toContainText(
    "existiert in dieser Zeitzone nicht",
  );
  expect(await calls(page)).toEqual([]);
  await page
    .getByLabel("Beginn des Zeitfensters", { exact: true })
    .fill("2027-10-31T02:30");
  await page
    .getByLabel("Ende des Zeitfensters", { exact: true })
    .fill("2027-10-31T02:30");
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("doppelten Ortszeit");
  await page
    .getByLabel("Beginn des Zeitfensters · Auftreten wählen")
    .selectOption("0");
  await page
    .getByLabel("Ende des Zeitfensters · Auftreten wählen")
    .selectOption("1");
  await page.getByLabel("Günstigste verfügbare Intervalle bevorzugen").check();
  await preview.click();
  const response = page.locator(".grid-charge-preview");
  await expect(response).toContainText("Aktuelle Messwerte fehlen");
  await expect(response).toContainText(
    "erreicht das Ziel in diesem Zeitfenster nicht",
  );
  await expect(response).toContainText("0,25 kWh");
  await expect(response).toContainText("Geschätzte KostenUnbekannt");
  await expect(response.locator(".grid-charge-price-line")).toHaveCount(2);
  await expect(response.locator(".grid-charge-time-band")).toHaveCount(1);
  await response.locator("summary", { hasText: "Bezugspreis" }).click();
  await expect(response.getByText("75 €/MWh")).toBeVisible();
  expect(
    await page.locator("#host").evaluate((host) => host.scrollWidth),
  ).toBeLessThanOrEqual(330);
  await page.getByRole("button", { name: "Ladung beauftragen" }).click();
  await expect(page.getByText("Ladeauftrag angenommen.")).toBeVisible();
  const request = {
    type: "call_service",
    domain: "battery_manager",
    service: "start_grid_charge",
    service_data: {
      entry_id: "battery-system",
      storage_id: "main",
      target_soc: 75,
      optimize: true,
      start,
      end,
    },
    return_response: true,
  };
  expect(await calls(page)).toEqual([
    { ...request, service_data: { ...request.service_data, preview: true } },
    request,
  ]);
});

test("grid charge edits, retries a service error and cancels a single live request", async ({
  page,
}) => {
  await mount(page, "loads");
  const active = {
    ...plan,
    storage_id: "B1",
    kind: "load",
    active: true,
    reason: null,
    status: "scheduled",
  };
  const identity = { entry_id: active.entry_id, storage_id: active.storage_id };
  await publish(page, [active]);
  await fakeService(page, active);
  await page.getByRole("button", { name: "Edit request" }).click();
  await expect(page.getByLabel("Window start", { exact: true })).toHaveValue(
    "2027-10-31T02:30",
  );
  await page.getByLabel("Start mode").selectOption("now");
  await expect(
    page.getByLabel("Prefer the cheapest available intervals"),
  ).toHaveCount(0);
  await page.getByRole("spinbutton", { name: "Target charge (%)" }).fill("80");
  await page.evaluate(() => {
    window.gridError = "<denied>";
  });
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("alert")).toContainText("<denied>");
  await expect(
    page.getByRole("spinbutton", { name: "Target charge (%)" }),
  ).toHaveValue("80");
  await page.evaluate(() => {
    window.gridError = null;
  });
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Charging request updated.")).toBeVisible();
  await expect(page.locator(".grid-charge-condition")).toHaveText("Scheduled");
  await page.getByRole("button", { name: "Cancel request" }).click();
  await expect(page.getByText("Cancellation accepted.")).toBeVisible();
  await publish(page, [{ ...active, active: false, status: "cancelled" }]);
  await expect(page.locator(".grid-charge-condition")).toHaveText("Cancelled");
  expect(
    (await calls(page)).map(({ service, service_data }) => [
      service,
      service_data,
    ]),
  ).toEqual([
    ["update_grid_charge", { ...identity, target_soc: 80, optimize: false }],
    ["update_grid_charge", { ...identity, target_soc: 80, optimize: false }],
    ["cancel_grid_charge", identity],
  ]);
});

test("grid charge adds the main storage schedule to the SOC forecast time axis", async ({
  page,
}) => {
  await mount(page, "forecast");
  await page.evaluate(
    ({ start, end }) => {
      window.publishGridSchedule = (storage) => {
        const hass = window.card._hass;
        window.card.hass = {
          ...hass,
          states: {
            "sensor.plan": hass.states["sensor.plan"],
            "sensor.grid_live": { attributes: { grid_charge: storage } },
          },
        };
      };
      const hass = window.card._hass;
      window.card.hass = {
        ...hass,
        states: {
          "sensor.plan": {
            ...hass.states["sensor.plan"],
            attributes: {
              forecast: [
                { t: start, soc: 41 },
                { t: end, soc: 38 },
              ],
            },
          },
        },
      };
    },
    { start, end },
  );
  const chart = page.locator("svg#chart");
  const count = chart.locator("[data-grid-charge-lane]");
  const curve = chart.locator("[data-soc-curve]");
  const original = await curve.getAttribute("points");
  await expect(count).toHaveCount(0);
  const active = {
    ...plan,
    active: true,
    intervals: [
      { start: "2027-10-31T00:15:00Z", end: midpoint, power_w: 600 },
      {
        start: "2027-10-31T01:15:00Z",
        end: "2027-10-31T02:00:00Z",
        power_w: 400,
      },
    ],
  };
  await page.evaluate((active) => window.publishGridSchedule(active), active);
  await expect(count).toHaveCount(2);
  await expect(chart).toHaveAccessibleName(/Planned grid charging/);
  await expect(curve).toHaveAttribute("points", original);
  const [first, second] = await count.evaluateAll((rects) =>
    rects.map((rect) => ({
      x: +rect.getAttribute("x"),
      width: +rect.getAttribute("width"),
    })),
  );
  const overlay = chart.locator("#hover-target");
  const plotX = Number(await overlay.getAttribute("x"));
  const plotWidth = Number(await overlay.getAttribute("width"));
  expect(first.x).toBe(plotX);
  expect(first.width).toBeCloseTo(plotWidth / 2, 1);
  expect(second.x + second.width).toBeCloseTo(plotX + plotWidth, 1);
  expect(second.width).toBeCloseTo(plotWidth / 4, 1);
  await chart.focus();
  await page.keyboard.press("Home");
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  const readout = page.locator("#readout");
  await expect(readout).toContainText("Planned grid charging: 400 W");
  await expect(readout).not.toContainText("%");
  await page.evaluate(
    (active) =>
      window.publishGridSchedule({ ...active, storage_id: "B1", kind: "load" }),
    active,
  );
  await expect(count).toHaveCount(0);
  await expect(curve).toHaveAttribute("points", original);
});
