"""Phase 1j: AI foundation.

Schema: ai

``document_source`` records ingested document origins (file path, URL, or
opaque identifier). ``document_chunk`` holds 768-dim embeddings via the
pgvector extension. Voice flows write a ``voice_session`` per call, with
``voice_transcript`` rows for incremental utterances. Each intent
recognized from a transcript is recorded as an ``intent`` row in PROPOSED
state; only after explicit ``/ai/confirm`` does it transition to
EXECUTED — voice never mutates ERP state on its own.
"""

from datetime import datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


SOURCE_KINDS = ("FILE", "URL", "MANUAL", "MODULE")
INTENT_STATES = ("PROPOSED", "CONFIRMED", "EXECUTED", "REJECTED", "EXPIRED")
ENTITY_KINDS = ("VARIANT", "LOT", "CUSTOMER", "SUPPLIER", "PURCHASE_ORDER", "SALES_ORDER", "PRODUCTION_ORDER", "OTHER")

EMBEDDING_DIM = 768


class DocumentSource(Base, TenantMixin, TimestampMixin):
    __tablename__ = "document_source"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_ai_doc_source_code"),
        {"schema": "ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    title: Mapped[str] = mapped_column(String(400), nullable=False)
    kind: Mapped[str] = mapped_column(SAEnum(*SOURCE_KINDS, name="ai_source_kind"), nullable=False)
    uri: Mapped[str | None] = mapped_column(String(1000))
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict, nullable=False)


class DocumentChunk(Base, TenantMixin):
    __tablename__ = "document_chunk"
    __table_args__ = (
        UniqueConstraint("tenant_id", "document_source_id", "sequence", name="uq_ai_doc_chunk_seq"),
        Index("ix_ai_doc_chunk_source", "tenant_id", "document_source_id"),
        {"schema": "ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    document_source_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai.document_source.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(String, nullable=False)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    chunk_metadata: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class VoiceSession(Base, TenantMixin, TimestampMixin):
    __tablename__ = "voice_session"
    __table_args__ = (
        Index("ix_ai_voice_session_user", "tenant_id", "user_id"),
        {"schema": "ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locale: Mapped[str | None] = mapped_column(String(16))


class VoiceTranscript(Base, TenantMixin):
    __tablename__ = "voice_transcript"
    __table_args__ = (
        Index("ix_ai_transcript_session", "tenant_id", "voice_session_id"),
        {"schema": "ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    voice_session_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai.voice_session.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(String, nullable=False)
    audio_ref: Mapped[str | None] = mapped_column(String(1000))
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Intent(Base, TenantMixin, TimestampMixin):
    """A structured intent extracted from voice / chat. Lives in PROPOSED
    state until ``/ai/confirm`` flips it to EXECUTED."""

    __tablename__ = "intent"
    __table_args__ = (
        Index("ix_ai_intent_status", "tenant_id", "status"),
        Index("ix_ai_intent_session", "tenant_id", "voice_session_id"),
        {"schema": "ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    voice_session_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("ai.voice_session.id", ondelete="SET NULL")
    )
    user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    confidence: Mapped[float] = mapped_column(Numeric(5, 4), default=0, nullable=False)
    parameters: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*INTENT_STATES, name="ai_intent_status"), default="PROPOSED", nullable=False)
    transcript_text: Mapped[str | None] = mapped_column(String)
    result: Mapped[dict | None] = mapped_column(JSON)
    confirmation_token: Mapped[str] = mapped_column(String(64), nullable=False)


class EntityLink(Base, TenantMixin):
    __tablename__ = "entity_link"
    __table_args__ = (
        Index("ix_ai_entity_link_intent", "tenant_id", "intent_id"),
        Index("ix_ai_entity_link_kind_id", "tenant_id", "entity_kind", "entity_id"),
        {"schema": "ai"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    intent_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("ai.intent.id", ondelete="CASCADE"),
        nullable=False,
    )
    entity_kind: Mapped[str] = mapped_column(SAEnum(*ENTITY_KINDS, name="ai_entity_kind"), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(96), nullable=False)
    label: Mapped[str | None] = mapped_column(String(200))
