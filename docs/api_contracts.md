# Nexus HRM API Contracts (MOD-02)

All endpoints are served behind the **API Gateway** (`/api/*`) and also expose OpenAPI/Swagger schemas directly on each service (`/docs`).

## Identity Service (`/api/auth/*`)
| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/auth/login` | Public | Password authentication (`PBKDF2-SHA256`); returns MFA challenge for privileged roles (`SEC-04`). |
| `POST` | `/api/auth/mfa/verify` | Challenge Token | Verifies 6-digit TOTP and issues `mfa_verified=true` JWT. |
| `POST` | `/api/auth/validate` | Internal/Gateway | Validates JWT for API Gateway relaxed-layered check. |
| `GET` | `/api/auth/users` | `HR_ADMIN`, `SYSTEM_ADMIN` | Lists identity accounts without secret fields. |
| `POST` | `/api/auth/users` | `HR_ADMIN`, `SYSTEM_ADMIN` | Provisions a new identity account. |

## Core HR Service — Module 1 (`/api/core-hr/*`)
### 1.2.1 Employee Information Management (HRIS) & DSAR
- `GET /api/core-hr/employees` — Role-scoped employee listing (PII masked for non-owners/non-admins).
- `POST /api/core-hr/employees` — Onboard employee with encrypted National ID & IBAN (`SEC-05/06`), contract, leave balances, and `EmployeeCreated` event.
- `GET /api/core-hr/employees/{id}` — Full employee profile, contracts, job history, qualifications, documents.
- `PATCH /api/core-hr/employees/{id}` — Update assignment/details, auto-log job history, emit `EmployeeUpdated`.
- `POST /api/core-hr/employees/{id}/contracts` — Issue/renew employment contract.
- `POST /api/core-hr/employees/{id}/qualifications` — Record degree, certification, or skill.
- `POST /api/core-hr/employees/{id}/documents` — Register personnel document metadata.
- `GET /api/core-hr/employees/{id}/dsar-export` — Export personal data package (`PRI-04/05`).
- `POST /api/core-hr/employees/{id}/anonymize` — Anonymize PII while preserving statutory payroll ledger IDs (`PRI-04/05`).

### 1.2.2 Organization & Position Management
- `GET /api/core-hr/org/departments` — List departments (cached, `PER-06`).
- `POST /api/core-hr/org/departments` — Create department node.
- `GET /api/core-hr/org/positions` — List job positions with headcount utilization (cached, `PER-06`).
- `POST /api/core-hr/org/positions` — Create job position with `headcount_limit`.
- `GET /api/core-hr/org/tree` — Hierarchical organization tree (cached, `PER-06`).

### 1.2.3 Time, Attendance & Leave Management
- `POST /api/core-hr/attendance/clock-in` / `clock-out` — Track daily attendance & automatic overtime (> 8h).
- `POST /api/core-hr/attendance/logs` — HR attendance log entry.
- `PATCH /api/core-hr/attendance/flexible-work/{id}` — Update `ONSITE` / `HYBRID` / `REMOTE` / `FLEX_HOURS`.
- `GET /api/core-hr/leave/balances/{id}` — View annual/sick leave balances.
- `POST /api/core-hr/leave/requests` — Submit leave request and publish `LeaveRequestSubmitted`.
- `POST /api/core-hr/leave/requests/{id}/decision` — Approve or reject leave request and update balances.

### 1.2.4 Payroll & Benefits Administration
- `GET /api/core-hr/payroll/benefits` & `POST /api/core-hr/payroll/benefits/enroll` — Manage benefit plans.
- `POST /api/core-hr/payroll/runs` — Returns `202 Accepted` and executes batch payroll asynchronously (`PER-02/03`), calling Bank & SGK adapters (`MOD-04`) and publishing `PayrollProcessingCompleted`.
- `GET /api/core-hr/payroll/runs/{id}` & `GET /api/core-hr/payroll/jobs/{job_id}` — Poll job status and view payslips.

### 1.2.5 Employee Self-Service (ESS)
- `GET /api/core-hr/ess/me` & `PATCH /api/core-hr/ess/me` — Personal profile, balances, and payslips.
- `GET /api/core-hr/ess/me/documents` & `POST /api/core-hr/ess/me/documents` — Personal document vault.
- `POST /api/core-hr/ess/me/leave-requests` — Self-service leave submission.
- `GET /api/core-hr/ess/team` — Manager direct-report view with sensitive PII excluded (`PRI-02/03`).


## Talent Acquisition & Development Service — Module 2 (`/api/talent/*`)
Every route verifies the JWT and role inside the Talent Service itself (`SEC-09`). Object-level access (self / direct report / HR) is resolved
through the Core HR API (`/ess/team`), never through the Core HR database (`PRI-06`).

### 2.2.1 Recruitment & Applicant Tracking (ATS)
- `POST /api/talent/recruitment/requisitions` (HR) — open a requisition; the position is validated against Core HR (`/org/positions`).
- `GET /api/talent/recruitment/requisitions` — open requisitions (internal job board for every employee, cached `PER-06`); `?include_closed=true` for HR.
- `POST /api/talent/recruitment/candidates` (HR) — create a candidate (phone encrypted `SEC-05/06`, `processing_purpose` + `retention_until` recorded `PRI-01/04`).
- `GET /api/talent/recruitment/candidates` (HR full view, Manager masked view `PRI-02/03`).
- `GET /api/talent/recruitment/candidates/{id}/dsar-export`, `POST .../anonymize`, `POST /api/talent/recruitment/retention/purge` (HR) — `PRI-04/05`.
- `POST|GET /api/talent/recruitment/requisitions/{id}/applications` — attach a candidate / list the pipeline ordered by match score.
- `POST /api/talent/recruitment/requisitions/{id}/screen` (HR) — returns `202 Accepted`; batch CV screening runs asynchronously (`PER-02/03`). Poll `GET /api/talent/recruitment/jobs/{job_id}`.
- `POST /api/talent/recruitment/applications/{id}/interviews`, `PATCH /api/talent/recruitment/interviews/{id}/feedback` (assigned interviewer or HR).
- `POST /api/talent/recruitment/applications/{id}/offer` — requires a completed interview. `POST .../decision` (HR) — `HIRE` publishes `CandidateHired` and opens an onboarding case; `REJECT` closes the application. Both are audited (`SEC-07`).

### 2.2.2 Onboarding & Offboarding
- `GET /api/talent/onboarding/cases[?case_type=]`, `GET /api/talent/onboarding/cases/{id}` — departmental checklists (HR, IT, Finance, Facilities, Manager).
- `POST /api/talent/onboarding/offboarding` (HR) — validates the employee through Core HR and opens the exit checklist.
- `POST /api/talent/onboarding/tasks/{id}/complete` — case auto-completes (and is audited) when every task is done.

### 2.2.3 Performance & Goal Management
- `POST|GET /api/talent/performance/cycles`; `POST|GET /api/talent/performance/goals`; `PATCH /api/talent/performance/goals/{id}/progress` — KPIs and OKRs (self, direct report, or HR).
- `POST /api/talent/performance/evaluations` (Manager of the employee / HR), `POST .../evaluations/{id}/complete` — publishes `PerformanceEvaluationCompleted`.
- `POST /api/talent/performance/feedback` — 360-degree and continuous feedback (`SELF`, `PEER`, `DIRECT_REPORT`).
- `GET /api/talent/performance/evaluations[?employee_id=]` — employees only see finalized appraisals about themselves.

### 2.2.4 Learning & Development
- `GET|POST /api/talent/learning/competencies`, `GET|POST /api/talent/learning/programs` (cached `PER-06`).
- `POST /api/talent/learning/assessments` — competency level vs target (Manager of the employee / HR).
- `GET /api/talent/learning/skill-gaps/{employee_id}`, `GET /api/talent/learning/recommendations/{employee_id}` — gap analysis and personalized program ranking.
- `POST /api/talent/learning/enrollments`, `GET .../enrollments/{employee_id}`, `POST .../enrollments/{id}/complete` (a passing score of at least 70 raises the competency level and issues the certification), `GET .../certifications/{employee_id}`.

### 2.2.5 Career & Succession Planning
- `POST /api/talent/career/talent-profiles/potential`, `GET /api/talent/career/high-potentials` (HR) — high-potential = performance >= 4.0 and potential >= 4.
- `GET|POST /api/talent/career/paths`, `GET /api/talent/career/paths/{id}/readiness/{employee_id}?target_step=` — career steps and readiness.
- `POST|GET /api/talent/career/mobility`, `POST .../mobility/{id}/decision` (HR) — approval applies the new assignment through the Core HR API (headcount rules enforced there).
- `POST|GET /api/talent/career/succession-plans`, `POST .../succession-plans/{id}/successors` (HR).

### Platform
- `GET /health`, `GET /ops/observability` (HR/System Admin; direct service port only).


## People Analytics & Workforce Intelligence Service — Module 3 (`/api/analytics/*`)
Every route verifies the JWT and role inside the Analytics Service itself (`SEC-09`). Analytics reads Core HR and Talent only through
their REST APIs with the caller's token (`PRI-06`), and its own store `analytics.db` holds no names, contact details, national IDs or IBANs (`PRI-07/08`).

### 3.2.1 HR Analytics Dashboard
- `GET /api/analytics/dashboard?months=12&as_of=&department_id=` — headcount, turnover, absenteeism, recruitment, labour cost and
  productivity, each with a value, a monthly trend and a per-department breakdown, plus plain-language insights. Cached per scope (`PER-06`).
  - HR / System Admin: every indicator, organisation-wide or for one department.
  - Payroll Admin: headcount and labour cost. Manager: own department only, no labour cost. Employee: `403`.
  - Departments smaller than `HRM_ANALYTICS_MIN_GROUP_SIZE` (default 5) keep their headcount; their rates, costs and ratings are `null` and `suppressed` (`PRI-02/03`).
- `GET /api/analytics/dashboard/{metric}` — one indicator (`headcount`, `turnover`, `absenteeism`, `recruitment`, `labor_costs`, `productivity`).
- `GET /api/analytics/dashboard/departments` — departments known to the analytics store (filter options).
- `POST /api/analytics/sync` (HR) — pulls Core HR (departments, employees, attendance, approved leave, payroll runs) and Talent
  (requisitions and application funnels). Returns `COMPLETED`, `PARTIAL` (one source unavailable, `REL-08`) or `FAILED`; audited (`SEC-07`).

Indicator definitions (`services/analytics/domain/kpis.py`): turnover = leavers / average month-end headcount, annualised;
absenteeism = unplanned absence days / scheduled days (annual leave excluded); time to fill = opened → filled days; offer acceptance = hires / offers;
labour cost = gross + employer contributions; utilisation = hours worked / (scheduled days × 8). Rates built on monthly totals
(absenteeism, utilisation, labour cost) use closed months only, so a half-recorded running month never skews them.

### 3.2.2 Workforce Planning & Forecasting
- `POST /api/analytics/workforce-planning/forecast` — body: `horizon_months` (3-24), `department_id`, and optional business objectives
  `revenue_growth_pct`, `productivity_gain_pct`, `salary_increase_pct`, `annual_attrition_pct`. Any objective left out is measured from
  the last 12 closed months against the 12 before (`assumptions.sources` says which). Returns the monthly plan (required, planned and
  status-quo headcount, hires, leavers, capacity hours, personnel cost), a summary, a per-department breakdown and a 6-month backtest (MAPE).
  Same role scope as the dashboard: managers get their own department without any cost field; small departments get no cost forecast.
- `POST /api/analytics/workforce-planning/plans` (HR) — save a forecast as a named plan (audited `WORKFORCE_PLAN_SAVED`).
- `GET /api/analytics/workforce-planning/plans` (HR, Payroll) — saved plans with their assumptions and summary.

Model (`services/analytics/domain/forecasting.py`): demand = today's headcount × ((1 + revenue growth) / (1 + productivity gain))^(months/12);
supply = headcount × (1 − monthly attrition) + historical monthly hires; hires = what closes the gap after leavers; cost = planned headcount ×
current cost per employee × payroll seasonality × (1 + salary increase) per January; capacity = headcount × working days × 8 h × utilisation.

### 3.2.3 Employee Retention & Attrition Prediction
- `GET /api/analytics/attrition/summary?department_id=&as_of=` (HR, System Admin, Manager) — expected voluntary leavers in the next 6 months,
  expected exit rate, HIGH/MEDIUM/LOW counts, the most common risk drivers with a retention action, and a per-department breakdown (HR only).
  Managers get their own department, aggregated only. Scopes or departments under the k threshold return `suppressed: true` and counts only.
- `GET /api/analytics/attrition/risk?department_id=&risk_level=HIGH|MEDIUM|LOW&limit=50&as_of=` (HR only) — individual scores, highest first,
  each with its top factors (log-odds push against an average employee) and suggested actions. Pseudonymous IDs only; every call is
  audited as `ATTRITION_RISK_VIEWED` (`SEC-07`).
- `GET /api/analytics/attrition/model` (HR) — model card: target, features, weights, out-of-time evaluation, algorithm benchmark, exclusions.
- `POST /api/analytics/attrition/model/train` (HR) — retrain on the current store (e.g. after a sync); `201` with the new model card,
  audited as `ATTRITION_MODEL_TRAINED`. Too little history gives `422`. The first request trains automatically if no model exists.

Model (`services/analytics/domain/attrition_features.py`, `attrition_model.py`; scikit-learn): one training row per employee per quarter end
with a full observed horizon; label = voluntary exit within 6 months (involuntary exits are left out of that snapshot). Features, all
computed as of the snapshot date: tenure (months, log, first year), pay against the department median (deflated by the yearly payroll
index), latest rating, rating change, has-rating, team overtime share and absence rate, department, work arrangement. No names, age,
gender, nationality or other protected attributes. The last two snapshots are held out (out-of-time); logistic regression, random forest
and gradient boosting are benchmarked on them (ROC AUC, average precision, Brier, recall and lift in the top 20%). Logistic regression is
deployed because its weights explain every score. Risk levels: HIGH ≥ 2.5 × historical rate, MEDIUM ≥ 1.5 ×. A factor is shown as a reason
only when its value points the risky way (e.g. pay below the median, a falling rating).

### 3.2.4 Skills & Talent Intelligence
- `GET /api/analytics/skills/overview?department_id=` (HR, System Admin, Manager) — assessment coverage, share meeting all role
  requirements, average role fit; organisational skill gaps per competency (gap points, people below requirement, experts, open-role
  demand, programmes that build it); expert coverage (experts against seats needing expert level); training priorities (programmes ranked
  by gap points closed); internal bench per role (incumbents, open requisitions, ready-now and ready-soon counts); and, organisation-wide,
  a department × competency heatmap. Managers get their own department without the heatmap. Groups under the k threshold: `suppressed`, counts only.
- `GET /api/analytics/skills/roles` (HR, Manager) — roles with their competency requirements and open requisitions.
- `GET /api/analytics/skills/roles/{role_id}/matches?department_id=&limit=20` (HR only) — internal candidates ranked by fit, with move type
  (promotion / lateral), readiness, gaps and a development plan. Incumbents and step-down moves are excluded. Audited `SKILLS_ROLE_MATCH_VIEWED`.
- `GET /api/analytics/skills/employees/{employee_id}` (HR; Manager for their own department) — skills against the current role,
  development plan and the three best-fitting career options. Audited `SKILLS_PROFILE_VIEWED`.

Rules (`services/analytics/domain/skills.py`): levels 1-5; gap = required − current (not assessed = 0); fit = requirement points met /
requirement points, each requirement counted up to its level; READY_NOW = no gap, READY_SOON = at most 2 gap points and no requirement
short by more than one level, otherwise DEVELOP; expert = level 4+. The development plan greedily picks the programmes that close the
most gap points (shorter first on a tie), each gap once. The sync reads Talent's competencies, programmes, career-path steps (role
requirements), open requisitions (positions) and each live employee's skill gaps.

### 3.2.5 Scenario Analysis & Decision Support (HR and System Admin only)
- `GET /api/analytics/scenarios/templates` — ready-made scenarios: hiring freeze, growth to meet demand, merge HR into Finance, pay equity, reduction.
- `POST /api/analytics/scenarios/simulate` — body: `horizon_months` (3-24), optional `revenue_growth_pct` / `productivity_gain_pct`, and any
  combination of levers:
  - `workforce_changes[]`: `department_id`, `change` (negative = reduction), `month`, optional `severance_months`;
  - `recruitment_plans[]`: `department_id`, `mode` `FIXED` (`monthly_hires`, 0 = freeze) or `MEET_DEMAND`, `time_to_fill_months`, optional `cost_per_hire`;
  - `restructurings[]`: `from_department_id`, `to_department_id`, `employees` (empty = merge all), `month`, `eliminated_positions`, `productivity_loss_pct`;
  - `compensation_changes[]`: `department_id` (empty = everyone), `raise_pct`, `month`;
  - `pay_equity`: `target_pct` of the department median, optional `department_id`.

  Returns baseline and scenario summaries, `impact` (scenario − baseline, with `net_financial_impact` = cost saved + revenue at risk
  avoided), monthly series, per-department results, the timeline of events, the pay-equity effect, `warnings` and a plain-language `headline`.
  Unknown departments, a lever after the horizon or a restructuring within one department give `422`.
- `POST /api/analytics/scenarios` — save (`name`, `description` + the simulate body); `201`, audited `SCENARIO_SAVED`.
- `GET /api/analytics/scenarios` — saved scenarios; `GET /api/analytics/scenarios/{id}` — re-run on today's data next to the saved impact.
- `POST /api/analytics/scenarios/compare` — `scenario_ids` (2-4): re-runs them, ranks by net impact and explains trade-offs.

Engine (`services/analytics/domain/scenarios.py`): the 3.2.2 stock-and-flow model run per department, month by month, with the measured
attrition, hiring pace, cost per employee, January review and payroll seasonality. Transfers move people, payroll, workload, hiring pace
and attrition together; eliminated positions remove the post and its work. One-off costs: severance (one month of gross pay per year of
service plus about six weeks' notice: Law No. 1475 Art. 14 and Labour Law No. 4857 Art. 17) and recruitment (1.5 months of gross pay per hire by default).
Revenue at risk = demand shortfall (FTE) × revenue per FTE-month. Pay equity re-scores the 3.2.3 attrition model with the raised pay.
Warnings: collective dismissal thresholds of Labour Law No. 4857 Art. 29; reductions in departments with an expert shortage (3.2.4);
hiring above twice the historical pace; capacity below or above demand; transition productivity after restructuring.

## AI & Workflow (Module 4)

All routes below are under `/api/ai-workflow` and require an access token.

| Routes | Behavior |
|---|---|
| `GET /copilot/settings`, `POST /copilot` | Reports enabled model options. Accepts `question` and optional `use_openai`. Returns an answer, its source, and the mode used. A configured local Gemma model handles intent and phrasing when the caller leaves OpenAI unselected. Personal queries use the signed-in employee's Core HR records. |
| `GET /workflows/leave`, `POST /workflows/leave`, `POST /workflows/leave/{id}/decision` | Lists the caller's authorized queue, submits leave to ESS, or routes an approval or rejection to Core HR. |
| `GET /workflows/onboarding`, `POST /workflows/onboarding/tasks/{id}/complete`, `GET /workflows/notifications` | Presents Talent checklists, routes task completion, and lists scoped in-app event notifications. |
| `POST /workflows/documents/classify`, `POST /workflows/documents` | Suggests a type from the document title and files a title, storage reference, and selected or inferred type in ESS. |
| `POST /recommendations` | Accepts `kind` and optional `target_id`. Returns existing Talent or Analytics evidence with an explanation for human review. |
| `GET /engagement/surveys`, `POST /engagement/surveys`, `POST /engagement/surveys/{id}/close` | Lists surveys and lets HR create and close them. |
| `POST /engagement/surveys/{id}/responses`, `GET /engagement/surveys/{id}/results` | Accepts one rating and optional feedback per employee. HR can view aggregates for a closed survey that meets the response threshold. |
| `GET /engagement/recognition`, `POST /engagement/recognition` | Lists the employee's sent and received notes. Submitting requires the recipient employee ID and a message. |
