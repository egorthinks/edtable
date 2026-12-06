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
            None: self.NotSelected
        }

        self.ICONS_FILES = {
            Teacher: "person.svg",
            Student: "person.svg",
            Classroom: "classroom.svg",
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
        self.FileEditor.setCurrentWidget(self.NotSelected)
        self.SchoolTree.customContextMenuRequested.connect(self.show_tree_menu)
        self.SchoolTree.currentItemChanged.connect(self.on_tree_selection_changed)

    def add_object(self, obj, parent_item=None):
        item = QtWidgets.QTreeWidgetItem()
        item.setText(0, obj.display_name())
        item.setData(0, QtCore.Qt.UserRole, obj)

        if isinstance(obj, Folder):
            icon = self.style().standardIcon(QtWidgets.QStyle.SP_DirIcon)
        else:
            icon = self.ICONS.get(type(obj), QtGui.QIcon())
            item.setFlags(item.flags() & ~QtCore.Qt.ItemIsDropEnabled)
        item.setIcon(0, icon)

        if isinstance(obj, (Folder, Classroom)):
            item.setFlags(item.flags() | QtCore.Qt.ItemIsEditable)

        if parent_item is None:
            self.SchoolTree.addTopLevelItem(item)
        else:
            parent_item.addChild(item)
            parent_item.setExpanded(True)
        return item

    def show_tree_menu(self, pos):
        item = self.SchoolTree.itemAt(pos)

        parent_item = None
        if item is not None and isinstance(item.data(0, QtCore.Qt.UserRole), Folder):
            parent_item = item

        menu = QtWidgets.QMenu()
        act_folder = menu.addAction("Создать папку")
        act_room = menu.addAction("Создать кабинет")
        act_student = menu.addAction("Добавить ученика")
        act_teacher = menu.addAction("Добавить учителя")

        chosen = menu.exec_(self.SchoolTree.viewport().mapToGlobal(pos))

        if chosen == act_folder:
            self.add_object(Folder("Новая папка"), parent_item)
        elif chosen == act_room:
            self.add_object(Classroom("Новый кабинет"), parent_item)
        elif chosen == act_student:
            self.add_object(Student("Новый ученик"), parent_item)
        elif chosen == act_teacher:
            self.add_object(Teacher("Новый учитель"), parent_item)    

    def on_tree_selection_changed(self, current, previous):
        if current is None:
            self.FileEditor.setCurrentWidget(self.EDITOR_PAGES[None])
            return

        obj = current.data(0, QtCore.Qt.UserRole)
        page = self.EDITOR_PAGES.get(type(obj), self.NotSelected)
        self.FileEditor.setCurrentWidget(page)

    def on_cell_clicked(self, row, column) -> None:
        table = self.sender()
        item = table.item(row, column)
        state = item.data(QtCore.Qt.UserRole)
        self.apply_state(item, (state + 1) % 3)

    def apply_state(self, item, state) -> None:
        text, color = Table_states[state]
        item.setData(QtCore.Qt.UserRole, state)
        item.setText(text)
        item.setBackground(QtGui.QColor(color))
        item.setTextAlignment(QtCore.Qt.AlignCenter)

    def GetTableState(self) -> list:
        TableState = []
        for row in range(self.SetTimeTable.rowCount()):
            TableState.append([])
            for column in range(self.SetTimeTable.columnCount()):
                TableState[-1].append(self.SetTimeTable.item(row, column).data(QtCore.Qt.UserRole))
        return TableState

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    main_window = ObjectEditorWindow()
    folder = main_window.add_object(Folder("Тестовая папка"))
    main_window.add_object(Student("Тестовый ученик"), folder)
    main_window.add_object(Teacher("Тестовый учитель"), folder)
    main_window.add_object(Classroom("Тестовый кабинет"), folder)
    main_window.show()
    sys.exit(app.exec_())