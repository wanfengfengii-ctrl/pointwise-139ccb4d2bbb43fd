from dataclasses import dataclass

from reading.tickets import find_ticket_beat, load_ticket


@dataclass(frozen=True)
class ActualReceipt:
    id: int
    session: str
    ticket: int
    beat: int

    def view(self):
        return {'receipt': self.id, 'session': self.session,
                'ticket': f'T{self.ticket}', 'beat': self.beat}


def init_actuals(db):
    db.execute('''CREATE TABLE IF NOT EXISTS actuals (
        id INTEGER PRIMARY KEY,
        session TEXT NOT NULL REFERENCES sessions(name),
        ticket INTEGER NOT NULL REFERENCES reading_tickets(id),
        beat INTEGER NOT NULL REFERENCES occurrence_ids(id),
        UNIQUE (ticket, beat)
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS actuals_by_session ON actuals(session, id)')


def report_beat(db, session, ticket_id, beat_id):
    ticket = load_ticket(db, ticket_id)
    if ticket.session != session:
        raise ValueError('ticket_session_mismatch')
    beat = find_ticket_beat(ticket, beat_id)
    db.execute('''INSERT INTO actuals(session, ticket, beat) VALUES (?, ?, ?)
                  ON CONFLICT(ticket, beat) DO NOTHING''', (session, ticket.id, beat.beat))
    row = db.execute('SELECT id, session, ticket, beat FROM actuals WHERE ticket = ? AND beat = ?',
                     (ticket.id, beat.beat)).fetchone()
    return ActualReceipt(*row)


def read_session_actuals(db, session):
    rows = db.execute('SELECT id, session, ticket, beat FROM actuals WHERE session = ? ORDER BY id',
                      (session,))
    return tuple(ActualReceipt(*row) for row in rows)
