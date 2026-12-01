from collections import defaultdict
from dataclasses import asdict, dataclass

from edition.manifest import FrozenEdition


@dataclass(frozen=True)
class ReadingBeat:
    beat: int
    source: int
    pass_no: int
    lyric: str
    card: int
    cues: tuple[str, ...]

    def view(self):
        result = asdict(self)
        result['cues'] = list(self.cues)
        return result

    @classmethod
    def from_saved(cls, data):
        return cls(**(data | {'cues': tuple(data['cues'])}))


def render_reading_beats(edition: FrozenEdition):
    cues_by_beat = defaultdict(list)
    for cue in edition.cues:
        for beat in cue.beats:
            cues_by_beat[beat].append(cue.text)
    return tuple(ReadingBeat(beat.beat, beat.source, beat.pass_no, beat.lyric, beat.card,
                             tuple(cues_by_beat.get(beat.beat, ())))
                 for beat in edition.beats)
