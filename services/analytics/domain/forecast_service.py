"""Workforce Planning & Forecasting (3.2.2): staffing needs, capacity and personnel cost for the caller's scope.

Access follows the dashboard (domain/access.py): managers forecast their own department and never see costs,
payroll and HR see costs. A department smaller than the privacy threshold borrows the organisation's attrition
rate (a handful of leavers is not a rate) and gets no cost forecast, because it would expose individual pay.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from services.analytics.domain import forecasting as fc
from services.analytics.domain.access import resolve_scope
from services.analytics.domain.errors import DomainError
from services.analytics.domain.kpis import headcount_on
from services.analytics.domain.periods import period_of
from services.analytics.domain.principal import Principal
from services.analytics.domain.schemas import ForecastRequest, WorkforcePlanCreate
from services.analytics.domain.store import ScopeData, load_scope
from services.analytics.persistence.models import DepartmentDim, WorkforcePlan


CACHE_PREFIX = "analytics:forecast:"
COST_FIELDS = ("personnel_cost", "status_quo_cost")
COST_SUMMARY_FIELDS = ("personnel_cost_total", "personnel_cost_change_pct")
COST_ASSUMPTIONS = ("salary_increase_pct",)


class ForecastService:
    def __init__(self, db: Session, cache: TTLCache, audit: AuditLogger, min_group_size: int) -> None:
        self.db = db
        self.cache = cache
        self.audit = audit
        self.min_group_size = min_group_size

    # ------------------------------------------------------------------ public API
    def forecast(self, principal: Principal, req: ForecastRequest) -> dict[str, Any]:
        as_of = req.as_of or date.today()
        scope = resolve_scope(self.db, principal, req.department_id)
        if req.department_id and not self.db.get(DepartmentDim, req.department_id):
            raise DomainError("Unknown department.", status_code=404)
        include_cost = "labor_costs" in scope.metrics
        key = f"{CACHE_PREFIX}{scope.key}|{as_of.isoformat()}|{req.json(exclude={'as_of', 'department_id'}, sort_keys=True)}"
        result = self.cache.get(key)
        if result is None:
            result = self._compute(scope.department_id, req, as_of, include_cost)
            self.cache.set(key, result)
        return result

    def save_plan(self, principal: Principal, req: WorkforcePlanCreate) -> dict[str, Any]:
        result = self.forecast(principal, req)
        plan = WorkforcePlan(
            name=req.name,
            department_id=result["scope"]["department_id"],
            horizon_months=req.horizon_months,
            as_of=result["as_of"],
            assumptions_json=json.dumps(result["assumptions"]),
            summary_json=json.dumps(result["summary"]),
            created_by=principal.username,
        )
        self.db.add(plan)
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service="analytics-service",
            action="WORKFORCE_PLAN_SAVED",
            resource=f"workforce_plan:{plan.id}",
            details={"department_id": plan.department_id, "horizon_months": plan.horizon_months},
        )
        return self._serialize_plan(plan)

    def list_plans(self) -> list[dict[str, Any]]:
        plans = self.db.query(WorkforcePlan).order_by(WorkforcePlan.created_at.desc()).all()
        return [self._serialize_plan(p) for p in plans]

    # ------------------------------------------------------------------ computation
    def _assumptions(self, data: ScopeData, org: ScopeData, closed: list[str], as_of: date) -> tuple[fc.Assumptions, list[fc.MonthPoint]]:
        history = fc.monthly_history(data.facts, data.attendance, data.payroll, data.revenue, closed)
        a = fc.derive_assumptions(history)
        if data.is_organisation:
            return a, history
        org_history = fc.monthly_history(org.facts, org.attendance, org.payroll, org.revenue, closed)
        org_a = fc.derive_assumptions(org_history)
        # Business objectives and pay policy are set for the whole company.
        a.revenue_growth_pct, a.productivity_gain_pct = org_a.revenue_growth_pct, org_a.productivity_gain_pct
        a.salary_increase_pct, a.cost_seasonality = org_a.salary_increase_pct, org_a.cost_seasonality
        a.sources.update({k: f"organisation {org_a.sources[k]}" for k in ("revenue_growth_pct", "productivity_gain_pct", "salary_increase_pct")})
        small = headcount_on(data.facts, as_of) < self.min_group_size
        if small:
            a.annual_attrition_pct = org_a.annual_attrition_pct
            a.sources["annual_attrition_pct"] = "organisation historical (department below privacy threshold)"
            a.base_cost_per_employee = None
        else:
            dept_salary = fc.mean_salary(fc.active_on(data.facts, as_of))
            org_salary = fc.mean_salary(fc.active_on(org.facts, as_of))
            a.base_cost_per_employee = (
                org_a.base_cost_per_employee * dept_salary / org_salary
                if org_a.base_cost_per_employee and dept_salary and org_salary
                else None
            )
        return a, history

    def _compute(self, department_id: str | None, req: ForecastRequest, as_of: date, include_cost: bool) -> dict[str, Any]:
        closed = fc.closed_history_periods(as_of)
        org = load_scope(self.db, None, closed)
        data = org if department_id is None else load_scope(self.db, department_id, closed)
        a, history = self._assumptions(data, org, closed, as_of)
        fc.apply_overrides(a, req.overrides())

        start = headcount_on(data.facts, as_of)
        rows = fc.project(a, start, period_of(as_of), req.horizon_months, closed[-1])
        summary = fc.summarize(rows, start, a, history)
        accuracy = fc.backtest(data.facts, data.attendance, data.payroll, data.revenue, closed)

        by_department = []
        if department_id is None:
            for dept_id, name in sorted(data.names.items(), key=lambda kv: kv[1]):
                dept = load_scope(self.db, dept_id, closed)
                if headcount_on(dept.facts, as_of) == 0:
                    continue
                da, dh = self._assumptions(dept, org, closed, as_of)
                fc.apply_overrides(da, req.overrides())
                d_start = headcount_on(dept.facts, as_of)
                d_rows = fc.project(da, d_start, period_of(as_of), req.horizon_months, closed[-1])
                d_sum = fc.summarize(d_rows, d_start, da, dh)
                by_department.append({
                    "department_id": dept_id,
                    "department_name": name,
                    "current_headcount": d_start,
                    "required_headcount_end": d_sum["required_headcount_end"],
                    "status_quo_headcount_end": d_sum["status_quo_headcount_end"],
                    "total_planned_hires": d_sum["total_planned_hires"],
                    "annual_attrition_pct": round(da.annual_attrition_pct, 1),
                    "attrition_source": da.sources["annual_attrition_pct"],
                    "personnel_cost_total": d_sum["personnel_cost_total"],
                })

        assumptions = a.public()
        if not include_cost:
            rows = [{k: v for k, v in r.items() if k not in COST_FIELDS} for r in rows]
            summary = {k: v for k, v in summary.items() if k not in COST_SUMMARY_FIELDS}
            assumptions = {k: v for k, v in assumptions.items() if k not in COST_ASSUMPTIONS}
            accuracy = {k: v for k, v in accuracy.items() if k != "cost_mape_pct"}
            by_department = [{k: v for k, v in r.items() if k != "personnel_cost_total"} for r in by_department]
        cost_suppressed = include_cost and department_id is not None and a.base_cost_per_employee is None

        return {
            "as_of": as_of.isoformat(),
            "scope": {
                "level": "DEPARTMENT" if department_id else "ORGANIZATION",
                "department_id": department_id,
                "department_name": data.names.get(department_id) if department_id else None,
            },
            "horizon_months": req.horizon_months,
            "includes_cost": include_cost and not cost_suppressed,
            "cost_suppressed": cost_suppressed,
            "assumptions": assumptions,
            "summary": summary,
            "history": [
                {"period": p.period, "headcount": p.headcount, **({"labor_cost": p.labor_cost} if include_cost else {})}
                for p in history[-fc.LOOKBACK_MONTHS:]
            ],
            "forecast": rows,
            "by_department": by_department,
            "accuracy": accuracy,
            "method": "Stock-and-flow: demand scales today's headcount by revenue growth net of productivity; "
            "supply applies monthly attrition and the historical hiring pace; cost adds the January salary review "
            "and the payroll seasonality measured in the last 12 months.",
        }

    @staticmethod
    def _serialize_plan(plan: WorkforcePlan) -> dict[str, Any]:
        return {
            "id": plan.id,
            "name": plan.name,
            "department_id": plan.department_id,
            "horizon_months": plan.horizon_months,
            "as_of": plan.as_of,
            "assumptions": json.loads(plan.assumptions_json),
            "summary": json.loads(plan.summary_json),
            "created_by": plan.created_by,
            "created_at": plan.created_at.isoformat(),
        }
