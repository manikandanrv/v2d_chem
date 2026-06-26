#!/usr/bin/env bash
# Phase 3a — generate the TypeScript client for the React frontend.
# Reads docs/api/openapi.json (committed by scripts/export_openapi.py)
# and writes ./web/src/api/types.ts. Phase 3b actually uses the
# output; this script just lands the contract bridge.
set -euo pipefail

cd "$(dirname "$0")/.."
SPEC="docs/api/openapi.json"
OUT_DIR="web/src/api"
OUT_FILE="$OUT_DIR/types.ts"

if [ ! -f "$SPEC" ]; then
    echo "missing $SPEC — run python scripts/export_openapi.py first" >&2
    exit 1
fi

mkdir -p "$OUT_DIR"

if ! command -v npx >/dev/null 2>&1; then
    echo "npx not found — install node 18+ to use this script" >&2
    exit 1
fi

# openapi-typescript v6 ships only types (no runtime). Fetch wrapper
# (TanStack Query hooks) lives in the React app, generated against
# these types.
npx --yes openapi-typescript@7 "$SPEC" -o "$OUT_FILE"
echo "wrote $OUT_FILE"
