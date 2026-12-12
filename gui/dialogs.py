"""Диалоги окна.

Все модальные окна вызываются через объект Dialogs, чтобы в тестах его можно
было заменить заглушкой и не ждать нажатий.
"""

from __future__ import annotations

from PyQt5 import QtCore, QtWidgets

from edtable.backend import BackendError
from gui.tree_classes import CATALOGS


class Dialogs:
    def __init__(self, parent: QtWidgets.QWidget):
        self.parent = parent

    def info(self, title: str, text: str) -> None:
        QtWidgets.QMessageBox.information(self.parent, title, text)

    def error(self, title: str, text: str) -> None:
        QtWidgets.QMessageBox.warning(self.parent, title, text)

    def confirm(self, title: str, text: str) -> bool:
        answer = QtWidgets.QMessageBox.question(
            self.parent,
            title,
            text,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No,
            QtWidgets.QMessageBox.No,
        )
        return answer == QtWidgets.QMessageBox.Yes

    def unsaved(self, what: str) -> str:
        """Ответ на уход с изменённой формы: "save", "discard" или "stay"."""
        box = QtWidgets.QMessageBox(self.parent)
        box.setIcon(QtWidgets.QMessageBox.Question)
        box.setWindowTitle("Несохранённые изменения")
        box.setText(f"В карточке «{what}» есть несохранённые изменения.")
        save = box.addButton("Сохранить", QtWidgets.QMessageBox.AcceptRole)
        discard = box.addButton("Отбросить", QtWidgets.QMessageBox.DestructiveRole)
        stay = box.addButton("Остаться", QtWidgets.QMessageBox.RejectRole)
        box.setDefaultButton(save)
        box.exec_()
        clicked = box.clickedButton()
        if clicked is save:
            return "save"
        if clicked is discard:
            return "discard"
        assert clicked is stay or clicked is None
        return "stay"

    def choose_directory(self, title: str) -> str | None:
        path = QtWidgets.QFileDialog.getExistingDirectory(self.parent, title)
        return path or None

    def save_xlsx_path(self, suggested: str) -> str | None:
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self.parent, "Выгрузить в Excel", suggested, "Книга Excel (*.xlsx)"
        )
        if not path:
            return None
        return path if path.lower().endswith(".xlsx") else path + ".xlsx"

    def run_options(self, defaults: dict) -> dict | None:
        dialog = RunOptionsDialog(defaults, self.parent)
        if dialog.exec_() != QtWidgets.QDialog.Accepted:
            return None
        return dialog.options()

    def diagnostics(self, title: str, intro: str, issues, describe):
        """Список сообщений бэкенда. Возвращает выбранное для перехода или None."""
        dialog = DiagnosticsDialog(title, intro, issues, describe, self.parent)
        if dialog.exec_() != QtWidgets.QDialog.Accepted:
            return None
        return dialog.chosen

    def bulk_add(self, main, table: str, class_id: str | None) -> list:
        """Массовое добавление. Возвращает созданные карточки."""
        dialog = BulkAddDialog(main, table, class_id)
        dialog.exec_()
        return dialog.created


class RunOptionsDialog(QtWidgets.QDialog):
    def __init__(self, defaults: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Параметры расчёта")
        layout = QtWidgets.QFormLayout(self)
        self.parser = QtWidgets.QComboBox()
        self.parser.addItem("По правилам (без модели)", "rules")
        self.parser.addItem("Локальная модель LM Studio", "lmstudio")
        self.parser.setCurrentIndex(max(0, self.parser.findData(defaults.get("parser", "rules"))))
        self.time_limit = QtWidgets.QSpinBox()
        self.time_limit.setRange(1, 24 * 3600)
        self.time_limit.setSuffix(" с")
        self.time_limit.setValue(int(defaults.get("time_limit", 30)))
        layout.addRow("Разбор пожеланий", self.parser)
        layout.addRow("Лимит времени солвера", self.time_limit)
        hint = QtWidgets.QLabel(
            "Для LM Studio запустите сервер (Developer → Start Server) и загрузите модель. "
            "Если сервер не ответит, пожелания разберутся по правилам."
        )
        hint.setWordWrap(True)
        layout.addRow(hint)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Рассчитать")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def options(self) -> dict:
        return {"parser": self.parser.currentData(), "time_limit": float(self.time_limit.value())}


def navigable(issue) -> bool:
    """Можно ли открыть объект, к которому относится сообщение."""
    return bool(issue and (issue.entity_id or issue.field in (*CATALOGS, "curriculum")))


class DiagnosticsDialog(QtWidgets.QDialog):
    def __init__(self, title: str, intro: str, issues, describe, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 360)
        self.chosen = None
        layout = QtWidgets.QVBoxLayout(self)
        label = QtWidgets.QLabel(intro)
        label.setWordWrap(True)
        layout.addWidget(label)
        self.list = QtWidgets.QListWidget()
        self.list.setWordWrap(True)
        for issue in issues:
            item = QtWidgets.QListWidgetItem(describe(issue))
            item.setData(QtCore.Qt.UserRole, issue)
            self.list.addItem(item)
        layout.addWidget(self.list)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        self.go = buttons.addButton("Перейти к объекту", QtWidgets.QDialogButtonBox.AcceptRole)
        self.go.setEnabled(False)
        buttons.rejected.connect(self.reject)
        self.go.clicked.connect(self._go)
        self.list.currentItemChanged.connect(self._selected)
        self.list.itemDoubleClicked.connect(lambda _: self._go())
        layout.addWidget(buttons)

    def _issue(self):
        item = self.list.currentItem()
        return item.data(QtCore.Qt.UserRole) if item else None

    def _selected(self, *_):
        issue = self._issue()
        self.go.setEnabled(navigable(issue))

    def _go(self):
        issue = self._issue()
        if navigable(issue):
            self.chosen = issue
            self.accept()


# Как разбирать строку массового добавления в поля карточки.
def _person(line: str) -> dict:
    parts = line.split()
    data = {"last_name": parts[0]}
    if len(parts) > 1:
        data["first_name"] = parts[1]
    if len(parts) > 2:
        data["patronymic"] = " ".join(parts[2:])
    return data


BULK_PARSERS = {
    "rooms": lambda line: {"number": line},
    "subjects": lambda line: {"name": line},
    "classes": lambda line: {"name": line},
    "teachers": _person,
    "students": _person,
}
BULK_HINTS = {
    "rooms": "Номер кабинета",
    "subjects": "Название предмета",
    "classes": "Название класса",
    "teachers": "Фамилия Имя Отчество",
    "students": "Фамилия Имя Отчество",
}


class BulkAddDialog(QtWidgets.QDialog):
    """Каждая строка — отдельный create. При частичном успехе в поле остаются
    только несохранённые строки, а рядом — причины."""

    def __init__(self, main, table: str, class_id: str | None):
        super().__init__(main)
        self.main = main
        self.table = table
        self.class_id = class_id
        self.created: list = []
        self.setWindowTitle(f"Добавить несколько: {CATALOGS[table][1].lower()}")
        self.resize(480, 420)
        layout = QtWidgets.QVBoxLayout(self)
        hint = QtWidgets.QLabel(f"По одной записи в строке: {BULK_HINTS[table]}.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.text = QtWidgets.QPlainTextEdit()
        layout.addWidget(self.text)
        self.report = QtWidgets.QLabel()
        self.report.setWordWrap(True)
        self.report.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        layout.addWidget(self.report)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close)
        create = buttons.addButton("Создать", QtWidgets.QDialogButtonBox.ActionRole)
        create.clicked.connect(self.create_all)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def create_all(self) -> None:
        api = getattr(self.main.project, self.table)
        lines = [line.strip() for line in self.text.toPlainText().splitlines() if line.strip()]
        done, failed = [], []
        for line in lines:
            data = BULK_PARSERS[self.table](line)
            if self.class_id is not None:
                data["class_id"] = self.class_id
            try:
                card = api.create(data)
            except BackendError as exc:
                failed.append((line, exc.message))
            else:
                self.created.append(card)
                done.append(line)
        self.text.setPlainText("\n".join(line for line, _ in failed))
        report = []
        if done:
            report.append("Создано: " + ", ".join(done))
        if failed:
            report.append("Не сохранено, исправьте и нажмите «Создать» ещё раз:")
            report += [f"• {line} — {message}" for line, message in failed]
        self.report.setText("\n".join(report))
        if lines and not failed:
            self.accept()
