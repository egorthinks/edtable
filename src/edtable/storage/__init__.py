"""Хранение расписаний в SQLite.

Ядро (edtable.scheduler) про этот модуль ничего не знает: сюда приходит готовый
Schedule, отсюда уходят те же Schedule и Assignment.
"""

from edtable.storage.sqlite import ScheduleInfo, ScheduleStore

__all__ = ["ScheduleInfo", "ScheduleStore"]
