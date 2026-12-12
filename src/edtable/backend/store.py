import json
import sqlite3
from collections.abc import Mapping
from contextlib import contextmanager

from .errors import BackendError, storage_errors


def invalid(field, message):
    return BackendError("invalid_field", message, field=field)


def fields(data, allowed):
    if not isinstance(data, Mapping):
        raise invalid(None, "Ожидается набор полей")
    for key in data:
        if key not in allowed:
            raise invalid(key, "Неизвестное или недоступное для записи поле")


def integer(field, value, minimum=1, maximum=2**63 - 1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise invalid(field, "Целое число вне допустимого диапазона")
    return value


def reference(db, field, table, value):
    if (
        not isinstance(value, str)
        or not db.execute(f"SELECT 1 FROM {table} WHERE id = ?", (value,)).fetchone()
    ):
        raise invalid(field, "Связанный объект не найден")
    return value


def references(db, field, table, values):
    if not isinstance(values, list):
        raise invalid(field, "Ожидается список идентификаторов")
    return sorted({reference(db, field, table, v) for v in values})


def replace_links(db, table, owner, target, owner_id, values):
    db.execute(f"DELETE FROM {table} WHERE {owner} = ?", (owner_id,))
    db.executemany(
        f"INSERT INTO {table} ({owner}, {target}) VALUES (?, ?)",
        [(owner_id, item) for item in values],
    )


def grid(db):
    return tuple(db.execute("SELECT weeks, days, periods FROM school_settings").fetchone())


def slots(value, dimensions, field):
    result = set()
    if not isinstance(value, list):
        raise invalid(field, "Ожидается список слотов")
    weeks, days, periods = dimensions
    for slot in value:
        if not isinstance(slot, dict) or slot.keys() != {"week", "day", "period"}:
            raise invalid(field, "Укажите неделю, день и номер урока")
        week = integer(field, slot["week"], 1, weeks)
        day = integer(field, slot["day"], 0, days - 1)
        period = integer(field, slot["period"], 1, periods)
        result.add((week, day, period))
    return [{"week": w, "day": d, "period": p} for w, d, p in sorted(result)]


@contextmanager
def edit(db):
    with storage_errors(), db:
        db.execute("BEGIN IMMEDIATE")
        yield
        db.execute("UPDATE school_settings SET revision = revision + 1 WHERE singleton = 1")


# Для каждой входящей ссылки указываем, какую карточку открыть при ошибке удаления.
DEPENDENCIES = {
    "rooms": [
        ("classes", "id", "home_room_id"),
        ("teachers", "id", "room_id"),
        ("subject_rooms", "subject_id", "room_id"),
        ("rules", "id", "room_id"),
    ],
    "subjects": [
        ("teacher_subjects", "teacher_id", "subject_id"),
        ("room_subjects", "room_id", "subject_id"),
        ("curriculum", "id", "subject_id"),
        ("rules", "id", "subject_id"),
    ],
    "teachers": [("curriculum", "id", "teacher_id"), ("rules", "id", "teacher_id")],
    "classes": [
        ("students", "id", "class_id"),
        ("curriculum", "id", "class_id"),
        ("rules", "id", "class_id"),
    ],
    "curriculum": [("rules", "id", "curriculum_id")],
}


def remove(db, table, entity_id):
    with edit(db):
        related = set()
        for source, owner, column in DEPENDENCIES.get(table, ()):
            rows = db.execute(f"SELECT {owner} FROM {source} WHERE {column} = ?", (entity_id,))
            related.update(row[0] for row in rows)
        if related:
            raise BackendError(
                "in_use",
                "Объект используется в других записях",
                entity_id=entity_id,
                related_ids=sorted(related),
            )
        if not db.execute(f"DELETE FROM {table} WHERE id = ?", (entity_id,)).rowcount:
            raise BackendError("not_found", "Объект не найден", entity_id=entity_id)


class _JsonArray:
    """Замена json_group_array для SQLite без расширения JSON1 в Python 3.8."""

    def __init__(self):
        self.values = []

    def step(self, value):
        self.values.append(value)

    def finalize(self):
        return encode(self.values)


def configure_school(db):
    db.row_factory = sqlite3.Row
    try:
        db.execute("SELECT json_group_array(1)")
    except sqlite3.OperationalError as exc:
        if "no such function" not in str(exc):
            raise
        db.create_aggregate("json_group_array", 1, _JsonArray)


def linked_ids(table, owner, target, base):
    return (
        f"(SELECT coalesce(json_group_array({target}), '[]') FROM "
        f"(SELECT {target} FROM {table} WHERE {owner} = {base}.id ORDER BY {target}))"
    )


def encode(value):
    return json.dumps(value, ensure_ascii=False)
