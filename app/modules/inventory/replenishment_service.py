"""Phase MMI-G — Replenishment suggestion engine.

Walks active ``inventory.reorder_policy`` rows, computes the
available-for-planning for each, and upserts an
``inventory.replenishment_suggestion`` row when the available
drops below the trigger.

Formula
-------
  · on_hand_qty             = SUM(inventory_balance.qty_primary)
                              for the policy's (variant [, location]).
  · reserved_qty            = SUM(active reservation hold)
                              for the same key.
  · available_qty           = on_hand_qty − reserved_qty.
  · trigger_qty             = policy.min_qty + policy.safety_stock_qty.
  · target_qty              = policy.max_qty if set
                              else policy.min_qty + policy.reorder_qty.
  · suggested_qty           = max(policy.reorder_qty, target − available).

Urgency
-------
  · CRITICAL — available ≤ 0
  · HIGH     — available < min_qty
  · MEDIUM   — min_qty ≤ available < trigger_qty (under safety only)

The refresh is **idempotent per policy**: if a NEW row already
exists for a policy the engine updates it in place rather than
inserting a duplicate (partial unique index in MMI-G's migration
enforces this at the DB level too). ACKNOWLEDGED / CONVERTED /
SUPPRESSED rows are sticky — refreshes leave them alone.

When a policy is no longer short (available_qty ≥ trigger_qty),
any open NEW suggestion is deleted — this is "resolved" in the
refresh summary.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as M
from app.modules.inventory import reservation_service as res_service


class WorkflowError(ValueError):
    """Status transition isn't legal in the current state."""


def _on_hand(
    db: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    location_id: UUID | None,
) -> Decimal:
    stmt = select(func.coalesce(func.sum(M.InventoryBalance.qty_primary), 0)).where(
        M.InventoryBalance.tenant_id == tenant_id,
        M.InventoryBalance.product_variant_id == variant_id,
    )
    if location_id is not None:
        stmt = stmt.where(M.InventoryBalance.location_id == location_id)
    return Decimal(str(db.execute(stmt).scalar() or 0))


def _reserved(
    holds: dict,
    *,
    variant_id: UUID,
    location_id: UUID | None,
) -> Decimal:
    """Sum the reservation hold for the policy's key. ``holds``
    is the map from :func:`reservation_service.available_qty_map`,
    keyed by ``(variant, lot, location)``. We sum across every
    lot at the location (or across every (lot, location) for a
    tenant-wide policy)."""
    total = Decimal("0")
    for (var, _lot, loc), qty in holds.items():
        if var != variant_id:
            continue
        if location_id is not None and loc != location_id:
            continue
        total += qty
    return total


def _urgency(available: Decimal, min_qty: Decimal, trigger: Decimal) -> str:
    if available <= 0:
        return "CRITICAL"
    if available < min_qty:
        return "HIGH"
    if available < trigger:
        return "MEDIUM"
    return "MEDIUM"  # unreached — caller already filtered


def _compute_for_policy(
    db: Session,
    policy: M.ReorderPolicy,
    *,
    tenant_id: UUID,
    holds: dict,
) -> dict | None:
    """Return the metric snapshot for a policy, or ``None`` if no
    shortage exists. Pure computation — no DB writes."""
    on_hand = _on_hand(
        db, tenant_id=tenant_id,
        variant_id=policy.product_variant_id, location_id=policy.location_id,
    )
    reserved = _reserved(
        holds, variant_id=policy.product_variant_id, location_id=policy.location_id,
    )
    available = on_hand - reserved
    min_qty = Decimal(str(policy.min_qty))
    safety = Decimal(str(policy.safety_stock_qty))
    trigger = min_qty + safety
    if available >= trigger:
        return None

    reorder = Decimal(str(policy.reorder_qty)) or Decimal("0")
    max_qty = Decimal(str(policy.max_qty)) if policy.max_qty is not None else None
    target = max_qty if max_qty is not None else (min_qty + reorder)
    shortfall = target - available
    suggested = max(reorder, shortfall) if reorder > 0 else shortfall
    if suggested <= 0:
        return None  # nothing to suggest (defensive — reorder=0 + target<available shouldn't reach here)

    # UoM defaults to the policy's reorder_uom_id; if unset, fall
    # back to the variant's base_uom_id so we always have something.
    primary_uom_id = policy.reorder_uom_id
    if primary_uom_id is None:
        from app.modules.master import models as MM
        variant = db.get(MM.ProductVariant, policy.product_variant_id)
        primary_uom_id = variant.base_uom_id if variant else None
    if primary_uom_id is None:
        return None  # can't form a suggestion without a UoM.

    return {
        "on_hand_qty": on_hand,
        "reserved_qty": reserved,
        "available_qty": available,
        "min_qty": min_qty,
        "safety_stock_qty": safety,
        "trigger_qty": trigger,
        "target_qty": target,
        "suggested_qty": suggested,
        "primary_uom_id": primary_uom_id,
        "replenishment_type": policy.replenishment_type,
        "urgency": _urgency(available, min_qty, trigger),
    }


def refresh(db: Session, *, tenant_id: UUID) -> dict:
    """Walk every active policy, upsert NEW suggestions, delete
    resolved ones. Returns the run summary."""
    policies = list(db.execute(
        select(M.ReorderPolicy).where(
            M.ReorderPolicy.tenant_id == tenant_id,
            M.ReorderPolicy.is_active.is_(True),
        )
    ).scalars().all())

    holds = res_service.available_qty_map(db, tenant_id=tenant_id)

    created = 0
    updated = 0
    resolved = 0
    now = datetime.now(timezone.utc)

    for policy in policies:
        snapshot = _compute_for_policy(db, policy, tenant_id=tenant_id, holds=holds)
        existing_new = db.execute(
            select(M.ReplenishmentSuggestion).where(
                M.ReplenishmentSuggestion.tenant_id == tenant_id,
                M.ReplenishmentSuggestion.reorder_policy_id == policy.id,
                M.ReplenishmentSuggestion.status == "NEW",
            )
        ).scalar_one_or_none()

        if snapshot is None:
            # Shortage resolved — drop the open NEW row if present.
            if existing_new is not None:
                db.delete(existing_new)
                resolved += 1
            continue

        if existing_new is None:
            db.add(M.ReplenishmentSuggestion(
                tenant_id=tenant_id,
                reorder_policy_id=policy.id,
                product_variant_id=policy.product_variant_id,
                location_id=policy.location_id,
                status="NEW",
                computed_at=now,
                **snapshot,
            ))
            created += 1
        else:
            for k, v in snapshot.items():
                setattr(existing_new, k, v)
            existing_new.computed_at = now
            updated += 1

    db.commit()
    return {
        "policies_evaluated": len(policies),
        "suggestions_created": created,
        "suggestions_updated": updated,
        "suggestions_resolved": resolved,
    }


def get(db: Session, suggestion_id: UUID, *, tenant_id: UUID) -> M.ReplenishmentSuggestion:
    s = db.get(M.ReplenishmentSuggestion, suggestion_id)
    if s is None or s.tenant_id != tenant_id:
        raise NotFoundError(f"ReplenishmentSuggestion {suggestion_id} not found")
    return s


def acknowledge(
    db: Session, suggestion_id: UUID,
    *, tenant_id: UUID, user_id: UUID | None,
) -> M.ReplenishmentSuggestion:
    s = get(db, suggestion_id, tenant_id=tenant_id)
    if s.status != "NEW":
        raise WorkflowError(f"cannot acknowledge a suggestion in status {s.status}")
    s.status = "ACKNOWLEDGED"
    s.acknowledged_at = datetime.now(timezone.utc)
    s.acknowledged_by_user_id = user_id
    db.commit()
    db.refresh(s)
    return s


def convert(
    db: Session,
    suggestion_id: UUID,
    *,
    tenant_id: UUID,
    converted_to_doc_type: str,
    converted_to_doc_id: UUID,
    notes: str | None = None,
) -> M.ReplenishmentSuggestion:
    s = get(db, suggestion_id, tenant_id=tenant_id)
    if s.status not in ("NEW", "ACKNOWLEDGED"):
        raise WorkflowError(f"cannot convert a suggestion in status {s.status}")
    s.status = "CONVERTED"
    s.converted_at = datetime.now(timezone.utc)
    s.converted_to_doc_type = converted_to_doc_type
    s.converted_to_doc_id = converted_to_doc_id
    if notes is not None:
        s.notes = notes
    db.commit()
    db.refresh(s)
    return s


def suppress(
    db: Session, suggestion_id: UUID,
    *, tenant_id: UUID, notes: str | None = None,
) -> M.ReplenishmentSuggestion:
    s = get(db, suggestion_id, tenant_id=tenant_id)
    if s.status not in ("NEW", "ACKNOWLEDGED"):
        raise WorkflowError(f"cannot suppress a suggestion in status {s.status}")
    s.status = "SUPPRESSED"
    if notes is not None:
        s.notes = notes
    db.commit()
    db.refresh(s)
    return s


def list_suggestions(
    db: Session,
    *,
    tenant_id: UUID,
    status: str | None = None,
    urgency: str | None = None,
    limit: int = 500,
) -> list[M.ReplenishmentSuggestion]:
    stmt = select(M.ReplenishmentSuggestion).where(
        M.ReplenishmentSuggestion.tenant_id == tenant_id
    ).order_by(
        # Critical first, then by computed_at desc.
        M.ReplenishmentSuggestion.urgency.desc(),
        M.ReplenishmentSuggestion.computed_at.desc(),
    )
    if status:
        stmt = stmt.where(M.ReplenishmentSuggestion.status == status)
    if urgency:
        stmt = stmt.where(M.ReplenishmentSuggestion.urgency == urgency)
    return list(db.execute(stmt.limit(limit)).scalars().all())
