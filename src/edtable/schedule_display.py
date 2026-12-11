"""Подписи недельной сетки в редакторе и при выгрузке в Excel."""

DAY_SHORT = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def cell_text(lesson, owner_kind):
    if owner_kind == "teacher":
        return f"{lesson.subject_name}\n{lesson.class_name}\nкаб. {lesson.room_name}"
    if owner_kind == "room":
        return f"{lesson.subject_name}\n{lesson.class_name}\n{lesson.teacher_name}"
    return f"{lesson.subject_name}\n{lesson.teacher_name}\nкаб. {lesson.room_name}"
