"""Итоги расчёта на момент публикации версии."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from edtable.scheduler import settle
from edtable.scheduler.constraints.soft import count_gaps


@dataclass(frozen=True)
class Statistics:
    seconds: float
    solver_status: str
    lessons: int
    class_gaps: int
    teacher_gaps: int
    planned: int | None = None
    violations: int | None = None
    wishes: list[dict] | None = None


def gap_count(slots):
    periods = defaultdict(list)
    for day, period, owner in slots:
        periods[owner, day].append(period)
    return sum(count_gaps(sorted(day)) for day in periods.values())


def build_report(prepared, schedule, validation):
    wishes = []
    for account in settle(prepared.problem.bids, schedule).values():
        for won, bids in ((True, account.won), (False, account.lost)):
            for bid in bids:
                wishes.append(
                    {
                        "owner": bid.owner,
                        "text": bid.text or bid.wish.describe(),
                        "points": bid.points,
                        "won": won,
                        "reason": "",
                    }
                )
    for refusal in prepared.refused:
        wishes.append(
            {
                "owner": refusal.owner,
                "text": refusal.offer.text or refusal.offer.wish.describe(),
                "points": 0,
                "won": False,
                "reason": refusal.reason,
            }
        )
    return {
        "planned": len(prepared.problem.lessons),
        "violations": len(validation.hard_violations),
        "wishes": wishes,
    }
