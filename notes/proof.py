import json
from dataclasses import asdict, dataclass

from notes.editor import read_cues
from score.occurrences import index_occurrences


@dataclass(frozen=True)
class ProofCue:
    order: int
    text: str
    segments: tuple[tuple[int, ...], ...]

    def view(self):
        return {'order': self.order, 'text': self.text,
                'segments': [list(segment) for segment in self.segments]}


@dataclass(frozen=True)
class CueProof:
    revision: int
    cues: tuple[ProofCue, ...]

    def view(self):
        return {'revision': f'R{self.revision}', 'cues': [cue.view() for cue in self.cues]}


def init_proofs(db):
    db.execute('''CREATE TABLE IF NOT EXISTS cue_proofs (
        revision INTEGER PRIMARY KEY REFERENCES score_revisions(id), cues TEXT NOT NULL
    )''')


def _segments(members, positions):
    segments = []
    previous = None
    for beat in sorted(members, key=positions.__getitem__):
        position = positions[beat]
        if previous is None or position != previous + 1:
            segments.append([])
        segments[-1].append(beat)
        previous = position
    return tuple(tuple(segment) for segment in segments)


def refresh_proof(db, revision):
    positions = index_occurrences(revision.performance)
    proof = CueProof(revision.id, tuple(
        ProofCue(cue.order, cue.text, _segments(cue.members, positions))
        for cue in read_cues(db, revision.id)
    ))
    db.execute('''INSERT INTO cue_proofs(revision, cues) VALUES (?, ?)
                  ON CONFLICT(revision) DO UPDATE SET cues = excluded.cues''',
               (revision.id, json.dumps([asdict(cue) for cue in proof.cues])))
    return proof


def read_proof(db, revision):
    row = db.execute('SELECT cues FROM cue_proofs WHERE revision = ?', (revision,)).fetchone()
    if row is None:
        raise ValueError('unknown_proof')
    return CueProof(revision, tuple(
        ProofCue(cue['order'], cue['text'], tuple(tuple(segment) for segment in cue['segments']))
        for cue in json.loads(row[0])
    ))
