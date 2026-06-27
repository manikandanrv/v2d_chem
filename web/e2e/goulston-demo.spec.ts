import { test, expect, Page } from "@playwright/test";

/**
 * Goulston Specialty-Chemicals — customer demo walkthrough.
 *
 * A single, continuous, narrated video that signs in as different people
 * (R&D, QA, Manufacturing, Regulatory) and walks every V2D-CHM module:
 * formulation lifecycle + multi-function approval, batch manufacturing,
 * QA release + COA, regulatory docs, technical service, the lab /
 * experimentation workbench, the embedded-AI recommendation inbox, and the
 * specialty analytics dashboard.
 *
 * Prereq: API + web running, and `python -m scripts.seed_goulston_demo`.
 */

const TENANT = "GOULSTON";
const PASSWORD = "goulston-demo";
const USERS = {
  rnd: "rnd@goulston.local",
  qa: "qa@goulston.local",
  mfg: "mfg@goulston.local",
  reg: "reg@goulston.local",
};
// Unique formula code for this run so the demo is repeatable.
const FORMULA_CODE = `FL-DEMO-${Date.now().toString().slice(-6)}`;

// ── presentation helpers ──────────────────────────────────────────────────
async function banner(page: Page, title: string, subtitle = "", ms = 2600) {
  await page.evaluate(
    ([t, s]) => {
      let el = document.getElementById("v2d-demo-caption");
      if (!el) {
        el = document.createElement("div");
        el.id = "v2d-demo-caption";
        el.style.cssText =
          "position:fixed;left:50%;transform:translateX(-50%);bottom:28px;z-index:99999;" +
          "pointer-events:none;" + // never intercept clicks on the app beneath
          "background:rgba(15,23,42,.92);color:#fff;padding:14px 26px;border-radius:12px;" +
          "font:600 18px/1.4 system-ui,sans-serif;box-shadow:0 8px 30px rgba(0,0,0,.35);" +
          "max-width:80vw;text-align:center;border:1px solid rgba(255,255,255,.12)";
        document.body.appendChild(el);
      }
      el.innerHTML =
        `<div>${t}</div>` +
        (s ? `<div style="margin-top:4px;font:400 14px/1.4 system-ui;color:#cbd5e1">${s}</div>` : "");
    },
    [title, subtitle],
  );
  await page.waitForTimeout(ms);
}

async function persona(page: Page, who: keyof typeof USERS, name: string, role: string) {
  await page.evaluate(() => {
    try { sessionStorage.clear(); localStorage.clear(); } catch { /* pre-nav */ }
  });
  await page.goto("/login");
  await page.getByRole("textbox", { name: "Tenant code" }).fill(TENANT);
  await page.getByRole("textbox", { name: "Email" }).fill(USERS[who]);
  await page.getByRole("textbox", { name: "Password" }).fill(PASSWORD);
  await banner(page, `Signing in as ${name}`, role, 1800);
  // Retry the submit a couple of times — guards against a click landing
  // before the React handler is wired at slow-motion speeds.
  const signIn = page.getByRole("button", { name: "Sign in" });
  for (let attempt = 0; attempt < 3; attempt++) {
    await signIn.click();
    try {
      await page.waitForURL((u) => !u.pathname.endsWith("/login"), { timeout: 10000 });
      break;
    } catch {
      if (attempt === 2) throw new Error(`login did not navigate for ${USERS[who]}`);
    }
  }
  await page.waitForTimeout(900);
}

async function gotoModule(page: Page, path: string, title: string, subtitle = "") {
  await page.goto(path);
  await page.waitForTimeout(700);
  await banner(page, title, subtitle);
}

async function approveRole(page: Page, role: string) {
  const card = page.locator("div.rounded.border.border-slate-200.p-2").filter({ hasText: role });
  await banner(page, `${role} sign-off`, "Each function reviews and approves the revision", 1500);
  await card.getByRole("button", { name: "Approve" }).click();
  await page.waitForTimeout(1200);
}

async function openDemoRevision(page: Page) {
  await page.getByRole("row").filter({ hasText: FORMULA_CODE }).getByRole("button", { name: "Revisions" }).click();
  await page.waitForTimeout(800);
  await page.getByRole("button", { name: "Open" }).first().click();
  await page.waitForTimeout(900);
}

// ── the walkthrough ───────────────────────────────────────────────────────
test("Goulston specialty-chemicals end-to-end demo", async ({ page }) => {
  test.setTimeout(15 * 60 * 1000);

  // Scene 0 — title
  await page.goto("/login");
  await banner(
    page,
    "V2D-ERP — Specialty Chemicals edition for Goulston",
    "Formulation · Batch · QA Release · Regulatory · Lab · Embedded AI",
    3200,
  );

  // ── Scene 1 — R&D creates and submits a new formula ───────────────────────
  await persona(page, "rnd", "Dr. Anita Rao", "Research & Development");
  await gotoModule(page, "/chem/formulations", "Formulation Lifecycle Management",
    "R&D authors a new controlled formula");
  await page.getByRole("button", { name: "New formula" }).click();
  await page.waitForTimeout(600);
  await page.getByPlaceholder("FML-LUBE").fill(FORMULA_CODE);
  await page.getByPlaceholder("Fiber Lubricant").fill("Fiber Lubricant — demo");
  await banner(page, "Creating formula master", FORMULA_CODE, 1600);
  await page.getByRole("button", { name: "Create" }).click();
  await page.waitForTimeout(1200);

  await page.getByRole("row").filter({ hasText: FORMULA_CODE }).getByRole("button", { name: "Revisions" }).click();
  await page.waitForTimeout(800);
  await banner(page, "Adding revision 1", "Confidential, revision-controlled formula", 1600);
  await page.getByRole("button", { name: "New revision" }).click();
  await page.waitForTimeout(1200);
  await page.getByRole("button", { name: "Open" }).first().click();
  await page.waitForTimeout(900);
  await banner(page, "Submitting for cross-functional review",
    "Routes to R&D, QA, Manufacturing & Regulatory", 2000);
  await page.getByRole("button", { name: "Submit for review" }).click();
  await page.waitForTimeout(1200);
  await approveRole(page, "RND");

  // ── Scene 2 — QA reviews & approves ───────────────────────────────────────
  await persona(page, "qa", "Priya Menon", "Quality Assurance — Reviewer / Approver");
  await gotoModule(page, "/chem/formulations", "QA review",
    "Quality signs off the formula revision");
  await openDemoRevision(page);
  await approveRole(page, "QA");

  // ── Scene 3 — Manufacturing approves + tours batch manufacturing ──────────
  await persona(page, "mfg", "Sam Carter", "Manufacturing — Reviewer / Approver");
  await gotoModule(page, "/chem/formulations", "Manufacturing review",
    "Manufacturing confirms the formula is producible");
  await openDemoRevision(page);
  await approveRole(page, "MANUFACTURING");
  await gotoModule(page, "/chem/batch-orders", "Controlled Batch Manufacturing",
    "Approved formulas drive batch orders, charging & genealogy");
  await page.waitForTimeout(2400);

  // ── Scene 4 — Regulatory approves → revision APPROVED ─────────────────────
  await persona(page, "reg", "Lena Vogt", "Regulatory — Reviewer / Approver");
  await gotoModule(page, "/chem/formulations", "Regulatory review",
    "Final sign-off promotes the revision to APPROVED");
  await openDemoRevision(page);
  await approveRole(page, "REGULATORY");
  await banner(page, "Formula APPROVED ✓",
    "All four functions have signed off — ready to manufacture", 2600);
  await gotoModule(page, "/chem/regulatory", "Regulatory & Document Compliance",
    "Controlled SDS / TDS / labels / declarations");
  await page.waitForTimeout(2200);

  // ── Scene 5 — QA release gate + COA ───────────────────────────────────────
  await persona(page, "qa", "Priya Menon", "QA — release gate & COA");
  await gotoModule(page, "/chem/qa-release", "Quality Assurance Release",
    "Batches stay in quarantine until QA approves");
  await page.waitForTimeout(1200);
  await banner(page, "Start testing", "Move the batch lot to UNDER_TEST", 1600);
  await page.getByRole("button", { name: "Start testing" }).first().click();
  await page.waitForTimeout(1400);
  await banner(page, "Approve release", "Approval flips the lot to RELEASED & shippable", 1800);
  await page.getByRole("button", { name: "Approve" }).first().click();
  await page.waitForTimeout(1400);
  await banner(page, "Generate COA", "Certificate of Analysis from the approved release", 1800);
  await page.getByRole("button", { name: "Generate COA" }).first().click();
  await page.waitForTimeout(2000);

  // ── Scene 6 — Technical service & complaints ──────────────────────────────
  await gotoModule(page, "/chem/tech-service", "Customer Technical Service",
    "Complaints linked to lot genealogy for root-cause");
  await page.waitForTimeout(2200);

  // ── Scene 7 — Lab / experimentation ───────────────────────────────────────
  await gotoModule(page, "/chem/lab", "Laboratory & Application Development",
    "Projects, trials and experiment runs — the R&D workbench");
  await page.waitForTimeout(2600);

  // ── Scene 8 — Embedded AI recommendation inbox ────────────────────────────
  await gotoModule(page, "/chem/ai-inbox", "Embedded AI — recommendation inbox",
    "SDS change-detection, predictive yield & flush scheduling");
  await page.waitForTimeout(1600);
  const ack = page.getByRole("button", { name: "Acknowledge" }).first();
  if (await ack.count()) {
    await banner(page, "Human-in-the-loop", "An operator acknowledges an AI recommendation", 1800);
    await ack.click();
    await page.waitForTimeout(1600);
  }

  // ── Scene 9 — Specialty analytics ─────────────────────────────────────────
  await gotoModule(page, "/chem/analytics", "Specialty-Chemical Analytics",
    "First-pass QA, COA turnaround, retest exposure, yield & conversion");
  await page.waitForTimeout(3000);

  await banner(page, "Thank you — V2D-ERP Specialty Chemicals for Goulston",
    "Formulation → Batch → QA → Compliance → Lab → AI, fully traceable", 4000);

  // sanity assertion so the test reports pass/fail meaningfully
  await expect(page).toHaveURL(/\/chem\/analytics/);
});
