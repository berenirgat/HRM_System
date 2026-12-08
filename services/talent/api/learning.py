"""API routes for 2.2.4 Learning & Development."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.talent.api.dependencies import get_db, get_principal, require_roles
from services.talent.api.factory import learning_service
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import (
    AssessmentCreate,
    CompetencyCreate,
    EnrollmentCompletion,
    EnrollmentCreate,
    ProgramCreate,
)


router = APIRouter(prefix="/learning", tags=["2.2.4 Learning & Development"])

HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)
SUPERVISORS = (Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.MANAGER)


@router.get("/competencies")
def list_competencies(request: Request, _: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict]:
    return learning_service(request, db).list_competencies()


@router.post("/competencies", status_code=status.HTTP_201_CREATED)
def create_competency(
    payload: CompetencyCreate,
    request: Request,
    _: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return learning_service(request, db).create_competency(payload)


@router.get("/programs")
def list_programs(request: Request, _: Principal = Depends(get_principal), db: Session = Depends(get_db)) -> list[dict]:
    return learning_service(request, db).list_programs()


@router.post("/programs", status_code=status.HTTP_201_CREATED)
def create_program(
    payload: ProgramCreate,
    request: Request,
    _: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return learning_service(request, db).create_program(payload)


@router.post("/assessments")
def assess_competency(
    payload: AssessmentCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*SUPERVISORS)),
    db: Session = Depends(get_db),
) -> dict:
    return learning_service(request, db).assess(payload, principal)


@router.get("/skill-gaps/{employee_id}")
def skill_gaps(
    employee_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return learning_service(request, db).skill_gaps(employee_id, principal)


@router.get("/recommendations/{employee_id}")
def recommendations(
    employee_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return learning_service(request, db).recommendations(employee_id, principal)


@router.post("/enrollments", status_code=status.HTTP_201_CREATED)
def enroll(
    payload: EnrollmentCreate,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return learning_service(request, db).enroll(payload, principal)


@router.get("/enrollments/{employee_id}")
def list_enrollments(
    employee_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return learning_service(request, db).list_enrollments(employee_id, principal)


@router.post("/enrollments/{enrollment_id}/complete")
def complete_enrollment(
    enrollment_id: str,
    payload: EnrollmentCompletion,
    request: Request,
    principal: Principal = Depends(require_roles(*SUPERVISORS)),
    db: Session = Depends(get_db),
) -> dict:
    return learning_service(request, db).complete_enrollment(enrollment_id, payload, principal)


@router.get("/certifications/{employee_id}")
def list_certifications(
    employee_id: str,
    request: Request,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return learning_service(request, db).list_certifications(employee_id, principal)
