"""Workforce indicator formulas for the HR Analytics Dashboard (3.2.1).

Pure functions over fact rows (anything with the same attribute names as the persistence models), so every
formula can be checked with hand-made data. Definitions:

- Headcount: employees with hire_date <= day < termination_date.
- Turnover rate: separations in the window / average month-end headcount * 100, annualised (* 12 / months).
- Absenteeism rate: unplanned absence days / scheduled working days * 100 (planned annual leave excluded).
  Rates built on monthly attendance totals use closed months only: a half-recorded running month would skew them.
- Time to fill: days from requisition opened to filled; offer acceptance: hires / offers * 100.
- Labour cost: gross pay + employer contributions of closed payroll months; cost-to-revenue: labour cost / revenue * 100.
- Utilisation: hours worked / (scheduled days * 8) * 100; overtime share: overtime / hours worked * 100.

Privacy (PRI-02/03): a department smaller than `min_group_size` keeps its headcount but every rate, cost and
rating for it is replaced by null and marked `suppressed`, so no indicator can be traced back to a few people.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from statistics import mean
from typing import Any, Iterable

from services.analytics.domain.periods import parse_date, period_end, period_of, period_start


EMPLOYER_SGK_RATE = 0.155


@dataclass(frozen=True)
class Window:
    periods: list[str]
    as_of: date

    @property
    def start(self) -> date:
        return period_start(self.periods[0])

    @property
    def months(self) -> int:
        return len(self.periods)

    @property
    def closed_periods(self) -> list[str]:
        """Periods that have ended; the running month is left out of rates built on monthly totals."""
        return [p for p in self.periods if period_end(p) <= self.as_of]

    def point(self, period: str) -> date:
        """The day a period is measured on: its last day, or today for the running month."""
        return min(period_end(period), self.as_of)

    def contains(self, day: str | None) -> bool:
        return day is not None and self.start <= parse_date(day) <= self.as_of


def _pct(numerator: float, denominator: float, digits: int = 1) -> float | None:
    return round(numerator / denominator * 100, digits) if denominator else None


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


def is_active(fact: Any, day: date) -> bool:
    if parse_date(fact.hire_date) > day:
        return False
    return fact.termination_date is None or parse_date(fact.termination_date) > day


def headcount_on(facts: Iterable[Any], day: date) -> int:
    return sum(1 for f in facts if is_active(f, day))


def _by_department(facts: Iterable[Any]) -> dict[str, list[Any]]:
    groups: dict[str, list[Any]] = defaultdict(list)
    for f in facts:
        groups[f.department_id or "unassigned"].append(f)
    return groups


def _department_rows(
    groups: dict[str, Any],
    names: dict[str, str],
    headcounts: dict[str, int],
    min_group_size: int,
    compute,
) -> list[dict[str, Any]]:
    rows = []
    for dept_id in sorted(set(groups) | set(headcounts)):
        headcount = headcounts.get(dept_id, 0)
        suppressed = headcount < min_group_size
        row: dict[str, Any] = {
            "department_id": dept_id,
            "department_name": names.get(dept_id, dept_id),
            "headcount": headcount,
            "suppressed": suppressed,
        }
        values = compute(dept_id, groups.get(dept_id, []))
        row.update({k: (None if suppressed else v) for k, v in values.items()})
        rows.append(row)
    return rows


# --------------------------------------------------------------------------- headcount
def headcount_metric(facts: list[Any], window: Window, names: dict[str, str], min_group_size: int) -> dict[str, Any]:
    active = [f for f in facts if is_active(f, window.as_of)]
    trend = [{"period": p, "value": headcount_on(facts, window.point(p))} for p in window.periods]
    hires = [f for f in facts if window.contains(f.hire_date)]
    arrangements: dict[str, int] = defaultdict(int)
    for f in active:
        arrangements[f.work_arrangement or "UNKNOWN"] += 1
    groups = _by_department(active)
    headcounts = {d: len(rows) for d, rows in groups.items()}
    start_headcount = headcount_on(facts, window.start)
    return {
        "value": len(active),
        "unit": "employees",
        "new_hires": len(hires),
        "net_change": len(active) - start_headcount,
        "growth_pct": _pct(len(active) - start_headcount, start_headcount),
        "work_arrangement_mix": dict(sorted(arrangements.items())),
        "trend": trend,
        "by_department": [
            {"department_id": d, "department_name": names.get(d, d), "headcount": n}
            for d, n in sorted(headcounts.items())
        ],
    }


# --------------------------------------------------------------------------- turnover
def _turnover_values(facts: list[Any], window: Window) -> dict[str, Any]:
    separations = [f for f in facts if window.contains(f.termination_date)]
    average_headcount = mean(headcount_on(facts, window.point(p)) for p in window.periods) if window.periods else 0
    annualise = 12 / window.months
    voluntary = [f for f in separations if f.termination_type == "VOLUNTARY"]
    early = [f for f in separations if (parse_date(f.termination_date) - parse_date(f.hire_date)).days < 365]
    rate = _pct(len(separations), average_headcount, 3)
    return {
        "value": _round(rate * annualise if rate is not None else None),
        "separations": len(separations),
        "voluntary_rate": _round((_pct(len(voluntary), average_headcount, 3) or 0) * annualise if average_headcount else None),
        "involuntary_rate": _round(
            (_pct(len(separations) - len(voluntary), average_headcount, 3) or 0) * annualise if average_headcount else None
        ),
        "early_turnover_pct": _pct(len(early), len(separations)),
        "average_headcount": round(average_headcount, 1),
    }


def turnover_metric(facts: list[Any], window: Window, names: dict[str, str], min_group_size: int) -> dict[str, Any]:
    values = _turnover_values(facts, window)
    trend = []
    for p in window.periods:
        leavers = sum(1 for f in facts if f.termination_date and period_of(f.termination_date) == p and window.contains(f.termination_date))
        trend.append({"period": p, "separations": leavers, "value": _pct(leavers, headcount_on(facts, window.point(p)), 2)})
    active_now = [f for f in facts if is_active(f, window.as_of)]
    tenures = [(window.as_of - parse_date(f.hire_date)).days / 365.25 for f in active_now]
    groups = _by_department(facts)
    headcounts = {d: len(rows) for d, rows in _by_department(active_now).items()}

    def per_department(_: str, rows: list[Any]) -> dict[str, Any]:
        v = _turnover_values(rows, window)
        return {"value": v["value"], "separations": v["separations"]}

    return {
        **values,
        "unit": "% annualised",
        "average_tenure_years": _round(mean(tenures) if tenures else None),
        "trend": trend,
        "by_department": _department_rows(groups, names, headcounts, min_group_size, per_department),
    }


# --------------------------------------------------------------------------- absenteeism
def absenteeism_metric(
    attendance: list[Any], window: Window, names: dict[str, str], headcounts: dict[str, int], min_group_size: int
) -> dict[str, Any]:
    rows = [r for r in attendance if r.period in window.closed_periods]
    scheduled = sum(r.scheduled_days for r in rows)
    absence = sum(r.absence_days for r in rows)
    sick = sum(r.sick_days for r in rows)
    per_period: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        per_period[r.period].append(r)
    trend = [
        {
            "period": p,
            "value": _pct(sum(r.absence_days for r in per_period[p]), sum(r.scheduled_days for r in per_period[p]), 2)
            if per_period[p]
            else None,
        }
        for p in window.periods
    ]
    groups: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        groups[r.department_id].append(r)

    def per_department(_: str, dept_rows: list[Any]) -> dict[str, Any]:
        return {
            "value": _pct(sum(r.absence_days for r in dept_rows), sum(r.scheduled_days for r in dept_rows), 2),
            "lost_days": round(sum(r.absence_days for r in dept_rows), 1),
        }

    return {
        "value": _pct(absence, scheduled, 2),
        "unit": "% of scheduled days",
        "lost_days": round(absence, 1),
        "sick_share_pct": _pct(sick, absence),
        "trend": trend,
        "by_department": _department_rows(groups, names, headcounts, min_group_size, per_department),
    }


# --------------------------------------------------------------------------- recruitment
def _recruitment_values(reqs: list[Any], window: Window) -> dict[str, Any]:
    filled = [r for r in reqs if window.contains(r.filled_on)]
    open_reqs = [r for r in reqs if r.status == "OPEN"]
    days_to_fill = [(parse_date(r.filled_on) - parse_date(r.opened_on)).days for r in filled]
    hires = sum(r.hires for r in filled)
    offers = sum(r.offers for r in filled)
    applications = sum(r.applications for r in filled)
    return {
        "open_requisitions": len(open_reqs),
        "open_positions": sum(max(0, r.headcount - r.hires) for r in open_reqs),
        "filled_requisitions": len(filled),
        "hires": hires,
        "avg_time_to_fill_days": _round(mean(days_to_fill) if days_to_fill else None),
        "offer_acceptance_rate": _pct(hires, offers),
        "applications_per_hire": _round(applications / hires if hires else None),
        "avg_open_requisition_age_days": _round(
            mean((window.as_of - parse_date(r.opened_on)).days for r in open_reqs) if open_reqs else None
        ),
    }


def recruitment_metric(
    reqs: list[Any], window: Window, names: dict[str, str], headcounts: dict[str, int], min_group_size: int
) -> dict[str, Any]:
    values = _recruitment_values(reqs, window)
    trend = [
        {"period": p, "value": sum(r.hires for r in reqs if r.filled_on and period_of(r.filled_on) == p and window.contains(r.filled_on))}
        for p in window.periods
    ]
    groups: dict[str, list[Any]] = defaultdict(list)
    for r in reqs:
        groups[r.department_id or "unassigned"].append(r)

    def per_department(_: str, dept_reqs: list[Any]) -> dict[str, Any]:
        v = _recruitment_values(dept_reqs, window)
        return {k: v[k] for k in ("open_requisitions", "hires", "avg_time_to_fill_days", "offer_acceptance_rate")}

    # Recruitment counts describe vacancies, not people, so small departments are not suppressed here.
    return {
        "value": values["avg_time_to_fill_days"],
        "unit": "days to fill",
        **values,
        "trend": trend,
        "by_department": _department_rows(groups, names, headcounts, 0, per_department),
    }


# --------------------------------------------------------------------------- labour cost
def labor_cost_metric(
    payroll: list[Any] | None,
    revenue: list[Any] | None,
    active_facts: list[Any],
    window: Window,
    names: dict[str, str],
    min_group_size: int,
) -> dict[str, Any]:
    """`payroll`/`revenue` are organisation-level; pass None for a department scope (only the salary run-rate applies)."""
    groups = _by_department(active_facts)
    headcounts = {d: len(rows) for d, rows in groups.items()}

    def run_rate(_: str, rows: list[Any]) -> dict[str, Any]:
        salaries = [f.monthly_salary for f in rows if f.monthly_salary]
        monthly = sum(salaries) * (1 + EMPLOYER_SGK_RATE)
        return {
            "monthly_run_rate": round(monthly, 2),
            "avg_cost_per_employee": round(monthly / len(salaries), 2) if salaries else None,
        }

    by_department = _department_rows(groups, names, headcounts, min_group_size, run_rate)
    if payroll is None:
        scope_rate = run_rate("", active_facts)
        suppressed = len(active_facts) < min_group_size
        return {
            "value": None if suppressed else scope_rate["monthly_run_rate"],
            "unit": "TRY / month (salary run-rate)",
            "suppressed": suppressed,
            "avg_cost_per_employee": None if suppressed else scope_rate["avg_cost_per_employee"],
            "trend": [],
            "by_department": by_department,
        }

    per_period: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    estimated = False
    for r in payroll:  # a running month's payroll is provisional, so only closed months count
        if r.period in window.closed_periods:
            bucket = per_period[r.period]
            bucket["gross"] += r.total_gross
            bucket["employer"] += r.employer_contributions
            bucket["employees"] += r.employee_count
            estimated = estimated or bool(r.employer_contributions_estimated)
    trend = [
        {"period": p, "value": round(per_period[p]["gross"] + per_period[p]["employer"], 2) if p in per_period else None}
        for p in window.periods
    ]
    total_cost = sum(b["gross"] + b["employer"] for b in per_period.values())
    latest = max(per_period) if per_period else None
    latest_cost = per_period[latest]["gross"] + per_period[latest]["employer"] if latest else None
    revenue_total = sum(r.revenue for r in (revenue or []) if r.period in per_period)
    return {
        "value": round(latest_cost, 2) if latest_cost is not None else None,
        "unit": "TRY (latest payroll month)",
        "latest_period": latest,
        "total_cost_in_window": round(total_cost, 2),
        "employer_contributions_in_window": round(sum(b["employer"] for b in per_period.values()), 2),
        "avg_cost_per_employee": round(latest_cost / per_period[latest]["employees"], 2)
        if latest and per_period[latest]["employees"]
        else None,
        "cost_to_revenue_pct": _pct(total_cost, revenue_total),
        "includes_estimates": estimated,
        "trend": trend,
        "by_department": by_department,
    }


# --------------------------------------------------------------------------- productivity
def productivity_metric(
    attendance: list[Any],
    revenue: list[Any] | None,
    ratings: list[Any],
    headcount_trend: list[dict[str, Any]],
    window: Window,
    scope_headcount: int,
    min_group_size: int,
) -> dict[str, Any]:
    rows = [r for r in attendance if r.period in window.closed_periods]
    hours = sum(r.hours_worked for r in rows)
    overtime = sum(r.overtime_hours for r in rows)
    capacity = sum(r.scheduled_days for r in rows) * 8
    window_ratings = [r.overall_rating for r in ratings if window.contains(r.completed_on)]
    rating_suppressed = len(window_ratings) < min_group_size
    result: dict[str, Any] = {
        "unit": "TRY revenue per employee (annualised)",
        "utilization_pct": _pct(hours, capacity),
        "overtime_share_pct": _pct(overtime, hours),
        "avg_performance_rating": None if rating_suppressed else round(mean(window_ratings), 2),
        "high_performer_pct": None if rating_suppressed else _pct(sum(1 for r in window_ratings if r >= 4.0), len(window_ratings)),
        "ratings_count": len(window_ratings),
        "ratings_suppressed": rating_suppressed,
    }
    if revenue is None:  # department scope: revenue is only known for the whole organisation
        by_period = defaultdict(lambda: [0.0, 0.0])
        for r in rows:
            by_period[r.period][0] += r.hours_worked
            by_period[r.period][1] += r.scheduled_days * 8
        result.update(
            value=None,
            unit="% utilisation",
            trend=[{"period": p, "value": _pct(*by_period[p]) if p in by_period else None} for p in window.periods],
        )
        if scope_headcount < min_group_size:
            result.update(utilization_pct=None, overtime_share_pct=None, suppressed=True)
        return result

    headcount_by_period = {t["period"]: t["value"] for t in headcount_trend}
    revenue_by_period = {r.period: r.revenue for r in revenue if r.period in window.periods}
    per_employee = [
        revenue_by_period[p] / headcount_by_period[p] for p in window.periods if p in revenue_by_period and headcount_by_period.get(p)
    ]
    result.update(
        value=round(mean(per_employee) * 12, 2) if per_employee else None,
        trend=[
            {"period": p, "value": round(revenue_by_period[p] / headcount_by_period[p], 2) if p in revenue_by_period and headcount_by_period.get(p) else None}
            for p in window.periods
        ],
    )
    return result


# --------------------------------------------------------------------------- insights
def build_insights(kpis: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """Plain-language highlights that turn the numbers into something to act on."""
    insights: list[dict[str, str]] = []
    turnover = kpis.get("turnover")
    if turnover and turnover.get("value"):
        for row in turnover["by_department"]:
            if row.get("value") and row["value"] >= 1.25 * turnover["value"] and row["headcount"] >= 5:
                insights.append({
                    "severity": "warning",
                    "metric": "turnover",
                    "message": f"{row['department_name']} turnover is {row['value']}%, {row['value'] / turnover['value']:.1f}x the organisation average of {turnover['value']}%.",
                })
        if turnover.get("early_turnover_pct") and turnover["early_turnover_pct"] >= 30:
            insights.append({
                "severity": "warning",
                "metric": "turnover",
                "message": f"{turnover['early_turnover_pct']}% of leavers left within their first year; review onboarding and early engagement.",
            })
    absence = kpis.get("absenteeism")
    if absence:
        values = [t["value"] for t in absence["trend"] if t["value"] is not None]
        if len(values) >= 6:
            recent, before = mean(values[-3:]), mean(values[-6:-3])
            if before and recent >= before * 1.2:
                insights.append({
                    "severity": "info",
                    "metric": "absenteeism",
                    "message": f"Absenteeism over the last 3 months ({recent:.2f}%) is {recent / before - 1:.0%} higher than the 3 months before.",
                })
    recruitment = kpis.get("recruitment")
    if recruitment and recruitment.get("avg_time_to_fill_days") and recruitment["avg_time_to_fill_days"] > 45:
        insights.append({
            "severity": "info",
            "metric": "recruitment",
            "message": f"Average time to fill is {recruitment['avg_time_to_fill_days']} days, above the 45-day target.",
        })
    cost = kpis.get("labor_costs")
    if cost and cost.get("cost_to_revenue_pct") and cost["cost_to_revenue_pct"] > 45:
        insights.append({
            "severity": "warning",
            "metric": "labor_costs",
            "message": f"Labour cost is {cost['cost_to_revenue_pct']}% of revenue in the selected window.",
        })
    return insights
