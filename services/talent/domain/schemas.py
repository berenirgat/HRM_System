"""API-first Pydantic schemas for Module 2: Talent Acquisition & Development."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---- 2.2.1 Recruitment & ATS
class RequisitionCreate(BaseModel):
    title: str = Field(..., min_length=2, max_length=160)
    position_id: str
    department_id: Optional[str] = None
    headcount: int = Field(1, ge=1, le=50)
    description: Optional[str] = None
    required_skills: list[str] = []


class CandidateCreate(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=5, max_length=160)
    phone: Optional[str] = None
    resume_text: Optional[str] = None
    skills: list[str] = []
    source: str = "DIRECT"
    processing_purpose: str = "RECRUITMENT_EVALUATION"


class ApplicationCreate(BaseModel):
    candidate_id: str


class InterviewCreate(BaseModel):
    interviewer_employee_id: str
    scheduled_at: str
    mode: Literal["ONSITE", "ONLINE"] = "ONSITE"


class InterviewFeedback(BaseModel):
    score: int = Field(..., ge=1, le=5)
    feedback: Optional[str] = None


class OfferCreate(BaseModel):
    offered_salary: float = Field(..., gt=0)


class HiringDecision(BaseModel):
    decision: Literal["HIRE", "REJECT"]
    base_salary: Optional[float] = Field(None, gt=0)
    hire_date: Optional[str] = None
    reason: Optional[str] = None


# ---- 2.2.2 Onboarding & Offboarding
class OffboardingCreate(BaseModel):
    employee_id: str
    last_working_date: str
    reason: str = "RESIGNATION"


# ---- 2.2.3 Performance & Goal Management
class GoalCreate(BaseModel):
    employee_id: Optional[str] = None
    goal_type: Literal["OKR", "KPI"] = "OKR"
    title: str = Field(..., min_length=3, max_length=200)
    target_value: float = Field(..., gt=0)
    unit: str = "%"
    weight: float = Field(1.0, gt=0, le=10)
    due_date: Optional[str] = None


class GoalProgress(BaseModel):
    current_value: float = Field(..., ge=0)


class CycleCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    start_date: str
    end_date: str


class EvaluationCreate(BaseModel):
    cycle_id: str
    employee_id: str
    rating: int = Field(..., ge=1, le=5)
    comments: Optional[str] = None


class FeedbackCreate(BaseModel):
    cycle_id: str
    employee_id: str
    relationship_type: Literal["SELF", "PEER", "DIRECT_REPORT"] = "PEER"
    rating: int = Field(..., ge=1, le=5)
    comment: Optional[str] = None


# ---- 2.2.4 Learning & Development
class CompetencyCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=80)
    category: str = "TECHNICAL"
    description: Optional[str] = None


class ProgramCreate(BaseModel):
    title: str = Field(..., min_length=3, max_length=160)
    category: str = "TECHNICAL"
    provider: str = "Internal Academy"
    duration_hours: float = Field(8.0, gt=0)
    competency_ids: list[str] = []
    certification_name: Optional[str] = None


class AssessmentCreate(BaseModel):
    employee_id: str
    competency_id: str
    current_level: int = Field(..., ge=1, le=5)
    target_level: int = Field(..., ge=1, le=5)


class EnrollmentCreate(BaseModel):
    program_id: str
    employee_id: Optional[str] = None


class EnrollmentCompletion(BaseModel):
    score: float = Field(..., ge=0, le=100)


# ---- 2.2.5 Career & Succession Planning
class CareerStep(BaseModel):
    position_id: str
    title: str
    grade: str = "L3"
    required_competencies: dict[str, int] = {}


class CareerPathCreate(BaseModel):
    name: str = Field(..., min_length=3, max_length=120)
    description: Optional[str] = None
    steps: list[CareerStep]


class PotentialAssessment(BaseModel):
    employee_id: str
    potential_rating: int = Field(..., ge=1, le=5)


class MobilityCreate(BaseModel):
    employee_id: Optional[str] = None
    target_position_id: str
    reason: Optional[str] = None


class MobilityDecision(BaseModel):
    approve: bool
    reason: Optional[str] = None


class SuccessionPlanCreate(BaseModel):
    position_id: str
    incumbent_employee_id: Optional[str] = None
    criticality: Literal["HIGH", "MEDIUM", "LOW"] = "HIGH"


class SuccessorCreate(BaseModel):
    employee_id: str
    readiness: Literal["READY_NOW", "ONE_TWO_YEARS", "THREE_PLUS_YEARS"] = "ONE_TWO_YEARS"
    notes: Optional[str] = None
