"""Repository classes and synthetic prototype seeding for Core HR Service."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session, sessionmaker

from platform_shared.security import encrypt_field
from services.core_hr.persistence.models import (
    AttendanceRecord,
    BenefitPlan,
    Department,
    Employee,
    EmployeeBenefit,
    EmploymentContract,
    JobHistoryRecord,
    JobPosition,
    LeaveBalance,
    LeaveRequest,
    PersonnelDocument,
    Qualification,
)


class CoreHrRepository:
    """Data access helpers isolated to Core HR's own database."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def count_filled_positions(self, position_id: str) -> int:
        return (
            self.db.query(Employee)
            .filter(Employee.position_id == position_id, Employee.employment_status == "ACTIVE")
            .count()
        )

    def get_employee(self, employee_id: str) -> Employee | None:
        return self.db.query(Employee).filter(Employee.id == employee_id).first()

    def get_active_contract(self, employee_id: str) -> EmploymentContract | None:
        return (
            self.db.query(EmploymentContract)
            .filter(EmploymentContract.employee_id == employee_id, EmploymentContract.status == "ACTIVE")
            .first()
        )

    def get_leave_balance(self, employee_id: str, leave_type: str, year: int = 2026) -> LeaveBalance | None:
        return (
            self.db.query(LeaveBalance)
            .filter(
                LeaveBalance.employee_id == employee_id,
                LeaveBalance.leave_type == leave_type,
                LeaveBalance.year == year,
            )
            .first()
        )


def seed_core_hr_data(session_factory: sessionmaker) -> None:
    """Populate synthetic enterprise HR data if Core HR DB is empty (Table 3)."""
    with session_factory() as db:
        if db.query(Department).first():
            return

        # Departments (3-level hierarchy)
        dept_exec = Department(id="dept-exec", code="EXEC", name="Executive & Operations", cost_center="CC-001")
        dept_hr = Department(
            id="dept-hr",
            code="HR",
            name="Human Resources",
            parent_department_id="dept-exec",
            cost_center="CC-100",
            manager_employee_id="emp-001",
        )
        dept_eng = Department(
            id="dept-eng",
            code="ENG",
            name="Software Engineering",
            parent_department_id="dept-exec",
            cost_center="CC-200",
            manager_employee_id="emp-003",
        )
        dept_fin = Department(
            id="dept-fin",
            code="FIN",
            name="Finance & Payroll",
            parent_department_id="dept-exec",
            cost_center="CC-300",
            manager_employee_id="emp-002",
        )
        db.add_all([dept_exec, dept_hr, dept_eng, dept_fin])
        db.flush()

        # Job Positions with headcount limits
        pos_hr_dir = JobPosition(id="pos-hr-dir", code="HR-DIR", title="HR Operations Director", department_id="dept-hr", grade="L6", headcount_limit=2)
        pos_pay_lead = JobPosition(id="pos-pay-lead", code="FIN-PAY", title="Payroll & Benefits Lead", department_id="dept-fin", grade="L5", headcount_limit=2)
        pos_eng_mgr = JobPosition(id="pos-eng-mgr", code="ENG-MGR", title="Engineering Manager", department_id="dept-eng", grade="L6", headcount_limit=2)
        pos_swe = JobPosition(id="pos-swe", code="ENG-SWE", title="Senior Software Engineer", department_id="dept-eng", grade="L4", headcount_limit=5)
        pos_jr_swe = JobPosition(id="pos-jr-swe", code="ENG-JR", title="Software Engineer", department_id="dept-eng", grade="L3", headcount_limit=4)
        db.add_all([pos_hr_dir, pos_pay_lead, pos_eng_mgr, pos_swe, pos_jr_swe])
        db.flush()

        # Employees (linked to Identity accounts emp-001 .. emp-005)
        employees = [
            Employee(
                id="emp-001",
                employee_number="NX-1001",
                first_name="Selin",
                last_name="Aydin",
                email="hr.admin@nexushrm.local",
                phone="+90-532-111-0001",
                national_id_enc=encrypt_field("11111111110"),
                iban_enc=encrypt_field("TR330006100519786457841326"),
                emergency_contact="Kemal Aydin (+90-532-000-0001)",
                department_id="dept-hr",
                position_id="pos-hr-dir",
                employment_status="ACTIVE",
                work_arrangement="HYBRID",
                hire_date="2022-03-01",
                retention_until="2036-03-01",
            ),
            Employee(
                id="emp-002",
                employee_number="NX-1002",
                first_name="Deniz",
                last_name="Arslan",
                email="payroll@nexushrm.local",
                phone="+90-532-111-0002",
                national_id_enc=encrypt_field("22222222220"),
                iban_enc=encrypt_field("TR120006200019786457841999"),
                emergency_contact="Ece Arslan (+90-532-000-0002)",
                department_id="dept-fin",
                position_id="pos-pay-lead",
                manager_id="emp-001",
                employment_status="ACTIVE",
                work_arrangement="ONSITE",
                hire_date="2023-01-15",
                retention_until="2036-01-15",
            ),
            Employee(
                id="emp-003",
                employee_number="NX-1003",
                first_name="Ali",
                last_name="Yilmaz",
                email="ali.yilmaz@nexushrm.local",
                phone="+90-532-111-0003",
                national_id_enc=encrypt_field("33333333330"),
                iban_enc=encrypt_field("TR450006400000112345678901"),
                emergency_contact="Zeynep Yilmaz (+90-532-000-0003)",
                department_id="dept-eng",
                position_id="pos-eng-mgr",
                manager_id="emp-001",
                employment_status="ACTIVE",
                work_arrangement="HYBRID",
                hire_date="2021-09-01",
                retention_until="2036-09-01",
            ),
            Employee(
                id="emp-004",
                employee_number="NX-1004",
                first_name="Ayse",
                last_name="Demir",
                email="ayse.demir@nexushrm.local",
                phone="+90-532-111-0004",
                national_id_enc=encrypt_field("44444444440"),
                iban_enc=encrypt_field("TR780001000234567890123456"),
                emergency_contact="Murat Demir (+90-532-000-0004)",
                department_id="dept-eng",
                position_id="pos-swe",
                manager_id="emp-003",
                employment_status="ACTIVE",
                work_arrangement="REMOTE",
                hire_date="2024-02-01",
                retention_until="2036-02-01",
            ),
            Employee(
                id="emp-005",
                employee_number="NX-1005",
                first_name="Mehmet",
                last_name="Kaya",
                email="mehmet.kaya@nexushrm.local",
                phone="+90-532-111-0005",
                national_id_enc=encrypt_field("55555555550"),
                iban_enc=encrypt_field("TR910004600519888877776666"),
                emergency_contact="Fatma Kaya (+90-532-000-0005)",
                department_id="dept-eng",
                position_id="pos-jr-swe",
                manager_id="emp-003",
                employment_status="ACTIVE",
                work_arrangement="FLEX_HOURS",
                hire_date="2025-06-15",
                retention_until="2036-06-15",
            ),
        ]
        db.add_all(employees)
        db.flush()

        # Employment Contracts
        salaries = {
            "emp-001": 115000.0,
            "emp-002": 98000.0,
            "emp-003": 125000.0,
            "emp-004": 88000.0,
            "emp-005": 62000.0,
        }
        for emp in employees:
            db.add(
                EmploymentContract(
                    employee_id=emp.id,
                    contract_type="FULL_TIME",
                    start_date=emp.hire_date,
                    base_salary=salaries[emp.id],
                    currency="TRY",
                    weekly_hours=40.0,
                    status="ACTIVE",
                )
            )
            db.add(
                JobHistoryRecord(
                    employee_id=emp.id,
                    department_name="Human Resources" if emp.department_id == "dept-hr" else ("Finance & Payroll" if emp.department_id == "dept-fin" else "Software Engineering"),
                    position_title="Initial Appointment",
                    change_reason="Initial Hire",
                    effective_date=emp.hire_date,
                )
            )
            db.add(LeaveBalance(employee_id=emp.id, leave_type="ANNUAL", year=2026, total_days=20.0, used_days=2.0))
            db.add(LeaveBalance(employee_id=emp.id, leave_type="SICK", year=2026, total_days=10.0, used_days=0.0))

        # Qualifications & Documents
        db.add_all(
            [
                Qualification(employee_id="emp-004", category="DEGREE", title="B.S. Computer Engineering", institution="Bilkent University", obtained_date="2022-06-20"),
                Qualification(employee_id="emp-004", category="CERTIFICATION", title="AWS Solutions Architect", institution="Amazon Web Services", obtained_date="2025-01-10", expiry_date="2028-01-10"),
                Qualification(employee_id="emp-003", category="DEGREE", title="M.S. Software Architecture", institution="METU", obtained_date="2019-06-15"),
                PersonnelDocument(employee_id="emp-004", doc_type="CONTRACT", title="Signed Employment Contract 2024", storage_ref="docs/emp-004/contract_2024.pdf", uploaded_by="hr.admin"),
                PersonnelDocument(employee_id="emp-004", doc_type="DIPLOMA", title="University Diploma", storage_ref="docs/emp-004/diploma.pdf", uploaded_by="emp.ayse"),
            ]
        )

        # Sample Attendance & Leave Request
        db.add_all(
            [
                AttendanceRecord(employee_id="emp-004", work_date="2026-12-04", clock_in="2026-12-04T09:00:00", clock_out="2026-12-04T19:00:00", hours_worked=10.0, overtime_hours=2.0, work_mode="REMOTE", status="COMPLETED"),
                AttendanceRecord(employee_id="emp-005", work_date="2026-12-04", clock_in="2026-12-04T09:30:00", clock_out="2026-12-04T17:30:00", hours_worked=8.0, overtime_hours=0.0, work_mode="FLEX_HOURS", status="COMPLETED"),
                LeaveRequest(
                    id="lr-demo-001",
                    employee_id="emp-005",
                    leave_type="ANNUAL",
                    start_date="2026-12-21",
                    end_date="2026-12-23",
                    days_requested=3.0,
                    reason="Year-end family trip",
                    status="PENDING",
                    created_at=datetime.now(timezone.utc),
                ),
            ]
        )

        # Benefit Plans & Enrollments
        meal = BenefitPlan(id="ben-meal", code="MEAL-CARD", name="Monthly Meal Card", category="MEAL", monthly_employer_contribution=4500.0, monthly_employee_deduction=0.0)
        health = BenefitPlan(id="ben-health", code="PRIV-HEALTH", name="Private Health Insurance", category="HEALTH", monthly_employer_contribution=3200.0, monthly_employee_deduction=500.0)
        pension = BenefitPlan(id="ben-pension", code="BES-PLUS", name="Employer Match Pension", category="PENSION", monthly_employer_contribution=2000.0, monthly_employee_deduction=1500.0)
        db.add_all([meal, health, pension])
        db.flush()

        for emp in employees:
            db.add(EmployeeBenefit(employee_id=emp.id, benefit_plan_id="ben-meal"))
            db.add(EmployeeBenefit(employee_id=emp.id, benefit_plan_id="ben-health"))

        db.commit()

