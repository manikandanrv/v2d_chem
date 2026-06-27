# Goulston Specialty-Chemicals — Demo Walkthrough

End-to-end Playwright demo of the V2D-CHM (Specialty Chemicals) suite, recorded
as a slowed-down, captioned video for customer presentation.

- **Video:** [`goulston-demo.mp4`](goulston-demo.mp4) (~3.5 min, H.264 1480×900,
  3.3 MB — plays everywhere) — also available as
  [`goulston-demo.webm`](goulston-demo.webm) (12 MB).
  The MP4 was produced from the WebM with ffmpeg:
  `ffmpeg -i goulston-demo.webm -c:v libx264 -pix_fmt yuv420p -movflags +faststart goulston-demo.mp4`
  (no system ffmpeg is required — `pip install imageio-ffmpeg` ships a full build).
- **Spec:** [`web/e2e/goulston-demo.spec.ts`](../../../web/e2e/goulston-demo.spec.ts)
- **Seed:** [`scripts/seed_goulston_demo.py`](../../../scripts/seed_goulston_demo.py)

## What the video shows (multi-persona, reviewer/approver roles)

1. **Dr. Anita Rao — R&D** signs in → Formulation Lifecycle → creates a new
   controlled formula, adds a revision, submits it for cross-functional review,
   and records the **R&D** sign-off.
2. **Priya Menon — QA Manager** signs in → records the **QA** approval.
3. **Sam Carter — Manufacturing** signs in → records the **Manufacturing**
   approval → tours Controlled Batch Manufacturing.
4. **Lena Vogt — Regulatory** signs in → records the final **Regulatory**
   approval → the revision is promoted to **APPROVED** → tours Regulatory &
   Document Compliance (SDS/TDS).
5. **QA** → Quality Assurance Release gate: start testing → approve the batch
   lot (RELEASED & shippable) → generate the **COA**.
6. Customer Technical Service (complaints + lot-genealogy root cause).
7. Laboratory & Application Development (projects, trials, experiment runs).
8. **Embedded AI** recommendation inbox (SDS change-detection, predictive
   yield, flush-minimisation scheduling) — human-in-the-loop acknowledgement.
9. Specialty-Chemical Analytics dashboard (first-pass QA, COA turnaround,
   retest exposure, batch yield by family, trial-to-commercial conversion).

## Demo users (tenant `GOULSTON`, password `goulston-demo`)

| Email | Persona |
|---|---|
| `admin@goulston.local` | Goulston Admin |
| `rnd@goulston.local` | Dr. Anita Rao — R&D |
| `qa@goulston.local` | Priya Menon — QA Manager |
| `mfg@goulston.local` | Sam Carter — Manufacturing |
| `reg@goulston.local` | Lena Vogt — Regulatory |

## Reproduce

```bash
# 1. Seed the demo tenant + users + data (idempotent; fresh batch/QA each run)
conda run -n v2dtex python -m scripts.seed_goulston_demo

# 2. Start the API (the web .env points the browser at :8001)
conda run -n v2dtex uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8001

# 3. Start the web dev server (proxy override only needed if VITE_API_BASE is relative)
cd web && VITE_PROXY_TARGET=http://127.0.0.1:8001 npm run dev

# 4. Run the captioned walkthrough (records the video under web/e2e/.artifacts/…/video.webm)
cd web && DEMO_SLOWMO=600 npx playwright test --project=chromium
```

`DEMO_SLOWMO` (ms) tunes the playback pace; `DEMO_BASE_URL` overrides the web URL.

## Notes

- The video is recorded at 1480×900. Captions are injected as a click-through
  overlay (`pointer-events:none`) so they never block the UI.
- The walkthrough is repeatable: the seed creates a fresh batch + QA release and
  AI recommendations each run, and the formula uses a per-run unique code.
- Backend on **:8001** matches the web `.env`'s `VITE_API_BASE`
  (`http://localhost:8001/api/v1`), so the browser reaches the API directly
  (CORS allows localhost); the Vite proxy is a fallback.
