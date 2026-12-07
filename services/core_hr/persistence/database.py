"""SQLAlchemy database engine and session management for Core HR Service."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from platform_shared.config import get_settings


CoreHrBase = declarative_base()


def create_core_hr_session_factory(db_url: str | None = None) -> sessionmaker:
    url = db_url or get_settings().core_hr_db_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args)
    CoreHrBase.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)

