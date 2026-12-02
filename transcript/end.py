from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import require_open_session
from lecture.storage import transaction
from transcript.timeline import read_input_bounds, store_end


@dataclass(frozen=True)
class EndResult:
    lecture_id: str
    final_word: int


def mark_transcript_end(db: Connection, lecture_id: str) -> EndResult:
    with transaction(db, write=True):
        require_open_session(db, lecture_id)
        bounds = read_input_bounds(db, lecture_id)
        if bounds.end_word is not None:
            return EndResult(lecture_id, bounds.end_word)
        store_end(db, lecture_id, bounds.last_word)
        return EndResult(lecture_id, bounds.last_word)
