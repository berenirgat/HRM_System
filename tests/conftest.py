"""Shared pytest fixtures creating isolated service DBs, event bus, and Gateway client."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from adapters.bank_adapter import MockBankPaymentAdapter
from adapters.notification_adapter import MockNotificationAdapter
from adapters.sgk_adapter import MockSgkReportingAdapter
from platform_shared.audit import AuditLogger
from platform_shared.event_bus import EventBus
from platform_shared.security import generate_totp
from services.analytics.app import create_analytics_app
from services.core_hr.app import create_core_hr_app
from services.gateway.app import create_gateway_app
from services.identity.app import create_identity_app
from services.identity.repository import DEMO_HR_TOTP_SECRET, DEMO_PAYROLL_TOTP_SECRET
from services.talent.app import create_talent_app


@pytest.fixture()
def env_bundle(tmp_path: Path) -> dict[str, Any]:
    identity_db = f"sqlite:///{(tmp_path / 'identity.db').as_posix()}"
    core_hr_db = f"sqlite:///{(tmp_path / 'core_hr.db').as_posix()}"
    talent_db = f"sqlite:///{(tmp_path / 'talent.db').as_posix()}"
    analytics_db = f"sqlite:///{(tmp_path / 'analytics.db').as_posix()}"
    audit = AuditLogger(str(tmp_path / "audit_log.jsonl"))
    bus = EventBus(max_retries=3, retry_delay_seconds=0.0)
    bank = MockBankPaymentAdapter()
    sgk = MockSgkReportingAdapter()
    notif = MockNotificationAdapter()

    identity_app = create_identity_app(db_url=identity_db, audit_logger=audit)
    core_hr_app = create_core_hr_app(
        db_url=core_hr_db,
        event_bus=bus,
        audit_logger=audit,
        bank_adapter=bank,
        sgk_adapter=sgk,
        notification_adapter=notif,
    )
    talent_app = create_talent_app(
        db_url=talent_db,
        event_bus=bus,
        audit_logger=audit,
        core_hr_app=core_hr_app,
    )
    analytics_app = create_analytics_app(
        db_url=analytics_db,
        event_bus=bus,
        audit_logger=audit,
        core_hr_app=core_hr_app,
        talent_app=talent_app,
    )
    gateway_app = create_gateway_app(
        identity_app=identity_app,
        core_hr_app=core_hr_app,
        talent_app=talent_app,
        analytics_app=analytics_app,
        rate_limit_requests=200,
        rate_limit_window_seconds=60,
    )
    return {
        "tmp_path": tmp_path,
        "audit": audit,
        "bus": bus,
        "bank": bank,
        "sgk": sgk,
        "notif": notif,
        "identity_app": identity_app,
        "core_hr_app": core_hr_app,
        "talent_app": talent_app,
        "analytics_app": analytics_app,
        "gateway_app": gateway_app,
        "client": TestClient(gateway_app),
        "core_hr_client": TestClient(core_hr_app),
    }


def login_as(client: TestClient, username: str, password: str, totp_secret: str | None = None) -> dict[str, str]:
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    data = res.json()
    if data.get("mfa_required"):
        assert totp_secret is not None, f"TOTP secret required for {username}"
        code = generate_totp(totp_secret)
        mfa_res = client.post(
            "/api/auth/mfa/verify",
            json={"mfa_challenge_token": data["mfa_challenge_token"], "totp_code": code},
        )
        assert mfa_res.status_code == 200, mfa_res.text
        token = mfa_res.json()["access_token"]
    else:
        token = data["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def hr_headers(env_bundle: dict[str, Any]) -> dict[str, str]:
    return login_as(env_bundle["client"], "hr.admin", "AdminPass123!", DEMO_HR_TOTP_SECRET)


@pytest.fixture()
def payroll_headers(env_bundle: dict[str, Any]) -> dict[str, str]:
    return login_as(env_bundle["client"], "payroll.admin", "PayrollPass123!", DEMO_PAYROLL_TOTP_SECRET)


@pytest.fixture()
def manager_headers(env_bundle: dict[str, Any]) -> dict[str, str]:
    return login_as(env_bundle["client"], "manager.ali", "ManagerPass123!")


@pytest.fixture()
def employee_headers(env_bundle: dict[str, Any]) -> dict[str, str]:
    return login_as(env_bundle["client"], "emp.ayse", "EmployeePass123!")

