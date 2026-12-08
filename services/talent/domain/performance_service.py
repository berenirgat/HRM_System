"""Domain service for 2.2.3 Performance & Goal Management (KPIs/OKRs, appraisals, 360 feedback).

Completing an appraisal publishes PerformanceEvaluationCompleted for Analytics (Table 2, PRI-07/08 minimized).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from services.talent.domain.access import AccessPolicy
from services.talent.domain.errors import DomainError
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import (
    CycleCreate,
    EvaluationCreate,
    FeedbackCreate,
    GoalCreate,
    GoalProgress,
)
from services.talent.events.contracts import build_performance_evaluation_completed_event
from services.talent.events.publisher import TalentEventPublisher
from services.talent.persistence.models import (
    FeedbackEntry,
    Goal,
    PerformanceEvaluation,
    ReviewCycle,
    TalentProfile,
)


SERVICE = "talent-service"
MANAGER_WEIGHT = 0.6  # overall rating = 60% manager appraisal + 40% average 360 feedback


def _goal_dict(goal: Goal) -> dict[str, Any]:
    progress = round(min(100.0, 100.0 * goal.current_value / goal.target_value), 1) if goal.target_value else 0.0
    return {
        "id": goal.id,
        "employee_id": goal.employee_id,
        "goal_type": goal.goal_type,
        "title": goal.title,
        "target_value": goal.target_value,
        "current_value": goal.current_value,
        "unit": goal.unit,
        "weight": goal.weight,
        "due_date": goal.due_date,
        "status": goal.status,
        "progress_pct": progress,
    }


class PerformanceService:
    def __init__(
        self,
        db: Session,
        audit: AuditLogger,
        publisher: TalentEventPublisher,
        access: AccessPolicy,
    ) -> None:
        self.db = db
        self.audit = audit
        self.publisher = publisher
        self.access = access

    # ------------------------------------------------------------------ cycles
    def create_cycle(self, payload: CycleCreate) -> dict[str, Any]:
        if self.db.query(ReviewCycle).filter(ReviewCycle.name == payload.name).first():
            raise DomainError("Review cycle name already exists.", status_code=409)
        cycle = ReviewCycle(name=payload.name, start_date=payload.start_date, end_date=payload.end_date)
        self.db.add(cycle)
        self.db.commit()
        self.db.refresh(cycle)
        return {"id": cycle.id, "name": cycle.name, "start_date": cycle.start_date, "end_date": cycle.end_date, "status": cycle.status}

    def list_cycles(self) -> list[dict[str, Any]]:
        return [
            {"id": c.id, "name": c.name, "start_date": c.start_date, "end_date": c.end_date, "status": c.status}
            for c in self.db.query(ReviewCycle).order_by(ReviewCycle.start_date.desc()).all()
        ]

    def _get_cycle(self, cycle_id: str) -> ReviewCycle:
        cycle = self.db.query(ReviewCycle).filter(ReviewCycle.id == cycle_id).first()
        if not cycle:
            raise DomainError("Review cycle not found.", status_code=404)
        if cycle.status != "OPEN":
            raise DomainError("Review cycle is closed.", status_code=409)
        return cycle

    # ------------------------------------------------------------------ goals (KPIs / OKRs)
    def create_goal(self, payload: GoalCreate, principal: Principal) -> dict[str, Any]:
        employee_id = payload.employee_id or principal.require_employee_id()
        self.access.assert_can_view(principal, employee_id)
        goal = Goal(
            employee_id=employee_id,
            goal_type=payload.goal_type,
            title=payload.title,
            target_value=payload.target_value,
            unit=payload.unit,
            weight=payload.weight,
            due_date=payload.due_date,
            created_by=principal.username,
        )
        self.db.add(goal)
        self.db.commit()
        self.db.refresh(goal)
        return _goal_dict(goal)

    def list_goals(self, employee_id: str | None, principal: Principal) -> list[dict[str, Any]]:
        target = employee_id or principal.require_employee_id()
        self.access.assert_can_view(principal, target)
        goals = self.db.query(Goal).filter(Goal.employee_id == target).order_by(Goal.created_at).all()
        return [_goal_dict(g) for g in goals]

    def update_goal_progress(self, goal_id: str, payload: GoalProgress, principal: Principal) -> dict[str, Any]:
        goal = self.db.query(Goal).filter(Goal.id == goal_id).first()
        if not goal:
            raise DomainError("Goal not found.", status_code=404)
        self.access.assert_can_view(principal, goal.employee_id)
        goal.current_value = payload.current_value
        goal.status = "ACHIEVED" if goal.current_value >= goal.target_value else "ACTIVE"
        self.db.commit()
        return _goal_dict(goal)

    # ------------------------------------------------------------------ appraisals
    def create_evaluation(self, payload: EvaluationCreate, principal: Principal) -> dict[str, Any]:
        self._get_cycle(payload.cycle_id)
        self.access.assert_can_supervise(principal, payload.employee_id)
        if (
            self.db.query(PerformanceEvaluation)
            .filter(
                PerformanceEvaluation.cycle_id == payload.cycle_id,
                PerformanceEvaluation.employee_id == payload.employee_id,
            )
            .first()
        ):
            raise DomainError("An appraisal already exists for this employee in this cycle.", status_code=409)
        ev = PerformanceEvaluation(
            cycle_id=payload.cycle_id,
            employee_id=payload.employee_id,
            evaluator_employee_id=principal.employee_id,
            rating=payload.rating,
            comments=payload.comments,
        )
        self.db.add(ev)
        self.db.commit()
        self.db.refresh(ev)
        return self._evaluation_dict(ev)

    def add_feedback(self, payload: FeedbackCreate, principal: Principal) -> dict[str, Any]:
        """360-degree / continuous feedback: any employee may give peer feedback; SELF must target oneself."""
        self._get_cycle(payload.cycle_id)
        from_id = principal.require_employee_id()
        if payload.relationship_type == "SELF" and payload.employee_id != from_id:
            raise DomainError("Self-assessment must be about yourself.", status_code=400)
        if payload.relationship_type != "SELF" and payload.employee_id == from_id:
            raise DomainError("You cannot give peer feedback about yourself.", status_code=400)
        entry = FeedbackEntry(
            cycle_id=payload.cycle_id,
            employee_id=payload.employee_id,
            from_employee_id=from_id,
            relationship_type=payload.relationship_type,
            rating=payload.rating,
            comment=payload.comment,
        )
        self.db.add(entry)
        self.db.commit()
        self.db.refresh(entry)
        return {"id": entry.id, "employee_id": entry.employee_id, "relationship_type": entry.relationship_type, "rating": entry.rating}

    def _evaluation_dict(self, ev: PerformanceEvaluation) -> dict[str, Any]:
        return {
            "id": ev.id,
            "cycle_id": ev.cycle_id,
            "employee_id": ev.employee_id,
            "evaluator_employee_id": ev.evaluator_employee_id,
            "rating": ev.rating,
            "comments": ev.comments,
            "status": ev.status,
            "overall_rating": ev.overall_rating,
        }

    def complete_evaluation(self, evaluation_id: str, principal: Principal) -> dict[str, Any]:
        ev = self.db.query(PerformanceEvaluation).filter(PerformanceEvaluation.id == evaluation_id).first()
        if not ev:
            raise DomainError("Evaluation not found.", status_code=404)
        self.access.assert_can_supervise(principal, ev.employee_id)
        if ev.status == "COMPLETED":
            raise DomainError("Evaluation is already completed.", status_code=409)
        feedback = (
            self.db.query(FeedbackEntry)
            .filter(FeedbackEntry.cycle_id == ev.cycle_id, FeedbackEntry.employee_id == ev.employee_id)
            .all()
        )
        if feedback:
            avg_feedback = sum(f.rating for f in feedback) / len(feedback)
            overall = MANAGER_WEIGHT * ev.rating + (1 - MANAGER_WEIGHT) * avg_feedback
        else:
            overall = float(ev.rating)
        ev.overall_rating = round(overall, 2)
        ev.status = "COMPLETED"
        ev.completed_at = datetime.now(timezone.utc)

        profile = self.db.query(TalentProfile).filter(TalentProfile.employee_id == ev.employee_id).first()
        if profile is None:
            profile = TalentProfile(employee_id=ev.employee_id)
            self.db.add(profile)
        profile.performance_rating = ev.overall_rating
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="EVALUATION_COMPLETED",
            resource=f"evaluation:{ev.id}",
            details={"employee_id": ev.employee_id, "overall_rating": ev.overall_rating},
        )
        delivery = self.publisher.publish(
            build_performance_evaluation_completed_event(
                evaluation_id=ev.id,
                employee_id=ev.employee_id,
                cycle_id=ev.cycle_id,
                overall_rating=ev.overall_rating,
                completed_at=ev.completed_at.date().isoformat(),
            )
        )
        return {**self._evaluation_dict(ev), "feedback_count": len(feedback), "event": delivery}

    def list_evaluations(self, employee_id: str, principal: Principal) -> list[dict[str, Any]]:
        self.access.assert_can_view(principal, employee_id)
        evaluations = (
            self.db.query(PerformanceEvaluation)
            .filter(PerformanceEvaluation.employee_id == employee_id)
            .order_by(PerformanceEvaluation.created_at.desc())
            .all()
        )
        # An employee only sees appraisals once they are finalized; supervisors see drafts too.
        if not principal.is_hr and not principal.is_manager:
            evaluations = [e for e in evaluations if e.status == "COMPLETED"]
        return [self._evaluation_dict(e) for e in evaluations]
