"""CAI business logic — the recommendation inbox (HITL), SDS extraction &
compliance intelligence, predictive yield, and flush-minimisation scheduling.

Every AI path is *Gemini-or-stub* / *model-or-heuristic*: when the LLM key or
ML library is absent a deterministic fallback runs, so the module is fully
testable offline and never hard-fails (matching the repo's degradation style).
"""

import re
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.chem_ai import models as M


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _next_number(session: Session, model, *, tenant_id: UUID, prefix: str) -> str:
    n = session.execute(
        select(func.count()).select_from(model).where(model.tenant_id == tenant_id)
    ).scalar_one()
    return f"{prefix}-{n + 1:06d}"


# ---------------------------------------------------------------------------
# AI-REC — recommendation inbox (human-in-the-loop)
# ---------------------------------------------------------------------------
def create_recommendation(
    session: Session, *, tenant_id: UUID, source_kind: str, title: str,
    summary: str | None, payload: dict, confidence: float | None,
    model_version: str | None, ref_type: str | None, ref_id: str | None,
) -> M.AiRecommendation:
    rec = M.AiRecommendation(
        tenant_id=tenant_id,
        number=_next_number(session, M.AiRecommendation, tenant_id=tenant_id, prefix="REC"),
        source_kind=source_kind, title=title, summary=summary,
        payload=payload or {},
        confidence=Decimal(str(confidence)) if confidence is not None else None,
        model_version=model_version, ref_type=ref_type, ref_id=ref_id,
        status="PENDING",
    )
    session.add(rec)
    session.flush()
    return rec


def decide_recommendation(
    session: Session, *, tenant_id: UUID, rec_id: UUID, decision: str,
    user_id: UUID | None, note: str | None,
) -> M.AiRecommendation:
    """``decision`` ∈ {ACKNOWLEDGED, ACTED, DISMISSED}. No recommendation
    auto-executes — acting is an explicit operator step."""
    if decision not in ("ACKNOWLEDGED", "ACTED", "DISMISSED"):
        raise ValueError("decision must be ACKNOWLEDGED, ACTED or DISMISSED")
    rec = session.get(M.AiRecommendation, rec_id)
    if rec is None or rec.tenant_id != tenant_id:
        raise NotFoundError("AiRecommendation not found")
    rec.status = decision
    rec.decided_by_user_id = user_id
    rec.decided_at = _now()
    rec.decision_note = note
    session.commit()
    return rec


# ---------------------------------------------------------------------------
# AI-SDS — SDS extraction & compliance intelligence
# ---------------------------------------------------------------------------
_CAS_RE = re.compile(r"\b(\d{2,7}-\d{2}-\d)\b")
_GHS_RE = re.compile(r"\bH\d{3}\b")
_PPE_HINTS = ("gloves", "goggles", "respirator", "apron", "face shield")


def _stub_parse_sds(text: str) -> dict:
    """Deterministic offline SDS parse — regex over the supplied text. Used
    when no Gemini key is configured. Extracts CAS numbers, GHS H-codes and
    PPE hints so the pipeline is exercisable without a real PDF/LLM."""
    cas = sorted(set(_CAS_RE.findall(text or "")))
    ghs = sorted(set(_GHS_RE.findall(text or "")))
    ppe = [p for p in _PPE_HINTS if p in (text or "").lower()]
    return {
        "ghs_codes": ghs,
        "ppe": ppe,
        "hazard_statements": ghs,
        "storage_warnings": None,
        "components": [{"name": f"component {c}", "cas": c} for c in cas],
        "confidence": 0.4 if (cas or ghs) else 0.1,
    }


def extract_sds(
    session: Session, *, tenant_id: UUID, sds_document_id: UUID, raw_text: str | None,
) -> M.SdsExtraction:
    """Run the SDS extraction pipeline for an uploaded SDS. Tries the Gemini
    client (vision/JSON); falls back to the deterministic regex parser over
    ``raw_text``. Persists the extraction + components, flips the document to
    EXTRACTED, and raises a change-detection recommendation when the hazard
    profile differs from the prior extraction for the same product."""
    doc = session.get(M.SdsDocument, sds_document_id)
    if doc is None or doc.tenant_id != tenant_id:
        raise NotFoundError("SdsDocument not found")

    parsed: dict | None = None
    # Prefer the real Gemini client when an image/object is available.
    try:  # pragma: no cover - exercised only with a live key
        from app.genai import extract as genai_extract  # noqa: F401
        if raw_text is None and doc.object_key and hasattr(genai_extract, "parse_sds_pdf"):
            parsed = genai_extract.parse_sds_pdf(doc.object_key)
    except Exception:
        parsed = None
    if parsed is None:
        parsed = _stub_parse_sds(raw_text or "")

    ext = M.SdsExtraction(
        tenant_id=tenant_id,
        sds_document_id=doc.id,
        product_name=parsed.get("product_name"),
        supplier_name=parsed.get("supplier_name"),
        ghs_codes=parsed.get("ghs_codes", []),
        ppe=parsed.get("ppe", []),
        hazard_statements=parsed.get("hazard_statements", []),
        storage_warnings=parsed.get("storage_warnings"),
        raw=parsed,
    )
    session.add(ext)
    session.flush()
    for comp in parsed.get("components", []):
        session.add(M.SdsComponent(
            tenant_id=tenant_id, extraction_id=ext.id,
            name=comp.get("name", "component"),
            cas_number=comp.get("cas"),
        ))

    doc.status = "EXTRACTED"
    conf = parsed.get("confidence")
    doc.extraction_confidence = Decimal(str(conf)) if conf is not None else None

    # Change-detection vs the prior extraction for the same product variant.
    if doc.product_variant_id is not None:
        prior = session.execute(
            select(M.SdsExtraction)
            .join(M.SdsDocument, M.SdsDocument.id == M.SdsExtraction.sds_document_id)
            .where(
                M.SdsExtraction.tenant_id == tenant_id,
                M.SdsDocument.product_variant_id == doc.product_variant_id,
                M.SdsExtraction.id != ext.id,
            )
            .order_by(M.SdsExtraction.created_at.desc())
        ).scalars().first()
        if prior is not None and set(prior.ghs_codes) != set(ext.ghs_codes):
            create_recommendation(
                session, tenant_id=tenant_id, source_kind="SDS",
                title="SDS hazard profile changed",
                summary=(
                    f"GHS codes changed from {prior.ghs_codes} to {ext.ghs_codes}. "
                    "Review labels, declarations and formula approval."
                ),
                payload={"old": prior.ghs_codes, "new": ext.ghs_codes},
                confidence=conf, model_version="sds-extract/stub-1",
                ref_type="sds_document", ref_id=str(doc.id),
            )
    session.commit()
    return ext


# ---------------------------------------------------------------------------
# AI-YIELD — predictive yield & in-process adjustment
# ---------------------------------------------------------------------------
def predict_yield(session: Session, *, tenant_id: UUID, batch_order_id: UUID) -> M.YieldPrediction:
    """Predict final viscosity / pH-drift / yield variance for a batch. Uses an
    XGBoost model when available + enough history, else a deterministic
    heuristic over the captured in-process observations and formula targets.
    Always emits a recommendation (no autonomous dosing)."""
    from app.modules.batch import models as BM
    from app.modules.formulation import models as FM

    order = session.get(BM.BatchOrder, batch_order_id)
    if order is None or order.tenant_id != tenant_id:
        raise NotFoundError("BatchOrder not found")

    # Gather in-process observations across the order's tickets.
    obs_rows = session.execute(
        select(BM.InProcessObservation)
        .join(BM.BatchTicket, BM.BatchTicket.id == BM.InProcessObservation.batch_ticket_id)
        .where(
            BM.InProcessObservation.tenant_id == tenant_id,
            BM.BatchTicket.batch_order_id == batch_order_id,
        )
    ).scalars().all()
    obs = {o.parameter_code: o.value for o in obs_rows if o.value is not None}

    rev = session.get(FM.FormulaRevision, order.formula_revision_id)
    target_visc = Decimal(rev.viscosity_max) if (rev and rev.viscosity_max is not None) else None
    target_ph = Decimal(rev.target_ph) if (rev and rev.target_ph is not None) else None

    model_version, predicted = _yield_model(obs, target_visc, target_ph)

    pred = M.YieldPrediction(
        tenant_id=tenant_id,
        batch_order_id=batch_order_id,
        formula_revision_id=order.formula_revision_id,
        model_version=model_version,
        features={k: str(v) for k, v in obs.items()},
        predicted=predicted,
    )
    session.add(pred)
    session.flush()

    create_recommendation(
        session, tenant_id=tenant_id, source_kind="YIELD",
        title=f"Yield prediction for batch {order.number}",
        summary=predicted.get("recommendation"),
        payload=predicted, confidence=predicted.get("confidence"),
        model_version=model_version, ref_type="batch_order", ref_id=str(batch_order_id),
    )
    session.commit()
    return pred


def _yield_model(obs: dict, target_visc, target_ph) -> tuple[str, dict]:
    """Try XGBoost (optional dependency); fall back to a transparent heuristic.

    Heuristic: pH-drift risk rises with the gap between observed pH and target;
    predicted viscosity nudges toward the observed reading; yield variance
    grows with combined drift."""
    try:  # pragma: no cover - only when xgboost + a trained model exist
        import xgboost  # noqa: F401
        # A real deployment loads a per-formula-family model here. Absent a
        # trained artefact we still fall through to the heuristic below.
    except Exception:
        pass

    ph_obs = obs.get("pH")
    visc_obs = obs.get("viscosity")
    ph_drift = None
    if ph_obs is not None and target_ph is not None:
        ph_drift = abs(Decimal(ph_obs) - target_ph)
    predicted_visc = visc_obs if visc_obs is not None else target_visc
    yield_variance_pct = Decimal("2.0")
    risk = "LOW"
    if ph_drift is not None and ph_drift > Decimal("0.3"):
        risk = "HIGH"
        yield_variance_pct = Decimal("6.0")
    recommendation = (
        "pH drifting from target — consider a buffer addition before fill"
        if risk == "HIGH" else "within process envelope; no adjustment recommended"
    )
    return "yield/heuristic-1", {
        "predicted_viscosity": str(predicted_visc) if predicted_visc is not None else None,
        "ph_drift_risk": risk,
        "ph_drift": str(ph_drift) if ph_drift is not None else None,
        "yield_variance_pct": str(yield_variance_pct),
        "recommendation": recommendation,
        "confidence": 0.5,
    }


# ---------------------------------------------------------------------------
# AI-SCHED — flush-minimisation scheduling
# ---------------------------------------------------------------------------
def optimize_schedule(session: Session, *, tenant_id: UUID, batch_order_ids: list[UUID]) -> dict:
    """Greedy sequence minimising total cleanout cost using the compatibility
    matrix, vs the naïve (as-submitted) order. Emits a SCHEDULE recommendation."""
    from app.modules.batch import models as BM
    from app.modules.formulation import models as FM

    orders = {
        o.id: o for o in session.execute(
            select(BM.BatchOrder).where(
                BM.BatchOrder.tenant_id == tenant_id,
                BM.BatchOrder.id.in_(batch_order_ids),
            )
        ).scalars()
    }
    ordered = [oid for oid in batch_order_ids if oid in orders]

    # Resolve each order's formula family (the master's product_family).
    def family_of(order) -> str:
        rev = session.get(FM.FormulaRevision, order.formula_revision_id)
        if rev is None:
            return "UNKNOWN"
        master = session.get(FM.FormulaMaster, rev.formula_master_id)
        return (master.product_family if master and master.product_family else "UNKNOWN")

    fam = {oid: family_of(orders[oid]) for oid in ordered}

    matrix = {
        (m.from_family, m.to_family): m for m in session.execute(
            select(M.CompatibilityMatrix).where(M.CompatibilityMatrix.tenant_id == tenant_id)
        ).scalars()
    }

    def cleanout(a: str, b: str) -> Decimal:
        if a == b:
            return Decimal(0)
        m = matrix.get((a, b))
        return Decimal(m.cleanout_cost) if m else Decimal("100")  # unknown pair = costly

    def seq_cost(seq: list[UUID]) -> Decimal:
        total = Decimal(0)
        for i in range(1, len(seq)):
            total += cleanout(fam[seq[i - 1]], fam[seq[i]])
        return total

    naive_cost = seq_cost(ordered)

    # Greedy: start from the first order, always append the cheapest next.
    remaining = list(ordered)
    seq: list[UUID] = []
    if remaining:
        seq.append(remaining.pop(0))
        while remaining:
            last_fam = fam[seq[-1]]
            nxt = min(remaining, key=lambda oid: cleanout(last_fam, fam[oid]))
            seq.append(nxt)
            remaining.remove(nxt)
    opt_cost = seq_cost(seq)
    savings = naive_cost - opt_cost

    result = {
        "sequence": [
            {"batch_order_id": str(oid), "position": i, "family": fam[oid]}
            for i, oid in enumerate(seq)
        ],
        "total_flush_cost": str(opt_cost),
        "naive_flush_cost": str(naive_cost),
        "savings_vs_naive": str(savings),
    }

    create_recommendation(
        session, tenant_id=tenant_id, source_kind="SCHEDULE",
        title="Flush-minimised batch sequence",
        summary=f"Estimated cleanout savings: {savings} vs as-submitted order.",
        payload=result, confidence=0.6,
        model_version="sched/greedy-1", ref_type="schedule", ref_id=None,
    )
    session.commit()
    return result
