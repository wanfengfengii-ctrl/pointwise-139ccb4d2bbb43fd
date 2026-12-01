import json
from pathlib import Path

from edition.catalog import get_current_release, set_current_release
from edition.readback import read_release


SAMPLE_PATH = Path(__file__).resolve().parents[1] / 'samples' / 'workday.json'


def load_sample():
    return json.loads(SAMPLE_PATH.read_text(encoding='utf-8'))


def init_sample_registry(db):
    db.execute('''CREATE TABLE IF NOT EXISTS sample_registry (
        name TEXT PRIMARY KEY, release INTEGER NOT NULL REFERENCES editions(id)
    )''')


def initialize_sample_library(db, build_sample):
    sample = load_sample()
    name = sample['name']
    row = db.execute('SELECT release FROM sample_registry WHERE name = ?', (name,)).fetchone()
    if row is None:
        previous = get_current_release(db)
        release = build_sample(sample)
        db.execute('INSERT INTO sample_registry(name, release) VALUES (?, ?)', (name, release))
        if previous is not None:
            set_current_release(db, previous)
    else:
        (release,) = row
    return {'sample': name, 'edition': read_release(db, release).view(release)}
