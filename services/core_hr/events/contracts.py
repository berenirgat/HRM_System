"""Typed event contract constants and builders aligned with Report Table 2."""

from __future__ import annotations

from platform_shared.event_bus import EventEnvelope


EVENT_EMPLOYEE_CREATED = "EmployeeCreated"
EVENT_EMPLOYEE_UPDATED = "EmployeeUpdated"
EVENT_CANDIDATE_HIRED = "CandidateHired"
EVENT_LEAVE_REQUEST_SUBMITTED = "LeaveRequestSubmitted"
EVENT_LEAVE_REQUEST_APPROVED = "LeaveRequestApproved"
EVENT_PAYROLL_COMPLETED = "PayrollProcessingCompleted"


def build_employee_created_event(
    *,
    employee_id: str,
    employee_number: str,
    department_id: str | None,
    position_id: str | None,
    work_arrangement: str,
    hire_date: str,
) -> EventEnvelope:
    # PRI-07/08: Data minimization - omit National ID, IBAN, phone, salary
    return EventEnvelope(
        event_type=EVENT_EMPLOYEE_CREATED,
        producer="core-hr-service",
        payload={
            "employee_id": employee_id,
            "employee_number": employee_number,
            "department_id": department_id,
            "position_id": position_id,
            "work_arrangement": work_arrangement,
            "hire_date": hire_date,
        },
    )


def build_employee_updated_event(
    *,
    employee_id: str,
    department_id: str | None,
    position_id: str | None,
    employment_status: str,
    work_arrangement: str,
) -> EventEnvelope:
    return EventEnvelope(
        event_type=EVENT_EMPLOYEE_UPDATED,
        producer="core-hr-service",
        payload={
            "employee_id": employee_id,
            "department_id": department_id,
            "position_id": position_id,
            "employment_status": employment_status,
            "work_arrangement": work_arrangement,
        },
    )


def build_leave_submitted_event(
    *,
    leave_request_id: str,
    employee_id: str,
    leave_type: str,
    start_date: str,
    end_date: str,
    days_requested: float,
) -> EventEnvelope:
    return EventEnvelope(
        event_type=EVENT_LEAVE_REQUEST_SUBMITTED,
        producer="core-hr-service",
        payload={
            "leave_request_id": leave_request_id,
            "employee_id": employee_id,
            "leave_type": leave_type,
            "start_date": start_date,
            "end_date": end_date,
            "days_requested": days_requested,
        },
    )


def build_payroll_completed_event(
    *,
    run_id: str,
    period: str,
    employee_count: int,
    total_gross: float,
    total_net: float,
    status: str,
) -> EventEnvelope:
    return EventEnvelope(
        event_type=EVENT_PAYROLL_COMPLETED,
        producer="core-hr-service",
        payload={
            "run_id": run_id,
            "period": period,
            "employee_count": employee_count,
            "total_gross": total_gross,
            "total_net": total_net,
            "status": status,
        },
    )

