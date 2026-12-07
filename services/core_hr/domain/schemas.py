"""API-first Pydantic schemas for Module 1: Core HR & Workforce Administration."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class EmployeeCreate(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    email: str
    phone: Optional[str] = None
    national_id: Optional[str] = None
    iban: Optional[str] = None
    emergency_contact: Optional[str] = None
    department_id: Optional[str] = None
    position_id: Optional[str] = None
    manager_id: Optional[str] = None
    work_arrangement: str = "HYBRID"
    hire_date: str
    contract_type: str = "FULL_TIME"
    base_salary: float = Field(..., gt=0)
    currency: str = "TRY"
    processing_purpose: str = "EMPLOYMENT_CONTRACT_AND_STATUTORY_HR"


class EmployeeUpdate(BaseModel):
    phone: Optional[str] = None
    emergency_contact: Optional[str] = None
    department_id: Optional[str] = None
    position_id: Optional[str] = None
    manager_id: Optional[str] = None
    employment_status: Optional[str] = None
    work_arrangement: Optional[str] = None
    iban: Optional[str] = None
    change_reason: str = "Profile or assignment update"


class ContractCreate(BaseModel):
    contract_type: str = "FULL_TIME"
    start_date: str
    end_date: Optional[str] = None
    base_salary: float = Field(..., gt=0)
    currency: str = "TRY"
    weekly_hours: float = 40.0


class QualificationCreate(BaseModel):
    category: str = Field(..., description="DEGREE, CERTIFICATION, or SKILL")
    title: str
    institution: Optional[str] = None
    obtained_date: Optional[str] = None
    expiry_date: Optional[str] = None


class DocumentCreate(BaseModel):
    doc_type: str
    title: str
    storage_ref: str


class DepartmentCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=32)
    name: str = Field(..., min_length=2, max_length=120)
    parent_department_id: Optional[str] = None
    cost_center: str = "CC-100"
    manager_employee_id: Optional[str] = None


class JobPositionCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=32)
    title: str = Field(..., min_length=2, max_length=120)
    department_id: str
    grade: str = "L3"
    headcount_limit: int = Field(..., ge=1)


class ClockInRequest(BaseModel):
    employee_id: str
    work_mode: str = "HYBRID"
    notes: Optional[str] = None


class ClockOutRequest(BaseModel):
    employee_id: str
    hours_override: Optional[float] = Field(default=None, ge=0.0, le=24.0)


class AttendanceLogCreate(BaseModel):
    employee_id: str
    work_date: str
    hours_worked: float = Field(..., gt=0.0, le=24.0)
    work_mode: str = "HYBRID"
    notes: Optional[str] = None


class LeaveRequestCreate(BaseModel):
    employee_id: Optional[str] = None
    leave_type: str = "ANNUAL"
    start_date: str
    end_date: str
    days_requested: float = Field(..., gt=0.0)
    reason: Optional[str] = None


class LeaveDecisionRequest(BaseModel):
    decision: str = Field(..., description="APPROVED or REJECTED")


class FlexibleWorkUpdate(BaseModel):
    work_arrangement: str = Field(..., description="ONSITE, HYBRID, REMOTE, or FLEX_HOURS")


class BenefitEnrollRequest(BaseModel):
    employee_id: str
    benefit_plan_id: str


class PayrollRunCreate(BaseModel):
    period: str = Field(..., pattern=r"^\d{4}-\d{2}$")
    bonuses: dict[str, float] = Field(default_factory=dict)


class EssProfilePatch(BaseModel):
    phone: Optional[str] = None
    emergency_contact: Optional[str] = None
    work_arrangement: Optional[str] = None

