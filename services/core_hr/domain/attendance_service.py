"""Domain service for 1.2.3 Time, Attendance, Flexible Work & Leave Management."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from services.core_hr.domain.employee_service import DomainError
from services.core_hr.domain.schemas import (
    AttendanceLogCreate,
    ClockInRequest,
    ClockOutRequest,
    LeaveRequestCreate,
)
from services.core_hr.events.contracts import build_leave_submitted_event
from services.core_hr.events.publisher import CoreHrEventPublisher
from services.core_hr.persistence.models import AttendanceRecord, Employee, LeaveBalance, LeaveRequest
from services.core_hr.persistence.repositories import CoreHrRepository


STANDARD_DAILY_HOURS = 8.0
VALID_WORK_MODES = {"ONSITE", "HYBRID", "REMOTE", "FLEX_HOURS"}


class AttendanceDomainService:
    def __init__(self, db: Session, publisher: CoreHrEventPublisher, audit: AuditLogger) -> None:
        self.db = db
        self.repo = CoreHrRepository(db)
        self.publisher = publisher
        self.audit = audit

    def clock_in(self, payload: ClockInRequest) -> dict[str, Any]:
        emp = self.repo.get_employee(payload.employee_id)
        if not emp:
            raise DomainError("Employee not found.", status_code=404)
        if payload.work_mode not in VALID_WORK_MODES:
            raise DomainError(f"Unsupported work mode: {payload.work_mode}", status_code=400)

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        open_rec = (
            self.db.query(AttendanceRecord)
            .filter(
                AttendanceRecord.employee_id == payload.employee_id,
                AttendanceRecord.work_date == today,
                AttendanceRecord.status == "OPEN",
            )
            .first()
        )
        if open_rec:
            raise DomainError("Employee already has an open clock-in for today.", status_code=409)

        rec = AttendanceRecord(
            employee_id=payload.employee_id,
            work_date=today,
            clock_in=datetime.now(timezone.utc).isoformat(),
            work_mode=payload.work_mode,
            status="OPEN",
            notes=payload.notes,
        )
        self.db.add(rec)
        self.db.commit()
        self.db.refresh(rec)
        return self._serialize_attendance(rec)

    def clock_out(self, payload: ClockOutRequest) -> dict[str, Any]:
        open_rec = (
            self.db.query(AttendanceRecord)
            .filter(AttendanceRecord.employee_id == payload.employee_id, AttendanceRecord.status == "OPEN")
            .order_by(AttendanceRecord.clock_in.desc())
            .first()
        )
        if not open_rec:
            raise DomainError("No open clock-in found for employee.", status_code=404)

        now = datetime.now(timezone.utc)
        open_rec.clock_out = now.isoformat()
        if payload.hours_override is not None:
            worked = round(payload.hours_override, 2)
        else:
            start_dt = datetime.fromisoformat(open_rec.clock_in)
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=timezone.utc)
            worked = round(max(0.25, (now - start_dt).total_seconds() / 3600.0), 2)

        open_rec.hours_worked = worked
        open_rec.overtime_hours = round(max(0.0, worked - STANDARD_DAILY_HOURS), 2)
        open_rec.status = "COMPLETED"
        self.db.commit()
        self.db.refresh(open_rec)
        return self._serialize_attendance(open_rec)

    def log_attendance(self, payload: AttendanceLogCreate) -> dict[str, Any]:
        if not self.repo.get_employee(payload.employee_id):
            raise DomainError("Employee not found.", status_code=404)
        overtime = round(max(0.0, payload.hours_worked - STANDARD_DAILY_HOURS), 2)
        rec = AttendanceRecord(
            employee_id=payload.employee_id,
            work_date=payload.work_date,
            clock_in=f"{payload.work_date}T09:00:00",
            clock_out=f"{payload.work_date}T17:00:00",
            hours_worked=round(payload.hours_worked, 2),
            overtime_hours=overtime,
            work_mode=payload.work_mode,
            status="COMPLETED",
            notes=payload.notes,
        )
        self.db.add(rec)
        self.db.commit()
        self.db.refresh(rec)
        return self._serialize_attendance(rec)

    def list_attendance(self, employee_id: str | None = None) -> list[dict[str, Any]]:
        q = self.db.query(AttendanceRecord)
        if employee_id:
            q = q.filter(AttendanceRecord.employee_id == employee_id)
        records = q.order_by(AttendanceRecord.work_date.desc()).all()
        return [self._serialize_attendance(r) for r in records]

    def update_flexible_work(self, employee_id: str, work_arrangement: str) -> dict[str, Any]:
        if work_arrangement not in VALID_WORK_MODES:
            raise DomainError("Invalid flexible work arrangement.", status_code=400)
        emp = self.repo.get_employee(employee_id)
        if not emp:
            raise DomainError("Employee not found.", status_code=404)
        emp.work_arrangement = work_arrangement
        emp.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        return {"employee_id": emp.id, "work_arrangement": emp.work_arrangement}

    def get_leave_balances(self, employee_id: str) -> list[dict[str, Any]]:
        if not self.repo.get_employee(employee_id):
            raise DomainError("Employee not found.", status_code=404)
        balances = self.db.query(LeaveBalance).filter(LeaveBalance.employee_id == employee_id).all()
        return [
            {
                "id": b.id,
                "employee_id": b.employee_id,
                "leave_type": b.leave_type,
                "year": b.year,
                "total_days": b.total_days,
                "used_days": b.used_days,
                "remaining_days": round(b.total_days - b.used_days, 2),
            }
            for b in balances
        ]

    def submit_leave_request(self, employee_id: str, payload: LeaveRequestCreate) -> dict[str, Any]:
        emp = self.repo.get_employee(employee_id)
        if not emp:
            raise DomainError("Employee not found.", status_code=404)

        if payload.leave_type != "UNPAID":
            bal = self.repo.get_leave_balance(employee_id, payload.leave_type)
            if not bal or (bal.total_days - bal.used_days) < payload.days_requested:
                raise DomainError("Insufficient leave balance for requested days.", status_code=400)

        lr = LeaveRequest(
            employee_id=employee_id,
            leave_type=payload.leave_type,
            start_date=payload.start_date,
            end_date=payload.end_date,
            days_requested=payload.days_requested,
            reason=payload.reason,
            status="PENDING",
        )
        self.db.add(lr)
        self.db.commit()
        self.db.refresh(lr)

        # Table 2: Core HR publishes LeaveRequestSubmitted -> AI & Workflow
        self.publisher.publish(
            build_leave_submitted_event(
                leave_request_id=lr.id,
                employee_id=lr.employee_id,
                leave_type=lr.leave_type,
                start_date=lr.start_date,
                end_date=lr.end_date,
                days_requested=lr.days_requested,
            )
        )
        return self._serialize_leave_request(lr)

    def decide_leave_request(
        self,
        request_id: str,
        decision: str,
        *,
        reviewer_id: str,
        reviewer_role: str,
    ) -> dict[str, Any]:
        if decision not in {"APPROVED", "REJECTED"}:
            raise DomainError("Decision must be APPROVED or REJECTED.", status_code=400)
        lr = self.db.query(LeaveRequest).filter(LeaveRequest.id == request_id).first()
        if not lr:
            raise DomainError("Leave request not found.", status_code=404)
        if lr.status != "PENDING":
            raise DomainError(f"Leave request already {lr.status}.", status_code=409)

        if decision == "APPROVED" and lr.leave_type != "UNPAID":
            bal = self.repo.get_leave_balance(lr.employee_id, lr.leave_type)
            if not bal or (bal.total_days - bal.used_days) < lr.days_requested:
                raise DomainError("Insufficient leave balance at approval time.", status_code=400)
            bal.used_days += lr.days_requested

        lr.status = decision
        lr.reviewed_by = reviewer_id
        lr.reviewed_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(lr)

        self.audit.record(
            actor_id=reviewer_id,
            actor_role=reviewer_role,
            service="core-hr-service",
            action=f"LEAVE_REQUEST_{decision}",
            resource=f"leave_request:{lr.id}",
            details={"employee_id": lr.employee_id, "days": lr.days_requested},
        )
        return self._serialize_leave_request(lr)

    def list_leave_requests(self, employee_id: str | None = None) -> list[dict[str, Any]]:
        q = self.db.query(LeaveRequest)
        if employee_id:
            q = q.filter(LeaveRequest.employee_id == employee_id)
        rows = q.order_by(LeaveRequest.created_at.desc()).all()
        return [self._serialize_leave_request(r) for r in rows]

    @staticmethod
    def _serialize_attendance(rec: AttendanceRecord) -> dict[str, Any]:
        return {
            "id": rec.id,
            "employee_id": rec.employee_id,
            "work_date": rec.work_date,
            "clock_in": rec.clock_in,
            "clock_out": rec.clock_out,
            "hours_worked": rec.hours_worked,
            "overtime_hours": rec.overtime_hours,
            "work_mode": rec.work_mode,
            "status": rec.status,
            "notes": rec.notes,
        }

    @staticmethod
    def _serialize_leave_request(lr: LeaveRequest) -> dict[str, Any]:
        return {
            "id": lr.id,
            "employee_id": lr.employee_id,
            "leave_type": lr.leave_type,
            "start_date": lr.start_date,
            "end_date": lr.end_date,
            "days_requested": lr.days_requested,
            "reason": lr.reason,
            "status": lr.status,
            "reviewed_by": lr.reviewed_by,
        }

