"""3.2.5 Scenario Analysis: a month-by-month simulation of each department under a set of levers.

The engine extends the 3.2.2 stock-and-flow model to several departments so people and work can move between
them. Every department carries a headcount, a monthly payroll at today's pay level, an attrition rate, a hiring
pace and a demand path (today's headcount grown by revenue growth net of productivity). Each month:

  1. scheduled levers fire: reductions and one-off hiring, transfers (people and their workload move together),
     eliminated positions (merger synergies: the post and its work disappear), pay raises;
  2. leavers = headcount x monthly attrition, at the department's average cost;
  3. hires follow the historical pace until a recruitment plan takes over after its time to fill
     (a fixed pace, a freeze, or whatever closes the gap to demand);
  4. cost = payroll x payroll seasonality x yearly January review x raises given in the scenario;
  5. capacity = (headcount - productivity lost to transfers) x working days x 8 h x utilisation;
  6. demand shortfall = required headcount - effective headcount; revenue at risk = shortfall x revenue per FTE.

One-off costs: severance for reductions (Turkish severance: one month of gross pay per year of service, plus the
notice period) and recruitment cost for every hire. The baseline is the same simulation with no levers, so the
impact of a scenario is always measured against "carry on as now".
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from services.analytics.domain.forecasting import _januaries_between
from services.analytics.domain.periods import shift_period, working_days

TRANSITION_MONTHS = 3  # a transferred employee works below full productivity for this long


@dataclass
class DeptInput:
    department_id: str
    name: str
    headcount: float
    cost_per_employee: float  # monthly, today's pay level, seasonality averaged out
    gross_salary: float  # average monthly gross pay, the basis of severance
    avg_tenure_years: float
    monthly_attrition: float
    monthly_hires: float  # historical pace
    utilization: float  # share of scheduled hours worked
    cost_per_hire: float


@dataclass
class Economy:
    start_period: str
    cost_base_period: str
    horizon: int
    salary_increase_pct: float  # January review
    seasonality: dict[int, float]
    demand_growth: float  # yearly
    revenue_per_fte_month: float


@dataclass
class WorkforceChange:
    department_id: str
    change: int  # negative = reduction
    month: int
    severance_months: float | None = None


@dataclass
class RecruitmentPlan:
    department_id: str
    mode: str  # FIXED | MEET_DEMAND
    monthly_hires: float = 0.0
    time_to_fill_months: int = 2
    cost_per_hire: float | None = None


@dataclass
class Restructuring:
    from_department_id: str
    to_department_id: str
    employees: int | None  # None = the whole department
    month: int
    eliminated_positions: int = 0
    productivity_loss_pct: float = 15.0


@dataclass
class CompensationChange:
    department_id: str | None  # None = everyone
    raise_pct: float
    month: int


@dataclass
class Levers:
    workforce_changes: list[WorkforceChange] = field(default_factory=list)
    recruitment_plans: list[RecruitmentPlan] = field(default_factory=list)
    restructurings: list[Restructuring] = field(default_factory=list)
    compensation_changes: list[CompensationChange] = field(default_factory=list)
    # From a pay-equity adjustment: extra monthly payroll and an attrition multiplier per department.
    equity_payroll: dict[str, float] = field(default_factory=dict)
    attrition_factor: dict[str, float] = field(default_factory=dict)


def default_severance_months(dept: DeptInput) -> float:
    """Severance (one month of gross pay per year of service) plus about six weeks' notice pay."""
    return round(dept.avg_tenure_years + 1.5, 2)


def simulate(depts: list[DeptInput], econ: Economy, levers: Levers | None = None) -> dict[str, Any]:
    levers = levers or Levers()
    d = {x.department_id: x for x in depts}
    hc = {k: float(x.headcount) for k, x in d.items()}
    payroll = {k: x.headcount * x.cost_per_employee + levers.equity_payroll.get(k, 0.0) for k, x in d.items()}
    demand_base = dict(hc)  # demand is anchored on today's workforce and moves with transferred work
    raise_mult = {k: 1.0 for k in d}
    # Hiring pace and attrition travel with transferred people, so a merger neither loses nor invents recruiting.
    pace = {k: x.monthly_hires for k, x in d.items()}
    attrition = {k: x.monthly_attrition * levers.attrition_factor.get(k, 1.0) for k, x in d.items()}
    plans = {p.department_id: p for p in levers.recruitment_plans}
    dissolved: set[str] = set()  # departments merged away entirely stop hiring
    transition: list[tuple[str, float, int]] = []  # (department, FTE lost, last month affected)
    rows: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []

    def avg_cost(k: str) -> float:
        return payroll[k] / hc[k] if hc[k] > 0 else d[k].cost_per_employee

    def reduce(k: str, n: float, t: int, severance_months: float | None, reason: str, cost: dict[str, float]) -> None:
        n = min(n, hc[k])
        if n <= 0:
            return
        months = severance_months if severance_months is not None else default_severance_months(d[k])
        cost["severance"] += n * d[k].gross_salary * months * _pay_factor(econ, shift_period(econ.start_period, t)) * raise_mult[k]
        payroll[k] -= n * avg_cost(k)
        hc[k] -= n
        events.append({"month": t, "department_id": k, "type": reason, "employees": round(n, 1)})

    for t in range(1, econ.horizon + 1):
        period = shift_period(econ.start_period, t)
        cost = defaultdict(float)
        for c in levers.compensation_changes:
            if c.month == t:
                for k in d:
                    if c.department_id in (None, k):
                        raise_mult[k] *= 1 + c.raise_pct / 100
        for w in levers.workforce_changes:
            if w.month == t and w.department_id in d:
                if w.change < 0:
                    reduce(w.department_id, -w.change, t, w.severance_months, "REDUCTION", cost)
                elif w.change > 0:
                    k = w.department_id
                    hc[k] += w.change
                    payroll[k] += w.change * d[k].cost_per_employee
                    cost["recruitment"] += w.change * _hire_cost(d[k], plans.get(k))
                    events.append({"month": t, "department_id": k, "type": "ONE_OFF_HIRING", "employees": w.change})
        for r in levers.restructurings:
            if r.month == t and r.from_department_id in d and r.to_department_id in d:
                a, b = r.from_department_id, r.to_department_id
                n = hc[a] if r.employees is None else min(float(r.employees), hc[a])
                if n >= hc[a]:
                    dissolved.add(a)
                share = n / hc[a] if hc[a] else 0.0
                moved_demand = demand_base[a] * share
                demand_base[a] -= moved_demand
                demand_base[b] += moved_demand
                if hc[b] + n > 0:
                    attrition[b] = (attrition[b] * hc[b] + attrition[a] * n) / (hc[b] + n)
                pace[b] += pace[a] * share
                pace[a] -= pace[a] * share
                payroll_moved = n * avg_cost(a)
                payroll[a] -= payroll_moved
                payroll[b] += payroll_moved
                hc[a] -= n
                hc[b] += n
                events.append({"month": t, "department_id": b, "type": "TRANSFER_IN", "from_department_id": a, "employees": round(n, 1)})
                if r.productivity_loss_pct:
                    transition.append((b, n * r.productivity_loss_pct / 100, t + TRANSITION_MONTHS - 1))
                if r.eliminated_positions:
                    k_cut = min(float(r.eliminated_positions), hc[b])
                    demand_base[b] = max(0.0, demand_base[b] - k_cut)
                    reduce(b, k_cut, t, None, "POSITION_ELIMINATED", cost)

        total = defaultdict(float)
        per_dept = {}
        for k, x in d.items():
            leavers = hc[k] * attrition[k]
            payroll[k] -= leavers * avg_cost(k)
            hc[k] -= leavers
            required = demand_base[k] * (1 + econ.demand_growth) ** (t / 12)
            plan = plans.get(k)
            if k in dissolved:
                hires = 0.0
            elif plan and t > plan.time_to_fill_months:
                hires = plan.monthly_hires if plan.mode == "FIXED" else max(0.0, required - hc[k])
            else:
                hires = pace[k]
            hc[k] += hires
            payroll[k] += hires * x.cost_per_employee
            cost["recruitment"] += hires * _hire_cost(x, plan)
            lost = sum(fte for dept, fte, until in transition if dept == k and t <= until)
            effective = max(0.0, hc[k] - lost)
            monthly_cost = payroll[k] * econ.seasonality.get(int(period[5:7]), 1.0) * _pay_factor(econ, period) * raise_mult[k]
            shortfall = max(0.0, required - effective)
            per_dept[k] = {
                "headcount": round(hc[k], 1),
                "required_headcount": round(required, 1),
                "hires": round(hires, 2),
                "leavers": round(leavers, 2),
                "personnel_cost": round(monthly_cost, 2),
                "capacity_hours": round(effective * working_days(period) * 8 * x.utilization),
                "shortfall_fte": round(shortfall, 2),
            }
            for key in ("headcount", "required_headcount", "hires", "leavers", "personnel_cost", "capacity_hours", "shortfall_fte"):
                total[key] += per_dept[k][key]
            total["excess_fte"] += max(0.0, effective - required)
        rows.append({
            "period": period,
            **{k: round(v, 2) for k, v in total.items()},
            "revenue_at_risk": round(total["shortfall_fte"] * econ.revenue_per_fte_month, 2),
            "severance_cost": round(cost["severance"], 2),
            "recruitment_cost": round(cost["recruitment"], 2),
            "departments": per_dept,
        })
    return {"rows": rows, "events": events}


def _pay_factor(econ: Economy, period: str) -> float:
    return (1 + econ.salary_increase_pct / 100) ** _januaries_between(econ.cost_base_period, period)


def _hire_cost(dept: DeptInput, plan: RecruitmentPlan | None) -> float:
    return plan.cost_per_hire if plan and plan.cost_per_hire is not None else dept.cost_per_hire


def summarize(result: dict[str, Any]) -> dict[str, Any]:
    rows = result["rows"]
    last = rows[-1]
    personnel = sum(r["personnel_cost"] for r in rows)
    severance = sum(r["severance_cost"] for r in rows)
    recruitment = sum(r["recruitment_cost"] for r in rows)
    return {
        "headcount_end": round(last["headcount"]),
        "required_headcount_end": round(last["required_headcount"]),
        "total_hires": round(sum(r["hires"] for r in rows)),
        "expected_leavers": round(sum(r["leavers"] for r in rows), 1),
        "personnel_cost_total": round(personnel, 2),
        "severance_cost_total": round(severance, 2),
        "recruitment_cost_total": round(recruitment, 2),
        "total_cost": round(personnel + severance + recruitment, 2),
        "capacity_hours_total": round(sum(r["capacity_hours"] for r in rows)),
        "shortfall_fte_months": round(sum(r["shortfall_fte"] for r in rows), 1),
        "excess_fte_months": round(sum(r["excess_fte"] for r in rows), 1),
        "revenue_at_risk_total": round(sum(r["revenue_at_risk"] for r in rows), 2),
    }


def impact(scenario: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    """Scenario minus baseline; net financial impact = cost saved + revenue at risk avoided (positive is better)."""
    delta = {k: round(scenario[k] - baseline[k], 2) for k in scenario}
    delta["net_financial_impact"] = round(-delta["total_cost"] - delta["revenue_at_risk_total"], 2)
    return delta
