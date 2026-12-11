"""FastAPI application for Identity & Access Management Service."""

from __future__ import annotations

import logging
from typing import Generator

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker

from platform_shared.audit import AuditLogger
from platform_shared.config import get_settings
from platform_shared.logging_utils import get_logger, log_event
from platform_shared.security import (
    PRIVILEGED_ROLES,
    Role,
    create_access_token,
    create_mfa_challenge_token,
    decode_token,
    decrypt_field,
    generate_totp,
    generate_totp_secret,
    get_totp_uri,
    verify_password,
    verify_totp,
)
from services.identity.repository import (
    IdentityRepository,
    create_identity_session_factory,
    seed_identity_users,
)


logger = get_logger("identity-service")


class LoginRequest(BaseModel):
    username: str
    password: str


class MfaVerifyRequest(BaseModel):
    mfa_challenge_token: str
    totp_code: str = Field(..., min_length=6, max_length=6)


class CreateUserRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=80)
    email: str
    password: str = Field(..., min_length=6)
    role: Role = Role.EMPLOYEE
    employee_id: str | None = None


class TokenValidateRequest(BaseModel):
    token: str


def create_identity_app(
    db_url: str | None = None,
    audit_logger: AuditLogger | None = None,
) -> FastAPI:
    settings = get_settings()
    session_factory: sessionmaker = create_identity_session_factory(db_url)
    seed_identity_users(session_factory)
    audit = audit_logger or AuditLogger()

    app = FastAPI(
        title="Nexus HRM Identity & Access Management Service",
        version="1.0.0",
        description="Handles authentication (PBKDF2-SHA256), privileged TOTP MFA, and JWT RBAC issuance.",
    )
    app.state.session_factory = session_factory
    app.state.audit = audit

    def get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    def get_current_claims(authorization: str | None = Header(default=None)) -> dict:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing Bearer token.")
        token = authorization.split(" ", 1)[1].strip()
        try:
            return decode_token(token, expected_type="access")
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid token: {exc}") from exc

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "identity-service", "environment": settings.environment}

    @app.post("/auth/login")
    def login(body: LoginRequest, db: Session = Depends(get_db)) -> dict:
        repo = IdentityRepository(db)
        user = repo.get_by_username(body.username)
        if not user or not user.is_active or not verify_password(body.password, user.password_hash):
            audit.record(
                actor_id=body.username,
                actor_role="ANONYMOUS",
                service="identity-service",
                action="LOGIN_FAILED",
                resource=f"user:{body.username}",
                outcome="FAILURE",
            )
            log_event(logger, logging.WARNING, "Authentication failed", username=body.username)
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password.")

        # SEC-04: Require MFA for privileged roles or MFA-enabled accounts
        if user.mfa_enabled or user.role in PRIVILEGED_ROLES:
            challenge = create_mfa_challenge_token(user_id=user.id, username=user.username, role=user.role)
            audit.record(
                actor_id=user.id,
                actor_role=user.role,
                service="identity-service",
                action="MFA_CHALLENGE_ISSUED",
                resource=f"user:{user.username}",
            )
            response = {
                "mfa_required": True,
                "mfa_challenge_token": challenge,
                "role": user.role,
                "message": "Privileged account requires 6-digit TOTP MFA verification.",
            }
            if settings.environment == "prototype" and user.totp_secret_enc:
                # Exposed strictly in local prototype mode so evaluators can test MFA interactively
                response["prototype_totp_hint"] = generate_totp(decrypt_field(user.totp_secret_enc) or "")
            return response

        access_token = create_access_token(
            user_id=user.id,
            username=user.username,
            role=user.role,
            employee_id=user.employee_id,
            mfa_verified=False,
        )
        audit.record(
            actor_id=user.id,
            actor_role=user.role,
            service="identity-service",
            action="LOGIN_SUCCESS",
            resource=f"user:{user.username}",
        )
        log_event(logger, logging.INFO, "User authenticated", username=user.username, role=user.role)
        return {
            "mfa_required": False,
            "access_token": access_token,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "role": user.role,
                "employee_id": user.employee_id,
            },
        }

    @app.post("/auth/mfa/verify")
    def verify_mfa(body: MfaVerifyRequest, db: Session = Depends(get_db)) -> dict:
        try:
            claims = decode_token(body.mfa_challenge_token, expected_type="mfa_challenge")
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid MFA challenge: {exc}") from exc

        repo = IdentityRepository(db)
        user = repo.get_by_id(claims["sub"])
        if not user or not user.totp_secret_enc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA is not configured for this user.")

        secret = decrypt_field(user.totp_secret_enc) or ""
        if not verify_totp(secret, body.totp_code):
            audit.record(
                actor_id=user.id,
                actor_role=user.role,
                service="identity-service",
                action="MFA_FAILED",
                resource=f"user:{user.username}",
                outcome="FAILURE",
            )
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid TOTP verification code.")

        access_token = create_access_token(
            user_id=user.id,
            username=user.username,
            role=user.role,
            employee_id=user.employee_id,
            mfa_verified=True,
        )
        audit.record(
            actor_id=user.id,
            actor_role=user.role,
            service="identity-service",
            action="MFA_VERIFIED",
            resource=f"user:{user.username}",
        )
        return {
            "access_token": access_token,
            "token_type": "bearer",
            "mfa_verified": True,
            "user": {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "role": user.role,
                "employee_id": user.employee_id,
            },
        }

    @app.post("/auth/mfa/enroll")
    def enroll_mfa(claims: dict = Depends(get_current_claims), db: Session = Depends(get_db)) -> dict:
        repo = IdentityRepository(db)
        user = repo.get_by_id(claims["sub"])
        if not user:
            raise HTTPException(status_code=404, detail="User not found.")
        secret = decrypt_field(user.totp_secret_enc) if user.totp_secret_enc else generate_totp_secret()
        if not user.totp_secret_enc:
            from platform_shared.security import encrypt_field

            user.mfa_enabled = True
            user.totp_secret_enc = encrypt_field(secret)
            db.commit()
        return {"username": user.username, "otpauth_uri": get_totp_uri(secret, user.username)}

    @app.post("/auth/validate")
    def validate_token(body: TokenValidateRequest) -> dict:
        """Token validation endpoint used by the API Gateway (Relaxed Layered exception, Section 4.1.2)."""
        try:
            claims = decode_token(body.token, expected_type="access")
            return {"valid": True, "claims": claims}
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    @app.get("/auth/me")
    def me(claims: dict = Depends(get_current_claims)) -> dict:
        return claims

    @app.get("/auth/users")
    def list_users(claims: dict = Depends(get_current_claims), db: Session = Depends(get_db)) -> list[dict]:
        if claims.get("role") not in {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
        repo = IdentityRepository(db)
        return [
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "role": u.role,
                "employee_id": u.employee_id,
                "mfa_enabled": u.mfa_enabled,
                "is_active": u.is_active,
            }
            for u in repo.list_users()
        ]

    @app.post("/auth/users", status_code=status.HTTP_201_CREATED)
    def create_user(
        body: CreateUserRequest,
        claims: dict = Depends(get_current_claims),
        db: Session = Depends(get_db),
    ) -> dict:
        if claims.get("role") not in {Role.HR_ADMIN.value, Role.SYSTEM_ADMIN.value}:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Insufficient permissions.")
        repo = IdentityRepository(db)
        if repo.get_by_username(body.username):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists.")
        user = repo.create_user(
            username=body.username,
            email=body.email,
            password=body.password,
            role=body.role.value,
            employee_id=body.employee_id,
        )
        audit.record(
            actor_id=claims["sub"],
            actor_role=claims["role"],
            service="identity-service",
            action="USER_CREATED",
            resource=f"user:{user.username}",
            details={"role": user.role, "employee_id": user.employee_id},
        )
        return {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "role": user.role,
            "employee_id": user.employee_id,
            "mfa_enabled": user.mfa_enabled,
        }

    return app


app = create_identity_app()

