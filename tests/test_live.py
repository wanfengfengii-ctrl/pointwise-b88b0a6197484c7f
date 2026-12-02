from contextlib import closing

from lecture.status import read_session
from lecture.storage import connect_database, transaction
from screen.ledger import read_position
from screen.render import commit_display
from tests.support import LectureTest, card_details
from transcript.issuance import issue_at_position
from transcript.timeline import read_words


class LiveTest(LectureTest):
    def stable_prefix(self):
        self.open_session()
        self.append(1, ['请', '东', '岸'])
        self.assertEqual(card_details(self.display('prefix')), ('请', 1, 1, 1))
        before = self.view()
        self.assertEqual(self.next('tail'), {'status': 'waiting', 'receipt': None})
        self.assertEqual(self.view(), before)
        self.assertEqual(before['next_word'], 2)
        self.assertEqual(self.call('receipt', request_id='tail'), {'receipt': None})

    def test_jump_does_not_consume_numbers(self):
        self.open_session(terms=[])
        self.error('append', 404, 'unknown_lecture', lecture_id='missing', chunk_no=1, words=['甲'])
        self.assertEqual(self.append(1, ['同', '同']), {
            'lecture_id': 'talk', 'chunk_no': 1, 'first_word': 1, 'last_word': 2,
        })
        self.error('append', 409, 'unexpected_chunk', lecture_id='talk', chunk_no=3, words=['丙'])
        self.error('append', 409, 'unexpected_chunk', lecture_id='talk', chunk_no=1, words=['同'])
        self.error('append', 400, 'empty_chunk', lecture_id='talk', chunk_no=2, words=[])
        self.error('append', 400, 'invalid_input', lecture_id='talk', chunk_no=True, words=['乙'])
        self.assertEqual(self.append(2, ['乙', '再见']), {
            'lecture_id': 'talk', 'chunk_no': 2, 'first_word': 3, 'last_word': 4,
        })
        self.assertEqual(self.append(3, ['丙'])['first_word'], 5)
        cards = [card_details(self.display(f'plain-{i}')) for i in range(1, 6)]
        self.assertEqual(cards, [
            ('同', 1, 1, 1), ('同', 2, 2, 2), ('乙', 3, 3, 3), ('再见', 4, 4, 4), ('丙', 5, 5, 5),
        ])

    def test_cross_block_longest(self):
        self.stable_prefix()
        self.append(2, ['站'])
        self.assertEqual(card_details(self.display('tail')), ('总站', 2, 4, 2))
        self.assertEqual(self.view()['next_word'], 5)
        self.assertEqual(self.next('after-long'), {'status': 'waiting', 'receipt': None})
        self.assertEqual(self.call('end', lecture_id='talk')['final_word'], 4)
        self.assertEqual(self.next('after-long'), {'status': 'done', 'receipt': None})
        self.assertEqual(self.view()['sequence'], 2)

    def test_true_end_falls_back(self):
        self.stable_prefix()
        self.assertEqual(self.call('end', lecture_id='talk'), {'lecture_id': 'talk', 'final_word': 3})
        self.assertEqual(card_details(self.display('tail')), ('河边', 2, 3, 2))
        self.assertEqual(self.next('after-short'), {'status': 'done', 'receipt': None})

    def test_open_input_mismatch_resolves_short_and_plain_words(self):
        self.stable_prefix()
        self.append(2, ['桥', '东', '末'])
        self.assertEqual(card_details(self.display('tail')), ('河边', 2, 3, 2))
        self.assertEqual(card_details(self.display('bridge')), ('桥', 4, 4, 3))
        self.assertEqual(card_details(self.display('east')), ('东', 5, 5, 4))
        self.assertEqual(card_details(self.display('last')), ('末', 6, 6, 5))

    def test_complete_longest_in_single_chunk(self):
        self.open_session()
        self.append(1, ['东', '岸', '站', '再见'])
        self.assertEqual(card_details(self.display('long')), ('总站', 1, 3, 1))
        self.assertEqual(card_details(self.display('last')), ('再见', 4, 4, 2))

    def test_issuance_reads_words_and_end_at_one_cut(self):
        self.stable_prefix()
        with closing(connect_database(self.database)) as reader:
            with transaction(reader):
                session = read_session(reader, 'talk')
                self.assertEqual(read_words(reader, 'talk', 2, 3), ('东', '岸'))
                self.append(2, ['站'])
                self.call('end', lecture_id='talk')
                old_result = issue_at_position(reader, session, 2)
                self.assertEqual(old_result.status, 'waiting')
                self.assertIsNone(old_result.card)
        self.assertEqual(card_details(self.display('tail')), ('总站', 2, 4, 2))
        self.assertEqual(self.next('after-cut')['status'], 'done')

    def test_cross_block_loss_and_restart(self):
        self.stable_prefix()
        self.open_session('other', [])
        self.append(2, ['站', '谢'])
        self.client.discard_next_response('talk', 'tail')
        self.client.restart()
        receipt = self.call('receipt', request_id='tail')['receipt']
        self.assertEqual(receipt, {
            'request_id': 'tail', 'lecture_id': 'talk', 'screen_id': 'main',
            'text': '总站', 'first_word': 2, 'last_word': 4, 'sequence': 2,
        })
        self.assertEqual(self.display('tail'), receipt)
        self.assertEqual((self.view()['sequence'], self.view()['next_word']), (2, 5))
        self.error('next', 409, 'request_conflict', lecture_id='other', screen_id='main', request_id='tail')
        self.error('next', 409, 'request_conflict', lecture_id='talk', screen_id='annex', request_id='tail')
        self.assertEqual(self.view('other')['sequence'], 0)
        self.assertEqual(self.view()['sequence'], 2)
        self.assertEqual(card_details(self.display('next-word')), ('谢', 5, 5, 3))
        self.assertEqual(self.call('receipt', request_id='tail')['receipt'], receipt)
        self.assertEqual(card_details(self.view()['card']), ('谢', 5, 5, 3))
        self.call('end', lecture_id='talk')
        archive_id = self.call('close', lecture_id='talk')['archive_id']
        archive = self.call('archive', archive_id=archive_id)
        self.assertEqual([card_details(card) for card in archive['cards']], [
            ('请', 1, 1, 1), ('总站', 2, 4, 2), ('谢', 5, 5, 3),
        ])
        self.assertEqual(self.display('tail'), receipt)
        self.assertEqual(self.next('new-after-close')['status'], 'done')

    def test_restart_replays_even_with_no_next_card(self):
        opened = self.open_session(terms=[])
        self.append(1, ['甲'])
        self.client.discard_next_response('talk', 'first')
        self.client.restart()
        self.assertEqual(self.call('register', lecture_id='talk', title='talk'), opened)
        receipt = self.call('receipt', request_id='first')['receipt']
        self.assertEqual(card_details(receipt), ('甲', 1, 1, 1))
        self.assertEqual(self.display('first'), receipt)
        self.assertEqual(self.next('pending'), {'status': 'waiting', 'receipt': None})
        self.assertEqual(self.view()['sequence'], 1)
        self.assertEqual(self.append(2, ['乙'])['first_word'], 2)
        self.error('view', 404, 'unknown_screen', lecture_id='talk', screen_id='annex')
        self.error('view', 404, 'unknown_lecture', lecture_id='missing', screen_id='main')

    def test_stale_prepared_card_cannot_commit_at_new_position(self):
        self.open_session(terms=[])
        self.append(1, ['甲', '乙'])
        with closing(connect_database(self.database)) as db:
            with transaction(db):
                position = read_position(db, 'talk', 'main')
                issued = issue_at_position(db, read_session(db, 'talk'), position.next_word)
            self.assertIsNotNone(issued.card)
            first = self.display('winner')
            self.assertEqual(card_details(first), ('甲', 1, 1, 1))
            self.assertEqual(commit_display(db, 'talk', 'main', 'winner', position, issued.card).sequence, 1)
            self.assertIsNone(commit_display(db, 'talk', 'main', 'stale', position, issued.card))
        self.assertEqual(self.call('receipt', request_id='stale'), {'receipt': None})
        self.assertEqual(card_details(self.display('stale')), ('乙', 2, 2, 2))
