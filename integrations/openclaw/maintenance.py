"""Operator-approved processing retention. Never opens the WhatsApp archive."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time

TERMINAL = {'delivered', 'handled-silent', 'silent'}

def stamp(record):
    try:
        d = datetime.fromisoformat(record['handled_at'].replace('Z', '+00:00'))
        return d.timestamp() if d.tzinfo else float('inf')
    except (KeyError, ValueError, TypeError):
        return float('inf')

def maintain(queue_path, ledger_path, now=None, apply=False, queue_days=30, summary_days=90, processing_chats=None):
    if any(type(n) is not int or not 1 <= n <= 3650 for n in (queue_days,summary_days)):
        raise ValueError("retention days must be integers1..3650")
    now = time.time() if now is None else now
    queue_path, ledger_path = Path(queue_path), Path(ledger_path)
    result = {'queue_refs_removed': 0, 'bodies_removed': 0, 'receipts_compacted': 0}
    # Same worker lock as drain; never race a dispatch decision.
    with queue_path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        original = ledger_path.read_bytes()
        ledger = json.loads(original)
        handled = ledger['handled_batches']
        db = sqlite3.connect(queue_path, timeout=10)
        try:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS retired_refs(fingerprint TEXT PRIMARY KEY)')
            for bid, record in handled.items():
                if record.get('status') not in TERMINAL or stamp(record) >= now-queue_days*86400:
                    continue
                batch = db.execute('SELECT accepted,body FROM batches WHERE id=?',(bid,)).fetchone()
                if not batch or batch[0] != 1 or not batch[1]:
                    continue
                rows = db.execute('SELECT chat,mid,sent FROM refs WHERE batch=?',(bid,)).fetchall()
                if not rows or any(sent != 1 for _,_,sent in rows):
                    continue
                result['queue_refs_removed'] += len(rows)
                result['bodies_removed'] += 1
                if apply:
                    db.executemany('INSERT OR IGNORE INTO retired_refs VALUES(?)',
                        [(hashlib.sha256((chat+'\0'+mid).encode()).hexdigest(),) for chat,mid,_ in rows])
                    db.execute('DELETE FROM refs WHERE batch=? AND sent=1',(bid,))
                    # Keep compact batch ID as another replay guard; no prompt body remains.
                    db.execute("UPDATE batches SET body='' WHERE id=?",(bid,))
            # Skip JSON maintenance while an unhandled admitted/pending batch could be writing it.
            selection = ' AND chat IN ('+','.join('?' for _ in processing_chats)+')' if processing_chats else ''
            active = db.execute('SELECT DISTINCT batch FROM refs WHERE (sent=0 OR batch IN (SELECT id FROM batches WHERE accepted=1 AND body!=\'\'))'+selection,tuple(processing_chats or [])).fetchall()
            safe_ledger = all(bid is not None and bid in handled and handled[bid].get('status') in TERMINAL for (bid,) in active)
            if safe_ledger:
                for bid, record in list(handled.items()):
                    if record.get('status') in TERMINAL and stamp(record) < now-summary_days*86400 and not record.get('compacted'):
                        handled[bid] = {k:record[k] for k in ('status','handled_at')}
                        handled[bid]['compacted'] = True
                        result['receipts_compacted'] += 1
                last = ledger.get('last_delivery')
                if isinstance(last,dict) and stamp(last) < now-summary_days*86400:
                    ledger['last_delivery'] = {k:last[k] for k in ('batch_id','status','handled_at') if k in last}
                if apply and ledger_path.read_bytes() == original:
                    temporary = ledger_path.with_suffix('.retention.tmp')
                    with temporary.open('w') as f:
                        os.fchmod(f.fileno(),0o600)
                        json.dump(ledger,f,indent=2);f.flush();os.fsync(f.fileno())
                    os.replace(temporary,ledger_path)
            if apply:db.commit()
            else:db.rollback()
        finally:db.close()
    return result

if __name__ == '__main__':
    os.umask(0o077)
    p=argparse.ArgumentParser();p.add_argument('--config',type=Path,required=True);p.add_argument('--apply',action='store_true')
    a=p.parse_args();cfg=json.loads(a.config.read_text())
    ledgers = [(stream['summary_ledger_path'],stream['processing_chats']) for stream in cfg['streams']] if 'streams' in cfg else [(cfg['summary_ledger_path'],None)]
    result = {'queue_refs_removed':0,'bodies_removed':0,'receipts_compacted':0}
    for ledger, chats in ledgers:
        counts=maintain(cfg['queue_path'],ledger,apply=a.apply,queue_days=cfg.get('queue_retention_days',30),summary_days=cfg.get('summary_retention_days',90),processing_chats=chats)
        for key in result: result[key] += counts[key]
    if a.apply:
        status=Path(cfg['queue_path']).with_name('maintenance-status.json')
        temporary=status.with_suffix('.tmp')
        temporary.write_text(json.dumps(dict(result,last_success=int(time.time()))))
        os.replace(temporary,status)
    print(json.dumps(result))
