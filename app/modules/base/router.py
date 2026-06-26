from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict

from app.deps import get_scoped_session
from app.modules.base import models as M
from app.modules.base import schemas as S
from app.modules.base import service


def _make_patch_schema(schema_in):
    """Build an all-optional clone of ``schema_in`` for PATCH requests.
    ``schema_in`` is the strict create-time DTO; we relax every field
    to optional but preserve the original ``Field`` constraints
    (pattern, min_length, ge, etc.) so a PATCH that *does* supply a
    field gets the same validation a POST would.

    Pydantic v2 stores ``Field()`` constraints in ``FieldInfo.metadata``
    (a list of annotation objects). We attach that list onto the new
    annotation via ``typing.Annotated`` so validators chain through.
    """
    from typing import Annotated

    fields: dict = {}
    for name, fld in schema_in.model_fields.items():
        base_annotation = fld.annotation | None
        metadata = list(fld.metadata or [])
        if metadata:
            annotation = Annotated[(base_annotation, *metadata)]
        else:
            annotation = base_annotation
        fields[name] = (annotation, None)

    patch_cls = type(
        f"{schema_in.__name__}Patch",
        (BaseModel,),
        {
            "__annotations__": {k: v[0] for k, v in fields.items()},
            "model_config": ConfigDict(extra="forbid"),
            **{k: v[1] for k, v in fields.items()},
        },
    )
    return patch_cls


def _crud_router(prefix: str, tag: str, model, schema_in, schema_out):
    r = APIRouter(prefix=prefix, tags=[tag])
    patch_in = _make_patch_schema(schema_in)

    @r.post("", response_model=schema_out, status_code=201)
    def create(
        body: schema_in,
        scope=Depends(get_scoped_session),
    ):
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


router = APIRouter(prefix="/api/v1/base")
router.include_router(_crud_router("/org-units", "base.org_units", M.OrgUnit, S.OrgUnitIn, S.OrgUnitOut))
router.include_router(_crud_router("/plants", "base.plants", M.Plant, S.PlantIn, S.PlantOut))
router.include_router(_crud_router("/warehouses", "base.warehouses", M.Warehouse, S.WarehouseIn, S.WarehouseOut))
router.include_router(_crud_router("/work-centers", "base.work_centers", M.WorkCenter, S.WorkCenterIn, S.WorkCenterOut))
# V2D-MMI · MI-1 — first-class machine master.
router.include_router(_crud_router("/machines", "base.machines", M.Machine, S.MachineIn, S.MachineOut))
router.include_router(_crud_router("/calendars", "base.calendars", M.Calendar, S.CalendarIn, S.CalendarOut))
router.include_router(_crud_router("/shifts", "base.shifts", M.Shift, S.ShiftIn, S.ShiftOut))
router.include_router(_crud_router("/uoms", "base.uoms", M.Uom, S.UomIn, S.UomOut))
router.include_router(
    _crud_router("/uom-conversions", "base.uom_conversions", M.UomConversion, S.UomConversionIn, S.UomConversionOut)
)


partners_router = APIRouter(prefix="/api/v1/partners")
partners_router.include_router(_crud_router("/customers", "partners.customers", M.Customer, S.CustomerIn, S.CustomerOut))
partners_router.include_router(_crud_router("/suppliers", "partners.suppliers", M.Supplier, S.SupplierIn, S.SupplierOut))
partners_router.include_router(_crud_router("/carriers", "partners.carriers", M.Carrier, S.CarrierIn, S.CarrierOut))
partners_router.include_router(_crud_router("/agents", "partners.agents", M.Agent, S.AgentIn, S.AgentOut))
