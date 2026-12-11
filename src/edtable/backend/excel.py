import os
import re
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd
from xlsxwriter.exceptions import XlsxWriterException

from edtable.schedule_display import DAY_SHORT, cell_text

from .errors import BackendError, storage_errors

DAYS = ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
HEADERS = ("Неделя", "День", "Урок", "Класс", "Предмет", "Преподаватель", "Кабинет")


def _sheet_name(label, used):
    base = re.sub(r"[\x00-\x1f\[\]:*?/\\]", "_", label).strip("'") or "Сетка"
    suffix = ""
    n = 1
    while True:
        name = base[: 31 - len(suffix)].rstrip("'") + suffix
        if name.casefold() not in used:
            used.add(name.casefold())
            return name
        n += 1
        suffix = f" ({n})"


def _literal(sheet, row, col, text, cell_format=None):
    status = sheet.write_string(row, col, text, cell_format)
    if status != 0:
        raise BackendError("export_limit", "Содержимое ячейки превышает ограничение Excel")
    return status


def _workbook(path, version, week, rows, owners, whole_school):
    if len(rows) + 1 > 1048576 or version.periods + 3 > 1048576:
        raise BackendError("export_limit", "Число строк превышает возможности листа Excel")
    records = [
        (r.week, DAYS[r.day], r.period, r.class_name, r.subject_name, r.teacher_name, r.room_name)
        for r in rows
    ]
    with pd.ExcelWriter(
        path,
        engine="xlsxwriter",
        engine_kwargs={
            "options": {
                "strings_to_formulas": False,
                "strings_to_urls": False,
                "strings_to_numbers": False,
            }
        },
    ) as writer:
        book = writer.book
        header = book.add_format({"bold": True, "bg_color": "#21435B", "font_color": "#FFFFFF"})
        title = book.add_format({"bold": True, "font_size": 14, "font_color": "#21435B"})
        grid_style = {
            "align": "center",
            "valign": "vcenter",
            "border": 1,
            "border_color": "#CCCCCC",
        }
        axis = book.add_format(grid_style)
        lesson_format = book.add_format({**grid_style, "text_wrap": True})
        by_class = defaultdict(list)
        if whole_school:
            for row in rows:
                by_class[row.class_id].append(row)
        used = {"занятия", "history"}
        for kind, owner_id, name, _ in owners:
            sheet = book.add_worksheet(_sheet_name(name, used))
            sheet.add_write_handler(str, _literal)
            sheet.merge_range(0, 0, 0, version.days, name, title)
            sheet.merge_range(
                1, 0, 1, version.days, f"Неделя {week}   ·   Версия {version.version_id}"
            )
            sheet.write_row(2, 0, ("Урок", *DAY_SHORT[: version.days]), axis)
            sheet.set_column(0, 0, 6)
            sheet.set_column(1, version.days, 25)
            sheet.hide_gridlines(2)
            sheet.freeze_panes(3, 1)
            sheet.set_row(0, 24)
            for period in range(1, version.periods + 1):
                sheet.write_number(period + 2, 0, period, axis)
                for day in range(version.days):
                    sheet.write_blank(period + 2, day + 1, None, lesson_format)
            for row in by_class[owner_id] if whole_school else rows:
                _literal(sheet, row.period + 2, row.day + 1, cell_text(row, kind), lesson_format)
            sheet.set_landscape()
            sheet.fit_to_pages(1, 1)

        sheet = book.add_worksheet("Занятия")
        # XlsxWriter распознаёт {=...} как формулу даже при strings_to_formulas=False.
        sheet.add_write_handler(str, _literal)
        data = pd.DataFrame(records, columns=HEADERS)
        data.to_excel(writer, sheet_name="Занятия", startrow=1, header=False, index=False)
        sheet.write_row(0, 0, HEADERS, header)
        sheet.set_row(0, 22)
        sheet.freeze_panes(1, 0)
        sheet.autofilter(0, 0, len(rows), len(HEADERS) - 1)
        room_format = book.add_format({"num_format": "@", "align": "left"})
        for col, width in enumerate((10, 16, 8, 18, 30, 40, 18)):
            sheet.set_column(col, col, width, room_format if col == 6 else None)


def write_schedule(path, version, week, rows, owners, *, whole_school):
    path = Path(path).resolve()
    if path.suffix.lower() != ".xlsx":
        raise BackendError("invalid_field", "Выберите файл .xlsx", field="path")
    with storage_errors():
        with NamedTemporaryFile(suffix=".xlsx", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
        try:
            _workbook(temporary, version, week, rows, owners, whole_school)
            os.replace(temporary, path)
        except XlsxWriterException as exc:
            raise BackendError("storage_error", f"Ошибка записи книги: {exc}") from exc
        finally:
            temporary.unlink(missing_ok=True)
    return path
