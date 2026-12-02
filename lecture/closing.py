from sqlite3 import Connection

from lecture.status import LectureSession, LectureStatus, mark_closed, read_session
from lecture.storage import ServiceError, transaction
from reconcile.service import build_reconciled_close_payload
from reconcile.store import read_reconcile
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
        screen_id = read_screen_id(db)
        recon = read_reconcile(db, lecture_id)
        if recon is None:
            verified = verify_coverage(db, lecture_id, screen_id)
            archive = seal_archive(db, assemble_archive(db, verified))
        else:
            # 欠定界或勘正稿未播完时抛 HTTP 202 错误对象；核对通过才封卷，
            # 卷面逐卡并列原首执与勘正出处。
            payload = build_reconciled_close_payload(db, recon, screen_id)
            archive = seal_archive(db, payload)
        return mark_closed(db, lecture_id, archive.archive_id)
