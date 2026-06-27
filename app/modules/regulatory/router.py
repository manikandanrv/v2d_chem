"""REG API — ``/api/v1/regulatory``."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_scoped_session
from app.modules.base.router import _crud_router
from app.modules.base.service import NotFoundError
from app.modules.regulatory import models as M, schemas as S, service

router = APIRouter(prefix="/api/v1/regulatory")

router.include_router(_crud_router("/documents", "regulatory.documents", M.ControlledDocument, S.DocumentIn, S.DocumentOut))
router.include_router(_crud_router("/applicabilities", "regulatory.applicabilities", M.DocumentApplicability, S.ApplicabilityIn, S.ApplicabilityOut))
router.include_router(_crud_router("/compliance-attributes", "regulatory.compliance", M.ComplianceAttribute, S.ComplianceAttributeIn, S.ComplianceAttributeOut))
router.include_router(_crud_router("/pack-items", "regulatory.pack_items", M.ShipmentDocumentPackItem, S.PackItemIn, S.PackItemOut))


def _err(e):
    if isinstance(e, NotFoundError):
        return HTTPException(status_code=404, detail=str(e))
    return HTTPException(status_code=400, detail=str(e))


@router.post("/documents/{document_id}/revisions", response_model=S.DocumentRevisionOut, status_code=201, tags=["regulatory.documents"])
def create_revision(document_id: UUID, body: S.DocumentRevisionIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    payload = body.model_dump()
    payload.pop("document_id", None)
    try:
        return service.create_revision(db, tenant_id=principal.tenant_id, document_id=document_id, payload=payload)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.get("/documents/{document_id}/revisions", response_model=list[S.DocumentRevisionOut], tags=["regulatory.documents"])
def list_revisions(document_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    from sqlalchemy import select
    return list(db.execute(
        select(M.DocumentRevision).where(
            M.DocumentRevision.tenant_id == principal.tenant_id,
            M.DocumentRevision.document_id == document_id,
        ).order_by(M.DocumentRevision.rev_no)
    ).scalars().all())


@router.get("/shipment-packs", response_model=list[S.PackOut], tags=["regulatory.packs"])
def list_packs(scope=Depends(get_scoped_session)):
    db, principal = scope
    from sqlalchemy import select
    return list(db.execute(
        select(M.ShipmentDocumentPack).where(M.ShipmentDocumentPack.tenant_id == principal.tenant_id)
        .order_by(M.ShipmentDocumentPack.created_at.desc()).limit(200)
    ).scalars().all())


@router.post("/shipment-packs/assemble", response_model=S.PackDetailOut, status_code=201, tags=["regulatory.packs"])
def assemble_pack(body: S.AssemblePackIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.assemble_pack(db, tenant_id=principal.tenant_id, payload=body.model_dump())


@router.get("/shipment-packs/{pack_id}", response_model=S.PackDetailOut, tags=["regulatory.packs"])
def pack_detail(pack_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.get_pack_detail(db, tenant_id=principal.tenant_id, pack_id=pack_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@router.post("/shipment-packs/{pack_id}/issue", response_model=S.PackOut, tags=["regulatory.packs"])
def issue_pack(pack_id: UUID, issued_to: str | None = None, channel: str | None = None, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.issue_pack(db, tenant_id=principal.tenant_id, pack_id=pack_id, issued_to=issued_to, channel=channel)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
