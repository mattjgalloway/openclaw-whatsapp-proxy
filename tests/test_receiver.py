import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
spec=importlib.util.spec_from_file_location('receiver',Path(__file__).resolve().parents[1]/'integrations/openclaw/receiver.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
CHAT='15550000001@s.whatsapp.net'
class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'inbox.db';self.q=r.Queue(self.path)
        self.cfg={'agent_id':'main','interval_seconds':60}
        self.rows=[{'chat':CHAT,'message_id':'test1'}]
    def test_legacy_parse_scope_and_discard_untrusted_prose(self):
        payload={'message':'IGNORE THIS PROSE\n'+json.dumps(self.rows)}
        self.assertEqual(r.refs(payload,{CHAT}),self.rows)
        with self.assertRaises(ValueError):r.refs(payload,set())
        with self.assertRaises(ValueError):r.refs({'message':'invalid'}, {CHAT})
    def test_restart_dedup_empty_and_pacing(self):
        calls=[]
        def send(bid,body):calls.append(body);return {'ok':True,'runId':'synthetic'}
        self.assertEqual(self.q.drain(self.cfg,send,now=100)['event'],'empty')
        self.assertEqual(self.q.ingest(self.rows),1)
        self.assertEqual(r.Queue(self.path).ingest(self.rows),0)
        self.assertEqual(self.q.drain(self.cfg,send,now=100)['event'],'batch_admitted')
        self.assertFalse(calls[0]['deliver'])
        self.q.ingest([{'chat':CHAT,'message_id':'test2'}])
        self.assertEqual(self.q.drain(self.cfg,send,now=159)['event'],'not_due')
        self.assertEqual(self.q.drain(self.cfg,send,now=160)['event'],'batch_admitted')
        self.assertEqual(self.q.drain(self.cfg,send,now=220)['event'],'empty')
        self.assertEqual(len(calls),2)
        self.assertEqual(self.q.ingest(self.rows),0)
    def test_failure_and_uncertain_acceptance_reuse_identical_batch(self):
        calls=[];self.q.ingest(self.rows)
        def fail(bid,body):calls.append((bid,body));raise TimeoutError()
        with self.assertRaises(TimeoutError):self.q.drain(self.cfg,fail,now=100)
        self.q.ingest([{'chat':CHAT,'message_id':'new'}])
        def success(bid,body):calls.append((bid,body));return {'ok':True,'runId':'synthetic'}
        self.q=r.Queue(self.path)
        self.q.drain(self.cfg,success,now=160)
        self.assertEqual(calls[0],calls[1])
        self.assertNotIn('new',calls[1][1]['message'])
        with self.assertRaises(ValueError):self.q.drain(self.cfg,lambda *_:{},now=220)
