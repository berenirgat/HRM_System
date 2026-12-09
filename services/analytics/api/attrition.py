"""3.2.3 Employee Retention & Attrition Prediction."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.analytics.api.dependencies import get_db, require_roles
from services.analytics.domain.attrition_service import AttritionService
from services.analytics.domain.principal import Principal


router = APIRouter(prefix="/attrition", tags=["3.2.3 Retention & Attrition Prediction"])
HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)


def _service(request: Request, db: Session) -> AttritionService:
    s = request.app.state
    return AttritionService(db=db, cache=s.cache, audit=s.audit, min_group_size=s.min_group_size)


@router.get("/summary")
def summary(
    request: Request,
    department_id: str | None = Query(None),
    as_of: date | None = Query(None),
    principal: Principal = Depends(require_roles(*HR, Role.MANAGER)),
    db: Session = Depends(get_db),
) -> dict:
    """Expected voluntary leavers, risk levels and main drivers (managers: own team, aggregated only)."""
    return _service(request, db).summary(principal, department_id=department_id, as_of=as_of)


@router.get("/risk")
def risk_list(
    request: Request,
    department_id: str | None = Query(None),
    risk_level: str | None = Query(None, pattern="^(HIGH|MEDIUM|LOW)$"),
    limit: int = Query(50, ge=1, le=500),
    as_of: date | None = Query(None),
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Individual risk scores with their top factors and retention actions (HR only, every view audited)."""
    return _service(request, db).risk_list(principal, department_id=department_id, risk_level=risk_level, limit=limit, as_of=as_of)


@router.get("/model")
def model_card(
    request: Request,
    _: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Model card: target, features, weights, out-of-time evaluation and the algorithm benchmark."""
    return _service(request, db).model_card()


@router.post("/model/train", status_code=status.HTTP_201_CREATED)
def retrain(
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Retrain on the current analytics store (e.g. after a sync); the new model replaces the active one."""
    service = _service(request, db)
    service.train(principal.username, principal.role)
    return service.model_card()
