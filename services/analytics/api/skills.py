"""3.2.4 Skills & Talent Intelligence."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.analytics.api.dependencies import get_db, require_roles
from services.analytics.domain.principal import Principal
from services.analytics.domain.skills_service import SkillsService


router = APIRouter(prefix="/skills", tags=["3.2.4 Skills & Talent Intelligence"])
HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)


def _service(request: Request, db: Session) -> SkillsService:
    s = request.app.state
    return SkillsService(db=db, cache=s.cache, audit=s.audit, min_group_size=s.min_group_size)


@router.get("/overview")
def overview(
    request: Request,
    department_id: str | None = Query(None),
    principal: Principal = Depends(require_roles(*HR, Role.MANAGER)),
    db: Session = Depends(get_db),
) -> dict:
    """Assessment coverage, organisational skill gaps, key-person risks, training priorities and the internal bench."""
    return _service(request, db).overview(principal, department_id)


@router.get("/roles")
def roles(
    request: Request,
    principal: Principal = Depends(require_roles(*HR, Role.MANAGER)),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Roles with their competency requirements and open requisitions."""
    return _service(request, db).roles(principal)


@router.get("/roles/{role_id}/matches")
def role_matches(
    role_id: str,
    request: Request,
    department_id: str | None = Query(None),
    limit: int = Query(20, ge=1, le=200),
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Internal candidates for a role, ranked by fit, with gaps and a development plan (HR only, audited)."""
    return _service(request, db).role_matches(principal, role_id, limit, department_id)


@router.get("/employees/{employee_id}")
def employee_profile(
    employee_id: str,
    request: Request,
    principal: Principal = Depends(require_roles(*HR, Role.MANAGER)),
    db: Session = Depends(get_db),
) -> dict:
    """One employee's skills against their role, development plan and career options (HR, or their manager; audited)."""
    return _service(request, db).employee_profile(principal, employee_id)
