"""Локальный API для работы с проектом школы."""

from .errors import BackendError
from .project import Project, create_project, open_project
from .rooms import RoomCard, RoomSummary

__all__ = ["BackendError", "Project", "RoomCard", "RoomSummary", "create_project", "open_project"]
