from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, ORJSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy import text

from app.branding import PRODUCT_NAME, PRODUCT_TAGLINE, PRODUCT_VERSION, Suite
from app.config import get_settings
from app.db import engine
from app.middleware.license_gate import LicenseGateMiddleware
from app.modules.auth.router import router as auth_router
from app.modules.base.router import partners_router, router as base_router
from app.modules.base.service import DuplicateError, NotFoundError
from app.modules.inventory.router import router as inventory_router
from app.modules.master.router import router as master_router
from app.modules.purchase.router import router as purchase_router
from app.modules.planning.router import router as planning_router
from app.modules.production.router import router as production_router
from app.modules.ai.router import router as ai_router
from app.modules.costing.router import router as costing_router
from app.modules.analytics.router import router as analytics_router
from app.modules.finance.router import router as finance_router
from app.modules.hr.router import router as hr_router
from app.modules.i18n.router import router as i18n_router
from app.modules.mes.router import router as mes_router
from app.modules.maintenance.router import router as maintenance_router
from app.modules.workflow.router import router as workflow_router
from app.modules.quality.router import router as quality_router
from app.modules.sales.router import router as sales_router
from app.modules.cutting.router import router as cutting_router
from app.modules.iam.router import router as iam_router
from app.modules.iam.admin_router import router as iam_admin_router
from app.modules.iam.platform_router import router as iam_platform_router
# V2D-CHM — Specialty Chemicals edition (Goulston).
from app.modules.formulation.router import router as formulation_router
from app.modules.batch.router import router as batch_router
from app.modules.qa_release.router import router as qa_release_router
from app.modules.regulatory.router import router as regulatory_router
from app.modules.cts.router import router as cts_router
from app.modules.lab.router import router as lab_router
from app.modules.chem_ai.router import router as chem_ai_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


def _build_suite_alias_router(suite: Suite, routers: list[APIRouter]) -> APIRouter:
    """R3 helper — build a parallel APIRouter that re-exposes every
    legacy ``/api/v1/<module>/…`` endpoint under
    ``/api/v1/<suite>/<module>/…``.

    Endpoint callables are reused as-is, so FastAPI re-introspects
    each handler's signature and rebuilds dependencies (auth, tenant
    scoping). Operation IDs and route names are namespaced with the
    suite code to keep OpenAPI ids unique.
    """
    suite_lower = suite.value.replace("V2D-", "").lower()
    suite_tag = suite.value
    alias = APIRouter(tags=[suite_tag])
    seen: set[tuple[str, frozenset[str]]] = set()
    for router in routers:
        for route in router.routes:
            if not isinstance(route, APIRoute):
                continue
            if not route.path.startswith("/api/v1/"):
                continue
            new_path = f"/api/v1/{suite_lower}{route.path[len('/api/v1'):]}"
            key = (new_path, frozenset(route.methods or []))
            if key in seen:
                # master_router is included in both PPQ and SNM —
                # within one suite we still skip dupes if a router
                # was passed twice by mistake.
                continue
            seen.add(key)
            alias.add_api_route(
                new_path,
                route.endpoint,
                methods=list(route.methods or []),
                response_model=route.response_model,
                status_code=route.status_code,
                tags=[suite_tag],
                name=f"{suite_lower}_{route.name}" if route.name else None,
                operation_id=(
                    f"{suite_lower}_{route.operation_id}"
                    if route.operation_id else None
                ),
                summary=route.summary,
                description=route.description,
                response_description=route.response_description or "Successful Response",
                deprecated=route.deprecated,
                include_in_schema=route.include_in_schema,
            )
    return alias


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=PRODUCT_NAME,
        summary=PRODUCT_TAGLINE,
        version=PRODUCT_VERSION,
        debug=settings.debug,
        default_response_class=ORJSONResponse,
        lifespan=lifespan,
    )
    app.add_middleware(LicenseGateMiddleware)

    # CORS — added last so it's the OUTERMOST middleware: a browser
    # preflight (OPTIONS) is answered before the license gate / auth
    # ever runs. ``allow_origin_regex`` lets a locally-run web dev
    # server (Vite :5173, or any localhost port) call an API hosted
    # elsewhere; explicit deployed origins go in ``V2DTEX_CORS_ORIGINS``.
    _localhost_regex = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=_localhost_regex if settings.cors_allow_localhost else None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DuplicateError)
    async def _duplicate(_: Request, exc: DuplicateError):
        # ``DuplicateError`` carries the raw psycopg message (good for
        # logs, not user copy). Map FK-constraint violations to a
        # distinct error_code so the UI can suggest "delete dependent
        # rows first" rather than "this is a duplicate".
        msg = str(exc).lower()
        if "foreign key" in msg or "violates foreign key constraint" in msg:
            code = "common.fk_constraint"
        else:
            code = "common.duplicate"
        return JSONResponse(
            status_code=409,
            content={"detail": {"error_code": code, "message": str(exc)}},
        )

    @app.exception_handler(NotFoundError)
    async def _notfound(_: Request, exc: NotFoundError):
        return JSONResponse(
            status_code=404,
            content={"detail": {"error_code": "common.not_found", "message": str(exc)}},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        # FastAPI's default 422 body is a list of dicts which the
        # mobile/web translators can't render. Wrap it so every
        # response on the wire follows the envelope.
        first = exc.errors()[0] if exc.errors() else {}
        loc = ".".join(str(p) for p in first.get("loc", []))
        msg = f"{loc}: {first.get('msg', 'invalid input')}" if loc else first.get("msg", "invalid input")
        return JSONResponse(
            status_code=422,
            content={
                "detail": {
                    "error_code": "common.validation_failed",
                    "message": msg,
                    "fields": exc.errors(),
                },
            },
        )

    app.include_router(auth_router)
    app.include_router(base_router)
    app.include_router(partners_router)
    app.include_router(master_router)
    app.include_router(inventory_router)
    app.include_router(purchase_router)
    app.include_router(sales_router)
    app.include_router(production_router)
    app.include_router(planning_router)
    app.include_router(quality_router)
    app.include_router(costing_router)
    app.include_router(ai_router)
    app.include_router(workflow_router)
    app.include_router(maintenance_router)
    app.include_router(hr_router)
    app.include_router(finance_router)
    app.include_router(analytics_router)
    app.include_router(mes_router)
    app.include_router(i18n_router)
    app.include_router(cutting_router)
    app.include_router(iam_router)
    app.include_router(iam_admin_router)
    app.include_router(iam_platform_router)
    # V2D-CHM — Specialty Chemicals edition (Goulston).
    app.include_router(formulation_router)
    app.include_router(batch_router)
    app.include_router(qa_release_router)
    app.include_router(regulatory_router)
    app.include_router(cts_router)
    app.include_router(lab_router)
    app.include_router(chem_ai_router)

    # R3 — additive suite-prefixed aliases. Every endpoint reachable
    # at /api/v1/<module>/... is now also reachable at
    # /api/v1/<suite>/<module>/... with no behavioral change.
    # The legacy paths stay forever; aliases are for clients who want
    # to organise their integration code by suite.
    suite_router_map: dict[Suite, list[APIRouter]] = {
        Suite.PPQ: [
            production_router, planning_router, quality_router,
            mes_router, costing_router, maintenance_router,
            workflow_router, master_router, cutting_router,
        ],
        Suite.MMI: [inventory_router, purchase_router],
        Suite.ANC: [finance_router],
        Suite.HRM: [hr_router],
        Suite.SNM: [sales_router, master_router],
        Suite.AAI: [analytics_router, ai_router],
        Suite.CHM: [
            formulation_router, batch_router, qa_release_router,
            regulatory_router, cts_router, lab_router, chem_ai_router,
        ],
    }
    for suite, routers in suite_router_map.items():
        app.include_router(_build_suite_alias_router(suite, routers))

    # Object-storage fallback — when MinIO isn't configured the
    # ``app.object_storage`` helper writes files to ``var/uploads/``
    # and stamps URLs of the form ``/uploads/{key}``. The route
    # below streams those bytes back. When MinIO *is* configured,
    # the URLs are presigned MinIO URLs and this fallback is unused.
    @app.get("/uploads/{key:path}")
    def fetch_upload(key: str) -> Response:
        from app import object_storage
        result = object_storage.fetch(object_key=key)
        if result is None:
            raise HTTPException(status_code=404, detail="not found")
        data, mime = result
        return Response(content=data, media_type=mime)

    @app.get("/api/v1/healthz")
    def healthz() -> dict:
        with engine.connect() as conn:
            db_ok = conn.execute(text("SELECT 1")).scalar() == 1
            pgvec = conn.execute(
                text("SELECT extversion FROM pg_extension WHERE extname='vector'")
            ).scalar()
        return {"status": "ok", "db": db_ok, "pgvector": pgvec, "env": settings.env}

    return app


app = create_app()
