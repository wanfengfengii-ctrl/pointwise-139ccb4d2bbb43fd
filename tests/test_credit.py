"""双席达标签办的业务断言：开组矩阵、裁决、独立签办、核回与增强结课。

这些用例既走内存应用，也走真实环回 HTTP 服务和独立数据库，
覆盖 CREDIT.md 中可核对的四张候选表与现场核对脚本。
"""
import json
import socket
import subprocess
import sys
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from reading.service import RehearsalApplication, post_json, running_server

ROOT = Path(__file__).resolve().parents[1]

# 四张候选行：值是 [a,b,c] 三个原执在本场实际原执序列中的下标。
ROWS = {
    'earliest_collision': {'left': [0, 1], 'right': [0, 1, 2], 'review': [0, 1]},
    'switching_receipt': {'left': [0, 2], 'right': [1, 2], 'review': [0, 1]},
    'joint_conflict': {'left': [0, 1], 'right': [0, 1], 'review': [0, 1]},
    'one_branch_missing': {'left': [1, 2], 'right': [0], 'review': [0, 1]},
}
# 可开行在 (作废下标, 本席) 上应抵用的原执下标（CREDIT.md 对照表）。
ORACLE = {
    ('earliest_collision', 0): {'left': 1, 'right': 2},  # 作废 a：领唱 b，声部 c
    ('earliest_collision', 1): {'left': 0, 'right': 2},  # 作废 b：领唱 a，声部 c
    ('switching_receipt', 0): {'left': 2, 'right': 1},   # 作废 a：领唱 c，声部 b
    ('switching_receipt', 1): {'left': 0, 'right': 2},  # 作废 b：领唱 a，声部 c
}
REJECT_ROWS = {'joint_conflict', 'one_branch_missing'}


def raw_post(base, route, data=None, *, raw=None):
    if raw is not None:
        body = raw if isinstance(raw, bytes) else raw.encode('utf-8')
    else:
        body = json.dumps(data, ensure_ascii=False).encode('utf-8')
    request = Request(f'{base}/{route}', data=body,
                      headers={'Content-Type': 'application/json'}, method='POST')
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)


class ServerHandle:
    def __init__(self, database, seat=None):
        self.cm = running_server(RehearsalApplication(str(database), seat=seat))
        self.base = self.cm.__enter__()
        self._stopped = False

    def stop(self):
        if not self._stopped:
            self._stopped = True
            self.cm.__exit__(None, None, None)


class CreditTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory(prefix='choir-credit-tests-')
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def start(self, name, seat=None, subdir=None):
        folder = self.dir if subdir is None else self.dir / subdir
        folder.mkdir(parents=True, exist_ok=True)
        handle = ServerHandle(folder / f'{name}.sqlite3', seat)
        self.addCleanup(handle.stop)
        return handle.base, handle

    def call(self, base, route, data=None, **kwargs):
        payload = {} if data is None else dict(data)
        payload.update(kwargs)
        return post_json(base, route, payload)

    def status(self, base, route, data=None, **kwargs):
        payload = {} if data is None else dict(data)
        payload.update(kwargs)
        return raw_post(base, route, payload)

    def seed_actuals(self, base, session, count=3):
        release = self.call(base, 'samples', {})['edition']['release']
        actuals = []
        for _ in range(count):
            ticket = self.call(base, 'read_ticket', session=session, release=release)
            request = {'session': session, 'ticket': ticket['ticket'],
                       'beat': ticket['beats'][0]['beat']}
            receipt = self.call(base, 'report', request)
            self.assertEqual(self.call(base, 'report', request), receipt)
            actuals.append(receipt)
        self.assertEqual(len({item['receipt'] for item in actuals}), count)
        return actuals

    def open_row(self, central, session, row_name, request_id):
        spec = ROWS[row_name]
        actuals = self.seed_actuals(central, session, 3)
        ids = [item['receipt'] for item in actuals]
        payload = {
            'session': session, 'request_id': request_id,
            'left': [ids[i] for i in spec['left']],
            'right': [ids[i] for i in spec['right']],
            'review': [ids[i] for i in spec['review']],
        }
        return actuals, raw_post(central, 'credit-group', payload)

    def full_flow(self, row_name, discard_index, session):
        """在独立三件套上跑完整流程，返回各环节原件与状态。"""
        flow = f'{row_name}-d{discard_index}'
        central, ch = self.start('central', subdir=flow)
        left, lh = self.start('left', seat='left', subdir=flow)
        right, rh = self.start('right', seat='right', subdir=flow)
        spec = ROWS[row_name]
        actuals = self.seed_actuals(central, session, 3)
        ids = [item['receipt'] for item in actuals]
        opened_status, opened = raw_post(central, 'credit-group', {
            'session': session, 'request_id': f'open-{flow}',
            'left': [ids[i] for i in spec['left']],
            'right': [ids[i] for i in spec['right']],
            'review': [ids[i] for i in spec['review']]})
        self.assertEqual(opened_status, 200, opened)
        group = opened['group']
        discarded = ids[discard_index]
        verdict = self.call(central, 'credit-verdict', group=group,
                            request_id=f'judge-{flow}', discarded=discarded)
        self.call(left, 'credit-desk', action='install', seat='left',
                  request_id=f'load-l-{flow}', order=opened['orders']['left'])
        self.call(right, 'credit-desk', action='install', seat='right',
                  request_id=f'load-r-{flow}', order=opened['orders']['right'])
        sig_left = self.call(left, 'credit-desk', action='sign', seat='left',
                            group=group, request_id=f'sign-l-{flow}', verdict=verdict)
        sig_right = self.call(right, 'credit-desk', action='sign', seat='right',
                              group=group, request_id=f'sign-r-{flow}', verdict=verdict)
        self.call(central, 'credit-return', group=group,
                  request_id=f'ret-r-{flow}', signature=sig_right)
        pending_status, pending = self.status(central, 'close', session=session)
        self.call(central, 'credit-return', group=group,
                  request_id=f'ret-l-{flow}', signature=sig_left)
        sealed = self.call(central, 'close', session=session)
        reread = self.call(central, 'close', closing=sealed['closing'])
        return {
            'actuals': actuals, 'ids': ids, 'opened': opened, 'group': group,
            'verdict': verdict, 'sig_left': sig_left, 'sig_right': sig_right,
            'pending': (pending_status, pending), 'sealed': sealed, 'reread': reread,
        }

    def test_candidate_table_matrix_and_oracle_allocations(self):
        # 可开行：两种作废情形都要能签出互不相同的抵用原执。
        for row_name in ('earliest_collision', 'switching_receipt'):
            for discard_index in (0, 1):
                with self.subTest(row=row_name, discard=discard_index):
                    result = self.full_flow(row_name, discard_index,
                                            f'矩阵-{row_name}-{discard_index}')
                    expected = ORACLE[(row_name, discard_index)]
                    ids = result['ids']
                    self.assertEqual(result['pending'], (202, {'missing': ['left']}))
                    self.assertEqual(result['sealed'], result['reread'])
                    self.assertEqual(result['sig_left']['receipt'], ids[expected['left']])
                    self.assertEqual(result['sig_right']['receipt'], ids[expected['right']])
                    self.assertNotEqual(result['sig_left']['receipt'],
                                        result['sig_right']['receipt'])
                    self.assertEqual(result['sealed']['credits']['left'],
                                     result['sig_left'])
                    self.assertEqual(result['sealed']['credits']['right'],
                                     result['sig_right'])
                    self.assertEqual([e['receipt'] for e in result['sealed']['entries']], ids)
                    # 签件四项原始出处与实唱流水/原票一致。
                    for sig in (result['sig_left'], result['sig_right']):
                        actual = next(a for a in result['actuals']
                                      if a['receipt'] == sig['receipt'])
                        self.assertEqual(sig['ticket'], actual['ticket'])
                        self.assertEqual(sig['beat'], actual['beat'])
                        self.assertEqual(sig['release'], 'E1')
        # 拒绝行：开组即 409，场次仍可普通结课且字段不变。
        for row_name in REJECT_ROWS:
            with self.subTest(row=row_name):
                central, _ = self.start('central', subdir=f'reject-{row_name}')
                session = f'拒绝-{row_name}'
                actuals, (status, body) = self.open_row(central, session, row_name,
                                                        f'open-reject-{row_name}')
                self.assertEqual(status, 409)
                self.assertEqual(body['error'], 'group_allocation_impossible')
                sealed = self.call(central, 'close', session=session)
                self.assertEqual([e['receipt'] for e in sealed['entries']],
                                 [a['receipt'] for a in actuals])
                self.assertNotIn('credits', sealed)
                self.assertEqual(self.call(central, 'close', closing=sealed['closing']), sealed)

    def test_canonical_line_38_live_script(self):
        central, ch = self.start('central')
        left, lh = self.start('left', seat='left')
        right, rh = self.start('right', seat='right')
        session = '周三晚排'
        actuals = self.seed_actuals(central, session, 3)
        a, b, c = (item['receipt'] for item in actuals)
        release = self.call(central, 'samples', {})['edition']['release']
        extra_ticket = self.call(central, 'read_ticket', session=session, release=release)
        extra = self.call(central, 'report', {
            'session': session, 'ticket': extra_ticket['ticket'],
            'beat': extra_ticket['beats'][0]['beat']})
        d = extra['receipt']

        status, opened = raw_post(central, 'credit-group', {
            'session': session, 'request_id': 'open-1',
            'left': [a, c], 'right': [b, c], 'review': [a, b]})
        self.assertEqual(status, 200)
        self.assertEqual(opened['group'], 'G1')
        self.assertEqual(opened['session'], session)
        self.assertEqual(opened['left'], [a, c])
        self.assertEqual(opened['right'], [b, c])
        self.assertEqual(opened['review'], [a, b])
        self.assertEqual(opened['orders']['left']['group'], 'G1')
        self.assertEqual(opened['orders']['left']['seat'], 'left')
        self.assertEqual(opened['orders']['right']['seat'], 'right')
        # 组单冻结的逐作废分配与对照表第二行一致。
        self.assertEqual(opened['orders']['left']['assignments'],
                         {str(a): c, str(b): a})
        self.assertEqual(opened['orders']['right']['assignments'],
                         {str(a): b, str(b): c})
        self.assertEqual(self.call(central, 'credit-group', group='G1'), opened)
        # 同号同参复领；同号改参 409。
        self.assertEqual(raw_post(central, 'credit-group', {
            'session': session, 'request_id': 'open-1',
            'left': [a, c], 'right': [b, c], 'review': [a, b]})[1], opened)
        conflict_status, conflict = raw_post(central, 'credit-group', {
            'session': session, 'request_id': 'open-1',
            'left': [a, b], 'right': [b, c], 'review': [a, b]})
        self.assertEqual((conflict_status, conflict), (409, {'error': 'request_id_conflict'}))
        # 同场次已开组，拒绝另开。
        again_status, again = raw_post(central, 'credit-group', {
            'session': session, 'request_id': 'open-2',
            'left': [a, c], 'right': [b, c], 'review': [a, b]})
        self.assertEqual((again_status, again), (409, {'error': 'group_already_open'}))

        verdict_status, verdict = raw_post(central, 'credit-verdict', {
            'group': 'G1', 'request_id': 'judge-1', 'discarded': a})
        self.assertEqual(verdict_status, 200)
        self.assertEqual(verdict, {'group': 'G1', 'verdict': 'V1', 'discarded': a})
        self.assertEqual(self.call(central, 'credit-verdict', verdict='V1'), verdict)
        self.assertEqual(raw_post(central, 'credit-verdict', {
            'group': 'G1', 'request_id': 'judge-1', 'discarded': a})[1], verdict)
        judge2_status, judge2 = raw_post(central, 'credit-verdict', {
            'group': 'G1', 'request_id': 'judge-2', 'discarded': b})
        self.assertEqual((judge2_status, judge2),
                         (409, {'error': 'verdict_already_issued'}))

        # 两席各自装单。
        install_l = self.call(left, 'credit-desk', action='install', seat='left',
                              request_id='load-1', order=opened['orders']['left'])
        install_r = self.call(right, 'credit-desk', action='install', seat='right',
                              request_id='load-1', order=opened['orders']['right'])
        self.assertEqual(install_l, opened['orders']['left'])
        self.assertEqual(install_r, opened['orders']['right'])
        self.assertEqual(self.call(left, 'credit-desk', action='read', seat='left',
                                  operation='install', request_id='load-1'), install_l)

        sig_l = self.call(left, 'credit-desk', action='sign', seat='left',
                           group='G1', request_id='sign-1', verdict=verdict)
        sig_r = self.call(right, 'credit-desk', action='sign', seat='right',
                          group='G1', request_id='sign-1', verdict=verdict)
        self.assertEqual(set(sig_l), {'signature', 'group', 'seat', 'verdict',
                                     'receipt', 'ticket', 'release', 'beat'})
        self.assertEqual(sig_l['group'], 'G1')
        self.assertEqual(sig_l['seat'], 'left')
        self.assertEqual(sig_l['verdict'], 'V1')
        self.assertIsInstance(sig_l['signature'], str)
        self.assertEqual(sig_l['receipt'], c)  # 作废 a：领唱抵 c
        self.assertEqual(sig_r['receipt'], b)  # 声部抵 b
        self.assertNotEqual(sig_l['receipt'], sig_r['receipt'])
        source_c = next(item for item in actuals if item['receipt'] == c)
        source_b = next(item for item in actuals if item['receipt'] == b)
        self.assertEqual((sig_l['ticket'], sig_l['release'], sig_l['beat']),
                         (source_c['ticket'], f'E1', source_c['beat']))
        self.assertEqual((sig_r['ticket'], sig_r['release'], sig_r['beat']),
                         (source_b['ticket'], f'E1', source_b['beat']))
        # 同号重投领回相同签件；read 同样复领。
        self.assertEqual(self.call(left, 'credit-desk', action='sign', seat='left',
                                   group='G1', request_id='sign-1', verdict=verdict), sig_l)
        self.assertEqual(self.call(left, 'credit-desk', action='read', seat='left',
                                   operation='sign', request_id='sign-1'), sig_l)
        # 每席每群只能首签一件。
        resign_status, resign = raw_post(left, 'credit-desk', {
            'action': 'sign', 'seat': 'left', 'group': 'G1',
            'request_id': 'sign-2', 'verdict': verdict})
        self.assertEqual((resign_status, resign),
                         (409, {'error': 'signature_already_signed'}))

        # 重开左席签台并以原号重投，库中首签仍在。
        lh.stop()
        left2, lh2 = self.start('left', seat='left')  # 同一测试目录下同名库？
        # 注意：start 使用固定名 left.sqlite3，与已停句柄同一文件。
        self.assertEqual(self.call(left2, 'credit-desk', action='read', seat='left',
                                  operation='sign', request_id='sign-1'), sig_l)
        self.assertEqual(self.call(left2, 'credit-desk', action='sign', seat='left',
                                   group='G1', request_id='sign-1', verdict=verdict), sig_l)

        # 先交右席原签：结课 202 只欠 left。
        ret_r = self.call(central, 'credit-return', group='G1',
                          request_id='receive-1-right', signature=sig_r)
        self.assertEqual(ret_r, {'group': 'G1', 'seat': 'right', 'signature': sig_r})
        pending_status, pending = self.status(central, 'close', session=session)
        self.assertEqual((pending_status, pending), (202, {'missing': ['left']}))
        self.assertEqual(self.call(central, 'credit-return', group='G1',
                                   request_id='receive-1-right'), ret_r)

        # 错投：右席真签换新核回号再投 → 409；原受理原件仍可查。
        mis_status, mis = raw_post(central, 'credit-return', {
            'group': 'G1', 'request_id': 'receive-mis', 'signature': sig_r})
        self.assertEqual((mis_status, mis), (409, {'error': 'seat_already_returned'}))

        ret_l = self.call(central, 'credit-return', group='G1',
                          request_id='receive-1-left', signature=sig_l)
        self.assertEqual(ret_l, {'group': 'G1', 'seat': 'left', 'signature': sig_l})
        sealed = self.call(central, 'close', session=session)
        self.assertEqual(sealed['closing'], 'C1')
        self.assertEqual(sealed['session'], session)
        self.assertEqual([e['receipt'] for e in sealed['entries']], [a, b, c, d])
        # 被作废抵用资格的 a 仍在实唱流水中。
        self.assertIn(a, [e['receipt'] for e in sealed['entries']])
        self.assertEqual(sealed['credits'], {'left': sig_l, 'right': sig_r})
        reread = self.call(central, 'close', closing='C1')
        self.assertEqual(reread, sealed)
        self.assertEqual(self.call(central, 'credit-return', group='G1',
                                   request_id='receive-1-left'), ret_l)
        # 原组状态推进后，开组/裁决同号同参仍可复领原原件。
        self.assertEqual(raw_post(central, 'credit-group', {
            'session': session, 'request_id': 'open-1',
            'left': [a, c], 'right': [b, c], 'review': [a, b]})[1], opened)
        self.assertEqual(raw_post(central, 'credit-verdict', {
            'group': 'G1', 'request_id': 'judge-1', 'discarded': a})[1], verdict)

        # 普通场与旧字段照常：另开普通场次结课不带 credits。
        ordinary = '普通晚排场'
        oa = self.seed_actuals(central, ordinary, 1)
        ordinary_close = self.call(central, 'close', session=ordinary)
        self.assertEqual([e['receipt'] for e in ordinary_close['entries']],
                         [oa[0]['receipt']])
        self.assertNotIn('credits', ordinary_close)
        self.assertEqual(self.call(central, 'close', closing=ordinary_close['closing']),
                         ordinary_close)

    def test_signing_works_when_central_and_other_seat_down(self):
        central, ch = self.start('central')
        left, lh = self.start('left', seat='left')
        right, rh = self.start('right', seat='right')
        actuals = self.seed_actuals(central, '离线签办场', 3)
        a, b, c = (item['receipt'] for item in actuals)
        _, opened = raw_post(central, 'credit-group', {
            'session': '离线签办场', 'request_id': 'open-offline',
            'left': [a, c], 'right': [b, c], 'review': [a, b]})
        verdict = self.call(central, 'credit-verdict', group=opened['group'],
                            request_id='judge-offline', discarded=a)
        self.call(left, 'credit-desk', action='install', seat='left',
                  request_id='load-offline-l', order=opened['orders']['left'])
        self.call(right, 'credit-desk', action='install', seat='right',
                  request_id='load-offline-r', order=opened['orders']['right'])
        # 总台与对席停机：左席仅凭本站库内组单和裁决原件首签。
        ch.stop()
        rh.stop()
        sig_l = self.call(left, 'credit-desk', action='sign', seat='left',
                           group=opened['group'], request_id='sign-offline-l',
                           verdict=verdict)
        self.assertEqual(sig_l['receipt'], c)
        # 右席重开同库签办同样成立。
        right2, rh2 = self.start('right', seat='right')
        sig_r = self.call(right2, 'credit-desk', action='sign', seat='right',
                           group=opened['group'], request_id='sign-offline-r',
                           verdict=verdict)
        self.assertEqual(sig_r['receipt'], b)

    def test_error_status_mapping(self):
        central, _ = self.start('central')
        left, _ = self.start('left', seat='left')
        right, _ = self.start('right', seat='right')
        actuals = self.seed_actuals(central, '错误映射场', 3)
        a, b, c = (item['receipt'] for item in actuals)

        # 400：格式错误。
        status, body = raw_post(central, 'credit-group', raw='{not json')
        self.assertEqual((status, body), (400, {'error': 'invalid_json'}))
        status, body = raw_post(central, 'credit-group', {'session': 'x'})
        self.assertEqual(status, 400)
        self.assertEqual(body['error'], 'invalid_request_fields')
        status, body = raw_post(central, 'credit-group', {
            'session': '错误映射场', 'request_id': 'bad-id',
            'left': [a, 'x'], 'right': [b, c], 'review': [a, b]})
        self.assertEqual((status, body), (400, {'error': 'invalid_left'}))
        status, body = raw_post(central, 'credit-group', {
            'session': '错误映射场', 'request_id': 'bad-review',
            'left': [a, c], 'right': [b, c], 'review': [a, a]})
        self.assertEqual((status, body), (400, {'error': 'review_must_be_distinct'}))
        status, body = raw_post(central, 'credit-group', {'group': 'Gx'})
        self.assertEqual((status, body), (400, {'error': 'invalid_group_id'}))
        status, body = raw_post(central, 'credit-verdict', {'verdict': 'Vx'})
        self.assertEqual((status, body), (400, {'error': 'invalid_verdict_id'}))
        status, body = raw_post(left, 'credit-desk', {
            'action': 'bogus', 'seat': 'left', 'request_id': 'r'})
        self.assertEqual((status, body), (400, {'error': 'invalid_desk_action'}))
        status, body = raw_post(left, 'credit-desk', {
            'action': 'read', 'seat': 'left', 'operation': 'bogus', 'request_id': 'r'})
        self.assertEqual((status, body), (400, {'error': 'invalid_operation'}))
        status, body = raw_post(left, 'credit-desk', {
            'action': 'install', 'seat': 'left', 'request_id': 'r', 'order': {}})
        self.assertEqual(status, 400)

        # 404：未知引用。
        status, body = raw_post(central, 'credit-group', {'group': 'G999'})
        self.assertEqual((status, body), (404, {'error': 'unknown_group'}))
        status, body = raw_post(central, 'credit-verdict', {'verdict': 'V999'})
        self.assertEqual((status, body), (404, {'error': 'unknown_verdict'}))
        status, body = raw_post(central, 'credit-return', {
            'group': 'G1', 'request_id': 'nope'})
        self.assertEqual((status, body), (404, {'error': 'unknown_group'}))
        status, body = raw_post(left, 'credit-desk', {
            'action': 'read', 'seat': 'left', 'operation': 'sign', 'request_id': 'nope'})
        self.assertEqual((status, body), (404, {'error': 'unknown_desk_request'}))
        status, body = raw_post(left, 'credit-desk', {
            'action': 'sign', 'seat': 'left', 'group': 'G999',
            'request_id': 'sign-ghost', 'verdict': {'group': 'G999', 'verdict': 'V1',
                                                    'discarded': a}})
        self.assertEqual((status, body), (404, {'error': 'order_not_installed'}))
        status, body = raw_post(central, 'nope-route', {})
        self.assertEqual((status, body), (404, {'error': 'unknown_route'}))
        # 未知场次开组 → 404。
        status, body = raw_post(central, 'credit-group', {
            'session': '从不存在的场次', 'request_id': 'open-ghost',
            'left': [a], 'right': [b], 'review': [a, b]})
        self.assertEqual((status, body), (404, {'error': 'unknown_session'}))

        # 409：串席、改判、作废越界、失格签件等。
        _, opened = raw_post(central, 'credit-group', {
            'session': '错误映射场', 'request_id': 'open-err',
            'left': [a, c], 'right': [b, c], 'review': [a, b]})
        g = opened['group']
        verdict = self.call(central, 'credit-verdict', group=g,
                            request_id='judge-err', discarded=a)
        # 左席台收到 seat=right 的装单请求 → 串席 409。
        status, body = raw_post(left, 'credit-desk', {
            'action': 'install', 'seat': 'right', 'request_id': 'load-cross-seat',
            'order': opened['orders']['right']})
        self.assertEqual((status, body), (409, {'error': 'seat_mismatch'}))
        self.call(left, 'credit-desk', action='install', seat='left',
                  request_id='load-err', order=opened['orders']['left'])
        sig = self.call(left, 'credit-desk', action='sign', seat='left', group=g,
                        request_id='sign-err', verdict=verdict)
        # 签件把抵用原执改成本组另一席位的分配（b）→ 总台核回失格 409。
        forged = dict(sig)
        forged['receipt'] = b
        status, body = raw_post(central, 'credit-return', {
            'group': g, 'request_id': 'receive-forged', 'signature': forged})
        self.assertEqual((status, body),
                         (409, {'error': 'signature_assignment_mismatch'}))
        # 裁决作废非 review 原执：新组上的业务冲突。
        session2 = '错误映射场-二'
        actuals2 = self.seed_actuals(central, session2, 3)
        a2, b2, c2 = (item['receipt'] for item in actuals2)
        _, opened2 = raw_post(central, 'credit-group', {
            'session': session2, 'request_id': 'open-err2',
            'left': [a2, c2], 'right': [b2, c2], 'review': [a2, b2]})
        status, body = raw_post(central, 'credit-verdict', {
            'group': opened2['group'], 'request_id': 'judge-err2', 'discarded': c2})
        self.assertEqual((status, body), (409, {'error': 'discarded_not_in_review'}))

    def test_seat_app_routes_are_isolated(self):
        central, _ = self.start('central')
        left, _ = self.start('left', seat='left')
        status, body = raw_post(central, 'credit-desk', {'action': 'read', 'seat': 'left',
                                                         'operation': 'sign', 'request_id': 'x'})
        self.assertEqual((status, body), (404, {'error': 'unknown_route'}))
        status, body = raw_post(left, 'credit-group', {'group': 'G1'})
        self.assertEqual((status, body), (404, {'error': 'unknown_route'}))

    def test_reference_and_session_conflict_cases(self):
        central, _ = self.start('central')
        left, _ = self.start('left', seat='left')
        first = self.seed_actuals(central, '甲场', 3)
        a, b, c = (item['receipt'] for item in first)
        second = self.seed_actuals(central, '乙场', 1)
        other = second[0]['receipt']

        # 候选引用不存在的原执号 → 404。
        status, body = raw_post(central, 'credit-group', {
            'session': '甲场', 'request_id': 'open-unknown-receipt',
            'left': [a, 999999], 'right': [b, c], 'review': [a, b]})
        self.assertEqual((status, body), (404, {'error': 'unknown_receipt'}))

        # 引用别的场次的原执 → 409 串场。
        status, body = raw_post(central, 'credit-group', {
            'session': '甲场', 'request_id': 'open-cross-session',
            'left': [a, other], 'right': [b, c], 'review': [a, b]})
        self.assertEqual((status, body), (409, {'error': 'receipt_session_mismatch'}))

        # 普通封件后再开组 → 409（结构合法的请求在业务检查处被拒）；封件本身照常。
        close_status, sealed_yi = self.status(central, 'close', session='乙场')
        self.assertEqual(close_status, 200)
        self.assertEqual([e['receipt'] for e in sealed_yi['entries']], [other])
        status, body = raw_post(central, 'credit-group', {
            'session': '乙场', 'request_id': 'open-after-close',
            'left': [other], 'right': [other + 1], 'review': [other, other + 1]})
        self.assertEqual((status, body), (409, {'error': 'session_already_sealed'}))

        # 甲场正常开组后，组单席位与签台不一致 → 装单 409 串席。
        _, opened = raw_post(central, 'credit-group', {
            'session': '甲场', 'request_id': 'open-jia',
            'left': [a, c], 'right': [b, c], 'review': [a, b]})
        status, body = raw_post(left, 'credit-desk', {
            'action': 'install', 'seat': 'left', 'request_id': 'load-order-seat',
            'order': opened['orders']['right']})
        self.assertEqual((status, body), (409, {'error': 'order_seat_mismatch'}))
        # 裁决原件的组号与签办请求组号不一致 → 409 串组。
        verdict = self.call(central, 'credit-verdict', group=opened['group'],
                            request_id='judge-jia', discarded=a)
        self.call(left, 'credit-desk', action='install', seat='left',
                  request_id='load-jia-left', order=opened['orders']['left'])
        foreign_verdict = dict(verdict)
        foreign_verdict['group'] = 'G999'
        status, body = raw_post(left, 'credit-desk', {
            'action': 'sign', 'seat': 'left', 'group': opened['group'],
            'request_id': 'sign-foreign-verdict', 'verdict': foreign_verdict})
        self.assertEqual((status, body), (409, {'error': 'verdict_group_mismatch'}))


class CliSeatCommandTests(unittest.TestCase):
    def _free_port(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(('127.0.0.1', 0))
            return sock.getsockname()[1]

    def _wait_health(self, port, timeout=15):
        opener = build_opener(ProxyHandler({}))
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            try:
                with opener.open(f'http://127.0.0.1:{port}/health', timeout=2) as response:
                    if response.status == 200:
                        return
            except OSError as exc:
                last = exc
            time.sleep(0.1)
        raise AssertionError(f'seat server never became ready: {last}')

    def test_cli_starts_seat_desk_and_central(self):
        with TemporaryDirectory(prefix='choir-cli-') as directory:
            seat_db = Path(directory) / 'left.sqlite3'
            port = self._free_port()
            proc = subprocess.Popen(
                [sys.executable, '-B', str(ROOT / 'credit_workday.py'), 'serve',
                 '--database', str(seat_db), '--port', str(port), '--seat', 'left'],
                cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self._wait_health(port)
                status, body = raw_post(f'http://127.0.0.1:{port}', 'credit-desk', {
                    'action': 'read', 'seat': 'left', 'operation': 'sign',
                    'request_id': 'never'})
                self.assertEqual((status, body), (404, {'error': 'unknown_desk_request'}))
                status, body = raw_post(f'http://127.0.0.1:{port}', 'credit-group',
                                        {'group': 'G1'})
                self.assertEqual((status, body), (404, {'error': 'unknown_route'}))
            finally:
                proc.terminate()
                proc.communicate(timeout=15)

            central_db = Path(directory) / 'central.sqlite3'
            central_port = self._free_port()
            proc2 = subprocess.Popen(
                [sys.executable, '-B', str(ROOT / 'credit_workday.py'), 'serve',
                 '--database', str(central_db), '--port', str(central_port)],
                cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                self._wait_health(central_port)
                status, body = raw_post(f'http://127.0.0.1:{central_port}', 'credit-group',
                                        {'group': 'G999'})
                self.assertEqual((status, body), (404, {'error': 'unknown_group'}))
                status, body = raw_post(f'http://127.0.0.1:{central_port}', 'credit-desk', {
                    'action': 'read', 'seat': 'left', 'operation': 'sign', 'request_id': 'x'})
                self.assertEqual((status, body), (404, {'error': 'unknown_route'}))
            finally:
                proc2.terminate()
                proc2.communicate(timeout=15)


if __name__ == '__main__':
    unittest.main(verbosity=2)
