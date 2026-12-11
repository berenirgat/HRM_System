"""Module 4 entry point. Upstream services enforce their own access scopes."""

from __future__ import annotations

from datetime import date
import os
import re
from typing import Literal

import httpx
import jwt
from fastapi import Depends, FastAPI, HTTPException, Path
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, constr
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from platform_shared.config import get_settings
from platform_shared.event_bus import EventBus, EventEnvelope, get_event_bus
from platform_shared.security import Role, decode_token
from services.ai_workflow.engagement import engagement_router
from services.ai_workflow.experience import POLICIES, copilot_intent, document_type
from services.ai_workflow import gemma_copilot
from services.ai_workflow.openai_copilot import DEFAULT_MODEL, classify_question
from services.ai_workflow.storage import WorkflowNotice, create_session_factory


HR = {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}
REVIEWERS = HR | {Role.MANAGER.value}
SERVICE = "ai-workflow-service"
ID_PATTERN = r"^[a-zA-Z0-9_-]{1,64}$"
bearer = HTTPBearer(auto_error=False)
Title = constr(strip_whitespace=True, min_length=1, max_length=120)


def authenticated(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if credentials:
        try:
            return {**decode_token(credentials.credentials), "token": credentials.credentials}
        except jwt.PyJWTError:
            pass
    raise HTTPException(401, "A valid access token is required.", headers={"WWW-Authenticate": "Bearer"})


def employee_id(claims: dict) -> str:
    if not claims.get("employee_id"):
        raise HTTPException(403, "This account has no linked employee record.")
    return claims["employee_id"]


class Question(BaseModel):
    question: constr(strip_whitespace=True, min_length=1, max_length=500)
    use_openai: bool = False


class Decision(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]


class LeaveSubmission(BaseModel):
    leave_type: Literal["ANNUAL", "SICK", "UNPAID"]
    start_date: date
    end_date: date
    days_requested: float = Field(..., gt=0, le=366)


class Document(BaseModel):
    title: Title
    storage_ref: constr(strip_whitespace=True, min_length=1, max_length=500)
    doc_type: Literal["CONTRACT", "CERTIFICATE", "IDENTITY", "PAYROLL", "OTHER"] | None = None


class DocumentTitle(BaseModel):
    title: Title


class Recommendation(BaseModel):
    kind: Literal["recruitment", "development", "talent_matching", "workforce_allocation"]
    target_id: constr(strip_whitespace=True, regex=ID_PATTERN) | None = None
    horizon_months: int = Field(6, ge=3, le=24)


def create_ai_workflow_app(
    *,
    db_url: str | None = None,
    event_bus: EventBus | None = None,
    core_hr_app: FastAPI | None = None,
    talent_app: FastAPI | None = None,
    analytics_app: FastAPI | None = None,
) -> FastAPI:
    settings = get_settings()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    openai_model = os.getenv("HRM_COPILOT_MODEL", "").strip() or DEFAULT_MODEL
    gemma_model = os.getenv("HRM_GEMMA_MODEL", "").strip()
    sessions = create_session_factory(db_url or settings.ai_workflow_db_url)
    bus = event_bus or get_event_bus()
    app = FastAPI(title="Nexus HRM AI & Workflow", version="1.0.0")
    upstreams = {
        "core_hr": (core_hr_app, settings.core_hr_service_url),
        "talent": (talent_app, settings.talent_service_url),
        "analytics": (analytics_app, settings.analytics_service_url),
    }

    async def upstream(service: str, path: str, claims: dict, payload: dict | None = None):
        embedded, url = upstreams[service]
        transport = httpx.ASGITransport(app=embedded) if embedded is not None else None
        try:
            async with httpx.AsyncClient(base_url=url, transport=transport) as client:
                response = await client.request(
                    "GET" if payload is None else "POST", path, json=payload,
                    headers={"Authorization": f"Bearer {claims['token']}"},
                )
            body = response.json()
        except (httpx.RequestError, ValueError):
            raise HTTPException(502, f"{service.replace('_', ' ').title()} is unavailable.") from None
        if response.is_error:
            raise HTTPException(response.status_code, body.get("detail", "The HR service rejected this request."))
        return body

    def consume(event: EventEnvelope) -> None:
        with sessions() as db:
            db.add(WorkflowNotice(
                event_id=event.event_id,
                event_type=event.event_type,
                resource_id=event.payload.get("leave_request_id"),
                employee_id=event.payload.get("employee_id"),
                occurred_at=event.occurred_at,
            ))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                if db.get(WorkflowNotice, event.event_id) is None:
                    raise

    bus.subscribe("CandidateHired", f"{SERVICE}:onboarding", consume)
    bus.subscribe("LeaveRequestSubmitted", f"{SERVICE}:leave_submitted", consume)
    bus.subscribe("LeaveRequestApproved", f"{SERVICE}:leave_approved", consume)
    app.include_router(engagement_router(sessions, authenticated, HR, settings.analytics_min_group_size))

    @app.get("/health")
    def health():
        return {"status": "ok", "service": SERVICE}

    @app.get("/copilot/settings")
    def copilot_settings(_: dict = Depends(authenticated)):
        return {"openai_enabled": bool(openai_key), "gemma_enabled": bool(gemma_model)}

    @app.post("/copilot")
    async def copilot(payload: Question, claims: dict = Depends(authenticated)):
        intent = None
        use_gemma = bool(gemma_model and not payload.use_openai)
        if openai_key and payload.use_openai:
            intent = await classify_question(payload.question, api_key=openai_key, model=openai_model)
        elif use_gemma:
            intent = await gemma_copilot.classify_question(payload.question, gemma_model)
        if intent is None:
            words = set(re.findall(r"[a-z]+", payload.question.lower()))
            topic, personal = copilot_intent(payload.question), bool(words & {"my", "i"})
        else:
            topic, personal = intent
        mode = ("gemma_intent" if use_gemma else "openai") if intent else "local"
        if topic == "unknown":
            return {"topic": topic, "answer": "Ask about company policies, leave, payroll, or benefits.",
                    "source": None, "mode": mode}
        answer = POLICIES[topic]
        source = "Nexus HRM policy guide"
        if topic == "benefits":
            plans = await upstream("core_hr", "/payroll/benefits", claims)
            answer += " Active plans: " + (", ".join(p["name"] for p in plans) or "none") + "."
            source += " and Core HR benefits catalog"
        elif personal and topic in {"leave", "payroll"} and claims.get("employee_id"):
            if topic == "leave":
                balances = await upstream("core_hr", f"/leave/balances/{employee_id(claims)}", claims)
                lines = [
                    f"{b['year']} {b['leave_type'].lower()}: {b['remaining_days']:g} days"
                    for b in sorted(balances, key=lambda row: (-row["year"], row["leave_type"]))
                ]
                answer += " Your recorded balances: " + ("; ".join(lines) or "none") + "."
                source += " and your Core HR leave balances"
            else:
                portal = await upstream("core_hr", "/ess/me", claims)
                latest = next(iter(portal["payslips"]), None)
                answer += (
                    f" Your latest payslip ({latest['period']}) shows net pay of {latest['net_salary']:,.2f}."
                    if latest else " You have no published payslips."
                )
                source += " and your Core HR payslips"
        if use_gemma and intent:
            generated = await gemma_copilot.phrase_answer(payload.question, answer, gemma_model)
            if generated:
                answer, mode = generated, "gemma"
        return {"topic": topic, "answer": answer, "source": source, "mode": mode}

    @app.get("/workflows/leave")
    async def leave_queue(claims: dict = Depends(authenticated)):
        if claims["role"] not in HR:
            employee_id(claims)
        rows = await upstream("core_hr", "/leave/requests", claims)
        public_fields = ("id", "employee_id", "leave_type", "start_date", "end_date", "days_requested", "status")
        return [{**{key: row[key] for key in public_fields},
                 "can_review": row["status"] == "PENDING" and (
                     claims["role"] in HR or (
                         claims["role"] == Role.MANAGER.value and row["employee_id"] != claims["employee_id"]
                     )
                 )} for row in rows]

    @app.post("/workflows/leave", status_code=201)
    async def submit_leave(payload: LeaveSubmission, claims: dict = Depends(authenticated)):
        employee_id(claims)
        calendar_days = (payload.end_date - payload.start_date).days + 1
        if payload.days_requested > calendar_days:
            raise HTTPException(422, "Requested days must fit within the selected date range.")
        data = payload.dict()
        data.update(start_date=payload.start_date.isoformat(), end_date=payload.end_date.isoformat())
        row = await upstream("core_hr", "/ess/me/leave-requests", claims, data)
        return {"id": row["id"], "status": row["status"]}

    @app.post("/workflows/leave/{request_id}/decision")
    async def decide_leave(payload: Decision, request_id: str = Path(..., regex=ID_PATTERN),
                           claims: dict = Depends(authenticated)):
        if claims["role"] not in REVIEWERS:
            raise HTTPException(403, "HR or a manager must review leave requests.")
        if claims["role"] == Role.MANAGER.value:
            employee_id(claims)
        row = await upstream("core_hr", f"/leave/requests/{request_id}/decision", claims, payload.dict())
        if row["status"] == "APPROVED":
            bus.publish(EventEnvelope(
                event_type="LeaveRequestApproved", producer=SERVICE,
                payload={"leave_request_id": request_id, "approved_by": claims["username"],
                         "employee_id": row["employee_id"]},
            ))
        return {"id": row["id"], "status": row["status"]}

    @app.get("/workflows/onboarding")
    async def onboarding(claims: dict = Depends(authenticated)):
        rows = await upstream("talent", "/onboarding/cases?case_type=ONBOARDING", claims)
        return [
            {key: row[key] for key in ("id", "subject_name", "target_date", "status", "progress", "tasks")}
            for row in rows
        ]

    @app.post("/workflows/onboarding/tasks/{task_id}/complete")
    async def complete_task(task_id: str = Path(..., regex=ID_PATTERN),
                            claims: dict = Depends(authenticated)):
        return await upstream("talent", f"/onboarding/tasks/{task_id}/complete", claims, {})

    @app.get("/workflows/notifications")
    def notifications(claims: dict = Depends(authenticated)):
        query = select(WorkflowNotice)
        if claims["role"] not in HR:
            query = query.where(WorkflowNotice.employee_id == employee_id(claims))
        with sessions() as db:
            rows = db.scalars(query.order_by(WorkflowNotice.occurred_at.desc()).limit(30)).all()
            return [
                {"id": r.event_id, "type": r.event_type, "resource_id": r.resource_id, "occurred_at": r.occurred_at}
                for r in rows
            ]

    @app.post("/workflows/documents/classify")
    def classify_document(payload: DocumentTitle, _: dict = Depends(authenticated)):
        return {"suggested_type": document_type(payload.title)}

    @app.post("/workflows/documents", status_code=201)
    async def file_document(payload: Document, claims: dict = Depends(authenticated)):
        employee_id(claims)
        data = payload.dict()
        data["doc_type"] = payload.doc_type or document_type(payload.title)
        return await upstream("core_hr", "/ess/me/documents", claims, data)

    @app.post("/recommendations")
    async def recommendations(payload: Recommendation, claims: dict = Depends(authenticated)):
        target = payload.target_id
        kind = payload.kind
        if kind == "development":
            data = await upstream("talent", f"/learning/recommendations/{target or employee_id(claims)}", claims)
            explanation = "Training recommendations use assessed competency gaps and available programs."
        elif kind == "workforce_allocation":
            forecast = await upstream("analytics", "/workforce-planning/forecast", claims, {
                "department_id": target, "horizon_months": payload.horizon_months,
            })
            data = {key: forecast[key] for key in ("scope", "horizon_months", "summary", "by_department", "method")}
            explanation = "Compare projected staffing needs with current capacity before committing headcount."
        else:
            if not target:
                raise HTTPException(422, "Enter a requisition ID or role ID for this recommendation.")
            if kind == "recruitment":
                applications = await upstream("talent", f"/recruitment/requisitions/{target}/applications", claims)
                data = [
                    {key: row[key] for key in ("id", "stage", "screening_score", "screening_notes")}
                    for row in applications if row["screening_score"] is not None and row["stage"] not in {"HIRED", "REJECTED"}
                ][:20]
                explanation = "Review screened applications against required skills. Run screening in Talent to score new applications."
            else:
                data = await upstream("analytics", f"/skills/roles/{target}/matches", claims)
                explanation = "Internal matches reflect assessed competencies and gaps against the role requirements."
        return {"kind": kind, "explanation": explanation, "requires_human_review": True, "recommendations": data}

    return app
