"""Start the rehearsal API and collect original receipts for credit examples."""
import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import ProxyHandler, build_opener

from reading.service import RehearsalApplication, make_server, post_json


def make_ready_server(database, port=0):
    server = make_server(RehearsalApplication(database), port)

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
def running_local(database):
    with make_ready_server(database) as server:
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
            "group_inputs_for_fresh_sessions": case_requests(session, actuals)}


def main():
    parser = argparse.ArgumentParser(description="青榆排练谱服务与实唱样例")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--database", required=True)
    serve.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    commands.add_parser("demo")
    args = parser.parse_args()
    if args.command == "demo":
        print(json.dumps(demo(), ensure_ascii=False, indent=2))
        return
    with make_ready_server(args.database, args.port) as server:
        print(f"http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
