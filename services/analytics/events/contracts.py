"""Table 2 events the Analytics Service consumes (it publishes none).

Payloads are already minimized by the producers (PRI-07/08): no names, national IDs, IBANs or free text.
"""

from __future__ import annotations

EVENT_EMPLOYEE_CREATED = "EmployeeCreated"
EVENT_EMPLOYEE_UPDATED = "EmployeeUpdated"
EVENT_PERFORMANCE_EVALUATION_COMPLETED = "PerformanceEvaluationCompleted"
EVENT_PAYROLL_COMPLETED = "PayrollProcessingCompleted"

SUBSCRIBED_EVENTS = (
    EVENT_EMPLOYEE_CREATED,
    EVENT_EMPLOYEE_UPDATED,
    EVENT_PERFORMANCE_EVALUATION_COMPLETED,
    EVENT_PAYROLL_COMPLETED,
)
