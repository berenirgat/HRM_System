"""HR Analytics Dashboard (3.2.1): assembles the workforce indicators for the caller's scope.

Results are cached per scope/window (PER-06) and the cache is cleared whenever an event or a sync changes
the analytics store, so the dashboard never serves figures older than the latest ingested data.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.cache import TTLCache
from services.analytics.domain import kpis
from services.analytics.domain.access import METRICS, DashboardScope, resolve_scope
from services.analytics.domain.errors import DomainError
from services.analytics.domain.periods import period_of, period_range
from services.analytics.domain.principal import Principal
from services.analytics.persistence.models import (
    AttendanceMonthly,
    BusinessMetric,
    DepartmentDim,
    PayrollPeriodFact,
    PerformanceFact,
    ProcessedEvent,
    RecruitmentFact,
    SyncRun,
    WorkforceFact,
)


CACHE_PREFIX = "dashboard:"
MIN_MONTHS, MAX_MONTHS = 3, 24


class DashboardService:
    def __init__(self, db: Session, cache: TTLCache, min_group_size: int) -> None:
        self.db = db
        self.cache = cache
        self.min_group_size = min_group_size

    # ------------------------------------------------------------------ public API
    def dashboard(
        self,
        principal: Principal,
        *,
        months: int = 12,
        as_of: date | None = None,
        department_id: str | None = None,
        metric: str | None = None,
    ) -> dict[str, Any]:
        if not MIN_MONTHS <= months <= MAX_MONTHS:
            raise DomainError(f"months must be between {MIN_MONTHS} and {MAX_MONTHS}.", status_code=422)
        as_of = as_of or date.today()
        scope = resolve_scope(self.db, principal, department_id)
        if department_id and not self.db.get(DepartmentDim, department_id):
            raise DomainError("Unknown department.", status_code=404)
        if metric is not None:
            if metric not in METRICS:
                raise DomainError(f"Unknown metric '{metric}'.", status_code=404)
            if metric not in scope.metrics:
                raise DomainError(f"Your role cannot view the '{metric}' indicator.", status_code=403)

        cache_key = f"{CACHE_PREFIX}{scope.key}|{months}|{as_of.isoformat()}"
        result = self.cache.get(cache_key)
        if result is None:
            result = self._compute(scope, months, as_of)
            self.cache.set(cache_key, result)
        if metric is None:
            return result
        return {k: v for k, v in result.items() if k not in {"kpis", "insights"}} | {
            "metric": metric,
            "kpi": result["kpis"][metric],
        }

    def departments(self) -> list[dict[str, str]]:
        return [{"id": d.id, "name": d.name} for d in self.db.query(DepartmentDim).order_by(DepartmentDim.name)]

    # ------------------------------------------------------------------ computation
    def _compute(self, scope: DashboardScope, months: int, as_of: date) -> dict[str, Any]:
        window = kpis.Window(periods=period_range(period_of(as_of), months), as_of=as_of)
        names = {d.id: d.name for d in self.db.query(DepartmentDim)}
        dept = scope.department_id

        workforce = self.db.query(WorkforceFact)
        attendance = self.db.query(AttendanceMonthly).filter(AttendanceMonthly.period.in_(window.periods))
        requisitions = self.db.query(RecruitmentFact)
        if dept:
            workforce = workforce.filter(WorkforceFact.department_id == dept)
            attendance = attendance.filter(AttendanceMonthly.department_id == dept)
            requisitions = requisitions.filter(RecruitmentFact.department_id == dept)
        facts = workforce.all()
        attendance_rows = attendance.all()
        employee_ids = {f.employee_id for f in facts}
        ratings = [r for r in self.db.query(PerformanceFact).all() if r.employee_id in employee_ids]
        active = [f for f in facts if kpis.is_active(f, as_of)]
        active_by_dept: dict[str, int] = {}
        for f in active:
            key = f.department_id or "unassigned"
            active_by_dept[key] = active_by_dept.get(key, 0) + 1

        org_level = dept is None
        payroll = self.db.query(PayrollPeriodFact).filter(PayrollPeriodFact.period.in_(window.periods)).all() if org_level else None
        revenue = self.db.query(BusinessMetric).filter(BusinessMetric.period.in_(window.periods)).all() if org_level else None

        k = self.min_group_size
        headcount = kpis.headcount_metric(facts, window, names, k)
        computed: dict[str, dict[str, Any]] = {}
        for metric in scope.metrics:
            if metric == "headcount":
                computed[metric] = headcount
            elif metric == "turnover":
                computed[metric] = kpis.turnover_metric(facts, window, names, k)
            elif metric == "absenteeism":
                computed[metric] = kpis.absenteeism_metric(attendance_rows, window, names, active_by_dept, k)
            elif metric == "recruitment":
                computed[metric] = kpis.recruitment_metric(requisitions.all(), window, names, active_by_dept, k)
            elif metric == "labor_costs":
                computed[metric] = kpis.labor_cost_metric(payroll, revenue, active, window, names, k)
            elif metric == "productivity":
                computed[metric] = kpis.productivity_metric(
                    attendance_rows, revenue, ratings, headcount["trend"], window, len(active), k
                )

        scope_suppressed = dept is not None and len(active) < k
        if scope_suppressed:  # the whole scope is too small: keep counts, hide every rate
            for metric, data in computed.items():
                if metric not in {"headcount", "recruitment"}:
                    computed[metric] = {"value": None, "suppressed": True, "unit": data.get("unit"), "trend": []}

        return {
            "as_of": as_of.isoformat(),
            "window": {"months": months, "start_period": window.periods[0], "end_period": window.periods[-1]},
            "scope": {
                "level": "DEPARTMENT" if dept else "ORGANIZATION",
                "department_id": dept,
                "department_name": names.get(dept) if dept else None,
            },
            "available_metrics": list(scope.metrics),
            "restricted_metrics": [m for m in METRICS if m not in scope.metrics],
            "privacy": {
                "min_group_size": k,
                "scope_suppressed": scope_suppressed,
                "note": f"Segments with fewer than {k} employees show counts only; rates, costs and ratings are hidden.",
            },
            "data_freshness": self._freshness(),
            "kpis": computed,
            "insights": [] if scope_suppressed else kpis.build_insights(computed),
        }

    def _freshness(self) -> dict[str, Any]:
        last_sync = self.db.query(SyncRun).order_by(SyncRun.started_at.desc()).first()
        last_event = self.db.query(ProcessedEvent).order_by(ProcessedEvent.processed_at.desc()).first()
        sources: dict[str, int] = {}
        for (source,) in self.db.query(WorkforceFact.source):
            sources[source] = sources.get(source, 0) + 1
        return {
            "last_sync": None
            if last_sync is None
            else {
                "status": last_sync.status,
                "finished_at": last_sync.finished_at.isoformat() if last_sync.finished_at else None,
                "details": json.loads(last_sync.details_json or "{}"),
            },
            "last_event_at": last_event.processed_at.isoformat() if last_event else None,
            "employee_records_by_source": sources,
        }

