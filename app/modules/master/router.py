from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select, update as sa_update

from app.deps import get_scoped_session
from app.modules.base.router import _make_patch_schema
from app.modules.master import models as M
from app.modules.master import schemas as S
from app.modules.master import service


# Phase "Items" — default classification flags inferred from the
# legacy ``type`` enum when the operator omits the flags on create.
# Existing callers (tests, scripts) keep their behaviour and the UI
# can opt-in to flag-driven creates whenever it's ready.
_TYPE_DEFAULT_FLAGS: dict[str, dict[str, bool]] = {
    "FG":        {"usable_as_sales": True},
    "GARMENT":   {"usable_as_sales": True},
    "FABRIC":    {"usable_as_sales": True, "usable_as_raw_material": True},
    "RAW":       {"usable_as_raw_material": True},
    "YARN":      {"usable_as_raw_material": True},
    "CHEMICAL":  {"usable_as_raw_material": True},
    "ACCESSORY": {"usable_as_raw_material": True},
    # Phase MMI-BIZTYPE — fishnet vertical.
    "TWINE":     {"usable_as_sales": True, "usable_as_raw_material": True},
    "NETTING":   {"usable_as_sales": True, "usable_as_raw_material": True},
    "ROPE":      {"usable_as_sales": True},
    # Phase MMI-BIZTYPE — kitchen vertical.
    "INGREDIENT": {"usable_as_raw_material": True},
    "BEVERAGE":   {"usable_as_sales": True},
    "DISH":       {"usable_as_sales": True},
}


def _crud_router(prefix: str, tag: str, model, schema_in, schema_out):
    r = APIRouter(prefix=prefix, tags=[tag])
    patch_in = _make_patch_schema(schema_in)

    @r.post("", response_model=schema_out, status_code=201)
    def create(body: schema_in, scope=Depends(get_scoped_session)):
        db, principal = scope
        return service.create(db, model, body.model_dump(), tenant_id=principal.tenant_id)

    @r.get("", response_model=list[schema_out])
    def list_(scope=Depends(get_scoped_session)):
        db, principal = scope
        return service.list_all(db, model, tenant_id=principal.tenant_id)

    @r.get("/{obj_id}", response_model=schema_out)
    def get(obj_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        return service.get(db, model, obj_id, tenant_id=principal.tenant_id)

    @r.patch("/{obj_id}", response_model=schema_out)
    def patch(obj_id: UUID, body: patch_in, scope=Depends(get_scoped_session)):  # type: ignore[valid-type]
        db, principal = scope
        payload = {k: v for k, v in body.model_dump().items() if v is not None}
        return service.update(db, model, obj_id, payload, tenant_id=principal.tenant_id)

    @r.delete("/{obj_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete(obj_id: UUID, scope=Depends(get_scoped_session)):
        db, principal = scope
        service.delete(db, model, obj_id, tenant_id=principal.tenant_id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return r


router = APIRouter(prefix="/api/v1/master")


# Items (a.k.a. Products at the schema layer). The CRUD shape is the
# generic ``_crud_router`` except for two product-specific quirks:
#   · POST auto-seeds ``usable_as_*`` flags from ``type`` when the
#     caller omits them — keeps legacy POSTs working unchanged.
#   · GET supports ``usable_as_sales``, ``usable_as_raw_material``,
#     ``usable_as_wastage`` filter params so Sales / Material-Request
#     pickers can ask for the relevant subset without a client-side
#     filter pass.
_products = APIRouter(prefix="/products", tags=["master.products"])
_product_patch = _make_patch_schema(S.ProductIn)


@_products.post("", response_model=S.ProductOut, status_code=201)
def create_product(body: S.ProductIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    payload = body.model_dump()
    # Strip None flags so the model defaults / defaults-from-``type``
    # take effect; an explicit False from the operator is preserved.
    flags = {k: payload.pop(k) for k in ("usable_as_sales", "usable_as_raw_material", "usable_as_wastage")}
    if all(v is None for v in flags.values()):
        flags = _TYPE_DEFAULT_FLAGS.get(payload.get("type", ""), {})
    else:
        flags = {k: bool(v) for k, v in flags.items() if v is not None}
    payload.update(flags)
    return service.create(db, M.Product, payload, tenant_id=principal.tenant_id)


@_products.get("", response_model=list[S.ProductOut])
def list_products(
    scope=Depends(get_scoped_session),
    usable_as_sales: bool | None = Query(default=None),
    usable_as_raw_material: bool | None = Query(default=None),
    usable_as_wastage: bool | None = Query(default=None),
    domain: str | None = Query(
        default=None,
        description="Phase MMI-BIZTYPE — comma-separated business "
        "domains (textile,fishnet,kitchen,common). A product's "
        "domain is its linked category's industry_domain; products "
        "with no category count as 'common'.",
    ),
):
    db, principal = scope
    stmt = select(M.Product).where(M.Product.tenant_id == principal.tenant_id)
    if usable_as_sales is not None:
        stmt = stmt.where(M.Product.usable_as_sales == usable_as_sales)
    if usable_as_raw_material is not None:
        stmt = stmt.where(M.Product.usable_as_raw_material == usable_as_raw_material)
    if usable_as_wastage is not None:
        stmt = stmt.where(M.Product.usable_as_wastage == usable_as_wastage)
    if domain:
        from app.modules.inventory.models import ItemCategory

        wanted = {d.strip().lower() for d in domain.split(",") if d.strip()}
        if wanted:
            sub = select(ItemCategory.id).where(
                ItemCategory.tenant_id == principal.tenant_id,
                ItemCategory.industry_domain.in_(wanted),
            )
            cond = M.Product.category_id.in_(sub)
            # Untagged products (no category) are treated as 'common'.
            if "common" in wanted:
                cond = cond | (M.Product.category_id.is_(None))
            stmt = stmt.where(cond)
    return db.execute(stmt.limit(500)).scalars().all()


@_products.get("/{obj_id}", response_model=S.ProductOut)
def get_product(obj_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.get(db, M.Product, obj_id, tenant_id=principal.tenant_id)


@_products.patch("/{obj_id}", response_model=S.ProductOut)
def patch_product(obj_id: UUID, body: _product_patch, scope=Depends(get_scoped_session)):  # type: ignore[valid-type]
    db, principal = scope
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    # Capture the current base unit so a correction can cascade to the
    # item's variants (stock keys on the VARIANT's base UoM).
    current = service.get(db, M.Product, obj_id, tenant_id=principal.tenant_id)
    old_base = current.base_uom_id
    updated = service.update(db, M.Product, obj_id, payload, tenant_id=principal.tenant_id)
    new_base = payload.get("base_uom_id")
    if new_base is not None and new_base != old_base:
        # Relabel variants that shared the item's previous base unit
        # (deliberately-different variants are left alone). Quantities
        # are NOT converted — fixing a mis-set base just corrects the
        # unit label on the numbers already recorded.
        db.execute(
            sa_update(M.ProductVariant)
            .where(
                M.ProductVariant.tenant_id == principal.tenant_id,
                M.ProductVariant.product_id == obj_id,
                M.ProductVariant.base_uom_id == old_base,
            )
            .values(base_uom_id=new_base)
        )
        db.commit()
    return updated


@_products.delete("/{obj_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_product(obj_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    service.delete(db, M.Product, obj_id, tenant_id=principal.tenant_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


router.include_router(_products)


# ---------------------------------------------------------------------------
# Phase MMI-BIZTYPE — business-type catalog + the tenant's selection.
# Drives the web picker (platform tenant-create) + the in-app
# ``?domain=`` filter default.
# ---------------------------------------------------------------------------


@router.get("/business-types", tags=["master.biztype"])
def business_types(scope=Depends(get_scoped_session)):
    from app.modules.core_.models import Tenant
    from app.modules.master import biztype as BT

    db, principal = scope
    tenant = db.get(Tenant, principal.tenant_id)
    selected = BT.normalize_business_types(
        (tenant.settings or {}).get("business_types") if tenant else None
    )
    return {
        "selectable": [
            {"code": c, "label": BT.BUSINESS_TYPE_LABELS[c]}
            for c in BT.SELECTABLE_BUSINESS_TYPES
        ],
        "domains": list(BT.BUSINESS_DOMAINS),
        "tenant_business_types": selected,
        # ``None``-equivalent: empty selection means open mode (every
        # domain visible). The web uses this to decide the picker
        # default.
        "open_mode": not selected,
    }
# Tally-lite Phase 0 — V2D-MMI stock catalogue masters.
router.include_router(_crud_router(
    "/stock-groups", "master.stock_groups",
    M.StockGroup, S.StockGroupIn, S.StockGroupOut,
))
router.include_router(_crud_router(
    "/hsn-sac-codes", "master.hsn_sac_codes",
    M.HsnSacCode, S.HsnSacCodeIn, S.HsnSacCodeOut,
))
router.include_router(
    _crud_router(
        "/style-secondary-keys",
        "master.style_secondary_keys",
        M.StyleSecondaryKey,
        S.StyleSecondaryKeyIn,
        S.StyleSecondaryKeyOut,
    )
)
router.include_router(_crud_router("/style-axes", "master.style_axes", M.StyleAxis, S.StyleAxisIn, S.StyleAxisOut))
router.include_router(
    _crud_router(
        "/style-axis-values",
        "master.style_axis_values",
        M.StyleAxisValue,
        S.StyleAxisValueIn,
        S.StyleAxisValueOut,
    )
)
router.include_router(
    _crud_router(
        "/consumption-rules",
        "master.consumption_rules",
        M.ConsumptionRule,
        S.ConsumptionRuleIn,
        S.ConsumptionRuleOut,
    )
)
router.include_router(
    _crud_router("/product-attributes", "master.product_attributes", M.ProductAttribute, S.ProductAttributeIn, S.ProductAttributeOut)
)
router.include_router(
    _crud_router("/product-variants", "master.product_variants", M.ProductVariant, S.ProductVariantIn, S.ProductVariantOut)
)
router.include_router(
    _crud_router("/product-attribute-values", "master.product_attribute_values", M.ProductAttributeValue, S.ProductAttributeValueIn, S.ProductAttributeValueOut)
)
router.include_router(
    _crud_router("/customer-articles", "master.customer_articles", M.CustomerArticleLink, S.CustomerArticleLinkIn, S.CustomerArticleLinkOut)
)
router.include_router(_crud_router("/routings", "master.routings", M.Routing, S.RoutingIn, S.RoutingOut))
router.include_router(
    _crud_router("/routing-operations", "master.routing_operations", M.RoutingOperation, S.RoutingOperationIn, S.RoutingOperationOut)
)
router.include_router(_crud_router("/boms", "master.boms", M.Bom, S.BomIn, S.BomOut))
router.include_router(_crud_router("/bom-lines", "master.bom_lines", M.BomLine, S.BomLineIn, S.BomLineOut))
router.include_router(_crud_router("/recipes", "master.recipes", M.Recipe, S.RecipeIn, S.RecipeOut))
router.include_router(
    _crud_router("/recipe-steps", "master.recipe_steps", M.RecipeStep, S.RecipeStepIn, S.RecipeStepOut)
)
router.include_router(
    _crud_router(
        "/routing-templates",
        "master.routing_templates",
        M.RoutingTemplate,
        S.RoutingTemplateIn,
        S.RoutingTemplateOut,
    )
)
router.include_router(
    _crud_router(
        "/routing-template-steps",
        "master.routing_template_steps",
        M.RoutingTemplateStep,
        S.RoutingTemplateStepIn,
        S.RoutingTemplateStepOut,
    )
)


@router.get(
    "/routing-templates/{template_id}/steps",
    response_model=list[S.RoutingTemplateStepOut],
    tags=["master.routing_templates"],
)
def list_template_steps(template_id: UUID, scope=Depends(get_scoped_session)):
    """Phase 3l.1 — steps for a single template, ordered by sequence
    so the picker preview renders in the planner's intended order."""
    db, principal = scope
    rows = service.list_all(db, M.RoutingTemplateStep, tenant_id=principal.tenant_id, limit=2000)
    rows = [r for r in rows if r.routing_template_id == template_id]
    rows.sort(key=lambda r: r.sequence)
    return rows


@router.post(
    "/routings/from-template",
    response_model=S.CloneRoutingFromTemplateOut,
    tags=["master.routings"],
)
def clone_routing_from_template(
    body: S.CloneRoutingFromTemplateIn,
    scope=Depends(get_scoped_session),
):
    """Phase 3l.1 — clone a RoutingTemplate into a real Routing for
    the target product/variant. Each template step's
    ``process_family`` is resolved against the tenant's
    ``WorkCenter`` table; missing families return 409 listing the
    unmatched families so the planner can create the work-centre
    and retry."""
    db, principal = scope
    try:
        return service.clone_routing_from_template(
            db,
            tenant_id=principal.tenant_id,
            template_id=body.template_id,
            product_id=body.product_id,
            product_variant_id=body.product_variant_id,
            code=body.code,
            name=body.name,
            is_default=body.is_default,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/routings/{routing_id}/operations",
    response_model=list[S.RoutingOperationOut],
    tags=["master.routings"],
)
def list_routing_operations(routing_id: UUID, scope=Depends(get_scoped_session)):
    """Phase 3l.1 — ops for a single routing, ordered by sequence so
    the visual editor renders the chain top-to-bottom."""
    db, principal = scope
    rows = service.list_all(db, M.RoutingOperation, tenant_id=principal.tenant_id, limit=5000)
    rows = [r for r in rows if r.routing_id == routing_id]
    rows.sort(key=lambda r: r.sequence)
    return rows


@router.post("/spec-sheets", response_model=S.SpecSheetOut, status_code=201, tags=["master.spec_sheets"])
def create_spec_sheet(body: S.SpecSheetIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.create_spec_sheet(db, tenant_id=principal.tenant_id, payload=body.model_dump())


@router.get("/spec-sheets", response_model=list[S.SpecSheetOut], tags=["master.spec_sheets"])
def list_spec_sheets(scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.list_all(db, M.SpecSheet, tenant_id=principal.tenant_id, limit=2000)


@router.get("/spec-sheets/{sheet_id}", response_model=S.SpecSheetOut, tags=["master.spec_sheets"])
def get_spec_sheet(sheet_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.get(db, M.SpecSheet, sheet_id, tenant_id=principal.tenant_id)


@router.post(
    "/spec-versions",
    response_model=S.SpecVersionOut,
    status_code=201,
    tags=["master.spec_versions"],
)
def create_spec_version(body: S.SpecVersionIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.create_spec_version(db, tenant_id=principal.tenant_id, payload=body.model_dump())


@router.get(
    "/spec-versions/{version_id}",
    response_model=S.SpecVersionOut,
    tags=["master.spec_versions"],
)
def get_spec_version(version_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.get(db, M.SpecVersion, version_id, tenant_id=principal.tenant_id)


@router.post(
    "/spec-versions/approve",
    response_model=S.ApproveSpecVersionOut,
    tags=["master.spec_versions"],
)
def approve_spec_version(body: S.ApproveSpecVersionIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.approve_spec_version(
            db,
            tenant_id=principal.tenant_id,
            spec_version_id=body.spec_version_id,
            user_id=principal.user_id,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post("/resolve/recipe", response_model=S.ResolveResultOut, tags=["master.resolver"])
def resolve_recipe(body: S.ResolveRecipeIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        recipe = service.resolve_recipe(
            db,
            tenant_id=principal.tenant_id,
            product_variant_id=body.product_variant_id,
            kind=body.kind,
            extra_context=body.context,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {
        "id": recipe.id,
        "code": recipe.code,
        "name": recipe.name,
        "kind": recipe.kind,
        "matched_priority": 0,
        "matched_keys": len(recipe.selector or {}),
    }


@router.post("/styles", response_model=S.StyleOut, status_code=201, tags=["master.styles"])
def create_style(body: S.StyleIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.create_style(
            db, tenant_id=principal.tenant_id, payload=body.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/styles", response_model=list[S.StyleOut], tags=["master.styles"])
def list_styles(scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.list_all(db, M.Style, tenant_id=principal.tenant_id, limit=2000)


@router.get("/styles/{style_id}", response_model=S.StyleOut, tags=["master.styles"])
def get_style(style_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.get(db, M.Style, style_id, tenant_id=principal.tenant_id)


@router.post(
    "/styles/{style_id}/explode",
    response_model=S.ExplodeStyleResult,
    tags=["master.styles"],
)
def explode_style(style_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    try:
        return service.explode_style_matrix(
            db, tenant_id=principal.tenant_id, style_id=style_id
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.get(
    "/styles/{style_id}/skus",
    response_model=list[S.StyleSkuOut],
    tags=["master.styles"],
)
def list_style_skus(style_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    rows = service.list_all(db, M.StyleSku, tenant_id=principal.tenant_id, limit=5000)
    return [r for r in rows if r.style_id == style_id]


@router.post(
    "/styles/{style_id}/resolve-consumption",
    response_model=S.ResolveConsumptionOut,
    tags=["master.styles"],
)
def resolve_consumption(
    style_id: UUID,
    body: S.ResolveConsumptionIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        lines = service.resolve_consumption(
            db,
            tenant_id=principal.tenant_id,
            style_id=style_id,
            axis_values=body.axis_values,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    qty = body.qty
    return {
        "style_id": style_id,
        "axis_values": body.axis_values,
        "qty": qty,
        "lines": [
            {
                "component_variant_id": ln["component_variant_id"],
                "qty": ln["qty"] * qty,
                "uom_id": ln["uom_id"],
                "rule_id": ln["rule_id"],
                "axis_predicate": ln["axis_predicate"],
            }
            for ln in lines
        ],
    }


@router.post(
    "/styles/{style_id}/generate-bom",
    response_model=S.GenerateBomOut,
    tags=["master.styles"],
)
def generate_bom(
    style_id: UUID,
    body: S.GenerateBomIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        return service.generate_bom_from_consumption(
            db,
            tenant_id=principal.tenant_id,
            style_id=style_id,
            axis_values=body.axis_values,
            code=body.code,
            name=body.name,
            is_default=body.is_default,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/resolve/routing", tags=["master.resolver"])
def resolve_routing(payload: dict, scope=Depends(get_scoped_session)):
    db, principal = scope
    variant_id = UUID(payload["product_variant_id"])
    ctx = payload.get("context")
    routing = service.resolve_routing(
        db, tenant_id=principal.tenant_id, product_variant_id=variant_id, extra_context=ctx
    )
    return {"routing_id": str(routing.id), "code": routing.code, "name": routing.name}


@router.post("/resolve/bom", tags=["master.resolver"])
def resolve_bom(payload: dict, scope=Depends(get_scoped_session)):
    db, principal = scope
    variant_id = UUID(payload["product_variant_id"])
    ctx = payload.get("context")
    bom = service.resolve_bom(
        db, tenant_id=principal.tenant_id, product_variant_id=variant_id, extra_context=ctx
    )
    return {"bom_id": str(bom.id), "code": bom.code, "name": bom.name}


# ---------------------------------------------------------------------------
# C-pre — recursive BOM explode + where-used
# ---------------------------------------------------------------------------


@router.post(
    "/boms/{bom_id}/explode",
    response_model=S.BomExplodeNode,
    tags=["master.boms"],
)
def explode_bom(
    bom_id: UUID,
    body: S.BomExplodeQueryIn,
    scope=Depends(get_scoped_session),
):
    """Recursively explode a BOM. ``qty`` is the requested top-level
    output; the engine prorates each line by ``qty / output_qty`` and
    walks any component that has its own default-active BOM up to
    ``max_depth`` (default 6). Cycles raise 400."""
    db, principal = scope
    try:
        return service.explode_bom(
            db,
            tenant_id=principal.tenant_id,
            bom_id=bom_id,
            qty=body.qty,
            max_depth=body.max_depth,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get(
    "/bom-where-used",
    response_model=S.BomWhereUsedOut,
    tags=["master.boms"],
)
def bom_where_used(
    component_variant_id: UUID,
    limit: int = 200,
    scope=Depends(get_scoped_session),
):
    """Return every BOM (header + matching line) that references the
    given component variant. Useful before deleting / replacing a
    component or running an ECO."""
    db, principal = scope
    return service.bom_where_used(
        db,
        tenant_id=principal.tenant_id,
        component_variant_id=component_variant_id,
        limit=limit,
    )


# V2D-MMI · MI-1 — material ↔ supplier M:N + helper lookups.
router.include_router(_crud_router(
    "/material-suppliers", "master.material_suppliers",
    M.MaterialSupplier, S.MaterialSupplierIn, S.MaterialSupplierOut,
))


@router.get(
    "/materials/{product_variant_id}/suppliers",
    response_model=list[S.MaterialSupplierOut],
    tags=["master.material_suppliers"],
)
def list_suppliers_for_material(
    product_variant_id: UUID, scope=Depends(get_scoped_session),
):
    """Suppliers we've registered for a given material (preferred
    first). Buyers consult this at PO-creation time."""
    db, principal = scope
    from sqlalchemy import select as _select

    rows = db.execute(
        _select(M.MaterialSupplier)
        .where(
            M.MaterialSupplier.tenant_id == principal.tenant_id,
            M.MaterialSupplier.product_variant_id == product_variant_id,
        )
        .order_by(M.MaterialSupplier.is_preferred.desc(),
                  M.MaterialSupplier.last_unit_price.asc().nullslast())
    ).scalars().all()
    return list(rows)


@router.get(
    "/materials/by-supplier/{supplier_id}",
    response_model=list[S.MaterialSupplierOut],
    tags=["master.material_suppliers"],
)
def list_materials_for_supplier(
    supplier_id: UUID, scope=Depends(get_scoped_session),
):
    """Inverse lookup — which materials we buy from a given supplier."""
    db, principal = scope
    from sqlalchemy import select as _select

    rows = db.execute(
        _select(M.MaterialSupplier)
        .where(
            M.MaterialSupplier.tenant_id == principal.tenant_id,
            M.MaterialSupplier.supplier_id == supplier_id,
        )
        .order_by(M.MaterialSupplier.is_preferred.desc())
    ).scalars().all()
    return list(rows)
