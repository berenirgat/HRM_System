"""Independent JWT and RBAC verification for the Analytics Service (SEC-01/02/09)."""

from __future__ import annotations

from typing import Callable, Generator

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from platform_shared.security import Role, decode_token, has_required_role
from services.analytics.domain.principal import Principal


def get_db(request: Request) -> Generator[Session, None, None]:
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def get_principal(authorization: str | None = Header(default=None)) -> Principal:
    """Validate the Bearer JWT inside the Analytics Service itself, independent of the gateway (SEC-09)."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required: missing Bearer token.",
        )
    token = authorization.split(" ", 1)[1].strip()
    try:
        claims = decode_token(token, expected_type="access")
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired token: {exc}",
        ) from exc
    return Principal(
        user_id=claims["sub"],
        username=claims["username"],
        role=claims["role"],
        employee_id=claims.get("employee_id"),
        token=token,
    )


def require_roles(*allowed_roles: Role) -> Callable:
    role_values = [r.value for r in allowed_roles]

    def _dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not has_required_role(principal.role, role_values):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Forbidden: requires one of roles {role_values}.",
            )
        return principal

    return _dependency
