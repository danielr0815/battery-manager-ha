import { test, expect } from "@playwright/test";
test("Downloads are discarded across logout even for the same account", async ({
  page,
}) => {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
  await page.evaluate(() => {
    const panel = document.createElement("battery-manager-download");
    document.body.append(panel);
    panel.route = { path: "/sample" };
    window.account = {
      language: "de",
      user: { id: "owner" },
      connection: {},
      callWS: ({ key }) =>
        new Promise((resolve) => {
          window.finish = () => resolve({ name: key + ".txt", content: "42" });
        }),
    };
    panel.hass = window.account;
    window.panel = panel;
    window.downloads = [];
    HTMLAnchorElement.prototype.click = function () {
      window.downloads.push(this.download);
    };
  });
  const button = page.getByRole("button", { name: "Export herunterladen" });
  await button.click();
  await page.evaluate(() => {
    window.panel.hass = null;
  });
  await expect(button).toHaveCount(0);
  await page.evaluate(() => {
    window.panel.hass = window.account;
    window.finish();
  });
  expect(await page.evaluate(() => window.downloads)).toEqual([]);
  await button.click();
  await page.evaluate(() => window.finish());
  await expect(page.getByRole("status")).toHaveText("Download gestartet.");
  expect(await page.evaluate(() => window.downloads)).toEqual(["sample.txt"]);
});
