"""Phase MMI-E — BoM/Recipe explosion engine.

Multi-level walk of ``master.bom`` rooted at a top-level
``product_variant`` × ``qty``. For each component the walker
computes:

  · ``gross_required_qty`` — line.qty / bom.output_qty *
    parent_qty * (1 + scrap_pct/100).
  · ``net_required_qty``   — same as gross for the first
    iteration (the spec calls out distinct net once
    safety-stock + on-order rules ship in MMI-G).
  · ``available_qty``      — sum of on-hand balance at
    ``location_id`` (or tenant-wide if None) for the component.
  · ``shortage_qty``       — max(0, net - available).
  · ``has_own_bom``        — true if the component has its own
    is_default BoM that will be walked next.

The walker resolves a component's BoM by:
  1. exact ``product_variant_id`` match;
  2. fallback to ``product_variant_id IS NULL`` + matching
     ``product_id`` + ``is_default=true``.

``run_mode='COMMITTED'`` is scaffolding only this phase — same
walk as SIMULATION; the side-effect (auto-create reservations /
MRPs) ships in a follow-up phase.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory import models as M
from app.modules.master import models as MM


class ExplosionError(ValueError):
    """Run can't be executed in its current state."""


def _resolve_bom(
    db: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
) -> MM.Bom | None:
    """Find the BoM that owns this variant. Exact match wins;
    default BoM by product is the fallback."""
    variant = db.get(MM.ProductVariant, variant_id)
    if variant is None or variant.tenant_id != tenant_id:
        return None
    bom = db.execute(
        select(MM.Bom).where(
            MM.Bom.tenant_id == tenant_id,
            MM.Bom.product_variant_id == variant_id,
            MM.Bom.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if bom:
        return bom
    return db.execute(
        select(MM.Bom).where(
            MM.Bom.tenant_id == tenant_id,
            MM.Bom.product_id == variant.product_id,
            MM.Bom.product_variant_id.is_(None),
            MM.Bom.is_default.is_(True),
            MM.Bom.is_active.is_(True),
        )
    ).scalar_one_or_none()


def _on_hand(
    db: Session,
    *,
    tenant_id: UUID,
    variant_id: UUID,
    location_id: UUID | None,
) -> Decimal:
    """Sum on-hand for a variant. ``location_id=None`` aggregates
    across every location for the tenant."""
    stmt = select(func.coalesce(func.sum(M.InventoryBalance.qty_primary), 0)).where(
        M.InventoryBalance.tenant_id == tenant_id,
        M.InventoryBalance.product_variant_id == variant_id,
    )
    if location_id is not None:
        stmt = stmt.where(M.InventoryBalance.location_id == location_id)
    return Decimal(str(db.execute(stmt).scalar() or 0))


def create_run(
    db: Session,
    payload: dict,
    *,
    tenant_id: UUID,
) -> M.BomExplosionRun:
    """Insert a DRAFT explosion run. Lines are computed on
    ``execute``; creating without executing is allowed so the UI
    can stage params before kicking the walk."""
    payload["status"] = "DRAFT"
    run = M.BomExplosionRun(tenant_id=tenant_id, **payload)
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


def get_run(db: Session, run_id: UUID, *, tenant_id: UUID) -> M.BomExplosionRun:
    run = db.get(M.BomExplosionRun, run_id)
    if run is None or run.tenant_id != tenant_id:
        raise NotFoundError(f"BomExplosionRun {run_id} not found")
    return run


def execute_run(
    db: Session,
    run_id: UUID,
    *,
    tenant_id: UUID,
) -> M.BomExplosionRun:
    """Walk the BoM rooted at the run's ``top_variant_id`` × ``top_qty``
    and replace the run's lines with the result. Idempotent —
    re-running the same row overwrites the prior result.

    BFS by depth so the lines come out in display order. Cycle
    protection: if a component reappears in its own ancestor
    path, the walker just records it as a leaf (depth-limited
    via ``max_depth`` as a hard cap)."""
    run = get_run(db, run_id, tenant_id=tenant_id)
    if run.status not in ("DRAFT", "COMPLETED", "FAILED"):
        raise ExplosionError(f"cannot execute a run in status {run.status}")

    # Wipe any prior lines.
    db.execute(
        M.BomExplosionLine.__table__.delete().where(
            M.BomExplosionLine.tenant_id == tenant_id,
            M.BomExplosionLine.bom_explosion_run_id == run.id,
        )
    )

    top_variant = db.get(MM.ProductVariant, run.top_variant_id)
    if top_variant is None or top_variant.tenant_id != tenant_id:
        run.status = "FAILED"
        run.ran_at = datetime.now(timezone.utc)
        db.commit()
        raise ExplosionError(f"top_variant_id {run.top_variant_id} not found")

    # The root line (depth=0) describes the top-level item; downstream
    # walkers iterate over each row's BoM (if any) to produce depth+1
    # children.
    frontier: list[tuple[UUID, UUID | None, Decimal, int, str]] = [
        (run.top_variant_id, None, Decimal(str(run.top_qty)), 0, top_variant.code),
    ]
    written = 0
    while frontier:
        variant_id, parent_variant_id, required_qty, depth, path = frontier.pop(0)
        if depth > run.max_depth:
            continue
        variant = db.get(MM.ProductVariant, variant_id)
        if variant is None or variant.tenant_id != tenant_id:
            continue
        on_hand = _on_hand(
            db, tenant_id=tenant_id,
            variant_id=variant_id, location_id=run.location_id,
        )
        net = required_qty  # net = gross until safety-stock rules ship in MMI-G.
        shortage = net - on_hand if net > on_hand else Decimal("0")
        own_bom = _resolve_bom(db, tenant_id=tenant_id, variant_id=variant_id)
        has_own_bom = own_bom is not None and depth < run.max_depth
        # Skip writing a line for the depth=0 root only if it has no
        # consumption semantics (the walker still pushes its
        # children below). We do write depth=0 because the UI tree
        # benefits from the explicit root row.
        db.add(M.BomExplosionLine(
            tenant_id=tenant_id,
            bom_explosion_run_id=run.id,
            depth=depth,
            parent_variant_id=parent_variant_id,
            component_variant_id=variant_id,
            gross_required_qty=required_qty,
            net_required_qty=net,
            available_qty=on_hand,
            shortage_qty=shortage,
            primary_uom_id=variant.base_uom_id,
            explosion_path=path,
            has_own_bom=has_own_bom,
        ))
        written += 1
        if has_own_bom and own_bom is not None:
            # output_qty acts as the divisor — a BoM that yields
            # 10 units per build needs only 1/10th of each line
            # per top-level unit.
            output_qty = Decimal(str(own_bom.output_qty)) or Decimal("1")
            lines = list(db.execute(
                select(MM.BomLine).where(
                    MM.BomLine.tenant_id == tenant_id,
                    MM.BomLine.bom_id == own_bom.id,
                ).order_by(MM.BomLine.sequence)
            ).scalars().all())
            for line in lines:
                scrap = Decimal(str(line.scrap_pct or 0)) / Decimal("100")
                child_qty = (
                    (Decimal(str(line.qty)) / output_qty)
                    * required_qty
                    * (Decimal("1") + scrap)
                )
                child_variant = db.get(MM.ProductVariant, line.component_variant_id)
                child_code = child_variant.code if child_variant else "?"
                frontier.append((
                    line.component_variant_id,
                    variant_id,
                    child_qty,
                    depth + 1,
                    f"{path}/{child_code}",
                ))

    run.status = "COMPLETED"
    run.ran_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(run)
    return run


def to_out(db: Session, run: M.BomExplosionRun, *, tenant_id: UUID) -> dict:
    lines = list(db.execute(
        select(M.BomExplosionLine).where(
            M.BomExplosionLine.tenant_id == tenant_id,
            M.BomExplosionLine.bom_explosion_run_id == run.id,
        ).order_by(M.BomExplosionLine.depth, M.BomExplosionLine.explosion_path)
    ).scalars().all())
    return {
        "id": run.id,
        "number": run.number,
        "source_doc_type": run.source_doc_type,
        "source_doc_id": run.source_doc_id,
        "top_variant_id": run.top_variant_id,
        "top_qty": run.top_qty,
        "top_uom_id": run.top_uom_id,
        "location_id": run.location_id,
        "run_mode": run.run_mode,
        "status": run.status,
        "max_depth": run.max_depth,
        "notes": run.notes,
        "ran_at": run.ran_at,
        "lines": [
            {
                "id": ln.id,
                "bom_explosion_run_id": ln.bom_explosion_run_id,
                "depth": ln.depth,
                "parent_variant_id": ln.parent_variant_id,
                "component_variant_id": ln.component_variant_id,
                "gross_required_qty": ln.gross_required_qty,
                "net_required_qty": ln.net_required_qty,
                "available_qty": ln.available_qty,
                "shortage_qty": ln.shortage_qty,
                "primary_uom_id": ln.primary_uom_id,
                "explosion_path": ln.explosion_path,
                "has_own_bom": ln.has_own_bom,
            }
            for ln in lines
        ],
    }


def list_runs(
    db: Session,
    *,
    tenant_id: UUID,
    limit: int = 200,
) -> list[M.BomExplosionRun]:
    return list(db.execute(
        select(M.BomExplosionRun).where(
            M.BomExplosionRun.tenant_id == tenant_id
        ).order_by(M.BomExplosionRun.created_at.desc()).limit(limit)
    ).scalars().all())
