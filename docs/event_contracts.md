# Nexus HRM Event Contracts (MOD-02, Report Table 2)

Every event is wrapped in an `EventEnvelope` (`event_id`, `event_type`, `producer`, `occurred_at`, `correlation_id`, `payload`).
Payloads follow **PRI-07/08 Data Minimization** (no raw National ID, IBAN, or password hashes).
Subscribers persist processed `event_id` values in `processed_events` for **REL-09 Duplicate-Event Detection**.

| Event | Publisher | Subscriber(s) | Minimized Payload Fields |
|---|---|---|---|
| `EmployeeCreated` | Core HR | Analytics | `employee_id`, `employee_number`, `department_id`, `position_id`, `work_arrangement`, `hire_date` |
| `EmployeeUpdated` | Core HR | Analytics | `employee_id`, `department_id`, `position_id`, `employment_status`, `work_arrangement` |
| `CandidateHired` | Talent | Core HR, AI & Workflow | `first_name`, `last_name`, `email`, `department_id`, `position_id`, `hire_date`, `base_salary` |
| `PerformanceEvaluationCompleted` | Talent | Analytics | `evaluation_id`, `employee_id`, `cycle_id`, `overall_rating`, `completed_at` |
| `LeaveRequestSubmitted` | Core HR | AI & Workflow | `leave_request_id`, `employee_id`, `leave_type`, `start_date`, `end_date`, `days_requested` |
| `LeaveRequestApproved` | AI & Workflow | Core HR, AI & Workflow notification inbox | `leave_request_id`, `approved_by`, `employee_id` |
| `PayrollProcessingCompleted` | Core HR | Analytics, Notification Adapter | `run_id`, `period`, `employee_count`, `total_gross`, `total_net`, `status` |


## Talent Service notes (Module 2)
- Talent is **publish-only** in Table 2: it subscribes to no events. Onboarding coordination is opened locally when a hiring decision is made.
- `CandidateHired` is published only after the hiring decision is committed (OFFER stage, open headcount confirmed in Core HR). Core HR creates the employee, contract and leave balances; AI & Workflow coordinates onboarding workflows.
- `PerformanceEvaluationCompleted` is published once per appraisal when a manager or HR completes it; `overall_rating` = 60% manager appraisal + 40% average 360-degree feedback. Free-text comments and individual feedback ratings are never included (PRI-07/08).

## Analytics Service notes (Module 3)
- Analytics is **subscribe-only** in Table 2: `EmployeeCreated`, `EmployeeUpdated`, `PerformanceEvaluationCompleted`, `PayrollProcessingCompleted`.
- Each consumed `event_id` is stored in `analytics.db/processed_events` (`REL-09`), and every processed event clears the dashboard cache.
- `EmployeeUpdated.employment_status` of `RESIGNED` counts as a voluntary separation; `TERMINATED`/`DISMISSED` as involuntary; `RETIRED`/`INACTIVE`/`OFFBOARDED` as other. `ANONYMIZED` does not change the employment span.
- `PayrollProcessingCompleted` has no employer contribution field, so Analytics estimates it at the statutory 15.5% and flags the figure as an estimate until the next sync reads the exact `total_sgk_employer` from Core HR.

## AI & Workflow notes (Module 4)

- Hiring creates the departmental checklist in Talent. AI & Workflow creates a notification from the event envelope and reads checklist state directly from Talent.
- Leave submissions go to Core HR. AI & Workflow routes human review to Core HR, which applies the approval and balance deduction. After a successful approval, AI & Workflow publishes the event and records an employee-visible notification.
- Notification records store the event ID, type, resource reference, optional employee ID, and timestamp. The event ID is the primary key for replay protection.
