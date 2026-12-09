"""Read-only REST clients for the Uses View ("Analytics uses Core HR and Talent").

Analytics never touches another service's database (PRI-06). It calls their public APIs with the caller's
bearer token, so Core HR and Talent re-apply their own RBAC (SEC-09). The HTTP client is injected: an
in-process ASGI client for the local prototype, an httpx.Client in a multi-container deployment.
Any failure becomes a 503 DomainError that the sync records per source, so one unavailable service never
stops the dashboard or the other source (REL-08).
"""

from __future__ import annotations

import logging
from typing import Any, Protocol

from platform_shared.logging_utils import get_logger, log_event
from services.analytics.domain.errors import DomainError


logger = get_logger("analytics-source-clients")


class HttpClient(Protocol):
    def request(self, method: str, url: str, **kwargs: Any) -> Any: ...


class _RestSource:
    name = "service"

    def __init__(self, http: HttpClient | None) -> None:
        self.http = http

    def _get(self, path: str, token: str, **params: Any) -> Any:
        if self.http is None:
            raise DomainError(f"{self.name} dependency is not configured.", status_code=503)
        try:
            resp = self.http.request("GET", path, headers={"Authorization": f"Bearer {token}"}, params=params or None)
        except Exception as exc:  # noqa: BLE001 - isolate dependency failures (REL-08)
            log_event(logger, logging.ERROR, "Source call failed", source=self.name, path=path, error=str(exc))
            raise DomainError(f"{self.name} service is temporarily unavailable.", status_code=503) from exc
        if resp.status_code >= 500:
            raise DomainError(f"{self.name} service is temporarily unavailable.", status_code=503)
        if resp.status_code >= 400:
            raise DomainError(f"{self.name} rejected the request ({resp.status_code}).", status_code=resp.status_code)
        return resp.json()


class CoreHrSource(_RestSource):
    name = "Core HR"

    def departments(self, token: str) -> list[dict[str, Any]]:
        return self._get("/org/departments", token)

    def employees(self, token: str) -> list[dict[str, Any]]:
        return self._get("/employees", token)

    def attendance(self, token: str) -> list[dict[str, Any]]:
        return self._get("/attendance", token)

    def leave_requests(self, token: str) -> list[dict[str, Any]]:
        return self._get("/leave/requests", token)

    def payroll_runs(self, token: str) -> list[dict[str, Any]]:
        return self._get("/payroll/runs", token)


class TalentSource(_RestSource):
    name = "Talent"

    def requisitions(self, token: str) -> list[dict[str, Any]]:
        return self._get("/recruitment/requisitions", token, include_closed="true")

    def applications(self, token: str, requisition_id: str) -> list[dict[str, Any]]:
        return self._get(f"/recruitment/requisitions/{requisition_id}/applications", token)

    def competencies(self, token: str) -> list[dict[str, Any]]:
        return self._get("/learning/competencies", token)

    def programs(self, token: str) -> list[dict[str, Any]]:
        return self._get("/learning/programs", token)

    def career_paths(self, token: str) -> list[dict[str, Any]]:
        return self._get("/career/paths", token)

    def skill_gaps(self, token: str, employee_id: str) -> list[dict[str, Any]]:
        return self._get(f"/learning/skill-gaps/{employee_id}", token)
