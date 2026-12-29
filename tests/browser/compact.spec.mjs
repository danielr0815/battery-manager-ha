import { expect, test } from "@playwright/test";

test.use({ hasTouch: true });

async function setup(page) {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
  await page.evaluate(() => {
    const at = (n) => new Date(Date.now() + n * 3600000).toISOString();
    const device = (kind, id, name, entities, extra = {}) => ({
      kind,
      id,
      name,
      entities,
      ...extra,
    });
    const states = {
      "sensor.plan": {
        entity_id: "sensor.plan",
        state: "87",
        attributes: {
          quality_entry_id: "plant",
          quality_entity: "sensor.health",
          planning_status_entity: "sensor.planning",
          presence_entity: "sensor.presence",
          forecast: [
            { t: at(0), soc: 51 },
            { t: at(1), soc: 44 },
            { t: at(2), soc: 48 },
          ],
          consumption_forecast: [
            {
              t: at(0),
              duration_h: 0.5,
              ac_w: 500,
              loads_w: 50,
              dc24_w: 20,
              dc48_w: 30,
            },
          ],
          consumption_profile: { learned_duration_fraction: 0.75 },
          loads: [
            {
              load_id: "single",
              name: "Pool",
              active: true,
              planning_power_w: 140,
              schedule: [{ start: at(1), end: at(1.5) }],
            },
          ],
        },
      },
      "sensor.actual": {
        state: "63",
        attributes: { unit_of_measurement: "%" },
      },
      "sensor.health": {
        state: "99",
        attributes: { entry_id: "plant", planning: { status: "valid" } },
      },
      "sensor.planning": { state: "valid", attributes: { entry_id: "plant" } },
      "sensor.presence": {
        state: "vacation",
        attributes: { entry_id: "plant", presence: { handover: "waiting" } },
      },
      "sensor.power": {
        state: "0.18",
        attributes: { unit_of_measurement: "kW" },
      },
      "sensor.phase": { state: "recovering", attributes: {} },
      "sensor.first": { state: "32", attributes: { unit_of_measurement: "%" } },
      "sensor.second": {
        state: "70",
        attributes: { unit_of_measurement: "%" },
      },
      "sensor.appliance": {
        state: "running",
        attributes: {
          entry_id: "plant",
          appliance_id: "washer/1",
          revision: 1,
        },
      },
      "sensor.program": { state: "Eco <img>", attributes: {} },
      "sensor.remaining": {
        state: "22",
        attributes: { unit_of_measurement: "min" },
      },
    };
    window.inventory = {
      entry_id: "plant",
      version: "0.87.0",
      devices: [
        device("main", "main", "Home", {
          forecast: "sensor.plan",
          soc: "sensor.actual",
          quality: "sensor.health",
          planning: "sensor.planning",
          presence: "sensor.presence",
        }),
        device("load", "single", "Pool", { power: "sensor.power" }),
        device(
          "cascade",
          "chain",
          "Utility",
          { phase: "sensor.phase" },
          { members: ["one", "two"] },
        ),
        device("storage", "one", "B1", { soc: "sensor.first" }),
        device("storage", "two", "B2", { soc: "sensor.second" }),
        device(
          "appliance",
          "washer/1",
          "Laundry",
          {
            status: "sensor.appliance",
            program: "sensor.program",
            remaining: "sensor.remaining",
          },
          { details: true },
        ),
      ],
    };
    window.calls = [];
    window.connection = new EventTarget();
    window.hass = {
      connection: window.connection,
      language: "en",
      user: { id: "a", is_admin: true },
      config: { time_zone: "Europe/Berlin" },
      states,
      callWS: async (request) => {
        window.calls.push(request);
        if (request.type === "battery_manager/inventory")
          return window.inventory;
        return new Promise((resolve) => {
          window.finishAdvice = resolve;
        });
      },
    };
    window.addCard = (kind, config = {}) => {
      const card = document.createElement(`battery-manager-${kind}-card`);
      card.hass = window.hass;
      card.setConfig(
        kind === "appliances"
          ? { entry_id: "plant", ...config }
          : { entity: "sensor.plan", ...config },
      );
      document.getElementById("host").append(card);
      return card;
    };
    window.publish = (updates) => {
      window.hass = {
        ...window.hass,
        states: { ...window.hass.states, ...updates },
      };
      for (const card of document.getElementById("host").children)
        card.hass = window.hass;
    };
    document.getElementById("host").style.width = "min(100%, 320px)";
    document.getElementById("host").style.height = "auto";
  });
}

test("all five compact defaults link to their section without full reports or HA writes", async ({
  page,
}) => {
  await setup(page);
  await page.evaluate(() => {
    for (const kind of [
      "forecast",
      "consumption",
      "loads",
      "cascade",
      "appliances",
    ])
      window.addCard(kind);
  });
  const links = page.getByRole("link");
  await expect(links).toHaveCount(5);
  for (const [kind, path, values] of [
    [
      "forecast",
      "plan?window=48",
      ["SOC 63 %", "Expected minimum 44 %", "Selected period", "Pool"],
    ],
    ["consumption", "plan/consumption", ["600 W", "75 %"]],
    ["loads", "devices/loads", ["1 / 1 scheduled now", "180 W", "Pool"]],
    ["cascade", "devices/cascades", ["B1 32 %", "B2 70 %", "recharge pending"]],
    ["appliances", "devices/appliances", ["1 running", "Eco <img>", "22 min"]],
  ]) {
    const link = page.locator(`[data-compact="${kind}"]`);
    await expect(link).toHaveAttribute("href", `/battery-manager/${path}`);
    for (const value of values) await expect(link).toContainText(value);
    await expect(link).toContainText("Vacation handover");
  }
  await expect(page.locator("details,button,img")).toHaveCount(0);
  await expect(page.locator("polyline")).toHaveCount(1);
  await expect(page.locator("#host")).toHaveJSProperty("scrollWidth", 320);
  const first = links.first();
  await first.focus();
  await page.evaluate(() => {
    window.savedLink = document
      .querySelector("battery-manager-forecast-card")
      .shadowRoot.querySelector("a");
    window.publish({ "sensor.unrelated": { state: "update" } });
  });
  expect(await first.evaluate((el) => el === window.savedLink)).toBe(true);
  await page.evaluate(() =>
    window.publish({
      "sensor.actual": {
        state: "54",
        attributes: { unit_of_measurement: "%" },
      },
    }),
  );
  await expect(first).toContainText("SOC 54 %");
  await expect(first).toBeFocused();
  await first.press("Enter");
  await expect(page).toHaveURL(/\/battery-manager\/plan\?window=48$/);
  expect(await page.evaluate(() => window.calls)).toEqual([
    { type: "battery_manager/inventory" },
  ]);
});

test("compact forecast opens the same custom period and keeps it through planning navigation", async ({
  page,
}) => {
  await setup(page);
  await page.evaluate(() => {
    const attributes = window.hass.states["sensor.plan"].attributes;
    const start = Date.parse(attributes.forecast[0].t);
    attributes.forecast = [0, 20, 30, 48, 72].map((hours, i) => ({
      t: new Date(start + hours * 3600000).toISOString(),
      soc: [61, 58, 46, 40, 35][i],
    }));
    window.addCard("forecast", { hours: 31.5 });
  });
  const compact = page.locator('[data-compact="forecast"]');
  await expect(compact).toContainText("Expected minimum 46 %");
  const period = await compact.getByText(/^Selected period/).textContent();
  await compact.click();
  await expect(page).toHaveURL(/\/battery-manager\/plan\?window=31.5$/);
  await page.evaluate(() => {
    window.inventory.features = {};
    const panel = document.createElement("battery-manager-panel");
    document.body.replaceChildren(panel);
    panel.hass = window.hass;
  });
  const windowLabel = page.locator("[data-plan-range]");
  const customRange = page.getByRole("button", { name: "31.5 h" });
  const minimum = page.locator(".bp-summary");
  await expect(windowLabel).toHaveText(
    period.replace("Selected period", "Time range"),
  );
  await expect(customRange).toHaveAttribute("aria-pressed", "true");
  await expect(minimum).toContainText("Minimum 46 %");
  await page.getByRole("link", { name: "Balance", exact: true }).click();
  await expect(page).toHaveURL(/\/plan\/balance\?at=\d+(\.\d+)?&window=31.5$/);
  await expect(customRange).toHaveAttribute("aria-pressed", "true");
  await expect(minimum).toContainText("Minimum 46 %");
  await page.getByRole("button", { name: "24 h" }).click();
  await expect(page).toHaveURL(/\/plan\/balance\?.*window=24$/);
  await expect(minimum).toContainText("Minimum 58 %");
  await page.getByRole("link", { name: "Planning", exact: true }).click();
  await expect(page).toHaveURL(/\/plan\?.*window=24$/);
  await expect(page.getByRole("button", { name: "24 h" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

test("compact fallback retains live readings and drops recommendations on invalidation and user change", async ({
  page,
}) => {
  await setup(page);
  await page.evaluate(() => {
    window.addCard("forecast");
    window.addCard("appliances", { appliance_ids: ["washer/1"] });
    window.publish({
      "sensor.appliance": {
        state: "idle",
        attributes: {
          entry_id: "plant",
          appliance_id: "washer/1",
          revision: 2,
          recommendation: { allowed: true },
        },
      },
    });
  });
  const link = page.locator('[data-compact="appliances"]');
  await expect(link).toHaveAttribute(
    "href",
    "/battery-manager/devices/item/washer%2F1",
  );
  await page.waitForFunction(() => window.finishAdvice);
  await page.evaluate(() =>
    window.finishAdvice({
      entry_id: "plant",
      revision: 2,
      appliances: [
        {
          id: "washer/1",
          revision: 2,
          status: "idle",
          recommendation: { allowed: true },
        },
      ],
    }),
  );
  await expect(link).toContainText("Start recommended");
  await page.evaluate(() =>
    window.publish({
      "sensor.planning": {
        state: "expired",
        attributes: { entry_id: "plant" },
      },
    }),
  );
  await expect(link).not.toContainText("Start recommended");
  await expect(link).toContainText("Expired");
  await expect(page.locator("polyline")).toHaveCount(0);
  await expect(page.locator('[data-compact="forecast"]')).toContainText(
    "SOC 63 %",
  );
  await page.evaluate(() => {
    window.publish({
      "sensor.planning": { state: "valid", attributes: { entry_id: "plant" } },
    });
    window.inventory = { ...window.inventory, devices: [] };
    window.hass = { ...window.hass, user: { id: "b", is_admin: false } };
    window.publish({});
    window.finishAdvice({
      entry_id: "plant",
      revision: 2,
      appliances: [
        {
          id: "washer/1",
          revision: 2,
          status: "idle",
          recommendation: { allowed: true },
        },
      ],
    });
  });
  await expect(link).not.toContainText("Start recommended");
  await expect(page.locator('[data-compact="forecast"]')).not.toContainText(
    "63 %",
  );
});

test("compact and full card views switch in place and the editors preserve user choices", async ({
  page,
}) => {
  await setup(page);
  await page.evaluate(() => {
    window.hass.language = "de";
    window.subject = window.addCard("forecast", { title: "Eigener Name" });
  });
  const compact = page.getByRole("link");
  await expect(compact).toContainText("Eigener Name");
  await expect(compact).toContainText("Erwartetes Minimum");
  await page.evaluate(() =>
    window.subject.setConfig({ entity: "sensor.plan", view: "full" }),
  );
  await expect(page.locator("svg#chart")).toHaveCount(1);
  await expect(page.locator("details.quality-details")).toHaveCount(1);
  await expect(compact).toHaveCount(0);
  await page.evaluate(() =>
    window.subject.setConfig({ entity: "sensor.plan", view: "compact" }),
  );
  await expect(compact).toContainText("SOC 63 %");
  await expect(page.locator("details.quality-details")).toHaveCount(0);
  const views = await page.evaluate(() =>
    ["forecast", "loads", "cascade", "consumption"].map((kind) => {
      const form = customElements
        .get(`battery-manager-${kind}-card`)
        .getConfigForm();
      const field = form.schema.find((row) => row.name === "view");
      return [
        field.default,
        ...field.selector.select.options.map((o) => o.value),
      ];
    }),
  );
  expect(views).toEqual(Array(4).fill(["compact", "compact", "full"]));
  await page.evaluate(() => {
    const editor = document.createElement(
      "battery-manager-appliances-card-editor",
    );
    editor.setConfig({
      entry_id: "plant",
      appliance_ids: ["washer/1"],
      title: "Waschen",
    });
    editor.hass = {
      language: "de",
      callWS: async () => ({ entries: [], appliances: [] }),
    };
    editor.addEventListener(
      "config-changed",
      (event) => (window.choice = event.detail.config),
    );
    document.getElementById("host").append(editor);
  });
  await page.getByLabel("Kartenansicht").selectOption("full");
  expect(await page.evaluate(() => window.choice)).toEqual({
    type: "custom:battery-manager-appliances-card",
    view: "full",
    entry_id: "plant",
    appliance_ids: ["washer/1"],
    title: "Waschen",
  });
});

test("compact cards follow a renamed SOC role and navigate with touch without scanning other states", async ({
  page,
}) => {
  await setup(page);
  await page.evaluate(() => {
    window.addCard("forecast");
  });
  const link = page.getByRole("link");
  await expect(link).toContainText("SOC 63 %");
  await page.evaluate(() => {
    const inventory = structuredClone(window.inventory);
    inventory.devices[0].entities.soc = "sensor.renamed";
    window.inventory = inventory;
    const states = new Proxy(
      {
        ...window.hass.states,
        "sensor.renamed": {
          state: "31",
          attributes: { unit_of_measurement: "%" },
        },
      },
      {
        ownKeys() {
          throw new Error("Unrelated state scan");
        },
      },
    );
    window.hass = { ...window.hass, states };
    document.querySelector("battery-manager-forecast-card").hass = window.hass;
    window.connection.dispatchEvent(new Event("ready"));
  });
  await expect(link).toContainText("SOC 31 %");
  await expect(link).not.toContainText("63 %");
  await link.tap();
  await expect(page).toHaveURL(/\/battery-manager\/plan\?window=48$/);
  expect(
    await page.evaluate(() => window.calls.map((request) => request.type)),
  ).toEqual(["battery_manager/inventory", "battery_manager/inventory"]);
});

test("full cards and editor discard old sessions, delayed history and revoked sources without a sensor change", async ({
  page,
}) => {
  await setup(page);
  await page.evaluate(() => {
    window.pending = [];
    window.monitor = (connection) => {
      connection.subscribeMessage = async (changed) => {
        window.recheck = changed;
        return () => {};
      };
      return connection;
    };
    window.monitor(window.connection);
    window.detail = (name) => ({
      entry_id: "plant",
      revision: 1,
      appliances: [
        {
          id: "washer/1",
          name,
          learning: { history: [{ program: "Private history" }] },
        },
      ],
    });
    window.hass.callWS = async (request) => {
      if (request.type === "battery_manager/inventory")
        return structuredClone(window.inventory);
      if (!request.entry_id)
        return { entries: [{ entry_id: "plant", title: "Private site" }] };
      return new Promise((resolve, reject) =>
        window.pending.push({ resolve, reject }),
      );
    };
    window.full = window.addCard("appliances", {
      view: "full",
      appliance_ids: ["washer/1"],
    });
    window.addCard("forecast", { view: "full" });
    window.addCard("forecast");
    window.updateSession = (changes) => {
      window.hass = { ...window.hass, ...changes };
      window.publish({});
    };
  });
  const reply = async (name) => {
    await page.waitForFunction(() => window.pending.length > 0);
    await page.evaluate(
      (name) => window.pending.shift().resolve(window.detail(name)),
      name,
    );
  };
  const full = page.locator("battery-manager-appliances-card");
  const compact = page.locator('[data-compact="forecast"]');
  await reply("First account");
  await expect(full).toContainText("Private history");
  await expect(compact).toContainText("Vacation handover");
  await expect(page.locator("[data-quality-handover]")).toHaveCount(2);
  await expect(page.locator("svg#chart")).toHaveCount(1);
  await page.evaluate(() => window.full._refresh());
  await page.waitForFunction(() => window.pending.length === 1);
  await page.evaluate(() =>
    window.updateSession({ user: { id: "b", is_admin: true } }),
  );
  await expect(full).not.toContainText("First account");
  await page.waitForFunction(() => window.pending.length === 2);
  await page.evaluate(() =>
    window.pending.pop().resolve(window.detail("Second account")),
  );
  await reply("Old request");
  await expect(full).toContainText("Second account");
  await expect(full).not.toContainText("Old request");
  await page.evaluate(() =>
    window.updateSession({ user: { id: "b", is_admin: false } }),
  );
  await expect(full).not.toContainText("Private history");
  await reply("Changed role");
  await expect(full).toContainText("Changed role");
  await page.evaluate(() =>
    window.updateSession({ connection: window.monitor(new EventTarget()) }),
  );
  await expect(full).not.toContainText("Changed role");
  await reply("New connection");
  await expect(full).toContainText("New connection");
  for (const code of ["not_loaded", "not_found", "unauthorized"]) {
    await page.evaluate(() => window.full._refresh());
    await page.waitForFunction(() => window.pending.length === 1);
    await page.evaluate(
      (code) => window.pending.shift().reject({ code }),
      code,
    );
    await expect(full).not.toContainText("Private history");
    await expect(full).not.toContainText("last received data");
    await full.getByRole("button", { name: "Retry" }).click();
    await reply("Recovered");
    await expect(full).toContainText("Recovered");
  }
  await page.evaluate(() => {
    const editor = document.createElement(
      "battery-manager-appliances-card-editor",
    );
    editor.setConfig({ entry_id: "plant" });
    editor.hass = window.hass;
    document.getElementById("host").append(editor);
  });
  await reply("Private editor name");
  const editor = page.locator("battery-manager-appliances-card-editor");
  await expect(editor).toContainText("Private editor name");
  await page.evaluate(() => {
    window.inventory.devices.find((d) => d.kind === "appliance").details =
      false;
    const main = window.inventory.devices[0].entities;
    delete main.presence;
    delete main.quality;
    window.recheck();
  });
  await expect(full).not.toContainText("Private history");
  await expect(editor).not.toContainText("Private editor name");
  await expect(compact).not.toContainText("Vacation handover");
  await expect(page.locator("[data-quality-handover]")).toHaveCount(0);
  await page.evaluate(() => {
    delete window.inventory.devices[0].entities.forecast;
    window.recheck();
  });
  await expect(page.locator("svg#chart")).toHaveCount(0);
  await expect(compact).not.toContainText("Expected minimum");
});
