import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tests.support import LectureClient, LectureTest, card_details


SAMPLE_PATH = Path(__file__).resolve().parents[1] / 'examples' / 'lecture.json'


def run_sample(test, client):
    sample = json.loads(SAMPLE_PATH.read_text(encoding='utf-8'))
    lecture_id = sample['lecture_id']
    screen_id = sample['screen_id']
    scope = {'lecture_id': lecture_id, 'screen_id': screen_id}
    client.call('register', lecture_id=lecture_id, title=sample['title'])
    draft = client.call('draft', lecture_id=lecture_id, terms=sample['terms'])
    preview = client.call('preview', draft_id=draft['draft_id'], words=sample['preview_words'])
    test.assertEqual(preview['cards'], [
        {'text': '请', 'first_word': 1, 'last_word': 1},
        {'text': '总站', 'first_word': 2, 'last_word': 4},
    ])
    opened = client.call('open', lecture_id=lecture_id, draft_id=draft['draft_id'])
    test.assertEqual(opened['status'], 'open')
    client.call('append', lecture_id=lecture_id, **sample['chunks'][0])
    prefix = client.call('next', **scope, request_id='prefix')
    waiting = client.call('next', **scope, request_id='waiting')
    client.call('append', lecture_id=lecture_id, **sample['chunks'][1])
    client.discard_next_response(lecture_id, 'station')
    client.restart()
    receipt = client.call('receipt', request_id='station')['receipt']
    replay = client.call('next', **scope, request_id='station')
    client.call('end', lecture_id=lecture_id)
    finished = client.call('next', **scope, request_id='finish')
    current = client.call('view', **scope)
    expected = {
        'prefix': ('请', 1, 1, 1), 'waiting': {'status': 'waiting', 'receipt': None},
        'replayed_card': ('总站', 2, 4, 2), 'next_word': 5, 'finished': 'done',
    }
    test.assertEqual(replay, {'status': 'displayed', 'receipt': receipt})
    actual = {
        'prefix': card_details(prefix['receipt']), 'waiting': waiting,
        'replayed_card': card_details(receipt), 'next_word': current['next_word'],
        'finished': finished['status'],
    }
    test.assertEqual(actual, expected)
    test.assertEqual(card_details(current['card']), expected['replayed_card'])
    archive_id = client.call('close', lecture_id=lecture_id)['archive_id']
    archive = client.call('archive', archive_id=archive_id)
    test.assertEqual(archive['final_word'], 4)
    test.assertEqual(archive['lecture_id'], lecture_id)
    downstream_expected = {
        'cards': [('请', 1, 1, 1), ('总站', 2, 4, 2)],
        'station_origins': [
            {'chunk_no': 1, 'first_in_chunk': 2, 'last_in_chunk': 3,
             'first_word': 2, 'last_word': 3, 'words': ['东', '岸']},
            {'chunk_no': 2, 'first_in_chunk': 1, 'last_in_chunk': 1,
             'first_word': 4, 'last_word': 4, 'words': ['站']},
        ],
    }
    downstream_actual = {
        'cards': [card_details(card) for card in archive['cards']],
        'station_origins': archive['cards'][1]['origins'],
    }
    test.assertEqual(downstream_actual, downstream_expected)
    return {
        'case_id': 'v7.cross_block_origins',
        'input': {'sample': sample, 'steps': [
            'append 1', 'next prefix', 'next waiting', 'append 2', 'next station and discard body',
            'reopen', 'receipt and next station', 'end', 'next finish', 'close', 'archive',
        ]},
        'expected': expected,
        'actual': actual,
        'downstream_expected': downstream_expected,
        'downstream_actual': downstream_actual,
        'code_paths': [
            'lexicon/matching.py', 'transcript/issuance.py', 'screen/next_card.py',
            'screen/render.py', 'screen/ledger.py', 'lecture/closing.py',
            'transcript/origins.py', 'record/provenance.py',
        ],
        'oracle': '手工编号请1、东2、岸3、站4。长条占2至4，分别与两块相交得到2至3和4。',
    }


class RuntimeTest(LectureTest):
    def test_sample_rehearsal(self):
        run_sample(self, self.client)


def main():
    with TemporaryDirectory() as directory:
        with LectureClient(Path(directory) / 'sample.sqlite3') as client:
            result = run_sample(unittest.TestCase(), client)
    print('POINTWISE_SCENARIO ' + json.dumps(result, ensure_ascii=False, separators=(',', ':')))


if __name__ == '__main__':
    main()
