from sqlite3 import Connection

from lecture.status import LectureSession, LectureStatus, read_session
from lecture.storage import ServiceError, require_text, transaction


def initialize_sessions(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS lectures (
            lecture_id TEXT PRIMARY KEY NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            frozen_id INTEGER REFERENCES lexicon_releases(frozen_id),
            archive_id INTEGER REFERENCES archives(archive_id),
            CHECK (
                (status = 'draft' AND frozen_id IS NULL AND archive_id IS NULL) OR
                (status = 'open' AND frozen_id IS NOT NULL AND archive_id IS NULL) OR
                (status = 'closed' AND frozen_id IS NOT NULL AND archive_id IS NOT NULL)
            )
        )
    ''')


def register_lecture(db: Connection, lecture_id: str, title: str) -> LectureSession:
    require_text(lecture_id, 'lecture_id')
    require_text(title, 'title')
    with transaction(db, write=True):
        db.execute(
            'INSERT INTO lectures(lecture_id, title, status) VALUES (?, ?, ?) '
            'ON CONFLICT(lecture_id) DO NOTHING',
            (lecture_id, title, LectureStatus.DRAFT),
        )
        session = read_session(db, lecture_id)
        if session.title != title:
            raise ServiceError('registration_conflict', 'Lecture number already has a different title')
        return session
