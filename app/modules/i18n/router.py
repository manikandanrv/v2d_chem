from fastapi import APIRouter

from app.config import get_settings
from app.core.errors import ERROR_CODES

router = APIRouter(prefix="/api/v1/i18n", tags=["i18n"])


@router.get("/locales")
def supported_locales() -> dict:
    """Return the locales the backend will accept on user/device rows.
    Clients use this to populate language pickers; backend never
    returns translated UI strings, only ``error_code`` + raw values."""
    s = get_settings()
    return {"default": s.default_locale, "supported": list(s.supported_locales)}


@router.get("/error-codes")
def error_codes() -> dict:
    """Stable ``error_code`` → English fallback message map. Web/mobile
    map these to localized copy. New codes are appended in
    ``app.core.errors.ERROR_CODES``; never reuse one."""
    return {"codes": dict(ERROR_CODES)}
