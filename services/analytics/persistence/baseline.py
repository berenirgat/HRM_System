"""Synthetic workforce history for the analytics store (Table 3 synthetic data).

Core HR only holds a handful of live demo employees, which is not enough to show trends, train the attrition
model (3.2.3) or forecast (3.2.2). The baseline stands in for 24 months of history migrated from a legacy HRIS:
about a hundred employees in the four Core HR departments, simulated month by month with a fixed random seed.

The simulation is built so later features find realistic patterns: separations are more likely for short
tenure, pay low in its band and low performance ratings; engineering grows fastest and has the highest
turnover; absence peaks in winter; salaries are raised every January and bonuses paid in June and December.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy.orm import Session

from services.analytics.domain.periods import (
    period_end,
    period_of,
    period_range,
    shift_period,
    working_days,
)
from services.analytics.persistence.models import (
    SOURCE_BASELINE,
    AttendanceMonthly,
    BusinessMetric,
    DepartmentDim,
    PayrollPeriodFact,
    PerformanceFact,
    RecruitmentFact,
    WorkforceFact,
)


HISTORY_MONTHS = 24
EMPLOYER_SGK_RATE = 0.155  # same statutory rate Core HR payroll uses
BENEFIT_ALLOWANCE = 4500.0  # meal card, as in Core HR benefit plans

DEPARTMENTS = {
    "dept-exec": "Executive & Operations",
    "dept-hr": "Human Resources",
    "dept-eng": "Software Engineering",
    "dept-fin": "Finance & Payroll",
}


@dataclass(frozen=True)
class DeptProfile:
    initial_headcount: int
    monthly_growth: float
    separation_rate: float  # baseline monthly probability
    salary_band: tuple[float, float]  # monthly TRY at the start of the history
    absence_rate: float
    overtime_rate: float
    positions: tuple[str | None, ...]
    arrangements: tuple[str, ...]
    applications: tuple[int, int]


PROFILES: dict[str, DeptProfile] = {
    "dept-exec": DeptProfile(6, 0.000, 0.004, (140_000, 220_000), 0.015, 0.05, (None,), ("ONSITE", "HYBRID"), (6, 15)),
    "dept-hr": DeptProfile(12, 0.003, 0.0065, (60_000, 110_000), 0.020, 0.02, ("pos-hr-dir", None), ("HYBRID", "ONSITE"), (15, 40)),
    "dept-eng": DeptProfile(66, 0.012, 0.012, (70_000, 160_000), 0.026, 0.06, ("pos-swe", "pos-jr-swe", "pos-eng-mgr"), ("REMOTE", "HYBRID", "FLEX_HOURS"), (20, 60)),
    "dept-fin": DeptProfile(16, 0.003, 0.007, (65_000, 120_000), 0.023, 0.04, ("pos-pay-lead", None), ("ONSITE", "HYBRID"), (10, 30)),
}


@dataclass
class SimEmployee:
    employee_id: str
    department_id: str
    position_id: str | None
    work_arrangement: str
    hire_date: date
    salary: float
    band_position: float  # 0 = bottom of band, 1 = top
    performance: float  # latent rating the appraisals scatter around
    termination_date: date | None = None
    termination_type: str | None = None
    ratings: list[tuple[str, float, date]] = field(default_factory=list)


def _random_day(rng: random.Random, period: str, *, last_day: date | None = None) -> date:
    end = period_end(period)
    if last_day is not None and last_day < end:
        end = last_day
    return date(end.year, end.month, rng.randint(1, end.day))


def _new_employee(rng: random.Random, seq: int, dept_id: str, hire_date: date, raise_factor: float) -> SimEmployee:
    profile = PROFILES[dept_id]
    band_position = rng.random()
    low, high = profile.salary_band
    salary = (low + (high - low) * band_position) * raise_factor
    performance = min(5.0, max(1.5, rng.gauss(3.4, 0.6)))
    return SimEmployee(
        employee_id=f"bl-{seq:04d}",
        department_id=dept_id,
        position_id=rng.choice(profile.positions),
        work_arrangement=rng.choice(profile.arrangements),
        hire_date=hire_date,
        salary=round(salary, -2),
        band_position=band_position,
        performance=performance,
    )


def _separation_probability(emp: SimEmployee, profile: DeptProfile, on: date) -> float:
    """Monthly exit hazard: higher in the first year, for pay low in its band and for weaker performers."""
    tenure_months = (on - emp.hire_date).days / 30.4
    p = profile.separation_rate
    p *= math.exp(1.1 if tenure_months < 12 else 0.0)
    p *= math.exp(-2.0 * (emp.band_position - 0.5))
    p *= math.exp(-1.0 * (emp.performance - 3.4))
    return min(p, 0.5)


def seed_baseline(db: Session, today: date | None = None, seed: int = 2026) -> None:
    """Generate the synthetic history ending with the last complete month before `today`."""
    today = today or date.today()
    rng = random.Random(seed)
    current_period = period_of(today)
    periods = period_range(shift_period(current_period, -1), HISTORY_MONTHS)
    first_period = periods[0]

    for dept_id, name in DEPARTMENTS.items():
        db.merge(DepartmentDim(id=dept_id, name=name))

    seq = 0
    employees: list[SimEmployee] = []
    raise_factor = 1.0
    history_start = date(int(first_period[:4]), int(first_period[5:7]), 1)
    for dept_id, profile in PROFILES.items():
        for _ in range(profile.initial_headcount):
            seq += 1
            hired = history_start - timedelta(days=rng.randint(60, 6 * 365))
            employees.append(_new_employee(rng, seq, dept_id, hired, raise_factor))

    recruitment: list[RecruitmentFact] = []
    attendance: list[AttendanceMonthly] = []
    payroll: list[PayrollPeriodFact] = []
    revenue: list[BusinessMetric] = []

    for month_index, period in enumerate(periods):
        month = int(period[5:7])
        end = period_end(period)
        if month == 1 and month_index > 0:  # yearly salary review
            raise_factor *= 1.25
            for emp in employees:
                if emp.termination_date is None:
                    emp.salary = round(emp.salary * rng.uniform(1.18, 1.32), -2)

        for dept_id, profile in PROFILES.items():
            active = [e for e in employees if e.department_id == dept_id and e.termination_date is None]
            for emp in active:
                if rng.random() < _separation_probability(emp, profile, end):
                    emp.termination_date = _random_day(rng, period)
                    emp.termination_type = "VOLUNTARY" if rng.random() < 0.75 else "INVOLUNTARY"
            remaining = sum(1 for e in active if e.termination_date is None)
            target = round(profile.initial_headcount * (1 + profile.monthly_growth) ** (month_index + 1))
            for _ in range(max(0, target - remaining)):
                if rng.random() < 0.3:  # some vacancies take longer to fill and roll into a later month
                    continue
                seq += 1
                hire_date = _random_day(rng, period)
                employees.append(_new_employee(rng, seq, dept_id, hire_date, raise_factor))
                filled_on = hire_date - timedelta(days=rng.randint(7, 21))
                opened_on = filled_on - timedelta(days=rng.randint(18, 65))
                offers = 1 + (1 if rng.random() < 0.25 else 0)  # some first offers are declined
                recruitment.append(
                    RecruitmentFact(
                        requisition_id=f"bl-req-{seq:04d}",
                        department_id=dept_id,
                        status="CLOSED",
                        opened_on=opened_on.isoformat(),
                        filled_on=filled_on.isoformat(),
                        headcount=1,
                        applications=rng.randint(*profile.applications),
                        offers=offers,
                        hires=1,
                        source=SOURCE_BASELINE,
                    )
                )

        season = 1.35 if month in (12, 1, 2) else (0.8 if month in (7, 8) else 1.0)
        total_headcount = 0
        gross_total = 0.0
        for dept_id, profile in PROFILES.items():
            month_end_active = [
                e for e in employees
                if e.department_id == dept_id and e.hire_date <= end and (e.termination_date is None or e.termination_date > end)
            ]
            headcount = len(month_end_active)
            total_headcount += headcount
            scheduled = float(working_days(period) * headcount)
            absence = scheduled * profile.absence_rate * season * rng.uniform(0.85, 1.15)
            planned_leave = scheduled * (0.10 if month in (7, 8, 12) else 0.04)
            hours = (scheduled - absence - planned_leave) * 8
            overtime_rate = profile.overtime_rate + (0.03 if dept_id == "dept-fin" and month in (12, 1) else 0.0)
            attendance.append(
                AttendanceMonthly(
                    department_id=dept_id,
                    period=period,
                    scheduled_days=scheduled,
                    absence_days=round(absence, 1),
                    sick_days=round(absence * 0.72, 1),
                    hours_worked=round(hours, 1),
                    overtime_hours=round(hours * overtime_rate * rng.uniform(0.8, 1.2), 1),
                    source=SOURCE_BASELINE,
                )
            )
            bonus = 0.3 if month in (6, 12) else 0.0
            gross_total += sum(e.salary * (1 + bonus) + BENEFIT_ALLOWANCE for e in month_end_active)

        payroll.append(
            PayrollPeriodFact(
                period=period,
                run_id=f"bl-run-{period}",
                employee_count=total_headcount,
                total_gross=round(gross_total, 2),
                total_net=round(gross_total * 0.71, 2),
                employer_contributions=round(gross_total * EMPLOYER_SGK_RATE, 2),
                employer_contributions_estimated=False,
                source=SOURCE_BASELINE,
            )
        )
        q4 = 1.15 if month in (10, 11, 12) else 1.0
        revenue.append(
            BusinessMetric(
                period=period,
                revenue=round(total_headcount * 380_000 * (1.02 ** month_index) * q4 * rng.uniform(0.94, 1.06), -3),
                source=SOURCE_BASELINE,
            )
        )

        if month in (6, 12):  # half-year appraisal cycle closes on the last day of the month
            cycle_id = f"baseline-{period[:4]}-{'H1' if month == 6 else 'H2'}"
            for emp in employees:
                active_at_end = emp.hire_date <= end and (emp.termination_date is None or emp.termination_date > end)
                if active_at_end and (end - emp.hire_date).days >= 90:
                    rating = round(min(5.0, max(1.0, rng.gauss(emp.performance, 0.35))), 1)
                    emp.ratings.append((cycle_id, rating, end))

    # Requisitions still open today
    for dept_id, count in (("dept-eng", 4), ("dept-fin", 1), ("dept-hr", 1)):
        for _ in range(count):
            seq += 1
            recruitment.append(
                RecruitmentFact(
                    requisition_id=f"bl-req-{seq:04d}",
                    department_id=dept_id,
                    status="OPEN",
                    opened_on=(today - timedelta(days=rng.randint(5, 70))).isoformat(),
                    headcount=1,
                    applications=rng.randint(*PROFILES[dept_id].applications) // 2,
                    offers=0,
                    hires=0,
                    source=SOURCE_BASELINE,
                )
            )

    for emp in employees:
        db.add(
            WorkforceFact(
                employee_id=emp.employee_id,
                department_id=emp.department_id,
                position_id=emp.position_id,
                work_arrangement=emp.work_arrangement,
                employment_status="ACTIVE" if emp.termination_date is None else ("RESIGNED" if emp.termination_type == "VOLUNTARY" else "TERMINATED"),
                hire_date=emp.hire_date.isoformat(),
                termination_date=emp.termination_date.isoformat() if emp.termination_date else None,
                termination_type=emp.termination_type,
                monthly_salary=emp.salary,
                source=SOURCE_BASELINE,
            )
        )
        for cycle_id, rating, completed in emp.ratings:
            db.add(
                PerformanceFact(
                    evaluation_id=f"bl-eval-{emp.employee_id}-{cycle_id}",
                    employee_id=emp.employee_id,
                    cycle_id=cycle_id,
                    overall_rating=rating,
                    completed_on=completed.isoformat(),
                    source=SOURCE_BASELINE,
                )
            )
    db.add_all(recruitment + attendance + payroll + revenue)


def seed_analytics_data(session_factory, today: date | None = None) -> None:
    """Populate the baseline once, if the analytics store is empty."""
    with session_factory() as db:
        if db.query(WorkforceFact).filter(WorkforceFact.source == SOURCE_BASELINE).first():
            return
        seed_baseline(db, today=today)
        db.commit()
