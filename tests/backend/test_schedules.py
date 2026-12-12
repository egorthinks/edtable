import os
import sqlite3
from contextlib import closing

import psutil
import pytest

from edtable.backend import BackendError, create_project, open_project
from helpers import read_xlsx


@pytest.fixture
def history(tmp_path):
    path = tmp_path / "school"
    with create_project(path) as school:
        group = school.classes.create({"name": "7/А"})
        other = school.classes.create({"name": "7:А"})
        empty = school.classes.create({"name": "Занятия"})
        student = school.students.create(
            {"first_name": "Лев", "last_name": "Иванов", "class_id": group.id}
        )
        room = school.rooms.create({"number": "001"})
        subject = school.subjects.create({"name": "{=Алгебра}"})
        teacher = school.teachers.create(
            {"first_name": "Анна", "last_name": "Иванова", "subject_ids": [subject.id]}
        )
        for g in (group, other):
            school.curriculum.create(
                {"class_id": g.id, "subject_id": subject.id, "teacher_id": teacher.id, "hours": 1}
            )
        run_id = school.start_generation()
    with open_project(path) as school:
        run = school.get_run(run_id)
        assert run.status == "succeeded", run.diagnostics
        assert not school.schedules.list_versions()[0].is_stale
        school.rooms.update(room.id, {"number": "999"})
        school.students.update(student.id, {"class_id": other.id})
    return path, run, group.id, teacher.id, room.id, student.id, empty.id


def test_version_and_filtered_reads_after_reopen(history):
    path, run, group, teacher, room, student, empty = history
    with open_project(path) as school:
        schedules = school.schedules
        (version,) = schedules.list_versions()
        assert version.project_id == school.id
        assert version.version_id == run.version_id and version.is_stale
        assert version.source_revision == run.source_revision
        rows = schedules.lessons(version.version_id, teacher_id=teacher)
        assert len(rows) == 2 and rows == schedules.lessons(version.version_id, room_id=room)
        selected = schedules.lessons(version.version_id, student_id=student)
        assert len(selected) == 1 and selected == schedules.lessons(
            version.version_id, class_id=group
        )
        assert selected[0].room_name == "001"
        assert schedules.lessons(version.version_id, class_id=empty) == []
        for filters, code in (
            ({}, "invalid_field"),
            ({"class_id": "missing"}, "not_found"),
            ({"class_id": group, "week": 2}, "invalid_field"),
            ({"teacher_id": teacher, "room_id": room}, "invalid_field"),
        ):
            with pytest.raises(BackendError) as err:
                schedules.lessons(version.version_id, **filters)
            assert err.value.code == code
        next_id = school.start_generation()
    with open_project(path) as school:
        assert len(school.schedules.list_versions()) == 2
        new = school.get_run(next_id)
        (row,) = school.schedules.lessons(new.version_id, student_id=student)
        assert row.room_name == "999" and row.class_id != group


@pytest.mark.parametrize("view", ["school", "class", "student", "teacher", "room", "empty"])
def test_export_contents(history, tmp_path, view):
    path, run, group, teacher, room, student, empty = history
    filters = {
        "school": {},
        "class": {"class_id": group},
        "student": {"student_id": student},
        "teacher": {"teacher_id": teacher},
        "room": {"room_id": room},
        "empty": {"class_id": empty},
    }
    with open_project(path) as school:
        book = school.schedules.export_xlsx(
            run.version_id, tmp_path / "schedule.xlsx", **filters[view]
        )
        selected = school.schedules.lessons(run.version_id, **(filters[view] or {"room_id": room}))
    sheets = read_xlsx(book)
    assert len(sheets) == (4 if view == "school" else 2)
    assert list(sheets)[-1] == "Занятия"
    table = sheets.pop("Занятия")
    for grid in sheets.values():
        assert [grid[f"{col}3"] for col in "ABCDEFG"] == "Урок Пн Вт Ср Чт Пт Сб".split()
    assert len(table) == 7 * (1 + len(selected))
    for i, row in enumerate(selected, 2):
        assert [table[f"{c}{i}"] for c in "CDEFG"] == [
            row.period,
            row.class_name,
            row.subject_name,
            row.teacher_name,
            row.room_name,
        ]
        grid = next(g for g in sheets.values() if view != "school" or g["A1"] == row.class_name)
        cell = grid[f"{chr(ord('B') + row.day)}{row.period + 3}"]
        assert "=Алгебра" in cell and run.version_id in grid["A2"]
        assert ("001" in cell) == (view != "room")
        assert ("Иванова" in cell) == (view != "teacher")
    if not selected:
        (grid,) = sheets.values()
        assert all(not isinstance(v, str) or "Алгебра" not in v for v in grid.values())


def test_statistics_before_and_after_report_support(history):
    path, run, *_ = history
    with closing(sqlite3.connect(path / "schedules.sqlite")) as db, db:
        db.execute("DROP TABLE version_reports")
    with open_project(path) as school:
        old = school.schedules.statistics(run.version_id)
        assert old.lessons == 2 and old.wishes is None
        run_id = school.start_generation()
    with open_project(path) as school:
        stats = school.schedules.statistics(school.get_run(run_id).version_id)
        assert stats.planned == stats.lessons == 2
        assert stats.violations == 0 and stats.wishes == []
        assert school.schedules.statistics(run.version_id) == old


def test_atomic_failures(history, tmp_path, monkeypatch):
    path, old_run, *_ = history
    with closing(sqlite3.connect(path / "schedules.sqlite")) as db, db:
        db.execute("""CREATE TRIGGER reject_lesson BEFORE INSERT ON lessons
                      BEGIN SELECT RAISE(ABORT, 'disk write failed'); END""")
    with open_project(path) as school:
        failed = school.start_generation()
    with open_project(path) as school:
        assert school.get_run(failed).status == "failed"
        (version,) = school.schedules.list_versions()
        assert version.version_id == old_run.version_id
        dest = tmp_path / "old.xlsx"
        dest.write_bytes(b"old")

        def locked(*args):
            raise PermissionError("locked")

        monkeypatch.setattr(os, "replace", locked)
        with pytest.raises(BackendError) as err:
            school.schedules.export_xlsx(version.version_id, dest)
        assert err.value.code == "storage_error" and dest.read_bytes() == b"old"
        assert list(tmp_path.glob("*.xlsx")) == [dest]


def test_recover_only_abandoned_runs(history):
    path, *_ = history
    process = psutil.Process()
    with closing(sqlite3.connect(path / "schedules.sqlite")) as db, db:
        for key, birth in (("live", process.create_time()), ("interrupted", 0)):
            db.execute(
                "INSERT INTO runs (id, status, pid, started_process) VALUES (?, 'running', ?, ?)",
                (key, process.pid, birth),
            )
    with open_project(path) as school:
        assert school.get_run("live").status == "running"
        lost = school.get_run("interrupted")
        assert lost.status == "failed" and lost.diagnostics[0].code == "interrupted"
