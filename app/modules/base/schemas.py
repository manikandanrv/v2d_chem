from datetime import time
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class OrgUnitIn(_Base):
    code: str = Field(min_length=1, max_length=32)
    name: str
    kind: str = Field(pattern=r"^(COMPANY|DIVISION|DEPARTMENT|COST_CENTER)$")
    parent_id: UUID | None = None


class OrgUnitOut(OrgUnitIn):
    id: UUID
    is_active: bool = True


class PlantIn(_Base):
    code: str = Field(min_length=1, max_length=32)
    name: str
    org_unit_id: UUID | None = None
    timezone: str = "UTC"
    address: dict = {}


class PlantOut(PlantIn):
    id: UUID
    is_active: bool = True


class WarehouseIn(_Base):
    plant_id: UUID
    code: str = Field(min_length=1, max_length=32)
    name: str
    kind: str = "STD"


class WarehouseOut(WarehouseIn):
    id: UUID
    is_active: bool = True


class WorkCenterIn(_Base):
    plant_id: UUID
    code: str = Field(min_length=1, max_length=32)
    name: str
    # Phase Tally-lite P3 (S1) — process_family is now a PG enum; the
    # pattern check mirrors the canonical vocabulary so bad input
    # returns 422 before hitting the DB. Add new families here and in
    # ``app.modules.base.models.PROCESS_FAMILIES`` together.
    process_family: str = Field(
        pattern=r"^(SPINNING|KNITTING|WEAVING|DYEING|FINISHING|"
                r"CUTTING|SEWING|PRESSING|EMBROIDERY|PRINTING|"
                r"WASHING|PACKING|SHIPPING|"
                r"SPIN|KNIT|WEAVE|DYE|FINISH|CUT|SEW|PRESS|PACK|"
                r"EMBROID|PRINT|WASH|SHIP|"
                r"QC|OTHER)$"
    )
    capacity_per_hour: Decimal | None = None
    capacity_uom: str | None = None


class WorkCenterOut(WorkCenterIn):
    id: UUID
    is_active: bool = True


class CalendarIn(_Base):
    code: str
    name: str
    plant_id: UUID | None = None


class CalendarOut(CalendarIn):
    id: UUID


class ShiftIn(_Base):
    plant_id: UUID
    code: str
    name: str
    start_time: time
    end_time: time
    duration_minutes: int


class ShiftOut(ShiftIn):
    id: UUID


class UomIn(_Base):
    code: str = Field(min_length=1, max_length=16)
    name: str
    dimension: str = Field(pattern=r"^(MASS|LENGTH|COUNT|AREA|VOLUME|TIME)$")
    is_base: bool = False


class UomOut(UomIn):
    id: UUID


class UomConversionIn(_Base):
    from_uom_id: UUID
    to_uom_id: UUID
    factor: Decimal
    product_variant_id: UUID | None = None


class UomConversionOut(UomConversionIn):
    id: UUID


class _PartnerIn(_Base):
    code: str = Field(min_length=1, max_length=32)
    name: str
    contact: dict = {}
    address: dict = {}
    tax_id: str | None = None
    # Tally-lite Phase 0 — Indian GST identifiers (optional)
    gstin: str | None = Field(default=None, max_length=15)
    state_code: str | None = Field(default=None, max_length=2)


class CustomerIn(_PartnerIn):
    credit_limit: Decimal | None = None
    payment_terms_days: int = 30
    incoterm: str | None = None
    default_win_rate_pct: Decimal | None = None
    default_lead_time_days: int | None = None


class CustomerOut(CustomerIn):
    id: UUID
    is_active: bool = True


class SupplierIn(_PartnerIn):
    payment_terms_days: int = 45
    is_subcontractor: bool = False


class SupplierOut(SupplierIn):
    id: UUID
    is_active: bool = True


class CarrierIn(_PartnerIn):
    pass


class CarrierOut(CarrierIn):
    id: UUID
    is_active: bool = True


class AgentIn(_PartnerIn):
    commission_pct: Decimal = Decimal("0")


class AgentOut(AgentIn):
    id: UUID
    is_active: bool = True


# V2D-MMI · MI-1 — first-class machine master.
class MachineIn(_Base):
    plant_id: UUID
    work_center_id: UUID
    code: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    machine_type: str | None = None
    status: str = Field(
        default="ACTIVE", pattern=r"^(ACTIVE|MAINTENANCE|DECOMMISSIONED)$",
    )
    capacity_per_hour: Decimal | None = None
    capacity_uom: str | None = None
    asset_id: UUID | None = None
    notes: str | None = None
    is_active: bool = True


class MachineOut(MachineIn):
    id: UUID
