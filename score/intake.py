import json
from dataclasses import asdict, dataclass

from score.repeats import RepeatSection, validate_repeat_sections


@dataclass(frozen=True)
class SourceBeat:
    source: int
    lyric: str

    @classmethod
    def parse(cls, data):
        if type(data) is not dict or data.keys() != {'source', 'lyric'}:
            raise ValueError('invalid_source_beat')
        if type(data['source']) is not int or type(data['lyric']) is not str:
            raise ValueError('invalid_source_beat')
        return cls(**data)


@dataclass(frozen=True)
class OriginalScore:
    id: int
    beats: tuple[SourceBeat, ...]
    repeats: tuple[RepeatSection, ...]

    def view(self):
        return {
            'score': f'S{self.id}',
            'beats': [asdict(beat) for beat in self.beats],
            'repeats': [asdict(section) for section in self.repeats],
        }


def init_score_intake(db):
    db.execute('''CREATE TABLE IF NOT EXISTS original_scores (
        id INTEGER PRIMARY KEY, beats TEXT NOT NULL, repeats TEXT NOT NULL
    )''')


def register_score(db, beats, repeats):
    if type(beats) is not list or not beats or type(repeats) is not list:
        raise ValueError('invalid_original_score')
    original = tuple(SourceBeat.parse(beat) for beat in beats)
    sources = tuple(beat.source for beat in original)
    if len(set(sources)) != len(sources):
        raise ValueError('duplicate_source_beat')

    sections = []
    for repeat in repeats:
        if type(repeat) is not dict or repeat.keys() != {'start', 'end', 'passes'}:
            raise ValueError('invalid_repeat')
        sections.append(RepeatSection(**repeat))
    validate_repeat_sections(sources, sections)
    row = db.execute('INSERT INTO original_scores(beats, repeats) VALUES (?, ?)',
                     (json.dumps(beats), json.dumps(repeats)))
    return OriginalScore(row.lastrowid, original, tuple(sections))


def read_original_score(db, score):
    row = db.execute('SELECT beats, repeats FROM original_scores WHERE id = ?',
                     (score,)).fetchone()
    if row is None:
        raise ValueError('unknown_score')
    beats, repeats = row
    return OriginalScore(score, tuple(SourceBeat(**beat) for beat in json.loads(beats)),
                         tuple(RepeatSection(**section) for section in json.loads(repeats)))
