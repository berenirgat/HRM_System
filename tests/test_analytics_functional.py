"""Module 3 functional tests: 3.2.1 HR Analytics Dashboard (formulas, API, live events, REST sync)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace as Row
from typing import Any

import pytest

from platform_shared.event_bus import EventEnvelope
from services.analytics.domain import kpis
from services.analytics.domain.periods import period_of, period_range, shift_period


DASH = "/api/analytics/dashboard"


def _window(as_of: date, months: int = 12) -> kpis.Window:
    return kpis.Window(periods=period_range(period_of(as_of), months), as_of=as_of)


# --------------------------------------------------------------------------- formulas on hand-made data
WINDOW = _window(date(2026, 12, 15))
FACTS = [
    Row(employee_id="a", department_id="d1", hire_date="2020-01-01", termination_date=None, termination_type=None, work_arrangement="REMOTE", monthly_salary=100.0),
    Row(employee_id="b", department_id="d1", hire_date="2020-01-01", termination_date="2026-06-10", termination_type="VOLUNTARY", work_arrangement="HYBRID", monthly_salary=100.0),
    Row(employee_id="c", department_id="d1", hire_date="2026-03-01", termination_date=None, termination_type=None, work_arrangement="HYBRID", monthly_salary=200.0),
    Row(employee_id="d", department_id="d1", hire_date="2025-12-01", termination_date="2026-02-01", termination_type="INVOLUNTARY", work_arrangement="ONSITE", monthly_salary=100.0),
]


def test_3_2_1_headcount_formula():
    m = kpis.headcount_metric(FACTS, WINDOW, {"d1": "Dept 1"}, min_group_size=1)
    assert m["value"] == 2  # a and c are employed on the reference day
    assert m["new_hires"] == 1  # c
    assert m["net_change"] == -1  # a, b, d on 1 January
    assert [t["value"] for t in m["trend"]] == [3, 2, 3, 3, 3, 2, 2, 2, 2, 2, 2, 2]
    assert m["work_arrangement_mix"] == {"HYBRID": 1, "REMOTE": 1}


def test_3_2_1_turnover_formula_is_annualised_over_average_headcount():
    m = kpis.turnover_metric(FACTS, WINDOW, {"d1": "Dept 1"}, min_group_size=1)
    # 2 leavers / average month-end headcount (28 / 12) * 100, window of 12 months -> no scaling
    assert m["separations"] == 2
    assert m["average_headcount"] == pytest.approx(2.3, abs=0.05)
    assert m["value"] == pytest.approx(85.7, abs=0.05)
    assert m["voluntary_rate"] == pytest.approx(42.9, abs=0.05)
    assert m["involuntary_rate"] == pytest.approx(42.9, abs=0.05)
    assert m["early_turnover_pct"] == 50.0  # d left after two months

    half_year = kpis.turnover_metric(FACTS, _window(date(2026, 12, 15), months=6), {}, min_group_size=1)
    assert half_year["separations"] == 0 and half_year["value"] == 0.0


def test_3_2_1_absenteeism_uses_closed_months_only():
    rows = [
        Row(department_id="d1", period="2026-11", scheduled_days=100.0, absence_days=5.0, sick_days=3.0, hours_worked=760.0, overtime_hours=38.0),
        Row(department_id="d1", period="2026-12", scheduled_days=50.0, absence_days=50.0, sick_days=50.0, hours_worked=0.0, overtime_hours=0.0),
    ]
    m = kpis.absenteeism_metric(rows, WINDOW, {}, {"d1": 10}, min_group_size=5)
    assert m["value"] == 5.0
    assert m["sick_share_pct"] == 60.0
    assert m["trend"][-1] == {"period": "2026-12", "value": None}  # running month left out
    p = kpis.productivity_metric(rows, None, [], [], WINDOW, scope_headcount=10, min_group_size=5)
    assert p["utilization_pct"] == 95.0  # 760 h / (100 days * 8 h)
    assert p["overtime_share_pct"] == 5.0


def test_3_2_1_recruitment_formula():
    reqs = [
        Row(requisition_id="r1", department_id="d1", status="CLOSED", opened_on="2026-01-01", filled_on="2026-01-31", headcount=1, applications=20, offers=2, hires=1),
        Row(requisition_id="r2", department_id="d1", status="CLOSED", opened_on="2026-02-01", filled_on="2026-03-12", headcount=1, applications=10, offers=1, hires=1),
        Row(requisition_id="r3", department_id="d1", status="OPEN", opened_on="2026-12-05", filled_on=None, headcount=2, applications=4, offers=0, hires=0),
    ]
    m = kpis.recruitment_metric(reqs, WINDOW, {}, {"d1": 10}, min_group_size=5)
    assert m["avg_time_to_fill_days"] == 34.5  # (30 + 39) / 2
    assert m["offer_acceptance_rate"] == pytest.approx(66.7)
    assert m["applications_per_hire"] == 15.0
    assert (m["open_requisitions"], m["open_positions"], m["avg_open_requisition_age_days"]) == (1, 2, 10)


def test_3_2_1_labor_cost_formula_ignores_the_running_payroll_month():
    payroll = [
        Row(period="2026-11", total_gross=1000.0, employer_contributions=155.0, employee_count=2, employer_contributions_estimated=False),
        Row(period="2026-12", total_gross=999_999.0, employer_contributions=0.0, employee_count=2, employer_contributions_estimated=True),
    ]
    revenue = [Row(period="2026-11", revenue=2310.0)]
    active = [f for f in FACTS if kpis.is_active(f, WINDOW.as_of)]
    m = kpis.labor_cost_metric(payroll, revenue, active, WINDOW, {"d1": "Dept 1"}, min_group_size=1)
    assert (m["latest_period"], m["value"], m["avg_cost_per_employee"]) == ("2026-11", 1155.0, 577.5)
    assert m["cost_to_revenue_pct"] == 50.0
    assert m["includes_estimates"] is False
    assert m["by_department"][0]["monthly_run_rate"] == pytest.approx(300 * 1.155)


# --------------------------------------------------------------------------- dashboard API
def test_3_2_1_dashboard_returns_every_indicator_for_hr(env_bundle, hr_headers):
    res = env_bundle["client"].get(DASH, headers=hr_headers)
    assert res.status_code == 200, res.text
    d = res.json()
    assert d["scope"]["level"] == "ORGANIZATION" and d["restricted_metrics"] == []
    assert set(d["kpis"]) == {"headcount", "turnover", "absenteeism", "recruitment", "labor_costs", "productivity"}
    assert d["kpis"]["headcount"]["value"] > 50  # synthetic baseline history
    assert len(d["kpis"]["headcount"]["trend"]) == 12
    assert 0 < d["kpis"]["turnover"]["value"] < 100
    assert 0 < d["kpis"]["absenteeism"]["value"] < 10
    assert d["kpis"]["labor_costs"]["latest_period"] == shift_period(period_of(date.today()), -1)
    assert d["kpis"]["productivity"]["value"] > 0
    assert {r["department_id"] for r in d["kpis"]["headcount"]["by_department"]} >= {"dept-eng", "dept-hr", "dept-fin"}
    assert isinstance(d["insights"], list)


def test_3_2_1_single_metric_department_filter_and_validation(env_bundle, hr_headers):
    client = env_bundle["client"]
    one = client.get(f"{DASH}/turnover?months=6", headers=hr_headers)
    assert one.status_code == 200 and one.json()["metric"] == "turnover" and len(one.json()["kpi"]["trend"]) == 6
    eng = client.get(f"{DASH}?department_id=dept-eng", headers=hr_headers).json()
    org = client.get(DASH, headers=hr_headers).json()
    assert eng["scope"] == {"level": "DEPARTMENT", "department_id": "dept-eng", "department_name": "Software Engineering"}
    assert 0 < eng["kpis"]["headcount"]["value"] < org["kpis"]["headcount"]["value"]
    assert eng["kpis"]["labor_costs"]["unit"].startswith("TRY / month")  # salary run-rate, payroll is org-level
    assert client.get(f"{DASH}/unknown", headers=hr_headers).status_code == 404
    assert client.get(f"{DASH}?department_id=dept-nope", headers=hr_headers).status_code == 404
    assert client.get(f"{DASH}?months=48", headers=hr_headers).status_code == 422
    assert [d["id"] for d in client.get(f"{DASH}/departments", headers=hr_headers).json()]


def _headcount(client, headers, **params) -> dict[str, Any]:
    return client.get(DASH, headers=headers, params=params).json()["kpis"]


def test_3_2_1_core_hr_events_update_headcount_and_turnover(env_bundle, hr_headers):
    """EmployeeCreated / EmployeeUpdated (Table 2) flow into the dashboard without a sync."""
    client = env_bundle["client"]
    before = _headcount(client, hr_headers)
    created = client.post(
        "/api/core-hr/employees",
        headers=hr_headers,
        json={
            "first_name": "Zeynep", "last_name": "Analytics", "email": "zeynep.analytics@nexushrm.local",
            "department_id": "dept-hr", "position_id": "pos-hr-dir", "hire_date": date.today().isoformat(), "base_salary": 70000,
        },
    )
    assert created.status_code == 201, created.text
    after_hire = _headcount(client, hr_headers)
    assert after_hire["headcount"]["value"] == before["headcount"]["value"] + 1
    assert after_hire["headcount"]["new_hires"] == before["headcount"]["new_hires"] + 1

    left = client.patch(f"/api/core-hr/employees/{created.json()['id']}", headers=hr_headers, json={"employment_status": "RESIGNED"})
    assert left.status_code == 200, left.text
    after_exit = _headcount(client, hr_headers)  # the separation is dated today, so today's headcount excludes it
    assert after_exit["headcount"]["value"] == before["headcount"]["value"]
    assert after_exit["turnover"]["separations"] == before["turnover"]["separations"] + 1


def test_3_2_1_performance_event_feeds_the_rating_indicator(env_bundle, hr_headers):
    client = env_bundle["client"]
    before = _headcount(client, hr_headers)["productivity"]["ratings_count"]
    env_bundle["bus"].publish(
        EventEnvelope(
            event_type="PerformanceEvaluationCompleted",
            producer="talent-service",
            payload={"evaluation_id": "ev-x1", "employee_id": "bl-0001", "cycle_id": "c1", "overall_rating": 4.6, "completed_at": date.today().isoformat()},
        )
    )
    assert _headcount(client, hr_headers)["productivity"]["ratings_count"] == before + 1


def test_3_2_1_payroll_event_then_sync_replace_estimated_contributions(env_bundle, hr_headers, payroll_headers):
    client = env_bundle["client"]
    period = shift_period(period_of(date.today()), -1)  # a closed month, so it counts in the labour cost
    before = {t["period"]: t["value"] for t in _headcount(client, hr_headers)["labor_costs"]["trend"]}
    run = client.post("/api/core-hr/payroll/runs", headers=payroll_headers, json={"period": period, "bonuses": {}})
    assert run.status_code == 202
    detail = client.get(f"/api/core-hr/payroll/runs/{run.json()['run_id']}", headers=payroll_headers).json()

    via_event = _headcount(client, hr_headers)["labor_costs"]
    trend = {t["period"]: t["value"] for t in via_event["trend"]}
    assert via_event["includes_estimates"] is True  # the event carries no employer contribution
    assert trend[period] == pytest.approx(before[period] + detail["total_gross"] * 1.155, rel=1e-6)

    assert client.post("/api/analytics/sync", headers=hr_headers).json()["status"] == "COMPLETED"
    via_sync = _headcount(client, hr_headers)["labor_costs"]
    trend = {t["period"]: t["value"] for t in via_sync["trend"]}
    assert via_sync["includes_estimates"] is False
    assert trend[period] == pytest.approx(before[period] + detail["total_gross"] + detail["total_sgk_employer"], rel=1e-6)


def test_3_2_1_sync_loads_live_core_hr_and_talent_state(env_bundle, hr_headers):
    client = env_bundle["client"]
    res = client.post("/api/analytics/sync", headers=hr_headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "COMPLETED"
    assert body["sources"]["core_hr"]["employees"] == 5
    assert body["sources"]["talent"]["requisitions"] >= 1
    d = client.get(DASH, headers=hr_headers).json()
    assert d["data_freshness"]["employee_records_by_source"]["CORE_HR"] == 5
    assert d["data_freshness"]["last_sync"]["status"] == "COMPLETED"
