import os
import time

import pytest

# Окна не показываются: тесты идут и без дисплея.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PyQt5.QtWidgets")


class FakeDialogs:
    """Заглушка модальных окон: ответы задаются заранее, сообщения записываются."""

    def __init__(self):
        self.directory = None
        self.save_path = None
        self.confirm_answer = True
        self.unsaved_answer = "stay"
        self.run_options_answer = {"time_limit": 20.0}
        self.infos = []
        self.errors = []
        self.confirms = []
        self.diagnostics_shown = []

    def info(self, title, text):
        self.infos.append((title, text))

    def error(self, title, text):
        self.errors.append((title, text))

    def confirm(self, title, text):
        self.confirms.append((title, text))
        return self.confirm_answer

    def unsaved(self, what):
        return self.unsaved_answer

    def choose_directory(self, title):
        return self.directory

    def save_xlsx_path(self, suggested):
        return self.save_path

    def run_options(self, defaults):
        return self.run_options_answer

    def diagnostics(self, title, intro, issues, describe):
        self.diagnostics_shown.append((title, intro, [describe(i) for i in issues]))
        return None

    def bulk_add(self, main, table, class_id):
        return []


@pytest.fixture(scope="session")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    yield app


@pytest.fixture
def window(qapp):
    from gui.object_editor import ObjectEditorWindow

    win = ObjectEditorWindow()
    win.dialogs = FakeDialogs()
    yield win
    deadline = time.monotonic() + 60
    while win.runner.active and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    win.runner.stop()
    if win.project is not None:
        win.project.close()
        win.project = None
    win.deleteLater()
    qapp.processEvents()


@pytest.fixture
def process(qapp):
    """Прокрутить цикл событий: дерево перестраивается после возврата в него."""

    def run():
        for _ in range(3):
            qapp.processEvents()

    return run
