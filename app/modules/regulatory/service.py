"""REG business logic — document revisioning, shipment document-pack assembly,
and issuance logging."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.regulatory import models as M


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_revision(session: Session, *, tenant_id: UUID, document_id: UUID, payload: dict) -> M.DocumentRevision:
    doc = session.get(M.ControlledDocument, document_id)
    if doc is None or doc.tenant_id != tenant_id:
        raise NotFoundError("ControlledDocument not found")
    next_no = session.execute(
        select(func.coalesce(func.max(M.DocumentRevision.rev_no), 0) + 1).where(
            M.DocumentRevision.tenant_id == tenant_id,
            M.DocumentRevision.document_id == document_id,
        )
    ).scalar_one()
    rev = M.DocumentRevision(tenant_id=tenant_id, document_id=document_id, rev_no=next_no, **payload)
    session.add(rev)
    session.commit()
    return rev


def assemble_pack(session: Session, *, tenant_id: UUID, payload: dict) -> dict:
    """Assemble a shipment document pack: gather the ACTIVE controlled documents
    (SDS/TDS/LABEL/DECLARATION) for the shipment's product variants."""
    pack = M.ShipmentDocumentPack(
        tenant_id=tenant_id,
        number=payload["number"],
        shipment_id=payload.get("shipment_id"),
        customer_id=payload.get("customer_id"),
        destination_country=payload.get("destination_country"),
        status="DRAFT",
    )
    session.add(pack)
    session.flush()

    variant_ids = payload.get("product_variant_ids") or []
    docs = []
    if variant_ids:
        docs = session.execute(
            select(M.ControlledDocument).where(
                M.ControlledDocument.tenant_id == tenant_id,
                M.ControlledDocument.product_variant_id.in_(variant_ids),
                M.ControlledDocument.status == "ACTIVE",
            )
        ).scalars().all()

    items = []
    for d in docs:
        item = M.ShipmentDocumentPackItem(
            tenant_id=tenant_id, pack_id=pack.id, document_id=d.id,
            label=f"{d.doc_type}: {d.title}",
        )
        session.add(item)
        items.append(item)
    session.commit()
    return {"pack": pack, "items": items}


def issue_pack(session: Session, *, tenant_id: UUID, pack_id: UUID, issued_to: str | None, channel: str | None) -> M.ShipmentDocumentPack:
    pack = session.get(M.ShipmentDocumentPack, pack_id)
    if pack is None or pack.tenant_id != tenant_id:
        raise NotFoundError("ShipmentDocumentPack not found")
    pack.status = "ISSUED"
    pack.issued_at = _now()
    session.add(M.DocumentIssuanceLog(
        tenant_id=tenant_id, pack_id=pack.id, issued_to=issued_to, channel=channel or "PACK",
    ))
    session.commit()
    return pack


def get_pack_detail(session: Session, *, tenant_id: UUID, pack_id: UUID) -> dict:
    pack = session.get(M.ShipmentDocumentPack, pack_id)
    if pack is None or pack.tenant_id != tenant_id:
        raise NotFoundError("ShipmentDocumentPack not found")
    items = session.execute(
        select(M.ShipmentDocumentPackItem).where(
            M.ShipmentDocumentPackItem.tenant_id == tenant_id,
            M.ShipmentDocumentPackItem.pack_id == pack_id,
        )
    ).scalars().all()
    return {"pack": pack, "items": list(items)}
