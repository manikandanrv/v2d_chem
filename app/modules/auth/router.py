from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import CodedHTTPException
from app.core.security import issue_token, verify_password
from app.deps import get_db
from app.modules.core_.models import Tenant, User
from app.modules.mes import device_service
from app.modules.mes.schemas import OperatorLoginIn, OperatorLoginOut

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class TokenRequest(BaseModel):
    tenant_code: str
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    tenant_id: str
    user_id: str
    # Phase MMI-BIZTYPE — the tenant's selected verticals so the web
    # / mobile clients can default the ``?domain=`` picker filter.
    # Empty list = open mode (every domain visible).
    business_types: list[str] = []


@router.post("/token", response_model=TokenResponse)
def issue(body: TokenRequest, db: Session = Depends(get_db)):
    tenant = db.execute(select(Tenant).where(Tenant.code == body.tenant_code)).scalar_one_or_none()
    if tenant is None or not tenant.is_active:
        raise CodedHTTPException(401, "auth.invalid_credentials")

    db.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": str(tenant.id)})
    user = db.execute(
        select(User).where(User.tenant_id == tenant.id, User.email == body.email)
    ).scalar_one_or_none()
    if user is None:
        raise CodedHTTPException(401, "auth.invalid_credentials")
    if not user.is_active:
        raise CodedHTTPException(401, "auth.user_inactive")
    if not verify_password(body.password, user.password_hash):
        raise CodedHTTPException(401, "auth.invalid_credentials")

    token = issue_token(user_id=user.id, tenant_id=tenant.id, scopes=["*"])
    from app.modules.master.biztype import normalize_business_types

    biz = normalize_business_types((tenant.settings or {}).get("business_types"))
    return TokenResponse(
        access_token=token,
        tenant_id=str(tenant.id),
        user_id=str(user.id),
        business_types=biz,
    )


@router.post("/operator-login", response_model=OperatorLoginOut)
def operator_login(
    body: OperatorLoginIn,
    x_device_token: str | None = Header(default=None, alias="X-Device-Token"),
    db: Session = Depends(get_db),
):
    """Phase 3a — dual-token PIN login for shop-floor operators.

    Requires ``X-Device-Token`` so the request is bound to a vetted
    handheld. Returns a ``kind=operator`` session JWT (8h default)
    that carries both the user and device ids.
    """
    if not x_device_token:
        raise CodedHTTPException(401, "device.missing_header")
    dev = device_service._verify_device_token(db, x_device_token)
    db.execute(text("SELECT set_config('app.tenant_id', :v, true)"), {"v": str(dev.tenant_id)})
    return device_service.operator_login(db, device_token=x_device_token, payload=body.model_dump())
