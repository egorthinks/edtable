import json
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

import psutil

from edtable.scheduler import Assignment, Group, Lesson, Room, Subject, Teacher, TimeSlot

from . import store
from .errors import BackendError, storage_errors
from .statistics import Statistics, gap_count


@dataclass(frozen=True)
class Version:
    version_id: str
    project_id: str
    source_revision: int
    created_at: str
    weeks: int
    days: int
    periods: int
    is_stale: bool


@dataclass(frozen=True)
class ScheduledLesson:
    lesson_id: str
    week: int
    day: int
    period: int
    class_id: str
    subject_id: str
    teacher_id: str
    room_id: str
    class_name: str
    subject_name: str
    teacher_name: str
    room_name: str


JOINS = """
    FROM lessons l
    JOIN owners c ON c.version_id=l.version_id AND c.kind='class' AND c.id=l.class_id
    JOIN owners s ON s.version_id=l.version_id AND s.kind='subject' AND s.id=l.subject_id
    JOIN owners t ON t.version_id=l.version_id AND t.kind='teacher' AND t.id=l.teacher_id
    JOIN owners r ON r.version_id=l.version_id AND r.kind='room' AND r.id=l.room_id
"""
COLUMNS = """l.lesson_id, l.week, l.day, l.period, l.class_id, l.subject_id, l.teacher_id,
             l.room_id, c.name AS class_name, s.name AS subject_name, t.name AS teacher_name,
             r.name AS room_name"""


def _owners(week):
    for group in week.classes:
        yield ("class", group.id, group.name, None, group.size, None, None)
    for kind, people in (("teacher", week.teachers), ("student", week.students)):
        for person in people:
            name = " ".join(filter(None, (person.last_name, person.first_name, person.patronymic)))
            yield (kind, person.id, name, getattr(person, "class_id", None), None, None, None)
    for r in week.rooms:
        yield ("room", r.id, r.number, None, r.capacity or 0, json.dumps(r.features), None)
    for s in week.subjects:
        yield ("subject", s.id, s.name, None, None, None, s.room_feature)


def _diagnostics(items):
    return store.encode([vars(item) for item in items])


def recover_runs(db):
    error = _diagnostics([BackendError("interrupted", "Приложение завершилось во время расчёта")])
    with db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute(
            "SELECT DISTINCT pid, started_process FROM runs WHERE status IN ('queued','running')"
        ).fetchall()
        for pid, started in active:
            try:
                if psutil.Process(pid).create_time() == started:
                    continue
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                continue
            db.execute(
                "UPDATE runs SET status='failed', diagnostics=? WHERE pid=? AND started_process=? "
                "AND status IN ('queued','running')",
                (error, pid, started),
            )


class RunStore:
    def __init__(self, path, project_id):
        self.uri = (path / "schedules.sqlite").as_uri() + "?mode=rw"
        self.project_id = project_id

    @contextmanager
    def connection(self):
        with storage_errors(), closing(sqlite3.connect(self.uri, uri=True)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            row = db.execute("SELECT project_id, kind FROM metadata").fetchone()
            if not row or tuple(row) != (self.project_id, "schedules"):
                raise BackendError("invalid_project", "Файл расписаний принадлежит другому проекту")
            yield db

    def enqueue(self, run_id):
        process = psutil.Process()
        with self.connection() as db:
            db.execute(
                "INSERT INTO runs (id, pid, started_process, status) VALUES (?, ?, ?, 'queued')",
                (run_id, process.pid, process.create_time()),
            )

    def update(self, run_id, changes):
        columns = dict(changes)
        if "diagnostics" in columns:
            columns["diagnostics"] = _diagnostics(columns["diagnostics"])
        assignments = ", ".join(f"{key}=?" for key in columns)
        with self.connection() as db:
            db.execute(f"UPDATE runs SET {assignments} WHERE id=?", (*columns.values(), run_id))

    def publish(self, run_id, revision, week, result, report):
        version = str(uuid4())
        with self.connection() as db:
            db.execute(
                "INSERT INTO versions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    version,
                    run_id,
                    revision,
                    datetime.now(timezone.utc).isoformat(),
                    week.grid.weeks,
                    week.grid.days,
                    week.grid.periods,
                ),
            )
            db.execute("INSERT INTO version_reports VALUES (?, ?)", (version, store.encode(report)))
            db.executemany(
                "INSERT INTO owners VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                ((version, *owner) for owner in _owners(week)),
            )
            db.executemany(
                "INSERT INTO lessons VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (
                    (
                        version,
                        a.lesson.id,
                        a.slot.day,
                        a.slot.period,
                        a.lesson.group.id,
                        a.lesson.subject.id,
                        a.lesson.teacher.id,
                        a.room.id,
                    )
                    for a in result.schedule.assignments
                ),
            )
            db.execute(
                "UPDATE runs SET status='succeeded', solver_status=?, seconds=?, "
                "objective=?, bound=? WHERE id=?",
                (result.status, result.seconds, result.objective, result.bound, run_id),
            )
        return version

    def load(self, run_id):
        with self.connection() as db:
            row = db.execute(
                "SELECT runs.*, v.id AS version_id FROM runs LEFT JOIN versions v "
                "ON v.run_id=runs.id WHERE runs.id=?",
                (run_id,),
            ).fetchone()
            if row is None:
                raise BackendError("not_found", "Расчёт не найден", entity_id=run_id)
            data = dict(row)
            del data["pid"], data["started_process"]
            data["diagnostics"] = tuple(BackendError(**e) for e in json.loads(data["diagnostics"]))
            if data["version_id"]:
                rows = db.execute(
                    f"SELECT {COLUMNS}, c.size, r.size AS capacity, r.features, "
                    f"s.room_feature {JOINS} WHERE l.version_id=? "
                    "ORDER BY l.day, l.period, l.class_id",
                    (data["version_id"],),
                )
                data["assignments"] = tuple(_assignment(r) for r in rows)
            return data


def _assignment(r):
    lesson = Lesson(
        r["lesson_id"],
        Subject(r["subject_id"], r["subject_name"], r["room_feature"]),
        Teacher(r["teacher_id"], r["teacher_name"]),
        Group(r["class_id"], r["class_name"], r["size"]),
    )
    room = Room(r["room_id"], r["room_name"], r["capacity"], frozenset(json.loads(r["features"])))
    return Assignment(lesson, TimeSlot(r["day"], r["period"]), room)


class Schedules:
    def __init__(self, db, school, project_id):
        self.db = db
        self.school = school
        self.project_id = project_id

    def _versions(self, version_id=None):
        sql = "SELECT id, source_revision, created_at, weeks, days, periods FROM versions"
        with storage_errors():
            revision = self.school.execute("SELECT revision FROM school_settings").fetchone()[0]
            rows = (
                self.db.execute(sql + " ORDER BY created_at DESC, id")
                if version_id is None
                else (self.db.execute(sql + " WHERE id=?", (version_id,)))
            )
            return [Version(r[0], self.project_id, *r[1:], r[1] != revision) for r in rows]

    def list_versions(self):
        return self._versions()

    def statistics(self, version_id):
        with storage_errors():
            row = self.db.execute(
                "SELECT r.seconds, r.solver_status, s.report FROM versions v "
                "JOIN runs r ON v.run_id=r.id LEFT JOIN version_reports s ON v.id=s.version_id "
                "WHERE v.id=?",
                (version_id,),
            ).fetchone()
            if row is None:
                raise BackendError("not_found", "Версия расписания не найдена")
            lessons = self.db.execute(
                "SELECT day, period, class_id, teacher_id FROM lessons WHERE version_id=?",
                (version_id,),
            ).fetchall()
            names = dict(
                self.db.execute(
                    "SELECT id, name FROM owners WHERE version_id=? "
                    "AND kind IN ('class','teacher')",
                    (version_id,),
                )
            )
        report = json.loads(row[2]) if row[2] else {}
        for wish in report.get("wishes", []):
            wish["owner"] = names[wish["owner"]]
        return Statistics(
            seconds=row[0],
            solver_status=row[1],
            lessons=len(lessons),
            class_gaps=gap_count((day, period, group) for day, period, group, _ in lessons),
            teacher_gaps=gap_count((day, period, teacher) for day, period, _, teacher in lessons),
            **report,
        )

    def _selection(self, version_id, week, filters, *, whole_school=False):
        if not isinstance(version_id, str) or not (versions := self._versions(version_id)):
            raise BackendError("not_found", "Версия расписания не найдена", entity_id=version_id)
        version = versions[0]
        store.integer("week", week, 1, version.weeks)
        store.fields(filters, {"student_id", "teacher_id", "room_id", "class_id"})
        selected = [(k, v) for k, v in filters.items() if v is not None]
        if not selected and whole_school:
            return version, None
        if len(selected) != 1:
            raise store.invalid("owner", "Выберите одного владельца расписания")
        key, value = selected[0]
        if not isinstance(value, str):
            raise store.invalid(key, "Укажите строковый идентификатор владельца")
        with storage_errors():
            owner = self.db.execute(
                "SELECT kind, id, name, class_id FROM owners "
                "WHERE version_id=? AND kind=? AND id=?",
                (version_id, key.rsplit("_", 1)[0], value),
            ).fetchone()
        if owner is None:
            raise BackendError(
                "not_found", "Владелец отсутствует в версии", field=key, entity_id=value
            )
        return version, owner

    def _rows(self, version, week, owner):
        sql = f"SELECT {COLUMNS} {JOINS} WHERE l.version_id=? AND l.week=?"
        args = [version.version_id, week]
        if owner is not None:
            kind, owner_id, _, group = owner
            key, value = ("class", group) if kind == "student" else (kind, owner_id)
            sql += f" AND l.{key}_id=?"
            args.append(value)
        with storage_errors():
            return [
                ScheduledLesson(*r)
                for r in self.db.execute(sql + " ORDER BY l.day, l.period, l.lesson_id", args)
            ]

    def lessons(self, version_id, *, week=1, **filters):
        version, owner = self._selection(version_id, week, filters)
        return self._rows(version, week, owner)

    def export_xlsx(self, version_id, path, *, week=1, **filters):
        from .excel import write_schedule

        version, owner = self._selection(version_id, week, filters, whole_school=True)
        rows = self._rows(version, week, owner)
        with storage_errors():
            owners = (
                [owner]
                if owner is not None
                else self.db.execute(
                    "SELECT kind, id, name, class_id FROM owners "
                    "WHERE version_id=? AND kind='class' ORDER BY name, id",
                    (version_id,),
                ).fetchall()
            )
        return write_schedule(path, version, week, rows, owners, whole_school=owner is None)
