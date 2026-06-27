"""Worker task functions. Each is a thin wrapper that opens an
admin-scoped DB session, walks the tenants with pending work, and
delegates to ``planning.service`` helpers — no business logic lives in
the worker layer.
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.modules.planning import service as planning_service


def _set_tenant(session: Session, tenant_id) -> None:
    """Pin the current transaction's ``app.tenant_id`` GUC so RLS reads
    rows for this tenant. The worker is the only place we deliberately
    hop tenants within a single process."""
    session.execute(
        text("SELECT set_config('app.tenant_id', :v, true)"),
        {"v": str(tenant_id)},
    )


async def drain_replan_requests(ctx: dict) -> dict:
    """Arq task: scan every tenant with a PENDING replan_request row and
    drain each. Called from cron every ``worker_replan_drain_seconds``.

    Runs synchronously inside Arq's worker loop (it's I/O-bound on
    Postgres so the GIL is fine here). Returns a per-tenant tally for
    Arq's job result + telemetry.
    """
    settings = get_settings()
    out: dict[str, dict] = {}

    # 1) admin session (no tenant) to discover who has work
    admin_session = SessionLocal()
    try:
        admin_session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        tenant_ids = planning_service.list_tenants_with_pending_replans(admin_session)
    finally:
        admin_session.close()

    # 2) one session per tenant, scoped via set_config
    for tid in tenant_ids:
        sess = SessionLocal()
        try:
            _set_tenant(sess, tid)
            try:
                result = planning_service.drain_pending_replans(
                    sess,
                    tenant_id=tid,
                    limit=settings.worker_replan_batch_limit,
                    debounce_window_seconds=settings.worker_replan_drain_seconds,
                )
            except Exception as e:
                sess.rollback()
                result = {"error": str(e), "drained": 0, "failed": 1}
            out[str(tid)] = result
        finally:
            sess.close()

    return {"tenants_processed": len(tenant_ids), "results": out}


async def scan_stability(ctx: dict) -> dict:
    """Arq task (V2D-CHM Phase C4): run the chemical stability/retest scan for
    every active tenant — transition lots past expiry/retest and open retest
    schedules. Idempotent, so a daily cron is safe."""
    from app.modules.core_.models import Tenant
    from app.modules.qa_release import stability_service

    out: dict[str, dict] = {}
    admin_session = SessionLocal()
    try:
        admin_session.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        tenant_ids = [
            row[0] for row in admin_session.execute(
                text("SELECT id FROM core.tenant WHERE is_active = true")
            ).all()
        ]
    finally:
        admin_session.close()

    for tid in tenant_ids:
        sess = SessionLocal()
        try:
            _set_tenant(sess, tid)
            try:
                out[str(tid)] = stability_service.run_stability_scan(sess, tenant_id=tid)
            except Exception as e:  # noqa: BLE001
                sess.rollback()
                out[str(tid)] = {"error": str(e)}
        finally:
            sess.close()
    return {"tenants_processed": len(tenant_ids), "results": out}
