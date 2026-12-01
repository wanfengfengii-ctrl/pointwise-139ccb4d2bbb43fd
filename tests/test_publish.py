from tests.test_workday import HTTPCase


class PublishTests(HTTPCase):
    def test_repeat_release(self):
        root = self.register()
        split = self.split(root)
        self.assertEqual(split['cards'], [{'card': 1, 'sources': [10]}, {'card': 2, 'sources': [20]},
                                          {'card': 3, 'sources': [30]}, {'card': 4, 'sources': [40]}])
        merged = self.call('edit', action='merge', revision=split['revision'], card=2)
        self.assertEqual(merged['cards'][1], {'card': 2, 'sources': [20, 30]})
        self.assertEqual([beat['beat'] for beat in merged['beats']], [beat['beat'] for beat in root['beats']])
        original = self.call('edit', action='original', score=root['score'])
        self.assertEqual(original['beats'], self.sample['beats'])
        self.assertEqual(original['repeats'], self.sample['repeats'])
        self.assertEqual(self.call('edit', action='read', revision=root['revision']), root)

        r0 = self.issue(merged)
        expected = [(10, 1, 'A'), (20, 1, 'B'), (30, 1, 'C'), (20, 2, 'B'), (30, 2, 'C'), (40, 1, 'E')]
        self.assertEqual(self.order(r0), expected)
        self.assertEqual(len({beat['beat'] for beat in r0['beats']}), 6)
        self.assertNotEqual(self.beat(r0, 30, 1)['beat'], self.beat(r0, 30, 2)['beat'])
        later = self.call('edit', action='insert', revision=merged['revision'], **self.sample['insertion'])
        r1 = self.issue(later)
        self.reopen()
        self.assertEqual(self.call('issue_edition', action='current'), r1)
        self.assertEqual(self.call('issue_edition', action='read', release=r0['release']), r0)
        self.assertEqual(self.ticket(r0)['beats'][2]['lyric'], 'C')
        self.assertEqual(self.order(r1), [(10, 1, 'A'), (20, 1, 'B'), (50, 1, 'D'), (30, 1, 'C'),
                                         (20, 2, 'B'), (50, 2, 'D'), (30, 2, 'C'), (40, 1, 'E')])

    def test_insert_between_selected_beats(self):
        first, r0 = self.scored_pair()
        revised = self.edit_gap(first)
        b1, c1 = (self.beat(first, source)['beat'] for source in (20, 30))
        d1 = self.beat(revised, 50)['beat']
        self.assertEqual(revised['cards'][1], {'card': 2, 'sources': [20, 50, 30]})
        self.assertEqual(revised['proof'], self.call('mark', action='proof', revision=revised['revision']))
        self.assertEqual(revised['proof']['cues'], [{'order': 1, 'text': '换气', 'segments': [[b1], [c1]]}])
        self.assertNotIn(d1, {beat['beat'] for beat in first['beats']})
        self.assertEqual(self.beat(revised, 20)['beat'], b1)
        self.assertEqual(self.beat(revised, 30)['beat'], c1)
        self.assertEqual(self.call('mark', action='proof', revision=first['revision'])['cues'][0]['segments'],
                         [[b1, c1]])
        r1 = self.issue(revised)
        self.reopen()
        frozen = self.call('issue_edition', action='read', release=r1['release'])
        self.assertEqual(frozen, r1)
        self.assertEqual(frozen['cues'], [{'order': 1, 'text': '换气', 'beats': [b1, c1]}])
        self.assertEqual(self.cue_table(self.ticket(frozen)),
                         [['A', 1, []], ['B', 1, ['换气']], ['D', 1, []], ['C', 1, ['换气']],
                          ['B', 2, []], ['D', 2, []], ['C', 2, []], ['E', 1, []]])

        proof = self.mark(revised, text='', start_source=20, end_source=20)
        self.assertEqual(proof['cues'][1], {'order': 2, 'text': '', 'segments': [[b1]]})
        latest = self.ticket(self.issue(revised))
        self.assertEqual(self.beat(latest, 20)['cues'], ['换气', ''])
        self.assertEqual(self.beat(latest, 20, 2)['cues'], [])
        self.assertEqual(self.call('issue_edition', action='read', release=r1['release']), r1)
        self.assertEqual(self.call('issue_edition', action='read', release=r0['release']), r0)

        independent = self.edit_gap(self.split(self.register()))
        self.mark(independent)
        opposite = self.ticket(self.issue(independent))
        self.assertEqual(self.beat(opposite, 50, 1)['cues'], ['换气'])
        self.assertEqual(self.beat(opposite, 50, 2)['cues'], [])

    def test_invalid_repeat(self):
        first, release = self.scored_pair()
        for code, repeats in (
            ('unknown_repeat_boundary', [{'start': 20, 'end': 99, 'passes': 2}]),
            ('invalid_repeat', [{'start': 30, 'end': 20, 'passes': 2}]),
            ('invalid_repeat', [{'start': 20, 'end': 30, 'passes': True}]),
            ('overlapping_repeats', [{'start': 10, 'end': 20, 'passes': 2},
                                    {'start': 20, 'end': 30, 'passes': 2}]),
        ):
            with self.subTest(code=code, repeats=repeats):
                self.reject(code, 'edit', action='register', beats=self.sample['beats'], repeats=repeats)
        self.reject('duplicate_source_beat', 'edit', action='register',
                    beats=[self.sample['beats'][0], self.sample['beats'][0]])
        proof_before = self.call('edit', action='read', revision=first['revision'])
        self.reject('invalid_split_position', 'edit', action='split', revision=first['revision'], card=2, after=20)
        self.reject('no_adjacent_card', 'edit', action='merge', revision=first['revision'], card=4)
        self.reject('duplicate_source_beat', 'edit', action='insert', revision=first['revision'],
                    after=20, beat={'source': 30, 'lyric': '重复'})
        self.reject('unknown_revision', 'issue_edition', action='issue', revision='R999')
        self.assertEqual(self.call('edit', action='read', revision=first['revision']), proof_before)
        self.assertEqual(self.call('issue_edition', action='current'), release)
        self.assertEqual(self.call('issue_edition', action='read', release=release['release']), release)

    def test_unknown_beat(self):
        draft = self.split(self.register())
        saved = self.mark(draft, start_source=20, end_source=20)
        b1 = self.beat(draft, 20)['beat']
        c1 = self.beat(draft, 30)['beat']
        self.reject('unknown_selection_beat', 'mark', action='mark', revision=draft['revision'],
                    start=b1, end=999, text='不得保留')
        self.reject('reversed_selection', 'mark', action='mark', revision=draft['revision'],
                    start=c1, end=b1, text='反向')
        self.assertEqual(self.call('mark', action='proof', revision=draft['revision']), saved)
        release = self.issue(draft)
        self.assertEqual(release['cues'], [{'order': 1, 'text': '换气', 'beats': [b1]}])
        self.assertEqual(self.beat(self.ticket(release), 30)['cues'], [])
