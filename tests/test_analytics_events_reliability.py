"""Module 3 events, reliability and performance tests (Table 2, REL-08/09, PER-01/06)."""

from __future__ import annotations

import statistics
import time
from pathlib import Path

from fastapi.testclient import TestClient

from platform_shared.event_bus import EventBus, EventEnvelope
from services.analytics.app import create_analytics_app
from services.analytics.events.subscribers import AnalyticsEventSubscribers
from services.analytics.persistence.models import ProcessedEvent, WorkforceFact


DASH = "/api/analytics/dashboard"


def _created(employee_id: str = "emp-new") -> EventEnvelope:
    return EventEnvelope(
        event_type="EmployeeCreated",
        producer="core-hr-service",
        payload={"employee_id": employee_id, "employee_number": "NX-9", "department_id": "dept-hr", "position_id": None, "work_arrangement": "HYBRID", "hire_date": "2026-01-05"},
    )


def test_table2_analytics_subscribes_to_its_four_events(env_bundle):
    bus = env_bundle["bus"]
    for event_type in ("EmployeeCreated", "EmployeeUpdated", "PerformanceEvaluationCompleted", "PayrollProcessingCompleted"):
        assert any(name.startswith("analytics-service") for name, _ in bus._subscribers.get(event_type, [])), event_type
    result = bus.publish(_created())
    assert result["deliveries"]["analytics-service:EmployeeCreated"].startswith("DELIVERED")


def test_rel09_replayed_event_is_processed_once_even_by_a_fresh_consumer(env_bundle):
    event = _created("emp-replay")
    bus = env_bundle["bus"]
    bus.publish(event)
    assert bus.publish(event)["deliveries"]["analytics-service:EmployeeCreated"] == "DUPLICATE_SKIPPED"

    # A new consumer instance (e.g. after a restart, empty in-memory bus state) relies on processed_events.
    factory = env_bundle["analytics_app"].state.session_factory
    changes: list[int] = []
    AnalyticsEventSubscribers(factory, on_change=lambda: changes.append(1)).on_employee_created(event)
    with factory() as db:
        assert db.query(WorkforceFact).filter_by(employee_id="emp-replay").count() == 1
        assert db.query(ProcessedEvent).filter_by(event_id=event.event_id).count() == 1
    assert changes == []  # nothing changed, so the cache was not cleared either


def test_rel08_core_hr_outage_gives_a_partial_sync_and_the_dashboard_keeps_working(env_bundle, hr_headers, tmp_path: Path):
    class DownHttp:
        def request(self, *args, **kwargs):
            raise ConnectionError("core-hr-service unreachable")

    app = create_analytics_app(
        db_url=f"sqlite:///{(tmp_path / 'outage.db').as_posix()}", event_bus=EventBus(),
        core_hr_http=DownHttp(), talent_app=env_bundle["talent_app"],
    )
    client = TestClient(app)
    sync = client.post("/sync", headers=hr_headers).json()
    assert sync["status"] == "PARTIAL"
    assert sync["sources"]["core_hr"]["status"] == "UNAVAILABLE"
    assert sync["sources"]["talent"]["status"] == "OK"
    dash = client.get("/dashboard", headers=hr_headers)
    assert dash.status_code == 200
    assert dash.json()["data_freshness"]["last_sync"]["status"] == "PARTIAL"


def test_per06_dashboard_is_cached_and_invalidated_by_new_events(env_bundle, hr_headers):
    client = env_bundle["client"]
    cache = env_bundle["analytics_app"].state.cache
    first = client.get(DASH, headers=hr_headers).json()
    hits = cache.hits
    assert client.get(DASH, headers=hr_headers).json() == first
    assert cache.hits == hits + 1

    env_bundle["bus"].publish(_created("emp-cache"))
    refreshed = client.get(DASH, headers=hr_headers).json()
    assert refreshed["kpis"]["headcount"]["value"] == first["kpis"]["headcount"]["value"] + 1


def test_per01_dashboard_p95_under_300ms_without_cache(env_bundle, hr_headers):
    client = env_bundle["client"]
    invalidate = env_bundle["analytics_app"].state.invalidate_cache
    timings = []
    for i in range(30):
        invalidate()  # measure the full computation, not a cache hit
        start = time.perf_counter()
        res = client.get(DASH, headers=hr_headers, params={"months": 24 if i % 2 else 12})
        timings.append((time.perf_counter() - start) * 1000)
        assert res.status_code == 200
    p95 = statistics.quantiles(timings, n=20)[18]
    assert p95 < 300, f"p95 {p95:.1f} ms"
