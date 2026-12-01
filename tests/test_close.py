from tests.test_workday import HTTPCase


class ClosingTests(HTTPCase):
    def test_close_actual_beats(self):
        first, r0 = self.scored_pair()
        original = self.ticket(r0)
        revised = self.edit_gap(first)
        self.mark(revised, text='收轻', start_source=30, end_source=30)
        r1 = self.issue(revised)
        updated = self.ticket(r1)
        other = self.ticket(r1, '另一场')
        empty = self.ticket(r1, '空场')
        self.report(other, 50)
        c = self.report(original, 30)
        b = self.report(original, 20)
        self.assertLess(c['receipt'], b['receipt'])
        self.assertEqual(self.report(original, 20), b)
        self.reject('beat_outside_ticket', 'report', session=original['session'], ticket=original['ticket'],
                    beat=self.beat(updated, 50)['beat'])
        record = self.call('close', session=original['session'])
        self.assertEqual(record['entries'], [
            {'receipt': c['receipt'], 'release': r0['release'], 'ticket': original['ticket'],
             'beat': c['beat'], 'source': 30, 'pass_no': 1, 'lyric': 'C', 'card': 3, 'cues': ['换气']},
            {'receipt': b['receipt'], 'release': r0['release'], 'ticket': original['ticket'],
             'beat': b['beat'], 'source': 20, 'pass_no': 1, 'lyric': 'B', 'card': 2, 'cues': ['换气']},
        ])
        other_record = self.call('close', session=other['session'])
        self.assertEqual([entry['lyric'] for entry in other_record['entries']], ['D'])
        self.assertEqual(other_record['entries'][0]['cues'], [])
        self.assertEqual(other_record['entries'][0]['release'], r1['release'])
        self.assertEqual(self.call('close', session=empty['session'])['entries'], [])
        self.reject('unknown_session', 'close', session='不存在的场次')
        self.reject('unknown_closing', 'close', closing='C999')

        e = self.report(original, 40)
        # A second ticket is separate evidence even when it reports the same occurrence.
        new_c = self.report(updated, 30)
        newer = self.call('close', session=original['session'])
        self.assertEqual(newer['entries'][:2], record['entries'])
        self.assertEqual([entry['receipt'] for entry in newer['entries'][2:]], [e['receipt'], new_c['receipt']])
        self.assertEqual([entry['cues'] for entry in newer['entries'][2:]], [[], ['换气', '收轻']])
        self.assertEqual([entry['release'] for entry in newer['entries'][2:]], [r0['release'], r1['release']])
        self.reopen()
        self.assertEqual(self.call('close', closing=record['closing']), record)
        self.assertEqual(self.call('close', closing=newer['closing']), newer)
