"""Employee Retention & Attrition Prediction (3.2.3).

Scores every current employee's probability of leaving voluntarily in the next 6 months, explains each score
with its strongest factors and turns those factors into retention actions.

Safeguards (PRI-02/03, human oversight):
- Individual scores are profiling, so only HR sees them, every view is audited, and the store holds no names.
- Managers see their team only in aggregate (expected leavers, risk-level counts, main drivers), and only
  when the team is at least the privacy threshold.
- Scores support a conversation; they never trigger an action by themselves.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from datetime import date
from statistics import mean
from typing import Any

from sqlalchemy.orm import Session

from platform_shared.audit import AuditLogger
from platform_shared.cache import TTLCache
from platform_shared.logging_utils import get_logger, log_event
from services.analytics.domain import attrition_features as af
from services.analytics.domain.access import resolve_scope
from services.analytics.domain.errors import DomainError
from services.analytics.domain.forecasting import closed_history_periods
from services.analytics.domain.kpis import is_active
from services.analytics.domain.principal import Principal
from services.analytics.domain.store import load_scope
from services.analytics.persistence.models import AttritionModelRecord, DepartmentDim


def _model_module():
    """scikit-learn is imported on first use only: the rest of the service starts without loading it, and a
    broken ML installation can only affect 3.2.3 (fault isolation)."""
    from services.analytics.domain import attrition_model

    return attrition_model


logger = get_logger("analytics-attrition")
CACHE_PREFIX = "analytics:attrition:"
HIGH_MULTIPLE, MEDIUM_MULTIPLE = 2.5, 1.5  # risk levels as multiples of the historical exit rate
TOP_FACTORS = 3
MIN_FACTOR_IMPACT = 0.25  # log-odds; weaker effects are not presented as reasons
DISCLAIMER = (
    "Decision support only: a score estimates likelihood from historical patterns, it is not a judgement about a "
    "person. Use it to start a conversation; never take an employment decision on the score alone."
)

FACTOR_TEXT = {
    "tenure_months": lambda v, n: f"Tenure of {v:.0f} month{'' if round(v) == 1 else 's'}",
    "log_tenure": None,  # folded into tenure_months
    "first_year": None,  # folded into tenure_months
    "salary_ratio": lambda v, n: f"Pay at {v:.0%} of the department median",
    "last_rating": lambda v, n: f"Latest performance rating {v:.1f}",
    "rating_change": lambda v, n: f"Rating changed {v:+.1f} since the previous review",
    "has_rating": lambda v, n: "No performance review yet" if not v else "Has a performance review",
    "dept_overtime_share": lambda v, n: f"Team overtime at {v:.1f}% of hours",
    "dept_absence_rate": lambda v, n: f"Team absence at {v:.1f}%",
    "department_id": lambda v, n: f"Department: {n.get(v, v)}",
    "work_arrangement": lambda v, n: f"Work arrangement: {str(v).replace('_', ' ').lower()}",
}
TENURE_GROUP = {"tenure_months", "log_tenure", "first_year"}
# A reason is only shown when the value points the way HR would read as risky.
# The model's weights are statistical; this guard stops a correlated weight from
# producing a contradictory explanation such as "rating went up" as a risk reason.
RISKY_SIDE = {
    "tenure_months": lambda v: v < 24,
    "salary_ratio": lambda v: v < 1.0,
    "last_rating": lambda v: v < 3.0,
    "rating_change": lambda v: v < 0,
    "has_rating": lambda v: not v,
}
ACTIONS = {
    "tenure_months": "Early-tenure risk: hold a 30/60/90-day check-in and pair the employee with a mentor.",
    "salary_ratio": "Pay below peers: review compensation against the department band in the next cycle.",
    "last_rating": "Performance concerns: agree a development plan and clear goals with the manager.",
    "has_rating": "No review yet: schedule a first performance conversation to set expectations.",
    "rating_change": "Falling rating: hold a stay interview to understand what changed.",
    "dept_overtime_share": "Heavy workload in the team: review overtime and staffing.",
    "dept_absence_rate": "High team absence: check workload and wellbeing.",
    "department_id": "Team-level pattern: discuss career paths and internal mobility options.",
    "work_arrangement": "Discuss whether the current work arrangement still fits.",
}


class AttritionService:
    def __init__(self, db: Session, cache: TTLCache, audit: AuditLogger, min_group_size: int) -> None:
        self.db = db
        self.cache = cache
        self.audit = audit
        self.min_group_size = min_group_size

    # ------------------------------------------------------------------ model lifecycle
    def train(self, trained_by: str, actor_role: str = "SYSTEM") -> AttritionModelRecord:
        today = date.today()
        data = load_scope(self.db, None)
        ctx = af.build_context(data.facts, data.ratings, data.attendance, data.payroll or [])
        rows = af.training_rows(data.facts, ctx, af.snapshot_days(closed_history_periods(today)), today)
        am = _model_module()
        result = am.train(rows)
        self.db.query(AttritionModelRecord).filter(AttritionModelRecord.is_active.is_(True)).update({"is_active": False})
        record = AttritionModelRecord(
            trained_by=trained_by,
            algorithm=am.DEPLOYED_ALGORITHM,
            horizon_months=af.HORIZON_MONTHS,
            training_rows=result.rows,
            positives=result.positives,
            base_rate=result.base_rate,
            metrics_json=json.dumps(result.metrics),
            coefficients_json=json.dumps(result.coefficients),
            model_blob=am.dumps(result.pipeline),
            is_active=True,
        )
        self.db.add(record)
        self.db.commit()
        self.cache.invalidate_prefix(CACHE_PREFIX)
        self.audit.record(
            actor_id=trained_by,
            actor_role=actor_role,
            service="analytics-service",
            action="ATTRITION_MODEL_TRAINED",
            resource=f"attrition_model:{record.id}",
            details={"rows": result.rows, "positives": result.positives, "test_auc": result.metrics["benchmark"][am.DEPLOYED_ALGORITHM]["roc_auc"]},
        )
        log_event(logger, logging.INFO, "Attrition model trained", model_id=record.id, rows=result.rows)
        return record

    def _active(self) -> AttritionModelRecord:
        record = self.db.query(AttritionModelRecord).filter(AttritionModelRecord.is_active.is_(True)).first()
        if record is None:  # first use: train on the history already in the store
            record = self.train("analytics-service")
        return record

    def model_card(self) -> dict[str, Any]:
        r = self._active()
        coefs = json.loads(r.coefficients_json)
        return {
            "model_id": r.id,
            "algorithm": r.algorithm,
            "trained_at": r.trained_at.isoformat(),
            "trained_by": r.trained_by,
            "target": f"Voluntary exit within {r.horizon_months} months",
            "training_rows": r.training_rows,
            "training_exits": r.positives,
            "historical_exit_rate": round(r.base_rate, 4),
            "risk_levels": {
                "high": f"probability >= {HIGH_MULTIPLE} x historical rate ({r.base_rate * HIGH_MULTIPLE:.1%})",
                "medium": f"probability >= {MEDIUM_MULTIPLE} x historical rate ({r.base_rate * MEDIUM_MULTIPLE:.1%})",
            },
            "features": list(af.NUMERIC_FEATURES) + list(af.CATEGORICAL_FEATURES),
            "excluded_data": "No names, age, gender, nationality or other protected attributes are stored or used.",
            "weights": sorted(coefs, key=lambda c: -abs(c["weight"])),
            **json.loads(r.metrics_json),
            "disclaimer": DISCLAIMER,
        }

    # ------------------------------------------------------------------ scoring
    def predict(self, features: list[dict[str, Any]]) -> list[float]:
        """Probabilities of the active model for hand-built feature rows (used by 3.2.5 what-if scenarios)."""
        if not features:
            return []
        am = _model_module()
        pipeline = am.loads(self._active().model_blob)
        return [float(p) for p in pipeline.predict_proba(am.to_matrix(features))[:, 1]]

    def _scores(self, as_of: date) -> tuple[AttritionModelRecord, list[dict[str, Any]]]:
        record = self._active()
        key = f"{CACHE_PREFIX}{record.id}|{as_of.isoformat()}"
        cached = self.cache.get(key)
        if cached is not None:
            return record, cached
        am = _model_module()
        try:
            pipeline = am.loads(record.model_blob)
        except Exception:  # noqa: BLE001 - e.g. stored with another scikit-learn version: retrain
            record = self.train("analytics-service")
            pipeline = am.loads(record.model_blob)
        data = load_scope(self.db, None)
        ctx = af.build_context(data.facts, data.ratings, data.attendance, data.payroll or [])
        active = [f for f in data.facts if is_active(f, as_of)]
        medians = af.department_medians(data.facts, as_of, ctx, as_of)
        features = [af.features_at(f, as_of, ctx, medians, as_of) for f in active]
        if not features:
            return record, []
        probabilities = pipeline.predict_proba(am.to_matrix(features))[:, 1]
        effects = am.contributions(pipeline, features)
        scores = []
        for fact, feats, p, effect in zip(active, features, probabilities, effects):
            grouped: dict[str, float] = defaultdict(float)
            for name, value in effect.items():
                grouped["tenure_months" if name in TENURE_GROUP else name] += value
            scores.append({
                "employee_id": fact.employee_id,
                "department_id": feats["department_id"],
                "source": fact.source,
                "probability": round(float(p), 4),
                "risk_level": self._level(float(p), record.base_rate),
                "features": feats,
                "effects": dict(grouped),
            })
        scores.sort(key=lambda s: -s["probability"])
        self.cache.set(key, scores)
        return record, scores

    @staticmethod
    def _level(p: float, base_rate: float) -> str:
        if p >= base_rate * HIGH_MULTIPLE:
            return "HIGH"
        if p >= base_rate * MEDIUM_MULTIPLE:
            return "MEDIUM"
        return "LOW"

    def _factors(self, score: dict[str, Any], names: dict[str, str]) -> list[dict[str, Any]]:
        features = score["features"]
        raising = sorted(
            (
                (n, v)
                for n, v in score["effects"].items()
                if v >= MIN_FACTOR_IMPACT and RISKY_SIDE.get(n, lambda _: True)(features[n])
            ),
            key=lambda kv: -kv[1],
        )[:TOP_FACTORS]
        return [
            {"factor": n, "description": FACTOR_TEXT[n](score["features"][n], names), "impact": round(v, 3)}
            for n, v in raising
        ]

    # ------------------------------------------------------------------ API views
    def risk_list(
        self, principal: Principal, *, department_id: str | None, risk_level: str | None, limit: int, as_of: date | None
    ) -> dict[str, Any]:
        as_of = as_of or date.today()
        record, scores = self._scores(as_of)
        names = {d.id: d.name for d in self.db.query(DepartmentDim)}
        selected = [
            s for s in scores
            if (department_id is None or s["department_id"] == department_id) and (risk_level is None or s["risk_level"] == risk_level)
        ][:limit]
        employees = []
        for s in selected:
            factors = self._factors(s, names)
            employees.append({
                "employee_id": s["employee_id"],
                "department_id": s["department_id"],
                "department_name": names.get(s["department_id"], s["department_id"]),
                "source": s["source"],
                "risk_score": s["probability"],
                "risk_level": s["risk_level"],
                "tenure_months": round(s["features"]["tenure_months"], 1),
                "top_factors": factors,
                "recommended_actions": [ACTIONS[f["factor"]] for f in factors],
            })
        self.audit.record(
            actor_id=principal.username,
            actor_role=principal.role,
            service="analytics-service",
            action="ATTRITION_RISK_VIEWED",
            resource="attrition_risk_list",
            details={"department_id": department_id, "risk_level": risk_level, "returned": len(employees)},
        )
        return {
            "as_of": as_of.isoformat(),
            "model_id": record.id,
            "horizon_months": record.horizon_months,
            "employees": employees,
            "total_matching": sum(
                1 for s in scores
                if (department_id is None or s["department_id"] == department_id) and (risk_level is None or s["risk_level"] == risk_level)
            ),
            "disclaimer": DISCLAIMER,
        }

    def summary(self, principal: Principal, *, department_id: str | None, as_of: date | None) -> dict[str, Any]:
        scope = resolve_scope(self.db, principal, department_id)
        if "turnover" not in scope.metrics:
            raise DomainError("Your role cannot view attrition analytics.", status_code=403)
        if department_id and not self.db.get(DepartmentDim, department_id):
            raise DomainError("Unknown department.", status_code=404)
        as_of = as_of or date.today()
        record, scores = self._scores(as_of)
        names = {d.id: d.name for d in self.db.query(DepartmentDim)}
        dept = scope.department_id
        in_scope = [s for s in scores if dept is None or s["department_id"] == dept]
        k = self.min_group_size
        suppressed = len(in_scope) < k
        metrics = json.loads(record.metrics_json)

        def aggregate(group: list[dict[str, Any]]) -> dict[str, Any]:
            levels = {lvl: sum(1 for s in group if s["risk_level"] == lvl) for lvl in ("HIGH", "MEDIUM", "LOW")}
            expected = sum(s["probability"] for s in group)
            return {
                "employees": len(group),
                "expected_voluntary_leavers": round(expected, 1),
                "expected_exit_rate_pct": round(expected / len(group) * 100, 1) if group else None,
                "risk_levels": levels,
            }

        drivers: dict[str, list[float]] = defaultdict(list)
        at_risk = [s for s in in_scope if s["risk_level"] != "LOW"]
        for s in at_risk:
            for f in self._factors(s, names):
                drivers[f["factor"]].append(f["impact"])
        top_drivers = sorted(
            ({"factor": f, "employees": len(v), "avg_impact": round(mean(v), 3), "action": ACTIONS[f]} for f, v in drivers.items()),
            key=lambda d: (-d["employees"], -d["avg_impact"]),
        )[:5]

        by_department = []
        if dept is None:
            groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for s in scores:
                groups[s["department_id"]].append(s)
            for d_id, group in sorted(groups.items(), key=lambda kv: names.get(kv[0], kv[0])):
                small = len(group) < k
                row = {"department_id": d_id, "department_name": names.get(d_id, d_id), "employees": len(group), "suppressed": small}
                if not small:
                    agg = aggregate(group)
                    row.update(expected_voluntary_leavers=agg["expected_voluntary_leavers"], expected_exit_rate_pct=agg["expected_exit_rate_pct"], high_risk=agg["risk_levels"]["HIGH"])
                by_department.append(row)

        return {
            "as_of": as_of.isoformat(),
            "scope": {"level": "DEPARTMENT" if dept else "ORGANIZATION", "department_id": dept, "department_name": names.get(dept) if dept else None},
            "horizon_months": record.horizon_months,
            "suppressed": suppressed,
            **({"employees": len(in_scope)} if suppressed else aggregate(in_scope)),
            "top_drivers": [] if suppressed else top_drivers,
            "by_department": by_department,
            "model": {
                "model_id": record.id,
                "algorithm": record.algorithm,
                "trained_at": record.trained_at.isoformat(),
                "test_roc_auc": metrics["benchmark"][record.algorithm]["roc_auc"],
            },
            "disclaimer": DISCLAIMER,
        }


