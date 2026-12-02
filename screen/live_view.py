from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import read_session
from lecture.storage import transaction
from reconcile.service import reconciled_view_next_word
from reconcile.store import read_reconcile
from screen.ledger import Emission, read_latest_emission, read_position, require_screen


@dataclass(frozen=True)
class LiveView:
    lecture_id: str
    screen_id: str
    sequence: int
    next_word: int | None
    card: Emission | None


def read_live_view(db: Connection, lecture_id: str, screen_id: str) -> LiveView:
    with transaction(db):
        read_session(db, lecture_id)
        require_screen(db, screen_id)
        position = read_position(db, lecture_id, screen_id)
        latest = read_latest_emission(db, lecture_id, screen_id)
        next_word: int | None = position.next_word
        recon = read_reconcile(db, lecture_id)
        if recon is not None:
            # 勘正场次的接播词号按当前分界案计算；未定界且各案不同时为 None。
            next_word = reconciled_view_next_word(db, recon)
        return LiveView(lecture_id, screen_id, position.sequence, next_word, latest)
