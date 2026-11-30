import os
import sys
import PyQt5

# PyQt5 плохо терпит русские символы в пути, поэтому указываем вручную путь к библиотеке
pyqt_path = os.path.dirname(PyQt5.__file__)
plugin_path = os.path.join(pyqt_path, "Qt5", "plugins")
if not os.path.exists(plugin_path):
    plugin_path = os.path.join(pyqt_path, "Qt", "plugins")

os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = plugin_path

from PyQt5 import QtWidgets, uic

app = QtWidgets.QApplication(sys.argv)
window = uic.loadUi("tree.ui")
window.show()
sys.exit(app.exec_())
