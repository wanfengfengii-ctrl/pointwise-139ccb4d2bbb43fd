import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError

from edition.sample_library import load_sample
from reading.service import RehearsalApplication, post_json, running_server


class HTTPCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory(prefix='choir-tests-'))
        self.database = Path(directory) / 'rehearsal.sqlite3'
        self.server = self.enterContext(ExitStack())
        self.sample = load_sample()
        self.reopen()

    def reopen(self):
        self.server.close()
        self.base = self.server.enter_context(running_server(RehearsalApplication(self.database)))

    def call(self, route, **data):
        return post_json(self.base, route, data)

    def reject(self, error, route, **data):
        with self.assertRaises(HTTPError) as raised:
            self.call(route, **data)
        with raised.exception as response:
            self.assertEqual(response.code, 400)
            self.assertEqual(json.load(response), {'error': error})

    def register(self):
        return self.call('edit', action='register', beats=self.sample['beats'], repeats=self.sample['repeats'])

    def split(self, draft):
        for split in self.sample['splits']:
            draft = self.call('edit', action='split', revision=draft['revision'], **split)
        return draft

    def mark(self, draft, text='换气', start_source=20, end_source=30, pass_no=1):
        start = self.beat(draft, start_source, pass_no)['beat']
        end = self.beat(draft, end_source, pass_no)['beat']
        return self.call('mark', action='mark', revision=draft['revision'], start=start, end=end, text=text)

    def edit_gap(self, draft):
        merged = self.call('edit', action='merge', revision=draft['revision'], card=self.sample['merge_card'])
        return self.call('edit', action='insert', revision=merged['revision'], **self.sample['insertion'])

    def issue(self, draft):
        return self.call('issue_edition', action='issue', revision=draft['revision'])

    def ticket(self, release, session='周三晚排'):
        return self.call('read_ticket', session=session, release=release['release'])

    def report(self, ticket, source, pass_no=1):
        return self.call('report', session=ticket['session'], ticket=ticket['ticket'],
                         beat=self.beat(ticket, source, pass_no)['beat'])

    def scored_pair(self):
        draft = self.split(self.register())
        self.mark(draft)
        return draft, self.issue(draft)

    @staticmethod
    def beat(sheet, source, pass_no=1):
        return next(beat for beat in sheet['beats'] if (beat['source'], beat['pass_no']) == (source, pass_no))

    @staticmethod
    def order(sheet):
        return [(beat['source'], beat['pass_no'], beat['lyric']) for beat in sheet['beats']]

    @staticmethod
    def cue_table(ticket):
        return [[beat['lyric'], beat['pass_no'], beat['cues']] for beat in ticket['beats']]


class WorkdayTests(HTTPCase):
    def test_workday_with_sample_reinitialize(self):
        first, r0 = self.scored_pair()
        original = self.ticket(r0)
        revised = self.edit_gap(first)
        r1 = self.issue(revised)
        current = self.ticket(r1)
        expected = [['A', 1, []], ['B', 1, ['换气']], ['D', 1, []], ['C', 1, ['换气']],
                    ['B', 2, []], ['D', 2, []], ['C', 2, []], ['E', 1, []]]
        self.assertEqual(self.cue_table(current), expected, '逐拍领读与校样覆盖不一致')
        b1 = self.beat(revised, 20)['beat']
        c1 = self.beat(revised, 30)['beat']
        self.assertEqual(revised['proof']['cues'], [{'order': 1, 'text': '换气', 'segments': [[b1], [c1]]}])
        self.assertEqual(r1['cues'], [{'order': 1, 'text': '换气', 'beats': [b1, c1]}])

        self.reopen()
        self.assertEqual(self.call('read_ticket', ticket=original['ticket']), original)
        b_receipt = self.report(original, 20)
        c_receipt = self.report(original, 30)
        self.assertEqual(self.report(original, 20), b_receipt)
        self.reject('beat_outside_ticket', 'report', session=original['session'], ticket=original['ticket'],
                    beat=self.beat(current, 50)['beat'])
        record = self.call('close', session=original['session'])
        actual = [[entry['lyric'], entry['cues'], entry['release'], entry['ticket'], entry['receipt']]
                  for entry in record['entries']]
        expected_entries = [['B', ['换气'], r0['release'], original['ticket'], b_receipt['receipt']],
                            ['C', ['换气'], r0['release'], original['ticket'], c_receipt['receipt']]]
        self.assertEqual(actual, expected_entries)

        sample = self.call('samples')
        self.assertNotIn(sample['edition']['release'], (r0['release'], r1['release']))
        self.assertEqual(self.order(sample['edition']), [(10, 1, 'A'), (20, 1, 'B'), (30, 1, 'C'),
                                                         (20, 2, 'B'), (30, 2, 'C'), (40, 1, 'E')])
        self.assertEqual([cue['text'] for cue in sample['edition']['cues']], ['换气'])
        self.assertEqual(self.call('issue_edition', action='current'), r1)
        self.reopen()
        self.assertEqual(self.call('samples'), sample)
        self.assertEqual(self.call('issue_edition', action='current'), r1)
        self.assertEqual(self.call('issue_edition', action='read', release=r0['release']), r0)
        self.assertEqual(self.call('read_ticket', ticket=original['ticket']), original)
        self.assertEqual(self.report(original, 20), b_receipt)
        self.assertEqual(self.report(original, 30), c_receipt)
        self.assertEqual(self.call('close', closing=record['closing']), record)
        self.assertEqual(self.cue_table(self.ticket(r1)), expected)
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'gap_coverage',
            'input': {'beats': self.sample['beats'], 'repeats': self.sample['repeats'],
                      'selection': self.sample['cue'], 'insertion': self.sample['insertion']},
            'expected': expected, 'actual': self.cue_table(current),
            'downstream_expected': expected_entries, 'downstream_actual': actual,
            'code_paths': ['score/repeats.py', 'notes/proof.py', 'edition/manifest.py',
                           'reading/cues.py', 'closing/coverage.py'],
            'oracle': '手算两遍 B、D、C；只有第一遍原选 B、C 显示换气，结课只列原票的两个有效回执。',
        }, ensure_ascii=False))
