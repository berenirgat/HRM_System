"""Feature extraction for Employee Retention & Attrition Prediction (3.2.3).

Training uses point-in-time snapshots: on every quarter end of the history, each employee employed that day
becomes one row, described only with what was known on that day, and labelled 1 if they left voluntarily in
the following HORIZON_MONTHS. Involuntary exits are dropped from that snapshot: retention work targets people
who choose to leave. Scoring uses the same features on the reference day.

Pay is compared within the department after deflating every salary to today's pay level with a yearly index
taken from payroll (cost per employee), so a leaver's older salary does not look low just because it predates
later salary reviews.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from statistics import mean, median
from typing import Any

from services.analytics.domain.kpis import is_active
from services.analytics.domain.periods import parse_date, period_end, period_of, period_range, shift_period


HORIZON_MONTHS = 6
NUMERIC_FEATURES = (
    "tenure_months",
    "log_tenure",
    "first_year",
    "salary_ratio",
    "last_rating",
    "rating_change",
    "has_rating",
    "dept_overtime_share",
    "dept_absence_rate",
)
CATEGORICAL_FEATURES = ("department_id", "work_arrangement")


@dataclass
class FeatureContext:
    salary_index: dict[int, float]  # calendar year -> pay level relative to the latest year
    ratings: dict[str, list[tuple[date, float]]]  # employee -> (completed_on, rating), oldest first
    dept_monthly: dict[str, dict[str, tuple[float, float, float, float]]]  # dept -> period -> (hours, overtime, absence, scheduled)
    mean_rating: float


def build_context(facts: list[Any], ratings: list[Any], attendance: list[Any], payroll: list[Any]) -> FeatureContext:
    per_year: dict[int, list[float]] = defaultdict(list)
    per_period: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for r in payroll:
        per_period[r.period][0] += r.total_gross + r.employer_contributions
        per_period[r.period][1] += r.employee_count
    for period, (cost, employees) in per_period.items():
        if employees:
            per_year[int(period[:4])].append(cost / employees)
    yearly = {year: mean(values) for year, values in per_year.items()}
    latest = yearly[max(yearly)] if yearly else 1.0
    salary_index = {year: value / latest for year, value in yearly.items()}

    by_employee: dict[str, list[tuple[date, float]]] = defaultdict(list)
    for r in ratings:
        by_employee[r.employee_id].append((parse_date(r.completed_on), r.overall_rating))
    for values in by_employee.values():
        values.sort()

    dept_monthly: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0, 0.0, 0.0]))
    for r in attendance:
        bucket = dept_monthly[r.department_id][r.period]
        bucket[0] += r.hours_worked
        bucket[1] += r.overtime_hours
        bucket[2] += r.absence_days
        bucket[3] += r.scheduled_days
    all_ratings = [r.overall_rating for r in ratings]
    return FeatureContext(
        salary_index=salary_index,
        ratings=dict(by_employee),
        dept_monthly={d: {p: tuple(v) for p, v in months.items()} for d, months in dept_monthly.items()},
        mean_rating=mean(all_ratings) if all_ratings else 3.0,
    )


def _salary_reference_date(fact: Any, day: date) -> date:
    """The salary on file is the latest one: at exit for leavers, today for current staff."""
    return parse_date(fact.termination_date) if fact.termination_date else day


def real_salary(fact: Any, ctx: FeatureContext, today: date) -> float | None:
    if not fact.monthly_salary:
        return None
    index = ctx.salary_index.get(_salary_reference_date(fact, today).year, 1.0)
    return fact.monthly_salary / index if index else fact.monthly_salary


def department_medians(facts: list[Any], day: date, ctx: FeatureContext, today: date) -> dict[str, float]:
    groups: dict[str, list[float]] = defaultdict(list)
    for f in facts:
        if is_active(f, day):
            value = real_salary(f, ctx, today)
            if value:
                groups[f.department_id or "unassigned"].append(value)
    return {d: median(v) for d, v in groups.items()}


def _department_rates(ctx: FeatureContext, dept: str, day: date) -> tuple[float, float]:
    """Overtime share of hours and absence rate over the 12 closed months before `day`."""
    last_closed = shift_period(period_of(day), -1) if period_end(period_of(day)) > day else period_of(day)
    hours = overtime = absence = scheduled = 0.0
    months = ctx.dept_monthly.get(dept, {})
    for p in period_range(last_closed, 12):
        if p in months:
            h, o, a, s = months[p]
            hours, overtime, absence, scheduled = hours + h, overtime + o, absence + a, scheduled + s
    return (overtime / hours * 100 if hours else 0.0, absence / scheduled * 100 if scheduled else 0.0)


def features_at(fact: Any, day: date, ctx: FeatureContext, medians: dict[str, float], today: date) -> dict[str, Any]:
    dept = fact.department_id or "unassigned"
    salary = real_salary(fact, ctx, today)
    dept_median = medians.get(dept)
    past = [rating for completed, rating in ctx.ratings.get(fact.employee_id, []) if completed <= day]
    overtime_share, absence_rate = _department_rates(ctx, dept, day)
    tenure = max(0.0, (day - parse_date(fact.hire_date)).days / 30.44)
    return {
        "tenure_months": round(tenure, 2),
        # First-year exits behave differently from later ones, which a linear term cannot express.
        "log_tenure": round(math.log1p(tenure), 4),
        "first_year": 1.0 if tenure < 12 else 0.0,
        "salary_ratio": round(salary / dept_median, 4) if salary and dept_median else 1.0,
        "last_rating": past[-1] if past else ctx.mean_rating,
        "rating_change": round(past[-1] - past[-2], 2) if len(past) >= 2 else 0.0,
        "has_rating": 1.0 if past else 0.0,
        "dept_overtime_share": round(overtime_share, 3),
        "dept_absence_rate": round(absence_rate, 3),
        "department_id": dept,
        "work_arrangement": fact.work_arrangement or "UNKNOWN",
    }


def snapshot_days(closed_periods: list[str]) -> list[date]:
    """Quarter ends that still have a full observed horizon after them."""
    if not closed_periods:
        return []
    last = closed_periods[-1]
    return [
        period_end(p)
        for p in closed_periods
        if int(p[5:7]) in (3, 6, 9, 12) and shift_period(p, HORIZON_MONTHS) <= last
    ]


def training_rows(facts: list[Any], ctx: FeatureContext, snapshots: list[date], today: date) -> list[dict[str, Any]]:
    rows = []
    for day in snapshots:
        horizon_end = period_end(shift_period(period_of(day), HORIZON_MONTHS))
        medians = department_medians(facts, day, ctx, today)
        for f in facts:
            if not is_active(f, day):
                continue
            left_in_horizon = f.termination_date is not None and parse_date(f.termination_date) <= horizon_end
            if left_in_horizon and f.termination_type != "VOLUNTARY":
                continue
            rows.append({
                **features_at(f, day, ctx, medians, today),
                "label": 1 if left_in_horizon else 0,
                "snapshot": day.isoformat(),
                "employee_id": f.employee_id,
            })
    return rows
