from __future__ import annotations

import sqlite3
from contextlib import ExitStack, closing
from pathlib import Path
from uuid import uuid4

from . import store
from .catalog import Catalog
from .errors import BackendError, storage_errors
from .generation import Generation
from .planning import Rules, Settings, Wishes
from .rooms import Rooms
from .schedules import Schedules, recover_runs
from .schema import SCHEDULES_V2, SCHOOL_V2, migrate_v2
from .weekly import validate_week

DATABASES = ("school", "schedules")
METADATA = """
    CREATE TABLE metadata (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        project_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        schema_version INTEGER NOT NULL
    )
"""
SCHOOL_SCHEMA = """
    CREATE TABLE school_settings (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        revision INTEGER NOT NULL,
        weeks INTEGER NOT NULL,
        days INTEGER NOT NULL,
        periods INTEGER NOT NULL
    );
    INSERT INTO school_settings VALUES (1, 0, 1, 6, 10);
    CREATE TABLE rooms (
        id TEXT PRIMARY KEY NOT NULL,
        number TEXT NOT NULL,
        number_key TEXT UNIQUE NOT NULL,
        capacity INTEGER CHECK (capacity > 0),
        features TEXT NOT NULL DEFAULT '[]',
        available_slots TEXT NOT NULL DEFAULT '[]'
    );
"""


class Project:
    def __init__(
        self, path: Path, project_id: str, school: sqlite3.Connection, schedules: sqlite3.Connection
    ):
        self.path = path
        self.id = project_id
        self._school = school
        self._schedules = schedules
        self.schedules = Schedules(schedules, school, project_id)
        self.rooms = Rooms(school)
        self.subjects = Catalog(school, "subjects")
        self.teachers = Catalog(school, "teachers")
        self.classes = Catalog(school, "classes")
        self.students = Catalog(school, "students")
        self.curriculum = Catalog(school, "curriculum")
        self.rules = Rules(school)
        self.settings = Settings(school)
        self.wishes = Wishes(school)
        self._generation = Generation(path, project_id)

    def validate_for_generation(self):
        return validate_week(self._school, self.id)

    def start_generation(self, options=None):
        return self._generation.start(options)

    def get_run(self, run_id):
        return self._generation.get(run_id)

    def close(self):
        try:
            self._generation.close()
        finally:
            with storage_errors():
                self._school.close()
                self._schedules.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()


def create_project(path: str | Path) -> Project:
    path = Path(path).resolve()
    project_id = str(uuid4())
    with storage_errors(), ExitStack() as cleanup:
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise BackendError("project_exists", "Для нового проекта нужен пустой каталог")
        path.mkdir(parents=True, exist_ok=True)
        for kind in DATABASES:
            filename = path / f"{kind}.sqlite"
            try:
                filename.touch(exist_ok=False)
            except FileExistsError as exc:
                raise BackendError("project_exists", "Файл проекта уже существует") from exc
            cleanup.callback(filename.unlink, missing_ok=True)
            with closing(sqlite3.connect(filename)) as db, db:
                if kind == "school":
                    db.executescript(SCHOOL_SCHEMA)
                db.execute(METADATA)
                db.execute(
                    "INSERT INTO metadata VALUES (1, ?, ?, ?)",
                    (project_id, kind, 1),
                )
        project = open_project(path)
        cleanup.pop_all()
        return project


def _read_metadata(db, kind):
    row = db.execute(
        "SELECT project_id, kind, schema_version FROM metadata WHERE singleton = 1"
    ).fetchone()
    if row is None or not row[0] or row[1] != kind:
        raise BackendError("invalid_project", f"Неверные метаданные в {kind}.sqlite")
    if row[2] not in (1, 2):
        raise BackendError("unsupported_schema", f"Версия схемы {kind}.sqlite не поддерживается")
    if kind == "school":
        settings = db.execute(
            "SELECT revision, weeks, days, periods FROM school_settings WHERE singleton = 1"
        ).fetchone()
        if settings is None:
            raise BackendError("invalid_project", "В проекте отсутствуют настройки школы")
        db.execute(
            "SELECT id, number, number_key, capacity, features, available_slots FROM rooms LIMIT 0"
        )
    return row[0], row[2]


def _connect(path, kind, stack):
    filename = path / f"{kind}.sqlite"
    if not filename.is_file():
        raise BackendError("invalid_project", f"В каталоге отсутствует {filename.name}")
    db = stack.enter_context(closing(sqlite3.connect(filename.as_uri() + "?mode=rw", uri=True)))
    try:
        return db, _read_metadata(db, kind)
    except sqlite3.DatabaseError as exc:
        code = getattr(exc, "sqlite_errorname", None)
        if code in {"SQLITE_ERROR", "SQLITE_NOTADB", "SQLITE_CORRUPT"} or (
            code is None
            and str(exc).startswith(
                (
                    "no such table",
                    "no such column",
                    "file is not a database",
                    "database disk image is malformed",
                )
            )
        ):
            raise BackendError("invalid_project", f"Повреждён файл {filename.name}") from exc
        raise


def open_project(path: str | Path) -> Project:
    path = Path(path).resolve()
    with storage_errors(), ExitStack() as connections:
        school, (project_id, school_version) = _connect(path, "school", connections)
        schedules, (schedules_id, schedules_version) = _connect(path, "schedules", connections)
        if project_id != schedules_id:
            raise BackendError("invalid_project", "Файлы принадлежат разным проектам")
        store.configure_school(school)
        school.execute("PRAGMA foreign_keys = ON")
        if school_version == 1:
            migrate_v2(school, SCHOOL_V2)
        if schedules_version == 1:
            migrate_v2(schedules, SCHEDULES_V2)
        schedules.execute(
            "CREATE TABLE IF NOT EXISTS version_reports ("
            "version_id TEXT PRIMARY KEY REFERENCES versions, report TEXT NOT NULL)"
        )
        recover_runs(schedules)
        project = Project(path, project_id, school, schedules)
        connections.pop_all()
        return project
