"""API routes for 1.2.5 Employee Self-Service (ESS)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.core_hr.api.dependencies import get_current_user, get_db, require_roles
from services.core_hr.domain.attendance_service import AttendanceDomainService
from services.core_hr.domain.employee_service import DomainError, EmployeeDomainService
from services.core_hr.domain.ess_service import EssDomainService
from services.core_hr.domain.schemas import DocumentCreate, EssProfilePatch, LeaveRequestCreate


router = APIRouter(prefix="/ess", tags=["1.2.5 Employee Self-Service (ESS)"])


def _svc(request: Request, db: Session) -> EssDomainService:
    emp_svc = EmployeeDomainService(
        db=db,
        publisher=request.app.state.publisher,
        audit=request.app.state.audit,
        cache=request.app.state.cache,
    )
    return EssDomainService(db=db, employee_service=emp_svc, audit=request.app.state.audit)


def _require_emp_id(claims: dict) -> str:
    emp_id = claims.get("employee_id")
    if not emp_id:
        raise DomainError("Authenticated user has no linked employee profile.", status_code=400)
    return emp_id


@router.get("/me")
def get_my_portal(
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).get_my_portal(_require_emp_id(claims))


@router.patch("/me")
def patch_my_profile(
    payload: EssProfilePatch,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).update_my_profile(
        _require_emp_id(claims),
        payload,
        actor_id=claims["sub"],
        actor_role=claims["role"],
    )


@router.get("/me/documents")
def get_my_documents(
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).get_my_documents(_require_emp_id(claims))


@router.post("/me/documents", status_code=status.HTTP_201_CREATED)
def upload_my_document(
    payload: DocumentCreate,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).add_my_document(_require_emp_id(claims), payload, actor_username=claims["username"])


@router.post("/me/leave-requests", status_code=status.HTTP_201_CREATED)
def submit_my_leave(
    payload: LeaveRequestCreate,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    emp_id = _require_emp_id(claims)
    att = AttendanceDomainService(db=db, publisher=request.app.state.publisher, audit=request.app.state.audit)
    return att.submit_leave_request(emp_id, payload)


@router.get("/team")
def get_manager_team(
    request: Request,
    claims: dict = Depends(require_roles(Role.MANAGER, Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).get_manager_team(_require_emp_id(claims))

