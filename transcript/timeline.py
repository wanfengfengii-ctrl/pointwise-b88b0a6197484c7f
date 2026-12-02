from dataclasses import dataclass
from sqlite3 import Connection

from lecture.storage import ServiceError


@dataclass(frozen=True)
class InputBounds:
    last_chunk: int
    last_word: int
    end_word: int | None


@dataclass(frozen=True)
class TranscriptChunk:
    lecture_id: str
    chunk_no: int
    first_word: int
    last_word: int


def initialize_transcript(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS transcript_chunks (
            lecture_id TEXT NOT NULL REFERENCES lectures(lecture_id),
            chunk_no INTEGER NOT NULL CHECK (chunk_no > 0),
            first_word INTEGER NOT NULL CHECK (first_word > 0),
            last_word INTEGER NOT NULL CHECK (last_word >= first_word),
            PRIMARY KEY (lecture_id, chunk_no),
            UNIQUE (lecture_id, first_word),
            UNIQUE (lecture_id, last_word)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS transcript_words (
            lecture_id TEXT NOT NULL,
            word_no INTEGER NOT NULL CHECK (word_no > 0),
            chunk_no INTEGER NOT NULL,
            word TEXT NOT NULL CHECK (length(CAST(word AS BLOB)) > 0),
            PRIMARY KEY (lecture_id, word_no),
            FOREIGN KEY (lecture_id, chunk_no) REFERENCES transcript_chunks(lecture_id, chunk_no)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS transcript_ends (
            lecture_id TEXT PRIMARY KEY NOT NULL REFERENCES lectures(lecture_id),
            final_word INTEGER NOT NULL CHECK (final_word >= 0)
        )
    ''')


def read_input_bounds(db: Connection, lecture_id: str) -> InputBounds:
    row = db.execute('''
        SELECT
            COALESCE(last_chunk.chunk_no, 0) AS last_chunk,
            COALESCE(last_chunk.last_word, 0) AS last_word,
            (SELECT final_word FROM transcript_ends WHERE lecture_id = ?) AS end_word
        FROM (SELECT 1) AS present
        LEFT JOIN (
            SELECT chunk_no, last_word FROM transcript_chunks WHERE lecture_id = ?
            ORDER BY chunk_no DESC LIMIT 1
        ) AS last_chunk ON 1
    ''', (lecture_id, lecture_id)).fetchone()
    return InputBounds(row['last_chunk'], row['last_word'], row['end_word'])


def read_words(
    db: Connection, lecture_id: str, first_word: int, last_word: int, *, chunk_no: int | None = None,
) -> tuple[str, ...]:
    if last_word < first_word:
        return ()
    query = 'SELECT word FROM transcript_words WHERE lecture_id = ? AND word_no BETWEEN ? AND ?'
    parameters = (lecture_id, first_word, last_word)
    if chunk_no is not None:
        query += ' AND chunk_no = ?'
        parameters += (chunk_no,)
    rows = db.execute(query + ' ORDER BY word_no', parameters).fetchall()
    if len(rows) != last_word - first_word + 1:
        raise ServiceError('transcript_gap', 'Original words are missing from their expected interval')
    return tuple(row['word'] for row in rows)


def read_overlapping_chunks(
    db: Connection, lecture_id: str, first_word: int, last_word: int,
) -> tuple[TranscriptChunk, ...]:
    rows = db.execute('''
        SELECT chunk_no, first_word, last_word FROM transcript_chunks
        WHERE lecture_id = ? AND last_word >= ? AND first_word <= ?
        ORDER BY first_word, chunk_no
    ''', (lecture_id, first_word, last_word))
    return tuple(TranscriptChunk(lecture_id, *row) for row in rows)


def insert_chunk(db: Connection, chunk: TranscriptChunk, words: tuple[str, ...]) -> None:
    if len(words) != chunk.last_word - chunk.first_word + 1:
        raise ValueError('Chunk bounds do not describe the supplied words')
    db.execute('''
        INSERT INTO transcript_chunks(lecture_id, chunk_no, first_word, last_word)
        VALUES (?, ?, ?, ?)
    ''', (chunk.lecture_id, chunk.chunk_no, chunk.first_word, chunk.last_word))
    db.executemany('''
        INSERT INTO transcript_words(lecture_id, word_no, chunk_no, word) VALUES (?, ?, ?, ?)
    ''', (
        (chunk.lecture_id, position, chunk.chunk_no, word)
        for position, word in enumerate(words, start=chunk.first_word)
    ))


def store_end(db: Connection, lecture_id: str, final_word: int) -> None:
    db.execute(
        'INSERT INTO transcript_ends(lecture_id, final_word) VALUES (?, ?)',
        (lecture_id, final_word),
    )
