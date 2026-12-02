"""已勘正场次封卷时的卷面装配：勘正稿坐标/出处 + 逐卡原首执。"""

from dataclasses import dataclass
from sqlite3 import Connection

from lecture.storage import ServiceError
from reconcile.model import CorrectedDraft
from reconcile.store import ReconcileState
from record.provenance import CardOrigin
from screen.ledger import Emission
from screen.receipts import ScreenReceipt, read_receipt


@dataclass(frozen=True)
class ReconciledArchiveCard:
    sequence: int
    text: str
    first_word: int
    last_word: int
    origins: tuple[CardOrigin, ...]
    receipt: ScreenReceipt | None


@dataclass(frozen=True)
class ReconciledArchivePayload:
    lecture_id: str
    screen_id: str
    final_word: int
    cards: tuple[ReconciledArchiveCard, ...]


def trace_corrected_origins(
    draft: CorrectedDraft, first_word: int, last_word: int,
) -> tuple[CardOrigin, ...]:
    """按勘正稿块布局追踪一张卡覆盖区间的原块出处。

    块号沿用原块号（勘正块块号不变）；块内位置与词字面按勘正稿计；
    ``first_word/last_word`` 为勘正稿全局词号。
    """
    if last_word < first_word or first_word < 1 or last_word > draft.final_word:
        raise ServiceError('origin_mismatch', 'Card range is outside the corrected draft', 409)
    segments: list[CardOrigin] = []
    next_word = first_word
    previous_chunk = 0
    for chunk in draft.chunks:
        if chunk.last_word < first_word or chunk.first_word > last_word:
            continue
        start = max(first_word, chunk.first_word)
        stop = min(last_word, chunk.last_word)
        first_in_chunk = start - chunk.first_word + 1
        last_in_chunk = stop - chunk.first_word + 1
        width = stop - start + 1
        words = chunk.words[first_in_chunk - 1:last_in_chunk]
        if (
            chunk.chunk_no <= previous_chunk
            or start != next_word
            or stop > last_word
            or first_in_chunk < 1
            or width < 1
            or last_in_chunk - first_in_chunk + 1 != width
            or len(words) != width
        ):
            raise ServiceError('origin_mismatch', 'Corrected chunk origins do not cover the card range', 409)
        segments.append(CardOrigin(
            chunk_no=chunk.chunk_no,
            first_in_chunk=first_in_chunk,
            last_in_chunk=last_in_chunk,
            first_word=start,
            last_word=stop,
            words=words,
        ))
        next_word = stop + 1
        previous_chunk = chunk.chunk_no
    if next_word != last_word + 1:
        raise ServiceError('origin_mismatch', 'Corrected chunk origins do not cover the entire card range', 409)
    return tuple(segments)


def read_sequence_receipt(
    db: Connection, lecture_id: str, screen_id: str, sequence: int,
) -> ScreenReceipt | None:
    row = db.execute('''
        SELECT request_id FROM screen_requests
        WHERE lecture_id = ? AND screen_id = ? AND sequence = ?
    ''', (lecture_id, screen_id, sequence)).fetchone()
    if row is None:
        return None
    return read_receipt(db, row['request_id'])


def authoritative_ends(
    recon: ReconcileState, emissions: tuple[Emission, ...],
) -> tuple[int, ...]:
    """已定界后覆盖当前全部已显卡的完整末词号序列。

    定界时覆盖的卡用所定分界 ``fixed_ends``；定界之后新实显的卡按
    勘正稿有效分界播出，坐标是具体的，直接取其末词号相邻续接。
    """
    if recon.status != 'fixed' or recon.fixed_ends is None or recon.fixed_sequence is None:
        raise ServiceError('reconcile_boundary_required', 'The reconciliation has no fixed boundary', 202)
    ends = list(recon.fixed_ends)
    if len(ends) != recon.fixed_sequence:
        raise ServiceError('boundary_conflict', 'Stored boundary does not match its fixed sequence', 409)
    if recon.fixed_sequence > len(emissions):
        raise ServiceError('coverage_mismatch', 'Fixed boundary covers cards that are not displayed', 409)
    previous_end = ends[-1]
    for emission in emissions[recon.fixed_sequence:]:
        if emission.first_word is None or emission.last_word is None:
            raise ServiceError(
                'boundary_conflict',
                'A card displayed before the boundary was fixed has no concrete coordinates',
                409,
            )
        if emission.first_word != previous_end + 1 or emission.last_word < emission.first_word:
            raise ServiceError('coverage_mismatch', 'Post-fixation card does not continue the fixed boundary', 409)
        ends.append(emission.last_word)
        previous_end = emission.last_word
    return tuple(ends)


def assemble_reconciled_archive(
    db: Connection,
    recon: ReconcileState,
    draft: CorrectedDraft,
    screen_id: str,
    emissions: tuple[Emission, ...],
    ends: tuple[int, ...],
) -> ReconciledArchivePayload:
    if len(ends) != len(emissions):
        raise ServiceError('coverage_mismatch', 'Boundary ends do not match the displayed card count', 409)
    cards: list[ReconciledArchiveCard] = []
    previous = 0
    for emission, end in zip(emissions, ends):
        first_word = previous + 1
        if end < first_word:
            raise ServiceError('coverage_mismatch', 'Boundary segments must be nonempty and adjacent', 409)
        origins = trace_corrected_origins(draft, first_word, end)
        receipt = read_sequence_receipt(db, recon.lecture_id, screen_id, emission.sequence)
        cards.append(ReconciledArchiveCard(
            sequence=emission.sequence,
            text=emission.text,
            first_word=first_word,
            last_word=end,
            origins=origins,
            receipt=receipt,
        ))
        previous = end
    if ends and ends[-1] != draft.final_word:
        raise ServiceError('display_incomplete', 'Corrected transcript words are still waiting for display', 202)
    if not ends and draft.final_word != 0:
        raise ServiceError('display_incomplete', 'Corrected transcript is not displayed', 202)
    return ReconciledArchivePayload(
        lecture_id=recon.lecture_id,
        screen_id=screen_id,
        final_word=draft.final_word,
        cards=tuple(cards),
    )
