"""Bounded read-only wacli media download to disposable storage, never the archive."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
# /tmp is a 32 MiB tmpfs; allow space for upstream encrypted/decrypted staging.
SLOTS = threading.BoundedSemaphore(1)
SAFE_MIME = frozenset(('application/pdf', 'image/jpeg', 'image/png', 'image/webp',
                       'image/gif', 'text/plain', 'text/csv', 'audio/ogg', 'audio/mpeg',
                       'video/mp4', 'application/zip',
                       'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                       'application/vnd.openxmlformats-officedocument.wordprocessingml.document'))

class AttachmentBusy(Exception): pass
class AttachmentTooLarge(Exception): pass

@contextmanager
def download_attachment(chat, mid):
    if not SLOTS.acquire(blocking=False):
        raise AttachmentBusy()
    try:
        with tempfile.TemporaryDirectory(prefix='reader-attachment-') as folder:
            target = Path(folder)/'payload'
            # Fixed command: no caller URL, output path, recovery, filename or arbitrary flags.
            with tempfile.TemporaryFile() as output:
                subprocess.run(['/usr/local/bin/wacli', '--store', '/data/session',
                                '--read-only', '--json', '--timeout', '20s',
                                'media', 'download', '--chat', chat, '--id='+mid,
                                '--output', str(target), '--max-size-mb', '10'],
                               stdout=output, stderr=subprocess.DEVNULL, timeout=25, check=True)
                output.seek(0)
                raw = output.read(65537)
            if len(raw) > 65536:
                raise ValueError('oversize media receipt')
            envelope = json.loads(raw)
            info = envelope.get('data', {})
            if (not envelope.get('success') or info.get('chat') != chat or info.get('id') != mid
                    or info.get('read_only') is not True):
                raise ValueError('invalid media receipt')
            # Ignore the returned path/filename. Open only the fixed private output without symlinks.
            fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, 'rb') as stream:
                st = os.fstat(stream.fileno())
                if not stat.S_ISREG(st.st_mode):
                    raise ValueError('invalid attachment output')
                if st.st_size > MAX_ATTACHMENT_BYTES:
                    raise AttachmentTooLarge()
                mime = info.get('mime_type')
                yield stream, st.st_size, mime if mime in SAFE_MIME else 'application/octet-stream'
    finally:
        SLOTS.release()
