import { spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { readFile } from "node:fs/promises";
import { createInterface } from "node:readline";
import { expect, test } from "@playwright/test";

const project = new URL("../../", import.meta.url);

async function startHomeAssistant() {
  const password = randomBytes(24).toString("base64url");
  const child = spawn(".venv/bin/python", ["-m", "scripts.panel_fixture"], {
    cwd: project,
    env: { ...process.env, BM_TEST_PASSWORD: password },
    stdio: ["ignore", "pipe", "inherit"],
  });
  const closed = new Promise((resolve) => child.once("close", resolve));
  async function stop() {
    if (child.exitCode === null && child.signalCode === null)
      child.kill("SIGTERM");
    const force = setTimeout(() => child.kill("SIGKILL"), 10000);
    try {
      await closed;
    } finally {
      clearTimeout(force);
    }
  }
  try {
    const origin = await new Promise((resolve, reject) => {
      const lines = createInterface({ input: child.stdout });
      const timeout = setTimeout(
        () => reject(new Error("Local HA startup timed out")),
        50000,
      );
      child.once("error", reject);
      child.once("exit", (code) => {
        clearTimeout(timeout);
        reject(new Error(`Local HA exited before startup (${code})`));
      });
      lines.on("line", (line) => {
        const ready = /^READY (http:\/\/127\.0\.0\.1:\d+)$/.exec(line);
        if (!ready) return;
        clearTimeout(timeout);
        resolve(ready[1]);
      });
    });
    return { origin, password, stop };
  } catch (error) {
    await stop();
    throw error;
  }
}

test("real HA sidebar opens the versioned panel and retains navigation across reload", async ({
  page,
}) => {
  test.setTimeout(110000);
  const { version } = JSON.parse(
    await readFile(
      new URL("custom_components/battery_manager/manifest.json", project),
      "utf8",
    ),
  );
  const fixture = await startHomeAssistant();
  try {
    // All credentials and states belong exclusively to this one disposable HA.
    const errors = [];
    const resources = new Set();
    page.on("pageerror", (error) => {
      if (error.stack?.includes("battery-manager-forecast-card.js"))
        errors.push(error.message);
    });
    page.on("response", (response) => {
      const url = new URL(response.url());
      if (
        url.pathname === "/battery_manager/battery-manager-forecast-card.js" &&
        response.ok()
      )
        resources.add(url.searchParams.get("v"));
    });
    await page.route("**/*", (route) =>
      new URL(route.request().url()).origin === fixture.origin
        ? route.continue()
        : route.abort(),
    );
    await page.setViewportSize({ width: 1280, height: 900 });
    const base = `${fixture.origin}/battery-manager`;
    await page.goto(base);
    await page.getByLabel(/^(username|benutzername)$/i).fill("operator");
    await page.getByLabel(/^(password|passwort)$/i).fill(fixture.password);
    await page.getByRole("button", { name: /^(log in|anmelden)$/i }).click();
    const panel = page.locator("battery-manager-panel");
    const menu = page.locator('ha-sidebar a[href="/battery-manager"]');
    await expect(panel).toBeVisible({ timeout: 20000 });
    await expect(menu).toHaveCount(1);
    await expect(menu).toBeVisible();
    await expect(panel).toContainText(/62\s*%/);
    const flow = panel.locator(".energy .flow");
    await expect(flow).toBeVisible();
    await expect(flow.locator(".meter.pv strong")).toHaveText(/420\s*W/);
    await expect(flow.locator(".meter.house strong")).toHaveText(/740\s*W/);
    await expect(flow.locator(".meter.grid strong")).toHaveText(/^20\s*W$/);
    await expect(flow.locator(".meter.power")).toContainText(
      /discharging|entladen/i,
    );
    await expect(flow.locator(".meter.power strong")).toHaveText(/300\s*W/);
    await expect(flow.locator(".wire[marker-end]")).toHaveCount(3);
    await expect(flow.locator(".wire.house[marker-start]")).toHaveCount(1);
    await expect(panel.locator(".bm-plan")).toBeVisible();
    expect([...resources]).toEqual([version]);
    await panel.locator('a[href="/battery-manager/plan"]').first().click();
    await expect(page).toHaveURL(base + "/plan");
    await expect(panel.locator(".bm-plan nav")).toBeVisible();
    await page.goBack();
    await expect(page).toHaveURL(base);
    await expect(panel).toContainText(/62\s*%/);
    await page.goto(base + "/plan");
    await expect(panel.locator(".bm-plan nav")).toBeVisible({ timeout: 15000 });
    await page.reload();
    await expect(panel.locator(".bm-plan nav")).toBeVisible({ timeout: 15000 });
    await expect(menu).toHaveCount(1);
    await menu.click();
    await expect(page).toHaveURL(base);
    await expect(panel).toContainText(/62\s*%/);
    await page.setViewportSize({ width: 390, height: 844 });
    await panel.locator("ha-menu-button").click();
    await expect(menu).toBeInViewport();
    expect(errors).toEqual([]);
  } finally {
    await fixture.stop();
  }
});
