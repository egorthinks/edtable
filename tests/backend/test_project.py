import shutil
import sqlite3
from contextlib import closing

import pytest

from edtable.backend import BackendError, create_project, open_project


def test_room_lifecycle(tmp_path):
    slot = {"week": 1, "day": 5, "period": 10}
    with create_project(tmp_path) as project:
        assert project.rooms.list() == []
        room = project.rooms.create(
            {"number": " 101А ", "capacity": 24, "features": ["lab"], "available_slots": [slot]}
        )
        assert room.number == "101А"
    with open_project(tmp_path) as reopened:
        assert reopened.id == project.id
        assert reopened.rooms.get(room.id) == room
        renamed = reopened.rooms.update(room.id, {"number": "102А"})
    with open_project(tmp_path) as reopened:
        assert reopened.rooms.get(room.id) == renamed
        assert renamed.capacity == 24 and renamed.features == ["lab"]
        assert renamed.available_slots == [slot] and renamed.allowed_subject_ids == []
        cleared = reopened.rooms.update(room.id, {"capacity": None, "available_slots": []})
        assert cleared.capacity is None and cleared.available_slots == []
        reopened.rooms.delete(room.id)
        assert reopened.rooms.list() == []
        with pytest.raises(BackendError, match="не найден") as err:
            reopened.rooms.get(room.id)
        assert err.value.code == "not_found"


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"capacity": True}, "capacity"),
        ({"capacity": 0}, "capacity"),
        ({"number": "  "}, "number"),
        ({"features": "lab"}, "features"),
        ({"allowed_subject_ids": ["unknown"]}, "allowed_subject_ids"),
        ({"available_slots": [{"week": 1, "day": 0, "period": 11}]}, "available_slots"),
        ({"available_slots": [{"week": 2, "day": 0, "period": 1}]}, "available_slots"),
        ({"id": "other"}, "id"),
    ],
)
def test_invalid_patch_preserves_card_and_revision(tmp_path, changes, field):
    with create_project(tmp_path) as project:
        room = project.rooms.create({"number": "101"})
        with pytest.raises(BackendError) as err:
            project.rooms.update(room.id, {"number": "201", **changes})
        assert (err.value.code, err.value.field) == ("invalid_field", field)
        assert project.rooms.get(room.id) == room
    with closing(sqlite3.connect(tmp_path / "school.sqlite")) as db:
        assert db.execute("SELECT revision FROM school_settings").fetchone() == (1,)


def test_unique_number_and_independent_edits(tmp_path):
    with create_project(tmp_path) as first, open_project(tmp_path) as second:
        room = first.rooms.create({"number": "Актовый зал"})
        with pytest.raises(BackendError) as err:
            second.rooms.create({"number": "  актовый ЗАЛ "})
        assert (err.value.code, err.value.field) == ("duplicate", "number")
        second.rooms.update(room.id, {"capacity": 100})
        updated = first.rooms.update(room.id, {"features": ["stage"]})
        assert updated.capacity == 100
        first.rooms.create({"number": "101"})
        assert [r.number for r in second.rooms.list()] == ["101", "Актовый зал"]


def test_create_preserves_existing_directory(tmp_path):
    existing = tmp_path / "notes.txt"
    existing.write_text("test")
    with pytest.raises(BackendError) as err:
        create_project(tmp_path)
    assert err.value.code == "project_exists"
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_text() == "test"


@pytest.mark.parametrize("damage", ["missing", "foreign", "future", "garbage"])
def test_open_invalid_pair(tmp_path, damage):
    directory = tmp_path / "school"
    create_project(directory).close()
    file = directory / "schedules.sqlite"
    if damage == "missing":
        file.unlink()
    elif damage == "foreign":
        other = tmp_path / "other"
        create_project(other).close()
        shutil.copyfile(other / "schedules.sqlite", file)
    elif damage == "future":
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE metadata SET schema_version = 999")
    else:
        file.write_bytes(b"broken database")
    with pytest.raises(BackendError) as err:
        open_project(directory)
    assert err.value.code == ("unsupported_schema" if damage == "future" else "invalid_project")
    if damage == "missing":
        assert not file.exists()
