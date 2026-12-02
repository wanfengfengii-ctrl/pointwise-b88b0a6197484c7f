from dataclasses import dataclass

from lexicon.validation import TermEntry


@dataclass(frozen=True)
class TermMatch:
    text: str
    consumed: int


def longest_match(
    words: tuple[str, ...], start: int, entries: tuple[TermEntry, ...],
) -> TermMatch | None:
    best = None
    for entry in entries:
        width = len(entry.words)
        if best is not None and width <= best.consumed:
            continue
        if words[start:start + width] == entry.words:
            best = TermMatch(entry.text, width)
    return best
