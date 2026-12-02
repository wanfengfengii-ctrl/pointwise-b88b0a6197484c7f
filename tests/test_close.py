from contextlib import closing

from lecture.storage import connect_database
from tests.support import LectureTest, card_details


class CloseTest(LectureTest):
    def test_open_and_incomplete_close_reject_then_seal_with_origins(self):
        self.open_session()
        self.append(1, ['请', '东', '岸'])
        self.assertEqual(card_details(self.display('first')), ('请', 1, 1, 1))
        self.error('close', 409, 'input_open', lecture_id='talk')
        self.append(2, ['站'])
        end = self.call('end', lecture_id='talk')
        self.assertEqual(end, {'lecture_id': 'talk', 'final_word': 4})
        self.error('append', 409, 'input_ended', lecture_id='talk', chunk_no=3, words=['末'])
        self.assertEqual(self.call('end', lecture_id='talk'), end)
        self.error('close', 409, 'display_incomplete', lecture_id='talk')
        still_open = self.call('register', lecture_id='talk', title='talk')
        self.assertEqual((still_open['status'], still_open['archive_id']), ('open', None))
        self.error('archive', 404, 'unknown_archive', archive_id=1)
        self.assertEqual(card_details(self.display('cross')), ('总站', 2, 4, 2))
        self.assertEqual(self.next('finished')['status'], 'done')
        closed = self.call('close', lecture_id='talk')
        self.assertEqual(closed['status'], 'closed')
        self.assertEqual(closed['frozen_id'], still_open['frozen_id'])
        archive_id = closed['archive_id']
        expected_cards = [
            {'sequence': 1, 'text': '请', 'first_word': 1, 'last_word': 1, 'origins': [
                {'chunk_no': 1, 'first_in_chunk': 1, 'last_in_chunk': 1,
                 'first_word': 1, 'last_word': 1, 'words': ['请']},
            ]},
            {'sequence': 2, 'text': '总站', 'first_word': 2, 'last_word': 4, 'origins': [
                {'chunk_no': 1, 'first_in_chunk': 2, 'last_in_chunk': 3,
                 'first_word': 2, 'last_word': 3, 'words': ['东', '岸']},
                {'chunk_no': 2, 'first_in_chunk': 1, 'last_in_chunk': 1,
                 'first_word': 4, 'last_word': 4, 'words': ['站']},
            ]},
        ]
        self.assertEqual(self.call('archive', archive_id=archive_id), {
            'archive_id': archive_id, 'lecture_id': 'talk', 'screen_id': 'main',
            'final_word': 4, 'cards': expected_cards,
        })
        self.assertEqual(self.call('close', lecture_id='talk'), closed)

    def test_missing_source_word_does_not_seal(self):
        self.open_session()
        self.append(1, ['东', '岸'])
        self.append(2, ['站'])
        self.call('end', lecture_id='talk')
        self.assertEqual(card_details(self.display('show')), ('总站', 1, 3, 1))
        with closing(connect_database(self.database)) as db:
            db.execute('DELETE FROM transcript_words WHERE lecture_id = ? AND word_no = ?', ('talk', 3))
        self.error('close', 409, 'transcript_gap', lecture_id='talk')
        self.assertIsNone(self.call('register', lecture_id='talk', title='talk')['archive_id'])
        self.error('archive', 404, 'unknown_archive', archive_id=1)
        self.assertEqual(card_details(self.view()['card']), ('总站', 1, 3, 1))
        with closing(connect_database(self.database)) as db:
            db.execute('''
                INSERT INTO transcript_words(lecture_id, word_no, chunk_no, word) VALUES (?, ?, ?, ?)
            ''', ('talk', 3, 2, '站'))
        archive_id = self.call('close', lecture_id='talk')['archive_id']
        card = self.call('archive', archive_id=archive_id)['cards'][0]
        self.assertEqual([part['words'] for part in card['origins']], [['东', '岸'], ['站']])

    def test_empty_archive_remains_available_by_its_own_number(self):
        self.call('register', lecture_id='empty', title='空讲座')
        self.error('end', 409, 'lecture_not_open', lecture_id='empty')
        self.error('close', 409, 'lecture_not_open', lecture_id='empty')
        draft = self.call('draft', lecture_id='empty', terms=[])
        self.call('open', lecture_id='empty', draft_id=draft['draft_id'])
        self.assertEqual(self.view('empty')['next_word'], 1)
        self.assertEqual(self.next('empty-first', 'empty')['status'], 'waiting')
        self.assertEqual(self.call('end', lecture_id='empty'), {'lecture_id': 'empty', 'final_word': 0})
        self.assertEqual(self.next('empty-first', 'empty'), {'status': 'done', 'receipt': None})
        first_id = self.call('close', lecture_id='empty')['archive_id']
        empty = {'archive_id': first_id, 'lecture_id': 'empty', 'screen_id': 'main', 'final_word': 0, 'cards': []}
        self.assertEqual(self.call('archive', archive_id=first_id), empty)
        self.open_session(terms=[])
        self.append(1, ['朗读'])
        self.call('end', lecture_id='talk')
        self.display('later')
        second_id = self.call('close', lecture_id='talk')['archive_id']
        self.assertNotEqual(first_id, second_id)
        self.client.restart()
        self.assertEqual(self.call('archive', archive_id=first_id), empty)
        second = self.call('archive', archive_id=second_id)
        self.assertEqual((second['lecture_id'], second['final_word']), ('talk', 1))
        self.assertEqual(card_details(second['cards'][0]), ('朗读', 1, 1, 1))
        self.error('archive', 404, 'unknown_archive', archive_id=max(first_id, second_id) + 1)
