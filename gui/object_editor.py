"""Главное окно редактора школы.

Окно ничего не хранит само: дерево строится из ``list()`` справочников проекта,
карточки читают записи по id, все изменения идут через ``edtable.backend``.
"""

from __future__ import annotations

import os
from pathlib import Path

from PyQt5 import QtCore, QtGui, QtWidgets, uic

from edtable.backend import BackendError, create_project, open_project
from gui.demo import open_demo
from gui.dialogs import Dialogs
from gui.forms import FORMS, CardForm
from gui.run import RunController
from gui.schedule_view import SchedulePage
from gui.statistics_dialog import StatisticsDialog
from gui.tree_classes import CATALOGS, FOLDERS, SERVICE, Node, card_name
from gui.welcome import WelcomePage, apply_desktop_grid
from gui.widgets import GUI_DIR, ICONS_DIR

ADD_LABELS = {
    "rooms": "Добавить кабинет",
    "subjects": "Добавить предмет",
    "teachers": "Добавить учителя",
    "classes": "Добавить класс",
    "students": "Добавить ученика",
    "rules": "Добавить правило",
}
# Что можно переименовать прямо в дереве: справочник -> поле API.
RENAMABLE = {"rooms": "number", "subjects": "name", "classes": "name"}
KIND_LABELS = {kind: singular for kind, (singular, _) in CATALOGS.items()}
KIND_LABELS["curriculum"] = "нагрузка"
SOLVER_STATUS = {
    "OPTIMAL": "доказанный оптимум (OPTIMAL)",
    "FEASIBLE": "допустимое расписание (FEASIBLE), оптимальность не доказана",
}
PARSERS = {"rules": "по правилам", "lmstudio": "LM Studio"}
FAILED_RUNS = {
    "invalid_input": (
        "Исправьте данные",
        "Расчёт не выполнен: в данных есть ошибки. Выберите сообщение и нажмите "
        "«Перейти к объекту», чтобы открыть нужную карточку.",
    ),
    "infeasible": (
        "Ограничения несовместимы",
        "Расписания, которое удовлетворяет всем жёстким правилам, не существует. "
        "Объяснение бэкенда:",
    ),
    "failed": (
        "Ошибка расчёта",
        "Расчёт завершился ошибкой выполнения или хранения. Ранее рассчитанные версии "
        "доступны для просмотра.",
    ),
}
RANK = {"settings": 0, "schedules": 1}
RANK.update({kind: 10 + i for i, kind in enumerate(FOLDERS)})
SORT_ROLE = QtCore.Qt.UserRole + 1


class TreeItem(QtWidgets.QTreeWidgetItem):
    """Служебные узлы и папки в заданном порядке, записи — по алфавиту."""

    def __lt__(self, other) -> bool:
        mine = (self.data(0, SORT_ROLE) or 0, self.text(0).casefold())
        theirs = (other.data(0, SORT_ROLE) or 0, other.text(0).casefold())
        return mine < theirs


class ObjectEditorWindow(QtWidgets.QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        uic.loadUi(os.path.join(GUI_DIR, "tree.ui"), self)
        self.setWindowIcon(QtGui.QIcon(os.path.join(ICONS_DIR, "app.svg")))
        self.dialogs = Dialogs(self)
        self.project = None
        self.names: dict[str, str] = {}
        self.kinds: dict[str, str] = {}
        self._shown_node: Node | None = None
        self._building = False
        self._leaving = False
        # Смена или закрытие проекта, отложенные до конца расчёта: (новый проект или None,).
        self._pending: tuple | None = None
        self._close_window_after = False
        self._quitting = False
        self._last_options: dict = {"parser": "rules", "time_limit": 30.0}

        self.ICONS = {
            "rooms": QtGui.QIcon(os.path.join(ICONS_DIR, "classroom.svg")),
            "subjects": QtGui.QIcon(os.path.join(ICONS_DIR, "subject.svg")),
            "teachers": QtGui.QIcon(os.path.join(ICONS_DIR, "person.svg")),
            "students": QtGui.QIcon(os.path.join(ICONS_DIR, "person.svg")),
            "classes": self.style().standardIcon(QtWidgets.QStyle.SP_DirIcon),
            "rules": self.style().standardIcon(QtWidgets.QStyle.SP_FileDialogDetailedView),
            "settings": self.style().standardIcon(QtWidgets.QStyle.SP_FileDialogInfoView),
            "schedules": self.style().standardIcon(QtWidgets.QStyle.SP_FileDialogListView),
            "folder": self.style().standardIcon(QtWidgets.QStyle.SP_DirIcon),
        }

        self.setup_pages()
        self.setup_tree()
        self.setup_actions()
        self.setStyleSheet((Path(GUI_DIR) / "editor.qss").read_text(encoding="utf-8"))
        apply_desktop_grid(self.centralwidget)
        self.verticalLayout_11.setContentsMargins(12, 12, 12, 12)
        self.splitter.setHandleWidth(9)
        self.splitter.setSizes([245, 900])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)

        self.runner = RunController(self)
        self.runner.progress.connect(self.on_run_progress)
        self.runner.finished.connect(self.on_run_finished)

        self.set_project(None)

    # --- сборка окна ---

    def setup_pages(self) -> None:
        # Старые страницы из tree.ui были макетом без связи с данными; карточки
        # теперь строятся в forms.py по полям API.
        while self.FileEditor.count():
            page = self.FileEditor.widget(0)
            self.FileEditor.removeWidget(page)
            page.deleteLater()
        self.placeholder = QtWidgets.QLabel()
        self.placeholder.setAlignment(QtCore.Qt.AlignCenter)
        self.placeholder.setWordWrap(True)
        self.FileEditor.addWidget(self.placeholder)
        self.welcome = WelcomePage(self)
        self.FileEditor.addWidget(self.welcome)
        self.forms: dict[str, CardForm] = {}
        for form_class in FORMS:
            form = form_class(self)
            form.saved.connect(lambda card, f=form: self.on_form_saved(f, card))
            self.forms[form.table] = form
            self.FileEditor.addWidget(form)
        self.schedule_page = SchedulePage(self)
        self.FileEditor.addWidget(self.schedule_page)

    def setup_tree(self) -> None:
        tree = self.SchoolTree
        # Перетаскивание из макета отключено: узел — ссылка на запись API, перенос
        # ученика делается полем «Класс» в его карточке.
        tree.setDragDropMode(QtWidgets.QAbstractItemView.NoDragDrop)
        tree.setSelectionMode(QtWidgets.QAbstractItemView.SingleSelection)
        tree.setEditTriggers(
            QtWidgets.QAbstractItemView.EditKeyPressed
            | QtWidgets.QAbstractItemView.SelectedClicked
        )
        heading = QtWidgets.QLabel("Справочники школы")
        heading.setObjectName("sectionBar")
        self.verticalLayout.insertWidget(0, heading)
        self.verticalLayout.setContentsMargins(6, 6, 6, 6)
        self.TreeSearchBar.setPlaceholderText("Поиск по названию")
        self.TreeSearchBar.textChanged.connect(lambda text: self.apply_filter(tree, text))
        tree.customContextMenuRequested.connect(self.show_tree_menu)
        tree.currentItemChanged.connect(self.on_tree_selection_changed)
        tree.itemChanged.connect(self.on_item_changed)

    def setup_actions(self) -> None:
        self.menu.setTitle("Проект")
        self.menu.clear()
        self.create_action = self.menu.addAction("Создать проект…", self.create_project_action)
        self.open_action = self.menu.addAction("Открыть проект…", self.open_project_action)
        self.demo_action = self.menu.addAction("Открыть демошколу", self.open_demo_action)
        self.close_action = self.menu.addAction("Закрыть проект", self.close_project_action)
        self.menu.addSeparator()
        self.menu.addAction("Выход", self.close)

        self.menu_2.setTitle("Расписание")
        self.menu_2.clear()
        self.run_action = self.menu_2.addAction("Проверить и рассчитать…", self.run_generation)
        self.run_action.setShortcut(QtGui.QKeySequence("F5"))
        self.view_action = self.menu_2.addAction(
            "Рассчитанные версии", lambda: self.select_node(Node("schedules"))
        )
        self.menu_2.addSeparator()
        self.export_all_action = self.menu_2.addAction(
            "Выгрузить всю школу в Excel…", lambda: self.export(selected=False)
        )
        self.export_one_action = self.menu_2.addAction(
            "Выгрузить выбранное расписание в Excel…", lambda: self.export(selected=True)
        )

        stats_menu = self.menubar.addMenu("Статистика")
        self.stats_action = stats_menu.addAction("Итоги расчёта…", self.show_statistics)
        toolbar = self.addToolBar("Расчёт")
        self.toolbar = toolbar
        toolbar.setMovable(False)
        toolbar.setObjectName("run_toolbar")
        wordmark = QtWidgets.QLabel("EdTable")
        wordmark.setObjectName("wordmark")
        toolbar.addWidget(wordmark)
        toolbar.addAction(self.run_action)
        toolbar.widgetForAction(self.run_action).setObjectName("primary")
        toolbar.addAction(self.view_action)

        self.project_label = QtWidgets.QLabel()
        self.run_label = QtWidgets.QLabel()
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedSize(110, 6)
        self.statusbar.addPermanentWidget(self.progress)
        self.statusbar.addWidget(self.project_label, 1)
        self.statusbar.addPermanentWidget(self.run_label)

    def update_actions(self) -> None:
        has_project = self.project is not None
        waiting = self._pending is not None
        self.create_action.setEnabled(not waiting)
        self.open_action.setEnabled(not waiting)
        self.demo_action.setEnabled(not waiting and not self.runner.active)
        self.stats_action.setEnabled(has_project and not waiting)
        self.progress.setVisible(self.runner.active)
        self.toolbar.setVisible(has_project)
        self.verticalLayoutWidget.setVisible(has_project)
        self.FileEditor.setProperty("opened", has_project)
        self.FileEditor.style().unpolish(self.FileEditor)
        self.FileEditor.style().polish(self.FileEditor)
        self.close_action.setEnabled(has_project and not waiting)
        self.run_action.setEnabled(has_project and not waiting and not self.runner.active)
        for action in (self.view_action, self.export_all_action, self.export_one_action):
            action.setEnabled(has_project and not waiting)

    def show_placeholder(self, text: str) -> None:
        self.placeholder.setText(text)
        self.FileEditor.setCurrentWidget(self.placeholder)

    # --- имена и сообщения ---

    def refresh_names(self) -> None:
        """Перечитать справочники: подписи в дереве, списках связей и сообщениях."""
        p = self.project
        self.lists = {
            "rooms": p.rooms.list(),
            "subjects": p.subjects.list(),
            "teachers": p.teachers.list(),
            "classes": p.classes.list(),
            "students": p.students.list(),
            "curriculum": p.curriculum.list(),
            "rules": p.rules.list(),
        }
        names, kinds = {}, {}
        for table in ("rooms", "subjects", "teachers", "classes", "students"):
            for card in self.lists[table]:
                names[card.id] = card_name(table, card)
                kinds[card.id] = table
        for entry in self.lists["curriculum"]:
            names[entry.id] = self.curriculum_label(entry, names)
            kinds[entry.id] = "curriculum"
        for rule in self.lists["rules"]:
            names[rule.id] = card_name("rules", rule, names)
            kinds[rule.id] = "rules"
        self.names, self.kinds = names, kinds

    def curriculum_label(self, entry, names=None) -> str:
        names = self.names if names is None else names
        parts = (names.get(i, i) for i in (entry.class_id, entry.subject_id, entry.teacher_id))
        return f"{' · '.join(parts)} ({entry.hours} ч)"

    def label_of(self, table: str, card) -> str:
        return card_name(table, card, self.names)

    def options(self, table: str):
        """Источник вариантов для полей связей: читает справочник при каждом вызове."""

        def load():
            if self.project is None:
                return []
            cards = getattr(self.project, table).list()
            pairs = [(card.id, card_name(table, card, self.names)) for card in cards]
            return sorted(pairs, key=lambda pair: pair[1].casefold())

        return load

    def describe_id(self, entity_id: str) -> str:
        kind = self.kinds.get(entity_id)
        name = self.names.get(entity_id, entity_id)
        return f"{KIND_LABELS[kind].capitalize()}: {name}" if kind else name

    def describe_error(self, exc: BackendError) -> str:
        text = exc.message
        if exc.related_ids:
            text += "\n\nСвязанные записи:\n" + "\n".join(
                f"• {self.describe_id(i)}" for i in exc.related_ids
            )
        return text

    def describe_issue(self, issue: BackendError) -> str:
        text = issue.message
        if issue.entity_id:
            text += f" — {self.describe_id(issue.entity_id)}"
        return text

    def backend_error(self, title: str, exc: BackendError) -> None:
        if exc.code == "not_found":
            if self.dialogs.confirm(title, f"{exc.message}.\n\nОбновить список?"):
                self.refresh_tree()
            return
        self.dialogs.error(title, self.describe_error(exc))

    def form_error(self, form: CardForm, exc: BackendError) -> None:
        """Ошибка сохранения карточки. Введённые значения остаются в форме."""
        if exc.code in ("invalid_field", "duplicate"):
            form.show_error(exc.field, exc.message)
        elif exc.code == "not_found":
            form.show_error(exc.field, f"{exc.message}. Возможно, запись уже удалена.")
            self.backend_error("Запись не найдена", exc)
        else:
            form.show_error(exc.field, self.describe_error(exc))

    def resize_slot_grid(self, grid) -> None:
        settings = self.project.settings.get()
        grid.resize_grid(settings.days, settings.periods)

    # --- дерево ---

    def node_of(self, item) -> Node | None:
        return item.data(0, QtCore.Qt.UserRole) if item is not None else None

    def iter_items(self):
        it = QtWidgets.QTreeWidgetItemIterator(self.SchoolTree)
        while it.value():
            yield it.value()
            it += 1

    def find_item(self, node: Node):
        return next((item for item in self.iter_items() if self.node_of(item) == node), None)

    def add_item(self, node: Node, text: str, parent=None, rank: int = 100):
        item = TreeItem()
        item.setText(0, text)
        item.setData(0, QtCore.Qt.UserRole, node)
        item.setData(0, SORT_ROLE, rank)
        icon_key = "folder" if node.is_folder else node.kind
        item.setIcon(0, self.ICONS.get(icon_key, QtGui.QIcon()))
        flags = QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsSelectable
        if node.id is not None and node.kind in RENAMABLE:
            flags |= QtCore.Qt.ItemIsEditable
        item.setFlags(flags)
        if parent is None:
            self.SchoolTree.addTopLevelItem(item)
        else:
            parent.addChild(item)
        return item

    def refresh_tree(self, select: Node | None = None) -> None:
        """Перестроить дерево из list() справочников, сохранив раскрытие и выбор."""
        tree = self.SchoolTree
        keep = select or self._shown_node
        expanded = {self.node_of(i) for i in self.iter_items() if i.isExpanded()}
        first_build = tree.topLevelItemCount() == 0
        self._building = True
        try:
            tree.clear()
            if self.project is None:
                return
            try:
                self.refresh_names()
            except BackendError as exc:
                self.dialogs.error("Не удалось прочитать проект", self.describe_error(exc))
                return
            tree.setSortingEnabled(False)
            for kind, label in SERVICE.items():
                self.add_item(Node(kind), label, rank=RANK[kind])
            folders = {
                kind: self.add_item(Node(kind), CATALOGS[kind][1], rank=RANK[kind])
                for kind in FOLDERS
            }
            classes = {}
            for card in self.lists["classes"]:
                classes[card.id] = self.add_item(
                    Node("classes", card.id), self.names[card.id], folders["classes"]
                )
            for kind in ("rooms", "subjects", "teachers", "rules"):
                for card in self.lists[kind]:
                    self.add_item(Node(kind, card.id), self.names[card.id], folders[kind])
            for card in self.lists["students"]:
                parent = classes.get(card.class_id, folders["classes"])
                self.add_item(Node("students", card.id), self.names[card.id], parent)
            tree.setSortingEnabled(True)
            tree.sortByColumn(0, QtCore.Qt.AscendingOrder)
            for item in self.iter_items():
                node = self.node_of(item)
                if node in expanded or (first_build and node.is_folder):
                    item.setExpanded(True)
            current = self.find_item(keep) if keep else None
            if current is not None:
                parent = current.parent()
                while parent is not None:
                    parent.setExpanded(True)
                    parent = parent.parent()
            tree.setCurrentItem(current)
            self.apply_filter(tree, self.TreeSearchBar.text())
        finally:
            self._building = False

    def schedule_refresh(self) -> None:
        # Перестраиваем дерево после возврата в цикл событий: изменение могло
        # прийти из обработчика самого дерева, где удалять его узлы нельзя.
        QtCore.QTimer.singleShot(0, self.refresh_tree)

    def data_changed(self) -> None:
        self.refresh_names()
        self.schedule_refresh()

    def select_node(self, node: Node) -> None:
        item = self.find_item(node)
        if item is None:
            self.refresh_tree()
            item = self.find_item(node)
        if item is None:
            return
        if item is self.SchoolTree.currentItem():
            if self._shown_node != node and self.leave_current_form():
                self.show_node(node)
            return
        self.SchoolTree.setCurrentItem(item)

    def on_tree_selection_changed(self, current, previous) -> None:
        if self._building:
            return
        if not self.leave_current_form():
            self._building = True
            self.SchoolTree.setCurrentItem(previous)
            self._building = False
            return
        self.show_node(self.node_of(current))

    def leave_current_form(self) -> bool:
        """Уход с формы: сохранить правки, отбросить их или остаться."""
        form = self.FileEditor.currentWidget()
        if self.project is None or not isinstance(form, CardForm):
            return True
        if not (form.is_dirty() or form.extra_dirty()):
            return True
        answer = self.dialogs.unsaved(form.title.text())
        if answer == "stay":
            return False
        if answer == "discard":
            form.discard_extra()
            if not form.is_draft:
                form.show_card(form.card)
            return True
        self._leaving = True
        try:
            if form.is_dirty() and not form.save():
                return False
            return not form.extra_dirty() or form.save_extra()
        finally:
            self._leaving = False

    def show_node(self, node: Node | None) -> None:
        self._shown_node = node
        if self.project is None:
            self.show_placeholder("Создайте или откройте проект: меню «Проект».")
            return
        if node is None:
            self.show_placeholder("Выберите объект в дереве слева.")
            return
        if node.kind == "schedules":
            self.schedule_page.refresh()
            self.FileEditor.setCurrentWidget(self.schedule_page)
            return
        if node.is_folder:
            hint = "Правой кнопкой мыши по папке — добавить запись."
            if node.kind == "classes":
                hint += " Учеников добавляют правой кнопкой по классу."
            self.show_placeholder(f"{CATALOGS[node.kind][1]}. {hint}")
            return
        form = self.forms[node.kind]
        try:
            form.load(node.id)
        except BackendError as exc:
            self._shown_node = None
            self.show_placeholder("Карточка недоступна.")
            self.backend_error("Не удалось открыть карточку", exc)
            return
        self.FileEditor.setCurrentWidget(form)

    def open_draft(self, table: str, **defaults) -> None:
        """Новая запись: черновик до «Сохранить», в дереве её пока нет."""
        if self.project is None or not self.leave_current_form():
            return
        form = self.forms[table]
        try:
            form.load_draft(**defaults)
        except BackendError as exc:
            self.backend_error("Не удалось открыть форму", exc)
            return
        self._shown_node = None
        self._building = True
        self.SchoolTree.setCurrentItem(None)
        self._building = False
        self.FileEditor.setCurrentWidget(form)
        first = next(iter(form.fields.values()))[0]
        first.setFocus()

    def discard_draft(self, form: CardForm) -> None:
        self.show_placeholder("Черновик отброшен.")

    def on_form_saved(self, form: CardForm, card) -> None:
        self.refresh_names()
        if form.has_identity and not self._leaving:
            # Новая запись появляется в дереве и становится выбранной.
            self._shown_node = Node(form.table, card.id)
        form.update_header()
        self.schedule_refresh()

    def delete_entity(self, table: str, entity_id: str | None) -> bool:
        if self.project is None or entity_id is None:
            return False
        name = self.describe_id(entity_id)
        if not self.dialogs.confirm("Удаление", f"Удалить «{name}»? Отменить это нельзя."):
            return False
        try:
            getattr(self.project, table).delete(entity_id)
        except BackendError as exc:
            # in_use: показываем зависимости, карточка остаётся открытой.
            self.backend_error("Не удалось удалить", exc)
            return False
        form = self.FileEditor.currentWidget()
        if isinstance(form, CardForm) and form.table == table and form.entity_id == entity_id:
            self._shown_node = None
            self.show_placeholder("Запись удалена.")
        self.data_changed()
        return True

    def on_item_changed(self, item, column) -> None:
        if self._building:
            return
        node = self.node_of(item)
        if node is None or node.id is None or node.kind not in RENAMABLE:
            return
        text = item.text(0).strip()
        old = self.names.get(node.id, "")
        if text == old:
            return

        def revert():
            self._building = True
            item.setText(0, old)
            self._building = False

        form = self.FileEditor.currentWidget()
        showing = isinstance(form, CardForm) and form.entity_id == node.id
        if showing and form.is_dirty():
            revert()
            self.dialogs.error(
                "Переименование", "Сначала сохраните или отмените правки в карточке."
            )
            return
        try:
            card = getattr(self.project, node.kind).update(node.id, {RENAMABLE[node.kind]: text})
        except BackendError as exc:
            revert()
            self.backend_error("Не удалось переименовать", exc)
            return
        if showing:
            form.show_card(card)
        self.data_changed()

    def show_tree_menu(self, pos) -> None:
        if self.project is None:
            return
        node = self.node_of(self.SchoolTree.itemAt(pos))
        menu = QtWidgets.QMenu(self)
        if node is not None and node.is_folder:
            kind = node.kind
            menu.addAction(ADD_LABELS[kind], lambda: self.open_draft(kind))
            if kind != "rules":
                menu.addAction("Добавить несколько…", lambda: self.bulk_add(kind))
        elif node is not None and node.kind == "classes":
            class_id = node.id
            menu.addAction(
                ADD_LABELS["students"], lambda: self.open_draft("students", class_id=class_id)
            )
            menu.addAction(
                "Добавить несколько учеников…", lambda: self.bulk_add("students", class_id)
            )
            menu.addSeparator()
            menu.addAction("Удалить класс", lambda: self.delete_entity("classes", class_id))
        elif node is not None and node.id is not None:
            menu.addAction("Удалить", lambda: self.delete_entity(node.kind, node.id))
        if menu.isEmpty():
            return
        menu.exec_(self.SchoolTree.viewport().mapToGlobal(pos))

    def bulk_add(self, table: str, class_id: str | None = None) -> None:
        if not self.leave_current_form():
            return
        created = self.dialogs.bulk_add(self, table, class_id)
        if created:
            self.data_changed()

    # --- поиск ---

    def filter_item(self, item, words, force=False) -> bool:
        """Узел виден, если он сам или кто-то из потомков подходит под все слова."""
        own = force or all(w in item.text(0).lower() for w in words)
        child_match = False
        for i in range(item.childCount()):
            if self.filter_item(item.child(i), words, force=own):
                child_match = True
        visible = own or child_match
        item.setHidden(not visible)
        if child_match and not own and words:
            item.setExpanded(True)
        return visible

    def apply_filter(self, tree, text: str) -> None:
        words = text.lower().split()
        for i in range(tree.topLevelItemCount()):
            self.filter_item(tree.topLevelItem(i), words)

    # --- проект ---

    def open_demo_action(self):
        if self.runner.active or not self.leave_current_form():
            return
        try:
            project = open_demo()
        except BackendError as exc:
            self.dialogs.error("Демошкола", exc.message)
            return
        self.replace_project(project)
        self.select_node(Node("schedules"))

    def show_statistics(self):
        if self.project is None:
            return
        try:
            versions = self.project.schedules.list_versions()
        except BackendError as exc:
            self.backend_error("Статистика недоступна", exc)
            return
        if not versions:
            self.dialogs.info("Статистика", "Сначала рассчитайте расписание (F5).")
            return
        current = self.schedule_page.version()
        selected = current.version_id if current else versions[0].version_id
        StatisticsDialog(self.project, versions, selected, self).exec_()

    def create_project_action(self) -> None:
        if not self.leave_current_form():
            return
        path = self.dialogs.choose_directory("Новый или пустой каталог для проекта")
        if not path:
            return
        try:
            project = create_project(path)
        except BackendError as exc:
            self.dialogs.error("Не удалось создать проект", self.describe_error(exc))
            return
        self.replace_project(project)

    def open_project_action(self) -> None:
        if not self.leave_current_form():
            return
        path = self.dialogs.choose_directory("Каталог проекта")
        if not path:
            return
        if self.project is not None and Path(path).resolve() == self.project.path:
            return
        try:
            project = open_project(path)
        except BackendError as exc:
            # Текущий проект остаётся на экране.
            self.dialogs.error("Не удалось открыть проект", self.describe_error(exc))
            return
        self.replace_project(project)

    def close_project_action(self) -> None:
        if self.leave_current_form():
            self.replace_project(None)

    def replace_project(self, new) -> None:
        if self.project is None:
            self.set_project(new)
            return
        if self.runner.active:
            # project.close() ждёт принятых запусков. Чтобы окно не замерло, откладываем
            # закрытие до конечного статуса и продолжаем опрос.
            if self._pending is not None and self._pending[0] is not None:
                self._pending[0].close()
            self._pending = (new,)
            self.run_label.setText("Ожидание завершения расчёта перед закрытием проекта…")
            self.update_actions()
            return
        self.close_project_now()
        self.set_project(new)

    def close_project_now(self) -> None:
        self.runner.stop()
        project, self.project = self.project, None
        if project is None:
            return
        try:
            project.close()
        except BackendError as exc:
            self.dialogs.error("Ошибка при закрытии проекта", self.describe_error(exc))

    def set_project(self, project) -> None:
        self.project = project
        self.TreeSearchBar.clear()
        self.run_label.clear()
        self._shown_node = None
        for form in self.forms.values():
            form.entity_id = None
            form.card = None
        self.SchoolTree.clear()
        self.names, self.kinds = {}, {}
        if project is None:
            self.setWindowTitle("EdTable")
            self.project_label.setText("Проект не открыт")
            self.FileEditor.setCurrentWidget(self.welcome)
        else:
            self.setWindowTitle(f"EdTable — {project.path}")
            self.project_label.setText(f"Проект: {project.path}")
            self.refresh_tree()
            self.show_placeholder("Выберите объект в дереве слева.")
        self.update_actions()

    def closeEvent(self, event) -> None:
        if self._quitting:
            event.accept()
            return
        if not self.leave_current_form():
            event.ignore()
            return
        if self.runner.active:
            event.ignore()
            self._close_window_after = True
            self.replace_project(None)
            return
        self.close_project_now()
        event.accept()

    # --- расчёт ---

    def run_generation(self, options: dict | None = None) -> None:
        if self.project is None or self.runner.active or self._pending is not None:
            return
        # Перед запуском сохраняем подтверждённые правки текущей карточки.
        if not self.leave_current_form():
            return
        try:
            issues = self.project.validate_for_generation()
        except BackendError as exc:
            self.dialogs.error("Проверка не выполнена", self.describe_error(exc))
            return
        if issues:
            chosen = self.dialogs.diagnostics(
                "Данные не готовы к расчёту",
                "Исправьте перечисленное и запустите расчёт снова.",
                issues,
                self.describe_issue,
            )
            if chosen is not None:
                self.navigate_to(chosen)
            return
        if options is None:
            options = self.dialogs.run_options(self._last_options)
            if options is None:
                return
        try:
            self.runner.start(self.project, options)
        except BackendError as exc:
            self.dialogs.error("Расчёт не запущен", self.describe_error(exc))
            return
        self._last_options = dict(options)
        self.run_label.setText("В очереди")
        self.update_actions()

    def on_run_progress(self, run) -> None:
        text = "В очереди" if run.status == "queued" else "Идёт расчёт…"
        if run.parser_name:
            text += f" Разбор пожеланий: {PARSERS.get(run.parser_name, run.parser_name)}."
        self.run_label.setText(text)

    def on_run_finished(self, run, error) -> None:
        self.run_label.setText("")
        if self._pending is not None:
            (new,) = self._pending
            self._pending = None
            self.close_project_now()
            if self._close_window_after:
                self._quitting = True
                if new is not None:
                    new.close()
                self.close()
                return
            self.set_project(new)
            return
        self.update_actions()
        if error is not None:
            self.dialogs.error("Не удалось узнать состояние расчёта", self.describe_error(error))
            return
        if self.FileEditor.currentWidget() is self.schedule_page:
            self.schedule_page.refresh()
        notes = list(run.diagnostics)
        parser = (
            f"\nРазбор пожеланий: {PARSERS.get(run.parser_name, run.parser_name)}."
            if run.parser_name
            else ""
        )
        if run.status == "succeeded":
            self.run_label.setText("Расчёт завершён")
            self.select_node(Node("schedules"))
            self.schedule_page.refresh(select_version=run.version_id)
            seconds = f"{run.seconds:.1f} с" if run.seconds is not None else "—"
            status = SOLVER_STATUS.get(run.solver_status, run.solver_status or "—")
            text = f"Расписание рассчитано за {seconds}.\nСтатус солвера: {status}.{parser}"
            if notes:
                chosen = self.dialogs.diagnostics(
                    "Расчёт завершён", text + "\n\nЗамечания:", notes, self.describe_issue
                )
                if chosen is not None:
                    self.navigate_to(chosen)
            else:
                self.dialogs.info("Расчёт завершён", text)
            return
        if run.status == "no_result":
            limit = float(self._last_options.get("time_limit", 30.0)) * 2
            details = "\n".join(self.describe_issue(n) for n in notes)
            question = (
                f"За отведённое время решение не найдено.\n{details}\n\n"
                f"Повторить расчёт с лимитом {limit:.0f} с?"
            )
            if self.dialogs.confirm("Решение не найдено", question):
                self.run_generation(dict(self._last_options, time_limit=limit))
            return
        title, intro = FAILED_RUNS.get(run.status, FAILED_RUNS["failed"])
        chosen = self.dialogs.diagnostics(title, intro + parser, notes, self.describe_issue)
        if chosen is not None:
            self.navigate_to(chosen)

    def navigate_to(self, issue: BackendError) -> None:
        """Открыть карточку, к которой относится сообщение бэкенда."""
        entity_id = issue.entity_id
        if entity_id:
            try:
                self.refresh_names()
            except BackendError:
                pass
            kind = self.kinds.get(entity_id)
            if kind == "curriculum":
                try:
                    class_id = self.project.curriculum.get(entity_id).class_id
                except BackendError as exc:
                    self.backend_error("Не удалось открыть нагрузку", exc)
                    return
                self.select_node(Node("classes", class_id))
            elif kind is not None:
                self.select_node(Node(kind, entity_id))
            return
        if issue.field == "curriculum":
            self.select_node(Node("classes"))
        elif issue.field in CATALOGS:
            self.select_node(Node(issue.field))

    # --- выгрузка ---

    def export(self, *, selected: bool) -> None:
        self.select_node(Node("schedules"))
        if self.FileEditor.currentWidget() is not self.schedule_page:
            return
        if selected:
            self.schedule_page.export_selected()
        else:
            self.schedule_page.export_all()
