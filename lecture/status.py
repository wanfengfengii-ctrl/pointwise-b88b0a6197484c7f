from dataclasses import dataclass
from enum import StrEnum
from sqlite3 import Connection

from lecture.storage import ServiceError, require_text


class LectureStatus(StrEnum):
    DRAFT = 'draft'
    OPEN = 'open'
    CLOSED = 'closed'


@dataclass(frozen=True)
class LectureSession:
    lecture_id: str
    title: str
    status: LectureStatus
    frozen_id: int | None
    archive_id: int | None


def read_session(db: Connection, lecture_id: str) -> LectureSession:
    require_text(lecture_id, 'lecture_id')
    row = db.execute(
        'SELECT title, status, frozen_id, archive_id FROM lectures WHERE lecture_id = ?',
        (lecture_id,),
    ).fetchone()
    if row is None:
        raise ServiceError('unknown_lecture', 'Lecture is not registered', 404)
    return LectureSession(
        lecture_id, row['title'], LectureStatus(row['status']),
        row['frozen_id'], row['archive_id'],
    )


def require_open_session(db: Connection, lecture_id: str) -> LectureSession:
    session = read_session(db, lecture_id)
    if session.status != LectureStatus.OPEN:
        raise ServiceError('lecture_not_open', 'Lecture must be open')
    return session


def mark_open(db: Connection, lecture_id: str, frozen_id: int) -> LectureSession:
    changed = db.execute(
        'UPDATE lectures SET status = ?, frozen_id = ? WHERE lecture_id = ? AND status = ?',
        (LectureStatus.OPEN, frozen_id, lecture_id, LectureStatus.DRAFT),
    ).rowcount
    if changed != 1:
        raise ServiceError('open_conflict', 'Lecture cannot be opened from its current state')
    return read_session(db, lecture_id)


def mark_closed(db: Connection, lecture_id: str, archive_id: int) -> LectureSession:
    changed = db.execute(
        'UPDATE lectures SET status = ?, archive_id = ? WHERE lecture_id = ? AND status = ?',
        (LectureStatus.CLOSED, archive_id, lecture_id, LectureStatus.OPEN),
    ).rowcount
    if changed != 1:
        raise ServiceError('close_conflict', 'Lecture cannot be closed from its current state')
    return read_session(db, lecture_id)
