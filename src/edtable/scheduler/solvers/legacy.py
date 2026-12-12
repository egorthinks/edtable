"""Построение модели EdTable для Z3 на 32-битной Windows."""

from __future__ import annotations

from collections import defaultdict
from threading import Lock

from edtable.scheduler.constraints import NoGroupOverlap, NoTeacherOverlap
from edtable.scheduler.solvers.cpsat import ScheduleSolver
from edtable.scheduler.solvers.z3_engine import solve

# У разных открытых проектов свои потоки расчёта, а контекст Z3 общий.
_solver_lock = Lock()
MIN_INT = -(2**63)
MAX_INT = 2**63 - 1


class Linear:
    """Сумма с целыми коэффициентами. Разворачиваем дерево один раз при записи правила."""

    def __init__(self, left, right, scale=1):
        self.left = left
        self.right = right
        self.scale = scale

    def __add__(self, other):
        return Linear(self, other)

    __radd__ = __add__

    def __sub__(self, other):
        return Linear(self, other, -1)

    def __rsub__(self, other):
        return Linear(other, self, -1)

    def __rmul__(self, weight):
        return Linear(0, self, weight)

    def __le__(self, other):
        return self - other, MIN_INT, 0

    def __ge__(self, other):
        return self - other, 0, MAX_INT

    def __eq__(self, other):
        return self - other, 0, 0


class Variable(Linear):
    def __init__(self, index):
        self.index = index

    def __invert__(self):
        return -self.index - 1


def flatten(expression):
    coefficients = defaultdict(int)
    offset = 0
    pending = [(expression, 1)]
    while pending:
        term, weight = pending.pop()
        if isinstance(term, Variable):
            coefficients[term.index] += weight
        elif isinstance(term, Linear):
            pending.append((term.right, weight * term.scale))
            pending.append((term.left, weight))
        else:
            offset += term * weight
    return [(i, w) for i, w in coefficients.items() if w], offset


class Guard:
    def __init__(self):
        self.indices = []

    def only_enforce_if(self, variable):
        self.indices.append(variable.index)


class Model:
    def __init__(self):
        self.bounds = []
        self.constraints = []

    def new_int_var(self, low, high, name):
        if low != 0 or high < 1:
            raise ValueError("Ожидается диапазон от нуля до положительного числа")
        variable = Variable(len(self.bounds))
        self.bounds.append(high)
        return variable

    def new_bool_var(self, name):
        return self.new_int_var(0, 1, name)

    def _constraint(self, kind, args):
        guard = Guard()
        self.constraints.append((guard.indices, kind, args))
        return guard

    def add(self, condition):
        if isinstance(condition, bool):
            return self._constraint("bool_and" if condition else "bool_or", [])
        expression, low, high = condition
        terms, offset = flatten(expression)
        if not terms:
            return self.add(low <= offset <= high)
        if low != MIN_INT:
            low -= offset
        if high != MAX_INT:
            high -= offset
        return self._constraint("linear", (terms, low, high))

    def add_exactly_one(self, terms):
        return self._constraint("exactly_one", [v.index for v in terms])

    def add_at_most_one(self, terms):
        return self._constraint("at_most_one", [v.index for v in terms])

    def add_max_equality(self, target, terms):
        return self._constraint("max", (target.index, [v.index for v in terms]))

    def add_bool_or(self, terms):
        return self._constraint("bool_or", [v.index for v in terms])

    def add_implication(self, flag, consequent):
        literal = consequent.index if isinstance(consequent, Variable) else consequent
        self._constraint("bool_and", [literal]).only_enforce_if(flag)

    def maximize(self, expression):
        self.objective, self.offset = flatten(expression)

    def boolean_value(self, variable):
        return variable.index in self.selected


class Z3Solver(ScheduleSolver):
    name = "z3"

    def _build(self, problem, domains):
        rules = {type(c) for c in problem.constraints}
        combine = bool({NoGroupOverlap, NoTeacherOverlap} & rules)
        ctx = self._build_context(problem, domains, combine=combine)
        # Явные суммы помогают Z3 исключать невозможные пожелания по нагрузке.
        for rule, owners in (
            (NoGroupOverlap, problem.groups),
            (NoTeacherOverlap, problem.teachers),
        ):
            if rule in rules:
                for owner in owners:
                    busy = [ctx.busy(owner.id, slot) for slot in ctx.slots]
                    ctx.model.add(sum(busy) == len(problem.lessons_of(owner.id)))
        if {NoGroupOverlap, NoTeacherOverlap} <= rules:
            for slot in ctx.slots:
                groups = sum(ctx.busy(group.id, slot) for group in problem.groups)
                teachers = sum(ctx.busy(teacher.id, slot) for teacher in problem.teachers)
                ctx.model.add(groups == teachers)
        return ctx

    def _model(self):
        return Model()

    def _run(self, model, time_limit):
        with _solver_lock:
            result = solve(
                {
                    "bounds": model.bounds,
                    "constraints": model.constraints,
                    "objective": model.objective,
                    "places": [i for i, bound in enumerate(model.bounds) if bound == 1],
                    "limit": time_limit,
                }
            )
        model.selected = set(result["chosen"])
        if result["score"] is not None:
            model.objective_value = result["score"] + model.offset
            model.best_objective_bound = result["upper"] + model.offset
        return model, result["status"], result["build"] + result["search"]
