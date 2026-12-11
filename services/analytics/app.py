"""FastAPI entry point for Module 3: People Analytics & Workforce Intelligence Service."""

from __future__ import annotations

from datetime import date

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from platform_shared.config import get_settings
from platform_shared.event_bus import EventBus, get_event_bus
from platform_shared.security import Role
from services.analytics.api.attrition import router as attrition_router
from services.analytics.api.dashboard import router as dashboard_router
from services.analytics.api.dependencies import require_roles
from services.analytics.api.planning import router as planning_router
from services.analytics.api.scenarios import router as scenarios_router
from services.analytics.api.skills import router as skills_router
from services.analytics.domain.errors import DomainError
from services.analytics.events.contracts import SUBSCRIBED_EVENTS
from services.analytics.events.subscribers import AnalyticsEventSubscribers
from services.analytics.integration.source_clients import CoreHrSource, HttpClient, TalentSource
from services.analytics.persistence.baseline import seed_analytics_data
from services.analytics.persistence.database import create_analytics_session_factory
from services.analytics.persistence.skills_baseline import seed_skills_data


def _http_for(app: FastAPI | None, http: HttpClient | None, url: str) -> HttpClient:
    if http is not None:
        return http
    if app is not None:
        return TestClient(app)
    return httpx.Client(base_url=url, timeout=5.0)


def create_analytics_app(
    *,
    db_url: str | None = None,
    event_bus: EventBus | None = None,
    audit_logger: AuditLogger | None = None,
    core_hr_app: FastAPI | None = None,
    core_hr_http: HttpClient | None = None,
    talent_app: FastAPI | None = None,
    talent_http: HttpClient | None = None,
    seed_baseline: bool = True,
    baseline_as_of: date | None = None,
    min_group_size: int | None = None,
) -> FastAPI:
    """Build the Analytics Service.

    Core HR and Talent are reached through their REST APIs only: in-process (ASGI) in the single-process
    prototype, or over the network (HRM_CORE_HR_URL / HRM_TALENT_URL) when services run in separate containers.
    """
    settings = get_settings()
    session_factory = create_analytics_session_factory(db_url)
    if seed_baseline:
        seed_analytics_data(session_factory, today=baseline_as_of)
        seed_skills_data(session_factory, today=baseline_as_of)

    bus = event_bus or get_event_bus()
    cache = TTLCache(default_ttl_seconds=settings.cache_ttl_seconds)

    def invalidate_cache() -> None:
        cache.invalidate_prefix("analytics:")  # dashboard, forecast, attrition, skills and scenario results

    AnalyticsEventSubscribers(session_factory, on_change=invalidate_cache).register(bus)

    app = FastAPI(
        title="Nexus HRM People Analytics & Workforce Intelligence Service (Module 3)",
        version="1.0.0",
        description="HR analytics dashboard, workforce forecasting, attrition prediction, skills intelligence and scenario analysis built on a pseudonymous analytics store fed by Table 2 events and REST syncs.",
    )
    app.state.session_factory = session_factory
    app.state.event_bus = bus
    app.state.audit = audit_logger or AuditLogger()
    app.state.cache = cache
    app.state.invalidate_cache = invalidate_cache
    app.state.min_group_size = min_group_size if min_group_size is not None else settings.analytics_min_group_size
    app.state.core_hr = CoreHrSource(_http_for(core_hr_app, core_hr_http, settings.core_hr_service_url))
    app.state.talent = TalentSource(_http_for(talent_app, talent_http, settings.talent_service_url))

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.get("/health", tags=["Platform"])
    def health() -> dict:
        return {"status": "ok", "service": "analytics-service", "module": "Module 3 - People Analytics & Workforce Intelligence"}

    @app.get("/ops/observability", tags=["Platform"])
    def observability(_=Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN))) -> dict:
        """MOD-05: consumed events, dead letters for Analytics subscribers and cache metrics."""
        return {
            "audit_chain_valid": app.state.audit.verify_chain(),
            "subscribed_events": list(SUBSCRIBED_EVENTS),
            "recent_events": [e for e in bus.get_history(50) if e["event_type"] in SUBSCRIBED_EVENTS][:25],
            "dead_letters": [d for d in bus.get_dead_letters() if d["subscriber"].startswith("analytics-service")],
            "cache_stats": {"hits": cache.hits, "misses": cache.misses},
        }

    app.include_router(dashboard_router)
    app.include_router(planning_router)
    app.include_router(attrition_router)
    app.include_router(skills_router)
    app.include_router(scenarios_router)
    return app


app = create_analytics_app()
