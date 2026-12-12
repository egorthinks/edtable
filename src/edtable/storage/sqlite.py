"""Расписания в SQLite с выборкой по классу, учителю и аудитории.

Справочники (учителя, классы, аудитории, предметы, занятия) общие для всех
сохранённых расписаний: при сохранении они обновляются до последней версии,
поэтому переименованный учитель будет показан с новым именем и в старых
расписаниях. Сами назначения (время и аудитория) у каждого расписания свои.
"""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from os import PathLike

from edtable.scheduler.models import Assignment, Group, Lesson, Room, Subject, Teacher, TimeSlot
from edtable.scheduler.schedule import Schedule

# Меняется вместе со схемой; по нему потом можно будет писать миграции.
SCHEMA_VERSION = 1

_SCHEMA = """
CREATE TABLE IF NOT EXISTS teachers (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS groups (
    id   TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    size INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS rooms (
    id       TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    capacity INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS room_features (
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    feature TEXT NOT NULL,
    PRIMARY KEY (room_id, feature)
);
CREATE TABLE IF NOT EXISTS subjects (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    room_feature TEXT
);
CREATE TABLE IF NOT EXISTS lessons (
    id         TEXT PRIMARY KEY,
    subject_id TEXT NOT NULL REFERENCES subjects(id),
    teacher_id TEXT NOT NULL REFERENCES teachers(id),
    group_id   TEXT NOT NULL REFERENCES groups(id)
);
CREATE TABLE IF NOT EXISTS schedules (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    schedule_id INTEGER NOT NULL REFERENCES schedules(id) ON DELETE CASCADE,
    lesson_id   TEXT    NOT NULL REFERENCES lessons(id),
    day         INTEGER NOT NULL,
    period      INTEGER NOT NULL,
    room_id     TEXT    NOT NULL REFERENCES rooms(id),
    PRIMARY KEY (schedule_id, lesson_id)
);
-- Выборка по классу и учителю идёт через lessons, по аудитории — напрямую.
CREATE INDEX IF NOT EXISTS idx_lessons_group   ON lessons(group_id);
CREATE INDEX IF NOT EXISTS idx_lessons_teacher ON lessons(teacher_id);
CREATE INDEX IF NOT EXISTS idx_assignments_room
    ON assignments(schedule_id, room_id, day, period);
"""

_SELECT = """
SELECT a.lesson_id, a.day, a.period,
       s.id, s.name, s.room_feature,
       t.id, t.name,
       g.id, g.name, g.size,
       r.id, r.name, r.capacity
FROM assignments a
JOIN lessons  l ON l.id = a.lesson_id
JOIN subjects s ON s.id = l.subject_id
JOIN teachers t ON t.id = l.teacher_id
JOIN groups   g ON g.id = l.group_id
JOIN rooms    r ON r.id = a.room_id
WHERE a.schedule_id = ?
"""


@dataclass(frozen=True)
class ScheduleInfo:
    """Сохранённое расписание без самих уроков."""

    id: int
    name: str
    created_at: datetime


class ScheduleStore:
    """Хранилище расписаний в одном файле SQLite.

    ``ScheduleStore(":memory:")`` — база в памяти, удобно для тестов.
    Можно использовать как контекстный менеджер, тогда соединение закроется само.
    """

    def __init__(self, path: str | PathLike[str] = "edtable.sqlite3"):
        self._conn = sqlite3.connect(path)
        self._conn.execute("PRAGMA foreign_keys = ON")
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            self._conn.close()
            raise RuntimeError(
                f"база создана более новой версией (схема {version}, умеем {SCHEMA_VERSION})"
            )
        with self._conn:
            self._conn.executescript(_SCHEMA)
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "ScheduleStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # --- запись ---

    def save(self, schedule: Schedule, name: str = "") -> int:
        """Сохраняет расписание целиком как новую версию и возвращает её id."""
        lessons = {a.lesson.id: a.lesson for a in schedule.assignments}
        if len(lessons) != len(schedule.assignments):
            raise ValueError("одно занятие поставлено в расписание несколько раз")

        with self._conn:
            self._upsert_reference(schedule)
            created_at = datetime.now(UTC).isoformat()
            cur = self._conn.execute(
                "INSERT INTO schedules (name, created_at) VALUES (?, ?)", (name, created_at)
            )
            schedule_id = cur.lastrowid
            self._conn.executemany(
                "INSERT INTO assignments (schedule_id, lesson_id, day, period, room_id)"
                " VALUES (?, ?, ?, ?, ?)",
                [
                    (schedule_id, a.lesson.id, a.slot.day, a.slot.period, a.room.id)
                    for a in schedule.assignments
                ],
            )
        # Без статистики планировщик выбирает класс через перебор всего расписания;
        # со статистикой — через idx_lessons_group / idx_lessons_teacher. Дёшево:
        # optimize сам ограничивает объём анализа.
        self._conn.execute("PRAGMA optimize = 0x10002")
        return schedule_id

    def delete(self, schedule_id: int) -> None:
        """Удаляет расписание; справочники остаются."""
        with self._conn:
            self._conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))

    def _upsert_reference(self, schedule: Schedule) -> None:
        lessons = {a.lesson.id: a.lesson for a in schedule.assignments}.values()
        rooms = {a.room.id: a.room for a in schedule.assignments}.values()
        teachers = {lesson.teacher.id: lesson.teacher for lesson in lessons}.values()
        groups = {lesson.group.id: lesson.group for lesson in lessons}.values()
        subjects = {lesson.subject.id: lesson.subject for lesson in lessons}.values()

        upsert = (
            "INSERT INTO {table} ({cols}) VALUES ({marks})"
            " ON CONFLICT(id) DO UPDATE SET {set}"
        )

        def run(table: str, cols: tuple[str, ...], rows: list[tuple]) -> None:
            sql = upsert.format(
                table=table,
                cols=", ".join(cols),
                marks=", ".join("?" * len(cols)),
                set=", ".join(f"{c} = excluded.{c}" for c in cols[1:]),
            )
            self._conn.executemany(sql, rows)

        run("teachers", ("id", "name"), [(t.id, t.name) for t in teachers])
        run("groups", ("id", "name", "size"), [(g.id, g.name, g.size) for g in groups])
        run("rooms", ("id", "name", "capacity"), [(r.id, r.name, r.capacity) for r in rooms])
        run(
            "subjects",
            ("id", "name", "room_feature"),
            [(s.id, s.name, s.room_feature) for s in subjects],
        )
        run(
            "lessons",
            ("id", "subject_id", "teacher_id", "group_id"),
            [(x.id, x.subject.id, x.teacher.id, x.group.id) for x in lessons],
        )
        self._conn.executemany(
            "DELETE FROM room_features WHERE room_id = ?", [(r.id,) for r in rooms]
        )
        self._conn.executemany(
            "INSERT INTO room_features (room_id, feature) VALUES (?, ?)",
            [(r.id, f) for r in rooms for f in sorted(r.features)],
        )

    # --- чтение ---

    def list_schedules(self) -> list[ScheduleInfo]:
        """Все сохранённые расписания, новые первыми."""
        rows = self._conn.execute(
            "SELECT id, name, created_at FROM schedules ORDER BY id DESC"
        ).fetchall()
        return [ScheduleInfo(i, n, datetime.fromisoformat(c)) for i, n, c in rows]

    def latest_id(self) -> int | None:
        row = self._conn.execute("SELECT max(id) FROM schedules").fetchone()
        return row[0]

    def load(self, schedule_id: int) -> Schedule:
        """Расписание целиком."""
        return self._load(schedule_id, "", ())

    def load_for_group(self, schedule_id: int, group_id: str) -> Schedule:
        """Только уроки одного класса."""
        return self._load(schedule_id, "AND l.group_id = ?", (group_id,))

    def load_for_teacher(self, schedule_id: int, teacher_id: str) -> Schedule:
        """Только уроки одного учителя."""
        return self._load(schedule_id, "AND l.teacher_id = ?", (teacher_id,))

    def load_for_room(self, schedule_id: int, room_id: str) -> Schedule:
        """Только уроки в одной аудитории."""
        return self._load(schedule_id, "AND a.room_id = ?", (room_id,))

    def _load(self, schedule_id: int, where: str, params: tuple) -> Schedule:
        exists = self._conn.execute("SELECT 1 FROM schedules WHERE id = ?", (schedule_id,))
        if not exists.fetchone():
            raise KeyError(f"нет расписания с id {schedule_id}")

        rows = self._conn.execute(
            f"{_SELECT} {where} ORDER BY a.day, a.period, g.id, a.lesson_id",
            (schedule_id, *params),
        ).fetchall()

        room_ids = {row[11] for row in rows}
        features: dict[str, set[str]] = {rid: set() for rid in room_ids}
        if room_ids:
            marks = ", ".join("?" * len(room_ids))
            for rid, feature in self._conn.execute(
                f"SELECT room_id, feature FROM room_features WHERE room_id IN ({marks})",
                tuple(room_ids),
            ):
                features[rid].add(feature)

        # Одинаковые сущности собираем один раз, как и в исходном расписании.
        subjects: dict[str, Subject] = {}
        teachers: dict[str, Teacher] = {}
        groups: dict[str, Group] = {}
        rooms: dict[str, Room] = {}
        schedule = Schedule()
        for row in rows:
            lid, day, period, sid, sname, sfeat, tid, tname = row[:8]
            gid, gname, gsize, rid, rname, rcap = row[8:]
            subject = subjects.setdefault(sid, Subject(sid, sname, sfeat))
            teacher = teachers.setdefault(tid, Teacher(tid, tname))
            group = groups.setdefault(gid, Group(gid, gname, gsize))
            room = rooms.setdefault(rid, Room(rid, rname, rcap, frozenset(features[rid])))
            lesson = Lesson(lid, subject, teacher, group)
            schedule.add(Assignment(lesson, TimeSlot(day, period), room))
        return schedule
