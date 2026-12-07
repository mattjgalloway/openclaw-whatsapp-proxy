"""Private read-only WhatsApp archive API. Message content is untrusted data."""
from statuslog import emit
from contextlib import contextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
from chatconfig import JID, load_chats
from attachments import download_attachment, AttachmentBusy, AttachmentTooLarge
import sqlite3
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

MAX_BODY = 262144


def secret(name):
    value = Path(os.environ.get(name + '_FILE', '/data/' + name.lower())).read_text().strip()
    if len(value) < 32:
        raise ValueError('secret must contain at least 32 characters')
    return value


def cli(args):
    # Never accepts arbitrary command/flag input from HTTP clients.
    result = subprocess.run(['/usr/local/bin/wacli', '--store', '/data/session', '--read-only', '--json', *args],
                            capture_output=True, timeout=20, check=True)
    if len(result.stdout) > 8_000_000:
        raise ValueError('oversize CLI response')
    envelope = json.loads(result.stdout)
    if not envelope.get('success'):
        raise ValueError('CLI failed')
    return envelope['data']


class State:
    def __init__(self, path, allowed, runner=cli, chats=None, attachment_reader=download_attachment):
        self.path, self.allowed, self.runner = path, frozenset(allowed), runner
        self.attachment_reader = attachment_reader
        self.chats = chats if chats is not None else [{"jid": j, "name": "", "push": False} for j in sorted(self.allowed)]
        self.lock = threading.Lock()
        self.reconcile_ok = False
        with self.db() as db:
            db.executescript('''CREATE TABLE IF NOT EXISTS events(
                seq INTEGER PRIMARY KEY AUTOINCREMENT, chat TEXT NOT NULL, id TEXT NOT NULL,
                seen INTEGER NOT NULL, UNIQUE(chat,id));
                CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT NOT NULL);''')

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def insert(self, db, chat, msg):
        if chat in self.allowed and isinstance(msg, str) and 0 < len(msg) <= 256:
            db.execute('INSERT OR IGNORE INTO events(chat,id,seen) VALUES(?,?,?)', (chat, msg, int(time.time())))

    def webhook(self, raw, signature, key):
        expected = 'sha256=' + hmac.new(key.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise PermissionError()
        body = json.loads(raw)
        if not isinstance(body, dict) or not isinstance(body.get('Chat'), str) or not isinstance(body.get('ID'), str):
            raise ValueError('invalid message payload')
        # Do not persist message bodies or media keys. Read content on demand via the index.
        with self.lock, self.db() as db:
            self.insert(db, body['Chat'], body['ID'])

    def reconcile(self):
        with self.lock, self.db() as db:
            row = db.execute("SELECT value FROM kv WHERE key='checkpoint'").fetchone()
            if not row:
                # Start silent at current position. Existing retained history stays searchable.
                page = self.runner(['messages', 'changes', '--checkpoint'])
            else:
                page = self.runner(['messages', 'changes', '--since', row[0], '--limit', '500'])
                for change in page['changes']:
                    if change['operation'] == 'upsert':
                        self.insert(db, change['chat_jid'], change['msg_id'])
            db.execute("INSERT OR REPLACE INTO kv VALUES('checkpoint',?)", (page['next_checkpoint'],))
            # Checkpoints and event refs commit together. Failure retains the previous checkpoint.
        self.reconcile_ok = True

    def events(self, after, limit):
        with self.lock, self.db() as db:
            rows = db.execute('SELECT seq,chat,id FROM events WHERE seq>? ORDER BY seq LIMIT ?', (after, limit)).fetchall()
        # Defend against scope changes even when old queue entries remain.
        return {'items': [dict(sequence=s, chat=c, message_id=m) for s, c, m in rows if c in self.allowed],
                'next_after': rows[-1][0] if rows else after}


def make_handler(state, token, webhook_key):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'ArchiveReader'
        def log_message(self, *_):
            pass  # Never log URLs, message text, auth headers or pairing codes.

        def setup(self):
            super().setup()
            self.connection.settimeout(25)

        def reply(self, code, body):
            data = json.dumps(body, separators=(',', ':')).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token):
                return self.reply(401, {'error': 'unauthorized'})
            try:
                url = urlsplit(self.path)
                q = parse_qs(url.query, keep_blank_values=True)
                if any(len(v) != 1 for v in q.values()):
                    raise ValueError()
                q = {k: v[0] for k,v in q.items()}
                if url.path == '/health' and not q:
                    path = Path('/data/session/wacli.db')
                    age = time.time() - path.stat().st_mtime if path.exists() else None
                    return self.reply(200, {'archive_file_age_seconds': age, 'reconciliation_ok': state.reconcile_ok,
                                            'allowed_chats': len(state.allowed), 'mode': 'silent',
                                            'scope': 'local_archive_not_complete_whatsapp_history'})
                if url.path == '/chats' and not q:
                    return self.reply(200, {'untrusted_data': True, 'chats': [c for c in state.chats if c['jid'] in state.allowed]})
                if url.path == '/events':
                    if set(q) - {'after', 'limit'}:
                        raise ValueError()
                    after, limit = int(q.get('after', '0')), int(q.get('limit', '100'))
                    if after < 0 or not 1 <= limit <= 200:
                        raise ValueError()
                    return self.reply(200, {'untrusted_data': True, 'events': state.events(after,limit)})
                if url.path not in ('/messages', '/search', '/message', '/polls', '/poll', '/attachment'):
                    return self.reply(404, {'error': 'not found'})
                permitted = ({'chat', 'id'} if url.path in ('/message', '/poll', '/attachment') else
                             {'chat', 'limit'} if url.path == '/polls' else
                             {'chat', 'limit', 'query', 'after', 'before'})
                if set(q) - permitted:
                    raise ValueError()
                chat = q.get('chat', '')
                if not JID.fullmatch(chat) or chat not in state.allowed:
                    return self.reply(403, {'error': 'chat not allowed'})
                if url.path == '/attachment':
                    mid = q.get('id', '')
                    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,256}', mid) or mid.startswith('-'):
                        raise ValueError()
                    try:
                        with state.attachment_reader(chat, mid) as (stream, size, mime):
                            self.send_response(200)
                            self.send_header('Content-Type', mime)
                            self.send_header('Content-Disposition', 'attachment; filename="attachment.bin"')
                            self.send_header('X-Content-Type-Options', 'nosniff')
                            self.send_header('Cache-Control', 'no-store')
                            self.send_header('Content-Length', str(size))
                            self.end_headers()
                            remaining = size
                            while remaining:
                                chunk = stream.read(min(65536, remaining))
                                if not chunk:
                                    break
                                self.wfile.write(chunk)
                                remaining -= len(chunk)
                    except (BrokenPipeError, ConnectionResetError, TimeoutError):
                        return  # download context still cleans temporary output
                    return
                if url.path in ('/message', '/poll'):
                    mid = q.get('id', '')
                    if not mid or len(mid) > 256 or mid.startswith('-'):
                        raise ValueError()
                    args = (['poll', 'show', '--to', chat, '--id=' + mid] if url.path == '/poll'
                            else ['messages', 'show', '--chat', chat, '--id=' + mid])
                else:
                    limit = int(q.get('limit', '50'))
                    if not 1 <= limit <= 200:
                        raise ValueError()
                    args = (['polls', 'list', '--chat', chat, '--limit', str(limit)] if url.path == '/polls' else
                            ['messages', 'search' if url.path == '/search' else 'list', '--chat', chat, '--limit', str(limit)])
                    for key in ('after', 'before'):
                        if key in q:
                            if len(q[key]) > 40 or q[key].startswith('-'):
                                raise ValueError()
                            args.append('--' + key + '=' + q[key])
                    if url.path == '/search':
                        query = q.get('query', '')
                        if not query or len(query) > 512:
                            raise ValueError()
                        args += ['--', query]  # end flags: even --send is only search text
                    elif 'query' in q:
                        raise ValueError()
                data = state.runner(args)
                body = {'untrusted_data': True, 'data': data}
                if url.path in ('/poll', '/polls'):
                    body['poll_vote_coverage'] = 'best_effort_local_archive'
                return self.reply(200, body)
            except AttachmentBusy:
                self.reply(429, {'error': 'attachment download busy; retry later'})
            except AttachmentTooLarge:
                self.reply(413, {'error': 'attachment exceeds size limit'})
            except (ValueError, TypeError, KeyError):
                self.reply(400, {'error': 'invalid request'})
            except Exception:
                self.reply(503, {'error': 'archive temporarily unavailable'})

        def do_POST(self):
            if self.path != '/webhook':
                return self.reply(404, {'error': 'not found'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if self.headers.get('Transfer-Encoding') or not 0 < length <= MAX_BODY:
                    return self.reply(413, {'error': 'invalid payload size'})
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ValueError()
                state.webhook(raw, self.headers.get('X-Wacli-Signature', ''), webhook_key)
                self.reply(200, {'accepted': True})
            except PermissionError:
                self.reply(401, {'error': 'invalid signature'})
            except (ValueError, TypeError, KeyError):
                self.reply(400, {'error': 'invalid payload'})
            except Exception:
                self.reply(503, {'error': 'inbox unavailable'})
    return Handler


def main():
    chats = load_chats()
    allowed = {c['jid'] for c in chats}
    state = State('/data/state/inbox.db', allowed, chats=chats)
    def poll():
        previous = None
        while True:
            try:
                state.reconcile()
            except Exception:
                state.reconcile_ok = False  # checkpoint expiry is visible, never silently skipped
            if state.reconcile_ok != previous:
                emit('reconciliation_ready' if state.reconcile_ok else 'reconciliation_unavailable')
                previous = state.reconcile_ok
            time.sleep(5)
    threading.Thread(target=poll, daemon=True).start()
    server = ThreadingHTTPServer(('0.0.0.0', 8080), make_handler(state, secret('API_TOKEN'), secret('WEBHOOK_KEY')))
    emit('api_ready',port=8080,allowed_chat_count=len(allowed))
    server.serve_forever()

if __name__ == '__main__':
    main()
