"""Synchronous Core HR dependency of the Uses View ("Talent uses Core HR").

Talent never touches the Core HR database (PRI-06). It calls Core HR's public REST API and forwards the
caller's bearer token, so Core HR re-applies its own RBAC and data masking (SEC-09).
The HTTP client is injected: an in-process ASGI client for the local prototype, a networked
httpx.Client when services run in separate containers. Failures are translated into a 503 so an
unavailable Core HR never crashes unrelated Talent functionality (REL-08).
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from platform_shared.logging_utils import get_logger, log_event
from services.talent.domain.errors import DomainError


logger = get_logger("talent-core-hr-client")


class HttpClient(Protocol):
    def request(self, method: str, url: str, **kwargs: Any) -> Any: ...


class CoreHrClient:
    def __init__(self, http: HttpClient | None) -> None:
        self.http = http

    def _call(self, method: str, path: str, token: str, **kwargs: Any) -> Any:
        if self.http is None:
            raise DomainError("Core HR dependency is not configured.", status_code=503)
        try:
            resp = self.http.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
        except Exception as exc:  # noqa: BLE001 - isolate dependency failures (REL-08)
            log_event(logger, logging.ERROR, "Core HR call failed", path=path, error=str(exc))
            raise DomainError("Core HR service is temporarily unavailable.", status_code=503) from exc
        if resp.status_code >= 500:
            raise DomainError("Core HR service is temporarily unavailable.", status_code=503)
        if resp.status_code in (401, 403, 404, 409, 400, 422):
            try:
                detail = resp.json().get("detail", "Core HR rejected the request.")
            except Exception:  # noqa: BLE001
                detail = "Core HR rejected the request."
            raise DomainError(f"Core HR: {detail}", status_code=resp.status_code if resp.status_code != 401 else 403)
        return resp.json()

    def list_positions(self, token: str) -> list[dict[str, Any]]:
        return self._call("GET", "/org/positions", token)

    def get_position(self, token: str, position_id: str) -> dict[str, Any]:
        for pos in self.list_positions(token):
            if pos["id"] == position_id:
                return pos
        raise DomainError("Job position not found in Core HR.", status_code=404)

    def get_employee(self, token: str, employee_id: str) -> dict[str, Any]:
        return self._call("GET", f"/employees/{employee_id}", token)

    def get_team(self, token: str) -> list[dict[str, Any]]:
        return self._call("GET", "/ess/team", token)

    def update_employee_assignment(
        self, token: str, employee_id: str, *, position_id: str, department_id: str, reason: str
    ) -> dict[str, Any]:
        return self._call(
            "PATCH",
            f"/employees/{employee_id}",
            token,
            json={"position_id": position_id, "department_id": department_id, "change_reason": reason},
        )
