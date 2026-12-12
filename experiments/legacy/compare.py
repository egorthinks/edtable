"""Compare both engines on the same demo model, in separate Windows processes."""

import argparse
import json
import subprocess
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import psutil

from edtable.backend import open_project
from edtable.backend.weekly import build_scenario, read_week
from edtable.llm import RuleParser
from edtable.pipeline import prepare, solve_week
from edtable.scheduler import Assignment, CpSatSolver, Schedule, settle, validate

ROOT = Path(__file__).resolve().parents[2]


def demo():
    with TemporaryDirectory() as folder:
        path = Path(folder)
        with ZipFile(ROOT / "examples/demo.zip") as archive:
            for name in ("school.sqlite", "schedules.sqlite"):
                archive.extract(name, path)
        with open_project(path) as project:
            _, week, issues = read_week(path, project.id)
            if issues:
                raise ValueError(issues)
            scenario = build_scenario(week)
            return prepare(scenario.problem, scenario.wishes, RuleParser()).problem


def boolean_index(expr):
    if list(expr.coeffs) != [1] or expr.offset:
        raise ValueError("Expected a single Boolean variable")
    return expr.vars[0]


def constraint_data(c):
    if c.has_linear():
        low, high = c.linear.domain
        terms = list(zip(c.linear.vars, c.linear.coeffs, strict=True))
        return "linear", (terms, low, high)
    if c.has_lin_max():
        target = boolean_index(c.lin_max.target)
        return "max", (target, [boolean_index(e) for e in c.lin_max.exprs])
    for name in ("exactly_one", "at_most_one", "bool_and", "bool_or"):
        if getattr(c, f"has_{name}")():
            return name, list(getattr(c, name).literals)
    raise ValueError(f"Unsupported constraint: {c}")


class DemoSolver(CpSatSolver):
    def _build(self, problem, domains):
        ctx = super()._build(problem, domains)
        self.context = ctx
        return ctx

    def request(self):
        proto = self.context.model.proto
        objective = proto.objective
        if objective.scaling_factor != -1 or objective.offset:
            raise ValueError("Expected a maximization model without offset")
        bounds = []
        for variable in proto.variables:
            low, high = variable.domain
            if low != 0 or high < 1:
                raise ValueError(variable)
            bounds.append(high)
        return {
            "limit": self.time_limit,
            "bounds": bounds,
            "places": [v.index for v in self.context.place.values()],
            "constraints": [
                (list(c.enforcement_literal), *constraint_data(c)) for c in proto.constraints
            ],
            "objective": [(i, -w) for i, w in zip(objective.vars, objective.coeffs, strict=True)],
        }

    def restore(self, chosen):
        problem = self.context.problem
        rooms = {r.id: r for r in problem.rooms}
        lessons = {lesson.id: lesson for lesson in problem.lessons}
        selected = set(chosen)
        return Schedule(
            [
                Assignment(lessons[lid], slot, rooms[rid])
                for (lid, slot, rid), variable in self.context.place.items()
                if variable.index in selected
            ]
        )


def metrics(problem, schedule, fairness):
    if Counter(a.lesson for a in schedule.assignments) != Counter(problem.lessons):
        raise ValueError("Lesson count mismatch")
    report = validate(schedule, problem.constraints)
    if not report.is_valid:
        raise ValueError(report.hard_violations[0])
    accounts = settle(problem.bids, schedule).values()
    points = [a.points for a in accounts]
    return dict(
        lessons=len(schedule.assignments),
        won=sum(len(a.won) for a in accounts),
        bids=len(problem.bids),
        penalty=report.penalty,
        verified_score=sum(points) + fairness * min(points, default=0) - report.penalty,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--python", type=Path, default=ROOT / "build/legacy38/python.exe")
    parser.add_argument("--limit", type=float, default=15)
    parser.add_argument("--workers", type=int, default=8, help="CP-SAT worker count")
    parser.add_argument("--export", type=Path, help="Save the input for a standalone x86 run")
    args = parser.parse_args()
    problem = demo()
    engine = DemoSolver(time_limit=args.limit, workers=args.workers)
    start = time.perf_counter()
    result, _ = solve_week(problem, engine)
    total = time.perf_counter() - start
    print(
        "CP-SAT",
        result.status,
        result.objective,
        metrics(problem, result.schedule, engine.fairness),
        dict(
            search=result.seconds,
            total=total,
            peak_mib=psutil.Process().memory_info().peak_wset / 2**20,
        ),
        flush=True,
    )
    start = time.perf_counter()
    payload = json.dumps(engine.request()).encode()
    if args.export:
        args.export.write_bytes(payload)
    reply = subprocess.check_output(
        [args.python, Path(__file__).with_name("z3_worker.py")],
        input=payload,
        timeout=args.limit + 60,
    )
    data = json.loads(reply)
    data["transfer_and_run"] = time.perf_counter() - start
    chosen = data.pop("chosen")
    print("Z3", data, flush=True)
    if data["bits"] != 32 or data["status"] not in ("OPTIMAL", "FEASIBLE"):
        raise RuntimeError("The x86 solver did not return a schedule")
    checked = metrics(problem, engine.restore(chosen), engine.fairness)
    print("Z3 verified", checked)
    if not data["score"] <= checked["verified_score"] <= min(data["upper"], result.bound):
        raise ValueError("Objective mismatch")


if __name__ == "__main__":
    main()
