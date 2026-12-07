# NexusHRM Event Contracts (MOD-02, Report Table 2)

Every event is wrapped in an `EventEnvelope` (`event_id`, `event_type`, `producer`, `occurred_at`, `correlation_id`, `payload`).
Payloads follow **PRI-07/08 Data Minimization** (no raw National ID, IBAN, or password hashes).
Subscribers persist processed `event_id` values in `processed_events` for **REL-09 Duplicate-Event Detection**.

| Event | Publisher | Subscriber(s) | Minimized Payload Fields |
|---|---|---|---|
| `EmployeeCreated` | Core HR | Analytics | `employee_id`, `employee_number`, `department_id`, `position_id`, `work_arrangement`, `hire_date` |
| `EmployeeUpdated` | Core HR | Analytics | `employee_id`, `department_id`, `position_id`, `employment_status`, `work_arrangement` |
| `CandidateHired` | Talent | Core HR, AI & Workflow | `first_name`, `last_name`, `email`, `department_id`, `position_id`, `hire_date`, `base_salary` |
| `LeaveRequestSubmitted` | Core HR | AI & Workflow | `leave_request_id`, `employee_id`, `leave_type`, `start_date`, `end_date`, `days_requested` |
| `LeaveRequestApproved` | AI & Workflow | Core HR | `leave_request_id`, `approved_by` |
| `PayrollProcessingCompleted` | Core HR | Analytics, Notification Adapter | `run_id`, `period`, `employee_count`, `total_gross`, `total_net`, `status` |

