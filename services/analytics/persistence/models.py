"""Analytics store for Module 3 (a small star schema of facts keyed by department and period).

Data minimization (PRI-07/08): only the attributes needed for workforce indicators are stored. There are no
names, e-mails, phone numbers, national IDs or IBANs; employees are referenced by their opaque system ID only.
Every fact carries a `source`:
  - SYNTHETIC_BASELINE: generated history standing in for the enterprise's migrated legacy records (Table 3),
    needed so trends, forecasts and the attrition model have enough data;
  - CORE_HR / TALENT: live records received through Table 2 events or the REST sync.
Indicators add the sources together, so a live record never replaces a baseline one.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, LargeBinary, String, Text, UniqueConstraint

from services.analytics.persistence.database import AnalyticsBase


SOURCE_BASELINE = "SYNTHETIC_BASELINE"
SOURCE_CORE_HR = "CORE_HR"
SOURCE_TALENT = "TALENT"


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class DepartmentDim(AnalyticsBase):
    __tablename__ = "department_dim"

    id = Column(String(36), primary_key=True)
    name = Column(String(120), nullable=False)
    updated_at = Column(DateTime, nullable=False, default=_utcnow)


class WorkforceFact(AnalyticsBase):
    """One row per employee: employment span and the attributes indicators are segmented by."""

    __tablename__ = "workforce_facts"

    employee_id = Column(String(36), primary_key=True)
    department_id = Column(String(36), nullable=True, index=True)
    position_id = Column(String(36), nullable=True)
    work_arrangement = Column(String(32), nullable=True)
    employment_status = Column(String(32), nullable=False, default="ACTIVE")
    hire_date = Column(String(10), nullable=False)
    termination_date = Column(String(10), nullable=True)
    termination_type = Column(String(16), nullable=True)  # VOLUNTARY / INVOLUNTARY / OTHER
    monthly_salary = Column(Float, nullable=True)
    source = Column(String(24), nullable=False, default=SOURCE_CORE_HR)
    updated_at = Column(DateTime, nullable=False, default=_utcnow)


class AttendanceMonthly(AnalyticsBase):
    """Attendance aggregated per department and month (individual days are never copied here)."""

    __tablename__ = "attendance_monthly"
    __table_args__ = (UniqueConstraint("department_id", "period", "source", name="uq_attendance_dept_period_src"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    department_id = Column(String(36), nullable=False, index=True)
    period = Column(String(7), nullable=False, index=True)  # YYYY-MM
    scheduled_days = Column(Float, nullable=False, default=0.0)
    absence_days = Column(Float, nullable=False, default=0.0)  # unplanned absence (sick, unpaid, unexcused)
    sick_days = Column(Float, nullable=False, default=0.0)
    hours_worked = Column(Float, nullable=False, default=0.0)
    overtime_hours = Column(Float, nullable=False, default=0.0)
    source = Column(String(24), nullable=False)


class PayrollPeriodFact(AnalyticsBase):
    __tablename__ = "payroll_period_facts"
    __table_args__ = (UniqueConstraint("period", "source", name="uq_payroll_period_src"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    period = Column(String(7), nullable=False, index=True)
    run_id = Column(String(36), nullable=True)
    employee_count = Column(Integer, nullable=False, default=0)
    total_gross = Column(Float, nullable=False, default=0.0)
    total_net = Column(Float, nullable=False, default=0.0)
    employer_contributions = Column(Float, nullable=False, default=0.0)
    employer_contributions_estimated = Column(Boolean, nullable=False, default=False)
    source = Column(String(24), nullable=False)
    updated_at = Column(DateTime, nullable=False, default=_utcnow)


class RecruitmentFact(AnalyticsBase):
    """One row per job requisition with funnel counts (no candidate identities)."""

    __tablename__ = "recruitment_facts"

    requisition_id = Column(String(36), primary_key=True)
    department_id = Column(String(36), nullable=True, index=True)
    status = Column(String(16), nullable=False, default="OPEN")
    opened_on = Column(String(10), nullable=False)
    filled_on = Column(String(10), nullable=True)
    headcount = Column(Integer, nullable=False, default=1)
    applications = Column(Integer, nullable=False, default=0)
    offers = Column(Integer, nullable=False, default=0)
    hires = Column(Integer, nullable=False, default=0)
    source = Column(String(24), nullable=False)
    updated_at = Column(DateTime, nullable=False, default=_utcnow)


class PerformanceFact(AnalyticsBase):
    __tablename__ = "performance_facts"

    evaluation_id = Column(String(36), primary_key=True)
    employee_id = Column(String(36), nullable=False, index=True)
    cycle_id = Column(String(36), nullable=True)
    overall_rating = Column(Float, nullable=False)
    completed_on = Column(String(10), nullable=False)
    source = Column(String(24), nullable=False)


class BusinessMetric(AnalyticsBase):
    """Business output per month (revenue), the denominator of productivity indicators."""

    __tablename__ = "business_metrics"

    period = Column(String(7), primary_key=True)
    revenue = Column(Float, nullable=False)
    source = Column(String(24), nullable=False, default=SOURCE_BASELINE)


class ProcessedEvent(AnalyticsBase):
    """Idempotency ledger for consumed events (REL-09)."""

    __tablename__ = "processed_events"

    event_id = Column(String(64), primary_key=True)
    event_type = Column(String(80), nullable=False)
    processed_at = Column(DateTime, nullable=False, default=_utcnow)


class SyncRun(AnalyticsBase):
    """History of REST synchronisations with Core HR and Talent (data freshness, REL-08)."""

    __tablename__ = "sync_runs"

    id = Column(String(36), primary_key=True, default=_uuid)
    started_at = Column(DateTime, nullable=False, default=_utcnow)
    finished_at = Column(DateTime, nullable=True)
    status = Column(String(16), nullable=False, default="RUNNING")  # COMPLETED / PARTIAL / FAILED
    triggered_by = Column(String(80), nullable=False)
    details_json = Column(Text, nullable=True)


class WorkforcePlan(AnalyticsBase):
    """A saved workforce forecast (3.2.2): the assumptions HR chose and the resulting plan summary."""

    __tablename__ = "workforce_plans"

    id = Column(String(36), primary_key=True, default=_uuid)
    name = Column(String(120), nullable=False)
    department_id = Column(String(36), nullable=True)
    horizon_months = Column(Integer, nullable=False)
    as_of = Column(String(10), nullable=False)
    assumptions_json = Column(Text, nullable=False)
    summary_json = Column(Text, nullable=False)
    created_by = Column(String(80), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class AttritionModelRecord(AnalyticsBase):
    """A trained attrition model (3.2.3) with its evaluation; only one is active at a time."""

    __tablename__ = "attrition_models"

    id = Column(String(36), primary_key=True, default=_uuid)
    trained_at = Column(DateTime, nullable=False, default=_utcnow)
    trained_by = Column(String(80), nullable=False)
    algorithm = Column(String(40), nullable=False)
    horizon_months = Column(Integer, nullable=False)
    training_rows = Column(Integer, nullable=False)
    positives = Column(Integer, nullable=False)
    base_rate = Column(Float, nullable=False)
    metrics_json = Column(Text, nullable=False)
    coefficients_json = Column(Text, nullable=False)
    model_blob = Column(LargeBinary, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)


# --------------------------------------------------------------------------- 3.2.4 Skills & Talent Intelligence
class CompetencyDim(AnalyticsBase):
    """Competency catalogue, mirrored from Talent (same IDs) plus baseline-only skills."""

    __tablename__ = "competency_dim"

    id = Column(String(36), primary_key=True)
    name = Column(String(120), nullable=False)
    category = Column(String(40), nullable=False, default="TECHNICAL")
    source = Column(String(24), nullable=False)


class RoleProfile(AnalyticsBase):
    """What a position requires: competency id -> minimum level (1-5)."""

    __tablename__ = "role_profiles"

    position_id = Column(String(64), primary_key=True)
    title = Column(String(120), nullable=False)
    department_id = Column(String(36), nullable=True)
    grade = Column(String(16), nullable=True)
    required_json = Column(Text, nullable=False, default="{}")
    # Employees with no position in their department are measured against the department's default role.
    department_default = Column(Boolean, nullable=False, default=False)
    source = Column(String(24), nullable=False)


class SkillLevel(AnalyticsBase):
    """One assessed competency of one employee (pseudonymous ID only)."""

    __tablename__ = "skill_levels"
    __table_args__ = (UniqueConstraint("employee_id", "competency_id", name="uq_skill_employee_competency"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(64), nullable=False, index=True)
    competency_id = Column(String(36), nullable=False)
    current_level = Column(Integer, nullable=False)
    target_level = Column(Integer, nullable=True)
    assessed_on = Column(String(10), nullable=True)
    source = Column(String(24), nullable=False)


class LearningProgramDim(AnalyticsBase):
    """Development programmes and the competencies they build (from Talent 2.2.4)."""

    __tablename__ = "learning_program_dim"

    id = Column(String(36), primary_key=True)
    title = Column(String(160), nullable=False)
    competency_ids_json = Column(Text, nullable=False, default="[]")
    duration_hours = Column(Float, nullable=False, default=8.0)
    source = Column(String(24), nullable=False)


class OpenRoleFact(AnalyticsBase):
    """An open requisition and the position it hires for: demand that internal candidates could fill."""

    __tablename__ = "open_roles"

    requisition_id = Column(String(64), primary_key=True)
    position_id = Column(String(64), nullable=True)
    department_id = Column(String(36), nullable=True)
    title = Column(String(160), nullable=True)
    status = Column(String(16), nullable=False, default="OPEN")
    source = Column(String(24), nullable=False)


class ScenarioRecord(AnalyticsBase):
    """A saved what-if scenario (3.2.5): its levers and the impact it had when saved."""

    __tablename__ = "scenarios"

    id = Column(String(36), primary_key=True, default=_uuid)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    request_json = Column(Text, nullable=False)
    impact_json = Column(Text, nullable=False)
    created_by = Column(String(80), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
