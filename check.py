"""Operator-local connectivity check; never prints tokens or message contents."""
import json
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None
base = sys.argv[1].rstrip('/')
parts = urlsplit(base)
if parts.scheme not in ('http','https') or parts.username or parts.password or parts.query or parts.fragment:
    raise ValueError('expected private HTTP(S) base URL without credentials')
opener = build_opener(NoRedirect())
try:
    opener.open(base+'/health', timeout=10)
    raise RuntimeError('Unauthenticated API access unexpectedly accepted')
except HTTPError as error:
    assert error.code == 401, error.code
key = Path('/data/api_token').read_text().strip()
with opener.open(Request(base+'/health', headers={'Authorization':'Bearer '+key}),timeout=10) as response:
    print(json.dumps(json.load(response), indent=2))
print('PASS: missing token denied, authenticated health reachable')
