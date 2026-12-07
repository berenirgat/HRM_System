"""Verification tests for Table 2 Business Events, REL-08 Fault Isolation, and REL-09 Retries/Idempotency."""

from __future__ import annotations

from adapters.bank_adapter import MockBankPaymentAdapter
from platform_shared.event_bus import EventBus, EventEnvelope
from services.core_hr.app import create_core_hr_app
from services.core_hr.events.contracts import EVENT_CANDIDATE_HIRED, EVENT_LEAVE_REQUEST_APPROVED
from services.core_hr.persistence.models import Employee, LeaveBalance, LeaveRequest
from fastapi.testclient import TestClient
from tests.conftest import login_as
from services.identity.repository import DEMO_PAYROLL_TOTP_SECRET


def test_table2_candidate_hired_and_duplicate_idempotency(env_bundle):
    bus: EventBus = env_bundle["bus"]
    event = EventEnvelope(
        event_id="evt-hire-unique-001",
        event_type=EVENT_CANDIDATE_HIRED,
        producer="talent-service",
        payload={
            "first_name": "Burak",
            "last_name": "Tekin",
            "email": "burak.tekin@nexushrm.local",
            "department_id": "dept-eng",
            "position_id": "pos-swe",
            "base_salary": 82000.0,
            "hire_date": "2026-12-05",
        },
    )
    res1 = bus.publish(event)
    assert "DELIVERED" in res1["deliveries"]["core-hr-service:candidate_hired"]

    with env_bundle["core_hr_app"].state.session_factory() as db:
        count_after_first = db.query(Employee).filter(Employee.email == "burak.tekin@nexushrm.local").count()
        assert count_after_first == 1

    # Re-deliver exact same event_id -> duplicate skipped cleanly (REL-09)
    res2 = bus.publish(event)
    assert res2["deliveries"]["core-hr-service:candidate_hired"] == "DUPLICATE_SKIPPED"


def test_table2_leave_approved_event_idempotency(env_bundle, employee_headers):
    client: TestClient = env_bundle["client"]
    bus: EventBus = env_bundle["bus"]

    lr = client.post(
        "/api/core-hr/ess/me/leave-requests",
        headers=employee_headers,
        json={"leave_type": "ANNUAL", "start_date": "2026-12-20", "end_date": "2026-12-21", "days_requested": 2, "reason": "Personal"},
    ).json()

    approve_evt = EventEnvelope(
        event_id="evt-leave-approve-001",
        event_type=EVENT_LEAVE_REQUEST_APPROVED,
        producer="ai-workflow-service",
        payload={"leave_request_id": lr["id"], "approved_by": "ai-workflow-auto"},
    )
    bus.publish(approve_evt)
    # Duplicate delivery must not deduct balance twice
    bus.publish(approve_evt)

    with env_bundle["core_hr_app"].state.session_factory() as db:
        updated_lr = db.query(LeaveRequest).filter(LeaveRequest.id == lr["id"]).first()
        bal = db.query(LeaveBalance).filter(LeaveBalance.employee_id == "emp-004", LeaveBalance.leave_type == "ANNUAL").first()
        assert updated_lr.status == "APPROVED"
        assert bal.used_days == 4.0  # initial seeded 2.0 + 2.0 (not +4.0)


def test_rel09_controlled_retries_and_dead_letter_queue():
    bus = EventBus(max_retries=3, retry_delay_seconds=0.0)
    attempts = {"count": 0}

    def flaky_then_ok(evt: EventEnvelope) -> None:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise RuntimeError("Transient network blip")

    def always_fails(evt: EventEnvelope) -> None:
        raise ValueError("Permanent downstream outage")

    bus.subscribe("TestEvent", "flaky-sub", flaky_then_ok)
    bus.subscribe("TestEvent", "broken-sub", always_fails)

    result = bus.publish(EventEnvelope(event_type="TestEvent", producer="test", payload={}))
    assert result["deliveries"]["flaky-sub"] == "DELIVERED_ATTEMPT_3"
    assert result["deliveries"]["broken-sub"].startswith("DEAD_LETTERED:")
    assert len(bus.get_dead_letters()) == 1


def test_rel08_adapter_failure_isolation(env_bundle):
    """If Bank EFT adapter fails, Core HR still saves payslips and reports warning without crashing."""
    failing_bank = MockBankPaymentAdapter(should_fail=True)
    core_hr_isolated = create_core_hr_app(
        db_url=f"sqlite:///{(env_bundle['tmp_path'] / 'core_hr_rel08.db').as_posix()}",
        event_bus=EventBus(max_retries=1, retry_delay_seconds=0.0),
        audit_logger=env_bundle["audit"],
        bank_adapter=failing_bank,
    )
    from services.gateway.app import create_gateway_app

    gw = create_gateway_app(identity_app=env_bundle["identity_app"], core_hr_app=core_hr_isolated)
    client = TestClient(gw)
    headers = login_as(client, "payroll.admin", "PayrollPass123!", DEMO_PAYROLL_TOTP_SECRET)

    run_res = client.post("/api/core-hr/payroll/runs", headers=headers, json={"period": "2026-12"})
    assert run_res.status_code == 202
    run_id = run_res.json()["run_id"]

    detail = client.get(f"/api/core-hr/payroll/runs/{run_id}", headers=headers).json()
    assert detail["status"] == "COMPLETED_WITH_ADAPTER_WARNINGS"
    assert "Bank adapter error" in detail["warning_message"]
    assert len(detail["payslips"]) == 5

