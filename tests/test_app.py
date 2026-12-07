import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app import initialize, stop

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
