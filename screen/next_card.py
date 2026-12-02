from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import LectureStatus, read_session
from lecture.storage import ServiceError, require_text, transaction
from screen.ledger import read_position, require_screen
from screen.receipts import ScreenReceipt, find_replay_receipt
from screen.render import commit_display
from transcript.issuance import issue_at_position


@dataclass(frozen=True)
class NextCardResult:
    status: str
    receipt: ScreenReceipt | None = None


def next_card(db: Connection, lecture_id: str, screen_id: str, request_id: str) -> NextCardResult:
    require_text(lecture_id, 'lecture_id')
    require_text(screen_id, 'screen_id')
    require_text(request_id, 'request_id')
    while True:
        with transaction(db):
            replay = find_replay_receipt(db, lecture_id, screen_id, request_id)
            if replay is not None:
                return NextCardResult('displayed', replay)
            require_screen(db, screen_id)
            session = read_session(db, lecture_id)
            if session.status == LectureStatus.CLOSED:
                return NextCardResult('done')
            if session.status != LectureStatus.OPEN:
                raise ServiceError('lecture_not_open', 'Lecture must be open to display captions')
            position = read_position(db, lecture_id, screen_id)
            issued = issue_at_position(db, session, position.next_word)
            if issued.status in ('waiting', 'done'):
                return NextCardResult(issued.status)
            if issued.card is None:
                raise RuntimeError('Issuance returned no card for a displayable result')

        # Once issued, a card remains valid at its position even if more words arrive.
        # A different request may have consumed that position before this write.
        receipt = commit_display(db, lecture_id, screen_id, request_id, position, issued.card)
        if receipt is not None:
            return NextCardResult('displayed', receipt)
