"""Builds request-scoped domain services from the Talent app state (keeps routers thin, MOD-06)."""

from __future__ import annotations

from fastapi import Request
from sqlalchemy.orm import Session

from services.talent.domain.access import AccessPolicy
from services.talent.domain.career_service import CareerService
from services.talent.domain.learning_service import LearningService
from services.talent.domain.onboarding_service import OnboardingService
from services.talent.domain.performance_service import PerformanceService
from services.talent.domain.recruitment_service import RecruitmentService


def access_policy(request: Request) -> AccessPolicy:
    return AccessPolicy(request.app.state.core_hr)


def recruitment_service(request: Request, db: Session) -> RecruitmentService:
    s = request.app.state
    return RecruitmentService(db=db, audit=s.audit, cache=s.cache, publisher=s.publisher, core_hr=s.core_hr)


def onboarding_service(request: Request, db: Session) -> OnboardingService:
    s = request.app.state
    return OnboardingService(db=db, audit=s.audit, core_hr=s.core_hr)


def performance_service(request: Request, db: Session) -> PerformanceService:
    s = request.app.state
    return PerformanceService(db=db, audit=s.audit, publisher=s.publisher, access=access_policy(request))


def learning_service(request: Request, db: Session) -> LearningService:
    s = request.app.state
    return LearningService(db=db, audit=s.audit, cache=s.cache, access=access_policy(request))


def career_service(request: Request, db: Session) -> CareerService:
    s = request.app.state
    return CareerService(db=db, audit=s.audit, core_hr=s.core_hr, access=access_policy(request))
