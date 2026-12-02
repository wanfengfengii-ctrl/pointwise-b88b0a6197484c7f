from sqlite3 import Connection

from lecture.status import LectureSession, LectureStatus, mark_closed, read_session
from lecture.storage import ServiceError, transaction
from record.assemble import assemble_archive
from record.coverage import verify_coverage
from record.seal import seal_archive
from screen.ledger import read_screen_id


def close_lecture(db: Connection, lecture_id: str) -> LectureSession:
    with transaction(db, write=True):
        session = read_session(db, lecture_id)
        if session.status == LectureStatus.CLOSED:
            return session
        if session.status != LectureStatus.OPEN:
            raise ServiceError('lecture_not_open', 'Lecture must be open before closing')
        verified = verify_coverage(db, lecture_id, read_screen_id(db))
        archive = seal_archive(db, assemble_archive(db, verified))
        return mark_closed(db, lecture_id, archive.archive_id)
