from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from uuid import uuid4

from . import store
from .errors import BackendError, storage_errors
from .store import invalid as _invalid


@dataclass(frozen=True)
class RoomSummary:
    id: str
    number: str


@dataclass(frozen=True)
class RoomCard(RoomSummary):
    capacity: int | None
    features: list[str]
    allowed_subject_ids: list[str]
    available_slots: list[dict[str, int]]


class Rooms:
    def __init__(self, db: sqlite3.Connection):
        self._db = db

    def list(self) -> list[RoomSummary]:
        with storage_errors():
            return [
                RoomSummary(*row)
                for row in self._db.execute("SELECT id, number FROM rooms ORDER BY number_key, id")
            ]

    def get(self, room_id: str) -> RoomCard:
        with storage_errors():
            subjects = store.linked_ids("room_subjects", "room_id", "subject_id", "rooms")
            row = self._db.execute(
                f"SELECT *, {subjects} AS subjects FROM rooms WHERE id = ?", (room_id,)
            ).fetchone()
            if row is None:
                raise BackendError("not_found", "Кабинет не найден", entity_id=room_id)
            return RoomCard(
                row["id"],
                row["number"],
                row["capacity"],
                json.loads(row["features"]),
                json.loads(row["subjects"]),
                json.loads(row["available_slots"]),
            )

    def _columns(self, data, room_id):
        if not isinstance(data, Mapping):
            raise _invalid(None, "Ожидается набор полей кабинета")
        columns = {}
        for field, value in data.items():
            if field == "number":
                if not isinstance(value, str) or not value.strip():
                    raise _invalid(field, "Введите номер кабинета")
                columns["number"] = value.strip()
                columns["number_key"] = value.strip().casefold()
                duplicate = self._db.execute(
                    "SELECT id FROM rooms WHERE number_key = ? AND id != ?",
                    (columns["number_key"], room_id),
                ).fetchone()
                if duplicate:
                    raise BackendError(
                        "duplicate", "Номер уже занят", field=field, entity_id=room_id
                    )
            elif field == "capacity":
                if value is not None and (type(value) is not int or not 1 <= value < 2**63):
                    raise _invalid(field, "Вместимость должна быть положительным целым числом")
                columns["capacity"] = value
            elif field == "features":
                if not isinstance(value, list) or not all(
                    isinstance(item, str) and item.strip() for item in value
                ):
                    raise _invalid(field, "Оснащение должно быть списком непустых строк")
                features = list(dict.fromkeys(item.strip() for item in value))
                columns["features"] = json.dumps(features, ensure_ascii=False)
            elif field == "available_slots":
                columns["available_slots"] = json.dumps(
                    store.slots(value, store.grid(self._db), field)
                )
            elif field == "allowed_subject_ids":
                columns[field] = store.references(self._db, field, "subjects", value)
            else:
                raise _invalid(field, "Неизвестное или недоступное для записи поле")
        return columns

    def _set_subjects(self, room_id, subjects):
        store.replace_links(self._db, "room_subjects", "room_id", "subject_id", room_id, subjects)

    def create(self, data) -> RoomCard:
        room_id = str(uuid4())
        with store.edit(self._db):
            columns = self._columns(data, room_id)
            subjects = columns.pop("allowed_subject_ids", [])
            if "number" not in columns:
                raise _invalid("number", "Введите номер кабинета")
            columns["id"] = room_id
            names = ", ".join(columns)
            params = ", ".join("?" for _ in columns)
            self._db.execute(
                f"INSERT INTO rooms ({names}) VALUES ({params})", tuple(columns.values())
            )
            self._set_subjects(room_id, subjects)
            return self.get(room_id)

    def update(self, room_id: str, changes) -> RoomCard:
        if isinstance(changes, Mapping) and not changes:
            return self.get(room_id)
        with store.edit(self._db):
            self.get(room_id)
            columns = self._columns(changes, room_id)
            if "allowed_subject_ids" in columns:
                self._set_subjects(room_id, columns.pop("allowed_subject_ids"))
            if columns:
                assignments = ", ".join(f"{name} = ?" for name in columns)
                self._db.execute(
                    f"UPDATE rooms SET {assignments} WHERE id = ?", (*columns.values(), room_id)
                )
            return self.get(room_id)

    def delete(self, room_id: str) -> None:
        store.remove(self._db, "rooms", room_id)
