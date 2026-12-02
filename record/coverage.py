from dataclasses import dataclass
from sqlite3 import Connection

from lecture.storage import ServiceError
from screen.ledger import Emission, read_emissions, read_position
from transcript.timeline import read_input_bounds


@dataclass(frozen=True)
class VerifiedCoverage:
    lecture_id: str
    screen_id: str
    final_word: int
    emissions: tuple[Emission, ...]


def verify_coverage(db: Connection, lecture_id: str, screen_id: str) -> VerifiedCoverage:
    bounds = read_input_bounds(db, lecture_id)
    if bounds.end_word is None:
        raise ServiceError('input_open', 'A final transcript marker is required before closing')
    if bounds.end_word != bounds.last_word:
        raise ServiceError('end_mismatch', 'Final marker differs from the received word count')

    emissions = read_emissions(db, lecture_id, screen_id)
    position = read_position(db, lecture_id, screen_id)
    expected_word = 1
    for sequence, emission in enumerate(emissions, start=1):
        if (emission.sequence != sequence or emission.first_word != expected_word
                or emission.last_word < emission.first_word or emission.last_word > bounds.end_word):
            raise ServiceError('coverage_mismatch', 'Display ledger has invalid sequence or word coverage')
        expected_word = emission.last_word + 1
    if position.sequence != len(emissions) or position.next_word != expected_word:
        raise ServiceError('coverage_mismatch', 'Display cursor disagrees with the display ledger')
    if expected_word != bounds.end_word + 1:
        raise ServiceError('display_incomplete', 'Original words are still waiting for display')
    return VerifiedCoverage(lecture_id, screen_id, bounds.end_word, emissions)
