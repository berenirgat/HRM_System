"""Domain service for 1.2.1 Employee Information Management (HRIS) & PRI-04/05 DSAR."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from platform_shared.security import Role, decrypt_field, encrypt_field
from services.core_hr.domain.schemas import (
    ContractCreate,
    DocumentCreate,
    EmployeeCreate,
    EmployeeUpdate,
    QualificationCreate,
)
from services.core_hr.events.contracts import (
    build_employee_created_event,
    build_employee_updated_event,
)
from services.core_hr.events.publisher import CoreHrEventPublisher
from services.core_hr.persistence.models import (
    Department,
    Employee,
    EmploymentContract,
    JobHistoryRecord,
    JobPosition,
    LeaveBalance,
    PersonnelDocument,
    Qualification,
)
from services.core_hr.persistence.repositories import CoreHrRepository


class DomainError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _mask_sensitive(value: str | None, keep_last: int = 4) -> str | None:
    if not value:
        return None
    if len(value) <= keep_last:
        return "***"
    return "*" * (len(value) - keep_last) + value[-keep_last:]


class EmployeeDomainService:
    """Encapsulates HRIS lifecycle, encryption, headcount checks, DSAR, and domain events."""

    def __init__(
        self,
        db: Session,
        publisher: CoreHrEventPublisher,
        audit: AuditLogger,
        cache: TTLCache | None = None,
    ) -> None:
        self.db = db
        self.repo = CoreHrRepository(db)
        self.publisher = publisher
        self.audit = audit
        self.cache = cache

    def serialize_employee(self, emp: Employee, *, include_sensitive: bool = False) -> dict[str, Any]:
        dept = self.db.query(Department).filter(Department.id == emp.department_id).first() if emp.department_id else None
        pos = self.db.query(JobPosition).filter(JobPosition.id == emp.position_id).first() if emp.position_id else None
        contract = self.repo.get_active_contract(emp.id)

        national_id_plain = decrypt_field(emp.national_id_enc) if emp.national_id_enc else None
        iban_plain = decrypt_field(emp.iban_enc) if emp.iban_enc else None

        data: dict[str, Any] = {
            "id": emp.id,
            "employee_number": emp.employee_number,
            "first_name": emp.first_name,
            "last_name": emp.last_name,
            "email": emp.email,
            "phone": emp.phone,
            "department_id": emp.department_id,
            "department_name": dept.name if dept else None,
            "position_id": emp.position_id,
            "position_title": pos.title if pos else None,
            "manager_id": emp.manager_id,
            "employment_status": emp.employment_status,
            "work_arrangement": emp.work_arrangement,
            "hire_date": emp.hire_date,
            "processing_purpose": emp.processing_purpose,
            "retention_until": emp.retention_until,
            "is_anonymized": emp.is_anonymized,
        }
        if include_sensitive:
            data["national_id"] = national_id_plain
            data["iban"] = iban_plain
            data["emergency_contact"] = emp.emergency_contact
            data["base_salary"] = contract.base_salary if contract else None
            data["currency"] = contract.currency if contract else None
        else:
            data["national_id_masked"] = _mask_sensitive(national_id_plain, 3)
            data["iban_masked"] = _mask_sensitive(iban_plain, 4)
        return data

    def list_employees(self, *, actor_role: str, actor_emp_id: str | None) -> list[dict[str, Any]]:
        employees = self.db.query(Employee).order_by(Employee.employee_number).all()
        can_see_all_sensitive = actor_role in {Role.HR_ADMIN.value, Role.PAYROLL_ADMIN.value, Role.SYSTEM_ADMIN.value}
        if actor_role == Role.EMPLOYEE.value:
            employees = [e for e in employees if e.id == actor_emp_id]
        elif actor_role == Role.MANAGER.value:
            # Managers see themselves and direct reports (without raw national ID/IBAN/salary of reports)
            employees = [e for e in employees if e.id == actor_emp_id or e.manager_id == actor_emp_id]

        results = []
        for emp in employees:
            include_sensitive = can_see_all_sensitive or (emp.id == actor_emp_id)
            results.append(self.serialize_employee(emp, include_sensitive=include_sensitive))
        return results

    def get_employee_detail(self, employee_id: str, *, actor_role: str, actor_emp_id: str | None) -> dict[str, Any]:
        emp = self.repo.get_employee(employee_id)
        if not emp:
            raise DomainError("Employee not found.", status_code=404)

        is_admin = actor_role in {Role.HR_ADMIN.value, Role.PAYROLL_ADMIN.value, Role.SYSTEM_ADMIN.value}
        is_owner = actor_emp_id == emp.id
        is_manager = actor_role == Role.MANAGER.value and emp.manager_id == actor_emp_id
        if not (is_admin or is_owner or is_manager):
            raise DomainError("Access denied to employee record.", status_code=403)

        include_sensitive = is_admin or is_owner
        profile = self.serialize_employee(emp, include_sensitive=include_sensitive)
        contracts = (
            self.db.query(EmploymentContract)
            .filter(EmploymentContract.employee_id == emp.id)
            .order_by(EmploymentContract.start_date.desc())
            .all()
        )
        history = (
            self.db.query(JobHistoryRecord)
            .filter(JobHistoryRecord.employee_id == emp.id)
            .order_by(JobHistoryRecord.effective_date.desc())
            .all()
        )
        quals = self.db.query(Qualification).filter(Qualification.employee_id == emp.id).all()
        docs = self.db.query(PersonnelDocument).filter(PersonnelDocument.employee_id == emp.id).all()

        profile["contracts"] = (
            [
                {
                    "id": c.id,
                    "contract_type": c.contract_type,
                    "start_date": c.start_date,
                    "end_date": c.end_date,
                    "base_salary": c.base_salary,
                    "currency": c.currency,
                    "weekly_hours": c.weekly_hours,
                    "status": c.status,
                }
                for c in contracts
            ]
            if include_sensitive
            else []
        )
        profile["job_history"] = [
            {
                "id": h.id,
                "department_name": h.department_name,
                "position_title": h.position_title,
                "change_reason": h.change_reason,
                "effective_date": h.effective_date,
            }
            for h in history
        ]
        profile["qualifications"] = [
            {
                "id": q.id,
                "category": q.category,
                "title": q.title,
                "institution": q.institution,
                "obtained_date": q.obtained_date,
                "expiry_date": q.expiry_date,
            }
            for q in quals
        ]
        profile["documents"] = (
            [
                {
                    "id": d.id,
                    "doc_type": d.doc_type,
                    "title": d.title,
                    "storage_ref": d.storage_ref,
                    "uploaded_by": d.uploaded_by,
                }
                for d in docs
            ]
            if include_sensitive
            else []
        )
        return profile

    def create_employee(self, payload: EmployeeCreate, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        if self.db.query(Employee).filter(Employee.email == payload.email).first():
            raise DomainError("Employee email already exists.", status_code=409)

        dept = None
        if payload.department_id:
            dept = self.db.query(Department).filter(Department.id == payload.department_id).first()
            if not dept:
                raise DomainError("Department not found.", status_code=404)

        pos = None
        if payload.position_id:
            pos = self.db.query(JobPosition).filter(JobPosition.id == payload.position_id).first()
            if not pos:
                raise DomainError("Job position not found.", status_code=404)
            if self.repo.count_filled_positions(pos.id) >= pos.headcount_limit:
                raise DomainError("Headcount limit reached for this job position.", status_code=409)

        count = self.db.query(Employee).count()
        emp_num = f"NX-{1001 + count}"
        while self.db.query(Employee).filter(Employee.employee_number == emp_num).first():
            count += 1
            emp_num = f"NX-{1001 + count}"

        emp = Employee(
            employee_number=emp_num,
            first_name=payload.first_name,
            last_name=payload.last_name,
            email=payload.email,
            phone=payload.phone,
            national_id_enc=encrypt_field(payload.national_id) if payload.national_id else None,
            iban_enc=encrypt_field(payload.iban) if payload.iban else None,
            emergency_contact=payload.emergency_contact,
            department_id=payload.department_id,
            position_id=payload.position_id,
            manager_id=payload.manager_id,
            work_arrangement=payload.work_arrangement,
            hire_date=payload.hire_date,
            processing_purpose=payload.processing_purpose,
            retention_until=f"{int(payload.hire_date[:4]) + 10}{payload.hire_date[4:]}",
        )
        self.db.add(emp)
        self.db.flush()

        self.db.add(
            EmploymentContract(
                employee_id=emp.id,
                contract_type=payload.contract_type,
                start_date=payload.hire_date,
                base_salary=payload.base_salary,
                currency=payload.currency,
            )
        )
        self.db.add(
            JobHistoryRecord(
                employee_id=emp.id,
                department_name=dept.name if dept else "Unassigned",
                position_title=pos.title if pos else "Unassigned",
                change_reason="Initial Hire",
                effective_date=payload.hire_date,
            )
        )
        self.db.add(LeaveBalance(employee_id=emp.id, leave_type="ANNUAL", year=2026, total_days=14.0, used_days=0.0))
        self.db.add(LeaveBalance(employee_id=emp.id, leave_type="SICK", year=2026, total_days=10.0, used_days=0.0))
        self.db.commit()
        self.db.refresh(emp)

        if self.cache:
            self.cache.invalidate_prefix("org:")

        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="EMPLOYEE_CREATED",
            resource=f"employee:{emp.id}",
            details={"employee_number": emp.employee_number, "department_id": emp.department_id},
        )
        self.publisher.publish(
            build_employee_created_event(
                employee_id=emp.id,
                employee_number=emp.employee_number,
                department_id=emp.department_id,
                position_id=emp.position_id,
                work_arrangement=emp.work_arrangement,
                hire_date=emp.hire_date,
            )
        )
        return self.serialize_employee(emp, include_sensitive=True)

    def update_employee(
        self,
        employee_id: str,
        payload: EmployeeUpdate,
        *,
        actor_id: str,
        actor_role: str,
    ) -> dict[str, Any]:
        emp = self.repo.get_employee(employee_id)
        if not emp:
            raise DomainError("Employee not found.", status_code=404)

        position_changed = False
        if payload.position_id and payload.position_id != emp.position_id:
            pos = self.db.query(JobPosition).filter(JobPosition.id == payload.position_id).first()
            if not pos:
                raise DomainError("Job position not found.", status_code=404)
            if self.repo.count_filled_positions(pos.id) >= pos.headcount_limit:
                raise DomainError("Headcount limit reached for target position.", status_code=409)
            emp.position_id = payload.position_id
            position_changed = True

        if payload.department_id and payload.department_id != emp.department_id:
            dept = self.db.query(Department).filter(Department.id == payload.department_id).first()
            if not dept:
                raise DomainError("Department not found.", status_code=404)
            emp.department_id = payload.department_id
            position_changed = True

        if payload.phone is not None:
            emp.phone = payload.phone
        if payload.emergency_contact is not None:
            emp.emergency_contact = payload.emergency_contact
        if payload.manager_id is not None:
            emp.manager_id = payload.manager_id
        if payload.employment_status is not None:
            emp.employment_status = payload.employment_status
        if payload.work_arrangement is not None:
            emp.work_arrangement = payload.work_arrangement
        if payload.iban is not None:
            emp.iban_enc = encrypt_field(payload.iban)
        emp.updated_at = datetime.now(timezone.utc)

        if position_changed:
            dept = self.db.query(Department).filter(Department.id == emp.department_id).first() if emp.department_id else None
            pos = self.db.query(JobPosition).filter(JobPosition.id == emp.position_id).first() if emp.position_id else None
            self.db.add(
                JobHistoryRecord(
                    employee_id=emp.id,
                    department_name=dept.name if dept else "Unassigned",
                    position_title=pos.title if pos else "Unassigned",
                    change_reason=payload.change_reason,
                    effective_date=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                )
            )

        self.db.commit()
        self.db.refresh(emp)

        if self.cache:
            self.cache.invalidate_prefix("org:")

        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="EMPLOYEE_UPDATED",
            resource=f"employee:{emp.id}",
        )
        self.publisher.publish(
            build_employee_updated_event(
                employee_id=emp.id,
                department_id=emp.department_id,
                position_id=emp.position_id,
                employment_status=emp.employment_status,
                work_arrangement=emp.work_arrangement,
            )
        )
        return self.serialize_employee(emp, include_sensitive=True)

    def add_contract(self, employee_id: str, payload: ContractCreate, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        emp = self.repo.get_employee(employee_id)
        if not emp:
            raise DomainError("Employee not found.", status_code=404)
        for active in (
            self.db.query(EmploymentContract)
            .filter(EmploymentContract.employee_id == employee_id, EmploymentContract.status == "ACTIVE")
            .all()
        ):
            active.status = "EXPIRED"
        contract = EmploymentContract(
            employee_id=employee_id,
            contract_type=payload.contract_type,
            start_date=payload.start_date,
            end_date=payload.end_date,
            base_salary=payload.base_salary,
            currency=payload.currency,
            weekly_hours=payload.weekly_hours,
            status="ACTIVE",
        )
        self.db.add(contract)
        self.db.commit()
        self.db.refresh(contract)
        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="CONTRACT_CREATED",
            resource=f"employee:{employee_id}",
            details={"contract_id": contract.id, "contract_type": contract.contract_type},
        )
        return {
            "id": contract.id,
            "employee_id": contract.employee_id,
            "contract_type": contract.contract_type,
            "start_date": contract.start_date,
            "base_salary": contract.base_salary,
            "currency": contract.currency,
            "status": contract.status,
        }

    def add_qualification(self, employee_id: str, payload: QualificationCreate) -> dict[str, Any]:
        if not self.repo.get_employee(employee_id):
            raise DomainError("Employee not found.", status_code=404)
        qual = Qualification(
            employee_id=employee_id,
            category=payload.category,
            title=payload.title,
            institution=payload.institution,
            obtained_date=payload.obtained_date,
            expiry_date=payload.expiry_date,
        )
        self.db.add(qual)
        self.db.commit()
        self.db.refresh(qual)
        return {
            "id": qual.id,
            "employee_id": qual.employee_id,
            "category": qual.category,
            "title": qual.title,
            "institution": qual.institution,
        }

    def add_document(self, employee_id: str, payload: DocumentCreate, *, uploaded_by: str) -> dict[str, Any]:
        if not self.repo.get_employee(employee_id):
            raise DomainError("Employee not found.", status_code=404)
        doc = PersonnelDocument(
            employee_id=employee_id,
            doc_type=payload.doc_type,
            title=payload.title,
            storage_ref=payload.storage_ref,
            uploaded_by=uploaded_by,
        )
        self.db.add(doc)
        self.db.commit()
        self.db.refresh(doc)
        return {
            "id": doc.id,
            "employee_id": doc.employee_id,
            "doc_type": doc.doc_type,
            "title": doc.title,
            "storage_ref": doc.storage_ref,
        }

    def export_dsar(self, employee_id: str, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        """PRI-04/05: Data Subject Access Request export."""
        detail = self.get_employee_detail(employee_id, actor_role=Role.HR_ADMIN.value, actor_emp_id=employee_id)
        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="DSAR_DATA_EXPORTED",
            resource=f"employee:{employee_id}",
        )
        return {
            "dsar_exported_at": datetime.now(timezone.utc).isoformat(),
            "legal_basis": detail["processing_purpose"],
            "retention_until": detail["retention_until"],
            "personal_data": detail,
        }

    def anonymize_employee(self, employee_id: str, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        """PRI-04/05: Erasure/anonymization while retaining statutory payroll ledger IDs."""
        emp = self.repo.get_employee(employee_id)
        if not emp:
            raise DomainError("Employee not found.", status_code=404)
        emp.first_name = "ANONYMIZED"
        emp.last_name = emp.employee_number
        emp.email = f"anonymized+{emp.id}@redacted.local"
        emp.phone = None
        emp.national_id_enc = None
        emp.iban_enc = None
        emp.emergency_contact = None
        emp.employment_status = "ANONYMIZED"
        emp.is_anonymized = True
        emp.updated_at = datetime.now(timezone.utc)
        self.db.commit()

        if self.cache:
            self.cache.invalidate_prefix("org:")

        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="EMPLOYEE_ANONYMIZED_DSAR",
            resource=f"employee:{employee_id}",
            details={"statutory_retention_note": "Payroll & tax ledger entries preserved under statutory law."},
        )
        return {"employee_id": emp.id, "is_anonymized": True, "employment_status": emp.employment_status}

