"""Typed event contracts published by the Talent Service (Report Table 2).

Both events follow PRI-07/08 data minimization: no resume text, phone, interview feedback or free-text comments.
"""

from __future__ import annotations

from platform_shared.event_bus import EventEnvelope


EVENT_CANDIDATE_HIRED = "CandidateHired"
EVENT_PERFORMANCE_EVALUATION_COMPLETED = "PerformanceEvaluationCompleted"

PRODUCER = "talent-service"


def build_candidate_hired_event(
    *,
    first_name: str,
    last_name: str,
    email: str,
    department_id: str,
    position_id: str,
    hire_date: str,
    base_salary: float,
) -> EventEnvelope:
    """Subscribers: Core HR (creates the employee record) and AI & Workflow (onboarding coordination)."""
    return EventEnvelope(
        event_type=EVENT_CANDIDATE_HIRED,
        producer=PRODUCER,
        payload={
            "first_name": first_name,
            "last_name": last_name,
            "email": email,
            "department_id": department_id,
            "position_id": position_id,
            "hire_date": hire_date,
            "base_salary": base_salary,
        },
    )


def build_performance_evaluation_completed_event(
    *,
    evaluation_id: str,
    employee_id: str,
    cycle_id: str,
    overall_rating: float,
    completed_at: str,
) -> EventEnvelope:
    """Subscriber: Analytics (performance and productivity indicators)."""
    return EventEnvelope(
        event_type=EVENT_PERFORMANCE_EVALUATION_COMPLETED,
        producer=PRODUCER,
        payload={
            "evaluation_id": evaluation_id,
            "employee_id": employee_id,
            "cycle_id": cycle_id,
            "overall_rating": overall_rating,
            "completed_at": completed_at,
        },
    )
