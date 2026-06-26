"""Object-storage abstraction for V2D-ERP attachments.

Two backends, picked at import time:

  · **MinIO / S3** — when the ``V2DTEX_MINIO_ENDPOINT`` env var is set
    AND the optional ``minio`` Python client is installed, uploads
    bytes to a tenant-scoped bucket and returns a presigned URL.

  · **Local-fs** (default) — drops the bytes under
    ``$V2DTEX_UPLOAD_DIR`` (defaults to ``./var/uploads``) and
    returns a ``file://`` URL plus an in-app retrieval URL the
    router exposes via ``GET /uploads/{key}``. Used for tests and
    dev where MinIO isn't running.

The high-level API is intentionally thin — callers pass bytes +
mime_type + a logical ``kind`` (e.g. ``INVOICE``, ``PACKING_LIST``)
and a ``scope`` (tenant_id + parent id) and get back a stable
URL + object key they can persist on the parent row.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4


@dataclass
class StoredObject:
    """The handle a caller persists on the parent row."""

    url: str           # Externally-resolvable URL (presigned MinIO or local /uploads/…)
    bucket: str        # MinIO bucket name (or "local" for the fallback)
    object_key: str    # Path inside the bucket (or filesystem dir)
    size_bytes: int


class _StorageBackend(Protocol):
    def put(self, *, key: str, data: bytes, mime_type: str) -> StoredObject: ...
    def get_url(self, *, key: str, ttl_seconds: int = 3600) -> str: ...
    def fetch(self, *, key: str) -> tuple[bytes, str] | None: ...


# ---------------------------------------------------------------------------
# Local-filesystem backend (default; tests + dev)
# ---------------------------------------------------------------------------


class _LocalFsBackend:
    """Stores objects on disk. The on-app URL ``/uploads/{key}`` is
    served by the FastAPI app (see ``app/main.py``) so the web /
    mobile clients can fetch the bytes without needing direct disk
    access. This is *not* production-grade — but it lets the OCR
    flow exercise the same contract MinIO would in prod."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def put(self, *, key: str, data: bytes, mime_type: str) -> StoredObject:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return StoredObject(
            url=f"/uploads/{key}",
            bucket="local",
            object_key=key,
            size_bytes=len(data),
        )

    def get_url(self, *, key: str, ttl_seconds: int = 3600) -> str:
        return f"/uploads/{key}"

    def fetch(self, *, key: str) -> tuple[bytes, str] | None:
        path = self.root / key
        if not path.exists():
            return None
        return path.read_bytes(), _guess_mime(path)


# ---------------------------------------------------------------------------
# MinIO backend (production)
# ---------------------------------------------------------------------------


class _MinioBackend:
    """Thin wrapper around the official ``minio`` Python client.
    Lazily imports so the dep is optional. Buckets are created on
    first use; URLs are pre-signed for ``ttl_seconds``."""

    def __init__(
        self, *, endpoint: str, access_key: str, secret_key: str,
        bucket: str, secure: bool,
    ) -> None:
        from minio import Minio  # type: ignore[import-not-found]

        self.bucket = bucket
        self.client = Minio(
            endpoint=endpoint,
            access_key=access_key,
            secret_key=secret_key,
            secure=secure,
        )
        if not self.client.bucket_exists(bucket):
            self.client.make_bucket(bucket)

    def put(self, *, key: str, data: bytes, mime_type: str) -> StoredObject:
        import io

        self.client.put_object(
            bucket_name=self.bucket,
            object_name=key,
            data=io.BytesIO(data),
            length=len(data),
            content_type=mime_type,
        )
        return StoredObject(
            url=self.get_url(key=key),
            bucket=self.bucket,
            object_key=key,
            size_bytes=len(data),
        )

    def get_url(self, *, key: str, ttl_seconds: int = 3600) -> str:
        return self.client.presigned_get_object(
            self.bucket, key, expires=timedelta(seconds=ttl_seconds),
        )

    def fetch(self, *, key: str) -> tuple[bytes, str] | None:
        try:
            r = self.client.get_object(self.bucket, key)
        except Exception:
            return None
        try:
            return r.read(), r.headers.get("content-type", "application/octet-stream")
        finally:
            r.close()
            r.release_conn()


# ---------------------------------------------------------------------------
# Backend selector
# ---------------------------------------------------------------------------


def _build_backend() -> _StorageBackend:
    endpoint = os.environ.get("V2DTEX_MINIO_ENDPOINT")
    if endpoint:
        try:
            return _MinioBackend(
                endpoint=endpoint,
                access_key=os.environ["V2DTEX_MINIO_ACCESS_KEY"],
                secret_key=os.environ["V2DTEX_MINIO_SECRET_KEY"],
                bucket=os.environ.get("V2DTEX_MINIO_BUCKET", "v2d-uploads"),
                secure=os.environ.get("V2DTEX_MINIO_SECURE", "true").lower() == "true",
            )
        except Exception as e:
            # Misconfigured MinIO must NOT silently fall back to local
            # in production — emit a structured warning. For dev /
            # tests where the client lib is missing entirely, the
            # ImportError falls through to the local backend.
            import structlog
            structlog.get_logger("v2d.object_storage").warning(
                "minio_init_failed", error=str(e),
            )
    root = Path(os.environ.get("V2DTEX_UPLOAD_DIR", "var/uploads"))
    return _LocalFsBackend(root)


_backend: _StorageBackend = _build_backend()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def put(
    *,
    tenant_id: UUID,
    scope: str,                # e.g. "grn"
    scope_id: UUID,
    kind: str,                 # e.g. "INVOICE"
    file_name: str,
    data: bytes,
    mime_type: str,
) -> StoredObject:
    """Upload bytes; returns a stable handle for persistence."""
    safe_name = file_name.replace("/", "_").replace("\\", "_")
    key = f"{tenant_id}/{scope}/{scope_id}/{uuid4().hex[:8]}_{kind}_{safe_name}"
    return _backend.put(key=key, data=data, mime_type=mime_type)


def fresh_url(*, object_key: str, ttl_seconds: int = 3600) -> str:
    """Re-issue a presigned URL (relevant only for MinIO)."""
    return _backend.get_url(key=object_key, ttl_seconds=ttl_seconds)


def fetch(*, object_key: str) -> tuple[bytes, str] | None:
    """Read bytes back from storage. Returns ``None`` if not found."""
    return _backend.fetch(key=object_key)


def is_minio() -> bool:
    return isinstance(_backend, _MinioBackend)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


_MIME_BY_EXT = {
    ".pdf":  "application/pdf",
    ".png":  "image/png",
    ".jpg":  "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".heic": "image/heic",
}


def _guess_mime(path: Path) -> str:
    return _MIME_BY_EXT.get(path.suffix.lower(), "application/octet-stream")
