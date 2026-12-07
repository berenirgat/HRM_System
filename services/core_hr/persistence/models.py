"""SQLAlchemy ORM models for Module 1 (Core HR & Workforce Administration)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from services.core_hr.persistence.database import CoreHrBase


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Department(CoreHrBase):
    __tablename__ = "departments"

    id = Column(String(36), primary_key=True, default=_uuid)
    code = Column(String(32), unique=True, nullable=False, index=True)
    name = Column(String(120), nullable=False)
    parent_department_id = Column(String(36), ForeignKey("departments.id"), nullable=True)
    cost_center = Column(String(40), nullable=False, default="CC-100")
    manager_employee_id = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    positions = relationship("JobPosition", back_populates="department")


class JobPosition(CoreHrBase):
    __tablename__ = "job_positions"

    id = Column(String(36), primary_key=True, default=_uuid)
    code = Column(String(32), unique=True, nullable=False, index=True)
    title = Column(String(120), nullable=False)
    department_id = Column(String(36), ForeignKey("departments.id"), nullable=False, index=True)
    grade = Column(String(24), nullable=False, default="L3")
    headcount_limit = Column(Integer, nullable=False, default=5)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    department = relationship("Department", back_populates="positions")


class Employee(CoreHrBase):
    __tablename__ = "employees"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_number = Column(String(32), unique=True, nullable=False, index=True)
    first_name = Column(String(80), nullable=False)
    last_name = Column(String(80), nullable=False)
    email = Column(String(160), unique=True, nullable=False, index=True)
    phone = Column(String(40), nullable=True)
    # SEC-05/06: Stored AES-256-CTR + HMAC-SHA256 encrypted at rest
    national_id_enc = Column(String(512), nullable=True)
    iban_enc = Column(String(512), nullable=True)
    emergency_contact = Column(String(160), nullable=True)
    department_id = Column(String(36), ForeignKey("departments.id"), nullable=True, index=True)
    position_id = Column(String(36), ForeignKey("job_positions.id"), nullable=True, index=True)
    manager_id = Column(String(36), ForeignKey("employees.id"), nullable=True, index=True)
    employment_status = Column(String(32), nullable=False, default="ACTIVE")
    work_arrangement = Column(String(32), nullable=False, default="HYBRID")
    hire_date = Column(String(20), nullable=False)
    # PRI-01 & PRI-04/05 compliance metadata
    processing_purpose = Column(String(160), nullable=False, default="EMPLOYMENT_CONTRACT_AND_STATUTORY_HR")
    retention_until = Column(String(20), nullable=True)
    is_anonymized = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow)


class EmploymentContract(CoreHrBase):
    __tablename__ = "employment_contracts"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    contract_type = Column(String(32), nullable=False, default="FULL_TIME")
    start_date = Column(String(20), nullable=False)
    end_date = Column(String(20), nullable=True)
    base_salary = Column(Float, nullable=False)
    currency = Column(String(8), nullable=False, default="TRY")
    weekly_hours = Column(Float, nullable=False, default=40.0)
    status = Column(String(24), nullable=False, default="ACTIVE")
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class JobHistoryRecord(CoreHrBase):
    __tablename__ = "job_history"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    department_name = Column(String(120), nullable=False)
    position_title = Column(String(120), nullable=False)
    change_reason = Column(String(160), nullable=False)
    effective_date = Column(String(20), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class Qualification(CoreHrBase):
    __tablename__ = "qualifications"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    category = Column(String(32), nullable=False)  # DEGREE, CERTIFICATION, SKILL
    title = Column(String(160), nullable=False)
    institution = Column(String(160), nullable=True)
    obtained_date = Column(String(20), nullable=True)
    expiry_date = Column(String(20), nullable=True)


class PersonnelDocument(CoreHrBase):
    __tablename__ = "personnel_documents"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    doc_type = Column(String(40), nullable=False)
    title = Column(String(160), nullable=False)
    storage_ref = Column(String(256), nullable=False)
    uploaded_by = Column(String(80), nullable=False)
    uploaded_at = Column(DateTime, nullable=False, default=_utcnow)


class AttendanceRecord(CoreHrBase):
    __tablename__ = "attendance_records"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    work_date = Column(String(20), nullable=False, index=True)
    clock_in = Column(String(32), nullable=False)
    clock_out = Column(String(32), nullable=True)
    hours_worked = Column(Float, nullable=False, default=0.0)
    overtime_hours = Column(Float, nullable=False, default=0.0)
    work_mode = Column(String(32), nullable=False, default="HYBRID")
    status = Column(String(24), nullable=False, default="OPEN")
    notes = Column(String(256), nullable=True)


class LeaveBalance(CoreHrBase):
    __tablename__ = "leave_balances"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    leave_type = Column(String(32), nullable=False)
    year = Column(Integer, nullable=False, default=2026)
    total_days = Column(Float, nullable=False, default=14.0)
    used_days = Column(Float, nullable=False, default=0.0)


class LeaveRequest(CoreHrBase):
    __tablename__ = "leave_requests"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    leave_type = Column(String(32), nullable=False)
    start_date = Column(String(20), nullable=False)
    end_date = Column(String(20), nullable=False)
    days_requested = Column(Float, nullable=False)
    reason = Column(String(256), nullable=True)
    status = Column(String(24), nullable=False, default="PENDING")
    reviewed_by = Column(String(80), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class BenefitPlan(CoreHrBase):
    __tablename__ = "benefit_plans"

    id = Column(String(36), primary_key=True, default=_uuid)
    code = Column(String(32), unique=True, nullable=False)
    name = Column(String(120), nullable=False)
    category = Column(String(40), nullable=False)
    monthly_employer_contribution = Column(Float, nullable=False, default=0.0)
    monthly_employee_deduction = Column(Float, nullable=False, default=0.0)
    is_active = Column(Boolean, nullable=False, default=True)


class EmployeeBenefit(CoreHrBase):
    __tablename__ = "employee_benefits"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    benefit_plan_id = Column(String(36), ForeignKey("benefit_plans.id"), nullable=False)
    status = Column(String(24), nullable=False, default="ACTIVE")
    enrolled_at = Column(DateTime, nullable=False, default=_utcnow)


class PayrollRun(CoreHrBase):
    __tablename__ = "payroll_runs"

    id = Column(String(36), primary_key=True, default=_uuid)
    period = Column(String(16), nullable=False, index=True)  # e.g. 2026-12
    status = Column(String(48), nullable=False, default="QUEUED")
    total_gross = Column(Float, nullable=False, default=0.0)
    total_net = Column(Float, nullable=False, default=0.0)
    total_tax = Column(Float, nullable=False, default=0.0)
    total_sgk_employer = Column(Float, nullable=False, default=0.0)
    employee_count = Column(Integer, nullable=False, default=0)
    bank_ref = Column(String(64), nullable=True)
    sgk_ref = Column(String(64), nullable=True)
    warning_message = Column(Text, nullable=True)
    created_by = Column(String(80), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    completed_at = Column(DateTime, nullable=True)


class Payslip(CoreHrBase):
    __tablename__ = "payslips"

    id = Column(String(36), primary_key=True, default=_uuid)
    payroll_run_id = Column(String(36), ForeignKey("payroll_runs.id"), nullable=False, index=True)
    employee_id = Column(String(36), ForeignKey("employees.id"), nullable=False, index=True)
    period = Column(String(16), nullable=False, index=True)
    base_salary = Column(Float, nullable=False)
    overtime_pay = Column(Float, nullable=False, default=0.0)
    bonus = Column(Float, nullable=False, default=0.0)
    benefit_allowance = Column(Float, nullable=False, default=0.0)
    gross_salary = Column(Float, nullable=False)
    sgk_employee = Column(Float, nullable=False)
    unemployment_employee = Column(Float, nullable=False)
    income_tax = Column(Float, nullable=False)
    stamp_tax = Column(Float, nullable=False)
    benefit_deduction = Column(Float, nullable=False, default=0.0)
    net_salary = Column(Float, nullable=False)
    sgk_employer = Column(Float, nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class AsyncJob(CoreHrBase):
    __tablename__ = "async_jobs"

    id = Column(String(36), primary_key=True, default=_uuid)
    job_type = Column(String(48), nullable=False)
    resource_id = Column(String(36), nullable=False)
    status = Column(String(24), nullable=False, default="QUEUED")
    result_json = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow)


class ProcessedEvent(CoreHrBase):
    """Idempotency ledger for consumed events (REL-09)."""

    __tablename__ = "processed_events"

    event_id = Column(String(64), primary_key=True)
    event_type = Column(String(80), nullable=False)
    consumer_name = Column(String(80), nullable=False)
    processed_at = Column(DateTime, nullable=False, default=_utcnow)

