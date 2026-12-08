"""Domain service for 2.2.5 Career & Succession Planning (high-potentials, career paths, internal mobility,
succession plans). Internal mobility approval applies the new assignment through the Core HR API (Uses View).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from services.talent.domain.access import AccessPolicy
from services.talent.domain.errors import DomainError
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import (
    CareerPathCreate,
    MobilityCreate,
    MobilityDecision,
    PotentialAssessment,
    SuccessionPlanCreate,
    SuccessorCreate,
)
from services.talent.integration.core_hr_client import CoreHrClient
from services.talent.persistence.models import (
    CareerPath,
    CompetencyAssessment,
    MobilityRequest,
    SuccessionPlan,
    SuccessorCandidate,
    TalentProfile,
)


SERVICE = "talent-service"
HIPO_PERFORMANCE_MIN = 4.0
HIPO_POTENTIAL_MIN = 4


class CareerService:
    def __init__(self, db: Session, audit: AuditLogger, core_hr: CoreHrClient, access: AccessPolicy) -> None:
        self.db = db
        self.audit = audit
        self.core_hr = core_hr
        self.access = access

    # ------------------------------------------------------------------ high-potential identification
    def assess_potential(self, payload: PotentialAssessment, principal: Principal) -> dict[str, Any]:
        self.access.assert_can_supervise(principal, payload.employee_id)
        profile = self.db.query(TalentProfile).filter(TalentProfile.employee_id == payload.employee_id).first()
        if profile is None:
            profile = TalentProfile(employee_id=payload.employee_id)
            self.db.add(profile)
        profile.potential_rating = payload.potential_rating
        profile.high_potential = bool(
            profile.performance_rating is not None
            and profile.performance_rating >= HIPO_PERFORMANCE_MIN
            and payload.potential_rating >= HIPO_POTENTIAL_MIN
        )
        profile.assessed_by = principal.username
        profile.assessed_at = datetime.now(timezone.utc)
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="POTENTIAL_ASSESSED",
            resource=f"employee:{payload.employee_id}",
            details={"high_potential": profile.high_potential},
        )
        return self._profile_dict(profile)

    def _profile_dict(self, p: TalentProfile) -> dict[str, Any]:
        return {
            "employee_id": p.employee_id,
            "performance_rating": p.performance_rating,
            "potential_rating": p.potential_rating,
            "high_potential": p.high_potential,
        }

    def list_high_potentials(self) -> list[dict[str, Any]]:
        rows = self.db.query(TalentProfile).filter(TalentProfile.high_potential.is_(True)).all()
        return [self._profile_dict(p) for p in rows]

    # ------------------------------------------------------------------ career paths
    def _path_dict(self, path: CareerPath) -> dict[str, Any]:
        return {"id": path.id, "name": path.name, "description": path.description, "steps": json.loads(path.steps_json)}

    def create_path(self, payload: CareerPathCreate, principal: Principal) -> dict[str, Any]:
        if self.db.query(CareerPath).filter(CareerPath.name == payload.name).first():
            raise DomainError("Career path name already exists.", status_code=409)
        positions = {p["id"] for p in self.core_hr.list_positions(principal.token)}
        for step in payload.steps:
            if step.position_id not in positions:
                raise DomainError(f"Position {step.position_id} not found in Core HR.", status_code=404)
        path = CareerPath(
            name=payload.name,
            description=payload.description,
            steps_json=json.dumps([s.dict() for s in payload.steps]),
        )
        self.db.add(path)
        self.db.commit()
        self.db.refresh(path)
        return self._path_dict(path)

    def list_paths(self) -> list[dict[str, Any]]:
        return [self._path_dict(p) for p in self.db.query(CareerPath).order_by(CareerPath.name).all()]

    def readiness(self, path_id: str, employee_id: str, target_step: int, principal: Principal) -> dict[str, Any]:
        """Share of the target step's required competencies the employee already meets."""
        self.access.assert_can_view(principal, employee_id)
        path = self.db.query(CareerPath).filter(CareerPath.id == path_id).first()
        if not path:
            raise DomainError("Career path not found.", status_code=404)
        steps = json.loads(path.steps_json)
        if not 0 <= target_step < len(steps):
            raise DomainError("Target step is out of range.", status_code=400)
        required: dict[str, int] = steps[target_step]["required_competencies"]
        levels = {
            a.competency_id: a.current_level
            for a in self.db.query(CompetencyAssessment).filter(CompetencyAssessment.employee_id == employee_id).all()
        }
        met = [cid for cid, need in required.items() if levels.get(cid, 0) >= need]
        pct = round(100.0 * len(met) / len(required), 1) if required else 100.0
        return {
            "employee_id": employee_id,
            "path": path.name,
            "target_step": steps[target_step]["title"],
            "requirements_met": len(met),
            "requirements_total": len(required),
            "readiness_pct": pct,
        }

    # ------------------------------------------------------------------ internal mobility
    def _mobility_dict(self, m: MobilityRequest) -> dict[str, Any]:
        return {
            "id": m.id,
            "employee_id": m.employee_id,
            "target_position_id": m.target_position_id,
            "target_position_title": m.target_position_title,
            "status": m.status,
            "reason": m.reason,
        }

    def request_mobility(self, payload: MobilityCreate, principal: Principal) -> dict[str, Any]:
        employee_id = payload.employee_id or principal.require_employee_id()
        if employee_id != principal.employee_id and not principal.is_hr:
            raise DomainError("You can only request mobility for yourself.", status_code=403)
        position = self.core_hr.get_position(principal.token, payload.target_position_id)
        if self.db.query(MobilityRequest).filter(
            MobilityRequest.employee_id == employee_id,
            MobilityRequest.target_position_id == payload.target_position_id,
            MobilityRequest.status == "PENDING",
        ).first():
            raise DomainError("A pending request for this position already exists.", status_code=409)
        req = MobilityRequest(
            employee_id=employee_id,
            target_position_id=position["id"],
            target_position_title=position["title"],
            target_department_id=position["department_id"],
            reason=payload.reason,
        )
        self.db.add(req)
        self.db.commit()
        self.db.refresh(req)
        return self._mobility_dict(req)

    def list_mobility(self, principal: Principal) -> list[dict[str, Any]]:
        query = self.db.query(MobilityRequest).order_by(MobilityRequest.created_at.desc())
        if not principal.is_hr:
            query = query.filter(MobilityRequest.employee_id == principal.require_employee_id())
        return [self._mobility_dict(m) for m in query.all()]

    def decide_mobility(self, request_id: str, payload: MobilityDecision, principal: Principal) -> dict[str, Any]:
        req = self.db.query(MobilityRequest).filter(MobilityRequest.id == request_id).first()
        if not req:
            raise DomainError("Mobility request not found.", status_code=404)
        if req.status != "PENDING":
            raise DomainError("Mobility request is already decided.", status_code=409)
        if payload.approve:
            # Core HR owns the employee record: apply the move through its API (headcount rules enforced there).
            self.core_hr.update_employee_assignment(
                principal.token,
                req.employee_id,
                position_id=req.target_position_id,
                department_id=req.target_department_id,
                reason=f"Internal mobility to {req.target_position_title}",
            )
        req.status = "APPROVED" if payload.approve else "REJECTED"
        req.decided_by = principal.username
        req.decided_at = datetime.now(timezone.utc)
        if payload.reason:
            req.reason = payload.reason
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action=f"MOBILITY_{req.status}",
            resource=f"employee:{req.employee_id}",
            details={"target_position_id": req.target_position_id},
        )
        return self._mobility_dict(req)

    # ------------------------------------------------------------------ succession planning
    def _plan_dict(self, plan: SuccessionPlan) -> dict[str, Any]:
        return {
            "id": plan.id,
            "position_id": plan.position_id,
            "position_title": plan.position_title,
            "incumbent_employee_id": plan.incumbent_employee_id,
            "criticality": plan.criticality,
            "successors": [
                {"employee_id": s.employee_id, "readiness": s.readiness, "notes": s.notes} for s in plan.successors
            ],
        }

    def create_plan(self, payload: SuccessionPlanCreate, principal: Principal) -> dict[str, Any]:
        position = self.core_hr.get_position(principal.token, payload.position_id)
        if self.db.query(SuccessionPlan).filter(SuccessionPlan.position_id == payload.position_id).first():
            raise DomainError("A succession plan already exists for this position.", status_code=409)
        plan = SuccessionPlan(
            position_id=payload.position_id,
            position_title=position["title"],
            incumbent_employee_id=payload.incumbent_employee_id,
            criticality=payload.criticality,
            created_by=principal.username,
        )
        self.db.add(plan)
        self.db.commit()
        self.db.refresh(plan)
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="SUCCESSION_PLAN_CREATED",
            resource=f"position:{plan.position_id}",
        )
        return self._plan_dict(plan)

    def add_successor(self, plan_id: str, payload: SuccessorCreate, principal: Principal) -> dict[str, Any]:
        plan = self.db.query(SuccessionPlan).filter(SuccessionPlan.id == plan_id).first()
        if not plan:
            raise DomainError("Succession plan not found.", status_code=404)
        if payload.employee_id == plan.incumbent_employee_id:
            raise DomainError("The incumbent cannot be their own successor.", status_code=400)
        if self.db.query(SuccessorCandidate).filter(SuccessorCandidate.plan_id == plan.id, SuccessorCandidate.employee_id == payload.employee_id).first():
            raise DomainError("Employee is already a successor for this position.", status_code=409)
        self.core_hr.get_employee(principal.token, payload.employee_id)
        self.db.add(SuccessorCandidate(plan_id=plan.id, employee_id=payload.employee_id, readiness=payload.readiness, notes=payload.notes))
        self.db.commit()
        self.db.refresh(plan)
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="SUCCESSOR_ADDED",
            resource=f"succession_plan:{plan.id}",
            details={"employee_id": payload.employee_id, "readiness": payload.readiness},
        )
        return self._plan_dict(plan)

    def list_plans(self) -> list[dict[str, Any]]:
        return [self._plan_dict(p) for p in self.db.query(SuccessionPlan).order_by(SuccessionPlan.position_title).all()]
