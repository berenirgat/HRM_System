"""Domain service for 1.2.2 Organization & Position Management (with PER-06 caching)."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from services.core_hr.domain.employee_service import DomainError
from services.core_hr.domain.schemas import DepartmentCreate, JobPositionCreate
from services.core_hr.persistence.models import Department, Employee, JobPosition
from services.core_hr.persistence.repositories import CoreHrRepository


class OrganizationDomainService:
    def __init__(self, db: Session, cache: TTLCache, audit: AuditLogger) -> None:
        self.db = db
        self.repo = CoreHrRepository(db)
        self.cache = cache
        self.audit = audit

    def list_departments(self) -> list[dict[str, Any]]:
        cached = self.cache.get("org:departments")
        if cached is not None:
            return cached
        depts = self.db.query(Department).order_by(Department.code).all()
        result = [
            {
                "id": d.id,
                "code": d.code,
                "name": d.name,
                "parent_department_id": d.parent_department_id,
                "cost_center": d.cost_center,
                "manager_employee_id": d.manager_employee_id,
                "headcount": self.db.query(Employee)
                .filter(Employee.department_id == d.id, Employee.employment_status == "ACTIVE")
                .count(),
            }
            for d in depts
        ]
        self.cache.set("org:departments", result)
        return result

    def create_department(self, payload: DepartmentCreate, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        if self.db.query(Department).filter(Department.code == payload.code).first():
            raise DomainError("Department code already exists.", status_code=409)
        if payload.parent_department_id:
            if not self.db.query(Department).filter(Department.id == payload.parent_department_id).first():
                raise DomainError("Parent department not found.", status_code=404)
        dept = Department(
            code=payload.code,
            name=payload.name,
            parent_department_id=payload.parent_department_id,
            cost_center=payload.cost_center,
            manager_employee_id=payload.manager_employee_id,
        )
        self.db.add(dept)
        self.db.commit()
        self.db.refresh(dept)
        self.cache.invalidate_prefix("org:")
        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="DEPARTMENT_CREATED",
            resource=f"department:{dept.code}",
        )
        return {
            "id": dept.id,
            "code": dept.code,
            "name": dept.name,
            "parent_department_id": dept.parent_department_id,
            "cost_center": dept.cost_center,
            "manager_employee_id": dept.manager_employee_id,
            "headcount": 0,
        }

    def list_positions(self) -> list[dict[str, Any]]:
        cached = self.cache.get("org:positions")
        if cached is not None:
            return cached
        positions = self.db.query(JobPosition).order_by(JobPosition.code).all()
        result = []
        for p in positions:
            filled = self.repo.count_filled_positions(p.id)
            result.append(
                {
                    "id": p.id,
                    "code": p.code,
                    "title": p.title,
                    "department_id": p.department_id,
                    "department_name": p.department.name if p.department else None,
                    "grade": p.grade,
                    "headcount_limit": p.headcount_limit,
                    "filled_count": filled,
                    "open_slots": max(0, p.headcount_limit - filled),
                    "is_active": p.is_active,
                }
            )
        self.cache.set("org:positions", result)
        return result

    def create_position(self, payload: JobPositionCreate, *, actor_id: str, actor_role: str) -> dict[str, Any]:
        if self.db.query(JobPosition).filter(JobPosition.code == payload.code).first():
            raise DomainError("Position code already exists.", status_code=409)
        dept = self.db.query(Department).filter(Department.id == payload.department_id).first()
        if not dept:
            raise DomainError("Department not found.", status_code=404)
        pos = JobPosition(
            code=payload.code,
            title=payload.title,
            department_id=payload.department_id,
            grade=payload.grade,
            headcount_limit=payload.headcount_limit,
        )
        self.db.add(pos)
        self.db.commit()
        self.db.refresh(pos)
        self.cache.invalidate_prefix("org:")
        self.audit.record(
            actor_id=actor_id,
            actor_role=actor_role,
            service="core-hr-service",
            action="POSITION_CREATED",
            resource=f"position:{pos.code}",
        )
        return {
            "id": pos.id,
            "code": pos.code,
            "title": pos.title,
            "department_id": pos.department_id,
            "department_name": dept.name,
            "grade": pos.grade,
            "headcount_limit": pos.headcount_limit,
            "filled_count": 0,
            "open_slots": pos.headcount_limit,
        }

    def get_org_tree(self) -> list[dict[str, Any]]:
        cached = self.cache.get("org:tree")
        if cached is not None:
            return cached
        depts = self.list_departments()
        positions = self.list_positions()
        nodes = {
            d["id"]: {
                **d,
                "positions": [p for p in positions if p["department_id"] == d["id"]],
                "children": [],
            }
            for d in depts
        }
        roots: list[dict[str, Any]] = []
        for node in nodes.values():
            parent_id = node["parent_department_id"]
            if parent_id and parent_id in nodes:
                nodes[parent_id]["children"].append(node)
            else:
                roots.append(node)
        self.cache.set("org:tree", roots)
        return roots

