from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


# --- Phase 3a device fleet -------------------------------------------------

class DeviceCreateIn(_Base):
    code: str
    name: str
    assigned_plant_id: UUID | None = None
    assigned_work_center_id: UUID | None = None
    preferred_locale: str = Field(default="en", pattern=r"^(en|ta|hi)$")


class DeviceOut(_Base):
    id: UUID
    code: str
    name: str
    device_uuid: str | None
    assigned_plant_id: UUID | None
    assigned_work_center_id: UUID | None
    status: str
    enrollment_expires_at: datetime | None
    enrolled_at: datetime | None
    last_attestation_at: datetime | None
    app_version: str | None
    os_version: str | None
    model: str | None
    preferred_locale: str


class DeviceCreateOut(DeviceOut):
    """Returned from POST /mes/devices. ``enrollment_payload`` is the
    one-time pairing string the admin must hand to the mobile (e.g.
    rendered as a QR). It is NOT persisted in plain form — only the
    bcrypt hash is stored — so this is the only chance to read it."""

    enrollment_payload: str


class DeviceEnrollIn(_Base):
    """Mobile redeems the pairing QR. The payload encodes the device
    row id + the cleartext secret; mobile also supplies a stable
    hardware identifier so the row gets pinned to the physical box."""

    enrollment_payload: str
    device_uuid: str
    model: str | None = None
    os_version: str | None = None
    app_version: str | None = None


class DeviceEnrollOut(_Base):
    device_id: UUID
    device_token: str
    expires_at: datetime
    preferred_locale: str
    tenant_id: UUID


class DeviceAttestIn(_Base):
    app_version: str | None = None
    os_version: str | None = None
    model: str | None = None


class OperatorLoginIn(_Base):
    """Operator dual-token sign-in. ``email`` looks up the user in the
    device's tenant; ``pin`` verifies the operator. The device JWT
    travels in the ``X-Device-Token`` header so the request is bound
    to a vetted handheld."""

    email: str
    pin: str


class OperatorLoginOut(_Base):
    access_token: str
    token_type: str = "bearer"
    user_id: UUID
    device_id: UUID
    tenant_id: UUID
    preferred_locale: str
    expires_at: datetime


class DeviceSessionIn(_Base):
    device_code: str
    user_id: UUID | None = None
    work_center_id: UUID | None = None
    psm_machine_id: UUID | None = None
    locale: str | None = None
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|REVOKED)$")


class DeviceSessionOut(DeviceSessionIn):
    id: UUID
    last_seen_at: datetime | None


class CaptureVoiceIn(_Base):
    """Body for /mes/capture/voice. ``audio_text`` is a passthrough
    when no provider is configured (Phase 1 stub semantics); otherwise
    Gemini multi-modal would transcribe the ``audio_ref`` first.
    Phase 2k goes the simple route: caller transcribes on-device (or
    uses /ai/transcribe upstream), passes ``audio_text`` here."""

    device_session_id: UUID | None = None
    audio_ref: str | None = None
    audio_text: str | None = None
    work_center_id: UUID | None = None


class CaptureQrIn(_Base):
    """Body for /mes/capture/qr. ``raw_qr`` is the literal scanned
    string; the service resolves it to the right entity (lot, HU,
    operation, PO) and returns the structured payload."""

    device_session_id: UUID | None = None
    raw_qr: str
    work_center_id: UUID | None = None


class CaptureVisionIn(_Base):
    """Body for /mes/capture/vision. ``image_ref`` is a stored object
    URI (S3 / blob). ``hint`` lets the caller scope what to look for
    (e.g. ``"defect"`` to trigger AIDD; ``"label"`` to OCR a roll
    label). Phase 2k stub returns the hint as the resolved entity
    kind; Phase 2e AIDD ships the real classifier."""

    device_session_id: UUID | None = None
    image_ref: str
    hint: str | None = None
    extracted_text: str | None = None  # caller may pre-extract via Gemini multi-modal
    work_center_id: UUID | None = None


class CaptureOut(BaseModel):
    capture_event_id: UUID
    intent_id: UUID | None
    confirmation_token: str | None
    intent_kind: str | None
    parameters: dict | None
    requires_confirmation: bool
    resolved_entity_kind: str | None
    resolved_entity_id: str | None
    status: str
