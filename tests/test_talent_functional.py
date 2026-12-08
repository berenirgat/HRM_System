"""Functional end-to-end tests for Module 2 capabilities 2.2.1 through 2.2.5 (through the API Gateway)."""

from __future__ import annotations

from conftest import login_as

T = "/api/talent"
CYCLE = "cycle-2026-h2"


def _mehmet(env_bundle):
    return login_as(env_bundle["client"], "emp.mehmet", "EmployeePass123!")


def test_2_2_1_ats_full_hiring_flow_creates_employee_and_onboarding(env_bundle, hr_headers, manager_headers):
    client = env_bundle["client"]

    reqs = client.get(f"{T}/recruitment/requisitions", headers=hr_headers).json()
    assert any(r["id"] == "req-swe-001" for r in reqs)

    # New requisition validated against Core HR positions
    created = client.post(
        f"{T}/recruitment/requisitions",
        headers=hr_headers,
        json={"title": "Junior Engineer", "position_id": "pos-jr-swe", "required_skills": ["Python"]},
    )
    assert created.status_code == 201
    assert created.json()["department_id"] == "dept-eng"
    assert client.post(
        f"{T}/recruitment/requisitions",
        headers=hr_headers,
        json={"title": "Ghost", "position_id": "pos-does-not-exist"},
    ).status_code == 404

    # Async CV screening (202) then scored applications
    queued = client.post(f"{T}/recruitment/requisitions/req-swe-001/screen", headers=hr_headers)
    assert queued.status_code == 202
    job = client.get(f"{T}/recruitment/jobs/{queued.json()['job_id']}", headers=hr_headers).json()
    assert job["status"] == "COMPLETED"
    assert job["result"] == {"screened": 2, "recommended_to_advance": 1}
    apps = client.get(f"{T}/recruitment/requisitions/req-swe-001/applications", headers=hr_headers).json()
    assert apps[0]["id"] == "app-001" and apps[0]["screening_score"] == 100.0
    assert apps[1]["screening_score"] == 0.0

    # Cannot make an offer before an interview is completed
    assert client.post(f"{T}/recruitment/applications/app-001/offer", headers=hr_headers, json={"offered_salary": 90000}).status_code == 409

    interview = client.post(
        f"{T}/recruitment/applications/app-001/interviews",
        headers=hr_headers,
        json={"interviewer_employee_id": "emp-003", "scheduled_at": "2026-12-10T10:00"},
    )
    assert interview.status_code == 201
    assert interview.json()["stage"] == "INTERVIEW"
    fb = client.patch(
        f"{T}/recruitment/interviews/{interview.json()['id']}/feedback",
        headers=manager_headers,
        json={"score": 5, "feedback": "Strong system design"},
    )
    assert fb.status_code == 200 and fb.json()["status"] == "COMPLETED"

    assert client.post(f"{T}/recruitment/applications/app-001/offer", headers=hr_headers, json={"offered_salary": 90000}).status_code == 200
    hired = client.post(
        f"{T}/recruitment/applications/app-001/decision",
        headers=hr_headers,
        json={"decision": "HIRE", "hire_date": "2027-01-04"},
    )
    assert hired.status_code == 200, hired.text
    body = hired.json()
    assert body["stage"] == "HIRED"
    assert any(str(v).startswith("DELIVERED") for v in body["event"]["deliveries"].values())

    # Core HR consumed CandidateHired and created the employee record
    employees = client.get("/api/core-hr/employees", headers=hr_headers).json()
    assert any(e["email"] == "cem.ozkan@example.com" for e in employees)

    # Requisition closed (headcount filled) and onboarding case opened with its checklist
    closed = client.get(f"{T}/recruitment/requisitions?include_closed=true", headers=hr_headers).json()
    assert next(r for r in closed if r["id"] == "req-swe-001")["status"] == "CLOSED"
    case = client.get(f"{T}/onboarding/cases/{body['onboarding_case_id']}", headers=hr_headers).json()
    assert case["case_type"] == "ONBOARDING" and len(case["tasks"]) == 5

    # Cannot decide twice
    assert client.post(f"{T}/recruitment/applications/app-001/decision", headers=hr_headers, json={"decision": "REJECT"}).status_code == 409


def test_2_2_1_reject_and_stage_rules(env_bundle, hr_headers):
    client = env_bundle["client"]
    # HIRE directly from APPLIED is refused
    assert client.post(f"{T}/recruitment/applications/app-002/decision", headers=hr_headers, json={"decision": "HIRE"}).status_code == 409
    rejected = client.post(
        f"{T}/recruitment/applications/app-002/decision",
        headers=hr_headers,
        json={"decision": "REJECT", "reason": "Skill mismatch"},
    )
    assert rejected.status_code == 200 and rejected.json()["stage"] == "REJECTED"
    # Duplicate application and unknown candidate
    assert client.post(f"{T}/recruitment/requisitions/req-swe-001/applications", headers=hr_headers, json={"candidate_id": "cand-001"}).status_code == 409
    assert client.post(f"{T}/recruitment/requisitions/req-swe-001/applications", headers=hr_headers, json={"candidate_id": "nope"}).status_code == 404


def test_2_2_2_offboarding_checklist_completion(env_bundle, hr_headers):
    client = env_bundle["client"]
    res = client.post(
        f"{T}/onboarding/offboarding",
        headers=hr_headers,
        json={"employee_id": "emp-005", "last_working_date": "2027-01-31", "reason": "RESIGNATION"},
    )
    assert res.status_code == 201, res.text
    case = res.json()
    assert case["case_type"] == "OFFBOARDING" and case["subject_name"] == "Mehmet Kaya" and len(case["tasks"]) == 6
    assert client.post(
        f"{T}/onboarding/offboarding",
        headers=hr_headers,
        json={"employee_id": "emp-005", "last_working_date": "2027-01-31"},
    ).status_code == 409
    assert client.post(
        f"{T}/onboarding/offboarding",
        headers=hr_headers,
        json={"employee_id": "emp-999", "last_working_date": "2027-01-31"},
    ).status_code == 404
    for task in case["tasks"]:
        done = client.post(f"{T}/onboarding/tasks/{task['id']}/complete", headers=hr_headers)
        assert done.status_code == 200
    assert done.json()["status"] == "COMPLETED"
    assert client.post(f"{T}/onboarding/tasks/{case['tasks'][0]['id']}/complete", headers=hr_headers).status_code == 409


def test_2_2_3_goals_appraisal_360_and_overall_rating(env_bundle, hr_headers, manager_headers, employee_headers):
    client = env_bundle["client"]
    mehmet = _mehmet(env_bundle)

    # Employee sets and advances own OKR; cannot create goals for a colleague
    goal = client.post(f"{T}/performance/goals", headers=employee_headers, json={"title": "Ship search feature", "target_value": 10, "unit": "tasks"})
    assert goal.status_code == 201 and goal.json()["employee_id"] == "emp-004"
    assert client.post(f"{T}/performance/goals", headers=employee_headers, json={"employee_id": "emp-005", "title": "Other", "target_value": 5}).status_code == 403
    progress = client.patch(f"{T}/performance/goals/{goal.json()['id']}/progress", headers=employee_headers, json={"current_value": 10})
    assert progress.json()["status"] == "ACHIEVED" and progress.json()["progress_pct"] == 100.0
    # Manager sees a direct report's goals
    assert len(client.get(f"{T}/performance/goals?employee_id=emp-004", headers=manager_headers).json()) == 2

    # Manager appraisal + peer and self feedback -> 0.6*5 + 0.4*avg(3, 4) = 4.4
    ev = client.post(f"{T}/performance/evaluations", headers=manager_headers, json={"cycle_id": CYCLE, "employee_id": "emp-004", "rating": 5, "comments": "Excellent"})
    assert ev.status_code == 201, ev.text
    assert client.post(f"{T}/performance/evaluations", headers=manager_headers, json={"cycle_id": CYCLE, "employee_id": "emp-004", "rating": 4}).status_code == 409
    assert client.post(f"{T}/performance/feedback", headers=mehmet, json={"cycle_id": CYCLE, "employee_id": "emp-004", "relationship_type": "PEER", "rating": 3}).status_code == 201
    assert client.post(f"{T}/performance/feedback", headers=employee_headers, json={"cycle_id": CYCLE, "employee_id": "emp-004", "relationship_type": "SELF", "rating": 4}).status_code == 201
    # Employees cannot appraise anyone, and cannot self-appraise through the peer path
    assert client.post(f"{T}/performance/evaluations", headers=employee_headers, json={"cycle_id": CYCLE, "employee_id": "emp-005", "rating": 5}).status_code == 403
    assert client.post(f"{T}/performance/feedback", headers=employee_headers, json={"cycle_id": CYCLE, "employee_id": "emp-004", "relationship_type": "PEER", "rating": 5}).status_code == 400

    # Before completion the employee sees nothing; after completion the final rating
    assert client.get(f"{T}/performance/evaluations", headers=employee_headers).json() == []
    done = client.post(f"{T}/performance/evaluations/{ev.json()['id']}/complete", headers=manager_headers)
    assert done.status_code == 200 and done.json()["overall_rating"] == 4.4 and done.json()["feedback_count"] == 2
    assert client.post(f"{T}/performance/evaluations/{ev.json()['id']}/complete", headers=manager_headers).status_code == 409
    own = client.get(f"{T}/performance/evaluations", headers=employee_headers).json()
    assert len(own) == 1 and own[0]["overall_rating"] == 4.4


def test_2_2_4_skill_gaps_recommendations_training_and_certification(env_bundle, manager_headers, employee_headers):
    client = env_bundle["client"]
    for comp, cur, tgt in (("comp-python", 2, 4), ("comp-cloud", 1, 3)):
        r = client.post(f"{T}/learning/assessments", headers=manager_headers, json={"employee_id": "emp-004", "competency_id": comp, "current_level": cur, "target_level": tgt})
        assert r.status_code == 200
    gaps = client.get(f"{T}/learning/skill-gaps/emp-004", headers=employee_headers).json()
    assert {g["competency"] for g in gaps} == {"Python Engineering", "Cloud & Kubernetes"}
    assert all(g["gap"] == 2 for g in gaps)

    recs = client.get(f"{T}/learning/recommendations/emp-004", headers=employee_headers).json()
    assert {r["id"] for r in recs} == {"prog-python-adv", "prog-cloud"}

    enr = client.post(f"{T}/learning/enrollments", headers=employee_headers, json={"program_id": "prog-cloud"})
    assert enr.status_code == 201 and enr.json()["employee_id"] == "emp-004"
    assert client.post(f"{T}/learning/enrollments", headers=employee_headers, json={"program_id": "prog-cloud"}).status_code == 409
    # Enrolled program is no longer recommended
    assert {r["id"] for r in client.get(f"{T}/learning/recommendations/emp-004", headers=employee_headers).json()} == {"prog-python-adv"}

    done = client.post(f"{T}/learning/enrollments/{enr.json()['id']}/complete", headers=manager_headers, json={"score": 85})
    assert done.status_code == 200
    assert done.json()["certification_issued"] == "CKAD" and done.json()["competencies_advanced"] == ["Cloud & Kubernetes"]
    certs = client.get(f"{T}/learning/certifications/emp-004", headers=employee_headers).json()
    assert [c["name"] for c in certs] == ["CKAD"]
    cloud_gap = next(g for g in client.get(f"{T}/learning/skill-gaps/emp-004", headers=employee_headers).json() if g["competency_id"] == "comp-cloud")
    assert cloud_gap["gap"] == 1


def test_2_2_4_failed_training_grants_no_certificate(env_bundle, manager_headers, employee_headers):
    client = env_bundle["client"]
    enr = client.post(f"{T}/learning/enrollments", headers=employee_headers, json={"program_id": "prog-cloud"}).json()
    done = client.post(f"{T}/learning/enrollments/{enr['id']}/complete", headers=manager_headers, json={"score": 40}).json()
    assert done["certification_issued"] is None
    assert client.get(f"{T}/learning/certifications/emp-004", headers=employee_headers).json() == []


def test_2_2_5_high_potential_succession_mobility_and_readiness(env_bundle, hr_headers, manager_headers, employee_headers):
    client = env_bundle["client"]

    # High-potential identification needs a completed appraisal AND a high potential rating
    ev = client.post(f"{T}/performance/evaluations", headers=manager_headers, json={"cycle_id": CYCLE, "employee_id": "emp-004", "rating": 5}).json()
    unrated = client.post(f"{T}/career/talent-profiles/potential", headers=manager_headers, json={"employee_id": "emp-004", "potential_rating": 5}).json()
    assert unrated["high_potential"] is False
    client.post(f"{T}/performance/evaluations/{ev['id']}/complete", headers=manager_headers)
    rated = client.post(f"{T}/career/talent-profiles/potential", headers=manager_headers, json={"employee_id": "emp-004", "potential_rating": 5}).json()
    assert rated["high_potential"] is True and rated["performance_rating"] == 5.0
    assert [p["employee_id"] for p in client.get(f"{T}/career/high-potentials", headers=hr_headers).json()] == ["emp-004"]

    # Career path readiness
    paths = client.get(f"{T}/career/paths", headers=employee_headers).json()
    assert paths[0]["id"] == "path-engineering" and len(paths[0]["steps"]) == 3
    client.post(f"{T}/learning/assessments", headers=manager_headers, json={"employee_id": "emp-004", "competency_id": "comp-python", "current_level": 4, "target_level": 5})
    ready = client.get(f"{T}/career/paths/path-engineering/readiness/emp-004?target_step=1", headers=employee_headers).json()
    assert ready["requirements_total"] == 2 and ready["requirements_met"] == 1 and ready["readiness_pct"] == 50.0
    assert client.get(f"{T}/career/paths/path-engineering/readiness/emp-004?target_step=9", headers=employee_headers).status_code == 400

    # Succession planning
    plan = client.post(f"{T}/career/succession-plans", headers=hr_headers, json={"position_id": "pos-eng-mgr", "incumbent_employee_id": "emp-003", "criticality": "HIGH"})
    assert plan.status_code == 201 and plan.json()["position_title"] == "Engineering Manager"
    assert client.post(f"{T}/career/succession-plans", headers=hr_headers, json={"position_id": "pos-eng-mgr"}).status_code == 409
    added = client.post(f"{T}/career/succession-plans/{plan.json()['id']}/successors", headers=hr_headers, json={"employee_id": "emp-004", "readiness": "ONE_TWO_YEARS"})
    assert added.status_code == 201 and added.json()["successors"][0]["employee_id"] == "emp-004"
    assert client.post(f"{T}/career/succession-plans/{plan.json()['id']}/successors", headers=hr_headers, json={"employee_id": "emp-003"}).status_code == 400

    # Internal mobility: request -> HR approval updates the employee in Core HR through its API
    req = client.post(f"{T}/career/mobility", headers=employee_headers, json={"target_position_id": "pos-eng-mgr", "reason": "Ready for management"})
    assert req.status_code == 201 and req.json()["status"] == "PENDING"
    assert len(client.get(f"{T}/career/mobility", headers=employee_headers).json()) == 1
    approved = client.post(f"{T}/career/mobility/{req.json()['id']}/decision", headers=hr_headers, json={"approve": True})
    assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"
    emp = client.get("/api/core-hr/employees/emp-004", headers=hr_headers).json()
    assert emp["position_title"] == "Engineering Manager"
    assert client.post(f"{T}/career/mobility/{req.json()['id']}/decision", headers=hr_headers, json={"approve": False}).status_code == 409
