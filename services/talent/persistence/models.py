"""SQLAlchemy ORM models for Module 2 (Talent Acquisition & Development).

The Talent Service references Core HR entities (employees, departments, positions) only by ID.
It never reads or writes the Core HR database (PRI-06).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import relationship

from services.talent.persistence.database import TalentBase


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- 2.2.1 Recruitment & ATS
class JobRequisition(TalentBase):
    __tablename__ = "job_requisitions"

    id = Column(String(36), primary_key=True, default=_uuid)
    title = Column(String(160), nullable=False)
    department_id = Column(String(36), nullable=False, index=True)
    position_id = Column(String(36), nullable=False, index=True)
    headcount = Column(Integer, nullable=False, default=1)
    description = Column(Text, nullable=True)
    required_skills_json = Column(Text, nullable=False, default="[]")
    status = Column(String(16), nullable=False, default="OPEN")  # OPEN | CLOSED
    created_by = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    closed_at = Column(DateTime, nullable=True)

    applications = relationship("Application", back_populates="requisition")


class Candidate(TalentBase):
    __tablename__ = "candidates"

    id = Column(String(36), primary_key=True, default=_uuid)
    first_name = Column(String(80), nullable=False)
    last_name = Column(String(80), nullable=False)
    email = Column(String(160), unique=True, nullable=False, index=True)
    phone_enc = Column(Text, nullable=True)  # AES-256 field encryption (SEC-05/06)
    resume_text = Column(Text, nullable=True)
    skills_json = Column(Text, nullable=False, default="[]")
    source = Column(String(40), nullable=False, default="DIRECT")
    status = Column(String(16), nullable=False, default="ACTIVE")  # ACTIVE | HIRED | ANONYMIZED
    processing_purpose = Column(String(80), nullable=False, default="RECRUITMENT_EVALUATION")  # PRI-01
    retention_until = Column(String(10), nullable=False)  # PRI-04
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class Application(TalentBase):
    __tablename__ = "applications"
    __table_args__ = (UniqueConstraint("requisition_id", "candidate_id", name="uq_application_pair"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    requisition_id = Column(String(36), ForeignKey("job_requisitions.id"), nullable=False, index=True)
    candidate_id = Column(String(36), ForeignKey("candidates.id"), nullable=False, index=True)
    stage = Column(String(16), nullable=False, default="APPLIED")  # APPLIED|SCREENED|INTERVIEW|OFFER|HIRED|REJECTED
    screening_score = Column(Float, nullable=True)
    screening_notes = Column(Text, nullable=True)
    offered_salary = Column(Float, nullable=True)
    decision_by = Column(String(64), nullable=True)
    decision_reason = Column(Text, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    requisition = relationship("JobRequisition", back_populates="applications")
    candidate = relationship("Candidate")
    interviews = relationship("Interview", back_populates="application")


class Interview(TalentBase):
    __tablename__ = "interviews"

    id = Column(String(36), primary_key=True, default=_uuid)
    application_id = Column(String(36), ForeignKey("applications.id"), nullable=False, index=True)
    interviewer_employee_id = Column(String(36), nullable=False, index=True)
    scheduled_at = Column(String(32), nullable=False)
    mode = Column(String(16), nullable=False, default="ONSITE")
    status = Column(String(16), nullable=False, default="SCHEDULED")  # SCHEDULED | COMPLETED
    score = Column(Integer, nullable=True)
    feedback = Column(Text, nullable=True)

    application = relationship("Application", back_populates="interviews")


# ---------------------------------------------------------------- 2.2.2 Onboarding & Offboarding
class OnboardingCase(TalentBase):
    __tablename__ = "onboarding_cases"

    id = Column(String(36), primary_key=True, default=_uuid)
    case_type = Column(String(16), nullable=False)  # ONBOARDING | OFFBOARDING
    subject_name = Column(String(160), nullable=False)
    application_id = Column(String(36), nullable=True)
    employee_id = Column(String(36), nullable=True, index=True)
    target_date = Column(String(10), nullable=False)
    reason = Column(String(160), nullable=True)
    status = Column(String(16), nullable=False, default="OPEN")  # OPEN | COMPLETED
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    completed_at = Column(DateTime, nullable=True)

    tasks = relationship("OnboardingTask", back_populates="case", order_by="OnboardingTask.sequence")


class OnboardingTask(TalentBase):
    __tablename__ = "onboarding_tasks"

    id = Column(String(36), primary_key=True, default=_uuid)
    case_id = Column(String(36), ForeignKey("onboarding_cases.id"), nullable=False, index=True)
    sequence = Column(Integer, nullable=False, default=0)
    title = Column(String(200), nullable=False)
    owner_department = Column(String(40), nullable=False)  # HR | IT | FINANCE | FACILITIES | MANAGER
    status = Column(String(12), nullable=False, default="PENDING")  # PENDING | DONE
    completed_by = Column(String(64), nullable=True)
    completed_at = Column(DateTime, nullable=True)

    case = relationship("OnboardingCase", back_populates="tasks")


# ---------------------------------------------------------------- 2.2.3 Performance & Goal Management
class Goal(TalentBase):
    __tablename__ = "goals"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), nullable=False, index=True)
    goal_type = Column(String(8), nullable=False, default="OKR")  # OKR | KPI
    title = Column(String(200), nullable=False)
    target_value = Column(Float, nullable=False)
    current_value = Column(Float, nullable=False, default=0.0)
    unit = Column(String(24), nullable=False, default="%")
    weight = Column(Float, nullable=False, default=1.0)
    due_date = Column(String(10), nullable=True)
    status = Column(String(12), nullable=False, default="ACTIVE")  # ACTIVE | ACHIEVED
    created_by = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class ReviewCycle(TalentBase):
    __tablename__ = "review_cycles"

    id = Column(String(36), primary_key=True, default=_uuid)
    name = Column(String(80), unique=True, nullable=False)
    start_date = Column(String(10), nullable=False)
    end_date = Column(String(10), nullable=False)
    status = Column(String(12), nullable=False, default="OPEN")


class PerformanceEvaluation(TalentBase):
    __tablename__ = "performance_evaluations"
    __table_args__ = (UniqueConstraint("cycle_id", "employee_id", name="uq_eval_cycle_employee"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    cycle_id = Column(String(36), ForeignKey("review_cycles.id"), nullable=False, index=True)
    employee_id = Column(String(36), nullable=False, index=True)
    evaluator_employee_id = Column(String(36), nullable=True)
    rating = Column(Integer, nullable=False)  # manager appraisal 1-5
    comments = Column(Text, nullable=True)
    status = Column(String(12), nullable=False, default="SUBMITTED")  # SUBMITTED | COMPLETED
    overall_rating = Column(Float, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    completed_at = Column(DateTime, nullable=True)


class FeedbackEntry(TalentBase):
    """360-degree and continuous feedback."""

    __tablename__ = "feedback_entries"

    id = Column(String(36), primary_key=True, default=_uuid)
    cycle_id = Column(String(36), ForeignKey("review_cycles.id"), nullable=False, index=True)
    employee_id = Column(String(36), nullable=False, index=True)
    from_employee_id = Column(String(36), nullable=False)
    relationship_type = Column(String(16), nullable=False)  # SELF | PEER | DIRECT_REPORT
    rating = Column(Integer, nullable=False)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)


# ---------------------------------------------------------------- 2.2.4 Learning & Development
class Competency(TalentBase):
    __tablename__ = "competencies"

    id = Column(String(36), primary_key=True, default=_uuid)
    name = Column(String(80), unique=True, nullable=False)
    category = Column(String(40), nullable=False, default="TECHNICAL")
    description = Column(Text, nullable=True)


class TrainingProgram(TalentBase):
    __tablename__ = "training_programs"

    id = Column(String(36), primary_key=True, default=_uuid)
    title = Column(String(160), nullable=False)
    category = Column(String(40), nullable=False, default="TECHNICAL")
    provider = Column(String(80), nullable=False, default="Internal Academy")
    duration_hours = Column(Float, nullable=False, default=8.0)
    competency_ids_json = Column(Text, nullable=False, default="[]")
    certification_name = Column(String(120), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)


class TrainingEnrollment(TalentBase):
    __tablename__ = "training_enrollments"
    __table_args__ = (UniqueConstraint("program_id", "employee_id", name="uq_enrollment_pair"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    program_id = Column(String(36), ForeignKey("training_programs.id"), nullable=False, index=True)
    employee_id = Column(String(36), nullable=False, index=True)
    status = Column(String(12), nullable=False, default="ENROLLED")  # ENROLLED | COMPLETED
    score = Column(Float, nullable=True)
    enrolled_at = Column(DateTime, nullable=False, default=_utcnow)
    completed_at = Column(DateTime, nullable=True)

    program = relationship("TrainingProgram")


class CompetencyAssessment(TalentBase):
    __tablename__ = "competency_assessments"
    __table_args__ = (UniqueConstraint("employee_id", "competency_id", name="uq_assessment_pair"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), nullable=False, index=True)
    competency_id = Column(String(36), ForeignKey("competencies.id"), nullable=False)
    current_level = Column(Integer, nullable=False)
    target_level = Column(Integer, nullable=False)
    assessed_by = Column(String(64), nullable=False)
    assessed_at = Column(DateTime, nullable=False, default=_utcnow)

    competency = relationship("Competency")


class Certification(TalentBase):
    __tablename__ = "certifications"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    program_id = Column(String(36), nullable=True)
    issued_at = Column(String(10), nullable=False)
    expires_at = Column(String(10), nullable=True)


# ---------------------------------------------------------------- 2.2.5 Career & Succession Planning
class CareerPath(TalentBase):
    __tablename__ = "career_paths"

    id = Column(String(36), primary_key=True, default=_uuid)
    name = Column(String(120), unique=True, nullable=False)
    description = Column(Text, nullable=True)
    steps_json = Column(Text, nullable=False, default="[]")


class TalentProfile(TalentBase):
    __tablename__ = "talent_profiles"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), unique=True, nullable=False, index=True)
    performance_rating = Column(Float, nullable=True)
    potential_rating = Column(Integer, nullable=True)
    high_potential = Column(Boolean, nullable=False, default=False)
    assessed_by = Column(String(64), nullable=True)
    assessed_at = Column(DateTime, nullable=True)


class MobilityRequest(TalentBase):
    __tablename__ = "mobility_requests"

    id = Column(String(36), primary_key=True, default=_uuid)
    employee_id = Column(String(36), nullable=False, index=True)
    target_position_id = Column(String(36), nullable=False)
    target_position_title = Column(String(120), nullable=False)
    target_department_id = Column(String(36), nullable=False)
    status = Column(String(12), nullable=False, default="PENDING")  # PENDING | APPROVED | REJECTED
    reason = Column(Text, nullable=True)
    decided_by = Column(String(64), nullable=True)
    decided_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)


class SuccessionPlan(TalentBase):
    __tablename__ = "succession_plans"

    id = Column(String(36), primary_key=True, default=_uuid)
    position_id = Column(String(36), unique=True, nullable=False)
    position_title = Column(String(120), nullable=False)
    incumbent_employee_id = Column(String(36), nullable=True)
    criticality = Column(String(8), nullable=False, default="HIGH")  # HIGH | MEDIUM | LOW
    created_by = Column(String(64), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow)

    successors = relationship("SuccessorCandidate", back_populates="plan")


class SuccessorCandidate(TalentBase):
    __tablename__ = "successor_candidates"
    __table_args__ = (UniqueConstraint("plan_id", "employee_id", name="uq_successor_pair"),)

    id = Column(String(36), primary_key=True, default=_uuid)
    plan_id = Column(String(36), ForeignKey("succession_plans.id"), nullable=False, index=True)
    employee_id = Column(String(36), nullable=False)
    readiness = Column(String(20), nullable=False, default="ONE_TWO_YEARS")
    notes = Column(Text, nullable=True)

    plan = relationship("SuccessionPlan", back_populates="successors")


# ---------------------------------------------------------------- Platform support
class AsyncJob(TalentBase):
    """PER-02/03: long-running work (batch CV screening) tracked outside the request cycle."""

    __tablename__ = "async_jobs"

    id = Column(String(36), primary_key=True, default=_uuid)
    job_type = Column(String(40), nullable=False)
    resource_id = Column(String(36), nullable=False)
    status = Column(String(12), nullable=False, default="QUEUED")  # QUEUED | RUNNING | COMPLETED | FAILED
    result_json = Column(Text, nullable=True)
    error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow)
    updated_at = Column(DateTime, nullable=False, default=_utcnow)
