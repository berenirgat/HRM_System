"""Calendar helpers shared by the analytics domain (periods are 'YYYY-MM' strings)."""

from __future__ import annotations

import calendar
from datetime import date


def period_of(d: date | str) -> str:
    if isinstance(d, str):
        return d[:7]
    return f"{d.year:04d}-{d.month:02d}"


def parse_date(value: str) -> date:
    return date.fromisoformat(value[:10])


def shift_period(period: str, months: int) -> str:
    year, month = int(period[:4]), int(period[5:7])
    index = year * 12 + (month - 1) + months
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def period_range(end_period: str, months: int) -> list[str]:
    """The `months` periods ending with (and including) `end_period`, oldest first."""
    return [shift_period(end_period, -offset) for offset in range(months - 1, -1, -1)]


def period_start(period: str) -> date:
    return date(int(period[:4]), int(period[5:7]), 1)


def period_end(period: str) -> date:
    year, month = int(period[:4]), int(period[5:7])
    return date(year, month, calendar.monthrange(year, month)[1])


def working_days(period: str) -> int:
    """Monday-Friday days in the month (public holidays are ignored in the prototype)."""
    start, end = period_start(period), period_end(period)
    return sum(1 for day in range(start.day, end.day + 1) if date(start.year, start.month, day).weekday() < 5)
