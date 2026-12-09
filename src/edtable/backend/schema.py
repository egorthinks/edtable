"""Переход от проекта с кабинетами к полному учебному плану."""

SCHOOL_V2 = """
CREATE TABLE subjects (
    id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, room_feature TEXT
);
CREATE TABLE teachers (
    id TEXT PRIMARY KEY NOT NULL, last_name TEXT NOT NULL, first_name TEXT NOT NULL,
    patronymic TEXT, room_id TEXT REFERENCES rooms,
    unavailable_slots TEXT NOT NULL DEFAULT '[]', wish TEXT NOT NULL DEFAULT ''
);
CREATE TABLE classes (
    id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL CHECK(size >= 0),
    home_room_id TEXT REFERENCES rooms, wish TEXT NOT NULL DEFAULT ''
);
CREATE TABLE students (
    id TEXT PRIMARY KEY NOT NULL, last_name TEXT NOT NULL, first_name TEXT NOT NULL,
    patronymic TEXT, class_id TEXT NOT NULL REFERENCES classes
);
CREATE INDEX students_class ON students(class_id);
CREATE TABLE curriculum (
    id TEXT PRIMARY KEY NOT NULL, class_id TEXT NOT NULL REFERENCES classes,
    teacher_id TEXT NOT NULL REFERENCES teachers, subject_id TEXT NOT NULL REFERENCES subjects,
    hours INTEGER NOT NULL CHECK(hours > 0)
);
CREATE INDEX curriculum_class ON curriculum(class_id);
CREATE TABLE teacher_subjects (
    teacher_id TEXT REFERENCES teachers ON DELETE CASCADE,
    subject_id TEXT REFERENCES subjects, PRIMARY KEY (teacher_id, subject_id)
);
CREATE TABLE subject_rooms (
    subject_id TEXT REFERENCES subjects ON DELETE CASCADE,
    room_id TEXT REFERENCES rooms, PRIMARY KEY (subject_id, room_id)
);
CREATE TABLE room_subjects (
    room_id TEXT REFERENCES rooms ON DELETE CASCADE,
    subject_id TEXT REFERENCES subjects, PRIMARY KEY (room_id, subject_id)
);
CREATE TABLE rules (
    id TEXT PRIMARY KEY NOT NULL, kind TEXT NOT NULL, params TEXT NOT NULL,
    class_id TEXT REFERENCES classes, teacher_id TEXT REFERENCES teachers,
    subject_id TEXT REFERENCES subjects, curriculum_id TEXT REFERENCES curriculum,
    room_id TEXT REFERENCES rooms
);
"""


SCHEDULES_V2 = """
CREATE TABLE runs (
    id TEXT PRIMARY KEY, pid INTEGER NOT NULL, started_process REAL NOT NULL,
    status TEXT NOT NULL, source_revision INTEGER, diagnostics TEXT NOT NULL DEFAULT '[]',
    parser_name TEXT, solver_status TEXT, seconds REAL, objective REAL, bound REAL
);
CREATE TABLE versions (
    id TEXT PRIMARY KEY, run_id TEXT NOT NULL UNIQUE REFERENCES runs,
    source_revision INTEGER NOT NULL, created_at TEXT NOT NULL,
    weeks INTEGER NOT NULL, days INTEGER NOT NULL, periods INTEGER NOT NULL
);
CREATE TABLE owners (
    version_id TEXT NOT NULL REFERENCES versions, kind TEXT NOT NULL, id TEXT NOT NULL,
    name TEXT NOT NULL, class_id TEXT, size INTEGER, features TEXT, room_feature TEXT,
    PRIMARY KEY (version_id, kind, id)
);
CREATE TABLE lessons (
    version_id TEXT NOT NULL REFERENCES versions, lesson_id TEXT NOT NULL, week INTEGER NOT NULL,
    day INTEGER NOT NULL, period INTEGER NOT NULL, class_id TEXT NOT NULL,
    subject_id TEXT NOT NULL, teacher_id TEXT NOT NULL, room_id TEXT NOT NULL,
    PRIMARY KEY (version_id, lesson_id)
);
CREATE INDEX lessons_class ON lessons(version_id, class_id, week, day, period);
CREATE INDEX lessons_teacher ON lessons(version_id, teacher_id, week, day, period);
CREATE INDEX lessons_room ON lessons(version_id, room_id, week, day, period);
"""


def migrate_v2(db, schema):
    with db:
        db.execute("BEGIN IMMEDIATE")
        (version,) = db.execute("SELECT schema_version FROM metadata").fetchone()
        if version == 1:
            # executescript фиксирует текущую транзакцию до выполнения DDL.
            for statement in schema.split(";"):
                if statement.strip():
                    db.execute(statement)
            db.execute("UPDATE metadata SET schema_version = 2 WHERE singleton = 1")
