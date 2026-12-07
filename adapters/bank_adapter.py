"""Mock Bank Payroll Disbursement Adapter (Table 3: prototype external adapter)."""

from __future__ import annotations

import logging
import uuid
from typing import Any

from adapters.base import AdapterResult, BankPaymentAdapter
from platform_shared.logging_utils import get_logger, log_event


logger = get_logger("bank-adapter")


class MockBankPaymentAdapter(BankPaymentAdapter):
    def __init__(self, should_fail: bool = False) -> None:
        self.should_fail = should_fail
        self.submitted_batches: list[dict[str, Any]] = []

    def submit_payroll_disbursement(self, run_id: str, period: str, transfers: list[dict[str, Any]]) -> AdapterResult:
        if self.should_fail:
            raise ConnectionError("Simulated Bank EFT gateway timeout.")
        ref_id = f"BANK-{uuid.uuid4().hex[:10].upper()}"
        total_amount = round(sum(t["amount"] for t in transfers), 2)
        self.submitted_batches.append(
            {
                "reference_id": ref_id,
                "run_id": run_id,
                "period": period,
                "transfer_count": len(transfers),
                "total_amount": total_amount,
            }
        )
        log_event(
            logger,
            logging.INFO,
            "Submitted mock bank payroll batch",
            reference_id=ref_id,
            run_id=run_id,
            period=period,
            transfer_count=len(transfers),
        )
        return AdapterResult(
            provider="MockBankEFT",
            status="ACCEPTED",
            reference_id=ref_id,
            message=f"Queued {len(transfers)} salary transfers totaling {total_amount:.2f} TRY.",
        )

