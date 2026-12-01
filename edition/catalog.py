def init_catalog(db):
    db.execute('''CREATE TABLE IF NOT EXISTS editions (
        id INTEGER PRIMARY KEY, manifest TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS current_edition (
        slot INTEGER PRIMARY KEY CHECK (slot = 1), release INTEGER NOT NULL REFERENCES editions(id)
    )''')


def insert_release(db, manifest):
    return db.execute('INSERT INTO editions(manifest) VALUES (?)', (manifest,)).lastrowid


def get_release_record(db, release):
    row = db.execute('SELECT manifest FROM editions WHERE id = ?', (release,)).fetchone()
    if row is None:
        raise ValueError('unknown_release')
    return row[0]


def get_current_release(db):
    row = db.execute('SELECT release FROM current_edition WHERE slot = 1').fetchone()
    return None if row is None else row[0]


def set_current_release(db, release):
    db.execute('''INSERT INTO current_edition(slot, release) VALUES (1, ?)
                  ON CONFLICT(slot) DO UPDATE SET release = excluded.release''', (release,))
