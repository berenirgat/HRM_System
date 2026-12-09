"""Synthetic skills inventory for 3.2.4 Skills & Talent Intelligence (Table 3 synthetic data).

Talent holds the competency catalogue, programmes and career paths, but no assessments for the live demo
employees. The baseline stands in for a skills inventory migrated from a legacy system: every baseline
employee who is still active gets assessed levels for the competencies of their department, measured
against the requirements of their role.

The catalogue, programme and engineering role requirements use Talent's own IDs and values, so a sync
refreshes them in place. The baseline is built so the analysis finds realistic patterns: cloud skills
are scarce in engineering, few people are ready for management, recent hires are not assessed yet, and
stronger performers with longer tenure sit above their role's requirements.
"""

from __future__ import annotations

import json
import random
from datetime import date, timedelta

from sqlalchemy.orm import Session

from services.analytics.domain.kpis import is_active
from services.analytics.domain.periods import parse_date
from services.analytics.persistence.models import (
    SOURCE_BASELINE,
    CompetencyDim,
    LearningProgramDim,
    OpenRoleFact,
    PerformanceFact,
    RecruitmentFact,
    RoleProfile,
    SkillLevel,
    WorkforceFact,
)


COMPETENCIES = (
    # Same IDs as Talent's catalogue (2.2.4)
    ("comp-python", "Python Engineering", "TECHNICAL"),
    ("comp-cloud", "Cloud & Kubernetes", "TECHNICAL"),
    ("comp-leadership", "Team Leadership", "LEADERSHIP"),
    ("comp-communication", "Communication", "BEHAVIORAL"),
    ("comp-data", "Data Analysis", "TECHNICAL"),
    # Domain skills of the non-engineering departments
    ("comp-payroll", "Payroll & Tax Compliance", "DOMAIN"),
    ("comp-hr-law", "Employment Law & HR Policy", "DOMAIN"),
    ("comp-strategy", "Strategic Planning", "LEADERSHIP"),
)

# position_id: (title, department, grade, requirements, department default)
ROLES = {
    "pos-jr-swe": ("Software Engineer", "dept-eng", "L3", {"comp-python": 2}, False),
    "pos-swe": ("Senior Software Engineer", "dept-eng", "L4", {"comp-python": 4, "comp-cloud": 3}, False),
    "pos-eng-mgr": ("Engineering Manager", "dept-eng", "L6", {"comp-python": 4, "comp-leadership": 4, "comp-communication": 4}, False),
    "pos-hr-dir": ("HR Operations Director", "dept-hr", "L6", {"comp-hr-law": 4, "comp-leadership": 4, "comp-communication": 4, "comp-data": 2}, False),
    "pos-pay-lead": ("Payroll & Benefits Lead", "dept-fin", "L5", {"comp-payroll": 4, "comp-data": 3, "comp-communication": 3}, False),
    "role-hr-specialist": ("HR Specialist", "dept-hr", "L3", {"comp-hr-law": 3, "comp-communication": 3, "comp-data": 2}, True),
    "role-fin-analyst": ("Financial Analyst", "dept-fin", "L3", {"comp-payroll": 3, "comp-data": 3}, True),
    "role-exec-lead": ("Executive Leader", "dept-exec", "L7", {"comp-leadership": 4, "comp-strategy": 4, "comp-communication": 4, "comp-data": 2}, True),
}

PROGRAMS = (
    ("prog-python-adv", "Advanced Python & Testing", ["comp-python"], 24),
    ("prog-cloud", "Kubernetes Application Developer (CKAD) Prep", ["comp-cloud"], 32),
    ("prog-leadership", "First-Time Manager Program", ["comp-leadership", "comp-communication"], 16),
    ("prog-data", "Data Analysis with SQL and Dashboards", ["comp-data"], 20),
    ("bl-prog-hr-law", "Employment Law Update", ["comp-hr-law"], 12),
    ("bl-prog-payroll", "Payroll Compliance Certificate", ["comp-payroll"], 18),
    ("bl-prog-strategy", "Strategic Leadership Programme", ["comp-strategy", "comp-leadership"], 30),
)

# Competencies assessed in each department (required ones come from the role on top of these)
DEPARTMENT_SKILLS = {
    "dept-eng": ("comp-python", "comp-cloud", "comp-leadership", "comp-communication", "comp-data"),
    "dept-hr": ("comp-hr-law", "comp-communication", "comp-leadership", "comp-data"),
    "dept-fin": ("comp-payroll", "comp-data", "comp-communication", "comp-leadership"),
    "dept-exec": ("comp-leadership", "comp-strategy", "comp-communication", "comp-data"),
}

# Organisation-wide skew of the simulated levels: cloud skills are scarce, people management is thin.
SKILL_SHIFT = {"comp-cloud": -1.0, "comp-leadership": -0.4, "comp-strategy": -0.3}

# Positions of the requisitions the baseline leaves open (in the order they were generated).
OPEN_ROLE_POSITIONS = {
    "dept-eng": ("pos-swe", "pos-swe", "pos-eng-mgr", "pos-jr-swe"),
    "dept-fin": ("pos-pay-lead",),
    "dept-hr": ("role-hr-specialist",),
}

NOT_ASSESSED_BEFORE_DAYS = 90  # new joiners are assessed at the end of probation


def role_for(position_id: str | None, department_id: str | None) -> str | None:
    if position_id in ROLES:
        return position_id
    for role_id, (_, dept, _, _, is_default) in ROLES.items():
        if is_default and dept == department_id:
            return role_id
    return None


def seed_skills_baseline(db: Session, today: date | None = None, seed: int = 2404) -> None:
    today = today or date.today()
    rng = random.Random(seed)
    for comp_id, name, category in COMPETENCIES:
        db.merge(CompetencyDim(id=comp_id, name=name, category=category, source=SOURCE_BASELINE))
    for role_id, (title, dept, grade, required, is_default) in ROLES.items():
        db.merge(RoleProfile(
            position_id=role_id, title=title, department_id=dept, grade=grade,
            required_json=json.dumps(required), department_default=is_default, source=SOURCE_BASELINE,
        ))
    for prog_id, title, comps, hours in PROGRAMS:
        db.merge(LearningProgramDim(id=prog_id, title=title, competency_ids_json=json.dumps(comps), duration_hours=hours, source=SOURCE_BASELINE))

    latest_rating: dict[str, tuple[str, float]] = {}
    for r in db.query(PerformanceFact).filter(PerformanceFact.source == SOURCE_BASELINE).order_by(PerformanceFact.completed_on):
        latest_rating[r.employee_id] = (r.completed_on, r.overall_rating)

    facts = (
        db.query(WorkforceFact)
        .filter(WorkforceFact.source == SOURCE_BASELINE)
        .order_by(WorkforceFact.employee_id)
        .all()
    )
    for fact in facts:
        if not is_active(fact, today):
            continue
        hired = parse_date(fact.hire_date)
        if (today - hired).days < NOT_ASSESSED_BEFORE_DAYS:
            continue
        role = role_for(fact.position_id, fact.department_id)
        required = ROLES[role][3] if role else {}
        assessed_on, rating = latest_rating.get(fact.employee_id, ((hired + timedelta(days=NOT_ASSESSED_BEFORE_DAYS)).isoformat(), 3.4))
        tenure_years = (today - hired).days / 365.25
        ability = 0.6 * (rating - 3.4) + (0.4 if tenure_years > 4 else (-0.5 if tenure_years < 1 else 0.0))
        for comp_id in dict.fromkeys(DEPARTMENT_SKILLS.get(fact.department_id, ()) + tuple(required)):
            anchor = required.get(comp_id, 2.0)
            raw = anchor + 0.3 + ability + SKILL_SHIFT.get(comp_id, 0.0) + rng.gauss(0, 0.8)
            db.add(SkillLevel(
                employee_id=fact.employee_id,
                competency_id=comp_id,
                current_level=int(min(5, max(1, round(raw)))),
                target_level=required.get(comp_id),
                assessed_on=assessed_on,
                source=SOURCE_BASELINE,
            ))

    open_reqs = (
        db.query(RecruitmentFact)
        .filter(RecruitmentFact.source == SOURCE_BASELINE, RecruitmentFact.status == "OPEN")
        .order_by(RecruitmentFact.requisition_id)
        .all()
    )
    taken: dict[str, int] = {}
    for req in open_reqs:
        positions = OPEN_ROLE_POSITIONS.get(req.department_id, ())
        i = taken.get(req.department_id, 0)
        if i >= len(positions):
            continue
        taken[req.department_id] = i + 1
        role_id = positions[i]
        db.add(OpenRoleFact(
            requisition_id=req.requisition_id, position_id=role_id, department_id=req.department_id,
            title=ROLES[role_id][0], status="OPEN", source=SOURCE_BASELINE,
        ))


def seed_skills_data(session_factory, today: date | None = None) -> None:
    """Populate the skills baseline once; runs after the workforce baseline it is derived from."""
    with session_factory() as db:
        if db.query(CompetencyDim).filter(CompetencyDim.source == SOURCE_BASELINE).first():
            return
        if not db.query(WorkforceFact).filter(WorkforceFact.source == SOURCE_BASELINE).first():
            return
        seed_skills_baseline(db, today=today)
        db.commit()
