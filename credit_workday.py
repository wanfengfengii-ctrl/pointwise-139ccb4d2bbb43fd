"""Start the rehearsal API and collect original receipts for credit examples."""
import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from reading.service import RehearsalApplication, make_server, post_json


def post_json_status(base, route, data):
    """POST JSON 并返回 (HTTP 状态码, 响应 JSON)，不把 4xx/5xx 抛成异常。"""
    request = Request(f'{base}/{route}', data=json.dumps(data).encode('utf-8'),
                      headers={'Content-Type': 'application/json'}, method='POST')
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)


def make_ready_server(database, port=0, seat=None):
    server = make_server(RehearsalApplication(database, seat=seat), port)

    class Handler(server.RequestHandlerClass):
        def do_GET(self):
            if self.path != "/health":
                self.send_error(404)
                return
            body = json.dumps({"ready": True}).encode("ascii")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server.RequestHandlerClass = Handler
    return server


@contextmanager
def running_local(database, seat=None):
    with make_ready_server(database, seat=seat) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            opener = build_opener(ProxyHandler({}))
            with opener.open(f"{base}/health", timeout=5) as response:
                if response.status != 200 or json.load(response) != {"ready": True}:
                    raise RuntimeError("readiness_check_failed")
            yield base
        finally:
            server.shutdown()
            worker.join()


def seed_actuals(base, session, count=3):
    release = post_json(base, "samples", {})["edition"]["release"]
    actuals = []
    for _ in range(count):
        ticket = post_json(base, "read_ticket", {"session": session, "release": release})
        request = {"session": session, "ticket": ticket["ticket"],
                   "beat": ticket["beats"][0]["beat"]}
        actual = post_json(base, "report", request)
        if post_json(base, "report", request) != actual:
            raise RuntimeError("original_receipt_changed_on_retry")
        actuals.append(actual)
    if len({item["receipt"] for item in actuals}) != count:
        raise RuntimeError("separate_tickets_lost_receipts")
    return actuals


def case_requests(session, actuals):
    a, b, c = (item["receipt"] for item in actuals)
    candidates = {
        "earliest_collision": ([a, b], [a, b, c]),
        "switching_receipt": ([a, c], [b, c]),
        "joint_conflict": ([a, b], [a, b]),
        "one_branch_missing": ([b, c], [a]),
    }
    return {name: {"session": session, "request_id": name,
                   "left": left, "right": right, "review": [a, b]}
            for name, (left, right) in candidates.items()}


def _start_named(directory, name, seat=None):
    database = Path(directory) / f'{name}.sqlite3'
    server = make_ready_server(database, 0, seat=seat)
    worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
    worker.start()
    base = f'http://127.0.0.1:{server.server_port}'
    opener = build_opener(ProxyHandler({}))
    with opener.open(f'{base}/health', timeout=5) as response:
        if response.status != 200 or json.load(response) != {'ready': True}:
            raise RuntimeError('readiness_check_failed')
    return database, server, worker, base


def _stop_named(server, worker):
    server.shutdown()
    worker.join(timeout=5)


def credit_live_check():
    """按 CREDIT.md 的现场核对脚本，真实调用总台与两席签台展示签办和结课。

    使用三个独立数据库、三个环回服务：总台不开席端路由，两席签台各自独立。
    """
    observations = {}
    with TemporaryDirectory(prefix='choir-credit-live-') as directory:
        _central_db, central_srv, central_worker, central = _start_named(directory, 'central')
        _left_db, left_srv, left_worker, left_desk = _start_named(directory, 'left', 'left')
        _right_db, right_srv, right_worker, right_desk = _start_named(directory, 'right', 'right')
        try:
            # —— 第一现场：候选第二行 left=[a,c] right=[b,c] review=[a,b]，作废 a ——
            session_a = '双席现场-作废a'
            release = post_json(central, 'samples', {})['edition']['release']
            actuals_a = seed_actuals(central, session_a, count=3)
            a, b, c = (item['receipt'] for item in actuals_a)
            extra_ticket = post_json(central, 'read_ticket',
                                     {'session': session_a, 'release': release})
            extra = post_json(central, 'report', {
                'session': session_a, 'ticket': extra_ticket['ticket'],
                'beat': extra_ticket['beats'][0]['beat']})
            d = extra['receipt']
            observations['first_scene'] = {
                'session': session_a, 'original_receipts': [a, b, c, d],
                'candidate_row': {'left': [a, c], 'right': [b, c], 'review': [a, b]},
            }

            opened = post_json(central, 'credit-group', {
                'session': session_a, 'request_id': 'open-live-1',
                'left': [a, c], 'right': [b, c], 'review': [a, b]})
            group = opened['group']
            assert opened['left'] == [a, c] and opened['right'] == [b, c]
            assert opened['review'] == [a, b]
            assert opened['orders']['left']['seat'] == 'left'
            assert opened['orders']['right']['seat'] == 'right'
            assert post_json(central, 'credit-group', {'group': group}) == opened

            verdict_a = post_json(central, 'credit-verdict', {
                'group': group, 'request_id': 'judge-live-a', 'discarded': a})
            assert verdict_a == {'group': group, 'verdict': 'V1', 'discarded': a}
            assert post_json(central, 'credit-verdict', {'verdict': 'V1'}) == verdict_a

            post_json(left_desk, 'credit-desk', {
                'action': 'install', 'seat': 'left', 'request_id': 'load-live-left',
                'order': opened['orders']['left']})
            post_json(right_desk, 'credit-desk', {
                'action': 'install', 'seat': 'right', 'request_id': 'load-live-right',
                'order': opened['orders']['right']})

            sig_left = post_json(left_desk, 'credit-desk', {
                'action': 'sign', 'seat': 'left', 'group': group,
                'request_id': 'sign-live-left', 'verdict': verdict_a})
            sig_right = post_json(right_desk, 'credit-desk', {
                'action': 'sign', 'seat': 'right', 'group': group,
                'request_id': 'sign-live-right', 'verdict': verdict_a})
            assert sig_left['seat'] == 'left' and sig_left['verdict'] == 'V1'
            assert sig_right['seat'] == 'right' and sig_right['verdict'] == 'V1'
            # 作废 a 时：领唱抵 c，声部抵 b，且两席不同原执。
            assert sig_left['receipt'] == c, sig_left
            assert sig_right['receipt'] == b, sig_right
            assert sig_left['receipt'] != sig_right['receipt']
            source_c = next(item for item in actuals_a if item['receipt'] == c)
            source_b = next(item for item in actuals_a if item['receipt'] == b)
            assert (sig_left['ticket'], sig_left['beat']) == (source_c['ticket'], source_c['beat'])
            assert (sig_right['ticket'], sig_right['beat']) == (source_b['ticket'], source_b['beat'])
            observations['first_scene']['signatures_discard_a'] = {
                'left_offsets': sig_left['receipt'], 'right_offsets': sig_right['receipt'],
                'left_signature': sig_left, 'right_signature': sig_right}

            # 重开左席签台（同一库文件），原号重投领回相同签件。
            _stop_named(left_srv, left_worker)
            _left_db, left_srv, left_worker, left_desk = _start_named(directory, 'left', 'left')
            replayed_left = post_json(left_desk, 'credit-desk', {
                'action': 'sign', 'seat': 'left', 'group': group,
                'request_id': 'sign-live-left', 'verdict': verdict_a})
            assert replayed_left == sig_left
            read_left = post_json(left_desk, 'credit-desk', {
                'action': 'read', 'seat': 'left', 'operation': 'sign',
                'request_id': 'sign-live-left'})
            assert read_left == sig_left
            read_load = post_json(left_desk, 'credit-desk', {
                'action': 'read', 'seat': 'left', 'operation': 'install',
                'request_id': 'load-live-left'})
            assert read_load == opened['orders']['left']

            # 乱序核回：先交右席，结课只欠 left（HTTP 202）。
            return_right = post_json(central, 'credit-return', {
                'group': group, 'request_id': 'receive-live-right', 'signature': sig_right})
            assert return_right == {'group': group, 'seat': 'right', 'signature': sig_right}
            status, pending = post_json_status(central, 'close', {'session': session_a})
            assert status == 202 and pending == {'missing': ['left']}, (status, pending)
            observations['first_scene']['close_after_right_return'] = {
                'status': status, 'body': pending}

            return_left = post_json(central, 'credit-return', {
                'group': group, 'request_id': 'receive-live-left', 'signature': sig_left})
            assert return_left == {'group': group, 'seat': 'left', 'signature': sig_left}
            sealed = post_json(central, 'close', {'session': session_a})
            reread = post_json(central, 'close', {'closing': sealed['closing']})
            assert sealed == reread
            assert [entry['receipt'] for entry in sealed['entries']] == [a, b, c, d]
            assert sealed['credits']['left'] == sig_left
            assert sealed['credits']['right'] == sig_right
            observations['first_scene']['sealed_closing'] = {
                'closing': sealed['closing'],
                'entry_receipts': [entry['receipt'] for entry in sealed['entries']],
                'credits': sealed['credits']}

            # 错投真实原件：右席签件换核回办理号再投 → 409；跨组签件投本组 → 409。
            mis_status, mis_body = post_json_status(central, 'credit-return', {
                'group': group, 'request_id': 'receive-mis-right', 'signature': sig_right})
            assert mis_status == 409 and mis_body == {'error': 'seat_already_returned'}, mis_body

            # —— 第二现场：同输入裁决作废 b，观察 c 改归声部 ——
            session_b = '双席现场-作废b'
            actuals_b = seed_actuals(central, session_b, count=3)
            a2, b2, c2 = (item['receipt'] for item in actuals_b)
            opened_b = post_json(central, 'credit-group', {
                'session': session_b, 'request_id': 'open-live-2',
                'left': [a2, c2], 'right': [b2, c2], 'review': [a2, b2]})
            group_b = opened_b['group']
            verdict_b = post_json(central, 'credit-verdict', {
                'group': group_b, 'request_id': 'judge-live-b', 'discarded': b2})
            post_json(left_desk, 'credit-desk', {
                'action': 'install', 'seat': 'left', 'request_id': 'load-live-left-2',
                'order': opened_b['orders']['left']})
            post_json(right_desk, 'credit-desk', {
                'action': 'install', 'seat': 'right', 'request_id': 'load-live-right-2',
                'order': opened_b['orders']['right']})
            sig_left_b = post_json(left_desk, 'credit-desk', {
                'action': 'sign', 'seat': 'left', 'group': group_b,
                'request_id': 'sign-live-left-2', 'verdict': verdict_b})
            sig_right_b = post_json(right_desk, 'credit-desk', {
                'action': 'sign', 'seat': 'right', 'group': group_b,
                'request_id': 'sign-live-right-2', 'verdict': verdict_b})
            assert sig_left_b['receipt'] == a2, sig_left_b
            assert sig_right_b['receipt'] == c2, sig_right_b
            observations['second_scene_discard_b'] = {
                'session': session_b, 'original_receipts': [a2, b2, c2],
                'verdict': verdict_b,
                'left_offsets': sig_left_b['receipt'],
                'right_offsets': sig_right_b['receipt'],
                'left_signature': sig_left_b, 'right_signature': sig_right_b}

            # 跨组错投 G2 左席签件到 G1 核回 → 409，原已受理首签仍按号可查。
            cross_status, cross_body = post_json_status(central, 'credit-return', {
                'group': group, 'request_id': 'receive-mis-cross', 'signature': sig_left_b})
            assert cross_status == 409 and cross_body == {'error': 'cross_group'}, cross_body
            assert post_json(central, 'credit-return', {
                'group': group, 'request_id': 'receive-live-left'}) == return_left
            assert post_json(central, 'credit-return', {
                'group': group, 'request_id': 'receive-live-right'}) == return_right
            # 串席：把右席组单交给左席签台且声明 seat=right → 409。
            seat_status, seat_body = post_json_status(left_desk, 'credit-desk', {
                'action': 'install', 'seat': 'right', 'request_id': 'load-wrong-seat',
                'order': opened_b['orders']['right']})
            assert seat_status == 409 and seat_body == {'error': 'seat_mismatch'}, seat_body

            post_json(central, 'credit-return', {
                'group': group_b, 'request_id': 'receive-b-left', 'signature': sig_left_b})
            post_json(central, 'credit-return', {
                'group': group_b, 'request_id': 'receive-b-right', 'signature': sig_right_b})
            sealed_b = post_json(central, 'close', {'session': session_b})
            assert [entry['receipt'] for entry in sealed_b['entries']] == [a2, b2, c2]
            assert sealed_b['credits']['left'] == sig_left_b
            assert sealed_b['credits']['right'] == sig_right_b
            observations['second_scene_discard_b']['sealed_closing'] = {
                'closing': sealed_b['closing'],
                'entry_receipts': [entry['receipt'] for entry in sealed_b['entries']]}
        finally:
            for server, worker in ((central_srv, central_worker),
                                   (left_srv, left_worker),
                                   (right_srv, right_worker)):
                _stop_named(server, worker)
    observations['result'] = 'PASS'
    return observations


def demo():
    session = "双席复核素材"
    with TemporaryDirectory(prefix="choir-credit-") as directory:
        database = Path(directory) / "rehearsal.sqlite3"
        with running_local(database) as base:
            actuals = seed_actuals(base, session)
            before = post_json(base, "close", {"session": session})
        with running_local(database) as base:
            saved = post_json(base, "close", {"closing": before["closing"]})
        expected = [item["receipt"] for item in actuals]
        if before != saved or [entry["receipt"] for entry in saved["entries"]] != expected:
            raise RuntimeError("original_closing_lost_receipts")
    return {"original_receipts": actuals, "ordinary_closing": saved,
            "group_inputs_for_fresh_sessions": case_requests(session, actuals),
            "dual_seat_live_check": credit_live_check()}


def main():
    parser = argparse.ArgumentParser(description="青榆排练谱服务与实唱样例")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--database", required=True)
    serve.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--seat", choices=("left", "right"), default=None,
                       help="席端签台只办理指定席位的 /credit-desk")
    commands.add_parser("demo")
    args = parser.parse_args()
    if args.command == "demo":
        print(json.dumps(demo(), ensure_ascii=False, indent=2))
        return
    with make_ready_server(args.database, args.port, seat=args.seat) as server:
        print(f"http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
