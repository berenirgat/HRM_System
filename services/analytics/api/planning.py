"""3.2.2 Workforce Planning & Forecasting."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.analytics.api.dependencies import get_db, require_roles
from services.analytics.domain.forecast_service import ForecastService
from services.analytics.domain.principal import Principal
from services.analytics.domain.schemas import ForecastRequest, WorkforcePlanCreate


router = APIRouter(prefix="/workforce-planning", tags=["3.2.2 Workforce Planning & Forecasting"])

PLANNING_ROLES = (Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.PAYROLL_ADMIN, Role.MANAGER)


def _service(request: Request, db: Session) -> ForecastService:
    s = request.app.state
    return ForecastService(db=db, cache=s.cache, audit=s.audit, min_group_size=s.min_group_size)


@router.post("/forecast")
def forecast(
    payload: ForecastRequest,
    request: Request,
    principal: Principal = Depends(require_roles(*PLANNING_ROLES)),
    db: Session = Depends(get_db),
) -> dict:
    """Required vs. status-quo headcount, hiring plan, capacity and personnel cost for the next months.

    Send an empty body to continue the historical trend, or set business objectives to override assumptions.
    """
    return _service(request, db).forecast(principal, payload)


@router.post("/plans", status_code=status.HTTP_201_CREATED)
def save_plan(
    payload: WorkforcePlanCreate,
    request: Request,
    principal: Principal = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """Save a forecast as a named workforce plan (audited)."""
    return _service(request, db).save_plan(principal, payload)


@router.get("/plans")
def list_plans(
    request: Request,
    _: Principal = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.PAYROLL_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _service(request, db).list_plans()
