"""信用办理的字段校验、标识解析与固定抵用分配。

候选以原执号（/report 返回的整数 receipt）区分，列表顺序无优先含义。
开组时对两条待复核原执分别推演作废情形：领唱席取其候选中最早的合格原执，
声部席再取最早且不与领唱抵用重复的合格原执；任一情形无解则整组拒绝。
该固定分配随各席组单冻结，席端凭裁决中的 discarded 直接取本席抵用原执，
无需总台或对席在线。
"""
import json
import re

from credit.errors import CreditFormat, CreditConflict

SEATS = ('left', 'right')

GROUP_RE = re.compile(r'G([1-9][0-9]{0,18})\Z')
VERDICT_RE = re.compile(r'V([1-9][0-9]{0,18})\Z')
TICKET_RE = re.compile(r'T([1-9][0-9]{0,18})\Z')
RELEASE_RE = re.compile(r'E([1-9][0-9]{0,18})\Z')
SIGNATURE_RE = re.compile(r'K([1-9][0-9]{0,18})\Z')

MAX_ID = 2**63 - 1


def require_fields(data, *required):
    """严格字段集合校验：缺字段或多字段都是格式错误。"""
    if type(data) is not dict:
        raise CreditFormat('request_must_be_object')
    keys = set(data)
    wanted = set(required)
    if not wanted <= keys or keys - wanted:
        raise CreditFormat('invalid_request_fields')


def nonempty_request_id(value):
    if type(value) is not str or not value:
        raise CreditFormat('invalid_request_id')
    return value


def parse_prefixed_id(value, pattern, field):
    """解析 G1/V1/T1/E1/K1 形态的服务标识，返回整数序号。"""
    if type(value) is not str:
        raise CreditFormat(f'invalid_{field}_id')
    match = pattern.fullmatch(value)
    if match is None:
        raise CreditFormat(f'invalid_{field}_id')
    number = int(match.group(1))
    if number > MAX_ID:
        raise CreditFormat(f'invalid_{field}_id')
    return number


def parse_group(value):
    return parse_prefixed_id(value, GROUP_RE, 'group')


def parse_verdict(value):
    return parse_prefixed_id(value, VERDICT_RE, 'verdict')


def parse_ticket(value):
    return parse_prefixed_id(value, TICKET_RE, 'ticket')


def parse_release(value):
    return parse_prefixed_id(value, RELEASE_RE, 'release')


def valid_seat(value):
    return type(value) is str and value in SEATS


def require_seat(value):
    if not valid_seat(value):
        raise CreditFormat('invalid_seat')
    return value


def receipt_id(value, field='receipt'):
    """原执号是正整数；bool 不是合法整数。"""
    if type(value) is not int or isinstance(value, bool) or value <= 0:
        raise CreditFormat(f'invalid_{field}')
    return value


def canonical(value):
    """稳定的参数指纹，用于同办理号同参复领与改参检测。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def validate_candidate_list(value, field):
    if type(value) is not list or not value:
        raise CreditFormat(f'invalid_{field}')
    receipts = []
    for item in value:
        receipts.append(receipt_id(item, field))
    if len(set(receipts)) != len(receipts):
        raise CreditFormat(f'duplicate_{field}')
    return receipts


def validate_review(value):
    if type(value) is not list or len(value) != 2:
        raise CreditFormat('invalid_review')
    review = [receipt_id(item, 'review') for item in value]
    if review[0] == review[1]:
        raise CreditFormat('review_must_be_distinct')
    return review


def build_plan(left, right, review):
    """对每条待复核原执推演固定分配，返回 {str(d): {seat: receipt}}。

    任何一种作废情形下两席不能各抵一条不同原执即返回 None，由开组拒绝。
    """
    left_set = set(left)
    right_set = set(right)
    plan = {}
    for discarded in review:
        left_pick = min((r for r in left_set if r != discarded), default=None)
        if left_pick is None:
            return None
        right_pick = min((r for r in right_set if r not in (discarded, left_pick)),
                         default=None)
        if right_pick is None:
            return None
        plan[str(discarded)] = {'left': left_pick, 'right': right_pick}
    return plan


def validate_order_document(order, station_seat=None):
    """校验席端装单的组单原件结构，返回规范化后的组单 dict。

    组单由总台 /credit-group 的 orders.<seat> 产生；席端只做结构与
    本站席位一致性检查，业务可行性已在开组时冻结。
    """
    if type(order) is not dict:
        raise CreditFormat('invalid_order')
    group = order.get('group')
    parse_group(group)
    seat = order.get('seat')
    require_seat(seat)
    if station_seat is not None and seat != station_seat:
        raise CreditConflict('order_seat_mismatch')
    session = order.get('session')
    if type(session) is not str or not session.strip():
        raise CreditFormat('invalid_session')
    review = validate_review(order.get('review'))
    candidates_raw = order.get('candidates')
    if type(candidates_raw) is not list or not candidates_raw:
        raise CreditFormat('invalid_order_candidates')
    candidates = []
    seen = set()
    for item in candidates_raw:
        if type(item) is not dict:
            raise CreditFormat('invalid_order_candidate')
        receipt = receipt_id(item.get('receipt'))
        if receipt in seen:
            raise CreditFormat('duplicate_order_candidate')
        seen.add(receipt)
        parse_ticket(item.get('ticket'))
        parse_release(item.get('release'))
        beat = item.get('beat')
        if type(beat) is not int or isinstance(beat, bool) or beat <= 0:
            raise CreditFormat('invalid_beat')
        candidates.append({
            'receipt': receipt,
            'ticket': item['ticket'],
            'release': item['release'],
            'beat': beat,
        })
    assignments = order.get('assignments')
    if type(assignments) is not dict:
        raise CreditFormat('invalid_order_assignments')
    candidate_receipts = {item['receipt'] for item in candidates}
    normalized_assignments = {}
    for discarded in review:
        key = str(discarded)
        if key not in assignments:
            raise CreditFormat('invalid_order_assignments')
        offset = receipt_id(assignments[key], 'assignment')
        if offset not in candidate_receipts:
            raise CreditConflict('order_assignment_not_candidate')
        if offset == discarded:
            raise CreditConflict('order_assigns_discarded_receipt')
        normalized_assignments[key] = offset
    if set(assignments) != {str(d) for d in review}:
        raise CreditFormat('invalid_order_assignments')
    return {
        'group': group,
        'seat': seat,
        'session': session,
        'review': review,
        'candidates': candidates,
        'assignments': normalized_assignments,
    }


def validate_verdict_document(verdict, expected_group=None):
    """校验随签办交来的裁决原件，返回 (group_str, verdict_str, discarded)。"""
    if type(verdict) is not dict:
        raise CreditFormat('invalid_verdict_document')
    group = verdict.get('group')
    parse_group(group)
    verdict_id = verdict.get('verdict')
    parse_verdict(verdict_id)
    discarded = receipt_id(verdict.get('discarded'), 'discarded')
    if expected_group is not None and group != expected_group:
        raise CreditConflict('verdict_group_mismatch')
    return group, verdict_id, discarded


def validate_signature_document(signature):
    """校验核回交来的完整签件原件字段，返回规范化字段 dict。"""
    if type(signature) is not dict:
        raise CreditFormat('invalid_signature')
    signature_id = signature.get('signature')
    if type(signature_id) is not str or not signature_id:
        raise CreditFormat('invalid_signature_id')
    group = signature.get('group')
    parse_group(group)
    seat = signature.get('seat')
    require_seat(seat)
    verdict_id = signature.get('verdict')
    parse_verdict(verdict_id)
    receipt = receipt_id(signature.get('receipt'))
    ticket = signature.get('ticket')
    parse_ticket(ticket)
    release = signature.get('release')
    parse_release(release)
    beat = signature.get('beat')
    if type(beat) is not int or isinstance(beat, bool) or beat <= 0:
        raise CreditFormat('invalid_beat')
    return {
        'signature': signature_id,
        'group': group,
        'seat': seat,
        'verdict': verdict_id,
        'receipt': receipt,
        'ticket': ticket,
        'release': release,
        'beat': beat,
    }
