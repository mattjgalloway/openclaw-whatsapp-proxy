from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from statuslog import emit

class LoggingTests(unittest.TestCase):
    def test_content_free_structured_log(self):
        output=io.StringIO()
        with redirect_stdout(output):
            emit('batch_accepted',batch_id='a'*16,count=3,skipped=0)
            emit('hook_response',http_status=200,run_id='11111111-1111-1111-1111-111111111111')
        records=[json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(records[0]['count'],3)
        self.assertEqual(records[1]['http_status'],200)
        self.assertIn('time',records[0])

    def test_rejects_content_urls_tokens_and_identifiers_without_logging(self):
        for fields in ({'text':'private message'},{'token':'private token'},{'chat':'15550000001@s.whatsapp.net'},
                       {'run_id':'private message'},{'count':'private text'},{'component':'private text'}):
            output=io.StringIO()
            with redirect_stdout(output),self.assertRaises(ValueError):
                emit('batch_accepted',**fields)
            self.assertEqual(output.getvalue(),'')

    def test_hook_failure_logs_status_not_exception_text(self):
        from unittest.mock import patch
        from urllib.error import HTTPError
        from bridge import request
        output=io.StringIO()
        error=HTTPError('https://private.invalid/token-secret',401,'private secret text',{},None)
        with patch('bridge.opener.open',side_effect=error),redirect_stdout(output),self.assertRaises(HTTPError):
            request('https://private.invalid/hook','private bearer',{'message':'private text'})
        record=json.loads(output.getvalue())
        self.assertEqual(record['http_status'],401)
        self.assertNotIn('private',output.getvalue())
