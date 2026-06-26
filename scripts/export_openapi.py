"""Phase 3a — write the live FastAPI OpenAPI schema to docs/api/openapi.json.

The frontend (React/TanStack) and mobile (Flutter/Dio) clients are
generated against this artifact, so it is the contract source of truth
between backend and the two client tiers. CI compares the live app's
schema against the committed file and fails on drift.

Usage:
    python scripts/export_openapi.py            # writes docs/api/openapi.json
    python scripts/export_openapi.py --check    # exits 1 if file is stale
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import os

# Use the dev DB by default (no V2DTEX_USE_TEST_DB env), but the
# schema export must not actually touch the database. ``create_app``
# only opens an engine on demand, so importing it is safe.
os.environ.setdefault("V2DTEX_LOG_LEVEL", "WARNING")

from app.main import create_app  # noqa: E402

ARTIFACT = Path(__file__).resolve().parent.parent / "docs" / "api" / "openapi.json"


def build_schema() -> dict:
    app = create_app()
    return app.openapi()


def main() -> int:
    parser = argparse.ArgumentParser(description="Export FastAPI OpenAPI schema.")
    parser.add_argument("--check", action="store_true", help="exit 1 if committed file is stale")
    args = parser.parse_args()

    schema = build_schema()
    serialized = json.dumps(schema, indent=2, sort_keys=True) + "\n"

    if args.check:
        if not ARTIFACT.exists():
            print(f"missing {ARTIFACT}", file=sys.stderr)
            return 1
        existing = ARTIFACT.read_text()
        if existing != serialized:
            print(f"openapi schema drift detected vs {ARTIFACT}", file=sys.stderr)
            print("run scripts/export_openapi.py to refresh.", file=sys.stderr)
            return 1
        return 0

    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(serialized)
    print(f"wrote {ARTIFACT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
