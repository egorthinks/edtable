"""Подготовка ставок и расчёт, общие для консоли и приложения."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from edtable.llm import RuleParser, WishParserError, parse_wishes
from edtable.scheduler import Refusal, SchedulingProblem, run_auction, screen, validate


@dataclass(frozen=True)
class Prepared:
    problem: SchedulingProblem
    parser_name: str
    refused: tuple[Refusal, ...]
    fallback_reason: str | None


def prepare(problem, wishes, parser):
    fallback_reason = None
    try:
        offers = parse_wishes(parser, wishes, problem)
    except WishParserError as exc:
        fallback_reason = f"{parser.name}: {exc}"
        parser = RuleParser()
        offers = parse_wishes(parser, wishes, problem)
    offers, refused = screen(offers, problem)
    return Prepared(
        problem.with_bids(run_auction(offers)),
        getattr(parser, "model", None) or parser.name,
        tuple(refused),
        fallback_reason,
    )


def solve_week(problem, solver):
    result = solver.optimize(problem)
    actual = Counter(a.lesson for a in result.schedule.assignments)
    if actual != Counter(problem.lessons):
        raise RuntimeError("Результат расчёта расходится с учебной нагрузкой")
    report = validate(result.schedule, problem.constraints)
    if report.hard_violations:
        raise RuntimeError(report.hard_violations[0].message)
    return result, report
