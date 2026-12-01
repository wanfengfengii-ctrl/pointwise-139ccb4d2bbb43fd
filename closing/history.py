import json
from dataclasses import asdict, dataclass

from closing.assemble import ClosingEntry
from reading.cues import ReadingBeat


@dataclass(frozen=True)
class ClosingRecord:
    id: int
    session: str
    entries: tuple[ClosingEntry, ...]

    def view(self):
        return {'closing': f'C{self.id}', 'session': self.session,
                'entries': [entry.view() for entry in self.entries]}


def init_closings(db):
    db.execute('''CREATE TABLE IF NOT EXISTS closings (
        id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(name), entries TEXT NOT NULL
    )''')


def store_closing(db, session, entries):
    row = db.execute('INSERT INTO closings(session, entries) VALUES (?, ?)',
                     (session, json.dumps([asdict(entry) for entry in entries])))
    return ClosingRecord(row.lastrowid, session, entries)


def read_closing(db, closing):
    row = db.execute('SELECT session, entries FROM closings WHERE id = ?', (closing,)).fetchone()
    if row is None:
        raise ValueError('unknown_closing')
    session, encoded = row
    entries = tuple(ClosingEntry(item['receipt'], item['ticket'], item['release'],
                                 ReadingBeat.from_saved(item['content']))
                    for item in json.loads(encoded))
    return ClosingRecord(closing, session, entries)
