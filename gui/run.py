"""Фоновый расчёт: один запуск, опрос состояния таймером в потоке интерфейса."""

from __future__ import annotations

from PyQt5 import QtCore

from edtable.backend import BackendError

ACTIVE = ("queued", "running")
POLL_MS = 300


class RunController(QtCore.QObject):
    """Следит за одним запуском. Сам расчёт идёт в потоке бэкенда, окно остаётся отзывчивым.

    Сигналы:
    progress(run) — запуск ещё в очереди или считается;
    finished(run, error) — конечный статус (error — BackendError, если опрос не удался).
    """

    progress = QtCore.pyqtSignal(object)
    finished = QtCore.pyqtSignal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = None
        self.run_id: str | None = None
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.poll)

    @property
    def active(self) -> bool:
        return self.run_id is not None

    def start(self, project, options: dict) -> str:
        """Ровно один вызов start_generation на запуск. BackendError уходит вызывающему."""
        if self.active:
            raise RuntimeError("Расчёт уже идёт")
        run_id = project.start_generation(options)
        self.project = project
        self.run_id = run_id
        self.timer.start()
        return run_id

    def poll(self) -> None:
        if not self.active:
            self.timer.stop()
            return
        try:
            run = self.project.get_run(self.run_id)
        except BackendError as exc:
            self._finish(None, exc)
            return
        if run.status in ACTIVE:
            self.progress.emit(run)
        else:
            self._finish(run, None)

    def _finish(self, run, error) -> None:
        self.timer.stop()
        self.run_id = None
        self.project = None
        self.finished.emit(run, error)

    def stop(self) -> None:
        """Остановить опрос старого проекта (сам расчёт дождётся project.close())."""
        self.timer.stop()
        self.run_id = None
        self.project = None
