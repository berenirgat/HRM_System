"""SQLAlchemy models for Identity Service (isolated database per PRI-06)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, String
from sqlalchemy.orm import declarative_base


IdentityBase = declarative_base()


class UserAccount(IdentityBase):
    __tablename__ = "user_accounts"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String(80), unique=True, nullable=False, index=True)
    email = Column(String(160), unique=True, nullable=False, index=True)
    password_hash = Column(String(256), nullable=False)
    role = Column(String(40), nullable=False, default="EMPLOYEE")
    employee_id = Column(String(36), nullable=True, index=True)
    mfa_enabled = Column(Boolean, nullable=False, default=False)
    totp_secret_enc = Column(String(512), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))

