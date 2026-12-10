import sys

from PyQt5 import QtWidgets

from gui.object_editor import ObjectEditorWindow


def main() -> int:
    app = QtWidgets.QApplication(sys.argv)
    window = ObjectEditorWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())
