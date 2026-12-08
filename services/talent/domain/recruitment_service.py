"""Domain service for 2.2.1 Recruitment & Applicant Tracking (ATS).

Requirements: SEC-07 audit of hiring decisions, PRI-01 purpose limitation, PRI-02/03 candidate PII masking,
PRI-04/05 retention + DSAR/anonymization, PRI-07/08 minimized CandidateHired payload, PER-02/03 asynchronous CV
screening, PER-06 cached open requisitions, REL-08 Core HR failures isolated.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from platform_shared.security import decrypt_field, encrypt_field
from services.talent.domain.errors import DomainError
from services.talent.domain.onboarding_service import create_onboarding_case
from services.talent.domain.principal import Principal
from services.talent.domain.schemas import (
    CandidateCreate,
    HiringDecision,
    InterviewCreate,
    InterviewFeedback,
    OfferCreate,
    RequisitionCreate,
)
from services.talent.events.contracts import build_candidate_hired_event
from services.talent.events.publisher import TalentEventPublisher
from services.talent.integration.core_hr_client import CoreHrClient
from services.talent.persistence.models import (
    Application,
    AsyncJob,
    Candidate,
    Interview,
    JobRequisition,
)


RETENTION_DAYS = 730  # candidates not hired are kept two years, then anonymized (PRI-04)
SCREEN_ADVANCE_THRESHOLD = 60.0
FINAL_STAGES = {"HIRED", "REJECTED"}
SERVICE = "talent-service"


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


def compute_match_score(required: list[str], candidate_skills: list[str], resume_text: str | None) -> tuple[float, list[str]]:
    """Explainable keyword match between a requisition's required skills and a candidate profile."""
    if not required:
        return 50.0, []
    skills = {s.lower() for s in candidate_skills}
    text = (resume_text or "").lower()
    matched = [r for r in required if r.lower() in skills or r.lower() in text]
    return round(100.0 * len(matched) / len(required), 1), matched


class RecruitmentService:
    def __init__(
        self,
        db: Session,
        audit: AuditLogger,
        cache: TTLCache,
        publisher: TalentEventPublisher,
        core_hr: CoreHrClient,
    ) -> None:
        self.db = db
        self.audit = audit
        self.cache = cache
        self.publisher = publisher
        self.core_hr = core_hr

    # ------------------------------------------------------------------ requisitions
    def _serialize_requisition(self, req: JobRequisition) -> dict[str, Any]:
        hired = sum(1 for a in req.applications if a.stage == "HIRED")
        return {
            "id": req.id,
            "title": req.title,
            "department_id": req.department_id,
            "position_id": req.position_id,
            "headcount": req.headcount,
            "hired_count": hired,
            "description": req.description,
            "required_skills": json.loads(req.required_skills_json),
            "status": req.status,
            "created_at": req.created_at.isoformat(),
        }

    def create_requisition(self, payload: RequisitionCreate, principal: Principal) -> dict[str, Any]:
        position = self.core_hr.get_position(principal.token, payload.position_id)
        if payload.department_id and payload.department_id != position["department_id"]:
            raise DomainError("Position does not belong to the given department.", status_code=400)
        req = JobRequisition(
            title=payload.title,
            department_id=position["department_id"],
            position_id=payload.position_id,
            headcount=payload.headcount,
            description=payload.description,
            required_skills_json=json.dumps(payload.required_skills),
            created_by=principal.username,
        )
        self.db.add(req)
        self.db.commit()
        self.db.refresh(req)
        self.cache.invalidate_prefix("recruitment:")
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="REQUISITION_OPENED",
            resource=f"requisition:{req.id}",
            details={"position_id": req.position_id, "headcount": req.headcount},
        )
        return self._serialize_requisition(req)

    def list_requisitions(self, *, include_closed: bool) -> list[dict[str, Any]]:
        """PER-06: the open-requisition list is read-heavy (internal job board) and non-sensitive, so it is cached."""
        key = "recruitment:requisitions:all" if include_closed else "recruitment:requisitions:open"
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        query = self.db.query(JobRequisition).order_by(JobRequisition.created_at.desc())
        if not include_closed:
            query = query.filter(JobRequisition.status == "OPEN")
        result = [self._serialize_requisition(r) for r in query.all()]
        self.cache.set(key, result)
        return result

    def _get_requisition(self, requisition_id: str) -> JobRequisition:
        req = self.db.query(JobRequisition).filter(JobRequisition.id == requisition_id).first()
        if not req:
            raise DomainError("Job requisition not found.", status_code=404)
        return req

    # ------------------------------------------------------------------ candidates
    def serialize_candidate(self, cand: Candidate, *, full: bool) -> dict[str, Any]:
        """PRI-02/03: only HR sees contact details; managers (interviewers) see a masked profile."""
        base: dict[str, Any] = {
            "id": cand.id,
            "skills": json.loads(cand.skills_json),
            "source": cand.source,
            "status": cand.status,
            "retention_until": cand.retention_until,
            "processing_purpose": cand.processing_purpose,
        }
        if full:
            base.update(
                {
                    "first_name": cand.first_name,
                    "last_name": cand.last_name,
                    "email": cand.email,
                    "phone": decrypt_field(cand.phone_enc) if cand.phone_enc else None,
                }
            )
        else:
            base.update(
                {
                    "first_name": cand.first_name,
                    "last_name": f"{cand.last_name[:1]}." if cand.last_name else "",
                    "email": _mask_email(cand.email),
                    "phone": None,
                }
            )
        return base

    def create_candidate(self, payload: CandidateCreate, principal: Principal) -> dict[str, Any]:
        email = payload.email.strip().lower()
        if self.db.query(Candidate).filter(Candidate.email == email).first():
            raise DomainError("A candidate with this email already exists.", status_code=409)
        retention = (datetime.now(timezone.utc) + timedelta(days=RETENTION_DAYS)).date().isoformat()
        cand = Candidate(
            first_name=payload.first_name,
            last_name=payload.last_name,
            email=email,
            phone_enc=encrypt_field(payload.phone) if payload.phone else None,
            resume_text=payload.resume_text,
            skills_json=json.dumps(payload.skills),
            source=payload.source,
            processing_purpose=payload.processing_purpose,
            retention_until=retention,
        )
        self.db.add(cand)
        self.db.commit()
        self.db.refresh(cand)
        return self.serialize_candidate(cand, full=True)

    def list_candidates(self, principal: Principal) -> list[dict[str, Any]]:
        rows = self.db.query(Candidate).filter(Candidate.status != "ANONYMIZED").order_by(Candidate.created_at.desc()).all()
        return [self.serialize_candidate(c, full=principal.is_hr) for c in rows]

    def _get_candidate(self, candidate_id: str) -> Candidate:
        cand = self.db.query(Candidate).filter(Candidate.id == candidate_id).first()
        if not cand:
            raise DomainError("Candidate not found.", status_code=404)
        return cand

    def export_candidate_dsar(self, candidate_id: str, principal: Principal) -> dict[str, Any]:
        """PRI-05: data-subject access package for a candidate."""
        cand = self._get_candidate(candidate_id)
        applications = self.db.query(Application).filter(Application.candidate_id == cand.id).all()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="CANDIDATE_DSAR_EXPORT",
            resource=f"candidate:{cand.id}",
        )
        return {
            "candidate": {**self.serialize_candidate(cand, full=True), "resume_text": cand.resume_text},
            "applications": [
                {"id": a.id, "requisition_id": a.requisition_id, "stage": a.stage, "screening_score": a.screening_score}
                for a in applications
            ],
        }

    def _anonymize(self, cand: Candidate) -> None:
        cand.first_name = "ANONYMIZED"
        cand.last_name = "ANONYMIZED"
        cand.email = f"anonymized+{cand.id}@deleted.local"
        cand.phone_enc = None
        cand.resume_text = None
        cand.skills_json = "[]"
        cand.status = "ANONYMIZED"

    def anonymize_candidate(self, candidate_id: str, principal: Principal) -> dict[str, Any]:
        """PRI-04/05: erase candidate PII on request (right to deletion) while keeping aggregate stage history."""
        cand = self._get_candidate(candidate_id)
        if cand.status == "HIRED":
            raise DomainError("Hired candidates are retained under the employment record held by Core HR.", status_code=409)
        self._anonymize(cand)
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="CANDIDATE_ANONYMIZED",
            resource=f"candidate:{cand.id}",
        )
        return {"candidate_id": cand.id, "status": cand.status}

    def purge_expired_candidates(self, principal: Principal, *, today: str | None = None) -> dict[str, Any]:
        """PRI-04: retention policy job — anonymize candidates whose retention date has passed."""
        cutoff = today or date.today().isoformat()
        expired = (
            self.db.query(Candidate)
            .filter(Candidate.retention_until < cutoff, Candidate.status == "ACTIVE")
            .all()
        )
        for cand in expired:
            self._anonymize(cand)
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="CANDIDATE_RETENTION_PURGE",
            resource="candidates",
            details={"anonymized_count": len(expired)},
        )
        return {"anonymized_count": len(expired)}

    # ------------------------------------------------------------------ applications
    def _serialize_application(self, app: Application, *, full: bool) -> dict[str, Any]:
        return {
            "id": app.id,
            "requisition_id": app.requisition_id,
            "stage": app.stage,
            "screening_score": app.screening_score,
            "screening_notes": app.screening_notes,
            "offered_salary": app.offered_salary if full else None,
            "decision_reason": app.decision_reason,
            "candidate": self.serialize_candidate(app.candidate, full=full),
            "interviews": [
                {
                    "id": i.id,
                    "interviewer_employee_id": i.interviewer_employee_id,
                    "scheduled_at": i.scheduled_at,
                    "mode": i.mode,
                    "status": i.status,
                    "score": i.score,
                }
                for i in app.interviews
            ],
        }

    def apply(self, requisition_id: str, candidate_id: str, principal: Principal) -> dict[str, Any]:
        req = self._get_requisition(requisition_id)
        if req.status != "OPEN":
            raise DomainError("Requisition is closed.", status_code=409)
        cand = self._get_candidate(candidate_id)
        if cand.status == "ANONYMIZED":
            raise DomainError("Candidate data has been erased.", status_code=409)
        if self.db.query(Application).filter(Application.requisition_id == req.id, Application.candidate_id == cand.id).first():
            raise DomainError("Candidate already applied to this requisition.", status_code=409)
        app = Application(requisition_id=req.id, candidate_id=cand.id)
        self.db.add(app)
        self.db.commit()
        self.db.refresh(app)
        self.cache.invalidate_prefix("recruitment:")
        return self._serialize_application(app, full=principal.is_hr)

    def list_applications(self, requisition_id: str, principal: Principal) -> list[dict[str, Any]]:
        self._get_requisition(requisition_id)
        apps = (
            self.db.query(Application)
            .filter(Application.requisition_id == requisition_id)
            .order_by(Application.screening_score.desc().nullslast(), Application.created_at)
            .all()
        )
        return [self._serialize_application(a, full=principal.is_hr) for a in apps]

    def _get_application(self, application_id: str) -> Application:
        app = self.db.query(Application).filter(Application.id == application_id).first()
        if not app:
            raise DomainError("Application not found.", status_code=404)
        return app

    # ------------------------------------------------------------------ CV screening (async)
    def enqueue_screening(self, requisition_id: str, principal: Principal) -> dict[str, Any]:
        """PER-02/03: batch CV screening is queued and executed outside the HTTP request."""
        req = self._get_requisition(requisition_id)
        job = AsyncJob(job_type="CV_SCREENING_BATCH", resource_id=req.id, status="QUEUED")
        self.db.add(job)
        self.db.commit()
        self.db.refresh(job)
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="CV_SCREENING_QUEUED",
            resource=f"requisition:{req.id}",
            details={"job_id": job.id},
        )
        return {"job_id": job.id, "requisition_id": req.id, "status": "QUEUED"}

    def get_job(self, job_id: str) -> dict[str, Any]:
        job = self.db.query(AsyncJob).filter(AsyncJob.id == job_id).first()
        if not job:
            raise DomainError("Async job not found.", status_code=404)
        return {
            "job_id": job.id,
            "job_type": job.job_type,
            "resource_id": job.resource_id,
            "status": job.status,
            "result": json.loads(job.result_json) if job.result_json else None,
            "error": job.error,
        }

    # ------------------------------------------------------------------ interviews & offer
    def schedule_interview(self, application_id: str, payload: InterviewCreate, principal: Principal) -> dict[str, Any]:
        app = self._get_application(application_id)
        if app.stage in FINAL_STAGES:
            raise DomainError("Application is already closed.", status_code=409)
        interview = Interview(
            application_id=app.id,
            interviewer_employee_id=payload.interviewer_employee_id,
            scheduled_at=payload.scheduled_at,
            mode=payload.mode,
        )
        self.db.add(interview)
        if app.stage in {"APPLIED", "SCREENED"}:
            app.stage = "INTERVIEW"
        self.db.commit()
        self.db.refresh(interview)
        return {"id": interview.id, "application_id": app.id, "stage": app.stage, "status": interview.status}

    def submit_interview_feedback(self, interview_id: str, payload: InterviewFeedback, principal: Principal) -> dict[str, Any]:
        interview = self.db.query(Interview).filter(Interview.id == interview_id).first()
        if not interview:
            raise DomainError("Interview not found.", status_code=404)
        if not principal.is_hr and principal.employee_id != interview.interviewer_employee_id:
            raise DomainError("Only the assigned interviewer or HR may submit feedback.", status_code=403)
        interview.score = payload.score
        interview.feedback = payload.feedback
        interview.status = "COMPLETED"
        self.db.commit()
        return {"id": interview.id, "status": interview.status, "score": interview.score}

    def make_offer(self, application_id: str, payload: OfferCreate, principal: Principal) -> dict[str, Any]:
        app = self._get_application(application_id)
        if app.stage != "INTERVIEW":
            raise DomainError("An offer requires the application to be in the INTERVIEW stage.", status_code=409)
        if not any(i.status == "COMPLETED" for i in app.interviews):
            raise DomainError("At least one completed interview is required before an offer.", status_code=409)
        app.stage = "OFFER"
        app.offered_salary = payload.offered_salary
        self.db.commit()
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="OFFER_MADE",
            resource=f"application:{app.id}",
            details={"salary": payload.offered_salary},
        )
        return {"application_id": app.id, "stage": app.stage}

    # ------------------------------------------------------------------ hiring decision
    def decide(self, application_id: str, payload: HiringDecision, principal: Principal) -> dict[str, Any]:
        """Human hiring decision (SEC-07 audited). HIRE publishes CandidateHired and opens onboarding."""
        app = self._get_application(application_id)
        if app.stage in FINAL_STAGES:
            raise DomainError("Application decision is already final.", status_code=409)
        req = app.requisition
        cand = app.candidate

        if payload.decision == "REJECT":
            app.stage = "REJECTED"
            app.decision_by = principal.username
            app.decision_reason = payload.reason
            app.decided_at = datetime.now(timezone.utc)
            self.db.commit()
            self.cache.invalidate_prefix("recruitment:")
            self.audit.record(
                actor_id=principal.username,
                actor_role=principal.role,
                service=SERVICE,
                action="CANDIDATE_REJECTED",
                resource=f"application:{app.id}",
            )
            return {"application_id": app.id, "stage": app.stage}

        if app.stage != "OFFER":
            raise DomainError("A candidate can only be hired from the OFFER stage.", status_code=409)
        salary = payload.base_salary or app.offered_salary
        if not salary:
            raise DomainError("A base salary is required to hire.", status_code=400)
        position = self.core_hr.get_position(principal.token, req.position_id)
        if position.get("open_slots", 0) < 1:
            raise DomainError("No open headcount remains for this position in Core HR.", status_code=409)

        hire_date = payload.hire_date or date.today().isoformat()
        app.stage = "HIRED"
        app.decision_by = principal.username
        app.decision_reason = payload.reason
        app.decided_at = datetime.now(timezone.utc)
        cand.status = "HIRED"
        hired_so_far = sum(1 for a in req.applications if a.stage == "HIRED")
        if hired_so_far >= req.headcount:
            req.status = "CLOSED"
            req.closed_at = datetime.now(timezone.utc)
        case = create_onboarding_case(
            self.db,
            subject_name=f"{cand.first_name} {cand.last_name}",
            application_id=app.id,
            target_date=hire_date,
        )
        self.db.commit()
        self.cache.invalidate_prefix("recruitment:")
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service=SERVICE,
            action="CANDIDATE_HIRED",
            resource=f"application:{app.id}",
            details={"position_id": req.position_id, "onboarding_case_id": case.id},
        )
        delivery = self.publisher.publish(
            build_candidate_hired_event(
                first_name=cand.first_name,
                last_name=cand.last_name,
                email=cand.email,
                department_id=req.department_id,
                position_id=req.position_id,
                hire_date=hire_date,
                base_salary=float(salary),
            )
        )
        return {
            "application_id": app.id,
            "stage": app.stage,
            "onboarding_case_id": case.id,
            "event": delivery,
        }


def execute_screening_job(session_factory: sessionmaker, job_id: str, requisition_id: str) -> None:
    """Background worker: scores every un-screened application of a requisition (PER-02/03)."""
    with session_factory() as db:
        job = db.query(AsyncJob).filter(AsyncJob.id == job_id).first()
        req = db.query(JobRequisition).filter(JobRequisition.id == requisition_id).first()
        if not job or not req:
            return
        job.status = "RUNNING"
        job.updated_at = datetime.now(timezone.utc)
        db.commit()
        try:
            required = json.loads(req.required_skills_json)
            screened = 0
            advance = 0
            for app in db.query(Application).filter(Application.requisition_id == req.id, Application.stage == "APPLIED").all():
                cand = app.candidate
                if cand.status == "ANONYMIZED":
                    continue
                score, matched = compute_match_score(required, json.loads(cand.skills_json), cand.resume_text)
                app.screening_score = score
                app.screening_notes = f"Matched {len(matched)}/{len(required)} required skills: {', '.join(matched) or 'none'}"
                app.stage = "SCREENED"
                screened += 1
                if score >= SCREEN_ADVANCE_THRESHOLD:
                    advance += 1
            job.status = "COMPLETED"
            job.result_json = json.dumps({"screened": screened, "recommended_to_advance": advance})
        except Exception as exc:  # noqa: BLE001 - failure recorded on the job, never raised into the worker pool (REL-08)
            db.rollback()
            job = db.query(AsyncJob).filter(AsyncJob.id == job_id).first()
            job.status = "FAILED"
            job.error = str(exc)
        job.updated_at = datetime.now(timezone.utc)
        db.commit()
