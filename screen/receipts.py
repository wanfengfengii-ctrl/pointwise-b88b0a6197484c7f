from dataclasses import dataclass
from sqlite3 import Connection

from lecture.storage import ServiceError, require_text
from screen.ledger import Emission, find_request


@dataclass(frozen=True)
class ScreenReceipt:
    request_id: str
    lecture_id: str
    screen_id: str
    sequence: int
    text: str
    first_word: int | None
    last_word: int | None

    @classmethod
    def from_emission(cls, request_id: str, emission: Emission) -> 'ScreenReceipt':
        return cls(
            request_id, emission.lecture_id, emission.screen_id, emission.sequence,
            emission.text, emission.first_word, emission.last_word,
        )


def read_receipt(db: Connection, request_id: str) -> ScreenReceipt | None:
    require_text(request_id, 'request_id')
    emission = find_request(db, request_id)
    if emission is None:
        return None
    return ScreenReceipt.from_emission(request_id, emission)


def find_replay_receipt(
    db: Connection, lecture_id: str, screen_id: str, request_id: str,
) -> ScreenReceipt | None:
    receipt = read_receipt(db, request_id)
    if receipt is not None and (receipt.lecture_id, receipt.screen_id) != (lecture_id, screen_id):
        raise ServiceError('request_conflict', 'Request already belongs to another lecture or screen')
    return receipt
