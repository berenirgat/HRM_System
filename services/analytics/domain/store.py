"""Loads the analytics facts for one scope (whole organisation or one department) in a single place."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from services.analytics.persistence.models import (
    AttendanceMonthly,
    BusinessMetric,
    DepartmentDim,
    PayrollPeriodFact,
    PerformanceFact,
    RecruitmentFact,
    WorkforceFact,
)


@dataclass
class ScopeData:
    department_id: str | None
    names: dict[str, str]
    facts: list[Any]
    attendance: list[Any]
    requisitions: list[Any]
    ratings: list[Any]
    payroll: list[Any] | None  # organisation-level only
    revenue: list[Any] | None  # organisation-level only

    @property
    def is_organisation(self) -> bool:
        return self.department_id is None


def load_scope(db: Session, department_id: str | None, periods: list[str] | None = None) -> ScopeData:
    """`periods` limits the monthly tables (attendance, payroll, revenue); None loads all history."""
    workforce = db.query(WorkforceFact)
    attendance = db.query(AttendanceMonthly)
    requisitions = db.query(RecruitmentFact)
    payroll = db.query(PayrollPeriodFact)
    revenue = db.query(BusinessMetric)
    if periods is not None:
        attendance = attendance.filter(AttendanceMonthly.period.in_(periods))
        payroll = payroll.filter(PayrollPeriodFact.period.in_(periods))
        revenue = revenue.filter(BusinessMetric.period.in_(periods))
    if department_id:
        workforce = workforce.filter(WorkforceFact.department_id == department_id)
        attendance = attendance.filter(AttendanceMonthly.department_id == department_id)
        requisitions = requisitions.filter(RecruitmentFact.department_id == department_id)
    facts = workforce.all()
    employee_ids = {f.employee_id for f in facts}
    org = department_id is None
    return ScopeData(
        department_id=department_id,
        names={d.id: d.name for d in db.query(DepartmentDim)},
        facts=facts,
        attendance=attendance.all(),
        requisitions=requisitions.all(),
        ratings=[r for r in db.query(PerformanceFact).all() if r.employee_id in employee_ids],
        payroll=payroll.all() if org else None,
        revenue=revenue.all() if org else None,
    )
