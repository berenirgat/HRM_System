"""SQLAlchemy engine and session factory for the Analytics Service (owns data/analytics.db, PRI-06)."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from platform_shared.config import get_settings


AnalyticsBase = declarative_base()


def create_analytics_session_factory(db_url: str | None = None) -> sessionmaker:
    from services.analytics.persistence import models  # noqa: F401  (register tables on AnalyticsBase)

    url = db_url or get_settings().analytics_db_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args)
    AnalyticsBase.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)
