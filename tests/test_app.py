import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import initialize, stop, chats_command

class LifecycleTests(unittest.TestCase):
    def test_secret_creation_permissions_and_restart_stability(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'data'
            with patch('app.os.geteuid',return_value=10001):
                initialize(root)
                token=(root/'api_token').read_text()
                initialize(root)
            self.assertEqual(token,(root/'api_token').read_text())
            self.assertEqual(len(token.strip()),64)
            self.assertEqual((root/'api_token').stat().st_mode & 0o777,0o600)
            self.assertEqual(root.stat().st_mode & 0o777,0o700)
            self.assertTrue((root/'session').is_dir())
            self.assertTrue((root/'state').is_dir())

    def test_graceful_child_shutdown_and_idempotence(self):
        child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'],start_new_session=True)
        try:
            stop(child)
            self.assertIsNotNone(child.poll())
            stop(child)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()

class ChatDiscoveryTests(unittest.TestCase):
    def test_readable_search_and_json_are_fixed_read_only_arguments(self):
        command=chats_command(['--query=--send','--limit','100','--json'])
        self.assertIn('--read-only',command)
        self.assertIn('--json',command)
        self.assertEqual(command[-4:],['chats','list','--query=--send','--limit=100'])
        self.assertIn('--full',chats_command([]))
        with self.assertRaises(SystemExit):chats_command(['--limit','0'])

class PushLifecycleTests(unittest.TestCase):
    def test_empty_and_search_only_policies_do_not_launch_bridge_or_need_hook_token(self):
        import app
        from unittest.mock import Mock
        for chats in ([],[{'jid':'15550000001@s.whatsapp.net','name':'Synthetic','push':False}],
                      [{'jid':'15550000001@s.whatsapp.net','name':'Synthetic','push':True}]):
            handlers={};child=Mock();child.poll.return_value=None
            with tempfile.TemporaryDirectory() as root, \
                 patch('chatconfig.load_chats',return_value=chats), \
                 patch.dict(os.environ,{'OPENCLAW_HOOK_URL':'https://example.invalid/hooks/unused'}), \
                 patch('app.DATA',Path(root)), \
                 patch('app.signal.signal',side_effect=lambda sig,fn:handlers.update({sig:fn})), \
                 patch('app.subprocess.Popen',return_value=child) as launch, \
                 patch('app.time.sleep',side_effect=lambda _:handlers[app.signal.SIGTERM]()), \
                 patch('app.stop'),patch('app.emit'):
                app.serve()
                scripts=[c.args[0][-1] for c in launch.call_args_list]
                self.assertEqual('/app/bridge.py' in scripts,any(c['push'] for c in chats))
                self.assertIn('/app/service.py',scripts)
