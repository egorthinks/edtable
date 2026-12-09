import os
import sys
import PyQt5
from tree_classes import *

# PyQt5 плохо терпит русские символы в пути, поэтому указываем вручную путь к библиотеке
pyqt_path = os.path.dirname(PyQt5.__file__)
plugin_path = os.path.join(pyqt_path, "Qt5", "plugins")
if not os.path.exists(plugin_path):
    plugin_path = os.path.join(pyqt_path, "Qt", "plugins")
os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = plugin_path

from PyQt5 import QtWidgets, uic, QtCore, QtGui

Table_states = {
    0: ["", "#81ff8f"],
    1: ["", "#fff570"],
    2: ["", "#ff6a6a"],
}

ICONS_DIR = os.path.join(os.path.dirname(__file__), "icons")

# Переписываем алгоритм сортировки объектов в дереве
class TreeItem(QtWidgets.QTreeWidgetItem):
    def __lt__(self, other) -> bool:
        mine = isinstance(self.data(0, QtCore.Qt.UserRole), Folder)
        theirs = isinstance(other.data(0, QtCore.Qt.UserRole), Folder)

        if mine != theirs:          # один из узлов папка, другой нет
            return mine             # папка идёт раньше
        return self.text(0).lower() < other.text(0).lower()

class ObjectEditorWindow(QtWidgets.QMainWindow):

    def __init__(self) -> None:
        super().__init__()
        uic.loadUi("tree.ui", self)
        self.setWindowIcon(QtGui.QIcon(os.path.join(ICONS_DIR, "app.svg")))

        self.EDITOR_PAGES = {
            Folder: self.Group_settings,
            Teacher: self.Teacher_edit,
            Student: self.Student_edit,
            Classroom: self.Classroom_edit,
            Subject: self.Subject_edit,
            StudentClass: self.NotSelected, 
            None: self.NotSelected
        }

        self.ICONS_FILES = {
            Teacher: "person.svg",
            Student: "person.svg",
            Classroom: "classroom.svg",
            Subject: "subject.svg",
            Subject_folder: "subjects_folder.svg",
            StudentClass: ""
        }

        self.ICONS = {
            cls: QtGui.QIcon(os.path.join(ICONS_DIR, name))
            for cls, name in self.ICONS_FILES.items()
        }

        # Таблица расписания кабинета 

        self.SetTimeTable.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.SetTimeTable.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        self.SetTimeTable.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)

        for row in range(self.SetTimeTable.rowCount()):
            for column in range(self.SetTimeTable.columnCount()):
                item = QtWidgets.QTableWidgetItem()
                self.SetTimeTable.setItem(row, column, item)
                self.apply_state(item, 0)

        self.SetTimeTable.cellClicked.connect(self.on_cell_clicked)

        self.SetTimeTable_teach.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)

        for row in range(self.SetTimeTable_teach.rowCount()):
            for column in range(self.SetTimeTable_teach.columnCount()):
                item = QtWidgets.QTableWidgetItem()
                self.SetTimeTable_teach.setItem(row, column, item)
                self.apply_state(item, 0)

        self.SetTimeTable_teach.cellClicked.connect(self.on_cell_clicked)

        # Дерево объектов
        self.TreeSearchBar.textChanged.connect(lambda text: self.apply_filter(self.SchoolTree, text))
        self.FileEditor.setCurrentWidget(self.NotSelected)
        self.SchoolTree.customContextMenuRequested.connect(self.show_tree_menu)
        self.SchoolTree.currentItemChanged.connect(self.on_tree_selection_changed)
        self.SchoolTree.sortByColumn(0, QtCore.Qt.AscendingOrder)

        self.subjects_button_student.clicked.connect(
            lambda checked=False: self.choose_subjects(self.Student_subjects_display)
        )
        self.teacher_choose_subjects.clicked.connect(
            lambda checked=False: self.choose_subjects(self.teacher_subjects_display)
        )
        self.classroom_subjects_button.clicked.connect(
            lambda checked=False: self.choose_subjects(self.ClassroomSubjectsDisplay)
        )
        self.classroom_subjects_button.clicked.connect(
            lambda checked=False: self.choose_subjects(self.ClassroomSubjectsDisplay)
        )

    def show_tree_menu(self, pos) -> None:
        """Всё что связано с функционалом дерева левой панели"""
        item = self.SchoolTree.itemAt(pos)

        parent_item = None
        if item is not None and type(item.data(0, QtCore.Qt.UserRole)) in (Folder, Subject_folder, StudentClass):
            parent_item = item
        parent_obj = parent_item.data(0, QtCore.Qt.UserRole) if parent_item else None

        menu = QtWidgets.QMenu()
        actions = {}
        print(type(parent_obj))
        if isinstance(parent_obj, Subject_folder):
            actions[menu.addAction("Добавить предмет")] = lambda: self.add_object(Subject("Новый предмет"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Добавить несколько предметов")] = lambda: self.create_multiple(Subject, parent_item)
        elif isinstance(parent_obj, StudentClass):
            actions[menu.addAction("Добавить ученика")] = lambda: self.add_object(Student("Новый ученик"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Добавить несколько учеников")] = lambda: self.create_multiple(Student, parent_item)
            actions[menu.addAction("Добавить учителя")] = lambda: self.add_object(Student("Новый ученик"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Добавить несколько учитилей")] = lambda: self.create_multiple(Teacher, parent_item)
        elif isinstance(parent_obj, Folder):
            actions[menu.addAction("Создать папку")] = lambda: self.add_object(Folder("Новая папка"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Создать папку предметов")] = lambda: self.add_object(Subject_folder("Новая предметная папка"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Создать новый класс")] = lambda: self.add_object(StudentClass("Новый класс"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Создать кабинет")] = lambda: self.add_object(Classroom("Новый кабинет"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Добавить ученика")] = lambda: self.add_object(Student("Новый ученик"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Добавить несколько учеников")] = lambda: self.create_multiple(Student, parent_item)
            actions[menu.addAction("Добавить учителя")] = lambda: self.add_object(Teacher("Новый учитель"), self.SchoolTree, self.TreeSearchBar, parent_item)
            actions[menu.addAction("Добавить несколько учителей")] = lambda: self.create_multiple(Teacher, parent_item)
            
        chosen = menu.exec_(self.SchoolTree.viewport().mapToGlobal(pos))
        if chosen in actions:
            actions[chosen]()

    def add_object(self, obj, tree, searchbar, parent_item=None):
        """"Функция добавляет объект или к корень или к родителю и возвращает добавленный объект"""
        item = QtWidgets.QTreeWidgetItem()
        item.setText(0, obj.display_name())
        item.setData(0, QtCore.Qt.UserRole, obj)

        if type(obj) is Folder:
            icon = self.style().standardIcon(QtWidgets.QStyle.SP_DirIcon)
        else:
            icon = self.ICONS.get(type(obj), QtGui.QIcon())
            item.setFlags(item.flags() & ~QtCore.Qt.ItemIsDropEnabled)
        item.setIcon(0, icon)
        item.setFlags(item.flags() | QtCore.Qt.ItemIsEditable)

        if parent_item is None:
            tree.addTopLevelItem(item)
        else:
            parent_item.addChild(item)
            parent_item.setExpanded(True)
        
        self.apply_filter(tree, searchbar.text())
        return item
    
    def on_tree_selection_changed(self, current, previous):
        """Получает на вход текущую и предыдущую страницы, после чего переключает редактор на 
        страницу для текущего объекта"""
        if current is None:
            self.FileEditor.setCurrentWidget(self.EDITOR_PAGES[None])
            return

        obj = current.data(0, QtCore.Qt.UserRole)
        page = self.EDITOR_PAGES.get(type(obj), self.NotSelected)
        self.FileEditor.setCurrentWidget(page)

    def on_cell_clicked(self, row, column) -> None:
        """Получает строку и колонку после чего меняет цвет ячейки таблицы на один цвет вперёд"""
        table = self.sender()
        item = table.item(row, column)
        state = item.data(QtCore.Qt.UserRole)
        self.apply_state(item, (state + 1) % 3)

    def apply_state(self, item, state) -> None:
        """Получает на вход ячейку и устанавливает цвет и текст её в соответствии
        с текущими данными в ней"""
        text, color = Table_states[state]
        item.setData(QtCore.Qt.UserRole, state)
        item.setText(text)
        item.setBackground(QtGui.QColor(color))
        item.setTextAlignment(QtCore.Qt.AlignCenter)

    def GetTableState(self, table) -> list:
        """Получает на вход таблицу и возвращает матрицу её значений"""
        TableState = []
        for row in range(table.rowCount()):
            TableState.append([])
            for column in range(table.columnCount()):
                TableState[-1].append(table.item(row, column).data(QtCore.Qt.UserRole))
        return TableState

    def can_contain(parent_obj, child_obj) -> bool:
        """Проверяет можно ли положить первый объект во второй"""
        if isinstance(parent_obj, Subject_folder):
            return isinstance(child_obj, Subject)   # внутрь только предметы
        elif isinstance(parent_obj, Subject_folder):
            return isinstance(child_obj, Student)   # внутрь только ученики
        return parent_obj is None or isinstance(parent_obj, Folder)

    def create_multiple(self, obj_type, parent_item) -> None:
        dialog = AmountWindow(obj_type)
        if dialog.exec_() == QtWidgets.QDialog.Accepted:
            amount = dialog.objects_amount.value()
            names = {
                Student: "Ученик",
                Teacher: "Учитель",
                Subject: "Предмет"
                }
            for i in range(1, amount + 1):
                self.add_object(obj_type(f"{names[obj_type]} {i}"), self.SchoolTree, self.TreeSearchBar, parent_item)

    def matches(self, obj, words) -> bool:
        """Получает объект и слова на вхождение которых проверяем
        True - если хотя бы одно слово входит в имя или теги объекта"""
        haystack = [obj.display_name().lower()]
        haystack += [t.lower() for t in obj.tags]
        return all(any(w in h for h in haystack) for w in words)

    def filter_item(self, item, words, force=False) -> bool:
        """Получает объект и слова для поиска
        Рекурсивно идёт по детям
        Если у детей есть совпадения а у объекта нет то раскрывает его и показывает"""
        obj = item.data(0, QtCore.Qt.UserRole)
        own = force or self.matches(obj, words)

        child_match = False
        for i in range(item.childCount()):
            if self.filter_item(item.child(i), words, force=own):
                child_match = True

        visible = own or child_match
        item.setHidden(not visible)
        if child_match and not own:
            item.setExpanded(True)
        return visible

    def apply_filter(self, obj, text: str) -> None:
        """Получем на вход дерево и слова для поиска в формате строки
        фильтруем все объекты лежащие в корне дерева"""
        words = text.lower().split()
        for i in range(obj.topLevelItemCount()):
            self.filter_item(obj.topLevelItem(i), words)

    def choose_subjects(self, line_edit) -> None:
        """Для предметных кнопок. Получает на вход куда выводить результат,
        после чего запускает окно выбора предметов"""
        tree_item = self.SchoolTree.currentItem()
        if tree_item is None:
            return
        obj = tree_item.data(0, QtCore.Qt.UserRole)

        dialog = Subject_choose_window(
            self.SchoolTree.invisibleRootItem(), obj.subjects, parent=self
        )
        if dialog.exec_() == QtWidgets.QDialog.Accepted:
            obj.subjects = dialog.get_selected()
            self.update_subjects_field(obj, line_edit)

    def subject_names(self) -> dict:
        """Проходит по дереву и возвращает словарь из всех предметов и их айди"""
        names = {}
        it = QtWidgets.QTreeWidgetItemIterator(self.SchoolTree)
        while it.value():
            obj = it.value().data(0, QtCore.Qt.UserRole)
            if isinstance(obj, Subject):
                names[obj.id] = obj.display_name()
            it += 1
        return names

    def update_subjects_field(self, obj, line_edit) -> None:
        """Получает список выбранных предметов и заносит его в строку для отображения"""
        names = self.subject_names()
        shown = [names[i] for i in obj.subjects if i in names]
        line_edit.setText(", ".join(shown))

class Subject_choose_window(QtWidgets.QDialog):
    def __init__(self, source_root, selected_ids=None, parent=None) -> None:
        super().__init__(parent)
        uic.loadUi("subject_choose_window.ui", self)
        self.setWindowIcon(QtGui.QIcon(os.path.join(ICONS_DIR, "app.svg")))
        self.selected_ids = set(selected_ids or [])

        self.fill_tree(source_root)
        self.treeSubjects.expandAll()

    def fill_tree(self, source_root) -> None:
        """Обходит верхний уровень основного дерева и копирует нужное."""
        target_root = self.treeSubjects.invisibleRootItem()
        for i in range(source_root.childCount()):
            self.copy_node(source_root.child(i), target_root)

    def copy_node(self, src_item, dst_parent) -> bool:
        """Копирует узел src_item в dst_parent, если в нём есть предметы.

        Возвращает True, если узел (или что-то внутри него) попал в диалог.
        """
        obj = src_item.data(0, QtCore.Qt.UserRole)

        # Предмет: узел с галочкой
        if isinstance(obj, Subject):
            item = QtWidgets.QTreeWidgetItem()
            item.setText(0, obj.display_name())
            item.setFlags(QtCore.Qt.ItemIsEnabled | QtCore.Qt.ItemIsUserCheckable)
            state = QtCore.Qt.Checked if obj.id in self.selected_ids else QtCore.Qt.Unchecked
            item.setCheckState(0, state)
            item.setData(0, QtCore.Qt.UserRole, obj.id)   # храним id, а не объект
            dst_parent.addChild(item)
            return True

        # Папка или папка предметов (SubjectFolder наследуется от Folder)
        if isinstance(obj, Folder):
            item = QtWidgets.QTreeWidgetItem()
            found = False
            for i in range(src_item.childCount()):
                if self.copy_node(src_item.child(i), item):
                    found = True

            if found:                            # пустые папки не показываем
                item.setText(0, obj.display_name())
                item.setIcon(0, self.style().standardIcon(QtWidgets.QStyle.SP_DirIcon))
                item.setFlags(
                    QtCore.Qt.ItemIsEnabled
                    | QtCore.Qt.ItemIsUserCheckable
                    | QtCore.Qt.ItemIsAutoTristate
                )
                item.setCheckState(0, self.folder_state(item))
                dst_parent.addChild(item)
            return found

        # Кабинеты, учителя, ученики и всё прочее пропускаем
        return False

    def folder_state(self, folder_item):
        states = [folder_item.child(i).checkState(0) for i in range(folder_item.childCount())]
        if all(s == QtCore.Qt.Checked for s in states):
            return QtCore.Qt.Checked
        if all(s == QtCore.Qt.Unchecked for s in states):
            return QtCore.Qt.Unchecked
        return QtCore.Qt.PartiallyChecked

    def get_selected(self) -> list:
        """Возвращает список id отмеченных предметов."""
        ids = []
        it = QtWidgets.QTreeWidgetItemIterator(self.treeSubjects)
        while it.value():
            item = it.value()
            subject_id = item.data(0, QtCore.Qt.UserRole)
            if subject_id is not None and item.checkState(0) == QtCore.Qt.Checked:
                ids.append(subject_id)
            it += 1
        return ids

class AmountWindow(QtWidgets.QDialog):
    def __init__(self, obj_type) -> None:
            super().__init__()
            uic.loadUi("amount_window.ui", self)
            types = {
                Student: "новых учеников",
                Teacher: "новых учителей",
                Subject: "новых предметов", 
            }

            self.setWindowIcon(QtGui.QIcon(os.path.join(ICONS_DIR, "app.svg")))
            self.copy_object.setText(f"Создать несколько {types[obj_type]}")

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    main_window = ObjectEditorWindow()
    folder = main_window.add_object(Folder("Тестовая папка"), main_window.SchoolTree, main_window.TreeSearchBar)
    sub_folder = main_window.add_object(Subject_folder("Тестовый список предметов"), main_window.SchoolTree, main_window.TreeSearchBar, folder)
    stu_folder = main_window.add_object(StudentClass("Тестовый класс"), main_window.SchoolTree, main_window.TreeSearchBar, folder)
    main_window.add_object(Student("Тестовый ученик"), main_window.SchoolTree, main_window.TreeSearchBar, folder)
    main_window.add_object(Teacher("Тестовый учитель"), main_window.SchoolTree, main_window.TreeSearchBar, folder)
    main_window.add_object(Classroom("Тестовый кабинет"), main_window.SchoolTree, main_window.TreeSearchBar, folder)
    main_window.add_object(Subject("Тестовый предмет"), main_window.SchoolTree, main_window.TreeSearchBar, sub_folder)
    main_window.add_object(Student("Тестовый ученик"), main_window.SchoolTree, main_window.TreeSearchBar, stu_folder)
    main_window.show()
    sys.exit(app.exec_())