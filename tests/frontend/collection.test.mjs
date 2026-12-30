import { test } from "node:test";
import assert from "node:assert/strict";
import { collection } from "../../frontend/collection.js";
import { dailyEnergy } from "../../frontend/presentation.js";

test("visible capacity accounts for pinned forecast lanes and collection limits without off-by-one errors", () => {
  for (const [limit, pinned] of [
    [12, 2],
    [12, 4],
    [12, 0],
    [20, 0],
    [50, 0],
  ]) {
    for (const count of [limit - 1, limit, limit + 1]) {
      const items = Array.from({ length: count - pinned }, (_, i) => ({
        name: "Device " + i,
      }));
      // A test runner may use either locale as its navigator fallback.
      for (const [language, summary] of [
        ["en", " total · 1 hidden"],
        ["de", " insgesamt · 1 ausgeblendet"],
      ]) {
        const { shown, controls } = collection(
          { _hass: { language } },
          "items",
          items,
          limit - pinned,
          pinned,
        );
        assert.equal(shown.length + pinned, Math.min(limit, count));
        assert.equal(Boolean(controls), count > limit);
        if (count > limit)
          assert.ok(controls.includes(count + summary), controls);
      }
    }
  }
});
test("daily energy localizes units and preserves missing values independently of zero", () => {
  assert.equal(
    dailyEnergy({ language: "de" }, 4.9, 8),
    "Heute 4,9 kWh · morgen 8,0 kWh",
  );
  assert.equal(
    dailyEnergy({ language: "en" }, 0, null),
    "Today 0.0 kWh · tomorrow —",
  );
  assert.equal(
    dailyEnergy({ language: "de" }, undefined, 0),
    "Heute — · morgen 0,0 kWh",
  );
});

test("a shrinking page is clamped in stored navigation state and empty searches stay explicit", () => {
  const card = {
    _hass: { language: "de" },
    _filters: new Map([["loads", { query: "", page: 2 }]]),
  };
  const items = Array.from({ length: 51 }, (_, i) => ({ name: "Load " + i }));
  const last = collection(card, "loads", items, 50);
  assert.equal(last.shown[0].name, "Load 50");
  assert.equal(card._filters.get("loads").page, 1);
  card._filters.set("loads", { query: "none", page: 1 });
  assert.match(collection(card, "loads", items, 50).controls, /Keine Treffer/);
  assert.equal(card._filters.get("loads").page, 0);
});
