"""Domain service for 2.2.2 Onboarding & Offboarding (documentation, departmental coordination, access management)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from services.talent.domain.errors import DomainError
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import OffboardingCreate
from services.talent.integration.core_hr_client import CoreHrClient
from services.talent.persistence.models import OnboardingCase, OnboardingTask


SERVICE = "talent-service"

ONBOARDING_CHECKLIST = [
    ("Collect signed contract and personnel documents", "HR"),
    ("Provision accounts, email and system access", "IT"),
    ("Register employee in payroll and benefits", "FINANCE"),
    ("Assign workspace and equipment", "FACILITIES"),
    ("Hold orientation and agree a 30-60-90 day plan", "MANAGER"),
]

OFFBOARDING_CHECKLIST = [
    ("Record resignation or termination documents", "HR"),
    ("Plan knowledge transfer and hand over duties", "MANAGER"),
    ("Revoke system, email and building access", "IT"),
    ("Collect laptop, badge and other assets", "FACILITIES"),
    ("Settle final payroll and leave balance", "FINANCE"),
    ("Hold exit interview", "HR"),
]


def create_onboarding_case(
    db: Session,
    *,
    subject_name: str,
    application_id: str,
    target_date: str,
    case_type: str = "ONBOARDING",
    employee_id: str | None = None,
    reason: str | None = None,
) -> OnboardingCase:
    """Create a case with its default departmental checklist; the caller owns the transaction."""
    checklist = ONBOARDING_CHECKLIST if case_type == "ONBOARDING" else OFFBOARDING_CHECKLIST
    case = OnboardingCase(
        case_type=case_type,
        subject_name=subject_name,
        application_id=application_id or None,
        employee_id=employee_id,
        target_date=target_date,
        reason=reason,
    )
    db.add(case)
    db.flush()
    for seq, (title, owner) in enumerate(checklist, start=1):
        db.add(OnboardingTask(case_id=case.id, sequence=seq, title=title, owner_department=owner))
    return case


class OnboardingService:
    def __init__(self, db: Session, audit: AuditLogger, core_hr: CoreHrClient) -> None:
        self.db = db
        self.audit = audit
        self.core_hr = core_hr

    def serialize_case(self, case: OnboardingCase) -> dict[str, Any]:
        done = sum(1 for t in case.tasks if t.status == "DONE")
        return {
            "id": case.id,
            "case_type": case.case_type,
            "subject_name": case.subject_name,
            "employee_id": case.employee_id,
            "target_date": case.target_date,
            "reason": case.reason,
            "status": case.status,
            "progress": f"{done}/{len(case.tasks)}",
            "tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "owner_department": t.owner_department,
                    "status": t.status,
                    "completed_by": t.completed_by,
                }
                for t in case.tasks
            ],
        }

    def list_cases(self, case_type: str | None = None) -> list[dict[str, Any]]:
        query = self.db.query(OnboardingCase).order_by(OnboardingCase.created_at.desc())
        if case_type:
            query = query.filter(OnboardingCase.case_type == case_type)
        return [self.serialize_case(c) for c in query.all()]

    def get_case(self, case_id: str) -> dict[str, Any]:
        case = self.db.query(OnboardingCase).filter(OnboardingCase.id == case_id).first()
        if not case:
            raise DomainError("Onboarding case not found.", status_code=404)
        return self.serialize_case(case)

    def start_offboarding(self, payload: OffboardingCreate, principal: Principal) -> dict[str, Any]:
        employee = self.core_hr.get_employee(principal.token, payload.employee_id)
        name = f"{employee.get('first_name', '')} {employee.get('last_name', '')}".strip() or payload.employee_id
        existing = (
            self.db.query(OnboardingCase)
            .filter(
                OnboardingCase.employee_id == payload.employee_id,
                OnboardingCase.case_type == "OFFBOARDING",
                OnboardingCase.status == "OPEN",
            )
            .first()
        )
        if existing:
            raise DomainError("An offboarding case is already open for this employee.", status_code=409)
        case = create_onboarding_case(
            self.db,
            subject_name=name,
            application_id="",
            target_date=payload.last_working_date,
            case_type="OFFBOARDING",
            employee_id=payload.employee_id,
            reason=payload.reason,
        )
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="OFFBOARDING_STARTED",
            resource=f"employee:{payload.employee_id}",
            details={"case_id": case.id, "reason": payload.reason},
        )
        self.db.refresh(case)
        return self.serialize_case(case)

    def complete_task(self, task_id: str, principal: Principal) -> dict[str, Any]:
        task = self.db.query(OnboardingTask).filter(OnboardingTask.id == task_id).first()
        if not task:
            raise DomainError("Task not found.", status_code=404)
        if task.status == "DONE":
            raise DomainError("Task is already completed.", status_code=409)
        task.status = "DONE"
        task.completed_by = principal.username
        task.completed_at = datetime.now(timezone.utc)
        case = task.case
        self.db.flush()
        if all(t.status == "DONE" for t in case.tasks):
            case.status = "COMPLETED"
            case.completed_at = datetime.now(timezone.utc)
            self.audit.record(
                actor_id=principal.username,
                actor_role=principal.role,
                service=SERVICE,
                action=f"{case.case_type}_COMPLETED",
                resource=f"case:{case.id}",
            )
        self.db.commit()
        self.db.refresh(case)
        return self.serialize_case(case)
