from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from lecture.http_api import serve


TERMS = [
    {'words': ['东', '岸'], 'text': '河边'},
    {'words': ['东', '岸', '站'], 'text': '总站'},
]


class LectureClient:
    def __init__(self, database: Path, screen_id: str = 'main', policy: str | None = None):
        self.database = database
        self.screen_id = screen_id
        self.policy = policy
        self.server = None
        self.thread = None

    def start(self):
        self.server = serve(self.database, port=0, screen_id=self.screen_id, policy=self.policy)
        self.thread = Thread(target=self.server.serve_forever, kwargs={'poll_interval': 0.01})
        self.thread.start()
        return self

    def stop(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.thread.join()
            self.thread = None
            self.server = None

    def restart(self):
        self.stop()
        self.start()

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.stop()

    def exchange(self, route, *, discard_body=False, **fields):
        host, port = self.server.server_address
        client = HTTPConnection(host, port, timeout=5)
        try:
            body = json.dumps(fields, ensure_ascii=False).encode('utf-8')
            client.request('POST', '/' + route, body, {'Content-Type': 'application/json'})
            with client.getresponse() as response:
                if discard_body:
                    return response.status, None
                return response.status, json.loads(response.read())
        finally:
            client.close()

    def call(self, route, **fields):
        status, payload = self.exchange(route, **fields)
        if status != 200:
            raise AssertionError(f'{route} returned {status}: {payload}')
        return payload

    def discard_next_response(self, lecture_id, request_id):
        # The service sends headers after the operation has returned from its transaction.
        # The caller closes the HTTP response without reading its receipt body.
        status, _ = self.exchange(
            'next', discard_body=True, lecture_id=lecture_id,
            screen_id=self.screen_id, request_id=request_id,
        )
        if status != 200:
            raise AssertionError(f'Expected successful next response, got {status}')


def card_details(card):
    return card['text'], card['first_word'], card['last_word'], card['sequence']


class LectureTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.database = Path(directory.name) / 'lecture.sqlite3'
        self.client = LectureClient(self.database).start()
        self.addCleanup(self.client.stop)

    def call(self, route, **fields):
        return self.client.call(route, **fields)

    def error(self, route, status, code, **fields):
        observed, payload = self.client.exchange(route, **fields)
        self.assertEqual(observed, status, payload)
        self.assertEqual(payload['error']['code'], code)

    def open_session(self, lecture_id='talk', terms=TERMS):
        self.call('register', lecture_id=lecture_id, title=lecture_id)
        draft = self.call('draft', lecture_id=lecture_id, terms=terms)
        return self.call('open', lecture_id=lecture_id, draft_id=draft['draft_id'])

    def append(self, chunk_no, words, lecture_id='talk'):
        return self.call('append', lecture_id=lecture_id, chunk_no=chunk_no, words=words)

    def next(self, request_id, lecture_id='talk'):
        return self.call('next', lecture_id=lecture_id, screen_id='main', request_id=request_id)

    def display(self, request_id, lecture_id='talk'):
        result = self.next(request_id, lecture_id)
        self.assertEqual(result['status'], 'displayed')
        return result['receipt']

    def view(self, lecture_id='talk'):
        return self.call('view', lecture_id=lecture_id, screen_id='main')
