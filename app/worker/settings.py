"""Arq ``WorkerSettings``.

Run:

    source $(conda info --base)/etc/profile.d/conda.sh && conda activate v2dtex
    arq app.worker.settings.WorkerSettings

Stop with Ctrl-C. Logs go to stderr in JSON when ``structlog`` is wired
(Phase 2 follow-up). For now, Arq's default loguru-ish format is fine.
"""

from __future__ import annotations

from arq.connections import RedisSettings
from arq.cron import cron

from app.config import get_settings
from app.worker.tasks import drain_replan_requests, scan_stability


def _redis_settings() -> RedisSettings:
    return RedisSettings.from_dsn(get_settings().redis_url)


class WorkerSettings:
    """Arq picks this up via the CLI (``arq app.worker.settings.WorkerSettings``)."""

    redis_settings = _redis_settings()
    functions = [drain_replan_requests, scan_stability]

    # Cron: every minute. The drain helper itself debounces by created_at,
    # so cron firing more often than the debounce window is fine — it
    # just means rows that landed in the last 60s are seen but skipped.
    cron_jobs = [
        cron(
            drain_replan_requests,
            second={0},  # top of every minute
            run_at_startup=True,
        ),
        # V2D-CHM Phase C4 — daily chemical stability/retest scan (02:00).
        cron(
            scan_stability,
            hour={2}, minute={0},
        ),
    ]

    # Arq job retention + retry tuning. Defaults are conservative; the
    # drain task is idempotent on retry so we allow a few attempts.
    max_jobs = 4
    job_timeout = 120
    max_tries = 3
    health_check_interval = 30


__all__ = ["WorkerSettings"]
