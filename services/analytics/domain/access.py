"""Who may see which workforce indicators, and for which part of the organisation (SEC-02, PRI-02/03).

- HR / System Admin: every indicator, organisation-wide or filtered to one department.
- Payroll Admin: headcount and labour cost, organisation-wide or per department.
- Manager: headcount, turnover, absenteeism, recruitment and productivity for their own department only,
  never labour cost (it is derived from salaries).
- Employee: no access (enforced by the router).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.analytics.domain.errors import DomainError
from services.analytics.domain.principal import Principal
from services.analytics.persistence.models import WorkforceFact


METRICS = ("headcount", "turnover", "absenteeism", "recruitment", "labor_costs", "productivity")

ROLE_METRICS: dict[str, tuple[str, ...]] = {
    Role.HR_ADMIN.value: METRICS,
    Role.SYSTEM_ADMIN.value: METRICS,
    Role.PAYROLL_ADMIN.value: ("headcount", "labor_costs"),
    Role.MANAGER.value: ("headcount", "turnover", "absenteeism", "recruitment", "productivity"),
}


@dataclass(frozen=True)
class DashboardScope:
    department_id: str | None  # None = whole organisation
    metrics: tuple[str, ...]

    @property
    def key(self) -> str:
        return f"{self.department_id or 'ORG'}|{','.join(self.metrics)}"


def resolve_scope(db: Session, principal: Principal, department_id: str | None) -> DashboardScope:
    metrics = ROLE_METRICS.get(principal.role)
    if not metrics:
        raise DomainError("Workforce analytics are available to HR, payroll and managers only.", status_code=403)
    if principal.role != Role.MANAGER.value:
        return DashboardScope(department_id=department_id, metrics=metrics)

    own = (
        db.query(WorkforceFact.department_id)
        .filter(WorkforceFact.employee_id == principal.employee_id)
        .scalar()
        if principal.employee_id
        else None
    )
    if not own:
        raise DomainError("Your department is not in the analytics store yet; ask HR to run an analytics sync.", status_code=403)
    if department_id and department_id != own:
        raise DomainError("Managers can only view analytics for their own department.", status_code=403)
    return DashboardScope(department_id=own, metrics=metrics)
