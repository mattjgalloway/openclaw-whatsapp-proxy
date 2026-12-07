"""Daily availability check with Friday evening reminders. Fixed templates/destination, never message instructions."""
import argparse
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from zoneinfo import ZoneInfo

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*_):return None

MONTHS={m:i for i,m in enumerate(('January','February','March','April','May','June','July','August','September','October','November','December'),1)}

def kickoff(poll):
    """Narrow known operator poll format. Ambiguity is an explicit failure, never guessed."""
    q=poll.get('question','')
    if not isinstance(q,str) or len(q)>16000 or not q.startswith('Match time!'):return None
    dates=re.findall(r'\b(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\s+(\d{1,2})\s+('+'|'.join(MONTHS)+r')(?:\s+(20\d{2}))?\b',q)
    clocks=re.findall(r'\b(?:KO|Kick-off is|Kick-off)\s*:?\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b',q,re.I)
    if len(dates)!=1 or len(clocks)!=1:raise ValueError('unrecognised match date/time')
    created=datetime.fromisoformat(poll['created_at'].replace('Z','+00:00'))
    if created.tzinfo is None:raise ValueError('missing creation timezone')
    dayname,day,month,year=dates[0];hour,minute,ampm=clocks[0]
    hour,minute=int(hour),int(minute or 0)
    if not 1<=hour<=12 or not 0<=minute<=59:raise ValueError('invalid kickoff time')
    year=int(year) if year else created.year
    date=datetime(year,MONTHS[month],int(day),hour%12+(12 if ampm.lower()=='pm' else 0),minute,tzinfo=ZoneInfo('Europe/London'))
    if not dates[0][3] and date < created-timedelta(days=1):
        date=date.replace(year=year+1)
    if date.strftime('%A')!=dayname or not -1 <= (date-created).total_seconds()/86400 <= 45:
        raise ValueError('ambiguous fixture date')
    return date

def coverage(detail,expected):
    options=detail.get('options')
    voters=detail.get('voters')
    if not isinstance(options,list) or not options or not isinstance(voters,list):raise ValueError('missing vote data')
    unique={};uncertain=False
    for v in voters:
        jid=v.get('jid',''); selected=v.get('selected')
        if not re.fullmatch(r'[0-9]+@(s\.whatsapp\.net|lid)',jid) or not isinstance(selected,list):
            uncertain=True;continue
        if jid in unique:uncertain=True
        # Latest selections are supplied by wacli; an empty selection is a withdrawal.
        unique[jid]=selected
        if any(x not in options for x in selected) or len(selected)>1:uncertain=True
    count=sum(bool(s) and all(x in options for x in s) for s in unique.values())
    if count>expected:uncertain=True
    return count,uncertain

def save(path,state):
    temporary=path.with_suffix('.tmp')
    with temporary.open('w') as f:
        os.fchmod(f.fileno(),0o600);json.dump(state,f,indent=2);f.flush();os.fsync(f.fileno())
    os.replace(temporary,path)

def check(cfg,state,fetch,send,now=None,persist=lambda _:None):
    now=datetime.now(timezone.utc) if now is None else now
    expected=cfg['expected_responses'];chat=cfg['parents_chat']
    if type(expected) is not int or not 1<=expected<=100:raise ValueError('invalid expected responses')
    scope=fetch('/chats')['chats']
    if not any(c.get('jid')==chat for c in scope):raise ValueError('parents chat access revoked')
    polls=fetch('/polls?'+urlencode({'chat':chat,'limit':20}))['data']['polls']
    if not isinstance(polls,list):raise ValueError('invalid polls')
    records=state.setdefault('polls',{})
    result={'checked':0,'sent':0,'next_due':None}
    # Sort explicitly; API order is not an identity or recency guarantee.
    candidates=sorted(polls[:20],key=lambda p:datetime.fromisoformat(p['created_at'].replace('Z','+00:00')),reverse=True)
    for p in candidates:
        if p.get('chat_jid')!=chat or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,256}',p.get('msg_id','')):raise ValueError('invalid poll scope')
        created=datetime.fromisoformat(p['created_at'].replace('Z','+00:00'))
        if created.tzinfo is None:raise ValueError('missing poll timezone')
        if created < now-timedelta(days=30):continue
        date=kickoff(p)
        if date is None or date<=now:continue
        result['checked']+=1
        # Newest-created matching future-game poll only; never all upcoming polls.
        friday=date-timedelta(days=(date.weekday()-4)%7)
        due=friday.replace(hour=18,minute=0,second=0,microsecond=0)
        if due>=date:due-=timedelta(days=7)
        result['next_due']=due.isoformat() if due>now else None
        mid=p['msg_id']
        if mid in records:break # includes uncertain delivery; never blindly resend
        detail=fetch('/poll?'+urlencode({'chat':chat,'id':mid}))['data']
        if detail.get('msg_id')!=mid or detail.get('chat_jid')!=chat:raise ValueError('mismatched poll')
        if any(detail.get(k)!=p.get(k) for k in ('question','options','created_at')):raise ValueError('poll changed during check')
        count,uncertain=coverage(detail,expected)
        state['latest_poll']={'id':mid,'created_at':p['created_at'],'kickoff':date.isoformat(),'count':count,'ambiguous':uncertain}
        local=now.astimezone(ZoneInfo('Europe/London'))
        if local.weekday()!=4 or local.hour<18 or not now<date<=now+timedelta(days=7):break
        if count==expected and not uncertain:
            records[mid]={'status':'complete_local','checked_at':now.isoformat(),'kickoff':date.isoformat(),'count':count}
            persist(state);break
        text=(f'Raiders availability check — {date.strftime("%a %d %b, %H:%M")} (UK time).\n'
              f'{count}/{expected} distinct poll responses visible in the local archive, counting available and unavailable answers.\n'
              'Please check the WhatsApp poll before nudging parents: archive vote coverage can be incomplete, and two parents may represent one boy.')
        if uncertain:text+='\nVote data is ambiguous; this is not a confirmed missing-response count.'
        records[mid]={'status':'needs_review','attempt_at':now.isoformat(),'kickoff':date.isoformat(),'count':count}
        persist(state) # persist uncertainty BEFORE the external side effect
        receipt=send(text)
        records[mid].update(status='delivered',receipt=receipt)
        persist(state);result['sent']+=1
        break
    # Retain recent/uncertain receipts, prune terminal poll records beyond90days.
    for mid,r in list(records.items()):
        if r.get('status') in ('complete_local','delivered') and datetime.fromisoformat(r['kickoff']) < now-timedelta(days=90):del records[mid]
    state.update(last_check=now.isoformat(),next_due=result['next_due'],consecutive_errors=0)
    persist(state)
    return result

def delivery_receipt(receipt):
    payload=receipt.get('payload',receipt)
    body=payload.get('result',payload)
    if (payload.get('deliveryStatus') not in (None,'sent') or body.get('ok') is False
            or not (body.get('messageId') or body.get('message_id'))
            or (payload.get('deliveryStatus')!='sent' and body.get('ok') is not True)):
        raise ValueError('unconfirmed message delivery')
    return {k:body[k] for k in ('messageId','message_id','chatId','channel') if k in body}

def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser();parser.add_argument('--config',type=Path,required=True)
    args=parser.parse_args();cfg=json.loads(args.config.read_text());path=Path(cfg['poll_state_path'])
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with path.with_suffix('.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state=json.loads(path.read_text()) if path.exists() else {}
        def token(name):return subprocess.check_output(['openclaw','secrets','store','get',name,'--plain'],text=True,timeout=10).strip()
        key=None;op=build_opener(ProxyHandler({}),NoRedirect())
        base=cfg['scope_url'].removesuffix('/chats')
        def fetch(route):
            for attempt in range(2):
                try:
                    with op.open(Request(base+route,headers={'Authorization':'Bearer '+key}),timeout=15) as r:raw=r.read(1048577)
                    if len(raw)>1048576:raise ValueError('oversize API result')
                    return json.loads(raw)
                except (OSError,TimeoutError):
                    if attempt:raise
        def send(text):
            out=subprocess.check_output(['openclaw','message','send','--channel','telegram','--account',cfg['telegram_account'],
                   '--target',cfg['telegram_target'],'--message',text,'--json'],text=True,timeout=60)
            receipt=json.loads(out)
            return delivery_receipt(receipt)
        try:
            key=token(cfg['api_token_env_name'])
            print(json.dumps(check(cfg,state,fetch,send,persist=lambda s:save(path,s))))
        except Exception as error:
            state['consecutive_errors']=state.get('consecutive_errors',0)+1
            state['last_error_type']=type(error).__name__
            # One fixed failure notice after six failed checks, at most once per day.
            if state['consecutive_errors']>=6 and time.time()-state.get('last_failure_notice',0)>86400:
                state['last_failure_notice']=time.time();save(path,state)
                send('Raiders poll checker has failed six consecutive checks. Availability reminders may be delayed; please ask Bod to inspect it.')
            save(path,state);raise

if __name__=='__main__':
    try:main()
    except BlockingIOError:pass
