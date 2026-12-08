"""Synthetic prototype seed data for the Talent Service (Table 3: synthetic data in the prototype)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import sessionmaker

from platform_shared.security import encrypt_field
from services.talent.persistence.models import (
    Application,
    Candidate,
    CareerPath,
    Competency,
    Goal,
    JobRequisition,
    ReviewCycle,
    TrainingProgram,
)


# Stable ids let tests, demos and the report refer to seeded records.
COMP_PYTHON = "comp-python"
COMP_CLOUD = "comp-cloud"
COMP_LEADERSHIP = "comp-leadership"
COMP_COMMUNICATION = "comp-communication"
COMP_DATA = "comp-data"
SEED_CYCLE_ID = "cycle-2026-h2"
SEED_REQUISITION_ID = "req-swe-001"
SEED_PROGRAM_CLOUD = "prog-cloud"
SEED_PROGRAM_PYTHON = "prog-python-adv"
SEED_PATH_ID = "path-engineering"


def seed_talent_data(session_factory: sessionmaker) -> None:
    with session_factory() as db:
        if db.query(Competency).first():
            return

        db.add_all(
            [
                Competency(id=COMP_PYTHON, name="Python Engineering", category="TECHNICAL"),
                Competency(id=COMP_CLOUD, name="Cloud & Kubernetes", category="TECHNICAL"),
                Competency(id=COMP_LEADERSHIP, name="Team Leadership", category="LEADERSHIP"),
                Competency(id=COMP_COMMUNICATION, name="Communication", category="BEHAVIORAL"),
                Competency(id=COMP_DATA, name="Data Analysis", category="TECHNICAL"),
            ]
        )
        db.add_all(
            [
                TrainingProgram(
                    id=SEED_PROGRAM_PYTHON,
                    title="Advanced Python & Testing",
                    category="TECHNICAL",
                    duration_hours=24,
                    competency_ids_json=json.dumps([COMP_PYTHON]),
                ),
                TrainingProgram(
                    id=SEED_PROGRAM_CLOUD,
                    title="Kubernetes Application Developer (CKAD) Prep",
                    category="TECHNICAL",
                    provider="CNCF Partner",
                    duration_hours=32,
                    competency_ids_json=json.dumps([COMP_CLOUD]),
                    certification_name="CKAD",
                ),
                TrainingProgram(
                    id="prog-leadership",
                    title="First-Time Manager Program",
                    category="LEADERSHIP",
                    duration_hours=16,
                    competency_ids_json=json.dumps([COMP_LEADERSHIP, COMP_COMMUNICATION]),
                ),
                TrainingProgram(
                    id="prog-data",
                    title="Data Analysis with SQL and Dashboards",
                    category="TECHNICAL",
                    duration_hours=20,
                    competency_ids_json=json.dumps([COMP_DATA]),
                ),
            ]
        )
        db.add(
            CareerPath(
                id=SEED_PATH_ID,
                name="Engineering Track",
                description="Individual contributor to engineering management.",
                steps_json=json.dumps(
                    [
                        {"position_id": "pos-jr-swe", "title": "Software Engineer", "grade": "L3", "required_competencies": {COMP_PYTHON: 2}},
                        {
                            "position_id": "pos-swe",
                            "title": "Senior Software Engineer",
                            "grade": "L4",
                            "required_competencies": {COMP_PYTHON: 4, COMP_CLOUD: 3},
                        },
                        {
                            "position_id": "pos-eng-mgr",
                            "title": "Engineering Manager",
                            "grade": "L6",
                            "required_competencies": {COMP_PYTHON: 4, COMP_LEADERSHIP: 4, COMP_COMMUNICATION: 4},
                        },
                    ]
                ),
            )
        )
        db.add(ReviewCycle(id=SEED_CYCLE_ID, name="2026 H2 Review", start_date="2026-07-01", end_date="2026-12-31"))
        db.add(
            Goal(
                employee_id="emp-004",
                goal_type="OKR",
                title="Reduce API p95 latency",
                target_value=30,
                current_value=12,
                unit="%",
                due_date="2026-12-31",
                created_by="manager.ali",
            )
        )

        db.add(
            JobRequisition(
                id=SEED_REQUISITION_ID,
                title="Senior Software Engineer (Platform)",
                department_id="dept-eng",
                position_id="pos-swe",
                headcount=1,
                description="Own platform services and mentor engineers.",
                required_skills_json=json.dumps(["Python", "Kubernetes", "SQL"]),
                created_by="hr.admin",
            )
        )
        db.flush()
        retention = (datetime.now(timezone.utc) + timedelta(days=730)).date().isoformat()
        candidates = [
            Candidate(
                id="cand-001",
                first_name="Cem",
                last_name="Ozkan",
                email="cem.ozkan@example.com",
                phone_enc=encrypt_field("+90-532-900-0001"),
                resume_text="8 years building Python services on Kubernetes with PostgreSQL and SQL tuning.",
                skills_json=json.dumps(["Python", "Kubernetes", "SQL"]),
                retention_until=retention,
            ),
            Candidate(
                id="cand-002",
                first_name="Neslihan",
                last_name="Tas",
                email="neslihan.tas@example.com",
                phone_enc=encrypt_field("+90-532-900-0002"),
                resume_text="Frontend developer, strong in React and design systems.",
                skills_json=json.dumps(["JavaScript", "React"]),
                retention_until=retention,
            ),
        ]
        db.add_all(candidates)
        db.flush()
        db.add_all(
            [
                Application(id="app-001", requisition_id=SEED_REQUISITION_ID, candidate_id="cand-001"),
                Application(id="app-002", requisition_id=SEED_REQUISITION_ID, candidate_id="cand-002"),
            ]
        )
        db.commit()
