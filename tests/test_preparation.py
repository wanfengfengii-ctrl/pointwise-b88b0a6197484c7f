from tests.support import LectureTest, TERMS, card_details


class PreparationTest(LectureTest):
    def test_complete_preview_uses_longest_independent_of_row_order(self):
        session = self.call('register', lecture_id='talk', title='讲座')
        self.assertEqual(session, {
            'lecture_id': 'talk', 'title': '讲座', 'status': 'draft',
            'frozen_id': None, 'archive_id': None,
        })
        expected = {'cards': [
            {'text': '请', 'first_word': 1, 'last_word': 1},
            {'text': '总站', 'first_word': 2, 'last_word': 4},
        ]}
        for terms in (TERMS, list(reversed(TERMS))):
            with self.subTest(terms=terms):
                draft = self.call('draft', lecture_id='talk', terms=terms)
                actual = self.call('preview', draft_id=draft['draft_id'], words=['请', '东', '岸', '站'])
                self.assertEqual(actual, expected)
        self.assertEqual(self.view(), {
            'lecture_id': 'talk', 'screen_id': 'main', 'sequence': 0, 'next_word': 1, 'card': None,
        })

    def test_preview_preserves_literals_and_validates_words(self):
        self.call('register', lecture_id='talk', title='原词校样')
        draft = self.call('draft', lecture_id='talk', terms=[
            {'words': [' A', 'B'], 'text': '保留 '},
            {'words': ['a'], 'text': '小写'},
        ])['draft_id']
        self.assertEqual(self.call('preview', draft_id=draft, words=[]), {'cards': []})
        actual = self.call('preview', draft_id=draft, words=[' A', 'B', 'A', 'a', ' '])
        self.assertEqual(actual['cards'], [
            {'text': '保留 ', 'first_word': 1, 'last_word': 2},
            {'text': 'A', 'first_word': 3, 'last_word': 3},
            {'text': '小写', 'first_word': 4, 'last_word': 4},
            {'text': ' ', 'first_word': 5, 'last_word': 5},
        ])
        self.error('preview', 404, 'unknown_draft', draft_id=draft + 1, words=[])
        for words in (None, 'A', [None], [''], [3]):
            with self.subTest(words=words):
                self.error('preview', 400, 'invalid_input', draft_id=draft, words=words)

    def test_rejected_draft_keeps_existing_proof(self):
        self.call('register', lecture_id='talk', title='词表校样')
        draft = self.call('draft', lecture_id='talk', terms=TERMS)['draft_id']
        words = ['东', '岸']
        self.error('draft', 400, 'duplicate_term', lecture_id='talk', terms=[
            {'words': words, 'text': '第一份'}, {'words': words, 'text': '后一份'},
        ])
        for term in ({'words': [], 'text': '空键'}, {'words': [''], 'text': '空词'},
                     {'words': ['东'], 'text': ''}):
            self.error('draft', 400, 'invalid_input', lecture_id='talk', terms=[term])
        self.assertEqual(self.call('preview', draft_id=draft, words=words), {
            'cards': [{'text': '河边', 'first_word': 1, 'last_word': 2}],
        })
        self.error('preview', 404, 'unknown_draft', draft_id=draft + 1, words=words)

    def test_open_freezes_explicit_same_lecture_draft(self):
        self.call('register', lecture_id='talk', title='所选校样')
        self.error('register', 409, 'registration_conflict', lecture_id='talk', title='其他讲座')
        first = self.call('draft', lecture_id='talk', terms=[{'words': ['岸'], 'text': '初校'}])
        second = self.call('draft', lecture_id='talk', terms=[{'words': ['岸'], 'text': '再校'}])
        self.call('register', lecture_id='other', title='外场')
        foreign = self.call('draft', lecture_id='other', terms=TERMS)
        self.error('open', 409, 'wrong_draft_lecture', lecture_id='talk', draft_id=foreign['draft_id'])
        self.assertEqual(self.call('register', lecture_id='talk', title='所选校样')['status'], 'draft')
        session = self.call('open', lecture_id='talk', draft_id=first['draft_id'])
        self.assertEqual(session['status'], 'open')
        self.assertGreater(session['frozen_id'], 0)
        self.assertEqual(self.call('open', lecture_id='talk', draft_id=first['draft_id']), session)
        self.error('open', 409, 'open_conflict', lecture_id='talk', draft_id=second['draft_id'])
        self.error('draft', 409, 'draft_locked', lecture_id='talk', terms=TERMS)
        self.assertEqual(self.call('preview', draft_id=second['draft_id'], words=['岸']), {
            'cards': [{'text': '再校', 'first_word': 1, 'last_word': 1}],
        })
        self.append(1, ['岸'])
        self.assertEqual(card_details(self.display('frozen')), ('初校', 1, 1, 1))
