import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  testMatch: "screenshots.spec.js",
  timeout: 60_000,
  retries: 0,
  use: {
    headless: true,
    baseURL: "http://127.0.0.1:4173",
    viewport: { width: 1280, height: 900 },
    deviceScaleFactor: 2,
    launchOptions: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE
      ? { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE }
      : undefined,
  },
  webServer: {
    command: "node harness/server.mjs",
    url: "http://127.0.0.1:4173/harness/",
    reuseExistingServer: !process.env.CI,
    timeout: 30_000,
  },
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
});
