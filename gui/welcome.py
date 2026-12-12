"""Стартовая страница школьного портала."""

from PyQt5 import QtCore, QtGui, QtWidgets


def apply_desktop_grid(widget):
    tile = QtGui.QPixmap(16, 16)
    tile.fill(QtGui.QColor("#cbc7bb"))
    painter = QtGui.QPainter(tile)
    painter.setPen(QtGui.QColor("#bfbbaf"))
    painter.drawLine(0, 0, 15, 0)
    painter.drawLine(0, 0, 0, 15)
    painter.end()
    palette = widget.palette()
    palette.setBrush(QtGui.QPalette.Window, QtGui.QBrush(tile))
    widget.setPalette(palette)
    widget.setAutoFillBackground(True)


def panel(layout, row, column, title, style):
    frame = QtWidgets.QFrame()
    frame.setObjectName("panel")
    layout.addWidget(frame, row, column)
    box = QtWidgets.QVBoxLayout(frame)
    box.setContentsMargins(5, 5, 5, 5)
    heading = QtWidgets.QLabel(title)
    heading.setObjectName(style)
    box.addWidget(heading)
    return box


class WelcomePage(QtWidgets.QWidget):
    def __init__(self, main):
        super().__init__()
        layout = QtWidgets.QGridLayout(self)
        portal = QtWidgets.QWidget()
        portal.setMaximumWidth(860)
        portal.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        layout.addWidget(portal)
        page = QtWidgets.QGridLayout(portal)
        page.setSpacing(12)
        page.setColumnStretch(0, 2)
        page.setColumnStretch(1, 1)

        header = QtWidgets.QFrame()
        header.setObjectName("panel")
        page.addWidget(header, 0, 0, 1, 2)
        masthead = QtWidgets.QVBoxLayout(header)
        masthead.setContentsMargins(0, 0, 0, 10)
        bar = QtWidgets.QLabel("■  EDTABLE   /   ГЛАВНАЯ")
        bar.setObjectName("titleBar")
        masthead.addWidget(bar)
        title = QtWidgets.QLabel("EdTable")
        title.setObjectName("brand")
        masthead.addWidget(title)
        subtitle = QtWidgets.QLabel("Составление школьного расписания на неделю")
        subtitle.setIndent(22)
        masthead.addWidget(subtitle)

        projects = panel(page, 1, 0, "Работа с проектом", "sectionBar")
        for label, description, action in (
            (
                "Открыть проект…",
                "Выберите папку с сохранёнными данными школы.",
                main.open_project_action,
            ),
            (
                "Создать проект…",
                "Начните с пустой папки и заполните справочники.",
                main.create_project_action,
            ),
        ):
            entry = QtWidgets.QFrame()
            entry.setObjectName("entry")
            box = QtWidgets.QVBoxLayout(entry)
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(action)
            box.addWidget(button, 0, QtCore.Qt.AlignLeft)
            hint = QtWidgets.QLabel(description)
            hint.setWordWrap(True)
            box.addWidget(hint)
            projects.addWidget(entry, 1)

        demo = panel(page, 1, 1, "Демошкола", "sideBar")
        data = QtWidgets.QGridLayout()
        data.setSpacing(1)
        for row, (label, value) in enumerate(
            (("Классы", "4"), ("Учителя", "11"), ("Уроки в неделю", "112"), ("Версии", "2"))
        ):
            data.addWidget(QtWidgets.QLabel(label), row, 0)
            number = QtWidgets.QLabel(value)
            number.setObjectName("number")
            data.addWidget(number, row, 1)
        data.setColumnStretch(0, 2)
        data.setColumnStretch(1, 1)
        demo.addLayout(data)
        button = QtWidgets.QPushButton("Открыть демошколу")
        button.clicked.connect(main.open_demo_action)
        demo.addWidget(button)
        note = QtWidgets.QLabel("При каждом открытии создаётся отдельная копия.")
        note.setWordWrap(True)
        demo.addWidget(note)
