"""Functional end-to-end tests for Module 1 capabilities 1.2.1 through 1.2.5."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_1_2_1_hris_lifecycle_contracts_history_qualifications(env_bundle, hr_headers):
    client: TestClient = env_bundle["client"]
    # Create employee
    res = client.post(
        "/api/core-hr/employees",
        headers=hr_headers,
        json={
            "first_name": "Emre",
            "last_name": "Sahin",
            "email": "emre.sahin@nexushrm.local",
            "department_id": "dept-eng",
            "position_id": "pos-jr-swe",
            "hire_date": "2026-11-01",
            "base_salary": 65000,
        },
    )
    assert res.status_code == 201
    emp_id = res.json()["id"]

    # Promote / transfer -> auto-creates JobHistoryRecord
    upd = client.patch(
        f"/api/core-hr/employees/{emp_id}",
        headers=hr_headers,
        json={"position_id": "pos-swe", "change_reason": "Annual Promotion"},
    )
    assert upd.status_code == 200
    assert upd.json()["position_title"] == "Senior Software Engineer"

    # Add contract, qualification, document
    assert client.post(
        f"/api/core-hr/employees/{emp_id}/contracts",
        headers=hr_headers,
        json={"contract_type": "FULL_TIME", "start_date": "2026-12-01", "base_salary": 85000},
    ).status_code == 201
    assert client.post(
        f"/api/core-hr/employees/{emp_id}/qualifications",
        headers=hr_headers,
        json={"category": "CERTIFICATION", "title": "CKAD", "institution": "CNCF"},
    ).status_code == 201
    assert client.post(
        f"/api/core-hr/employees/{emp_id}/documents",
        headers=hr_headers,
        json={"doc_type": "CONTRACT", "title": "Promotion Addendum", "storage_ref": "docs/addendum.pdf"},
    ).status_code == 201

    detail = client.get(f"/api/core-hr/employees/{emp_id}", headers=hr_headers).json()
    assert len(detail["job_history"]) == 2
    assert len(detail["contracts"]) == 2
    assert len(detail["qualifications"]) == 1
    assert len(detail["documents"]) == 1


def test_1_2_2_org_hierarchy_and_headcount_enforcement(env_bundle, hr_headers):
    client: TestClient = env_bundle["client"]
    dept = client.post(
        "/api/core-hr/org/departments",
        headers=hr_headers,
        json={"code": "DATA", "name": "Data Science", "parent_department_id": "dept-exec", "cost_center": "CC-400"},
    )
    assert dept.status_code == 201
    dept_id = dept.json()["id"]

    pos = client.post(
        "/api/core-hr/org/positions",
        headers=hr_headers,
        json={"code": "DS-LEAD", "title": "Lead Data Scientist", "department_id": dept_id, "headcount_limit": 1},
    )
    assert pos.status_code == 201
    pos_id = pos.json()["id"]

    # Fill 1/1 slot
    assert client.post(
        "/api/core-hr/employees",
        headers=hr_headers,
        json={
            "first_name": "Can",
            "last_name": "Ozturk",
            "email": "can.ozturk@nexushrm.local",
            "department_id": dept_id,
            "position_id": pos_id,
            "hire_date": "2026-12-01",
            "base_salary": 110000,
        },
    ).status_code == 201

    # Second hire into same position exceeds headcount_limit -> 409 Conflict
    overflow = client.post(
        "/api/core-hr/employees",
        headers=hr_headers,
        json={
            "first_name": "Ece",
            "last_name": "Yildiz",
            "email": "ece.yildiz@nexushrm.local",
            "department_id": dept_id,
            "position_id": pos_id,
            "hire_date": "2026-12-01",
            "base_salary": 110000,
        },
    )
    assert overflow.status_code == 409

    tree = client.get("/api/core-hr/org/tree", headers=hr_headers).json()
    assert len(tree) == 1
    assert any(c["code"] == "DATA" for c in tree[0]["children"])


def test_1_2_3_attendance_overtime_flex_work_and_leave(env_bundle, employee_headers, manager_headers):
    client: TestClient = env_bundle["client"]
    # Clock in & out with 10.5h -> 2.5h overtime
    assert client.post(
        "/api/core-hr/attendance/clock-in",
        headers=employee_headers,
        json={"employee_id": "emp-004", "work_mode": "REMOTE"},
    ).status_code == 201
    out = client.post(
        "/api/core-hr/attendance/clock-out",
        headers=employee_headers,
        json={"employee_id": "emp-004", "hours_override": 10.5},
    )
    assert out.status_code == 200
    assert out.json()["overtime_hours"] == 2.5

    # Update flexible work arrangement
    flex = client.patch(
        "/api/core-hr/attendance/flexible-work/emp-004",
        headers=employee_headers,
        json={"work_arrangement": "FLEX_HOURS"},
    )
    assert flex.status_code == 200
    assert flex.json()["work_arrangement"] == "FLEX_HOURS"

    # Submit leave request & manager approves
    bal_before = client.get("/api/core-hr/leave/balances/emp-004", headers=employee_headers).json()
    annual_before = next(b["remaining_days"] for b in bal_before if b["leave_type"] == "ANNUAL")

    lr = client.post(
        "/api/core-hr/ess/me/leave-requests",
        headers=employee_headers,
        json={"leave_type": "ANNUAL", "start_date": "2026-12-15", "end_date": "2026-12-17", "days_requested": 3, "reason": "Holiday"},
    )
    assert lr.status_code == 201
    lr_id = lr.json()["id"]

    dec = client.post(
        f"/api/core-hr/leave/requests/{lr_id}/decision",
        headers=manager_headers,
        json={"decision": "APPROVED"},
    )
    assert dec.status_code == 200
    assert dec.json()["status"] == "APPROVED"

    bal_after = client.get("/api/core-hr/leave/balances/emp-004", headers=employee_headers).json()
    annual_after = next(b["remaining_days"] for b in bal_after if b["leave_type"] == "ANNUAL")
    assert annual_after == annual_before - 3


def test_1_2_4_and_1_2_5_payroll_benefits_and_ess_portal(env_bundle, payroll_headers, employee_headers):
    client: TestClient = env_bundle["client"]
    # Enroll emp-004 in pension benefit
    assert client.post(
        "/api/core-hr/payroll/benefits/enroll",
        headers=payroll_headers,
        json={"employee_id": "emp-004", "benefit_plan_id": "ben-pension"},
    ).status_code == 201

    # Trigger async payroll run
    run_res = client.post(
        "/api/core-hr/payroll/runs",
        headers=payroll_headers,
        json={"period": "2026-12", "bonuses": {"emp-004": 5000.0}},
    )
    assert run_res.status_code == 202
    run_id = run_res.json()["run_id"]
    job_id = run_res.json()["job_id"]

    # TestClient executes FastAPI BackgroundTasks synchronously before returning response
    job = client.get(f"/api/core-hr/payroll/jobs/{job_id}", headers=payroll_headers).json()
    assert job["status"] == "COMPLETED"

    run_detail = client.get(f"/api/core-hr/payroll/runs/{run_id}", headers=payroll_headers).json()
    assert run_detail["status"] == "COMPLETED"
    assert run_detail["employee_count"] == 5
    assert run_detail["bank_ref"].startswith("BANK-")
    assert run_detail["sgk_ref"].startswith("SGK-")

    # 1.2.5 ESS: Employee views own payslip & updates contact
    ess = client.get("/api/core-hr/ess/me", headers=employee_headers).json()
    assert len(ess["payslips"]) >= 1
    assert ess["payslips"][0]["period"] == "2026-12"

    patch_res = client.patch(
        "/api/core-hr/ess/me",
        headers=employee_headers,
        json={"phone": "+90-555-999-8877"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["phone"] == "+90-555-999-8877"

