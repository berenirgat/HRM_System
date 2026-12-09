"""3.2.5 Scenario Analysis & Decision Support."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.analytics.api.dependencies import get_db, require_roles
from services.analytics.domain.principal import Principal
from services.analytics.domain.scenario_service import ScenarioService
from services.analytics.domain.schemas import ScenarioCreate, ScenarioRequest


router = APIRouter(prefix="/scenarios", tags=["3.2.5 Scenario Analysis & Decision Support"])
HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)


class CompareRequest(BaseModel):
    scenario_ids: list[str] = Field(..., min_items=2, max_items=4)


def _service(request: Request, db: Session) -> ScenarioService:
    s = request.app.state
    return ScenarioService(db=db, cache=s.cache, audit=s.audit, min_group_size=s.min_group_size)


@router.get("/templates")
def templates(request: Request, _: Principal = Depends(require_roles(*HR)), db: Session = Depends(get_db)) -> list[dict]:
    """Ready-made scenarios (hiring freeze, growth, merger, pay equity, reduction) to start from."""
    return _service(request, db).templates()


@router.post("/simulate")
def simulate(
    payload: ScenarioRequest,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Run a what-if scenario and measure its business impact against carrying on as now."""
    return _service(request, db).run(principal, payload)


@router.post("", status_code=status.HTTP_201_CREATED)
def save(
    payload: ScenarioCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Save a scenario with its levers and current impact (audited)."""
    return _service(request, db).save(principal, payload)


@router.get("")
def list_saved(request: Request, principal: Principal = Depends(require_roles(*HR)), db: Session = Depends(get_db)) -> list[dict]:
    return _service(request, db).list_saved(principal)


@router.post("/compare")
def compare(
    payload: CompareRequest,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Re-run 2-4 saved scenarios on today's data and rank them."""
    return _service(request, db).compare(principal, payload.scenario_ids)


@router.get("/{scenario_id}")
def rerun(
    scenario_id: str,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """A saved scenario re-run on today's data, next to the impact it had when saved."""
    return _service(request, db).rerun(principal, scenario_id)
