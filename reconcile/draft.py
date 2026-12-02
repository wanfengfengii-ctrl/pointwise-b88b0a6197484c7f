"""从原块台账与勘正替换词构造勘正稿布局。"""

from sqlite3 import Connection

from lecture.storage import ServiceError
from reconcile.model import CorrectedChunk, CorrectedDraft
from transcript.timeline import read_words


def build_corrected_draft(
    db: Connection,
    lecture_id: str,
    reconciled_chunk_no: int,
    replacement_words: tuple[str, ...],
) -> CorrectedDraft:
    """按原块序重建勘正稿。

    被勘正块使用替换词（块号不变、块内位置从 1 重新计）；其余块保留
    原词，但其全局词号随勘正块长度变化而移位。原块表不被修改。
    """
    rows = db.execute('''
        SELECT chunk_no, first_word, last_word FROM transcript_chunks
        WHERE lecture_id = ? ORDER BY chunk_no
    ''', (lecture_id,)).fetchall()
    if not rows:
        raise ServiceError('unknown_chunk', 'The lecture has no transcript chunks', 404)
    chunk_numbers = [row['chunk_no'] for row in rows]
    if reconciled_chunk_no not in chunk_numbers:
        raise ServiceError('unknown_chunk', f'Chunk {reconciled_chunk_no} does not exist', 404)

    chunks: list[CorrectedChunk] = []
    all_words: list[str] = []
    cursor = 0
    for row in rows:
        chunk_no = row['chunk_no']
        if chunk_no == reconciled_chunk_no:
            words = tuple(replacement_words)
        else:
            words = read_words(
                db, lecture_id, row['first_word'], row['last_word'], chunk_no=chunk_no,
            )
        first_word = cursor + 1
        last_word = cursor + len(words)
        chunks.append(CorrectedChunk(chunk_no, first_word, last_word, words))
        all_words.extend(words)
        cursor = last_word
    return CorrectedDraft(
        lecture_id=lecture_id,
        words=tuple(all_words),
        final_word=cursor,
        chunks=tuple(chunks),
        reconciled_chunk_no=reconciled_chunk_no,
    )


def read_original_chunk_words(
    db: Connection, lecture_id: str, chunk_no: int,
) -> tuple[str, ...]:
    row = db.execute('''
        SELECT first_word, last_word FROM transcript_chunks
        WHERE lecture_id = ? AND chunk_no = ?
    ''', (lecture_id, chunk_no)).fetchone()
    if row is None:
        raise ServiceError('unknown_chunk', f'Chunk {chunk_no} does not exist', 404)
    return read_words(
        db, lecture_id, row['first_word'], row['last_word'], chunk_no=chunk_no,
    )
