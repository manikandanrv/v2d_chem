"""Phase 2k MES (Manufacturing Execution System) shop-floor capture.

Schema: mes

3 tables: ``device_session`` (paired mobile device + operator binding),
``capture_event`` (append-only event log: voice / vision / QR / manual)
and ``capture_intent`` (links a capture_event to an ``ai.intent`` row
so the Phase 1j HITL ``/ai/confirm`` gate executes the operator's
spoken / scanned action against the existing service path).

The mobile app posts to ``POST /api/v1/mes/capture/voice``,
``/capture/qr``, ``/capture/vision`` with the operator's device token.
The capture service:
  1. Records the raw event (audit trail).
  2. Resolves text via Gemini (voice) or barcode lookup (QR) or
     OCR/vision (vision).
  3. Calls ``ai.service.interpret`` to write a PROPOSED ``ai.intent``
     row with a confirmation token.
  4. Returns the intent id + token to the mobile.
  5. Operator reviews on-screen, taps confirm → ``POST /ai/confirm``
     fires the existing executor (which calls into production /
     inventory / quality services).

This is the canonical shop-floor data-capture flow: every voice
command + QR scan + vision read becomes a HITL-gated intent. The
existing Phase 1j safety property (interpret never mutates; confirm
does) is preserved end-to-end.
"""

from datetime import datetime as DateTimeType
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


CAPTURE_KINDS = ("VOICE", "VISION", "QR", "MANUAL")
CAPTURE_STATES = ("CAPTURED", "INTERPRETED", "CONFIRMED", "EXECUTED", "REJECTED", "FAILED")
DEVICE_STATES = ("ACTIVE", "REVOKED")
DEVICE_FLEET_STATES = ("PENDING", "ACTIVE", "REVOKED", "LOST")


class Device(Base, TenantMixin, TimestampMixin):
    """Phase 3a device fleet. A row per physical handheld / tablet
    that the tenant has approved for shop-floor use. The device is
    enrolled once via a one-time secret QR (admin issues, mobile
    redeems), then carries a long-lived ``device JWT`` (90d) on every
    call. Revoking a row flips ``status='REVOKED'`` and the next
    request 401s.

    The dual-token model keeps two concerns orthogonal:
      * device JWT — authenticates the *box* (rogue device guard)
      * session JWT — authenticates the *operator* (PIN login)

    Both required on mutating capture endpoints. ``device_uuid`` is
    the hardware-derived stable id supplied by the mobile (e.g. iOS
    identifierForVendor / Android ANDROID_ID). It is unique per
    tenant so the same physical device can be registered to multiple
    tenants without leaking identity.
    """

    __tablename__ = "device"
    __table_args__ = (
        UniqueConstraint("tenant_id", "device_uuid", name="uq_mes_device_uuid"),
        UniqueConstraint("tenant_id", "code", name="uq_mes_device_code"),
        Index("ix_mes_device_status", "tenant_id", "status"),
        Index("ix_mes_device_plant", "tenant_id", "assigned_plant_id"),
        {"schema": "mes"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    device_uuid: Mapped[str | None] = mapped_column(String(128))
    assigned_plant_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.plant.id", ondelete="SET NULL")
    )
    assigned_work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(
        SAEnum(*DEVICE_FLEET_STATES, name="mes_device_fleet_status"),
        default="PENDING",
        nullable=False,
    )
    enrollment_secret_hash: Mapped[str | None] = mapped_column(String(255))
    enrollment_expires_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    device_jwt_jti: Mapped[str | None] = mapped_column(String(64))
    enrolled_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    last_attestation_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    app_version: Mapped[str | None] = mapped_column(String(32))
    os_version: Mapped[str | None] = mapped_column(String(64))
    model: Mapped[str | None] = mapped_column(String(128))
    preferred_locale: Mapped[str] = mapped_column(String(8), default="en", nullable=False)


class DeviceSession(Base, TenantMixin, TimestampMixin):
    """Paired mobile device. The operator's user_id binds the device
    to a person; ``last_seen_at`` lets a tenant audit who used what.
    Tokens are managed by the existing JWT auth path; this row is the
    shop-floor-specific operator/device manifest."""

    __tablename__ = "device_session"
    __table_args__ = (
        UniqueConstraint("tenant_id", "device_code", name="uq_mes_device_session_code"),
        Index("ix_mes_device_session_user", "tenant_id", "user_id"),
        Index("ix_mes_device_session_status", "tenant_id", "status"),
        {"schema": "mes"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    device_code: Mapped[str] = mapped_column(String(64), nullable=False)
    device_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("mes.device.id", ondelete="SET NULL")
    )
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    psm_machine_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("planning.psm_machine.id", ondelete="SET NULL")
    )
    last_seen_at: Mapped[DateTimeType | None] = mapped_column(DateTime(timezone=True))
    locale: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(SAEnum(*DEVICE_STATES, name="mes_device_status"), default="ACTIVE", nullable=False)


class CaptureEvent(Base, TenantMixin):
    """Append-only event log. Every voice command, vision read, QR
    scan, or manual entry is recorded with the raw payload (audio_ref
    / image_ref / raw_qr / payload JSON) so the audit trail is
    complete even if interpretation later fails."""

    __tablename__ = "capture_event"
    __table_args__ = (
        Index("ix_mes_capture_event_device", "tenant_id", "device_session_id"),
        Index("ix_mes_capture_event_kind", "tenant_id", "kind"),
        Index("ix_mes_capture_event_status", "tenant_id", "status"),
        Index("ix_mes_capture_event_occurred", "tenant_id", "occurred_at"),
        {"schema": "mes"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    device_session_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("mes.device_session.id", ondelete="SET NULL")
    )
    operator_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    work_center_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.work_center.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(SAEnum(*CAPTURE_KINDS, name="mes_capture_kind"), nullable=False)
    occurred_at: Mapped[DateTimeType] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    raw_text: Mapped[str | None] = mapped_column(String)
    audio_ref: Mapped[str | None] = mapped_column(String(1000))
    image_ref: Mapped[str | None] = mapped_column(String(1000))
    raw_qr: Mapped[str | None] = mapped_column(String(1000))
    resolved_text: Mapped[str | None] = mapped_column(String)
    resolved_entity_kind: Mapped[str | None] = mapped_column(String(32))
    resolved_entity_id: Mapped[str | None] = mapped_column(String(96))
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*CAPTURE_STATES, name="mes_capture_status"), default="CAPTURED", nullable=False)
    error: Mapped[str | None] = mapped_column(String(1000))


class CaptureIntent(Base, TenantMixin):
    """Bridge row: ``capture_event`` ↔ ``ai.intent``. Lets us walk
    from a shop-floor scan to the HITL-gated executor."""

    __tablename__ = "capture_intent"
    __table_args__ = (
        UniqueConstraint("tenant_id", "capture_event_id", name="uq_mes_capture_intent_event"),
        Index("ix_mes_capture_intent_intent", "tenant_id", "intent_id"),
        {"schema": "mes"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    capture_event_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("mes.capture_event.id", ondelete="CASCADE"), nullable=False
    )
    intent_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ai.intent.id", ondelete="CASCADE"), nullable=False
    )
