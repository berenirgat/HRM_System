"""Domain service for 1.2.5 Employee Self-Service (ESS) with strict PRI-02/03 data scoping."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.security import Role
from services.core_hr.domain.attendance_service import VALID_WORK_MODES
from services.core_hr.domain.employee_service import DomainError, EmployeeDomainService
from services.core_hr.domain.schemas import DocumentCreate, EssProfilePatch
from services.core_hr.persistence.models import Employee, LeaveBalance, LeaveRequest, Payslip, PersonnelDocument


class EssDomainService:
    def __init__(
        self,
        db: Session,
        employee_service: EmployeeDomainService,
        audit: AuditLogger,
    ) -> None:
        self.db = db
        self.employee_service = employee_service
        self.audit = audit

    def get_my_portal(self, employee_id: str) -> dict[str, Any]:
        profile = self.employee_service.get_employee_detail(
            employee_id,
            actor_role=Role.EMPLOYEE.value,
            actor_emp_id=employee_id,
        )
        balances = self.db.query(LeaveBalance).filter(LeaveBalance.employee_id == employee_id).all()
        leaves = (
            self.db.query(LeaveRequest)
            .filter(LeaveRequest.employee_id == employee_id)
            .order_by(LeaveRequest.created_at.desc())
            .all()
        )
        payslips = (
            self.db.query(Payslip)
            .filter(Payslip.employee_id == employee_id)
            .order_by(Payslip.period.desc())
            .all()
        )
        return {
            "profile": profile,
            "leave_balances": [
                {
                    "leave_type": b.leave_type,
                    "year": b.year,
                    "total_days": b.total_days,
                    "used_days": b.used_days,
                    "remaining_days": round(b.total_days - b.used_days, 2),
                }
                for b in balances
            ],
            "leave_requests": [
                {
                    "id": lr.id,
                    "leave_type": lr.leave_type,
                    "start_date": lr.start_date,
                    "end_date": lr.end_date,
                    "days_requested": lr.days_requested,
                    "status": lr.status,
                    "reason": lr.reason,
                }
                for lr in leaves
            ],
            "payslips": [
                {
                    "id": s.id,
                    "period": s.period,
                    "gross_salary": s.gross_salary,
                    "net_salary": s.net_salary,
                    "income_tax": s.income_tax,
                    "sgk_employee": s.sgk_employee,
                }
                for s in payslips
            ],
        }

    def update_my_profile(self, employee_id: str, patch: EssProfilePatch, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        emp = self.db.query(Employee).filter(Employee.id == employee_id).first()
        if not emp:
            raise DomainError("Employee record not found.", status_code=404)
        if patch.phone is not None:
            emp.phone = patch.phone
        if patch.emergency_contact is not None:
            emp.emergency_contact = patch.emergency_contact
        if patch.work_arrangement is not None:
            if patch.work_arrangement not in VALID_WORK_MODES:
                raise DomainError("Invalid work arrangement.", status_code=400)
            emp.work_arrangement = patch.work_arrangement
        emp.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="ESS_PROFILE_UPDATED",
            resource=f"employee:{employee_id}",
        )
        return self.employee_service.serialize_employee(emp, include_sensitive=True)

    def add_my_document(self, employee_id: str, payload: DocumentCreate, *, actor_username: str) -> dict[str, Any]:
        return self.employee_service.add_document(employee_id, payload, uploaded_by=actor_username)

    def get_my_documents(self, employee_id: str) -> list[dict[str, Any]]:
        docs = self.db.query(PersonnelDocument).filter(PersonnelDocument.employee_id == employee_id).all()
        return [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "title": d.title,
                "storage_ref": d.storage_ref,
                "uploaded_by": d.uploaded_by,
            }
            for d in docs
        ]

    def get_manager_team(self, manager_employee_id: str) -> list[dict[str, Any]]:
        """PRI-02/03: Managers see direct reports' operational info without salary/National ID/IBAN."""
        reports = (
            self.db.query(Employee)
            .filter(Employee.manager_id == manager_employee_id, Employee.employment_status != "ANONYMIZED")
            .all()
        )
        team: list[dict[str, Any]] = []
        for r in reports:
            base = self.employee_service.serialize_employee(r, include_sensitive=False)
            pending_leaves = (
                self.db.query(LeaveRequest)
                .filter(LeaveRequest.employee_id == r.id, LeaveRequest.status == "PENDING")
                .all()
            )
            base["pending_leave_requests"] = [
                {
                    "id": lr.id,
                    "leave_type": lr.leave_type,
                    "start_date": lr.start_date,
                    "end_date": lr.end_date,
                    "days_requested": lr.days_requested,
                    "reason": lr.reason,
                }
                for lr in pending_leaves
            ]
            team.append(base)
        return team

