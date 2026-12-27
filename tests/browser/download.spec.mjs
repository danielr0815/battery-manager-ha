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

test("Download retries distinguish transport failures from private not_found responses", async ({
  page,
}) => {
  await page.goto("/tests/browser/harness.html");
  await page.waitForFunction(() => window.ready);
  await page.evaluate(() => {
    window.panel = document.createElement("battery-manager-download");
    document.body.append(window.panel);
    window.session = {
      language: "de",
      user: { id: "owner" },
      connection: {},
      callWS: () =>
        new Promise((resolve, reject) => {
          window.failDownload = reject;
        }),
    };
    window.panel.hass = window.session;
  });
  const button = page.getByRole("button"),
    status = page.getByRole("status");
  for (const language of ["de", "en"]) {
    await page.evaluate((language) => {
      window.panel.hass = { ...window.session, language };
    }, language);
    await button.click();
    await page.evaluate(() => window.failDownload(new Error("private data")));
    await expect(status).toHaveText(
      language === "de"
        ? "Download fehlgeschlagen. Bitte erneut versuchen."
        : "Download failed. Please try again.",
    );
    await button.click();
    await expect(status).toBeEmpty();
    await page.evaluate(() =>
      window.failDownload({ code: "not_found", message: "private data" }),
    );
    await expect(status).toHaveText(
      language === "de"
        ? "Der Link ist abgelaufen oder gehört zu einem anderen Konto."
        : "This link has expired or belongs to another account.",
    );
  }
});
