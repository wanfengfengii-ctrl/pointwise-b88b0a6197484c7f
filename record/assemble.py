from dataclasses import dataclass
from sqlite3 import Connection

from record.coverage import VerifiedCoverage
from record.provenance import CardOrigin, verify_card_origins


@dataclass(frozen=True)
class ArchiveCard:
    sequence: int
    text: str
    first_word: int
    last_word: int
    origins: tuple[CardOrigin, ...]


@dataclass(frozen=True)
class ArchivePayload:
    lecture_id: str
    screen_id: str
    final_word: int
    cards: tuple[ArchiveCard, ...]


def assemble_archive(db: Connection, coverage: VerifiedCoverage) -> ArchivePayload:
    cards = []
    for emission in coverage.emissions:
        origins = verify_card_origins(db, emission)
        cards.append(ArchiveCard(
            emission.sequence, emission.text, emission.first_word, emission.last_word, origins,
        ))
    return ArchivePayload(coverage.lecture_id, coverage.screen_id, coverage.final_word, tuple(cards))
