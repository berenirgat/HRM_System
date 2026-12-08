"""Object-level access rules shared by the Talent domain services (SEC-02, PRI-02/03).

Role gating happens in the API layer; this module answers "may this caller see or supervise THIS employee?".
Manager-to-team relationships are owned by Core HR, so they are resolved through the Core HR client.
"""

from __future__ import annotations

from services.talent.domain.errors import DomainError
from services.talent.domain.principal import Principal
from services.talent.integration.core_hr_client import CoreHrClient


class AccessPolicy:
    def __init__(self, core_hr: CoreHrClient) -> None:
        self.core_hr = core_hr

    def _team_ids(self, principal: Principal) -> set[str]:
        return {member["id"] for member in self.core_hr.get_team(principal.token)}

    def assert_can_view(self, principal: Principal, employee_id: str) -> None:
        """HR sees everyone; a manager sees direct reports; an employee sees only their own data."""
        if principal.is_hr or principal.employee_id == employee_id:
            return
        if principal.is_manager and employee_id in self._team_ids(principal):
            return
        raise DomainError("Access denied to this employee's talent data.", status_code=403)

    def assert_can_supervise(self, principal: Principal, employee_id: str) -> None:
        """Write access for appraisals/assessments: HR, or a manager for a direct report (never for oneself)."""
        if principal.is_hr:
            return
        if principal.is_manager and principal.employee_id != employee_id and employee_id in self._team_ids(principal):
            return
        raise DomainError("Only HR or the employee's manager may perform this action.", status_code=403)
