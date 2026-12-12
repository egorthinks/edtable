import json
from dataclasses import dataclass

from . import store
from .catalog import Catalog
from .errors import BackendError, storage_errors

# У каждого типа перечислены обязательные ссылки, необязательные ссылки и параметры.
RULE_TYPES = {
    "group_daily_limit": ((), ("class_id",), ("limit",)),
    "teacher_daily_limit": ((), ("teacher_id",), ("limit",)),
    "subject_daily_limit": ((), ("subject_id",), ("limit",)),
    "double_lessons": (("subject_id",), (), ()),
    "unavailable": ((), ("teacher_id", "class_id"), ("slots",)),
    "pinned": (("curriculum_id",), ("room_id",), ("ordinal", "slot")),
    "group_gaps": ((), (), ("weight",)),
    "teacher_gaps": ((), (), ("weight",)),
    "split_lessons": ((), (), ("weight",)),
    "late_lessons": (("subject_id",), (), ("weight", "periods")),
}


class Rules(Catalog):
    def __init__(self, db):
        super().__init__(db, "rules")

    def _validate(self, card):
        if card.kind not in RULE_TYPES:
            raise store.invalid("kind", "Неизвестный тип правила")
        required, optional, params = RULE_TYPES[card.kind]
        for key in ("teacher_id", "class_id", "subject_id", "curriculum_id", "room_id"):
            value = getattr(card, key)
            if key in required and value is None:
                raise store.invalid(key, "Укажите объект правила")
            if key not in required + optional and value is not None:
                raise store.invalid(key, "Неприменимая к правилу ссылка")
        if card.kind == "unavailable" and bool(card.teacher_id) == bool(card.class_id):
            raise store.invalid("teacher_id", "Выберите одного владельца — класс или преподавателя")
        if set(card.params) != set(params):
            raise store.invalid("params", f"Допустимые параметры: {', '.join(params)}")
        dimensions = store.grid(self.db)
        for key, value in card.params.items():
            if key == "slots":
                if not store.slots(value, dimensions, "params"):
                    raise store.invalid("params", "Выберите хотя бы один слот")
            elif key == "slot":
                store.slots([value], dimensions, "params")
            elif key == "periods":
                if not isinstance(value, list) or not value:
                    raise store.invalid("params", "Выберите номера уроков")
                for period in value:
                    store.integer("params", period, 1, dimensions[2])
            elif key == "ordinal":
                hours = self.db.execute(
                    "SELECT hours FROM curriculum WHERE id = ?", (card.curriculum_id,)
                ).fetchone()[0]
                store.integer("params", value, 1, hours)
            else:
                store.integer("params", value, 0)


@dataclass(frozen=True)
class Grid:
    weeks: int
    days: int
    periods: int


class Settings:
    def __init__(self, db):
        self.db = db

    def get(self):
        with storage_errors():
            return Grid(*store.grid(self.db))

    def _conflicts(self, dimensions):
        conflicts = []
        for query in (
            "SELECT id, available_slots FROM rooms WHERE available_slots != '[]'",
            "SELECT id, unavailable_slots FROM teachers WHERE unavailable_slots != '[]'",
        ):
            for entity_id, raw in self.db.execute(query):
                try:
                    store.slots(json.loads(raw), dimensions, "slots")
                except BackendError:
                    conflicts.append(entity_id)
        for rule_id, kind, raw in self.db.execute(
            "SELECT id, kind, params FROM rules "
            "WHERE kind IN ('unavailable', 'pinned', 'late_lessons')"
        ):
            params = json.loads(raw)
            if kind == "late_lessons":
                if max(params["periods"]) > dimensions[2]:
                    conflicts.append(rule_id)
                continue
            slots = [params["slot"]] if kind == "pinned" else params["slots"]
            try:
                store.slots(slots, dimensions, "slots")
            except BackendError:
                conflicts.append(rule_id)
        return conflicts

    def update(self, changes):
        store.fields(changes, {"weeks", "days", "periods"})
        if not changes:
            return self.get()
        with store.edit(self.db):
            current = self.get()
            weeks = store.integer("weeks", changes.get("weeks", current.weeks), 1, 1)
            days = store.integer("days", changes.get("days", current.days), 1, 7)
            periods = store.integer("periods", changes.get("periods", current.periods))
            conflicts = self._conflicts((weeks, days, periods))
            if conflicts:
                raise BackendError(
                    "in_use", "Сетка исключает используемые слоты", related_ids=conflicts
                )
            self.db.execute(
                "UPDATE school_settings SET weeks=?, days=?, periods=?", (weeks, days, periods)
            )
            return self.get()


class Wishes:
    def __init__(self, db):
        self.db = db

    def _owner(self, owner_id):
        for table in ("teachers", "classes"):
            row = self.db.execute(f"SELECT wish FROM {table} WHERE id = ?", (owner_id,)).fetchone()
            if row:
                return table, row[0]
        raise BackendError("not_found", "Участник не найден", entity_id=owner_id)

    def get(self, owner_id):
        with storage_errors():
            return self._owner(owner_id)[1]

    def set(self, owner_id, text):
        if not isinstance(text, str):
            raise store.invalid("text", "Пожелание должно быть строкой")
        with store.edit(self.db):
            table, _ = self._owner(owner_id)
            self.db.execute(f"UPDATE {table} SET wish = ? WHERE id = ?", (text, owner_id))


def readiness(db):
    issues = []
    for table, message in (("rooms", "Добавьте кабинет"), ("curriculum", "Заполните нагрузку")):
        if not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            issues.append(BackendError("missing_data", message, field=table))
    rows = db.execute("""SELECT c.id FROM curriculum c WHERE NOT EXISTS (
                SELECT 1 FROM teacher_subjects ts
                WHERE ts.teacher_id = c.teacher_id AND ts.subject_id = c.subject_id
            ) ORDER BY c.id""")
    for row in rows:
        issues.append(
            BackendError(
                "unqualified_teacher",
                "Предмет отсутствует в списке преподавателя",
                field="teacher_id",
                entity_id=row[0],
            )
        )
    return issues
