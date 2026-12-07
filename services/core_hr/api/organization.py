"""API routes for 1.2.2 Organization & Position Management."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.core_hr.api.dependencies import get_current_user, get_db, require_roles
from services.core_hr.domain.org_service import OrganizationDomainService
from services.core_hr.domain.schemas import DepartmentCreate, JobPositionCreate


router = APIRouter(prefix="/org", tags=["1.2.2 Organization & Position Management"])


def _svc(request: Request, db: Session) -> OrganizationDomainService:
    return OrganizationDomainService(db=db, cache=request.app.state.cache, audit=request.app.state.audit)


@router.get("/departments")
def list_departments(
    request: Request,
    _: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).list_departments()


@router.post("/departments", status_code=status.HTTP_201_CREATED)
def create_department(
    payload: DepartmentCreate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).create_department(payload, actor_id=claims["sub"], actor_role=claims["role"])


@router.get("/positions")
def list_positions(
    request: Request,
    _: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).list_positions()


@router.post("/positions", status_code=status.HTTP_201_CREATED)
def create_position(
    payload: JobPositionCreate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).create_position(payload, actor_id=claims["sub"], actor_role=claims["role"])


@router.get("/tree")
def get_org_tree(
    request: Request,
    _: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).get_org_tree()

