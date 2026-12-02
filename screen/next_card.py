from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import LectureStatus, read_session
from lecture.storage import HttpReply, ServiceError, require_text, transaction
from reconcile.service import commit_reconciled_display, reconciled_decision
from reconcile.store import read_reconcile
from screen.ledger import read_position, require_screen
from screen.receipts import ScreenReceipt, find_replay_receipt
from screen.render import commit_display
from transcript.issuance import issue_at_position


@dataclass(frozen=True)
class NextCardResult:
    status: str
    receipt: ScreenReceipt | None = None


def next_card(db: Connection, lecture_id: str, screen_id: str, request_id: str):
    require_text(lecture_id, 'lecture_id')
    require_text(screen_id, 'screen_id')
    require_text(request_id, 'request_id')
    while True:
        via_reconcile = False
        observed_version = 0
        expected_sequence = 0
        expected_position = None
        card = None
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

            recon = read_reconcile(db, lecture_id)
            if recon is None:
                position = read_position(db, lecture_id, screen_id)
                issued = issue_at_position(db, session, position.next_word)
                if issued.status in ('waiting', 'done'):
                    # 普通场待办仍为 HTTP 200 + {"status":"waiting"}（旧契约）。
                    return NextCardResult(issued.status)
                if issued.card is None:
                    raise RuntimeError('Issuance returned no card for a displayable result')
                expected_position = position
                card = issued.card
                observed_version = 0
            else:
                decision = reconciled_decision(db, recon)
                position = read_position(db, lecture_id, screen_id)
                expected_sequence = position.sequence
                observed_version = recon.version
                if decision.status == 'done':
                    return NextCardResult('done')
                if decision.status == 'waiting':
                    # 已勘正场次的待办统一为 HTTP 202，且不分配实显序、不绑定请求号。
                    return HttpReply(202, NextCardResult('waiting'))
                if decision.card is None:
                    raise RuntimeError('Reconciled decision returned no card for a displayable result')
                card = decision.card
                via_reconcile = True

        # Once issued, a card remains valid at its position even if more words arrive.
        # A different request may have consumed that position before this write.
        if not via_reconcile:
            receipt = commit_display(
                db, lecture_id, screen_id, request_id,
                expected_position, card, observed_recon_version=observed_version,
            )
        else:
            receipt = commit_reconciled_display(
                db, lecture_id, screen_id, request_id,
                card, expected_sequence, observed_version,
            )
        if receipt is not None:
            return NextCardResult('displayed', receipt)
