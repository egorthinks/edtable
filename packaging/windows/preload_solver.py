"""Загрузить нативный солвер до того, как хук PyInstaller инициализирует Qt."""

from ortools.sat.python import cp_model  # noqa: F401
