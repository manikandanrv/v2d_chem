"""Shared pytest fixtures.

The tests run against the ``voice2data_test`` Postgres database. Migrations
are applied once per test session. Each test gets a fresh app whose engine is
bound to the test DB. Cross-tenant tests work directly against the live DB
to exercise RLS, so we explicitly disable cleanup-via-rollback for those.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

# Force the app to use the test DB before importing any module that reads settings.
os.environ["V2DTEX_USE_TEST_DB"] = "1"

from app.config import get_settings  # noqa: E402
from app.db import set_current_tenant  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _migrate_test_db() -> None:
    env = {**os.environ, "V2DTEX_USE_TEST_DB": "1"}
    subprocess.run(
        ["alembic", "upgrade", "head"],
        check=True,
        env=env,
        capture_output=True,
    )


@pytest.fixture()
def settings():
    return get_settings()


@pytest.fixture()
def db_engine(settings):
    return create_engine(settings.database_url_test, future=True)


@pytest.fixture()
def db_session(db_engine) -> Iterator[Session]:
    with Session(db_engine, expire_on_commit=False) as s:
        yield s


@pytest.fixture()
def client() -> Iterator[TestClient]:
    set_current_tenant(None)
    app = create_app()
    # The app's engine was created at import time bound to the test DB
    # because V2DTEX_USE_TEST_DB=1 was set before app import.
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def reset_db(db_engine) -> None:
    """Truncate all tenant-scoped + tenant tables for a clean slate."""
    with db_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', '', true)"))
        # Disable RLS for cleanup as table owner.
        conn.execute(
            text(
                """
                TRUNCATE
                    iam.authz_audit,
                    iam.principal_policy,
                    iam.role_policy,
                    iam.group_role,
                    iam.user_group,
                    iam.group,
                    -- iam.policy / iam.policy_version intentionally
                    --   excluded: the platform-scoped system policies
                    --   (tenant_id IS NULL) seeded by the migration
                    --   must survive resets. Tenant-scoped policies
                    --   cascade-delete via the core.tenant FK below.
                    integration.outbox_event,
                    audit.audit_log,
                    analytics.fact_maintenance,
                    analytics.fact_quality,
                    analytics.fact_production,
                    analytics.fact_sales,
                    analytics.dim_supplier,
                    analytics.dim_machine,
                    analytics.dim_plant,
                    analytics.dim_article,
                    analytics.dim_customer,
                    analytics.dim_date,
                    finance.bank_account,
                    finance.gst_tax_rate,
                    finance.journal_line,
                    finance.journal_entry,
                    finance.voucher_type,
                    finance.cost_centre,
                    finance.cost_category,
                    finance.gl_account,
                    hr.labor_booking,
                    hr.shift_assignment,
                    hr.qualification,
                    hr.skill,
                    hr.employee,
                    maintenance.part_usage,
                    maintenance.work_order,
                    maintenance.breakdown_event,
                    maintenance.maintenance_plan,
                    maintenance.asset,
                    workflow.workflow_task,
                    workflow.workflow_instance,
                    workflow.workflow_step,
                    workflow.workflow_def,
                    mes.capture_intent,
                    mes.capture_event,
                    mes.device_session,
                    mes.device,
                    ai.entity_link,
                    ai.intent,
                    ai.voice_transcript,
                    ai.voice_session,
                    ai.document_chunk,
                    ai.document_source,
                    costing.cost_variance,
                    costing.actual_cost_component,
                    costing.std_cost_component,
                    costing.cost_version,
                    quality.qc_checkpoint_chain_step,
                    quality.qc_checkpoint_chain,
                    quality.fabric_defect,
                    quality.fabric_defect_catalog,
                    quality.certificate,
                    quality.capa,
                    quality.non_conformance,
                    quality.inspection_result,
                    quality.inspection_lot,
                    quality.qc_parameter,
                    quality.qc_plan,
                    planning.demand_weight_policy,
                    planning.replan_request,
                    planning.psm_assignment,
                    planning.psm_job,
                    planning.psm_changeover_rule,
                    planning.psm_machine,
                    planning.psm_scenario,
                    planning.pcm_capacity,
                    planning.capacity_plan,
                    planning.material_plan,
                    planning.demand_bucket,
                    planning.forecast,
                    cutting.recut_request,
                    cutting.bundle,
                    cutting.cut_order,
                    cutting.marker_size,
                    cutting.marker,
                    production.subcontract_deviation,
                    production.subcontract_rate_card,
                    production.subcontract_job,
                    production.prod_output,
                    production.prod_material_issue,
                    production.prod_op_log,
                    production.production_operation,
                    production.production_order,
                    production.production_demand,
                    sales.customer_schedule_bucket,
                    sales.customer_schedule,
                    sales.claim,
                    sales.invoice_stub,
                    sales.shipment_line,
                    sales.shipment,
                    sales.release,
                    sales.sales_order_line,
                    sales.sales_order,
                    sales.quote,
                    sales.inquiry,
                    purchase.ap_invoice_stub,
                    purchase.grn_line,
                    purchase.grn,
                    purchase.po_line,
                    purchase.purchase_order,
                    purchase.rfq_line,
                    purchase.rfq,
                    purchase.requisition_line,
                    purchase.requisition,
                    inventory.scan_idempotency,
                    inventory.qr_label,
                    inventory.replenishment_suggestion,
                    inventory.valuation_layer_consumption,
                    inventory.valuation_layer,
                    inventory.bom_explosion_line,
                    inventory.bom_explosion_run,
                    inventory.reservation,
                    inventory.stock_adjustment_doc_line,
                    inventory.stock_adjustment_doc,
                    inventory.material_request_line,
                    inventory.material_request,
                    inventory.stock_count_line,
                    inventory.stock_count,
                    inventory.reorder_policy,
                    inventory.item_category,
                    inventory.traceability_link,
                    inventory.inventory_txn,
                    inventory.inventory_balance,
                    inventory.handling_unit,
                    inventory.lot,
                    inventory.location,
                    inventory.location_type,
                    inventory.hu_type,
                    master.material_supplier,
                    master.hsn_sac_code,
                    master.stock_group,
                    master.routing_template_step,
                    master.routing_template,
                    master.consumption_rule,
                    master.style_sku,
                    master.style_axis_value,
                    master.style_axis,
                    master.style,
                    master.style_secondary_key,
                    master.spec_version,
                    master.spec_sheet,
                    master.recipe_step,
                    master.recipe,
                    master.bom_line,
                    master.bom,
                    master.routing_operation,
                    master.routing,
                    master.customer_article_link,
                    master.product_attribute_value,
                    master.product_attribute,
                    master.product_variant,
                    master.product,
                    partner.customer,
                    partner.supplier,
                    partner.carrier,
                    partner.agent,
                    core.uom_conversion,
                    core.uom,
                    core.shift,
                    core.calendar_exception,
                    core.calendar,
                    core.machine,
                    core.work_center,
                    core.warehouse,
                    core.plant,
                    core.org_unit,
                    core.user_role,
                    core.user,
                    core.role,
                    core.tenant
                CASCADE
                """
            )
        )
        # Phase IAM-1 — TRUNCATE CASCADE wipes platform policies
        # (``tenant_id IS NULL``) too, but the kernel depends on the
        # system policies seeded by the migration. Re-seed them here
        # so every test sees a stable platform-scoped policy pool.
        _reseed_iam_system_policies(conn)


_IAM_SYSTEM_POLICY_DOCS = {
    "platform.super-admin": {
        "policy_type": "managed",
        "description": "Unrestricted access across every tenant and module.",
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {"Sid": "AllowAll", "Effect": "Allow",
                 "Action": "*", "Resource": "*"},
            ],
        },
    },
    "tenant.admin": {
        "policy_type": "managed",
        "description": "Full tenant-scoped admin with platform-action denial.",
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {"Sid": "AllowTenantManagement", "Effect": "Allow",
                 "Action": [
                    "admin:*", "finance:*", "inventory:*", "sales:*",
                    "master:*", "production:*", "planning:*",
                    "quality:*", "costing:*", "purchase:*",
                    "cutting:*", "hr:*", "maintenance:*",
                    "analytics:*", "aid:*", "mes:*",
                    "workflow:*", "ai:*",
                 ],
                 "Resource": "v2d:*:*:*:*/*"},
                {"Sid": "DenyImpersonationAndPlatformReach", "Effect": "Deny",
                 "Action": ["admin:session.impersonate", "platform:*"],
                 "Resource": "*"},
            ],
        },
    },
    "tenant.security-admin": {
        "policy_type": "managed",
        "description": "IAM administration within the tenant.",
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {"Sid": "AllowIAMAdmin", "Effect": "Allow",
                 "Action": [
                    "admin:user.*", "admin:group.*", "admin:role.*",
                    "admin:policy.*", "admin:audit.*",
                    "admin:device.*", "admin:service-account.*",
                 ],
                 "Resource": "v2d:admin:*:*:*/*"},
                {"Sid": "DenyImpersonation", "Effect": "Deny",
                 "Action": "admin:session.impersonate", "Resource": "*"},
            ],
        },
    },
    "tenant.auditor": {
        "policy_type": "managed",
        "description": "Read-only audit visibility.",
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {"Sid": "AllowAuditRead", "Effect": "Allow",
                 "Action": [
                    "admin:audit.read", "admin:audit.export",
                    "admin:user.read", "admin:user.list",
                    "admin:role.read", "admin:role.list",
                    "admin:policy.read", "admin:policy.list",
                 ],
                 "Resource": "v2d:admin:*:*:*/*"},
            ],
        },
    },
    "tenant.user": {
        "policy_type": "managed",
        "description": "Baseline self-read.",
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {"Sid": "AllowSelfRead", "Effect": "Allow",
                 "Action": ["admin:user.read"],
                 "Resource": "v2d:admin:*:*:user/*",
                 "Condition": {"StringEquals": {
                     "v2d:resource.ownerId": "${v2d:user.id}",
                 }}},
            ],
        },
    },
    "boundary.tenant-admin.standard": {
        "policy_type": "boundary",
        "description": "Tenant-admin permissions boundary.",
        "document": {
            "Version": "2026-01-01",
            "Statement": [
                {"Sid": "BoundaryAllowTenantScope", "Effect": "Allow",
                 "Action": [
                    "admin:*", "finance:*", "inventory:*", "sales:*",
                    "master:*", "production:*", "planning:*",
                    "quality:*", "costing:*", "purchase:*",
                    "cutting:*", "hr:*", "maintenance:*",
                    "analytics:*", "aid:*", "mes:*",
                    "workflow:*", "ai:*",
                 ],
                 "Resource": "v2d:*:*:*:*/*"},
            ],
        },
    },
}


def _reseed_iam_system_policies(conn) -> None:
    """Re-insert the platform-scoped system policies after a TRUNCATE.
    Mirrors the migration's seed loop; idempotent via ON CONFLICT."""
    import hashlib
    import json as _json

    for name, meta in _IAM_SYSTEM_POLICY_DOCS.items():
        pol_id = conn.execute(
            text(
                """
                INSERT INTO iam.policy
                    (id, tenant_id, name, description, policy_type, status,
                     is_system, created_at, updated_at)
                VALUES (gen_random_uuid(), NULL, :name, :desc, :ptype,
                        'active', TRUE, NOW(), NOW())
                ON CONFLICT (tenant_id, name) DO NOTHING
                RETURNING id
                """
            ),
            {"name": name, "desc": meta["description"], "ptype": meta["policy_type"]},
        ).scalar_one_or_none()
        if pol_id is None:
            pol_id = conn.execute(
                text("SELECT id FROM iam.policy WHERE tenant_id IS NULL "
                     "AND name = :name"),
                {"name": name},
            ).scalar_one()
        doc_json = _json.dumps(meta["document"], sort_keys=True)
        checksum = hashlib.sha256(doc_json.encode("utf-8")).hexdigest()[:32]
        ver_id = conn.execute(
            text(
                """
                INSERT INTO iam.policy_version
                    (id, policy_id, version_label, document_json,
                     checksum, published_at, created_at, updated_at)
                VALUES (gen_random_uuid(), :pid, 'v1', CAST(:doc AS JSON),
                        :sum, NOW(), NOW(), NOW())
                ON CONFLICT (policy_id, version_label) DO NOTHING
                RETURNING id
                """
            ),
            {"pid": pol_id, "doc": doc_json, "sum": checksum},
        ).scalar_one_or_none()
        if ver_id is not None:
            conn.execute(
                text("UPDATE iam.policy SET current_version_id = :vid "
                     "WHERE id = :pid"),
                {"vid": ver_id, "pid": pol_id},
            )
