"""Domain service for 2.2.4 Learning & Development (programs, competency assessment, skill gaps, certifications,
personalized recommendations).
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from services.talent.domain.access import AccessPolicy
from services.talent.domain.errors import DomainError
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import (
    AssessmentCreate,
    CompetencyCreate,
    EnrollmentCompletion,
    EnrollmentCreate,
    ProgramCreate,
)
from services.talent.persistence.models import (
    Certification,
    Competency,
    CompetencyAssessment,
    TrainingEnrollment,
    TrainingProgram,
)


SERVICE = "talent-service"
PASSING_SCORE = 70.0
CERTIFICATION_VALID_DAYS = 730


class LearningService:
    def __init__(self, db: Session, audit: AuditLogger, cache: TTLCache, access: AccessPolicy) -> None:
        self.db = db
        self.audit = audit
        self.cache = cache
        self.access = access

    # ------------------------------------------------------------------ catalog (PER-06 cached)
    def list_competencies(self) -> list[dict[str, Any]]:
        cached = self.cache.get("learning:competencies")
        if cached is not None:
            return cached
        result = [
            {"id": c.id, "name": c.name, "category": c.category, "description": c.description}
            for c in self.db.query(Competency).order_by(Competency.name).all()
        ]
        self.cache.set("learning:competencies", result)
        return result

    def create_competency(self, payload: CompetencyCreate) -> dict[str, Any]:
        if self.db.query(Competency).filter(Competency.name == payload.name).first():
            raise DomainError("Competency already exists.", status_code=409)
        comp = Competency(name=payload.name, category=payload.category, description=payload.description)
        self.db.add(comp)
        self.db.commit()
        self.db.refresh(comp)
        self.cache.invalidate_prefix("learning:")
        return {"id": comp.id, "name": comp.name, "category": comp.category, "description": comp.description}

    def _program_dict(self, p: TrainingProgram) -> dict[str, Any]:
        return {
            "id": p.id,
            "title": p.title,
            "category": p.category,
            "provider": p.provider,
            "duration_hours": p.duration_hours,
            "competency_ids": json.loads(p.competency_ids_json),
            "certification_name": p.certification_name,
        }

    def list_programs(self) -> list[dict[str, Any]]:
        cached = self.cache.get("learning:programs")
        if cached is not None:
            return cached
        result = [
            self._program_dict(p)
            for p in self.db.query(TrainingProgram).filter(TrainingProgram.is_active.is_(True)).order_by(TrainingProgram.title).all()
        ]
        self.cache.set("learning:programs", result)
        return result

    def create_program(self, payload: ProgramCreate) -> dict[str, Any]:
        known = {c["id"] for c in self.list_competencies()}
        unknown = [cid for cid in payload.competency_ids if cid not in known]
        if unknown:
            raise DomainError(f"Unknown competency ids: {unknown}", status_code=404)
        program = TrainingProgram(
            title=payload.title,
            category=payload.category,
            provider=payload.provider,
            duration_hours=payload.duration_hours,
            competency_ids_json=json.dumps(payload.competency_ids),
            certification_name=payload.certification_name,
        )
        self.db.add(program)
        self.db.commit()
        self.db.refresh(program)
        self.cache.invalidate_prefix("learning:")
        return self._program_dict(program)

    # ------------------------------------------------------------------ competency assessment & skill gaps
    def assess(self, payload: AssessmentCreate, principal: Principal) -> dict[str, Any]:
        self.access.assert_can_supervise(principal, payload.employee_id)
        if not self.db.query(Competency).filter(Competency.id == payload.competency_id).first():
            raise DomainError("Competency not found.", status_code=404)
        row = (
            self.db.query(CompetencyAssessment)
            .filter(
                CompetencyAssessment.employee_id == payload.employee_id,
                CompetencyAssessment.competency_id == payload.competency_id,
            )
            .first()
        )
        if row is None:
            row = CompetencyAssessment(employee_id=payload.employee_id, competency_id=payload.competency_id, current_level=1, target_level=1, assessed_by=principal.username)
            self.db.add(row)
        row.current_level = payload.current_level
        row.target_level = payload.target_level
        row.assessed_by = principal.username
        row.assessed_at = datetime.now(timezone.utc)
        self.db.commit()
        return {
            "employee_id": row.employee_id,
            "competency_id": row.competency_id,
            "current_level": row.current_level,
            "target_level": row.target_level,
        }

    def skill_gaps(self, employee_id: str, principal: Principal) -> list[dict[str, Any]]:
        self.access.assert_can_view(principal, employee_id)
        programs = self.list_programs()
        rows = self.db.query(CompetencyAssessment).filter(CompetencyAssessment.employee_id == employee_id).all()
        gaps = []
        for row in rows:
            gap = row.target_level - row.current_level
            if gap > 0:
                gaps.append(
                    {
                        "competency_id": row.competency_id,
                        "competency": row.competency.name,
                        "current_level": row.current_level,
                        "target_level": row.target_level,
                        "gap": gap,
                        "suggested_programs": [p["title"] for p in programs if row.competency_id in p["competency_ids"]],
                    }
                )
        return sorted(gaps, key=lambda g: g["gap"], reverse=True)

    def recommendations(self, employee_id: str, principal: Principal) -> list[dict[str, Any]]:
        """Rule-based personalized recommendations: rank open programs by the total skill gap they would close."""
        self.access.assert_can_view(principal, employee_id)
        gap_by_competency = {g["competency_id"]: g["gap"] for g in self.skill_gaps(employee_id, principal)}
        taken = {
            e.program_id
            for e in self.db.query(TrainingEnrollment).filter(TrainingEnrollment.employee_id == employee_id).all()
        }
        ranked = []
        for program in self.list_programs():
            if program["id"] in taken:
                continue
            closes = [cid for cid in program["competency_ids"] if cid in gap_by_competency]
            if closes:
                ranked.append({**program, "gap_points_closed": sum(gap_by_competency[c] for c in closes)})
        return sorted(ranked, key=lambda p: p["gap_points_closed"], reverse=True)

    # ------------------------------------------------------------------ enrollments & certifications
    def enroll(self, payload: EnrollmentCreate, principal: Principal) -> dict[str, Any]:
        employee_id = payload.employee_id or principal.require_employee_id()
        if employee_id != principal.employee_id:
            self.access.assert_can_supervise(principal, employee_id)
        program = self.db.query(TrainingProgram).filter(TrainingProgram.id == payload.program_id, TrainingProgram.is_active.is_(True)).first()
        if not program:
            raise DomainError("Training program not found.", status_code=404)
        if self.db.query(TrainingEnrollment).filter(TrainingEnrollment.program_id == program.id, TrainingEnrollment.employee_id == employee_id).first():
            raise DomainError("Employee is already enrolled in this program.", status_code=409)
        enrollment = TrainingEnrollment(program_id=program.id, employee_id=employee_id)
        self.db.add(enrollment)
        self.db.commit()
        self.db.refresh(enrollment)
        return {"id": enrollment.id, "program_id": program.id, "employee_id": employee_id, "status": enrollment.status}

    def list_enrollments(self, employee_id: str, principal: Principal) -> list[dict[str, Any]]:
        self.access.assert_can_view(principal, employee_id)
        rows = self.db.query(TrainingEnrollment).filter(TrainingEnrollment.employee_id == employee_id).all()
        return [
            {"id": e.id, "program": e.program.title, "status": e.status, "score": e.score}
            for e in rows
        ]

    def complete_enrollment(self, enrollment_id: str, payload: EnrollmentCompletion, principal: Principal) -> dict[str, Any]:
        enrollment = self.db.query(TrainingEnrollment).filter(TrainingEnrollment.id == enrollment_id).first()
        if not enrollment:
            raise DomainError("Enrollment not found.", status_code=404)
        self.access.assert_can_supervise(principal, enrollment.employee_id)
        if enrollment.status == "COMPLETED":
            raise DomainError("Enrollment is already completed.", status_code=409)
        enrollment.status = "COMPLETED"
        enrollment.score = payload.score
        enrollment.completed_at = datetime.now(timezone.utc)
        program = enrollment.program
        certification = None
        levelled_up: list[str] = []
        if payload.score >= PASSING_SCORE:
            for competency_id in json.loads(program.competency_ids_json):
                row = (
                    self.db.query(CompetencyAssessment)
                    .filter(
                        CompetencyAssessment.employee_id == enrollment.employee_id,
                        CompetencyAssessment.competency_id == competency_id,
                    )
                    .first()
                )
                if row and row.current_level < row.target_level:
                    row.current_level += 1
                    levelled_up.append(row.competency.name)
            if program.certification_name:
                issued = date.today()
                certification = Certification(
                    employee_id=enrollment.employee_id,
                    name=program.certification_name,
                    program_id=program.id,
                    issued_at=issued.isoformat(),
                    expires_at=(issued + timedelta(days=CERTIFICATION_VALID_DAYS)).isoformat(),
                )
                self.db.add(certification)
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="TRAINING_COMPLETED",
            resource=f"enrollment:{enrollment.id}",
            details={"score": payload.score},
        )
        return {
            "id": enrollment.id,
            "status": enrollment.status,
            "score": enrollment.score,
            "certification_issued": certification.name if certification else None,
            "competencies_advanced": levelled_up,
        }

    def list_certifications(self, employee_id: str, principal: Principal) -> list[dict[str, Any]]:
        self.access.assert_can_view(principal, employee_id)
        rows = self.db.query(Certification).filter(Certification.employee_id == employee_id).all()
        return [{"id": c.id, "name": c.name, "issued_at": c.issued_at, "expires_at": c.expires_at} for c in rows]
