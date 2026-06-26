/**
 * V2D-AID · LS4 page screenshot.
 *
 * Drives the running dev server (http://localhost:5173) with Playwright
 * Chromium, logs in as the demo admin, lands on /aid/loom-state, and
 * captures the page with the IN_PROGRESS roll selected so the defect
 * log + add-defect form + live grade preview are all visible.
 */

import { chromium } from "@playwright/test";

const APP = "http://localhost:5173";
const TENANT = "DEMO";
const EMAIL = "admin@demo.local";
const PASSWORD = "demo-admin-pass";
const OUT = "/Users/manikandanrv/development/relai/repo/voice2data_tex_erp/docs/user_manual/screenshots/80-aid-loom-state.png";

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
const page = await context.newPage();
await page.goto(`${APP}/login`);
await page.waitForSelector("text=tenant", { state: "visible", timeout: 5000 }).catch(() => {});
const inputs = page.locator("input");
await inputs.nth(0).fill(TENANT);
await inputs.nth(1).fill(EMAIL);
await inputs.nth(2).fill(PASSWORD);
await page.getByRole("button", { name: /sign in/i }).click();
await page.waitForURL((u) => !u.pathname.includes("/login"), { timeout: 10000 });
await page.waitForTimeout(800);

await page.goto(`${APP}/aid/loom-state`);
await page.waitForLoadState("networkidle").catch(() => {});
await page.waitForTimeout(800);

// Click the IN_PROGRESS roll so we see the live add-defect form +
// defect log + grade preview in the right pane.
const inProgressRow = page.locator("li").filter({ hasText: "IN_PROGRESS" }).first();
if (await inProgressRow.isVisible().catch(() => false)) {
  await inProgressRow.click();
  await page.waitForTimeout(600);
} else {
  const firstRow = page.locator("aside li").first();
  if (await firstRow.isVisible().catch(() => false)) {
    await firstRow.click();
    await page.waitForTimeout(400);
  }
}

await page.screenshot({ path: OUT, fullPage: true });
console.log("✓ LS4 screenshot saved to", OUT);
await browser.close();
