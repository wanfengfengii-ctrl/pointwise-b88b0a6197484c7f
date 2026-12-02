from dataclasses import dataclass
from sqlite3 import Connection, Row

from lecture.storage import ServiceError, require_text


@dataclass(frozen=True)
class ScreenPosition:
    next_word: int
    sequence: int


@dataclass(frozen=True)
class Emission:
    lecture_id: str
    screen_id: str
    sequence: int
    text: str
    first_word: int | None
    last_word: int | None


EMISSION_COLUMNS = 'e.lecture_id, e.screen_id, e.sequence, e.text, e.first_word, e.last_word'


def initialize_screen(db: Connection, screen_id: str = 'main') -> None:
    require_text(screen_id, 'screen_id')
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_config (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            screen_id TEXT NOT NULL UNIQUE
        )
    ''')
    db.execute(
        'INSERT INTO screen_config(singleton, screen_id) VALUES (1, ?) '
        'ON CONFLICT(singleton) DO NOTHING', (screen_id,),
    )
    if read_screen_id(db) != screen_id:
        raise ServiceError('screen_configuration_conflict', 'Database already has a different screen')
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_positions (
            lecture_id TEXT NOT NULL REFERENCES lectures(lecture_id),
            screen_id TEXT NOT NULL REFERENCES screen_config(screen_id),
            next_word INTEGER NOT NULL CHECK (next_word > 0),
            sequence INTEGER NOT NULL CHECK (sequence > 0),
            PRIMARY KEY (lecture_id, screen_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_emissions (
            lecture_id TEXT NOT NULL REFERENCES lectures(lecture_id),
            screen_id TEXT NOT NULL REFERENCES screen_config(screen_id),
            sequence INTEGER NOT NULL CHECK (sequence > 0),
            text TEXT NOT NULL,
            first_word INTEGER,
            last_word INTEGER,
            CHECK (first_word IS NULL OR (first_word > 0 AND last_word IS NOT NULL AND last_word >= first_word)),
            PRIMARY KEY (lecture_id, screen_id, sequence)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_requests (
            request_id TEXT PRIMARY KEY NOT NULL,
            lecture_id TEXT NOT NULL,
            screen_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            UNIQUE (lecture_id, screen_id, sequence),
            FOREIGN KEY (lecture_id, screen_id, sequence)
                REFERENCES screen_emissions(lecture_id, screen_id, sequence)
        )
    ''')


def read_screen_id(db: Connection) -> str:
    row = db.execute('SELECT screen_id FROM screen_config WHERE singleton = 1').fetchone()
    if row is None:
        raise ServiceError('missing_screen', 'The service has no configured screen')
    return row['screen_id']


def require_screen(db: Connection, screen_id: str) -> str:
    require_text(screen_id, 'screen_id')
    if screen_id != read_screen_id(db):
        raise ServiceError('unknown_screen', 'Screen is not configured', 404)
    return screen_id


def read_position(db: Connection, lecture_id: str, screen_id: str) -> ScreenPosition:
    row = db.execute('''
        SELECT next_word, sequence FROM screen_positions WHERE lecture_id = ? AND screen_id = ?
    ''', (lecture_id, screen_id)).fetchone()
    if row is None:
        return ScreenPosition(1, 0)
    return ScreenPosition(row['next_word'], row['sequence'])


def _emission(row: Row) -> Emission:
    return Emission(*row)


def read_emissions(db: Connection, lecture_id: str, screen_id: str) -> tuple[Emission, ...]:
    rows = db.execute(f'''
        SELECT {EMISSION_COLUMNS} FROM screen_emissions AS e
        WHERE e.lecture_id = ? AND e.screen_id = ? ORDER BY e.sequence
    ''', (lecture_id, screen_id))
    return tuple(_emission(row) for row in rows)


def read_latest_emission(db: Connection, lecture_id: str, screen_id: str) -> Emission | None:
    row = db.execute(f'''
        SELECT {EMISSION_COLUMNS} FROM screen_emissions AS e
        WHERE e.lecture_id = ? AND e.screen_id = ? ORDER BY e.sequence DESC LIMIT 1
    ''', (lecture_id, screen_id)).fetchone()
    return None if row is None else _emission(row)


def find_request(db: Connection, request_id: str) -> Emission | None:
    row = db.execute(f'''
        SELECT {EMISSION_COLUMNS} FROM screen_requests AS r
        JOIN screen_emissions AS e USING (lecture_id, screen_id, sequence)
        WHERE r.request_id = ?
    ''', (request_id,)).fetchone()
    return None if row is None else _emission(row)


def bind_request(db: Connection, request_id: str, emission: Emission) -> None:
    db.execute('''
        INSERT INTO screen_requests(request_id, lecture_id, screen_id, sequence) VALUES (?, ?, ?, ?)
    ''', (request_id, emission.lecture_id, emission.screen_id, emission.sequence))


def store_display(db: Connection, emission: Emission) -> None:
    db.execute('''
        INSERT INTO screen_emissions(lecture_id, screen_id, sequence, text, first_word, last_word)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        emission.lecture_id, emission.screen_id, emission.sequence,
        emission.text, emission.first_word, emission.last_word,
    ))
    db.execute('''
        INSERT INTO screen_positions(lecture_id, screen_id, next_word, sequence)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(lecture_id, screen_id) DO UPDATE SET
            next_word = excluded.next_word, sequence = excluded.sequence
    ''', (emission.lecture_id, emission.screen_id, emission.last_word + 1, emission.sequence))


def store_reconciled_display(db: Connection, emission: Emission, next_word: int) -> None:
    """Store a reconciled emission; coordinates may be NULL for ambiguous cards.

    ``next_word`` is the singular cursor to record on the position row.
    For an ambiguous (NULL-coordinate) emission the caller passes the previous
    concrete cursor; reconciled readers compute the real per-case cursor from
    the reconciliation boundary sets.
    """
    db.execute('''
        INSERT INTO screen_emissions(lecture_id, screen_id, sequence, text, first_word, last_word)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        emission.lecture_id, emission.screen_id, emission.sequence,
        emission.text, emission.first_word, emission.last_word,
    ))
    db.execute('''
        INSERT INTO screen_positions(lecture_id, screen_id, next_word, sequence)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(lecture_id, screen_id) DO UPDATE SET
            next_word = excluded.next_word, sequence = excluded.sequence
    ''', (emission.lecture_id, emission.screen_id, next_word, emission.sequence))
