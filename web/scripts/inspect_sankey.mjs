/**
 * One-shot inspection script — opens the material-flow drawer for the
 * first RELEASED MO and writes a tight screenshot of just the SVG
 * canvas + reports back the SVG width/height attributes so we can
 * confirm the layout sizing.
 */

import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(__dirname, "..", "..", "docs", "user_manual", "screenshots");

const APP = "http://localhost:5173";

async function main() {
  await mkdir(OUT, { recursive: true });
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 2,
  });
  const page = await ctx.newPage();
  await page.goto(`${APP}/login`);
  await page.locator("input").nth(0).fill("DEMO");
  await page.locator("input").nth(1).fill("admin@demo.local");
  await page.locator("input").nth(2).fill("demo-admin-pass");
  await page.getByRole("button", { name: /sign in/i }).click();
  await page.waitForURL((u) => !u.pathname.includes("/login"), { timeout: 10_000 });
  await page.goto(`${APP}/production`);
  await page.waitForLoadState("networkidle");
  await page.waitForTimeout(800);

  // Click the first non-DRAFT MO
  await page.locator("button, [role=button]").first().click().catch(() => {});
  await page.waitForTimeout(400);
  // Open material flow drawer
  const mfBtn = page.getByRole("button", { name: /material flow/i }).first();
  await mfBtn.click();
  await page.waitForTimeout(900);

  // Capture the drawer body
  const drawer = page.locator("[role=dialog], .fixed.inset-0").last();
  await drawer.screenshot({ path: `${OUT}/zz-mf-drawer.png` });

  // Report SVG metrics
  const svg = page.locator("svg[role=img][aria-label='Material flow sankey']").first();
  const bbox = await svg.boundingBox();
  const w = await svg.getAttribute("width");
  const h = await svg.getAttribute("height");
  const linkCount = await page.locator("svg path[stroke]").count();
  console.log(JSON.stringify({ svgAttr: { w, h }, bbox, linkCount }, null, 2));

  await browser.close();
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
