"""API routes for 1.2.1 Employee Information Management (HRIS) & DSAR."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.core_hr.api.dependencies import get_current_user, get_db, require_roles
from services.core_hr.domain.employee_service import DomainError, EmployeeDomainService
from services.core_hr.domain.schemas import (
    ContractCreate,
    DocumentCreate,
    EmployeeCreate,
    EmployeeUpdate,
    QualificationCreate,
)


router = APIRouter(prefix="/employees", tags=["1.2.1 Employee Information Management (HRIS)"])


def _svc(request: Request, db: Session) -> EmployeeDomainService:
    return EmployeeDomainService(
        db=db,
        publisher=request.app.state.publisher,
        audit=request.app.state.audit,
        cache=request.app.state.cache,
    )


@router.get("")
def list_employees(
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).list_employees(
        actor_role=claims["role"],
        actor_emp_id=claims.get("employee_id"),
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def create_employee(
    payload: EmployeeCreate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).create_employee(payload, actor_id=claims["sub"], actor_role=claims["role"])


@router.get("/{employee_id}")
def get_employee(
    employee_id: str,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).get_employee_detail(
        employee_id,
        actor_role=claims["role"],
        actor_emp_id=claims.get("employee_id"),
    )


@router.patch("/{employee_id}")
def update_employee(
    employee_id: str,
    payload: EmployeeUpdate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).update_employee(employee_id, payload, actor_id=claims["sub"], actor_role=claims["role"])


@router.post("/{employee_id}/contracts", status_code=status.HTTP_201_CREATED)
def add_contract(
    employee_id: str,
    payload: ContractCreate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).add_contract(employee_id, payload, actor_id=claims["sub"], actor_role=claims["role"])


@router.post("/{employee_id}/qualifications", status_code=status.HTTP_201_CREATED)
def add_qualification(
    employee_id: str,
    payload: QualificationCreate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).add_qualification(employee_id, payload)


@router.post("/{employee_id}/documents", status_code=status.HTTP_201_CREATED)
def add_document(
    employee_id: str,
    payload: DocumentCreate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).add_document(employee_id, payload, uploaded_by=claims["username"])


@router.get("/{employee_id}/dsar-export")
def export_dsar(
    employee_id: str,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    is_admin = claims["role"] in {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}
    if not is_admin and claims.get("employee_id") != employee_id:
        raise DomainError("Cannot export DSAR package for another employee.", status_code=403)
    return _svc(request, db).export_dsar(employee_id, actor_id=claims["sub"], actor_role=claims["role"])


@router.post("/{employee_id}/anonymize")
def anonymize_employee(
    employee_id: str,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).anonymize_employee(employee_id, actor_id=claims["sub"], actor_role=claims["role"])

