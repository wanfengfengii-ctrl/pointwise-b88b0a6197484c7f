from sqlite3 import Connection

from lecture.status import LectureSession, LectureStatus, mark_open, read_session
from lecture.storage import ServiceError, require_number, transaction
from lexicon.release import freeze_lexicon, read_release


def open_lecture(db: Connection, lecture_id: str, draft_id: int) -> LectureSession:
    require_number(draft_id, 'draft_id')
    with transaction(db, write=True):
        session = read_session(db, lecture_id)
        if session.status == LectureStatus.DRAFT:
            frozen = freeze_lexicon(db, lecture_id, draft_id)
            return mark_open(db, lecture_id, frozen.frozen_id)
        if session.status == LectureStatus.OPEN and session.frozen_id is not None:
            frozen = read_release(db, session.frozen_id)
            if frozen.draft_id == draft_id:
                return session
        raise ServiceError('open_conflict', 'Lecture already has a fixed opening')
