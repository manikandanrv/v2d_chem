from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.base import models as M


class DuplicateError(Exception):
    pass


class NotFoundError(Exception):
    pass


def _commit(session: Session) -> None:
    try:
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e


def create(session: Session, model_cls, payload: dict, *, tenant_id: UUID):
    obj = model_cls(tenant_id=tenant_id, **payload)
    session.add(obj)
    try:
        session.flush()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    _commit(session)
    return obj


def list_all(session: Session, model_cls, *, tenant_id: UUID, limit: int = 200):
    return session.execute(
        select(model_cls).where(model_cls.tenant_id == tenant_id).limit(limit)
    ).scalars().all()


def get(session: Session, model_cls, obj_id: UUID, *, tenant_id: UUID):
    obj = session.get(model_cls, obj_id)
    if obj is None or obj.tenant_id != tenant_id:
        raise NotFoundError(f"{model_cls.__name__} not found")
    return obj


def update(session: Session, model_cls, obj_id: UUID, payload: dict, *, tenant_id: UUID):
    """Patch-style update: only the keys present in ``payload`` are
    written. Unknown keys are silently dropped (the schema layer
    already enforces shape via ``extra="forbid"``)."""
    obj = get(session, model_cls, obj_id, tenant_id=tenant_id)
    for k, v in payload.items():
        if hasattr(obj, k):
            setattr(obj, k, v)
    try:
        session.flush()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    _commit(session)
    return obj


def delete(session: Session, model_cls, obj_id: UUID, *, tenant_id: UUID) -> None:
    """Hard-delete. Foreign-key violations come back to the caller as
    ``DuplicateError`` (the global handler maps it to a 409); the
    front-end surfaces an actionable message."""
    obj = get(session, model_cls, obj_id, tenant_id=tenant_id)
    session.delete(obj)
    try:
        session.flush()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    _commit(session)


def convert_uom(
    session: Session,
    *,
    tenant_id: UUID,
    qty: Decimal,
    from_uom_id: UUID,
    to_uom_id: UUID,
    product_variant_id: UUID | None = None,
) -> Decimal:
    """Convert qty from one UoM to another using the most-specific conversion row."""
    if from_uom_id == to_uom_id:
        return qty

    Q = M.UomConversion
    rows = session.execute(
        select(Q).where(
            Q.tenant_id == tenant_id,
            ((Q.from_uom_id == from_uom_id) & (Q.to_uom_id == to_uom_id))
            | ((Q.from_uom_id == to_uom_id) & (Q.to_uom_id == from_uom_id)),
        )
    ).scalars().all()

    by_specific: dict[bool, M.UomConversion] = {}
    for r in rows:
        is_variant = r.product_variant_id is not None and r.product_variant_id == product_variant_id
        is_match = is_variant or r.product_variant_id is None
        if not is_match:
            continue
        # variant rows beat global rows
        key = is_variant
        if key not in by_specific:
            by_specific[key] = r

    chosen = by_specific.get(True) or by_specific.get(False)
    if chosen is None:
        raise NotFoundError("no UoM conversion configured")

    if chosen.from_uom_id == from_uom_id:
        return qty * chosen.factor
    return qty / chosen.factor
