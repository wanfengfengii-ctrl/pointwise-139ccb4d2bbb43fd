import json
from dataclasses import asdict, dataclass

from score.cards import ScoreCard, insert_beat, merge_cards, split_card, validate_cards
from score.intake import SourceBeat, read_original_score
from score.occurrences import PerformanceBeat, materialize_occurrences
from score.repeats import validate_repeat_sections


@dataclass(frozen=True)
class ScoreRevision:
    id: int
    score: int
    parent: int | None
    beats: tuple[SourceBeat, ...]
    cards: tuple[ScoreCard, ...]
    performance: tuple[PerformanceBeat, ...]

    def view(self):
        return {
            'revision': f'R{self.id}',
            'score': f'S{self.score}',
            'parent': None if self.parent is None else f'R{self.parent}',
            'cards': [{'card': index, 'sources': list(card.sources)}
                      for index, card in enumerate(self.cards, 1)],
            'beats': [beat.view() for beat in self.performance],
        }


def init_revisions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS score_revisions (
        id INTEGER PRIMARY KEY,
        score INTEGER NOT NULL REFERENCES original_scores(id),
        parent INTEGER REFERENCES score_revisions(id),
        beats TEXT NOT NULL, cards TEXT NOT NULL, performance TEXT
    )''')


def _save_revision(db, original, parent, beats, cards):
    sources = tuple(beat.source for beat in beats)
    validate_cards(cards, sources)
    validate_repeat_sections(sources, original.repeats)
    parent_id = None if parent is None else parent.id
    inserted = db.execute('''INSERT INTO score_revisions(score, parent, beats, cards)
                             VALUES (?, ?, ?, ?)''', (
        original.id, parent_id, json.dumps([asdict(beat) for beat in beats]),
        json.dumps([card.sources for card in cards]),
    ))
    revision = inserted.lastrowid
    origins = {} if parent is None else {beat.source: beat.introduced_in for beat in parent.performance}
    for source in sources:
        origins.setdefault(source, revision)
    performance = materialize_occurrences(db, beats, original.repeats, cards, origins)
    db.execute('UPDATE score_revisions SET performance = ? WHERE id = ?',
               (json.dumps([asdict(beat) for beat in performance]), revision))
    return ScoreRevision(revision, original.id, parent_id, beats, cards, performance)


def create_revision(db, original):
    cards = (ScoreCard(tuple(beat.source for beat in original.beats)),)
    return _save_revision(db, original, None, original.beats, cards)


def read_revision(db, revision):
    row = db.execute('''SELECT score, parent, beats, cards, performance
                        FROM score_revisions WHERE id = ?''', (revision,)).fetchone()
    if row is None:
        raise ValueError('unknown_revision')
    score, parent, beats, cards, performance = row
    return ScoreRevision(revision, score, parent,
                         tuple(SourceBeat(**beat) for beat in json.loads(beats)),
                         tuple(ScoreCard(tuple(card)) for card in json.loads(cards)),
                         tuple(PerformanceBeat(**beat) for beat in json.loads(performance)))


def edit_revision(db, parent, action, *, card=None, after=None, beat=None):
    original = read_original_score(db, parent.score)
    beats = parent.beats
    if action == 'split':
        cards = split_card(parent.cards, card, after)
    elif action == 'merge':
        cards = merge_cards(parent.cards, card)
    elif action == 'insert':
        added = SourceBeat.parse(beat)
        cards = insert_beat(parent.cards, after, added.source)
        by_source = {item.source: item for item in beats}
        by_source[added.source] = added
        beats = tuple(by_source[source] for group in cards for source in group.sources)
    else:
        raise ValueError('invalid_edit_action')
    return _save_revision(db, original, parent, beats, cards)
