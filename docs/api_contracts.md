# NexusHRM API Contracts (MOD-02)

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

