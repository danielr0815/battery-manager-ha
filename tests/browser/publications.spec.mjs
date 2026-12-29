import { test, expect } from "@playwright/test";
import { applianceFixture } from "../frontend/appliances-fixture.mjs";

test("100 unrelated HA updates leave an open history intact with 5000 other entities", async ({
  page,
}) => {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
  await page.evaluate((payload) => {
    const card = document.createElement("battery-manager-appliances-card");
    card.setConfig({ view: "full", entry_id: "plant" });
    const states = Object.fromEntries(
      Array.from({ length: 5000 }, (_, i) => [
        "sensor.other_" + i,
        { state: "0", attributes: {} },
      ]),
    );
    states["sensor.washer"] = {
      state: "running",
      attributes: { entry_id: "plant", appliance_id: "washer", revision: 1 },
    };
    payload.appliances[0].learning.history = Array(30).fill(
      payload.appliances[0].learning.history[0],
    );
    card.hass = {
      language: "de",
      states,
      entities: {
        "sensor.washer": {
          platform: "battery_manager",
          config_entry_id: "plant",
        },
      },
      callWS: async () => payload,
    };
    document.querySelector("#host").append(card);
    window.initialStates = states;
    window.card = card;
  }, applianceFixture);
  const history = page.locator('[data-view-key="history-washer"]');
  await history.locator("summary").press("Enter");
  await expect(history).toHaveAttribute("open", "");
  const measure = () =>
    history.evaluate(async (details) => {
      const scroller = details.querySelector(".table-scroll");
      scroller.scrollTop = 240;
      const before = scroller.scrollTop;
      const card = window.card;
      let scans = 0,
        renders = 0;
      const render = card._render.bind(card);
      card._render = () => {
        renders++;
        render();
      };
      const states = new Proxy(card._hass.states, {
        ownKeys(obj) {
          scans++;
          return Reflect.ownKeys(obj);
        },
      });
      const start = performance.now();
      for (let i = 0; i < 100; i++) {
        states["sensor.other_" + i] = { state: "1", attributes: {} };
        card.hass = { ...card._hass, states };
        await Promise.resolve();
      }
      return {
        durationMs: performance.now() - start,
        scans,
        renders,
        before,
        after: scroller.scrollTop,
        focused:
          details.querySelector("summary") === card.shadowRoot.activeElement,
      };
    });
  const result = await measure();
  console.log("Publication benchmark", JSON.stringify(result));
  expect(result).toMatchObject({
    renders: 0,
    scans: 0,
    before: 240,
    after: 240,
    focused: true,
  });
  // Legacy hosts do not announce additions. Measure this path separately
  // so its discovery cost cannot be mistaken for the normal HA path.
  await page.evaluate(() => {
    const legacy = { ...window.card._hass, states: window.initialStates };
    delete legacy.entities;
    window.card.hass = legacy;
  });
  const fallback = await measure();
  console.log(
    "Publication benchmark without registry",
    JSON.stringify(fallback),
  );
  expect(fallback).toMatchObject({
    renders: 0,
    before: 240,
    after: 240,
    focused: true,
  });
});
