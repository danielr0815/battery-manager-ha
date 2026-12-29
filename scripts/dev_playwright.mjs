import base from "../playwright.config.mjs";

// The local runner owns a private loopback server for each run. Keep CI's
// server and test output independent even when an old job is cancelled.
export default {
  ...base,
  testDir: "../tests/browser",
  webServer: undefined,
  use: { ...base.use, baseURL: "http://127.0.0.1:" + process.env.BM_DEV_PORT },
};
