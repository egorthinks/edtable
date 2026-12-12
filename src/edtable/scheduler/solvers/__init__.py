"""Алгоритмы составления расписания.

Каждый алгоритм — отдельный модуль в этой папке, наследник Solver.
"""

import sys

from edtable.scheduler.solvers.base import Solver
from edtable.scheduler.solvers.cpsat import CpSatSolver, SolveResult, diagnose

if sys.version_info < (3, 9) or (sys.platform == "win32" and sys.maxsize <= 2**31 - 1):
    from edtable.scheduler.solvers.legacy import Z3Solver as DefaultSolver
else:
    if sys.platform == "win32":
        # Загрузка CP-SAT после Qt может приводить к падению при первом solve().
        from ortools.sat.python import cp_model  # noqa: F401

    DefaultSolver = CpSatSolver

__all__ = ["CpSatSolver", "DefaultSolver", "SolveResult", "Solver", "diagnose"]
