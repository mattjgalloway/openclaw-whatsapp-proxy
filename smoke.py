"""Docker-only real CLI live-WAL test using temporary synthetic state, not an account."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile

with tempfile.TemporaryDirectory() as temp:
    store = Path(temp)/'store'
    store.mkdir()
    def run(args, ro=True):
        command = ['wacli','--store',str(store),'--json'] + (['--read-only'] if ro else []) + args
        return json.loads(subprocess.check_output(command))
    run(['messages','list'], ro=False)
    db = sqlite3.connect(store/'wacli.db')
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('PRAGMA wal_autocheckpoint=0')
    chat = '15550000001@s.whatsapp.net'
    db.execute('INSERT INTO chats(jid,kind,name) VALUES(?,?,?)',(chat,'dm','Synthetic'))
    def insert(mid):
        db.execute('INSERT INTO messages(chat_jid,msg_id,ts,from_me,text,display_text) VALUES(?,?,?,?,?,?)',
                   (chat,mid,1700000000,0,'synthetic invoice','synthetic invoice'))
        db.commit()
    insert('synthetic-1')
    db.execute('INSERT INTO polls(chat_jid,msg_id,question,options_json,selectable_count,created_ts) VALUES(?,?,?,?,?,?)',
               (chat,'synthetic-poll','Available?',json.dumps(['Yes','No']),1,1700000000))
    db.execute('INSERT INTO poll_votes(chat_jid,poll_msg_id,voter_jid,vote_msg_id,selected_options_json,ts) VALUES(?,?,?,?,?,?)',
               (chat,'synthetic-poll','15550000002@s.whatsapp.net','synthetic-vote',json.dumps(['No']),1700000001))
    cached = store/'synthetic.pdf'
    content = b'%PDF-synthetic-attachment'
    cached.write_bytes(content)
    db.execute('INSERT INTO messages(chat_jid,msg_id,ts,from_me,media_type,mime_type,local_path,file_sha256,file_length) VALUES(?,?,?,?,?,?,?,?,?)',
               (chat,'synthetic-media',1700000002,0,'document','application/pdf',str(cached),hashlib.sha256(content).digest(),len(content)))
    db.commit()
    assert (store/'wacli.db-wal').exists()
    assert not (store/'session.db').exists()
    def hashes():
        return {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in store.iterdir()
                if p.name in ('wacli.db','wacli.db-wal')}
    # Read-only file permissions simulate inability to modify the store; actual
    # Docker RO mount and true overlapping sync remain separate operator checks.
    for p in store.iterdir():
        p.chmod(0o400)
    store.chmod(0o500)
    try:
        before = hashes()
        result = run(['messages','search','--chat',chat,'--','invoice'])
        assert result['success'] and 'synthetic-1' in json.dumps(result)
        assert run(['messages','show','--chat',chat,'--id','synthetic-1'])['success']
        assert run(['messages','changes','--checkpoint'])['success']
        polls = run(['polls','list','--chat',chat,'--limit','5'])
        assert polls['success'] and 'synthetic-poll' in json.dumps(polls)
        poll = run(['poll','show','--to',chat,'--id','synthetic-poll'])
        assert poll['success'] and len(poll['data']['voters']) == 1
        assert poll['data']['voters'][0]['selected'] == ['No']
        output = Path(temp)/'download.pdf'
        media = run(['media','download','--chat',chat,'--id=synthetic-media',
                     '--output',str(output),'--max-size-mb','10'])
        assert media['success'] and media['data']['read_only'] is True
        assert output.read_bytes() == content
        assert cached.read_bytes() == content
        assert hashes() == before
        # The already-open writer can update its open WAL. A new CLI process
        # must see that update without a database copy or session connection.
        insert('synthetic-2')
        before = hashes()
        result = run(['messages','list','--chat',chat])
        assert result['success'] and 'synthetic-2' in json.dumps(result)
        assert hashes() == before
        denied = subprocess.run(['wacli','--store',str(store),'--read-only','send','text',
                                 '--to',chat,'--message','NEVER SEND'],capture_output=True)
        assert denied.returncode != 0 and b'read-only' in denied.stderr.lower()
        poll_denied = subprocess.run(['wacli','--store',str(store),'--read-only','poll','vote',
                                      '--to',chat,'--id','synthetic-poll','--option','Yes'],capture_output=True)
        assert poll_denied.returncode != 0 and b'read-only' in poll_denied.stderr.lower()
        assert hashes() == before
        assert not (store/'session.db').exists()
    finally:
        store.chmod(0o700)
        for p in store.iterdir():
            p.chmod(0o600)
        db.close()
print('PASS: live WAL reads see new commits; archive bytes unchanged by reads; send refused')
