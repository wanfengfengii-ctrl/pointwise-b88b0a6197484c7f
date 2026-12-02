from dataclasses import dataclass
from sqlite3 import Connection

from lecture.storage import ServiceError
from screen.ledger import Emission
from transcript.origins import trace_origins


@dataclass(frozen=True)
class CardOrigin:
    chunk_no: int
    first_in_chunk: int
    last_in_chunk: int
    first_word: int
    last_word: int
    words: tuple[str, ...]


def verify_card_origins(db: Connection, emission: Emission) -> tuple[CardOrigin, ...]:
    segments = trace_origins(db, emission.lecture_id, emission.first_word, emission.last_word)
    origins = []
    next_word = emission.first_word
    previous_chunk = 0
    for segment in segments:
        width = segment.last_word - segment.first_word + 1
        if (
            segment.lecture_id != emission.lecture_id
            or segment.chunk_no <= previous_chunk
            or segment.first_word != next_word
            or segment.last_word > emission.last_word
            or segment.first_in_chunk < 1
            or width < 1
            or segment.last_in_chunk - segment.first_in_chunk + 1 != width
            or len(segment.words) != width
        ):
            raise ServiceError('origin_mismatch', 'Chunk origins do not agree with the displayed range')
        origins.append(CardOrigin(
            segment.chunk_no, segment.first_in_chunk, segment.last_in_chunk,
            segment.first_word, segment.last_word, segment.words,
        ))
        next_word = segment.last_word + 1
        previous_chunk = segment.chunk_no
    if next_word != emission.last_word + 1:
        raise ServiceError('origin_mismatch', 'Chunk origins do not cover the entire displayed range')
    return tuple(origins)
