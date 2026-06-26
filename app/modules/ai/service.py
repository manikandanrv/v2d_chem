"""Phase 1j services.

The embedding model is intentionally a deterministic hash-to-vector stub: in
Phase 2 a real provider plugs in here. That keeps the rest of the stack
(ingestion, search, interpretation) testable without external dependencies.

``interpret`` is *non-mutating*: it parses a text query into a structured
intent and writes it as PROPOSED. ``confirm`` is the only path that
executes the action. This is the HITL guarantee called out in the design
doc.
"""

from __future__ import annotations

import hashlib
import math
import re
import secrets
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.ai import models as M
from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.master import models as MM


def embed(text: str) -> list[float]:
    """Deterministic 768-dim embedding stub.

    Hashes the text into 768 8-bit signed bytes, normalizes to unit length,
    and returns the result. Same text always yields the same vector. Purely
    for tests + early integration; replace with a real provider in Phase 2.
    """
    dim = M.EMBEDDING_DIM
    raw = hashlib.shake_128(text.lower().strip().encode("utf-8")).digest(dim)
    vec = [(b - 128) / 128.0 for b in raw]
    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [x / norm for x in vec]


def _active_embed(text: str) -> list[float]:
    """Single source of truth for embedding. Routes through
    ``app.genai.embed`` which uses Gemini ``text-embedding-004`` when
    available and falls back to the shake_128 stub otherwise. The
    fallback path keeps the vector space stable so existing chunks
    stay queryable on tenants that haven't enabled Gemini."""
    from app.genai import embed as genai_embed

    return genai_embed.embed_one(text)


def ingest_chunk(session: Session, *, tenant_id: UUID, payload: dict) -> M.DocumentChunk:
    chunk = M.DocumentChunk(
        tenant_id=tenant_id,
        document_source_id=payload["document_source_id"],
        sequence=payload["sequence"],
        text=payload["text"],
        embedding=_active_embed(payload["text"]),
        chunk_metadata=payload.get("chunk_metadata") or {},
    )
    session.add(chunk)
    session.flush()
    session.commit()
    return chunk


def search(
    session: Session,
    *,
    tenant_id: UUID,
    query: str,
    top_k: int = 5,
    document_source_id: UUID | None = None,
) -> list[dict]:
    qvec = _active_embed(query)
    distance = M.DocumentChunk.embedding.cosine_distance(qvec)
    stmt = select(M.DocumentChunk, distance.label("distance")).where(
        M.DocumentChunk.tenant_id == tenant_id,
    )
    if document_source_id is not None:
        stmt = stmt.where(M.DocumentChunk.document_source_id == document_source_id)
    stmt = stmt.order_by(distance.asc()).limit(top_k)

    rows = session.execute(stmt).all()
    hits = []
    for chunk, dist in rows:
        score = 1.0 - float(dist or 0)
        hits.append(
            {
                "document_source_id": chunk.document_source_id,
                "chunk_id": chunk.id,
                "sequence": chunk.sequence,
                "text": chunk.text,
                "score": score,
            }
        )
    return hits


def transcribe_stub(
    session: Session, *, tenant_id: UUID, payload: dict, user_id: UUID | None
) -> dict:
    voice_session_id = payload.get("voice_session_id")
    if voice_session_id is None:
        vs = M.VoiceSession(
            tenant_id=tenant_id,
            user_id=user_id,
            locale=payload.get("locale"),
        )
        session.add(vs)
        session.flush()
        voice_session_id = vs.id

    text = _resolve_transcript_text(payload)
    next_seq = session.execute(
        select(func.coalesce(func.max(M.VoiceTranscript.sequence), 0)).where(
            M.VoiceTranscript.tenant_id == tenant_id,
            M.VoiceTranscript.voice_session_id == voice_session_id,
        )
    ).scalar()
    seq = (next_seq or 0) + 1

    tr = M.VoiceTranscript(
        tenant_id=tenant_id,
        voice_session_id=voice_session_id,
        sequence=seq,
        text=text,
    )
    session.add(tr)
    session.flush()
    session.commit()
    return {
        "voice_session_id": voice_session_id,
        "transcript_id": tr.id,
        "text": text,
        "sequence": seq,
    }


def _resolve_transcript_text(payload: dict) -> str:
    """Pick the right transcribe path based on payload mode. Order:

    1. ``audio_b64`` → Gemini multi-modal when available, falls back
       to a deterministic stub so dev/CI works without an API key.
    2. ``audio_text`` → passthrough.
    3. Neither → ``[mock transcript]`` (Phase 1j shim).
    """
    audio_b64 = payload.get("audio_b64")
    if audio_b64:
        import base64

        from app.genai import client as genai_client

        try:
            audio_bytes = base64.b64decode(audio_b64, validate=False)
        except Exception:
            return "[invalid audio]"
        mime_type = payload.get("audio_mime_type") or "audio/m4a"
        locale = payload.get("locale")
        client = genai_client.get_client()
        if client is None:
            return f"[stub transcript {len(audio_bytes)} bytes]"
        try:
            return client.transcribe(
                model="gemini-2.5-flash",
                audio_bytes=audio_bytes,
                mime_type=mime_type,
                locale=locale,
            )
        except Exception:
            return f"[stub transcript {len(audio_bytes)} bytes]"
    text = payload.get("audio_text")
    if text:
        return text
    return "[mock transcript]"


_VARIANT_RE = re.compile(r"\b([A-Z][A-Z0-9_-]{1,63})\b")
_QTY_RE = re.compile(r"\b(\d+(?:\.\d+)?)\b")
# Explicit "qty N" / "quantity N" / "of N" anchored qty wins over a stray
# digit inside an operation reference like ``MO-MES-1/10``.
_QTY_LABELED_RE = re.compile(
    r"\b(?:qty|quantity|of)\s+(\d+(?:\.\d+)?)\b", re.IGNORECASE
)


_OP_REF_RE = re.compile(r"\b((?:MO|PO|GRN|SH|WO|FG|LOT|SO)-[A-Z0-9_/-]+)\b", re.IGNORECASE)


def _pick_qty(text: str) -> str | None:
    m = _QTY_LABELED_RE.search(text)
    if m:
        return m.group(1)
    m = _QTY_RE.search(text)
    return m.group(1) if m else None


def _extract_intent(text: str) -> tuple[str, dict, float]:
    """Heuristic intent extractor. Phase 2k extends this beyond
    QUERY_STOCK / DRAFT_SHIPMENT to cover the shop-floor verbs the
    mobile app posts (start, end, declare output, issue material,
    report defect, scan lot). Real LLM-based intent classification
    via Gemini is the next iteration; today's regex is good enough
    to thread the HITL gate end-to-end."""
    lower = text.lower()

    # Shop-floor verbs (Phase 2k MES) — checked before generic ones.
    qty = _pick_qty(text)
    op_refs = _OP_REF_RE.findall(text)
    codes = _VARIANT_RE.findall(text)

    def _longest_code() -> str | None:
        # Prefer the longest VARIANT-style match; falls back to op_refs.
        candidates = list(codes) + list(op_refs)
        return max(candidates, key=len) if candidates else None

    if "start" in lower and "operation" in lower:
        return (
            "START_OP",
            {"production_operation_ref": op_refs[0] if op_refs else None},
            0.8,
        )
    if (("end" in lower or "complete" in lower or "finish" in lower)
            and ("operation" in lower or "op" in lower)):
        return (
            "END_OP",
            {
                "production_operation_ref": op_refs[0] if op_refs else None,
                "qty_good": qty,
            },
            0.8,
        )
    if "declare" in lower and ("output" in lower or "produced" in lower):
        return (
            "DECLARE_OUTPUT",
            {
                "production_order_ref": op_refs[0] if op_refs else None,
                "qty": qty,
            },
            0.75,
        )
    if "issue" in lower and ("material" in lower or "yarn" in lower or "fabric" in lower):
        return (
            "ISSUE_MATERIAL",
            {
                "production_order_ref": op_refs[0] if op_refs else None,
                "qty": qty,
            },
            0.75,
        )
    if "defect" in lower or "reject" in lower:
        return (
            "REPORT_DEFECT",
            {
                "lot_ref": _longest_code(),
                "qty": qty,
                "raw": text,
            },
            0.7,
        )
    if lower.startswith("scan ") or "lot" in lower or "barcode" in lower:
        return (
            "SCAN_LOT",
            {
                "lot_ref": _longest_code(),
            },
            0.8,
        )

    # Phase 4b finance verbs ------------------------------------------
    # "Bill <customer> for shipment <ref>" → DRAFT_INVOICE
    # "Apply ₹X from UTR <ref> to invoice INV-1001" → DRAFT_PAYMENT
    if ("bill" in lower or "invoice" in lower) and ("shipment" in lower or "for" in lower):
        # Look for shipment reference (e.g. SH-1042) and customer name.
        ship_ref = None
        for tok in text.split():
            up = tok.upper().strip(".,;:")
            if up.startswith("SH-") or up.startswith("INV-") or up.startswith("MO-"):
                if up.startswith("SH-"):
                    ship_ref = up
                    break
        return (
            "DRAFT_INVOICE",
            {
                "shipment_ref": ship_ref,
                "raw": text,
            },
            0.7,
        )
    if ("payment" in lower or "received" in lower or "apply" in lower) and (
        "invoice" in lower or "utr" in lower or "₹" in text
    ):
        # Pull invoice references (INV-1001) and an amount if present.
        inv_refs = [
            tok.upper().strip(".,;:")
            for tok in text.split()
            if tok.upper().startswith("INV-")
        ]
        return (
            "RECEIVE_PAYMENT",
            {
                "invoice_refs": inv_refs,
                "amount": qty,
                "raw": text,
            },
            0.7,
        )

    # Phase 4c — vendor invoice / pay vendor
    # "Log vendor invoice <number> against PO <po-number>" → LOG_VENDOR_INVOICE
    if ("vendor invoice" in lower or "supplier invoice" in lower or "log invoice" in lower):
        po_ref = None
        inv_ref = None
        for tok in text.split():
            up = tok.upper().strip(".,;:")
            if up.startswith("PO-") and po_ref is None:
                po_ref = up
            elif (up.startswith("VINV-") or up.startswith("BILL-") or up.startswith("PINV-")) and inv_ref is None:
                inv_ref = up
        return (
            "LOG_VENDOR_INVOICE",
            {
                "po_ref": po_ref,
                "vendor_invoice_ref": inv_ref,
                "amount": qty,
                "raw": text,
            },
            0.7,
        )
    # "Pay vendor for VINV-..." → PAY_VENDOR
    if ("pay vendor" in lower or "pay supplier" in lower) or (
        ("pay" in lower) and ("vinv" in lower or "supplier" in lower)
    ):
        vinv_refs = [
            tok.upper().strip(".,;:")
            for tok in text.split()
            if tok.upper().startswith(("VINV-", "BILL-", "PINV-"))
        ]
        return (
            "PAY_VENDOR",
            {
                "vendor_invoice_refs": vinv_refs,
                "amount": qty,
                "raw": text,
            },
            0.7,
        )

    # Phase 1j legacy verbs
    if "stock" in lower or "balance" in lower or "inventory" in lower:
        codes = _VARIANT_RE.findall(text)
        return "QUERY_STOCK", {"variant_code": codes[0] if codes else None}, 0.85
    if "ship" in lower or "dispatch" in lower:
        codes = _VARIANT_RE.findall(text)
        return (
            "DRAFT_SHIPMENT",
            {
                "variant_code": codes[0] if codes else None,
                "qty": qty.group(1) if qty else None,
            },
            0.6,
        )
    return "UNKNOWN", {"raw": text}, 0.1


def interpret(
    session: Session,
    *,
    tenant_id: UUID,
    text: str,
    voice_session_id: UUID | None,
    user_id: UUID | None,
) -> dict:
    kind, params, conf = _extract_intent(text)
    intent = M.Intent(
        tenant_id=tenant_id,
        voice_session_id=voice_session_id,
        user_id=user_id,
        kind=kind,
        confidence=Decimal(str(round(conf, 4))),
        parameters=params,
        status="PROPOSED",
        transcript_text=text,
        confirmation_token=secrets.token_urlsafe(24),
    )
    session.add(intent)
    session.flush()

    # Best-effort entity linking (variant codes only for now)
    code = params.get("variant_code")
    if code:
        variant = session.execute(
            select(MM.ProductVariant).where(
                MM.ProductVariant.tenant_id == tenant_id,
                MM.ProductVariant.code == code,
            )
        ).scalar_one_or_none()
        if variant is not None:
            session.add(
                M.EntityLink(
                    tenant_id=tenant_id,
                    intent_id=intent.id,
                    entity_kind="VARIANT",
                    entity_id=str(variant.id),
                    label=variant.code,
                )
            )

    session.commit()
    return {
        "intent_id": intent.id,
        "kind": intent.kind,
        "confidence": float(intent.confidence),
        "parameters": intent.parameters,
        "confirmation_token": intent.confirmation_token,
        "requires_confirmation": True,
    }


def confirm(
    session: Session,
    *,
    tenant_id: UUID,
    intent_id: UUID,
    confirmation_token: str,
) -> dict:
    intent = session.get(M.Intent, intent_id)
    if intent is None or intent.tenant_id != tenant_id:
        raise NotFoundError("Intent not found")
    if intent.confirmation_token != confirmation_token:
        raise ValueError("invalid confirmation token")
    if intent.status != "PROPOSED":
        raise ValueError(f"intent is in terminal state {intent.status}")

    params = intent.parameters or {}
    result: dict = {}
    if intent.kind == "QUERY_STOCK":
        code = params.get("variant_code")
        if not code:
            raise ValueError("QUERY_STOCK requires variant_code")
        variant = session.execute(
            select(MM.ProductVariant).where(
                MM.ProductVariant.tenant_id == tenant_id,
                MM.ProductVariant.code == code,
            )
        ).scalar_one_or_none()
        if variant is None:
            raise NotFoundError(f"unknown variant {code!r}")
        total = session.execute(
            select(func.coalesce(func.sum(IM.InventoryBalance.qty_primary), 0)).where(
                IM.InventoryBalance.tenant_id == tenant_id,
                IM.InventoryBalance.product_variant_id == variant.id,
            )
        ).scalar()
        result = {
            "variant_id": str(variant.id),
            "variant_code": variant.code,
            "qty_primary": str(total or 0),
        }

    elif intent.kind == "SCAN_LOT":
        # Resolve a lot by code; return its balance + product binding.
        from app.modules.inventory import models as IM2

        code = params.get("lot_ref")
        if not code:
            raise ValueError("SCAN_LOT requires lot_ref")
        lot = session.execute(
            select(IM2.Lot).where(
                IM2.Lot.tenant_id == tenant_id,
                IM2.Lot.code == code,
            )
        ).scalar_one_or_none()
        if lot is None:
            raise NotFoundError(f"unknown lot {code!r}")
        bal = session.execute(
            select(func.coalesce(func.sum(IM2.InventoryBalance.qty_primary), 0)).where(
                IM2.InventoryBalance.tenant_id == tenant_id,
                IM2.InventoryBalance.lot_id == lot.id,
            )
        ).scalar()
        result = {
            "lot_id": str(lot.id),
            "lot_code": lot.code,
            "product_variant_id": str(lot.product_variant_id),
            "qty_primary": str(bal or 0),
            "is_quarantined": bool(lot.is_quarantined),
        }

    elif intent.kind == "END_OP":
        # End operation: bridge into production.complete_operation.
        # Operator user_id is required so HR auth (Phase 2g) can gate.
        from app.modules.production import models as PRDM2
        from app.modules.production import service as prod_service

        ref = params.get("production_operation_ref")
        qty = params.get("qty_good")
        if not ref or not qty:
            raise ValueError("END_OP requires production_operation_ref and qty_good")
        # Treat ref as the op's `code` (e.g. "MO-1/01") via PO+sequence lookup.
        op = None
        if "/" in ref:
            po_number, _sep, seq_str = ref.partition("/")
            try:
                seq = int(seq_str)
            except ValueError:
                seq = None
            if seq is not None:
                po = session.execute(
                    select(PRDM2.ProductionOrder).where(
                        PRDM2.ProductionOrder.tenant_id == tenant_id,
                        PRDM2.ProductionOrder.number == po_number,
                    )
                ).scalar_one_or_none()
                if po is not None:
                    op = session.execute(
                        select(PRDM2.ProductionOperation).where(
                            PRDM2.ProductionOperation.tenant_id == tenant_id,
                            PRDM2.ProductionOperation.production_order_id == po.id,
                            PRDM2.ProductionOperation.sequence == seq,
                        )
                    ).scalar_one_or_none()
        if op is None:
            raise NotFoundError(f"could not resolve operation {ref!r}")
        try:
            payload = {
                "production_operation_id": op.id,
                "qty_good": qty,
                "operator_user_id": intent.user_id,
            }
            prod_service.complete_operation(
                session, tenant_id=tenant_id, payload=payload
            )
        except Exception as e:
            raise ValueError(f"complete_operation failed: {e}") from e
        result = {
            "production_operation_id": str(op.id),
            "qty_good": qty,
        }

    elif intent.kind in ("START_OP", "DECLARE_OUTPUT", "ISSUE_MATERIAL"):
        # These verbs need richer context (location, lot, uom). The
        # mobile app collects that in a structured pre-confirm step;
        # the executor delegates to the existing /production endpoints.
        # Phase 2k MES MVP returns NEEDS_CONTEXT so the UI prompts the
        # operator for the missing fields and re-issues a fresh
        # interpret. Phase 2k+ wires direct shortcuts.
        result = {
            "executed": False,
            "reason": f"{intent.kind} requires structured context; ask operator to confirm via the production form.",
            "params": params,
        }

    elif intent.kind == "REPORT_DEFECT":
        # Mobile-floor defect log: spawn a NonConformance + (if a lot
        # is identified) flag the lot quarantined. Phase 2e AIDD will
        # graduate this to a vision-classified defect record.
        from app.modules.inventory import models as IM3
        from app.modules.quality import models as QM
        from uuid import uuid4 as _uuid

        ref = params.get("lot_ref")
        lot = None
        if ref:
            lot = session.execute(
                select(IM3.Lot).where(
                    IM3.Lot.tenant_id == tenant_id, IM3.Lot.code == ref
                )
            ).scalar_one_or_none()
        nc = QM.NonConformance(
            tenant_id=tenant_id,
            number=f"NC-MES-{_uuid().hex[:8].upper()}",
            lot_id=lot.id if lot else None,
            severity="MINOR",
            description=(params.get("raw") or "shop-floor defect report"),
            status="OPEN",
        )
        session.add(nc)
        if lot is not None:
            lot.is_quarantined = True
        session.flush()
        result = {
            "non_conformance_id": str(nc.id),
            "lot_id": str(lot.id) if lot else None,
            "quarantined": bool(lot is not None),
        }

    elif intent.kind == "DRAFT_INVOICE":
        # Phase 4b — voice-first AR. Resolve the shipment ref to a
        # shipment, explode its lines into an invoice draft. The user
        # confirms / posts via the /finance UI.
        from app.modules.finance import service as fin_service
        from app.modules.sales import models as SLM2
        from uuid import uuid4 as _uuid

        ship_ref = params.get("shipment_ref")
        if not ship_ref:
            result = {"executed": False, "reason": "DRAFT_INVOICE needs a shipment reference (SH-...)"}
        else:
            shipment = session.execute(
                select(SLM2.Shipment).where(
                    SLM2.Shipment.tenant_id == tenant_id, SLM2.Shipment.number == ship_ref
                )
            ).scalar_one_or_none()
            if shipment is None:
                result = {"executed": False, "reason": f"shipment {ship_ref!r} not found"}
            else:
                inv_number = f"INV-VOICE-{_uuid().hex[:8].upper()}"
                inv = fin_service.create_invoice_from_shipment(
                    session,
                    tenant_id=tenant_id,
                    shipment_id=shipment.id,
                    number=inv_number,
                )
                result = {
                    "executed": True,
                    "invoice_id": str(inv.id),
                    "invoice_number": inv.number,
                    "status": inv.status,
                    "total": str(inv.total),
                    "next_step": "review on /finance and click Post to emit the journal",
                }

    elif intent.kind == "RECEIVE_PAYMENT":
        # Phase 4b — voice-first AR. Resolve invoice refs → drafts a
        # payment with one application per matched invoice. The user
        # confirms amount + applies, then Posts on /finance.
        from app.modules.finance import service as fin_service
        from uuid import uuid4 as _uuid

        inv_refs = params.get("invoice_refs") or []
        amount = params.get("amount")
        if not inv_refs or not amount:
            result = {
                "executed": False,
                "reason": "RECEIVE_PAYMENT needs invoice refs (INV-...) and an amount",
            }
        else:
            from app.modules.finance import models as FM2

            matched = session.execute(
                select(FM2.CustomerInvoice).where(
                    FM2.CustomerInvoice.tenant_id == tenant_id,
                    FM2.CustomerInvoice.number.in_(inv_refs),
                )
            ).scalars().all()
            if not matched:
                result = {"executed": False, "reason": f"no invoices matched {inv_refs!r}"}
            else:
                # one customer per payment; pick the first matched
                customer_id = matched[0].customer_id
                pay_amt = Decimal(str(amount))
                # Greedy apply: each invoice up to its balance
                applications = []
                remaining = pay_amt
                for inv in matched:
                    if remaining <= 0:
                        break
                    bal = inv.balance or Decimal("0")
                    if bal <= 0:
                        continue
                    applied = min(remaining, bal)
                    applications.append(
                        {"invoice_id": inv.id, "applied_amount": applied}
                    )
                    remaining -= applied
                pay = fin_service.create_payment(
                    session,
                    tenant_id=tenant_id,
                    payload={
                        "number": f"RCT-VOICE-{_uuid().hex[:8].upper()}",
                        "customer_id": customer_id,
                        "amount": pay_amt,
                        "method": "NEFT",
                        "applications": applications,
                    },
                )
                result = {
                    "executed": True,
                    "payment_id": str(pay.id),
                    "payment_number": pay.number,
                    "amount": str(pay.amount),
                    "applied_total": str(pay.applied_total),
                    "applications": [
                        {"invoice_id": str(a["invoice_id"]), "applied": str(a["applied_amount"])}
                        for a in applications
                    ],
                    "next_step": "open the receipt on /finance and click Post to emit the journal",
                }

    else:
        result = {"executed": False, "reason": f"no executor for intent kind {intent.kind!r}"}

    intent.status = "EXECUTED" if result.get("executed", True) else "REJECTED"
    intent.result = result
    session.commit()
    return {
        "intent_id": intent.id,
        "status": intent.status,
        "result": result,
    }
