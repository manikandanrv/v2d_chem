/**
 * Capture the new CRUD affordances after the May-2026 round-out:
 *   90-pricelists-crud.png — Edit list · Delete · per-entry Edit/Delete
 *   91-boms-crud.png       — Edit BOM · Delete BOM · per-line Edit/Delete
 *   92-sales-crud.png      — DRAFT SO with Delete SO · per-line Delete
 *   93-production-crud.png — DRAFT MO with Delete MO button
 *   94-styles-crud.png     — Delete style button
 */
import { chromium } from "@playwright/test";

const APP = "http://localhost:5173";
const SHOTS = "/Users/manikandanrv/development/relai/repo/voice2data_tex_erp/docs/user_manual/screenshots";

const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
const page = await ctx.newPage();
await page.goto(`${APP}/login`);
await page.waitForSelector("text=tenant", { timeout: 5000 }).catch(() => {});
const inputs = page.locator("input");
await inputs.nth(0).fill("DEMO");
await inputs.nth(1).fill("admin@demo.local");
await inputs.nth(2).fill("demo-admin-pass");
await page.getByRole("button", { name: /sign in/i }).click();
await page.waitForURL((u) => !u.pathname.includes("/login"), { timeout: 10000 });
await page.waitForTimeout(800);

async function pageShot(path, file) {
  await page.goto(`${APP}${path}`);
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(800);
  // Click the first row in the left list, if any, to surface the
  // detail panel where most of the new buttons live.
  const firstRow = page.locator("aside li").first();
  if (await firstRow.isVisible().catch(() => false)) {
    await firstRow.click();
    await page.waitForTimeout(500);
  }
  await page.screenshot({ path: `${SHOTS}/${file}`, fullPage: false });
  console.log(`✓ ${file}`);
}

await pageShot("/sales/price-lists", "90-pricelists-crud.png");
await pageShot("/masters/boms", "91-boms-crud.png");
await pageShot("/sales", "92-sales-crud.png");
await pageShot("/production", "93-production-crud.png");
await pageShot("/merchandising/styles", "94-styles-crud.png");

await browser.close();
