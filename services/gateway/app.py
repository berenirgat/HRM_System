"""API Gateway: enforces rate limits (SEC-08), early token validation (Relaxed Layered),
and routes requests to Identity and the four HRM services.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from platform_shared.config import get_settings
from platform_shared.logging_utils import get_logger, log_event
from platform_shared.rate_limit import SlidingWindowRateLimiter


logger = get_logger("api-gateway")
STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_gateway_app(
    *,
    identity_app: FastAPI | None = None,
    core_hr_app: FastAPI | None = None,
    talent_app: FastAPI | None = None,
    analytics_app: FastAPI | None = None,
    ai_workflow_app: FastAPI | None = None,
    rate_limit_requests: int | None = None,
    rate_limit_window_seconds: int | None = None,
) -> FastAPI:
    settings = get_settings()
    limiter = SlidingWindowRateLimiter(
        max_requests=rate_limit_requests or settings.rate_limit_requests,
        window_seconds=rate_limit_window_seconds or settings.rate_limit_window_seconds,
    )

    app = FastAPI(
        title="Nexus HRM API Gateway",
        version="1.0.0",
        description="Single entry point enforcing rate limits (SEC-08), early token checks, and service routing.",
    )
    app.state.rate_limiter = limiter

    def _client_for(target: str) -> tuple[httpx.AsyncClient, str]:
        if target == "identity":
            if identity_app is not None:
                return httpx.AsyncClient(transport=httpx.ASGITransport(app=identity_app), base_url="http://identity.local"), ""
            return httpx.AsyncClient(base_url=settings.identity_service_url), ""
        if target == "talent":
            if talent_app is not None:
                return httpx.AsyncClient(transport=httpx.ASGITransport(app=talent_app), base_url="http://talent.local"), ""
            return httpx.AsyncClient(base_url=settings.talent_service_url), ""
        if target == "analytics":
            if analytics_app is not None:
                return httpx.AsyncClient(transport=httpx.ASGITransport(app=analytics_app), base_url="http://analytics.local"), ""
            return httpx.AsyncClient(base_url=settings.analytics_service_url), ""
        if target == "ai_workflow":
            if ai_workflow_app is not None:
                return httpx.AsyncClient(transport=httpx.ASGITransport(app=ai_workflow_app), base_url="http://ai-workflow.local"), ""
            return httpx.AsyncClient(base_url=settings.ai_workflow_service_url), ""
        if core_hr_app is not None:
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=core_hr_app), base_url="http://core-hr.local"), ""
        return httpx.AsyncClient(base_url=settings.core_hr_service_url), ""

    @app.middleware("http")
    async def gateway_middleware(request: Request, call_next):
        start = time.perf_counter()
        if request.url.path.startswith("/api/"):
            client_ip = request.headers.get("x-forwarded-for") or (request.client.host if request.client else "local")
            allowed, remaining, retry_after = limiter.allow(client_ip)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded at API Gateway (SEC-08)."},
                    headers={"Retry-After": str(retry_after), "X-RateLimit-Remaining": "0"},
                )
            response = await call_next(request)
            response.headers["X-RateLimit-Remaining"] = str(remaining)
        else:
            response = await call_next(request)

        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Response-Time-Ms"] = str(elapsed_ms)
        if request.url.path.startswith("/api/"):
            log_event(
                logger,
                logging.INFO,
                "Gateway request processed",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                latency_ms=elapsed_ms,
            )
        return response

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "service": "api-gateway"}

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    async def _forward(request: Request, target: str, upstream_path: str) -> Response:
        body = await request.body()
        forward_headers = {
            k: v
            for k, v in request.headers.items()
            if k.lower() not in {"host", "content-length"}
        }
        client, _ = _client_for(target)
        async with client:
            # Relaxed Layered Architecture exception (Section 4.1.2):
            # Gateway validates token via Identity Management before forwarding to Core HR.
            if target != "identity":
                auth_header = request.headers.get("authorization", "")
                if not auth_header.startswith("Bearer "):
                    return JSONResponse(status_code=401, content={"detail": "Gateway: missing Bearer token."})
                token = auth_header.split(" ", 1)[1].strip()
                id_client, _ = _client_for("identity")
                async with id_client:
                    val_resp = await id_client.post("/auth/validate", json={"token": token})
                    if val_resp.status_code != 200:
                        return JSONResponse(status_code=401, content={"detail": "Gateway: token validation failed."})

            resp = await client.request(
                method=request.method,
                url=upstream_path,
                params=request.query_params,
                headers=forward_headers,
                content=body,
            )
            excluded = {"content-encoding", "transfer-encoding", "connection"}
            headers = {k: v for k, v in resp.headers.items() if k.lower() not in excluded}
            return Response(content=resp.content, status_code=resp.status_code, headers=headers)

    @app.api_route("/api/auth/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy_identity(path: str, request: Request) -> Response:
        return await _forward(request, "identity", f"/auth/{path}")

    @app.api_route("/api/core-hr/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy_core_hr(path: str, request: Request) -> Response:
        return await _forward(request, "core_hr", f"/{path}")

    @app.api_route("/api/talent/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy_talent(path: str, request: Request) -> Response:
        return await _forward(request, "talent", f"/{path}")

    @app.api_route("/api/analytics/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    async def proxy_analytics(path: str, request: Request) -> Response:
        return await _forward(request, "analytics", f"/{path}")

    @app.api_route("/api/ai-workflow/{path:path}", methods=["GET", "POST"])
    async def proxy_ai_workflow(path: str, request: Request) -> Response:
        return await _forward(request, "ai_workflow", f"/{path}")

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    return app

