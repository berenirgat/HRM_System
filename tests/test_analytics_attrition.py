"""Module 3 tests for 3.2.3 Employee Retention & Attrition Prediction (features, model, API, access, privacy, performance)."""

from __future__ import annotations

import re
import statistics
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from platform_shared.event_bus import EventBus
from services.analytics.app import create_analytics_app

from services.analytics.domain import attrition_features as af
from services.analytics.domain import attrition_model as am
from services.analytics.domain.attrition_service import RISKY_SIDE
from services.analytics.domain.errors import DomainError


A = "/api/analytics/attrition"


def _fact(emp_id, hire, *, dept="d1", salary=1000.0, end=None, kind=None):
    return SimpleNamespace(
        employee_id=emp_id, department_id=dept, position_id=None, work_arrangement="ONSITE",
        employment_status="ACTIVE" if end is None else "TERMINATED", hire_date=hire, termination_date=end,
        termination_type=kind, monthly_salary=salary, source="TEST",
    )


def _rating(emp_id, completed_on, value):
    return SimpleNamespace(employee_id=emp_id, completed_on=completed_on, overall_rating=value)


# --------------------------------------------------------------------------- features & labels on hand-made data
def test_3_2_3_features_are_point_in_time():
    facts = [_fact("a", "2024-01-15", salary=800.0), _fact("b", "2020-01-01", salary=1200.0), _fact("c", "2022-06-01", salary=1000.0)]
    ratings = [_rating("a", "2024-12-20", 3.5), _rating("a", "2025-06-20", 2.5), _rating("a", "2026-06-20", 4.5)]
    ctx = af.build_context(facts, ratings, attendance=[], payroll=[])
    day = date(2025, 12, 31)
    medians = af.department_medians(facts, day, ctx, day)
    f = af.features_at(facts[0], day, ctx, medians, day)
    assert f["tenure_months"] == pytest.approx(23.5, abs=0.1)
    assert f["first_year"] == 0.0
    assert f["salary_ratio"] == pytest.approx(0.8)  # 800 against the department median of 1000
    # The 2026 review is in the future at the snapshot date and must not leak into the features.
    assert f["last_rating"] == 2.5 and f["rating_change"] == -1.0 and f["has_rating"] == 1.0
    unrated = af.features_at(facts[1], day, ctx, medians, day)
    assert unrated["has_rating"] == 0.0 and unrated["last_rating"] == pytest.approx(ctx.mean_rating)


def test_3_2_3_labels_count_voluntary_exits_within_the_horizon_only():
    facts = [
        _fact("stays", "2020-01-01"),
        _fact("quits_soon", "2020-01-01", end="2025-05-15", kind="VOLUNTARY"),
        _fact("quits_late", "2020-01-01", end="2025-09-15", kind="VOLUNTARY"),  # after the 6-month horizon
        _fact("dismissed", "2020-01-01", end="2025-04-10", kind="INVOLUNTARY"),
        _fact("not_yet_hired", "2025-02-01"),
    ]
    ctx = af.build_context(facts, [], [], [])
    rows = af.training_rows(facts, ctx, [date(2024, 12, 31)], date(2026, 1, 1))
    labels = {r["employee_id"]: r["label"] for r in rows}
    # Involuntary exits are neither a positive nor a "stayer": dropped from that snapshot.
    assert labels == {"stays": 0, "quits_soon": 1, "quits_late": 0}


def test_3_2_3_snapshots_are_quarter_ends_with_a_full_horizon():
    periods = [f"2025-{m:02d}" for m in range(1, 13)]
    assert af.snapshot_days(periods) == [date(2025, 3, 31), date(2025, 6, 30)]
    assert af.snapshot_days([]) == []


def test_3_2_3_training_refuses_too_little_history():
    rows = [{**{c: 0.0 for c in am.COLUMNS}, "department_id": "d", "work_arrangement": "ONSITE", "label": 0, "snapshot": "2025-03-31"}]
    with pytest.raises(DomainError) as err:
        am.train(rows)
    assert err.value.status_code == 422


def test_3_2_3_explanations_never_contradict_the_value():
    assert not RISKY_SIDE["rating_change"](0.7) and RISKY_SIDE["rating_change"](-0.5)
    assert not RISKY_SIDE["salary_ratio"](1.2) and RISKY_SIDE["salary_ratio"](0.8)
    assert not RISKY_SIDE["tenure_months"](60) and RISKY_SIDE["tenure_months"](3)


# --------------------------------------------------------------------------- model card & benchmark
def test_3_2_3_model_card_reports_out_of_time_benchmark(env_bundle, hr_headers):
    card = env_bundle["client"].get(f"{A}/model", headers=hr_headers)
    assert card.status_code == 200
    c = card.json()
    assert c["algorithm"] == c["deployed_algorithm"] == "logistic_regression"
    assert set(c["benchmark"]) == {"logistic_regression", "random_forest", "gradient_boosting"}
    ev = c["evaluation"]
    assert max(ev["train_snapshots"]) < min(ev["test_snapshots"])  # trained on the past, tested on the future
    assert ev["test_positives"] > 0
    lr = c["benchmark"]["logistic_regression"]
    assert lr["roc_auc"] > 0.55  # better than chance on the synthetic history
    assert lr["lift_top_20pct"] > 1.0
    assert c["training_exits"] >= am.MIN_POSITIVES
    banned = re.compile(r"name|email|gender|age|birth|nationality|marital", re.I)
    assert not [f for f in c["features"] if banned.search(f)]
    assert c["disclaimer"]


# --------------------------------------------------------------------------- risk list (HR only, audited)
def test_3_2_3_risk_list_is_sorted_explained_and_audited(env_bundle, hr_headers):
    client = env_bundle["client"]
    r = client.get(f"{A}/risk?limit=30", headers=hr_headers)
    assert r.status_code == 200
    body = r.json()
    scores = [e["risk_score"] for e in body["employees"]]
    assert scores == sorted(scores, reverse=True) and len(scores) == 30
    assert body["total_matching"] >= 30 and body["disclaimer"]
    top = body["employees"][0]
    assert top["risk_level"] in {"HIGH", "MEDIUM"}
    assert top["top_factors"] and len(top["recommended_actions"]) == len(top["top_factors"])
    for e in body["employees"]:
        assert len(e["top_factors"]) <= 3
        assert all(f["impact"] > 0 for f in e["top_factors"])

    high = client.get(f"{A}/risk?risk_level=HIGH", headers=hr_headers).json()
    assert high["employees"] and all(e["risk_level"] == "HIGH" for e in high["employees"])
    assert client.get(f"{A}/risk?risk_level=EXTREME", headers=hr_headers).status_code == 422

    audit = env_bundle["audit"]
    viewed = [e for e in audit.read_recent(50) if e["action"] == "ATTRITION_RISK_VIEWED"]
    assert len(viewed) >= 2 and viewed[0]["actor_id"] == "hr.admin"
    assert audit.verify_chain()


def test_pri_risk_output_carries_no_personal_identifiers(env_bundle, hr_headers):
    env_bundle["client"].post("/api/analytics/sync", headers=hr_headers)
    raw = env_bundle["client"].get(f"{A}/risk?limit=500", headers=hr_headers).text
    for secret in ("Ayse", "Demir", "@", "national", "iban", "+90"):
        assert secret not in raw, secret


# --------------------------------------------------------------------------- access control
def test_sec02_attrition_role_rules(env_bundle, hr_headers, manager_headers, payroll_headers, employee_headers):
    client = env_bundle["client"]
    assert client.get(f"{A}/summary").status_code == 401
    for headers in (employee_headers, payroll_headers):
        assert client.get(f"{A}/summary", headers=headers).status_code == 403
    for path in ("/risk", "/model"):
        for headers in (manager_headers, payroll_headers, employee_headers):
            assert client.get(f"{A}{path}", headers=headers).status_code == 403
    assert client.post(f"{A}/model/train", headers=manager_headers).status_code == 403

    # Manager: own team only, aggregated, after HR has synced the department.
    assert client.get(f"{A}/summary", headers=manager_headers).status_code == 403
    client.post("/api/analytics/sync", headers=hr_headers)
    s = client.get(f"{A}/summary", headers=manager_headers).json()
    assert s["scope"]["level"] == "DEPARTMENT" and s["scope"]["department_id"] == "dept-eng"
    assert s["by_department"] == []
    assert "employees" in s and "expected_voluntary_leavers" in s and "risk_levels" in s
    assert "employee_id" not in str(s)
    assert client.get(f"{A}/summary?department_id=dept-hr", headers=manager_headers).status_code == 403


def test_pri02_small_teams_get_no_attrition_figures(env_bundle, hr_headers, tmp_path: Path):
    """With a threshold of 10, the 6-person executive team keeps its headcount but loses every attrition figure."""
    app = create_analytics_app(
        db_url=f"sqlite:///{(tmp_path / 'k.db').as_posix()}", event_bus=EventBus(), core_hr_app=env_bundle["core_hr_app"],
        talent_app=env_bundle["talent_app"], min_group_size=10,
    )
    client = TestClient(app)
    org = client.get("/attrition/summary", headers=hr_headers).json()
    assert org["scope"]["level"] == "ORGANIZATION" and not org["suppressed"]
    rows = {r["department_id"]: r for r in org["by_department"]}
    assert rows["dept-exec"]["suppressed"] and rows["dept-exec"]["employees"] > 0
    assert "expected_voluntary_leavers" not in rows["dept-exec"]
    assert not rows["dept-eng"]["suppressed"] and rows["dept-eng"]["expected_voluntary_leavers"] is not None
    assert sum(org["risk_levels"].values()) == org["employees"]

    small = client.get("/attrition/summary?department_id=dept-exec", headers=hr_headers).json()
    assert small["suppressed"] and small["top_drivers"] == []
    assert "expected_voluntary_leavers" not in small and "risk_levels" not in small
    assert client.get("/attrition/summary?department_id=nope", headers=hr_headers).status_code == 404


# --------------------------------------------------------------------------- retraining & caching
def test_3_2_3_retrain_replaces_the_active_model_and_is_audited(env_bundle, hr_headers):
    client = env_bundle["client"]
    first = client.get(f"{A}/model", headers=hr_headers).json()["model_id"]
    r = client.post(f"{A}/model/train", headers=hr_headers)
    assert r.status_code == 201
    second = r.json()["model_id"]
    assert second != first
    assert client.get(f"{A}/risk?limit=1", headers=hr_headers).json()["model_id"] == second
    trained = [e for e in env_bundle["audit"].read_recent(50) if e["action"] == "ATTRITION_MODEL_TRAINED"]
    assert any(e["actor_id"] == "hr.admin" for e in trained)


def test_rel_scores_are_cached_and_a_sync_invalidates_them(env_bundle, hr_headers):
    app = env_bundle["analytics_app"]
    client = env_bundle["client"]
    client.get(f"{A}/summary", headers=hr_headers)
    assert any(k.startswith("analytics:attrition:") for k in app.state.cache._store)
    client.post("/api/analytics/sync", headers=hr_headers)
    assert not any(k.startswith("analytics:attrition:") for k in app.state.cache._store)


# --------------------------------------------------------------------------- performance
def test_per01_attrition_summary_p95_under_300ms(env_bundle, hr_headers):
    client = env_bundle["client"]
    client.get(f"{A}/model", headers=hr_headers)  # training happens once, on first use
    timings = []
    for i in range(20):
        env_bundle["analytics_app"].state.invalidate_cache()
        # Scoring is recomputed from the store every time the cache is cold.
        start = time.perf_counter()
        assert client.get(f"{A}/summary", headers=hr_headers).status_code == 200
        timings.append((time.perf_counter() - start) * 1000)
    p95 = statistics.quantiles(timings, n=20)[18]
    assert p95 < 300, f"p95 {p95:.1f} ms"
