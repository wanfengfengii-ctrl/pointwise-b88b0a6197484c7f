"""勘正路由的业务操作与已勘正场次的接播/封卷裁决。"""

from sqlite3 import Connection

from lecture.status import LectureStatus, read_session
from lecture.storage import ServiceError, require_number, require_text, transaction
from reconcile.archive import (
    assemble_reconciled_archive,
    authoritative_ends,
)
from reconcile.draft import build_corrected_draft, read_original_chunk_words
from reconcile.model import (
    POLICY_EDITOR,
    POLICY_IMMEDIATE,
    ReconciledNextDecision,
    choose_immediate_boundary,
    decide_unbounded_next,
    enumerate_boundaries,
    intervals_for_choices,
    issue_corrected_at,
    resolve_policy,
)
from reconcile.store import (
    RECONCILE_STATUS_FIXED,
    RECONCILE_STATUS_OPEN,
    ReconcileState,
    find_binding,
    insert_reconcile,
    mark_reconcile_fixed,
    read_reconcile,
    read_reconcile_by_id,
    store_binding,
)
from lexicon.release import read_release
from lexicon.validation import validate_preview_words
from screen.ledger import (
    Emission,
    bind_request,
    read_emissions,
    read_position,
    read_screen_id,
    require_screen,
    store_reconciled_display,
)
from screen.receipts import ScreenReceipt, find_replay_receipt
from transcript.timeline import read_input_bounds


def require_ends(value: object) -> list[int]:
    if not isinstance(value, list) or not value:
        raise ServiceError('invalid_input', 'ends must be a nonempty array of positive integers', 400)
    ends: list[int] = []
    for index, item in enumerate(value):
        if type(item) is not int or not 1 <= item <= (1 << 63) - 1:
            raise ServiceError('invalid_input', f'ends[{index}] must be a positive integer', 400)
        ends.append(item)
    return ends


def _reconcile_result(
    lecture_id: str,
    reconcile_id: str,
    policy: str,
    sequence: int,
    ends: tuple[int, ...] | None,
) -> dict:
    return {
        'lecture_id': lecture_id,
        'reconcile_id': reconcile_id,
        'policy': policy,
        'sequence': sequence,
        'ends': None if ends is None else list(ends),
    }


def _load_terms(db: Connection, lecture_id: str, frozen_id: int):
    release = read_release(db, frozen_id)
    if release.lecture_id != lecture_id:
        raise ServiceError('wrong_release_lecture', 'Opening lexicon belongs to another lecture', 409)
    return release.terms


def reconcile_lecture(
    db: Connection,
    lecture_id: str,
    request_id: str,
    chunk_no: int,
    words: object,
    policy: str | None = None,
) -> dict:
    require_text(lecture_id, 'lecture_id')
    require_text(request_id, 'request_id')
    require_number(chunk_no, 'chunk_no')
    replacement = validate_preview_words(words)
    if not replacement:
        raise ServiceError('invalid_input', 'words must be a nonempty word array', 400)
    chosen_policy = resolve_policy(policy)

    params = {
        'lecture_id': lecture_id,
        'request_id': request_id,
        'chunk_no': chunk_no,
        'words': list(replacement),
    }
    with transaction(db, write=True):
        binding = find_binding(db, 'reconcile', request_id)
        if binding is not None:
            if binding['params'] != params:
                raise ServiceError(
                    'request_conflict',
                    'The reconcile request id was already bound with different parameters',
                )
            return binding['result']

        session = read_session(db, lecture_id)
        if session.status == LectureStatus.CLOSED:
            raise ServiceError('reconcile_ineligible', 'A sealed lecture cannot be reconciled', 409)
        if session.status != LectureStatus.OPEN or session.frozen_id is None:
            raise ServiceError('reconcile_ineligible', 'Only an open lecture with a frozen lexicon can be reconciled', 409)

        if read_reconcile(db, lecture_id) is not None:
            raise ServiceError('reconcile_exists', 'This lecture has already used its single reconciliation', 409)

        bounds = read_input_bounds(db, lecture_id)
        if bounds.end_word is None:
            raise ServiceError('reconcile_ineligible', 'The transcript must record its final word before reconciliation', 409)
        if bounds.end_word != bounds.last_word:
            raise ServiceError('end_mismatch', 'The final marker differs from the transcript extent', 409)

        screen_id = read_screen_id(db)
        emissions = read_emissions(db, lecture_id, screen_id)
        if len(emissions) < 1:
            raise ServiceError('reconcile_ineligible', 'At least one card must be displayed before reconciliation', 409)

        # 原块先核验存在并快照原词；不存在返回 404。
        original_words = read_original_chunk_words(db, lecture_id, chunk_no)
        draft = build_corrected_draft(db, lecture_id, chunk_no, replacement)
        terms = _load_terms(db, lecture_id, session.frozen_id)

        boundaries = enumerate_boundaries(tuple(emission.text for emission in emissions), draft, terms)
        if not boundaries:
            raise ServiceError(
                'reconcile_no_solution',
                'The displayed cards have no complete rematch onto the corrected transcript prefix',
                409,
            )

        sequence = len(emissions)
        if chosen_policy == POLICY_IMMEDIATE:
            selected = choose_immediate_boundary(boundaries)
            insert_reconcile(
                db,
                reconcile_id=request_id,
                lecture_id=lecture_id,
                policy=chosen_policy,
                chunk_no=chunk_no,
                original_words=original_words,
                words=replacement,
                status=RECONCILE_STATUS_FIXED,
                accept_sequence=sequence,
                accept_ends=selected,
                fixed_sequence=sequence,
                fixed_ends=selected,
            )
            result = _reconcile_result(lecture_id, request_id, chosen_policy, sequence, selected)
        else:
            insert_reconcile(
                db,
                reconcile_id=request_id,
                lecture_id=lecture_id,
                policy=chosen_policy,
                chunk_no=chunk_no,
                original_words=original_words,
                words=replacement,
                status=RECONCILE_STATUS_OPEN,
                accept_sequence=sequence,
                accept_ends=None,
                fixed_sequence=None,
                fixed_ends=None,
            )
            result = _reconcile_result(lecture_id, request_id, chosen_policy, sequence, None)

        store_binding(
            db, route='reconcile', request_id=request_id, lecture_id=lecture_id,
            params=params, result=result,
        )
        return result


def confirm_reconcile(
    db: Connection,
    lecture_id: str,
    reconcile_id: str,
    request_id: str,
    sequence: int,
    ends: object,
) -> dict:
    require_text(lecture_id, 'lecture_id')
    require_text(reconcile_id, 'reconcile_id')
    require_text(request_id, 'request_id')
    require_number(sequence, 'sequence')
    chosen_ends = tuple(require_ends(ends))
    params = {
        'lecture_id': lecture_id,
        'reconcile_id': reconcile_id,
        'request_id': request_id,
        'sequence': sequence,
        'ends': list(chosen_ends),
    }
    with transaction(db, write=True):
        binding = find_binding(db, 'confirm', request_id)
        if binding is not None:
            if binding['params'] != params:
                raise ServiceError(
                    'request_conflict',
                    'The confirmation request id was already bound with different parameters',
                )
            return binding['result']

        recon = read_reconcile_by_id(db, reconcile_id)
        if recon is None or recon.lecture_id != lecture_id:
            raise ServiceError('unknown_reconcile', 'Reconcile id does not exist', 404)
        session = read_session(db, lecture_id)
        if session.status == LectureStatus.CLOSED:
            raise ServiceError('reconcile_ineligible', 'A sealed lecture cannot confirm a boundary', 409)
        if recon.policy != POLICY_EDITOR:
            raise ServiceError(
                'reconcile_policy_conflict',
                'Only the editor policy accepts a boundary confirmation',
                409,
            )
        if recon.status == RECONCILE_STATUS_FIXED:
            raise ServiceError('boundary_conflict', 'The boundary is already fixed', 409)

        screen_id = read_screen_id(db)
        emissions = read_emissions(db, lecture_id, screen_id)
        if sequence != len(emissions):
            raise ServiceError(
                'stale_boundary',
                'Confirmation sequence must cover the current displayed sequence',
                409,
            )

        draft = build_corrected_draft(db, lecture_id, recon.chunk_no, recon.words)
        terms = _load_terms(db, lecture_id, session.frozen_id)
        boundaries = enumerate_boundaries(tuple(e.text for e in emissions), draft, terms)
        if chosen_ends not in boundaries:
            raise ServiceError(
                'invalid_boundary',
                'The submitted ends are not a complete legal boundary for the current screen order',
                409,
            )

        mark_reconcile_fixed(db, recon, sequence=sequence, ends=chosen_ends)
        result = _reconcile_result(lecture_id, reconcile_id, recon.policy, sequence, chosen_ends)
        store_binding(
            db, route='confirm', request_id=request_id, lecture_id=lecture_id,
            params=params, result=result,
        )
        return result


def reconcile_status(db: Connection, lecture_id: str, reconcile_id: str) -> dict:
    require_text(lecture_id, 'lecture_id')
    require_text(reconcile_id, 'reconcile_id')
    with transaction(db):
        recon = read_reconcile_by_id(db, reconcile_id)
        if recon is None or recon.lecture_id != lecture_id:
            raise ServiceError('unknown_reconcile', 'Reconcile id does not exist', 404)
        session = read_session(db, lecture_id)
        screen_id = read_screen_id(db)
        emissions = read_emissions(db, lecture_id, screen_id)
        draft = build_corrected_draft(db, lecture_id, recon.chunk_no, recon.words)
        terms = _load_terms(db, lecture_id, session.frozen_id)
        texts = tuple(emission.text for emission in emissions)

        payload: dict = {
            'lecture_id': lecture_id,
            'reconcile_id': reconcile_id,
            'policy': recon.policy,
            'sequence': len(emissions),
            'chunk_no': recon.chunk_no,
            'original_words': list(recon.original_words),
            'words': list(recon.words),
            'final_word': draft.final_word,
        }
        if recon.status == RECONCILE_STATUS_FIXED:
            ends = authoritative_ends(recon, emissions)
            payload['ends'] = list(ends)
            payload['choices'] = None
        else:
            boundaries = enumerate_boundaries(texts, draft, terms)
            choices = intervals_for_choices(texts, boundaries)
            payload['ends'] = None
            payload['choices'] = [list(intervals) for intervals in choices]
        return payload


def reconciled_decision(db: Connection, recon: ReconcileState) -> ReconciledNextDecision:
    """在调用方读事务内计算勘正场次的下一张卡裁决（不出画、不绑定）。"""
    session = read_session(db, recon.lecture_id)
    screen_id = read_screen_id(db)
    emissions = read_emissions(db, recon.lecture_id, screen_id)
    draft = build_corrected_draft(db, recon.lecture_id, recon.chunk_no, recon.words)
    terms = _load_terms(db, recon.lecture_id, session.frozen_id)

    if recon.status == RECONCILE_STATUS_FIXED:
        ends = authoritative_ends(recon, emissions)
        cursor = ends[-1] + 1 if ends else 1
        if cursor > draft.final_word + 1:
            return ReconciledNextDecision('done')
        outcome = issue_corrected_at(draft, terms, cursor)
        if outcome.status == 'done' or outcome.card is None:
            return ReconciledNextDecision('done')
        return ReconciledNextDecision('displayed', outcome.card)

    texts = tuple(emission.text for emission in emissions)
    boundaries = enumerate_boundaries(texts, draft, terms)
    return decide_unbounded_next(texts, draft, terms, boundaries)


def reconciled_view_next_word(db: Connection, recon: ReconcileState) -> int | None:
    """``/view`` 的接播词号：已定界报唯一游标；未定界各案不同则 null。"""
    session = read_session(db, recon.lecture_id)
    screen_id = read_screen_id(db)
    emissions = read_emissions(db, recon.lecture_id, screen_id)
    draft = build_corrected_draft(db, recon.lecture_id, recon.chunk_no, recon.words)
    terms = _load_terms(db, recon.lecture_id, session.frozen_id)
    if recon.status == RECONCILE_STATUS_FIXED:
        ends = authoritative_ends(recon, emissions)
        return ends[-1] + 1 if ends else 1
    boundaries = enumerate_boundaries(tuple(e.text for e in emissions), draft, terms)
    cursors = {ends[-1] + 1 for ends in boundaries}
    if len(cursors) == 1:
        return next(iter(cursors))
    return None


def commit_reconciled_display(
    db: Connection,
    lecture_id: str,
    screen_id: str,
    request_id: str,
    card,
    expected_sequence: int,
    observed_version: int,
) -> ScreenReceipt | None:
    """提交一张勘正接播卡。

    卡坐标可为 None（未定界且各案覆盖不同的同文卡）。若勘正状态在
    读取裁决后发生变化（受理/定界/并发勘正），返回 None 让领播循环重领。
    """
    with transaction(db, write=True):
        receipt = find_replay_receipt(db, lecture_id, screen_id, request_id)
        if receipt is not None:
            return receipt
        require_screen(db, screen_id)
        session = read_session(db, lecture_id)
        if session.status != LectureStatus.OPEN:
            return None
        recon = read_reconcile(db, lecture_id)
        if recon is None or recon.version != observed_version:
            return None
        position = read_position(db, lecture_id, screen_id)
        if position.sequence != expected_sequence:
            return None

        if card.first_word is not None and card.last_word is not None:
            if card.first_word < 1 or card.last_word < card.first_word:
                raise ServiceError('invalid_card_coverage', 'Issued card has invalid corrected coverage')
            next_word = card.last_word + 1
        else:
            # 多分界案没有单一游标；位置行保留上一个具体游标，真实接播词号
            # 由勘正状态按各分界案计算（见 reconciled_view_next_word）。
            next_word = position.next_word

        emission = Emission(
            lecture_id, screen_id, position.sequence + 1,
            card.text, card.first_word, card.last_word,
        )
        store_reconciled_display(db, emission, next_word)
        bind_request(db, request_id, emission)
        return ScreenReceipt.from_emission(request_id, emission)


def build_reconciled_close_payload(db: Connection, recon: ReconcileState, screen_id: str):
    """封卷前的勘正场次核对与卷面装配；欠定界/欠覆盖时抛 202。"""
    emissions = read_emissions(db, recon.lecture_id, screen_id)
    draft = build_corrected_draft(db, recon.lecture_id, recon.chunk_no, recon.words)
    if recon.status != RECONCILE_STATUS_FIXED:
        raise ServiceError(
            'reconcile_boundary_required',
            'The reconciliation must be bounded before the lecture can be sealed',
            202,
        )
    ends = authoritative_ends(recon, emissions)
    return assemble_reconciled_archive(db, recon, draft, screen_id, emissions, ends)
