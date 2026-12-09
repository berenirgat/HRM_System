"""Workforce Planning & Forecasting model (3.2.2).

A transparent stock-and-flow model, chosen over a black-box fit so HR can see and change every assumption:

  demand   required_t   = H0 * ((1 + revenue growth) / (1 + productivity gain)) ** (t / 12)
           (headcount needed to deliver the business objective, anchored on today's workforce)
  supply   status_quo_t = status_quo_{t-1} * (1 - monthly attrition) + historical monthly hires
  plan     leavers_t    = planned_{t-1} * monthly attrition
           hires_t      = max(0, required_t - (planned_{t-1} - leavers_t))
           planned_t    = planned_{t-1} - leavers_t + hires_t
  cost     cost_t       = planned_t * base cost per employee * seasonal index(month) * (1 + salary increase) ** Januaries passed
  capacity hours_t      = planned_t * working days * 8 * historical utilisation

Every default assumption is measured from the last 12 closed months against the 12 before them, so with no
input the forecast continues the historical trend; HR overrides them to test business objectives.
A 6-month backtest (fit on older history, predict the latest closed months) reports the model's error (MAPE).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from statistics import mean
from typing import Any

from services.analytics.domain import kpis
from services.analytics.domain.periods import (
    period_end,
    period_of,
    period_range,
    shift_period,
    working_days,
)


BACKTEST_MONTHS = 6
LOOKBACK_MONTHS = 12


# --------------------------------------------------------------------------- history
@dataclass
class MonthPoint:
    period: str
    headcount: int
    separations: int
    hires: int
    labor_cost: float | None = None
    employees_paid: int = 0
    revenue: float | None = None
    hours: float = 0.0
    scheduled_days: float = 0.0

    @property
    def cost_per_employee(self) -> float | None:
        return self.labor_cost / self.employees_paid if self.labor_cost and self.employees_paid else None


def monthly_history(facts: list[Any], attendance: list[Any], payroll: list[Any] | None, revenue: list[Any] | None, periods: list[str]) -> list[MonthPoint]:
    points = {
        p: MonthPoint(
            period=p,
            headcount=kpis.headcount_on(facts, period_end(p)),
            separations=sum(1 for f in facts if f.termination_date and period_of(f.termination_date) == p),
            hires=sum(1 for f in facts if period_of(f.hire_date) == p),
        )
        for p in periods
    }
    for r in payroll or []:
        if r.period in points:
            pt = points[r.period]
            pt.labor_cost = (pt.labor_cost or 0.0) + r.total_gross + r.employer_contributions
            pt.employees_paid += r.employee_count
    for r in revenue or []:
        if r.period in points:
            points[r.period].revenue = (points[r.period].revenue or 0.0) + r.revenue
    for r in attendance:
        if r.period in points:
            points[r.period].hours += r.hours_worked
            points[r.period].scheduled_days += r.scheduled_days
    return [points[p] for p in periods]


# --------------------------------------------------------------------------- assumptions
@dataclass
class Assumptions:
    revenue_growth_pct: float
    productivity_gain_pct: float
    salary_increase_pct: float
    annual_attrition_pct: float
    monthly_hires: float
    utilization_pct: float | None
    base_cost_per_employee: float | None
    cost_seasonality: dict[int, float] = field(default_factory=dict)  # calendar month -> index
    sources: dict[str, str] = field(default_factory=dict)

    @property
    def monthly_attrition(self) -> float:
        return 1 - (1 - self.annual_attrition_pct / 100) ** (1 / 12)

    @property
    def demand_growth(self) -> float:
        """Yearly growth of required headcount: business growth not absorbed by productivity."""
        return (1 + self.revenue_growth_pct / 100) / (1 + self.productivity_gain_pct / 100) - 1

    def public(self) -> dict[str, Any]:
        return {
            "revenue_growth_pct": round(self.revenue_growth_pct, 1),
            "productivity_gain_pct": round(self.productivity_gain_pct, 1),
            "demand_growth_pct": round(self.demand_growth * 100, 1),
            "salary_increase_pct": round(self.salary_increase_pct, 1),
            "annual_attrition_pct": round(self.annual_attrition_pct, 1),
            "historical_monthly_hires": round(self.monthly_hires, 2),
            "utilization_pct": None if self.utilization_pct is None else round(self.utilization_pct, 1),
            "sources": self.sources,
        }


def _yoy(recent: float, previous: float) -> float | None:
    return (recent / previous - 1) * 100 if previous else None


def derive_assumptions(history: list[MonthPoint]) -> Assumptions:
    """Measure every assumption from history (last 12 closed months vs the 12 before)."""
    recent = history[-LOOKBACK_MONTHS:]
    previous = history[-2 * LOOKBACK_MONTHS:-LOOKBACK_MONTHS]
    exposure = sum(p.headcount for p in recent)
    monthly_rate = sum(p.separations for p in recent) / exposure if exposure else 0.0
    sources: dict[str, str] = {}

    def measured(name: str, value: float | None, fallback: float) -> float:
        sources[name] = "historical" if value is not None else "default"
        return value if value is not None else fallback

    rev_recent = [p.revenue for p in recent if p.revenue]
    rev_previous = [p.revenue for p in previous if p.revenue]
    full_years = len(rev_recent) == LOOKBACK_MONTHS and len(rev_previous) == LOOKBACK_MONTHS
    revenue_growth = _yoy(sum(rev_recent), sum(rev_previous)) if full_years else None
    productivity = None
    if full_years:
        rpe_recent = sum(rev_recent) / sum(p.headcount for p in recent)
        rpe_previous = sum(rev_previous) / sum(p.headcount for p in previous)
        productivity = _yoy(rpe_recent, rpe_previous)
    if revenue_growth is None:  # no revenue history (department scope): demand follows the headcount trend
        hc_growth = _yoy(mean(p.headcount for p in recent), mean(p.headcount for p in previous)) if len(previous) == LOOKBACK_MONTHS else None
        revenue_growth, productivity = hc_growth, 0.0 if hc_growth is not None else None

    cpe_recent = [p.cost_per_employee for p in recent if p.cost_per_employee]
    # Pay growth = cost per employee against the same calendar month a year earlier. Matching months cancels the
    # bonus seasonality, and a few matched months are enough (no need for two complete years).
    cpe_by_period = {p.period: p.cost_per_employee for p in history if p.cost_per_employee}
    yoy_ratios = [
        cpe_by_period[p.period] / cpe_by_period[shift_period(p.period, -12)]
        for p in recent
        if p.period in cpe_by_period and shift_period(p.period, -12) in cpe_by_period
    ]
    salary_increase = (mean(yoy_ratios) - 1) * 100 if len(yoy_ratios) >= 3 else None

    seasonality: dict[int, float] = {}
    base_cost = None
    if cpe_recent:
        # Bring every month to today's pay level first; otherwise the January raise would be mistaken for
        # seasonality (post-raise months look "expensive", pre-raise months "cheap").
        growth = 1 + (salary_increase or 0.0) / 100
        last = recent[-1].period
        adjusted = {
            p.period: p.cost_per_employee * growth ** _januaries_between(p.period, last)
            for p in recent
            if p.cost_per_employee
        }
        base_cost = mean(adjusted.values())  # current pay level, seasonality averaged out
        seasonality = {int(period[5:7]): value / base_cost for period, value in adjusted.items()}

    scheduled = sum(p.scheduled_days for p in recent)
    utilization = sum(p.hours for p in recent) / (scheduled * 8) * 100 if scheduled else None

    return Assumptions(
        revenue_growth_pct=measured("revenue_growth_pct", revenue_growth, 0.0),
        productivity_gain_pct=measured("productivity_gain_pct", productivity, 0.0),
        salary_increase_pct=measured("salary_increase_pct", salary_increase, 0.0),
        annual_attrition_pct=measured("annual_attrition_pct", (1 - (1 - monthly_rate) ** 12) * 100 if exposure else None, 0.0),
        monthly_hires=mean(p.hires for p in recent) if recent else 0.0,
        utilization_pct=utilization,
        base_cost_per_employee=base_cost,
        cost_seasonality=seasonality,
        sources=sources,
    )


def apply_overrides(a: Assumptions, overrides: dict[str, float | None]) -> Assumptions:
    for name, value in overrides.items():
        if value is not None:
            setattr(a, name, float(value))
            a.sources[name] = "user"
    return a


# --------------------------------------------------------------------------- projection
def _januaries_between(start_period: str, end_period: str) -> int:
    """January months in (start_period, end_period]: each one brings the yearly salary review."""
    count, p = 0, start_period
    while p < end_period:
        p = shift_period(p, 1)
        if p.endswith("-01"):
            count += 1
    return count


def cost_per_employee(a: Assumptions, base_period: str, period: str) -> float | None:
    if a.base_cost_per_employee is None:
        return None
    raise_factor = (1 + a.salary_increase_pct / 100) ** _januaries_between(base_period, period)
    return a.base_cost_per_employee * a.cost_seasonality.get(int(period[5:7]), 1.0) * raise_factor


def project(a: Assumptions, start_headcount: float, start_period: str, horizon: int, cost_base_period: str) -> list[dict[str, Any]]:
    """Months after `start_period`; `cost_base_period` is the month the base cost per employee was measured in."""
    rows = []
    planned = status_quo = float(start_headcount)
    rate = a.monthly_attrition
    for t in range(1, horizon + 1):
        period = shift_period(start_period, t)
        required = start_headcount * (1 + a.demand_growth) ** (t / 12)
        status_quo = status_quo * (1 - rate) + a.monthly_hires
        leavers = planned * rate
        hires = max(0.0, required - (planned - leavers))
        planned = planned - leavers + hires
        cpe = cost_per_employee(a, cost_base_period, period)
        rows.append({
            "period": period,
            "required_headcount": round(required, 1),
            "planned_headcount": round(planned, 1),
            "status_quo_headcount": round(status_quo, 1),
            "planned_hires": round(hires, 1),
            "expected_leavers": round(leavers, 1),
            "capacity_hours": round(planned * working_days(period) * 8 * a.utilization_pct / 100) if a.utilization_pct else None,
            "personnel_cost": round(planned * cpe, 2) if cpe is not None else None,
            "status_quo_cost": round(status_quo * cpe, 2) if cpe is not None else None,
        })
    return rows


def summarize(rows: list[dict[str, Any]], start_headcount: int, a: Assumptions, history: list[MonthPoint]) -> dict[str, Any]:
    last = rows[-1]
    costs = [r["personnel_cost"] for r in rows if r["personnel_cost"] is not None]
    actual_last12 = [p.labor_cost for p in history[-LOOKBACK_MONTHS:] if p.labor_cost]
    next12 = costs[:LOOKBACK_MONTHS]
    return {
        "current_headcount": start_headcount,
        "required_headcount_end": round(last["required_headcount"]),
        "planned_headcount_end": round(last["planned_headcount"]),
        "status_quo_headcount_end": round(last["status_quo_headcount"]),
        "gap_vs_status_quo_end": round(last["required_headcount"] - last["status_quo_headcount"]),
        "total_planned_hires": round(sum(r["planned_hires"] for r in rows)),
        "total_expected_leavers": round(sum(r["expected_leavers"] for r in rows)),
        "avg_monthly_hires_needed": round(mean(r["planned_hires"] for r in rows), 1),
        "historical_monthly_hires": round(a.monthly_hires, 1),
        "capacity_hours_end": last["capacity_hours"],
        "personnel_cost_total": round(sum(costs), 2) if costs else None,
        "personnel_cost_change_pct": round((sum(next12) / sum(actual_last12) - 1) * 100, 1)
        if len(next12) == LOOKBACK_MONTHS and len(actual_last12) == LOOKBACK_MONTHS
        else None,
    }


def backtest(facts: list[Any], attendance: list[Any], payroll: list[Any] | None, revenue: list[Any] | None, closed: list[str]) -> dict[str, Any]:
    """Fit on history up to 6 months ago, project the status quo, compare with what actually happened."""
    if len(closed) < LOOKBACK_MONTHS + BACKTEST_MONTHS:
        return {"backtest_months": 0, "headcount_mape_pct": None, "cost_mape_pct": None}
    train, test = closed[:-BACKTEST_MONTHS], closed[-BACKTEST_MONTHS:]
    history = monthly_history(facts, attendance, payroll, revenue, train)
    a = derive_assumptions(history)
    rows = project(a, history[-1].headcount, train[-1], BACKTEST_MONTHS, train[-1])
    actual = monthly_history(facts, attendance, payroll, revenue, test)

    def mape(pairs: list[tuple[float, float]]) -> float | None:
        pairs = [(f, y) for f, y in pairs if f is not None and y]
        return round(mean(abs(f - y) / y for f, y in pairs) * 100, 1) if pairs else None

    return {
        "backtest_months": BACKTEST_MONTHS,
        "trained_until": train[-1],
        "headcount_mape_pct": mape([(r["status_quo_headcount"], p.headcount) for r, p in zip(rows, actual)]),
        "cost_mape_pct": mape([(r["status_quo_cost"], p.labor_cost) for r, p in zip(rows, actual)]),
    }


def closed_history_periods(as_of: date, months: int = 2 * LOOKBACK_MONTHS) -> list[str]:
    last_closed = shift_period(period_of(as_of), -1) if period_end(period_of(as_of)) > as_of else period_of(as_of)
    return period_range(last_closed, months)


def active_on(facts: list[Any], day: date) -> list[Any]:
    return [f for f in facts if kpis.is_active(f, day)]


def mean_salary(facts: list[Any]) -> float | None:
    salaries = [f.monthly_salary for f in facts if f.monthly_salary]
    return mean(salaries) if salaries else None

