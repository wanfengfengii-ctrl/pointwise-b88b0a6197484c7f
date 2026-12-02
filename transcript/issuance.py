from dataclasses import dataclass
from sqlite3 import Connection

from lecture.status import LectureSession
from lecture.storage import ServiceError, require_number
from lexicon.matching import longest_match
from lexicon.release import read_release
from lexicon.validation import TermEntry
from transcript.timeline import read_input_bounds, read_words


@dataclass(frozen=True)
class IssuedCard:
    lecture_id: str
    text: str
    first_word: int
    last_word: int


@dataclass(frozen=True)
class IssuanceResult:
    status: str
    card: IssuedCard | None = None


def _has_longer_prefix(words: tuple[str, ...], terms: tuple[TermEntry, ...]) -> bool:
    return any(
        len(entry.words) > len(words) and entry.words[:len(words)] == words
        for entry in terms
    )


def issue_at_position(db: Connection, session: LectureSession, position: int) -> IssuanceResult:
    """Read from the caller's transaction, including its view of the final marker."""
    if not db.in_transaction:
        raise RuntimeError('Issuance requires an active read transaction')
    require_number(position, 'position')
    if session.frozen_id is None:
        raise ServiceError('missing_release', 'The lecture has no opening lexicon')
    bounds = read_input_bounds(db, session.lecture_id)
    if bounds.end_word is not None and bounds.end_word != bounds.last_word:
        raise ServiceError('end_mismatch', 'The final marker differs from the transcript extent')
    if position > bounds.last_word + 1:
        raise ServiceError('position_mismatch', 'Screen position exceeds the transcript extent')
    if position == bounds.last_word + 1:
        return IssuanceResult('done' if bounds.end_word is not None else 'waiting')

    release = read_release(db, session.frozen_id)
    if release.lecture_id != session.lecture_id:
        raise ServiceError('wrong_release_lecture', 'Opening lexicon belongs to another lecture')
    max_width = max((len(term.words) for term in release.terms), default=1)
    visible_last = min(bounds.last_word, position + max_width - 1)
    words = read_words(db, session.lecture_id, position, visible_last)
    if bounds.end_word is None and _has_longer_prefix(words, release.terms):
        return IssuanceResult('waiting')

    match = longest_match(words, 0, release.terms)
    if match is None:
        text, width = words[0], 1
    else:
        text, width = match.text, match.consumed
    return IssuanceResult('issued', IssuedCard(session.lecture_id, text, position, position + width - 1))
