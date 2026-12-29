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
        await window.gridPause;
        if (window.gridError) throw new Error(window.gridError);
        return { response: { ...response, ...request.service_data } };
      },
    };
  }, response);
}

const calls = (page) => page.evaluate(() => window.grids);
const disclosure = (page) => page.locator("[data-grid-charge] > details");
const summary = (page) => disclosure(page).locator(":scope > summary");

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
    await expect(summary(page)).toBeHidden();
    await publish(page, [battery, member, idle]);
    await expect(summary(page)).toHaveText("Grid charging");
    const storages = page
      .getByRole("heading", { level: 3 })
      .and(page.locator(".grid-charge-name"));
    await expect(storages).toHaveCount(0);
    await summary(page).press("Enter");
    await expect(page.locator(".grid-charge h3")).toHaveText(names);
    await expect(storages).toHaveCount(names.length);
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
    await page
      .getByRole("button", { name: "Set charge target" })
      .first()
      .click();
    const target = page.getByRole("spinbutton", { name: "Target charge (%)" });
    await target.fill("82");
    await summary(page).focus();
    const extra = {
      ...battery,
      storage_id: "extra",
      kind: kind === "cascade" ? "cascade" : "load",
    };
    await publish(page, [battery, member, idle, extra]);
    await expect(storages).toHaveCount(names.length + 1);
    await expect(summary(page)).toBeFocused();
    await expect(target).toHaveValue("82");
    await summary(page).press("Space");
    await publish(page, [battery, member, idle]);
    await expect(storages).toHaveCount(0);
    await summary(page).click();
    await expect(target).toHaveValue("82");
    await publish(page, []);
    await expect(summary(page)).toBeHidden();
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
  const opened = "2027-10-30T01:30:23.456Z";
  await page.clock.setFixedTime(new Date(opened));
  const main = { ...idle, max_soc: 95, max_target_soc: 100 };
  await publish(
    page,
    [{ ...main, target_soc: 100, start, end, optimize: true }],
    "de",
  );
  await fakeService(page, plan);
  await expect(summary(page)).toHaveText("Netzladung");
  await summary(page).click();
  await page.getByRole("button", { name: "Ladeziel festlegen" }).focus();
  await page.keyboard.press("Enter");
  const target = page.getByRole("spinbutton", { name: "Ladeziel (%)" });
  await expect(target).toBeFocused();
  await expect(target).toHaveValue("95");
  await expect(target).toHaveAttribute("max", "100");
  await expect(page.locator(".grid-charge-soc-label")).toContainText(
    "Maximum 100 %",
  );
  const timing = page.getByLabel("Startmodus");
  const windowStart = page.getByLabel("Beginn des Zeitfensters", {
    exact: true,
  });
  const windowEnd = page.getByLabel("Ende des Zeitfensters", { exact: true });
  const optimize = page.getByLabel(
    "Günstigste verfügbare Intervalle bevorzugen",
  );
  await expect(timing).toHaveValue("window");
  await expect(windowStart).toHaveValue("2027-10-30T03:30");
  await expect(windowEnd).toHaveValue("2027-10-31T02:30");
  await expect(
    page.getByLabel("Ende des Zeitfensters · Auftreten wählen"),
  ).toHaveValue("1");
  await expect(optimize).not.toBeChecked();
  await timing.selectOption("now");
  await expect(windowStart).toHaveCount(0);
  await timing.selectOption("window");
  await target.fill("97.5");
  const live = { ...main, soc: 43, charged_wh: 120, power_w: 85 };
  await page.clock.setFixedTime(new Date("2027-10-30T01:35:23.456Z"));
  await publish(page, [live]);
  await expect(target).toBeFocused();
  await expect(target).toHaveValue("97.5");
  await expect(windowStart).toHaveValue("2027-10-30T03:30");
  await expect(windowEnd).toHaveValue("2027-10-31T02:30");
  await expect(page.locator(".grid-charge-reading")).toContainText("0,12 kWh");
  const preview = page.getByRole("button", { name: "Vorschau", exact: true });
  await preview.click();
  const response = page.locator(".grid-charge-preview");
  await expect(response).toBeVisible();
  const [defaultRequest] = await calls(page);
  expect(defaultRequest.service_data).toEqual({
    entry_id: main.entry_id,
    storage_id: main.storage_id,
    target_soc: 97.5,
    optimize: false,
    start: opened,
    end: "2027-10-31T01:30:23.456Z",
    preview: true,
  });
  await windowStart.fill("2027-03-28T02:30");
  await windowEnd.fill("2027-03-28T03:30");
  await preview.click();
  await expect(page.getByRole("alert")).toContainText(
    "existiert in dieser Zeitzone nicht",
  );
  expect(await calls(page)).toEqual([defaultRequest]);
  await windowStart.fill("2027-10-31T02:30");
  await windowEnd.fill("2027-10-31T02:30");
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("doppelten Ortszeit");
  await page
    .getByLabel("Beginn des Zeitfensters · Auftreten wählen")
    .selectOption("0");
  await page
    .getByLabel("Ende des Zeitfensters · Auftreten wählen")
    .selectOption("1");
  await optimize.check();
  await preview.click();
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
  await page.evaluate(() => {
    window.gridPause = new Promise((resolve) => {
      window.resumeGridService = resolve;
    });
  });
  await preview.click();
  await expect(preview).toHaveAttribute("aria-disabled", "true");
  await publish(page, [{ ...live, max_target_soc: undefined }]);
  await expect(target).toHaveAttribute("max", "95");
  await expect(target).toHaveValue("97.5");
  await expect(response).toHaveCount(0);
  await page.evaluate(() => window.resumeGridService());
  await expect(preview).toBeEnabled();
  await expect(response).toHaveCount(0);
  await preview.click();
  await expect(page.getByRole("alert")).toContainText("zulässigen Bereich");
  expect(await calls(page)).toHaveLength(3);
  await publish(page, [live]);
  await expect(target).toHaveAttribute("max", "100");
  await expect(target).toHaveValue("97.5");
  await page.getByRole("button", { name: "Ladung beauftragen" }).click();
  await expect(page.getByText("Ladeauftrag angenommen.")).toBeVisible();
  const request = {
    type: "call_service",
    domain: "battery_manager",
    service: "start_grid_charge",
    service_data: {
      entry_id: "battery-system",
      storage_id: "main",
      target_soc: 97.5,
      optimize: true,
      start,
      end,
    },
    return_response: true,
  };
  expect(await calls(page)).toEqual([
    defaultRequest,
    { ...request, service_data: { ...request.service_data, preview: true } },
    { ...request, service_data: { ...request.service_data, preview: true } },
    request,
  ]);
  const activeStart = "2027-10-31T00:30:40+00:00";
  const activeEnd = "2027-10-31T01:30:25+00:00";
  await publish(page, [
    {
      ...live,
      active: true,
      status: "scheduled",
      target_soc: 97.5,
      start: activeStart,
      end: activeEnd,
    },
  ]);
  await page.getByRole("button", { name: "Auftrag ändern" }).click();
  await expect(target).toHaveValue("97.5");
  await target.fill("100");
  await page.getByRole("button", { name: "Änderungen speichern" }).click();
  await expect(page.getByText("Ladeauftrag geändert.")).toBeVisible();
  expect((await calls(page)).at(-1)).toMatchObject({
    service: "update_grid_charge",
    service_data: { target_soc: 100, start: activeStart, end: activeEnd },
  });
});

test("grid charge labels sleeping storage estimates in status and preview until live SOC returns", async ({
  page,
}) => {
  const cachedAt = "2027-10-31T01:30:00Z";
  const sleeping = {
    ...plan,
    storage_id: "B1",
    kind: "load",
    active: true,
    status: "waiting_device",
    reason: null,
    soc: null,
    cached_soc: 56.8,
    cached_soc_at: cachedAt,
  };
  for (const [language, labels] of Object.entries({
    en: {
      edit: "Edit request",
      preview: "Preview",
      estimate: "Estimated plan · Last reported charge 56.8 %",
      time: /10\/31\/2027.*2:30 AM GMT\+1/,
      unknown: "Time unknown",
      hint: "Charging starts only after the battery reports its current charge level.",
      live: "State of charge 61.2 %",
    },
    de: {
      edit: "Auftrag ändern",
      preview: "Vorschau",
      estimate: "Geschätzter Plan · Zuletzt gemeldeter Ladezustand 56,8 %",
      time: /31\.10\.2027.*02:30 GMT\+1/,
      unknown: "Messzeit unbekannt",
      hint: "Die Ladung startet erst, wenn der Speicher seinen aktuellen Ladestand meldet.",
      live: "Ladezustand 61,2 %",
    },
  })) {
    await mount(page, "loads");
    await publish(page, [sleeping], language);
    await fakeService(page, sleeping);
    await summary(page).click();

    const readings = page.locator("[data-grid-readings]");
    const currentEstimate = page.locator(
      "[data-grid-plan] [data-grid-estimate]",
    );
    const preview = page.locator(".grid-charge-preview");
    const previewEstimate = preview.locator("[data-grid-estimate]");
    await expect(readings.locator(".grid-charge-fill")).toHaveCount(0);
    await expect(readings).not.toContainText(/56[.,]8/);
    await page.getByRole("button", { name: labels.edit }).click();
    const target = page.locator(".grid-charge-editor input[name=target]");
    await target.fill("82");
    const previewButton = page.getByRole("button", {
      name: labels.preview,
      exact: true,
    });
    await previewButton.click();
    for (const estimate of [currentEstimate, previewEstimate]) {
      await expect(estimate).toContainText(labels.estimate);
      await expect(estimate.locator("time")).toHaveText(labels.time);
      await expect(estimate.locator("time")).toHaveAttribute(
        "datetime",
        "2027-10-31T01:30:00.000Z",
      );
      await expect(estimate).toContainText(labels.hint);
    }

    const legacy = { ...sleeping, cached_soc_at: null };
    await publish(page, [legacy]);
    await expect(currentEstimate).toContainText(labels.unknown);
    await expect(currentEstimate.locator("time")).toHaveCount(0);
    await expect(preview).toHaveCount(0);

    await page.evaluate(() => {
      window.gridPause = new Promise((resolve) => {
        window.resumeGridService = resolve;
      });
    });
    await previewButton.click();
    await expect(previewButton).toHaveAttribute("aria-disabled", "true");
    await publish(page, [
      { ...legacy, status: "charging", soc: 61.2, cached_soc: undefined },
    ]);
    await expect(currentEstimate).toHaveCount(0);
    await expect(readings).toContainText(labels.live);
    await expect(readings.locator(".grid-charge-fill")).toHaveAttribute(
      "style",
      "width:61.2%",
    );
    await page.evaluate(() => window.resumeGridService());
    await expect(previewButton).toBeEnabled();
    await expect(preview).toHaveCount(0);
    await expect(target).toHaveValue("82");
  }
});

test("inactive grid charge keeps the last reported SOC and time apart from live readings", async ({
  page,
}) => {
  await mount(page, "loads");
  const sleeping = {
    ...idle,
    storage_id: "B1",
    kind: "load",
    soc: null,
    cached_soc: 56.8,
    cached_soc_at: "2027-10-31T01:30:00Z",
  };
  await publish(page, [sleeping], "de");
  await summary(page).click();
  await page.getByRole("button", { name: "Ladeziel festlegen" }).click();
  const target = page.locator(".grid-charge-editor input[name=target]");
  await target.fill("82");

  const readings = page.locator("[data-grid-readings]");
  const last = readings.locator("[data-grid-last-soc]");
  await expect(last).toContainText("Zuletzt gemeldeter Ladezustand 56,8 %");
  await expect(last.locator("time")).toHaveText(/31\.10\.2027.*02:30 GMT\+1/);
  await expect(readings.locator(".grid-charge-fill")).toHaveCount(0);
  await expect(page.locator("[data-grid-estimate]")).toHaveCount(0);
  expect(await calls(page)).toEqual([]);

  const finished = { ...sleeping, status: "completed", cached_soc: 60 };
  await publish(page, [finished]);
  await expect(last).toContainText("60 %");
  await publish(page, [{ ...finished, cached_soc_at: "2027-10-31T02:30:00Z" }]);
  await expect(last.locator("time")).toHaveAttribute(
    "datetime",
    "2027-10-31T02:30:00.000Z",
  );
  await expect(readings.locator(".grid-charge-fill")).toHaveCount(0);

  await publish(page, [{ ...finished, soc: 61.2 }]);
  await expect(last).toHaveCount(0);
  await expect(readings.locator(".grid-charge-fill")).toHaveAttribute(
    "style",
    "width:61.2%",
  );
  await expect(target).toHaveValue("82");
  expect(await calls(page)).toEqual([]);
});

test("grid charge edits, retries a service error and cancels a single live request", async ({
  page,
}) => {
  await mount(page, "loads");
  const active = {
    ...plan,
    storage_id: "B1",
    kind: "load",
    max_target_soc: 90,
    active: true,
    reason: null,
    status: "scheduled",
  };
  const identity = { entry_id: active.entry_id, storage_id: active.storage_id };
  await publish(page, [active]);
  await fakeService(page, active);
  await summary(page).click();
  await page.getByRole("button", { name: "Edit request" }).click();
  await expect(
    page.getByRole("spinbutton", { name: "Target charge (%)" }),
  ).toHaveAttribute("max", "90");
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
  await expect(disclosure(page)).not.toHaveAttribute("open");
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
