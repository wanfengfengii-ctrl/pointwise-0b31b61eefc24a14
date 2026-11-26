import http.client
import json
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from board.routes import serve_board
from editorial.routes import serve_editorial


class RunningServer:
    def __init__(self, server):
        self.server = server
        self.thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        self.thread.start()

    @property
    def port(self):
        return self.server.server_port

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


@dataclass
class RequestGate:
    method: str
    path: str
    fields: dict
    hold: bool
    drop: bool
    seen: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)
    arrived: threading.Event = field(default_factory=threading.Event)
    returned: threading.Event = field(default_factory=threading.Event)
    status: int | None = None

    def matches(self, method, path, body):
        return method == self.method and path == self.path and all(body.get(k) == v for k, v in self.fields.items())


class Relay:
    def __init__(self):
        self.lock = threading.Lock()
        self.gates = []
        self.inflight = {}
        self.timeline = []
        self.target_port = None
        self.next_number = 1
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _format, *_args):
                pass

            def forward(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                try:
                    body = json.loads(raw) if raw else {}
                except ValueError:
                    body = {}
                number, gate = relay._accept(self.command, self.path, body if isinstance(body, dict) else {})
                try:
                    if gate is not None and gate.hold and not gate.release.wait(10):
                        self.reply(504, b'{"error":"relay_gate_expired"}')
                        return
                    with relay.lock:
                        port = relay.target_port
                    if port is None:
                        self.reply(503, b'{"error":"relay_target_unavailable"}')
                        return
                    headers = {'Content-Type': 'application/json', 'X-Relay-Request': str(number)}
                    try:
                        with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=10)) as conn:
                            conn.request(self.command, self.path, body=raw, headers=headers)
                            response = conn.getresponse()
                            data = response.read()
                    except (OSError, http.client.HTTPException):
                        self.reply(502, b'{"error":"relay_target_disconnected"}')
                        return
                    relay._returned(number, gate, response.status)
                    if gate is not None and gate.drop:
                        self.close_connection = True
                        return
                    self.reply(response.status, data)
                finally:
                    with relay.lock:
                        relay.inflight.pop(number, None)

            def reply(self, status, data):
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = forward
            do_POST = forward

        self.running = RunningServer(ThreadingHTTPServer(('127.0.0.1', 0), Handler))

    @property
    def url(self):
        return f'http://127.0.0.1:{self.running.port}'

    def attach(self, target):
        relay = self
        original = target.RequestHandlerClass

        class ObservedHandler(original):
            def _dispatch(self):
                header = self.headers.get('X-Relay-Request')
                if header is not None:
                    relay._arrived(int(header))
                super()._dispatch()

        target.RequestHandlerClass = ObservedHandler
        with self.lock:
            self.target_port = target.server_port

    def detach(self):
        with self.lock:
            self.target_port = None

    def control(self, method, path, *, fields=None, hold=False, drop=False):
        gate = RequestGate(method, path, fields or {}, hold, drop)
        with self.lock:
            self.gates.append(gate)
        return gate

    def _accept(self, method, path, body):
        with self.lock:
            number = self.next_number
            self.next_number += 1
            gate = next((rule for rule in self.gates if rule.matches(method, path, body)), None)
            if gate is not None:
                self.gates.remove(gate)
            self.inflight[number] = gate
            self.timeline.append((number, 'seen', method, path))
            if gate is not None:
                gate.seen.set()
            return number, gate

    def _arrived(self, number):
        with self.lock:
            self.timeline.append((number, 'arrived'))
            gate = self.inflight.get(number)
            if gate is not None:
                gate.arrived.set()

    def _returned(self, number, gate, status):
        with self.lock:
            self.timeline.append((number, 'returned', status))
            if gate is not None:
                gate.status = status
                gate.returned.set()

    def stop(self):
        with self.lock:
            for gate in self.inflight.values():
                if gate is not None:
                    gate.release.set()
        self.running.stop()


def sample():
    path = Path(__file__).resolve().parents[1] / 'samples' / 'workshop.json'
    return json.loads(path.read_text(encoding='utf-8'))


class Workshop:
    def __init__(self):
        self.temp = TemporaryDirectory()
        self.editorial_db = Path(self.temp.name) / 'editorial.sqlite'
        self.board_db = Path(self.temp.name) / 'board.sqlite'
        self.faults = {}
        self.editorial_link = Relay()
        self.board_link = Relay()
        self.editorial = None
        self.board = None
        self.executor = ThreadPoolExecutor(max_workers=4)

    def restart(self):
        self.stop_services()
        server = serve_editorial(self.editorial_db, port=0)
        self.editorial_link.attach(server)
        self.editorial = RunningServer(server)
        server = serve_board(self.board_db, self.editorial_link.url, port=0, fault_for=self.fault_for)
        self.board_link.attach(server)
        self.board = RunningServer(server)

    def stop_services(self):
        for name, link in (('board', self.board_link), ('editorial', self.editorial_link)):
            service = getattr(self, name)
            if service is not None:
                link.detach()
                service.stop()
                setattr(self, name, None)

    def stop(self):
        self.board_link.stop()
        self.editorial_link.stop()
        self.executor.shutdown()
        self.stop_services()
        self.temp.cleanup()

    def fault_for(self, device_id, panel, row, column):
        return self.faults.get((device_id, panel, row, column))

    def request(self, side, method, path, body=None):
        relay = self.editorial_link if side == 'editorial' else self.board_link
        data = None if body is None else json.dumps(body).encode('utf-8')
        with closing(http.client.HTTPConnection('127.0.0.1', relay.running.port, timeout=25)) as conn:
            conn.request(method, path, body=data, headers={'Content-Type': 'application/json'})
            response = conn.getresponse()
            return response.status, json.load(response)

    def later(self, *args):
        return self.executor.submit(self.request, *args)

    def issue_count(self):
        with closing(sqlite3.connect(self.editorial_db)) as db:
            return db.execute('SELECT count(*) FROM issues').fetchone()[0]

    def physical(self, device_id='sign-1'):
        with closing(sqlite3.connect(self.board_db)) as db, db:
            db.execute('BEGIN')
            device = db.execute('SELECT selected_panel, selections FROM devices WHERE device_id = ?',
                                (device_id,)).fetchone()
            panels = {}
            for panel in ('P', 'Q'):
                cells = db.execute('''SELECT row_number, column_number, text, writes FROM physical_cells
                    WHERE device_id = ? AND panel = ? ORDER BY row_number, column_number''', (device_id, panel))
                prepared = db.execute('''SELECT state, mount_id, error FROM preparations
                    WHERE device_id = ? AND panel = ?''', (device_id, panel)).fetchone()
                panels[panel] = {'cells': [list(row) for row in cells],
                                 'prepared': None if prepared is None else list(prepared)}
            return {'selected': device[0] if device else None, 'selections': device[1] if device else 0,
                    'panels': panels}

    def change_physical_cell(self, text, *, device_id='sign-1', panel='P', row=2, column=1):
        with closing(sqlite3.connect(self.board_db)) as db, db:
            cursor = db.execute('''UPDATE physical_cells SET text = ?
                WHERE device_id = ? AND panel = ? AND row_number = ? AND column_number = ?''',
                (text, device_id, panel, row, column))
            if cursor.rowcount != 1:
                raise AssertionError('the simulated damaged cell must already exist')


class WorkshopCase(unittest.TestCase):
    def setUp(self):
        self.rig = Workshop()
        self.addCleanup(self.rig.stop)
        self.rig.restart()

    def call(self, status, side, method, path, body=None):
        actual_status, result = self.rig.request(side, method, path, body)
        self.assertEqual(actual_status, status, (method, path, result))
        return result

    def register(self, *, columns=1, rows=2, width=3, exhibit='craft', device='sign-1'):
        payload = dict(exhibit_id=exhibit, device_id=device, rows=rows, columns=columns, cell_width=width)
        return self.call(201, 'editorial', 'POST', '/exhibits', payload)

    def draft(self, cells, expected=None, exhibit='craft'):
        return self.call(201, 'editorial', 'POST', f'/exhibits/{exhibit}/drafts',
                         {'expected_revision': expected, 'cells': cells})

    def proof(self, revision, exhibit='craft'):
        return self.call(201, 'editorial', 'POST', f'/exhibits/{exhibit}/proofs', {'draft_revision': revision})

    def sign(self, proof_id, exhibit='craft'):
        return self.call(201, 'editorial', 'POST', f'/exhibits/{exhibit}/issues', {'proof_id': proof_id})

    def publish(self, cells, expected=None, exhibit='craft'):
        draft = self.draft(cells, expected, exhibit)
        return self.sign(self.proof(draft['revision'], exhibit)['proof_id'], exhibit)

    def mount(self, issue_id, panel='P', *, status=201, exhibit='craft'):
        return self.call(status, 'board', 'POST', f'/exhibits/{exhibit}/mount', {'panel': panel, 'issue_id': issue_id})

    def open_show(self, show_id='s1', panel='P', *, status=201):
        return self.call(status, 'board', 'POST', '/exhibits/craft/open', {'show_id': show_id, 'panel': panel})

    def visible(self, status=200):
        return self.call(status, 'board', 'GET', '/exhibits/craft/visible')

    def close_show(self, show_id='s1', *, status=200):
        return self.call(status, 'board', 'POST', '/exhibits/craft/close', {'show_id': show_id})

    def chars(self, panel='P'):
        return [row[2] for row in self.rig.physical()['panels'][panel]['cells']]

    def scenario(self, case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
        self.assertEqual(actual, expected)
        self.assertEqual(downstream_actual, downstream_expected)
        evidence = dict(case_id=case_id, input=inputs, expected=expected, actual=actual,
                        downstream_expected=downstream_expected, downstream_actual=downstream_actual,
                        code_paths=code_paths, oracle=oracle)
        print('POINTWISE_SCENARIO ' + json.dumps(evidence, ensure_ascii=True, sort_keys=True), flush=True)
