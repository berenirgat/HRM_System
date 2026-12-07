"""API routes for 1.2.3 Time, Attendance & Leave Management."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.core_hr.api.dependencies import get_current_user, get_db, require_roles
from services.core_hr.domain.attendance_service import AttendanceDomainService
from services.core_hr.domain.employee_service import DomainError
from services.core_hr.domain.schemas import (
    AttendanceLogCreate,
    ClockInRequest,
    ClockOutRequest,
    FlexibleWorkUpdate,
    LeaveDecisionRequest,
    LeaveRequestCreate,
)
from services.core_hr.persistence.models import Employee, LeaveRequest


router = APIRouter(tags=["1.2.3 Time, Attendance & Leave Management"])


def _svc(request: Request, db: Session) -> AttendanceDomainService:
    return AttendanceDomainService(db=db, publisher=request.app.state.publisher, audit=request.app.state.audit)


def _assert_self_or_hr(claims: dict, employee_id: str) -> None:
    if claims["role"] in {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}:
        return
    if claims.get("employee_id") != employee_id:
        raise DomainError("Cannot act on behalf of another employee.", status_code=403)


@router.post("/attendance/clock-in", status_code=status.HTTP_201_CREATED)
def clock_in(
    payload: ClockInRequest,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _assert_self_or_hr(claims, payload.employee_id)
    return _svc(request, db).clock_in(payload)


@router.post("/attendance/clock-out")
def clock_out(
    payload: ClockOutRequest,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _assert_self_or_hr(claims, payload.employee_id)
    return _svc(request, db).clock_out(payload)


@router.post("/attendance/logs", status_code=status.HTTP_201_CREATED)
def log_attendance(
    payload: AttendanceLogCreate,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    return _svc(request, db).log_attendance(payload)


@router.get("/attendance")
def list_attendance(
    request: Request,
    employee_id: str | None = None,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    if claims["role"] in {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}:
        return _svc(request, db).list_attendance(employee_id)
    target_id = employee_id or claims.get("employee_id")
    if claims["role"] == Role.MANAGER.value and target_id and target_id != claims.get("employee_id"):
        emp = db.query(Employee).filter(Employee.id == target_id).first()
        if not emp or emp.manager_id != claims.get("employee_id"):
            raise DomainError("Access denied to non-report attendance.", status_code=403)
    elif target_id != claims.get("employee_id"):
        raise DomainError("Access denied to another employee's attendance.", status_code=403)
    return _svc(request, db).list_attendance(target_id)


@router.patch("/attendance/flexible-work/{employee_id}")
def update_flexible_work(
    employee_id: str,
    payload: FlexibleWorkUpdate,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _assert_self_or_hr(claims, employee_id)
    return _svc(request, db).update_flexible_work(employee_id, payload.work_arrangement)


@router.get("/leave/balances/{employee_id}")
def get_leave_balances(
    employee_id: str,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    _assert_self_or_hr(claims, employee_id)
    return _svc(request, db).get_leave_balances(employee_id)


@router.get("/leave/requests")
def list_leave_requests(
    request: Request,
    employee_id: str | None = None,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    if claims["role"] in {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}:
        return _svc(request, db).list_leave_requests(employee_id)
    if claims["role"] == Role.MANAGER.value and not employee_id:
        report_ids = {
            e.id for e in db.query(Employee).filter(Employee.manager_id == claims.get("employee_id")).all()
        }
        report_ids.add(claims.get("employee_id") or "")
        return [r for r in _svc(request, db).list_leave_requests() if r["employee_id"] in report_ids]
    target = employee_id or claims.get("employee_id")
    if target != claims.get("employee_id"):
        raise DomainError("Access denied.", status_code=403)
    return _svc(request, db).list_leave_requests(target)


@router.post("/leave/requests", status_code=status.HTTP_201_CREATED)
def submit_leave_request(
    payload: LeaveRequestCreate,
    request: Request,
    claims: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    emp_id = payload.employee_id or claims.get("employee_id")
    if not emp_id:
        raise DomainError("Missing employee_id.", status_code=400)
    _assert_self_or_hr(claims, emp_id)
    return _svc(request, db).submit_leave_request(emp_id, payload)


@router.post("/leave/requests/{request_id}/decision")
def decide_leave_request(
    request_id: str,
    payload: LeaveDecisionRequest,
    request: Request,
    claims: dict = Depends(require_roles(Role.HR_ADMIN, Role.MANAGER, Role.SYSTEM_ADMIN)),
    db: Session = Depends(get_db),
) -> dict:
    if claims["role"] == Role.MANAGER.value:
        lr = db.query(LeaveRequest).filter(LeaveRequest.id == request_id).first()
        emp = db.query(Employee).filter(Employee.id == lr.employee_id).first() if lr else None
        if not emp or emp.manager_id != claims.get("employee_id"):
            raise DomainError("Managers can only decide leave requests for direct reports.", status_code=403)
    return _svc(request, db).decide_leave_request(
        request_id,
        payload.decision,
        reviewer_id=claims["username"],
        reviewer_role=claims["role"],
    )

