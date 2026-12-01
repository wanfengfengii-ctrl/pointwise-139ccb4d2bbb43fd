from dataclasses import dataclass

from score.occurrences import index_occurrences


@dataclass(frozen=True)
class CueSelection:
    order: int
    text: str
    members: tuple[int, ...]


def select_occurrences(performance, start, end):
    positions = index_occurrences(performance)
    if (type(start) is not int or type(end) is not int
            or start not in positions or end not in positions):
        raise ValueError('unknown_selection_beat')
    first = positions[start]
    last = positions[end]
    if first > last:
        raise ValueError('reversed_selection')
    return tuple(beat.beat for beat in performance[first:last + 1])
