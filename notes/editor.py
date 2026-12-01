import json

from notes.selection import CueSelection, select_occurrences


def init_cues(db):
    db.execute('''CREATE TABLE IF NOT EXISTS cues (
        revision INTEGER NOT NULL REFERENCES score_revisions(id),
        ordinal INTEGER NOT NULL, text TEXT NOT NULL, members TEXT NOT NULL,
        PRIMARY KEY (revision, ordinal)
    )''')


def store_cue_selections(db, revision, selections):
    db.executemany('INSERT INTO cues(revision, ordinal, text, members) VALUES (?, ?, ?, ?)',
                   ((revision, cue.order, cue.text, json.dumps(cue.members)) for cue in selections))


def mark_cue(db, revision, start, end, text):
    if type(text) is not str:
        raise ValueError('invalid_cue_text')
    members = select_occurrences(revision.performance, start, end)
    (order,) = db.execute('SELECT COALESCE(MAX(ordinal), 0) + 1 FROM cues WHERE revision = ?',
                         (revision.id,)).fetchone()
    selection = CueSelection(order, text, members)
    store_cue_selections(db, revision.id, (selection,))
    return selection


def read_cues(db, revision):
    rows = db.execute('SELECT ordinal, text, members FROM cues WHERE revision = ? ORDER BY ordinal',
                      (revision,))
    return tuple(CueSelection(order, text, tuple(json.loads(members))) for order, text, members in rows)
