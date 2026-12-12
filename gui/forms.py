"""Карточки справочников.

Каждая карточка умеет показать запись из API, собрать значения полей в словарь
и сравнить его со снимком после загрузки. Отсюда:
- новая запись — черновик, пока не вызван ``create(values)``;
- в ``update(id, changes)`` уходят только изменённые поля;
- уход с формы, где ``values()`` отличается от снимка, требует решения.
"""

from __future__ import annotations

import re

from PyQt5 import QtCore, QtGui, QtWidgets

from edtable.backend import BackendError
from gui.tree_classes import DAY_NAMES, RULE_KINDS
from gui.widgets import MultiRefField, RefCombo, SlotGrid, text_or_none

ERROR_STYLE = "border: 1px solid #d33;"


def features_list(text: str) -> list[str]:
    return list(dict.fromkeys(part.strip() for part in text.split(",") if part.strip()))


def parse_periods(text: str) -> list[int] | None:
    parts = [p for p in re.split(r"[,;\s]+", text.strip()) if p]
    if not parts or not all(re.fullmatch(r"[0-9]+", p) for p in parts):
        return None
    return list(dict.fromkeys(int(p) for p in parts))


def hint(text: str) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet("color: #666;")
    return label


class CardForm(QtWidgets.QWidget):
    """Общая часть карточки: заголовок, ошибка, кнопки, черновик и правки."""

    table = ""
    new_title = ""
    # Есть ли у записи id (у настроек сетки — нет) и можно ли её удалить.
    has_identity = True
    deletable = True

    saved = QtCore.pyqtSignal(object)

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.entity_id: str | None = None
        self.card = None
        self._loaded: dict = {}
        self.fields: dict[str, list[QtWidgets.QWidget]] = {}
        self.error_field: str | None = None

        outer = QtWidgets.QVBoxLayout(self)
        self.title = QtWidgets.QLabel()
        self.title.setObjectName("titleBar")
        font = self.title.font()
        font.setPointSize(font.pointSize() + 4)
        font.setBold(True)
        self.title.setFont(font)
        self.state = QtWidgets.QLabel()
        self.state.setStyleSheet("color: #a60;")
        self.error_label = QtWidgets.QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #c00; font-weight: bold;")
        self.error_label.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        self.error_label.hide()

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        body = QtWidgets.QWidget()
        self.body = QtWidgets.QVBoxLayout(body)
        self.form = QtWidgets.QFormLayout()
        self.body.addLayout(self.form)
        scroll.setWidget(body)

        buttons = QtWidgets.QHBoxLayout()
        self.save_button = QtWidgets.QPushButton("Сохранить")
        self.save_button.setObjectName("primary")
        self.save_button.setShortcut(QtGui.QKeySequence.Save)
        self.cancel_button = QtWidgets.QPushButton("Отмена")
        self.delete_button = QtWidgets.QPushButton("Удалить")
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        buttons.addWidget(self.delete_button)

        outer.addWidget(self.title)
        outer.addWidget(self.state)
        outer.addWidget(self.error_label)
        outer.addWidget(scroll, 1)
        outer.addLayout(buttons)

        self.build()
        self.body.addStretch(1)
        self.save_button.clicked.connect(self.save)
        self.cancel_button.clicked.connect(self.cancel)
        self.delete_button.clicked.connect(
            lambda: self.main.delete_entity(self.table, self.entity_id)
        )

    @property
    def project(self):
        return self.main.project

    def api(self):
        return getattr(self.project, self.table)

    def add_field(self, name: str, label: str, widget: QtWidgets.QWidget):
        self.form.addRow(label, widget)
        self.fields.setdefault(name, []).append(widget)
        return widget

    # --- что определяют наследники ---

    def build(self) -> None:
        raise NotImplementedError

    def reload_options(self) -> None:
        """Обновить списки связей и размер сеток перед показом записи."""

    def fill(self, card, defaults: dict) -> None:
        raise NotImplementedError

    def values(self) -> dict:
        raise NotImplementedError

    def check(self):
        """Проверка до обращения к API: None или (поле, сообщение)."""
        return None

    def title_of(self, card) -> str:
        return self.main.label_of(self.table, card)

    # Пожелания сохраняются отдельным действием, но при уходе с формы учитываются.
    def extra_dirty(self) -> bool:
        return False

    def save_extra(self) -> bool:
        return True

    def discard_extra(self) -> None:
        pass

    # --- жизненный цикл ---

    @property
    def is_draft(self) -> bool:
        return self.has_identity and self.entity_id is None

    def fetch(self, entity_id):
        return self.api().get(entity_id)

    def load(self, entity_id=None) -> None:
        """Показать сохранённую запись. BackendError уходит вызывающему."""
        card = self.fetch(entity_id)
        self.entity_id = getattr(card, "id", None)
        self.show_card(card)

    def load_draft(self, **defaults) -> None:
        self.entity_id = None
        self.card = None
        self.clear_error()
        self.reload_options()
        self.fill(None, defaults)
        self._loaded = self.values()
        self.update_header()

    def show_card(self, card) -> None:
        self.card = card
        self.clear_error()
        self.reload_options()
        self.fill(card, {})
        self._loaded = self.values()
        self.update_header()

    def update_header(self) -> None:
        if self.is_draft:
            self.title.setText(self.new_title)
            self.state.setText("Черновик: запись появится в проекте после «Сохранить».")
        else:
            self.title.setText(self.title_of(self.card))
            self.state.setText("")
        self.state.setVisible(bool(self.state.text()))
        self.delete_button.setVisible(self.deletable and not self.is_draft)

    def is_dirty(self) -> bool:
        return self.values() != self._loaded

    def changes(self) -> dict:
        return {k: v for k, v in self.values().items() if v != self._loaded.get(k)}

    def persist(self):
        if self.entity_id is None:
            return self.api().create(self.values())
        return self.api().update(self.entity_id, self.changes())

    def save(self) -> bool:
        """Сохранить правки карточки. При ошибке введённые значения остаются в форме."""
        self.clear_error()
        problem = self.check()
        if problem:
            self.show_error(*problem)
            return False
        try:
            card = self.persist()
        except BackendError as exc:
            self.main.form_error(self, exc)
            return False
        self.entity_id = getattr(card, "id", None)
        self.show_card(card)
        self.saved.emit(card)
        return True

    def cancel(self) -> None:
        if self.is_draft:
            self.main.discard_draft(self)
            return
        self.discard_extra()
        self.show_card(self.card)

    def show_error(self, field: str | None, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.show()
        self.error_field = field
        widgets = [w for w in self.fields.get(field, []) if w.isVisibleTo(self)]
        for widget in widgets:
            widget.setStyleSheet(ERROR_STYLE)
        if widgets:
            widgets[0].setFocus()

    def clear_error(self) -> None:
        self.error_label.hide()
        self.error_label.clear()
        self.error_field = None
        for widgets in self.fields.values():
            for widget in widgets:
                widget.setStyleSheet("")


class WishBox(QtWidgets.QGroupBox):
    """Пожелание участника: читается через wishes.get, сохраняется отдельной кнопкой."""

    def __init__(self, main):
        super().__init__("Пожелания к расписанию")
        self.main = main
        self.owner_id: str | None = None
        self.loaded = ""
        layout = QtWidgets.QVBoxLayout(self)
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setPlaceholderText("Своими словами. Пустое поле снимает пожелание.")
        self.text.setMaximumHeight(110)
        row = QtWidgets.QHBoxLayout()
        self.button = QtWidgets.QPushButton("Сохранить пожелание")
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        row.addWidget(self.button)
        row.addWidget(self.status, 1)
        layout.addWidget(self.text)
        layout.addLayout(row)
        self.button.clicked.connect(self.save)

    def load(self, owner_id: str | None) -> None:
        # После сохранения основных полей форма перечитывает карточку. Пожелание
        # сохраняется отдельным действием и до него должно остаться в редакторе.
        if self.owner_id == owner_id and self.dirty():
            return
        self.owner_id = owner_id
        self.status.clear()
        self.loaded = self.main.project.wishes.get(owner_id) if owner_id else ""
        self.text.setPlainText(self.loaded)
        self.setEnabled(owner_id is not None)
        if owner_id is None:
            self.status.setText("Пожелание можно задать после сохранения карточки.")
            self.status.setStyleSheet("color: #666;")
            self.setEnabled(False)

    def dirty(self) -> bool:
        return self.owner_id is not None and self.text.toPlainText() != self.loaded

    def save(self) -> bool:
        if self.owner_id is None:
            return True
        text = self.text.toPlainText()
        try:
            self.main.project.wishes.set(self.owner_id, text)
        except BackendError as exc:
            self.status.setText(exc.message)
            self.status.setStyleSheet("color: #c00;")
            return False
        self.loaded = text
        self.status.setText("Пожелание сохранено." if text else "Пожелание снято.")
        self.status.setStyleSheet("color: #070;")
        return True

    def discard(self) -> None:
        self.text.setPlainText(self.loaded)
        self.status.clear()


class WishMixin:
    """Карточки учителя и класса: пожелание учитывается при уходе с формы."""

    wish: WishBox

    def extra_dirty(self) -> bool:
        return self.wish.dirty()

    def save_extra(self) -> bool:
        return self.wish.save()

    def discard_extra(self) -> None:
        self.wish.discard()


class RoomForm(CardForm):
    table = "rooms"
    new_title = "Новый кабинет"

    def build(self):
        self.number = self.add_field("number", "Номер", QtWidgets.QLineEdit())
        self.number.setPlaceholderText("например, 101 или 001")
        self.capacity = self.add_field("capacity", "Вместимость", QtWidgets.QLineEdit())
        self.capacity.setPlaceholderText("не задана")
        self.features = self.add_field("features", "Оснащение", QtWidgets.QLineEdit())
        self.features.setPlaceholderText("через запятую: lab, computers, gym")
        self.subjects = self.add_field(
            "allowed_subject_ids",
            "Разрешённые предметы",
            MultiRefField("Разрешённые предметы", self.main.options("subjects")),
        )
        self.form.addRow("", hint("Пусто — в кабинете можно вести любой предмет."))

        box = QtWidgets.QGroupBox("Доступное время")
        layout = QtWidgets.QVBoxLayout(box)
        self.whole_week = QtWidgets.QRadioButton("Вся неделя")
        self.only_selected = QtWidgets.QRadioButton("Только выбранное время")
        self.grid = SlotGrid("Можно", "Нельзя", marked_ok=True)
        layout.addWidget(self.whole_week)
        layout.addWidget(self.only_selected)
        layout.addWidget(self.grid)
        self.body.addWidget(box)
        self.fields["available_slots"] = [box]
        self.only_selected.toggled.connect(self.grid.setEnabled)

    def reload_options(self):
        self.main.resize_slot_grid(self.grid)
        self.subjects.refresh_display()

    def fill(self, card, defaults):
        self.number.setText(card.number if card else defaults.get("number", ""))
        capacity = card.capacity if card else None
        self.capacity.setText("" if capacity is None else str(capacity))
        self.features.setText(", ".join(card.features) if card else "")
        self.subjects.set_value(card.allowed_subject_ids if card else [])
        slots = card.available_slots if card else []
        self.grid.set_slots(slots)
        (self.only_selected if slots else self.whole_week).setChecked(True)
        self.grid.setEnabled(bool(slots))

    def values(self):
        text = self.capacity.text().strip()
        if not text:
            capacity = None
        elif re.fullmatch(r"[0-9]+", text):
            capacity = int(text)
        else:
            # Пусть бэкенд объяснит, что не так: сообщение придёт с полем capacity.
            capacity = text
        return {
            "number": self.number.text(),
            "capacity": capacity,
            "features": features_list(self.features.text()),
            "allowed_subject_ids": self.subjects.value(),
            "available_slots": self.grid.slots() if self.only_selected.isChecked() else [],
        }

    def check(self):
        if self.only_selected.isChecked() and not self.grid.slots():
            return "available_slots", "Отметьте хотя бы один урок или выберите «Вся неделя»."
        return None


class SubjectForm(CardForm):
    table = "subjects"
    new_title = "Новый предмет"

    def build(self):
        self.name = self.add_field("name", "Название", QtWidgets.QLineEdit())
        self.room_feature = self.add_field(
            "room_feature", "Нужное оснащение", QtWidgets.QLineEdit()
        )
        self.room_feature.setPlaceholderText("например, lab; пусто — подойдёт любой кабинет")
        self.rooms = self.add_field(
            "allowed_room_ids",
            "Допустимые кабинеты",
            MultiRefField("Допустимые кабинеты", self.main.options("rooms")),
        )
        self.form.addRow(
            "",
            hint(
                "Пусто — любой подходящий кабинет. Этот список и список предметов "
                "в карточке кабинета задаются независимо."
            ),
        )

    def reload_options(self):
        self.rooms.refresh_display()

    def fill(self, card, defaults):
        self.name.setText(card.name if card else defaults.get("name", ""))
        self.room_feature.setText((card.room_feature or "") if card else "")
        self.rooms.set_value(card.allowed_room_ids if card else [])

    def values(self):
        return {
            "name": self.name.text(),
            "room_feature": text_or_none(self.room_feature),
            "allowed_room_ids": self.rooms.value(),
        }


class TeacherForm(WishMixin, CardForm):
    table = "teachers"
    new_title = "Новый учитель"

    def build(self):
        self.last_name = self.add_field("last_name", "Фамилия", QtWidgets.QLineEdit())
        self.first_name = self.add_field("first_name", "Имя", QtWidgets.QLineEdit())
        self.patronymic = self.add_field("patronymic", "Отчество", QtWidgets.QLineEdit())
        self.room = self.add_field("room_id", "Свой кабинет", RefCombo("— нет —"))
        self.form.addRow("", hint("Если указан, все занятия учителя проходят в этом кабинете."))
        self.subjects = self.add_field(
            "subject_ids",
            "Преподаёт",
            MultiRefField("Предметы учителя", self.main.options("subjects")),
        )
        box = QtWidgets.QGroupBox("Запреты по времени")
        layout = QtWidgets.QVBoxLayout(box)
        layout.addWidget(hint("Отмеченные клетки — время, когда учитель не может вести уроки."))
        self.grid = SlotGrid("Нельзя", "Можно", marked_ok=False)
        layout.addWidget(self.grid)
        self.body.addWidget(box)
        self.fields["unavailable_slots"] = [box]
        self.wish = WishBox(self.main)
        self.body.addWidget(self.wish)

    def reload_options(self):
        self.room.set_options(self.main.options("rooms")())
        self.subjects.refresh_display()
        self.main.resize_slot_grid(self.grid)

    def fill(self, card, defaults):
        self.last_name.setText(card.last_name if card else defaults.get("last_name", ""))
        self.first_name.setText(card.first_name if card else defaults.get("first_name", ""))
        self.patronymic.setText((card.patronymic or "") if card else "")
        self.room.set_value(card.room_id if card else None)
        self.subjects.set_value(card.subject_ids if card else [])
        self.grid.set_slots(card.unavailable_slots if card else [])
        self.wish.load(card.id if card else None)

    def values(self):
        return {
            "last_name": self.last_name.text(),
            "first_name": self.first_name.text(),
            "patronymic": text_or_none(self.patronymic),
            "room_id": self.room.value(),
            "subject_ids": self.subjects.value(),
            "unavailable_slots": self.grid.slots(),
        }


class CurriculumDialog(QtWidgets.QDialog):
    """Строка нагрузки. Ошибка API не закрывает диалог и не стирает ввод."""

    def __init__(self, main, class_id: str, entry=None, parent=None):
        super().__init__(parent)
        self.main = main
        self.class_id = class_id
        self.entry = entry
        self.card = None
        self.setWindowTitle("Строка нагрузки")
        layout = QtWidgets.QFormLayout(self)
        self.error = QtWidgets.QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #c00;")
        self.error.hide()
        self.subject = RefCombo()
        self.teacher = RefCombo()
        self.hours = QtWidgets.QSpinBox()
        self.hours.setRange(1, 100)
        self.hours.setSuffix(" ур. в неделю")
        self.teacher_hint = hint("")
        layout.addRow(self.error)
        layout.addRow("Предмет", self.subject)
        layout.addRow("Учитель", self.teacher)
        layout.addRow("", self.teacher_hint)
        layout.addRow("Часов", self.hours)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel
        )
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

        self.teachers = main.project.teachers.list()
        self.subject.set_options(main.options("subjects")())
        if entry is not None:
            self.subject.set_value(entry.subject_id)
            self.hours.setValue(entry.hours)
        self.subject.currentIndexChanged.connect(self.update_teachers)
        self.update_teachers()
        if entry is not None:
            self.teacher.set_value(entry.teacher_id)

    def update_teachers(self, *_):
        subject_id = self.subject.value()
        current = self.teacher.value() or (self.entry.teacher_id if self.entry else None)
        qualified = [
            (t.id, self.main.label_of("teachers", t))
            for t in self.teachers
            if subject_id in t.subject_ids
        ]
        options = list(qualified)
        if current and current not in dict(qualified):
            name = self.main.names.get(current, current)
            options.append((current, f"{name} (не ведёт этот предмет)"))
        self.teacher.set_options(options)
        self.teacher.set_value(current if current in dict(options) else None)
        self.teacher_hint.setText(
            ""
            if qualified
            else "Нет учителей с этим предметом: добавьте предмет в карточку учителя."
        )

    def data(self) -> dict:
        return {
            "class_id": self.class_id,
            "subject_id": self.subject.value(),
            "teacher_id": self.teacher.value(),
            "hours": self.hours.value(),
        }

    def save(self):
        api = self.main.project.curriculum
        data = self.data()
        try:
            if self.entry is None:
                self.card = api.create(data)
            else:
                old = {
                    "class_id": self.entry.class_id,
                    "subject_id": self.entry.subject_id,
                    "teacher_id": self.entry.teacher_id,
                    "hours": self.entry.hours,
                }
                changes = {k: v for k, v in data.items() if v != old[k]}
                self.card = api.update(self.entry.id, changes)
        except BackendError as exc:
            self.error.setText(self.main.describe_error(exc))
            self.error.show()
            return
        self.accept()


class CurriculumPanel(QtWidgets.QGroupBox):
    """Нагрузка класса: строки curriculum.list(class_id=...)."""

    def __init__(self, main):
        super().__init__("Нагрузка класса")
        self.main = main
        self.class_id: str | None = None
        layout = QtWidgets.QVBoxLayout(self)
        self.note = hint("")
        self.table = QtWidgets.QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Предмет", "Учитель", "Уроков в неделю"])
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        self.table.setMinimumHeight(160)
        buttons = QtWidgets.QHBoxLayout()
        self.add_button = QtWidgets.QPushButton("Добавить строку")
        self.edit_button = QtWidgets.QPushButton("Изменить")
        self.delete_button = QtWidgets.QPushButton("Удалить строку")
        for button in (self.add_button, self.edit_button, self.delete_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addWidget(self.note)
        layout.addWidget(self.table)
        layout.addLayout(buttons)
        self.add_button.clicked.connect(lambda: self.edit(None))
        self.edit_button.clicked.connect(self.edit_selected)
        self.delete_button.clicked.connect(self.delete)
        self.table.itemDoubleClicked.connect(lambda _: self.edit_selected())

    def load(self, class_id: str | None) -> None:
        self.class_id = class_id
        self.table.setRowCount(0)
        self.setEnabled(class_id is not None)
        if class_id is None:
            self.note.setText("Нагрузку можно заполнить после сохранения класса.")
            return
        self.note.setText("Учитель в строке должен вести выбранный предмет.")
        names = self.main.names
        for entry in self.main.project.curriculum.list(class_id=class_id):
            row = self.table.rowCount()
            self.table.insertRow(row)
            cells = (
                names.get(entry.subject_id, entry.subject_id),
                names.get(entry.teacher_id, entry.teacher_id),
                str(entry.hours),
            )
            for column, text in enumerate(cells):
                item = QtWidgets.QTableWidgetItem(text)
                item.setData(QtCore.Qt.UserRole, entry)
                self.table.setItem(row, column, item)

    def selected(self):
        item = self.table.item(self.table.currentRow(), 0)
        return item.data(QtCore.Qt.UserRole) if item else None

    def edit_selected(self) -> None:
        entry = self.selected()
        if entry is not None:
            self.edit(entry)

    def edit(self, entry) -> None:
        """entry=None — новая строка."""
        if self.class_id is None:
            return
        dialog = CurriculumDialog(self.main, self.class_id, entry, parent=self)
        if dialog.exec_() == QtWidgets.QDialog.Accepted:
            self.main.data_changed()
            self.load(self.class_id)

    def delete(self) -> None:
        entry = self.selected()
        if entry is None:
            return
        if self.main.delete_entity("curriculum", entry.id):
            self.load(self.class_id)


class ClassForm(WishMixin, CardForm):
    table = "classes"
    new_title = "Новый класс"

    def build(self):
        self.name = self.add_field("name", "Название", QtWidgets.QLineEdit())
        self.size = self.add_field("size", "Учеников", QtWidgets.QSpinBox())
        self.size.setRange(0, 100000)
        self.form.addRow("", hint("Численность задаётся явно и учитывается при подборе кабинета."))
        self.home_room = self.add_field("home_room_id", "Свой кабинет", RefCombo("— нет —"))
        self.curriculum = CurriculumPanel(self.main)
        self.body.addWidget(self.curriculum)
        self.wish = WishBox(self.main)
        self.body.addWidget(self.wish)

    def reload_options(self):
        self.home_room.set_options(self.main.options("rooms")())

    def fill(self, card, defaults):
        self.name.setText(card.name if card else defaults.get("name", ""))
        self.size.setValue(card.size if card else 0)
        self.home_room.set_value(card.home_room_id if card else None)
        self.curriculum.load(card.id if card else None)
        self.wish.load(card.id if card else None)

    def values(self):
        return {
            "name": self.name.text(),
            "size": self.size.value(),
            "home_room_id": self.home_room.value(),
        }


class StudentForm(CardForm):
    table = "students"
    new_title = "Новый ученик"

    def build(self):
        self.last_name = self.add_field("last_name", "Фамилия", QtWidgets.QLineEdit())
        self.first_name = self.add_field("first_name", "Имя", QtWidgets.QLineEdit())
        self.patronymic = self.add_field("patronymic", "Отчество", QtWidgets.QLineEdit())
        self.class_combo = self.add_field("class_id", "Класс", RefCombo())
        self.form.addRow(
            "", hint("Смена класса переводит ученика. Его расписание — расписание класса.")
        )

    def reload_options(self):
        self.class_combo.set_options(self.main.options("classes")())

    def fill(self, card, defaults):
        self.last_name.setText(card.last_name if card else defaults.get("last_name", ""))
        self.first_name.setText(card.first_name if card else defaults.get("first_name", ""))
        self.patronymic.setText((card.patronymic or "") if card else "")
        self.class_combo.set_value(card.class_id if card else defaults.get("class_id"))

    def values(self):
        return {
            "last_name": self.last_name.text(),
            "first_name": self.first_name.text(),
            "patronymic": text_or_none(self.patronymic),
            "class_id": self.class_combo.value(),
        }


class SettingsForm(CardForm):
    table = "settings"
    has_identity = False
    deletable = False

    def build(self):
        self.days = self.add_field("days", "Учебных дней", QtWidgets.QSpinBox())
        self.days.setRange(1, 7)
        self.periods = self.add_field("periods", "Уроков в день", QtWidgets.QSpinBox())
        self.periods.setRange(1, 30)
        self.form.addRow(
            "",
            hint(
                "Одна неделя, дни идут с понедельника. Если новая сетка исключает время, "
                "которое уже используется, появится список затронутых карточек и правил."
            ),
        )

    def title_of(self, card) -> str:
        return "Сетка школы"

    def fetch(self, entity_id):
        return self.project.settings.get()

    def persist(self):
        return self.project.settings.update(self.changes())

    def fill(self, card, defaults):
        self.days.setValue(card.days)
        self.periods.setValue(card.periods)

    def values(self):
        return {"days": self.days.value(), "periods": self.periods.value()}


# Какие поля показывать для каждого вида правила.
RULE_ROWS = {
    "group_daily_limit": ("scope_class", "limit"),
    "teacher_daily_limit": ("scope_teacher", "limit"),
    "subject_daily_limit": ("scope_subject", "limit"),
    "double_lessons": ("subject",),
    "unavailable": ("owner_kind", "owner", "slots_box"),
    "pinned": ("curriculum", "ordinal", "pin_day", "pin_period", "pin_room"),
    "group_gaps": ("weight",),
    "teacher_gaps": ("weight",),
    "split_lessons": ("weight",),
    "late_lessons": ("subject", "late_periods", "weight"),
}
DAILY_SCOPE = {
    "group_daily_limit": ("scope_class", "class_id"),
    "teacher_daily_limit": ("scope_teacher", "teacher_id"),
    "subject_daily_limit": ("scope_subject", "subject_id"),
}


class RuleForm(CardForm):
    table = "rules"
    new_title = "Новое правило"

    def build(self):
        self.kind = self.add_field("kind", "Вид правила", QtWidgets.QComboBox())
        for kind, label in RULE_KINDS.items():
            self.kind.addItem(label, kind)
        self.scope_class = self.add_field("class_id", "Класс", RefCombo("Вся школа"))
        self.scope_teacher = self.add_field("teacher_id", "Учитель", RefCombo("Вся школа"))
        self.scope_subject = self.add_field("subject_id", "Предмет", RefCombo("Все предметы"))
        self.subject = self.add_field("subject_id", "Предмет", RefCombo())
        self.owner_kind = self.add_field("teacher_id", "Чьё время", QtWidgets.QComboBox())
        self.owner_kind.addItem("Класс", "class_id")
        self.owner_kind.addItem("Учитель", "teacher_id")
        self.owner = self.add_field("class_id", "Кто", RefCombo())
        self.fields["teacher_id"].append(self.owner)
        self.limit = self.add_field("params", "Не больше уроков в день", QtWidgets.QSpinBox())
        self.limit.setRange(0, 50)
        self.curriculum = self.add_field("curriculum_id", "Строка нагрузки", RefCombo())
        self.ordinal = self.add_field("params", "Какой по счёту урок", QtWidgets.QSpinBox())
        self.ordinal.setRange(1, 1)
        self.pin_day = self.add_field("params", "День", QtWidgets.QComboBox())
        self.pin_period = self.add_field("params", "Урок", QtWidgets.QSpinBox())
        self.pin_room = self.add_field("room_id", "Кабинет", RefCombo("Любой подходящий"))
        self.late_periods = self.add_field("params", "Номера уроков", QtWidgets.QLineEdit())
        self.late_periods.setPlaceholderText("например: 6, 7")
        self.weight = self.add_field("params", "Вес штрафа", QtWidgets.QSpinBox())
        self.weight.setRange(0, 1000)
        self.slots_box = QtWidgets.QGroupBox()
        box_layout = QtWidgets.QVBoxLayout(self.slots_box)
        box_layout.addWidget(hint("Отмеченные клетки — недоступное время."))
        self.slots = SlotGrid("Нельзя", "Можно", marked_ok=False)
        box_layout.addWidget(self.slots)
        self.add_field("params", "Время", self.slots_box)

        self.kind.currentIndexChanged.connect(self.update_visibility)
        self.owner_kind.currentIndexChanged.connect(self.update_owner_options)
        self.curriculum.currentIndexChanged.connect(self.update_ordinal)

    def reload_options(self):
        options = self.main.options
        self.scope_class.set_options(options("classes")())
        self.scope_teacher.set_options(options("teachers")())
        self.scope_subject.set_options(options("subjects")())
        self.subject.set_options(options("subjects")())
        self.pin_room.set_options(options("rooms")())
        self.loads = {e.id: e for e in self.project.curriculum.list()}
        self.curriculum.set_options(
            [(e.id, self.main.curriculum_label(e)) for e in self.loads.values()]
        )
        grid = self.project.settings.get()
        day = self.pin_day.currentIndex()
        self.pin_day.clear()
        self.pin_day.addItems([d.capitalize() for d in DAY_NAMES[: grid.days]])
        self.pin_day.setCurrentIndex(min(max(day, 0), grid.days - 1))
        self.pin_period.setRange(1, grid.periods)
        self.main.resize_slot_grid(self.slots)
        self.update_owner_options()
        self.update_ordinal()

    def update_owner_options(self, *_):
        table = "classes" if self.owner_kind.currentData() == "class_id" else "teachers"
        self.owner.set_options(self.main.options(table)())

    def update_ordinal(self, *_):
        entry = getattr(self, "loads", {}).get(self.curriculum.value())
        self.ordinal.setRange(1, entry.hours if entry else 1)

    def update_visibility(self, *_):
        shown = set(RULE_ROWS.get(self.kind.currentData(), ()))
        for name in (
            "scope_class",
            "scope_teacher",
            "scope_subject",
            "subject",
            "owner_kind",
            "owner",
            "limit",
            "curriculum",
            "ordinal",
            "pin_day",
            "pin_period",
            "pin_room",
            "late_periods",
            "weight",
            "slots_box",
        ):
            widget = getattr(self, name)
            visible = name in shown
            label = self.form.labelForField(widget)
            if label is not None:
                label.setVisible(visible)
            widget.setVisible(visible)

    def title_of(self, card) -> str:
        return RULE_KINDS.get(card.kind, card.kind)

    def fill(self, card, defaults):
        kind = card.kind if card else defaults.get("kind", "group_daily_limit")
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        # Вид правила задаётся при создании: у сохранённого правила набор полей другой.
        self.kind.setEnabled(card is None)
        grid = self.project.settings.get()
        self.limit.setValue(grid.periods)
        self.weight.setValue(1)
        self.late_periods.clear()
        self.slots.set_slots([])
        for combo in (self.scope_class, self.scope_teacher, self.scope_subject, self.pin_room):
            combo.set_value(None)
        self.pin_day.setCurrentIndex(0)
        self.pin_period.setValue(1)
        if card is not None:
            p = card.params
            if kind in DAILY_SCOPE:
                widget, key = DAILY_SCOPE[kind]
                getattr(self, widget).set_value(getattr(card, key))
                self.limit.setValue(p["limit"])
            elif kind in ("double_lessons", "late_lessons"):
                self.subject.set_value(card.subject_id)
            if kind == "late_lessons":
                self.late_periods.setText(", ".join(str(n) for n in p["periods"]))
            if "weight" in p:
                self.weight.setValue(p["weight"])
            if kind == "unavailable":
                key = "teacher_id" if card.teacher_id else "class_id"
                self.owner_kind.setCurrentIndex(self.owner_kind.findData(key))
                self.update_owner_options()
                self.owner.set_value(getattr(card, key))
                self.slots.set_slots(p["slots"])
            if kind == "pinned":
                self.curriculum.set_value(card.curriculum_id)
                self.update_ordinal()
                self.ordinal.setValue(p["ordinal"])
                self.pin_day.setCurrentIndex(p["slot"]["day"])
                self.pin_period.setValue(p["slot"]["period"])
                self.pin_room.set_value(card.room_id)
        self.update_visibility()

    def values(self):
        kind = self.kind.currentData()
        data = {
            "kind": kind,
            "params": {},
            "class_id": None,
            "teacher_id": None,
            "subject_id": None,
            "curriculum_id": None,
            "room_id": None,
        }
        if kind in DAILY_SCOPE:
            widget, key = DAILY_SCOPE[kind]
            data[key] = getattr(self, widget).value()
            data["params"] = {"limit": self.limit.value()}
        elif kind == "double_lessons":
            data["subject_id"] = self.subject.value()
        elif kind == "unavailable":
            data[self.owner_kind.currentData()] = self.owner.value()
            data["params"] = {"slots": self.slots.slots()}
        elif kind == "pinned":
            data["curriculum_id"] = self.curriculum.value()
            data["room_id"] = self.pin_room.value()
            data["params"] = {
                "ordinal": self.ordinal.value(),
                "slot": {
                    "week": 1,
                    "day": self.pin_day.currentIndex(),
                    "period": self.pin_period.value(),
                },
            }
        elif kind == "late_lessons":
            data["subject_id"] = self.subject.value()
            data["params"] = {
                "periods": parse_periods(self.late_periods.text()) or [],
                "weight": self.weight.value(),
            }
        else:
            data["params"] = {"weight": self.weight.value()}
        return data

    def check(self):
        kind = self.kind.currentData()
        if kind == "late_lessons" and parse_periods(self.late_periods.text()) is None:
            return "params", "Укажите номера уроков через запятую, например: 6, 7."
        if kind == "unavailable" and not self.slots.slots():
            return "params", "Отметьте хотя бы одну недоступную клетку."
        return None


FORMS = (RoomForm, SubjectForm, TeacherForm, ClassForm, StudentForm, RuleForm, SettingsForm)
