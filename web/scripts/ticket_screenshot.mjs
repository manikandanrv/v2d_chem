import { chromium } from "@playwright/test";
const APP = "http://localhost:5173";
const browser = await chromium.launch();
const ctx = await browser.newContext({ viewport: { width: 480, height: 720 }, deviceScaleFactor: 2 });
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
// Grab token from session storage for the manual fetch
const token = await page.evaluate(() => sessionStorage.getItem("v2dtex.token"));
const r = await page.goto(`${APP}/api/v1/cutting/bundles/3df8084f-d2fa-4ab7-b4d9-45775f091183/ticket`, {
  waitUntil: "networkidle",
});
// The ticket page doesn't need auth via the vite proxy actually — but
// the backend will require it. Add the bearer header for the fetch.
await page.setExtraHTTPHeaders({ Authorization: `Bearer ${token}` });
await page.reload({ waitUntil: "networkidle" });
await page.waitForTimeout(500);
await page.screenshot({ path: "/Users/manikandanrv/development/relai/repo/voice2data_tex_erp/docs/user_manual/screenshots/81-bundle-ticket.png", fullPage: false });
console.log("✓ ticket screenshot saved");
await browser.close();
