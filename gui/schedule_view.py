"""Просмотр рассчитанных версий и выгрузка в Excel."""

import re
from datetime import datetime

from PyQt5 import QtCore, QtWidgets

from edtable.backend import BackendError
from gui.tree_classes import DAY_SHORT
from gui.widgets import RefCombo

# Ключ фильтра API, подпись, справочник для выбора владельца.
OWNER_KINDS = (
    ("class_id", "Класс", "classes"),
    ("student_id", "Ученик", "students"),
    ("teacher_id", "Учитель", "teachers"),
    ("room_id", "Кабинет", "rooms"),
)


def version_title(version) -> str:
    created = datetime.fromisoformat(version.created_at).astimezone()
    return f"{created:%d.%m.%Y %H:%M} · ревизия данных {version.source_revision}"


def cell_text(lesson, key: str) -> str:
    if key == "teacher_id":
        return f"{lesson.subject_name}\n{lesson.class_name}\nкаб. {lesson.room_name}"
    if key == "room_id":
        return f"{lesson.subject_name}\n{lesson.class_name}\n{lesson.teacher_name}"
    return f"{lesson.subject_name}\n{lesson.teacher_name}\nкаб. {lesson.room_name}"


class SchedulePage(QtWidgets.QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.lessons = []

        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)
        left = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left)
        left_layout.addWidget(QtWidgets.QLabel("Рассчитанные версии"))
        self.versions = QtWidgets.QListWidget()
        self.empty = QtWidgets.QLabel("Расписание ещё не рассчитано.")
        self.empty.setWordWrap(True)
        left_layout.addWidget(self.empty)
        left_layout.addWidget(self.versions)

        right = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right)
        chooser = QtWidgets.QHBoxLayout()
        self.owner_kind = QtWidgets.QComboBox()
        for key, label, _ in OWNER_KINDS:
            self.owner_kind.addItem(label, key)
        self.owner = RefCombo()
        self.owner.setMinimumWidth(220)
        chooser.addWidget(QtWidgets.QLabel("Чьё расписание:"))
        chooser.addWidget(self.owner_kind)
        chooser.addWidget(self.owner, 1)
        self.info = QtWidgets.QLabel()
        self.info.setWordWrap(True)
        self.message = QtWidgets.QLabel()
        self.message.setWordWrap(True)
        self.message.setStyleSheet("color: #a60;")
        self.grid = QtWidgets.QTableWidget()
        self.grid.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.grid.setWordWrap(True)
        self.grid.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.grid.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        buttons = QtWidgets.QHBoxLayout()
        self.export_all_button = QtWidgets.QPushButton("Выгрузить всю школу…")
        self.export_one_button = QtWidgets.QPushButton("Выгрузить выбранное расписание…")
        buttons.addWidget(self.export_all_button)
        buttons.addWidget(self.export_one_button)
        buttons.addStretch(1)
        right_layout.addLayout(chooser)
        right_layout.addWidget(self.info)
        right_layout.addWidget(self.message)
        right_layout.addWidget(self.grid, 1)
        right_layout.addLayout(buttons)

        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 3)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(splitter)

        self.versions.currentItemChanged.connect(lambda *_: self.show_selected())
        self.owner_kind.currentIndexChanged.connect(self.owner_kind_changed)
        self.owner.currentIndexChanged.connect(lambda *_: self.show_selected())
        self.export_all_button.clicked.connect(self.export_all)
        self.export_one_button.clicked.connect(self.export_selected)

    @property
    def schedules(self):
        return self.main.project.schedules

    def version(self):
        item = self.versions.currentItem()
        return item.data(QtCore.Qt.UserRole) if item else None

    def owner_filter(self) -> dict:
        owner_id = self.owner.value()
        return {self.owner_kind.currentData(): owner_id} if owner_id else {}

    def refresh(self, select_version: str | None = None) -> None:
        current = select_version or (self.version().version_id if self.version() else None)
        self.versions.blockSignals(True)
        self.versions.clear()
        try:
            versions = self.schedules.list_versions()
        except BackendError as exc:
            versions = []
            self.message.setText(exc.message)
        for version in versions:
            text = version_title(version)
            if version.is_stale:
                text += "\nДанные школы изменились"
            item = QtWidgets.QListWidgetItem(text)
            item.setData(QtCore.Qt.UserRole, version)
            if version.is_stale:
                item.setToolTip("После расчёта справочники меняли: версия не отражает их.")
            self.versions.addItem(item)
            if version.version_id == current:
                self.versions.setCurrentItem(item)
        if self.versions.currentItem() is None and self.versions.count():
            self.versions.setCurrentRow(0)
        self.versions.blockSignals(False)
        self.empty.setVisible(not versions)
        self.versions.setVisible(bool(versions))
        self.update_owners()
        self.show_selected()

    def owner_kind_changed(self, *_):
        self.update_owners()
        self.show_selected()

    def update_owners(self) -> None:
        # Владельцев выбираем из текущего справочника: API пока не перечисляет
        # владельцев исторической версии.
        table = OWNER_KINDS[max(self.owner_kind.currentIndex(), 0)][2]
        self.owner.blockSignals(True)
        try:
            self.owner.set_options(self.main.options(table)())
        except BackendError as exc:
            self.owner.clear()
            self.message.setText(exc.message)
        self.owner.blockSignals(False)

    def show_selected(self) -> None:
        self.lessons = []
        self.grid.clear()
        self.grid.setRowCount(0)
        self.grid.setColumnCount(0)
        self.message.clear()
        version = self.version()
        self.export_all_button.setEnabled(version is not None)
        self.export_one_button.setEnabled(version is not None and bool(self.owner_filter()))
        if version is None:
            self.info.clear()
            return
        info = (
            f"Версия от {version_title(version)}. "
            f"Сетка: {version.days} дн. × {version.periods} ур."
        )
        if version.is_stale:
            info += " Данные школы изменились после расчёта."
        self.info.setText(info)
        self.grid.setColumnCount(version.days)
        self.grid.setRowCount(version.periods)
        self.grid.setHorizontalHeaderLabels(list(DAY_SHORT[: version.days]))
        self.grid.setVerticalHeaderLabels([str(p) for p in range(1, version.periods + 1)])
        selected = self.owner_filter()
        if not selected:
            self.message.setText("Выберите, чьё расписание показать.")
            return
        try:
            self.lessons = self.schedules.lessons(version.version_id, week=1, **selected)
        except BackendError as exc:
            self.message.setText(exc.message)
            return
        key = next(iter(selected))
        cells: dict[tuple[int, int], list[str]] = {}
        for lesson in self.lessons:
            cells.setdefault((lesson.day, lesson.period), []).append(cell_text(lesson, key))
        for (day, period), texts in cells.items():
            if day < version.days and 1 <= period <= version.periods:
                item = QtWidgets.QTableWidgetItem("\n—\n".join(texts))
                item.setTextAlignment(QtCore.Qt.AlignCenter)
                self.grid.setItem(period - 1, day, item)
        if not self.lessons:
            self.message.setText("В этой версии у выбранного владельца нет уроков.")

    def filled_cells(self) -> int:
        return sum(
            1
            for r in range(self.grid.rowCount())
            for c in range(self.grid.columnCount())
            if self.grid.item(r, c) is not None and self.grid.item(r, c).text()
        )

    def export_all(self) -> None:
        version = self.version()
        if version is None:
            return
        created = datetime.fromisoformat(version.created_at).astimezone()
        self._export(version, f"Расписание {created:%Y-%m-%d %H-%M}.xlsx", {})

    def export_selected(self) -> None:
        version = self.version()
        selected = self.owner_filter()
        if version is None or not selected:
            self.main.dialogs.error("Выгрузка", "Сначала выберите, чьё расписание выгрузить.")
            return
        name = re.sub(r'[\\/:*?"<>|]+', "_", self.owner.currentText()).strip() or "Расписание"
        self._export(version, f"{name}.xlsx", selected)

    def _export(self, version, suggested: str, selected: dict) -> None:
        path = self.main.dialogs.save_xlsx_path(suggested)
        if not path:
            return
        try:
            written = self.schedules.export_xlsx(version.version_id, path, week=1, **selected)
        except BackendError as exc:
            self.main.dialogs.error("Не удалось выгрузить", self.main.describe_error(exc))
            return
        self.main.dialogs.info("Выгрузка готова", f"Книга сохранена:\n{written}")
