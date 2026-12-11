"""FastAPI entry point for Module 1: Core HR & Workforce Administration Service."""

from __future__ import annotations

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from adapters.bank_adapter import MockBankPaymentAdapter
from adapters.base import BankPaymentAdapter, SgkReportingAdapter
from adapters.notification_adapter import MockNotificationAdapter
from adapters.sgk_adapter import MockSgkReportingAdapter
from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from platform_shared.config import get_settings
from platform_shared.event_bus import EventBus, get_event_bus
from platform_shared.security import Role
from services.core_hr.api.attendance import router as attendance_router
from services.core_hr.api.dependencies import require_roles
from services.core_hr.api.employees import router as employees_router
from services.core_hr.api.ess import router as ess_router
from services.core_hr.api.organization import router as org_router
from services.core_hr.api.payroll import router as payroll_router
from services.core_hr.domain.employee_service import DomainError
from services.core_hr.events.contracts import EVENT_PAYROLL_COMPLETED
from services.core_hr.events.publisher import CoreHrEventPublisher
from services.core_hr.events.subscribers import CoreHrEventSubscribers
from services.core_hr.persistence.database import create_core_hr_session_factory
from services.core_hr.persistence.repositories import seed_core_hr_data


def create_core_hr_app(
    *,
    db_url: str | None = None,
    event_bus: EventBus | None = None,
    audit_logger: AuditLogger | None = None,
    bank_adapter: BankPaymentAdapter | None = None,
    sgk_adapter: SgkReportingAdapter | None = None,
    notification_adapter: MockNotificationAdapter | None = None,
) -> FastAPI:
    settings = get_settings()
    session_factory = create_core_hr_session_factory(db_url)
    seed_core_hr_data(session_factory)

    bus = event_bus or get_event_bus()
    audit = audit_logger or AuditLogger()
    notif = notification_adapter or MockNotificationAdapter()

    # Register Table 2 Event Bus subscribers
    subscribers = CoreHrEventSubscribers(session_factory)
    subscribers.register(bus)
    bus.subscribe(EVENT_PAYROLL_COMPLETED, "notification-adapter", notif.handle_payroll_completed)

    app = FastAPI(
        title="Nexus HRM Core HR & Workforce Administration Service (Module 1)",
        version="1.0.0",
        description="Implements HRIS, Organization & Positions, Time/Attendance/Leave, Payroll & Benefits, and ESS.",
    )
    app.state.session_factory = session_factory
    app.state.event_bus = bus
    app.state.publisher = CoreHrEventPublisher(bus)
    app.state.audit = audit
    app.state.cache = TTLCache(default_ttl_seconds=settings.cache_ttl_seconds)
    app.state.bank_adapter = bank_adapter or MockBankPaymentAdapter()
    app.state.sgk_adapter = sgk_adapter or MockSgkReportingAdapter()
    app.state.notification_adapter = notif

    @app.exception_handler(DomainError)
    async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})

    @app.get("/health", tags=["Platform"])
    def health() -> dict:
        return {"status": "ok", "service": "core-hr-service", "module": "Module 1 - Core HR"}

    @app.get("/ops/observability", tags=["Platform"])
    def observability(_: dict = Depends(require_roles(Role.HR_ADMIN, Role.PAYROLL_ADMIN, Role.SYSTEM_ADMIN))) -> dict:
        """Expose recent audit trail, Event Bus history, cache metrics, and adapter receipts."""
        return {
            "audit_chain_valid": audit.verify_chain(),
            "recent_audit": audit.read_recent(25),
            "recent_events": bus.get_history(25),
            "dead_letters": bus.get_dead_letters(),
            "cache_stats": {"hits": app.state.cache.hits, "misses": app.state.cache.misses},
            "adapters": {
                "bank_batches": getattr(app.state.bank_adapter, "submitted_batches", []),
                "sgk_declarations": getattr(app.state.sgk_adapter, "declarations", []),
                "notifications_sent": getattr(app.state.notification_adapter, "sent_messages", []),
            },
        }

    app.include_router(employees_router)
    app.include_router(org_router)
    app.include_router(attendance_router)
    app.include_router(payroll_router)
    app.include_router(ess_router)
    return app


app = create_core_hr_app()

