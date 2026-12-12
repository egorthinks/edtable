from __future__ import annotations

import sqlite3
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass

from edtable.scenario import Scenario
from edtable.scheduler import Group, Lesson, Room, SchedulingProblem, Subject, Teacher, TimeSlot
from edtable.scheduler.constraints import (
    DEFAULT_HARD_CONSTRAINTS,
    DoubleLessons,
    GroupDailyLimit,
    GroupGaps,
    HomeRoom,
    LateLessons,
    Pinned,
    RoomAccess,
    SplitLessons,
    SubjectDailyLimit,
    TeacherDailyLimit,
    TeacherGaps,
    UnaryConstraint,
    Unavailable,
)

from . import catalog, store
from .errors import BackendError, storage_errors
from .planning import Grid, Rules, Settings, readiness
from .rooms import RoomCard, Rooms


@dataclass(frozen=True)
class SchoolWeek:
    grid: Grid
    rooms: list[RoomCard]
    teachers: list[catalog.Teacher]
    classes: list[catalog.SchoolClass]
    students: list[catalog.Student]
    subjects: list[catalog.Subject]
    curriculum: list[catalog.CurriculumEntry]
    rules: list[catalog.Rule]
    wishes: dict[str, str]


def snapshot(db, project_id):
    with storage_errors(), db:
        db.execute("BEGIN")
        if db.execute("SELECT project_id FROM metadata").fetchone()[0] != project_id:
            raise BackendError("invalid_project", "Открыт другой проект")
        revision = db.execute("SELECT revision FROM school_settings").fetchone()[0]
        issues = readiness(db)
        if issues:
            return revision, None, issues
        rooms = Rooms(db)
        wishes = db.execute(
            "SELECT id, wish FROM classes WHERE wish != '' UNION ALL "
            "SELECT id, wish FROM teachers WHERE wish != ''"
        )
        return (
            revision,
            SchoolWeek(
                Settings(db).get(),
                [rooms.get(r.id) for r in rooms.list()],
                catalog.Catalog(db, "teachers").list(),
                catalog.Catalog(db, "classes").list(),
                catalog.Catalog(db, "students").list(),
                catalog.Catalog(db, "subjects").list(),
                catalog.Catalog(db, "curriculum").list(),
                Rules(db).list(),
                dict(wishes),
            ),
            [],
        )


def read_week(path, project_id):
    uri = (path / "school.sqlite").as_uri() + "?mode=ro"
    with storage_errors(), closing(sqlite3.connect(uri, uri=True)) as db:
        store.configure_school(db)
        return snapshot(db, project_id)


def validate_week(db, project_id):
    _, week, issues = snapshot(db, project_id)
    if issues:
        return issues
    problem = build_scenario(week).problem
    unary = [c for c in problem.constraints if isinstance(c, UnaryConstraint)]
    for lesson in problem.lessons:
        if not any(
            all(c.allows(lesson, slot, room) for c in unary)
            for slot in problem.slots
            for room in problem.rooms
        ):
            load_id, _, ordinal = lesson.id.rpartition("-")
            issues.append(
                BackendError(
                    "no_available_slot",
                    f"Для занятия №{ordinal} нет подходящих кабинета и времени",
                    entity_id=load_id,
                )
            )
    return issues


def _slot(value):
    return TimeSlot(value["day"], value["period"])


def _rules(week, loads):
    limits = defaultdict(dict)
    daily = {
        "group_daily_limit": (GroupDailyLimit, "class_id"),
        "teacher_daily_limit": (TeacherDailyLimit, "teacher_id"),
        "subject_daily_limit": (SubjectDailyLimit, "subject_id"),
    }
    soft = {"group_gaps": GroupGaps, "teacher_gaps": TeacherGaps, "split_lessons": SplitLessons}
    for rule in week.rules:
        p = rule.params
        if rule.kind in daily:
            owner = getattr(rule, daily[rule.kind][1])
            values = limits[rule.kind]
            values[owner] = min(values.get(owner, p["limit"]), p["limit"])
        elif rule.kind in soft:
            yield soft[rule.kind](p["weight"])
        elif rule.kind == "pinned":
            yield Pinned(
                loads[rule.curriculum_id].lesson_id(p["ordinal"]), _slot(p["slot"]), rule.room_id
            )
        elif rule.kind == "unavailable":
            yield Unavailable(rule.teacher_id or rule.class_id, map(_slot, p["slots"]))
        elif rule.kind == "double_lessons":
            yield DoubleLessons([rule.subject_id])
        elif rule.kind == "late_lessons":
            yield LateLessons([rule.subject_id], p["periods"], p["weight"])
        else:
            raise BackendError("invalid_rule", "Неизвестный тип правила", entity_id=rule.id)
    for kind, values in limits.items():
        yield daily[kind][0](values.pop(None, week.grid.periods), values)


def build_scenario(week):
    rooms = tuple(Room(r.id, r.number, r.capacity or 0, frozenset(r.features)) for r in week.rooms)
    subjects = {s.id: Subject(s.id, s.name, s.room_feature) for s in week.subjects}
    groups = {c.id: Group(c.id, c.name, c.size) for c in week.classes}
    teachers = {
        t.id: Teacher(t.id, " ".join(filter(None, (t.last_name, t.first_name, t.patronymic))))
        for t in week.teachers
    }
    loads = {entry.id: entry for entry in week.curriculum}
    slots = tuple(
        TimeSlot(day, period)
        for day in range(week.grid.days)
        for period in range(1, week.grid.periods + 1)
    )
    lessons = tuple(
        Lesson(
            entry.lesson_id(n),
            subjects[entry.subject_id],
            teachers[entry.teacher_id],
            groups[entry.class_id],
        )
        for entry in week.curriculum
        for n in range(1, entry.hours + 1)
    )
    constraints = list(DEFAULT_HARD_CONSTRAINTS)
    constraints.append(
        RoomAccess(
            {
                r.id: frozenset(map(_slot, r.available_slots))
                for r in week.rooms
                if r.available_slots
            },
            {r.id: frozenset(r.allowed_subject_ids) for r in week.rooms if r.allowed_subject_ids},
            {s.id: frozenset(s.allowed_room_ids) for s in week.subjects if s.allowed_room_ids},
            {t.id: t.room_id for t in week.teachers if t.room_id},
        )
    )
    constraints.extend(HomeRoom(c.id, c.home_room_id) for c in week.classes if c.home_room_id)
    constraints.extend(
        Unavailable(t.id, map(_slot, t.unavailable_slots))
        for t in week.teachers
        if t.unavailable_slots
    )
    constraints.extend(_rules(week, loads))
    problem = SchedulingProblem(lessons, rooms, slots, tuple(constraints))
    owners = {o.id for o in (*problem.teachers, *problem.groups)}
    return Scenario(problem, {k: v for k, v in week.wishes.items() if k in owners})
