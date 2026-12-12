"""Проверка сохранённой недели по исходному сценарию генератора."""

import json
from collections import Counter
from pathlib import Path

import pytest

from edtable.backend import create_project, open_project
from edtable.llm import RuleParser
from edtable.pipeline import prepare
from edtable.scenario import load_scenario, parse_slot, parse_slots
from edtable.scheduler import Assignment, Schedule, TimeSlot, settle, validate
from edtable.scheduler.models import DAY_NAMES
from helpers import read_xlsx

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def slot_data(slot):
    return {"week": 1, "day": slot.day, "period": slot.period}


def add_rules(project, rules, ids, loads, slots):
    def add(kind, params, **owner):
        project.rules.create({"kind": kind, "params": params, **owner})

    for kind, field in (
        ("group_daily_limit", "class_id"),
        ("subject_daily_limit", "subject_id"),
        ("teacher_daily_limit", "teacher_id"),
    ):
        limits = rules[kind]
        if isinstance(limits, int):
            limits = {"default": limits}
        for key, limit in limits.items():
            owner = {} if key == "default" else {field: ids[key]}
            add(kind, {"limit": limit}, **owner)
    for key, kind in (
        ("group_gap_penalty", "group_gaps"),
        ("teacher_gap_penalty", "teacher_gaps"),
        ("split_lessons_penalty", "split_lessons"),
    ):
        if key in rules:
            add(kind, {"weight": rules[key]})
    for key in rules.get("double_lessons", []):
        add("double_lessons", {}, subject_id=ids[key])
    if late := rules.get("late_lessons"):
        for key in late["subjects"]:
            add(
                "late_lessons",
                {"periods": late["periods"], "weight": late["penalty"]},
                subject_id=ids[key],
            )
    for rule in rules.get("unavailable", []):
        busy = [slot_data(s) for text in rule["slots"] for s in parse_slots(text, slots)]
        add("unavailable", {"slots": busy}, teacher_id=ids[rule["who"]])
    ordinals = Counter()
    for pin in rules.get("pinned", []):
        key = pin["group"], pin["subject"]
        ordinals[key] += 1
        add(
            "pinned",
            {"ordinal": ordinals[key], "slot": slot_data(parse_slot(pin["slot"], slots))},
            curriculum_id=loads[key].id,
            room_id=ids[pin["room"]],
        )


def fill_school(project, data, slots):
    days, periods = data["grid"]["days"], data["grid"]["periods"]
    assert tuple(days) == DAY_NAMES[: len(days)]
    project.settings.update({"days": len(days), "periods": periods})
    rooms = {
        r["id"]: project.rooms.create(
            {
                "number": r.get("name", r["id"]),
                "capacity": r["capacity"],
                "features": r.get("features", []),
            }
        ).id
        for r in data["rooms"]
    }
    subjects = {
        s["id"]: project.subjects.create(
            {"name": s["name"], "room_feature": s.get("room_feature")}
        ).id
        for s in data["subjects"]
    }
    home_rooms = data["rules"].get("home_rooms", {})
    groups = {
        g["id"]: project.classes.create(
            {
                "name": g["name"],
                "size": g["size"],
                "home_room_id": rooms.get(home_rooms.get(g["id"])),
            }
        ).id
        for g in data["groups"]
    }
    teachers = {}
    for teacher in data["teachers"]:
        last, first, patronymic = teacher["name"].split()
        taught = {
            subjects[e["subject"]] for e in data["curriculum"] if e["teacher"] == teacher["id"]
        }
        teachers[teacher["id"]] = project.teachers.create(
            {
                "last_name": last,
                "first_name": first,
                "patronymic": patronymic,
                "subject_ids": sorted(taught),
            }
        ).id
    loads = {}
    lessons = {}
    for entry in data["curriculum"]:
        group, subject = entry["group"], entry["subject"]
        load = project.curriculum.create(
            {
                "teacher_id": teachers[entry["teacher"]],
                "subject_id": subjects[subject],
                "class_id": groups[group],
                "hours": entry["hours"],
            }
        )
        loads[group, subject] = load
        for n in range(1, load.hours + 1):
            lessons[load.lesson_id(n)] = f"{group}-{subject}-{n}"
    owners = {**groups, **teachers}
    for who, text in data["wishes"].items():
        project.wishes.set(owners[who], text)
    # В примерах генератора нет поимённых списков учеников.
    student = project.students.create(
        {"first_name": "Ученик", "last_name": "Тестовый", "class_id": next(iter(groups.values()))}
    )
    add_rules(project, data["rules"], {**owners, **subjects, **rooms}, loads, slots)
    return groups, subjects, teachers, rooms, lessons, student


@pytest.mark.parametrize("name", ["school", "tight", "realistic"])
def test_saved_week_matches_generator_example(tmp_path, name):
    source = EXAMPLES / f"{name}.json"
    scenario = load_scenario(source)
    problem = scenario.problem
    path = tmp_path / name
    with create_project(path) as project:
        groups, subjects, teachers, rooms, lesson_ids, student = fill_school(
            project, json.loads(source.read_text(encoding="utf-8")), problem.slots
        )
        assert project.validate_for_generation() == []
        run_id = project.start_generation({"parser": "rules", "time_limit": 30, "fairness": 3})

    with open_project(path) as project:
        run = project.get_run(run_id)
        assert run.status == "succeeded", [(e.code, e.message) for e in run.diagnostics]
        (version,) = project.schedules.list_versions()
        assert version.version_id == run.version_id and not version.is_stale
        assert run.solver_status in {"FEASIBLE", "OPTIMAL"} and run.parser_name == "rules"

        def view(**owner):
            return project.schedules.lessons(version.version_id, **owner)

        rows = [r for group in groups.values() for r in view(class_id=group)]
        assert Counter(r.lesson_id for r in rows) == Counter(lesson_ids.keys())
        assert view(student_id=student.id) == view(class_id=student.class_id)
        for field, owners in (("teacher_id", teachers), ("room_id", rooms)):
            for owner in owners.values():
                assert set(view(**{field: owner})) == {
                    r for r in rows if getattr(r, field) == owner
                }
        book = project.schedules.export_xlsx(version.version_id, path / f"{name}.xlsx")

    if name == "realistic":
        check_conflicting_pins(path, version, rows, teachers["ivanova"], subjects["rus"])

    original = {lesson.id: lesson for lesson in problem.lessons}
    room_by_id = {rooms[r.id]: r for r in problem.rooms}
    schedule = Schedule()
    for r in rows:
        lesson = original[lesson_ids[r.lesson_id]]
        assert (r.class_id, r.subject_id, r.teacher_id) == (
            groups[lesson.group.id],
            subjects[lesson.subject.id],
            teachers[lesson.teacher.id],
        )
        slot = TimeSlot(r.day, r.period)
        assert r.week == 1 and slot in problem.slots
        schedule.add(Assignment(lesson, slot, room_by_id[r.room_id]))
    assert Counter(a.lesson for a in schedule.assignments) == Counter(problem.lessons)
    report = validate(schedule, problem.constraints)
    assert report.is_valid, [v.message for v in report.hard_violations]
    prepared = prepare(problem, scenario.wishes, RuleParser())
    points = [a.points for a in settle(prepared.problem.bids, schedule).values()]
    score = sum(points) + 3 * min(points) - report.penalty
    assert run.objective <= score <= run.bound
    if run.solver_status == "OPTIMAL":
        assert score == run.objective == run.bound

    sheets = read_xlsx(book)
    table = sheets.pop("Занятия")
    assert set(sheets) == {g.name for g in problem.groups}
    assert len(table) == 7 * (1 + len(rows))
    actual = Counter(tuple(table[f"{c}{i}"] for c in "ABCDEFG") for i in range(2, len(rows) + 2))
    days = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница")
    expected = Counter()
    for a in schedule.assignments:
        lesson, room = a.lesson, a.room
        expected[
            1,
            days[a.slot.day],
            a.slot.period,
            lesson.group.name,
            lesson.subject.name,
            lesson.teacher.name,
            room.name,
        ] += 1
        cell = sheets[lesson.group.name][f"{chr(ord('B') + a.slot.day)}{a.slot.period + 3}"]
        assert cell == f"{lesson.subject.name}\n{lesson.teacher.name}\nкаб. {room.name}"
    assert actual == expected


def check_conflicting_pins(path, previous, rows, teacher_id, subject_id):
    with open_project(path) as project:
        loads = [
            e
            for e in project.curriculum.list()
            if e.teacher_id == teacher_id and e.subject_id == subject_id
        ]
        assert len({e.class_id for e in loads}) == 2
        for load in loads:
            project.rules.create(
                {
                    "kind": "pinned",
                    "curriculum_id": load.id,
                    "params": {"ordinal": 1, "slot": slot_data(TimeSlot(2, 3))},
                }
            )
        assert project.validate_for_generation() == []
        run_id = project.start_generation()
    with open_project(path) as project:
        failed = project.get_run(run_id)
        assert (failed.status, failed.solver_status, failed.version_id) == (
            "infeasible",
            "INFEASIBLE",
            None,
        )
        (version,) = project.schedules.list_versions()
        assert version.version_id == previous.version_id and version.is_stale
        for group in project.classes.list():
            assert project.schedules.lessons(version.version_id, class_id=group.id) == [
                r for r in rows if r.class_id == group.id
            ]
