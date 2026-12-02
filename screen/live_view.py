from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import read_session
from lecture.storage import transaction
from screen.ledger import Emission, read_latest_emission, read_position, require_screen


@dataclass(frozen=True)
class LiveView:
    lecture_id: str
    screen_id: str
    sequence: int
    next_word: int
    card: Emission | None


def read_live_view(db: Connection, lecture_id: str, screen_id: str) -> LiveView:
    with transaction(db):
        read_session(db, lecture_id)
        require_screen(db, screen_id)
        position = read_position(db, lecture_id, screen_id)
        latest = read_latest_emission(db, lecture_id, screen_id)
        return LiveView(lecture_id, screen_id, position.sequence, position.next_word, latest)
