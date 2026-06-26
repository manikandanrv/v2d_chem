"""Phase 1 E2E uses the same authed-tenant scaffolding as the integration
suite. We re-export the integration ``authed`` fixture so the e2e test
layer doesn't duplicate bootstrap setup."""

from tests.integration.conftest import authed  # noqa: F401
