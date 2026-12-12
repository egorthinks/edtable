"""Общие помощники для тестов (conftest — только для фикстур)."""

from __future__ import annotations

from xml.etree import ElementTree as ET
from zipfile import ZipFile

from edtable.scheduler import SchedulingProblem, TimeSlot


def grid(days: int = 2, periods: int = 4) -> tuple[TimeSlot, ...]:
    return tuple(TimeSlot(d, p) for d in range(days) for p in range(1, periods + 1))


def with_rules(problem: SchedulingProblem, *constraints, bids=()) -> SchedulingProblem:
    return SchedulingProblem(
        problem.lessons,
        problem.rooms,
        problem.slots,
        problem.constraints + tuple(constraints),
        tuple(bids) or problem.bids,
    )


def read_xlsx(path):
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(path) as archive:
        names = [
            s.get("name") for s in ET.fromstring(archive.read("xl/workbook.xml")).iter(ns + "sheet")
        ]
        strings = [
            "".join(el.itertext()) for el in ET.fromstring(archive.read("xl/sharedStrings.xml"))
        ]
        result = {}
        for i, name in enumerate(names, 1):
            sheet = ET.fromstring(archive.read(f"xl/worksheets/sheet{i}.xml"))
            assert sheet.find(".//" + ns + "pane") is not None
            assert sheet.find(".//" + ns + "f") is None
            if name == "Занятия":
                assert sheet.find(ns + "autoFilter") is not None
            values = {}
            for cell in sheet.iter(ns + "c"):
                v = cell.findtext(ns + "v")
                if v is not None:
                    values[cell.get("r")] = strings[int(v)] if cell.get("t") == "s" else int(v)
            result[name] = values
        return result
