"""席端签台：本站装单、凭裁决原件首签、按本站办理号复领。

签台数据库与总台、对席完全独立；签办只依赖本站已装组单和随请求
交来的完整裁决原件，因此总台或对席停机时仍可首签。
"""
import json

from credit.contract import (
    SEATS,
    canonical,
    nonempty_request_id,
    parse_group,
    require_fields,
    require_seat,
    validate_order_document,
    validate_verdict_document,
)
from credit.errors import CreditConflict, CreditFormat, CreditNotFound


def init_desk_storage(db):
    db.execute('''CREATE TABLE IF NOT EXISTS desk_orders (
        id INTEGER PRIMARY KEY,
        seat TEXT NOT NULL,
        group_id TEXT NOT NULL UNIQUE,
        order_doc TEXT NOT NULL,
        request_id TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS desk_signatures (
        id INTEGER PRIMARY KEY,
        seat TEXT NOT NULL,
        group_id TEXT NOT NULL UNIQUE,
        request_id TEXT NOT NULL,
        signature_doc TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS desk_requests (
        id INTEGER PRIMARY KEY,
        operation TEXT NOT NULL,
        request_id TEXT NOT NULL,
        params TEXT NOT NULL,
        response TEXT NOT NULL,
        UNIQUE (operation, request_id)
    )''')


def _store_request(db, operation, request_id, params, response):
    db.execute(
        '''INSERT INTO desk_requests (operation, request_id, params, response)
           VALUES (?, ?, ?, ?)''',
        (operation, request_id, params,
         json.dumps(response, ensure_ascii=False)))


def _replay_request(db, operation, request_id, params):
    row = db.execute('SELECT params, response FROM desk_requests WHERE operation = ? AND request_id = ?',
                     (operation, request_id)).fetchone()
    if row is None:
        return None
    if row[0] != params:
        raise CreditConflict('request_id_conflict')
    return json.loads(row[1])


def install_order(db, data, station_seat):
    require_fields(data, 'action', 'seat', 'request_id', 'order')
    seat = require_seat(data['seat'])
    if seat != station_seat:
        raise CreditConflict('seat_mismatch')
    request_id = nonempty_request_id(data['request_id'])
    raw_order = data['order']
    order = validate_order_document(raw_order, station_seat)
    group_number = order['group']
    params = canonical({'seat': seat, 'order': raw_order})

    replayed = _replay_request(db, 'install', request_id, params)
    if replayed is not None:
        return replayed

    existing = db.execute('SELECT order_doc FROM desk_orders WHERE group_id = ?',
                          (group_number,)).fetchone()
    if existing is not None:
        installed = validate_order_document(json.loads(existing[0]), station_seat)
        if canonical(installed) != canonical(order):
            raise CreditConflict('order_already_installed')
    else:
        db.execute('INSERT INTO desk_orders (seat, group_id, order_doc, request_id) VALUES (?, ?, ?, ?)',
                   (seat, group_number, json.dumps(raw_order, ensure_ascii=False), request_id))

    _store_request(db, 'install', request_id, params, raw_order)
    return raw_order


def sign_with_verdict(db, data, station_seat):
    require_fields(data, 'action', 'seat', 'group', 'request_id', 'verdict')
    seat = require_seat(data['seat'])
    if seat != station_seat:
        raise CreditConflict('seat_mismatch')
    group_number = data['group']
    parse_group(group_number)
    request_id = nonempty_request_id(data['request_id'])
    _group, verdict_number, discarded = validate_verdict_document(
        data['verdict'], expected_group=group_number)
    params = canonical({'seat': seat, 'group': group_number,
                        'verdict': data['verdict']})

    replayed = _replay_request(db, 'sign', request_id, params)
    if replayed is not None:
        return replayed

    order_row = db.execute('SELECT order_doc FROM desk_orders WHERE group_id = ?',
                           (group_number,)).fetchone()
    if order_row is None:
        raise CreditNotFound('order_not_installed')
    order = validate_order_document(json.loads(order_row[0]), station_seat)

    if discarded not in order['review']:
        raise CreditConflict('discarded_not_in_review')
    offset_receipt = order['assignments'][str(discarded)]
    candidate = next((item for item in order['candidates']
                      if item['receipt'] == offset_receipt), None)
    if candidate is None:
        raise CreditConflict('allocation_without_provenance')

    if db.execute('SELECT 1 FROM desk_signatures WHERE group_id = ?',
                  (group_number,)).fetchone() is not None:
        raise CreditConflict('signature_already_signed')

    cursor = db.execute(
        '''INSERT INTO desk_signatures (seat, group_id, request_id, signature_doc)
           VALUES (?, ?, ?, '{}')''',
        (seat, group_number, request_id))
    signature_id = cursor.lastrowid
    signature = {
        'signature': f'K{signature_id}',
        'group': group_number,
        'seat': seat,
        'verdict': verdict_number,
        'receipt': offset_receipt,
        'ticket': candidate['ticket'],
        'release': candidate['release'],
        'beat': candidate['beat'],
    }
    db.execute('UPDATE desk_signatures SET signature_doc = ? WHERE id = ?',
               (json.dumps(signature, ensure_ascii=False), signature_id))
    _store_request(db, 'sign', request_id, params, signature)
    return signature


def read_desk_request(db, data, station_seat):
    require_fields(data, 'action', 'seat', 'operation', 'request_id')
    seat = require_seat(data['seat'])
    if seat != station_seat:
        raise CreditConflict('seat_mismatch')
    operation = data['operation']
    if operation not in ('install', 'sign'):
        raise CreditFormat('invalid_operation')
    request_id = nonempty_request_id(data['request_id'])
    row = db.execute('SELECT response FROM desk_requests WHERE operation = ? AND request_id = ?',
                     (operation, request_id)).fetchone()
    if row is None:
        raise CreditNotFound('unknown_desk_request')
    return json.loads(row[0])


def handle_desk(db, data, station_seat):
    if station_seat not in SEATS:
        raise CreditConflict('invalid_station_seat')
    action = data.get('action')
    if action == 'install':
        return install_order(db, data, station_seat)
    if action == 'sign':
        return sign_with_verdict(db, data, station_seat)
    if action == 'read':
        return read_desk_request(db, data, station_seat)
    raise CreditFormat('invalid_desk_action')
