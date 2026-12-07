import json
from pathlib import Path
import sqlite3
import sys
import unittest
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from bridge import settings, forward_once
A='15550000001@s.whatsapp.net'
B='15550000002@s.whatsapp.net'
class BridgeTests(unittest.TestCase):
    def test_interval_and_scope(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'chats.yaml'
            path.write_text('chats: []')
            env={'CHATS_FILE':str(path)}
            self.assertEqual(settings(env), (60,set()))
            for value in ('1','10','86400'):
                self.assertEqual(settings(dict(env,PUSH_INTERVAL_SECONDS=value)), (int(value),set()))
            for value in ('0','-1','86401','invalid'):
                with self.assertRaises(ValueError):settings(dict(env,PUSH_INTERVAL_SECONDS=value))

    def test_selected_batch_and_failed_delivery_keeps_cursor(self):
        db=sqlite3.connect(':memory:');self.addCleanup(db.close)
        db.execute('CREATE TABLE cursor(value INTEGER)');db.execute('INSERT INTO cursor VALUES(0)');db.commit()
        calls=[]
        page={'events':{'items':[{'chat':A,'message_id':'one'},{'chat':B,'message_id':'two'}],'next_after':2}}
        def send(url,token,body=None):
            calls.append(body)
            if body is not None:raise OSError('synthetic outage')
            return json.dumps(page).encode()
        with self.assertRaises(OSError):forward_once(db,'https://hook','api','hook',{A},send)
        self.assertEqual(db.execute('SELECT value FROM cursor').fetchone()[0],0)
        self.assertNotIn('two',calls[-1]['message']);self.assertFalse(calls[-1]['deliver'])
        def success(url,token,body=None):
            return json.dumps(page).encode() if body is None else b'{}'
        self.assertEqual(forward_once(db,'https://hook','api','hook',{A},success),1)
        self.assertEqual(db.execute('SELECT value FROM cursor').fetchone()[0],2)

    def test_no_selected_events_no_hook_turn(self):
        db=sqlite3.connect(':memory:');self.addCleanup(db.close)
        db.execute('CREATE TABLE cursor(value INTEGER)');db.execute('INSERT INTO cursor VALUES(0)');db.commit()
        calls=[]
        def send(url,token,body=None):
            self.assertIsNone(body);calls.append(url)
            return json.dumps({'events':{'items':[{'chat':B,'message_id':'skip'}],'next_after':1}}).encode()
        self.assertEqual(forward_once(db,'https://hook','api','hook',{A},send),0)
        self.assertEqual(len(calls),1)
        self.assertEqual(db.execute('SELECT value FROM cursor').fetchone()[0],1)
