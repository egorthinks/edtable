"""Поля карточек: сетка слотов, выбор одной и нескольких связанных записей."""

from __future__ import annotations

import os

from PyQt5 import QtCore, QtGui, QtWidgets, uic

from edtable.schedule_display import DAY_SHORT

GUI_DIR = os.path.dirname(__file__)
ICONS_DIR = os.path.join(GUI_DIR, "icons")

ON_COLOR = "#D8F1E7"
OFF_COLOR = "#FADBD8"


class SlotGrid(QtWidgets.QTableWidget):
    """Сетка недели: строки — уроки, столбцы — дни. У клетки два состояния с подписями.

    Отмеченные клетки возвращаются как слоты API ``{"week": 1, "day": d, "period": p}``.
    ``marked_ok`` говорит, какой цвет у отмеченной клетки: у кабинета отмечают
    разрешённое время, у учителя — запрещённое.
    """

    changed = QtCore.pyqtSignal()

    def __init__(self, marked_label, unmarked_label, *, marked_ok, parent=None):
        super().__init__(parent)
        self.marked_label = marked_label
        self.unmarked_label = unmarked_label
        self.marked_color = ON_COLOR if marked_ok else OFF_COLOR
        self.unmarked_color = OFF_COLOR if marked_ok else ON_COLOR
        self.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.setMinimumHeight(260)
        self.cellClicked.connect(self._toggle)
        self.resize_grid(6, 10)

    def resize_grid(self, days: int, periods: int) -> None:
        keep = self.slots()
        self.clear()
        self.setColumnCount(days)
        self.setRowCount(periods)
        self.setHorizontalHeaderLabels(list(DAY_SHORT[:days]))
        self.setVerticalHeaderLabels([str(p) for p in range(1, periods + 1)])
        for row in range(periods):
            for column in range(days):
                item = QtWidgets.QTableWidgetItem()
                self.setItem(row, column, item)
                self._paint(item, False)
        self.set_slots(keep)

    def _paint(self, item, marked: bool) -> None:
        item.setData(QtCore.Qt.UserRole, marked)
        item.setText(self.marked_label if marked else self.unmarked_label)
        item.setBackground(QtGui.QColor(self.marked_color if marked else self.unmarked_color))
        item.setTextAlignment(QtCore.Qt.AlignCenter)

    def _toggle(self, row: int, column: int) -> None:
        item = self.item(row, column)
        if item is None or not self.isEnabled():
            return
        self._paint(item, not item.data(QtCore.Qt.UserRole))
        self.changed.emit()

    def slots(self) -> list[dict]:
        # Порядок тот же, что у бэкенда (день, затем урок), чтобы сравнение с
        # сохранённой карточкой не давало ложных правок.
        result = []
        for column in range(self.columnCount()):
            for row in range(self.rowCount()):
                item = self.item(row, column)
                if item is not None and item.data(QtCore.Qt.UserRole):
                    result.append({"week": 1, "day": column, "period": row + 1})
        return result

    def set_slots(self, slots) -> None:
        chosen = {(s["day"], s["period"]) for s in slots}
        for row in range(self.rowCount()):
            for column in range(self.columnCount()):
                item = self.item(row, column)
                if item is not None:
                    self._paint(item, (column, row + 1) in chosen)


class RefCombo(QtWidgets.QComboBox):
    """Выбор одной связанной записи: показывает имя, отдаёт id."""

    def __init__(self, none_label: str | None = None, parent=None):
        super().__init__(parent)
        self.none_label = none_label

    def set_options(self, options) -> None:
        """options — список пар (id, подпись). Текущий выбор сохраняется, если возможно."""
        current = self.value()
        was_blocked = self.blockSignals(True)
        self.clear()
        if self.none_label is not None:
            self.addItem(self.none_label, None)
        for entity_id, label in options:
            self.addItem(label, entity_id)
        self.blockSignals(was_blocked)
        if current is not None and self.findData(current) >= 0:
            self.set_value(current)

    def value(self):
        return self.currentData() if self.count() else None

    def set_value(self, entity_id) -> None:
        # findData плохо сравнивает None, поэтому ищем вручную.
        index = next((i for i in range(self.count()) if self.itemData(i) == entity_id), -1)
        if index < 0 and entity_id is not None:
            # Ссылка на запись, которой нет в списке: показываем как есть, чтобы
            # не потерять значение молча.
            self.addItem(f"(нет в списке: {entity_id})", entity_id)
            index = self.count() - 1
        if index < 0:
            index = 0 if self.count() else -1
        self.setCurrentIndex(index)


class ChooseDialog(QtWidgets.QDialog):
    """Диалог выбора нескольких записей с галочками и поиском (subject_choose_window.ui)."""

    def __init__(self, title: str, options, selected_ids=(), parent=None) -> None:
        super().__init__(parent)
        uic.loadUi(os.path.join(GUI_DIR, "subject_choose_window.ui"), self)
        self.setWindowIcon(QtGui.QIcon(os.path.join(ICONS_DIR, "app.svg")))
        self.setWindowTitle(title)
        self.label.setText(title)
        self.lineEdit.setPlaceholderText("Поиск")
        self.treeSubjects.setHeaderHidden(True)
        selected = set(selected_ids)
        for entity_id, label in options:
            item = QtWidgets.QTreeWidgetItem([label])
            item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(
                0, QtCore.Qt.Checked if entity_id in selected else QtCore.Qt.Unchecked
            )
            item.setData(0, QtCore.Qt.UserRole, entity_id)
            self.treeSubjects.addTopLevelItem(item)
        self.lineEdit.textChanged.connect(self._filter)

    def _filter(self, text: str) -> None:
        words = text.lower().split()
        for i in range(self.treeSubjects.topLevelItemCount()):
            item = self.treeSubjects.topLevelItem(i)
            item.setHidden(not all(w in item.text(0).lower() for w in words))

    def get_selected(self) -> list[str]:
        result = []
        for i in range(self.treeSubjects.topLevelItemCount()):
            item = self.treeSubjects.topLevelItem(i)
            if item.checkState(0) == QtCore.Qt.Checked:
                result.append(item.data(0, QtCore.Qt.UserRole))
        return result


class MultiRefField(QtWidgets.QWidget):
    """Список связанных записей: строка с именами и кнопка выбора.

    Переданный в API список заменяет сохранённый целиком, поэтому значение —
    всегда полный отсортированный список id.
    """

    changed = QtCore.pyqtSignal()

    def __init__(self, title: str, options_source, parent=None):
        super().__init__(parent)
        self.title = title
        self.options_source = options_source
        self.ids: list[str] = []
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.display = QtWidgets.QLineEdit()
        self.display.setReadOnly(True)
        self.display.setPlaceholderText("не выбрано")
        self.button = QtWidgets.QToolButton()
        self.button.setText("…")
        layout.addWidget(self.display)
        layout.addWidget(self.button)
        self.button.clicked.connect(self.choose)

    def value(self) -> list[str]:
        return sorted(self.ids)

    def set_value(self, ids) -> None:
        self.ids = sorted(ids)
        self.refresh_display()

    def refresh_display(self) -> None:
        names = dict(self.options_source())
        self.display.setText(", ".join(names.get(i, i) for i in self.ids))

    def choose(self) -> None:
        dialog = ChooseDialog(self.title, self.options_source(), self.ids, parent=self)
        if dialog.exec_() == QtWidgets.QDialog.Accepted:
            self.set_value(dialog.get_selected())
            self.changed.emit()


def text_or_none(edit: QtWidgets.QLineEdit):
    """Необязательное текстовое поле: пустое значит None."""
    return edit.text().strip() or None
