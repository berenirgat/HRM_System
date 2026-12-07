# NexusHRM — Enterprise HRM System (CS411 Project #2)

**NexusHRM** is a modular, API-first, event-driven Human Resources Management platform built in Python (FastAPI + SQLAlchemy + PyJWT). This repository implements **Module 1: Core HR & Workforce Administration** alongside the shared platform capabilities (API Gateway, Identity Management with TOTP MFA, Event Bus, Append-Only Audit Log, and External Adapters) and module boundaries for Modules 2–4.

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
│   ├── talent/               # Module 2 boundary placeholder
│   ├── analytics/            # Module 3 boundary placeholder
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

Run with:
```bash
pytest -v
```
