import json
from dataclasses import asdict, dataclass

from score.occurrences import PerformanceBeat


@dataclass(frozen=True)
class EditionCue:
    order: int
    text: str
    beats: tuple[int, ...]


@dataclass(frozen=True)
class FrozenEdition:
    revision: int
    beats: tuple[PerformanceBeat, ...]
    cues: tuple[EditionCue, ...]

    def encode(self):
        return json.dumps(asdict(self))

    def view(self, release):
        return {
            'release': f'E{release}',
            'revision': f'R{self.revision}',
            'beats': [beat.view() for beat in self.beats],
            'cues': [{'order': cue.order, 'text': cue.text, 'beats': list(cue.beats)}
                     for cue in self.cues],
        }


def freeze_manifest(revision, proof):
    if revision.id != proof.revision:
        raise ValueError('proof_revision_mismatch')
    return FrozenEdition(revision.id, revision.performance, tuple(
        EditionCue(cue.order, cue.text, tuple(beat for segment in cue.segments for beat in segment))
        for cue in proof.cues
    ))


def decode_manifest(encoded):
    data = json.loads(encoded)
    return FrozenEdition(data['revision'],
                         tuple(PerformanceBeat(**beat) for beat in data['beats']),
                         tuple(EditionCue(cue['order'], cue['text'], tuple(cue['beats']))
                               for cue in data['cues']))
