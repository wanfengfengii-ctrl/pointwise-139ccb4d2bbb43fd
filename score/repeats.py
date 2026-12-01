from dataclasses import dataclass


@dataclass(frozen=True)
class RepeatSection:
    start: int
    end: int
    passes: int


def validate_repeat_sections(sources, sections):
    positions = {source: position for position, source in enumerate(sources)}
    spans = []
    for section in sections:
        if (type(section.start) is not int or type(section.end) is not int
                or section.start not in positions or section.end not in positions):
            raise ValueError('unknown_repeat_boundary')
        start = positions[section.start]
        end = positions[section.end]
        if end < start or type(section.passes) is not int or section.passes < 2:
            raise ValueError('invalid_repeat')
        spans.append((start, end, section.passes))

    spans.sort()
    previous_end = -1
    for start, end, _ in spans:
        if start <= previous_end:
            raise ValueError('overlapping_repeats')
        previous_end = end
    return tuple(spans)


def expand_repeats(sources, sections):
    cursor = 0
    for start, end, passes in validate_repeat_sections(sources, sections):
        for source in sources[cursor:start]:
            yield source, 1
        segment = sources[start:end + 1]
        for pass_no in range(1, passes + 1):
            for source in segment:
                yield source, pass_no
        cursor = end + 1
    for source in sources[cursor:]:
        yield source, 1
