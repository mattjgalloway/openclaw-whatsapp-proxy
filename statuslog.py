"""Content-free structured operational logs. No arbitrary strings or exception text."""
import json
import re
from datetime import datetime, timezone

EVENTS = frozenset(('service_start','process_start','process_exit','service_stop',
                    'api_ready','reconciliation_ready','reconciliation_unavailable',
                    'bridge_ready','batch_submitting','batch_accepted','batch_skipped',
                    'hook_response','bridge_retry','push_disabled'))
COMPONENTS = frozenset(('api','sync','bridge'))
NUMBERS = frozenset(('count','scanned','skipped','interval_seconds','push_chat_count',
                     'allowed_chat_count','port','exit_code','http_status'))


def emit(event, **fields):
    if event not in EVENTS:
        raise ValueError('unknown log event')
    record = {'time':datetime.now(timezone.utc).isoformat(), 'event':event}
    for key,value in fields.items():
        if key in NUMBERS and isinstance(value,int) and not isinstance(value,bool):
            record[key]=value
        elif key == 'component' and value in COMPONENTS:
            record[key]=value
        elif key == 'batch_id' and isinstance(value,str) and re.fullmatch('[a-f0-9]{16}',value):
            record[key]=value
        elif key == 'run_id' and isinstance(value,str) and re.fullmatch('[a-fA-F0-9-]{36}',value):
            record[key]=value
        else:
            raise ValueError('unsafe log field')
    print(json.dumps(record,separators=(',',':')),flush=True)
