"""Module 4 gateway integration and service-boundary regressions."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from platform_shared.event_bus import EventEnvelope
from platform_shared.security import create_access_token
from services.ai_workflow.app import create_ai_workflow_app
from services.gateway.app import create_gateway_app
from test_talent_events_reliability import _hire_cem


BASE = "/api/ai-workflow"


@pytest.fixture
def openai_requests(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    requests = []
    original_post = httpx.AsyncClient.post

    async def post(client, url, **kwargs):
        if url != "https://api.openai.com/v1/responses":
            return await original_post(client, url, **kwargs)
        requests.append(kwargs)
        request = httpx.Request("POST", url)
        if len(requests) == 2:
            return httpx.Response(503, request=request)
        return httpx.Response(200, request=request, json={
            "status": "completed",
            "output": [{"type": "message", "content": [
                {"type": "output_text", "text": json.dumps({"topic": "leave", "personal": True})},
            ]}],
        })

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    return requests


@pytest.fixture
def ai_client(env_bundle):
    dependencies = {key: env_bundle[key] for key in ("core_hr_app", "talent_app", "analytics_app")}
    ai_app = create_ai_workflow_app(
        db_url=f"sqlite:///{(env_bundle['tmp_path'] / 'ai.db').as_posix()}",
        event_bus=env_bundle["bus"], **dependencies,
    )
    return TestClient(create_gateway_app(
        identity_app=env_bundle["identity_app"], ai_workflow_app=ai_app, **dependencies,
    ))


def test_copilot_uses_account_scoped_sources(ai_client, employee_headers):
    assert ai_client.post(f"{BASE}/copilot", json={"question": "My payroll"}).status_code == 401
    for question, topic in [
        ("How many days of leave do I have?", "leave"),
        ("Where can I find my payslip?", "payroll"),
        ("Which insurance plans are available?", "benefits"),
        ("What is our remote work policy?", "policy"),
    ]:
        response = ai_client.post(f"{BASE}/copilot", json={"question": question}, headers=employee_headers)
        assert response.status_code == 200, response.text
        assert response.json()["topic"] == topic
        assert response.json()["source"]
    unknown = ai_client.post(f"{BASE}/copilot", json={"question": "Tell me a joke"}, headers=employee_headers)
    assert unknown.json()["topic"] == "unknown"


def test_openai_copilot_sends_only_opted_in_questions_and_falls_back(openai_requests, ai_client, employee_headers):
    settings = ai_client.get(f"{BASE}/copilot/settings", headers=employee_headers)
    assert settings.json()["openai_enabled"] is True
    question = "How much time away from work is available to me?"
    path = f"{BASE}/copilot"
    local = ai_client.post(path, json={"question": question}, headers=employee_headers)
    assert local.json()["mode"] == "local"
    assert openai_requests == []

    payload = {"question": question, "use_openai": True}
    interpreted = ai_client.post(path, json=payload, headers=employee_headers)
    assert interpreted.json()["mode"] == "openai"
    assert "your Core HR leave balances" in interpreted.json()["source"]
    request = openai_requests[0]
    assert request["headers"]["Authorization"] == "Bearer test-key"
    assert request["json"]["input"] == question
    assert request["json"]["store"] is False
    assert "emp-004" not in json.dumps(request)

    fallback = ai_client.post(path, json=payload, headers=employee_headers)
    assert fallback.json()["mode"] == "local"


def test_gemma_phrases_verified_facts_and_rejects_new_numbers(env_bundle, employee_headers, monkeypatch):
    monkeypatch.setenv("HRM_GEMMA_MODEL", "gemma3:1b")
    requests = []
    model_answer = "Your remaining leave is listed in your recorded balances."
    original_post = httpx.AsyncClient.post

    async def post(client, url, **kwargs):
        if url != "http://127.0.0.1:11434/api/chat":
            return await original_post(client, url, **kwargs)
        assert "headers" not in kwargs
        payload = kwargs["json"]
        requests.append(payload)
        content = json.dumps({"topic": "leave", "personal": True}) if "format" in payload else model_answer
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "done_reason": "stop", "message": {"content": content},
        })

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    app = create_ai_workflow_app(
        db_url=f"sqlite:///{(env_bundle['tmp_path'] / 'gemma.db').as_posix()}",
        event_bus=env_bundle["bus"], core_hr_app=env_bundle["core_hr_app"],
    )
    client = TestClient(app)
    assert client.get("/copilot/settings", headers=employee_headers).json()["gemma_enabled"]
    question = {"question": "How much time off can I take?"}
    response = client.post("/copilot", json=question, headers=employee_headers).json()
    assert response["mode"] == "gemma"
    assert response["answer"] == model_answer
    assert "Core HR leave balances" in response["source"]
    assert requests[1]["model"] == "gemma3:1b"
    facts = json.loads(requests[1]["messages"][1]["content"])["verified_facts"]
    assert "Your recorded balances" in facts

    model_answer = "You have 99999 days off."
    fallback = client.post("/copilot", json=question, headers=employee_headers).json()
    assert fallback["mode"] == "gemma_intent"
    assert fallback["answer"] == facts


def test_leave_review_routes_to_core_hr_and_notifies_employee(ai_client, employee_headers, hr_headers):
    payload = {"leave_type": "ANNUAL", "start_date": "2026-12-15", "end_date": "2026-12-15", "days_requested": 1}
    before = ai_client.get("/api/core-hr/leave/balances/emp-004", headers=employee_headers).json()
    response = ai_client.post(f"{BASE}/workflows/leave", json=payload, headers=employee_headers)
    assert response.status_code == 201, response.text
    request_id = response.json()["id"]
    path = f"{BASE}/workflows/leave/{request_id}/decision"
    assert ai_client.post(path, json={"decision": "APPROVED"}, headers=employee_headers).status_code == 403
    approved = ai_client.post(path, json={"decision": "APPROVED"}, headers=hr_headers)
    assert approved.status_code == 200, approved.text
    assert ai_client.post(path, json={"decision": "APPROVED"}, headers=hr_headers).status_code == 409
    after = ai_client.get("/api/core-hr/leave/balances/emp-004", headers=employee_headers).json()
    def annual(rows):
        return next(row["used_days"] for row in rows if row["leave_type"] == "ANNUAL")

    assert annual(after) == annual(before) + 1
    notices = ai_client.get(f"{BASE}/workflows/notifications", headers=employee_headers).json()
    assert {row["type"] for row in notices if row["resource_id"] == request_id} == {
        "LeaveRequestSubmitted", "LeaveRequestApproved",
    }


def test_hire_opens_onboarding_checklist_and_sends_one_notice(ai_client, hr_headers, manager_headers, env_bundle):
    bus = env_bundle["bus"]
    captured: list[EventEnvelope] = []
    bus.subscribe("CandidateHired", "test-replay", captured.append)
    result = _hire_cem(ai_client, hr_headers, manager_headers)
    case_id = result["onboarding_case_id"]
    assert result["event"]["deliveries"]["ai-workflow-service:onboarding"] == "DELIVERED_ATTEMPT_1"
    bus.publish(captured[0])
    hr_notices = ai_client.get(f"{BASE}/workflows/notifications", headers=hr_headers).json()
    assert sum(row["id"] == captured[0].event_id and row["type"] == "CandidateHired" for row in hr_notices) == 1
    cases = ai_client.get(f"{BASE}/workflows/onboarding", headers=hr_headers).json()
    new_case = next(row for row in cases if row["id"] == case_id)
    assert {task["owner_department"] for task in new_case["tasks"]} >= {"HR", "IT", "FINANCE"}


def test_document_classification_and_advisory_access(ai_client, employee_headers, hr_headers):
    response = ai_client.post(f"{BASE}/workflows/documents", headers=employee_headers, json={
        "title": "Training Certificate", "storage_ref": "docs/training.pdf",
    })
    assert response.status_code == 201, response.text
    assert response.json()["doc_type"] == "CERTIFICATE"
    for kind in ("development", "workforce_allocation"):
        response = ai_client.post(
            f"{BASE}/recommendations", json={"kind": kind},
            headers=employee_headers if kind == "development" else hr_headers,
        )
        assert response.status_code == 200, response.text
        assert response.json()["requires_human_review"] is True
    response = ai_client.post(
        f"{BASE}/recommendations", json={"kind": "development", "target_id": "emp-003"},
        headers=employee_headers,
    )
    assert response.status_code == 403


def test_survey_lifecycle_and_private_recognition(ai_client, employee_headers, hr_headers, manager_headers):
    surveys = f"{BASE}/engagement/surveys"
    payload = {"title": "Workplace pulse", "question": "How was this month?"}
    assert ai_client.post(surveys, json=payload, headers=employee_headers).status_code == 403
    survey_id = ai_client.post(surveys, json=payload, headers=hr_headers).json()["id"]
    path = f"{surveys}/{survey_id}"
    assert ai_client.get(f"{path}/results", headers=hr_headers).json() == {"status": "open"}
    assert ai_client.get(f"{path}/results", headers=employee_headers).status_code == 403
    answers = ["good", "not helpful", "mixed", "supportive", "great"]
    for i, comment in enumerate(answers):
        token = create_access_token(
            user_id=f"user-{i}", username=f"user-{i}", employee_id=f"employee-{i}", role="EMPLOYEE",
        )
        headers = {"Authorization": f"Bearer {token}"}
        response_payload = {"rating": 4, "comment": comment}
        res = ai_client.post(f"{path}/responses", json=response_payload, headers=headers)
        assert res.status_code == 201, res.text
        assert ai_client.post(f"{path}/responses", json=response_payload, headers=headers).status_code == 409
    assert ai_client.post(f"{path}/close", headers=hr_headers).status_code == 200
    result = ai_client.get(f"{path}/results", headers=hr_headers).json()
    assert result["sentiment_counts"] == {"positive": 3, "neutral": 1, "negative": 1}
    assert result["average_rating"] == 4
    assert ai_client.post(f"{path}/responses", json={"rating": 5}, headers=employee_headers).status_code == 409
    small = ai_client.post(surveys, json=payload, headers=hr_headers).json()["id"]
    ai_client.post(f"{surveys}/{small}/close", headers=hr_headers)
    assert ai_client.get(f"{surveys}/{small}/results", headers=hr_headers).json()["status"] == "suppressed"

    recipient = ai_client.get("/api/auth/me", headers=manager_headers).json()["employee_id"]
    recognition = f"{BASE}/engagement/recognition"
    response = ai_client.post(
        recognition, headers=employee_headers, json={"recipient_employee_id": recipient, "message": "Thanks for mentoring."},
    )
    assert response.status_code == 201, response.text
    assert ai_client.get(recognition, headers=manager_headers).json()[0]["message"] == "Thanks for mentoring."
