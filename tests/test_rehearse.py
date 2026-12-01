from tests.test_workday import HTTPCase


class RehearseTests(HTTPCase):
    def test_read_original_after_reopen(self):
        first, r0 = self.scored_pair()
        original = self.ticket(r0)
        original_receipt = self.report(original, 20)
        updated = self.edit_gap(first)
        self.mark(updated, text='放轻', start_source=20, end_source=20, pass_no=2)
        r1 = self.issue(updated)
        self.reopen()
        self.assertEqual(self.call('read_ticket', ticket=original['ticket']), original)
        self.assertEqual(self.report(original, 20), original_receipt)
        self.assertEqual(self.ticket(r0)['beats'], original['beats'])
        current = self.ticket(r1)
        self.assertEqual(current['release'], r1['release'])
        self.assertEqual(self.cue_table(current),
                         [['A', 1, []], ['B', 1, ['换气']], ['D', 1, []], ['C', 1, ['换气']],
                          ['B', 2, ['放轻']], ['D', 2, []], ['C', 2, []], ['E', 1, []]])
        self.assertEqual(self.report(current, 50)['beat'], self.beat(current, 50)['beat'])
        self.reject('unknown_ticket', 'read_ticket', ticket='T999')

    def test_read_unissued_revision(self):
        first, r0 = self.scored_pair()
        unpublished = self.edit_gap(first)
        session = '待发行排练'
        self.reject('invalid_release_id', 'read_ticket', session=session, release=unpublished['revision'])
        self.reject('unknown_release', 'read_ticket', session=session, release='E999')
        self.reject('unknown_session', 'close', session=session)
        self.reject('unknown_ticket', 'read_ticket', ticket='T1')
        self.assertEqual(self.call('issue_edition', action='current'), r0)
        issued = self.ticket(r0, session)
        self.assertEqual(issued['ticket'], 'T1')
        self.assertEqual(self.call('close', session=session)['entries'], [])

    def test_report_inserted_beat_against_old_ticket(self):
        first, r0 = self.scored_pair()
        old = self.ticket(r0)
        newer = self.ticket(self.issue(self.edit_gap(first)))
        d1 = self.beat(newer, 50)['beat']
        self.assertEqual(self.beat(newer, 50)['cues'], [])
        self.reject('beat_outside_ticket', 'report', session=old['session'], ticket=old['ticket'], beat=d1)
        self.assertEqual(self.call('close', session=old['session'])['entries'], [])
        receipt = self.report(old, 20)
        other = self.ticket(r0, '另一场')
        self.reject('ticket_session_mismatch', 'report', session=other['session'],
                    ticket=old['ticket'], beat=receipt['beat'])
        self.reject('unknown_ticket', 'report', session=old['session'], ticket='T999', beat=receipt['beat'])
        self.assertEqual(self.call('close', session=other['session'])['entries'], [])
        self.assertEqual([entry['beat'] for entry in self.call('close', session=old['session'])['entries']],
                         [receipt['beat']])
