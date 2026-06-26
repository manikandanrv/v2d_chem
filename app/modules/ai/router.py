from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_scoped_session
from app.modules.ai import models as M
from app.modules.ai import schemas as S
from app.modules.ai import service
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory


router = APIRouter(prefix="/api/v1/ai")
router.include_router(_crud_router("/document-sources", "ai.document_sources", M.DocumentSource, S.DocumentSourceIn, S.DocumentSourceOut))


@router.post("/document-chunks", response_model=S.IngestChunkOut, status_code=201, tags=["ai.document_chunks"])
def ingest_chunk(body: S.IngestChunkIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    chunk = service.ingest_chunk(db, tenant_id=principal.tenant_id, payload=body.model_dump())
    return {
        "id": chunk.id,
        "document_source_id": chunk.document_source_id,
        "sequence": chunk.sequence,
    }


@router.post("/transcribe", response_model=S.TranscribeOut, tags=["ai.transcribe"])
def transcribe(body: S.TranscribeIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.transcribe_stub(
        db,
        tenant_id=principal.tenant_id,
        payload=body.model_dump(),
        user_id=principal.user_id,
    )


@router.post("/search", response_model=S.SearchOut, tags=["ai.search"])
def search(body: S.SearchIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    hits = service.search(
        db,
        tenant_id=principal.tenant_id,
        query=body.query,
        top_k=body.top_k,
        document_source_id=body.document_source_id,
    )
    return {"query": body.query, "hits": hits}


@router.post("/interpret", response_model=S.InterpretOut, tags=["ai.interpret"])
def interpret(body: S.InterpretIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.interpret(
        db,
        tenant_id=principal.tenant_id,
        text=body.text,
        voice_session_id=body.voice_session_id,
        user_id=principal.user_id,
    )


@router.post("/confirm", response_model=S.ConfirmOut, tags=["ai.confirm"])
def confirm(body: S.ConfirmIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.confirm(
            db,
            tenant_id=principal.tenant_id,
            intent_id=body.intent_id,
            confirmation_token=body.confirmation_token,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post("/extract-so", response_model=S.ExtractSoOut, tags=["ai.extract"])
def extract_so(body: S.ExtractSoIn, scope=Depends(get_scoped_session)):
    """Parse free-form sales-order text into structured lines via
    Gemini (gemini-2.5-pro). Returns ``available=False`` and an
    empty lines list when Gemini isn't configured — caller falls back
    to manual entry."""
    from app.genai import extract as genai_extract

    parsed = genai_extract.parse_so_text(body.text)
    if parsed is None:
        return {
            "customer_code": None,
            "po_reference": None,
            "requested_delivery": None,
            "notes": None,
            "lines": [],
            "available": False,
        }
    return {
        "customer_code": parsed.customer_code,
        "po_reference": parsed.po_reference,
        "requested_delivery": parsed.requested_delivery,
        "notes": parsed.notes,
        "lines": [
            {
                "customer_article": ln.customer_article,
                "variant_code": ln.variant_code,
                "qty": ln.qty,
                "uom_code": ln.uom_code,
                "requested_delivery": ln.requested_delivery,
                "notes": ln.notes,
            }
            for ln in parsed.lines
        ],
        "available": True,
    }