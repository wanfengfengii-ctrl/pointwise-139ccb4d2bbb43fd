"""总台侧：开组、裁决、核回的存储与办理逻辑。"""
import json

from credit.contract import (
    build_plan,
    canonical,
    nonempty_request_id,
    parse_group,
    parse_verdict,
    receipt_id,
    require_fields,
    validate_candidate_list,
    validate_review,
    validate_signature_document,
)
from credit.errors import CreditConflict, CreditFormat, CreditNotFound


def init_credit_storage(db):
    db.execute('''CREATE TABLE IF NOT EXISTS credit_groups (
        id INTEGER PRIMARY KEY,
        session TEXT NOT NULL UNIQUE,
        request_id TEXT NOT NULL UNIQUE,
        left_candidates TEXT NOT NULL,
        right_candidates TEXT NOT NULL,
        review TEXT NOT NULL,
        plan TEXT NOT NULL,
        params TEXT NOT NULL,
        document TEXT NOT NULL,
        closing_id INTEGER
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS credit_verdicts (
        id INTEGER PRIMARY KEY,
        group_id INTEGER NOT NULL UNIQUE REFERENCES credit_groups(id),
        request_id TEXT NOT NULL UNIQUE,
        discarded INTEGER NOT NULL,
        document TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS credit_returns (
        id INTEGER PRIMARY KEY,
        group_id INTEGER NOT NULL REFERENCES credit_groups(id),
        seat TEXT NOT NULL,
        request_id TEXT NOT NULL UNIQUE,
        signature_doc TEXT NOT NULL,
        params TEXT NOT NULL,
        document TEXT NOT NULL,
        UNIQUE (group_id, seat)
    )''')


def _candidate_provenance(db, receipt):
    """从实唱流水与原票还原原执的原票、发行和演唱拍。"""
    row = db.execute('SELECT ticket, beat FROM actuals WHERE id = ?', (receipt,)).fetchone()
    if row is None:
        raise CreditNotFound('unknown_receipt')
    ticket_id, beat = row
    ticket_row = db.execute('SELECT release FROM reading_tickets WHERE id = ?',
                            (ticket_id,)).fetchone()
    if ticket_row is None:
        raise CreditNotFound('unknown_ticket')
    return {
        'receipt': receipt,
        'ticket': f'T{ticket_id}',
        'release': f'E{ticket_row[0]}',
        'beat': beat,
    }


def open_group(db, data):
    require_fields(data, 'session', 'request_id', 'left', 'right', 'review')
    session = data['session']
    if type(session) is not str or not session.strip():
        raise CreditFormat('invalid_session')
    request_id = nonempty_request_id(data['request_id'])
    left = validate_candidate_list(data['left'], 'left')
    right = validate_candidate_list(data['right'], 'right')
    review = validate_review(data['review'])
    fingerprint = canonical({'session': session, 'left': left,
                             'right': right, 'review': review})

    replay = db.execute('SELECT params, document FROM credit_groups WHERE request_id = ?',
                        (request_id,)).fetchone()
    if replay is not None:
        if replay[0] != fingerprint:
            raise CreditConflict('request_id_conflict')
        return json.loads(replay[1])

    if db.execute('SELECT name FROM sessions WHERE name = ?', (session,)).fetchone() is None:
        raise CreditNotFound('unknown_session')
    if db.execute('SELECT 1 FROM closings WHERE session = ? LIMIT 1', (session,)).fetchone():
        raise CreditConflict('session_already_sealed')
    if db.execute('SELECT 1 FROM credit_groups WHERE session = ?', (session,)).fetchone():
        raise CreditConflict('group_already_open')

    all_receipts = set(left) | set(right) | set(review)
    for receipt in all_receipts:
        row = db.execute('SELECT session FROM actuals WHERE id = ?', (receipt,)).fetchone()
        if row is None:
            raise CreditNotFound('unknown_receipt')
        if row[0] != session:
            raise CreditConflict('receipt_session_mismatch')

    if not set(review) <= set(left) | set(right):
        raise CreditConflict('review_not_in_candidates')

    plan = build_plan(left, right, review)
    if plan is None:
        raise CreditConflict('group_allocation_impossible')

    cursor = db.execute(
        '''INSERT INTO credit_groups
           (session, request_id, left_candidates, right_candidates, review, plan, params, document)
           VALUES (?, ?, ?, ?, ?, ?, ?, '{}')''',
        (session, request_id, json.dumps(left), json.dumps(right),
         json.dumps(review), json.dumps(plan), fingerprint))
    group_id = cursor.lastrowid
    group_number = f'G{group_id}'

    orders = {}
    for seat, candidates in (('left', left), ('right', right)):
        orders[seat] = {
            'group': group_number,
            'seat': seat,
            'session': session,
            'review': review,
            'candidates': [_candidate_provenance(db, receipt) for receipt in candidates],
            'assignments': {str(discarded): plan[str(discarded)][seat]
                            for discarded in review},
        }

    document = {
        'group': group_number,
        'session': session,
        'left': left,
        'right': right,
        'review': review,
        'orders': orders,
    }
    db.execute('UPDATE credit_groups SET document = ? WHERE id = ?',
               (json.dumps(document, ensure_ascii=False), group_id))
    return document


def read_group(db, data):
    require_fields(data, 'group')
    group_id = parse_group(data['group'])
    row = db.execute('SELECT document FROM credit_groups WHERE id = ?', (group_id,)).fetchone()
    if row is None:
        raise CreditNotFound('unknown_group')
    return json.loads(row[0])


def issue_verdict(db, data):
    require_fields(data, 'group', 'request_id', 'discarded')
    group_id = parse_group(data['group'])
    request_id = nonempty_request_id(data['request_id'])
    discarded = receipt_id(data['discarded'], 'discarded')

    group = db.execute('SELECT review FROM credit_groups WHERE id = ?',
                       (group_id,)).fetchone()
    if group is None:
        raise CreditNotFound('unknown_group')
    review = json.loads(group[0])

    replay = db.execute(
        'SELECT group_id, discarded, document FROM credit_verdicts WHERE request_id = ?',
        (request_id,)).fetchone()
    if replay is not None:
        if replay[0] != group_id or replay[1] != discarded:
            raise CreditConflict('request_id_conflict')
        return json.loads(replay[2])

    if db.execute('SELECT 1 FROM credit_verdicts WHERE group_id = ?',
                  (group_id,)).fetchone() is not None:
        raise CreditConflict('verdict_already_issued')
    if discarded not in review:
        raise CreditConflict('discarded_not_in_review')

    cursor = db.execute(
        '''INSERT INTO credit_verdicts (group_id, request_id, discarded, document)
           VALUES (?, ?, ?, '{}')''',
        (group_id, request_id, discarded))
    verdict_id = cursor.lastrowid
    document = {
        'group': f'G{group_id}',
        'verdict': f'V{verdict_id}',
        'discarded': discarded,
    }
    db.execute('UPDATE credit_verdicts SET document = ? WHERE id = ?',
               (json.dumps(document, ensure_ascii=False), verdict_id))
    return document


def read_verdict(db, data):
    require_fields(data, 'verdict')
    verdict_id = parse_verdict(data['verdict'])
    row = db.execute('SELECT document FROM credit_verdicts WHERE id = ?',
                     (verdict_id,)).fetchone()
    if row is None:
        raise CreditNotFound('unknown_verdict')
    return json.loads(row[0])


def receive_signature(db, data):
    require_fields(data, 'group', 'request_id', 'signature')
    group_id = parse_group(data['group'])
    request_id = nonempty_request_id(data['request_id'])
    signature = validate_signature_document(data['signature'])
    signature_canon = canonical(data['signature'])

    group = db.execute('SELECT session, plan FROM credit_groups WHERE id = ?',
                       (group_id,)).fetchone()
    if group is None:
        raise CreditNotFound('unknown_group')
    session, plan_json = group
    group_number = f'G{group_id}'
    if signature['group'] != group_number:
        raise CreditConflict('cross_group')

    replay = db.execute(
        'SELECT group_id, params, document FROM credit_returns WHERE request_id = ?',
        (request_id,)).fetchone()
    if replay is not None:
        if replay[0] != group_id or replay[1] != signature_canon:
            raise CreditConflict('request_id_conflict')
        return json.loads(replay[2])

    verdict_row = db.execute(
        'SELECT id, discarded FROM credit_verdicts WHERE group_id = ?',
        (group_id,)).fetchone()
    if verdict_row is None:
        raise CreditNotFound('unknown_verdict')
    verdict_id, discarded = verdict_row
    if signature['verdict'] != f'V{verdict_id}':
        raise CreditConflict('verdict_mismatch')

    plan = json.loads(plan_json)
    expected_receipt = plan[str(discarded)][signature['seat']]
    if signature['receipt'] != expected_receipt:
        raise CreditConflict('signature_assignment_mismatch')

    actual = db.execute('SELECT session, ticket, beat FROM actuals WHERE id = ?',
                        (signature['receipt'],)).fetchone()
    if actual is None:
        raise CreditNotFound('unknown_receipt')
    actual_session, ticket_id, beat = actual
    if actual_session != session:
        raise CreditConflict('receipt_session_mismatch')
    ticket = db.execute('SELECT release FROM reading_tickets WHERE id = ?',
                        (ticket_id,)).fetchone()
    if ticket is None:
        raise CreditNotFound('unknown_ticket')
    if (signature['ticket'] != f'T{ticket_id}'
            or signature['release'] != f'E{ticket[0]}'
            or signature['beat'] != beat):
        raise CreditConflict('signature_provenance_mismatch')

    if db.execute('SELECT 1 FROM credit_returns WHERE group_id = ? AND seat = ?',
                  (group_id, signature['seat'])).fetchone() is not None:
        raise CreditConflict('seat_already_returned')

    document = {
        'group': group_number,
        'seat': signature['seat'],
        'signature': data['signature'],
    }
    db.execute(
        '''INSERT INTO credit_returns
           (group_id, seat, request_id, signature_doc, params, document)
           VALUES (?, ?, ?, ?, ?, ?)''',
        (group_id, signature['seat'], request_id,
         json.dumps(data['signature'], ensure_ascii=False),
         signature_canon, json.dumps(document, ensure_ascii=False)))
    return document


def read_return(db, data):
    require_fields(data, 'group', 'request_id')
    group_id = parse_group(data['group'])
    request_id = nonempty_request_id(data['request_id'])
    if db.execute('SELECT 1 FROM credit_groups WHERE id = ?', (group_id,)).fetchone() is None:
        raise CreditNotFound('unknown_group')
    row = db.execute(
        'SELECT document FROM credit_returns WHERE group_id = ? AND request_id = ?',
        (group_id, request_id)).fetchone()
    if row is None:
        raise CreditNotFound('unknown_return')
    return json.loads(row[0])


def get_group_for_session(db, session):
    row = db.execute('SELECT id, closing_id FROM credit_groups WHERE session = ?',
                     (session,)).fetchone()
    if row is None:
        return None
    return {'id': row[0], 'closing_id': row[1]}


def returned_signatures(db, group_id):
    rows = db.execute('SELECT seat, signature_doc FROM credit_returns WHERE group_id = ?',
                      (group_id,)).fetchall()
    return {seat: json.loads(document) for seat, document in rows}


def mark_group_closing(db, group_id, closing_id):
    db.execute('UPDATE credit_groups SET closing_id = ? WHERE id = ?',
               (closing_id, group_id))


def credits_for_closing(db, closing_id):
    """读回固定件时，若该结课件是双席核齐后的封件，附加 credits。"""
    row = db.execute('SELECT id FROM credit_groups WHERE closing_id = ?',
                     (closing_id,)).fetchone()
    if row is None:
        return None
    signatures = returned_signatures(db, row[0])
    if set(signatures) != {'left', 'right'}:
        return None
    return {'left': signatures['left'], 'right': signatures['right']}
