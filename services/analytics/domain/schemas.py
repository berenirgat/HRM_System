"""Request bodies for the Analytics API."""

from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class ForecastRequest(BaseModel):
    """Business objectives for a workforce forecast; any assumption left empty is measured from history."""

    horizon_months: int = Field(12, ge=3, le=24)
    department_id: Optional[str] = None
    as_of: Optional[date] = None
    revenue_growth_pct: Optional[float] = Field(None, ge=-50, le=200, description="Planned yearly revenue growth.")
    productivity_gain_pct: Optional[float] = Field(None, ge=-50, le=100, description="Yearly growth of revenue per employee.")
    salary_increase_pct: Optional[float] = Field(None, ge=0, le=200, description="Yearly salary review applied every January.")
    annual_attrition_pct: Optional[float] = Field(None, ge=0, le=90, description="Expected yearly turnover.")

    def overrides(self) -> dict[str, Optional[float]]:
        return {
            "revenue_growth_pct": self.revenue_growth_pct,
            "productivity_gain_pct": self.productivity_gain_pct,
            "salary_increase_pct": self.salary_increase_pct,
            "annual_attrition_pct": self.annual_attrition_pct,
        }


class WorkforcePlanCreate(ForecastRequest):
    name: str = Field(..., min_length=1, max_length=120)


# --------------------------------------------------------------------------- 3.2.5 scenario analysis
class WorkforceChangeIn(BaseModel):
    """Reduce (negative) or grow (positive) a department in one month."""

    department_id: str
    change: int = Field(..., ge=-500, le=500)
    month: int = Field(1, ge=1, le=24)
    severance_months: Optional[float] = Field(None, ge=0, le=36, description="Override the estimated severance + notice pay, in months of gross pay.")


class RecruitmentPlanIn(BaseModel):
    department_id: str
    mode: str = Field("FIXED", regex="^(FIXED|MEET_DEMAND)$", description="FIXED pace (0 = hiring freeze) or hire whatever closes the gap to demand.")
    monthly_hires: float = Field(0.0, ge=0, le=100)
    time_to_fill_months: int = Field(2, ge=0, le=12)
    cost_per_hire: Optional[float] = Field(None, ge=0)


class RestructuringIn(BaseModel):
    """Move people and their work from one department to another; optionally remove duplicate positions."""

    from_department_id: str
    to_department_id: str
    employees: Optional[int] = Field(None, ge=1, le=1000, description="Leave empty to merge the whole department.")
    month: int = Field(1, ge=1, le=24)
    eliminated_positions: int = Field(0, ge=0, le=200)
    productivity_loss_pct: float = Field(15.0, ge=0, le=100)


class CompensationChangeIn(BaseModel):
    department_id: Optional[str] = None
    raise_pct: float = Field(..., ge=-30, le=100)
    month: int = Field(1, ge=1, le=24)


class PayEquityIn(BaseModel):
    """Raise everyone paid below `target_pct` of their department median up to it."""

    target_pct: float = Field(90.0, ge=50, le=100)
    department_id: Optional[str] = None


class ScenarioRequest(BaseModel):
    horizon_months: int = Field(12, ge=3, le=24)
    revenue_growth_pct: Optional[float] = Field(None, ge=-50, le=200)
    productivity_gain_pct: Optional[float] = Field(None, ge=-50, le=100)
    workforce_changes: list[WorkforceChangeIn] = Field(default_factory=list, max_items=20)
    recruitment_plans: list[RecruitmentPlanIn] = Field(default_factory=list, max_items=20)
    restructurings: list[RestructuringIn] = Field(default_factory=list, max_items=10)
    compensation_changes: list[CompensationChangeIn] = Field(default_factory=list, max_items=10)
    pay_equity: Optional[PayEquityIn] = None


class ScenarioCreate(ScenarioRequest):
    name: str = Field(..., min_length=1, max_length=120)
    description: Optional[str] = Field(None, max_length=500)
