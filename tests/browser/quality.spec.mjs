import { expect, test } from "@playwright/test";

const t0 = "2026-09-26T08:00:00Z";
const t1 = "2026-09-26T08:30:00Z";
const references = {
  quality_entry_id: "target-entry",
  quality_entity: "sensor.quality",
  planning_status_entity: "sensor.planning",
  presence_entity: "sensor.presence",
};
const attributes = {
  ...references,
  forecast: [
    { t: t0, soc: 51 },
    { t: t1, soc: 49 },
  ],
  consumption_forecast: [
    { t: t0, ac_w: 120 },
    { t: t1, ac_w: 140 },
  ],
  plan_metadata: { captured_at: t0 },
  soc_expectation: {
    status: "available",
    operating_forecast: true,
    end_at: t1,
    end_soc: 49,
    delivery_w: 777,
  },
  loads: [],
  cascades: [],
};
const quality = {
  as_of: t1,
  windows: {
    24: {
      availability_pct: null,
      observed_s: 0,
      soc_mae_pp: null,
      archive_errors: 1,
      archive_write_errors: 2,
      validation_avg_ms: null,
    },
    72: {
      availability_pct: 92.5,
      observed_s: 64800,
      ac_bias_w: 4.5,
      soc_mae_pp: 2,
      soc_bias_pp: -1,
    },
    168: { availability_pct: 99, observed_s: 80000, rejections: 5 },
  },
  planning: { status: "valid", last_valid_at: t0 },
  archive: {
    restore_status: "ready",
    restore_total_ms: 20,
    restore_validate_ms: 5,
  },
  supply: {
    psu48_power_source: "estimate",
    estimated_power_w: 155,
    stability: {
      enabled: true,
      pv_qualification: "missing_measurement",
      psu48_qualification: "qualified",
    },
    measurements: {
      pv: {
        status: "valid",
        entity_id: "sensor.pv",
        power_w: 0,
        unit: "kW",
        reported_at: Date.parse(t0) / 1000,
        age_seconds: 17,
      },
      battery: {
        status: "invalid",
        entity_id: "sensor.battery",
        power_w: 9999,
        unit: "V",
        reason: "invalid_unit",
        age_seconds: null,
      },
      grid_import: {
        status: "stale",
        entity_id: "sensor.grid",
        reason: "stale_report",
        age_seconds: 120,
      },
    },
    feedback: {
      psu48: {
        binding: "binary_sensor.relay",
        state: false,
        status: "unconfirmed",
        reason: "actor_disagrees",
      },
    },
    deficit_total_wh: 42,
    deficit_intervals: [
      {
        start: t0,
        end: t1,
        basis: "conditional",
        reason: "dc_shortfall_at_storage_floor",
        unserved_dc_wh: 42,
      },
    ],
  },
  learning: {
    72: { ac: { samples: 3, coverage_pct: 5.5, mae_w: 6, bias_w: -2 } },
  },
};
const kinds = ["forecast", "consumption", "cascade", "loads", "appliances"];
const idleAppliance = {
  id: "washer",
  status: "idle",
  name: "Washer",
  recommendation: { allowed: true },
};

async function addCard(page, kind, language = "en", protocol = "modern") {
  await page.evaluate(
    ({ kind, attributes, quality, language, idleAppliance, protocol }) => {
      const card = document.createElement(`battery-manager-${kind}-card`);
      card.setConfig(
        kind === "appliances"
          ? { entry_id: "target-entry" }
          : { entity: "sensor.plan" },
      );
      card.dataset.kind = kind;
      document.querySelector("#host").append(card);
      const source = { ...attributes };
      if (protocol === "empty") {
        source.planning_status_entity = null;
        source.quality_entity = "";
      } else if (protocol === "legacy") {
        delete source.quality_entry_id;
        delete source.planning_status_entity;
        delete source.quality_entity;
      }
      const hass = {
        language,
        config: { time_zone: "Europe/Berlin" },
        states: {
          "sensor.other_plan": {
            entity_id: "sensor.other_plan",
            state: "50",
            attributes: {
              quality_entry_id: "other-entry",
              quality_entity: "sensor.other_quality",
              planning_status_entity: "sensor.other_planning",
            },
          },
          "sensor.other_planning": {
            state: "error",
            attributes: { reason: "unexpected" },
          },
          "sensor.plan": {
            entity_id: "sensor.plan",
            state: "51",
            attributes: source,
          },
          "sensor.planning": { state: "valid", attributes: quality.planning },
          "sensor.quality": { state: "unknown", attributes: quality },
          "sensor.presence": {
            state: "vacation",
            attributes: { presence: { handover: "waiting" } },
          },
          "sensor.pv": {
            state: "0",
            attributes: { friendly_name: "Roof <PV>" },
          },
        },
        callWS: async () => ({
          entry_id: "target-entry",
          revision: 1,
          appliances: [idleAppliance],
        }),
      };
      if (protocol.startsWith("late-")) {
        const registry = (entity_id) => ({
          entity_id,
          name: null,
          platform: "battery_manager",
        });
        hass.entities = {
          "sensor.other_plan": registry("sensor.other_plan"),
          "sensor.planning": registry("sensor.planning"),
          "sensor.quality": registry("sensor.quality"),
        };
        if (protocol === "late-registered")
          hass.entities["sensor.plan"] = registry("sensor.plan");
        if (protocol === "late-mixed")
          hass.entities["sensor.washer"] = {
            ...registry("sensor.washer"),
            config_entry_id: "target-entry",
          };
        const delayed = hass.states["sensor.plan"];
        delete hass.states["sensor.plan"];
        if (protocol === "late-placeholder") {
          window.publishPlanPlaceholder = () => {
            card.hass = {
              ...card._hass,
              states: {
                ...card._hass.states,
                "sensor.plan": {
                  entity_id: "sensor.plan",
                  state: "unavailable",
                  attributes: {},
                },
              },
            };
          };
        }
        window.publishLatePlan = () => {
          card.hass = {
            ...card._hass,
            states: { ...card._hass.states, "sensor.plan": delayed },
          };
        };
      }
      card.hass = hass;
      window.card = card;
    },
    { kind, attributes, quality, language, idleAppliance, protocol },
  );
  if (kind !== "appliances") {
    // The first ResizeObserver pass rerenders the chart and its disclosures.
    // Compare the same CSS layout width that the card measures, also at zoom.
    await page.waitForFunction(() => {
      const card = window.card;
      return card._width > 0 && Math.abs(card._width - card.clientWidth) <= 4;
    });
  }
  return page.locator(`[data-kind="${kind}"] .quality-details`);
}

async function pressVisibleSummary(summary) {
  // The HA frame projects its children asynchronously. An attached summary
  // cannot receive Enter until it is visible.
  await expect(summary).toBeVisible();
  await summary.press("Enter");
}

test.beforeEach(async ({ page }) => {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
});

test("all five cards show the shared live quality comparison for their entry", async ({
  page,
}) => {
  for (const kind of kinds) {
    await test.step(kind, async () => {
      await page.evaluate(() =>
        document.getElementById("host").replaceChildren(),
      );
      const panel = await addCard(page, kind);
      const summary = panel.locator(":scope > summary");
      await expect(summary).toHaveText("Operating qualityValid");
      await expect(page.locator("[data-quality-handover]")).toBeVisible();
      await pressVisibleSummary(summary);
      await pressVisibleSummary(panel.getByText("History", { exact: true }));
      await expect(panel.locator("thead th")).toHaveText([
        "Metric",
        "24 h",
        "72 h",
        "168 h",
      ]);
      await expect(
        panel.locator('[data-quality-metric="availability_pct"] td'),
      ).toHaveText(["—", "92.5 %", "99 %"]);
      await expect(
        panel.locator('[data-quality-metric="soc_bias_pp"] td'),
      ).toHaveText(["—", "-1 pp", "—"]);
      await expect(
        panel.locator('[data-quality-metric="ac_bias_w"] td'),
      ).toHaveText(["—", "+4.5 W", "—"]);
      await expect(
        panel.locator('[data-quality-metric="learning_ac_samples"] td'),
      ).toHaveText(["—", "3", "—"]);
      await expect(
        panel.locator('[data-quality-metric="archive_errors"] td'),
      ).toHaveText(["1", "—", "—"]);
      await expect(
        panel.locator('[data-quality-metric="archive_write_errors"] td'),
      ).toHaveText(["2", "—", "—"]);
      await expect(
        panel.locator('[data-quality-metric="validation_avg_ms"] td'),
      ).toHaveText(["—", "—", "—"]);
      await pressVisibleSummary(
        panel.locator('[data-view-key="quality-supply"] > summary'),
      );
      await expect(
        panel.getByText("Estimated 48 V supply power", { exact: true }),
      ).toBeVisible();
      await expect(panel.locator("[data-deficit-intervals]")).toContainText(
        "With conditional supply estimate",
      );
      await expect(panel.getByText("Roof <PV>", { exact: true })).toBeVisible();
      await expect(panel.getByText("0 W", { exact: true })).toBeVisible();
      await expect(
        panel.getByText("Feedback differs from actuator state"),
      ).toBeVisible();
      await expect(panel.getByText("9999 W")).toHaveCount(0);
    });
  }
});

test("live plan rejection keeps quality and measurement evidence available without presenting old estimates", async ({
  page,
}) => {
  const panel = await addCard(page, "forecast", "de");
  await pressVisibleSummary(panel.locator(":scope > summary"));
  await pressVisibleSummary(
    panel.locator('[data-view-key="quality-supply"] > summary'),
  );
  await page.evaluate(
    ({ references, t0, t1 }) => {
      const card = window.card;
      const states = card._hass.states;
      card.hass = {
        ...card._hass,
        states: {
          ...states,
          "sensor.plan": {
            ...states["sensor.plan"],
            state: "unavailable",
            attributes: references,
          },
          "sensor.planning": {
            state: "expired",
            attributes: {
              reason: "price_boundary",
              input: "market_price",
              phase: "authority",
              rejected_at: t1,
              last_valid_at: t0,
            },
          },
        },
      };
    },
    { references, t0, t1 },
  );
  await expect(panel).toHaveAttribute("open", "");
  await expect(panel.locator("[data-quality-status]")).toHaveText("Abgelaufen");
  await expect(
    panel.getByText("Strompreisintervall hat gewechselt"),
  ).toBeVisible();
  await expect(panel.getByText("Letzter aktiver Plan")).toBeVisible();
  await expect(page.locator("[data-state-warning]")).toContainText(
    "26.09.2026",
  );
  await expect(panel.getByText("Ungültig", { exact: true })).toBeVisible();
  await expect(panel.getByText("Veraltet", { exact: true })).toBeVisible();
  await expect(
    panel.getByText("Meldung ist zu alt", { exact: true }),
  ).toBeVisible();
  await expect(panel.locator("[data-deficit-intervals]")).toHaveCount(0);
  await expect(
    panel.getByText("Geschätzte Leistung des 48-V-Netzteils", { exact: true }),
  ).toHaveCount(0);
  await expect(page.locator("[data-quality-handover]")).toHaveText(
    "Urlaubsübergabe wartet auf eine Türöffnung",
  );
});

test("keyboard time-window selection and focus survive an independent publication", async ({
  page,
}) => {
  const panel = await addCard(page, "forecast");
  const summary = panel.locator(":scope > summary");
  await pressVisibleSummary(summary);
  const history = panel.locator('[data-view-key="quality-history"]');
  await pressVisibleSummary(history.locator(":scope > summary"));
  const period = panel.getByLabel("Time window");
  await expect(period).toBeVisible();
  await period.focus();
  await period.press("End");
  await expect(period).toHaveValue("168");
  await expect(panel.locator("thead th")).toHaveText(["Metric", "168 h"]);
  await page.evaluate(() => {
    const card = window.card;
    window.previousChart = card.shadowRoot.getElementById("chart");
    const states = card._hass.states;
    card.hass = {
      ...card._hass,
      states: {
        ...states,
        "sensor.quality": {
          ...states["sensor.quality"],
          attributes: {
            ...states["sensor.quality"].attributes,
            storage_error: "OSError",
          },
        },
        "sensor.presence": {
          state: "vacation",
          attributes: { presence: { handover: null } },
        },
      },
    };
  });
  await expect(period).toBeFocused();
  await expect(period).toHaveValue("168");
  await expect(history).toHaveAttribute("open", "");
  await expect(
    panel.getByText("Quality history storage error · OSError"),
  ).toBeVisible();
  await expect(page.locator("[data-quality-handover]")).toHaveCount(0);
  expect(
    await page.evaluate(
      () =>
        window.previousChart === window.card.shadowRoot.getElementById("chart"),
    ),
  ).toBe(true);
  await pressVisibleSummary(summary);
  await expect(panel).not.toHaveAttribute("open", "");
});

test("missing or rejected diagnostics label retained charts for screen readers in both languages", async ({
  page,
}) => {
  for (const [kind, language, retained] of [
    ["forecast", "de", "Diagramm aus dem letzten bekannten Plan"],
    ["consumption", "en", "Chart from the last known plan"],
  ]) {
    await test.step(kind, async () => {
      await page.evaluate(() =>
        document.getElementById("host").replaceChildren(),
      );
      const panel = await addCard(page, kind, language);
      const chart = page.locator("#chart");
      await expect(chart).toBeVisible();
      if (kind === "forecast") {
        await expect(
          page.locator("[data-soc-curve-explanation]"),
        ).toBeVisible();
      }
      await chart.focus();
      await page.evaluate(() => {
        const card = window.card;
        const states = { ...card._hass.states };
        delete states["sensor.planning"];
        card.hass = { ...card._hass, states };
      });
      await expect(chart).toBeFocused();
      await expect(chart).toHaveAccessibleName(new RegExp(retained));
      await expect(chart).toHaveAttribute(
        "aria-describedby",
        "plan-state-warning",
      );
      await expect(page.locator(".visually-hidden")).toContainText(retained);
      await expect(page.locator(".visually-hidden")).not.toContainText(
        /\b(now|jetzt)\b|\b(51 %|120 W|777 W)/i,
      );
      await expect(page.locator("[data-soc-curve-explanation]")).toHaveCount(0);
      await expect(panel.locator("[data-deficit-intervals]")).toHaveCount(0);
      await chart.press("ArrowRight");
      await expect(page.locator("#readout")).toContainText(retained);
      await page.evaluate(() => {
        const card = window.card;
        card.hass = {
          ...card._hass,
          states: {
            ...card._hass.states,
            "sensor.planning": { state: "valid", attributes: {} },
          },
        };
      });
      await expect(chart).not.toHaveAttribute(
        "aria-describedby",
        "plan-state-warning",
      );
      await expect(chart).not.toHaveAccessibleName(new RegExp(retained));
    });
  }
});

test("quality comparison fits all cards at 320, 390, 768 and 1200 px and 200 percent zoom", async ({
  page,
}, testInfo) => {
  await page.addStyleTag({
    content:
      "body { padding: 0 } #host { width: 100%; box-sizing: border-box; height: auto; overflow: visible }",
  });
  for (const [width, zoom] of [
    [320, 1],
    [390, 1],
    [768, 1],
    [1200, 1],
    [768, 2],
  ]) {
    await test.step(`${width} px at ${zoom * 100}%`, async () => {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate((zoom) => {
        document.documentElement.style.zoom = String(zoom);
      }, zoom);
      for (const kind of kinds) {
        await page.evaluate(() =>
          document.getElementById("host").replaceChildren(),
        );
        const panel = await addCard(page, kind, "de");
        const history = panel.locator('[data-view-key="quality-history"]');
        const supply = panel.locator('[data-view-key="quality-supply"]');
        await pressVisibleSummary(panel.locator(":scope > summary"));
        await expect(panel).toHaveAttribute("open", "");
        await pressVisibleSummary(history.locator(":scope > summary"));
        await expect(history).toHaveAttribute("open", "");
        await pressVisibleSummary(supply.locator(":scope > summary"));
        await expect(supply).toHaveAttribute("open", "");
        await expect(panel.getByLabel("Zeitfenster")).toBeVisible();
        await expect(
          supply.getByText("Geschätzte Leistung des 48-V-Netzteils", {
            exact: true,
          }),
        ).toBeVisible();
        expect(
          await panel.evaluate((element) => {
            const body = element.querySelector(".quality-body");
            const table = body.querySelector("table");
            return (
              body.scrollWidth <= body.clientWidth + 1 &&
              table.scrollWidth <= table.clientWidth + 1
            );
          }),
        ).toBe(true);
        if (process.env.BM_CAPTURE_QUALITY && kind === "forecast") {
          await panel.screenshot({
            path: `${process.env.BM_CAPTURE_QUALITY}/quality-${width}-${zoom}.png`,
          });
          await testInfo.attach("quality-panel", {
            path: `${process.env.BM_CAPTURE_QUALITY}/quality-${width}-${zoom}.png`,
            contentType: "image/png",
          });
        }
      }
    });
  }
});

test("quality waits for the same publication and hides impossible percentages", async ({
  page,
}) => {
  const panel = await addCard(page, "forecast", "de");
  const summary = panel.locator(":scope > summary");
  const estimate = panel.getByText("Geschätzte Leistung des 48-V-Netzteils", {
    exact: true,
  });
  await pressVisibleSummary(summary);
  await pressVisibleSummary(
    panel.locator('[data-view-key="quality-supply"] > summary'),
  );
  await expect(estimate).toBeVisible();
  await page.evaluate((updated) => {
    const card = window.card;
    const states = card._hass.states;
    card.hass = {
      ...card._hass,
      states: {
        ...states,
        "sensor.planning": {
          state: "valid",
          attributes: { last_valid_at: updated, phase: "reserve" },
        },
      },
    };
  }, t1);
  await expect(estimate).toHaveCount(0);
  await expect(
    panel.getByText("Reserveplanung", { exact: true }),
  ).toBeVisible();
  await expect(page.locator("#chart")).toHaveAccessibleName(
    /letzten bekannten Plan/,
  );
  await page.evaluate(
    ({ t1, quality }) => {
      const card = window.card;
      const states = card._hass.states;
      const current = {
        ...quality,
        planning: { ...quality.planning, last_valid_at: t1 },
        windows: {
          24: { availability_pct: -25 },
          72: { availability_pct: 125 },
        },
      };
      window.publishQuality = (state) => {
        card.hass = {
          ...card._hass,
          states: {
            ...card._hass.states,
            "sensor.plan": {
              ...states["sensor.plan"],
              attributes: {
                ...states["sensor.plan"].attributes,
                plan_metadata: { activated_at: t1 },
              },
            },
            "sensor.quality": { state, attributes: current },
          },
        };
      };
      window.publishQuality("-25");
    },
    { t1, quality },
  );
  await expect(estimate).toHaveCount(0);
  await page.evaluate(() => window.publishQuality("100"));
  await expect(estimate).toBeVisible();
  await expect(panel.locator("[data-quality-status]")).toHaveText("Gültig");
  await pressVisibleSummary(
    panel.locator('[data-view-key="quality-history"] > summary'),
  );
  await expect(
    panel.locator('[data-quality-metric="availability_pct"] td'),
  ).toHaveText(["—", "—", "—"]);
});

test("an appliance waits for fresh advice when planning vetoes first", async ({
  page,
}) => {
  await verifyFirstVeto(page, "planning");
});

test("an appliance waits for fresh advice when quality vetoes first", async ({
  page,
}) => {
  await verifyFirstVeto(page, "quality");
});

async function verifyFirstVeto(page, first) {
  await addCard(page, "appliances");
  const previous = page.getByText("A start is currently recommended", {
    exact: true,
  });
  const unknown = page.getByText("No current start recommendation", {
    exact: true,
  });
  await expect(previous).toBeVisible();
  await page.evaluate((first) => {
    const card = window.card;
    const initial = card._hass.states;
    const invalid = {
      ...initial["sensor.quality"].attributes.planning,
      status: "expired",
      reason: "price_boundary",
    };
    const vetoes = {
      planning: {
        "sensor.planning": { state: "expired", attributes: invalid },
      },
      quality: {
        "sensor.quality": {
          ...initial["sensor.quality"],
          attributes: {
            ...initial["sensor.quality"].attributes,
            planning: invalid,
          },
        },
      },
    };
    const expired = {
      ...initial,
      ...vetoes[first],
    };
    card.hass = { ...card._hass, states: expired };
    window.publishOtherVeto = () => {
      const missing = {
        ...expired,
        ...vetoes[first === "planning" ? "quality" : "planning"],
      };
      delete missing["sensor.plan"];
      card.hass = { ...card._hass, states: missing };
    };
    window.restorePlan = () => {
      card.hass = {
        ...card._hass,
        states: initial,
        callWS: () =>
          new Promise((resolve) => {
            window.replyWithAdvice = resolve;
          }),
      };
    };
  }, first);
  await expect(unknown).toBeVisible();
  await expect(page.locator("[data-quality-status]")).toHaveText("Expired");
  await page.evaluate(() => window.publishOtherVeto());
  await expect(unknown).toBeVisible();
  await page.evaluate(() => window.restorePlan());
  await page.waitForFunction(() => window.replyWithAdvice);
  await expect(unknown).toBeVisible();
  await expect(previous).toHaveCount(0);
  await page.evaluate(
    (idle) =>
      window.replyWithAdvice({
        entry_id: "target-entry",
        revision: 2,
        appliances: [{ ...idle, recommendation: { allowed: false } }],
      }),
    idleAppliance,
  );
  await expect(
    page.getByText("A start is currently not recommended", { exact: true }),
  ).toBeVisible();
}

test("an appliance distinguishes an empty modern link from a legacy fixture", async ({
  page,
}) => {
  await addCard(page, "appliances", "en", "empty");
  await expect(
    page.getByText("No current start recommendation", { exact: true }),
  ).toBeVisible();
  await page.evaluate(() => document.getElementById("host").replaceChildren());
  await addCard(page, "appliances", "en", "legacy");
  await expect(
    page.getByText("A start is currently recommended", { exact: true }),
  ).toBeVisible();
});

for (const [language, labels] of Object.entries({
  en: {
    allowed: "A start is currently recommended",
    unknown: "No current start recommendation",
    declined: "A start is currently not recommended",
    valid: "Valid",
    expired: "Expired",
  },
  de: {
    allowed: "Ein Start wird aktuell empfohlen",
    unknown: "Keine aktuelle Startempfehlung",
    declined: "Ein Start wird aktuell nicht empfohlen",
    valid: "Gültig",
    expired: "Abgelaufen",
  },
})) {
  test(`an appliance discovers a late-registered plan with the same registry in ${language}`, async ({
    page,
  }) => {
    await verifyLatePlan(page, language, labels, "late-registered");
  });

  test(`an appliance discovers a late-unregistered plan with the same registry in ${language}`, async ({
    page,
  }) => {
    await verifyLatePlan(page, language, labels, "late-unregistered");
  });

  test(`an appliance discovers a late-unregistered plan with mixed registry entries in ${language}`, async ({
    page,
  }) => {
    await verifyLatePlan(page, language, labels, "late-mixed");
  });

  test(`an appliance discovers a late-placeholder plan with the same registry in ${language}`, async ({
    page,
  }) => {
    await verifyLatePlan(page, language, labels, "late-placeholder");
  });
}

async function verifyLatePlan(page, language, labels, protocol) {
  await addCard(page, "appliances", language, protocol);
  const allowed = page.getByText(labels.allowed, { exact: true });
  const unknown = page.getByText(labels.unknown, { exact: true });
  const status = page.locator("[data-quality-status]");
  // Only a foreign plan is present in the initial state snapshot.
  await expect(allowed).toBeVisible();
  if (protocol === "late-placeholder") {
    await page.evaluate(() => window.publishPlanPlaceholder());
    await expect(allowed).toBeVisible();
  }
  await page.evaluate(() => window.publishLatePlan());
  await expect(status).toHaveText(labels.valid);
  await expect(allowed).toBeVisible();
  await page.evaluate(() => {
    const card = window.card;
    const hass = card._hass;
    const quality = hass.states["sensor.quality"];
    card.hass = {
      ...hass,
      states: {
        ...hass.states,
        "sensor.quality": {
          ...quality,
          attributes: {
            ...quality.attributes,
            planning: {
              ...quality.attributes.planning,
              status: "expired",
              reason: "price_boundary",
            },
          },
        },
      },
    };
    window.recoverLatePlan = () => {
      card.hass = {
        ...hass,
        callWS: () =>
          new Promise((resolve) => {
            window.replyToLatePlan = resolve;
          }),
      };
    };
  });
  await expect(status).toHaveText(labels.expired);
  await expect(unknown).toBeVisible();
  await expect(allowed).toHaveCount(0);
  await page.evaluate(() => window.recoverLatePlan());
  await page.waitForFunction(() => window.replyToLatePlan);
  await expect(status).toHaveText(labels.valid);
  await expect(unknown).toBeVisible();
  await page.evaluate(
    (appliance) =>
      window.replyToLatePlan({
        entry_id: "target-entry",
        revision: 1,
        appliances: [{ ...appliance, recommendation: { allowed: false } }],
      }),
    idleAppliance,
  );
  await expect(page.getByText(labels.declined, { exact: true })).toBeVisible();
}
