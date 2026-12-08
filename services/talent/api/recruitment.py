"""API routes for 2.2.1 Recruitment & Applicant Tracking (ATS)."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role
from services.talent.api.dependencies import get_db, get_principal, require_roles
from services.talent.api.factory import recruitment_service
from services.talent.domain.principal import Principal
from services.talent.domain.recruitment_service import execute_screening_job
from services.talent.domain.schemas import (
    ApplicationCreate,
    CandidateCreate,
    HiringDecision,
    InterviewCreate,
    InterviewFeedback,
    OfferCreate,
    RequisitionCreate,
)


router = APIRouter(prefix="/recruitment", tags=["2.2.1 Recruitment & Applicant Tracking (ATS)"])

HR = (Role.HR_ADMIN, Role.SYSTEM_ADMIN)
HR_OR_MANAGER = (Role.HR_ADMIN, Role.SYSTEM_ADMIN, Role.MANAGER)


@router.post("/requisitions", status_code=status.HTTP_201_CREATED)
def create_requisition(
    payload: RequisitionCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).create_requisition(payload, principal)


@router.get("/requisitions")
def list_requisitions(
    request: Request,
    include_closed: bool = False,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Open requisitions form the internal job board and are visible to every authenticated employee."""
    return recruitment_service(request, db).list_requisitions(include_closed=include_closed and principal.is_hr)


@router.post("/candidates", status_code=status.HTTP_201_CREATED)
def create_candidate(
    payload: CandidateCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).create_candidate(payload, principal)


@router.get("/candidates")
def list_candidates(
    request: Request,
    principal: Principal = Depends(require_roles(*HR_OR_MANAGER)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return recruitment_service(request, db).list_candidates(principal)


@router.get("/candidates/{candidate_id}/dsar-export")
def export_candidate(
    candidate_id: str,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).export_candidate_dsar(candidate_id, principal)


@router.post("/candidates/{candidate_id}/anonymize")
def anonymize_candidate(
    candidate_id: str,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).anonymize_candidate(candidate_id, principal)


@router.post("/retention/purge")
def purge_expired_candidates(
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).purge_expired_candidates(principal)


@router.post("/requisitions/{requisition_id}/applications", status_code=status.HTTP_201_CREATED)
def apply(
    requisition_id: str,
    payload: ApplicationCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).apply(requisition_id, payload.candidate_id, principal)


@router.get("/requisitions/{requisition_id}/applications")
def list_applications(
    requisition_id: str,
    request: Request,
    principal: Principal = Depends(require_roles(*HR_OR_MANAGER)),
    db: Session = Depends(get_db),
) -> list[dict]:
    return recruitment_service(request, db).list_applications(requisition_id, principal)


@router.post("/requisitions/{requisition_id}/screen", status_code=status.HTTP_202_ACCEPTED)
def screen_requisition(
    requisition_id: str,
    background_tasks: BackgroundTasks,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """PER-02/03: returns 202 immediately; CV scoring runs in the background."""
    queued = recruitment_service(request, db).enqueue_screening(requisition_id, principal)
    background_tasks.add_task(execute_screening_job, request.app.state.session_factory, queued["job_id"], requisition_id)
    return queued


@router.get("/jobs/{job_id}")
def get_job(
    job_id: str,
    request: Request,
    _: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).get_job(job_id)


@router.post("/applications/{application_id}/interviews", status_code=status.HTTP_201_CREATED)
def schedule_interview(
    application_id: str,
    payload: InterviewCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).schedule_interview(application_id, payload, principal)


@router.patch("/interviews/{interview_id}/feedback")
def interview_feedback(
    interview_id: str,
    payload: InterviewFeedback,
    request: Request,
    principal: Principal = Depends(require_roles(*HR_OR_MANAGER)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).submit_interview_feedback(interview_id, payload, principal)


@router.post("/applications/{application_id}/offer")
def make_offer(
    application_id: str,
    payload: OfferCreate,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    return recruitment_service(request, db).make_offer(application_id, payload, principal)


@router.post("/applications/{application_id}/decision")
def hiring_decision(
    application_id: str,
    payload: HiringDecision,
    request: Request,
    principal: Principal = Depends(require_roles(*HR)),
    db: Session = Depends(get_db),
) -> dict:
    """Human hiring decision; HIRE publishes CandidateHired (Core HR + AI & Workflow subscribe)."""
    return recruitment_service(request, db).decide(application_id, payload, principal)
