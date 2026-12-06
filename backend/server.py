"""Student Feedback Routing System. Local learning build with fictional data."""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
from secrets import compare_digest, token_hex, token_urlsafe
import sqlite3
import ssl
import threading
import time
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent.parent
BUILD = 'p27-1.0.1'
WEB_CONTENT_TYPES = {
    '.html': 'text/html',
    '.js': 'text/javascript',
    '.mjs': 'text/javascript',
    '.wasm': 'application/wasm',
    '.json': 'application/json',
    '.otf': 'font/otf',
    '.ttf': 'font/ttf',
}
ROUTES = {'Academic': 'Academic Office', 'Facilities': 'Facilities Office',
          'Services': 'Student Services'}
ACCOUNTS = {
    'student': ('student', '', 'demo-student'),
    'student2': ('student', '', 'demo-student-2'),
    'academic': ('coordinator', 'Academic Office', 'academic'),
    'facilities': ('coordinator', 'Facilities Office', 'facilities'),
    'services': ('coordinator', 'Student Services', 'services'),
    'reviewer': ('reviewer', 'Academic Office', 'reviewer'),
    'admin': ('admin', '', 'admin')
}
TRANSITIONS = {'routed': 'acknowledged', 'acknowledged': 'responded',
               'responded': 'closed'}
LOCK = threading.RLock()
SESSIONS = {}
LOGIN_FAILURES = {}
DB_PATH = ROOT / 'backend/feedback.db'
CONFIG = ROOT / 'backend/accounts.local.json'
STATIC = ROOT / 'frontend/build/web'
TIMER = 2
REMINDER = 30
ESCALATION = 60
TTL = 1800
DEMO_CONTROLS = False
CREDENTIALS = {}
BODY_LIMIT = 8192


@contextmanager
def database():
    with LOCK:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()


def initialize():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database() as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS feedback(
                id INTEGER PRIMARY KEY, owner TEXT, category TEXT, message TEXT,
                office TEXT, status TEXT, response TEXT DEFAULT '', created REAL,
                reminded INTEGER DEFAULT 0, escalated INTEGER DEFAULT 0,
                mode TEXT, attempts INTEGER DEFAULT 0, delivery TEXT DEFAULT 'pending',
                next_attempt REAL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS logs(
                id INTEGER PRIMARY KEY, feedback_id INTEGER, event TEXT, at REAL);
            CREATE INDEX IF NOT EXISTS feedback_office ON feedback(office, id);
            CREATE INDEX IF NOT EXISTS feedback_owner ON feedback(owner, id);
            CREATE INDEX IF NOT EXISTS audit_case ON logs(feedback_id, id);
        """)
        if 'next_attempt' not in {r['name'] for r in conn.execute('PRAGMA table_info(feedback)')}:
            conn.execute('ALTER TABLE feedback ADD COLUMN next_attempt REAL DEFAULT 0')


def digest(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                          n=16384, r=8, p=1).hex()


def provision():
    passwords = {name: token_urlsafe(12) for name in ACCOUNTS}
    entries = {}
    for name, password in passwords.items():
        salt = token_hex(16)
        entries[name] = {'salt': salt, 'hash': digest(password, salt)}
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(CONFIG, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as output:
        json.dump(entries, output, indent=2)
    for name, password in passwords.items():
        print(f'{name:12} {password}')
    print('Keep these local demo passwords out of evidence and Git.')


def audit(conn, case_id, event, at=None):
    conn.execute('INSERT INTO logs(feedback_id,event,at) VALUES(?,?,?)',
                 (case_id, event, at or time.time()))


def worker():
    now = time.time()
    with database() as conn:
        rows = conn.execute("""
            SELECT * FROM feedback WHERE
            (delivery='pending' AND next_attempt<=?) OR
            (status IN ('routed','acknowledged') AND (
                (reminded=0 AND created<=?) OR (escalated=0 AND created<=?)))
        """, (now, now - REMINDER, now - ESCALATION)).fetchall()
        for row in rows:
            case_id = row['id']
            if row['delivery'] == 'pending' and row['next_attempt'] <= now:
                attempt = row['attempts'] + 1
                success = row['mode'] == 'normal' or (row['mode'] == 'transient' and attempt >= 2)
                state = 'delivered' if success else 'manual_review' if attempt >= 3 else 'pending'
                conn.execute('UPDATE feedback SET attempts=?,delivery=?,next_attempt=? WHERE id=?',
                             (attempt, state, now + TIMER * attempt, case_id))
                event = {'pending': 'delivery_retry_scheduled', 'delivered': 'delivery_confirmed',
                         'manual_review': 'delivery_manual_review'}[state]
                audit(conn, case_id, f'{event}_attempt_{attempt}', now)
            if row['status'] in ('routed', 'acknowledged'):
                for field, age, event in (('reminded', REMINDER, 'response_reminder'),
                                          ('escalated', ESCALATION, 'unresolved_escalation')):
                    if not row[field] and now - row['created'] >= age:
                        conn.execute(f'UPDATE feedback SET {field}=1 WHERE id=?', (case_id,))
                        audit(conn, case_id, event, now)


def worker_loop():
    while True:
        time.sleep(TIMER)
        try:
            worker()
        except sqlite3.Error:
            print(json.dumps({'event': 'worker_storage_error', 'at': time.time()}), flush=True)


class RequestError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def message(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not 5 <= len(value.strip()) <= 500:
        raise RequestError(400, 'Use 5 to 500 characters.')
    return value.strip()


def scope(account):
    role, office, owner = account
    if role == 'student':
        return 'owner=?', (owner,)
    if role == 'admin':
        return '1=1', ()
    return 'office=?', (office,)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, status, content, kind='application/json', cache='no-store'):
        payload = content if isinstance(content, bytes) else json.dumps(content, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self.dispatch()

    def do_POST(self):
        self.dispatch()

    def do_PATCH(self):
        self.dispatch()

    def dispatch(self):
        path = urlsplit(self.path).path
        try:
            if path.startswith('/api/'):
                status, data = self.api(path[4:])
                return self.respond(status, data)
            if self.command != 'GET':
                raise RequestError(405, 'Method is unavailable.')
            file = (STATIC / (unquote(path).lstrip('/') or 'index.html')).resolve()
            if not file.is_relative_to(STATIC) or not file.is_file():
                raise RequestError(404, 'Build the Flutter Web frontend or open /api/health.')
            kind = WEB_CONTENT_TYPES.get(file.suffix.lower())
            if kind is None:
                kind = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
            return self.respond(200, file.read_bytes(), kind)
        except RequestError as problem:
            return self.respond(problem.status, {'error': problem.message})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (sqlite3.Error, OSError):
            return self.respond(503, {'error': 'Service temporarily unavailable.'})

    def read_json(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length > BODY_LIMIT:
                raise RequestError(413, 'Request is too large.')
            if length < 0:
                raise ValueError()
            body = json.loads(self.rfile.read(length) or b'{}')
        except (ValueError, UnicodeDecodeError) as error:
            raise RequestError(400, 'Provide valid JSON.') from error
        if not isinstance(body, dict):
            raise RequestError(400, 'Provide a JSON object.')
        return body

    def login(self, body):
        name, password = body.get('username'), body.get('password')
        if not isinstance(name, str) or not isinstance(password, str) or len(name) > 64 or len(password) > 128:
            raise RequestError(401, 'Invalid sign-in details.')
        now = time.time()
        address = self.client_address[0]
        with LOCK:
            for key, info in list(LOGIN_FAILURES.items()):
                if info[0] <= now:
                    del LOGIN_FAILURES[key]
            limit, attempts = LOGIN_FAILURES.get(address, (now + 30, 0))
            if attempts >= 10:
                raise RequestError(429, 'Try signing in again in 30 seconds.')
        entry = CREDENTIALS.get(name)
        salt = entry['salt'] if entry else '00' * 16
        candidate = digest(password, salt)
        with LOCK:
            if not entry or not compare_digest(candidate, entry['hash']):
                limit, attempts = LOGIN_FAILURES.get(address, (now + 30, 0))
                LOGIN_FAILURES[address] = (limit, attempts + 1)
                raise RequestError(401, 'Invalid sign-in details.')
            for token, session in list(SESSIONS.items()):
                if session[1] <= now:
                    del SESSIONS[token]
            token = token_urlsafe(32)
            SESSIONS[token] = (ACCOUNTS[name], now + TTL)
        role, office, _ = ACCOUNTS[name]
        return 200, {'token': token, 'role': role, 'office': office, 'user': name,
                     'demo_controls': DEMO_CONTROLS}

    def api(self, path):
        method = self.command
        if (method, path) == ('GET', '/health'):
            with database() as conn:
                conn.execute('SELECT 1 FROM feedback LIMIT 1').fetchone()
            return 200, {'ok': True, 'build': BUILD, 'database': 'SQLite',
                         'worker_interval_seconds': TIMER}
        if (method, path) == ('POST', '/login'):
            return self.login(self.read_json())
        token = self.headers.get('Authorization', '').removeprefix('Bearer ')
        with LOCK:
            session = SESSIONS.get(token)
            if session and session[1] <= time.time():
                del SESSIONS[token]
                session = None
        if not session:
            raise RequestError(401, 'Sign in to continue.')
        account, _ = session
        role, _, owner = account
        where, params = scope(account)
        if (method, path) == ('POST', '/logout'):
            with LOCK:
                SESSIONS.pop(token, None)
            return 200, {'ok': True}
        if (method, path) == ('POST', '/worker/run'):
            if role != 'admin':
                raise RequestError(403, 'Administrator access required.')
            worker()
            return 200, {'ok': True}

        data = self.read_json() if method in ('POST', 'PATCH') else {}
        with database() as conn:
            if path == '/feedback' and method == 'GET':
                rows = conn.execute(f"""
                    SELECT id,category,message,office,status,response,created,reminded,
                           escalated,attempts,delivery FROM feedback
                    WHERE {where} ORDER BY id DESC LIMIT 200
                """, params)
                return 200, [dict(row) for row in rows]
            if path == '/feedback' and method == 'POST':
                if role != 'student':
                    raise RequestError(403, 'Student access required.')
                category, mode = data.get('category'), data.get('mode', 'normal')
                if not isinstance(category, str) or category not in ROUTES:
                    raise RequestError(400, 'Choose a valid category.')
                if mode not in ('normal', 'transient', 'permanent') or (mode != 'normal' and not DEMO_CONTROLS):
                    raise RequestError(400, 'Invalid delivery mode.')
                content = message(data, 'message')
                case_id = conn.execute("""
                    INSERT INTO feedback(owner,category,message,office,status,created,mode)
                    VALUES (?,?,?,?,'routed',?,?)
                """, (owner, category, content, ROUTES[category], time.time(), mode)).lastrowid
                audit(conn, case_id, 'classified_and_routed')
                return 201, {'id': case_id, 'office': ROUTES[category], 'status': 'routed'}
            if path == '/summary' and method == 'GET':
                rows = conn.execute(f"""
                    SELECT category,count(*) AS total,sum(escalated) AS escalated,
                        sum(status='closed') AS closed,sum(delivery='manual_review') AS manual
                    FROM feedback WHERE {where} GROUP BY category
                """, params).fetchall()
                return 200, {'total': sum(row['total'] for row in rows),
                             'closed': sum(row['closed'] for row in rows),
                             'escalated': sum(row['escalated'] for row in rows),
                             'manual': sum(row['manual'] for row in rows),
                             'by_category': {key: next((row['total'] for row in rows if row['category'] == key), 0)
                                             for key in ROUTES}}
            if path == '/logs' and method == 'GET':
                if role != 'admin':
                    raise RequestError(403, 'Administrator access required.')
                return 200, [dict(row) for row in conn.execute('SELECT * FROM logs ORDER BY id DESC LIMIT 100')]
            parts = path.strip('/').split('/')
            if len(parts) in (2, 3) and parts[0] == 'feedback' and parts[1].isdigit() and len(parts[1]) <= 18:
                return self.case(conn, method, parts, data, role, where, params)
        raise RequestError(404, 'Route unavailable.')

    def case(self, conn, method, parts, data, role, where, params):
        case_id = int(parts[1])
        row = conn.execute(f'SELECT * FROM feedback WHERE id=? AND ({where})',
                           (case_id, *params)).fetchone()
        if not row:
            raise RequestError(403, 'Case unavailable for this account.')
        if len(parts) == 3 and parts[2] == 'audit' and method == 'GET':
            return 200, [dict(event) for event in conn.execute(
                'SELECT event,at FROM logs WHERE feedback_id=? ORDER BY id', (case_id,))]
        if len(parts) == 3 and parts[2] == 'resolve' and method == 'POST':
            if role != 'admin':
                raise RequestError(403, 'Administrator access required.')
            if row['delivery'] != 'manual_review':
                raise RequestError(409, 'Case is outside the manual review queue.')
            conn.execute("UPDATE feedback SET delivery='manual_resolved' WHERE id=?", (case_id,))
            audit(conn, case_id, 'delivery_manually_resolved')
            return 200, {'delivery': 'manual_resolved'}
        if len(parts) != 2 or method != 'PATCH':
            raise RequestError(404, 'Route unavailable.')
        if role not in ('admin', 'coordinator'):
            raise RequestError(403, 'Coordinator or administrator access required.')
        target = data.get('status')
        if not TRANSITIONS.get(row['status']) or TRANSITIONS[row['status']] != target:
            raise RequestError(409, 'Complete the current step first.')
        response = message(data, 'response') if target == 'responded' else row['response']
        conn.execute('UPDATE feedback SET status=?,response=? WHERE id=?', (target, response, case_id))
        audit(conn, case_id, target)
        return 200, {'status': target}


def main():
    global DB_PATH, CONFIG, STATIC, CREDENTIALS, DEMO_CONTROLS, REMINDER, ESCALATION, TTL
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--setup-demo', action='store_true')
    parser.add_argument('--demo-controls', action='store_true')
    parser.add_argument('--port', type=int, default=8097)
    parser.add_argument('--db', type=Path, default=DB_PATH)
    parser.add_argument('--accounts', type=Path, default=CONFIG)
    parser.add_argument('--web', type=Path, default=STATIC)
    parser.add_argument('--cert', type=Path)
    parser.add_argument('--key', type=Path)
    args = parser.parse_args()
    CONFIG, DB_PATH, STATIC = args.accounts.resolve(), args.db.resolve(), args.web.resolve()
    if args.setup_demo:
        try:
            provision()
        except FileExistsError:
            parser.error('Account file exists. Use a new --accounts path to provision another demo.')
        return
    if bool(args.cert) != bool(args.key):
        parser.error('Supply both --cert and --key.')
    if not CONFIG.is_file():
        parser.error('Run backend/server.py --setup-demo first.')
    CREDENTIALS = json.loads(CONFIG.read_text(encoding='utf-8'))
    if set(CREDENTIALS) != set(ACCOUNTS):
        parser.error('Account file does not match the expected demo accounts.')
    DEMO_CONTROLS = args.demo_controls
    if DEMO_CONTROLS:
        REMINDER = int(os.getenv('P27_DEMO_REMINDER', '30'))
        ESCALATION = int(os.getenv('P27_DEMO_ESCALATION', '60'))
        TTL = int(os.getenv('P27_DEMO_TTL', '1800'))
        if not 0 < REMINDER < ESCALATION or TTL <= 0:
            parser.error('Demo thresholds must satisfy 0 < reminder < escalation and TTL > 0.')
    initialize()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    scheme = 'http'
    if args.cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(args.cert, args.key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        scheme = 'https'
    threading.Thread(target=worker_loop, daemon=True).start()
    print(f'{BUILD}   {scheme}://127.0.0.1:{args.port}   SQLite', flush=True)
    server.serve_forever()


if __name__ == '__main__':
    main()
