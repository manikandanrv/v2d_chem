from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.deps import get_scoped_session
from app.modules.base import service as base_service
from app.modules.base.router import _crud_router  # full GET/POST/PATCH/DELETE factory
from app.modules.workflow import models as M
from app.modules.workflow import schemas as S
from app.modules.workflow import service


router = APIRouter(prefix="/api/v1/workflow")
router.include_router(_crud_router("/defs", "workflow.defs", M.WorkflowDef, S.WorkflowDefIn, S.WorkflowDefOut))
router.include_router(_crud_router("/steps", "workflow.steps", M.WorkflowStep, S.WorkflowStepIn, S.WorkflowStepOut))


@router.post("/start", response_model=S.StartWorkflowOut, tags=["workflow.instances"])
def start(body: S.StartWorkflowIn, scope=Depends(get_scoped_session)):
    db, principal = scope
    result = service.maybe_start_workflow(
        db,
        tenant_id=principal.tenant_id,
        trigger_event=body.trigger_event,
        target_entity=body.target_entity,
        target_entity_id=body.target_entity_id,
        context=body.context,
        started_by_user_id=principal.user_id,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="no active workflow_def matches this trigger")
    return result


@router.get(
    "/instances",
    response_model=list[S.WorkflowInstanceOut],
    tags=["workflow.instances"],
)
def list_instances(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.WorkflowInstance, tenant_id=principal.tenant_id, limit=2000)


@router.get(
    "/instances/{instance_id}",
    response_model=S.WorkflowInstanceOut,
    tags=["workflow.instances"],
)
def get_instance(instance_id: UUID, scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.get(db, M.WorkflowInstance, instance_id, tenant_id=principal.tenant_id)


@router.get(
    "/tasks",
    response_model=list[S.WorkflowTaskOut],
    tags=["workflow.tasks"],
)
def list_tasks(scope=Depends(get_scoped_session)):
    db, principal = scope
    return base_service.list_all(db, M.WorkflowTask, tenant_id=principal.tenant_id, limit=2000)


@router.get(
    "/tasks/pending",
    response_model=list[S.WorkflowTaskOut],
    tags=["workflow.tasks"],
)
def my_pending(scope=Depends(get_scoped_session)):
    db, principal = scope
    return service.list_pending_for_user(
        db, tenant_id=principal.tenant_id, user_id=principal.user_id, roles=principal.scopes
    )


@router.post(
    "/tasks/{task_id}/decide",
    response_model=S.DecideTaskOut,
    tags=["workflow.tasks"],
)
def decide(
    task_id: UUID,
    body: S.DecideTaskIn,
    scope=Depends(get_scoped_session),
):
    db, principal = scope
    try:
        return service.decide_task(
            db,
            tenant_id=principal.tenant_id,
            task_id=task_id,
            decision=body.decision,
            user_id=principal.user_id,
            comments=body.comments,
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e