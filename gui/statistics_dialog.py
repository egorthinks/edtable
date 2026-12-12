from PyQt5 import QtCore, QtGui, QtWidgets

from edtable.backend import BackendError
from gui.schedule_view import version_title


class StatisticsDialog(QtWidgets.QDialog):
    def __init__(self, project, versions, selected, parent):
        super().__init__(parent)
        self.setWindowTitle("Статистика расчёта")
        self.resize(880, 570)
        self.project = project
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(14)
        top = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel("Итоги по школе")
        title.setObjectName("heading")
        top.addWidget(title, 1)
        self.versions = QtWidgets.QComboBox()
        for version in versions:
            self.versions.addItem(version_title(version), version.version_id)
        self.versions.setCurrentIndex(max(0, self.versions.findData(selected)))
        top.addWidget(self.versions)
        layout.addLayout(top)
        metrics = QtWidgets.QHBoxLayout()
        self.values = []
        for label in ("Уроки", "Окна у классов", "Окна у учителей", "Нарушения правил"):
            card = QtWidgets.QFrame()
            card.setObjectName("metric")
            column = QtWidgets.QVBoxLayout(card)
            value = QtWidgets.QLabel()
            value.setObjectName("value")
            column.addWidget(value)
            column.addWidget(QtWidgets.QLabel(label))
            metrics.addWidget(card, 1)
            self.values.append(value)
        layout.addLayout(metrics)
        self.status = QtWidgets.QLabel()
        layout.addWidget(self.status)
        self.summary = QtWidgets.QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = QtWidgets.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Участник", "Пожелание", "Ставка", "Результат"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.verticalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeToContents)
        layout.addWidget(self.table, 1)
        close = QtWidgets.QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        layout.addWidget(close, 0, QtCore.Qt.AlignRight)
        self.versions.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.table.setRowCount(0)
        self.table.hide()
        self.status.clear()
        for value in self.values:
            value.setText("—")
        try:
            stats = self.project.schedules.statistics(self.versions.currentData())
        except BackendError as exc:
            self.summary.setText(exc.message)
            return
        lessons = str(stats.lessons)
        if stats.planned is not None:
            lessons += f" из {stats.planned}"
        result = "Оптимум доказан" if stats.solver_status == "OPTIMAL" else "Решение найдено"
        self.status.setText(f"{result} за {stats.seconds:.2f} с")
        counts = (lessons, stats.class_gaps, stats.teacher_gaps, stats.violations)
        for value, count in zip(self.values, counts, strict=True):
            if count is not None:
                value.setText(str(count))
        if stats.wishes is None:
            self.summary.setText("В этой версии подробности о пожеланиях ещё не сохранялись.")
            return
        if not stats.wishes:
            self.summary.setText("В расчёте нет распознанных пожеланий.")
            return
        won = [w for w in stats.wishes if w["won"]]
        earned = sum(w["points"] for w in won)
        total = sum(w["points"] for w in stats.wishes)
        summary = f"Выполнено пожеланий: {len(won)} из {len(stats.wishes)}"
        if total:
            summary += f"    ·    Выиграно очков: {earned} из {total} ({earned / total:.0%})"
        if any(w["reason"] for w in stats.wishes):
            summary += "\nОтклонённые пожелания исключены до распределения очков."
        self.summary.setText(summary)
        self.table.show()
        self.table.setRowCount(len(stats.wishes))
        ordered = sorted(stats.wishes, key=lambda w: (w["won"], w["owner"]))
        for index, wish in enumerate(ordered):
            text = wish["text"]
            status = "Выполнено" if wish["won"] else "Не выполнено"
            if wish["reason"]:
                status = "Отклонено"
                text += "\n" + wish["reason"]
            values = [wish["owner"], text, str(wish["points"] or "—"), status]
            for col, value in enumerate(values):
                item = QtWidgets.QTableWidgetItem(value)
                item.setToolTip(value)
                if col == 3:
                    item.setForeground(QtGui.QColor("#087762" if wish["won"] else "#A3490A"))
                self.table.setItem(index, col, item)
