from contextlib import closing
import hashlib
import hmac
import http.client
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from service import State, make_handler, cli
from http.server import ThreadingHTTPServer

CHAT = '15550000001@s.whatsapp.net'
OTHER = '15550000002@s.whatsapp.net'
KEY = 'k'*64
TOKEN = 't'*64

def sign(raw):
    return 'sha256=' + hmac.new(KEY.encode(),raw,hashlib.sha256).hexdigest()

class TestService(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.calls = []
        def runner(args):
            self.calls.append(args)
            return {'synthetic': True}
        self.state = State(str(Path(self.temp.name)/'events.db'), [CHAT], runner)
        self.server = ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.state,TOKEN,KEY))
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, token=TOKEN, headers=None):
        conn = http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        h = {'Authorization':'Bearer '+token}
        h.update(headers or {})
        conn.request(method,path,body=body,headers=h)
        response = conn.getresponse()
        data = json.loads(response.read())
        code = response.status
        conn.close()
        return code, data

    def test_configured_chat_metadata_only_and_auth(self):
        self.state.chats = [{'jid': CHAT, 'name': 'Example label', 'push': True},
                            {'jid': OTHER, 'name': 'must not expose', 'push': False}]
        self.assertEqual(self.request('GET', '/chats', token='wrong')[0], 401)
        code, data = self.request('GET', '/chats')
        self.assertEqual(code, 200)
        self.assertEqual(data['chats'], self.state.chats[:1])
        self.assertTrue(data['untrusted_data'])
        self.assertEqual(self.request('GET', '/chats?query=anything')[0], 404)
        self.assertEqual(self.calls, [])

    def test_auth_and_scope_fail_closed(self):
        self.assertEqual(self.request('GET','/messages?chat='+CHAT,token='wrong')[0],401)
        self.assertEqual(self.request('GET','/messages?chat='+OTHER)[0],403)
        self.state.allowed = frozenset()
        self.assertEqual(self.request('GET','/messages?chat='+CHAT)[0],403)
        self.assertEqual(self.calls,[])

    def test_no_mutation_or_arbitrary_arguments(self):
        for route in ('/send','/exec','/sql','/mark-read'):
            self.assertEqual(self.request('POST',route,body=b'{}')[0],404)
        for suffix in ('&command=send','&limit=999999','&chat='+CHAT,'&id=foo'):
            self.assertEqual(self.request('GET','/messages?chat='+CHAT+suffix)[0],400)
        self.assertFalse(self.calls)

    def test_search_flag_injection_is_only_text(self):
        code, body = self.request('GET','/search?chat='+CHAT+'&query=--send')
        self.assertEqual(code,200)
        self.assertTrue(body['untrusted_data'])
        self.assertEqual(self.calls[-1][-2:],['--','--send'])
        self.assertEqual(self.calls[-1][:2],['messages','search'])
        self.assertEqual(self.request('GET','/message?chat='+CHAT+'&id=--send')[0],400)

    def test_webhook_signature_size_and_json_validation(self):
        raw = json.dumps({'Chat':CHAT,'ID':'m1','Text':'never log or store me'}).encode()
        self.assertEqual(self.request('POST','/webhook',body=raw)[0],401)
        self.assertEqual(self.request('POST','/webhook',body=raw,headers={'X-Wacli-Signature':sign(raw)})[0],200)
        bad = b'[]'
        self.assertEqual(self.request('POST','/webhook',body=bad,headers={'X-Wacli-Signature':sign(bad)})[0],400)
        self.assertEqual(self.request('POST','/webhook',body=b'x'*262145)[0],413)
        self.assertNotIn(b'never log or store me',Path(self.state.path).read_bytes())

    def test_replay_restart_and_disallowed_events(self):
        for chat in (CHAT,CHAT,OTHER):
            raw = json.dumps({'Chat':chat,'ID':'m1'}).encode()
            self.state.webhook(raw,sign(raw),KEY)
        restarted = State(self.state.path,[CHAT])
        page = restarted.events(0,100)
        self.assertEqual(len(page['items']),1)
        self.assertEqual(restarted.events(page['next_after'],100)['items'],[])
        restarted.allowed = frozenset()
        page = restarted.events(0,100)
        self.assertEqual(page['items'],[])
        self.assertGreater(page['next_after'],0)

    def test_reconciliation_atomic_checkpoint_and_retry(self):
        responses = [
            {'next_checkpoint':'start'},
            {'changes':[{'operation':'upsert','chat_jid':CHAT,'msg_id':'m2'},
                        {'operation':'upsert','chat_jid':OTHER,'msg_id':'secret'}], 'next_checkpoint':'end'},
        ]
        self.state.runner = lambda args: responses.pop(0)
        self.state.reconcile()
        self.assertFalse(self.state.events(0,100)['items'])
        self.state.reconcile()
        self.assertEqual(len(self.state.events(0,100)['items']),1)
        self.state.runner = lambda args: {'changes':[{'operation':'upsert','chat_jid':CHAT,'msg_id':'m3'}]}
        with self.assertRaises(KeyError):
            self.state.reconcile()
        self.assertEqual(len(self.state.events(0,100)['items']),1)
        with self.state.db() as db:
            self.assertEqual(db.execute('SELECT value FROM kv').fetchone()[0],'end')

    def test_cli_always_read_only_and_no_shell(self):
        class Result:
            stdout = b'{"success":true,"data":{}}'
        with patch('service.subprocess.run',return_value=Result()) as run:
            cli(['messages','list'])
        args, kwargs = run.call_args
        self.assertEqual(args[0][:6],['/usr/local/bin/wacli','--store','/data/session','--read-only','--json','messages'])
        self.assertNotIn('shell',kwargs)
        self.assertEqual(kwargs['timeout'],20)


    def test_poll_reads_use_fixed_readonly_commands_and_scope(self):
        self.assertEqual(self.request('GET','/polls?chat='+CHAT,token='wrong')[0],401)
        self.assertEqual(self.request('GET','/poll?chat='+OTHER+'&id=P1')[0],403)
        self.assertFalse(self.calls)
        code, body = self.request('GET','/polls?chat='+CHAT+'&limit=7')
        self.assertEqual(code,200)
        self.assertEqual(self.calls[-1],['polls','list','--chat',CHAT,'--limit','7'])
        self.assertEqual(body['poll_vote_coverage'],'best_effort_local_archive')
        code, body = self.request('GET','/poll?chat='+CHAT+'&id=P1')
        self.assertEqual(code,200)
        self.assertEqual(self.calls[-1],['poll','show','--to',CHAT,'--id=P1'])
        self.assertTrue(body['untrusted_data'])
        for path in ['/poll?chat='+CHAT+'&id=--vote', '/polls?chat='+CHAT+'&limit=0',
                     '/polls?chat='+CHAT+'&limit=201', '/poll?chat='+CHAT+'&id=P1&option=yes',
                     '/polls?chat='+CHAT+'&command=vote', '/poll?chat='+CHAT]:
            self.assertEqual(self.request('GET',path)[0],400)
        self.assertEqual(self.request('POST','/poll',body=b'{}')[0],404)

    def test_attachment_scope_params_and_binary_download(self):
        from contextlib import contextmanager
        import io
        from service import AttachmentBusy
        seen=[]
        @contextmanager
        def download(chat,mid):
            seen.append((chat,mid))
            yield io.BytesIO(b'%PDF-synthetic'),14,'application/pdf'
        self.state.attachment_reader=download
        for path,code in [('/attachment?chat='+CHAT+'&id=M1',401)]:
            self.assertEqual(self.request('GET',path,token='wrong')[0],code)
        self.assertEqual(self.request('GET','/attachment?chat='+OTHER+'&id=M1')[0],403)
        for suffix in ['&id=--send','&id=../file','&id=M1&output=/data/api_token',
                       '&id=M1&url=https://example.invalid','&id=M1&retry-on-phone=true',
                       '&id=M1&id=M2','']:
            self.assertEqual(self.request('GET','/attachment?chat='+CHAT+suffix)[0],400)
        self.assertFalse(seen)
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        conn.request('GET','/attachment?chat='+CHAT+'&id=M1',headers={'Authorization':'Bearer '+TOKEN})
        response=conn.getresponse()
        self.assertEqual(response.status,200)
        self.assertEqual(response.read(),b'%PDF-synthetic')
        self.assertEqual(response.getheader('X-Content-Type-Options'),'nosniff')
        self.assertEqual(response.getheader('Cache-Control'),'no-store')
        self.assertEqual(response.getheader('Content-Disposition'),'attachment; filename="attachment.bin"')
        conn.close()
        self.assertEqual(seen,[(CHAT,'M1')])
        def busy(*_):raise AttachmentBusy()
        self.state.attachment_reader=busy
        self.assertEqual(self.request('GET','/attachment?chat='+CHAT+'&id=M1')[0],429)

        from service import AttachmentTooLarge
        def oversize(*_):raise AttachmentTooLarge()
        self.state.attachment_reader=oversize
        self.assertEqual(self.request('GET','/attachment?chat='+CHAT+'&id=M1')[0],413)
        def unavailable(*_):raise RuntimeError('private upstream details')
        self.state.attachment_reader=unavailable
        code, body=self.request('GET','/attachment?chat='+CHAT+'&id=M1')
        self.assertEqual(code,503)
        self.assertNotIn('private',json.dumps(body))
