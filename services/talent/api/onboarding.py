"""API routes for 2.2.2 Onboarding & Offboarding."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.talent.api.dependencies import get_db, require_roles
from services.talent.api.factory import onboarding_service
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import OffboardingCreate


router = APIRouter(prefix="/onboarding", tags=["2.2.2 Onboarding & Offboarding"])

HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)
CASE_VIEWERS = (Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.MANAGER, Role.PAYROLL_ADMIN)


@router.get("/cases")
def list_cases(
    request: Request,
    case_type: str | None = None,
    _: Principal = Depends(require_roles(*CASE_VIEWERS)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return onboarding_service(request, db).list_cases(case_type)


@router.get("/cases/{case_id}")
def get_case(
    case_id: str,
    request: Request,
    _: Principal = Depends(require_roles(*CASE_VIEWERS)),
    db: Session = Depends(get_db),
) -> dict:
    return onboarding_service(request, db).get_case(case_id)


@router.post("/offboarding", status_code=status.HTTP_201_CREATED)
def start_offboarding(
    payload: OffboardingCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return onboarding_service(request, db).start_offboarding(payload, principal)


@router.post("/tasks/{task_id}/complete")
def complete_task(
    task_id: str,
    request: Request,
    principal: Principal = Depends(require_roles(*CASE_VIEWERS)),
    db: Session = Depends(get_db),
) -> dict:
    return onboarding_service(request, db).complete_task(task_id, principal)
