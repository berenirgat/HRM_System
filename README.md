# NexusHRM — Enterprise HRM System (CS411 Project #2)

**NexusHRM** is a modular, API-first, event-driven Human Resources Management platform built in Python (FastAPI + SQLAlchemy + PyJWT). This repository implements **Module 1: Core HR & Workforce Administration**, **Module 2: Talent Acquisition & Development** and **Module 3: People Analytics & Workforce Intelligence** (3.2.1 HR Analytics Dashboard, 3.2.2 Workforce Planning & Forecasting, 3.2.3 Employee Retention & Attrition Prediction, 3.2.4 Skills & Talent Intelligence and 3.2.5 Scenario Analysis & Decision Support) alongside the shared platform capabilities (API Gateway, Identity Management with TOTP MFA, Event Bus, Append-Only Audit Log, and External Adapters) and the module boundary for Module 4.

## Repository Structure

```text
HRM_System/
├── platform_shared/          # Shared Platform Capabilities (security, JSON logging, audit, rate limiter, cache, event bus)
├── adapters/                 # MOD-04 External Integration Adapters (Bank EFT, SGK Statutory Reporting, Email Notification)
├── services/
│   ├── gateway/              # API Gateway (SEC-08 rate limiting, Relaxed-Layered token validation) + Web Portal UI
│   ├── identity/             # Identity & Access Management Service (owns data/identity.db, PBKDF2-SHA256, TOTP MFA)
│   ├── core_hr/              # MODULE 1: Core HR Service (owns data/core_hr.db)
│   │   ├── api/              # FastAPI routers & independent JWT/RBAC verification (SEC-09)
│   │   ├── domain/           # Isolated business logic for HRIS, Org, Attendance/Leave, Payroll, ESS (MOD-06)
│   │   ├── persistence/      # SQLAlchemy models, isolated DB session factory, repositories (PRI-06)
│   │   └── events/           # Table 2 event contracts, minimized publisher, idempotent subscribers (REL-09)
│   ├── talent/               # MODULE 2: Talent Acquisition & Development Service (owns data/talent.db)
│   │   ├── api/              # FastAPI routers (recruitment, onboarding, performance, learning, career) + independent JWT/RBAC (SEC-09)
│   │   ├── domain/           # Business logic: ATS, onboarding/offboarding, performance & goals, L&D, career & succession (MOD-06)
│   │   ├── persistence/      # SQLAlchemy models, isolated DB session factory, synthetic seed data (PRI-06)
│   │   ├── events/           # CandidateHired + PerformanceEvaluationCompleted publishers (Table 2, PRI-07/08)
│   │   └── integration/      # Core HR REST client for the Uses View ("Talent uses Core HR"), failures isolated (REL-08)
│   ├── analytics/            # MODULE 3: People Analytics Service (owns data/analytics.db, pseudonymous)
│   │   ├── api/              # FastAPI routers (dashboard, sync) + independent JWT/RBAC (SEC-09)
│   │   ├── domain/           # Indicator formulas, role/department scope, small-cell suppression, REST sync (MOD-06)
│   │   ├── persistence/      # Analytics fact tables, synthetic 24-month baseline history
│   │   ├── events/           # Idempotent consumers for the four Table 2 events (REL-09)
│   │   └── integration/      # Read-only Core HR & Talent REST clients for the Uses View (REL-08)
│   └── ai_workflow/          # Module 4 boundary placeholder
├── docs/                     # API and Event contract specifications (MOD-02)
├── tests/                    # Functional & Table 1 Quality Attribute verification suite
├── run_local.py              # Single-command local prototype launcher
└── docker-compose.yml        # Multi-service prototype container deployment (Table 3)
```

## Quick Start (Local Prototype)

1. **Install dependencies** into a virtual environment:
   ```bash
   python -m venv .venv
   # Activate .venv, then:
   pip install -r requirements.txt
   ```
   This includes `scikit-learn` (with `numpy` and `scipy`), used by the 3.2.3 attrition model. It is imported only when the model is
   first trained or used, so the other services start without it being loaded.
2. **Run the application**:
   ```bash
   python run_local.py
   ```
   Open `http://127.0.0.1:8000` in your browser to access the **NexusHRM Login & Core HR Portal**, or `http://127.0.0.1:8000/docs` for OpenAPI documentation.

### Demo Accounts (Seeded Automatically)
| Username | Password | Role | MFA Required |
|---|---|---|---|
| `hr.admin` | `AdminPass123!` | `HR_ADMIN` | Yes (TOTP hint shown in prototype UI) |
| `payroll.admin` | `PayrollPass123!` | `PAYROLL_ADMIN` | Yes (TOTP hint shown in prototype UI) |
| `manager.ali` | `ManagerPass123!` | `MANAGER` | No |
| `emp.ayse` | `EmployeePass123!` | `EMPLOYEE` | No |

## Running the Test Suite

All functional and quality-attribute verification tests are located in `tests/`:
- `tests/test_core_hr_functional.py`: Capabilities 1.2.1 through 1.2.5
- `tests/test_security_privacy.py`: SEC-01..09 & PRI-01..08 verification
- `tests/test_events_reliability.py`: Table 2 pub-sub events, REL-08 adapter fault isolation, REL-09 retries & duplicate-event detection
- `tests/test_performance_cache.py`: PER-01 p95 < 300ms latency benchmark, PER-02/03 async payroll, PER-06 org caching
- `tests/test_talent_functional.py`: Capabilities 2.2.1 through 2.2.5 (full hiring flow into Core HR, offboarding, appraisals, L&D, succession)
- `tests/test_talent_security_privacy.py`: Talent SEC-01..09 & PRI-01..08 (RBAC, masked candidate PII, DSAR/erasure/retention, minimized events)
- `tests/test_talent_events_reliability.py`: Talent Table 2 events, REL-08 Core HR outage isolation, REL-09 duplicate events, PER-01/02/03/06
- `tests/test_analytics_functional.py`: 3.2.1 indicator formulas on hand-made data, dashboard API, live events and REST sync
- `tests/test_analytics_security_privacy.py`: Analytics SEC-01/02/07/09, PRI-02/03 small-cell suppression, PRI-06/07/08 minimized store
- `tests/test_analytics_events_reliability.py`: Analytics Table 2 consumers, REL-08 partial sync, REL-09 replays, PER-01/06
- `tests/test_analytics_forecasting.py`: 3.2.2 forecasting model on hand-made inputs, objectives, saved plans, manager/small-department privacy, PER-01/06
- `tests/test_analytics_attrition.py`: 3.2.3 point-in-time features and labels, model benchmark and card, HR-only audited risk list, manager aggregate, small-team suppression, retraining, PER-01/06
- `tests/test_analytics_skills.py`: 3.2.4 fit/readiness/gap rules on hand-made data, skill-gap overview and heatmap, internal role matching, profiles, live Talent assessments via sync, access and suppression, PER-01/06
- `tests/test_analytics_scenarios.py`: 3.2.5 scenario engine on hand-made inputs, templates, decision-support warnings (Labour Law Art. 29, skills, recruiting capacity), pay equity via the attrition model, saved scenarios and comparison, HR-only access, PER-01

Run with:
```bash
pytest -v
```
