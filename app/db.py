import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

_settings = get_settings()
_active_url = (
    _settings.database_url_test
    if os.environ.get("V2DTEX_USE_TEST_DB") == "1"
    else _settings.database_url
)

engine = create_engine(_active_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class Base(DeclarativeBase):
    pass


_current_tenant: ContextVar[UUID | None] = ContextVar("v2dtex_tenant_id", default=None)


def set_current_tenant(tenant_id: UUID | None) -> None:
    _current_tenant.set(tenant_id)


def get_current_tenant() -> UUID | None:
    return _current_tenant.get()


# NOTE: tenant scoping is per-session; see app.deps.get_scoped_session, which
# attaches an after_begin listener bound to the principal of that request.


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise


@contextmanager
def session_scope() -> Iterator[Session]:
    with SessionLocal() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
