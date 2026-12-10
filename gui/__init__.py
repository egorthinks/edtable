"""Редактор школы на PyQt5 поверх локального API edtable.backend.

Запуск: ``python -m gui`` из корня репозитория (пакет edtable должен быть
установлен через ``pip install -e .``).
"""

import os

import PyQt5

# PyQt5 плохо терпит русские символы в пути, поэтому путь к плагинам указываем вручную.
# Делается до первого импорта QtWidgets, поэтому живёт здесь, а не в модулях окна.
_pyqt = os.path.dirname(PyQt5.__file__)
_plugins = os.path.join(_pyqt, "Qt5", "plugins")
if not os.path.exists(_plugins):
    _plugins = os.path.join(_pyqt, "Qt", "plugins")
os.environ.setdefault("QT_QPA_PLATFORM_PLUGIN_PATH", _plugins)
