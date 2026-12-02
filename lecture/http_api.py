import argparse
from contextlib import closing
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3

from lecture.closing import close_lecture
from lecture.opening import open_lecture
from lecture.register import initialize_sessions, register_lecture
from lecture.storage import HttpReply, ServiceError, connect_database, transaction
from lexicon.draft import initialize_drafts, submit_draft
from lexicon.preview import preview_draft
from lexicon.release import initialize_releases
from reconcile.model import POLICIES, resolve_policy
from reconcile.service import confirm_reconcile, reconcile_status, reconcile_lecture
from reconcile.store import initialize_reconcile
from record.readback import read_archive
from record.seal import initialize_archives
from screen.ledger import initialize_screen
from screen.live_view import read_live_view
from screen.next_card import next_card
from screen.receipts import read_receipt
from transcript.append import append_chunk
from transcript.end import mark_transcript_end
from transcript.timeline import initialize_transcript


MAX_BODY_BYTES = 1024 * 1024


def initialize_service(db_path: str | Path, screen_id: str = 'main') -> None:
    with closing(connect_database(db_path)) as db:
        mode = db.execute('PRAGMA journal_mode = WAL').fetchone()[0]
        if mode != 'wal':
            raise RuntimeError('The service needs a file-backed SQLite database with WAL support')
        with transaction(db, write=True):
            initialize_sessions(db)
            initialize_drafts(db)
            initialize_releases(db)
            initialize_transcript(db)
            initialize_screen(db, screen_id)
            initialize_archives(db)
            initialize_reconcile(db)


def _preview(db, draft_id, words):
    return {'cards': preview_draft(db, draft_id, words)}


def _receipt(db, request_id):
    return {'receipt': read_receipt(db, request_id)}


ROUTES = {
    '/register': (register_lecture, ('lecture_id', 'title')),
    '/draft': (submit_draft, ('lecture_id', 'terms')),
    '/preview': (_preview, ('draft_id', 'words')),
    '/open': (open_lecture, ('lecture_id', 'draft_id')),
    '/append': (append_chunk, ('lecture_id', 'chunk_no', 'words')),
    '/end': (mark_transcript_end, ('lecture_id',)),
    '/next': (next_card, ('lecture_id', 'screen_id', 'request_id')),
    '/receipt': (_receipt, ('request_id',)),
    '/view': (read_live_view, ('lecture_id', 'screen_id')),
    '/close': (close_lecture, ('lecture_id',)),
    '/archive': (read_archive, ('archive_id',)),
    '/reconcile': (reconcile_lecture, ('lecture_id', 'request_id', 'chunk_no', 'words')),
    '/reconcile-confirm': (confirm_reconcile, ('lecture_id', 'reconcile_id', 'request_id', 'sequence', 'ends')),
    '/reconcile-status': (reconcile_status, ('lecture_id', 'reconcile_id')),
}


class _Server(ThreadingHTTPServer):
    def __init__(self, port: int, db_path: str | Path, policy: str = 'immediate'):
        self.db_path = db_path
        self.policy = resolve_policy(policy)
        super().__init__(('127.0.0.1', port), _Handler)


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_POST(self):
        try:
            route = ROUTES.get(self.path)
            if route is None:
                raise ServiceError('unknown_route', 'Unknown API route', 404)
            operation, fields = route
            data = self._read_body()
            if set(data) != set(fields):
                names = ', '.join(fields)
                raise ServiceError('invalid_input', f'Expected fields: {names}', 400)
            with closing(connect_database(self.server.db_path)) as db:
                args = [data[field] for field in fields]
                if self.path == '/reconcile':
                    result = operation(db, *args, policy=self.server.policy)
                else:
                    result = operation(db, *args)
        except ServiceError as error:
            self._send_error(error.status, error.code, str(error))
        except sqlite3.Error as error:
            self.log_error('SQLite request failed: %s', error)
            self._send_error(500, 'storage_error', 'The database operation failed')
        except ConnectionError:
            return
        else:
            if isinstance(result, HttpReply):
                self._send_json(result.status, result.payload)
            else:
                self._send_json(200, result)

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get('Content-Length', ''))
        except ValueError as error:
            raise ServiceError('invalid_input', 'A valid Content-Length is required', 400) from error
        if not 1 <= length <= MAX_BODY_BYTES:
            raise ServiceError('invalid_input', 'JSON body length is out of range', 400)
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ServiceError('invalid_input', 'Incomplete JSON body', 400)
        try:
            body = json.loads(raw.decode('utf-8'))
        except (ValueError, RecursionError) as error:
            raise ServiceError('invalid_input', 'Expected a UTF-8 JSON object', 400) from error
        if not isinstance(body, dict):
            raise ServiceError('invalid_input', 'Expected a JSON object', 400)
        return body

    def _send_error(self, status: int, code: str, message: str) -> None:
        self._send_json(status, {'error': {'code': code, 'message': message}})

    def _send_json(self, status: int, payload) -> None:
        body = json.dumps(payload, default=asdict, ensure_ascii=False).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except ConnectionError:
            return

    def log_request(self, code='-', size='-'):
        pass


def serve(
    db_path: str | Path,
    port: int = 8765,
    screen_id: str = 'main',
    policy: str | None = None,
) -> ThreadingHTTPServer:
    initialize_service(db_path, screen_id)
    return _Server(port, db_path, policy=policy)


def main() -> int:
    parser = argparse.ArgumentParser(description='Live lecture captions')
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--screen', default='main')
    parser.add_argument(
        '--reconcile-policy', choices=POLICIES, default=None,
        help='Single published reconciliation boundary policy (default: '
             'QIAO_RECONCILE_POLICY env or immediate)',
    )
    options = parser.parse_args()
    if not 0 <= options.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    with serve(options.db, options.port, options.screen, policy=options.reconcile_policy) as server:
        host, port = server.server_address
        print(f'Listening on http://{host}:{port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
