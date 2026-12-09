"""3.2.4 Skills & Talent Intelligence: the rules, kept free of storage so they can be checked on hand-made data.

Levels run from 1 (aware) to 5 (expert). A role requires a minimum level per competency.

- Gap of one requirement = max(0, required level - current level); a competency never assessed counts as level 0.
- Fit with a role = requirement points met / requirement points, where each requirement contributes at most its
  required level (being above the bar in one skill never hides a gap in another).
- Readiness: READY_NOW when nothing is missing, READY_SOON when at most 2 gap points are missing and no single
  requirement is short by more than one level (closable with one programme), otherwise DEVELOP.
- Expert = level 4 or above.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

EXPERT_LEVEL = 4
READY_SOON_MAX_POINTS = 2


@dataclass(frozen=True)
class Gap:
    competency_id: str
    current_level: int  # 0 = not assessed
    required_level: int

    @property
    def points(self) -> int:
        return max(0, self.required_level - self.current_level)


@dataclass
class Fit:
    fit_pct: float
    gap_points: int
    readiness: str
    gaps: list[Gap] = field(default_factory=list)


def fit(levels: dict[str, int], required: dict[str, int]) -> Fit:
    if not required:
        return Fit(fit_pct=100.0, gap_points=0, readiness="READY_NOW")
    total = sum(required.values())
    met = sum(min(levels.get(c, 0), need) for c, need in required.items())
    gaps = sorted(
        (Gap(c, levels.get(c, 0), need) for c, need in required.items() if levels.get(c, 0) < need),
        key=lambda g: (-g.points, g.competency_id),
    )
    points = sum(g.points for g in gaps)
    if points == 0:
        readiness = "READY_NOW"
    elif points <= READY_SOON_MAX_POINTS and all(g.points == 1 for g in gaps):
        readiness = "READY_SOON"
    else:
        readiness = "DEVELOP"
    return Fit(fit_pct=round(100.0 * met / total, 1), gap_points=points, readiness=readiness, gaps=gaps)


def development_plan(gaps: Iterable[Gap], programs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Programmes that close the gaps, greedily: most gap points first, shorter programme on a tie.

    Each gap is covered once; a programme that would only repeat already-covered competencies is skipped.
    """
    open_gaps = {g.competency_id: g.points for g in gaps if g.points > 0}
    plan = []
    while open_gaps:
        best = None
        for p in programs:
            closes = [c for c in p["competency_ids"] if c in open_gaps]
            if not closes:
                continue
            score = (sum(open_gaps[c] for c in closes), -p["duration_hours"])
            if best is None or score > best[0]:
                best = (score, p, closes)
        if best is None:
            break
        _, program, closes = best
        plan.append({
            "program_id": program["id"],
            "title": program["title"],
            "duration_hours": program["duration_hours"],
            "competencies": closes,
            "gap_points_closed": sum(open_gaps[c] for c in closes),
        })
        for c in closes:
            open_gaps.pop(c)
    return plan


def grade_rank(grade: str | None) -> int | None:
    """'L4' -> 4; anything else is unknown."""
    if grade and grade[:1] in "Ll" and grade[1:].isdigit():
        return int(grade[1:])
    return None


def move_type(from_grade: str | None, to_grade: str | None) -> str:
    a, b = grade_rank(from_grade), grade_rank(to_grade)
    if a is None or b is None:
        return "MOVE"
    return "PROMOTION" if b > a else ("LATERAL" if b == a else "STEP_BACK")


@dataclass
class Person:
    employee_id: str
    department_id: str
    role_id: str | None
    levels: dict[str, int]


def competency_gaps(people: list[Person], roles: dict[str, dict[str, int]], competency_ids: Iterable[str]) -> list[dict[str, Any]]:
    """Per competency: how many people's roles require it, how many fall short and by how much, and the bench of experts."""
    result = []
    for c in competency_ids:
        required_by = [p for p in people if p.role_id and c in roles.get(p.role_id, {})]
        below = [p for p in required_by if p.levels.get(c, 0) < roles[p.role_id][c]]
        assessed = [p.levels[c] for p in people if c in p.levels]
        result.append({
            "competency_id": c,
            "required_by": len(required_by),
            "below_requirement": len(below),
            "gap_points": sum(roles[p.role_id][c] - p.levels.get(c, 0) for p in below),
            "share_meeting_pct": round(100.0 * (len(required_by) - len(below)) / len(required_by), 1) if required_by else None,
            "assessed": len(assessed),
            "avg_level": round(sum(assessed) / len(assessed), 2) if assessed else None,
            "experts": sum(1 for v in assessed if v >= EXPERT_LEVEL),
        })
    return sorted(result, key=lambda r: (-r["gap_points"], -r["below_requirement"], r["competency_id"]))
