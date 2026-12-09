"""3.2.5 Scenario Analysis & Decision Support.

Builds the simulation inputs from the analytics store (the same measured assumptions as 3.2.2), runs the
baseline and the scenario, and adds decision support: business impact against "carry on as now", warnings
from legal, skills and recruiting-capacity rules, saved scenarios and a side-by-side comparison.

Access: HR and System Admin only. Scenarios combine pay, reductions and restructuring, which are confidential
until decided. Saving a scenario is audited (SEC-07). The results support a decision; they make none.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from statistics import mean
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from services.analytics.domain import attrition_features as af
from services.analytics.domain import forecasting as fc
from services.analytics.domain import scenarios as sc
from services.analytics.domain.attrition_service import AttritionService
from services.analytics.domain.errors import DomainError
from services.analytics.domain.kpis import EMPLOYER_SGK_RATE, headcount_on, is_active
from services.analytics.domain.periods import parse_date, period_of
from services.analytics.domain.principal import Principal
from services.analytics.domain.schemas import ScenarioCreate, ScenarioRequest
from services.analytics.domain.skills_service import SkillsService
from services.analytics.domain.store import load_scope
from services.analytics.persistence.models import ScenarioRecord


CACHE_PREFIX = "analytics:scenario:"
RECRUITMENT_COST_MONTHS = 1.5  # advertising, assessment and onboarding time, in months of the role's gross pay
HIRING_CAPACITY_MULTIPLE = 2.0
MAX_COMPARE = 4
DISCLAIMER = (
    "Scenario results are estimates from historical patterns and the assumptions shown. They support a decision; "
    "reductions, restructuring and pay changes still need legal review, consultation and management approval."
)

TEMPLATES = [
    {
        "key": "hiring_freeze",
        "name": "Hiring freeze for six months",
        "description": "No new hires anywhere for six months; candidates already in the pipeline still join.",
        "request": {"horizon_months": 12, "recruitment_plans": [
            {"department_id": d, "mode": "FIXED", "monthly_hires": 0, "time_to_fill_months": 2} for d in ("dept-eng", "dept-fin", "dept-hr", "dept-exec")]},
    },
    {
        "key": "growth_push",
        "name": "Engineering grows to meet demand",
        "description": "60% revenue growth (history: about 40%); Engineering hires whatever closes the gap to demand after a two-month time to fill.",
        "request": {"horizon_months": 12, "revenue_growth_pct": 60, "recruitment_plans": [
            {"department_id": "dept-eng", "mode": "MEET_DEMAND", "time_to_fill_months": 2}]},
    },
    {
        "key": "merge_hr_fin",
        "name": "Merge HR into Finance",
        "description": "HR moves into Finance & Payroll in month 3; two duplicate positions are removed.",
        "request": {"horizon_months": 12, "restructurings": [
            {"from_department_id": "dept-hr", "to_department_id": "dept-fin", "month": 3, "eliminated_positions": 2, "productivity_loss_pct": 15}]},
    },
    {
        "key": "pay_equity",
        "name": "Pay equity to 90% of the median",
        "description": "Everyone paid below 90% of their department median is raised to it; retention effect from the attrition model.",
        "request": {"horizon_months": 12, "pay_equity": {"target_pct": 90}},
    },
    {
        "key": "cost_cut",
        "name": "Reduce Engineering by 15",
        "description": "Fifteen roles in Engineering are cut in month 2; demand is unchanged.",
        "request": {"horizon_months": 12, "workforce_changes": [{"department_id": "dept-eng", "change": -15, "month": 2}]},
    },
]


@dataclass
class Inputs:
    as_of: date
    depts: list[sc.DeptInput]
    econ: sc.Economy
    org_headcount: int
    names: dict[str, str]


class ScenarioService:
    def __init__(self, db: Session, cache: TTLCache, audit: AuditLogger, min_group_size: int) -> None:
        self.db = db
        self.cache = cache
        self.audit = audit
        self.min_group_size = min_group_size

    # ------------------------------------------------------------------ inputs
    def _inputs(self, req: ScenarioRequest) -> Inputs:
        as_of = date.today()
        key = f"{CACHE_PREFIX}inputs|{as_of}|{req.horizon_months}|{req.revenue_growth_pct}|{req.productivity_gain_pct}"
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        closed = fc.closed_history_periods(as_of)
        org = load_scope(self.db, None, closed)
        org_history = fc.monthly_history(org.facts, org.attendance, org.payroll, org.revenue, closed)
        org_a = fc.derive_assumptions(org_history)
        fc.apply_overrides(org_a, {"revenue_growth_pct": req.revenue_growth_pct, "productivity_gain_pct": req.productivity_gain_pct})
        recent = org_history[-fc.LOOKBACK_MONTHS:]
        fte_months = sum(p.headcount for p in recent)
        revenue = sum(p.revenue or 0.0 for p in recent)
        org_active = fc.active_on(org.facts, as_of)
        org_salary = fc.mean_salary(org_active) or 1.0
        base_cost = org_a.base_cost_per_employee or org_salary * (1 + EMPLOYER_SGK_RATE)

        depts = []
        for dept_id, name in sorted(org.names.items(), key=lambda kv: kv[1]):
            data = load_scope(self.db, dept_id, closed)
            active = fc.active_on(data.facts, as_of)
            if not active:
                continue
            history = fc.monthly_history(data.facts, data.attendance, None, None, closed)
            da = fc.derive_assumptions(history)
            small = len(active) < self.min_group_size
            gross = fc.mean_salary(active) or org_salary
            depts.append(sc.DeptInput(
                department_id=dept_id,
                name=name,
                headcount=len(active),
                cost_per_employee=base_cost * gross / org_salary,
                gross_salary=gross,
                avg_tenure_years=mean((as_of - parse_date(f.hire_date)).days / 365.25 for f in active),
                monthly_attrition=(org_a if small else da).monthly_attrition,
                monthly_hires=da.monthly_hires,
                utilization=(da.utilization_pct or org_a.utilization_pct or 85.0) / 100,
                cost_per_hire=RECRUITMENT_COST_MONTHS * gross,
            ))
        econ = sc.Economy(
            start_period=period_of(as_of),
            cost_base_period=closed[-1],
            horizon=req.horizon_months,
            salary_increase_pct=org_a.salary_increase_pct,
            seasonality=org_a.cost_seasonality,
            demand_growth=org_a.demand_growth,
            revenue_per_fte_month=revenue / fte_months if fte_months else 0.0,
        )
        inputs = Inputs(as_of=as_of, depts=depts, econ=econ, org_headcount=len(org_active), names=org.names)
        self.cache.set(key, inputs)
        return inputs

    def _check_departments(self, req: ScenarioRequest, known: set[str]) -> None:
        used = [w.department_id for w in req.workforce_changes] + [p.department_id for p in req.recruitment_plans]
        used += [x for r in req.restructurings for x in (r.from_department_id, r.to_department_id)]
        used += [c.department_id for c in req.compensation_changes if c.department_id]
        if req.pay_equity and req.pay_equity.department_id:
            used.append(req.pay_equity.department_id)
        unknown = sorted(set(used) - known)
        if unknown:
            raise DomainError(f"Unknown or empty departments: {', '.join(unknown)}.", status_code=422)
        for r in req.restructurings:
            if r.from_department_id == r.to_department_id:
                raise DomainError("A restructuring needs two different departments.", status_code=422)
        for x in (*req.workforce_changes, *req.restructurings, *req.compensation_changes):
            if x.month > req.horizon_months:
                raise DomainError(f"A lever is scheduled in month {x.month}, after the {req.horizon_months}-month horizon.", status_code=422)

    def _pay_equity(self, req: ScenarioRequest, inputs: Inputs) -> tuple[dict[str, float], dict[str, float], dict[str, Any]]:
        """Raise pay below the target share of the department median; the attrition model gives the retention effect."""
        target = req.pay_equity.target_pct / 100
        data = load_scope(self.db, None)
        ctx = af.build_context(data.facts, data.ratings, data.attendance, data.payroll or [])
        today = inputs.as_of
        active = [f for f in data.facts if is_active(f, today)]
        medians = af.department_medians(data.facts, today, ctx, today)
        before = [af.features_at(f, today, ctx, medians, today) for f in active]
        after, extra_payroll, affected = [], {}, 0
        for f, feats in zip(active, before):
            dept = feats["department_id"]
            in_scope = req.pay_equity.department_id in (None, dept)
            if in_scope and f.monthly_salary and feats["salary_ratio"] < target and medians.get(dept):
                raise_amount = (target - feats["salary_ratio"]) * medians[dept]
                extra_payroll[dept] = extra_payroll.get(dept, 0.0) + raise_amount * (1 + EMPLOYER_SGK_RATE)
                affected += 1
                after.append({**feats, "salary_ratio": target})
            else:
                after.append(feats)
        attrition = AttritionService(self.db, self.cache, self.audit, self.min_group_size)
        p_before, p_after = attrition.predict(before), attrition.predict(after)
        totals: dict[str, list[float]] = {}
        for feats, b, a in zip(before, p_before, p_after):
            t = totals.setdefault(feats["department_id"], [0.0, 0.0])
            t[0] += b
            t[1] += a
        factor = {d: (a / b if b else 1.0) for d, (b, a) in totals.items()}
        summary = {
            "target_pct": req.pay_equity.target_pct,
            "department_id": req.pay_equity.department_id,
            "employees_raised": affected,
            "monthly_cost": round(sum(extra_payroll.values()), 2),
            "expected_leavers_avoided_6m": round(sum(p_before) - sum(p_after), 2),
            "attrition_change_pct": {d: round((f - 1) * 100, 1) for d, f in factor.items() if f != 1.0},
            "method": "3.2.3 attrition model re-scored with pay at the target share of the department median. "
            "The model measures pay against colleagues; with no market pay data, an across-the-board raise has no modelled retention effect.",
        }
        if affected < self.min_group_size:
            summary["note"] = "Fewer people than the privacy threshold are affected; treat the cost as confidential."
        return extra_payroll, factor, summary

    # ------------------------------------------------------------------ run
    def run(self, principal: Principal, req: ScenarioRequest) -> dict[str, Any]:
        if not principal.is_hr:
            raise DomainError("Scenario analysis is available to HR only.", status_code=403)
        key = f"{CACHE_PREFIX}run|{date.today()}|{req.json(sort_keys=True)}"
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        inputs = self._inputs(req)
        by_id = {x.department_id: x for x in inputs.depts}
        self._check_departments(req, set(by_id))

        levers = sc.Levers(
            workforce_changes=[sc.WorkforceChange(**w.dict()) for w in req.workforce_changes],
            recruitment_plans=[sc.RecruitmentPlan(**p.dict()) for p in req.recruitment_plans],
            restructurings=[sc.Restructuring(**r.dict()) for r in req.restructurings],
            compensation_changes=[sc.CompensationChange(**c.dict()) for c in req.compensation_changes],
        )
        equity = None
        if req.pay_equity:
            levers.equity_payroll, levers.attrition_factor, equity = self._pay_equity(req, inputs)

        base_run = sc.simulate(inputs.depts, inputs.econ)
        scen_run = sc.simulate(inputs.depts, inputs.econ, levers)
        base, scen = sc.summarize(base_run), sc.summarize(scen_run)
        delta = sc.impact(scen, base)

        monthly = [
            {"period": s["period"], "required_headcount": s["required_headcount"],
             "baseline_headcount": b["headcount"], "scenario_headcount": s["headcount"],
             "baseline_cost": b["personnel_cost"], "scenario_cost": s["personnel_cost"],
             "baseline_one_off": round(b["severance_cost"] + b["recruitment_cost"], 2),
             "scenario_one_off": round(s["severance_cost"] + s["recruitment_cost"], 2),
             "baseline_shortfall_fte": b["shortfall_fte"], "scenario_shortfall_fte": s["shortfall_fte"]}
            for b, s in zip(base_run["rows"], scen_run["rows"])
        ]
        by_department = []
        for x in inputs.depts:
            k = x.department_id
            b_cost = sum(r["departments"][k]["personnel_cost"] for r in base_run["rows"])
            s_cost = sum(r["departments"][k]["personnel_cost"] for r in scen_run["rows"])
            by_department.append({
                "department_id": k, "department_name": x.name, "headcount_now": round(x.headcount),
                "baseline_headcount_end": round(base_run["rows"][-1]["departments"][k]["headcount"]),
                "scenario_headcount_end": round(scen_run["rows"][-1]["departments"][k]["headcount"]),
                "required_headcount_end": round(scen_run["rows"][-1]["departments"][k]["required_headcount"]),
                "personnel_cost_change": round(s_cost - b_cost, 2),
                "scenario_shortfall_fte_months": round(sum(r["departments"][k]["shortfall_fte"] for r in scen_run["rows"]), 1),
            })

        result = {
            "as_of": inputs.as_of.isoformat(),
            "horizon_months": req.horizon_months,
            "request": json.loads(req.json()),
            "assumptions": {
                "demand_growth_pct": round(inputs.econ.demand_growth * 100, 1),
                "salary_review_pct": round(inputs.econ.salary_increase_pct, 1),
                "revenue_per_fte_month": round(inputs.econ.revenue_per_fte_month, 2),
                "recruitment_cost": f"{RECRUITMENT_COST_MONTHS} months of the department's average gross pay per hire, unless the plan sets one",
                "severance": "one month of gross pay per year of service plus about six weeks' notice, unless the change sets one",
                "departments": [
                    {"department_id": x.department_id, "department_name": x.name, "headcount": round(x.headcount),
                     "annual_attrition_pct": round((1 - (1 - x.monthly_attrition) ** 12) * 100, 1),
                     "historical_monthly_hires": round(x.monthly_hires, 2),
                     "severance_months": sc.default_severance_months(x)}
                    for x in inputs.depts
                ],
            },
            "baseline": base,
            "scenario": scen,
            "impact": delta,
            "monthly": monthly,
            "by_department": by_department,
            "events": scen_run["events"],
            "pay_equity": equity,
            "warnings": self._warnings(principal, req, inputs, scen_run, base, scen),
            "headline": self._headline(delta),
            "disclaimer": DISCLAIMER,
        }
        self.cache.set(key, result)
        return result

    # ------------------------------------------------------------------ decision support
    @staticmethod
    def _headline(delta: dict[str, Any]) -> str:
        net = delta["net_financial_impact"]
        direction = "better" if net > 0 else ("worse" if net < 0 else "no different")
        return (
            f"Against carrying on as now, this scenario is {direction} by {abs(net):,.0f} TRY over the horizon: "
            f"total cost {delta['total_cost']:+,.0f} TRY, revenue at risk {delta['revenue_at_risk_total']:+,.0f} TRY, "
            f"headcount at the end {delta['headcount_end']:+,.0f}."
        )

    def _warnings(self, principal: Principal, req: ScenarioRequest, inputs: Inputs, run: dict[str, Any],
                  base: dict[str, Any], scen: dict[str, Any]) -> list[dict[str, Any]]:
        warnings = []
        cuts_by_month: dict[int, float] = {}
        for e in run["events"]:
            if e["type"] in ("REDUCTION", "POSITION_ELIMINATED"):
                cuts_by_month[e["month"]] = cuts_by_month.get(e["month"], 0.0) + e["employees"]
        threshold = collective_dismissal_threshold(inputs.org_headcount)
        for month, n in sorted(cuts_by_month.items()):
            if threshold is not None and n >= threshold:
                warnings.append({
                    "severity": "HIGH", "code": "COLLECTIVE_DISMISSAL",
                    "message": f"Month {month}: {n:.0f} dismissals in a workplace of {inputs.org_headcount} reach the collective dismissal "
                    f"threshold ({threshold:.0f}) of Labour Law No. 4857 Art. 29: notify the regional labour directorate and İŞKUR at "
                    "least 30 days ahead and consult employee representatives.",
                })

        reduced = sorted({e["department_id"] for e in run["events"] if e["type"] in ("REDUCTION", "POSITION_ELIMINATED")})
        if reduced:
            skills = SkillsService(self.db, self.cache, self.audit, self.min_group_size)
            for dept in reduced:
                overview = skills.overview(principal, dept)
                short = [e["competency"] for e in overview.get("expert_coverage", []) if e["shortage"]]
                if short:
                    warnings.append({
                        "severity": "MEDIUM", "code": "SKILLS_AT_RISK",
                        "message": f"{inputs.names.get(dept, dept)} already has fewer experts than it needs in {', '.join(short)}; "
                        "decide who leaves by skills, not by headcount alone (see 3.2.4).",
                    })

        by_id = {x.department_id: x for x in inputs.depts}
        for p in req.recruitment_plans:
            hist = by_id[p.department_id].monthly_hires
            limit = max(HIRING_CAPACITY_MULTIPLE * hist, hist + 2)
            hires = [r["departments"][p.department_id]["hires"] for r in run["rows"][p.time_to_fill_months:]]
            peak = max(hires) if hires else 0.0
            if peak > limit:
                warnings.append({
                    "severity": "MEDIUM", "code": "RECRUITING_CAPACITY",
                    "message": f"{by_id[p.department_id].name} would need up to {peak:.1f} hires a month against a historical {hist:.1f}; "
                    "check recruiter capacity and the candidate pipeline, or extend the timeline.",
                })

        if scen["revenue_at_risk_total"] > base["revenue_at_risk_total"] * 1.1 and scen["shortfall_fte_months"] > 1:
            warnings.append({
                "severity": "MEDIUM", "code": "CAPACITY_BELOW_DEMAND",
                "message": f"Capacity falls short of demand by {scen['shortfall_fte_months']:.0f} FTE-months "
                f"({scen['revenue_at_risk_total'] - base['revenue_at_risk_total']:+,.0f} TRY revenue at risk against the baseline).",
            })
        headcount_months = sum(r["headcount"] for r in run["rows"])
        if headcount_months and scen["excess_fte_months"] > 0.05 * headcount_months:
            warnings.append({
                "severity": "LOW", "code": "CAPACITY_ABOVE_DEMAND",
                "message": f"Staffing exceeds demand by {scen['excess_fte_months']:.0f} FTE-months; the extra cost buys capacity the plan does not need.",
            })
        if req.restructurings:
            warnings.append({
                "severity": "LOW", "code": "TRANSITION",
                "message": f"Transferred staff are assumed to work below full productivity for {sc.TRANSITION_MONTHS} months; "
                "plan handovers and communicate the change early.",
            })
        return warnings

    # ------------------------------------------------------------------ saved scenarios
    def templates(self) -> list[dict[str, Any]]:
        return TEMPLATES

    def save(self, principal: Principal, req: ScenarioCreate) -> dict[str, Any]:
        result = self.run(principal, req)
        record = ScenarioRecord(
            name=req.name, description=req.description,
            request_json=ScenarioRequest(**req.dict(exclude={"name", "description"})).json(),
            impact_json=json.dumps({"as_of": result["as_of"], "impact": result["impact"], "scenario": result["scenario"]}),
            created_by=principal.username,
        )
        self.db.add(record)
        self.db.commit()
        self.audit.record(
            actor_id=principal.username, actor_role=principal.role, service="analytics-service",
            action="SCENARIO_SAVED", resource=f"scenario:{record.id}",
            details={"name": req.name, "net_financial_impact": result["impact"]["net_financial_impact"]},
        )
        return self._record(record)

    def list_saved(self, principal: Principal) -> list[dict[str, Any]]:
        if not principal.is_hr:
            raise DomainError("Scenario analysis is available to HR only.", status_code=403)
        return [self._record(r) for r in self.db.query(ScenarioRecord).order_by(ScenarioRecord.created_at.desc())]

    def _get(self, scenario_id: str) -> ScenarioRecord:
        record = self.db.get(ScenarioRecord, scenario_id)
        if record is None:
            raise DomainError("Scenario not found.", status_code=404)
        return record

    def rerun(self, principal: Principal, scenario_id: str) -> dict[str, Any]:
        record = self._get(scenario_id)
        return {"saved": self._record(record), **self.run(principal, ScenarioRequest(**json.loads(record.request_json)))}

    def compare(self, principal: Principal, ids: list[str]) -> dict[str, Any]:
        if not principal.is_hr:
            raise DomainError("Scenario analysis is available to HR only.", status_code=403)
        ids = list(dict.fromkeys(ids))
        if not 2 <= len(ids) <= MAX_COMPARE:
            raise DomainError(f"Compare between 2 and {MAX_COMPARE} saved scenarios.", status_code=422)
        rows = []
        for i in ids:
            record = self._get(i)
            r = self.run(principal, ScenarioRequest(**json.loads(record.request_json)))
            rows.append({
                "scenario_id": record.id, "name": record.name, "description": record.description,
                "impact": r["impact"], "scenario": r["scenario"],
                "warnings": {lvl: sum(1 for w in r["warnings"] if w["severity"] == lvl) for lvl in ("HIGH", "MEDIUM", "LOW")},
            })
        baseline = r["baseline"]
        best = max(rows, key=lambda x: x["impact"]["net_financial_impact"])
        cheapest = min(rows, key=lambda x: x["scenario"]["total_cost"])
        safest = min(rows, key=lambda x: x["scenario"]["revenue_at_risk_total"])
        notes = [f"Highest net financial impact: {best['name']} ({best['impact']['net_financial_impact']:+,.0f} TRY against the baseline)."]
        if cheapest is not best:
            notes.append(f"Lowest total cost: {cheapest['name']}.")
        if safest is not best:
            notes.append(f"Lowest revenue at risk: {safest['name']}.")
        if abs(best["impact"]["net_financial_impact"]) < 0.01 * baseline["total_cost"]:
            notes.append("The best net impact is under 1% of total cost, within the model's uncertainty: "
                         "decide on the non-financial effects (skills, workload, risk) instead.")
        if best["warnings"]["HIGH"]:
            notes.append(f"{best['name']} carries high-severity warnings; resolve them before choosing it.")
        return {"baseline": baseline, "scenarios": rows, "recommendation": {"best_scenario_id": best["scenario_id"], "notes": notes},
                "disclaimer": DISCLAIMER}

    @staticmethod
    def _record(r: ScenarioRecord) -> dict[str, Any]:
        return {
            "id": r.id, "name": r.name, "description": r.description,
            "request": json.loads(r.request_json), "saved_result": json.loads(r.impact_json),
            "created_by": r.created_by, "created_at": r.created_at.isoformat(),
        }


def collective_dismissal_threshold(workforce: int) -> float | None:
    """Labour Law No. 4857 Art. 29: dismissals within one month that count as collective, by workplace size."""
    if workforce < 20:
        return None
    if workforce <= 100:
        return 10
    if workforce <= 300:
        return workforce * 0.10
    return 30
