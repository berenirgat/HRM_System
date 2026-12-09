# Analytics Service (Module 3) — Requirement Traceability

Maps the Report Table 1 requirements and Table 2 events to the Analytics implementation and its automated checks.
Run everything with `pytest -v`.

| Report ID | Analytics implementation | Verified by |
|---|---|---|
| SEC-01/02 | `require_roles` on every router; per-role indicator matrix and manager department scope in `domain/access.py` | `test_sec01_02_dashboard_requires_authentication_and_an_analytics_role`, `test_sec02_pri02_manager_sees_only_own_department_and_no_labour_cost`, `test_sec02_payroll_admin_sees_headcount_and_labour_cost_only` |
| SEC-02 (3.2.3) | Individual attrition scores and the model card are HR-only; managers get their own team's aggregate | `test_sec02_attrition_role_rules` |
| SEC-02 (3.2.4) | Role matching is HR-only; managers see their own department and profiles of their own team | `test_sec02_skills_role_rules` |
| SEC-02 (3.2.5) | Scenario analysis (pay, reductions, restructuring) is HR-only | `test_sec02_scenarios_are_hr_only` |
| SEC-07 | Every sync, saved workforce plan, attrition risk view and model retrain written to the hash-chained audit log | `test_sec07_sync_is_written_to_the_tamper_evident_audit_log`, `test_3_2_2_plans_are_saved_audited_and_listed`, `test_3_2_3_risk_list_is_sorted_explained_and_audited`, `test_3_2_3_retrain_replaces_the_active_model_and_is_audited`, `test_3_2_4_role_matches_rank_internal_candidates_and_are_audited`, `test_3_2_4_employee_profile_shows_gaps_plan_and_career_options`, `test_3_2_5_save_list_rerun_and_compare` |
| SEC-08 | Gateway rate limit applies to `/api/analytics/*` | shared gateway middleware (`services/gateway/app.py`) |
| SEC-09 | Analytics validates the JWT itself | `test_sec09_analytics_service_verifies_tokens_without_the_gateway` |
| PRI-02/03 | Small-cell suppression: segments under the k threshold show counts only; small departments get no cost forecast; managers never see costs | `test_pri02_03_small_segments_are_suppressed`, `test_pri02_03_small_department_gets_no_cost_and_borrows_the_company_attrition`, `test_sec02_pri02_manager_forecasts_own_department_without_cost`, `test_pri02_small_teams_get_no_attrition_figures`, `test_pri02_small_groups_get_no_skill_figures` |
| PRI-06 | Own `analytics.db`; no imports of other services; Core HR and Talent reached only via REST | `test_pri06_analytics_never_imports_other_services` |
| PRI-07/08 | Store has no personal identifier columns; the sync drops names, contacts, IDs and IBANs before saving | `test_pri07_08_analytics_store_holds_no_personal_identifiers`, `test_pri_risk_output_carries_no_personal_identifiers`, `test_pri_skills_outputs_carry_no_personal_identifiers` |
| PER-01 | p95 of uncached dashboard, forecast and attrition summary requests | `test_per01_dashboard_p95_under_300ms_without_cache`, `test_per01_forecast_p95_under_300ms_without_cache`, `test_per01_attrition_summary_p95_under_300ms`, `test_per01_skills_overview_p95_under_300ms_without_cache`, `test_per01_scenario_p95_under_300ms_without_cache` |
| PER-06 | Dashboard, forecasts, attrition scores and skills data cached, cleared by events and syncs | `test_per06_skills_data_is_cached_and_a_sync_invalidates_it`, `test_rel_scores_are_cached_and_a_sync_invalidates_them`, `test_per06_dashboard_is_cached_and_invalidated_by_new_events`, `test_per06_forecast_is_cached_and_invalidated_by_events` |
| REL-08 | Core HR outage gives a `PARTIAL` sync; Talent still syncs; dashboard keeps serving | `test_rel08_core_hr_outage_gives_a_partial_sync_and_the_dashboard_keeps_working` |
| REL-09 | Replayed events skipped by the bus and by the persisted `processed_events` | `test_rel09_replayed_event_is_processed_once_even_by_a_fresh_consumer` |
| MOD-01/02 | Separate service, documented REST and event interfaces | `docs/api_contracts.md`, `docs/event_contracts.md` |
| MOD-03 | Own Dockerfile and compose service (port 8004) | `services/analytics/Dockerfile`, `docker-compose.yml` |
| MOD-05 | Structured logging, `/ops/observability` (consumed events, dead letters, cache stats) | `services/analytics/app.py` |
| MOD-06 | `api/` (HTTP) / `domain/` (indicator formulas, access, sync) / `persistence/` (store, baseline) separation | code structure |
| Table 2 | Consumes `EmployeeCreated`, `EmployeeUpdated`, `PerformanceEvaluationCompleted`, `PayrollProcessingCompleted` | `test_table2_analytics_subscribes_to_its_four_events`, `test_3_2_1_core_hr_events_update_headcount_and_turnover`, `test_3_2_1_performance_event_feeds_the_rating_indicator`, `test_3_2_1_payroll_event_then_sync_replace_estimated_contributions` |
| Uses View | Analytics calls Core HR (`/org/departments`, `/employees`, `/attendance`, `/leave/requests`, `/payroll/runs`) and Talent (`/recruitment/requisitions`, `.../applications`, `/learning/competencies`, `/learning/programs`, `/learning/skill-gaps/{id}`, `/career/paths`) | `test_3_2_1_sync_loads_live_core_hr_and_talent_state` |
| 3.2.1 | Headcount, turnover, absenteeism, recruitment, labour cost, productivity; formulas checked on hand-made data | `tests/test_analytics_functional.py` |
| 3.2.2 | Demand/supply/hiring/capacity/cost forecast from business objectives and history, 6-month backtest, saved plans | `tests/test_analytics_forecasting.py` |
| 3.2.3 | Point-in-time features and labels, out-of-time benchmark of three scikit-learn models, explained risk list with retention actions, model card, retraining | `tests/test_analytics_attrition.py` |
| 3.2.4 | Fit, readiness and gap rules on hand-made data; organisational gaps, heatmap, expert coverage, training priorities, internal bench; role matching with development plans; live Talent assessments via sync | `tests/test_analytics_skills.py` |
| 3.2.5 | Scenario engine on hand-made inputs (reductions, freeze, meet demand, merger, transition, raises); templates; legal, skills and capacity warnings; pay equity via the attrition model; saved scenarios and comparison | `tests/test_analytics_scenarios.py` |

## Data note
Core HR holds only five live demo employees, too few for trends, forecasting (3.2.2), the attrition model (3.2.3) or skills analysis (3.2.4). The analytics store is
therefore seeded with a reproducible synthetic baseline (`services/analytics/persistence/baseline.py`): 24 months of history for about a
hundred employees in the Core HR departments, marked `SYNTHETIC_BASELINE`. Live Core HR and Talent records are added on top of it
(sources are summed, never overwritten), and `data_freshness.employee_records_by_source` shows the mix on every dashboard response.
For 3.2.4, `services/analytics/persistence/skills_baseline.py` adds a skills inventory for the active baseline employees, using Talent's
competency and programme IDs; Talent's API exposes live assessments only as skill gaps, so live employees contribute the competencies
they are still developing.

Not verifiable locally (Table 1 "Production only"): PER-04/05 independent scaling and load balancing, REL-01/02/03/06/07, SCA-01/02/03.
