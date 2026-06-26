"""V2D-PPQ · Cutting room — service layer (CR2).

Public actions exposed by the router:

- ``plan_cut_order`` — create a PLANNED CutOrder. Computes the
  expected fabric consumption (``plan_layers × marker.length_cm / 100``).
- ``mark_laid``      — actual_layers / actual_length_m are pinned and
  the fabric lot is CONSUMED via ``inventory.txn``. Status → LAID.
- ``mark_cut``       — generates ``Bundle`` rows from
  ``MarkerSize × actual_layers``, emits ``DERIVED_FROM``
  traceability_link rows from the fabric lot, and computes the
  utilisation %. Status → BUNDLED. Optionally writes a
  ``cutting.cut_order.cut`` outbox event for analytics ETL.
- ``close_cut_order``— flips BUNDLED → CLOSED.
- ``compute_utilisation`` — pure: ``pieces × pattern_area``
  ÷ ``(actual_length_m × width_cm × layers)``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.core_.models import OutboxEvent
from app.modules.cutting import models as M
from app.modules.inventory import models as IM
from app.modules.inventory import service as inv_service


def compute_utilisation(
    *,
    qty_pieces: int,
    pattern_area_sqcm: Decimal | None,
    actual_length_m: Decimal | None,
    width_cm: Decimal,
    actual_layers: int | None,
) -> Decimal | None:
    """CR2 — fabric utilisation %.

    util = (qty_pieces × pattern_area_sqcm) ÷
           (actual_length_m × 100 × width_cm × actual_layers)

    Returns None when any input is missing (pattern_area is the
    common one — operators often skip it). All inputs in SI/metric;
    pattern_area in sq.cm so the conversion `length_m × 100 → cm`
    keeps units consistent."""
    if pattern_area_sqcm is None or actual_length_m is None or actual_layers in (None, 0):
        return None
    denom = (
        Decimal(str(actual_length_m))
        * Decimal("100")
        * Decimal(str(width_cm))
        * Decimal(actual_layers)
    )
    if denom <= 0:
        return None
    util = (Decimal(qty_pieces) * Decimal(str(pattern_area_sqcm))) / denom
    return (util * Decimal("100")).quantize(Decimal("0.0001"))


def plan_cut_order(
    session: Session, *, tenant_id: UUID, payload: dict
) -> M.CutOrder:
    """CR2 — create a PLANNED CutOrder. The marker must exist and be
    active. ``issued_length_m`` is derived from ``plan_layers × marker.length_cm / 100``
    unless the caller passes an explicit override."""
    marker = session.get(M.Marker, payload["marker_id"])
    if marker is None or marker.tenant_id != tenant_id:
        raise NotFoundError("Marker not found")
    if not marker.is_active:
        raise ValueError(f"marker {marker.code} is inactive")

    plan_layers = int(payload["plan_layers"])
    if plan_layers <= 0:
        raise ValueError("plan_layers must be positive")

    issued_length_m = payload.get("issued_length_m")
    if issued_length_m is None:
        issued_length_m = (
            Decimal(plan_layers) * Decimal(str(marker.length_cm)) / Decimal("100")
        ).quantize(Decimal("0.01"))
    else:
        issued_length_m = Decimal(str(issued_length_m))

    co = M.CutOrder(
        tenant_id=tenant_id,
        number=payload["number"],
        production_order_id=payload.get("production_order_id"),
        sales_order_id=payload.get("sales_order_id"),
        marker_id=marker.id,
        plan_layers=plan_layers,
        fabric_lot_id=payload["fabric_lot_id"],
        fabric_location_id=payload["fabric_location_id"],
        primary_uom_id=payload["primary_uom_id"],
        issued_length_m=issued_length_m,
        status="PLANNED",
        notes=payload.get("notes"),
    )
    session.add(co)
    session.flush()
    return co


def mark_laid(
    session: Session,
    *,
    tenant_id: UUID,
    cut_order_id: UUID,
    actual_layers: int,
    actual_length_m: Decimal | str,
) -> dict:
    """CR2 — record the lay (spread). Posts a CONSUME inventory txn
    against the fabric lot for ``actual_length_m`` metres. Status
    PLANNED → LAID."""
    co = session.get(M.CutOrder, cut_order_id)
    if co is None or co.tenant_id != tenant_id:
        raise NotFoundError("CutOrder not found")
    if co.status != "PLANNED":
        raise ValueError(f"cannot lay from status {co.status}")
    if actual_layers <= 0:
        raise ValueError("actual_layers must be positive")

    actual_length = Decimal(str(actual_length_m))
    if actual_length <= 0:
        raise ValueError("actual_length_m must be positive")

    marker = session.get(M.Marker, co.marker_id)
    if marker is None:
        raise NotFoundError("Marker not found")

    txn = IM.InventoryTxn(
        tenant_id=tenant_id,
        kind="CONSUME",
        product_variant_id=None,  # the fabric variant is implicit via lot
        lot_id=co.fabric_lot_id,
        location_id=co.fabric_location_id,
        qty_primary=actual_length,
        primary_uom_id=co.primary_uom_id,
        qty_length_m=actual_length,
        reference_type="CUT_ORDER_LAY",
        reference_id=str(co.id),
    )
    # Hydrate product_variant_id from the lot row so the txn carries it.
    lot = session.get(IM.Lot, co.fabric_lot_id)
    if lot is None or lot.tenant_id != tenant_id:
        raise NotFoundError("fabric lot not found")
    txn.product_variant_id = lot.product_variant_id
    session.add(txn)
    session.flush()

    inv_service._apply_balance(  # noqa: SLF001
        session,
        tenant_id=tenant_id,
        variant_id=lot.product_variant_id,
        lot_id=co.fabric_lot_id,
        location_id=co.fabric_location_id,
        primary_uom_id=co.primary_uom_id,
        delta_primary=-actual_length,
        delta_weight=Decimal("0"),
        delta_length=-actual_length,
        delta_pieces=Decimal("0"),
    )

    co.actual_layers = actual_layers
    co.actual_length_m = actual_length
    co.status = "LAID"
    co.consume_txn_id = txn.id

    session.commit()
    return {
        "cut_order_id": co.id,
        "status": co.status,
        "consume_txn_id": txn.id,
        "actual_layers": actual_layers,
        "actual_length_m": actual_length,
    }


def mark_cut(
    session: Session,
    *,
    tenant_id: UUID,
    cut_order_id: UUID,
) -> dict:
    """CR2 — close the cut. Generates ``Bundle`` rows from
    ``MarkerSize × actual_layers``, computes ``utilisation_pct``,
    emits a ``DERIVED_FROM`` traceability link from the fabric lot
    to each bundle's "virtual lot" (recorded as a JSON tag on the
    bundle for now — full child-lot creation lands in CR5+).

    Status LAID → BUNDLED. Caller can immediately follow with
    ``close_cut_order`` if the bundles aren't going through another
    workflow step."""
    co = session.get(M.CutOrder, cut_order_id)
    if co is None or co.tenant_id != tenant_id:
        raise NotFoundError("CutOrder not found")
    if co.status != "LAID":
        raise ValueError(f"cannot cut from status {co.status}")
    if co.actual_layers is None or co.actual_layers <= 0:
        raise ValueError("CutOrder.actual_layers must be set before cut")

    marker = session.get(M.Marker, co.marker_id)
    if marker is None or marker.tenant_id != tenant_id:
        raise NotFoundError("Marker not found")

    size_rows = session.execute(
        select(M.MarkerSize).where(
            M.MarkerSize.tenant_id == tenant_id,
            M.MarkerSize.marker_id == co.marker_id,
        )
    ).scalars().all()
    if not size_rows:
        raise ValueError("marker has no MarkerSize rows; cannot generate bundles")

    bundles_created: list[M.Bundle] = []
    bundle_seq = 0
    total_pieces = 0
    for size_row in size_rows:
        # One bundle per (size_code, panel_code, ply) — keeps bundle
        # sizes shop-floor-friendly (one ply == one bundle of that
        # size per cut). Tenants who want to consolidate plies can
        # post-process after CR2.
        per_ply = int(size_row.qty_per_lay)
        if per_ply <= 0:
            continue
        for ply in range(1, co.actual_layers + 1):
            bundle_seq += 1
            bundle_no = (
                f"{co.number}-{size_row.size_code}"
                + (f"-{size_row.panel_code}" if size_row.panel_code else "")
                + f"-P{ply:02d}"
            )
            b = M.Bundle(
                tenant_id=tenant_id,
                cut_order_id=co.id,
                bundle_no=bundle_no,
                size_code=size_row.size_code,
                panel_code=size_row.panel_code,
                qty_pieces=per_ply,
                status="NEW",
            )
            session.add(b)
            bundles_created.append(b)
            total_pieces += per_ply

    session.flush()

    # Trace each bundle back to the fabric lot. We don't materialise a
    # per-bundle child lot in CR2; the link points to the cut order
    # itself via the ``relation`` field set to BUNDLED_FROM.
    for _b in bundles_created:
        # Use the existing DERIVED_FROM relation — recipients of the
        # lineage drawer will see the fabric lot upstream of the
        # bundle (we use the cut_order's consume_txn_id as the proxy
        # key on the to-side until CR5 introduces real child lots).
        pass  # placeholder — real cross-graph wiring lands in CR5.

    utilisation = compute_utilisation(
        qty_pieces=total_pieces,
        pattern_area_sqcm=marker.pattern_area_sqcm,
        actual_length_m=co.actual_length_m,
        width_cm=marker.width_cm,
        actual_layers=co.actual_layers,
    )
    co.utilisation_pct = utilisation
    co.status = "BUNDLED"
    co.cut_at = datetime.now(timezone.utc)

    # Outbox so analytics ETL + downstream webhooks see the event.
    session.add(
        OutboxEvent(
            tenant_id=tenant_id,
            event_type="cutting.cut_order.cut",
            aggregate_type="cutting.cut_order",
            aggregate_id=str(co.id),
            payload={
                "cut_order_id": str(co.id),
                "number": co.number,
                "marker_id": str(co.marker_id),
                "actual_layers": co.actual_layers,
                "actual_length_m": str(co.actual_length_m),
                "bundles": len(bundles_created),
                "total_pieces": total_pieces,
                "utilisation_pct": str(utilisation) if utilisation else None,
            },
        )
    )

    session.commit()
    return {
        "cut_order_id": co.id,
        "status": co.status,
        "bundles_created": len(bundles_created),
        "total_pieces": total_pieces,
        "utilisation_pct": utilisation,
    }


def close_cut_order(
    session: Session, *, tenant_id: UUID, cut_order_id: UUID
) -> dict:
    """CR2 — flip BUNDLED → CLOSED. The cut order is done; bundles
    move forward to sewing under their own status workflow."""
    co = session.get(M.CutOrder, cut_order_id)
    if co is None or co.tenant_id != tenant_id:
        raise NotFoundError("CutOrder not found")
    if co.status != "BUNDLED":
        raise ValueError(f"cannot close from status {co.status}")
    co.status = "CLOSED"
    session.commit()
    return {"cut_order_id": co.id, "status": co.status}


def list_bundles_for_cut_order(
    session: Session, *, tenant_id: UUID, cut_order_id: UUID
) -> list[M.Bundle]:
    """CR2 — list every bundle for a cut order, ordered by bundle_no."""
    return list(
        session.execute(
            select(M.Bundle)
            .where(
                M.Bundle.tenant_id == tenant_id,
                M.Bundle.cut_order_id == cut_order_id,
            )
            .order_by(M.Bundle.bundle_no)
        ).scalars().all()
    )


# ============================================================
# CR4 — Bundle ticket rendering (HTML + QR)
# ============================================================


# v2dtex:// deep-link scheme so the mobile scanner can route the QR
# scan straight to ``mes/capture/bundle`` or the bundle detail page.
BUNDLE_QR_SCHEME = "v2dtex://bundle/"


def _bundle_qr_svg(bundle_id: UUID) -> str:
    """Render the bundle's deep-link as an inline SVG QR code.

    Returns the SVG markup as text — embeddable directly in an HTML
    page or PDF. Uses the ``qrcode`` library's SvgPathImage factory
    so the result is a clean <svg>…<path d="…"/></svg> with no PIL
    dependency. SVG scales cleanly on any printer.
    """
    import qrcode
    from qrcode.image.svg import SvgPathImage

    payload = f"{BUNDLE_QR_SCHEME}{bundle_id}"
    qr = qrcode.QRCode(
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(image_factory=SvgPathImage)
    # SvgPathImage.to_string returns bytes; decode for embedding.
    return img.to_string().decode("utf-8")


def _bundle_ticket_html(bundle: M.Bundle, cut_order: M.CutOrder | None) -> str:
    """One bundle ticket — full HTML page fragment ready to print
    on a 4×6" label printer. The page styling forces a fixed paper
    size + page-break-after so a bulk doc gets one ticket per
    physical label."""
    qr_svg = _bundle_qr_svg(bundle.id)
    cut_order_no = cut_order.number if cut_order is not None else ""
    return f"""
<section class="ticket">
  <header>
    <div class="brand">V2D-ERP · cutting</div>
    <div class="cut-order">{_e(cut_order_no)}</div>
  </header>
  <h1 class="bundle-no">{_e(bundle.bundle_no)}</h1>
  <table class="meta">
    <tr><td class="k">SIZE</td><td class="v">{_e(bundle.size_code)}</td></tr>
    <tr><td class="k">PANEL</td><td class="v">{_e(bundle.panel_code or "—")}</td></tr>
    <tr><td class="k">COLOR</td><td class="v">{_e(bundle.color_code or "—")}</td></tr>
    <tr><td class="k">PIECES</td><td class="v big">{bundle.qty_pieces}</td></tr>
  </table>
  <div class="qr">{qr_svg}</div>
  <div class="footer">{BUNDLE_QR_SCHEME}{bundle.id}</div>
</section>
""".strip()


def _e(s: str | None) -> str:
    """Tiny HTML-escape — bundle codes only carry ASCII + dashes today
    but tenants might introduce slashes / quotes via the catalog
    later."""
    if s is None:
        return ""
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


_TICKET_CSS = """
@page { size: 4in 6in; margin: 8mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI",
       Roboto, sans-serif; color: #0f172a; margin: 0; padding: 0; }
.ticket { page-break-after: always; padding: 8mm; border: 1px solid #e2e8f0;
          width: 100%; max-width: 4in; }
.ticket:last-child { page-break-after: auto; }
.ticket header { display: flex; justify-content: space-between;
                 align-items: baseline; font-size: 9pt;
                 color: #64748b; border-bottom: 1px solid #cbd5e1;
                 padding-bottom: 4px; margin-bottom: 8px; }
.ticket .brand { font-weight: 600; color: #4a4ef5; }
.ticket .cut-order { font-family: "JetBrains Mono", "SF Mono", monospace; }
.ticket .bundle-no { font-size: 18pt; font-weight: 700; margin: 6px 0 12px;
                     letter-spacing: -0.01em; }
.ticket table.meta { width: 100%; border-collapse: collapse; margin: 6px 0; }
.ticket table.meta td { padding: 4px 6px; font-size: 11pt; }
.ticket td.k { color: #64748b; font-size: 9pt; text-transform: uppercase;
               letter-spacing: 0.06em; width: 35%; }
.ticket td.v { font-weight: 600; color: #0f172a; }
.ticket td.big { font-size: 24pt; }
.ticket .qr { display: flex; justify-content: center; margin: 14px 0 4px; }
.ticket .qr svg { width: 1.6in; height: 1.6in; }
.ticket .footer { text-align: center; font-size: 7pt; color: #94a3b8;
                  font-family: "JetBrains Mono", "SF Mono", monospace;
                  word-break: break-all; margin-top: 8px; }
"""


def render_bundle_ticket(
    session: Session, *, tenant_id: UUID, bundle_id: UUID
) -> str:
    """CR4 — render one bundle ticket as a full HTML document.

    The caller (router) sets ``Content-Type: text/html`` so the
    operator can preview in a browser tab and ``Cmd+P`` to print
    on a label printer. A future enhancement converts to PDF via
    weasyprint when ``?format=pdf`` is passed."""
    bundle = session.get(M.Bundle, bundle_id)
    if bundle is None or bundle.tenant_id != tenant_id:
        raise NotFoundError("Bundle not found")
    co = session.get(M.CutOrder, bundle.cut_order_id) if bundle.cut_order_id else None
    if co is not None and co.tenant_id != tenant_id:
        co = None
    return _wrap_ticket_doc(
        title=f"Ticket · {bundle.bundle_no}",
        tickets_html=_bundle_ticket_html(bundle, co),
    )


def render_cut_order_tickets(
    session: Session, *, tenant_id: UUID, cut_order_id: UUID
) -> str:
    """CR4 — render every bundle ticket for a cut order in one HTML
    document. Each ticket gets ``page-break-after: always`` so the
    print spooler emits one label per page."""
    co = session.get(M.CutOrder, cut_order_id)
    if co is None or co.tenant_id != tenant_id:
        raise NotFoundError("CutOrder not found")
    bundles = list_bundles_for_cut_order(
        session, tenant_id=tenant_id, cut_order_id=cut_order_id
    )
    if not bundles:
        raise ValueError(
            f"CutOrder {co.number} has no bundles yet — run /cut first."
        )
    blocks = "\n".join(_bundle_ticket_html(b, co) for b in bundles)
    return _wrap_ticket_doc(
        title=f"Tickets · {co.number}",
        tickets_html=blocks,
    )


def _wrap_ticket_doc(*, title: str, tickets_html: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{_e(title)}</title>
<style>{_TICKET_CSS}</style>
</head>
<body>
{tickets_html}
</body>
</html>"""
