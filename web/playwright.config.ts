import { defineConfig, devices } from "@playwright/test";

/**
 * Playwright config for the Goulston customer demo walkthrough.
 *
 * Records a continuous, slowed-down video of the whole Specialty-Chemicals
 * suite. Assumes the API (uvicorn :8000) and the web dev server (vite :5173,
 * proxied to the local API via VITE_PROXY_TARGET) are already running, and
 * that `python -m scripts.seed_goulston_demo` has been run.
 */
export default defineConfig({
  testDir: "./e2e",
  outputDir: "./e2e/.artifacts",
  timeout: 15 * 60 * 1000, // the narrated walkthrough is long
  expect: { timeout: 30 * 1000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.DEMO_BASE_URL || "http://localhost:5173",
    viewport: { width: 1480, height: 900 },
    video: { mode: "on", size: { width: 1480, height: 900 } },
    trace: "off",
    // slowMo makes every interaction viewable for the customer.
    launchOptions: { slowMo: Number(process.env.DEMO_SLOWMO || 550) },
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
  ],
});
