from __future__ import annotations

import json
from dataclasses import MISSING, asdict, dataclass, field, fields
from uuid import uuid4

from . import store
from .errors import BackendError, storage_errors


@dataclass(frozen=True)
class Subject:
    id: str
    name: str
    room_feature: str | None = None
    allowed_room_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Teacher:
    id: str
    first_name: str
    last_name: str
    patronymic: str | None = None
    room_id: str | None = None
    subject_ids: list[str] = field(default_factory=list)
    unavailable_slots: list[dict] = field(default_factory=list)
    personal_rules: list = field(default_factory=list)


@dataclass(frozen=True)
class SchoolClass:
    id: str
    name: str
    size: int = 0
    home_room_id: str | None = None


@dataclass(frozen=True)
class Student:
    id: str
    first_name: str
    last_name: str
    class_id: str
    patronymic: str | None = None
    personal_rules: list = field(default_factory=list)


@dataclass(frozen=True)
class CurriculumEntry:
    id: str
    class_id: str
    teacher_id: str
    subject_id: str
    hours: int

    def lesson_id(self, ordinal: int) -> str:
        store.integer("ordinal", ordinal, 1, self.hours)
        return f"{self.id}-{ordinal}"


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str
    params: dict = field(default_factory=dict)
    class_id: str | None = None
    teacher_id: str | None = None
    subject_id: str | None = None
    curriculum_id: str | None = None
    room_id: str | None = None


MODELS = {
    "subjects": Subject,
    "teachers": Teacher,
    "classes": SchoolClass,
    "students": Student,
    "curriculum": CurriculumEntry,
    "rules": Rule,
}
LINKS = {
    "allowed_room_ids": ("subject_rooms", "subject_id", "room_id", "rooms"),
    "subject_ids": ("teacher_subjects", "teacher_id", "subject_id", "subjects"),
}
TARGETS = {
    "room_id": "rooms",
    "home_room_id": "rooms",
    "class_id": "classes",
    "teacher_id": "teachers",
    "subject_id": "subjects",
    "curriculum_id": "curriculum",
}


class Catalog:
    def __init__(self, db, table):
        self.db = db
        self.table = table
        self.model = MODELS[table]
        self.fields = {f.name: f for f in fields(self.model)}
        columns = []
        for name in self.fields:
            if name in LINKS:
                link, owner, target, _ = LINKS[name]
                columns.append(f"{store.linked_ids(link, owner, target, table)} AS {name}")
            elif name != "personal_rules":
                columns.append(name)
        self.select = f"SELECT {', '.join(columns)} FROM {table}"

    def _card(self, row):
        values = dict(row)
        for key in ("params", "unavailable_slots", *LINKS):
            if key in values:
                values[key] = json.loads(values[key])
        return self.model(**values)

    def list(self, *, class_id=None):
        with storage_errors():
            sql = self.select
            args = ()
            if class_id is not None:
                if self.table not in {"students", "curriculum", "rules"}:
                    raise store.invalid("class_id", "Фильтр неприменим к этому справочнику")
                sql += " WHERE class_id = ?"
                args = (class_id,)
            return [self._card(row) for row in self.db.execute(sql + " ORDER BY id", args)]

    def get(self, entity_id):
        with storage_errors():
            row = self.db.execute(self.select + " WHERE id = ?", (entity_id,)).fetchone()
            if row is None:
                raise BackendError("not_found", "Объект не найден", entity_id=entity_id)
            return self._card(row)

    def _values(self, changes):
        store.fields(changes, self.fields.keys() - {"id"})
        values = {}
        for key, value in changes.items():
            if key in LINKS:
                value = store.references(self.db, key, LINKS[key][3], value)
            elif key in TARGETS:
                if value is not None or self.fields[key].default is MISSING:
                    value = store.reference(self.db, key, TARGETS[key], value)
            elif key in {"size", "hours"}:
                value = store.integer(key, value, 0 if key == "size" else 1)
            elif key == "unavailable_slots":
                value = store.slots(value, store.grid(self.db), key)
            elif key == "personal_rules":
                if value != []:
                    raise store.invalid(key, "Типы личных правил пока не поддерживаются")
            elif key == "params":
                if not isinstance(value, dict):
                    raise store.invalid(key, "Ожидается словарь параметров")
            elif value is None and self.fields[key].default is None:
                pass
            elif isinstance(value, str) and value.strip():
                value = value.strip()
            else:
                raise store.invalid(key, "Введите непустую строку")
            values[key] = value
        return values

    def _validate(self, card):
        if isinstance(card, CurriculumEntry):
            pins = self.db.execute(
                "SELECT id, params FROM rules WHERE curriculum_id = ?", (card.id,)
            )
            related = [key for key, raw in pins if json.loads(raw).get("ordinal", 0) > card.hours]
            if related:
                raise BackendError(
                    "in_use", "Уроки закреплены в расписании", field="hours", related_ids=related
                )

    def _save(self, card, names, *, create):
        self._validate(card)
        columns = {}
        for name in names:
            value = getattr(card, name)
            if name not in LINKS and name != "personal_rules":
                columns[name] = (
                    store.encode(value) if name in {"unavailable_slots", "params"} else value
                )
        if create:
            columns["id"] = card.id
            params = ", ".join("?" for _ in columns)
            self.db.execute(
                f"INSERT INTO {self.table} ({', '.join(columns)}) VALUES ({params})",
                tuple(columns.values()),
            )
        elif columns:
            assignments = ", ".join(f"{key} = ?" for key in columns)
            self.db.execute(
                f"UPDATE {self.table} SET {assignments} WHERE id = ?", (*columns.values(), card.id)
            )
        for name in LINKS.keys() & names:
            link, owner, target, _ = LINKS[name]
            store.replace_links(self.db, link, owner, target, card.id, getattr(card, name))
        return self.get(card.id)

    def create(self, data):
        with store.edit(self.db):
            values = self._values(data)
            for name, f in self.fields.items():
                if (
                    name != "id"
                    and f.default is MISSING
                    and f.default_factory is MISSING
                    and name not in values
                ):
                    raise store.invalid(name, "Заполните обязательное поле")
            card = self.model(id=f"{self.table}-{uuid4()}", **values)
            return self._save(card, self.fields.keys() - {"id"}, create=True)

    def update(self, entity_id, changes):
        if isinstance(changes, dict) and not changes:
            return self.get(entity_id)
        with store.edit(self.db):
            current = self.get(entity_id)
            values = self._values(changes)
            card = self.model(**{**asdict(current), **values})
            return self._save(card, values.keys(), create=False)

    def delete(self, entity_id):
        store.remove(self.db, self.table, entity_id)
