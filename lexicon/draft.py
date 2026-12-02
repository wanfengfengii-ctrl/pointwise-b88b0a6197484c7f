from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import LectureStatus, read_session
from lecture.storage import ServiceError, require_number, transaction
from lexicon.validation import TermEntry, decode_terms, encode_terms, validate_terms


@dataclass(frozen=True)
class LexiconDraft:
    draft_id: int
    lecture_id: str
    terms: tuple[TermEntry, ...]


def initialize_drafts(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS lexicon_drafts (
            draft_id INTEGER PRIMARY KEY,
            lecture_id TEXT NOT NULL REFERENCES lectures(lecture_id),
            terms_json TEXT NOT NULL
        )
    ''')


def submit_draft(db: Connection, lecture_id: str, terms: object) -> LexiconDraft:
    entries = validate_terms(terms)
    with transaction(db, write=True):
        session = read_session(db, lecture_id)
        if session.status != LectureStatus.DRAFT:
            raise ServiceError('draft_locked', 'The lecture already has an opening lexicon')
        cursor = db.execute(
            'INSERT INTO lexicon_drafts(lecture_id, terms_json) VALUES (?, ?)',
            (lecture_id, encode_terms(entries)),
        )
        return LexiconDraft(cursor.lastrowid, lecture_id, entries)


def read_draft(db: Connection, draft_id: int) -> LexiconDraft:
    require_number(draft_id, 'draft_id')
    row = db.execute(
        'SELECT lecture_id, terms_json FROM lexicon_drafts WHERE draft_id = ?', (draft_id,),
    ).fetchone()
    if row is None:
        raise ServiceError('unknown_draft', 'Lexicon draft does not exist', 404)
    return LexiconDraft(draft_id, row['lecture_id'], decode_terms(row['terms_json']))
