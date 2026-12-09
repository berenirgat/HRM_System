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
