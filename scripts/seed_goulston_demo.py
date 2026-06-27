"""Seed a rich, demo-ready Goulston Specialty-Chemicals tenant.

Creates the GOULSTON tenant (chemical vertical), a set of role-named demo
users (R&D / QA / Manufacturing / Regulatory / Admin), and a full slice of
specialty-chemical data across every V2D-CHM module so the Playwright demo
walkthrough has something to show in each screen:

  * chemical product master (raw materials + finished goods, with SG/pH)
  * an APPROVED formula revision (+ components) ready to manufacture
  * a closed batch → output lot + retained sample + a QUARANTINE QA release
  * a product specification + sample + result (so a COA can be issued)
  * embedded-AI recommendations (SDS change-detection, yield, scheduling)
  * a lab development project + trials + experiment runs
  * a customer complaint with lot-genealogy root cause
  * a controlled SDS document

Re-runnable: master data is created-if-missing; the batch / QA release and AI
recommendations are created fresh each run (unique suffixes) so the demo
always has a pending release to approve and pending recommendations to action.

    conda run -n v2dtex python -m scripts.seed_goulston_demo
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db import SessionLocal
from app.modules.base.models import Customer, Uom
from app.modules.core_.models import Role, Tenant, User, UserRole
from app.modules.master.models import Product, ProductVariant
from app.modules.inventory.models import Lot
from app.modules.formulation import models as FM, service as fml
from app.modules.batch import models as BM, service as bmf
from app.modules.qa_release import models as QM
from app.modules.chem_ai import models as AM, service as cai
from app.modules.lab import models as LM
from app.modules.cts import models as CM
from app.modules.regulatory import models as RM

from scripts.bootstrap import bootstrap

TENANT_CODE = "GOULSTON"
PASSWORD = "goulston-demo"

DEMO_USERS = [
    ("admin@goulston.local", "Goulston Admin", "TENANT_ADMIN"),
    ("rnd@goulston.local", "Dr. Anita Rao — R&D", "TENANT_ADMIN"),
    ("qa@goulston.local", "Priya Menon — QA Manager", "TENANT_ADMIN"),
    ("mfg@goulston.local", "Sam Carter — Manufacturing", "TENANT_ADMIN"),
    ("reg@goulston.local", "Lena Vogt — Regulatory", "TENANT_ADMIN"),
]


def _suffix() -> str:
    return uuid.uuid4().hex[:6].upper()


def _scoped_session(tenant_id) -> Session:
    s = SessionLocal()

    @event.listens_for(s, "after_begin")
    def _set_tenant(_s, _t, conn):  # noqa: ANN001
        conn.execute(
            text("SELECT set_config('app.tenant_id', :v, true)"),
            {"v": str(tenant_id)},
        )

    return s


def _get_or_create_uom(s: Session, tid, code: str, name: str, dim: str) -> Uom:
    u = s.execute(select(Uom).where(Uom.tenant_id == tid, Uom.code == code)).scalar_one_or_none()
    if u is None:
        u = Uom(tenant_id=tid, code=code, name=name, dimension=dim, is_base=(dim == "mass"))
        s.add(u)
        s.flush()
    return u


def _get_or_create_customer(s: Session, tid, code: str, name: str) -> Customer:
    c = s.execute(select(Customer).where(Customer.tenant_id == tid, Customer.code == code)).scalar_one_or_none()
    if c is None:
        c = Customer(tenant_id=tid, code=code, name=name, contact={}, address={})
        s.add(c)
        s.flush()
    return c


def _get_or_create_variant(s: Session, tid, kg, *, pcode, pname, vcode, ptype="CHEMICAL", **props) -> ProductVariant:
    p = s.execute(select(Product).where(Product.tenant_id == tid, Product.code == pcode)).scalar_one_or_none()
    if p is None:
        p = Product(tenant_id=tid, code=pcode, name=pname, type=ptype, base_uom_id=kg.id,
                    lifecycle="ACTIVE", **props)
        s.add(p)
        s.flush()
    v = s.execute(select(ProductVariant).where(ProductVariant.tenant_id == tid, ProductVariant.code == vcode)).scalar_one_or_none()
    if v is None:
        v = ProductVariant(tenant_id=tid, product_id=p.id, code=vcode, name=pname,
                           base_uom_id=kg.id, weight_uom_id=kg.id)
        s.add(v)
        s.flush()
    return v


def seed_users(s: Session, tid) -> None:
    for email, full_name, role_code in DEMO_USERS:
        u = s.execute(select(User).where(User.tenant_id == tid, User.email == email)).scalar_one_or_none()
        if u is None:
            u = User(tenant_id=tid, email=email, full_name=full_name,
                     password_hash=hash_password(PASSWORD), is_active=True, is_superuser=False)
            s.add(u)
            s.flush()
        role = s.execute(select(Role).where(Role.tenant_id == tid, Role.code == role_code)).scalar_one_or_none()
        if role is not None:
            exists = s.execute(select(UserRole).where(
                UserRole.user_id == u.id, UserRole.role_id == role.id)).scalar_one_or_none()
            if exists is None:
                s.add(UserRole(tenant_id=tid, user_id=u.id, role_id=role.id))
    s.commit()


def seed_master(s: Session, tid):
    kg = _get_or_create_uom(s, tid, "KG", "Kilogram", "mass")
    _get_or_create_uom(s, tid, "L", "Litre", "volume")
    s.commit()
    acme = _get_or_create_customer(s, tid, "ACME", "Acme Mills")
    _get_or_create_customer(s, tid, "BETA", "Beta Nonwovens")
    s.commit()

    fg = _get_or_create_variant(s, tid, kg, pcode="FIN-LUBE", pname="Fiber Lubricant FL-100",
                                vcode="FIN-LUBE-STD", chemical_class="ester lubricant",
                                specific_gravity=Decimal("0.96"), viscosity_target_cps=120,
                                ph_target_min=Decimal("6.0"), ph_target_max=Decimal("7.0"))
    nwf = _get_or_create_variant(s, tid, kg, pcode="NW-FINISH", pname="Nonwoven Finish NW-50",
                                 vcode="NW-FINISH-STD", chemical_class="surfactant blend",
                                 specific_gravity=Decimal("1.02"))
    surf = _get_or_create_variant(s, tid, kg, pcode="SURF-A", pname="Surfactant A", vcode="SURF-A-STD",
                                  specific_gravity=Decimal("1.01"))
    oil = _get_or_create_variant(s, tid, kg, pcode="BASE-OIL", pname="Base Oil", vcode="BASE-OIL-STD",
                                 specific_gravity=Decimal("0.89"))
    s.commit()
    return kg, fg, nwf, surf, oil, acme


def _approved_formula(s: Session, tid, kg, fg, surf, oil, *, code, family) -> FM.FormulaRevision:
    master = s.execute(select(FM.FormulaMaster).where(FM.FormulaMaster.tenant_id == tid, FM.FormulaMaster.code == code)).scalar_one_or_none()
    if master is None:
        master = FM.FormulaMaster(tenant_id=tid, code=code, name=f"{code} formula",
                                  market_segment="nonwoven", product_family=family,
                                  product_variant_id=fg.id, status="ACTIVE")
        s.add(master)
        s.commit()
    # already has an approved revision?
    appr = s.execute(select(FM.FormulaRevision).where(
        FM.FormulaRevision.tenant_id == tid, FM.FormulaRevision.formula_master_id == master.id,
        FM.FormulaRevision.status == "APPROVED")).scalars().first()
    if appr is not None:
        return appr
    rev = fml.create_revision(s, tenant_id=tid, master_id=master.id, payload={
        "confidentiality": "RESTRICTED", "base_qty": Decimal("1000"), "base_uom_id": kg.id,
        "target_ph": Decimal("6.5"), "target_actives_pct": Decimal("30"),
        "viscosity_min": Decimal("100"), "viscosity_max": Decimal("140"),
        "effective_from": None, "effective_to": None, "target_solids_pct": None,
        "target_density": None, "yield_target_pct": Decimal("98"),
        "temperature_min_c": None, "temperature_max_c": None,
        "mixing_time_min": Decimal("45"), "hold_time_min": None, "notes": "Demo formula",
        "from_revision_id": None,
    })
    for seq, vid, pct, active in ((1, surf.id, Decimal("30"), True), (2, oil.id, Decimal("70"), False)):
        s.add(FM.FormulaComponent(tenant_id=tid, formula_revision_id=rev.id, sequence=seq,
                                  component_variant_id=vid, percent=pct, addition_phase="MAIN",
                                  is_active_ingredient=active))
    s.commit()
    fml.submit_for_review(s, tenant_id=tid, rev_id=rev.id)
    for role in ("RND", "QA", "MANUFACTURING", "REGULATORY"):
        fml.record_approval(s, tenant_id=tid, rev_id=rev.id, role=role, decision="APPROVED",
                            approver_user_id=None, comment="Reviewed for demo")
    return rev


def seed_batch_and_qa(s: Session, tid, kg, fg, surf, rev) -> tuple[BM.BatchOrder, QM.QaRelease]:
    sfx = _suffix()
    order = bmf.create_from_formula(s, tenant_id=tid, payload={
        "number": f"B-{sfx}", "formula_revision_id": rev.id, "target_qty": Decimal("1000"),
        "target_uom_id": kg.id, "source": "SALES"})
    bmf.release_order(s, tenant_id=tid, order_id=order.id)
    ticket = bmf.start_ticket(s, tenant_id=tid, payload={"batch_order_id": order.id, "notes": "demo run"})
    # a raw lot to charge for genealogy
    raw_lot = Lot(tenant_id=tid, code=f"RAW-{sfx}", product_variant_id=surf.id, lot_status="RELEASED")
    s.add(raw_lot)
    s.flush()
    s.add(BM.BatchMaterialCharge(tenant_id=tid, batch_ticket_id=ticket.id,
                                 component_variant_id=surf.id, lot_id=raw_lot.id,
                                 qty=Decimal("300"), uom_id=kg.id, within_tolerance=True))
    s.add(BM.BatchStepLog(tenant_id=tid, batch_ticket_id=ticket.id, sequence=1,
                          step_name="Charge surfactant", instruction="Add SURF-A slowly",
                          result="done", signed_at=datetime.now(timezone.utc)))
    s.add(BM.InProcessObservation(tenant_id=tid, batch_ticket_id=ticket.id,
                                  parameter_code="pH", value=Decimal("7.1"), unit="pH"))
    s.commit()
    order = bmf.close_batch(s, tenant_id=tid, order_id=order.id, payload={
        "actual_yield_qty": Decimal("980"), "shelf_life_days": 365})

    # spec + sample + result so a COA can be issued
    spec = QM.ProductSpecification(tenant_id=tid, code=f"SPEC-LUBE-{sfx}", name="Lube spec",
                                   product_variant_id=fg.id, status="ACTIVE")
    s.add(spec)
    s.flush()
    s.add(QM.SpecificationParameter(tenant_id=tid, specification_id=spec.id, code="pH",
                                    lower_limit=Decimal("6.0"), upper_limit=Decimal("7.0"),
                                    unit="pH", severity="MAJOR"))
    sample = QM.QaSample(tenant_id=tid, number=f"S-{sfx}", kind="FINISHED",
                         batch_order_id=order.id, lot_id=order.output_lot_id, status="COMPLETE")
    s.add(sample)
    s.flush()
    s.add(QM.TestResult(tenant_id=tid, qa_sample_id=sample.id, parameter_code="pH",
                        value=Decimal("6.6"), unit="pH", verdict="OK"))
    s.commit()

    rel = s.execute(select(QM.QaRelease).where(
        QM.QaRelease.tenant_id == tid, QM.QaRelease.batch_order_id == order.id)).scalars().first()
    # link the spec so the COA gets parameter lines
    if rel is not None and rel.specification_id is None:
        rel.specification_id = spec.id
        s.commit()
    return order, rel


def seed_ai(s: Session, tid, fg, rev, order) -> None:
    sfx = _suffix()
    # SDS change-detection → an SDS recommendation
    d1 = AM.SdsDocument(tenant_id=tid, number=f"SDS-{sfx}-1", product_variant_id=fg.id)
    s.add(d1)
    s.flush()
    cai.extract_sds(s, tenant_id=tid, sds_document_id=d1.id,
                    raw_text="Contains 64-17-5 ethanol. Hazard H225 H319. Wear gloves and goggles.")
    d2 = AM.SdsDocument(tenant_id=tid, number=f"SDS-{sfx}-2", product_variant_id=fg.id)
    s.add(d2)
    s.flush()
    cai.extract_sds(s, tenant_id=tid, sds_document_id=d2.id,
                    raw_text="Reformulated. Hazard H315 only. CAS 67-63-0. Wear respirator.")
    # yield prediction → a YIELD recommendation
    cai.predict_yield(s, tenant_id=tid, batch_order_id=order.id)
    # compatibility matrix + schedule optimise → a SCHEDULE recommendation
    for ff, tf, cost, flush in (("lubricants", "finishes", "50", True),
                                ("finishes", "lubricants", "50", True),
                                ("lubricants", "lubricants", "5", False)):
        exists = s.execute(select(AM.CompatibilityMatrix).where(
            AM.CompatibilityMatrix.tenant_id == tid,
            AM.CompatibilityMatrix.from_family == ff,
            AM.CompatibilityMatrix.to_family == tf)).scalar_one_or_none()
        if exists is None:
            s.add(AM.CompatibilityMatrix(tenant_id=tid, from_family=ff, to_family=tf,
                                         cleanout_cost=Decimal(cost), requires_flush=flush))
    s.commit()
    cai.optimize_schedule(s, tenant_id=tid, batch_order_ids=[order.id])


def seed_lab(s: Session, tid, fg) -> None:
    sfx = _suffix()
    proj = s.execute(select(LM.DevelopmentProject).where(
        LM.DevelopmentProject.tenant_id == tid, LM.DevelopmentProject.code == "PRJ-NW")).scalar_one_or_none()
    if proj is None:
        proj = LM.DevelopmentProject(tenant_id=tid, code="PRJ-NW", name="Nonwoven lube optimisation",
                                     market_segment="nonwoven", product_family="lubricants", status="ACTIVE")
        s.add(proj)
        s.flush()
    trial = LM.TrialRequest(tenant_id=tid, number=f"TR-{sfx}", project_id=proj.id,
                            application="spunbond wetting improvement", source="TECH_SERVICE", status="ACCEPTED")
    s.add(trial)
    s.flush()
    for i, delta in enumerate(("5", "-5"), start=1):
        run = LM.ExperimentRun(tenant_id=tid, number=f"EXP-{sfx}-{i}", project_id=proj.id,
                               trial_request_id=trial.id, hypothesis="more surfactant lifts wetting",
                               variables=[{"component": "SURF-A", "delta_pct": delta}], status="DONE",
                               outcome="promising" if i == 1 else "baseline")
        s.add(run)
        s.flush()
        s.add(LM.ExperimentObservation(tenant_id=tid, experiment_run_id=run.id, sequence=1,
                                       parameter_code="wetting_s", target=Decimal("10"),
                                       measured_number=Decimal(str(8 + i)), unit="s", verdict="OK"))
    s.commit()


def seed_cts_reg(s: Session, tid, order, acme, fg) -> None:
    sfx = _suffix()
    case = CM.ServiceCase(tenant_id=tid, number=f"CASE-{sfx}", customer_id=acme.id,
                          case_type="COMPLAINT", subject="Viscosity high on line", status="OPEN")
    s.add(case)
    s.flush()
    s.add(CM.Complaint(tenant_id=tid, number=f"CMP-{sfx}", case_id=case.id, customer_id=acme.id,
                       lot_id=order.output_lot_id, issue_type="viscosity_high", severity="MAJOR",
                       description="Customer reports viscosity above spec on the spunbond line.",
                       status="INVESTIGATING"))
    doc = s.execute(select(RM.ControlledDocument).where(
        RM.ControlledDocument.tenant_id == tid, RM.ControlledDocument.code == "SDS-FIN-LUBE")).scalar_one_or_none()
    if doc is None:
        s.add(RM.ControlledDocument(tenant_id=tid, code="SDS-FIN-LUBE", title="SDS — Fiber Lubricant FL-100",
                                    doc_type="SDS", product_variant_id=fg.id, status="ACTIVE"))
    s.commit()


def main() -> None:
    info = bootstrap(code=TENANT_CODE, name="Goulston Technologies",
                     admin_email="admin@goulston.local", admin_password=PASSWORD,
                     business_types=["chemical"])
    tid = uuid.UUID(info["tenant_id"])
    print(f"tenant {TENANT_CODE} = {tid} (created={info['created']})")

    s = _scoped_session(tid)
    try:
        seed_users(s, tid)
        kg, fg, nwf, surf, oil, acme = seed_master(s, tid)
        rev = _approved_formula(s, tid, kg, fg, surf, oil, code="FML-LUBE", family="lubricants")
        _approved_formula(s, tid, kg, nwf, surf, oil, code="FML-NWF", family="finishes")
        order, rel = seed_batch_and_qa(s, tid, kg, fg, surf, rev)
        seed_ai(s, tid, fg, rev, order)
        seed_lab(s, tid, fg)
        seed_cts_reg(s, tid, order, acme, fg)
        print(f"  seeded batch {order.number}, QA release {rel.number if rel else '-'} (QUARANTINE)")
        print("  demo users (password '%s'):" % PASSWORD)
        for email, name, _ in DEMO_USERS:
            print(f"    {email:28s} {name}")
    finally:
        s.close()
    print("Goulston demo seed complete.")


if __name__ == "__main__":
    main()
