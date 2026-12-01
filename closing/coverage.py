from dataclasses import dataclass

from reading.actuals import ActualReceipt
from reading.tickets import ReadingBeat, find_ticket_beat, load_ticket


@dataclass(frozen=True)
class VerifiedActual:
    receipt: ActualReceipt
    release: int
    content: ReadingBeat


def verify_coverage(db, session, receipts):
    tickets = {}
    verified = []
    for receipt in receipts:
        if receipt.ticket not in tickets:
            tickets[receipt.ticket] = load_ticket(db, receipt.ticket)
        ticket = tickets[receipt.ticket]
        if receipt.session != session or ticket.session != session:
            raise ValueError('actual_session_mismatch')
        beat = find_ticket_beat(ticket, receipt.beat)
        verified.append(VerifiedActual(receipt, ticket.release, beat))
    return tuple(verified)
