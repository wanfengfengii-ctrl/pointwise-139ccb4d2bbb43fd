import json
from dataclasses import dataclass

from reading.cues import ReadingBeat


@dataclass(frozen=True)
class ReadingTicket:
    id: int
    session: str
    release: int
    beats: tuple[ReadingBeat, ...]

    def view(self):
        return {
            'ticket': f'T{self.id}', 'session': self.session, 'release': f'E{self.release}',
            'beats': [beat.view() for beat in self.beats],
        }


def init_tickets(db):
    db.execute('''CREATE TABLE IF NOT EXISTS reading_tickets (
        id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(name),
        release INTEGER NOT NULL REFERENCES editions(id), beats TEXT NOT NULL
    )''')


def store_ticket(db, session, release, beats):
    encoded = json.dumps([beat.view() for beat in beats])
    row = db.execute('INSERT INTO reading_tickets(session, release, beats) VALUES (?, ?, ?)',
                     (session, release, encoded))
    return ReadingTicket(row.lastrowid, session, release, beats)


def load_ticket(db, ticket):
    row = db.execute('SELECT session, release, beats FROM reading_tickets WHERE id = ?',
                     (ticket,)).fetchone()
    if row is None:
        raise ValueError('unknown_ticket')
    session, release, beats = row
    return ReadingTicket(ticket, session, release,
                         tuple(ReadingBeat.from_saved(beat) for beat in json.loads(beats)))


def find_ticket_beat(ticket, beat_id):
    if type(beat_id) is int:
        for beat in ticket.beats:
            if beat.beat == beat_id:
                return beat
    raise ValueError('beat_outside_ticket')
