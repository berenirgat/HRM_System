"""API routes for 1.2.4 Payroll & Benefits Administration."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.core_hr.api.dependencies import get_current_user, get_db, require_roles
from services.core_hr.domain.payroll_service import PayrollDomainService, execute_payroll_job
from services.core_hr.domain.schemas import BenefitEnrollRequest, PayrollRunCreate


router = APIRouter(prefix="/payroll", tags=["1.2.4 Payroll & Benefits Administration"])


def _svc(request: Request, db: Session) -> PayrollDomainService:
    return PayrollDomainService(
        db=db,
        publisher=request.app.state.publisher,
        audit=request.app.state.audit,
        bank_adapter=request.app.state.bank_adapter,
        sgk_adapter=request.app.state.sgk_adapter,
    )


@router.get("/benefits")
def list_benefits(
    request: Request,
    _: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).list_benefit_plans()


@router.post("/benefits/enroll", status_code=status.HTTP_201_CREATED)
def enroll_benefit(
    payload: BenefitEnrollRequest,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.PAYROLL_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).enroll_benefit(payload.employee_id, payload.benefit_plan_id)


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def start_payroll_run(
    payload: PayrollRunCreate,
    background_tasks: BackgroundTasks,
    request: Request,
    claims: dict = Depends(require_roles(Role.PAYROLL_ADMIN, Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    """PER-02/03: Queues batch payroll processing asynchronously and returns 202 Accepted."""
    queued = _svc(request, db).enqueue_payroll_run(
        period=payload.period,
        actor_id=claims["username"],
        actor_role=claims["role"],
    )
    background_tasks.add_task(
        execute_payroll_job,
        session_factory=request.app.state.session_factory,
        run_id=queued["run_id"],
        job_id=queued["job_id"],
        bonuses=payload.bonuses,
        publisher=request.app.state.publisher,
        bank_adapter=request.app.state.bank_adapter,
        sgk_adapter=request.app.state.sgk_adapter,
    )
    return queued


@router.get("/runs")
def list_payroll_runs(
    request: Request,
    _: dict = Depends(require_roles(Role.PAYROLL_ADMIN, Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return _svc(request, db).list_runs()


@router.get("/runs/{run_id}")
def get_payroll_run(
    run_id: str,
    request: Request,
    _: dict = Depends(require_roles(Role.PAYROLL_ADMIN, Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).get_run(run_id)


@router.get("/jobs/{job_id}")
def get_async_job(
    job_id: str,
    request: Request,
    _: dict = Depends(require_roles(Role.PAYROLL_ADMIN, Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).get_job(job_id)

