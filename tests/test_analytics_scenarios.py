"""Module 3 tests for 3.2.5 Scenario Analysis & Decision Support (engine, API, decision support, access, performance)."""

from __future__ import annotations

import statistics
import time

import pytest

from services.analytics.domain import scenarios as sc
from services.analytics.domain.scenario_service import collective_dismissal_threshold


SIM = "/api/analytics/scenarios/simulate"


def _dept(k, hc=100, cost=1000.0, attrition=0.0, hires=0.0, tenure=4.0):
    return sc.DeptInput(department_id=k, name=k, headcount=hc, cost_per_employee=cost, gross_salary=800.0,
                        avg_tenure_years=tenure, monthly_attrition=attrition, monthly_hires=hires, utilization=1.0, cost_per_hire=500.0)


def _econ(horizon=12, growth=0.0, revenue=2000.0):
    return sc.Economy(start_period="2026-12", cost_base_period="2026-12", horizon=horizon, salary_increase_pct=0.0,
                      seasonality={}, demand_growth=growth, revenue_per_fte_month=revenue)


# --------------------------------------------------------------------------- engine on hand-made inputs
def test_3_2_5_baseline_without_levers_is_stable():
    r = sc.summarize(sc.simulate([_dept("a")], _econ()))
    assert r["headcount_end"] == 100 and r["personnel_cost_total"] == pytest.approx(12 * 100 * 1000.0)
    assert r["revenue_at_risk_total"] == 0 and r["severance_cost_total"] == 0


def test_3_2_5_reduction_saves_payroll_but_pays_severance_and_leaves_demand_unmet():
    econ = _econ()
    base = sc.summarize(sc.simulate([_dept("a")], econ))
    levers = sc.Levers(workforce_changes=[sc.WorkforceChange("a", -10, month=1)])
    s = sc.summarize(sc.simulate([_dept("a")], econ, levers))
    assert s["headcount_end"] == 90
    assert s["personnel_cost_total"] == pytest.approx(12 * 90 * 1000.0)
    assert s["severance_cost_total"] == pytest.approx(10 * 800.0 * sc.default_severance_months(_dept("a")))  # (4 years + 1.5) months of gross pay
    assert s["shortfall_fte_months"] == pytest.approx(120.0)
    assert s["revenue_at_risk_total"] == pytest.approx(120 * 2000.0)
    delta = sc.impact(s, base)
    assert delta["net_financial_impact"] == pytest.approx(12 * 10 * 1000.0 - s["severance_cost_total"] - 120 * 2000.0)


def test_3_2_5_hiring_freeze_starts_after_the_time_to_fill():
    depts = [_dept("a", attrition=0.01, hires=1.0)]
    plan = sc.Levers(recruitment_plans=[sc.RecruitmentPlan("a", "FIXED", monthly_hires=0, time_to_fill_months=2)])
    rows = sc.simulate(depts, _econ(), plan)["rows"]
    assert [r["hires"] for r in rows[:3]] == [1.0, 1.0, 0.0]  # candidates already in the pipeline still join


def test_3_2_5_meet_demand_hires_close_the_gap():
    depts = [_dept("a", attrition=0.01)]
    plan = sc.Levers(recruitment_plans=[sc.RecruitmentPlan("a", "MEET_DEMAND", time_to_fill_months=0)])
    s = sc.summarize(sc.simulate(depts, _econ(growth=0.10), plan))
    assert s["shortfall_fte_months"] == pytest.approx(0.0, abs=0.01)
    assert s["headcount_end"] == 110
    assert s["recruitment_cost_total"] == pytest.approx(s["total_hires"] * 500.0, rel=0.02)


def test_3_2_5_merger_moves_people_work_and_hiring_pace():
    depts = [_dept("hr", hc=20, cost=900.0, hires=0.5), _dept("fin", hc=30, hires=0.5)]
    levers = sc.Levers(restructurings=[sc.Restructuring("hr", "fin", employees=None, month=1, eliminated_positions=2, productivity_loss_pct=0)])
    out = sc.simulate(depts, _econ(), levers)
    first = out["rows"][0]["departments"]
    assert first["hr"]["headcount"] == 0 and first["hr"]["hires"] == 0  # the merged department stops hiring
    assert first["fin"]["hires"] == pytest.approx(1.0)  # it inherits HR's hiring pace
    assert first["fin"]["required_headcount"] == pytest.approx(48.0)  # HR's work moved, two duplicate posts removed
    assert [e["type"] for e in out["events"]] == ["TRANSFER_IN", "POSITION_ELIMINATED"]


def test_3_2_5_transfer_costs_productivity_for_three_months():
    depts = [_dept("a", hc=10), _dept("b", hc=10)]
    levers = sc.Levers(restructurings=[sc.Restructuring("a", "b", employees=5, month=1, productivity_loss_pct=20)])
    rows = sc.simulate(depts, _econ(), levers)["rows"]
    shortfall = [r["departments"]["b"]["shortfall_fte"] for r in rows]
    assert shortfall[:3] == [1.0, 1.0, 1.0] and shortfall[3] == 0.0


def test_3_2_5_raise_applies_from_its_month():
    levers = sc.Levers(compensation_changes=[sc.CompensationChange(None, 10.0, month=7)])
    rows = sc.simulate([_dept("a")], _econ(), levers)["rows"]
    assert rows[5]["personnel_cost"] == pytest.approx(100_000.0) and rows[6]["personnel_cost"] == pytest.approx(110_000.0)


def test_3_2_5_collective_dismissal_thresholds_follow_labour_law_art_29():
    assert collective_dismissal_threshold(19) is None
    assert collective_dismissal_threshold(80) == 10
    assert collective_dismissal_threshold(200) == pytest.approx(20)
    assert collective_dismissal_threshold(500) == 30


# --------------------------------------------------------------------------- API
def test_3_2_5_templates_run_and_report_impact(env_bundle, hr_headers):
    client = env_bundle["client"]
    templates = client.get("/api/analytics/scenarios/templates", headers=hr_headers).json()
    assert {t["key"] for t in templates} >= {"hiring_freeze", "growth_push", "merge_hr_fin", "pay_equity", "cost_cut"}
    freeze = client.post(SIM, headers=hr_headers, json=next(t for t in templates if t["key"] == "hiring_freeze")["request"]).json()
    assert freeze["impact"]["total_hires"] < 0 and freeze["impact"]["recruitment_cost_total"] < 0
    assert freeze["impact"]["net_financial_impact"] == pytest.approx(-freeze["impact"]["total_cost"] - freeze["impact"]["revenue_at_risk_total"], abs=1)
    assert len(freeze["monthly"]) == 12 and freeze["headline"] and freeze["disclaimer"]
    assert {d["department_id"] for d in freeze["by_department"]} == {"dept-eng", "dept-fin", "dept-hr", "dept-exec"}


def test_3_2_5_large_reduction_raises_legal_and_skills_warnings(env_bundle, hr_headers):
    r = env_bundle["client"].post(SIM, headers=hr_headers, json={"workforce_changes": [{"department_id": "dept-eng", "change": -20, "month": 2}]}).json()
    codes = {w["code"]: w["severity"] for w in r["warnings"]}
    assert codes["COLLECTIVE_DISMISSAL"] == "HIGH"
    assert "CAPACITY_BELOW_DEMAND" in codes
    assert r["scenario"]["severance_cost_total"] > 0
    assert r["impact"]["revenue_at_risk_total"] > 0


def test_3_2_5_growth_plan_flags_recruiting_capacity(env_bundle, hr_headers):
    body = {"revenue_growth_pct": 80, "recruitment_plans": [{"department_id": "dept-eng", "mode": "MEET_DEMAND", "time_to_fill_months": 1}]}
    r = env_bundle["client"].post(SIM, headers=hr_headers, json=body).json()
    assert r["impact"]["revenue_at_risk_total"] < 0 and r["impact"]["headcount_end"] > 0
    assert any(w["code"] == "RECRUITING_CAPACITY" for w in r["warnings"])


def test_3_2_5_pay_equity_uses_the_attrition_model(env_bundle, hr_headers):
    r = env_bundle["client"].post(SIM, headers=hr_headers, json={"pay_equity": {"target_pct": 95}}).json()
    pe = r["pay_equity"]
    assert pe["employees_raised"] > 0 and pe["monthly_cost"] > 0
    assert pe["expected_leavers_avoided_6m"] > 0  # pay closer to peers lowers the modelled exit probability
    assert r["impact"]["personnel_cost_total"] > 0 and r["impact"]["expected_leavers"] < 0


def test_3_2_5_invalid_scenarios_are_rejected(env_bundle, hr_headers):
    client = env_bundle["client"]
    assert client.post(SIM, headers=hr_headers, json={"workforce_changes": [{"department_id": "nope", "change": -1}]}).status_code == 422
    assert client.post(SIM, headers=hr_headers, json={"restructurings": [{"from_department_id": "dept-hr", "to_department_id": "dept-hr"}]}).status_code == 422
    assert client.post(SIM, headers=hr_headers, json={"horizon_months": 6, "compensation_changes": [{"raise_pct": 5, "month": 9}]}).status_code == 422
    assert client.post(SIM, headers=hr_headers, json={"recruitment_plans": [{"department_id": "dept-eng", "mode": "RANDOM"}]}).status_code == 422


def test_3_2_5_save_list_rerun_and_compare(env_bundle, hr_headers):
    client = env_bundle["client"]
    a = client.post("/api/analytics/scenarios", headers=hr_headers, json={"name": "Freeze", "recruitment_plans": [{"department_id": "dept-eng", "mode": "FIXED", "monthly_hires": 0}]})
    b = client.post("/api/analytics/scenarios", headers=hr_headers, json={"name": "Cut", "workforce_changes": [{"department_id": "dept-eng", "change": -20, "month": 1}]})
    assert a.status_code == b.status_code == 201
    ids = [a.json()["id"], b.json()["id"]]
    assert [s["name"] for s in client.get("/api/analytics/scenarios", headers=hr_headers).json()][:2] == ["Cut", "Freeze"]
    rerun = client.get(f"/api/analytics/scenarios/{ids[0]}", headers=hr_headers).json()
    assert rerun["saved"]["name"] == "Freeze" and "impact" in rerun
    c = client.post("/api/analytics/scenarios/compare", headers=hr_headers, json={"scenario_ids": ids}).json()
    best = max(c["scenarios"], key=lambda x: x["impact"]["net_financial_impact"])
    assert c["recommendation"]["best_scenario_id"] == best["scenario_id"]
    cut = next(x for x in c["scenarios"] if x["name"] == "Cut")
    assert cut["warnings"]["HIGH"] >= 1
    assert client.post("/api/analytics/scenarios/compare", headers=hr_headers, json={"scenario_ids": ids[:1]}).status_code == 422
    assert client.get("/api/analytics/scenarios/missing", headers=hr_headers).status_code == 404
    saved = [e for e in env_bundle["audit"].read_recent(30) if e["action"] == "SCENARIO_SAVED"]
    assert len(saved) == 2 and env_bundle["audit"].verify_chain()


def test_sec02_scenarios_are_hr_only(env_bundle, manager_headers, payroll_headers, employee_headers):
    client = env_bundle["client"]
    assert client.post(SIM, json={}).status_code == 401
    for headers in (manager_headers, payroll_headers, employee_headers):
        assert client.post(SIM, headers=headers, json={}).status_code == 403
        assert client.get("/api/analytics/scenarios", headers=headers).status_code == 403


def test_per01_scenario_p95_under_300ms_without_cache(env_bundle, hr_headers):
    client = env_bundle["client"]
    body = {"workforce_changes": [{"department_id": "dept-eng", "change": -5, "month": 2}],
            "restructurings": [{"from_department_id": "dept-hr", "to_department_id": "dept-fin", "month": 3}]}
    timings = []
    for _ in range(20):
        env_bundle["analytics_app"].state.invalidate_cache()
        start = time.perf_counter()
        assert client.post(SIM, headers=hr_headers, json=body).status_code == 200
        timings.append((time.perf_counter() - start) * 1000)
    p95 = statistics.quantiles(timings, n=20)[18]
    assert p95 < 300, f"p95 {p95:.1f} ms"
