"""Analytics consumers for the Table 2 events, with DB-backed idempotency (REL-09).

Each handler updates the analytics store and then calls `on_change` (the dashboard cache invalidation), so a
new hire, a separation, an appraisal or a payroll run is reflected in the next dashboard request.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Callable

from sqlalchemy.orm import Session, sessionmaker

from platform_shared.event_bus import EventBus, EventEnvelope
from platform_shared.logging_utils import get_logger, log_event
from services.analytics.domain.kpis import EMPLOYER_SGK_RATE
from services.analytics.domain.workforce_rules import apply_employment_status
from services.analytics.events.contracts import (
    EVENT_EMPLOYEE_CREATED,
    EVENT_EMPLOYEE_UPDATED,
    EVENT_PAYROLL_COMPLETED,
    EVENT_PERFORMANCE_EVALUATION_COMPLETED,
)
from services.analytics.persistence.models import (
    SOURCE_CORE_HR,
    SOURCE_TALENT,
    PayrollPeriodFact,
    PerformanceFact,
    ProcessedEvent,
    WorkforceFact,
)


logger = get_logger("analytics-subscribers")
COMPLETED_PAYROLL_STATUSES = {"COMPLETED", "COMPLETED_WITH_ADAPTER_WARNINGS"}


def _event_date(event: EventEnvelope) -> str:
    return event.occurred_at[:10] if event.occurred_at else date.today().isoformat()


class AnalyticsEventSubscribers:
    CONSUMER_NAME = "analytics-service"

    def __init__(self, session_factory: sessionmaker, on_change: Callable[[], None] | None = None) -> None:
        self.session_factory = session_factory
        self.on_change = on_change or (lambda: None)

    def register(self, bus: EventBus) -> None:
        handlers = {
            EVENT_EMPLOYEE_CREATED: self.on_employee_created,
            EVENT_EMPLOYEE_UPDATED: self.on_employee_updated,
            EVENT_PERFORMANCE_EVALUATION_COMPLETED: self.on_performance_evaluation_completed,
            EVENT_PAYROLL_COMPLETED: self.on_payroll_completed,
        }
        for event_type, handler in handlers.items():
            bus.subscribe(event_type, f"{self.CONSUMER_NAME}:{event_type}", handler)

    # ------------------------------------------------------------------ plumbing
    def _consume(self, event: EventEnvelope, apply: Callable[[Session, EventEnvelope], None]) -> None:
        with self.session_factory() as db:
            if db.get(ProcessedEvent, event.event_id) is not None:
                log_event(logger, logging.INFO, "Duplicate event skipped", event_id=event.event_id, event_type=event.event_type)
                return
            apply(db, event)
            db.add(ProcessedEvent(event_id=event.event_id, event_type=event.event_type))
            db.commit()
        self.on_change()
        log_event(logger, logging.INFO, "Analytics event processed", event_id=event.event_id, event_type=event.event_type)

    # ------------------------------------------------------------------ handlers
    def on_employee_created(self, event: EventEnvelope) -> None:
        def apply(db: Session, e: EventEnvelope) -> None:
            p = e.payload
            fact = db.get(WorkforceFact, p["employee_id"]) or WorkforceFact(employee_id=p["employee_id"], source=SOURCE_CORE_HR)
            fact.department_id = p.get("department_id")
            fact.position_id = p.get("position_id")
            fact.work_arrangement = p.get("work_arrangement")
            fact.hire_date = (p.get("hire_date") or _event_date(e))[:10]
            fact.employment_status = fact.employment_status or "ACTIVE"
            db.add(fact)

        self._consume(event, apply)

    def on_employee_updated(self, event: EventEnvelope) -> None:
        def apply(db: Session, e: EventEnvelope) -> None:
            p = e.payload
            fact = db.get(WorkforceFact, p["employee_id"])
            if fact is None:  # update for an employee created before Analytics was listening
                fact = WorkforceFact(employee_id=p["employee_id"], hire_date=_event_date(e), employment_status="ACTIVE", source=SOURCE_CORE_HR)
                db.add(fact)
            for attr in ("department_id", "position_id", "work_arrangement"):
                if p.get(attr) is not None:
                    setattr(fact, attr, p[attr])
            apply_employment_status(fact, p.get("employment_status"), _event_date(e))

        self._consume(event, apply)

    def on_performance_evaluation_completed(self, event: EventEnvelope) -> None:
        def apply(db: Session, e: EventEnvelope) -> None:
            p = e.payload
            db.merge(
                PerformanceFact(
                    evaluation_id=p["evaluation_id"],
                    employee_id=p["employee_id"],
                    cycle_id=p.get("cycle_id"),
                    overall_rating=float(p["overall_rating"]),
                    completed_on=(p.get("completed_at") or _event_date(e))[:10],
                    source=SOURCE_TALENT,
                )
            )

        self._consume(event, apply)

    def on_payroll_completed(self, event: EventEnvelope) -> None:
        def apply(db: Session, e: EventEnvelope) -> None:
            p = e.payload
            if p.get("status") not in COMPLETED_PAYROLL_STATUSES:
                return
            upsert_payroll_fact(
                db,
                period=p["period"],
                run_id=p.get("run_id"),
                employee_count=int(p.get("employee_count", 0)),
                total_gross=float(p.get("total_gross", 0.0)),
                total_net=float(p.get("total_net", 0.0)),
                employer_contributions=None,  # not part of the minimized event payload
            )

        self._consume(event, apply)


def upsert_payroll_fact(
    db: Session,
    *,
    period: str,
    run_id: str | None,
    employee_count: int,
    total_gross: float,
    total_net: float,
    employer_contributions: float | None,
) -> None:
    """One live payroll fact per period: the latest completed run wins (a re-run replaces, never adds)."""
    fact = (
        db.query(PayrollPeriodFact)
        .filter(PayrollPeriodFact.period == period, PayrollPeriodFact.source == SOURCE_CORE_HR)
        .first()
    )
    if fact is None:
        fact = PayrollPeriodFact(period=period, source=SOURCE_CORE_HR)
        db.add(fact)
    fact.run_id = run_id
    fact.employee_count = employee_count
    fact.total_gross = total_gross
    fact.total_net = total_net
    fact.employer_contributions_estimated = employer_contributions is None
    fact.employer_contributions = round(
        employer_contributions if employer_contributions is not None else total_gross * EMPLOYER_SGK_RATE, 2
    )
