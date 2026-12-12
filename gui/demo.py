"""Каждый запуск примера открывает независимую редактируемую копию."""

from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp
from zipfile import BadZipFile, ZipFile

from PyQt5.QtCore import QStandardPaths

from edtable.backend import BackendError, open_project

DEMO = Path(__file__).resolve().parents[1] / "examples" / "demo.zip"


def open_demo():
    documents = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
    parent = Path(documents) / "EdTable"
    try:
        parent.mkdir(parents=True, exist_ok=True)
        path = Path(mkdtemp(dir=parent, prefix="Демошкола-"))
        try:
            with ZipFile(DEMO) as archive:
                for name in ("school.sqlite", "schedules.sqlite"):
                    (path / name).write_bytes(archive.read(name))
            return open_project(path)
        except Exception:
            rmtree(path)
            raise
    except (OSError, KeyError, BadZipFile) as exc:
        raise BackendError("invalid_project", f"Не удалось открыть демошколу: {exc}") from exc
