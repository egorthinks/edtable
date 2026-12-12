import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from gui.__main__ import ObjectEditorWindow, QtWidgets, main


def smoke_test():
    """Проверка ресурсов, нативных библиотек и Excel внутри собранного exe."""
    from gui.demo import DEMO
    from gui.statistics_dialog import StatisticsDialog

    from edtable.backend import open_project

    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QtWidgets.QApplication([])
    window = ObjectEditorWindow()
    with TemporaryDirectory() as folder:
        path = Path(folder)
        with ZipFile(DEMO) as archive:
            for name in ("school.sqlite", "schedules.sqlite"):
                archive.extract(name, path)
        with open_project(path) as project:
            run_id = project.start_generation()
        with open_project(path) as project:
            run = project.get_run(run_id)
            if run.status != "succeeded" or len(run.assignments) != 112:
                raise RuntimeError(run.diagnostics)
            versions = project.schedules.list_versions()
            dialog = StatisticsDialog(project, versions, run.version_id, window)
            if not dialog.table.rowCount():
                raise RuntimeError("Missing wish statistics")
            book = project.schedules.export_xlsx(run.version_id, path / "school.xlsx")
            with ZipFile(book) as archive:
                archive.read("xl/worksheets/sheet1.xml")
    window.close()
    app.processEvents()


if __name__ == "__main__":
    if sys.argv[1:] == ["--smoke-test"]:
        smoke_test()
    else:
        sys.exit(main())
