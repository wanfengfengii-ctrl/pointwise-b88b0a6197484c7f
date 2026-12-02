from dataclasses import dataclass
from sqlite3 import Connection

from lecture.storage import ServiceError
from lexicon.draft import read_draft
from lexicon.validation import TermEntry, decode_terms, encode_terms


@dataclass(frozen=True)
class FrozenLexicon:
    frozen_id: int
    lecture_id: str
    draft_id: int
    terms: tuple[TermEntry, ...]


def initialize_releases(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS lexicon_releases (
            frozen_id INTEGER PRIMARY KEY,
            lecture_id TEXT NOT NULL UNIQUE REFERENCES lectures(lecture_id),
            draft_id INTEGER NOT NULL REFERENCES lexicon_drafts(draft_id),
            terms_json TEXT NOT NULL
        )
    ''')


def freeze_lexicon(db: Connection, lecture_id: str, draft_id: int) -> FrozenLexicon:
    draft = read_draft(db, draft_id)
    if draft.lecture_id != lecture_id:
        raise ServiceError('wrong_draft_lecture', 'Draft belongs to a different lecture')
    cursor = db.execute(
        'INSERT INTO lexicon_releases(lecture_id, draft_id, terms_json) VALUES (?, ?, ?)',
        (lecture_id, draft_id, encode_terms(draft.terms)),
    )
    return FrozenLexicon(cursor.lastrowid, lecture_id, draft_id, draft.terms)


def read_release(db: Connection, frozen_id: int) -> FrozenLexicon:
    row = db.execute(
        'SELECT lecture_id, draft_id, terms_json FROM lexicon_releases WHERE frozen_id = ?',
        (frozen_id,),
    ).fetchone()
    if row is None:
        raise ServiceError('missing_release', 'The opening lexicon is missing')
    return FrozenLexicon(frozen_id, row['lecture_id'], row['draft_id'], decode_terms(row['terms_json']))
