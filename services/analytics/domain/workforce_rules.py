"""How Core HR employment statuses translate into analytics facts (shared by event consumers and the sync)."""

from __future__ import annotations

from datetime import datetime, timezone

from services.analytics.persistence.models import WorkforceFact


# Statuses that end employment, and how the separation is classified for turnover.
SEPARATION_TYPES = {
    "RESIGNED": "VOLUNTARY",
    "TERMINATED": "INVOLUNTARY",
    "DISMISSED": "INVOLUNTARY",
    "RETIRED": "OTHER",
    "INACTIVE": "OTHER",
    "OFFBOARDED": "OTHER",
}
# Anonymisation happens after an exit and changes nothing about the employment span.
NEUTRAL_STATUSES = {"ANONYMIZED"}


def apply_employment_status(fact: WorkforceFact, status: str | None, effective_date: str) -> None:
    if not status or status == fact.employment_status:
        return
    if status in NEUTRAL_STATUSES:
        fact.employment_status = status
    elif status in SEPARATION_TYPES:
        fact.employment_status = status
        if fact.termination_date is None:
            fact.termination_date = effective_date
        fact.termination_type = SEPARATION_TYPES[status]
    else:  # ACTIVE, ON_LEAVE, PROBATION ... : still employed (a rehire clears the separation)
        fact.employment_status = status
        fact.termination_date = None
        fact.termination_type = None
    fact.updated_at = datetime.now(timezone.utc)
