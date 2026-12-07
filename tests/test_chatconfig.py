from pathlib import Path
import tempfile
import unittest
from chatconfig import load_chats
from bridge import settings

CHAT = '15550000001@s.whatsapp.net'
class ChatConfigTests(unittest.TestCase):
    def load(self, text, **env):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'chats.yaml';path.write_text(text)
            return load_chats(dict(env, CHATS_FILE=str(path)))

    def test_comments_names_defaults_and_file_authority(self):
        rows = self.load('chats:\n  # operator comment\n  - jid: "'+CHAT+'"\n    name: A friendly name\n', ALLOWED_CHATS='invalid', PUSH_CHATS='invalid')
        self.assertEqual(rows, [{'jid':CHAT,'name':'A friendly name','push':False}])
        self.assertEqual(self.load('chats: []'), [])

    def test_file_controls_bridge_push_and_labels_are_not_identifiers(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root)/'chats.yaml'
            path.write_text('chats:\n- jid: "'+CHAT+'"\n  name: Example\n  push: true\n')
            self.assertEqual(settings({'CHATS_FILE':str(path),'PUSH_CHATS':'invalid'}), (60,{CHAT}))

    def test_invalid_yaml_schema_and_no_content_in_errors(self):
        for text in ['[', 'chats: null', 'chats: []\nchats: []', 'chats: !!python/object:secret {}',
                     'chats: &x [*x]', 'chats: []\nother: true',
                     'chats:\n- jid: "'+CHAT+'"\n  push: "false"',
                     'chats:\n- jid: "'+CHAT+'"\n  pussh: true',
                     'chats:\n- jid: "'+CHAT+'"\n- jid: "'+CHAT+'"',
                     'chats:\n- jid: missing-suffix']:
            with self.subTest(text=text), self.assertRaises(ValueError) as e:
                self.load(text)
            self.assertNotIn(CHAT, str(e.exception))
        with self.assertRaises(ValueError): load_chats({'CHATS_FILE':'/nonexistent','ALLOWED_CHATS':CHAT})

    def test_env_compatibility_and_push_subset(self):
        self.assertEqual(settings({'ALLOWED_CHATS':CHAT,'PUSH_CHATS':CHAT}), (60,{CHAT}))
        with self.assertRaises(ValueError):load_chats({'PUSH_CHATS':CHAT})
        with self.assertRaises(ValueError):load_chats({'ALLOWED_CHATS':'bad'})
