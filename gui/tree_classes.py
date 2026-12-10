"""Узлы дерева и подписи сущностей.

Данные живут в бэкенде, в узле дерева хранится только вид сущности и её
постоянный id из API. Всё остальное читается из проекта по этому id.
"""

from dataclasses import dataclass

# Справочники проекта в порядке показа в дереве: имя атрибута Project -> подписи.
CATALOGS = {
    "rooms": ("кабинет", "Кабинеты"),
    "subjects": ("предмет", "Предметы"),
    "teachers": ("учитель", "Учителя"),
    "classes": ("класс", "Классы"),
    "students": ("ученик", "Ученики"),
    "rules": ("правило", "Правила"),
}
# Ученики показываются внутри своих классов, отдельной папки у них нет.
FOLDERS = ("rooms", "subjects", "teachers", "classes", "rules")
# Служебные узлы без id: настройки сетки и просмотр рассчитанных версий.
SERVICE = {"settings": "Сетка школы", "schedules": "Расписания"}

DAY_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
DAY_NAMES = ("понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье")

RULE_KINDS = {
    "group_daily_limit": "Не больше N уроков в день у класса",
    "teacher_daily_limit": "Не больше N уроков в день у учителя",
    "subject_daily_limit": "Не больше N уроков предмета в день",
    "double_lessons": "Сдвоенные уроки",
    "unavailable": "Недоступное время",
    "pinned": "Закреплённый урок",
    "group_gaps": "Штраф за окна у классов",
    "teacher_gaps": "Штраф за окна у учителей",
    "split_lessons": "Штраф за предмет дважды в день вразбивку",
    "late_lessons": "Штраф за предмет на поздних уроках",
}


@dataclass(frozen=True)
class Node:
    """Узел дерева.

    kind — имя справочника из CATALOGS или служебного узла из SERVICE.
    id — постоянный id из API; у папок и служебных узлов None.
    """

    kind: str
    id: str | None = None

    @property
    def is_folder(self) -> bool:
        return self.id is None and self.kind in CATALOGS


def person_name(card) -> str:
    return " ".join(filter(None, (card.last_name, card.first_name, card.patronymic)))


def card_name(kind: str, card, names: dict | None = None) -> str:
    """Подпись карточки в дереве и в списках связей.

    names — словарь id -> подпись, нужен только правилам (они ссылаются на других).
    """
    if kind == "rooms":
        return card.number
    if kind in ("teachers", "students"):
        return person_name(card)
    if kind == "rules":
        names = names or {}
        label = RULE_KINDS.get(card.kind, card.kind)
        targets = [
            names.get(ref, ref)
            for ref in (card.class_id, card.teacher_id, card.subject_id, card.curriculum_id)
            if ref
        ]
        return f"{label}: {', '.join(targets)}" if targets else label
    return card.name
