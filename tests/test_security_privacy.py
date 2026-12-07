"""Verification tests for Table 1 Security (SEC-01..09) and Privacy (PRI-01..08) requirements."""

from __future__ import annotations

import json
import logging

from fastapi.testclient import TestClient

from platform_shared.logging_utils import StructuredJsonFormatter
from platform_shared.security import (
    _aes_encrypt_block,
    _aes256_expand_key,
    create_access_token,
    decrypt_field,
    encrypt_field,
    hash_password,
    verify_password,
)
from services.core_hr.persistence.models import Employee
from services.gateway.app import create_gateway_app
from tests.conftest import login_as


def test_sec01_sec02_authentication_and_rbac(env_bundle, employee_headers, hr_headers):
    client: TestClient = env_bundle["client"]
    # Unauthenticated request rejected
    assert client.get("/api/core-hr/employees").status_code == 401
    # Employee cannot create another employee or start payroll
    resp = client.post(
        "/api/core-hr/employees",
        headers=employee_headers,
        json={
            "first_name": "Test",
            "last_name": "User",
            "email": "test.unauth@nexushrm.local",
            "hire_date": "2026-12-01",
            "base_salary": 50000,
        },
    )
    assert resp.status_code == 403
    assert client.post("/api/core-hr/payroll/runs", headers=employee_headers, json={"period": "2026-12"}).status_code == 403
    # HR Admin succeeds
    assert client.get("/api/core-hr/employees", headers=hr_headers).status_code == 200


def test_sec03_salted_password_hashing():
    h1 = hash_password("StrongPassword!99")
    h2 = hash_password("StrongPassword!99")
    assert h1 != h2  # unique random salt per hash
    assert h1.startswith("pbkdf2_sha256$310000$")
    assert verify_password("StrongPassword!99", h1) is True
    assert verify_password("WrongPassword", h1) is False


def test_sec04_mfa_required_for_privileged_accounts(env_bundle):
    client: TestClient = env_bundle["client"]
    login_res = client.post("/api/auth/login", json={"username": "hr.admin", "password": "AdminPass123!"})
    assert login_res.status_code == 200
    body = login_res.json()
    assert body["mfa_required"] is True
    assert "access_token" not in body

    bad_mfa = client.post(
        "/api/auth/mfa/verify",
        json={"mfa_challenge_token": body["mfa_challenge_token"], "totp_code": "000000"},
    )
    assert bad_mfa.status_code == 401

    # Even a forged HR_ADMIN JWT with mfa_verified=False must be rejected
    unverified_jwt = create_access_token(
        user_id="u1",
        username="hr.admin",
        role="HR_ADMIN",
        employee_id="emp-001",
        mfa_verified=False,
    )
    assert client.get("/api/core-hr/employees", headers={"Authorization": f"Bearer {unverified_jwt}"}).status_code == 401


def test_sec05_sec06_aes256_nist_vector_and_db_at_rest(env_bundle, hr_headers):
    # NIST FIPS 197 Appendix C.3 AES-256 test vector
    key = bytes.fromhex("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f")
    pt = bytes.fromhex("00112233445566778899aabbccddeeff")
    expected_ct = bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")
    assert _aes_encrypt_block(pt, _aes256_expand_key(key)) == expected_ct

    enc = encrypt_field("12345678901")
    assert enc is not None and enc.startswith("aes256v1:")
    assert "12345678901" not in enc
    assert decrypt_field(enc) == "12345678901"

    # Verify DB stores ciphertext, not plaintext
    with env_bundle["core_hr_app"].state.session_factory() as db:
        emp = db.query(Employee).filter(Employee.id == "emp-004").first()
        assert emp is not None
        assert emp.national_id_enc.startswith("aes256v1:")
        assert emp.iban_enc.startswith("aes256v1:")
        assert "44444444440" not in emp.national_id_enc


def test_sec07_append_only_hash_chained_audit_log(env_bundle, hr_headers):
    audit = env_bundle["audit"]
    assert audit.verify_chain() is True
    assert len(audit.read_recent(10)) >= 1
    # Tamper detection
    raw = audit.path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(raw[0])
    tampered["action"] = "TAMPERED_ACTION"
    raw[0] = json.dumps(tampered)
    tamper_path = env_bundle["tmp_path"] / "tampered.jsonl"
    tamper_path.write_text("\n".join(raw) + "\n", encoding="utf-8")
    from platform_shared.audit import AuditLogger

    assert AuditLogger(str(tamper_path)).verify_chain() is False


def test_sec08_sec09_rate_limiting_and_service_auth(env_bundle, employee_headers):
    # SEC-08: Rate limit triggered on API Gateway
    strict_gw = create_gateway_app(
        identity_app=env_bundle["identity_app"],
        core_hr_app=env_bundle["core_hr_app"],
        rate_limit_requests=3,
        rate_limit_window_seconds=60,
    )
    gw_client = TestClient(strict_gw)
    for _ in range(3):
        assert gw_client.get("/api/core-hr/org/tree", headers=employee_headers).status_code == 200
    limited = gw_client.get("/api/core-hr/org/tree", headers=employee_headers)
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers

    # SEC-09: Direct call to Core HR Service without Gateway still verifies auth & RBAC
    core_client: TestClient = env_bundle["core_hr_client"]
    assert core_client.get("/employees").status_code == 401
    assert core_client.post("/payroll/runs", headers=employee_headers, json={"period": "2026-12"}).status_code == 403


def test_pri02_pri03_pii_access_control_and_log_masking(env_bundle, manager_headers, employee_headers):
    client: TestClient = env_bundle["client"]
    # Manager views team: national ID and IBAN must be masked, base_salary must not be exposed
    team_res = client.get("/api/core-hr/ess/team", headers=manager_headers)
    assert team_res.status_code == 200
    team = team_res.json()
    assert len(team) >= 2
    for member in team:
        assert "national_id" not in member
        assert "iban" not in member
        assert "base_salary" not in member
        assert member["iban_masked"].startswith("*")

    # Employee cannot inspect another employee's record
    assert client.get("/api/core-hr/employees/emp-005", headers=employee_headers).status_code == 403

    # Structured log formatter masks sensitive fields
    formatter = StructuredJsonFormatter("test-svc")
    rec = logging.LogRecord("test", logging.INFO, __file__, 1, "Attempt for TR330006100519786457841326", (), None)
    rec.extra_fields = {"iban": "TR330006100519786457841326", "password": "secret123", "national_id": "44444444440"}
    formatted = formatter.format(rec)
    assert "TR330006100519786457841326" not in formatted
    assert "secret123" not in formatted
    assert "44444444440" not in formatted


def test_pri04_pri05_pri06_pri07_dsar_isolation_and_minimization(env_bundle, hr_headers, employee_headers):
    client: TestClient = env_bundle["client"]
    # PRI-06: Separate DB files exist for Identity and Core HR
    assert (env_bundle["tmp_path"] / "identity.db").exists()
    assert (env_bundle["tmp_path"] / "core_hr.db").exists()

    # PRI-05: DSAR Export
    export_res = client.get("/api/core-hr/employees/emp-004/dsar-export", headers=employee_headers)
    assert export_res.status_code == 200
    assert export_res.json()["personal_data"]["email"] == "ayse.demir@nexushrm.local"

    # PRI-07/08: Onboarding emits minimized EmployeeCreated event (no national_id, iban, salary)
    create_res = client.post(
        "/api/core-hr/employees",
        headers=hr_headers,
        json={
            "first_name": "Zeynep",
            "last_name": "Kilic",
            "email": "zeynep.kilic@nexushrm.local",
            "national_id": "99988877766",
            "iban": "TR550001000234567890123499",
            "department_id": "dept-eng",
            "position_id": "pos-swe",
            "hire_date": "2026-12-01",
            "base_salary": 92000,
        },
    )
    assert create_res.status_code == 201
    new_id = create_res.json()["id"]

    history = env_bundle["bus"].get_history(5)
    emp_created = next(e for e in history if e["event_type"] == "EmployeeCreated")
    assert "national_id" not in emp_created["payload"]
    assert "iban" not in emp_created["payload"]
    assert "base_salary" not in emp_created["payload"]

    # PRI-04/05: Anonymize employee
    anon_res = client.post(f"/api/core-hr/employees/{new_id}/anonymize", headers=hr_headers)
    assert anon_res.status_code == 200
    assert anon_res.json()["is_anonymized"] is True
    detail = client.get(f"/api/core-hr/employees/{new_id}", headers=hr_headers).json()
    assert detail["first_name"] == "ANONYMIZED"
    assert detail["national_id"] is None

