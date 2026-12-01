from dataclasses import asdict, dataclass

from score.repeats import expand_repeats


@dataclass(frozen=True)
class PerformanceBeat:
    beat: int
    source: int
    pass_no: int
    lyric: str
    card: int
    introduced_in: int

    def view(self):
        result = asdict(self)
        del result['introduced_in']
        return result


def init_occurrences(db):
    db.execute('''CREATE TABLE IF NOT EXISTS occurrence_ids (
        id INTEGER PRIMARY KEY,
        introduced_in INTEGER NOT NULL REFERENCES score_revisions(id),
        source TEXT NOT NULL,
        pass_no INTEGER NOT NULL,
        UNIQUE (introduced_in, source, pass_no)
    )''')


def materialize_occurrences(db, beats, sections, cards, origins):
    card_by_source = {source: index for index, card in enumerate(cards, 1)
                      for source in card.sources}
    lyrics = {beat.source: beat.lyric for beat in beats}
    performance = []
    for source, pass_no in expand_repeats(tuple(lyrics), sections):
        key = (origins[source], str(source), pass_no)
        db.execute('''INSERT INTO occurrence_ids(introduced_in, source, pass_no)
                      VALUES (?, ?, ?) ON CONFLICT(introduced_in, source, pass_no) DO NOTHING''', key)
        (beat_id,) = db.execute('''SELECT id FROM occurrence_ids
                                   WHERE introduced_in = ? AND source = ? AND pass_no = ?''',
                                key).fetchone()
        performance.append(PerformanceBeat(beat_id, source, pass_no, lyrics[source],
                                           card_by_source[source], origins[source]))
    return tuple(performance)


def index_occurrences(performance):
    return {beat.beat: index for index, beat in enumerate(performance)}
