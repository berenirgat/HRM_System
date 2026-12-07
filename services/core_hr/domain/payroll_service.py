"""Domain service for 1.2.4 Payroll & Benefits Administration (PER-02/03 async, MOD-04 adapters, REL-08)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from adapters.base import BankPaymentAdapter, SgkReportingAdapter
from platform_shared.audit import AuditLogger
from platform_shared.logging_utils import get_logger, log_event
from platform_shared.security import decrypt_field
from services.core_hr.domain.employee_service import DomainError
from services.core_hr.events.contracts import build_payroll_completed_event
from services.core_hr.events.publisher import CoreHrEventPublisher
from services.core_hr.persistence.models import (
    AsyncJob,
    AttendanceRecord,
    BenefitPlan,
    Employee,
    EmployeeBenefit,
    EmploymentContract,
    PayrollRun,
    Payslip,
)


logger = get_logger("payroll-domain")


def calculate_employee_payslip(
    *,
    base_salary: float,
    overtime_hours: float,
    bonus: float,
    benefit_allowance: float,
    benefit_deduction: float,
) -> dict[str, float]:
    """Compute Turkish-inspired statutory gross-to-net payroll breakdown."""
    hourly_rate = base_salary / 160.0
    overtime_pay = round(overtime_hours * hourly_rate * 1.5, 2)
    gross = round(base_salary + overtime_pay + bonus + benefit_allowance, 2)

    sgk_employee = round(gross * 0.14, 2)
    unemployment_employee = round(gross * 0.01, 2)
    tax_base = max(0.0, gross - sgk_employee - unemployment_employee)
    # Progressive bracket approximation
    if tax_base <= 50_000:
        income_tax = round(tax_base * 0.15, 2)
    elif tax_base <= 110_000:
        income_tax = round(50_000 * 0.15 + (tax_base - 50_000) * 0.20, 2)
    else:
        income_tax = round(50_000 * 0.15 + 60_000 * 0.20 + (tax_base - 110_000) * 0.27, 2)

    stamp_tax = round(gross * 0.00759, 2)
    net = round(
        max(0.0, gross - sgk_employee - unemployment_employee - income_tax - stamp_tax - benefit_deduction),
        2,
    )
    sgk_employer = round(gross * 0.155, 2)
    return {
        "overtime_pay": overtime_pay,
        "gross_salary": gross,
        "sgk_employee": sgk_employee,
        "unemployment_employee": unemployment_employee,
        "income_tax": income_tax,
        "stamp_tax": stamp_tax,
        "net_salary": net,
        "sgk_employer": sgk_employer,
    }


class PayrollDomainService:
    def __init__(
        self,
        db: Session,
        publisher: CoreHrEventPublisher,
        audit: AuditLogger,
        bank_adapter: BankPaymentAdapter,
        sgk_adapter: SgkReportingAdapter,
    ) -> None:
        self.db = db
        self.publisher = publisher
        self.audit = audit
        self.bank_adapter = bank_adapter
        self.sgk_adapter = sgk_adapter

    def list_benefit_plans(self) -> list[dict[str, Any]]:
        plans = self.db.query(BenefitPlan).filter(BenefitPlan.is_active.is_(True)).all()
        return [
            {
                "id": p.id,
                "code": p.code,
                "name": p.name,
                "category": p.category,
                "monthly_employer_contribution": p.monthly_employer_contribution,
                "monthly_employee_deduction": p.monthly_employee_deduction,
            }
            for p in plans
        ]

    def enroll_benefit(self, employee_id: str, benefit_plan_id: str) -> dict[str, Any]:
        if not self.db.query(Employee).filter(Employee.id == employee_id).first():
            raise DomainError("Employee not found.", status_code=404)
        if not self.db.query(BenefitPlan).filter(BenefitPlan.id == benefit_plan_id).first():
            raise DomainError("Benefit plan not found.", status_code=404)
        existing = (
            self.db.query(EmployeeBenefit)
            .filter(
                EmployeeBenefit.employee_id == employee_id,
                EmployeeBenefit.benefit_plan_id == benefit_plan_id,
                EmployeeBenefit.status == "ACTIVE",
            )
            .first()
        )
        if existing:
            return {"id": existing.id, "employee_id": employee_id, "benefit_plan_id": benefit_plan_id, "status": "ACTIVE"}
        eb = EmployeeBenefit(employee_id=employee_id, benefit_plan_id=benefit_plan_id, status="ACTIVE")
        self.db.add(eb)
        self.db.commit()
        self.db.refresh(eb)
        return {"id": eb.id, "employee_id": employee_id, "benefit_plan_id": benefit_plan_id, "status": eb.status}

    def enqueue_payroll_run(
        self,
        *,
        period: str,
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]:
        """PER-02/03: Create queued payroll run & async job so HTTP call returns 202 immediately."""
        run = PayrollRun(period=period, status="QUEUED", created_by=actor_id)
        self.db.add(run)
        self.db.flush()
        job = AsyncJob(job_type="PAYROLL_BATCH_RUN", resource_id=run.id, status="QUEUED")
        self.db.add(job)
        self.db.commit()
        self.db.refresh(run)
        self.db.refresh(job)

        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="PAYROLL_RUN_QUEUED",
            resource=f"payroll_run:{run.id}",
            details={"period": period, "job_id": job.id},
        )
        return {"run_id": run.id, "job_id": job.id, "period": period, "status": "QUEUED"}

    def list_runs(self) -> list[dict[str, Any]]:
        runs = self.db.query(PayrollRun).order_by(PayrollRun.created_at.desc()).all()
        return [self._serialize_run(r) for r in runs]

    def get_run(self, run_id: str) -> dict[str, Any]:
        run = self.db.query(PayrollRun).filter(PayrollRun.id == run_id).first()
        if not run:
            raise DomainError("Payroll run not found.", status_code=404)
        slips = self.db.query(Payslip).filter(Payslip.payroll_run_id == run_id).all()
        data = self._serialize_run(run)
        data["payslips"] = [self._serialize_payslip(s) for s in slips]
        return data

    def get_job(self, job_id: str) -> dict[str, Any]:
        job = self.db.query(AsyncJob).filter(AsyncJob.id == job_id).first()
        if not job:
            raise DomainError("Async job not found.", status_code=404)
        return {
            "job_id": job.id,
            "job_type": job.job_type,
            "resource_id": job.resource_id,
            "status": job.status,
            "result": json.loads(job.result_json) if job.result_json else None,
            "error": job.error,
        }

    @staticmethod
    def _serialize_run(run: PayrollRun) -> dict[str, Any]:
        return {
            "id": run.id,
            "period": run.period,
            "status": run.status,
            "total_gross": run.total_gross,
            "total_net": run.total_net,
            "total_tax": run.total_tax,
            "total_sgk_employer": run.total_sgk_employer,
            "employee_count": run.employee_count,
            "bank_ref": run.bank_ref,
            "sgk_ref": run.sgk_ref,
            "warning_message": run.warning_message,
            "created_by": run.created_by,
        }

    @staticmethod
    def _serialize_payslip(s: Payslip) -> dict[str, Any]:
        return {
            "id": s.id,
            "payroll_run_id": s.payroll_run_id,
            "employee_id": s.employee_id,
            "period": s.period,
            "base_salary": s.base_salary,
            "overtime_pay": s.overtime_pay,
            "bonus": s.bonus,
            "benefit_allowance": s.benefit_allowance,
            "gross_salary": s.gross_salary,
            "sgk_employee": s.sgk_employee,
            "unemployment_employee": s.unemployment_employee,
            "income_tax": s.income_tax,
            "stamp_tax": s.stamp_tax,
            "benefit_deduction": s.benefit_deduction,
            "net_salary": s.net_salary,
            "sgk_employer": s.sgk_employer,
        }


def execute_payroll_job(
    *,
    session_factory: sessionmaker,
    run_id: str,
    job_id: str,
    bonuses: dict[str, float],
    publisher: CoreHrEventPublisher,
    bank_adapter: BankPaymentAdapter,
    sgk_adapter: SgkReportingAdapter,
) -> None:
    """Background worker executing batch payroll calculation, adapters, and event publication."""
    with session_factory() as db:
        run = db.query(PayrollRun).filter(PayrollRun.id == run_id).first()
        job = db.query(AsyncJob).filter(AsyncJob.id == job_id).first()
        if not run or not job:
            return
        run.status = "PROCESSING"
        job.status = "RUNNING"
        job.updated_at = datetime.now(timezone.utc)
        db.commit()

        try:
            active_employees = (
                db.query(Employee)
                .filter(Employee.employment_status == "ACTIVE", Employee.is_anonymized.is_(False))
                .all()
            )
            transfers: list[dict[str, Any]] = []
            total_gross = 0.0
            total_net = 0.0
            total_tax = 0.0
            total_sgk_employer = 0.0
            total_sgk_employee = 0.0

            for emp in active_employees:
                contract = (
                    db.query(EmploymentContract)
                    .filter(EmploymentContract.employee_id == emp.id, EmploymentContract.status == "ACTIVE")
                    .first()
                )
                if not contract:
                    continue

                overtime_hours = sum(
                    r.overtime_hours
                    for r in db.query(AttendanceRecord)
                    .filter(
                        AttendanceRecord.employee_id == emp.id,
                        AttendanceRecord.work_date.startswith(run.period),
                    )
                    .all()
                )
                enrollments = (
                    db.query(EmployeeBenefit)
                    .filter(EmployeeBenefit.employee_id == emp.id, EmployeeBenefit.status == "ACTIVE")
                    .all()
                )
                allowance = 0.0
                deduction = 0.0
                for enr in enrollments:
                    plan = db.query(BenefitPlan).filter(BenefitPlan.id == enr.benefit_plan_id).first()
                    if plan:
                        allowance += plan.monthly_employer_contribution
                        deduction += plan.monthly_employee_deduction

                bonus = float(bonuses.get(emp.id, 0.0))
                calc = calculate_employee_payslip(
                    base_salary=contract.base_salary,
                    overtime_hours=overtime_hours,
                    bonus=bonus,
                    benefit_allowance=allowance,
                    benefit_deduction=deduction,
                )

                slip = Payslip(
                    payroll_run_id=run.id,
                    employee_id=emp.id,
                    period=run.period,
                    base_salary=contract.base_salary,
                    overtime_pay=calc["overtime_pay"],
                    bonus=bonus,
                    benefit_allowance=allowance,
                    gross_salary=calc["gross_salary"],
                    sgk_employee=calc["sgk_employee"],
                    unemployment_employee=calc["unemployment_employee"],
                    income_tax=calc["income_tax"],
                    stamp_tax=calc["stamp_tax"],
                    benefit_deduction=deduction,
                    net_salary=calc["net_salary"],
                    sgk_employer=calc["sgk_employer"],
                )
                db.add(slip)

                total_gross += calc["gross_salary"]
                total_net += calc["net_salary"]
                total_tax += calc["income_tax"] + calc["stamp_tax"]
                total_sgk_employer += calc["sgk_employer"]
                total_sgk_employee += calc["sgk_employee"]
                transfers.append(
                    {
                        "employee_id": emp.id,
                        "iban": decrypt_field(emp.iban_enc) if emp.iban_enc else None,
                        "amount": calc["net_salary"],
                    }
                )

            run.employee_count = len(transfers)
            run.total_gross = round(total_gross, 2)
            run.total_net = round(total_net, 2)
            run.total_tax = round(total_tax, 2)
            run.total_sgk_employer = round(total_sgk_employer, 2)

            warnings: list[str] = []
            # REL-08: Isolate external adapter failures without rolling back computed payroll
            try:
                bank_res = bank_adapter.submit_payroll_disbursement(run.id, run.period, transfers)
                run.bank_ref = bank_res.reference_id
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"Bank adapter error: {exc}")
                log_event(logger, logging.ERROR, "Bank adapter failure isolated", run_id=run.id, error=str(exc))

            try:
                sgk_res = sgk_adapter.submit_statutory_declaration(
                    run.id,
                    run.period,
                    {
                        "employee_count": run.employee_count,
                        "total_sgk_premium": round(total_sgk_employee + total_sgk_employer, 2),
                    },
                )
                run.sgk_ref = sgk_res.reference_id
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"SGK adapter error: {exc}")
                log_event(logger, logging.ERROR, "SGK adapter failure isolated", run_id=run.id, error=str(exc))

            run.warning_message = "; ".join(warnings) if warnings else None
            run.status = "COMPLETED_WITH_ADAPTER_WARNINGS" if warnings else "COMPLETED"
            run.completed_at = datetime.now(timezone.utc)
            job.status = "COMPLETED"
            job.result_json = json.dumps({"run_id": run.id, "status": run.status, "employee_count": run.employee_count})
            job.updated_at = datetime.now(timezone.utc)
            db.commit()

            publisher.publish(
                build_payroll_completed_event(
                    run_id=run.id,
                    period=run.period,
                    employee_count=run.employee_count,
                    total_gross=run.total_gross,
                    total_net=run.total_net,
                    status=run.status,
                )
            )
        except Exception as exc:  # noqa: BLE001
            run.status = "FAILED"
            job.status = "FAILED"
            job.error = str(exc)
            job.updated_at = datetime.now(timezone.utc)
            db.commit()

