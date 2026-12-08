"""API routes for 2.2.5 Career & Succession Planning."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.talent.api.dependencies import get_db, get_principal, require_roles
from services.talent.api.factory import career_service
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import (
    CareerPathCreate,
    MobilityCreate,
    MobilityDecision,
    PotentialAssessment,
    SuccessionPlanCreate,
    SuccessorCreate,
)


router = APIRouter(prefix="/career", tags=["2.2.5 Career & Succession Planning"])

HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)
SUPERVISORS = (Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.MANAGER)


@router.post("/talent-profiles/potential")
def assess_potential(
    payload: PotentialAssessment,
    request: Request,
    principal: Principal = Depends(require_roles(*SUPERVISORS)),
    db: Session = Depends(get_db),
) -> dict:
    return career_service(request, db).assess_potential(payload, principal)


@router.get("/high-potentials")
def list_high_potentials(
    request: Request,
    _: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return career_service(request, db).list_high_potentials()


@router.get("/paths")
def list_paths(request: Request, _: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict]:
    return career_service(request, db).list_paths()


@router.post("/paths", status_code=status.HTTP_201_CREATED)
def create_path(
    payload: CareerPathCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return career_service(request, db).create_path(payload, principal)


@router.get("/paths/{path_id}/readiness/{employee_id}")
def readiness(
    path_id: str,
    employee_id: str,
    request: Request,
    target_step: int = 1,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return career_service(request, db).readiness(path_id, employee_id, target_step, principal)


@router.post("/mobility", status_code=status.HTTP_201_CREATED)
def request_mobility(
    payload: MobilityCreate,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return career_service(request, db).request_mobility(payload, principal)


@router.get("/mobility")
def list_mobility(request: Request, principal: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict]:
    return career_service(request, db).list_mobility(principal)


@router.post("/mobility/{request_id}/decision")
def decide_mobility(
    request_id: str,
    payload: MobilityDecision,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return career_service(request, db).decide_mobility(request_id, payload, principal)


@router.post("/succession-plans", status_code=status.HTTP_201_CREATED)
def create_plan(
    payload: SuccessionPlanCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return career_service(request, db).create_plan(payload, principal)


@router.get("/succession-plans")
def list_plans(request: Request, _: Principal = Depends(require_roles(*HR)), db: Session = Depends(get_db)) -> list[dict]:
    return career_service(request, db).list_plans()


@router.post("/succession-plans/{plan_id}/successors", status_code=status.HTTP_201_CREATED)
def add_successor(
    plan_id: str,
    payload: SuccessorCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return career_service(request, db).add_successor(plan_id, payload, principal)
