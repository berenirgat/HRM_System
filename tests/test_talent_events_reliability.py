"""Table 2 events and reliability for the Talent Service: REL-08 fault isolation, REL-09 duplicate detection,
PER-02/03 async processing, PER-06 caching and PER-01 latency (Module 2)."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from conftest import login_as
from platform_shared.event_bus import EventEnvelope
from services.talent.app import create_talent_app

T = "/api/talent"


class DownHttp:
    """Stands in for an unreachable Core HR service."""

    def request(self, method, url, **kwargs):
        raise ConnectionError("core-hr unreachable")


def _hire_cem(client, hr_headers, manager_headers) -> dict:
    iv = client.post(
        f"{T}/recruitment/applications/app-001/interviews",
        headers=hr_headers,
        json={"interviewer_employee_id": "emp-003", "scheduled_at": "2026-12-10T10:00"},
    ).json()
    client.patch(f"{T}/recruitment/interviews/{iv['id']}/feedback", headers=manager_headers, json={"score": 5})
    client.post(f"{T}/recruitment/applications/app-001/offer", headers=hr_headers, json={"offered_salary": 91000})
    return client.post(f"{T}/recruitment/applications/app-001/decision", headers=hr_headers, json={"decision": "HIRE", "hire_date": "2027-01-04"}).json()


def test_table2_candidate_hired_reaches_core_hr_and_ai_workflow_subscribers(env_bundle, hr_headers, manager_headers):
    client, bus = env_bundle["client"], env_bundle["bus"]
    ai_inbox: list[EventEnvelope] = []
    bus.subscribe("CandidateHired", "ai-workflow-service:test", ai_inbox.append)  # stands in for AI & Workflow
    result = _hire_cem(client, hr_headers, manager_headers)
    deliveries = result["event"]["deliveries"]
    assert len(deliveries) >= 2 and all(str(v).startswith("DELIVERED") for v in deliveries.values())
    assert ai_inbox and ai_inbox[0].producer == "talent-service" and ai_inbox[0].payload["email"] == "cem.ozkan@example.com"
    employee = next(e for e in client.get("/api/core-hr/employees", headers=hr_headers).json() if e["email"] == "cem.ozkan@example.com")
    assert employee["position_id"] == "pos-swe" and employee["department_id"] == "dept-eng"


def test_table2_performance_evaluation_completed_reaches_analytics_subscriber(env_bundle, manager_headers):
    client, bus = env_bundle["client"], env_bundle["bus"]
    analytics_inbox: list[EventEnvelope] = []
    bus.subscribe("PerformanceEvaluationCompleted", "analytics-service:test", analytics_inbox.append)  # stands in for Analytics
    ev = client.post(f"{T}/performance/evaluations", headers=manager_headers, json={"cycle_id": "cycle-2026-h2", "employee_id": "emp-004", "rating": 3}).json()
    done = client.post(f"{T}/performance/evaluations/{ev['id']}/complete", headers=manager_headers).json()
    assert done["event"]["deliveries"]["analytics-service:test"].startswith("DELIVERED")
    assert analytics_inbox[0].payload["employee_id"] == "emp-004" and analytics_inbox[0].payload["overall_rating"] == 3.0


def test_rel09_replayed_candidate_hired_event_is_not_processed_twice(env_bundle, hr_headers, manager_headers):
    client, bus = env_bundle["client"], env_bundle["bus"]
    captured: list[EventEnvelope] = []
    bus.subscribe("CandidateHired", "test-capture", captured.append)
    _hire_cem(client, hr_headers, manager_headers)
    before = len(client.get("/api/core-hr/employees", headers=hr_headers).json())
    replay = bus.publish(captured[0])  # same event_id delivered again (at-least-once delivery)
    assert set(replay["deliveries"].values()) == {"DUPLICATE_SKIPPED"}
    assert len(client.get("/api/core-hr/employees", headers=hr_headers).json()) == before


def test_rel09_core_hr_consumer_is_idempotent_even_for_a_fresh_bus(env_bundle, hr_headers, manager_headers):
    """Core HR persists processed event ids, so a rebuilt bus replaying the same event_id cannot double-hire."""
    client, bus = env_bundle["client"], env_bundle["bus"]
    captured: list[EventEnvelope] = []
    bus.subscribe("CandidateHired", "test-capture", captured.append)
    _hire_cem(client, hr_headers, manager_headers)
    before = len(client.get("/api/core-hr/employees", headers=hr_headers).json())
    bus._processed_per_subscriber.clear()  # simulate bus restart losing in-memory dedup state
    bus.publish(captured[0])
    assert len(client.get("/api/core-hr/employees", headers=hr_headers).json()) == before


def test_rel08_core_hr_outage_degrades_only_dependent_functions(env_bundle, hr_headers, employee_headers, tmp_path):
    degraded = create_talent_app(
        db_url=f"sqlite:///{(tmp_path / 'talent_degraded.db').as_posix()}",
        event_bus=env_bundle["bus"],
        audit_logger=env_bundle["audit"],
        core_hr_http=DownHttp(),
    )
    direct = TestClient(degraded)
    # Functions needing Core HR fail cleanly with 503 (no crash, no partial write)
    res = direct.post("/recruitment/requisitions", headers=hr_headers, json={"title": "Backend Engineer", "position_id": "pos-swe"})
    assert res.status_code == 503 and "unavailable" in res.json()["detail"]
    assert direct.post("/onboarding/offboarding", headers=hr_headers, json={"employee_id": "emp-005", "last_working_date": "2027-01-31"}).status_code == 503
    # Everything that does not depend on Core HR keeps working
    assert direct.get("/recruitment/requisitions", headers=hr_headers).status_code == 200
    assert direct.get("/learning/programs", headers=employee_headers).status_code == 200
    assert direct.post("/performance/goals", headers=employee_headers, json={"title": "Own goal", "target_value": 5}).status_code == 201
    assert direct.get("/health").json()["status"] == "ok"


def test_per02_03_cv_screening_is_asynchronous(env_bundle, hr_headers):
    client = env_bundle["client"]
    queued = client.post(f"{T}/recruitment/requisitions/req-swe-001/screen", headers=hr_headers)
    assert queued.status_code == 202 and queued.json()["status"] == "QUEUED"
    assert client.get(f"{T}/recruitment/jobs/{queued.json()['job_id']}", headers=hr_headers).json()["status"] == "COMPLETED"
    assert client.get(f"{T}/recruitment/jobs/unknown", headers=hr_headers).status_code == 404


def test_per06_requisition_and_catalog_caching_with_invalidation(env_bundle, hr_headers, employee_headers):
    client, cache = env_bundle["client"], env_bundle["talent_app"].state.cache
    cache.clear()
    assert client.get(f"{T}/recruitment/requisitions", headers=employee_headers).status_code == 200
    misses = cache.misses
    assert client.get(f"{T}/recruitment/requisitions", headers=employee_headers).status_code == 200
    assert cache.hits >= 1 and cache.misses == misses

    created = client.post(f"{T}/recruitment/requisitions", headers=hr_headers, json={"title": "QA Engineer", "position_id": "pos-jr-swe"})
    assert created.status_code == 201
    listed = client.get(f"{T}/recruitment/requisitions", headers=employee_headers).json()
    assert any(r["title"] == "QA Engineer" for r in listed)  # cache was invalidated by the mutation

    assert client.get(f"{T}/learning/programs", headers=employee_headers).status_code == 200
    hits = cache.hits
    assert client.get(f"{T}/learning/programs", headers=employee_headers).status_code == 200
    assert cache.hits > hits


def test_per01_standard_talent_api_p95_under_300ms(env_bundle, employee_headers):
    client = env_bundle["client"]
    assert client.get(f"{T}/recruitment/requisitions", headers=employee_headers).status_code == 200  # warm-up
    latencies_ms: list[float] = []
    for _ in range(50):
        t0 = time.perf_counter()
        assert client.get(f"{T}/recruitment/requisitions", headers=employee_headers).status_code == 200
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
    latencies_ms.sort()
    p95 = latencies_ms[int(len(latencies_ms) * 0.95) - 1]
    assert p95 < 300.0, f"p95 latency too high: {p95:.2f}ms"
