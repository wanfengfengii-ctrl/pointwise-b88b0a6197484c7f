from dataclasses import dataclass
from sqlite3 import Connection

from transcript.timeline import read_overlapping_chunks, read_words


@dataclass(frozen=True)
class OriginSegment:
    lecture_id: str
    chunk_no: int
    first_in_chunk: int
    last_in_chunk: int
    first_word: int
    last_word: int
    words: tuple[str, ...]


def trace_origins(
    db: Connection, lecture_id: str, first_word: int, last_word: int,
) -> tuple[OriginSegment, ...]:
    segments = []
    for chunk in read_overlapping_chunks(db, lecture_id, first_word, last_word):
        start = max(first_word, chunk.first_word)
        stop = min(last_word, chunk.last_word)
        segments.append(OriginSegment(
            lecture_id=chunk.lecture_id,
            chunk_no=chunk.chunk_no,
            first_in_chunk=start - chunk.first_word + 1,
            last_in_chunk=stop - chunk.first_word + 1,
            first_word=start,
            last_word=stop,
            words=read_words(db, lecture_id, start, stop, chunk_no=chunk.chunk_no),
        ))
    return tuple(segments)
