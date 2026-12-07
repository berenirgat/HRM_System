"""Mock SGK Statutory Reporting Adapter (Table 3: prototype external adapter)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from adapters.base import AdapterResult, SgkReportingAdapter
from platform_shared.logging_utils import get_logger, log_event


logger = get_logger("sgk-adapter")


class MockSgkReportingAdapter(SgkReportingAdapter):
    def __init__(self, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.declarations: list[dict[str, Any]] = []

    def submit_statutory_declaration(self, run_id: str, period: str, declaration: dict[str, Any]) -> AdapterResult:
        if self.should_fail:
            raise ConnectionError("Simulated SGK portal unavailability.")
        ref_id = f"SGK-{uuid.uuid4().hex[:10].upper()}"
        self.declarations.append(
            {
                "reference_id": ref_id,
                "run_id": run_id,
                "period": period,
                "employee_count": declaration.get("employee_count", 0),
                "total_sgk_premium": declaration.get("total_sgk_premium", 0.0),
            }
        )
        log_event(
            logger,
            logging.INFO,
            "Submitted mock SGK statutory declaration",
            reference_id=ref_id,
            run_id=run_id,
            period=period,
        )
        return AdapterResult(
            provider="MockSGKPortal",
            status="FILED",
            reference_id=ref_id,
            message=f"Statutory SGK declaration filed for period {period}.",
        )

