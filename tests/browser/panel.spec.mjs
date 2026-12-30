import { test, expect } from "@playwright/test";

test.use({ hasTouch: true });
async function open(page, path = "", minimal = false) {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
  await page.evaluate(
    ({ path, minimal }) => {
      history.replaceState(null, "", "/battery-manager" + path);
      document.body.style.cssText = "margin:0;padding:0;height:100dvh";
      const panel = document.createElement("battery-manager-panel");
      document.body.replaceChildren(panel);
      const main = {
        id: "main",
        name: "Hauptspeicher",
        kind: "main",
        entities: {
          soc: "sensor.soc",
          forecast: "sensor.plan",
          power: "sensor.power",
          grid: "sensor.net",
          house: "sensor.house",
          pv: "sensor.pv",
          vacation: "switch.vacation",
          inverter: "binary_sensor.inverter",
        },
        controls: ["vacation"],
      };
      const devices = [main];
      if (!minimal)
        devices.push(
          {
            id: "B",
            name: "Kaskade B",
            kind: "cascade",
            entities: { phase: "sensor.phase" },
            members: ["1", "2"],
            terminal: "load",
            path_complete: true,
          },
          {
            id: "1",
            name: "B1",
            kind: "storage",
            entities: { soc: "sensor.b1" },
          },
          {
            id: "2",
            name: "B2",
            kind: "storage",
            entities: { grid_charge: "sensor.order" },
          },
          {
            id: "load",
            name: "Entfeuchter",
            kind: "load",
            entities: { input: "switch.plug" },
          },
        );
      window.inventory = {
        devices,
        entry_id: "home",
        features: { grid_charge: !minimal },
      };
      const states = {};
      const add = (entity_id, value, unit, attrs = {}) =>
        (states[entity_id] = {
          entity_id,
          state: String(value),
          last_updated: new Date().toISOString(),
          attributes: { unit_of_measurement: unit, ...attrs },
        });
      const now = Date.now();
      const iso = (hours) => new Date(now + hours * 3600000).toISOString();
      add("sensor.plan", 60, "%", {
        forecast: Array.from({ length: 49 }, (_, i) => ({
          t: iso(i),
          soc: i < 8 ? 62 - i * 3 : i < 16 ? 38 + (i - 8) * 6 : 86 - (i - 16),
        })),
        daily: [
          {
            date: new Intl.DateTimeFormat("sv-SE", {
              timeZone: "Europe/Berlin",
            }).format(now),
            grid_import_kwh: 1.2,
            loads_kwh: 3.26,
            planned_feedin_kwh: 0.1,
            lost_surplus_kwh: 0.72,
          },
        ],
        switching_schedule: [
          { start: iso(0), end: iso(8), inverter_on: true },
          { start: iso(8), end: iso(18), inverter_on: false },
        ],
      });
      add("sensor.soc", 62, "%");
      add("sensor.power", -300, "W");
      add("sensor.house", 740, "W");
      add("sensor.net", 20, "W");
      add("sensor.pv", 420, "W");
      add("sensor.b1", 78, "%");
      add("sensor.phase", "idle");
      add("binary_sensor.inverter", "on");
      add("switch.vacation", "off", null, { friendly_name: "Urlaubsmodus" });
      add("sensor.order", "waiting_device", null, {
        grid_charge: {
          entry_id: "home",
          kind: "cascade",
          storage_id: "2",
          name: "B2",
          limit_w: 3000,
          target_soc: 85,
          max_soc: 95,
          max_target_soc: 100,
          status: "waiting_device",
          active: true,
          tariff: "spot",
          planned_start: iso(3),
          planned_end: iso(5),
          start: iso(1),
          end: iso(8),
          soc: null,
          cached_soc: 44,
          cached_soc_at: iso(-2),
        },
      });
      window.calls = [];
      window.panel = panel;
      window.site = {
        language: "de",
        config: { time_zone: "Europe/Berlin" },
        user: { id: "a", is_admin: true },
        states,
        connection: {
          subscribeMessage: async (callback) => {
            window.refresh = callback;
            return () => {};
          },
        },
        callWS: async (msg) => {
          if (msg.type === "battery_manager/inventory")
            return structuredClone(window.inventory);
          window.calls.push(msg);
        },
        callService: async (...data) => {
          window.calls.push(data);
        },
      };
      window.publish = (id, change) => {
        states[id] = { ...states[id], ...change };
        panel.hass = { ...window.site };
      };
      panel.hass = window.site;
    },
    { path, minimal },
  );
  await expect(page.locator("#nav")).toContainText("Übersicht");
}

test("overview uses measured SOC, hides absent functions and retains a renamed or removed device", async ({
  page,
}) => {
  await open(page, "", true);
  await expect(page.locator(".store")).toHaveCount(1);
  await expect(page.locator(".store strong")).toHaveText("62 %");
  await expect(page.locator(".wire")).toHaveCount(4);
  await expect(page.locator("#bottom")).toContainText("0,72 kWh");
  await expect(page.locator('#nav a[href$="/charge"]')).toHaveCount(0);
  await page.evaluate(async () => {
    window.inventory.devices[0].entities.soc = "sensor.replaced";
    window.inventory.devices[0].source_renamed = true;
    window.publish("sensor.replaced", {
      state: "26",
      attributes: { unit_of_measurement: "%" },
    });
    await window.refresh();
  });
  await expect(page.locator(".store strong")).toHaveText("26 %");
  await expect(page.locator("#alerts")).toContainText("Quelle umbenannt");
  await expect(page.locator("#top")).toContainText(
    "Wechselrichter · Empfehlung",
  );
  await page.evaluate(() => {
    const a = window.site.states["sensor.plan"].attributes;
    window.publish("sensor.plan", {
      attributes: {
        ...a,
        source_health: [
          {
            entity_id: "sensor.net",
            status: "stale",
            reported_at: window.site.states["sensor.net"].last_updated,
          },
        ],
      },
    });
  });
  await expect(page.locator(".wire.grid")).toHaveCount(0);
  await page.evaluate(() =>
    window.publish("sensor.plan", { state: "unavailable", attributes: {} }),
  );
  await expect(page.locator(".wire.grid")).toHaveCount(0);
  await page.evaluate(() =>
    window.publish("sensor.net", {
      state: "32",
      last_updated: new Date().toISOString(),
    }),
  );
  await expect(page.locator(".wire.grid")).toHaveCount(1);
  await expect(page.locator("#top")).not.toContainText("Wechselrichter");
  await expect(page.locator(".store strong")).toHaveText("26 %");
  await page.locator(".store").focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/devices\/item\/main$/);
  await page.evaluate(async () => {
    window.inventory.devices = [
      { id: "A", kind: "storage", name: "Speicher A", entities: {} },
    ];
    await window.refresh();
  });
  await expect(page.locator("#top")).toContainText(
    "Gerät nicht mehr verfügbar",
  );
  await expect(page.locator(".device")).toHaveText(/Speicher A/);
  await expect(page.locator("#content")).not.toContainText("26 %");
});

test("charging B2 through B1 keeps its draft and focus through live updates and a lost plan", async ({
  page,
}) => {
  await open(page);
  await page.locator('.store[href$="/2"]').tap();
  await expect(page.locator(".chain")).toContainText(
    /B1.*Durchleitung geplant.*B2.*85 %/s,
  );
  await expect(page.locator("#top")).toContainText("Letzter Stand");
  await page.locator('a.jump[href$="/charge/2"]').click();
  const target = page.locator('input[name="target"]');
  await target.fill("99");
  await page.evaluate(() => {
    window.publish("sensor.plan", { state: "unavailable" });
    window.publish("sensor.net", { state: "2750" });
    const job = window.site.states["sensor.order"].attributes.grid_charge;
    window.publish("sensor.order", {
      attributes: { grid_charge: { ...job, soc: 45 } },
    });
  });
  await expect(target).toHaveValue("99");
  await expect(target).toBeFocused();
  await expect(page.locator(".budget")).toContainText("250 W");
  await expect(page.locator("#alerts")).toContainText("Kein gültiger Plan");
  expect(await page.evaluate(() => window.calls)).toEqual([]);
  await page.evaluate(() => {
    window.inventory.devices[0].controls = [];
    window.site.user = { id: "a", is_admin: false };
    window.panel.hass = window.site;
  });
  await expect(page.locator("#top")).toContainText("Nur Administratoren");
  await expect(
    page.locator("#config a,[data-grid-action],input[name=target]"),
  ).toHaveCount(0);
  await page.locator('#nav>a[href$="/operations"]').click();
  await expect(page.locator("[data-command]")).toHaveCount(0);
});

test("switch requests wait for actual feedback and require confirmation before dispatch", async ({
  page,
}) => {
  await open(page, "/operations");
  const button = page.getByRole("switch", { name: /Urlaubsmodus/ });
  await expect(button).not.toBeChecked();
  page.once("dialog", (dialog) => dialog.dismiss());
  await button.click();
  expect(await page.evaluate(() => window.calls)).toEqual([]);
  page.once("dialog", (dialog) => dialog.accept());
  await button.click();
  await expect(button).toBeDisabled();
  await expect(button).not.toBeChecked();
  await expect(page.locator(".action")).toContainText(
    "Warte auf Zustandsmeldung",
  );
  expect(await page.evaluate(() => window.calls)).toEqual([
    ["switch", "turn_on", { entity_id: "switch.vacation" }],
  ]);
  await page.evaluate(() => window.publish("switch.vacation", { state: "on" }));
  await expect(button).toBeEnabled();
  await expect(button).toBeChecked();
  await expect(page.locator("#alerts")).toContainText("Urlaubsmodus aktiv");
});

test("adaptive panel stays navigable with keyboard and touch across themes, widths and zoom", async ({
  page,
}) => {
  await open(page);
  for (const [width, zoom, language] of [
    [320, 1, "de"],
    [390, 1, "en"],
    [768, 2, "de"],
    [1200, 1, "en"],
    [1920, 1, "de"],
  ]) {
    await page.setViewportSize({ width, height: 1000 });
    await page.evaluate(
      ({ zoom, language }) => {
        document.body.style.zoom = String(zoom);
        document.body.style.colorScheme = language === "de" ? "light" : "dark";
        window.panel.hass = { ...window.site, language };
      },
      { zoom, language },
    );
    for (const path of ["", "plan", "devices", "charge", "operations"]) {
      const nav = page.locator("#nav");
      const href = "/battery-manager" + (path ? "/" + path : "");
      const top = nav.locator(`:scope>a[href="${href}"]`);
      if (await top.isVisible()) await top.tap();
      else {
        await nav.locator("summary").tap();
        await nav.locator(`.more a[href="${href}"]`).tap();
      }
      await expect(page).toHaveURL((url) => url.pathname === href);
      if (path === "plan")
        await expect(
          page.locator('.bm-plan a[href*="/balance"]'),
        ).toBeVisible();
      const bounds = await page
        .locator("battery-manager-panel")
        .evaluate((p) => [p.scrollWidth, p.clientWidth]);
      expect(bounds[0], href + " width " + width).toBeLessThanOrEqual(
        bounds[1] + 1,
      );
    }
  }
});

test("device search preserves equal names and identity while the registry changes", async ({
  page,
}) => {
  await open(page, "/devices");
  await page.evaluate(async () => {
    for (let i = 0; i < 80; i++)
      window.inventory.devices.push({
        id: "pump" + i,
        kind: "load",
        name: "Pumpe",
        entities: {},
      });
    await window.refresh();
  });
  const input = page.getByRole("searchbox");
  await input.fill("Pumpe");
  await expect(page.locator(".device")).toHaveCount(80);
  await page.evaluate(() => window.publish("sensor.soc", { state: "37" }));
  await expect(input).toBeFocused();
  await input.fill("pump79");
  await expect(page.locator(".device")).toHaveCount(1);
  await page.locator(".device").click();
  await expect(page.locator("#top")).toContainText("pump79");
  await page.goBack();
  await expect(input).toHaveValue("pump79");
});

test("duplicate storage names show a bounded path before submitting and export cannot inflate the import margin", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 680 });
  await open(page, "/charge/2");
  await page.evaluate(async () => {
    const [, , first, second] = window.inventory.devices;
    first.name = second.name = "Fossibot";
    const job = window.site.states["sensor.order"].attributes.grid_charge;
    first.entities.grid_charge = "sensor.first";
    window.publish("sensor.first", {
      state: "idle",
      attributes: {
        grid_charge: {
          ...job,
          name: "Fossibot",
          storage_id: "1",
          active: false,
          status: "idle",
        },
      },
    });
    window.publish("sensor.pv", {
      attributes: { grid_charge: { ...job, storage_id: "not-an-order" } },
    });
    window.publish("sensor.order", {
      attributes: {
        grid_charge: {
          ...job,
          name: "Fossibot",
          active: false,
          status: "idle",
        },
      },
    });
    window.publish("sensor.net", { state: "-500" });
    await window.refresh();
  });
  await expect(page.locator(".grid-charge-name")).toHaveText([
    "Fossibot · 1",
    "Fossibot · 2",
  ]);
  await expect(page.locator("form [data-grid-context]")).toContainText(
    "Ladeweg über Fossibot · 1 · Ziel · Fossibot · 2",
  );
  const margin = page.locator(".budget strong").last();
  await expect(margin).toHaveText("3.000 W");
  await page.evaluate(() =>
    window.publish("sensor.net", { state: "unavailable" }),
  );
  await expect(margin).toHaveText("—");
  await page.evaluate(async () => {
    window.inventory.devices[1].path_complete = false;
    await window.refresh();
  });
  await expect(page.locator("form [data-grid-context]")).not.toContainText(
    "Fossibot · 1",
  );
  await page.evaluate(() => {
    history.pushState(null, "", "/battery-manager/devices/item/2");
    window.dispatchEvent(new Event("location-changed"));
  });
  await page.locator("#extra summary").first().click();
  await expect(page.locator("#extra .grid-charge-name")).toHaveText([
    "Fossibot · 1",
    "Fossibot · 2",
  ]);
  expect(await page.evaluate(() => window.calls)).toEqual([]);
});

test("rejected and unconfirmed cascade activations unlock safely without retrying", async ({
  page,
}) => {
  await page.clock.install();
  await open(page, "/operations");
  await page.evaluate(async () => {
    const cascade = window.inventory.devices[1];
    window.inventory.devices.push({
      ...cascade,
      id: "other",
      members: [],
      terminal: null,
    });
    cascade.entities = { automation: "switch.chain" };
    cascade.controls = ["automation"];
    window.publish("switch.chain", {
      entity_id: "switch.chain",
      state: "off",
      attributes: { friendly_name: "Automatik" },
    });
    await window.refresh();
  });
  const button = page
    .locator(".action")
    .filter({ hasText: "Automatik" })
    .getByRole("switch");
  const questions = [];
  page.on("dialog", (dialog) => {
    questions.push(dialog.message());
    return dialog.accept();
  });
  await button.click();
  expect(questions[0]).toContain("Kaskade B · B");
  await page.evaluate(() =>
    window.publish("switch.chain", {
      attributes: {
        friendly_name: "Automatik",
        activation_blocked_reason: "actors_not_off",
      },
    }),
  );
  await expect(
    page.locator(".action").filter({ hasText: "Automatik" }),
  ).toContainText("Aktivierung abgelehnt");
  await expect(button).toBeEnabled();
  await page.evaluate(() =>
    window.publish("switch.chain", {
      attributes: { friendly_name: "Automatik" },
    }),
  );
  await button.click();
  await expect(button).toBeDisabled();
  await page.clock.fastForward(30000);
  await expect(button).toBeEnabled();
  await expect(
    page.locator(".action").filter({ hasText: "Automatik" }),
  ).toContainText("Keine Bestätigung");
  expect(await page.evaluate(() => window.calls.length)).toBe(2);
});

test("late auxiliary cascade intervals remain linked and a removed last charging target returns to all devices", async ({
  page,
}) => {
  await open(page, "/devices");
  await page.getByRole("searchbox").fill("B2");
  await page.evaluate(() => {
    const a = window.site.states["sensor.plan"].attributes;
    const iso = (h) =>
      new Date(Date.parse(a.forecast[0].t) + h * 3600000).toISOString();
    const block = {
      start: iso(53),
      end: iso(53.25),
      root_input_wh: 0,
      terminal_energy_wh: 45,
      sources: ["aux"],
    };
    window.publish("sensor.plan", {
      attributes: {
        ...a,
        forecast: [...a.forecast, { t: iso(60), soc: 30 }],
        cascades: [
          {
            cascade_id: "B",
            name: "Kaskade B",
            planned_aux_energy_kwh: 0.045,
            schedule: [],
            chart_schedule: [block],
          },
        ],
      },
    });
    history.pushState(
      null,
      "",
      "/battery-manager/plan?at=" + Date.parse(block.start),
    );
    window.dispatchEvent(new Event("location-changed"));
  });
  await expect(page.locator('[data-window="entire"]')).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await expect(page.locator(".bp-lanes")).toContainText(
    "Endlast aus Speicher · 45 Wh",
  );
  await page.locator('.bp-lanes a[href*="/devices/item/B"]').click();
  await expect(page.locator(".chain")).toContainText("B2");
  await page.locator('.chain a[href$="/2"]').click();
  await page.locator('a.jump[href$="/charge/2"]').click();
  await page.evaluate(async () => {
    window.inventory.features.grid_charge = false;
    delete window.inventory.devices[3].entities.grid_charge;
    await window.refresh();
  });
  await expect(page.locator("#top")).toContainText(
    "Netzladung nicht mehr verfügbar",
  );
  await expect(page.getByRole("searchbox")).toHaveValue("");
  await expect(page.locator(".device")).toHaveCount(5);
});

test("overview shows net AC demand and separate PSU input without duplicate idle warnings", async ({
  page,
}) => {
  await open(page, "", true);
  await page.evaluate(async () => {
    const roles = window.inventory.devices[0].entities;
    delete roles.house;
    delete roles.pv;
    Object.assign(roles, {
      pv_generation: "sensor.pv",
      ac_grid: "sensor.net",
      ac_input: "sensor.in",
      ac_output: "sensor.out",
      psu24: "sensor.psu",
    });
    window.inventory.devices.push({
      kind: "storage",
      id: "one",
      name: "Storage",
      entities: {},
    });
    for (const [id, value] of [
      ["in", 100],
      ["out", 270],
      ["psu", 38],
    ]) {
      const entity_id = "sensor." + id;
      window.publish(entity_id, {
        ...window.site.states["sensor.net"],
        entity_id,
        state: String(value),
      });
    }
    const attributes = window.site.states["sensor.plan"].attributes;
    window.publish("sensor.plan", {
      attributes: {
        ...attributes,
        loads: [
          {
            load_id: "one",
            name: "Storage",
            active: false,
            input_control: { input_on: false },
            execution: {
              phase: "idle",
              confirmation_pending: true,
              actor_requests: {},
            },
          },
        ],
      },
    });
    await window.refresh();
  });
  const diagram = page.locator(".energy");
  await expect(diagram).toContainText("420 W");
  await expect(diagram).toContainText("Aus Netz und Wechselrichter berechnet");
  await expect(diagram.locator(".meter.house strong")).toHaveText("190 W");
  await expect(diagram.locator(".meter.house")).toContainText("AC-Restlast");
  await expect(diagram.locator(".wire.house")).toHaveCount(0);
  await expect(diagram).toContainText("24 V · AC-Aufnahme · 38 W");
  await expect(diagram).not.toContainText("DC-Abgabe");
  await expect(page.locator("#alerts")).not.toContainText(/bestätigung/i);
  await page.evaluate(() => {
    const a = window.site.states["sensor.plan"].attributes;
    const load = a.loads[0];
    window.publish("sensor.plan", {
      attributes: {
        ...a,
        loads: [
          {
            ...load,
            execution: { ...load.execution, actor_requests: { input: true } },
          },
        ],
      },
    });
  });
  await expect(page.locator("#alerts")).toHaveText(
    "Storage · Gerätebestätigung ausstehend · HA prüft die Rückmeldung automatisch. Bleibt sie aus, Erreichbarkeit und Schaltzustand prüfen.",
  );
  await expect(page.locator("#alerts a.fault")).toHaveAttribute(
    "href",
    "/battery-manager/devices/item/one",
  );
});

test("storage wake requires an eligible individual path, permission and confirmation, and waits for telemetry", async ({
  page,
}) => {
  await open(page);
  await page.evaluate(async () => {
    window.inventory.devices.find((d) => d.kind === "cascade").members = ["1"];
    window.site.services = { battery_manager: { refresh_storage_soc: {} } };
    const job = window.site.states["sensor.order"].attributes.grid_charge;
    Object.assign(job, {
      kind: "load",
      active: false,
      status: "idle",
      soc_refresh_available: true,
      soc_refresh_timeout_s: 120,
      soc_refresh_min_runtime_min: 5,
    });
    window.site.user = { id: "a", is_admin: false };
    await window.refresh();
  });
  const button = page.getByRole("button", { name: /B2 · Kurz wecken/ });
  await expect(button).toHaveCount(0);
  await page.evaluate(() => {
    window.site.user = { id: "a", is_admin: true };
    window.publish("sensor.order", {});
  });
  await expect(button).toBeVisible();
  page.once("dialog", (dialog) => dialog.dismiss());
  await button.click();
  expect(await page.evaluate(() => window.calls)).toEqual([]);
  const question = page.waitForEvent("dialog");
  const click = button.click();
  const dialog = await question;
  expect(dialog.message()).toContain("120 s");
  expect(dialog.message()).toContain("5 min");
  expect(dialog.message()).toContain("kein Ladeauftrag");
  await dialog.accept();
  await click;
  await expect(button).toBeDisabled();
  expect(await page.evaluate(() => window.calls)).toEqual([
    [
      "battery_manager",
      "refresh_storage_soc",
      { entry_id: "home", storage_id: "2" },
    ],
  ]);
  await page.evaluate(() => {
    const job = window.site.states["sensor.order"].attributes.grid_charge;
    window.publish("sensor.order", {
      attributes: {
        grid_charge: {
          ...job,
          soc_refresh_available: false,
          soc_refresh_pending: true,
        },
      },
    });
  });
  await expect(button).toHaveCount(0);
  await expect(page.locator(".soc-refresh")).toContainText("neue Messung");
  await page.evaluate(() => {
    const job = window.site.states["sensor.order"].attributes.grid_charge;
    window.publish("sensor.order", {
      attributes: {
        grid_charge: { ...job, soc: 51, soc_refresh_reason: "cleanup" },
      },
    });
  });
  await expect(page.locator(".soc-refresh")).toContainText("5 min");
  await expect(button).toHaveCount(0);
  await page.evaluate(() => {
    const job = window.site.states["sensor.order"].attributes.grid_charge;
    window.publish("sensor.order", {
      attributes: {
        grid_charge: { ...job, soc_refresh_pending: false, soc: 51 },
      },
    });
  });
  await expect(page.locator(".soc-refresh")).toHaveCount(0);
});

test("an open balance expires at HA midnight without waiting for another plan or meter event", async ({
  page,
}) => {
  await page.clock.install({ time: new Date("2026-10-25T22:58:00Z") });
  await open(page, "/plan/balance", true);
  await expect(page.locator(".today-balance")).toBeVisible();
  await page.clock.runFor(121000);
  await expect(page.locator(".today-balance")).toHaveCount(0);
  await expect(page.locator(".bp-days")).toContainText("0,72 kWh");
});
