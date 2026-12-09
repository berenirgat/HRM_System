"""Module 3 security & privacy tests (Report Table 1: SEC-01/02/07/09, PRI-02/03/06/07/08)."""

from __future__ import annotations

import re
from pathlib import Path

import jwt
from fastapi.testclient import TestClient

from platform_shared.event_bus import EventBus
from services.analytics.app import create_analytics_app
from services.analytics.persistence.database import AnalyticsBase


DASH = "/api/analytics/dashboard"


def test_sec01_02_dashboard_requires_authentication_and_an_analytics_role(env_bundle, employee_headers):
    client = env_bundle["client"]
    assert client.get(DASH).status_code == 401
    assert client.get(DASH, headers=employee_headers).status_code == 403
    assert client.post("/api/analytics/sync", headers=employee_headers).status_code == 403


def test_sec02_pri02_manager_sees_only_own_department_and_no_labour_cost(env_bundle, hr_headers, manager_headers):
    client = env_bundle["client"]
    # Before HR syncs, the manager's department is unknown to Analytics: denied, never widened to the organisation.
    assert client.get(DASH, headers=manager_headers).status_code == 403
    assert client.post("/api/analytics/sync", headers=manager_headers).status_code == 403
    assert client.post("/api/analytics/sync", headers=hr_headers).status_code == 200

    d = client.get(DASH, headers=manager_headers).json()
    assert d["scope"] == {"level": "DEPARTMENT", "department_id": "dept-eng", "department_name": "Software Engineering"}
    assert "labor_costs" not in d["kpis"] and d["restricted_metrics"] == ["labor_costs"]
    assert {r["department_id"] for r in d["kpis"]["turnover"]["by_department"]} == {"dept-eng"}
    assert client.get(f"{DASH}?department_id=dept-hr", headers=manager_headers).status_code == 403
    assert client.get(f"{DASH}/labor_costs", headers=manager_headers).status_code == 403


def test_sec02_payroll_admin_sees_headcount_and_labour_cost_only(env_bundle, payroll_headers):
    client = env_bundle["client"]
    d = client.get(DASH, headers=payroll_headers).json()
    assert set(d["kpis"]) == {"headcount", "labor_costs"}
    assert client.get(f"{DASH}/turnover", headers=payroll_headers).status_code == 403
    assert client.get(f"{DASH}/labor_costs", headers=payroll_headers).status_code == 200


def test_sec09_analytics_service_verifies_tokens_without_the_gateway(env_bundle, hr_headers):
    direct = TestClient(env_bundle["analytics_app"])
    assert direct.get("/dashboard").status_code == 401
    forged = jwt.encode({"sub": "x", "username": "x", "role": "HR_ADMIN", "type": "access", "mfa_verified": True}, "wrong-secret", algorithm="HS256")
    assert direct.get("/dashboard", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    assert direct.get("/dashboard", headers=hr_headers).status_code == 200


def test_sec07_sync_is_written_to_the_tamper_evident_audit_log(env_bundle, hr_headers):
    env_bundle["client"].post("/api/analytics/sync", headers=hr_headers)
    audit = env_bundle["audit"]
    entry = next(e for e in audit.read_recent(20) if e["action"] == "ANALYTICS_SYNC")
    assert entry["actor_id"] == "hr.admin" and entry["service"] == "analytics-service"
    assert audit.verify_chain()


def test_pri02_03_small_segments_are_suppressed(env_bundle, hr_headers, tmp_path: Path):
    """With a threshold of 10, the 6-person executive team keeps its headcount but loses every rate and cost."""
    app = create_analytics_app(
        db_url=f"sqlite:///{(tmp_path / 'k.db').as_posix()}", event_bus=EventBus(), core_hr_app=env_bundle["core_hr_app"],
        talent_app=env_bundle["talent_app"], min_group_size=10,
    )
    client = TestClient(app)
    org = client.get("/dashboard", headers=hr_headers).json()
    small = [r for r in org["kpis"]["turnover"]["by_department"] if r["headcount"] < 10]
    large = [r for r in org["kpis"]["turnover"]["by_department"] if r["headcount"] >= 10]
    assert small and all(r["suppressed"] and r["value"] is None for r in small)
    assert large and all(not r["suppressed"] and r["value"] is not None for r in large)
    for metric, field in (("absenteeism", "value"), ("labor_costs", "avg_cost_per_employee")):
        rows = {r["department_id"]: r for r in org["kpis"][metric]["by_department"]}
        assert rows["dept-exec"]["suppressed"] and rows["dept-exec"][field] is None

    exec_view = client.get("/dashboard?department_id=dept-exec", headers=hr_headers).json()
    assert exec_view["privacy"]["scope_suppressed"] is True
    assert exec_view["kpis"]["headcount"]["value"] > 0
    assert exec_view["kpis"]["turnover"] == {"value": None, "suppressed": True, "unit": "% annualised", "trend": []}
    assert exec_view["insights"] == []


def test_pri07_08_analytics_store_holds_no_personal_identifiers(env_bundle, hr_headers, tmp_path: Path):
    forbidden = re.compile(r"first_name|last_name|email|phone|national|iban|emergency|address|birth", re.I)
    columns = [f"{t.name}.{c.name}" for t in AnalyticsBase.metadata.sorted_tables for c in t.columns]
    assert not [c for c in columns if forbidden.search(c)], columns

    env_bundle["client"].post("/api/analytics/sync", headers=hr_headers)
    raw = (tmp_path / "analytics.db").read_bytes()
    for secret in (b"Ayse", b"ayse.demir@", b"Yilmaz", b"+90-532", b"11111111110", b"TR330006100519786457841326"):
        assert secret not in raw, secret


def test_pri06_analytics_never_imports_other_services():
    pattern = re.compile(r"^\s*(from|import)\s+services\.(core_hr|identity|talent|ai_workflow)", re.M)
    root = Path(__file__).resolve().parent.parent / "services" / "analytics"
    offenders = [str(p) for p in root.rglob("*.py") if pattern.search(p.read_text())]
    assert offenders == []
