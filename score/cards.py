from dataclasses import dataclass


@dataclass(frozen=True)
class ScoreCard:
    sources: tuple[int, ...]


def validate_cards(cards, sources):
    if not cards or any(not card.sources for card in cards):
        raise ValueError('empty_card')
    if tuple(source for card in cards for source in card.sources) != tuple(sources):
        raise ValueError('invalid_card_layout')


def _card_index(cards, card):
    if type(card) is not int or not 1 <= card <= len(cards):
        raise ValueError('unknown_card')
    return card - 1


def split_card(cards, card, after):
    index = _card_index(cards, card)
    sources = cards[index].sources
    if type(after) is not int or after not in sources[:-1]:
        raise ValueError('invalid_split_position')
    boundary = sources.index(after) + 1
    return cards[:index] + (ScoreCard(sources[:boundary]),
                            ScoreCard(sources[boundary:])) + cards[index + 1:]


def merge_cards(cards, card):
    index = _card_index(cards, card)
    if index == len(cards) - 1:
        raise ValueError('no_adjacent_card')
    joined = ScoreCard(cards[index].sources + cards[index + 1].sources)
    return cards[:index] + (joined,) + cards[index + 2:]


def insert_beat(cards, after, source):
    if type(after) is not int:
        raise ValueError('invalid_insert_position')
    if any(source in card.sources for card in cards):
        raise ValueError('duplicate_source_beat')
    if after == cards[-1].sources[-1]:
        raise ValueError('invalid_insert_position')
    for index, card in enumerate(cards):
        if after in card.sources:
            boundary = card.sources.index(after) + 1
            revised = ScoreCard(card.sources[:boundary] + (source,) + card.sources[boundary:])
            return cards[:index] + (revised,) + cards[index + 1:]
    raise ValueError('invalid_insert_position')
