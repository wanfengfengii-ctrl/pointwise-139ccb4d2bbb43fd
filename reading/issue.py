from edition.readback import read_release
from reading.cues import render_reading_beats
from reading.sessions import ensure_session
from reading.tickets import load_ticket, store_ticket


def read_ticket(db, ticket):
    return load_ticket(db, ticket)


def issue_ticket(db, session, release):
    edition = read_release(db, release)
    beats = render_reading_beats(edition)
    ensure_session(db, session)
    return store_ticket(db, session, release, beats)
