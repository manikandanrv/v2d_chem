"""Phase 3a — uniform error envelope.

Backend never returns translated UI strings. Every error response carries
a stable ``error_code`` (machine-readable; mobile/web map it to localized
copy) plus a fallback English ``message`` for logs and developer tooling.

Codes are namespaced ``<domain>.<failure>`` (e.g. ``auth.invalid_pin``,
``device.revoked``) and listed in ``ERROR_CODES`` so the OpenAPI artifact
exposes the full set to clients.
"""

from __future__ import annotations

from fastapi import HTTPException

# The stable contract for every error code that crosses the wire. Add
# new codes here when introducing new failure modes; never reuse one.
ERROR_CODES: dict[str, str] = {
    # auth
    "auth.invalid_credentials": "Email or password did not match.",
    "auth.invalid_pin": "PIN did not match for this user.",
    "auth.user_inactive": "User account is not active.",
    "auth.tenant_inactive": "Tenant is not active.",
    "auth.missing_token": "Authorization header missing or malformed.",
    "auth.invalid_token": "Token signature or claims invalid.",
    "auth.token_kind_mismatch": "Token kind does not match endpoint.",
    # device fleet
    "device.not_found": "Device not registered for this tenant.",
    "device.revoked": "Device is revoked or lost.",
    "device.pending": "Device must complete enrollment before use.",
    "device.enrollment_expired": "Enrollment QR has expired; ask admin to regenerate.",
    "device.enrollment_invalid": "Enrollment payload could not be verified.",
    "device.uuid_mismatch": "Hardware identifier does not match the enrolled device.",
    "device.missing_header": "X-Device-Token header is required for this endpoint.",
    # generic CRUD
    "common.not_found": "Record not found.",
    "common.duplicate": "A record with these values already exists.",
    "common.fk_constraint": "Cannot delete: this record is referenced by other data.",
    "common.validation_failed": "One or more fields are invalid.",
    "common.internal_error": "Unexpected server error. Please retry.",
}


class CodedHTTPException(HTTPException):
    def __init__(self, status_code: int, error_code: str, *, message: str | None = None) -> None:
        if error_code not in ERROR_CODES:
            raise KeyError(f"unknown error_code {error_code!r}; add it to ERROR_CODES")
        super().__init__(
            status_code=status_code,
            detail={"error_code": error_code, "message": message or ERROR_CODES[error_code]},
        )
