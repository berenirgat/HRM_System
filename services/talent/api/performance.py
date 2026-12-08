"""API routes for 2.2.3 Performance & Goal Management."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.talent.api.dependencies import get_db, get_principal, require_roles
from services.talent.api.factory import performance_service
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import (
    CycleCreate,
    EvaluationCreate,
    FeedbackCreate,
    GoalCreate,
    GoalProgress,
)


router = APIRouter(prefix="/performance", tags=["2.2.3 Performance & Goal Management"])

HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)
SUPERVISORS = (Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.MANAGER)


@router.post("/cycles", status_code=status.HTTP_201_CREATED)
def create_cycle(
    payload: CycleCreate,
    request: Request,
    _: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return performance_service(request, db).create_cycle(payload)


@router.get("/cycles")
def list_cycles(
    request: Request,
    _: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return performance_service(request, db).list_cycles()


@router.post("/goals", status_code=status.HTTP_201_CREATED)
def create_goal(
    payload: GoalCreate,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return performance_service(request, db).create_goal(payload, principal)


@router.get("/goals")
def list_goals(
    request: Request,
    employee_id: str | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return performance_service(request, db).list_goals(employee_id, principal)


@router.patch("/goals/{goal_id}/progress")
def update_goal_progress(
    goal_id: str,
    payload: GoalProgress,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return performance_service(request, db).update_goal_progress(goal_id, payload, principal)


@router.post("/evaluations", status_code=status.HTTP_201_CREATED)
def create_evaluation(
    payload: EvaluationCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*SUPERVISORS)),
    db: Session = Depends(get_db),
) -> dict:
    return performance_service(request, db).create_evaluation(payload, principal)


@router.post("/evaluations/{evaluation_id}/complete")
def complete_evaluation(
    evaluation_id: str,
    request: Request,
    principal: Principal = Depends(require_roles(*SUPERVISORS)),
    db: Session = Depends(get_db),
) -> dict:
    """Finalizes the appraisal and publishes PerformanceEvaluationCompleted for Analytics."""
    return performance_service(request, db).complete_evaluation(evaluation_id, principal)


@router.get("/evaluations")
def list_evaluations(
    request: Request,
    employee_id: str | None = None,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return performance_service(request, db).list_evaluations(employee_id or principal.require_employee_id(), principal)


@router.post("/feedback", status_code=status.HTTP_201_CREATED)
def add_feedback(
    payload: FeedbackCreate,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return performance_service(request, db).add_feedback(payload, principal)
