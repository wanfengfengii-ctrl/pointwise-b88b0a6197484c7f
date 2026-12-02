from dataclasses import dataclass
from sqlite3 import Connection

from lexicon.draft import read_draft
from lexicon.matching import longest_match
from lexicon.validation import validate_preview_words


@dataclass(frozen=True)
class PreviewCard:
    text: str
    first_word: int
    last_word: int


def preview_draft(db: Connection, draft_id: int, words: object) -> tuple[PreviewCard, ...]:
    sequence = validate_preview_words(words)
    draft = read_draft(db, draft_id)
    cards = []
    offset = 0
    while offset < len(sequence):
        match = longest_match(sequence, offset, draft.terms)
        if match is None:
            text, width = sequence[offset], 1
        else:
            text, width = match.text, match.consumed
        cards.append(PreviewCard(text, offset + 1, offset + width))
        offset += width
    return tuple(cards)
