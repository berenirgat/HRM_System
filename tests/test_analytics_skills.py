"""Module 3 tests for 3.2.4 Skills & Talent Intelligence (rules, API, live Talent data, access, privacy, performance)."""

from __future__ import annotations

import statistics
import time
from pathlib import Path

from fastapi.testclient import TestClient

from platform_shared.event_bus import EventBus
from services.analytics.app import create_analytics_app
from services.analytics.domain import skills as sk


S = "/api/analytics/skills"
PROGRAMS = [
    {"id": "lead", "title": "Leadership", "competency_ids": ["lead", "comm"], "duration_hours": 16},
    {"id": "comm", "title": "Communication", "competency_ids": ["comm"], "duration_hours": 8},
    {"id": "py", "title": "Python", "competency_ids": ["py"], "duration_hours": 24},
]


# --------------------------------------------------------------------------- rules on hand-made data
def test_3_2_4_fit_counts_each_requirement_up_to_its_level():
    required = {"py": 4, "cloud": 3}
    f = sk.fit({"py": 5, "cloud": 1}, required)
    assert f.fit_pct == round(100 * (4 + 1) / 7, 1)  # being above the bar in Python does not hide the cloud gap
    assert f.gap_points == 2 and [(g.competency_id, g.points) for g in f.gaps] == [("cloud", 2)]
    assert f.readiness == "DEVELOP"  # one requirement short by two levels


def test_3_2_4_readiness_levels_and_unassessed_skills():
    required = {"py": 4, "lead": 4, "comm": 4}
    assert sk.fit({"py": 4, "lead": 4, "comm": 5}, required).readiness == "READY_NOW"
    assert sk.fit({"py": 4, "lead": 3, "comm": 3}, required).readiness == "READY_SOON"
    assert sk.fit({"py": 4, "lead": 3, "comm": 3, "x": 5}, {**required, "x": 1}).readiness == "READY_SOON"
    unassessed = sk.fit({"py": 4}, {"py": 4, "lead": 2})
    assert unassessed.gaps[0].current_level == 0 and unassessed.readiness == "DEVELOP"
    assert sk.fit({}, {}).readiness == "READY_NOW"


def test_3_2_4_development_plan_covers_each_gap_once_with_the_best_programmes():
    f = sk.fit({"py": 2, "lead": 3, "comm": 3}, {"py": 4, "lead": 4, "comm": 4})
    plan = sk.development_plan(f.gaps, PROGRAMS)
    assert [p["program_id"] for p in plan] == ["lead", "py"]  # leadership closes 2 points at once; communication is then redundant
    assert sum(p["gap_points_closed"] for p in plan) == f.gap_points
    assert sk.development_plan([sk.Gap("unknown", 1, 3)], PROGRAMS) == []


def test_3_2_4_moves_follow_the_grade():
    assert sk.move_type("L3", "L4") == "PROMOTION"
    assert sk.move_type("L4", "L4") == "LATERAL"
    assert sk.move_type("L6", "L3") == "STEP_BACK"
    assert sk.move_type(None, "L3") == "MOVE"


def test_3_2_4_competency_gaps_aggregate_over_required_roles_only():
    roles = {"swe": {"py": 4}, "hr": {"law": 3}}
    people = [
        sk.Person("a", "eng", "swe", {"py": 2}),
        sk.Person("b", "eng", "swe", {"py": 5}),
        sk.Person("c", "hr", "hr", {"py": 4, "law": 3}),  # Python is not required for HR: counts as an expert, not a gap
    ]
    rows = {r["competency_id"]: r for r in sk.competency_gaps(people, roles, ["py", "law"])}
    assert rows["py"] == {"competency_id": "py", "required_by": 2, "below_requirement": 1, "gap_points": 2,
                          "share_meeting_pct": 50.0, "assessed": 3, "avg_level": 3.67, "experts": 2}
    assert rows["law"]["gap_points"] == 0 and rows["law"]["share_meeting_pct"] == 100.0


# --------------------------------------------------------------------------- organisation overview
def test_3_2_4_overview_reports_gaps_coverage_priorities_and_bench(env_bundle, hr_headers):
    r = env_bundle["client"].get(f"{S}/overview", headers=hr_headers)
    assert r.status_code == 200
    o = r.json()
    assert o["scope"]["level"] == "ORGANIZATION" and not o["suppressed"]
    assert 0 < o["coverage"]["assessed"] <= o["employees"]
    points = [g["gap_points"] for g in o["skill_gaps"]]
    assert points == sorted(points, reverse=True) and points[0] > 0
    cloud = next(g for g in o["skill_gaps"] if g["competency_id"] == "comp-cloud")
    assert cloud["programs"] == ["Kubernetes Application Developer (CKAD) Prep"]
    assert cloud["open_role_demand"] >= 1  # the open senior engineer requisitions need cloud skills
    closed = [p["gap_points_closed"] for p in o["training_priorities"]]
    assert closed == sorted(closed, reverse=True)
    assert all(e["shortage"] == (e["experts"] < e["seats_needing_expert"]) for e in o["expert_coverage"])
    bench = {b["role_id"]: b for b in o["internal_bench"]}
    assert bench["pos-swe"]["open_requisitions"] >= 1
    assert {r["department_id"] for r in o["heatmap"]["rows"]} >= {"dept-eng", "dept-hr", "dept-fin", "dept-exec"}


# --------------------------------------------------------------------------- matching & profiles
def test_3_2_4_role_matches_rank_internal_candidates_and_are_audited(env_bundle, hr_headers):
    client = env_bundle["client"]
    m = client.get(f"{S}/roles/pos-eng-mgr/matches?limit=10", headers=hr_headers).json()
    assert m["role"]["title"] == "Engineering Manager" and m["role"]["requirements"]
    fits = [c["fit_pct"] for c in m["candidates"]]
    assert fits == sorted(fits, reverse=True) and len(fits) == 10
    for c in m["candidates"]:
        assert c["current_role"] != "Engineering Manager"  # incumbents are not candidates
        assert c["move"] != "STEP_BACK"
        assert c["readiness"] in {"READY_NOW", "READY_SOON", "DEVELOP"}
        assert sum(g["gap"] for g in c["gaps"]) == c["gap_points"]
        if c["gaps"]:
            assert c["development_plan"]
    assert sum(m["summary"].values()) == m["total_candidates"]
    assert client.get(f"{S}/roles/nope/matches", headers=hr_headers).status_code == 404
    entry = next(e for e in env_bundle["audit"].read_recent(20) if e["action"] == "SKILLS_ROLE_MATCH_VIEWED")
    assert entry["actor_id"] == "hr.admin" and entry["resource"] == "role:pos-eng-mgr"


def test_3_2_4_employee_profile_shows_gaps_plan_and_career_options(env_bundle, hr_headers):
    client = env_bundle["client"]
    candidate = client.get(f"{S}/roles/pos-swe/matches?limit=1", headers=hr_headers).json()["candidates"][0]
    p = client.get(f"{S}/employees/{candidate['employee_id']}", headers=hr_headers).json()
    assert p["assessed"] and p["skills"]
    assert all(o["move"] != "STEP_BACK" for o in p["career_options"])
    assert any(o["role_id"] == "pos-swe" for o in p["career_options"])
    assert client.get(f"{S}/employees/nobody", headers=hr_headers).status_code == 404
    assert any(e["action"] == "SKILLS_PROFILE_VIEWED" for e in env_bundle["audit"].read_recent(20))


def test_3_2_4_sync_brings_live_talent_assessments_and_role_requirements(env_bundle, hr_headers):
    client = env_bundle["client"]
    r = client.post("/api/talent/learning/assessments", headers=hr_headers,
                    json={"employee_id": "emp-004", "competency_id": "comp-cloud", "current_level": 1, "target_level": 3})
    assert r.status_code == 200, r.text
    sync = client.post("/api/analytics/sync", headers=hr_headers).json()
    talent = sync["sources"]["talent"]
    assert talent["status"] == "OK"
    assert talent["competencies"] == 5 and talent["programs"] == 4 and talent["role_requirements"] == 3
    assert talent["employees_with_skill_gaps"] == 1

    p = client.get(f"{S}/employees/emp-004", headers=hr_headers).json()
    assert p["role"]["role_id"] == "pos-swe"
    skills = {s["competency_id"]: s for s in p["skills"]}
    assert skills["comp-cloud"]["level"] == 1 and skills["comp-cloud"]["required_level"] == 3
    gaps = {g["competency_id"]: g["gap"] for g in p["role_fit"]["gaps"]}
    assert gaps["comp-cloud"] == 2
    assert any(step["title"].startswith("Kubernetes") for step in p["development_plan"])


# --------------------------------------------------------------------------- access & privacy
def test_sec02_skills_role_rules(env_bundle, hr_headers, manager_headers, payroll_headers, employee_headers):
    client = env_bundle["client"]
    assert client.get(f"{S}/overview").status_code == 401
    for headers in (payroll_headers, employee_headers):
        assert client.get(f"{S}/overview", headers=headers).status_code == 403
        assert client.get(f"{S}/employees/emp-004", headers=headers).status_code == 403
    assert client.get(f"{S}/roles/pos-swe/matches", headers=manager_headers).status_code == 403

    client.post("/api/analytics/sync", headers=hr_headers)
    o = client.get(f"{S}/overview", headers=manager_headers).json()
    assert o["scope"]["department_id"] == "dept-eng" and "heatmap" not in o
    assert all(b["department_id"] == "dept-eng" for b in o["internal_bench"])
    assert client.get(f"{S}/overview?department_id=dept-hr", headers=manager_headers).status_code == 403
    assert client.get(f"{S}/employees/emp-004", headers=manager_headers).status_code == 200  # own team
    assert client.get(f"{S}/employees/emp-002", headers=manager_headers).status_code == 403  # Finance


def test_pri02_small_groups_get_no_skill_figures(env_bundle, hr_headers, tmp_path: Path):
    app = create_analytics_app(
        db_url=f"sqlite:///{(tmp_path / 'k.db').as_posix()}", event_bus=EventBus(), core_hr_app=env_bundle["core_hr_app"],
        talent_app=env_bundle["talent_app"], min_group_size=10,
    )
    client = TestClient(app)
    org = client.get("/skills/overview", headers=hr_headers).json()
    rows = {r["department_id"]: r for r in org["heatmap"]["rows"]}
    assert rows["dept-exec"]["suppressed"] and rows["dept-exec"]["cells"] == {}
    assert not rows["dept-eng"]["suppressed"] and rows["dept-eng"]["cells"]
    small = client.get("/skills/overview?department_id=dept-exec", headers=hr_headers).json()
    assert small["suppressed"] and "skill_gaps" not in small and "coverage" not in small


def test_pri_skills_outputs_carry_no_personal_identifiers(env_bundle, hr_headers):
    client = env_bundle["client"]
    client.post("/api/analytics/sync", headers=hr_headers)
    raw = client.get(f"{S}/roles/pos-swe/matches?limit=200", headers=hr_headers).text + client.get(f"{S}/employees/emp-004", headers=hr_headers).text
    for secret in ("Ayse", "Demir", "Yilmaz", "@", "+90", "iban"):
        assert secret not in raw, secret


# --------------------------------------------------------------------------- caching & performance
def test_per06_skills_data_is_cached_and_a_sync_invalidates_it(env_bundle, hr_headers):
    app = env_bundle["analytics_app"]
    client = env_bundle["client"]
    client.get(f"{S}/overview", headers=hr_headers)
    assert any(k.startswith("analytics:skills:") for k in app.state.cache._store)
    client.post("/api/analytics/sync", headers=hr_headers)
    assert not any(k.startswith("analytics:skills:") for k in app.state.cache._store)


def test_per01_skills_overview_p95_under_300ms_without_cache(env_bundle, hr_headers):
    client = env_bundle["client"]
    timings = []
    for _ in range(20):
        env_bundle["analytics_app"].state.invalidate_cache()
        start = time.perf_counter()
        assert client.get(f"{S}/overview", headers=hr_headers).status_code == 200
        timings.append((time.perf_counter() - start) * 1000)
    p95 = statistics.quantiles(timings, n=20)[18]
    assert p95 < 300, f"p95 {p95:.1f} ms"
