"""V2D-CHM — dynamic volumetric↔weight conversion engine (AI-version gap doc).

Specialty-chemical inventory is captured in tank volume (gallons / litres) while
finance & costing need mass (kg). The engine converts using specific gravity and
records both the entered volume and the derived accounting mass, with conversion
context (SG, temperature) and a variance flag when the recomputed mass materially
diverges from a prior expectation.

    mass(lbs) = volume(gal) × 8.3454 × SG          # 8.3454 lb = 1 US gal of water
    mass(kg)  = mass(lbs) × 0.45359237
    mass(kg)  = volume(L) × SG                      # 1 L water = 1 kg
"""

from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from app.modules.base.service import NotFoundError
from app.modules.inventory.models import ChemConversionLog

LBS_PER_GAL_WATER = Decimal("8.3454")
KG_PER_LB = Decimal("0.45359237")
# Material-variance threshold (fraction) above which a variance event is flagged.
VARIANCE_THRESHOLD = Decimal("0.02")
# Default reference temperature for temperature-corrected conversions (°C).
DEFAULT_REFERENCE_TEMP_C = Decimal("15")


def temperature_corrected_sg(
    specific_gravity: Decimal,
    temperature_c: Decimal | None,
    expansion_coeff_per_c: Decimal | None,
    reference_temperature_c: Decimal | None = None,
) -> Decimal:
    """Adjust SG for temperature (thermal expansion). With no temperature or a
    zero coefficient this is a no-op, so existing calls are unchanged:

        effective_sg = sg × (1 − β × (T − T_ref))

    A warmer-than-reference liquid is less dense, so its effective SG drops."""
    sg = Decimal(specific_gravity)
    if temperature_c is None or not expansion_coeff_per_c:
        return sg
    t_ref = reference_temperature_c if reference_temperature_c is not None else DEFAULT_REFERENCE_TEMP_C
    factor = Decimal(1) - Decimal(expansion_coeff_per_c) * (Decimal(temperature_c) - Decimal(t_ref))
    return (sg * factor).quantize(Decimal("0.000001"))


def volume_to_mass_kg(volume: Decimal, specific_gravity: Decimal, unit: str) -> Decimal:
    """Convert an entered volume to accounting mass in kg using SG."""
    volume = Decimal(volume)
    sg = Decimal(specific_gravity)
    u = unit.upper()
    if u in ("GAL", "GALLON", "GALLONS"):
        lbs = volume * LBS_PER_GAL_WATER * sg
        return (lbs * KG_PER_LB).quantize(Decimal("0.000001"))
    if u in ("L", "LITRE", "LITER", "LITRES", "LITERS"):
        return (volume * sg).quantize(Decimal("0.000001"))
    raise ValueError(f"unsupported volume unit {unit!r} (use GAL or L)")


def _resolve_sg(
    session: Session, *, tenant_id: UUID,
    specific_gravity: Decimal | None, product_variant_id: UUID | None,
) -> Decimal:
    """Use the supplied SG, else the chemical item's master SG."""
    if specific_gravity is not None:
        return Decimal(specific_gravity)
    if product_variant_id is not None:
        from app.modules.master.models import Product, ProductVariant

        variant = session.get(ProductVariant, product_variant_id)
        if variant is not None and variant.tenant_id == tenant_id:
            product = session.get(Product, variant.product_id)
            if product is not None and product.specific_gravity is not None:
                return Decimal(product.specific_gravity)
    raise NotFoundError("no specific gravity supplied or on the item master")


def convert_and_log(
    session: Session, *, tenant_id: UUID,
    volume: Decimal, unit: str,
    specific_gravity: Decimal | None = None,
    product_variant_id: UUID | None = None,
    lot_id: UUID | None = None,
    temperature_c: Decimal | None = None,
    expansion_coeff_per_c: Decimal | None = None,
    reference_temperature_c: Decimal | None = None,
    expected_kg: Decimal | None = None,
    context: str | None = None,
) -> ChemConversionLog:
    """Convert volume→mass, persist an audit row, and flag a variance event when
    the result diverges from ``expected_kg`` beyond the threshold. When a
    temperature + expansion coefficient are supplied the SG is temperature-
    corrected before conversion."""
    base_sg = _resolve_sg(
        session, tenant_id=tenant_id,
        specific_gravity=specific_gravity, product_variant_id=product_variant_id,
    )
    sg = temperature_corrected_sg(
        base_sg, temperature_c, expansion_coeff_per_c, reference_temperature_c,
    )
    converted = volume_to_mass_kg(volume, sg, unit)

    has_variance = False
    variance_pct: Decimal | None = None
    if expected_kg is not None and Decimal(expected_kg) > 0:
        diff = abs(converted - Decimal(expected_kg)) / Decimal(expected_kg)
        variance_pct = (diff * 100).quantize(Decimal("0.0001"))
        has_variance = diff > VARIANCE_THRESHOLD

    row = ChemConversionLog(
        tenant_id=tenant_id,
        product_variant_id=product_variant_id,
        lot_id=lot_id,
        entered_qty=Decimal(volume),
        entered_unit=unit.upper(),
        specific_gravity=sg,
        converted_kg=converted,
        temperature_c=temperature_c,
        has_variance=has_variance,
        variance_pct=variance_pct,
        context=context,
    )
    session.add(row)
    session.commit()
    return row
