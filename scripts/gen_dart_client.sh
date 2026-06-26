#!/usr/bin/env bash
# Phase 3a — generate the Dart/Flutter client for the mobile app.
# Reads docs/api/openapi.json and writes ./mobile/lib/api/. Phase 3c
# wires the generated code into the app; this script just lands the
# contract bridge.
set -euo pipefail

cd "$(dirname "$0")/.."
SPEC="docs/api/openapi.json"
OUT_DIR="mobile/lib/api"

if [ ! -f "$SPEC" ]; then
    echo "missing $SPEC — run python scripts/export_openapi.py first" >&2
    exit 1
fi

mkdir -p "$OUT_DIR"

if ! command -v npx >/dev/null 2>&1; then
    echo "npx not found — install node 18+ to use openapi-generator-cli" >&2
    exit 1
fi

# dio (HTTP) + json_serializable for codegen of model classes.
npx --yes @openapitools/openapi-generator-cli generate \
    -i "$SPEC" \
    -g dart-dio \
    -o "$OUT_DIR" \
    --additional-properties=pubName=voice2data_api,nullableFields=true
echo "wrote $OUT_DIR"
