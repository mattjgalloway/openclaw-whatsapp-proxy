import os
from pathlib import Path
key = Path('/data/webhook_key').read_text().strip()
os.execv('/usr/local/bin/wacli', ['wacli', '--store', '/data/session', 'sync', '--follow',
         '--presence-mode', 'quiet', '--webhook', 'http://127.0.0.1:8080/webhook',
         '--webhook-secret', key, '--webhook-allow-private', '--webhook-events', 'message'])
