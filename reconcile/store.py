"""勘正状态的 SQLite 持久化。

原块（``transcript_chunks`` / ``transcript_words``）与原实显台账
（``screen_emissions`` / ``screen_requests``）保持不动；勘正状态、
勘正与定界各自的成功请求号绑定保存在本模块的新表中。
"""

from dataclasses import dataclass
import json
from sqlite3 import Connection, Row

from lecture.storage import ServiceError, require_text


RECONCILE_STATUS_OPEN = 'open'        # 已受理但未定界（editor 受理态；immediate 受理即 fixed）
RECONCILE_STATUS_FIXED = 'fixed'      # 已有生效分界（immediate 受理选定或 editor 确认）


@dataclass(frozen=True)
class ReconcileState:
    reconcile_id: str
    lecture_id: str
    policy: str
    chunk_no: int
    original_words: tuple[str, ...]
    words: tuple[str, ...]
    status: str
    accept_sequence: int
    accept_ends: tuple[int, ...] | None
    fixed_sequence: int | None
    fixed_ends: tuple[int, ...] | None
    version: int


def initialize_reconcile(db: Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS reconciliations (
            reconcile_id TEXT PRIMARY KEY NOT NULL,
            lecture_id TEXT NOT NULL UNIQUE REFERENCES lectures(lecture_id),
            policy TEXT NOT NULL CHECK (policy IN ('immediate', 'editor')),
            chunk_no INTEGER NOT NULL CHECK (chunk_no > 0),
            original_words_json TEXT NOT NULL,
            words_json TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('open', 'fixed')),
            accept_sequence INTEGER NOT NULL CHECK (accept_sequence > 0),
            accept_ends_json TEXT,
            fixed_sequence INTEGER CHECK (fixed_sequence > 0),
            fixed_ends_json TEXT,
            version INTEGER NOT NULL DEFAULT 1 CHECK (version > 0)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS reconcile_request_bindings (
            request_id TEXT NOT NULL,
            route TEXT NOT NULL CHECK (route IN ('reconcile', 'confirm')),
            lecture_id TEXT NOT NULL,
            params_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            PRIMARY KEY (route, request_id)
        )
    ''')


def _decode_ends(value: str | None) -> tuple[int, ...] | None:
    if value is None:
        return None
    return tuple(int(item) for item in json.loads(value))


def _state(row: Row) -> ReconcileState:
    return ReconcileState(
        reconcile_id=row['reconcile_id'],
        lecture_id=row['lecture_id'],
        policy=row['policy'],
        chunk_no=row['chunk_no'],
        original_words=tuple(json.loads(row['original_words_json'])),
        words=tuple(json.loads(row['words_json'])),
        status=row['status'],
        accept_sequence=row['accept_sequence'],
        accept_ends=_decode_ends(row['accept_ends_json']),
        fixed_sequence=row['fixed_sequence'],
        fixed_ends=_decode_ends(row['fixed_ends_json']),
        version=row['version'],
    )


def read_reconcile(db: Connection, lecture_id: str) -> ReconcileState | None:
    require_text(lecture_id, 'lecture_id')
    row = db.execute(
        'SELECT * FROM reconciliations WHERE lecture_id = ?', (lecture_id,),
    ).fetchone()
    return None if row is None else _state(row)


def read_reconcile_by_id(db: Connection, reconcile_id: str) -> ReconcileState | None:
    require_text(reconcile_id, 'reconcile_id')
    row = db.execute(
        'SELECT * FROM reconciliations WHERE reconcile_id = ?', (reconcile_id,),
    ).fetchone()
    return None if row is None else _state(row)


def insert_reconcile(
    db: Connection,
    *,
    reconcile_id: str,
    lecture_id: str,
    policy: str,
    chunk_no: int,
    original_words: tuple[str, ...],
    words: tuple[str, ...],
    status: str,
    accept_sequence: int,
    accept_ends: tuple[int, ...] | None,
    fixed_sequence: int | None,
    fixed_ends: tuple[int, ...] | None,
) -> ReconcileState:
    db.execute('''
        INSERT INTO reconciliations(
            reconcile_id, lecture_id, policy, chunk_no,
            original_words_json, words_json, status, accept_sequence,
            accept_ends_json, fixed_sequence, fixed_ends_json, version
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
    ''', (
        reconcile_id, lecture_id, policy, chunk_no,
        json.dumps(list(original_words), ensure_ascii=False),
        json.dumps(list(words), ensure_ascii=False),
        status, accept_sequence,
        None if accept_ends is None else json.dumps(list(accept_ends)),
        fixed_sequence,
        None if fixed_ends is None else json.dumps(list(fixed_ends)),
    ))
    state = read_reconcile_by_id(db, reconcile_id)
    if state is None:  # pragma: no cover - defensive
        raise ServiceError('reconcile_storage_error', 'Reconcile state was not stored', 500)
    return state


def mark_reconcile_fixed(
    db: Connection,
    state: ReconcileState,
    *,
    sequence: int,
    ends: tuple[int, ...],
) -> ReconcileState:
    changed = db.execute('''
        UPDATE reconciliations
        SET status = 'fixed', fixed_sequence = ?, fixed_ends_json = ?, version = version + 1
        WHERE reconcile_id = ? AND status = 'open'
    ''', (sequence, json.dumps(list(ends)), state.reconcile_id)).rowcount
    if changed != 1:
        raise ServiceError('reconcile_state_conflict', 'Reconcile boundary cannot be fixed twice', 409)
    updated = read_reconcile_by_id(db, state.reconcile_id)
    if updated is None:  # pragma: no cover
        raise ServiceError('reconcile_storage_error', 'Reconcile state disappeared', 500)
    return updated


def find_binding(
    db: Connection, route: str, request_id: str,
) -> dict | None:
    row = db.execute('''
        SELECT params_json, result_json FROM reconcile_request_bindings
        WHERE route = ? AND request_id = ?
    ''', (route, request_id)).fetchone()
    if row is None:
        return None
    return {'params': json.loads(row['params_json']), 'result': json.loads(row['result_json'])}


def store_binding(
    db: Connection,
    *,
    route: str,
    request_id: str,
    lecture_id: str,
    params: dict,
    result: dict,
) -> None:
    db.execute('''
        INSERT INTO reconcile_request_bindings(
            request_id, route, lecture_id, params_json, result_json
        ) VALUES (?, ?, ?, ?, ?)
    ''', (
        request_id, route, lecture_id,
        json.dumps(params, ensure_ascii=False, sort_keys=True, separators=(',', ':')),
        json.dumps(result, ensure_ascii=False, separators=(',', ':')),
    ))
