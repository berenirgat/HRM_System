# Talent Service (Module 2) — Requirement Traceability

Maps the Report Table 1 requirements and Table 2 events to the Talent implementation and its automated checks.
Run everything with `pytest -v`.

| Report ID | Talent implementation | Verified by |
|---|---|---|
| SEC-01/02 | `get_principal` + `require_roles` on every router; object-level rules in `domain/access.py` | `test_sec01_02_every_talent_endpoint_requires_authentication_and_role`, `test_pri02_03_employee_talent_data_is_scoped_to_self_and_team` |
| SEC-05/06 | Candidate phone stored with AES-256 field encryption | `test_sec05_06_candidate_phone_is_encrypted_at_rest` |
| SEC-07 | Offers, hiring/rejection, offboarding, evaluation completion, mobility and succession changes written to the hash-chained audit log | `test_sec07_hiring_decisions_are_audited_in_a_tamper_evident_chain` |
| SEC-08 | Gateway rate limit applies to `/api/talent/*` | `test_sec08_gateway_rate_limits_talent_routes` |
| SEC-09 | Talent validates the JWT itself (bad signature, privileged token without MFA rejected) | `test_sec09_talent_service_verifies_tokens_without_the_gateway` |
| PRI-01 | `processing_purpose` stored per candidate and exported in the DSAR package | `test_pri01_candidate_processing_purpose_is_recorded_and_exported` |
| PRI-02/03 | Managers get masked candidate profiles and no offer amounts; audit details masked | `test_pri02_03_candidate_pii_is_masked_for_non_hr_roles` |
| PRI-04/05 | Retention date per candidate, purge job, DSAR export, erasure (hired candidates refused) | `test_pri04_05_candidate_dsar_erasure_and_retention_purge`, `test_pri04_hired_candidates_cannot_be_erased_from_recruitment_records` |
| PRI-06 | Own `talent.db`; no imports of other services; Core HR reached only via REST | `test_pri06_talent_never_touches_other_services_databases` |
| PRI-07/08 | Event payloads limited to the contract fields | `test_pri07_08_event_payloads_are_minimized` |
| PER-01 | p95 latency of a standard Talent request | `test_per01_standard_talent_api_p95_under_300ms` |
| PER-02/03 | Batch CV screening returns 202 and runs as a background job | `test_per02_03_cv_screening_is_asynchronous` |
| PER-06 | Open requisitions and the L&D catalog are cached and invalidated on change | `test_per06_requisition_and_catalog_caching_with_invalidation` |
| REL-08 | Core HR outage returns 503 only for Core HR-dependent actions; the rest keeps working | `test_rel08_core_hr_outage_degrades_only_dependent_functions` |
| REL-09 | Replayed `CandidateHired` skipped by the bus and by Core HR's persisted `processed_events` | `test_rel09_replayed_candidate_hired_event_is_not_processed_twice`, `test_rel09_core_hr_consumer_is_idempotent_even_for_a_fresh_bus` |
| MOD-01/02 | Separate service, documented REST and event interfaces | `docs/api_contracts.md`, `docs/event_contracts.md` |
| MOD-03 | Own Dockerfile and compose service | `services/talent/Dockerfile`, `docker-compose.yml` |
| MOD-05 | Structured logging, `/ops/observability` (audit chain, events, cache stats) | `test_sec07_hiring_decisions_are_audited_in_a_tamper_evident_chain` |
| MOD-06 | `api/` (HTTP) / `domain/` (rules) / `persistence/` (storage) separation | code structure |
| Table 2 | `CandidateHired` → Core HR + AI & Workflow; `PerformanceEvaluationCompleted` → Analytics | `test_table2_candidate_hired_reaches_core_hr_and_ai_workflow_subscribers`, `test_table2_performance_evaluation_completed_reaches_analytics_subscriber` |
| Uses View | Talent calls Core HR REST (`/org/positions`, `/employees/{id}`, `/ess/team`, `PATCH /employees/{id}`) | `test_2_2_1_ats_full_hiring_flow_creates_employee_and_onboarding`, `test_2_2_5_high_potential_succession_mobility_and_readiness` |
| 2.2.1 – 2.2.5 | ATS, onboarding/offboarding, performance & goals, L&D, career & succession | `tests/test_talent_functional.py` |

Not verifiable locally (Table 1 "Production only"): PER-04/05 independent scaling and load balancing, REL-01/02/03/06/07, SCA-01/02/03.
