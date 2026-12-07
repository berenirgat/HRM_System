"""Mock Notification Adapter subscribing to PayrollProcessingCompleted (Table 2 & Table 3)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from adapters.base import AdapterResult, NotificationAdapter
from platform_shared.event_bus import EventEnvelope
from platform_shared.logging_utils import get_logger, log_event


logger = get_logger("notification-adapter")


class MockNotificationAdapter(NotificationAdapter):
    def __init__(self) -> None:
        self.sent_messages: list[dict[str, Any]] = []

    def send_notification(self, recipient: str, subject: str, body: str) -> AdapterResult:
        ref_id = f"MAIL-{uuid.uuid4().hex[:8].upper()}"
        self.sent_messages.append(
            {
                "reference_id": ref_id,
                "recipient": recipient,
                "subject": subject,
                "body": body,
            }
        )
        log_event(
            logger,
            logging.INFO,
            "Dispatched mock notification",
            reference_id=ref_id,
            recipient=recipient,
            subject=subject,
        )
        return AdapterResult(
            provider="MockSMTP",
            status="SENT",
            reference_id=ref_id,
            message=f"Notification sent to {recipient}",
        )

    def handle_payroll_completed(self, event: EventEnvelope) -> None:
        """Event Bus subscriber for PayrollProcessingCompleted (Table 2)."""
        period = event.payload.get("period", "N/A")
        count = event.payload.get("employee_count", 0)
        self.send_notification(
            recipient="payroll-ops@nexushrm.local",
            subject=f"Payroll Completed: {period}",
            body=f"Payroll run {event.payload.get('run_id')} completed for {count} employees.",
        )

