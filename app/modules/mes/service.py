"""Phase 2k MES capture services.

Each capture endpoint (voice, qr, vision) records a CaptureEvent and
threads through the Phase 1j HITL pipeline:

  capture → (resolve text/entity) → ai.interpret → CaptureIntent →
  return intent_id + confirmation_token → operator confirms →
  ai.confirm executes the upstream service path.

Cross-module deps:
- ``app.genai.client`` (Gemini multi-modal for vision-mode prompts)
- ``app.modules.ai.service.interpret`` (writes the PROPOSED intent)
- ``app.modules.inventory.models.Lot`` (QR scans resolve to lots)
- ``app.modules.production.models.ProductionOrder`` (QR scans
  resolve to PO numbers and operation sequences)
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.ai import service as ai_service
from app.modules.base.service import NotFoundError
from app.modules.inventory import models as IM
from app.modules.mes import models as M
from app.modules.production import models as PRDM


def _record_event(
    session: Session,
    *,
    tenant_id: UUID,
    kind: str,
    device_session_id: UUID | None,
    operator_user_id: UUID | None,
    work_center_id: UUID | None,
    raw_text: str | None = None,
    audio_ref: str | None = None,
    image_ref: str | None = None,
    raw_qr: str | None = None,
    payload: dict | None = None,
) -> M.CaptureEvent:
    event = M.CaptureEvent(
        tenant_id=tenant_id,
        kind=kind,
        device_session_id=device_session_id,
        operator_user_id=operator_user_id,
        work_center_id=work_center_id,
        raw_text=raw_text,
        audio_ref=audio_ref,
        image_ref=image_ref,
        raw_qr=raw_qr,
        payload=payload or {},
        status="CAPTURED",
    )
    session.add(event)
    session.flush()
    return event


def _link_intent_to_event(
    session: Session, *, tenant_id: UUID, event: M.CaptureEvent, intent_id: UUID
) -> None:
    session.add(
        M.CaptureIntent(
            tenant_id=tenant_id,
            capture_event_id=event.id,
            intent_id=intent_id,
        )
    )
    session.flush()


def _bump_device_last_seen(session: Session, *, tenant_id: UUID, device_session_id: UUID | None) -> None:
    if device_session_id is None:
        return
    dev = session.get(M.DeviceSession, device_session_id)
    if dev is None or dev.tenant_id != tenant_id:
        return
    dev.last_seen_at = datetime.now(timezone.utc)
    session.flush()


def capture_voice(
    session: Session,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    device_session_id: UUID | None,
    audio_text: str | None,
    audio_ref: str | None,
    work_center_id: UUID | None,
) -> dict:
    """Operator speaks; mobile transcribed on-device or via
    /ai/transcribe. We get the text here, write CaptureEvent, run
    the interpreter, return the HITL token."""
    text = audio_text or ""
    event = _record_event(
        session,
        tenant_id=tenant_id,
        kind="VOICE",
        device_session_id=device_session_id,
        operator_user_id=user_id,
        work_center_id=work_center_id,
        raw_text=text,
        audio_ref=audio_ref,
        payload={},
    )

    if not text.strip():
        event.status = "FAILED"
        event.error = "empty audio_text"
        session.commit()
        return _empty_result(event, status="FAILED")

    # Reuse the AI interpret pipeline so the HITL guarantee holds.
    interp = ai_service.interpret(
        session,
        tenant_id=tenant_id,
        text=text,
        voice_session_id=None,
        user_id=user_id,
    )

    event.resolved_text = text
    event.status = "INTERPRETED"
    _link_intent_to_event(session, tenant_id=tenant_id, event=event, intent_id=interp["intent_id"])
    _bump_device_last_seen(session, tenant_id=tenant_id, device_session_id=device_session_id)
    session.commit()

    return {
        "capture_event_id": event.id,
        "intent_id": interp["intent_id"],
        "confirmation_token": interp["confirmation_token"],
        "intent_kind": interp["kind"],
        "parameters": interp["parameters"],
        "requires_confirmation": True,
        "resolved_entity_kind": None,
        "resolved_entity_id": None,
        "status": event.status,
    }


def capture_qr(
    session: Session,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    device_session_id: UUID | None,
    raw_qr: str,
    work_center_id: UUID | None,
) -> dict:
    """QR/barcode scan. Resolves the literal string to one of:
    inventory.Lot, production.ProductionOrder (number) or
    production.ProductionOperation (PO/seq). The resolved entity
    becomes the parameters of an interpreted SCAN_LOT or START_OP
    intent."""
    event = _record_event(
        session,
        tenant_id=tenant_id,
        kind="QR",
        device_session_id=device_session_id,
        operator_user_id=user_id,
        work_center_id=work_center_id,
        raw_qr=raw_qr,
        payload={},
    )
    code = (raw_qr or "").strip()
    if not code:
        event.status = "FAILED"
        event.error = "empty qr"
        session.commit()
        return _empty_result(event, status="FAILED")

    # Try lot first (most common shop-floor scan)
    lot = session.execute(
        select(IM.Lot).where(IM.Lot.tenant_id == tenant_id, IM.Lot.code == code)
    ).scalar_one_or_none()
    if lot is not None:
        event.resolved_entity_kind = "LOT"
        event.resolved_entity_id = str(lot.id)
        # Frame as a "scan lot CODE" command for the interpreter
        text = f"scan lot {code}"
        interp = ai_service.interpret(
            session,
            tenant_id=tenant_id,
            text=text,
            voice_session_id=None,
            user_id=user_id,
        )
        event.resolved_text = text
        event.status = "INTERPRETED"
        _link_intent_to_event(session, tenant_id=tenant_id, event=event, intent_id=interp["intent_id"])
        _bump_device_last_seen(session, tenant_id=tenant_id, device_session_id=device_session_id)
        session.commit()
        return {
            "capture_event_id": event.id,
            "intent_id": interp["intent_id"],
            "confirmation_token": interp["confirmation_token"],
            "intent_kind": interp["kind"],
            "parameters": interp["parameters"],
            "requires_confirmation": True,
            "resolved_entity_kind": "LOT",
            "resolved_entity_id": str(lot.id),
            "status": event.status,
        }

    # Try production_order number
    po = session.execute(
        select(PRDM.ProductionOrder).where(
            PRDM.ProductionOrder.tenant_id == tenant_id,
            PRDM.ProductionOrder.number == code,
        )
    ).scalar_one_or_none()
    if po is not None:
        event.resolved_entity_kind = "PRODUCTION_ORDER"
        event.resolved_entity_id = str(po.id)
        text = f"start operation {code}"
        interp = ai_service.interpret(
            session,
            tenant_id=tenant_id,
            text=text,
            voice_session_id=None,
            user_id=user_id,
        )
        event.resolved_text = text
        event.status = "INTERPRETED"
        _link_intent_to_event(session, tenant_id=tenant_id, event=event, intent_id=interp["intent_id"])
        _bump_device_last_seen(session, tenant_id=tenant_id, device_session_id=device_session_id)
        session.commit()
        return {
            "capture_event_id": event.id,
            "intent_id": interp["intent_id"],
            "confirmation_token": interp["confirmation_token"],
            "intent_kind": interp["kind"],
            "parameters": interp["parameters"],
            "requires_confirmation": True,
            "resolved_entity_kind": "PRODUCTION_ORDER",
            "resolved_entity_id": str(po.id),
            "status": event.status,
        }

    # No match — record the unresolved QR for offline review.
    event.status = "FAILED"
    event.error = f"could not resolve QR {code!r} to a known entity"
    session.commit()
    return _empty_result(event, status="FAILED")


def capture_vision(
    session: Session,
    *,
    tenant_id: UUID,
    user_id: UUID | None,
    device_session_id: UUID | None,
    image_ref: str,
    hint: str | None,
    extracted_text: str | None,
    work_center_id: UUID | None,
) -> dict:
    """Vision capture. Phase 2k MVP records the event, optionally
    runs the caller-supplied OCR text through ``ai.interpret`` so
    label-text reads route through the same HITL gate. Phase 2e AIDD
    will add a true vision classifier (defect detection); for now
    ``hint='defect'`` writes a REPORT_DEFECT intent shell."""
    event = _record_event(
        session,
        tenant_id=tenant_id,
        kind="VISION",
        device_session_id=device_session_id,
        operator_user_id=user_id,
        work_center_id=work_center_id,
        image_ref=image_ref,
        payload={"hint": hint},
    )

    # Build the text the interpreter sees from hint + extracted_text.
    if hint == "defect":
        text = f"defect on lot {extracted_text or ''}".strip()
    elif extracted_text:
        text = extracted_text
    else:
        event.status = "FAILED"
        event.error = "vision capture needs extracted_text or hint=defect"
        session.commit()
        return _empty_result(event, status="FAILED")

    interp = ai_service.interpret(
        session,
        tenant_id=tenant_id,
        text=text,
        voice_session_id=None,
        user_id=user_id,
    )
    event.resolved_text = text
    event.status = "INTERPRETED"
    _link_intent_to_event(session, tenant_id=tenant_id, event=event, intent_id=interp["intent_id"])
    _bump_device_last_seen(session, tenant_id=tenant_id, device_session_id=device_session_id)
    session.commit()
    return {
        "capture_event_id": event.id,
        "intent_id": interp["intent_id"],
        "confirmation_token": interp["confirmation_token"],
        "intent_kind": interp["kind"],
        "parameters": interp["parameters"],
        "requires_confirmation": True,
        "resolved_entity_kind": None,
        "resolved_entity_id": None,
        "status": event.status,
    }


def _empty_result(event: M.CaptureEvent, *, status: str) -> dict:
    return {
        "capture_event_id": event.id,
        "intent_id": None,
        "confirmation_token": None,
        "intent_kind": None,
        "parameters": None,
        "requires_confirmation": False,
        "resolved_entity_kind": event.resolved_entity_kind,
        "resolved_entity_id": event.resolved_entity_id,
        "status": status,
    }
