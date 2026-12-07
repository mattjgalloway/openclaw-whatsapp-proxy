import importlib.util
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import tempfile
import unittest

def module(name):
    spec=importlib.util.spec_from_file_location(name,Path(__file__).resolve().parents[1]/'integrations/openclaw'/f'{name}.py')
    m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
m=module('maintenance');r=module('receiver')
CHAT='15550000001@s.whatsapp.net'

class ManagementTests(unittest.TestCase):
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
            self.assertEqual(m.maintain(path,ledger,now,False,queue_days=365)['queue_refs_removed'],0)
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

    def test_retention_rejects_invalid_periods_before_access(self):
        for invalid in (0,-1,True,4000,'30'):
            with self.assertRaises(ValueError):m.maintain('not-a-db','not-a-ledger',queue_days=invalid)

    def test_stream_ledger_compacts_without_other_stream_blocking_or_deletion(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'inbox.db';q=r.Queue(path);ledger=Path(root)/'summary.json'
            now=1800000000;other='120363000000002@g.us'
            q.ingest([{'chat':CHAT,'message_id':'done'}],now=1)
            q.drain({'agent_id':'main'},lambda *_:{'ok':True,'runId':'synthetic'},now=100)
            with q.db() as db:bid=db.execute('SELECT id FROM batches').fetchone()[0]
            q.ingest([{'chat':other,'message_id':'other-pending'}],now=1)
            ledger.write_text(json.dumps({'handled_batches':{bid:{'status':'delivered','handled_at':datetime.fromtimestamp(now-100*86400,timezone.utc).isoformat(),'references':['detail']}}}))
            counts=m.maintain(path,ledger,now,True,processing_chats=[CHAT])
            self.assertEqual(counts['receipts_compacted'],1)
            self.assertEqual(counts['queue_refs_removed'],1)
            with q.db() as db:self.assertEqual(db.execute('SELECT chat,mid FROM refs').fetchall(),[(other,'other-pending')])
