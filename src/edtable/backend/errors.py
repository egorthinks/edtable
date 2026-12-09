import sqlite3
from contextlib import contextmanager


class BackendError(Exception):
    def __init__(self, code, message, *, field=None, entity_id=None, related_ids=()):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.entity_id = entity_id
        self.related_ids = list(related_ids)


@contextmanager
def storage_errors():
    try:
        yield
    except (OSError, sqlite3.Error) as exc:
        raise BackendError("storage_error", f"Ошибка хранилища: {exc}") from exc
