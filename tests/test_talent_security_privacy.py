"""Table 1 verification for the Talent Service: SEC-01..09 and PRI-01..08 (Module 2)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import jwt
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from conftest import login_as
from platform_shared.config import get_settings
from platform_shared.event_bus import EventEnvelope
from services.talent.persistence.models import Candidate

T = "/api/talent"
ROOT = Path(__file__).resolve().parent.parent
TALENT_SRC = ROOT / "services" / "talent"


def _hire_cem(client, hr_headers, manager_headers) -> dict:
    iv = client.post(
        f"{T}/recruitment/applications/app-001/interviews",
        headers=hr_headers,
        json={"interviewer_employee_id": "emp-003", "scheduled_at": "2026-12-10T10:00"},
    ).json()
    client.patch(f"{T}/recruitment/interviews/{iv['id']}/feedback", headers=manager_headers, json={"score": 5})
    client.post(f"{T}/recruitment/applications/app-001/offer", headers=hr_headers, json={"offered_salary": 91000})
    res = client.post(f"{T}/recruitment/applications/app-001/decision", headers=hr_headers, json={"decision": "HIRE", "hire_date": "2027-01-04"})
    assert res.status_code == 200, res.text
    return res.json()


def test_sec01_02_every_talent_endpoint_requires_authentication_and_role(env_bundle, employee_headers, manager_headers):
    client = env_bundle["client"]
    for method, path in (
        ("GET", f"{T}/recruitment/requisitions"),
        ("GET", f"{T}/performance/goals"),
        ("GET", f"{T}/learning/programs"),
        ("GET", f"{T}/career/paths"),
        ("GET", f"{T}/onboarding/cases"),
    ):
        assert client.request(method, path).status_code == 401, path
    # Role gating: employees cannot use HR or supervisor functions
    assert client.post(f"{T}/recruitment/requisitions", headers=employee_headers, json={"title": "X", "position_id": "pos-swe"}).status_code == 403
    assert client.get(f"{T}/recruitment/candidates", headers=employee_headers).status_code == 403
    assert client.get(f"{T}/onboarding/cases", headers=employee_headers).status_code == 403
    assert client.get(f"{T}/career/high-potentials", headers=employee_headers).status_code == 403
    assert client.get(f"{T}/career/succession-plans", headers=manager_headers).status_code == 403
    assert client.post(f"{T}/recruitment/applications/app-001/decision", headers=manager_headers, json={"decision": "REJECT"}).status_code == 403


def test_sec09_talent_service_verifies_tokens_without_the_gateway(env_bundle, employee_headers):
    direct = TestClient(env_bundle["talent_app"])
    assert direct.get("/learning/programs").status_code == 401
    assert direct.get("/learning/programs", headers=employee_headers).status_code == 200
    forged = jwt.encode(
        {"sub": "x", "username": "evil", "role": "HR_ADMIN", "employee_id": "emp-001", "mfa_verified": True, "token_type": "access", "exp": 4102444800},
        "wrong-secret",
        algorithm="HS256",
    )
    assert direct.get("/recruitment/candidates", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    # A correctly signed privileged token without MFA verification is also refused
    no_mfa = jwt.encode(
        {"sub": "x", "username": "hr", "role": "HR_ADMIN", "employee_id": "emp-001", "mfa_verified": False, "token_type": "access", "exp": 4102444800},
        get_settings().jwt_secret,
        algorithm="HS256",
    )
    assert direct.get("/recruitment/candidates", headers={"Authorization": f"Bearer {no_mfa}"}).status_code == 401


def test_sec08_gateway_rate_limits_talent_routes(env_bundle):
    from services.gateway.app import create_gateway_app

    limited = TestClient(
        create_gateway_app(
            identity_app=env_bundle["identity_app"],
            core_hr_app=env_bundle["core_hr_app"],
            talent_app=env_bundle["talent_app"],
            rate_limit_requests=3,
            rate_limit_window_seconds=60,
        )
    )
    codes = [limited.get(f"{T}/learning/programs").status_code for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]


def test_sec05_06_candidate_phone_is_encrypted_at_rest(env_bundle):
    with env_bundle["talent_app"].state.session_factory() as db:
        raw = db.query(Candidate).filter(Candidate.id == "cand-001").first().phone_enc
    assert raw.startswith("aes256v1:") and "532" not in raw


def test_sec07_hiring_decisions_are_audited_in_a_tamper_evident_chain(env_bundle, hr_headers, manager_headers):
    client, audit = env_bundle["client"], env_bundle["audit"]
    _hire_cem(client, hr_headers, manager_headers)
    actions = [e["action"] for e in audit.read_recent(100)]
    assert "OFFER_MADE" in actions and "CANDIDATE_HIRED" in actions
    offer = next(e for e in audit.read_recent(100) if e["action"] == "OFFER_MADE")
    assert offer["details"]["salary"] == "[REDACTED]"  # sensitive values never reach the log
    assert audit.verify_chain() is True
    # Operators can inspect chain integrity and Talent's recent domain events (MOD-05)
    ops = TestClient(env_bundle["talent_app"]).get("/ops/observability", headers=hr_headers).json()
    assert ops["audit_chain_valid"] is True
    assert any(e["event_type"] == "CandidateHired" for e in ops["recent_events"])


def test_pri01_candidate_processing_purpose_is_recorded_and_exported(env_bundle, hr_headers):
    client = env_bundle["client"]
    cand = client.post(
        f"{T}/recruitment/candidates",
        headers=hr_headers,
        json={"first_name": "Mina", "last_name": "Kurt", "email": "mina.kurt@example.com", "phone": "+90-532-900-0099", "skills": ["Go"]},
    ).json()
    assert cand["processing_purpose"] == "RECRUITMENT_EVALUATION" and cand["retention_until"]
    export = client.get(f"{T}/recruitment/candidates/{cand['id']}/dsar-export", headers=hr_headers).json()
    assert export["candidate"]["processing_purpose"] == "RECRUITMENT_EVALUATION"


def test_pri02_03_candidate_pii_is_masked_for_non_hr_roles(env_bundle, hr_headers, manager_headers):
    client = env_bundle["client"]
    full = next(c for c in client.get(f"{T}/recruitment/candidates", headers=hr_headers).json() if c["id"] == "cand-001")
    assert full["email"] == "cem.ozkan@example.com" and full["phone"] == "+90-532-900-0001"
    masked = next(c for c in client.get(f"{T}/recruitment/candidates", headers=manager_headers).json() if c["id"] == "cand-001")
    assert masked["email"] == "c***@example.com" and masked["phone"] is None and masked["last_name"] == "O."
    # Offer amounts are invisible to managers
    client.post(f"{T}/recruitment/applications/app-001/interviews", headers=hr_headers, json={"interviewer_employee_id": "emp-003", "scheduled_at": "2026-12-10T10:00"})
    iv_id = client.get(f"{T}/recruitment/requisitions/req-swe-001/applications", headers=hr_headers).json()[0]["interviews"][0]["id"]
    client.patch(f"{T}/recruitment/interviews/{iv_id}/feedback", headers=manager_headers, json={"score": 4})
    client.post(f"{T}/recruitment/applications/app-001/offer", headers=hr_headers, json={"offered_salary": 77000})
    apps = client.get(f"{T}/recruitment/requisitions/req-swe-001/applications", headers=manager_headers).json()
    assert all(a["offered_salary"] is None for a in apps)


def test_pri02_03_employee_talent_data_is_scoped_to_self_and_team(env_bundle, employee_headers, manager_headers):
    client = env_bundle["client"]
    assert client.get(f"{T}/performance/goals?employee_id=emp-005", headers=employee_headers).status_code == 403
    assert client.get(f"{T}/learning/skill-gaps/emp-005", headers=employee_headers).status_code == 403
    assert client.get(f"{T}/performance/goals?employee_id=emp-005", headers=manager_headers).status_code == 200  # direct report
    assert client.get(f"{T}/performance/goals?employee_id=emp-002", headers=manager_headers).status_code == 403  # not a direct report


def test_pri04_05_candidate_dsar_erasure_and_retention_purge(env_bundle, hr_headers):
    client = env_bundle["client"]
    export = client.get(f"{T}/recruitment/candidates/cand-001/dsar-export", headers=hr_headers).json()
    assert export["candidate"]["email"] == "cem.ozkan@example.com" and "Kubernetes" in export["candidate"]["resume_text"]

    erased = client.post(f"{T}/recruitment/candidates/cand-001/anonymize", headers=hr_headers)
    assert erased.status_code == 200 and erased.json()["status"] == "ANONYMIZED"
    listed = client.get(f"{T}/recruitment/candidates", headers=hr_headers).json()
    assert all(c["id"] != "cand-001" for c in listed)
    assert client.post(f"{T}/recruitment/requisitions/req-swe-001/applications", headers=hr_headers, json={"candidate_id": "cand-001"}).status_code == 409

    # Retention policy: candidates past their retention date are anonymized by the purge job
    with env_bundle["talent_app"].state.session_factory() as db:
        db.query(Candidate).filter(Candidate.id == "cand-002").update({"retention_until": "2020-01-01"})
        db.commit()
    assert client.post(f"{T}/recruitment/retention/purge", headers=hr_headers).json() == {"anonymized_count": 1}
    with env_bundle["talent_app"].state.session_factory() as db:
        assert db.query(Candidate).filter(Candidate.id == "cand-002").first().email.startswith("anonymized+")


def test_pri04_hired_candidates_cannot_be_erased_from_recruitment_records(env_bundle, hr_headers, manager_headers):
    client = env_bundle["client"]
    _hire_cem(client, hr_headers, manager_headers)
    assert client.post(f"{T}/recruitment/candidates/cand-001/anonymize", headers=hr_headers).status_code == 409


def test_pri06_talent_never_touches_other_services_databases(env_bundle):
    # Static check: no imports of another service's code or ORM models
    pattern = re.compile(r"^\s*(from|import)\s+services\.(core_hr|identity|analytics|ai_workflow)", re.M)
    offenders = [str(p.relative_to(ROOT)) for p in TALENT_SRC.rglob("*.py") if pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
    # Runtime check: the Talent database holds only Talent-owned tables
    with env_bundle["talent_app"].state.session_factory() as db:
        tables = set(inspect(db.get_bind()).get_table_names())
    assert {"candidates", "goals", "training_programs"} <= tables
    assert not tables & {"employees", "departments", "job_positions", "payroll_runs", "users"}


def test_pri07_08_event_payloads_are_minimized(env_bundle, hr_headers, manager_headers):
    client, bus = env_bundle["client"], env_bundle["bus"]
    captured: list[EventEnvelope] = []
    bus.subscribe("CandidateHired", "test-capture-hired", captured.append)
    bus.subscribe("PerformanceEvaluationCompleted", "test-capture-eval", captured.append)

    _hire_cem(client, hr_headers, manager_headers)
    ev = client.post(f"{T}/performance/evaluations", headers=manager_headers, json={"cycle_id": "cycle-2026-h2", "employee_id": "emp-004", "rating": 4, "comments": "private narrative"}).json()
    client.post(f"{T}/performance/evaluations/{ev['id']}/complete", headers=manager_headers)

    hired = next(e for e in captured if e.event_type == "CandidateHired")
    assert set(hired.payload) == {"first_name", "last_name", "email", "department_id", "position_id", "hire_date", "base_salary"}
    done = next(e for e in captured if e.event_type == "PerformanceEvaluationCompleted")
    assert set(done.payload) == {"evaluation_id", "employee_id", "cycle_id", "overall_rating", "completed_at"}
    blob = json.dumps([e.payload for e in captured])
    assert "resume" not in blob and "phone" not in blob and "private narrative" not in blob
    # Event history exposed to operators masks the salary
    history = bus.get_history(20)
    assert next(h for h in history if h["event_type"] == "CandidateHired")["payload"]["base_salary"] == "[REDACTED]"
