"""Authenticated caller context for the Analytics Service (SEC-01/02/09)."""

from __future__ import annotations

from dataclasses import dataclass

from platform_shared.security import Role


@dataclass(frozen=True)
class Principal:
    """Verified JWT claims plus the raw bearer token (forwarded to Core HR / Talent during a sync)."""

    user_id: str
    username: str
    role: str
    employee_id: str | None
    token: str

    @property
    def is_hr(self) -> bool:
        return self.role in {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}
