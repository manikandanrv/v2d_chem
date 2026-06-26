from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class DocumentSourceIn(_Base):
    code: str
    title: str
    kind: str = Field(pattern=r"^(FILE|URL|MANUAL|MODULE)$")
    uri: str | None = None
    metadata: dict = {}


class DocumentSourceOut(DocumentSourceIn):
    id: UUID


class IngestChunkIn(_Base):
    document_source_id: UUID
    sequence: int
    text: str
    chunk_metadata: dict = {}


class IngestChunkOut(BaseModel):
    id: UUID
    document_source_id: UUID
    sequence: int


class TranscribeIn(_Base):
    """Transcribe endpoint. Three input modes (mutually exclusive):

    - ``audio_text`` — passthrough (Phase 1j stub mode; mobile or test
      caller already has the text and just wants the transcript row).
    - ``audio_b64`` + ``audio_mime_type`` — raw bytes from the mobile
      ``record`` package (Phase 3d). Routed to Gemini multi-modal
      when the genai client is available; falls back to a stub when
      not.
    - (future) ``audio_ref`` — S3 / blob URI; Phase 3d+ when an
      object-store upload pipeline lands.
    """

    audio_text: str | None = None
    audio_b64: str | None = None
    audio_mime_type: str | None = None
    locale: str | None = None
    voice_session_id: UUID | None = None


class TranscribeOut(BaseModel):
    voice_session_id: UUID
    transcript_id: UUID
    text: str
    sequence: int


class SearchIn(_Base):
    query: str
    top_k: int = 5
    document_source_id: UUID | None = None


class SearchHit(BaseModel):
    document_source_id: UUID
    chunk_id: UUID
    sequence: int
    text: str
    score: float


class SearchOut(BaseModel):
    query: str
    hits: list[SearchHit]


class InterpretIn(_Base):
    text: str
    voice_session_id: UUID | None = None


class InterpretOut(BaseModel):
    intent_id: UUID
    kind: str
    confidence: float
    parameters: dict
    confirmation_token: str
    requires_confirmation: bool


class ConfirmIn(_Base):
    intent_id: UUID
    confirmation_token: str


class ConfirmOut(BaseModel):
    intent_id: UUID
    status: str
    result: dict


class ExtractSoIn(_Base):
    """Free-form sales-order text → structured ParsedSo via Gemini."""

    text: str


class ExtractSoLineOut(BaseModel):
    customer_article: str | None = None
    variant_code: str | None = None
    qty: float | None = None
    uom_code: str | None = None
    requested_delivery: str | None = None
    notes: str | None = None


class ExtractSoOut(BaseModel):
    customer_code: str | None = None
    po_reference: str | None = None
    requested_delivery: str | None = None
    notes: str | None = None
    lines: list[ExtractSoLineOut]
    available: bool
