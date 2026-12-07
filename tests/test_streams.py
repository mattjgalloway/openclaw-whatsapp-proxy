import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

spec=importlib.util.spec_from_file_location('stream_receiver',Path(__file__).resolve().parents[1]/'integrations/openclaw/receiver.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
A='120363000000001@g.us'
B='15550000001-1234567890@g.us'
C='15550000002@s.whatsapp.net'

class StreamTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.q=r.Queue(self.root/'inbox.db')
        policy=self.root/'policy.md';policy.write_text('Trusted test policy')
        self.cfg={'agent_id':'main','interval_seconds':60,'streams':[
            {'id':'alpha','processing_chats':[A],'policy_file':str(policy),'quiet_seconds':900,'max_wait_seconds':3600},
            {'id':'beta','processing_chats':[B],'policy_file':str(policy),'quiet_seconds':900,'max_wait_seconds':3600}]}
        self.calls=[]
    def send(self,bid,body):
        self.calls.append((bid,body));return {'ok':True,'runId':'synthetic'}
    def tick(self,now,send=None):
        return self.q.drain(self.cfg,send or self.send,now=now,scope_resolver=lambda:{A,B,C})
    def add(self,chat,mid,now):
        self.q.ingest([{'chat':chat,'message_id':mid}],now=now)
    def entries(self,body):return json.loads(body['message'].rsplit('\n',1)[1])
    def test_independent_quiet_clocks_and_restart(self):
        self.add(A,'a',100);self.add(B,'b',950);self.add(C,'excluded',999)
        result=self.tick(1000)
        self.assertEqual([x['event'] for x in result['results']],['batch_admitted','discussion_pending'])
        self.assertEqual(self.entries(self.calls[0][1]),[{'chat':A,'message_id':'a'}])
        self.assertIn('alpha stream',self.calls[0][1]['message'])
        self.assertFalse(self.calls[0][1]['deliver'])
        self.q=r.Queue(self.root/'inbox.db')
        self.tick(1850)
        self.assertEqual(self.entries(self.calls[1][1]),[{'chat':B,'message_id':'b'}])
        self.assertEqual(len(self.calls),2)
    def test_failure_isolated_and_retry_body_stable(self):
        self.add(A,'a',100);self.add(B,'b',100)
        def fail_alpha(bid,body):
            self.calls.append((bid,body))
            if self.entries(body)[0]['chat']==A:raise TimeoutError()
            return {'ok':True,'runId':'synthetic'}
        result=self.tick(1000,fail_alpha)
        self.assertEqual([x['event'] for x in result['results']],['receiver_error','batch_admitted'])
        self.tick(1060)
        self.assertEqual(self.calls[0],self.calls[2])
        self.assertEqual(self.tick(1120)['results'][0]['event'],'empty')
    def test_batch_limit_per_stream_and_max_wait(self):
        self.q.ingest([{'chat':A,'message_id':str(i)} for i in range(101)],now=100)
        self.add(A,'recent',3699);self.add(B,'b',100)
        self.tick(3700)
        self.assertEqual([len(self.entries(body)) for _,body in self.calls],[100,1])
        self.tick(3760)
        self.assertEqual(len(self.entries(self.calls[-1][1])),2)
        self.assertEqual(len(self.calls),3)
    def test_scope_revocation_and_unbound_chat_excluded(self):
        self.add(A,'a',100);self.add(B,'b',100);self.add(C,'c',100)
        self.q.drain(self.cfg,self.send,now=1000,scope_resolver=lambda:{B,C})
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.entries(self.calls[0][1])[0]['chat'],B)
    def test_invalid_or_overlapping_config_fails_before_dispatch(self):
        for mutate in (lambda c:c['streams'][1].update(processing_chats=[A]),
                       lambda c:c['streams'][1].update(id='alpha'),
                       lambda c:c['streams'][0].update(dispatch_url='http://invalid'),
                       lambda c:c['streams'][0].update(quiet_seconds=-1)):
            cfg=json.loads(json.dumps(self.cfg));mutate(cfg)
            with self.assertRaises(ValueError):self.q.drain(cfg,self.send,now=1000)
        self.assertEqual(self.calls,[])
    def test_empty_does_not_fetch_scope(self):
        def forbidden():raise AssertionError('empty scope access')
        self.q.drain(self.cfg,self.send,now=1000,scope_resolver=forbidden)
        self.assertEqual(self.calls,[])
    def test_existing_legacy_pending_batch_is_reused(self):
        self.add(A,'a',100)
        old=dict(self.cfg);old.pop('streams');old['processing_chats']=[A]
        def failed(bid,body):self.calls.append((bid,body));raise TimeoutError()
        with self.assertRaises(TimeoutError):self.q.drain(old,failed,now=1000,scope_resolver=lambda:{A})
        self.tick(1060)
        self.assertEqual(self.calls[0],self.calls[1])
    def test_mixed_pending_batch_is_not_replayed_into_one_stream(self):
        self.add(A,'a',100);self.add(B,'b',100)
        old=dict(self.cfg);old.pop('streams')
        def failed(*_):raise TimeoutError()
        with self.assertRaises(TimeoutError):self.q.drain(old,failed,now=1000,scope_resolver=lambda:{A,B})
        result=self.tick(1060)
        self.assertTrue(all(x['event']=='receiver_error' for x in result['results']))
        self.assertEqual(self.calls,[])

    def test_null_streams_rejected(self):
        with self.assertRaises(ValueError):
            self.q.drain(dict(self.cfg,streams=None),self.send,now=1000)
