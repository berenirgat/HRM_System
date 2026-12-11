"""FastAPI entry point for Module 2: Talent Acquisition & Development Service."""

from __future__ import annotations

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from platform_shared.config import get_settings
from platform_shared.event_bus import EventBus, get_event_bus
from platform_shared.security import Role
from services.talent.api.career import router as career_router
from services.talent.api.dependencies import require_roles
from services.talent.api.learning import router as learning_router
from services.talent.api.onboarding import router as onboarding_router
from services.talent.api.performance import router as performance_router
from services.talent.api.recruitment import router as recruitment_router
from services.talent.domain.errors import DomainError
from services.talent.events.publisher import TalentEventPublisher
from services.talent.integration.core_hr_client import CoreHrClient, HttpClient
from services.talent.persistence.database import create_talent_session_factory
from services.talent.persistence.repositories import seed_talent_data


def create_talent_app(
    *,
    db_url: str | None = None,
    event_bus: EventBus | None = None,
    audit_logger: AuditLogger | None = None,
    core_hr_app: FastAPI | None = None,
    core_hr_http: HttpClient | None = None,
) -> FastAPI:
    """Build the Talent Service.

    Core HR is reached through its REST API only. In the single-process prototype `core_hr_app` is called
    in-process (ASGI); in a multi-container deployment an httpx client bound to HRM_CORE_HR_URL is used.
    """
    settings = get_settings()
    session_factory = create_talent_session_factory(db_url)
    seed_talent_data(session_factory)

    if core_hr_http is None:
        if core_hr_app is not None:
            core_hr_http = TestClient(core_hr_app)
        else:
            core_hr_http = httpx.Client(base_url=settings.core_hr_service_url, timeout=5.0)

    bus = event_bus or get_event_bus()
    app = FastAPI(
        title="Nexus HRM Talent Acquisition & Development Service (Module 2)",
        version="1.0.0",
        description="Implements ATS, Onboarding/Offboarding, Performance & Goals, Learning & Development, and Career & Succession.",
    )
    app.state.session_factory = session_factory
    app.state.event_bus = bus
    app.state.publisher = TalentEventPublisher(bus)
    app.state.audit = audit_logger or AuditLogger()
    app.state.cache = TTLCache(default_ttl_seconds=settings.cache_ttl_seconds)
    app.state.core_hr = CoreHrClient(core_hr_http)

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.get("/health", tags=["Platform"])
    def health() -> dict:
        return {"status": "ok", "service": "talent-service", "module": "Module 2 - Talent Acquisition & Development"}

    @app.get("/ops/observability", tags=["Platform"])
    def observability(_=Depends(require_roles(Role.HR_ADMIN, Role.SYSTEM_ADMIN))) -> dict:
        """MOD-05: audit-chain integrity, recent domain events and cache metrics for operators."""
        return {
            "audit_chain_valid": app.state.audit.verify_chain(),
            "recent_audit": app.state.audit.read_recent(25),
            "recent_events": [e for e in bus.get_history(50) if e["producer"] == "talent-service"][:25],
            "cache_stats": {"hits": app.state.cache.hits, "misses": app.state.cache.misses},
        }

    app.include_router(recruitment_router)
    app.include_router(onboarding_router)
    app.include_router(performance_router)
    app.include_router(learning_router)
    app.include_router(career_router)
    return app


app = create_talent_app()
