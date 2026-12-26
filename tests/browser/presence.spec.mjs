import { expect, test } from "@playwright/test";

const forecast = {
  consumption_forecast: [
    { t: "2026-09-26T08:00:00Z", ac_w: 100 },
    { t: "2026-09-26T09:00:00Z", ac_w: 150 },
  ],
};

test.beforeEach(async ({ page }) => {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
});

test("consumption card presents localized presence diagnostics", async ({
  page,
}) => {
  await page.evaluate(
    (attributes) => {
      window.mount("consumption", attributes);
      window.card.hass = { ...window.card._hass, language: "de" };
    },
    {
      ...forecast,
      consumption_profile: {
        presence: {
          state: "vacation",
          mode: "auto",
          source: "manual",
          since: "2026-09-26T08:00:00Z",
          duration: 12.5,
          reason: "long_absence",
          active: ["binary_sensor.front_door", "binary_sensor.hall"],
          ignored: ["binary_sensor.pet_room<em>"],
        },
      },
    },
  );
  const presence = page.locator(".presence-details");
  await presence.locator("summary").click();
  await expect(presence.locator("summary")).toHaveText("Anwesenheit · Urlaub");
  await expect(presence.locator("dd")).toHaveText([
    "Automatisch",
    "Manuell",
    /26\.09\.2026.*10:00/,
    "12,5 min",
    "Abwesenheit hat die Urlaubsgrenze erreicht",
    "binary_sensor.front_door, binary_sensor.hall",
    "binary_sensor.pet_room<em>",
  ]);
  await expect(presence.locator("em")).toHaveCount(0);
});

test("consumption card accepts forecasts without presence data", async ({
  page,
}) => {
  await page.evaluate(
    (attributes) => window.mount("consumption", attributes),
    forecast,
  );
  await expect(page.locator("svg#chart")).toBeVisible();
  await expect(page.locator(".presence-details")).toHaveCount(0);
});

test("consumption card shows live presence from the diagnostic entity without a plan", async ({
  page,
}) => {
  await page.evaluate(() => {
    window.mount("consumption", {});
    window.card.hass = {
      ...window.card._hass,
      states: {
        "sensor.plan": {
          state: "unavailable",
          attributes: { presence_entity: "sensor.presence" },
        },
        "sensor.presence": {
          state: "away",
          attributes: { presence: { state: "away" } },
        },
      },
    };
  });

  await expect(page.locator("svg#chart")).toHaveCount(0);
  await expect(page.locator(".presence-details summary")).toHaveText(
    "Presence · Away",
  );
});

test("consumption card updates live presence separately from the retained forecast", async ({
  page,
}) => {
  await page.evaluate((attributes) => {
    window.mount("consumption", {
      ...attributes,
      consumption_profile: { presence: { state: "vacation" } },
    });
  }, forecast);
  const presence = page.locator(".presence-details summary");
  await expect(presence).toHaveText("Presence · Vacation");

  await page.evaluate(() => {
    window.card.hass = {
      ...window.card._hass,
      states: {
        "sensor.plan": {
          state: "unavailable",
          attributes: { presence_entity: "sensor.presence" },
        },
        "sensor.presence": {
          state: "visit",
          attributes: { presence: { state: "visit" } },
        },
      },
    };
  });
  await expect(page.locator("svg#chart")).toBeVisible();
  await expect(presence).toHaveText("Presence · Possible brief visit");

  await page.evaluate(() => {
    window.card.hass = {
      ...window.card._hass,
      states: {
        ...window.card._hass.states,
        "sensor.presence": {
          state: "home",
          attributes: { presence: { state: "home" } },
        },
      },
    };
  });
  await expect(presence).toHaveText("Presence · Home");

  await page.evaluate(() => {
    window.card.hass = {
      ...window.card._hass,
      states: { "sensor.plan": window.card._hass.states["sensor.plan"] },
    };
  });
  await expect(page.locator("svg#chart")).toBeVisible();
  await expect(presence).toHaveCount(0);
});
