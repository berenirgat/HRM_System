"""Survey lifecycle, aggregate sentiment, and private peer recognition."""

from datetime import datetime, timezone
import hashlib
import hmac
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, constr
from sqlalchemy import func, insert, literal, or_, select
from sqlalchemy.exc import IntegrityError

from platform_shared.config import get_settings
from services.ai_workflow.experience import sentiment
from services.ai_workflow.storage import Recognition, Survey, SurveyResponse


class SurveyCreate(BaseModel):
    title: constr(strip_whitespace=True, min_length=1, max_length=120)
    question: constr(strip_whitespace=True, min_length=1, max_length=500)


class ResponseCreate(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    comment: constr(strip_whitespace=True, max_length=2000) = ""


class RecognitionCreate(BaseModel):
    recipient_employee_id: constr(strip_whitespace=True, regex=r"^[a-zA-Z0-9_-]{1,64}$")
    message: constr(strip_whitespace=True, min_length=1, max_length=500)


def survey_info(survey: Survey) -> dict:
    return {"id": survey.id, "title": survey.title, "question": survey.question, "is_open": survey.is_open}


def engagement_router(sessions, authenticated, hr_roles: set[str], min_group_size: int) -> APIRouter:
    router = APIRouter(prefix="/engagement")
    secret = get_settings().jwt_secret.encode()
    minimum = max(5, min_group_size)

    def require_hr(claims: dict = Depends(authenticated)) -> dict:
        if claims["role"] not in hr_roles:
            raise HTTPException(403, "Only HR can manage surveys or view results.")
        return claims

    def participant(claims: dict = Depends(authenticated)) -> str:
        if not claims.get("employee_id"):
            raise HTTPException(403, "This account has no linked employee record.")
        return claims["employee_id"]

    @router.get("/surveys")
    def list_surveys(claims: dict = Depends(authenticated)):
        query = select(Survey).order_by(Survey.title)
        if claims["role"] not in hr_roles:
            query = query.where(Survey.is_open.is_(True))
        with sessions() as db:
            return [survey_info(s) for s in db.scalars(query)]

    @router.post("/surveys", status_code=201)
    def create_survey(payload: SurveyCreate, _: dict = Depends(require_hr)):
        survey = Survey(id=str(uuid.uuid4()), title=payload.title, question=payload.question, is_open=True)
        with sessions() as db:
            db.add(survey)
            db.commit()
        return survey_info(survey)

    @router.post("/surveys/{survey_id}/close")
    def close_survey(survey_id: str, _: dict = Depends(require_hr)):
        with sessions() as db:
            survey = db.get(Survey, survey_id)
            if survey is None:
                raise HTTPException(404, "Survey not found.")
            survey.is_open = False
            db.commit()
        return survey_info(survey)

    @router.post("/surveys/{survey_id}/responses", status_code=201)
    def respond(survey_id: str, payload: ResponseCreate, employee: str = Depends(participant)):
        key = hmac.new(secret, f"survey:{survey_id}:{employee}".encode(), hashlib.sha256).hexdigest()
        with sessions() as db:
            survey = db.get(Survey, survey_id)
            if survey is None:
                raise HTTPException(404, "Survey not found.")
            statement = insert(SurveyResponse).from_select(
                ["survey_id", "respondent_key", "rating", "sentiment"],
                select(Survey.id, literal(key), literal(payload.rating), literal(sentiment(payload.comment)))
                .where(Survey.id == survey_id, Survey.is_open.is_(True)),
            )
            try:
                result = db.execute(statement)
                if not result.rowcount:
                    raise HTTPException(409, "This survey is closed.")
                db.commit()
            except IntegrityError:
                raise HTTPException(409, "You already responded to this survey.") from None
        return {"status": "submitted"}

    @router.get("/surveys/{survey_id}/results")
    def results(survey_id: str, _: dict = Depends(require_hr)):
        with sessions() as db:
            survey = db.get(Survey, survey_id)
            if survey is None:
                raise HTTPException(404, "Survey not found.")
            if survey.is_open:
                return {"status": "open"}
            count, average = db.execute(select(
                func.count(), func.avg(SurveyResponse.rating),
            ).where(SurveyResponse.survey_id == survey_id)).one()
            if count < minimum:
                return {"status": "suppressed", "minimum_responses": minimum}
            counts = dict(db.execute(select(
                SurveyResponse.sentiment, func.count(),
            ).where(SurveyResponse.survey_id == survey_id).group_by(SurveyResponse.sentiment)).all())
            return {
                "status": "available", "response_count": count, "average_rating": round(average, 2),
                "sentiment_counts": {label: counts.get(label, 0) for label in ("positive", "neutral", "negative")},
            }

    @router.post("/recognition", status_code=201)
    def recognize(payload: RecognitionCreate, employee: str = Depends(participant)):
        if payload.recipient_employee_id == employee:
            raise HTTPException(400, "Choose a coworker to recognize.")
        item = Recognition(
            id=str(uuid.uuid4()), sender=employee, recipient=payload.recipient_employee_id,
            message=payload.message, created_at=datetime.now(timezone.utc).isoformat(),
        )
        with sessions() as db:
            db.add(item)
            db.commit()
        return {"id": item.id}

    @router.get("/recognition")
    def recognition(employee: str = Depends(participant)):
        with sessions() as db:
            query = select(Recognition).where(or_(
                Recognition.sender == employee, Recognition.recipient == employee,
            )).order_by(Recognition.created_at.desc()).limit(50)
            return [
                {"id": r.id, "sender": r.sender, "recipient": r.recipient,
                 "message": r.message, "created_at": r.created_at}
                for r in db.scalars(query)
            ]

    return router
