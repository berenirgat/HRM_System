"""Pulls the live state of Core HR and Talent into the analytics store (Uses View, HR-triggered).

Events keep the store current between syncs; the sync fills what events do not carry (salaries for labour
cost, attendance and leave for absenteeism, requisition funnels for recruitment) and repairs anything missed.
Only the fields the indicators need are kept (PRI-07/08): names, contact details, national IDs, IBANs and
candidate identities are read by the source API response but never stored.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Callable

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.logging_utils import get_logger, log_event
from services.analytics.domain.errors import DomainError
from services.analytics.domain.periods import period_of
from services.analytics.domain.principal import Principal
from services.analytics.domain.workforce_rules import apply_employment_status
from services.analytics.events.subscribers import COMPLETED_PAYROLL_STATUSES, upsert_payroll_fact
from services.analytics.integration.source_clients import CoreHrSource, TalentSource
from services.analytics.persistence.models import (
    SOURCE_CORE_HR,
    SOURCE_TALENT,
    AttendanceMonthly,
    CompetencyDim,
    DepartmentDim,
    LearningProgramDim,
    OpenRoleFact,
    RecruitmentFact,
    RoleProfile,
    SkillLevel,
    SyncRun,
    WorkforceFact,
)


logger = get_logger("analytics-sync")
PLANNED_LEAVE_TYPES = {"ANNUAL", "MATERNITY", "PATERNITY", "MARRIAGE", "BEREAVEMENT"}
OFFER_STAGES = {"OFFER", "HIRED"}


class SyncService:
    def __init__(
        self,
        db: Session,
        audit: AuditLogger,
        core_hr: CoreHrSource,
        talent: TalentSource,
        on_change: Callable[[], None],
    ) -> None:
        self.db = db
        self.audit = audit
        self.core_hr = core_hr
        self.talent = talent
        self.on_change = on_change

    def run(self, principal: Principal) -> dict[str, Any]:
        run = SyncRun(triggered_by=principal.username)
        self.db.add(run)
        self.db.commit()

        results: dict[str, Any] = {}
        for name, step in (("core_hr", self._sync_core_hr), ("talent", self._sync_talent)):
            try:
                results[name] = {"status": "OK", **step(principal.token)}
                self.db.commit()
            except DomainError as exc:
                self.db.rollback()
                results[name] = {"status": "UNAVAILABLE" if exc.status_code == 503 else "REJECTED", "error": exc.message}
                log_event(logger, logging.WARNING, "Analytics sync source failed", source=name, error=exc.message)

        ok = [r["status"] == "OK" for r in results.values()]
        run = self.db.get(SyncRun, run.id)
        run.status = "COMPLETED" if all(ok) else ("PARTIAL" if any(ok) else "FAILED")
        run.finished_at = datetime.now(timezone.utc)
        run.details_json = json.dumps(results)
        self.db.commit()
        self.on_change()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service="analytics-service",
            action="ANALYTICS_SYNC",
            resource=f"sync:{run.id}",
            outcome="SUCCESS" if run.status == "COMPLETED" else run.status,
            details={"sources": {k: v["status"] for k, v in results.items()}},
        )
        return {"sync_id": run.id, "status": run.status, "sources": results}

    # ------------------------------------------------------------------ Core HR
    def _sync_core_hr(self, token: str) -> dict[str, Any]:
        today = date.today().isoformat()
        for d in self.core_hr.departments(token):
            dept = self.db.get(DepartmentDim, d["id"]) or DepartmentDim(id=d["id"])
            dept.name = d["name"]
            self.db.add(dept)

        employees = self.core_hr.employees(token)
        dept_of: dict[str, str | None] = {}
        for e in employees:
            fact = self.db.get(WorkforceFact, e["id"]) or WorkforceFact(employee_id=e["id"], source=SOURCE_CORE_HR)
            fact.department_id = e.get("department_id")
            fact.position_id = e.get("position_id")
            fact.work_arrangement = e.get("work_arrangement")
            fact.hire_date = (e.get("hire_date") or today)[:10]
            fact.employment_status = fact.employment_status or "ACTIVE"
            if e.get("base_salary") is not None:
                fact.monthly_salary = float(e["base_salary"])
            self.db.add(fact)
            apply_employment_status(fact, e.get("employment_status"), today)
            dept_of[e["id"]] = e.get("department_id")

        # Attendance and leave are reduced to department-month totals straight away.
        buckets: dict[tuple[str, str], dict[str, float]] = defaultdict(lambda: defaultdict(float))
        attendance = self.core_hr.attendance(token)
        for rec in attendance:
            dept = dept_of.get(rec["employee_id"])
            if dept:
                bucket = buckets[(dept, period_of(rec["work_date"]))]
                bucket["recorded_days"] += 1
                bucket["hours"] += float(rec.get("hours_worked") or 0.0)
                bucket["overtime"] += float(rec.get("overtime_hours") or 0.0)
        leaves = [lr for lr in self.core_hr.leave_requests(token) if lr.get("status") == "APPROVED"]
        for lr in leaves:
            dept = dept_of.get(lr["employee_id"])
            if dept and lr.get("leave_type") not in PLANNED_LEAVE_TYPES:
                bucket = buckets[(dept, period_of(lr["start_date"]))]
                bucket["absence"] += float(lr.get("days_requested") or 0.0)
                bucket["recorded_days"] += float(lr.get("days_requested") or 0.0)
                if lr.get("leave_type") == "SICK":
                    bucket["sick"] += float(lr.get("days_requested") or 0.0)

        for (dept, period), b in buckets.items():
            row = (
                self.db.query(AttendanceMonthly)
                .filter_by(department_id=dept, period=period, source=SOURCE_CORE_HR)
                .first()
            ) or AttendanceMonthly(department_id=dept, period=period, source=SOURCE_CORE_HR)
            # Live records are sparse, so the denominator is the days Core HR actually recorded (worked or absent),
            # not the full calendar: an unrecorded day is unknown, not attended.
            row.scheduled_days = round(b["recorded_days"], 1)
            row.absence_days = round(b["absence"], 1)
            row.sick_days = round(b["sick"], 1)
            row.hours_worked = round(b["hours"], 1)
            row.overtime_hours = round(b["overtime"], 1)
            self.db.add(row)

        runs = [r for r in self.core_hr.payroll_runs(token) if r.get("status") in COMPLETED_PAYROLL_STATUSES]
        latest_per_period: dict[str, dict[str, Any]] = {}
        for r in runs:  # Core HR lists newest first
            latest_per_period.setdefault(r["period"], r)
        for r in latest_per_period.values():
            upsert_payroll_fact(
                self.db,
                period=r["period"],
                run_id=r["id"],
                employee_count=int(r.get("employee_count") or 0),
                total_gross=float(r.get("total_gross") or 0.0),
                total_net=float(r.get("total_net") or 0.0),
                employer_contributions=float(r["total_sgk_employer"]) if r.get("total_sgk_employer") is not None else None,
            )
        return {
            "employees": len(employees),
            "attendance_records": len(attendance),
            "approved_leave_requests": len(leaves),
            "payroll_periods": len(latest_per_period),
        }

    # ------------------------------------------------------------------ Talent
    def _sync_talent(self, token: str) -> dict[str, Any]:
        today = date.today().isoformat()
        requisitions = self.talent.requisitions(token)
        for req in requisitions:
            apps = self.talent.applications(token, req["id"])
            fact = self.db.get(RecruitmentFact, req["id"]) or RecruitmentFact(requisition_id=req["id"], source=SOURCE_TALENT)
            fact.department_id = req.get("department_id")
            fact.opened_on = (req.get("created_at") or today)[:10]
            fact.headcount = int(req.get("headcount") or 1)
            fact.applications = len(apps)
            fact.offers = sum(1 for a in apps if a.get("stage") in OFFER_STAGES or a.get("offered_salary") is not None)
            fact.hires = int(req.get("hired_count") or sum(1 for a in apps if a.get("stage") == "HIRED"))
            if req.get("status") != "OPEN" and fact.status == "OPEN" and fact.filled_on is None:
                fact.filled_on = today  # Talent exposes no close date; the first sync that sees it closed records it
            fact.status = "OPEN" if req.get("status") == "OPEN" else "CLOSED"
            self.db.add(fact)
            role = self.db.get(OpenRoleFact, req["id"]) or OpenRoleFact(requisition_id=req["id"], source=SOURCE_TALENT)
            role.position_id = req.get("position_id")
            role.department_id = req.get("department_id")
            role.title = req.get("title")
            role.status = fact.status
            self.db.add(role)
        return {"requisitions": len(requisitions), **self._sync_skills(token)}

    def _sync_skills(self, token: str) -> dict[str, Any]:
        """3.2.4: competency catalogue, programmes, role requirements (career path steps) and live assessments.

        Talent exposes assessments per employee as skill gaps (current below target), so live employees contribute
        the competencies they are still developing; met requirements are not visible through that API.
        """
        competencies = self.talent.competencies(token)
        for c in competencies:
            self.db.merge(CompetencyDim(id=c["id"], name=c["name"], category=c.get("category") or "TECHNICAL", source=SOURCE_TALENT))
        programs = self.talent.programs(token)
        for p in programs:
            self.db.merge(LearningProgramDim(
                id=p["id"], title=p["title"], competency_ids_json=json.dumps(p.get("competency_ids") or []),
                duration_hours=float(p.get("duration_hours") or 8.0), source=SOURCE_TALENT,
            ))
        steps = 0
        for path in self.talent.career_paths(token):
            for step in path.get("steps", []):
                position_id = step.get("position_id")
                if not position_id:
                    continue
                role = self.db.get(RoleProfile, position_id) or RoleProfile(position_id=position_id, department_default=False)
                role.title = step.get("title") or role.title or position_id
                role.grade = step.get("grade") or role.grade
                role.required_json = json.dumps(step.get("required_competencies") or {})
                role.source = SOURCE_TALENT
                if role.department_id is None:
                    incumbent = self.db.query(WorkforceFact).filter(WorkforceFact.position_id == position_id).first()
                    role.department_id = incumbent.department_id if incumbent else None
                self.db.add(role)
                steps += 1
        assessed = 0
        live = self.db.query(WorkforceFact).filter(WorkforceFact.source == SOURCE_CORE_HR, WorkforceFact.termination_date.is_(None)).all()
        for emp in live:
            gaps = self.talent.skill_gaps(token, emp.employee_id)
            self.db.query(SkillLevel).filter(SkillLevel.employee_id == emp.employee_id, SkillLevel.source == SOURCE_TALENT).delete()
            for g in gaps:
                self.db.add(SkillLevel(
                    employee_id=emp.employee_id, competency_id=g["competency_id"], current_level=int(g["current_level"]),
                    target_level=int(g["target_level"]), assessed_on=date.today().isoformat(), source=SOURCE_TALENT,
                ))
            assessed += 1 if gaps else 0
        return {"competencies": len(competencies), "programs": len(programs), "role_requirements": steps, "employees_with_skill_gaps": assessed}
