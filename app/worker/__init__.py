"""Phase 2c-Worker: Arq + Redis job runner.

Run with:

    arq app.worker.settings.WorkerSettings

The worker drains ``planning.replan_request`` PENDING rows once per
``settings.worker_replan_drain_seconds`` (default 60s, matching the
debounce window). Each tenant's pending bucket is collapsed into a
single MRP run because the planner is idempotent.

Redis URL comes from ``V2DTEX_REDIS_URL`` (default
``redis://localhost:6379/0``). Tests don't require Redis — they call
``planning.service.drain_pending_replans`` directly with a SQLAlchemy
session.
"""

from app.worker import settings, tasks  # noqa: F401
