from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import sqlite3


@dataclass(frozen=True)
class HttpReply:
    """An operation result that must be sent with an explicit HTTP status."""

    status: int
    payload: object


class ServiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 409):
        super().__init__(message)
        self.code = code
        self.status = status


def connect_database(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys = ON')
        return db
    except BaseException:
        db.close()
        raise


@contextmanager
def transaction(db: sqlite3.Connection, *, write: bool = False) -> Iterator[None]:
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def require_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ServiceError('invalid_input', f'{field} must be a nonempty string', 400)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise ServiceError('invalid_input', f'{field} must contain valid Unicode', 400) from error
    return value


def require_number(value: object, field: str) -> int:
    if type(value) is not int or not 1 <= value <= (1 << 63) - 1:
        raise ServiceError('invalid_input', f'{field} must be a positive SQLite integer', 400)
    return value
