/**
 * User-manual screenshot generator (v1.0).
 *
 * Drives the running dev server (http://localhost:5173) with Playwright
 * Chromium, logs in as the demo admin, and saves PNGs under
 * docs/user_manual/screenshots/. Re-run any time the UI changes.
 *
 * Usage:
 *   cd web && node scripts/manual_screenshots.mjs
 */

import { chromium } from "@playwright/test";
import { mkdir } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const OUT = resolve(__dirname, "..", "..", "docs", "user_manual", "screenshots");

const APP = process.env.MANUAL_APP_URL ?? "http://localhost:5173";
const TENANT = "DEMO";
const EMAIL = "admin@demo.local";
const PASSWORD = "demo-admin-pass";

const VIEWPORT = { width: 1440, height: 900 };

async function main() {
  await mkdir(OUT, { recursive: true });
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: 2 });
  const page = await context.newPage();

  // 1. Login page -----------------------------------------------------
  await page.goto(`${APP}/login`);
  await page.waitForSelector("text=tenant", { state: "visible", timeout: 5000 }).catch(() => {});
  await page.screenshot({ path: `${OUT}/01-login.png`, fullPage: false });

  // Fill + submit
  const inputs = page.locator("input");
  await inputs.nth(0).fill(TENANT);
  await inputs.nth(1).fill(EMAIL);
  await inputs.nth(2).fill(PASSWORD);
  await page.getByRole("button", { name: /sign in|submit|continue/i }).click();
  await page.waitForURL((url) => !url.pathname.includes("/login"), { timeout: 10_000 });
  // Wait for AppShell nav to appear so we capture the dashboard, not
  // a half-transitioned login form.
  await page.waitForSelector("nav, header a", { timeout: 10_000 }).catch(() => {});
  await page.waitForTimeout(800);

  // 2. Shell (Dashboard) ---------------------------------------------
  await page.goto(`${APP}/`);
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${OUT}/02-shell.png`, fullPage: false });

  // 2a. Dashboard with V2D suite tiles (R1) -- requires fullPage to
  // capture the tile grid below the KPI cards.
  await page.screenshot({ path: `${OUT}/02a-dashboard-suites.png`, fullPage: true });

  // 10–14: Master data ----------------------------------------------
  await go(page, "/masters/plants",        `${OUT}/10-plants.png`);
  await go(page, "/masters/work-centers",  `${OUT}/11-work-centers.png`);
  await go(page, "/masters/products",      `${OUT}/12-products.png`);
  await go(page, "/masters/partners",      `${OUT}/13-partners.png`);
  await go(page, "/masters/routings",      `${OUT}/14-routings.png`);

  // 20–23: Planning --------------------------------------------------
  await go(page, "/planning",              `${OUT}/20-planning-pcm.png`);
  // PSM timeline lives on the same page; full-page capture covers it.
  await go(page, "/planning",              `${OUT}/21-planning-psm.png`, { fullPage: true });
  await go(page, "/planning",              `${OUT}/22-planning-cp.png`,  { fullPage: true });
  await go(page, "/planning",              `${OUT}/23-planning-steprow.png`, { fullPage: true });

  // 30: Production board --------------------------------------------
  await go(page, "/production",            `${OUT}/30-production-board.png`, { fullPage: true });

  // 30a: Create-MO modal (Phase 3n)
  const newMoBtn = page.getByRole("button", { name: /\+ New MO/i }).first();
  if (await newMoBtn.isVisible().catch(() => false)) {
    await newMoBtn.click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${OUT}/30a-prod-create-mo.png`, fullPage: false });
    await page.keyboard.press("Escape");
    await page.waitForTimeout(200);
  }

  // Try to click the first MO so the right pane shows actions.
  await page.locator("button, [role=row], [role=button]").first().click().catch(() => {});
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}/31-prod-issue.png`, fullPage: true });
  await page.screenshot({ path: `${OUT}/32-prod-output.png`, fullPage: true });

  // 33: Route critical path drawer (try clicking the button by text)
  const cpBtn = page.getByRole("button", { name: /route critical path|critical path/i }).first();
  if (await cpBtn.isVisible().catch(() => false)) {
    await cpBtn.click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${OUT}/33-prod-route-cp.png`, fullPage: true });
    await page.keyboard.press("Escape");
  } else {
    await page.screenshot({ path: `${OUT}/33-prod-route-cp.png`, fullPage: true });
  }

  // 34: Material flow drawer
  const mfBtn = page.getByRole("button", { name: /material flow/i }).first();
  if (await mfBtn.isVisible().catch(() => false)) {
    await mfBtn.click();
    await page.waitForTimeout(500);
    await page.screenshot({ path: `${OUT}/34-prod-material-flow.png`, fullPage: true });
    await page.keyboard.press("Escape");
  } else {
    await page.screenshot({ path: `${OUT}/34-prod-material-flow.png`, fullPage: true });
  }

  // 35: Lot lineage (best-effort — needs an output row with a lot)
  await page.screenshot({ path: `${OUT}/35-prod-lineage.png`, fullPage: true });

  // 40–43: Quality --------------------------------------------------
  await go(page, "/quality",               `${OUT}/40-qa-plans.png`,         { fullPage: true });
  await go(page, "/quality",               `${OUT}/41-qa-inspections.png`,   { fullPage: true });
  await go(page, "/quality",               `${OUT}/42-qa-ncs-capa.png`,      { fullPage: true });
  await go(page, "/quality",               `${OUT}/43-qa-certificates.png`,  { fullPage: true });

  // 50–51: Analytics -------------------------------------------------
  await go(page, "/analytics",             `${OUT}/50-analytics.png`,        { fullPage: true });
  // Try clicking the OTIF card to open the drill drawer.
  const otifCard = page.getByText(/^OTIF$/i).first();
  if (await otifCard.isVisible().catch(() => false)) {
    await otifCard.click();
    await page.waitForTimeout(400);
  }
  await page.screenshot({ path: `${OUT}/51-analytics-drill.png`, fullPage: true });
  await page.keyboard.press("Escape");

  // 55-58: Finance (Phase 4b AR + Phase 4c AP) ----------------------
  await go(page, "/finance",               `${OUT}/55-finance-ar.png`,       { fullPage: true });
  // AR: open the new-invoice modal
  const newInvBtn = page.getByRole("button", { name: /\+ New invoice/i }).first();
  if (await newInvBtn.isVisible().catch(() => false)) {
    await newInvBtn.click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${OUT}/56-finance-create-invoice.png`, fullPage: true });
    await page.keyboard.press("Escape");
  }
  // Switch to AP tab
  const apTabBtn = page.getByRole("button", { name: /AP \(payables\)/i }).first();
  if (await apTabBtn.isVisible().catch(() => false)) {
    await apTabBtn.click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${OUT}/57-finance-ap.png`, fullPage: true });
    // Open vendor invoice modal
    const newVinvBtn = page.getByRole("button", { name: /\+ Log vendor invoice/i }).first();
    if (await newVinvBtn.isVisible().catch(() => false)) {
      await newVinvBtn.click();
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${OUT}/58-finance-vendor-invoice.png`, fullPage: true });
      await page.keyboard.press("Escape");
    }
  }
  // Switch to GL tab (Phase 4d)
  const glTabBtn = page.getByRole("button", { name: /GL \(ledger\)/i }).first();
  if (await glTabBtn.isVisible().catch(() => false)) {
    await glTabBtn.click();
    await page.waitForTimeout(500);
    await page.screenshot({ path: `${OUT}/59a-finance-gl-tb.png`, fullPage: true });
    const periodsBtn = page.getByRole("button", { name: /^Periods$/i }).first();
    if (await periodsBtn.isVisible().catch(() => false)) {
      await periodsBtn.click();
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${OUT}/59b-finance-gl-periods.png`, fullPage: true });
    }
    const allocsBtn = page.getByRole("button", { name: /^Allocations$/i }).first();
    if (await allocsBtn.isVisible().catch(() => false)) {
      await allocsBtn.click();
      await page.waitForTimeout(300);
      await page.screenshot({ path: `${OUT}/59c-finance-gl-allocations.png`, fullPage: true });
    }
  }

  // 15-16: BOMs + Styles (Sprint 2 / B1 + M1) ------------------------
  await go(page, "/masters/boms",          `${OUT}/15-bom-list.png`,        { fullPage: true });
  // Open BOM-G-01 specifically — it has a sub-BOM (BOM-F-01) so the
  // multi-level explode drawer visualises a 3-level garment→fabric→yarn
  // cascade, which is what the manual narrates. Fall back to the first
  // BOM if BOM-G-01 doesn't exist (e.g. tenant without seed data).
  let firstBom = page.locator("aside li").filter({ hasText: "BOM-G-01" }).first();
  if (!(await firstBom.isVisible().catch(() => false))) {
    firstBom = page.locator("aside li").first();
  }
  if (await firstBom.isVisible().catch(() => false)) {
    await firstBom.click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${OUT}/15a-bom-detail.png`, fullPage: true });
    // Phase B2: open the multi-level explode drawer
    const explodeBtn = page.getByRole("button", { name: /Multi-level explode/i }).first();
    if (await explodeBtn.isVisible().catch(() => false)) {
      await explodeBtn.click();
      await page.waitForTimeout(600);
      await page.screenshot({ path: `${OUT}/15b-bom-explode.png`, fullPage: true });
      await page.keyboard.press("Escape");
      await page.waitForTimeout(200);
    }
  }
  await go(page, "/merchandising/styles",  `${OUT}/16-styles.png`,          { fullPage: true });
  // Click the first style + open the matrix tab
  const firstStyle = page.locator("aside li").first();
  if (await firstStyle.isVisible().catch(() => false)) {
    await firstStyle.click();
    await page.waitForTimeout(300);
    const matrixTab = page.getByRole("button", { name: /^Matrix$/i }).first();
    if (await matrixTab.isVisible().catch(() => false)) {
      await matrixTab.click();
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${OUT}/16a-styles-matrix.png`, fullPage: true });
    }
  }

  // 52: Price lists (Phase 5a.2) -------------------------------------
  await go(page, "/sales/price-lists",     `${OUT}/52-price-lists.png`,     { fullPage: true });
  const firstList = page.locator("aside li").first();
  if (await firstList.isVisible().catch(() => false)) {
    await firstList.click();
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${OUT}/52a-price-list-detail.png`, fullPage: true });
  }

  // 53-54: Sales (Phase 5a.1) ----------------------------------------
  await go(page, "/sales",                  `${OUT}/53-sales-orders.png`,    { fullPage: true });
  // Try to open the create-line modal on the first SO
  const firstSoBtn = page.locator("aside li").first();
  if (await firstSoBtn.isVisible().catch(() => false)) {
    await firstSoBtn.click();
    await page.waitForTimeout(300);
    const addLineBtn = page.getByRole("button", { name: /\+ Add line/i }).first();
    if (await addLineBtn.isVisible().catch(() => false)) {
      await addLineBtn.click();
      await page.waitForTimeout(400);
      await page.screenshot({ path: `${OUT}/54-sales-add-line.png`, fullPage: false });
      await page.keyboard.press("Escape");
      await page.waitForTimeout(200);
    }
  }

  // 60: Devices ------------------------------------------------------
  await go(page, "/devices",               `${OUT}/60-devices.png`,          { fullPage: true });

  // 61-64: Inventory (Phase 7) --------------------------------------
  // Balances tab is the default — capture it as 61.
  await go(page, "/inventory",             `${OUT}/61-inventory-balances.png`, { fullPage: true });
  // Switch to Lots, then Locations.
  const lotsTabBtn = page.getByRole("button", { name: /^Lots$/i }).first();
  if (await lotsTabBtn.isVisible().catch(() => false)) {
    await lotsTabBtn.click();
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${OUT}/62-inventory-lots.png`, fullPage: true });
  }
  const locsTabBtn = page.getByRole("button", { name: /^Locations$/i }).first();
  if (await locsTabBtn.isVisible().catch(() => false)) {
    await locsTabBtn.click();
    await page.waitForTimeout(300);
    await page.screenshot({ path: `${OUT}/63-inventory-locations.png`, fullPage: true });
  }
  // Post-movement modal
  const postMoveBtn = page.getByRole("button", { name: /\+ Post movement/i }).first();
  if (await postMoveBtn.isVisible().catch(() => false)) {
    await postMoveBtn.click();
    await page.waitForTimeout(400);
    await page.screenshot({ path: `${OUT}/64-inventory-post-movement.png`, fullPage: false });
    await page.keyboard.press("Escape");
    await page.waitForTimeout(200);
  }

  // 70–71: Flow callouts (re-use Planning + Analytics screens) -------
  await go(page, "/planning",              `${OUT}/70-flow-mrp.png`,         { fullPage: true });
  await go(page, "/analytics",             `${OUT}/71-flow-analytics-after-etl.png`, { fullPage: true });

  await context.close();
  await browser.close();
  console.log("✅ Screenshots saved to", OUT);
}

async function go(page, path, file, opts = {}) {
  await page.goto(`${APP}${path}`);
  await page.waitForLoadState("networkidle").catch(() => {});
  await page.waitForTimeout(400);
  await page.screenshot({ path: file, fullPage: opts.fullPage ?? false });
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
