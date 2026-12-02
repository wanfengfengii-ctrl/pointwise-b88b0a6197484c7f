from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import require_open_session
from lecture.storage import ServiceError, require_number, transaction
from lexicon.validation import validate_preview_words
from transcript.timeline import TranscriptChunk, insert_chunk, read_input_bounds


@dataclass(frozen=True)
class AppendResult:
    lecture_id: str
    chunk_no: int
    first_word: int
    last_word: int


def append_chunk(db: Connection, lecture_id: str, chunk_no: int, words: object) -> AppendResult:
    require_number(chunk_no, 'chunk_no')
    sequence = validate_preview_words(words)
    if not sequence:
        raise ServiceError('empty_chunk', 'A transcript chunk must contain words', 400)
    with transaction(db, write=True):
        require_open_session(db, lecture_id)
        bounds = read_input_bounds(db, lecture_id)
        if bounds.end_word is not None:
            raise ServiceError('input_ended', 'The transcript already has a final marker')
        if chunk_no != bounds.last_chunk + 1:
            raise ServiceError('unexpected_chunk', f'Expected chunk {bounds.last_chunk + 1}')
        first_word = bounds.last_word + 1
        last_word = bounds.last_word + len(sequence)
        insert_chunk(db, TranscriptChunk(lecture_id, chunk_no, first_word, last_word), sequence)
        return AppendResult(lecture_id, chunk_no, first_word, last_word)
