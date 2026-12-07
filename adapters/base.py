"""Abstract adapter interfaces decoupling Core HR domain logic from external providers (MOD-04)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class AdapterResult:
    provider: str
    status: str
    reference_id: str
    message: str


class BankPaymentAdapter(ABC):
    @abstractmethod
    def submit_payroll_disbursement(self, run_id: str, period: str, transfers: list[dict[str, Any]]) -> AdapterResult:
        """Disburse net salary transfers to employee bank accounts."""


class SgkReportingAdapter(ABC):
    @abstractmethod
    def submit_statutory_declaration(self, run_id: str, period: str, declaration: dict[str, Any]) -> AdapterResult:
        """Submit statutory social security (SGK) payroll declaration."""


class NotificationAdapter(ABC):
    @abstractmethod
    def send_notification(self, recipient: str, subject: str, body: str) -> AdapterResult:
        """Send email or push notification to employee/admin."""

