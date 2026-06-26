from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")


class WorkflowDefIn(_Base):
    code: str
    name: str
    target_entity: str
    trigger_event: str
    status: str = Field(default="ACTIVE", pattern=r"^(ACTIVE|INACTIVE)$")
    description: str | None = None


class WorkflowDefOut(WorkflowDefIn):
    id: UUID


class WorkflowStepIn(_Base):
    workflow_def_id: UUID
    sequence: int
    code: str
    name: str
    kind: str = Field(pattern=r"^(APPROVAL|NOTIFICATION|AUTO)$")
    assignee_role: str | None = None
    assignee_user_id: UUID | None = None
    condition: dict = {}
    is_required: bool = True


class WorkflowStepOut(WorkflowStepIn):
    id: UUID


class WorkflowInstanceOut(_Base):
    id: UUID
    workflow_def_id: UUID
    target_entity: str
    target_entity_id: str
    status: str
    started_by_user_id: UUID | None
    current_step_seq: int
    context: dict


class WorkflowTaskOut(_Base):
    id: UUID
    workflow_instance_id: UUID
    workflow_step_id: UUID
    sequence: int
    status: str
    assignee_role: str | None
    assignee_user_id: UUID | None
    decided_by_user_id: UUID | None
    comments: str | None


class StartWorkflowIn(_Base):
    trigger_event: str
    target_entity: str
    target_entity_id: str
    context: dict = {}


class StartWorkflowOut(BaseModel):
    instance_id: UUID
    status: str
    pending_task_ids: list[UUID]


class DecideTaskIn(_Base):
    decision: str = Field(pattern=r"^(APPROVED|REJECTED)$")
    comments: str | None = None


class DecideTaskOut(BaseModel):
    task_id: UUID
    instance_id: UUID
    instance_status: str
    next_pending_task_ids: list[UUID]
