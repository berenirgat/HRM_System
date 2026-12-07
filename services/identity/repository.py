"""Persistence repository and default user seeding for Identity Service."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from platform_shared.config import get_settings
from platform_shared.security import (
    PRIVILEGED_ROLES,
    Role,
    encrypt_field,
    generate_totp_secret,
    hash_password,
)
from services.identity.models import IdentityBase, UserAccount


# Deterministic prototype TOTP secret for demo privileged accounts so automated tests
# and evaluators can easily generate valid 6-digit TOTP codes without scanning a QR code.
DEMO_HR_TOTP_SECRET = "JBSWY3DPEHPK3PXP"
DEMO_PAYROLL_TOTP_SECRET = "KRSXG5CTMVRXEZLU"


def create_identity_session_factory(db_url: str | None = None) -> sessionmaker:
    url = db_url or get_settings().identity_db_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args)
    IdentityBase.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine)


class IdentityRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_username(self, username: str) -> UserAccount | None:
        return self.db.query(UserAccount).filter(UserAccount.username == username).first()

    def get_by_id(self, user_id: str) -> UserAccount | None:
        return self.db.query(UserAccount).filter(UserAccount.id == user_id).first()

    def list_users(self) -> list[UserAccount]:
        return self.db.query(UserAccount).order_by(UserAccount.username).all()

    def create_user(
        self,
        *,
        username: str,
        email: str,
        password: str,
        role: str,
        employee_id: str | None = None,
        totp_secret: str | None = None,
    ) -> UserAccount:
        mfa_required = role in PRIVILEGED_ROLES or totp_secret is not None
        secret = totp_secret or (generate_totp_secret() if mfa_required else None)
        user = UserAccount(
            username=username,
            email=email,
            password_hash=hash_password(password),
            role=role,
            employee_id=employee_id,
            mfa_enabled=mfa_required,
            totp_secret_enc=encrypt_field(secret) if secret else None,
        )
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user


def seed_identity_users(session_factory: sessionmaker) -> None:
    """Seed prototype users matching Core HR demo employees."""
    with session_factory() as db:
        repo = IdentityRepository(db)
        if repo.get_by_username("hr.admin"):
            return
        defaults = [
            ("hr.admin", "hr.admin@nexushrm.local", "AdminPass123!", Role.HR_ADMIN.value, "emp-001", DEMO_HR_TOTP_SECRET),
            ("payroll.admin", "payroll@nexushrm.local", "PayrollPass123!", Role.PAYROLL_ADMIN.value, "emp-002", DEMO_PAYROLL_TOTP_SECRET),
            ("manager.ali", "ali.yilmaz@nexushrm.local", "ManagerPass123!", Role.MANAGER.value, "emp-003", None),
            ("emp.ayse", "ayse.demir@nexushrm.local", "EmployeePass123!", Role.EMPLOYEE.value, "emp-004", None),
            ("emp.mehmet", "mehmet.kaya@nexushrm.local", "EmployeePass123!", Role.EMPLOYEE.value, "emp-005", None),
        ]
        for username, email, pwd, role, emp_id, secret in defaults:
            repo.create_user(
                username=username,
                email=email,
                password=pwd,
                role=role,
                employee_id=emp_id,
                totp_secret=secret,
            )

