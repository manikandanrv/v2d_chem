"""Phase MMI-H — QR label resolver.

Opaque short-code → one entity. Bulk-generate a batch of codes
(typically when printing labels for a new bin row or a fresh
batch of lots), then scan-resolve at the floor to fetch the
entity + context the mobile UI needs.
"""

from __future__ import annotations

import secrets
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as M
from app.modules.master import models as MM


class QrLabelError(ValueError):
    """Generic QR-label problem (unknown entity, inactive code, etc.)."""


# Short, no-ambiguous-char alphabet (no O/0/1/I/l). 8 chars → 28^8
# ≈ 3.8e11 — plenty of headroom against collisions in tenant
# scope. We retry on the unique-index conflict if we ever hit one.
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _make_code() -> str:
    return "".join(secrets.choice(_ALPHABET) for _ in range(8))


def bulk_generate(
    db: Session,
    *,
    tenant_id: UUID,
    kind: str,
    entity_ids: list[UUID],
    label_prefix: str | None = None,
) -> list[M.QrLabel]:
    """Generate one code per entity. Skips entities that already
    have an active code of the same kind (returns the existing
    row in that case so the caller can print it again)."""
    fk_col = {
        "LOT": "lot_id",
        "LOCATION": "location_id",
        "HANDLING_UNIT": "handling_unit_id",
        "VARIANT": "product_variant_id",
    }.get(kind)
    if fk_col is None:
        raise QrLabelError(f"unknown kind {kind}")

    out: list[M.QrLabel] = []
    for ent_id in entity_ids:
        existing = db.execute(
            select(M.QrLabel).where(
                M.QrLabel.tenant_id == tenant_id,
                M.QrLabel.kind == kind,
                getattr(M.QrLabel, fk_col) == ent_id,
                M.QrLabel.is_active.is_(True),
            )
        ).scalar_one_or_none()
        if existing is not None:
            out.append(existing)
            continue
        label = f"{label_prefix or kind}-{ent_id.hex[:8]}"
        for _ in range(8):  # retry on unique-code collision
            code = _make_code()
            try:
                row = M.QrLabel(
                    tenant_id=tenant_id, code=code, kind=kind,
                    label=label, **{fk_col: ent_id},
                )
                db.add(row)
                db.flush()
                out.append(row)
                break
            except Exception:  # pragma: no cover — collision retry
                db.rollback()
        else:
            raise QrLabelError("could not allocate a unique code after 8 retries")
    db.commit()
    return out


def list_labels(
    db: Session,
    *,
    tenant_id: UUID,
    kind: str | None = None,
    limit: int = 500,
) -> list[M.QrLabel]:
    stmt = select(M.QrLabel).where(M.QrLabel.tenant_id == tenant_id)
    if kind:
        stmt = stmt.where(M.QrLabel.kind == kind)
    return list(db.execute(stmt.order_by(M.QrLabel.created_at.desc()).limit(limit)).scalars().all())


def resolve(db: Session, *, tenant_id: UUID, code: str) -> dict:
    """Look up a scan code and return the resolved entity +
    a small context dict for the UI.

    Context fields (per kind):
      · LOT          — product_variant_id, qty_on_hand, loom_grade
      · LOCATION     — code, name, kind, warehouse_id, on_hand
                       (sum of qty_primary at the location)
      · HANDLING_UNIT— code, kind, parent_hu_id, location_id,
                       lot_id, weight_kg, length_m, pieces,
                       barcode
      · VARIANT      — code, name, base_uom_id, product_id
    """
    label = db.execute(
        select(M.QrLabel).where(
            M.QrLabel.tenant_id == tenant_id,
            M.QrLabel.code == code,
        )
    ).scalar_one_or_none()
    if label is None:
        raise NotFoundError(f"QR code {code!r} not found")
    if not label.is_active:
        raise QrLabelError(f"QR code {code!r} is inactive")

    if label.kind == "LOT" and label.lot_id is not None:
        lot = db.get(M.Lot, label.lot_id)
        on_hand = db.execute(
            select(func.coalesce(func.sum(M.InventoryBalance.qty_primary), 0)).where(
                M.InventoryBalance.tenant_id == tenant_id,
                M.InventoryBalance.lot_id == label.lot_id,
            )
        ).scalar() or 0
        return {
            "code": label.code, "kind": label.kind,
            "entity_id": label.lot_id, "label": label.label,
            "context": {
                "lot_code": lot.code if lot else None,
                "product_variant_id": str(lot.product_variant_id) if lot else None,
                "shade": lot.shade if lot else None,
                "qty_on_hand": str(Decimal(str(on_hand))),
                "is_quarantined": lot.is_quarantined if lot else None,
                "loom_state_grade": (lot.attributes or {}).get("loom_state_grade") if lot else None,
            },
        }

    if label.kind == "LOCATION" and label.location_id is not None:
        loc = db.get(M.Location, label.location_id)
        on_hand = db.execute(
            select(func.coalesce(func.sum(M.InventoryBalance.qty_primary), 0)).where(
                M.InventoryBalance.tenant_id == tenant_id,
                M.InventoryBalance.location_id == label.location_id,
            )
        ).scalar() or 0
        return {
            "code": label.code, "kind": label.kind,
            "entity_id": label.location_id, "label": label.label,
            "context": {
                "location_code": loc.code if loc else None,
                "location_name": loc.name if loc else None,
                "kind": loc.kind if loc else None,
                "warehouse_id": str(loc.warehouse_id) if loc else None,
                "total_on_hand": str(Decimal(str(on_hand))),
            },
        }

    if label.kind == "HANDLING_UNIT" and label.handling_unit_id is not None:
        hu = db.get(M.HandlingUnit, label.handling_unit_id)
        return {
            "code": label.code, "kind": label.kind,
            "entity_id": label.handling_unit_id, "label": label.label,
            "context": {
                "hu_code": hu.code if hu else None,
                "lot_id": str(hu.lot_id) if hu and hu.lot_id else None,
                "location_id": str(hu.location_id) if hu and hu.location_id else None,
                "weight_kg": str(hu.weight_kg) if hu and hu.weight_kg is not None else None,
                "length_m": str(hu.length_m) if hu and hu.length_m is not None else None,
                "pieces": str(hu.pieces) if hu and hu.pieces is not None else None,
                "is_packed": hu.is_packed if hu else None,
                "barcode": hu.barcode if hu else None,
            },
        }

    if label.kind == "VARIANT" and label.product_variant_id is not None:
        v = db.get(MM.ProductVariant, label.product_variant_id)
        on_hand = db.execute(
            select(func.coalesce(func.sum(M.InventoryBalance.qty_primary), 0)).where(
                M.InventoryBalance.tenant_id == tenant_id,
                M.InventoryBalance.product_variant_id == label.product_variant_id,
            )
        ).scalar() or 0
        return {
            "code": label.code, "kind": label.kind,
            "entity_id": label.product_variant_id, "label": label.label,
            "context": {
                "variant_code": v.code if v else None,
                "variant_name": v.name if v else None,
                "base_uom_id": str(v.base_uom_id) if v else None,
                "product_id": str(v.product_id) if v else None,
                "total_on_hand": str(Decimal(str(on_hand))),
            },
        }

    # CHECK constraint should make this unreachable.
    raise QrLabelError(f"QR code {code!r} has an inconsistent target")
