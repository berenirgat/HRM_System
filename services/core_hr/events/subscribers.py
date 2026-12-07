"""Core HR Event Bus subscribers for CandidateHired and LeaveRequestApproved (Table 2, REL-09)."""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from sqlalchemy.orm import sessionmaker

from platform_shared.event_bus import EventBus, EventEnvelope
from platform_shared.logging_utils import get_logger, log_event
from platform_shared.security import encrypt_field
from services.core_hr.events.contracts import (
    EVENT_CANDIDATE_HIRED,
    EVENT_LEAVE_REQUEST_APPROVED,
)
from services.core_hr.persistence.models import (
    Department,
    Employee,
    EmploymentContract,
    JobHistoryRecord,
    JobPosition,
    LeaveBalance,
    LeaveRequest,
    ProcessedEvent,
)


logger = get_logger("core-hr-subscribers")


class CoreHrEventSubscribers:
    """Consumes upstream Talent and AI & Workflow events with DB-backed idempotency (REL-09)."""

    CONSUMER_NAME = "core-hr-service"

    def __init__(self, session_factory: sessionmaker) -> None:
        self.session_factory = session_factory

    def register(self, bus: EventBus) -> None:
        bus.subscribe(EVENT_CANDIDATE_HIRED, f"{self.CONSUMER_NAME}:candidate_hired", self.on_candidate_hired)
        bus.subscribe(EVENT_LEAVE_REQUEST_APPROVED, f"{self.CONSUMER_NAME}:leave_approved", self.on_leave_request_approved)

    def _already_processed(self, db, event_id: str) -> bool:
        return db.query(ProcessedEvent).filter(ProcessedEvent.event_id == event_id).first() is not None

    def _mark_processed(self, db, event: EventEnvelope) -> None:
        db.add(
            ProcessedEvent(
                event_id=event.event_id,
                event_type=event.event_type,
                consumer_name=self.CONSUMER_NAME,
            )
        )

    def on_candidate_hired(self, event: EventEnvelope) -> None:
        """Create an Employee + Contract + LeaveBalance when Talent emits CandidateHired."""
        with self.session_factory() as db:
            if self._already_processed(db, event.event_id):
                log_event(logger, logging.INFO, "Duplicate CandidateHired event skipped", event_id=event.event_id)
                return

            p = event.payload
            existing = db.query(Employee).filter(Employee.email == p["email"]).first()
            if existing is None:
                count = db.query(Employee).count()
                emp = Employee(
                    employee_number=p.get("employee_number") or f"NX-{1001 + count}",
                    first_name=p["first_name"],
                    last_name=p["last_name"],
                    email=p["email"],
                    phone=p.get("phone"),
                    national_id_enc=encrypt_field(p.get("national_id")) if p.get("national_id") else None,
                    iban_enc=encrypt_field(p.get("iban")) if p.get("iban") else None,
                    department_id=p.get("department_id"),
                    position_id=p.get("position_id"),
                    manager_id=p.get("manager_id"),
                    work_arrangement=p.get("work_arrangement", "HYBRID"),
                    hire_date=p.get("hire_date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                )
                db.add(emp)
                db.flush()

                db.add(
                    EmploymentContract(
                        employee_id=emp.id,
                        contract_type=p.get("contract_type", "FULL_TIME"),
                        start_date=emp.hire_date,
                        base_salary=float(p.get("base_salary", 70000.0)),
                        currency="TRY",
                        weekly_hours=40.0,
                    )
                )
                dept = db.query(Department).filter(Department.id == emp.department_id).first() if emp.department_id else None
                pos = db.query(JobPosition).filter(JobPosition.id == emp.position_id).first() if emp.position_id else None
                db.add(
                    JobHistoryRecord(
                        employee_id=emp.id,
                        department_name=dept.name if dept else "Unassigned",
                        position_title=pos.title if pos else "New Hire",
                        change_reason="Hired via CandidateHired event",
                        effective_date=emp.hire_date,
                    )
                )
                db.add(LeaveBalance(employee_id=emp.id, leave_type="ANNUAL", year=2026, total_days=14.0, used_days=0.0))
                db.add(LeaveBalance(employee_id=emp.id, leave_type="SICK", year=2026, total_days=10.0, used_days=0.0))

            self._mark_processed(db, event)
            db.commit()
            log_event(logger, logging.INFO, "Processed CandidateHired event", event_id=event.event_id, email=p.get("email"))

    def on_leave_request_approved(self, event: EventEnvelope) -> None:
        """Update LeaveRequest to APPROVED and deduct LeaveBalance when AI & Workflow emits LeaveRequestApproved."""
        with self.session_factory() as db:
            if self._already_processed(db, event.event_id):
                log_event(logger, logging.INFO, "Duplicate LeaveRequestApproved event skipped", event_id=event.event_id)
                return

            p = event.payload
            lr = db.query(LeaveRequest).filter(LeaveRequest.id == p["leave_request_id"]).first()
            if lr and lr.status != "APPROVED":
                lr.status = "APPROVED"
                lr.reviewed_by = p.get("approved_by", "ai-workflow-service")
                lr.reviewed_at = datetime.now(timezone.utc)
                bal = (
                    db.query(LeaveBalance)
                    .filter(
                        LeaveBalance.employee_id == lr.employee_id,
                        LeaveBalance.leave_type == lr.leave_type,
                    )
                    .first()
                )
                if bal:
                    bal.used_days += lr.days_requested

            self._mark_processed(db, event)
            db.commit()
            log_event(
                logger,
                logging.INFO,
                "Processed LeaveRequestApproved event",
                event_id=event.event_id,
                leave_request_id=p.get("leave_request_id"),
            )

