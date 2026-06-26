# Voice2Data Web Console

React + Vite + TypeScript admin / planner / supervisor UI for the Voice2Data Textile ERP.

## Quick start

```bash
cd web
npm install
npm run dev    # http://localhost:5173 — proxies /api → http://localhost:8000
```

The Vite dev server proxies `/api/*` to the FastAPI backend. Set `VITE_API_BASE`
in `.env` if you point the frontend at a non-default origin.

## Stack

- React 19 + TypeScript (strict)
- Vite 6 build / dev
- TanStack Query (server state) + TanStack Router (client routing)
- Tailwind CSS 3 + shadcn-style primitives in `src/components/ui/`
- i18next for `en / ta / hi` (locale files in `src/features/i18n/locales/`)
- `qrcode.react` for the device-fleet enrollment QR

## Auth contract

Two tokens travel together — see `app/core/security.py` for the backend
side. The web app speaks the **session JWT** path on every call
(`Authorization: Bearer <jwt>`). Capture endpoints additionally need a
device token in `X-Device-Token`; the web client only sets it when the
admin has paired a desktop test device.

## API client

`src/api/client.ts` is the runtime fetch wrapper. The full typed
surface is generated into `src/api/types.ts` by
`scripts/gen_ts_client.sh` (run from repo root) — it consumes the
committed `docs/api/openapi.json` artifact written by
`scripts/export_openapi.py`. Run it after backend route changes.
