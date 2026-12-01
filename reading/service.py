import argparse
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from closing.history import init_closings, read_closing
from closing.seal import seal_closing
from credit import central as credit_central
from credit import desk as credit_desk
from credit.errors import CreditAccepted, CreditError
from edition.catalog import get_current_release, init_catalog
from edition.publisher import issue_edition
from edition.readback import read_release
from edition.sample_library import init_sample_registry, initialize_sample_library, load_sample
from notes.editor import init_cues, mark_cue
from notes.proof import init_proofs, read_proof, refresh_proof
from notes.revision_transfer import transfer_cues
from reading.actuals import init_actuals, report_beat
from reading.issue import issue_ticket, read_ticket
from reading.sessions import init_sessions
from reading.tickets import init_tickets
from score.intake import init_score_intake, read_original_score, register_score
from score.occurrences import init_occurrences
from score.revisions import create_revision, edit_revision, init_revisions, read_revision


class UnknownRoute(ValueError):
    pass


@contextmanager
def _transaction(database, *, write):
    with closing(sqlite3.connect(database, isolation_level=None)) as db:
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('PRAGMA busy_timeout = 5000')
        with db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db


def initialize_storage(database):
    with _transaction(database, write=True) as db:
        for initialize in (init_score_intake, init_revisions, init_occurrences,
                           init_cues, init_proofs, init_catalog, init_sample_registry,
                           init_sessions, init_tickets, init_actuals, init_closings,
                           credit_central.init_credit_storage,
                           credit_desk.init_desk_storage):
            initialize(db)


def _fields(data, *required, optional=()):
    keys = data.keys()
    if not set(required) <= keys or keys - set(required) - set(optional):
        raise ValueError('invalid_request_fields')


def _id(value, prefix, field):
    if type(value) is str and re.fullmatch(prefix + r'[1-9][0-9]{0,18}', value):
        number = int(value[1:])
        if number <= 2**63 - 1:
            return number
    raise ValueError(f'invalid_{field}_id')


class RehearsalApplication:
    def __init__(self, database, seat=None):
        if seat is not None and seat not in ('left', 'right'):
            raise ValueError('invalid_seat')
        self.database = Path(database)
        self.seat = seat
        initialize_storage(self.database)
        self.routes = {
            'edit': self._edit, 'mark': self._mark, 'issue_edition': self._edition,
            'read_ticket': self._ticket, 'report': self._report, 'close': self._close,
            'samples': self._samples,
        }
        if seat is None:
            # 总台：开组、裁决、核回与增强版 /close。
            self.routes.update({
                'credit-group': self._credit_group,
                'credit-verdict': self._credit_verdict,
                'credit-return': self._credit_return,
            })
        else:
            # 签台只办理指定席位的 /credit-desk。
            self.routes['credit-desk'] = self._credit_desk

    def dispatch(self, route, data):
        handler = self.routes.get(route)
        if handler is None:
            raise UnknownRoute('unknown_route')
        if type(data) is not dict:
            raise ValueError('request_must_be_object')
        action = data.get('action')
        read_only = ((route == 'edit' and action in ('read', 'original'))
                     or (route == 'mark' and action == 'proof')
                     or (route == 'issue_edition' and action in ('read', 'current'))
                     or (route == 'read_ticket' and 'ticket' in data)
                     or (route == 'close' and 'closing' in data))
        with _transaction(self.database, write=not read_only) as db:
            return handler(db, data)

    def _edit(self, db, data):
        action = data.get('action')
        if action == 'original':
            _fields(data, 'action', 'score')
            return read_original_score(db, _id(data['score'], 'S', 'score')).view()
        if action == 'register':
            _fields(data, 'action', 'beats', optional=('repeats',))
            original = register_score(db, data['beats'], data.get('repeats', []))
            revision = create_revision(db, original)
            proof = refresh_proof(db, revision)
        else:
            edit_fields = {'split': ('card', 'after'), 'merge': ('card',), 'insert': ('after', 'beat')}
            if action == 'read':
                _fields(data, 'action', 'revision')
            elif type(action) is str and action in edit_fields:
                _fields(data, 'action', 'revision', *edit_fields[action])
            else:
                raise ValueError('invalid_edit_action')
            parent = read_revision(db, _id(data['revision'], 'R', 'revision'))
            if action == 'read':
                revision = parent
                proof = read_proof(db, revision.id)
            else:
                args = {key: data[key] for key in edit_fields[action]}
                revision = edit_revision(db, parent, action, **args)
                transfer_cues(db, parent, revision)
                proof = refresh_proof(db, revision)
        return revision.view() | {'proof': proof.view()}

    def _mark(self, db, data):
        action = data.get('action')
        if action == 'proof':
            _fields(data, 'action', 'revision')
            return read_proof(db, _id(data['revision'], 'R', 'revision')).view()
        if action != 'mark':
            raise ValueError('invalid_mark_action')
        _fields(data, 'action', 'revision', 'start', 'end', 'text')
        revision = read_revision(db, _id(data['revision'], 'R', 'revision'))
        mark_cue(db, revision, data['start'], data['end'], data['text'])
        return refresh_proof(db, revision).view()

    def _edition(self, db, data):
        action = data.get('action')
        if action == 'issue':
            _fields(data, 'action', 'revision')
            release, edition = issue_edition(db, _id(data['revision'], 'R', 'revision'))
            return edition.view(release)
        if action == 'read':
            _fields(data, 'action', 'release')
            release = _id(data['release'], 'E', 'release')
        elif action == 'current':
            _fields(data, 'action')
            release = get_current_release(db)
            if release is None:
                raise ValueError('no_current_release')
        else:
            raise ValueError('invalid_edition_action')
        return read_release(db, release).view(release)

    def _ticket(self, db, data):
        if 'ticket' in data:
            _fields(data, 'ticket')
            return read_ticket(db, _id(data['ticket'], 'T', 'ticket')).view()
        _fields(data, 'session', 'release')
        return issue_ticket(db, data['session'], _id(data['release'], 'E', 'release')).view()

    def _report(self, db, data):
        _fields(data, 'session', 'ticket', 'beat')
        return report_beat(db, data['session'], _id(data['ticket'], 'T', 'ticket'), data['beat']).view()

    def _close(self, db, data):
        if 'closing' in data:
            _fields(data, 'closing')
            record = read_closing(db, _id(data['closing'], 'C', 'closing'))
            view = record.view()
            credits = credit_central.credits_for_closing(db, record.id)
            if credits is not None:
                view['credits'] = credits
            return view
        _fields(data, 'session')
        session = data['session']
        group = credit_central.get_group_for_session(db, session)
        if group is not None:
            signatures = credit_central.returned_signatures(db, group['id'])
            missing = [seat for seat in ('left', 'right') if seat not in signatures]
            if missing:
                return CreditAccepted(202, {'missing': missing})
            record = seal_closing(db, session)
            credit_central.mark_group_closing(db, group['id'], record.id)
            return record.view() | {'credits': {
                'left': signatures['left'], 'right': signatures['right']}}
        return seal_closing(db, session).view()

    def _credit_group(self, db, data):
        if 'group' in data and 'request_id' not in data:
            return credit_central.read_group(db, data)
        return credit_central.open_group(db, data)

    def _credit_verdict(self, db, data):
        if 'verdict' in data and 'request_id' not in data:
            return credit_central.read_verdict(db, data)
        return credit_central.issue_verdict(db, data)

    def _credit_return(self, db, data):
        if 'signature' in data:
            return credit_central.receive_signature(db, data)
        return credit_central.read_return(db, data)

    def _credit_desk(self, db, data):
        return credit_desk.handle_desk(db, data, self.seat)

    def _samples(self, db, data):
        _fields(data)
        return initialize_sample_library(db, lambda sample: self._build_sample(db, sample))

    def _build_sample(self, db, sample):
        draft = self._edit(db, {'action': 'register', 'beats': sample['beats'], 'repeats': sample['repeats']})
        for split in sample['splits']:
            draft = self._edit(db, {'action': 'split', 'revision': draft['revision'], **split})
        cue = sample['cue']
        positions = {(beat['source'], beat['pass_no']): beat['beat'] for beat in draft['beats']}
        self._mark(db, {'action': 'mark', 'revision': draft['revision'], 'text': cue['text'],
                        'start': positions[cue['start_source'], cue['pass_no']],
                        'end': positions[cue['end_source'], cue['pass_no']]})
        issued = self._edition(db, {'action': 'issue', 'revision': draft['revision']})
        return _id(issued['release'], 'E', 'release')


def make_server(application, port=0):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            try:
                size = int(self.headers.get('Content-Length', '0'))
                if size <= 0:
                    raise ValueError('invalid_body_length')
                request = self.rfile.read(size)
                if len(request) != size:
                    raise ValueError('incomplete_body')
                try:
                    data = json.loads(request.decode('utf-8'))
                except (UnicodeError, ValueError) as exc:
                    raise ValueError('invalid_json') from exc
                result = application.dispatch(self.path.removeprefix('/'), data)
                if isinstance(result, CreditAccepted):
                    status, result = result.status, result.payload
                else:
                    status = 200
            except UnknownRoute as exc:
                status, result = 404, {'error': str(exc)}
            except CreditError as exc:
                status, result = exc.status, {'error': exc.code}
            except ValueError as exc:
                status, result = 400, {'error': str(exc)}
            body = json.dumps(result, ensure_ascii=True).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


@contextmanager
def running_server(application):
    with make_server(application) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}'
        finally:
            server.shutdown()
            thread.join()


def post_json(base, route, data):
    request = Request(f'{base}/{route}', data=json.dumps(data).encode('utf-8'),
                      headers={'Content-Type': 'application/json'}, method='POST')
    opener = build_opener(ProxyHandler({}))
    with opener.open(request, timeout=5) as response:
        return json.load(response)


def run_demo():
    sample = load_sample()
    session = '青榆晚排'
    with TemporaryDirectory(prefix='choir-demo-') as directory:
        database = Path(directory) / 'rehearsal.sqlite3'
        with running_server(RehearsalApplication(database)) as base:
            first = post_json(base, 'samples', {})['edition']
            original = post_json(base, 'read_ticket', {'session': session, 'release': first['release']})
            merged = post_json(base, 'edit', {'action': 'merge', 'revision': first['revision'],
                                              'card': sample['merge_card']})
            revised = post_json(base, 'edit', {'action': 'insert', 'revision': merged['revision'],
                                               **sample['insertion']})
            published = post_json(base, 'issue_edition', {'action': 'issue', 'revision': revised['revision']})
            current = post_json(base, 'read_ticket', {'session': session, 'release': published['release']})

        with running_server(RehearsalApplication(database)) as base:
            reopened = post_json(base, 'read_ticket', {'ticket': original['ticket']})
            if reopened != original:
                raise RuntimeError('original_ticket_changed')
            cue = sample['cue']
            sung = {beat['source']: beat['beat'] for beat in reopened['beats']
                    if beat['pass_no'] == cue['pass_no']}
            report = {'session': session, 'ticket': reopened['ticket']}
            first_beat = report | {'beat': sung[cue['start_source']]}
            receipt = post_json(base, 'report', first_beat)
            second = post_json(base, 'report', report | {'beat': sung[cue['end_source']]})
            retry = post_json(base, 'report', first_beat)
            added = next(beat['beat'] for beat in current['beats']
                         if beat['source'] == sample['insertion']['beat']['source'])
            try:
                post_json(base, 'report', report | {'beat': added})
            except HTTPError as exc:
                with exc:
                    rejected = json.load(exc)
                if exc.code != 400 or rejected != {'error': 'beat_outside_ticket'}:
                    raise
            else:
                raise RuntimeError('outside_beat_accepted')
            sealed = post_json(base, 'close', {'session': session})
            reread = post_json(base, 'close', {'closing': sealed['closing']})
            if receipt != retry or sealed != reread:
                raise RuntimeError('saved_result_changed')
    return {'proof': revised['proof'], 'new_ticket': current, 'original_ticket': reopened,
            'receipts': [receipt, second], 'retry': retry, 'rejected': rejected, 'closing': reread}


def main():
    parser = argparse.ArgumentParser(description='青榆社区合唱排练谱')
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--database', required=True)
    serve.add_argument('--port', type=int, default=8765)
    serve.add_argument('--seat', choices=('left', 'right'), default=None,
                       help='席端签台只办理指定席位的 /credit-desk')
    commands.add_parser('demo')
    args = parser.parse_args()
    if args.command == 'demo':
        print(json.dumps(run_demo(), ensure_ascii=False, indent=2))
        return
    with make_server(RehearsalApplication(args.database, seat=args.seat), args.port) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()
