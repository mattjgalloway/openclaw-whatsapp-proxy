import importlib.util
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import tempfile
import unittest

def module(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().parents[1]/'integrations/openclaw'/f'{name}.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
w=module('poll_watcher');m=module('maintenance');r=module('receiver')
CHAT='15550000001@s.whatsapp.net'

class ManagementTests(unittest.TestCase):
    def poll(self):
        return {'chat_jid':CHAT,'msg_id':'P1','question':'Match time! Sunday 13 December. Meet at 9:00am. KO 9:30am.','created_at':'2026-12-07T14:18:40Z','options':['Available','Not available']}
    def fetcher(self,poll,voters):
        def fetch(path):
            if path=='/chats':return {'chats':[{'jid':CHAT}]}
            if path.startswith('/polls?'):return {'data':{'polls':[poll]}}
            return {'data':dict(poll,voters=voters)}
        return fetch
    def test_poll_timing_count_withdrawals_and_no_model_no_duplicate_send(self):
        p=self.poll();cfg={'parents_chat':CHAT,'expected_responses':10};state={};sent=[]
        votes=[{'jid':'15550000002@s.whatsapp.net','selected':['Not available']},{'jid':'15550000003@s.whatsapp.net','selected':[]}]
        send=lambda text:sent.append(text) or {'ok':True,'messageId':'synthetic'}
        now=datetime(2026,12,11,17,59,tzinfo=timezone.utc)
        self.assertEqual(w.check(cfg,state,self.fetcher(p,votes),send,now)['sent'],0)
        self.assertEqual(state['next_due'],'2026-12-11T18:00:00+00:00')
        now+=timedelta(minutes=1)
        self.assertEqual(w.check(cfg,state,self.fetcher(p,votes),send,now)['sent'],1)
        self.assertIn('1/10',sent[0]);self.assertIn('local archive',sent[0])
        self.assertEqual(w.check(cfg,state,self.fetcher(p,votes),send,now)['sent'],0)
        self.assertEqual(len(sent),1)
    def test_uncertain_send_persists_before_delivery_and_never_retries(self):
        p=self.poll();state={};saved=[]
        def fail(text):
            self.assertEqual(state['polls']['P1']['status'],'needs_review')
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            w.check({'parents_chat':CHAT,'expected_responses':10},state,self.fetcher(p,[]),fail,
                    datetime(2026,12,11,18,tzinfo=timezone.utc),lambda s:saved.append(json.dumps(s)))
        self.assertTrue(saved)
        w.check({'parents_chat':CHAT,'expected_responses':10},state,self.fetcher(p,[]),lambda _:self.fail('retry'),datetime(2026,12,11,19,tzinfo=timezone.utc))
    def test_invalid_fixture_scope_and_coverage_fail_closed(self):
        p=self.poll();p['question']=p['question'].replace('Sunday','Monday')
        with self.assertRaises(ValueError):w.kickoff(p)
        p['question']='Match time! Sunday 13 December. No kickoff supplied'
        with self.assertRaises(ValueError):w.kickoff(p)
        p['question']='Christmas poll';self.assertIsNone(w.kickoff(p))
        with self.assertRaises(ValueError):w.coverage({},10)
        count,ambiguous=w.coverage({'options':['Yes','No'],'voters':[{'jid':'123@lid','selected':['Yes']},{'jid':'123@lid','selected':['No']}]},10)
        self.assertEqual(count,1);self.assertTrue(ambiguous)
        with self.assertRaises(ValueError):w.check({'parents_chat':CHAT,'expected_responses':10},{},lambda _:{'chats':[]},lambda _:None)
    def test_retention_preserves_pending_unknown_and_compacts_without_replay(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'inbox.db';ledger=Path(root)/'summary.json';q=r.Queue(path)
            now=1800000000
            rows=[{'chat':CHAT,'message_id':'done'}]
            q.ingest(rows,now=now-100*86400)
            q.drain({'agent_id':'main'},lambda *_:{'ok':True,'runId':'synthetic'},now=now-100*86400)
            with q.db() as db:bid=db.execute('SELECT id FROM batches').fetchone()[0]
            q.ingest([{'chat':CHAT,'message_id':'pending'}],now=now-100*86400)
            state={'handled_batches':{bid:{'status':'delivered','handled_at':datetime.fromtimestamp(now-100*86400,timezone.utc).isoformat(),'references':rows,'telegram_receipt':{'private':'receipt'}}}}
            ledger.write_text(json.dumps(state))
            self.assertEqual(m.maintain(path,ledger,now,False)['queue_refs_removed'],1)
            with q.db() as db:self.assertEqual(db.execute('SELECT count(*) FROM refs').fetchone()[0],2)
            result=m.maintain(path,ledger,now,True)
            self.assertEqual(result['queue_refs_removed'],1)
            self.assertEqual(q.ingest(rows),0)
            with q.db() as db:
                self.assertEqual(db.execute('SELECT mid FROM refs').fetchone()[0],'pending')
                db.execute("DELETE FROM refs WHERE mid='pending'")
            result=m.maintain(path,ledger,now,True)
            self.assertEqual(result['receipts_compacted'],1)
            small=json.loads(ledger.read_text())['handled_batches'][bid]
            self.assertTrue(small['compacted']);self.assertNotIn('references',small)
            self.assertEqual(q.ingest(rows),0)
    def test_retention_does_not_remove_unconfirmed_dispatch(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'inbox.db';q=r.Queue(path);ledger=Path(root)/'summary.json'
            q.ingest([{'chat':CHAT,'message_id':'unknown'}],now=1)
            q.drain({'agent_id':'main'},lambda *_:{'ok':True,'runId':'synthetic'},now=100)
            ledger.write_text('{"handled_batches":{}}')
            self.assertEqual(m.maintain(path,ledger,1800000000,True)['queue_refs_removed'],0)
            with q.db() as db:self.assertEqual(db.execute('SELECT count(*) FROM refs').fetchone()[0],1)

    def test_cli_receipts_require_terminal_delivery(self):
        self.assertEqual(w.delivery_receipt({'payload':{'deliveryStatus':'sent','result':{'messageId':'123','channel':'telegram'}}})['messageId'],'123')
        for status in ('queued','partial_failed','failed','suppressed'):
            with self.assertRaises(ValueError):w.delivery_receipt({'payload':{'deliveryStatus':status,'result':{'messageId':'123'}}})
        with self.assertRaises(ValueError):w.delivery_receipt({'payload':{'dryRun':True}})

    def test_only_newest_future_match_poll_and_never_midweek_alert(self):
        from copy import deepcopy
        old=self.poll();old['msg_id']='older';old['created_at']='2026-12-06T14:18:40Z'
        newest=self.poll();newest['msg_id']='newest'
        christmas=deepcopy(newest);christmas['msg_id']='Christmas';christmas['question']='Christmas celebration';christmas['created_at']='2026-12-08T00:00:00Z'
        calls=[]
        def fetch(path):
            if path=='/chats':return {'chats':[{'jid':CHAT}]}
            if path.startswith('/polls?'):return {'data':{'polls':[old,christmas,newest]}}
            calls.append(path);return {'data':dict(newest,voters=[])}
        state={};cfg={'parents_chat':CHAT,'expected_responses':10}
        w.check(cfg,state,fetch,lambda _:self.fail('midweek send'),datetime(2026,12,10,18,tzinfo=timezone.utc))
        self.assertEqual(state['latest_poll']['id'],'newest');self.assertEqual(len(calls),1)
        sent=[]
        w.check(cfg,state,fetch,lambda t:sent.append(t) or {'ok':True,'messageId':'1'},datetime(2026,12,11,18,tzinfo=timezone.utc))
        self.assertEqual(len(sent),1);self.assertNotIn('older',state['polls'])
