from dataclasses import asdict, dataclass
import json

from lecture.storage import ServiceError, require_text


@dataclass(frozen=True)
class TermEntry:
    words: tuple[str, ...]
    text: str


def validate_preview_words(words: object) -> tuple[str, ...]:
    if not isinstance(words, list):
        raise ServiceError('invalid_input', 'words must be an array', 400)
    return tuple(require_text(word, f'words[{index}]') for index, word in enumerate(words))


def validate_terms(terms: object) -> tuple[TermEntry, ...]:
    if not isinstance(terms, list):
        raise ServiceError('invalid_input', 'terms must be an array', 400)
    entries = []
    seen = set()
    for index, entry in enumerate(terms):
        if not isinstance(entry, dict) or set(entry) != {'words', 'text'}:
            raise ServiceError('invalid_input', f'terms[{index}] needs words and text', 400)
        key = validate_preview_words(entry['words'])
        if not key:
            raise ServiceError('invalid_input', f'terms[{index}] must have a nonempty key', 400)
        text = require_text(entry['text'], f'terms[{index}].text')
        if key in seen:
            raise ServiceError('duplicate_term', f'terms[{index}] repeats an earlier key', 400)
        seen.add(key)
        entries.append(TermEntry(key, text))
    return tuple(entries)


def encode_terms(entries: tuple[TermEntry, ...]) -> str:
    return json.dumps([asdict(entry) for entry in entries], ensure_ascii=False)


def decode_terms(encoded: str) -> tuple[TermEntry, ...]:
    return tuple(TermEntry(tuple(item['words']), item['text']) for item in json.loads(encoded))
