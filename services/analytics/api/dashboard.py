"""3.2.1 HR Analytics Dashboard and the data sync that feeds it."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.analytics.api.dependencies import get_db, require_roles
from services.analytics.domain.dashboard_service import DashboardService
from services.analytics.domain.principal import Principal
from services.analytics.domain.sync_service import SyncService


router = APIRouter(tags=["3.2.1 HR Analytics Dashboard"])

DASHBOARD_ROLES = (Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.PAYROLL_ADMIN, Role.MANAGER)


def _dashboard(request: Request, db: Session) -> DashboardService:
    s = request.app.state
    return DashboardService(db=db, cache=s.cache, min_group_size=s.min_group_size)


@router.get("/dashboard")
def get_dashboard(
    request: Request,
    months: int = Query(12, description="Length of the analysis window in months (3-24)."),
    as_of: date | None = Query(None, description="Reference day; defaults to today."),
    department_id: str | None = Query(None, description="Limit to one department (HR and payroll)."),
    principal: Principal = Depends(require_roles(*DASHBOARD_ROLES)),
    db: Session = Depends(get_db),
) -> dict:
    """Headcount, turnover, absenteeism, recruitment, labour cost and productivity for the caller's scope."""
    return _dashboard(request, db).dashboard(principal, months=months, as_of=as_of, department_id=department_id)


@router.get("/dashboard/departments")
def list_departments(
    request: Request,
    _: Principal = Depends(require_roles(*DASHBOARD_ROLES)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _dashboard(request, db).departments()


@router.get("/dashboard/{metric}")
def get_metric(
    metric: str,
    request: Request,
    months: int = Query(12),
    as_of: date | None = Query(None),
    department_id: str | None = Query(None),
    principal: Principal = Depends(require_roles(*DASHBOARD_ROLES)),
    db: Session = Depends(get_db),
) -> dict:
    """A single indicator (headcount, turnover, absenteeism, recruitment, labor_costs, productivity)."""
    return _dashboard(request, db).dashboard(
        principal, months=months, as_of=as_of, department_id=department_id, metric=metric
    )


@router.post("/sync", status_code=status.HTTP_200_OK)
def sync_sources(
    request: Request,
    principal: Principal = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """Pull the live Core HR and Talent state into the analytics store (Uses View). Partial if a source is down."""
    s = request.app.state
    service = SyncService(db=db, audit=s.audit, core_hr=s.core_hr, talent=s.talent, on_change=s.invalidate_cache)
    return service.run(principal)
