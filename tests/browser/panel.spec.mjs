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
          ac_house: "sensor.house",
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

test("grid charging margin requires measured grid power", async ({ page }) => {
  await open(page, "/charge/2");
  const power = page.locator(".budget strong");
  await expect(power).toHaveText(["3.000 W", "20 W", "2.980 W"]);
  await page.evaluate(() => {
    const last_changed = new Date(Date.now() - 181_000).toISOString();
    window.publish("sensor.net", { state: "unavailable", last_changed });
  });
  await expect(power).toHaveText(["3.000 W", "—", "—"]);
  await page.evaluate(async () => {
    const roles = window.inventory.devices[0].entities;
    delete roles.grid;
    roles.grid_import = "sensor.import";
    roles.grid_export = "sensor.export";
    const net = window.site.states["sensor.net"];
    window.publish(roles.grid_import, { ...net, entity_id: roles.grid_import });
    window.publish(roles.grid_export, {
      ...net,
      entity_id: roles.grid_export,
      state: "0",
    });
    await window.refresh();
  });
  await expect(power).toHaveText(["3.000 W", "—", "—"]);
  await page.evaluate(() => {
    window.publish("sensor.import", {
      state: "600",
      last_updated: new Date().toISOString(),
    });
  });
  await expect(power).toHaveText(["3.000 W", "600 W", "2.400 W"]);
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

test("overview shows total AC load and separate PSU input without duplicate idle warnings", async ({
  page,
}) => {
  await open(page, "", true);
  await page.evaluate(async () => {
    const roles = window.inventory.devices[0].entities;
    delete roles.ac_house;
    delete roles.pv;
    Object.assign(roles, {
      pv_generation: "sensor.pv",
      ac_pv: "sensor.pv",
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
  await expect(diagram.locator(".meter.house strong")).toHaveText("610 W");
  await expect(diagram.locator(".meter.house")).toContainText("AC-Last gesamt");
  await expect(diagram.locator(".meter.otherAc")).toContainText(
    "AC-Hausverbrauch",
  );
  await expect(diagram.locator(".wire.house[marker-start]")).toHaveCount(1);
  await expect(diagram.locator(".meter.psu24 strong")).toHaveText("AC 38 W");
  await expect(diagram.locator(".wire.dc24")).toHaveCount(0);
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
  await page.evaluate(async () => {
    const roles = window.inventory.devices[0].entities;
    delete roles.ac_pv;
    delete roles.ac_output;
    roles.house = "sensor.house";
    await window.refresh();
  });
  await expect(diagram.locator(".meter.house strong")).toHaveText("—");
  await expect(diagram).toContainText("Gesamtlastsensor");
  await expect(diagram.locator(".wire.house")).toHaveCount(0);
});

async function openCircuit(page) {
  await open(page, "", true);
  await page.evaluate(async () => {
    const main = window.inventory.devices[0];
    const ids = main.entities;
    delete ids.ac_house;
    Object.assign(ids, { ac_grid: ids.grid, quality: "sensor.quality" });
    main.supply = main.supply_feedback = ["psu24", "psu48", "dcdc"];
    main.psu_inputs_complete = main.supply_complete = true;
    const confirmed = (state) => ({
      state,
      status: "confirmed",
      reported_at: Date.now() / 1000,
    });
    window.publish(ids.quality, {
      entity_id: ids.quality,
      state: "95",
      attributes: {
        supply: {
          feedback: {
            psu24: confirmed(true),
            psu48: confirmed(true),
            dcdc: confirmed(false),
          },
        },
      },
    });
    for (const [role, value] of Object.entries({
      grid: 228,
      ac_input: 10,
      ac_output: 0,
      pv: 76,
      ac_pv: 0,
      power: 0,
      psu24: 47,
      psu48: 51,
      dc_exchange: -15,
      voltage48: 49.9,
      voltage24: 24.3,
    })) {
      const entity_id = (ids[role] ??= "sensor." + role);
      window.publish(entity_id, {
        ...window.site.states[ids.grid],
        entity_id,
        state: String(value),
        attributes: {
          unit_of_measurement: role.startsWith("voltage") ? "V" : "W",
        },
      });
    }
    await window.refresh();
  });
}

test("solar outage estimates appear after three minutes and recover to measured flows", async ({
  page,
}) => {
  await page.clock.install();
  await openCircuit(page);
  await page.evaluate(async () => {
    const roles = window.inventory.devices[0].entities;
    roles.ac_pv = roles.pv;
    window.publish(roles.pv, {
      state: "unavailable",
      last_changed: new Date(Date.now() - 179_000).toISOString(),
    });
    await window.refresh();
  });
  const flow = page.locator(".energy");
  const watts = (name) => flow.locator(".meter." + name + " strong");
  await expect(watts("pv")).toHaveText("—");
  await expect(watts("house")).toHaveText("—");
  await page.clock.fastForward(1100);
  await expect(watts("pv")).toHaveText("≈ 0 W");
  await expect(watts("house")).toHaveText("≈ 218 W");
  await expect(watts("otherAc")).toHaveText("≈ 120 W");
  await expect(flow.locator(".wire.house, .wire.otherAc")).toHaveCount(0);
  await expect(flow.locator(".wire.psu24, .wire.psu48")).toHaveCount(2);
  await page.evaluate(() => {
    const now = new Date().toISOString();
    window.publish("sensor.pv", {
      state: "100",
      last_changed: now,
      last_updated: now,
    });
  });
  await expect(watts("pv")).toHaveText("100 W");
  await expect(watts("house")).toHaveText("318 W");
  await expect(watts("otherAc")).toHaveText("220 W");
  await expect(flow.locator(".wire.house, .wire.otherAc")).toHaveCount(2);
});

test("inverter reverses measured AC flow and keeps the separate battery flow", async ({
  page,
}) => {
  await openCircuit(page);
  const inverter = page.locator(".meter.inverter");
  const ac = page.locator('[data-path="inverterAc"]');
  const particle = ac.locator(".particle");
  const battery = page.locator(".meter.power");
  const animated = () =>
    particle.evaluate((part) => part.getAnimations().length);

  await expect(inverter).toContainText("Wechselrichter");
  await expect(inverter.locator(".inverter-ac")).toHaveText("AC");
  await expect(inverter.locator(".inverter-dc")).toHaveText("DC");
  await expect(inverter.locator("strong")).toHaveText("10 W");
  await expect(inverter.locator("small")).toHaveText("AC-Aufnahme");
  await expect(ac.locator(".wire[marker-end]")).toHaveCount(1);
  await expect.poll(animated).toBe(1);
  await expect(particle).toHaveCSS("animation-direction", "normal");

  await page.evaluate(() => {
    window.publish("sensor.ac_output", { state: "90" });
    window.publish("sensor.power", { state: "120" });
  });
  await expect(inverter.locator("strong")).toHaveText("80 W");
  await expect(inverter.locator("small")).toHaveText("AC-Abgabe");
  await expect(ac.locator(".wire[marker-start]")).toHaveCount(1);
  await expect.poll(animated).toBe(1);
  await expect(particle).toHaveCSS("animation-direction", "reverse");
  await expect(battery.locator("strong")).toHaveText("120 W");
  await expect(battery).toContainText("62 %");
  await expect(page.locator(".wire.power[marker-start]")).toHaveCount(1);

  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect.poll(animated).toBe(0);
  await expect(ac.locator(".wire[marker-start]")).toHaveCount(1);

  await page.evaluate(() => {
    window.publish("sensor.ac_output", { state: "10" });
  });
  await expect(inverter.locator("strong")).toHaveText("0 W");
  await expect(ac.locator(".wire")).toHaveCount(0);

  await page.evaluate(() => {
    window.publish("sensor.ac_output", {
      state: "unavailable",
      last_changed: new Date(Date.now() - 181_000).toISOString(),
    });
  });
  await expect(inverter.locator("strong")).toHaveText("—");
  await expect(ac.locator(".wire")).toHaveCount(0);
  await expect(battery.locator("strong")).toHaveText("120 W");
  await expect(page.locator(".wire.exchange[marker-start]")).toHaveCount(1);
});

test("circuit arrows distinguish AC branches, the shunt, and individually metered converter sides", async ({
  page,
}) => {
  await openCircuit(page);
  const flow = page.locator(".energy");
  const watts = (name) => flow.locator(".meter." + name + " strong");
  await expect(watts("house")).toHaveText("218 W");
  await expect(watts("otherAc")).toHaveText("120 W");
  await expect(watts("power")).toHaveText("0 W");
  await expect(watts("exchange")).toHaveText("15 W");
  await expect(flow).toContainText("15 W vom 48-V-Kreis zum Batterieanschluss");
  await expect(flow.locator(".wire.exchange[marker-start]")).toHaveCount(1);
  await expect(
    flow.locator(
      ".wire.grid[marker-end], .wire.pv[marker-end], .wire.psu24[marker-end], .wire.psu48[marker-end]",
    ),
  ).toHaveCount(4);
  await expect(watts("dcdc")).toHaveText("Aus");
  await expect(
    flow.locator(
      ".wire.power, .wire.dc24, .wire.dc48, .wire.dcdc_input, .wire.dcdc_output",
    ),
  ).toHaveCount(0);
  await expect(watts("load48")).toHaveText("—");
  await page.evaluate(async () => {
    window.inventory.devices[0].supply_efficiency = { psu24: 0.9 };
    await window.refresh();
  });
  await expect(watts("load24")).toHaveText("≈ 42 W");
  await expect(flow.locator(".wire.load24")).toHaveCount(0);
  await page.evaluate(async () => {
    const quality = window.site.states["sensor.quality"];
    quality.attributes.supply.feedback.dcdc.state = true;
    window.publish("sensor.quality", { ...quality });
    window.publish("sensor.dc_exchange", { state: "26" });
    window.publish("sensor.power", { state: "-120" });
  });
  await expect(watts("dcdc")).toHaveText("Ein");
  await expect(flow.locator(".wire.dcdc_input, .wire.dcdc_output")).toHaveCount(
    0,
  );
  await expect(
    flow.locator(".wire.power[marker-end],.wire.exchange[marker-end]"),
  ).toHaveCount(2);
  await page.evaluate(async () => {
    for (const [role, value] of Object.entries({
      dc24: 41,
      dc48: 46,
      dcdc_input: 50,
      dcdc_output: 45,
    })) {
      const entity_id = "sensor." + role;
      window.inventory.devices[0].entities[role] = entity_id;
      window.publish(entity_id, {
        ...window.site.states["sensor.net"],
        entity_id,
        state: String(value),
      });
    }
    await window.refresh();
  });
  await expect(watts("load48")).toHaveText("22 W");
  await expect(watts("load24")).toHaveText("86 W");
  await expect(
    flow.locator(".wire.dcdc_input[marker-end], .wire.dcdc_output[marker-end]"),
  ).toHaveCount(2);
  await page.evaluate(() =>
    window.publish("sensor.dcdc_input", { state: "10" }),
  );
  await expect(flow).toContainText("Widersprüchliche Messwerte");
  await expect(flow.locator(".wire.dcdc_input, .wire.dcdc_output")).toHaveCount(
    0,
  );
  await expect(watts("load48")).toHaveText("—");
  await page.evaluate(async () => {
    window.inventory.devices[0].supply = [];
    delete window.inventory.devices[0].entities.dc_exchange;
    await window.refresh();
  });
  await expect(
    flow.locator(".rail24,.rail48,.dcdc,.psu24,.psu48,.exchange"),
  ).toHaveCount(0);
  await expect(watts("house")).toHaveText("218 W");
});

test("power particles speed up without restarting and expire independently of reduced motion", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await openCircuit(page);
  const dot = page.locator(".bus .grid .particle");
  const pixelsPerSecond = (e) => {
    const a = e.getAnimations()[0];
    return a
      ? (1000 * e.getTotalLength() * a.playbackRate) /
          a.effect.getTiming().duration
      : 0;
  };
  const speed = () => dot.evaluate(pixelsPerSecond);
  const psu24 = page.locator(".bus .psu24 .particle");
  const psu48 = page.locator(".bus .psu48 .particle");
  await expect
    .poll(async () => {
      const [grid, small, large] = await Promise.all([
        speed(),
        psu24.evaluate(pixelsPerSecond),
        psu48.evaluate(pixelsPerSecond),
      ]);
      return small > 0 && large > small && grid > large;
    })
    .toBe(true);
  const initial = await speed();
  await dot.evaluate((e) => {
    window.originalAnimation = e.getAnimations()[0];
  });
  await page.evaluate(() => window.publish("sensor.net", { state: "1200" }));
  await expect.poll(speed).toBeGreaterThan(initial);
  expect(
    await dot.evaluate(
      (e) => window.originalAnimation === e.getAnimations()[0],
    ),
  ).toBe(true);
  const position = await dot.evaluate((e) => {
    const animation = e.getAnimations()[0];
    animation.pause();
    animation.currentTime = 200;
    const before = getComputedStyle(e).strokeDashoffset;
    window.publish("sensor.net", { state: "-1200" });
    return [before, getComputedStyle(e).strokeDashoffset];
  });
  expect(position[0]).toBe(position[1]);
  await expect(page.locator(".wire.grid[marker-start]")).toHaveCount(1);
  await expect(dot).toHaveCSS("animation-direction", "reverse");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expect.poll(speed).toBe(0);
  await expect(page.locator(".wire.grid[marker-start]")).toHaveCount(1);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expect.poll(speed).toBeGreaterThan(initial);
  await page.evaluate(() => window.publish("sensor.net", { state: "0.001" }));
  await expect(page.locator(".meter.grid strong")).toHaveText("< 0,01 W");
  await expect(page.locator(".wire.grid[marker-end]")).toHaveCount(1);
  await page.evaluate(() => window.publish("sensor.net", { state: "0" }));
  await expect(page.locator(".meter.grid strong")).toHaveText("0 W");
  await expect.poll(speed).toBe(0);
  await page.evaluate(() => window.publish("sensor.net", { state: "1200" }));
  await expect.poll(speed).toBeGreaterThan(initial);
  await page.evaluate(() =>
    window.publish("sensor.dc_exchange", {
      last_updated: new Date(Date.now() - 31000).toISOString(),
    }),
  );
  await expect(page.locator(".wire.exchange")).toHaveCount(0);
  await expect(page.locator(".meter.exchange strong")).toHaveText("—");
  await expect(page.locator(".wire.grid[marker-end]")).toHaveCount(1);
});

test("circuit labels and arrowheads fit narrow and wide layouts in either language", async ({
  page,
}) => {
  await openCircuit(page);
  await page.evaluate(() => window.publish("sensor.power", { state: "120" }));
  for (const language of ["en", "de"]) {
    await page.evaluate((lang) => {
      window.site.language = lang;
      window.publish("sensor.net", { state: "228" });
    }, language);
    await expect(page.locator(".energy h2")).toHaveText(
      language === "en" ? "Power now" : "Energiefluss jetzt",
    );
    await expect(page.locator(".meter.rail48 strong")).toHaveText(
      language === "en" ? "49.9 V" : "49,9 V",
    );
    await expect(page.locator(".meter.rail24 strong")).toHaveText(
      language === "en" ? "24.3 V" : "24,3 V",
    );
    await expect(page.locator(".meter.inverter")).toContainText(
      language === "en" ? "Inverter" : "Wechselrichter",
    );
    for (const width of [320, 390, 768, 1200, 1920]) {
      await page.setViewportSize({ width, height: 940 });
      await expect
        .poll(() =>
          page.locator(".flow").evaluate((flow) => {
            const area = flow.getBoundingClientRect();
            const ports = [...flow.querySelectorAll(".port")].map((port) =>
              port.getBoundingClientRect(),
            );
            const fits = ports.every(
              (p, i) =>
                p.left >= area.left &&
                p.right <= area.right &&
                ports
                  .slice(i + 1)
                  .every(
                    (q) =>
                      q.left >= p.right ||
                      q.right <= p.left ||
                      q.top >= p.bottom ||
                      q.bottom <= p.top,
                  ),
            );
            const lines = [...flow.querySelectorAll(".wire")];
            const battery = flow.querySelector(".wire.power[marker-start]");
            const length = battery?.getTotalLength() ?? 0;
            const start = battery?.getPointAtLength(0);
            const end = battery?.getPointAtLength(length);
            const batteryPort = flow
              .querySelector(".meter.power .port")
              .getBoundingClientRect();
            // The charging arrow needs a clear approach to the round
            // battery port, including at the narrowest width.
            const clearBatteryPath =
              length > 10 &&
              Math.abs(length - Math.hypot(end.x - start.x, end.y - start.y)) <
                0.1 &&
              Math.hypot(
                (area.left + start.x - batteryPort.left) /
                  (batteryPort.width / 2) -
                  1,
                (area.top + start.y - batteryPort.top) /
                  (batteryPort.height / 2) -
                  1,
              ) > 1;
            return (
              fits &&
              clearBatteryPath &&
              lines.length === 9 &&
              lines.every(
                (line) =>
                  line.getTotalLength() > 10 &&
                  line.getBoundingClientRect().right <= area.right,
              )
            );
          }),
        )
        .toBe(true);
    }
  }
});

test("overview refreshes only matching HA report times and stops on navigation", async ({
  page,
}) => {
  await page.clock.install();
  await openCircuit(page);
  await page.evaluate(async () => {
    const initial = window.site.callWS;
    window.reads = 0;
    window.site.callWS = async (msg) => {
      if (!msg.power_reports) return initial(msg);
      window.reads++;
      if (window.offline) throw new Error("offline");
      const entity_id = "sensor.dc_exchange";
      return {
        entry_id: "home",
        power_reports: {
          dc_exchange: {
            entity_id,
            last_updated: window.site.states[entity_id].last_updated,
            last_reported: new Date().toISOString(),
          },
        },
      };
    };
    window.publish("sensor.net", {});
    await window.refresh();
  });
  const shunt = page.locator(".wire.exchange");
  await page.clock.fastForward(16000);
  await page.clock.fastForward(16000);
  await expect(shunt).toHaveCount(1);
  // No renewed report was received for the PSU.
  await expect(page.locator(".wire.psu24")).toHaveCount(0);
  await page.evaluate(() => {
    window.offline = true;
  });
  await page.clock.fastForward(31000);
  await expect(shunt).toHaveCount(0);
  const reads = await page.evaluate(() => window.reads);
  expect(reads).toBeGreaterThan(1);
  await page.locator('#nav a[href$="/devices"]').click();
  await page.clock.fastForward(31000);
  expect(await page.evaluate(() => window.reads)).toBe(reads);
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
  const tip = button.locator(".wake-tip");
  await expect(button).toHaveCSS("width", "44px");
  await expect(button.locator("svg")).toHaveCSS("width", "20px");
  await expect(tip).toBeHidden();
  await button.hover();
  await expect(tip).toBeVisible();
  await page.mouse.move(0, 0);
  await button.focus();
  await expect(tip).toBeVisible();
  await expect(tip).toHaveText("Kurz wecken und SoC lesen");
  await page.keyboard.press("Escape");
  await expect(tip).toBeHidden();
  await expect(button).toBeFocused();
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.keyboard.press("Enter");
  expect(await page.evaluate(() => window.calls)).toEqual([]);
  await page.evaluate(() => {
    window.site.language = "en";
    window.publish("sensor.order", {});
  });
  const english = page.getByRole("button", {
    name: /B2 · Wake briefly and read SoC/,
  });
  await english.focus();
  await expect(english.locator(".wake-tip")).toHaveText(
    "Wake briefly and read SoC",
  );
  await page.evaluate(() => {
    window.site.language = "de";
    window.publish("sensor.order", {});
  });
  const question = page.waitForEvent("dialog");
  const click = button.tap();
  const dialog = await question;
  expect(dialog.message()).toContain("120 s");
  expect(dialog.message()).toContain("Ausgangsrückmeldung");
  expect(dialog.message()).not.toContain("5 min");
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
  await expect(page.locator(".soc-refresh")).toContainText(
    "Schalterrückmeldung abwarten",
  );
  await expect(page.locator(".soc-refresh")).not.toContainText("5 min");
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

test("today joins native resolution HA readings with the remaining forecast", async ({
  page,
}) => {
  const now = new Date("2026-12-30T14:38:00Z");
  await page.clock.setFixedTime(now);
  await open(page, "/plan/balance", true);
  await page.evaluate(() => {
    const start = Date.parse("2026-12-29T23:00:00Z");
    const previous = window.site.callWS;
    window.historyCalls = [];
    window.site.callWS = async (message) => {
      if (message.type !== "history/history_during_period")
        return previous(message);
      window.historyCalls.push(message);
      const sample = (ms, s, unit_of_measurement) => ({
        lu: (start + ms) / 1000,
        s,
        a: { unit_of_measurement },
      });
      return {
        "sensor.net": [
          sample(0, "35", "W"),
          sample(5050, "-15", "W"),
          sample(8300, "unavailable", "W"),
          sample(11200, "85", "W"),
        ],
        "sensor.soc": [sample(0, "76", "%")],
      };
    };
    const plan = window.site.states["sensor.plan"];
    const t = plan.attributes.forecast[0].t;
    window.publish("sensor.plan", {
      attributes: {
        ...plan.attributes,
        consumption_forecast: [
          {
            t,
            duration_h: 1,
            grid_import_wh: 210,
            grid_export_wh: 0,
            battery_charge_wh: 0,
            battery_discharge_wh: 36.1,
            ac_w: 200,
            dc24_w: 20,
            dc48_w: 10,
            loads_w: 0,
            pv_wh: 61,
          },
        ],
      },
    });
  });
  const fullDay = page.getByRole("button", { name: "Heute", exact: true });
  await fullDay.click();
  await expect(page).toHaveURL(/window=today-full/);
  const measured = page.locator('[data-track="imported"] .bp-observed');
  await expect(measured).toHaveCount(1);
  await expect(measured).toHaveAttribute("d", /M.*M/);
  await expect(
    page.locator('[data-track="imported"] .bp-stroke.bp-projected'),
  ).toHaveCount(1);
  await expect(page.locator("[data-plan-range]")).toContainText(
    "30. Dez., 00:00",
  );
  const slider = page.getByRole("slider");
  const imported = page.locator('[data-track="imported"] [data-readout]');
  const exported = page.locator('[data-track="exported"] [data-readout]');
  await slider.press("Home");
  await expect(imported).toHaveText("35 W");
  await expect(slider).toHaveAttribute("aria-valuetext", /Ist \(HA-Verlauf\)/);
  await slider.press("ArrowRight");
  await expect(exported).toHaveText("15 W");
  await expect(slider).toHaveAttribute(
    "aria-valuenow",
    String(Date.parse("2026-12-29T23:00:05.050Z")),
  );
  await slider.press("ArrowRight");
  await expect(imported).toHaveText("—");
  const calls = await page.evaluate(() => window.historyCalls);
  expect(calls).toHaveLength(1);
  expect(calls[0].start_time).toBe("2026-12-29T23:00:00.000Z");
  expect(calls[0].entity_ids).not.toContain("sensor.plan");

  await page.getByRole("button", { name: "Rest heute", exact: true }).click();
  await expect(measured).toHaveCount(0);
  await expect(page.locator("[data-plan-range]")).toContainText("15:38");
  await page.evaluate(() => {
    const plan = window.site.states["sensor.plan"];
    const start = new Date(Date.now() - 1800000).toISOString();
    window.publish("sensor.plan", {
      attributes: {
        ...plan.attributes,
        forecast: [
          { t: start, soc: 20 },
          { t: new Date(Date.now() + 1800000).toISOString(), soc: 80 },
        ],
        consumption_forecast: [
          { t: start, duration_h: 1, grid_import_wh: 200 },
        ],
      },
    });
  });
  await expect(page.locator(".bp-summary")).toContainText("Minimum 50 %");
  await expect(page.locator('[data-track="soc"] [data-readout]')).toHaveText(
    "50 %",
  );
  await expect(page.locator("[data-slot]")).toContainText("200 W · 100 Wh");
  await fullDay.click();
  await expect(measured).toHaveCount(1);
  await page.evaluate(() =>
    window.publish("sensor.plan", { state: "unavailable" }),
  );
  await expect(page.locator(".bm-plan")).toContainText(
    "Derzeit liegt kein gültiger Plan vor.",
  );
  await expect(measured).toHaveCount(1);
});

test("today waits for new inventory rights even when the planning tab changes", async ({
  page,
}) => {
  await page.clock.install({ time: new Date("2026-12-30T14:38:00Z") });
  await open(page, "/plan/balance", true);
  await page.evaluate(() => {
    const previous = window.site.callWS;
    window.dayCalls = [];
    window.lateHistory = [];
    window.site.callWS = (message) => {
      if (message.type === "battery_manager/inventory" && window.refreshPending)
        return new Promise((resolve) => (window.finishInventory = resolve));
      if (message.type !== "history/history_during_period")
        return previous(message);
      window.dayCalls.push(message.entity_ids);
      return new Promise((resolve) => window.lateHistory.push(resolve));
    };
  });
  await page.getByRole("button", { name: "Heute", exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.dayCalls.length)).toBe(1);
  await page.evaluate(() => {
    window.refreshPending = true;
    void window.refresh();
  });
  await page.getByRole("link", { name: "Verbrauch & Solar" }).click();
  await expect(page).toHaveURL(/\/plan\/consumption.*window=today-full/);
  await expect.poll(() => page.evaluate(() => window.dayCalls.length)).toBe(1);

  await page.evaluate(() => {
    const roles = window.inventory.devices[0].entities;
    delete roles.grid;
    delete roles.pv;
    window.finishInventory(structuredClone(window.inventory));
    window.lateHistory[0]({
      "sensor.net": [
        {
          lu: Date.now() / 1000 - 20,
          s: "320",
          a: { unit_of_measurement: "W" },
        },
      ],
      "sensor.pv": [
        {
          lu: Date.now() / 1000 - 20,
          s: "500",
          a: { unit_of_measurement: "W" },
        },
      ],
    });
  });
  await expect.poll(() => page.evaluate(() => window.dayCalls.length)).toBe(2);
  const requested = await page.evaluate(() => window.dayCalls[1]);
  expect(requested).not.toContain("sensor.net");
  expect(requested).not.toContain("sensor.pv");
  await expect(page.locator('[data-track="pv"] .bp-observed')).toHaveCount(0);
});
