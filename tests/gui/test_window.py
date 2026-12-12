import os
import subprocess
import sys
import time
from pathlib import Path
from textwrap import dedent

import pytest
from gui.tree_classes import Node

SLOT = {"week": 1, "day": 0, "period": 2}


def tree_texts(window):
    return {item.text(0) for item in window.iter_items()}


def open_new(window, path):
    window.dialogs.directory = str(path)
    window.create_project_action()
    assert window.project is not None, window.dialogs.errors


def test_new_project_shows_path_and_empty_catalogs(window, tmp_path):
    open_new(window, tmp_path / "school")

    assert str(window.project.path) in window.project_label.text()
    assert {"Кабинеты", "Предметы", "Учителя", "Классы", "Правила"} <= tree_texts(window)
    # Тестовых объектов в обычном запуске нет.
    for folder in ("rooms", "subjects", "teachers", "classes", "rules"):
        assert window.find_item(Node(folder)).childCount() == 0


def test_room_card_survives_reopen(window, tmp_path, process):
    path = tmp_path / "school"
    open_new(window, path)

    window.open_draft("rooms")
    form = window.forms["rooms"]
    assert form.is_draft and window.project.rooms.list() == []
    form.number.setText("001")
    form.capacity.setText("25")
    form.only_selected.setChecked(True)
    form.grid.set_slots([SLOT])
    assert form.save()
    process()
    assert "001" in tree_texts(window)
    room_id = form.entity_id

    window.close_project_action()
    assert window.project is None
    window.dialogs.directory = str(path)
    window.open_project_action()

    room = window.project.rooms.get(room_id)
    assert (room.number, room.capacity, room.available_slots) == ("001", 25, [SLOT])
    window.select_node(Node("rooms", room_id))
    assert window.forms["rooms"].number.text() == "001"
    assert window.forms["rooms"].only_selected.isChecked()


def test_update_sends_only_changed_fields(window, tmp_path, monkeypatch):
    open_new(window, tmp_path / "school")
    room = window.project.rooms.create({"number": "101", "features": ["lab"]})
    window.refresh_tree()
    window.select_node(Node("rooms", room.id))
    form = window.forms["rooms"]
    calls = []
    original = window.project.rooms.update
    monkeypatch.setattr(
        window.project.rooms, "update", lambda i, c: calls.append(c) or original(i, c)
    )

    form.capacity.setText("30")
    assert form.save()

    assert calls == [{"capacity": 30}]
    assert window.project.rooms.get(room.id).features == ["lab"]


def test_duplicate_keeps_draft_values(window, tmp_path):
    open_new(window, tmp_path / "school")
    window.project.rooms.create({"number": "001"})
    window.refresh_tree()

    window.open_draft("rooms")
    form = window.forms["rooms"]
    form.number.setText("001")
    form.capacity.setText("30")

    assert not form.save()
    assert form.is_draft
    assert form.number.text() == "001" and form.capacity.text() == "30"
    assert form.error_field == "number" and form.error_label.text()
    assert len(window.project.rooms.list()) == 1


def test_leaving_dirty_form_can_stay(window, tmp_path):
    open_new(window, tmp_path / "school")
    room = window.project.rooms.create({"number": "101"})
    window.refresh_tree()
    window.select_node(Node("rooms", room.id))
    form = window.forms["rooms"]
    form.number.setText("102")

    window.dialogs.unsaved_answer = "stay"
    window.select_node(Node("settings"))

    assert window.FileEditor.currentWidget() is form
    assert form.number.text() == "102"
    assert window.project.rooms.get(room.id).number == "101"


def test_delete_in_use_keeps_card(window, tmp_path):
    open_new(window, tmp_path / "school")
    p = window.project
    subject = p.subjects.create({"name": "Алгебра"})
    teacher = p.teachers.create(
        {"first_name": "Анна", "last_name": "Иванова", "subject_ids": [subject.id]}
    )
    group = p.classes.create({"name": "7А", "size": 20})
    p.curriculum.create(
        {"class_id": group.id, "subject_id": subject.id, "teacher_id": teacher.id, "hours": 4}
    )
    window.refresh_tree()
    window.select_node(Node("teachers", teacher.id))

    assert not window.delete_entity("teachers", teacher.id)

    assert p.teachers.get(teacher.id)
    assert window.FileEditor.currentWidget() is window.forms["teachers"]
    title, text = window.dialogs.errors[-1]
    assert "Нагрузка" in text and "7А" in text


def test_wish_is_saved_separately(window, tmp_path):
    open_new(window, tmp_path / "school")
    group = window.project.classes.create({"name": "5А", "size": 25})
    window.refresh_tree()
    window.select_node(Node("classes", group.id))
    form = window.forms["classes"]

    form.wish.text.setPlainText("Без уроков после шестого")
    assert form.extra_dirty() and not form.is_dirty()
    assert form.wish.save()

    assert window.project.wishes.get(group.id) == "Без уроков после шестого"


def test_saving_teacher_keeps_pending_wish(window, tmp_path, process):
    open_new(window, tmp_path / "school")
    teacher = window.project.teachers.create({"first_name": "Анна", "last_name": "Иванова"})
    window.refresh_tree()
    window.select_node(Node("teachers", teacher.id))
    form = window.forms["teachers"]
    form.first_name.setText("Мария")
    form.wish.text.setPlainText("Без окон")
    form.save_button.click()
    process()

    assert window.project.teachers.get(teacher.id).first_name == "Мария"
    assert window.project.wishes.get(teacher.id) == ""
    assert form.wish.text.toPlainText() == "Без окон"

    form.last_name.setText("Петрова")
    window.dialogs.unsaved_answer = "save"
    window.select_node(Node("settings"))
    assert window.FileEditor.currentWidget() is window.forms["settings"]
    assert window.project.teachers.get(teacher.id).last_name == "Петрова"
    assert window.project.wishes.get(teacher.id) == "Без окон"


def test_empty_project_shows_missing_data(window, tmp_path):
    open_new(window, tmp_path / "school")

    window.run_generation()

    assert not window.runner.active
    title, _, messages = window.dialogs.diagnostics_shown[-1]
    assert messages


def test_demo_versions_and_statistics(window, tmp_path, monkeypatch, qapp):
    from gui.demo import QStandardPaths
    from gui.statistics_dialog import StatisticsDialog

    monkeypatch.setattr(QStandardPaths, "writableLocation", lambda key: str(tmp_path))
    window.demo_action.trigger()
    project = window.project
    assert project.path.is_relative_to(tmp_path)
    page = window.schedule_page
    assert window.FileEditor.currentWidget() is page
    assert page.filled_cells() == 28
    latest, original = project.schedules.list_versions()
    page.versions.setCurrentIndex(1)
    seen = []

    def inspect(dialog):
        seen.append((dialog.versions.currentData(), dialog.summary.text()))
        dialog.versions.setCurrentIndex(0)
        seen.append((dialog.versions.currentData(), dialog.summary.text()))

    monkeypatch.setattr(StatisticsDialog, "exec_", inspect)
    window.stats_action.trigger()
    assert seen[0][0] == original.version_id and "20 из 21" in seen[0][1]
    assert seen[1][0] == latest.version_id and "21 из 21" in seen[1][1]
    before = project.schedules.statistics(original.version_id)
    teacher = project.teachers.list()[0]
    project.wishes.set(teacher.id, "Без окон")
    window.run_generation()
    wait_run(window, qapp)
    new, *_ = project.schedules.list_versions()
    assert new.version_id != latest.version_id
    assert project.schedules.statistics(new.version_id).lessons == 112
    assert project.schedules.statistics(original.version_id) == before
    window.demo_action.trigger()
    assert window.project.path != project.path
    assert project.path.exists()
    assert len(window.project.schedules.list_versions()) == 2


def fill_school(project):
    project.settings.update({"days": 2, "periods": 3})
    room = project.rooms.create({"number": "101", "capacity": 30})
    subject = project.subjects.create({"name": "Алгебра"})
    teacher = project.teachers.create(
        {"first_name": "Анна", "last_name": "Иванова", "subject_ids": [subject.id]}
    )
    group = project.classes.create({"name": "7А", "size": 20})
    project.students.create({"first_name": "Пётр", "last_name": "Сидоров", "class_id": group.id})
    load = project.curriculum.create(
        {"class_id": group.id, "subject_id": subject.id, "teacher_id": teacher.id, "hours": 4}
    )
    project.rules.create(
        {
            "kind": "pinned",
            "curriculum_id": load.id,
            "params": {"ordinal": 1, "slot": {"week": 1, "day": 1, "period": 3}},
        }
    )
    return room, teacher, group


@pytest.mark.skipif(sys.platform != "win32", reason="Порядок загрузки DLL на Windows")
def test_first_solve_after_gui_startup(tmp_path):
    from edtable.backend import create_project

    path = tmp_path / "school"
    with create_project(path) as project:
        fill_school(project)

    # В процессе pytest солвер уже загружен при сборе тестов. Запускаем новый
    # интерпретатор с тем же первым импортом, что и при python -m gui.
    script = dedent("""
        import sys
        from gui.__main__ import QtWidgets
        from edtable.backend import open_project

        app = QtWidgets.QApplication([])
        with open_project(sys.argv[1]) as project:
            run_id = project.start_generation()
        with open_project(sys.argv[1]) as project:
            run = project.get_run(run_id)
            assert run.status == "succeeded", run.diagnostics
    """)
    root = Path(__file__).resolve().parents[2]
    subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", script, str(path)],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root / "src"), "QT_QPA_PLATFORM": "offscreen"},
        timeout=60,
        check=True,
    )


def wait_run(window, qapp):
    deadline = time.monotonic() + 60
    while window.runner.active:
        if time.monotonic() > deadline:
            pytest.fail("Расчёт не завершился")
        qapp.processEvents()
        time.sleep(0.02)
    qapp.processEvents()


def test_run_view_and_export(window, tmp_path, qapp):
    open_new(window, tmp_path / "school")
    room, teacher, group = fill_school(window.project)
    window.refresh_tree()

    window.run_generation()
    assert window.runner.active
    assert not window.run_action.isEnabled()
    wait_run(window, qapp)

    assert window.run_action.isEnabled()
    assert window.dialogs.infos, window.dialogs.diagnostics_shown
    versions = window.project.schedules.list_versions()
    assert len(versions) == 1
    page = window.schedule_page
    assert window.FileEditor.currentWidget() is page
    assert page.version().version_id == versions[0].version_id

    page.owner_kind.setCurrentIndex(page.owner_kind.findData("class_id"))
    page.owner.set_value(group.id)
    page.show_selected()
    assert len(page.lessons) == 4 and page.filled_cells() == 4
    assert any(
        lesson.day == 1 and lesson.period == 3 for lesson in page.lessons
    ), "закреплённый урок не на месте"

    page.owner_kind.setCurrentIndex(page.owner_kind.findData("student_id"))
    page.show_selected()
    assert len(page.lessons) == 4

    whole = tmp_path / "school.xlsx"
    window.dialogs.save_path = str(whole)
    page.export_all()
    assert whole.exists()
    assert whole.name in window.dialogs.infos[-1][1]

    one = tmp_path / "student.xlsx"
    window.dialogs.save_path = str(one)
    page.export_selected()
    assert one.exists()


def test_infeasible_run_keeps_previous_version(window, tmp_path, qapp):
    open_new(window, tmp_path / "school")
    room, teacher, group = fill_school(window.project)
    window.run_generation()
    wait_run(window, qapp)
    assert len(window.project.schedules.list_versions()) == 1

    # Закреплённый урок попадает на запрещённое время учителя. Конфликт поймает
    # проверка перед запуском или солвер; в обоих случаях видна причина.
    window.project.teachers.update(
        teacher.id, {"unavailable_slots": [{"week": 1, "day": 1, "period": 3}]}
    )
    window.run_generation()
    wait_run(window, qapp)

    title, _, messages = window.dialogs.diagnostics_shown[-1]
    assert messages
    versions = window.project.schedules.list_versions()
    assert len(versions) == 1 and versions[0].is_stale
