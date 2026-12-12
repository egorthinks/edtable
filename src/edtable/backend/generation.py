from __future__ import annotations

import logging
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Lock
from uuid import uuid4

from edtable.llm import LMStudioParser, RuleParser
from edtable.pipeline import prepare, solve_week
from edtable.scheduler import Assignment, DefaultSolver, InvalidProblemError, NoSolutionError

from . import store
from .errors import BackendError
from .schedules import RunStore
from .statistics import build_report
from .weekly import build_scenario, read_week


@dataclass(frozen=True)
class Run:
    id: str
    status: str = "queued"
    source_revision: int | None = None
    diagnostics: tuple[BackendError, ...] = ()
    assignments: tuple[Assignment, ...] = ()
    solver_status: str | None = None
    seconds: float | None = None
    objective: float | None = None
    bound: float | None = None
    parser_name: str | None = None
    version_id: str | None = None


def _options(data):
    data = {} if data is None else data
    store.fields(data, {"parser", "time_limit", "workers", "fairness"})
    parser = data.get("parser", "rules")
    if parser not in ("rules", "lmstudio"):
        raise store.invalid("parser", "Выберите rules или lmstudio")
    limit = data.get("time_limit", 30.0)
    if type(limit) not in (int, float) or not (0 < limit <= sys.float_info.max):
        raise store.invalid("time_limit", "Укажите положительный конечный лимит в секундах")
    return parser, {
        "time_limit": float(limit),
        "workers": store.integer("workers", data.get("workers", 8), 1, 2**31 - 1),
        "fairness": store.integer("fairness", data.get("fairness", 3), 0),
    }


class Generation:
    def __init__(self, path, project_id):
        self.path = path
        self.project_id = project_id
        self.store = RunStore(path, project_id)
        self._storage_failures = {}
        self._lock = Lock()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="edtable")
        self._closed = False

    def start(self, options):
        parser, solver = _options(options)
        run_id = str(uuid4())
        with self._lock:
            if self._closed:
                raise BackendError("project_closed", "Проект закрыт")
            self.store.enqueue(run_id)
            try:
                self._executor.submit(self._compute, run_id, parser, solver)
            except RuntimeError as exc:
                self.store.update(
                    run_id, {"status": "failed", "diagnostics": [BackendError("failed", str(exc))]}
                )
                raise BackendError("failed", "Не удалось запустить расчёт") from exc
        return run_id

    def get(self, run_id):
        with self._lock:
            if run_id in self._storage_failures:
                return self._storage_failures[run_id]
        return Run(**self.store.load(run_id))

    def _update(self, run_id, **changes):
        self.store.update(run_id, changes)

    def _compute(self, run_id, parser_mode, options):
        notes = []
        try:
            self._update(run_id, status="running")
            revision, week, issues = read_week(self.path, self.project_id)
            self._update(run_id, source_revision=revision)
            if issues:
                self._update(run_id, status="invalid_input", diagnostics=tuple(issues))
                return
            scenario = build_scenario(week)
            parser = LMStudioParser() if parser_mode == "lmstudio" else RuleParser()
            prepared = prepare(scenario.problem, scenario.wishes, parser)
            notes = [
                BackendError("wish_refused", r.reason, entity_id=r.owner) for r in prepared.refused
            ]
            if prepared.fallback_reason:
                notes.append(BackendError("parser_fallback", prepared.fallback_reason))
            self._update(run_id, parser_name=prepared.parser_name, diagnostics=tuple(notes))
            result, validation = solve_week(prepared.problem, DefaultSolver(**options))
            report = build_report(prepared, result.schedule, validation)
            self.store.publish(run_id, revision, week, result, report)
        except NoSolutionError as exc:
            status = {"INFEASIBLE": "infeasible", "UNKNOWN": "no_result"}.get(exc.status, "failed")
            changes = dict(
                status=status,
                solver_status=exc.status,
                diagnostics=(*notes, BackendError(status, str(exc))),
            )
        except InvalidProblemError as exc:
            changes = dict(
                status="invalid_input", diagnostics=(BackendError("invalid_input", str(exc)),)
            )
        except BackendError as exc:
            status = (
                "failed" if exc.code in ("storage_error", "invalid_project") else "invalid_input"
            )
            changes = dict(status=status, diagnostics=(exc,))
        except Exception as exc:
            logging.getLogger(__name__).exception("Ошибка расчёта %s", run_id)
            changes = dict(status="failed", diagnostics=(BackendError("failed", str(exc)),))
        else:
            return
        try:
            self.store.update(run_id, changes)
        except BackendError as write_error:
            with self._lock:
                self._storage_failures[run_id] = Run(run_id, "failed", diagnostics=(write_error,))

    def close(self):
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=True)
        for run in self._storage_failures.values():
            self.store.update(run.id, {"status": run.status, "diagnostics": run.diagnostics})
