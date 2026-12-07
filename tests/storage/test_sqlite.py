import pytest

from edtable.scheduler import Assignment, Group, Lesson, Room, Schedule, Subject, Teacher, TimeSlot
from edtable.storage import ScheduleStore


@pytest.fixture
def store():
    with ScheduleStore(":memory:") as s:
        yield s


@pytest.fixture
def week():
    """Два класса, два учителя, две аудитории, одна из них с оснащением."""
    math_t, rus_t = Teacher("math_t", "Математик"), Teacher("rus_t", "Русист")
    a5, b5 = Group("g1", "5А", 20), Group("g2", "5Б", 22)
    math, chem = Subject("math", "Математика"), Subject("chem", "Химия", room_feature="lab")
    rus = Subject("rus", "Русский")
    r101, lab = Room("r1", "101", 30), Room("lab", "Лаборатория", 25, frozenset({"lab", "gas"}))
    return Schedule(
        [
            Assignment(Lesson("l1", math, math_t, a5), TimeSlot(0, 1), r101),
            Assignment(Lesson("l2", rus, rus_t, a5), TimeSlot(0, 2), r101),
            Assignment(Lesson("l3", chem, math_t, a5), TimeSlot(1, 1), lab),
            Assignment(Lesson("l4", rus, rus_t, b5), TimeSlot(0, 1), lab),
            Assignment(Lesson("l5", math, math_t, b5), TimeSlot(0, 2), lab),
        ]
    )


def by_lesson(schedule: Schedule) -> dict[str, Assignment]:
    return {a.lesson.id: a for a in schedule.assignments}


def test_roundtrip_keeps_everything(store, week):
    sid = store.save(week, "базовое")

    assert by_lesson(store.load(sid)) == by_lesson(week)


def test_room_features_survive(store, week):
    sid = store.save(week)

    lab = by_lesson(store.load(sid))["l3"].room
    assert lab.features == frozenset({"lab", "gas"})
    assert by_lesson(store.load(sid))["l3"].lesson.subject.room_feature == "lab"


@pytest.mark.parametrize(
    ("method", "owner", "expected"),
    [
        ("load_for_group", "g1", {"l1", "l2", "l3"}),
        ("load_for_group", "g2", {"l4", "l5"}),
        ("load_for_teacher", "math_t", {"l1", "l3", "l5"}),
        ("load_for_teacher", "rus_t", {"l2", "l4"}),
        ("load_for_room", "lab", {"l3", "l4", "l5"}),
    ],
)
def test_partial_load_matches_in_memory_filter(store, week, method, owner, expected):
    sid = store.save(week)

    loaded = getattr(store, method)(sid, owner)

    assert set(by_lesson(loaded)) == expected
    assert by_lesson(loaded) == {k: v for k, v in by_lesson(week).items() if k in expected}


def test_partial_load_is_sorted_by_time(store, week):
    sid = store.save(week)

    slots = [a.slot for a in store.load_for_group(sid, "g1").assignments]

    assert slots == sorted(slots)


def test_loaded_schedule_works_with_schedule_helpers(store, week):
    sid = store.save(week)

    loaded = store.load_for_teacher(sid, "math_t")

    assert loaded.periods_by_day("math_t") == week.periods_by_day("math_t")


def test_unknown_owner_gives_empty_schedule(store, week):
    sid = store.save(week)

    assert store.load_for_group(sid, "nobody").assignments == []


def test_unknown_schedule_raises(store):
    with pytest.raises(KeyError):
        store.load(42)


def test_versions_are_independent(store, week):
    first = store.save(week, "базовое")
    moved = week.copy()
    old = moved.assignments[0]
    moved.assignments[0] = Assignment(old.lesson, TimeSlot(4, 6), old.room)
    second = store.save(moved, "после биржи")

    assert by_lesson(store.load(first))["l1"].slot == TimeSlot(0, 1)
    assert by_lesson(store.load(second))["l1"].slot == TimeSlot(4, 6)
    assert [info.name for info in store.list_schedules()] == ["после биржи", "базовое"]
    assert store.latest_id() == second


def test_reference_data_is_updated_on_save(store, week):
    store.save(week)
    renamed = Teacher("math_t", "Петрова И. С.")
    old = week.assignments[0]
    lesson = Lesson(old.lesson.id, old.lesson.subject, renamed, old.lesson.group)
    sid = store.save(Schedule([Assignment(lesson, old.slot, old.room)]))

    assert store.load(sid).assignments[0].lesson.teacher.name == "Петрова И. С."


def test_room_features_are_replaced_not_merged(store, week):
    store.save(week)
    lab = Room("lab", "Лаборатория", 25, frozenset({"lab"}))
    old = week.assignments[2]
    sid = store.save(Schedule([Assignment(old.lesson, old.slot, lab)]))

    assert store.load(sid).assignments[0].room.features == frozenset({"lab"})


def test_delete_removes_only_that_schedule(store, week):
    first, second = store.save(week), store.save(week)

    store.delete(first)

    assert [info.id for info in store.list_schedules()] == [second]
    assert len(store.load(second).assignments) == 5
    with pytest.raises(KeyError):
        store.load(first)


def test_duplicate_lesson_is_rejected(store, week):
    week.add(week.assignments[0])

    with pytest.raises(ValueError):
        store.save(week)
    assert store.list_schedules() == []


def test_empty_schedule(store):
    sid = store.save(Schedule(), "пустое")

    assert store.load(sid).assignments == []


def test_data_persists_in_file(tmp_path, week):
    path = tmp_path / "edtable.sqlite3"
    with ScheduleStore(path) as s:
        sid = s.save(week)

    with ScheduleStore(path) as s:
        assert by_lesson(s.load_for_group(sid, "g2")) == {
            k: v for k, v in by_lesson(week).items() if k in {"l4", "l5"}
        }


def test_newer_schema_is_refused(tmp_path):
    import sqlite3

    path = tmp_path / "future.sqlite3"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA user_version = 999")
    conn.close()

    with pytest.raises(RuntimeError):
        ScheduleStore(path)


@pytest.mark.parametrize(
    ("column", "owner", "index"),
    [("group_id", "g1", "idx_lessons_group"), ("teacher_id", "t1", "idx_lessons_teacher")],
)
def test_partial_load_uses_index(store, column, owner, index):
    """На школе реального размера выборка по участнику не читает всё расписание.

    На паре уроков SQLite законно предпочитает перебор, поэтому данных побольше.
    """
    subject, room = Subject("s", "Предмет"), Room("r", "101")
    teachers = [Teacher(f"t{i}", f"Учитель {i}") for i in range(60)]
    groups = [Group(f"g{i}", f"Класс {i}") for i in range(30)]
    big = Schedule(
        [
            Assignment(
                Lesson(f"l{i}", subject, teachers[i % 60], groups[i % 30]),
                TimeSlot(i % 5, i % 7 + 1),
                room,
            )
            for i in range(1000)
        ]
    )
    for _ in range(3):
        sid = store.save(big)

    plan = store._conn.execute(
        "EXPLAIN QUERY PLAN SELECT a.lesson_id FROM assignments a"
        f" JOIN lessons l ON l.id = a.lesson_id WHERE a.schedule_id = ? AND l.{column} = ?",
        (sid, owner),
    ).fetchall()

    assert any(index in row[-1] for row in plan), plan
