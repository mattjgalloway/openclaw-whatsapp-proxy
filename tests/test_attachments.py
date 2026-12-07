from contextlib import contextmanager
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import attachments as a

CHAT='15550000001@s.whatsapp.net'
class AttachmentTests(unittest.TestCase):
    def fake(self, data=b'fake pdf', mime='application/pdf', symlink=None, oversize=False):
        def run(command, **kwargs):
            self.command=command;self.folder=Path(command[command.index('--output')+1]).parent
            target=self.folder/'payload'
            if symlink:target.symlink_to(symlink)
            else:
                target.write_bytes(data)
                if oversize:
                    with target.open('ab') as stream:stream.truncate(a.MAX_ATTACHMENT_BYTES+1)
            kwargs['stdout'].write(json.dumps({'success':True,'data':{'chat':CHAT,'id':'M1',
                                    'path':'/not/trusted','read_only':True,'mime_type':mime}}).encode())
        return run

    def test_fixed_readonly_cli_and_cleanup_and_untrusted_headers(self):
        with patch.object(a.subprocess,'run',side_effect=self.fake(mime='text/html\r\nInjected: yes')):
            with a.download_attachment(CHAT,'M1') as (stream,size,mime):
                self.assertEqual(stream.read(),b'fake pdf')
                self.assertEqual(size,8)
                self.assertEqual(mime,'application/octet-stream')
                self.assertTrue(self.folder.exists())
            self.assertFalse(self.folder.exists())
        self.assertEqual(self.command[:6],['/usr/local/bin/wacli','--store','/data/session','--read-only','--json','--timeout'])
        self.assertNotIn('--retry-on-phone',self.command)
        self.assertIn('--max-size-mb',self.command)
        self.assertIn('--id=M1',self.command)

    def test_oversize_symlink_failed_download_and_disconnect_cleanup(self):
        with patch.object(a.subprocess,'run',side_effect=self.fake(oversize=True)):
            with self.assertRaises(a.AttachmentTooLarge):
                with a.download_attachment(CHAT,'M1'):pass
            self.assertFalse(self.folder.exists())
        with tempfile.TemporaryDirectory() as root:
            secret=Path(root)/'private';secret.write_text('never return')
            with patch.object(a.subprocess,'run',side_effect=self.fake(symlink=secret)):
                with self.assertRaises(OSError):
                    with a.download_attachment(CHAT,'M1'):pass
                self.assertFalse(self.folder.exists())
        def failed(command,**kwargs):
            self.folder=Path(command[command.index('--output')+1]).parent
            (self.folder/'partial').write_bytes(b'partial')
            raise subprocess.TimeoutExpired(command,25)
        with patch.object(a.subprocess,'run',side_effect=failed):
            with self.assertRaises(subprocess.TimeoutExpired):
                with a.download_attachment(CHAT,'M1'):pass
            self.assertFalse(self.folder.exists())
        with patch.object(a.subprocess,'run',side_effect=self.fake()):
            with self.assertRaises(BrokenPipeError):
                with a.download_attachment(CHAT,'M1'):raise BrokenPipeError()
            self.assertFalse(self.folder.exists())

    def test_concurrency_rejects_without_starting_cli(self):
        a.SLOTS.acquire()
        try:
            with patch.object(a.subprocess,'run') as run:
                with self.assertRaises(a.AttachmentBusy):
                    with a.download_attachment(CHAT,'M1'):pass
                run.assert_not_called()
        finally:a.SLOTS.release()
