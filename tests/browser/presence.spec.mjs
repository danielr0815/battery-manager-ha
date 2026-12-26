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

test("linked live evidence overrides an available stale plan and retains the chart, disclosure and keyboard focus", async ({
  page,
}) => {
  await page.evaluate((attrs) => {
    window.mount("consumption", {
      ...attrs,
      presence_entity: "sensor.live",
      consumption_profile: { presence: { state: "vacation" } },
    });
    window.publishPresence = (presence) => {
      const hass = window.card._hass;
      window.card.hass = {
        ...hass,
        language: "de",
        states: {
          ...hass.states,
          "sensor.live": { state: presence.state, attributes: { presence } },
        },
      };
    };
    window.publishPresence({
      state: "home",
      mode: "observe",
      source: "manual",
      profile: "vacation",
      reason: "no_departure",
      sensors: [
        {
          entity_id: "binary_sensor.pet",
          name: "Tierzimmer",
          level: "support",
          state: "on",
          reason: "support",
        },
      ],
    });
  }, forecast);
  const summary = page.locator(".presence-details summary");
  await summary.press("Enter");
  await expect(page.locator(".presence-context")).toContainText(
    "Urlaub manuell aktiv. Die Erkennung beobachtet nur.",
  );
  await expect(page.locator(".presence-details")).toContainText(
    "Noch keine Abreise erkannt",
  );
  await expect(page.locator(".sensor-evidence")).toContainText(
    "Tierzimmer · Unterstützend · Ein · Bestätigt allein keine Anwesenheit",
  );
  await page.evaluate(() => {
    window.beforeChart = window.card.shadowRoot.querySelector("#chart");
    window.publishPresence({
      state: "visit",
      mode: "auto",
      source: "off",
      profile: "regular",
      blocked: true,
      reason: "visit",
      visit_at: "2026-09-26T08:00:00Z",
      next_at: "2026-09-26T08:15:00Z",
      next_action: "return",
      sensors: [
        {
          entity_id: "binary_sensor.hall",
          name: "Hausflur",
          level: "normal",
          state: "on",
          reason: "waiting",
          remaining_s: 90,
        },
        {
          entity_id: "binary_sensor.missing",
          name: "Büro",
          level: "high",
          state: "unavailable",
          reason: "missing",
        },
      ],
    });
  });
  await expect(summary).toBeFocused();
  await expect(page.locator(".presence-details")).toHaveAttribute("open", "");
  await expect(page.locator(".presence-context")).toContainText("gesperrt");
  await expect(page.locator(".presence-next")).toContainText(
    /Besuchsbeginn.*10:00.*Rückkehr prüfen.*10:15/,
  );
  await expect(page.locator(".sensor-evidence")).toContainText(
    "90 s verbleibend",
  );
  await expect(page.locator(".sensor-evidence")).toContainText(
    "Büro · Hoch · Nicht verfügbar · Kein verwertbares Signal",
  );
  expect(
    await page.evaluate(
      () =>
        window.beforeChart === window.card.shadowRoot.querySelector("#chart"),
    ),
  ).toBe(true);
  await page.evaluate(() =>
    window.publishPresence({
      state: "home",
      source: "off",
      profile: "regular",
      mode: "auto",
      reason: "returned",
      blocked: false,
    }),
  );
  await expect(page.locator(".presence-context")).not.toContainText("gesperrt");
  await expect(page.locator(".presence-details")).toContainText(
    "Rückkehr bestätigt",
  );
});
