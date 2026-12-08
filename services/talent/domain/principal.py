"""Authenticated caller context for Talent Service (SEC-01/02/09)."""

from __future__ import annotations

from dataclasses import dataclass

from platform_shared.security import Role
from services.talent.domain.errors import DomainError


HR_ROLES = {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}


@dataclass(frozen=True)
class Principal:
    """Verified JWT claims plus the raw bearer token (forwarded to Core HR for synchronous lookups)."""

    user_id: str
    username: str
    role: str
    employee_id: str | None
    token: str

    @property
    def is_hr(self) -> bool:
        return self.role in HR_ROLES

    @property
    def is_manager(self) -> bool:
        return self.role == Role.MANAGER.value

    def require_employee_id(self) -> str:
        if not self.employee_id:
            raise DomainError("This account is not linked to an employee record.", status_code=403)
        return self.employee_id
