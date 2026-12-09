"""Module 3 tests for 3.2.2 Workforce Planning & Forecasting (model, API, access, privacy, performance)."""

from __future__ import annotations

import statistics
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from platform_shared.event_bus import EventBus, EventEnvelope
from services.analytics.app import create_analytics_app
from services.analytics.domain import forecasting as fc
from services.analytics.domain.periods import period_range


FORECAST = "/api/analytics/workforce-planning/forecast"
PLANS = "/api/analytics/workforce-planning/plans"


def _assumptions(**overrides) -> fc.Assumptions:
    values = dict(
        revenue_growth_pct=21.0, productivity_gain_pct=10.0, salary_increase_pct=10.0, annual_attrition_pct=0.0,
        monthly_hires=0.0, utilization_pct=90.0, base_cost_per_employee=1000.0, cost_seasonality={6: 1.5},
    )
    values.update(overrides)
    return fc.Assumptions(**values)


# --------------------------------------------------------------------------- model on hand-made inputs
def test_3_2_2_demand_grows_with_revenue_net_of_productivity():
    a = _assumptions()
    assert a.demand_growth == pytest.approx(0.10)  # 1.21 / 1.10 - 1
    rows = fc.project(a, 100, "2026-12", 12, "2026-12")
    assert rows[-1]["period"] == "2027-12"
    assert rows[-1]["required_headcount"] == pytest.approx(110.0)
    assert rows[-1]["status_quo_headcount"] == 100.0  # no hiring, no attrition
    assert sum(r["planned_hires"] for r in rows) == pytest.approx(10.0, abs=0.1)
    assert all(r["planned_headcount"] == r["required_headcount"] for r in rows)


def test_3_2_2_hiring_plan_replaces_leavers_and_status_quo_shrinks():
    a = _assumptions(revenue_growth_pct=10.0, productivity_gain_pct=10.0, annual_attrition_pct=12.0, monthly_hires=0.0)
    rows = fc.project(a, 100, "2026-12", 12, "2026-12")
    leavers = sum(r["expected_leavers"] for r in rows)
    assert rows[-1]["status_quo_headcount"] == pytest.approx(88.0, abs=0.1)  # 12% a year leave, nobody replaced
    assert rows[-1]["planned_headcount"] == pytest.approx(100.0)  # flat demand
    assert sum(r["planned_hires"] for r in rows) == pytest.approx(leavers, abs=0.2)  # hires only replace leavers


def test_3_2_2_cost_applies_january_raise_and_seasonality():
    a = _assumptions()
    assert fc.cost_per_employee(a, "2026-12", "2027-01") == pytest.approx(1100.0)  # raise from January
    assert fc.cost_per_employee(a, "2026-12", "2027-06") == pytest.approx(1650.0)  # June bonus index 1.5
    assert fc.cost_per_employee(a, "2026-12", "2028-02") == pytest.approx(1210.0)  # two Januaries
    rows = fc.project(a, 100, "2026-12", 1, "2026-12")
    assert rows[0]["capacity_hours"] == round(rows[0]["planned_headcount"] * 21 * 8 * 0.9)  # 21 working days in Jan 2027


def test_3_2_2_assumptions_are_measured_from_history():
    periods = period_range("2026-12", 24)
    history = [
        fc.MonthPoint(
            period=p, headcount=100, separations=1, hires=1,
            labor_cost=(100.0 if p < "2026-01" else 110.0) * 100, employees_paid=100,
            revenue=1000.0 if p < "2026-01" else 1200.0, hours=7200.0, scheduled_days=1000.0,
        )
        for p in periods
    ]
    a = fc.derive_assumptions(history)
    assert a.revenue_growth_pct == pytest.approx(20.0)
    assert a.productivity_gain_pct == pytest.approx(20.0)  # same headcount, 20% more revenue each
    assert a.demand_growth == pytest.approx(0.0)
    assert a.annual_attrition_pct == pytest.approx((1 - 0.99 ** 12) * 100)
    assert a.monthly_hires == 1.0
    assert a.salary_increase_pct == pytest.approx(10.0)
    assert a.base_cost_per_employee == pytest.approx(110.0)
    assert sorted(a.cost_seasonality) == list(range(1, 13))
    assert all(v == pytest.approx(1.0) for v in a.cost_seasonality.values())  # flat pay, no seasonality
    assert a.utilization_pct == pytest.approx(90.0)
    assert set(a.sources.values()) == {"historical"}

    fc.apply_overrides(a, {"revenue_growth_pct": 32.0, "salary_increase_pct": None})
    assert a.revenue_growth_pct == 32.0 and a.sources["revenue_growth_pct"] == "user"
    assert a.sources["salary_increase_pct"] == "historical"


# --------------------------------------------------------------------------- API
def test_3_2_2_default_forecast_continues_the_historical_trend(env_bundle, hr_headers):
    res = env_bundle["client"].post(FORECAST, headers=hr_headers, json={})
    assert res.status_code == 200, res.text
    f = res.json()
    assert f["scope"]["level"] == "ORGANIZATION" and f["includes_cost"] is True
    assert set(f["assumptions"]["sources"].values()) == {"historical"}
    assert len(f["forecast"]) == 12 and len(f["history"]) == 12
    s = f["summary"]
    assert s["required_headcount_end"] >= s["current_headcount"]  # the baseline company is growing
    assert s["planned_headcount_end"] == s["required_headcount_end"]
    assert s["total_planned_hires"] == round(sum(r["planned_hires"] for r in f["forecast"]))
    assert s["personnel_cost_total"] == pytest.approx(sum(r["personnel_cost"] for r in f["forecast"]), rel=1e-6)
    assert {d["department_id"] for d in f["by_department"]} >= {"dept-eng", "dept-hr", "dept-fin"}
    assert f["accuracy"]["backtest_months"] == 6
    assert f["accuracy"]["headcount_mape_pct"] < 5 and f["accuracy"]["cost_mape_pct"] < 10


def test_3_2_2_business_objectives_change_the_plan(env_bundle, hr_headers):
    client = env_bundle["client"]
    base = client.post(FORECAST, headers=hr_headers, json={"revenue_growth_pct": 10, "productivity_gain_pct": 10}).json()
    growth = client.post(FORECAST, headers=hr_headers, json={"revenue_growth_pct": 40, "productivity_gain_pct": 10, "horizon_months": 24}).json()
    assert base["summary"]["required_headcount_end"] == base["summary"]["current_headcount"]  # flat demand
    assert growth["assumptions"]["sources"]["revenue_growth_pct"] == "user"
    assert len(growth["forecast"]) == 24
    assert growth["summary"]["required_headcount_end"] > base["summary"]["required_headcount_end"]
    assert growth["summary"]["total_planned_hires"] > base["summary"]["total_planned_hires"]
    assert client.post(FORECAST, headers=hr_headers, json={"horizon_months": 30}).status_code == 422
    assert client.post(FORECAST, headers=hr_headers, json={"revenue_growth_pct": 500}).status_code == 422
    assert client.post(FORECAST, headers=hr_headers, json={"department_id": "dept-nope"}).status_code == 404


def test_3_2_2_department_forecast_uses_company_objectives(env_bundle, hr_headers):
    f = env_bundle["client"].post(FORECAST, headers=hr_headers, json={"department_id": "dept-eng"}).json()
    assert f["scope"]["department_id"] == "dept-eng" and f["by_department"] == []
    assert f["assumptions"]["sources"]["revenue_growth_pct"] == "organisation historical"
    assert f["assumptions"]["sources"]["annual_attrition_pct"] == "historical"  # big enough for its own rate
    assert f["includes_cost"] is True and f["forecast"][0]["personnel_cost"] > 0


def test_3_2_2_plans_are_saved_audited_and_listed(env_bundle, hr_headers, payroll_headers, manager_headers):
    client = env_bundle["client"]
    saved = client.post(PLANS, headers=hr_headers, json={"name": "FY27 base case", "revenue_growth_pct": 25})
    assert saved.status_code == 201, saved.text
    plan = saved.json()
    assert plan["assumptions"]["sources"]["revenue_growth_pct"] == "user" and plan["summary"]["total_planned_hires"] >= 0
    assert [p["name"] for p in client.get(PLANS, headers=payroll_headers).json()] == ["FY27 base case"]
    assert client.post(PLANS, headers=payroll_headers, json={"name": "x"}).status_code == 403
    assert client.get(PLANS, headers=manager_headers).status_code == 403
    audit = env_bundle["audit"]
    assert any(e["action"] == "WORKFORCE_PLAN_SAVED" for e in audit.read_recent(20)) and audit.verify_chain()


# --------------------------------------------------------------------------- access & privacy
def test_sec02_pri02_manager_forecasts_own_department_without_cost(env_bundle, hr_headers, manager_headers, employee_headers):
    client = env_bundle["client"]
    assert client.post(FORECAST, headers=employee_headers, json={}).status_code == 403
    client.post("/api/analytics/sync", headers=hr_headers)
    f = client.post(FORECAST, headers=manager_headers, json={}).json()
    assert f["scope"]["department_id"] == "dept-eng" and f["includes_cost"] is False
    assert all("personnel_cost" not in r and "status_quo_cost" not in r for r in f["forecast"])
    assert "personnel_cost_total" not in f["summary"] and "salary_increase_pct" not in f["assumptions"]
    assert "cost_mape_pct" not in f["accuracy"] and all("labor_cost" not in h for h in f["history"])
    assert client.post(FORECAST, headers=manager_headers, json={"department_id": "dept-hr"}).status_code == 403


def test_pri02_03_small_department_gets_no_cost_and_borrows_the_company_attrition(env_bundle, hr_headers, tmp_path: Path):
    app = create_analytics_app(
        db_url=f"sqlite:///{(tmp_path / 'k.db').as_posix()}", event_bus=EventBus(), core_hr_app=env_bundle["core_hr_app"],
        talent_app=env_bundle["talent_app"], min_group_size=10,
    )
    client = TestClient(app)
    f = client.post("/workforce-planning/forecast", headers=hr_headers, json={"department_id": "dept-exec"}).json()
    assert f["cost_suppressed"] is True and f["includes_cost"] is False
    assert all(r["personnel_cost"] is None for r in f["forecast"])
    assert f["assumptions"]["sources"]["annual_attrition_pct"].startswith("organisation")
    org = client.post("/workforce-planning/forecast", headers=hr_headers, json={}).json()
    exec_row = next(d for d in org["by_department"] if d["department_id"] == "dept-exec")
    assert exec_row["personnel_cost_total"] is None and exec_row["attrition_source"].startswith("organisation")


# --------------------------------------------------------------------------- performance
def test_per06_forecast_is_cached_and_invalidated_by_events(env_bundle, hr_headers):
    client = env_bundle["client"]
    cache = env_bundle["analytics_app"].state.cache
    first = client.post(FORECAST, headers=hr_headers, json={}).json()
    hits = cache.hits
    assert client.post(FORECAST, headers=hr_headers, json={}).json() == first and cache.hits == hits + 1
    env_bundle["bus"].publish(EventEnvelope(
        event_type="EmployeeCreated", producer="core-hr-service",
        payload={"employee_id": "emp-fc", "employee_number": "NX-8", "department_id": "dept-hr", "position_id": None, "work_arrangement": "HYBRID", "hire_date": "2026-01-02"},
    ))
    after = client.post(FORECAST, headers=hr_headers, json={}).json()
    assert after["summary"]["current_headcount"] == first["summary"]["current_headcount"] + 1


def test_per01_forecast_p95_under_300ms_without_cache(env_bundle, hr_headers):
    client = env_bundle["client"]
    invalidate = env_bundle["analytics_app"].state.invalidate_cache
    timings = []
    for i in range(20):
        invalidate()
        start = time.perf_counter()
        res = client.post(FORECAST, headers=hr_headers, json={"horizon_months": 24 if i % 2 else 12})
        timings.append((time.perf_counter() - start) * 1000)
        assert res.status_code == 200
    p95 = statistics.quantiles(timings, n=20)[18]
    assert p95 < 300, f"p95 {p95:.1f} ms"
