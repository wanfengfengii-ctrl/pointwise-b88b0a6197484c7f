from sqlite3 import Connection

from lecture.status import LectureStatus, read_session
from lecture.storage import ServiceError, transaction
from reconcile.store import read_reconcile
from screen.ledger import Emission, ScreenPosition, bind_request, read_position, require_screen, store_display
from screen.receipts import ScreenReceipt, find_replay_receipt
from transcript.issuance import IssuedCard


def commit_display(
    db: Connection,
    lecture_id: str,
    screen_id: str,
    request_id: str,
    expected: ScreenPosition,
    card: IssuedCard,
    observed_recon_version: int | None = None,
) -> ScreenReceipt | None:
    with transaction(db, write=True):
        receipt = find_replay_receipt(db, lecture_id, screen_id, request_id)
        if receipt is not None:
            return receipt
        require_screen(db, screen_id)
        session = read_session(db, lecture_id)
        position = read_position(db, lecture_id, screen_id)
        if session.status != LectureStatus.OPEN or position != expected:
            return None
        # A reconciliation accepted or a boundary confirmed after this card was
        # issued invalidates the stale plain-path card; the caller re-issues
        # under the reconciled rules. A direct caller omitting the guard keeps
        # the original optimistic-commit behaviour.
        if observed_recon_version is not None:
            recon = read_reconcile(db, lecture_id)
            current_version = recon.version if recon is not None else 0
            if current_version != observed_recon_version:
                return None
        if (card.lecture_id != lecture_id or card.first_word != position.next_word
                or card.last_word < card.first_word):
            raise ServiceError('invalid_card_coverage', 'Issued card does not match the current position')
        emission = Emission(
            lecture_id, screen_id, position.sequence + 1, card.text, card.first_word, card.last_word,
        )
        store_display(db, emission)
        bind_request(db, request_id, emission)
        return ScreenReceipt.from_emission(request_id, emission)
