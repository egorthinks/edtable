import time
from threading import Event

import pytest

from edtable.backend import BackendError, create_project, generation
from edtable.llm import WishParserError


@pytest.fixture
def project(tmp_path):
    with create_project(tmp_path) as school:
        yield school


def finish(project, run_id):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        run = project.get_run(run_id)
        if run.status not in {"queued", "running"}:
            return run
        time.sleep(0.01)
    pytest.fail("Расчёт не завершился")


def one_lesson(project):
    project.settings.update({"days": 1, "periods": 2})
    room = project.rooms.create({"number": "101"})
    subject = project.subjects.create({"name": "Алгебра"})
    group = project.classes.create({"name": "7А"})
    teacher = project.teachers.create(
        {
            "first_name": "Анна",
            "last_name": "Иванова",
            "subject_ids": [subject.id],
        }
    )
    load = project.curriculum.create(
        {
            "class_id": group.id,
            "subject_id": subject.id,
            "teacher_id": teacher.id,
            "hours": 1,
        }
    )
    return room, teacher, subject, load


@pytest.mark.parametrize(
    "restriction", ["room_slots", "room_subjects", "subject_rooms", "teacher_room"]
)
def test_unary_room_constraints(project, restriction):
    room, teacher, subject, load = one_lesson(project)
    other = project.rooms.create({"number": "102"})
    slot = {"week": 1, "day": 0, "period": 2}
    project.rules.create(
        {
            "kind": "pinned",
            "curriculum_id": load.id,
            "room_id": room.id,
            "params": {"ordinal": 1, "slot": slot},
        }
    )
    if restriction == "room_slots":
        project.rooms.update(room.id, {"available_slots": [dict(slot, period=1)]})
    elif restriction == "room_subjects":
        physics = project.subjects.create({"name": "Физика"})
        project.rooms.update(room.id, {"allowed_subject_ids": [physics.id]})
    elif restriction == "subject_rooms":
        project.subjects.update(subject.id, {"allowed_room_ids": [other.id]})
    else:
        project.teachers.update(teacher.id, {"room_id": other.id})
    (issue,) = project.validate_for_generation()
    assert (issue.code, issue.entity_id) == ("no_available_slot", load.id)
    run = finish(project, project.start_generation())
    assert (run.status, run.solver_status) == ("infeasible", "INFEASIBLE")
    assert run.diagnostics and not run.assignments


def test_snapshot_releases_database_and_parser_fallback(project, monkeypatch):
    room, teacher, _, load = one_lesson(project)
    project.wishes.set(teacher.id, "Без окон")
    entered, proceed = Event(), Event()

    def offline(*args):
        entered.set()
        assert proceed.wait(5)
        raise WishParserError("Сервер выключен")

    monkeypatch.setattr(generation.LMStudioParser, "parse", offline)
    run_id = project.start_generation({"parser": "lmstudio"})
    try:
        assert entered.wait(5)
        assert project.get_run(run_id).status == "running"
        project.rooms.update(room.id, {"number": "201"})
    finally:
        proceed.set()
    run = finish(project, run_id)
    assert run.status == "succeeded"
    assert run.assignments[0].room.name == "101"
    assert run.assignments[0].lesson.id == load.lesson_id(1)
    assert run.parser_name == "rules" and run.diagnostics[-1].code == "parser_fallback"
    new = finish(project, project.start_generation())
    assert new.source_revision == run.source_revision + 1
    assert new.assignments[0].room.name == "201"


def test_input_and_solver_status(project):
    run = finish(project, project.start_generation())
    assert run.status == "invalid_input"
    assert {e.field for e in run.diagnostics} == {"rooms", "curriculum"}
    for opts in ({"time_limit": float("nan")}, {"parser": "other"}, {"workers": False}):
        with pytest.raises(BackendError) as err:
            project.start_generation(opts)
        assert err.value.code == "invalid_field"
    one_lesson(project)
    timed = finish(project, project.start_generation({"time_limit": 1e-9, "workers": 1}))
    assert (timed.status, timed.solver_status) == ("no_result", "UNKNOWN")
    with pytest.raises(BackendError) as err:
        project.get_run("missing")
    assert err.value.code == "not_found"
