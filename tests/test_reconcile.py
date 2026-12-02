"""勘正功能回归：官方演练脚本的完整业务场景（两种口径）与边界语义。

``reconcile_rehearsal.feature`` 自带全部断言，这里分别以
``immediate`` 与 ``editor`` 口径在独立临时库上运行，使
``check_project.py`` 的完整回归同时核验勘正业务结果。

口径通过 ``QIAO_RECONCILE_POLICY`` 环境变量选择（服务端
``serve(policy=None)`` 时读取），因此本模块只依赖 ``tests.support``
既有的 ``LectureClient(database)`` 构造约定。
"""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from reconcile.model import POLICY_ENV
from reconcile_rehearsal import feature as run_feature_scenario
from tests.support import LectureClient, card_details


CASES_PATH = Path(__file__).resolve().parents[1] / 'examples' / 'reconcile.json'


def load_cases():
    return json.loads(CASES_PATH.read_text(encoding='utf-8'))


class policy_env:
    """Temporarily publish one reconciliation policy for in-process servers."""

    def __init__(self, policy: str):
        self.policy = policy
        self.previous = os.environ.get(POLICY_ENV)

    def __enter__(self):
        os.environ[POLICY_ENV] = self.policy
        return self

    def __exit__(self, *_):
        if self.previous is None:
            os.environ.pop(POLICY_ENV, None)
        else:
            os.environ[POLICY_ENV] = self.previous


class ReconcileFeatureScenarioTest(unittest.TestCase):
    def test_official_feature_passes_under_each_policy(self):
        cases = load_cases()
        for policy in ('immediate', 'editor'):
            with self.subTest(policy=policy), policy_env(policy):
                with TemporaryDirectory() as directory:
                    db = Path(directory) / f'reconcile-{policy}.sqlite3'
                    with LectureClient(db) as client:
                        archives = run_feature_scenario(client, cases)
                self.assertEqual(
                    set(archives), {'unique', 'ambiguous', 'equal', 'shrink', 'overlap'},
                )
                for name, archive in archives.items():
                    self.assertEqual(archive['final_word'], archive['cards'][-1]['last_word'])
                    for card in archive['cards']:
                        self.assertIn('receipt', card)
                        self.assertEqual(card['receipt']['sequence'], card['sequence'])


class ReconcileHttpEdgeTest(unittest.TestCase):
    def setUp(self):
        self._policy = policy_env('immediate')
        self._policy.__enter__()
        self.addCleanup(self._policy.__exit__, None, None, None)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / 'edge.sqlite3'
        self.client = LectureClient(self.db).start()
        self.addCleanup(self.client.stop)

    def call(self, route, **fields):
        return self.client.call(route, **fields)

    def exchange(self, route, **fields):
        return self.client.exchange(route, **fields)

    def error(self, route, status, code, **fields):
        observed, payload = self.exchange(route, **fields)
        self.assertEqual(observed, status, payload)
        self.assertEqual(payload['error']['code'], code)
        return payload

    def build_ambiguous(self, name='edge'):
        cases = load_cases()
        case = cases['ambiguous']
        self.call('register', lecture_id=name, title=name)
        draft = self.call('draft', lecture_id=name, terms=case['terms'])
        self.call('open', lecture_id=name, draft_id=draft['draft_id'])
        for chunk_no, words in enumerate(case['chunks'], 1):
            self.call('append', lecture_id=name, chunk_no=chunk_no, words=words)
        self.call('end', lecture_id=name)
        receipt = self.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.1')['receipt']
        change = {
            'lecture_id': name,
            'request_id': f'{name}.edit',
            'chunk_no': 1,
            'words': case['words'],
        }
        return receipt, change

    def test_field_and_resource_validation(self):
        self.error('reconcile', 400, 'invalid_input',
                   lecture_id='x', request_id='r', chunk_no=1)
        self.error('reconcile', 400, 'invalid_input',
                   lecture_id='x', request_id='r', chunk_no=1, words=[])
        self.error('reconcile', 400, 'invalid_input',
                   lecture_id='x', request_id='r', chunk_no=1, words=['A', ''])
        self.error('reconcile', 400, 'invalid_input',
                   lecture_id='x', request_id='r', chunk_no=0, words=['A'])
        self.error('reconcile', 404, 'unknown_lecture',
                   lecture_id='missing', request_id='r', chunk_no=1, words=['A'])
        self.error('reconcile-status', 404, 'unknown_reconcile',
                   lecture_id='missing', reconcile_id='nope')

    def test_eligibility_end_cards_chunk_and_no_solution_binding(self):
        name = 'elig'
        self.call('register', lecture_id=name, title=name)
        draft = self.call('draft', lecture_id=name, terms=[])
        self.call('open', lecture_id=name, draft_id=draft['draft_id'])
        self.call('append', lecture_id=name, chunk_no=1, words=['A'])
        # 未记末尾
        self.error('reconcile', 409, 'reconcile_ineligible',
                   lecture_id=name, request_id=f'{name}.edit', chunk_no=1, words=['A'])
        self.call('end', lecture_id=name)
        # 已记末尾但未显卡
        self.error('reconcile', 409, 'reconcile_ineligible',
                   lecture_id=name, request_id=f'{name}.edit', chunk_no=1, words=['A'])
        self.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.1')
        # 未知原块
        self.error('reconcile', 404, 'unknown_chunk',
                   lecture_id=name, request_id=f'{name}.edit', chunk_no=7, words=['A'])
        # 无解整笔拒绝，且失败不占成功号
        self.error('reconcile', 409, 'reconcile_no_solution',
                   lecture_id=name, request_id=f'{name}.bad', chunk_no=1, words=['Z', 'Z'])
        self.assertEqual(
            self.exchange('reconcile-status', lecture_id=name, reconcile_id=f'{name}.bad')[0], 404,
        )
        accepted = self.call('reconcile',
                             lecture_id=name, request_id=f'{name}.bad', chunk_no=1, words=['A'])
        self.assertEqual(accepted['ends'], [1])
        # 一场只允许一次成功勘正
        self.error('reconcile', 409, 'reconcile_exists',
                   lecture_id=name, request_id=f'{name}.edit2', chunk_no=1, words=['A'])
        # 成功号改参冲突；同参复领原结果
        self.error('reconcile', 409, 'request_conflict',
                   lecture_id=name, request_id=f'{name}.bad', chunk_no=1, words=['A', 'B'])
        self.assertEqual(
            self.call('reconcile', lecture_id=name, request_id=f'{name}.bad', chunk_no=1, words=['A']),
            accepted,
        )

    def test_immediate_archive_pairs_original_receipt_and_corrected_origins(self):
        receipt, change = self.build_ambiguous('imm')
        accepted = self.call('reconcile', **change)
        # 公布的统一规则：在所有完整分界中取字典序最早（最短首卡）一套。
        self.assertEqual(accepted['policy'], 'immediate')
        self.assertEqual(accepted['sequence'], 1)
        self.assertEqual(accepted['ends'], [1])
        middle = self.call('next', lecture_id='imm', screen_id='main', request_id='imm.2')['receipt']
        self.assertEqual(card_details(middle), ('补述', 2, 3, 2))
        tail = self.call('next', lecture_id='imm', screen_id='main', request_id='imm.3')['receipt']
        self.assertEqual(card_details(tail), ('D', 4, 4, 3))
        self.assertEqual(
            self.call('next', lecture_id='imm', screen_id='main', request_id='imm.4')['status'], 'done',
        )
        closed = self.call('close', lecture_id='imm')
        archive = self.call('archive', archive_id=closed['archive_id'])
        self.assertEqual(archive['final_word'], 4)
        self.assertEqual([c['receipt'] for c in archive['cards']], [receipt, middle, tail])
        # 卷面坐标取勘正稿分界 [1,3,4]；原首执保持出画当时的词号。
        self.assertEqual(
            [card_details(c) for c in archive['cards']],
            [('导语', 1, 1, 1), ('补述', 2, 3, 2), ('D', 4, 4, 3)],
        )
        self.assertEqual(archive['cards'][0]['receipt'], receipt)
        self.assertEqual(archive['cards'][1]['origins'], [
            {'chunk_no': 1, 'first_in_chunk': 2, 'last_in_chunk': 2,
             'first_word': 2, 'last_word': 2, 'words': ['B']},
            {'chunk_no': 2, 'first_in_chunk': 1, 'last_in_chunk': 1,
             'first_word': 3, 'last_word': 3, 'words': ['C']},
        ])
        # 同参重取勘正受理结果；改参 409
        self.assertEqual(self.call('reconcile', **change), accepted)
        self.error('reconcile', 409, 'request_conflict', **{**change, 'words': ['A']})
        # 封卷后新领播 done，原首执仍可复领
        self.assertEqual(
            self.call('next', lecture_id='imm', screen_id='main', request_id='imm.new')['status'], 'done',
        )
        self.assertEqual(self.call('receipt', request_id='imm.2')['receipt'], middle)


class ReconcileEditorFlowTest(unittest.TestCase):
    def setUp(self):
        self._policy = policy_env('editor')
        self._policy.__enter__()
        self.addCleanup(self._policy.__exit__, None, None, None)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / 'editor.sqlite3'
        self.client = LectureClient(self.db).start()
        self.addCleanup(self.client.stop)

    def call(self, route, **fields):
        return self.client.call(route, **fields)

    def exchange(self, route, **fields):
        return self.client.exchange(route, **fields)

    def test_choices_view_wait_confirm_and_seal(self):
        cases = load_cases()
        case = cases['ambiguous']
        name = 'ed'
        self.call('register', lecture_id=name, title=name)
        draft = self.call('draft', lecture_id=name, terms=case['terms'])
        self.call('open', lecture_id=name, draft_id=draft['draft_id'])
        for chunk_no, words in enumerate(case['chunks'], 1):
            self.call('append', lecture_id=name, chunk_no=chunk_no, words=words)
        self.call('end', lecture_id=name)
        first = self.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.1')['receipt']
        change = {'lecture_id': name, 'request_id': f'{name}.edit',
                  'chunk_no': 1, 'words': case['words']}

        accepted = self.call('reconcile', **change)
        self.assertEqual((accepted['policy'], accepted['sequence'], accepted['ends']), ('editor', 1, None))
        state = self.call('reconcile-status', lecture_id=name, reconcile_id=change['request_id'])
        self.assertEqual(state['choices'], [[[1, 1], [1, 2]]])
        self.assertIsNone(state['ends'])
        self.assertEqual(state['original_words'], ['A'])
        self.assertEqual(state['words'], ['A', 'B'])
        self.assertEqual(state['final_word'], 4)
        # 未定界且各案下一詞号不同：view.next_word 为 null，卡保留原坐标
        view = self.call('view', lecture_id=name, screen_id='main')
        self.assertIsNone(view['next_word'])
        self.assertEqual(card_details(view['card']), ('导语', 1, 1, 1))

        # 卡文不同 → 202 待办，不绑定请求号
        status, payload = self.exchange('next', lecture_id=name, screen_id='main', request_id=f'{name}.2')
        self.assertEqual((status, payload), (202, {'status': 'waiting', 'receipt': None}))
        self.assertEqual(self.call('receipt', request_id=f'{name}.2')['receipt'], None)

        # 过期序号与非法分界均 409，且不占确认成功号
        def confirm(seq, ends, rid=f'{name}.confirm'):
            return {'lecture_id': name, 'reconcile_id': change['request_id'],
                    'request_id': rid, 'sequence': seq, 'ends': ends}
        self.assertEqual(self.exchange('reconcile-confirm', **confirm(2, [2]))[0], 409)
        self.assertEqual(self.exchange('reconcile-confirm', **confirm(1, [9]))[0], 409)

        confirmed = self.call('reconcile-confirm', **confirm(1, [2]))
        self.assertEqual(confirmed, {
            'lecture_id': name, 'reconcile_id': change['request_id'],
            'policy': 'editor', 'sequence': 1, 'ends': [2]})
        state = self.call('reconcile-status', lecture_id=name, reconcile_id=change['request_id'])
        self.assertEqual((state['ends'], state['choices']), ([2], None))
        self.assertEqual(self.call('view', lecture_id=name, screen_id='main')['next_word'], 3)
        # 定界一次即生效：新确认号再定界冲突；同确认号同参复领
        self.assertEqual(self.exchange('reconcile-confirm', **confirm(1, [2], f'{name}.confirm2'))[0], 409)
        self.assertEqual(self.call('reconcile-confirm', **confirm(1, [2])), confirmed)

        # 原领播号现在按所定分界出「尾声」
        middle = self.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.2')['receipt']
        self.assertEqual(card_details(middle), ('尾声', 3, 3, 2))
        tail = self.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.3')['receipt']
        self.assertEqual(card_details(tail), ('D', 4, 4, 3))
        self.assertEqual(self.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.4')['status'], 'done')

        closed = self.call('close', lecture_id=name)
        archive = self.call('archive', archive_id=closed['archive_id'])
        self.assertEqual(archive['final_word'], 4)
        self.assertEqual(
            [card_details(c) for c in archive['cards']],
            [('导语', 1, 2, 1), ('尾声', 3, 3, 2), ('D', 4, 4, 3)],
        )
        self.assertEqual([c['receipt'] for c in archive['cards']], [first, middle, tail])
        self.assertEqual(archive['cards'][0]['receipt']['first_word'], 1)
        self.assertEqual(archive['cards'][0]['origins'][0]['words'], ['A', 'B'])


class ReconcileEqualNullReceiptTest(unittest.TestCase):
    def test_shared_text_card_has_null_coordinates_and_late_confirm(self):
        cases = load_cases()
        case = cases['equal']
        with policy_env('editor'), TemporaryDirectory() as directory:
            client = LectureClient(Path(directory) / 'eq.sqlite3').start()
            self.addCleanup(client.stop)
            name = 'eq'
            client.call('register', lecture_id=name, title=name)
            draft = client.call('draft', lecture_id=name, terms=case['terms'])
            client.call('open', lecture_id=name, draft_id=draft['draft_id'])
            for chunk_no, words in enumerate(case['chunks'], 1):
                client.call('append', lecture_id=name, chunk_no=chunk_no, words=words)
            client.call('end', lecture_id=name)
            client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.1')
            change = {'lecture_id': name, 'request_id': f'{name}.edit',
                      'chunk_no': 1, 'words': case['words']}
            client.call('reconcile', **change)
            # 各案下一卡同文：只实显一次，坐标在各案间不同 → null
            middle = client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.2')['receipt']
            self.assertEqual(card_details(middle), ('同文', None, None, 2))
            state = client.call('reconcile-status', lecture_id=name, reconcile_id=change['request_id'])
            self.assertEqual(sorted(state['choices'][1]), [[2, 3], [3, 3]])
            # 两案在第二卡后的下一詞号都是 4
            self.assertEqual(client.call('view', lecture_id=name, screen_id='main')['next_word'], 4)
            # 同号复领原 null 首执
            self.assertEqual(
                client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.2')['receipt'],
                middle,
            )
            tail = client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.3')['receipt']
            self.assertEqual(card_details(tail), ('D', 4, 4, 3))
            self.assertEqual(client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.4')['status'], 'done')
            # 未定界不能封卷（202 错误对象）
            status, payload = client.exchange('close', lecture_id=name)
            self.assertEqual(status, 202)
            self.assertIn('error', payload)
            # 较早实显序的确认过期
            confirm = {'lecture_id': name, 'reconcile_id': change['request_id'],
                       'request_id': f'{name}.confirm', 'sequence': 1, 'ends': [2]}
            self.assertEqual(client.exchange('reconcile-confirm', **confirm)[0], 409)
            confirm['sequence'] = 3
            confirm['ends'] = [2, 3, 4]
            client.call('reconcile-confirm', **confirm)
            closed = client.call('close', lecture_id=name)
            archive = client.call('archive', archive_id=closed['archive_id'])
            self.assertEqual(
                [card_details(c) for c in archive['cards']],
                [('导语', 1, 2, 1), ('同文', 3, 3, 2), ('D', 4, 4, 3)],
            )
            self.assertEqual(archive['cards'][1]['receipt']['first_word'], None)
            client.stop()


class ReconcileLaterChunkTest(unittest.TestCase):
    def test_correcting_later_chunk_shifts_global_numbers_and_origins(self):
        with policy_env('immediate'), TemporaryDirectory() as directory:
            db = Path(directory) / 'later.sqlite3'
            client = LectureClient(db).start()
            self.addCleanup(client.stop)
            name = 'later'
            client.call('register', lecture_id=name, title=name)
            draft = client.call('draft', lecture_id=name, terms=[
                {'words': ['一', '二'], 'text': '双联'},
                {'words': ['X'], 'text': '卡X'},
            ])
            client.call('open', lecture_id=name, draft_id=draft['draft_id'])
            client.call('append', lecture_id=name, chunk_no=1, words=['a', 'b'])
            client.call('append', lecture_id=name, chunk_no=2, words=['X', 'Y'])
            client.call('end', lecture_id=name)
            r1 = client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.1')['receipt']
            r2 = client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.2')['receipt']
            self.assertEqual([card_details(r) for r in (r1, r2)], [('a', 1, 1, 1), ('b', 2, 2, 2)])
            change = {'lecture_id': name, 'request_id': f'{name}.edit',
                      'chunk_no': 2, 'words': ['X', 'Y', 'Z']}
            accepted = client.call('reconcile', **change)
            self.assertEqual(accepted['ends'], [1, 2])
            state = client.call('reconcile-status', lecture_id=name, reconcile_id=f'{name}.edit')
            self.assertEqual((state['original_words'], state['final_word']), (['X', 'Y'], 5))
            cards = [client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.{i}')['receipt']
                     for i in (3, 4, 5)]
            self.assertEqual(
                [card_details(c) for c in cards],
                [('卡X', 3, 3, 3), ('Y', 4, 4, 4), ('Z', 5, 5, 5)],
            )
            self.assertEqual(client.call('next', lecture_id=name, screen_id='main', request_id=f'{name}.6')['status'], 'done')
            closed = client.call('close', lecture_id=name)
            archive = client.call('archive', archive_id=closed['archive_id'])
            self.assertEqual(archive['final_word'], 5)
            origin_words = [[word for part in c['origins'] for word in part['words']]
                            for c in archive['cards']]
            self.assertEqual(origin_words, [['a'], ['b'], ['X'], ['Y'], ['Z']])
            card_x = archive['cards'][2]['origins'][0]
            self.assertEqual((card_x['chunk_no'], card_x['first_in_chunk'], card_x['last_in_chunk'],
                               card_x['first_word'], card_x['last_word']), (2, 1, 1, 3, 3))
            card_z = archive['cards'][4]['origins'][0]
            self.assertEqual((card_z['chunk_no'], card_z['first_in_chunk'], card_z['last_in_chunk']), (2, 3, 3))
            # 原块原词仍可查（未被覆盖）
            import sqlite3
            conn = sqlite3.connect(db)
            try:
                old = [row[0] for row in conn.execute(
                    'SELECT word FROM transcript_words WHERE lecture_id=? AND chunk_no=2 ORDER BY word_no', (name,))]
                self.assertEqual(old, ['X', 'Y'])
            finally:
                conn.close()
            client.stop()


if __name__ == '__main__':
    unittest.main()
