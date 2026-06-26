/**
 * Convert the standalone USER_MANUAL.html into a print-ready PDF.
 *
 * Pandoc + weasyprint isn't a working combo on this box; we already
 * have Playwright Chromium installed for screenshots, so we use it
 * directly. Outputs ``Voice2Data_ERP_User_Manual_v1.0.pdf`` next to
 * the HTML file.
 */

import { chromium } from "@playwright/test";
import { readFile, writeFile } from "node:fs/promises";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const HTML = resolve(__dirname, "..", "..", "docs", "user_manual", "USER_MANUAL.html");
const OUT = resolve(__dirname, "..", "..", "docs", "user_manual", "V2D-ERP_User_Manual_v1.4.pdf");

const STYLE = `
<style>
  body {
    font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI",
      Roboto, sans-serif;
    color: #0f172a;
    max-width: 920px;
    margin: 0 auto;
    padding: 0 8px;
    line-height: 1.55;
    font-size: 11pt;
  }
  h1 { font-size: 22pt; border-bottom: 2px solid #6671ff; padding-bottom: 8px; margin-top: 28pt; }
  h2 { font-size: 16pt; color: #1f2272; margin-top: 22pt; }
  h3 { font-size: 13pt; color: #1f2272; }
  h1, h2, h3 { page-break-after: avoid; }
  img { max-width: 100%; height: auto; display: block; margin: 14px auto;
        border: 1px solid #cbd5e1; border-radius: 6px; }
  figure { page-break-inside: avoid; }
  pre, code { font-family: "JetBrains Mono", "SF Mono", monospace; font-size: 9.5pt; }
  pre { background: #f1f5f9; padding: 10px 12px; border-radius: 6px;
        border: 1px solid #e2e8f0; overflow-x: auto; page-break-inside: avoid; }
  code { background: #f1f5f9; padding: 1px 5px; border-radius: 3px; }
  pre code { background: transparent; padding: 0; }
  table { border-collapse: collapse; margin: 10px 0; font-size: 10pt; width: 100%;
          page-break-inside: avoid; }
  th, td { border: 1px solid #cbd5e1; padding: 6px 9px; text-align: left;
           vertical-align: top; }
  th { background: #f1f5f9; }
  blockquote { border-left: 3px solid #fbbf24; background: #fffbeb;
               margin: 10px 0; padding: 6px 14px; color: #78350f; }
  blockquote p { margin: 4px 0; }
  hr { border: none; border-top: 1px solid #e2e8f0; margin: 22pt 0; }
  .title { font-size: 26pt; font-weight: 700; color: #1f2272; }
  .subtitle { font-size: 14pt; color: #64748b; margin-top: 4px; }
  .date { color: #94a3b8; font-size: 10pt; margin-top: 12px; }
  header.title-block { padding: 0; margin-bottom: 24pt; }
  /* Cover page styling: pandoc emits an h1.title we don't want twice */
  body > header.title-block { text-align: left; padding-bottom: 18pt;
                              border-bottom: 3px solid #6671ff; }
  @page { size: A4; margin: 18mm 16mm; }
</style>
`;

async function main() {
  let html = await readFile(HTML, "utf8");
  // Inject our stylesheet right before </head>; pandoc emits a basic style block.
  html = html.replace("</head>", `${STYLE}\n</head>`);
  await writeFile(HTML, html, "utf8");

  const browser = await chromium.launch();
  const ctx = await browser.newContext();
  const page = await ctx.newPage();
  await page.goto("file://" + HTML, { waitUntil: "networkidle" });
  await page.emulateMedia({ media: "print" });
  await page.pdf({
    path: OUT,
    format: "A4",
    printBackground: true,
    margin: { top: "18mm", right: "16mm", bottom: "18mm", left: "16mm" },
    displayHeaderFooter: true,
    headerTemplate: `<div style="font-size:8pt;color:#94a3b8;width:100%;text-align:right;padding-right:16mm;">V2D-ERP · User Manual v1.4</div>`,
    footerTemplate: `<div style="font-size:8pt;color:#94a3b8;width:100%;text-align:center;">Page <span class="pageNumber"></span> of <span class="totalPages"></span></div>`,
  });
  await browser.close();
  console.log("✅ PDF saved to", OUT);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
