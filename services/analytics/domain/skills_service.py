"""3.2.4 Skills & Talent Intelligence: organisational skill gaps, internal role matching and development plans.

Access (SEC-02, PRI-02/03):
- HR / System Admin: everything, organisation-wide or per department; individual profiles and role matches.
- Manager: aggregates for their own department, and the profile of someone in their own department.
- Payroll Admin and Employees: no access.
Individual views (role matches, profiles) are recorded in the audit log (SEC-07). Aggregates for groups under
the k threshold are suppressed, as on the dashboard.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from platform_shared.security import Role
from services.analytics.domain import skills as sk
from services.analytics.domain.access import resolve_scope
from services.analytics.domain.errors import DomainError
from services.analytics.domain.kpis import is_active
from services.analytics.domain.principal import Principal
from services.analytics.persistence.models import (
    CompetencyDim,
    DepartmentDim,
    LearningProgramDim,
    OpenRoleFact,
    RoleProfile,
    SkillLevel,
    WorkforceFact,
)


CACHE_PREFIX = "analytics:skills:"
SKILL_ROLES = {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value, Role.MANAGER.value}
TOP_MATCHES_PER_ROLE = 3


@dataclass
class SkillsData:
    as_of: date
    people: list[sk.Person]
    headcount_by_dept: dict[str, int]
    roles: dict[str, dict[str, Any]]  # role id -> title, department_id, grade, required, default
    competencies: dict[str, dict[str, str]]
    programs: list[dict[str, Any]]
    open_roles: dict[str, int]  # role id -> open requisitions
    department_names: dict[str, str]

    def required(self, role_id: str | None) -> dict[str, int]:
        return self.roles[role_id]["required"] if role_id in self.roles else {}


class SkillsService:
    def __init__(self, db: Session, cache: TTLCache, audit: AuditLogger, min_group_size: int) -> None:
        self.db = db
        self.cache = cache
        self.audit = audit
        self.min_group_size = min_group_size

    # ------------------------------------------------------------------ data
    def _data(self) -> SkillsData:
        today = date.today()
        key = f"{CACHE_PREFIX}data|{today.isoformat()}"
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        roles = {
            r.position_id: {
                "title": r.title, "department_id": r.department_id, "grade": r.grade,
                "required": {c: int(v) for c, v in json.loads(r.required_json).items()},
                "department_default": r.department_default,
            }
            for r in self.db.query(RoleProfile)
        }
        defaults = {r["department_id"]: rid for rid, r in roles.items() if r["department_default"] and r["department_id"]}
        levels: dict[str, dict[str, int]] = defaultdict(dict)
        for s in self.db.query(SkillLevel):
            levels[s.employee_id][s.competency_id] = s.current_level
        people, headcount = [], defaultdict(int)
        for f in self.db.query(WorkforceFact):
            if not is_active(f, today):
                continue
            dept = f.department_id or "unassigned"
            headcount[dept] += 1
            role_id = f.position_id if f.position_id in roles else defaults.get(dept)
            people.append(sk.Person(employee_id=f.employee_id, department_id=dept, role_id=role_id, levels=dict(levels.get(f.employee_id, {}))))
        open_roles: dict[str, int] = defaultdict(int)
        for o in self.db.query(OpenRoleFact).filter(OpenRoleFact.status == "OPEN"):
            if o.position_id:
                open_roles[o.position_id] += 1
        data = SkillsData(
            as_of=today,
            people=sorted(people, key=lambda p: p.employee_id),
            headcount_by_dept=dict(headcount),
            roles=roles,
            competencies={c.id: {"name": c.name, "category": c.category} for c in self.db.query(CompetencyDim)},
            programs=[
                {"id": p.id, "title": p.title, "competency_ids": json.loads(p.competency_ids_json), "duration_hours": p.duration_hours}
                for p in self.db.query(LearningProgramDim).order_by(LearningProgramDim.title)
            ],
            open_roles=dict(open_roles),
            department_names={d.id: d.name for d in self.db.query(DepartmentDim)},
        )
        self.cache.set(key, data)
        return data

    def _name(self, data: SkillsData, competency_id: str) -> str:
        return data.competencies.get(competency_id, {}).get("name", competency_id)

    def _gaps_out(self, data: SkillsData, gaps: list[sk.Gap]) -> list[dict[str, Any]]:
        return [
            {"competency_id": g.competency_id, "competency": self._name(data, g.competency_id), "current_level": g.current_level or None,
             "required_level": g.required_level, "gap": g.points}
            for g in gaps
        ]

    def _plan_out(self, data: SkillsData, gaps: list[sk.Gap]) -> list[dict[str, Any]]:
        return [{**p, "competencies": [self._name(data, c) for c in p["competencies"]]} for p in sk.development_plan(gaps, data.programs)]

    @staticmethod
    def _check_role(principal: Principal) -> None:
        if principal.role not in SKILL_ROLES:
            raise DomainError("Skills analytics are available to HR and managers only.", status_code=403)

    def _audit(self, principal: Principal, action: str, resource: str, details: dict[str, Any]) -> None:
        self.audit.record(
            actor_id=principal.username, actor_role=principal.role, service="analytics-service",
            action=action, resource=resource, details=details,
        )

    # ------------------------------------------------------------------ organisation view
    def overview(self, principal: Principal, department_id: str | None) -> dict[str, Any]:
        self._check_role(principal)
        scope = resolve_scope(self.db, principal, department_id)
        if department_id and not self.db.get(DepartmentDim, department_id):
            raise DomainError("Unknown department.", status_code=404)
        data = self._data()
        dept = scope.department_id
        people = [p for p in data.people if dept is None or p.department_id == dept]
        k = self.min_group_size
        result: dict[str, Any] = {
            "as_of": data.as_of.isoformat(),
            "scope": {"level": "DEPARTMENT" if dept else "ORGANIZATION", "department_id": dept,
                      "department_name": data.department_names.get(dept) if dept else None},
            "employees": len(people),
            "suppressed": len(people) < k,
            "privacy": {"min_group_size": k},
        }
        if result["suppressed"]:
            return result

        assessed = [p for p in people if p.levels]
        with_role = [p for p in assessed if data.required(p.role_id)]
        fits = [sk.fit(p.levels, data.required(p.role_id)) for p in with_role]
        result["coverage"] = {
            "assessed": len(assessed),
            "assessed_pct": round(100.0 * len(assessed) / len(people), 1),
            "measured_against_role": len(with_role),
            "meeting_all_requirements_pct": round(100.0 * sum(1 for f in fits if f.readiness == "READY_NOW") / len(fits), 1) if fits else None,
            "avg_role_fit_pct": round(sum(f.fit_pct for f in fits) / len(fits), 1) if fits else None,
        }

        role_reqs = {rid: r["required"] for rid, r in data.roles.items()}
        open_demand: dict[str, int] = defaultdict(int)
        for rid, n in data.open_roles.items():
            if rid in data.roles and (dept is None or data.roles[rid]["department_id"] == dept):
                for c in role_reqs[rid]:
                    open_demand[c] += n
        gaps = sk.competency_gaps(assessed, role_reqs, data.competencies)
        result["skill_gaps"] = [
            {
                **g,
                "competency": self._name(data, g["competency_id"]),
                "category": data.competencies[g["competency_id"]]["category"],
                "open_role_demand": open_demand.get(g["competency_id"], 0),
                "programs": [p["title"] for p in data.programs if g["competency_id"] in p["competency_ids"]],
            }
            for g in gaps
            if g["required_by"] or g["assessed"]
        ]

        # Expert coverage: people at expert level against the seats whose role needs that skill at expert level.
        seats: dict[str, int] = defaultdict(int)
        seat_roles: dict[str, set[str]] = defaultdict(set)
        for p in people:
            for c, lvl in data.required(p.role_id).items():
                if lvl >= sk.EXPERT_LEVEL:
                    seats[c] += 1
                    seat_roles[c].add(data.roles[p.role_id]["title"])
        experts = {g["competency_id"]: g["experts"] for g in gaps}
        coverage = [
            {"competency_id": c, "competency": self._name(data, c), "experts": experts.get(c, 0), "seats_needing_expert": n,
             "coverage_ratio": round(experts.get(c, 0) / n, 2), "shortage": experts.get(c, 0) < n, "roles": sorted(seat_roles[c])}
            for c, n in seats.items()
        ]
        result["expert_coverage"] = sorted(coverage, key=lambda e: (e["coverage_ratio"], e["competency"]))

        # Training priorities: which programmes close the most requirement gap points in scope.
        priorities = []
        for prog in data.programs:
            benefit, points = 0, 0
            for p, f in zip(with_role, fits):
                closes = sum(g.points for g in f.gaps if g.competency_id in prog["competency_ids"])
                if closes:
                    benefit += 1
                    points += closes
            if benefit:
                priorities.append({
                    "program_id": prog["id"], "title": prog["title"], "duration_hours": prog["duration_hours"],
                    "competencies": [self._name(data, c) for c in prog["competency_ids"]],
                    "employees_benefiting": benefit, "gap_points_closed": points,
                    "training_hours": round(benefit * prog["duration_hours"]),
                })
        result["training_priorities"] = sorted(priorities, key=lambda p: (-p["gap_points_closed"], p["duration_hours"]))

        # Internal bench per role: who outside the role is ready (counts only).
        bench = []
        for rid, r in sorted(data.roles.items(), key=lambda kv: kv[1]["title"]):
            if dept is not None and r["department_id"] != dept:
                continue
            candidates = [
                sk.fit(p.levels, r["required"]).readiness
                for p in assessed
                if p.role_id != rid and sk.move_type(data.roles.get(p.role_id, {}).get("grade"), r["grade"]) != "STEP_BACK"
            ]
            bench.append({
                "role_id": rid, "title": r["title"], "department_id": r["department_id"], "grade": r["grade"],
                "incumbents": sum(1 for p in people if p.role_id == rid),
                "open_requisitions": data.open_roles.get(rid, 0),
                "ready_now": candidates.count("READY_NOW"),
                "ready_soon": candidates.count("READY_SOON"),
            })
        result["internal_bench"] = bench

        if dept is None:
            result["heatmap"] = self._heatmap(data, role_reqs, k)
        return result

    def _heatmap(self, data: SkillsData, role_reqs: dict[str, dict[str, int]], k: int) -> dict[str, Any]:
        """Department x competency: share of the people whose role requires it who meet the requirement."""
        by_dept: dict[str, list[sk.Person]] = defaultdict(list)
        for p in data.people:
            by_dept[p.department_id].append(p)
        competencies = [c for c in data.competencies if any(c in r for r in role_reqs.values())]
        rows = []
        for d, members in sorted(by_dept.items(), key=lambda kv: data.department_names.get(kv[0], kv[0])):
            small = len(members) < k
            cells = {}
            if not small:
                for g in sk.competency_gaps([m for m in members if m.levels], role_reqs, competencies):
                    cells[g["competency_id"]] = {"share_meeting_pct": g["share_meeting_pct"], "required_by": g["required_by"]}
            rows.append({"department_id": d, "department_name": data.department_names.get(d, d), "employees": len(members),
                         "suppressed": small, "cells": cells})
        return {"competencies": [{"competency_id": c, "competency": self._name(data, c)} for c in competencies], "rows": rows}

    # ------------------------------------------------------------------ roles & matching
    def roles(self, principal: Principal) -> list[dict[str, Any]]:
        self._check_role(principal)
        data = self._data()
        return [
            {"role_id": rid, "title": r["title"], "department_id": r["department_id"], "grade": r["grade"],
             "requirements": [{"competency_id": c, "competency": self._name(data, c), "level": lvl} for c, lvl in r["required"].items()],
             "open_requisitions": data.open_roles.get(rid, 0)}
            for rid, r in sorted(data.roles.items(), key=lambda kv: (-data.open_roles.get(kv[0], 0), kv[1]["title"]))
        ]

    def role_matches(self, principal: Principal, role_id: str, limit: int, department_id: str | None) -> dict[str, Any]:
        if not principal.is_hr:
            raise DomainError("Internal candidate matching is available to HR only.", status_code=403)
        data = self._data()
        role = data.roles.get(role_id)
        if role is None:
            raise DomainError("Unknown role.", status_code=404)
        candidates = []
        for p in data.people:
            if p.role_id == role_id or not p.levels or (department_id and p.department_id != department_id):
                continue
            current = data.roles.get(p.role_id, {})
            move = sk.move_type(current.get("grade"), role["grade"])
            if move == "STEP_BACK":  # a senior person is not a candidate for a junior opening
                continue
            f = sk.fit(p.levels, role["required"])
            candidates.append({
                "employee_id": p.employee_id,
                "department_id": p.department_id,
                "department_name": data.department_names.get(p.department_id, p.department_id),
                "current_role": current.get("title"),
                "move": move,
                "fit_pct": f.fit_pct,
                "readiness": f.readiness,
                "gap_points": f.gap_points,
                "gaps": self._gaps_out(data, f.gaps),
                "development_plan": self._plan_out(data, f.gaps),
            })
        candidates.sort(key=lambda c: (-c["fit_pct"], c["gap_points"], c["employee_id"]))
        selected = candidates[:limit]
        self._audit(principal, "SKILLS_ROLE_MATCH_VIEWED", f"role:{role_id}", {"returned": len(selected), "department_id": department_id})
        return {
            "role": {"role_id": role_id, "title": role["title"], "grade": role["grade"], "department_id": role["department_id"],
                     "requirements": [{"competency_id": c, "competency": self._name(data, c), "level": lvl} for c, lvl in role["required"].items()],
                     "open_requisitions": data.open_roles.get(role_id, 0)},
            "summary": {r: sum(1 for c in candidates if c["readiness"] == r) for r in ("READY_NOW", "READY_SOON", "DEVELOP")},
            "candidates": selected,
            "total_candidates": len(candidates),
        }

    def employee_profile(self, principal: Principal, employee_id: str) -> dict[str, Any]:
        self._check_role(principal)
        data = self._data()
        person = next((p for p in data.people if p.employee_id == employee_id), None)
        if person is None:
            raise DomainError("Employee not found among active employees.", status_code=404)
        if not principal.is_hr:
            own = resolve_scope(self.db, principal, None).department_id
            if person.department_id != own:
                raise DomainError("Managers can only view profiles in their own department.", status_code=403)
        required = data.required(person.role_id)
        f = sk.fit(person.levels, required)
        role = data.roles.get(person.role_id, {})
        next_roles = []
        for rid, r in data.roles.items():
            if rid == person.role_id:
                continue
            nf = sk.fit(person.levels, r["required"])
            next_roles.append({"role_id": rid, "title": r["title"], "grade": r["grade"], "move": sk.move_type(role.get("grade"), r["grade"]),
                               "fit_pct": nf.fit_pct, "readiness": nf.readiness, "gaps": self._gaps_out(data, nf.gaps)})
        next_roles = [r for r in next_roles if r["move"] != "STEP_BACK"]
        next_roles.sort(key=lambda r: (-r["fit_pct"], r["title"]))
        self._audit(principal, "SKILLS_PROFILE_VIEWED", f"employee:{employee_id}", {})
        return {
            "employee_id": employee_id,
            "department_id": person.department_id,
            "department_name": data.department_names.get(person.department_id, person.department_id),
            "role": {"role_id": person.role_id, "title": role.get("title"), "grade": role.get("grade")},
            "assessed": bool(person.levels),
            "skills": sorted(
                ({"competency_id": c, "competency": self._name(data, c), "level": person.levels.get(c),
                  "required_level": required.get(c)} for c in set(person.levels) | set(required)),
                key=lambda s: (s["required_level"] is None, s["competency"]),
            ),
            "role_fit": {"fit_pct": f.fit_pct, "readiness": f.readiness, "gaps": self._gaps_out(data, f.gaps)},
            "development_plan": self._plan_out(data, f.gaps),
            "career_options": next_roles[:TOP_MATCHES_PER_ROLE],
        }
