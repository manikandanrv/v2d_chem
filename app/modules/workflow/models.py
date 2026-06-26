"""Phase 2a: Workflow & approvals.

Schema: workflow

Definitions are tenant-configured templates (``WorkflowDef`` + ordered
``WorkflowStep`` rows). Triggering an event (e.g. ``purchase.po.submit``)
spawns a ``WorkflowInstance`` that walks the steps in sequence, creating
``WorkflowTask`` rows for human approvers as it goes. Step ``condition``
JSON is a tiny predicate (``{path: value}`` or ``{path: {op: value}}``)
matched against the instance ``context``; failed conditions auto-skip.

Other modules' services consult ``service.is_approved`` to gate mutating
actions (e.g. shipment shipping above a value threshold) without taking a
hard dependency on the workflow module's tables.
"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.modules.core_.models import TenantMixin, TimestampMixin


DEF_STATES = ("ACTIVE", "INACTIVE")
STEP_KINDS = ("APPROVAL", "NOTIFICATION", "AUTO")
INSTANCE_STATES = ("RUNNING", "APPROVED", "REJECTED", "CANCELLED", "COMPLETED")
TASK_STATES = ("PENDING", "APPROVED", "REJECTED", "SKIPPED", "CANCELLED")


class WorkflowDef(Base, TenantMixin, TimestampMixin):
    __tablename__ = "workflow_def"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_workflow_def_code"),
        Index("ix_workflow_def_trigger", "tenant_id", "trigger_event"),
        {"schema": "workflow"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    target_entity: Mapped[str] = mapped_column(String(96), nullable=False)
    trigger_event: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*DEF_STATES, name="wf_def_status"), default="ACTIVE", nullable=False)
    description: Mapped[str | None] = mapped_column(String(400))


class WorkflowStep(Base, TenantMixin, TimestampMixin):
    __tablename__ = "workflow_step"
    __table_args__ = (
        UniqueConstraint("tenant_id", "workflow_def_id", "sequence", name="uq_workflow_step_seq"),
        Index("ix_workflow_step_def", "tenant_id", "workflow_def_id"),
        {"schema": "workflow"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workflow_def_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workflow.workflow_def.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(SAEnum(*STEP_KINDS, name="wf_step_kind"), nullable=False)
    assignee_role: Mapped[str | None] = mapped_column(String(64))
    assignee_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    condition: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class WorkflowInstance(Base, TenantMixin, TimestampMixin):
    __tablename__ = "workflow_instance"
    __table_args__ = (
        Index("ix_workflow_instance_target", "tenant_id", "target_entity", "target_entity_id"),
        Index("ix_workflow_instance_status", "tenant_id", "status"),
        {"schema": "workflow"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workflow_def_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workflow.workflow_def.id", ondelete="RESTRICT"), nullable=False
    )
    target_entity: Mapped[str] = mapped_column(String(96), nullable=False)
    target_entity_id: Mapped[str] = mapped_column(String(96), nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*INSTANCE_STATES, name="wf_instance_status"), default="RUNNING", nullable=False)
    started_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    current_step_seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    context: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class WorkflowTask(Base, TenantMixin, TimestampMixin):
    __tablename__ = "workflow_task"
    __table_args__ = (
        Index("ix_workflow_task_instance", "tenant_id", "workflow_instance_id"),
        Index("ix_workflow_task_assignee", "tenant_id", "assignee_user_id", "status"),
        Index("ix_workflow_task_role", "tenant_id", "assignee_role", "status"),
        {"schema": "workflow"},
    )

    id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid4)
    workflow_instance_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("workflow.workflow_instance.id", ondelete="CASCADE"),
        nullable=False,
    )
    workflow_step_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("workflow.workflow_step.id", ondelete="RESTRICT"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(SAEnum(*TASK_STATES, name="wf_task_status"), default="PENDING", nullable=False)
    assignee_role: Mapped[str | None] = mapped_column(String(64))
    assignee_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    decided_by_user_id: Mapped[UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("core.user.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comments: Mapped[str | None] = mapped_column(String(1000))
    created_at_ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
