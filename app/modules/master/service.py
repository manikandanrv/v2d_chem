"""Phase 1b services.

The ``resolve_routing`` and ``resolve_bom`` functions implement *minimal*
attribute-driven selection. The full Datatex-NOW-style rule engine lands in
Phase 2b; until then the lookup is:

1. Variant-specific row whose ``selector`` is empty or fully matches the
   provided context attributes wins.
2. Otherwise, the product-level ``is_default`` row for the variant's product
   wins.
3. Otherwise, NotFoundError.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.base.service import DuplicateError, NotFoundError
from app.modules.master import models as M


def create(session: Session, model_cls, payload: dict, *, tenant_id: UUID):
    obj = model_cls(tenant_id=tenant_id, **payload)
    session.add(obj)
    try:
        session.flush()
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    return obj


def list_all(session: Session, model_cls, *, tenant_id: UUID, limit: int = 500):
    return session.execute(
        select(model_cls).where(model_cls.tenant_id == tenant_id).limit(limit)
    ).scalars().all()


def get(session: Session, model_cls, obj_id: UUID, *, tenant_id: UUID):
    obj = session.get(model_cls, obj_id)
    if obj is None or obj.tenant_id != tenant_id:
        raise NotFoundError(f"{model_cls.__name__} not found")
    return obj


def update(session: Session, model_cls, obj_id: UUID, payload: dict, *, tenant_id: UUID):
    """Phase 3e patch helper. Same shape as base.service.update — kept
    duplicated here because master.service has its own DuplicateError
    semantics tied to the master-domain rollback behaviour."""
    obj = get(session, model_cls, obj_id, tenant_id=tenant_id)
    for k, v in payload.items():
        if hasattr(obj, k):
            setattr(obj, k, v)
    try:
        session.flush()
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    return obj


def delete(session: Session, model_cls, obj_id: UUID, *, tenant_id: UUID) -> None:
    obj = get(session, model_cls, obj_id, tenant_id=tenant_id)
    session.delete(obj)
    try:
        session.flush()
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e


def get_variant_attributes(
    session: Session, *, tenant_id: UUID, variant_id: UUID
) -> dict[str, object]:
    """Return a flat ``{attribute_code: value}`` for the variant. Numeric and
    bool values are coerced; ENUM values stored as text in ``value_text``."""
    rows = session.execute(
        select(M.ProductAttributeValue, M.ProductAttribute)
        .join(
            M.ProductAttribute,
            M.ProductAttribute.id == M.ProductAttributeValue.attribute_id,
        )
        .where(
            M.ProductAttributeValue.tenant_id == tenant_id,
            M.ProductAttributeValue.product_variant_id == variant_id,
        )
    ).all()
    out: dict[str, object] = {}
    for pav, pa in rows:
        if pa.data_type == "NUMBER":
            out[pa.code] = pav.value_number
        elif pa.data_type == "BOOL":
            out[pa.code] = pav.value_bool
        else:
            out[pa.code] = pav.value_text
    return out


def _selector_matches(selector: dict, ctx: dict[str, object]) -> bool:
    """Empty selector matches anything; otherwise every key/value in the
    selector must be present and equal in ``ctx``. Numeric values compared
    by Decimal equality.

    Phase 2b extends value handling: a value that is itself a dict of
    operators (``{gte, gt, lte, lt, in, ne}``) is evaluated as a richer
    predicate. Plain scalar values keep the Phase 1b equality semantics so
    existing master rows continue to work unchanged.
    """
    if not selector:
        return True
    for k, v in selector.items():
        if k not in ctx:
            return False
        actual = ctx[k]
        if isinstance(v, dict):
            for op_, target in v.items():
                if op_ in ("gte", "gt", "lte", "lt"):
                    if actual is None:
                        return False
                    try:
                        a = Decimal(str(actual))
                        t = Decimal(str(target))
                    except Exception:
                        return False
                    if op_ == "gte" and not (a >= t):
                        return False
                    if op_ == "gt" and not (a > t):
                        return False
                    if op_ == "lte" and not (a <= t):
                        return False
                    if op_ == "lt" and not (a < t):
                        return False
                elif op_ == "in":
                    if actual not in target:
                        return False
                elif op_ == "ne":
                    if actual == target:
                        return False
                else:
                    return False
            continue
        if isinstance(v, (int, float)) and actual is not None:
            try:
                if Decimal(str(actual)) != Decimal(str(v)):
                    return False
                continue
            except Exception:
                return False
        if actual != v:
            return False
    return True


def resolve_routing(
    session: Session,
    *,
    tenant_id: UUID,
    product_variant_id: UUID,
    extra_context: dict | None = None,
) -> M.Routing:
    variant = get(session, M.ProductVariant, product_variant_id, tenant_id=tenant_id)
    ctx = get_variant_attributes(session, tenant_id=tenant_id, variant_id=variant.id)
    if extra_context:
        ctx = {**ctx, **extra_context}

    candidates = session.execute(
        select(M.Routing).where(
            M.Routing.tenant_id == tenant_id,
            M.Routing.product_id == variant.product_id,
            M.Routing.is_active.is_(True),
            (M.Routing.product_variant_id == variant.id)
            | (M.Routing.product_variant_id.is_(None)),
        )
    ).scalars().all()

    variant_specific = [r for r in candidates if r.product_variant_id == variant.id]
    family = [r for r in candidates if r.product_variant_id is None]

    for pool in (variant_specific, family):
        # Most-specific selectors first; defaults float to the back.
        ordered = sorted(
            pool,
            key=lambda r: (-len(r.selector or {}), 0 if r.is_default else 1, r.code),
        )
        for r in ordered:
            if _selector_matches(r.selector or {}, ctx):
                return r
        for r in pool:
            if r.is_default:
                return r

    raise NotFoundError("no routing matches the given variant/context")


def resolve_bom(
    session: Session,
    *,
    tenant_id: UUID,
    product_variant_id: UUID,
    extra_context: dict | None = None,
) -> M.Bom:
    variant = get(session, M.ProductVariant, product_variant_id, tenant_id=tenant_id)
    ctx = get_variant_attributes(session, tenant_id=tenant_id, variant_id=variant.id)
    if extra_context:
        ctx = {**ctx, **extra_context}

    candidates = session.execute(
        select(M.Bom).where(
            M.Bom.tenant_id == tenant_id,
            M.Bom.product_id == variant.product_id,
            M.Bom.is_active.is_(True),
            (M.Bom.product_variant_id == variant.id) | (M.Bom.product_variant_id.is_(None)),
        )
    ).scalars().all()

    variant_specific = [b for b in candidates if b.product_variant_id == variant.id]
    family = [b for b in candidates if b.product_variant_id is None]

    for pool in (variant_specific, family):
        ordered = sorted(
            pool,
            key=lambda b: (-len(b.selector or {}), 0 if b.is_default else 1, b.code),
        )
        for b in ordered:
            if _selector_matches(b.selector or {}, ctx):
                return b
        for b in pool:
            if b.is_default:
                return b

    raise NotFoundError("no BOM matches the given variant/context")


# ---------------------------------------------------------------------------
# Phase 1k: Style Master
# ---------------------------------------------------------------------------


import itertools  # noqa: E402

from app.modules.base import models as BM  # noqa: E402


def _axis_values_key(axis_values: dict) -> str:
    """Stable canonical string of an axis_values dict so unique constraints
    can dedupe (sorted keys, no whitespace)."""
    return "|".join(f"{k}={axis_values[k]}" for k in sorted(axis_values.keys()))


def create_style(session: Session, *, tenant_id: UUID, payload: dict) -> M.Style:
    product_id = payload.pop("product_id", None)
    base_uom_code = payload.pop("base_uom_code", None)

    if product_id is None:
        # Auto-create a Product (type=GARMENT) bound to this style.
        if base_uom_code is None:
            base_uom_code = "PCS"
        uom = session.execute(
            select(BM.Uom).where(
                BM.Uom.tenant_id == tenant_id,
                BM.Uom.code == base_uom_code,
            )
        ).scalar_one_or_none()
        if uom is None:
            raise NotFoundError(f"UoM {base_uom_code!r} not found")

        product = M.Product(
            tenant_id=tenant_id,
            code=payload["style_number"],
            name=payload["name"],
            type="GARMENT",
            base_uom_id=uom.id,
            lifecycle=payload.get("lifecycle", "DRAFT"),
            is_active=True,
        )
        session.add(product)
        session.flush()
        product_id = product.id

    style = M.Style(
        tenant_id=tenant_id,
        product_id=product_id,
        **payload,
    )
    session.add(style)
    try:
        session.flush()
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    return style


def explode_style_matrix(session: Session, *, tenant_id: UUID, style_id: UUID) -> dict:
    """Materialize the Cartesian product of the style's axes. Idempotent:
    re-runs only create newly-introduced cells; existing SKUs are reused."""
    style = session.get(M.Style, style_id)
    if style is None or style.tenant_id != tenant_id:
        raise NotFoundError("Style not found")

    axes = session.execute(
        select(M.StyleAxis).where(
            M.StyleAxis.tenant_id == tenant_id,
            M.StyleAxis.style_id == style_id,
        ).order_by(M.StyleAxis.sequence, M.StyleAxis.code)
    ).scalars().all()
    if not axes:
        raise ValueError("style has no axes; add at least one before exploding")

    axis_codes: list[str] = []
    axis_value_lists: list[list[M.StyleAxisValue]] = []
    for ax in axes:
        vals = session.execute(
            select(M.StyleAxisValue).where(
                M.StyleAxisValue.tenant_id == tenant_id,
                M.StyleAxisValue.style_axis_id == ax.id,
            ).order_by(M.StyleAxisValue.sequence, M.StyleAxisValue.code)
        ).scalars().all()
        if not vals:
            raise ValueError(f"axis {ax.code!r} has no values")
        axis_codes.append(ax.code)
        axis_value_lists.append(vals)

    # Existing SKUs by axis_values_key so we can skip dupes
    existing = session.execute(
        select(M.StyleSku).where(
            M.StyleSku.tenant_id == tenant_id,
            M.StyleSku.style_id == style_id,
        )
    ).scalars().all()
    existing_keys = {sku.axis_values_key for sku in existing}

    new_variant_count = 0
    new_sku_ids: list[UUID] = []

    base_variant = None
    base_uom_id = style_to_base_uom_id(session, tenant_id=tenant_id, style=style)

    for combo in itertools.product(*axis_value_lists):
        axis_values = {axis_codes[i]: combo[i].code for i in range(len(axes))}
        key = _axis_values_key(axis_values)
        if key in existing_keys:
            continue
        suffix = "-".join(combo[i].code for i in range(len(combo)))
        variant_code = f"{style.style_number}-{suffix}"
        variant_name = f"{style.name} {' '.join(c.name for c in combo)}".strip()

        variant = M.ProductVariant(
            tenant_id=tenant_id,
            product_id=style.product_id,
            code=variant_code,
            name=variant_name,
            base_uom_id=base_uom_id,
            lifecycle=style.lifecycle,
            is_active=True,
        )
        session.add(variant)
        session.flush()
        new_variant_count += 1

        sku = M.StyleSku(
            tenant_id=tenant_id,
            style_id=style.id,
            product_variant_id=variant.id,
            axis_values=axis_values,
            axis_values_key=key,
        )
        session.add(sku)
        session.flush()
        new_sku_ids.append(sku.id)
        existing_keys.add(key)

    session.commit()
    return {
        "style_id": style.id,
        "created_variants": new_variant_count,
        "created_skus": len(new_sku_ids),
        "sku_ids": new_sku_ids,
    }


def style_to_base_uom_id(session: Session, *, tenant_id: UUID, style: M.Style) -> UUID:
    """Variants under a Style inherit the base_uom from the style's Product."""
    product = session.get(M.Product, style.product_id)
    if product is None or product.tenant_id != tenant_id:
        raise NotFoundError("Style.product not found")
    return product.base_uom_id


def _predicate_matches(predicate: dict, axis_values: dict) -> bool:
    if not predicate:
        return True
    for k, v in predicate.items():
        if axis_values.get(k) != v:
            return False
    return True


def resolve_consumption(
    session: Session, *, tenant_id: UUID, style_id: UUID, axis_values: dict
) -> list[dict]:
    """For the given (style, axis_values) cell, pick one rule per component
    (most-specific predicate wins; ties broken by rule id). Returns a list
    of ``{component_variant_id, qty_per_garment_with_scrap, uom_id,
    rule_id, axis_predicate}``."""
    style = session.get(M.Style, style_id)
    if style is None or style.tenant_id != tenant_id:
        raise NotFoundError("Style not found")

    rules = session.execute(
        select(M.ConsumptionRule).where(
            M.ConsumptionRule.tenant_id == tenant_id,
            M.ConsumptionRule.style_id == style_id,
        )
    ).scalars().all()

    by_component: dict[UUID, M.ConsumptionRule] = {}
    for rule in rules:
        if not _predicate_matches(rule.axis_predicate or {}, axis_values):
            continue
        chosen = by_component.get(rule.component_variant_id)
        if chosen is None:
            by_component[rule.component_variant_id] = rule
            continue
        # Most-specific predicate (more keys) wins; tie -> deterministic by id.
        chosen_keys = len(chosen.axis_predicate or {})
        rule_keys = len(rule.axis_predicate or {})
        if rule_keys > chosen_keys or (rule_keys == chosen_keys and str(rule.id) < str(chosen.id)):
            by_component[rule.component_variant_id] = rule

    out: list[dict] = []
    for cvar_id, rule in by_component.items():
        scrap = rule.scrap_pct or Decimal("0")
        qty = (rule.qty_per_garment or Decimal("0")) * (Decimal("1") + scrap)
        out.append(
            {
                "component_variant_id": cvar_id,
                "qty": qty,
                "uom_id": rule.uom_id,
                "rule_id": rule.id,
                "axis_predicate": rule.axis_predicate or {},
            }
        )
    return out


def generate_bom_from_consumption(
    session: Session,
    *,
    tenant_id: UUID,
    style_id: UUID,
    axis_values: dict,
    code: str,
    name: str,
    is_default: bool = False,
) -> dict:
    """Resolve consumption for a given cell, then materialize a `Bom` +
    `BomLine` rows targeting the matching `StyleSku`'s ProductVariant. The
    resulting BOM is reachable via the existing `resolve_bom` resolver."""
    style = session.get(M.Style, style_id)
    if style is None or style.tenant_id != tenant_id:
        raise NotFoundError("Style not found")

    key = _axis_values_key(axis_values)
    sku = session.execute(
        select(M.StyleSku).where(
            M.StyleSku.tenant_id == tenant_id,
            M.StyleSku.style_id == style_id,
            M.StyleSku.axis_values_key == key,
        )
    ).scalar_one_or_none()
    if sku is None:
        raise NotFoundError(
            f"no StyleSku for axis_values {axis_values}; explode the matrix first"
        )

    lines = resolve_consumption(
        session, tenant_id=tenant_id, style_id=style_id, axis_values=axis_values
    )
    if not lines:
        raise ValueError("no consumption rules match the requested cell")

    bom = M.Bom(
        tenant_id=tenant_id,
        code=code,
        name=name,
        product_id=style.product_id,
        product_variant_id=sku.product_variant_id,
        selector={},
        is_default=is_default,
        is_active=True,
    )
    session.add(bom)
    session.flush()

    for i, ln in enumerate(lines, start=1):
        session.add(
            M.BomLine(
                tenant_id=tenant_id,
                bom_id=bom.id,
                sequence=i,
                component_variant_id=ln["component_variant_id"],
                qty=ln["qty"],
                uom_id=ln["uom_id"],
                scrap_pct=Decimal("0"),  # already baked into qty
            )
        )
    session.flush()
    session.commit()
    return {"bom_id": bom.id, "code": bom.code, "line_count": len(lines)}


# ---------------------------------------------------------------------------
# Phase 2b: Advanced PDM (spec sheets + recipes)
# ---------------------------------------------------------------------------


def create_spec_sheet(session: Session, *, tenant_id: UUID, payload: dict) -> M.SpecSheet:
    sheet = M.SpecSheet(tenant_id=tenant_id, **payload)
    session.add(sheet)
    try:
        session.flush()
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e
    return sheet


def create_spec_version(session: Session, *, tenant_id: UUID, payload: dict) -> M.SpecVersion:
    """Append a new DRAFT version to the given spec sheet. Auto-numbered;
    callers don't supply ``version_no`` (it's computed)."""
    sheet = session.get(M.SpecSheet, payload["spec_sheet_id"])
    if sheet is None or sheet.tenant_id != tenant_id:
        raise NotFoundError("SpecSheet not found")

    last = session.execute(
        select(M.SpecVersion).where(
            M.SpecVersion.tenant_id == tenant_id,
            M.SpecVersion.spec_sheet_id == sheet.id,
        ).order_by(M.SpecVersion.version_no.desc())
    ).scalars().first()
    next_no = (last.version_no + 1) if last else 1

    version = M.SpecVersion(
        tenant_id=tenant_id,
        spec_sheet_id=sheet.id,
        version_no=next_no,
        status="DRAFT",
        content=payload.get("content") or {},
        change_note=payload.get("change_note"),
    )
    session.add(version)
    session.flush()
    session.commit()
    return version


def approve_spec_version(
    session: Session, *, tenant_id: UUID, spec_version_id: UUID, user_id: UUID | None
) -> dict:
    """Flip the version to APPROVED, supersede any prior APPROVED versions
    on the same sheet, and stamp the parent's ``current_version_id``."""
    version = session.get(M.SpecVersion, spec_version_id)
    if version is None or version.tenant_id != tenant_id:
        raise NotFoundError("SpecVersion not found")
    if version.status != "DRAFT":
        raise ValueError(f"only DRAFT versions can be approved (got {version.status})")

    sheet = session.get(M.SpecSheet, version.spec_sheet_id)
    if sheet is None or sheet.tenant_id != tenant_id:
        raise NotFoundError("SpecSheet not found")

    superseded_ids: list[UUID] = []
    prior_approved = session.execute(
        select(M.SpecVersion).where(
            M.SpecVersion.tenant_id == tenant_id,
            M.SpecVersion.spec_sheet_id == sheet.id,
            M.SpecVersion.status == "APPROVED",
        )
    ).scalars().all()
    for p in prior_approved:
        p.status = "SUPERSEDED"
        superseded_ids.append(p.id)

    version.status = "APPROVED"
    version.approved_by_user_id = user_id
    sheet.current_version_id = version.id
    if sheet.status == "DRAFT":
        sheet.status = "ACTIVE"

    session.commit()
    return {
        "spec_version_id": version.id,
        "spec_sheet_id": sheet.id,
        "version_no": version.version_no,
        "superseded_version_ids": superseded_ids,
    }


def resolve_recipe(
    session: Session,
    *,
    tenant_id: UUID,
    product_variant_id: UUID,
    kind: str,
    extra_context: dict | None = None,
) -> M.Recipe:
    """Same precedence rules as ``resolve_routing``: variant-specific
    matches win over product-family fallbacks; among matches, the most
    specific selector (most keys) wins; ``is_default`` floats to last as
    the family default."""
    variant = get(session, M.ProductVariant, product_variant_id, tenant_id=tenant_id)
    ctx = get_variant_attributes(session, tenant_id=tenant_id, variant_id=variant.id)
    if extra_context:
        ctx = {**ctx, **extra_context}

    candidates = session.execute(
        select(M.Recipe).where(
            M.Recipe.tenant_id == tenant_id,
            M.Recipe.kind == kind,
            M.Recipe.status == "ACTIVE",
            (M.Recipe.product_variant_id == variant.id)
            | (M.Recipe.product_variant_id.is_(None)),
        )
    ).scalars().all()

    variant_specific = [r for r in candidates if r.product_variant_id == variant.id]
    family = [r for r in candidates if r.product_variant_id is None]

    for pool in (variant_specific, family):
        ordered = sorted(
            pool,
            key=lambda r: (-len(r.selector or {}), 0 if r.is_default else 1, r.code),
        )
        for r in ordered:
            if _selector_matches(r.selector or {}, ctx):
                return r
        for r in pool:
            if r.is_default:
                return r

    raise NotFoundError(f"no {kind} recipe matches the given variant/context")


# ---------------------------------------------------------------------------
# Phase 3l.1 — clone a RoutingTemplate into a real Routing
# ---------------------------------------------------------------------------


def clone_routing_from_template(
    session: Session,
    *,
    tenant_id: UUID,
    template_id: UUID,
    product_id: UUID,
    product_variant_id: UUID | None,
    code: str,
    name: str,
    is_default: bool,
) -> dict:
    """Materialise a template chain into a real Routing + per-step
    RoutingOperation rows. The template's per-step ``process_family``
    is the join key — we pick the first ``WorkCenter`` whose
    ``process_family`` matches, and short-circuit with 409 when one
    or more families don't have a work-centre in the tenant yet."""
    tpl = session.get(M.RoutingTemplate, template_id)
    if tpl is None or tpl.tenant_id != tenant_id:
        raise NotFoundError("RoutingTemplate not found")

    steps = session.execute(
        select(M.RoutingTemplateStep)
        .where(
            M.RoutingTemplateStep.tenant_id == tenant_id,
            M.RoutingTemplateStep.routing_template_id == template_id,
        )
        .order_by(M.RoutingTemplateStep.sequence)
    ).scalars().all()
    if not steps:
        raise ValueError(f"RoutingTemplate {tpl.code!r} has no steps")

    # Resolve process_family → WorkCenter once.
    work_centres = session.execute(
        select(BM.WorkCenter).where(BM.WorkCenter.tenant_id == tenant_id)
    ).scalars().all()
    by_family: dict[str, BM.WorkCenter] = {}
    for wc in work_centres:
        if wc.process_family and wc.process_family not in by_family:
            by_family[wc.process_family] = wc

    unmatched = sorted({s.process_family for s in steps if s.process_family not in by_family})
    if unmatched:
        # We fail loudly so the planner sees exactly which work-
        # centres they need to create (one row per family) before
        # re-running the clone.
        raise ValueError(
            f"unmatched process_family for {tpl.code!r}: {', '.join(unmatched)}"
        )

    routing = M.Routing(
        tenant_id=tenant_id,
        code=code,
        name=name,
        product_id=product_id,
        product_variant_id=product_variant_id,
        is_default=is_default,
    )
    session.add(routing)
    try:
        session.flush()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e

    operations_created = 0
    for s in steps:
        op = M.RoutingOperation(
            tenant_id=tenant_id,
            routing_id=routing.id,
            sequence=s.sequence,
            code=s.code,
            name=s.name,
            work_center_id=by_family[s.process_family].id,
            process_family=s.process_family,
            setup_minutes=s.default_setup_minutes,
            run_minutes_per_uom=s.default_run_minutes_per_uom,
            qc_required=s.qc_required,
        )
        session.add(op)
        operations_created += 1

    try:
        session.flush()
        session.commit()
    except IntegrityError as e:
        session.rollback()
        raise DuplicateError(str(e.orig)) from e

    return {
        "routing_id": routing.id,
        "routing_code": routing.code,
        "operations_created": operations_created,
        "unmatched_process_families": [],
    }


# ---------------------------------------------------------------------------
# C-pre — recursive BOM explode + where-used
# ---------------------------------------------------------------------------


def _default_bom_for_variant(
    session: Session, *, tenant_id: UUID, variant_id: UUID
) -> M.Bom | None:
    """Return the variant's default active BOM, or None when there isn't
    one (raw materials, purchased finished goods)."""
    return session.execute(
        select(M.Bom).where(
            M.Bom.tenant_id == tenant_id,
            M.Bom.product_variant_id == variant_id,
            M.Bom.is_active.is_(True),
            M.Bom.is_default.is_(True),
        ).limit(1)
    ).scalar_one_or_none()


def explode_bom(
    session: Session,
    *,
    tenant_id: UUID,
    bom_id: UUID,
    qty: Decimal = Decimal("1"),
    max_depth: int = 6,
) -> dict:
    """Recursive BoM explode — walks BomLine, and recurses into
    components that have their own default active BOM until
    ``max_depth`` is reached or no more sub-BOMs exist.

    Cycle detection: every visited (variant_id) is in ``seen``;
    a component that re-enters its own ancestry raises ValueError.
    Quantities propagate down: a 1-unit garment BOM with 1.4 m
    fabric whose own BOM consumes 0.5 kg yarn per metre lands the
    yarn at 0.7 kg per garment.

    Returns a tree-shaped node:
        {bom_id, code, name, qty, output_qty, lines: [
            {sequence, component_variant_id, variant_code,
             qty_extended, uom_id, uom_code, scrap_pct,
             operation_sequence, sub_bom: <node | null>}
        ]}
    """
    bom = session.get(M.Bom, bom_id)
    if bom is None or bom.tenant_id != tenant_id:
        raise NotFoundError("Bom not found")
    return _explode_bom_node(
        session,
        tenant_id=tenant_id,
        bom=bom,
        parent_qty=qty,
        max_depth=max_depth,
        seen=set(),
        depth=0,
    )


def _explode_bom_node(
    session: Session,
    *,
    tenant_id: UUID,
    bom: M.Bom,
    parent_qty: Decimal,
    max_depth: int,
    seen: set[UUID],
    depth: int,
) -> dict:
    if bom.product_variant_id and bom.product_variant_id in seen:
        raise ValueError(
            f"BOM cycle detected at variant {bom.product_variant_id}"
        )
    next_seen = seen | ({bom.product_variant_id} if bom.product_variant_id else set())

    output_qty = bom.output_qty or Decimal("1")
    # Multiplier from this BOM's nominal output to the requested qty
    # (e.g. a BOM that outputs 100 m of fabric, asked for 25 m → ×0.25).
    yield_factor = parent_qty / output_qty if output_qty > 0 else Decimal("0")

    line_rows = session.execute(
        select(M.BomLine).where(
            M.BomLine.tenant_id == tenant_id,
            M.BomLine.bom_id == bom.id,
        ).order_by(M.BomLine.sequence)
    ).scalars().all()

    # Gather component variants and uoms in batches to keep this
    # cheap on wide BOMs.
    variant_ids = {ln.component_variant_id for ln in line_rows}
    uom_ids = {ln.uom_id for ln in line_rows}
    variants = {
        v.id: v
        for v in session.execute(
            select(M.ProductVariant).where(
                M.ProductVariant.tenant_id == tenant_id,
                M.ProductVariant.id.in_(variant_ids),
            )
        ).scalars().all()
    }
    from app.modules.base import models as BM

    uom_codes = {
        u.id: u.code
        for u in session.execute(
            select(BM.Uom).where(
                BM.Uom.tenant_id == tenant_id,
                BM.Uom.id.in_(uom_ids),
            )
        ).scalars().all()
    }

    lines_out: list[dict] = []
    for ln in line_rows:
        scrap = ln.scrap_pct or Decimal("0")
        # Per-line extended qty = ln.qty × yield_factor × (1 + scrap_pct/100).
        # ``scrap_pct`` is stored as a percentage (0..100) — divide by 100.
        scrap_factor = Decimal("1") + (scrap / Decimal("100"))
        qty_extended = (ln.qty * yield_factor * scrap_factor).quantize(Decimal("0.000001"))
        v = variants.get(ln.component_variant_id)

        sub_node: dict | None = None
        if depth + 1 < max_depth and v is not None:
            sub_bom = _default_bom_for_variant(
                session, tenant_id=tenant_id, variant_id=v.id
            )
            if sub_bom is not None:
                sub_node = _explode_bom_node(
                    session,
                    tenant_id=tenant_id,
                    bom=sub_bom,
                    parent_qty=qty_extended,
                    max_depth=max_depth,
                    seen=next_seen,
                    depth=depth + 1,
                )

        lines_out.append(
            {
                "sequence": ln.sequence,
                "component_variant_id": ln.component_variant_id,
                "variant_code": v.code if v else None,
                "variant_name": v.name if v else None,
                "qty": ln.qty,
                "qty_extended": qty_extended,
                "uom_id": ln.uom_id,
                "uom_code": uom_codes.get(ln.uom_id),
                "scrap_pct": scrap,
                "operation_sequence": ln.operation_sequence,
                "sub_bom": sub_node,
            }
        )

    return {
        "bom_id": bom.id,
        "code": bom.code,
        "name": bom.name,
        "product_variant_id": bom.product_variant_id,
        "output_qty": output_qty,
        "requested_qty": parent_qty,
        "depth": depth,
        "lines": lines_out,
    }


def bom_where_used(
    session: Session,
    *,
    tenant_id: UUID,
    component_variant_id: UUID,
    limit: int = 200,
) -> dict:
    """Return every BOM (header) that consumes the given component
    variant on at least one line. Useful before deleting / replacing
    a component or running an ECO."""
    rows = session.execute(
        select(M.BomLine, M.Bom)
        .join(M.Bom, M.Bom.id == M.BomLine.bom_id)
        .where(
            M.BomLine.tenant_id == tenant_id,
            M.BomLine.component_variant_id == component_variant_id,
        )
        .order_by(M.Bom.code, M.BomLine.sequence)
        .limit(limit)
    ).all()

    parent_variant_ids = {b.product_variant_id for _ln, b in rows if b.product_variant_id}
    parent_variants = {
        v.id: v
        for v in session.execute(
            select(M.ProductVariant).where(
                M.ProductVariant.tenant_id == tenant_id,
                M.ProductVariant.id.in_(parent_variant_ids),
            )
        ).scalars().all()
    } if parent_variant_ids else {}

    out_rows = []
    for line, bom in rows:
        pv = parent_variants.get(bom.product_variant_id) if bom.product_variant_id else None
        out_rows.append(
            {
                "bom_id": bom.id,
                "bom_code": bom.code,
                "bom_name": bom.name,
                "product_variant_id": bom.product_variant_id,
                "parent_variant_code": pv.code if pv else None,
                "parent_variant_name": pv.name if pv else None,
                "is_default": bom.is_default,
                "is_active": bom.is_active,
                "line_id": line.id,
                "sequence": line.sequence,
                "qty": line.qty,
                "uom_id": line.uom_id,
                "scrap_pct": line.scrap_pct,
                "operation_sequence": line.operation_sequence,
            }
        )
    return {
        "component_variant_id": component_variant_id,
        "row_count": len(out_rows),
        "rows": out_rows,
    }
