def init_sessions(db):
    db.execute('CREATE TABLE IF NOT EXISTS sessions (name TEXT PRIMARY KEY NOT NULL)')


def ensure_session(db, session):
    if type(session) is not str or not session.strip():
        raise ValueError('invalid_session')
    db.execute('INSERT INTO sessions(name) VALUES (?) ON CONFLICT(name) DO NOTHING', (session,))


def get_session(db, session):
    if type(session) is not str or not session.strip():
        raise ValueError('invalid_session')
    row = db.execute('SELECT name FROM sessions WHERE name = ?', (session,)).fetchone()
    if row is None:
        raise ValueError('unknown_session')
    return row[0]
