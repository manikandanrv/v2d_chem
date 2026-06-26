from uuid import UUID

from fastapi import APIRouter, Depends, Header

from app.deps import get_capture_session, get_db, get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.mes import device_service, models as M, schemas as S, service


router = APIRouter(prefix="/api/v1/mes")
router.include_router(
    _crud_router(
        "/device-sessions",
        "mes.device_sessions",
        M.DeviceSession,
        S.DeviceSessionIn,
        S.DeviceSessionOut,
    )
)


# --- Phase 3a device fleet ------------------------------------------------

@router.post("/devices", response_model=S.DeviceCreateOut, status_code=201, tags=["mes.devices"])
def create_device(body: S.DeviceCreateIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return device_service.create_device(db, tenant_id=principal.tenant_id, payload=body.model_dump())


@router.get("/devices", response_model=list[S.DeviceOut], tags=["mes.devices"])
def list_devices(scope=Depends(get_scoped_session)):
    db, principal = scope
    return device_service.list_devices(db, tenant_id=principal.tenant_id)


@router.post("/devices/{device_id}/revoke", response_model=S.DeviceOut, tags=["mes.devices"])
def revoke_device(device_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return device_service.revoke_device(db, tenant_id=principal.tenant_id, device_id=device_id)


@router.post(
    "/devices/{device_id}/regenerate-enrollment",
    response_model=S.DeviceCreateOut,
    tags=["mes.devices"],
)
def regenerate_enrollment(device_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return device_service.regenerate_enrollment(db, tenant_id=principal.tenant_id, device_id=device_id)


@router.post("/devices/enroll", response_model=S.DeviceEnrollOut, tags=["mes.devices"])
def enroll_device(body: S.DeviceEnrollIn, db=Depends(get_db)):
    """Mobile-side enrollment redemption. Unauthenticated; the
    enrollment payload is the auth factor. Tenant scoping is derived
    from the device row (each device belongs to exactly one tenant)."""
    from sqlalchemy import text
    # Bind the GUC to the device's tenant before mutating so RLS lets
    # us write back to ``mes.device``. The device row resolution does
    # not need the tenant binding because we look it up by primary
    # key, but the subsequent UPDATE does.
    out = device_service.enroll_device(db, payload=body.model_dump())
    db.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": str(out["tenant_id"])})
    return out


@router.post("/devices/attest", response_model=S.DeviceOut, tags=["mes.devices"])
def attest_device(
    body: S.DeviceAttestIn,
    x_device_token: str | None = Header(default=None, alias="X-Device-Token"),
    db=Depends(get_db),
):
    from app.core.errors import CodedHTTPException
    from sqlalchemy import text
    if not x_device_token:
        raise CodedHTTPException(401, "device.missing_header")
    # Resolve the device first (sets us up for the tenant binding).
    dev = device_service._verify_device_token(db, x_device_token)
    db.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": str(dev.tenant_id)})
    return device_service.attest_device(db, device_token=x_device_token, payload=body.model_dump())


@router.post("/capture/voice", response_model=S.CaptureOut, tags=["mes.capture"])
def capture_voice(body: S.CaptureVoiceIn, scope=Depends(get_capture_session)):
    db, principal = scope
    return service.capture_voice(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        device_session_id=body.device_session_id,
        audio_text=body.audio_text,
        audio_ref=body.audio_ref,
        work_center_id=body.work_center_id,
    )


@router.post("/capture/qr", response_model=S.CaptureOut, tags=["mes.capture"])
def capture_qr(body: S.CaptureQrIn, scope=Depends(get_capture_session)):
    db, principal = scope
    return service.capture_qr(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        device_session_id=body.device_session_id,
        raw_qr=body.raw_qr,
        work_center_id=body.work_center_id,
    )


@router.post("/capture/vision", response_model=S.CaptureOut, tags=["mes.capture"])
def capture_vision(body: S.CaptureVisionIn, scope=Depends(get_capture_session)):
    db, principal = scope
    return service.capture_vision(
        db,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
        device_session_id=body.device_session_id,
        image_ref=body.image_ref,
        hint=body.hint,
        extracted_text=body.extracted_text,
        work_center_id=body.work_center_id,
    )