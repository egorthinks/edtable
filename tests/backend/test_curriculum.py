import sqlite3
from contextlib import closing

import pytest

from edtable.backend import BackendError, create_project, open_project


@pytest.fixture
def school(tmp_path):
    with create_project(tmp_path) as project:
        yield project


def example(school):
    group = school.classes.create({"name": "7А", "size": 20})
    subject = school.subjects.create({"name": "Алгебра"})
    teacher = school.teachers.create({"first_name": "Анна", "last_name": "Иванова"})
    load = school.curriculum.create(
        {"class_id": group.id, "subject_id": subject.id, "teacher_id": teacher.id, "hours": 4}
    )
    return group, subject, teacher, load


def test_weekly_plan_and_student_transfer(school, tmp_path):
    assert {e.field for e in school.validate_for_generation()} == {"curriculum", "rooms"}
    room = school.rooms.create({"number": "101"})
    group, subject, teacher, load = example(school)
    (issue,) = school.validate_for_generation()
    assert (issue.entity_id, issue.field) == (load.id, "teacher_id")
    school.teachers.update(teacher.id, {"subject_ids": [subject.id], "room_id": room.id})
    assert school.validate_for_generation() == []
    second = school.classes.create({"name": "7Б", "home_room_id": room.id})
    child = school.students.create(
        {"first_name": "Лев", "last_name": "Иванов", "class_id": group.id}
    )
    assert school.students.list(class_id=group.id) == [child]
    school.students.update(child.id, {"class_id": second.id})
    assert school.students.list(class_id=group.id) == []
    assert school.curriculum.list(class_id=second.id) == []
    with open_project(tmp_path) as another:
        assert another.students.list(class_id=second.id)[0].id == child.id
        assert another.curriculum.list(class_id=group.id) == [load]
        assert another.curriculum.update(load.id, {"hours": 3}).lesson_id(2) == load.lesson_id(2)
    with pytest.raises(BackendError) as err:
        school.teachers.delete(teacher.id)
    assert (err.value.code, err.value.related_ids) == ("in_use", [load.id])
    with pytest.raises(BackendError) as err:
        school.rooms.delete(room.id)
    assert set(err.value.related_ids) == {second.id, teacher.id}


def test_room_restrictions_are_directional_and_atomic(school):
    room = school.rooms.create({"number": "Химия"})
    subject = school.subjects.create({"name": "Химия", "allowed_room_ids": [room.id]})
    assert school.rooms.get(room.id).allowed_subject_ids == []
    school.rooms.update(room.id, {"allowed_subject_ids": [subject.id]})
    with pytest.raises(BackendError) as err:
        school.subjects.delete(subject.id)
    assert err.value.related_ids == [room.id]
    with pytest.raises(BackendError):
        school.subjects.update(subject.id, {"name": "X", "allowed_room_ids": ["unknown"]})
    assert school.subjects.get(subject.id) == subject
    school.rooms.update(room.id, {"allowed_subject_ids": []})
    school.subjects.delete(subject.id)
    school.rooms.delete(room.id)


def test_rule_scope_and_grid_conflicts(school):
    group, subject, teacher, load = example(school)
    slot = {"week": 1, "day": 5, "period": 10}
    room = school.rooms.create({"number": "1", "available_slots": [slot]})
    school.teachers.update(teacher.id, {"unavailable_slots": [slot]})
    pin = school.rules.create(
        {
            "kind": "pinned",
            "curriculum_id": load.id,
            "room_id": room.id,
            "params": {"ordinal": 4, "slot": slot},
        }
    )
    late = school.rules.create(
        {
            "kind": "late_lessons",
            "subject_id": subject.id,
            "params": {"periods": [10], "weight": 3},
        }
    )
    unavailable = school.rules.create(
        {
            "kind": "unavailable",
            "class_id": group.id,
            "params": {"slots": [slot]},
        }
    )
    with pytest.raises(BackendError) as err:
        school.settings.update({"periods": 8})
    assert set(err.value.related_ids) == {room.id, teacher.id, pin.id, late.id, unavailable.id}
    assert school.settings.get().periods == 10
    with pytest.raises(BackendError) as err:
        school.curriculum.update(load.id, {"hours": 3})
    assert err.value.related_ids == [pin.id]
    with pytest.raises(BackendError):
        school.rules.update(unavailable.id, {"teacher_id": teacher.id})
    assert school.rules.get(unavailable.id) == unavailable
    for rule in (pin, late, unavailable):
        school.rules.delete(rule.id)
    school.teachers.update(teacher.id, {"unavailable_slots": []})
    school.rooms.update(room.id, {"available_slots": []})
    assert school.settings.update({"periods": 8}).periods == 8
    with pytest.raises(BackendError):
        school.settings.update({"weeks": 2})


def test_wishes_owned_by_participant(school, tmp_path):
    group, subject, teacher, _ = example(school)
    assert school.wishes.get(group.id) == ""
    school.wishes.set(teacher.id, "Без окон")
    with open_project(tmp_path) as second:
        assert second.wishes.get(teacher.id) == "Без окон"
        second.wishes.set(teacher.id, "")
    assert school.wishes.get(teacher.id) == ""
    with pytest.raises(BackendError) as err:
        school.wishes.set(subject.id, "Ошибка")
    assert err.value.code == "not_found"


def test_v1_migration_preserves_data_and_checks_pair_first(tmp_path):
    from edtable.backend.project import METADATA, SCHOOL_SCHEMA

    for kind in ("school", "schedules"):
        with closing(sqlite3.connect(tmp_path / f"{kind}.sqlite")) as db, db:
            db.execute(METADATA)
            db.execute("INSERT INTO metadata VALUES (1, ?, ?, 1)", (kind, kind))
            if kind == "school":
                db.executescript(SCHOOL_SCHEMA)
                db.execute(
                    "INSERT INTO rooms (id, number, number_key) VALUES ('old', '101', '101')"
                )
                db.execute("UPDATE school_settings SET revision = 9")
    with pytest.raises(BackendError):
        open_project(tmp_path)
    with closing(sqlite3.connect(tmp_path / "school.sqlite")) as db:
        assert db.execute("SELECT schema_version FROM metadata").fetchone() == (1,)
    with closing(sqlite3.connect(tmp_path / "schedules.sqlite")) as db, db:
        db.execute("UPDATE metadata SET project_id = 'school'")
    # Конфликт в середине миграции должен откатить уже выполненные CREATE TABLE.
    with closing(sqlite3.connect(tmp_path / "school.sqlite")) as db, db:
        db.execute("CREATE TABLE teachers (note TEXT)")
    with pytest.raises(BackendError) as err:
        open_project(tmp_path)
    assert err.value.code == "storage_error"
    with closing(sqlite3.connect(tmp_path / "school.sqlite")) as db, db:
        assert db.execute("SELECT schema_version FROM metadata").fetchone() == (1,)
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name = 'subjects'").fetchone()
        db.execute("DROP TABLE teachers")
    with open_project(tmp_path) as migrated:
        assert migrated.rooms.get("old").number == "101"
        assert migrated.classes.list() == []
    with closing(sqlite3.connect(tmp_path / "school.sqlite")) as db:
        assert db.execute("SELECT schema_version FROM metadata").fetchone() == (2,)
        assert db.execute("SELECT revision FROM school_settings").fetchone() == (9,)
