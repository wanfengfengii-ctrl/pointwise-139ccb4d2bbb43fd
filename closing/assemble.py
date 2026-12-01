from dataclasses import dataclass

from closing.coverage import VerifiedActual
from reading.cues import ReadingBeat


@dataclass(frozen=True)
class ClosingEntry:
    receipt: int
    ticket: int
    release: int
    content: ReadingBeat

    def view(self):
        return {'receipt': self.receipt, 'ticket': f'T{self.ticket}', 'release': f'E{self.release}',
                **self.content.view()}


def assemble_entries(actuals: tuple[VerifiedActual, ...]):
    return tuple(ClosingEntry(item.receipt.id, item.receipt.ticket, item.release, item.content)
                 for item in sorted(actuals, key=lambda item: item.receipt.id))
