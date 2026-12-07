"""Operator-owned chat policy. File mode is authoritative; no archive discovery."""
import os
from pathlib import Path
import re
import yaml

JID = re.compile(r"[0-9]+@(s\.whatsapp\.net|g\.us|lid)\Z")

class StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError('YAML aliases are not supported')
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise ValueError('duplicate or invalid YAML key')
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def load_chats(env=None):
    env = os.environ if env is None else env
    path = env.get('CHATS_FILE', '').strip()
    if path:
        try:
            with Path(path).open('rb') as stream:
                raw = stream.read(262145)
            if len(raw) > 262144:
                raise ValueError()
            doc = yaml.load(raw, Loader=StrictLoader)
            if not isinstance(doc, dict) or set(doc) != {'chats'} or not isinstance(doc['chats'], list):
                raise ValueError()
            rows = doc['chats']
        except Exception:
            # Parser diagnostics can contain private file contents. Never echo them.
            raise ValueError('CHATS_FILE must be a readable valid chat policy') from None
    else:
        allowed = [j.strip() for j in env.get('ALLOWED_CHATS', '').split(',') if j.strip()]
        pushed = {j.strip() for j in env.get('PUSH_CHATS', '').split(',') if j.strip()}
        if not pushed <= set(allowed):
            raise ValueError('PUSH_CHATS must be included in ALLOWED_CHATS')
        rows = [{'jid': j, 'name': '', 'push': j in pushed} for j in allowed]
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or set(row) - {'jid', 'name', 'push'}:
            raise ValueError('chat policy contains invalid fields')
        jid, name, push = row.get('jid'), row.get('name', ''), row.get('push', False)
        if (not isinstance(jid, str) or not JID.fullmatch(jid) or jid in seen
                or not isinstance(name, str) or len(name) > 200
                or any(ord(c) < 32 or ord(c) == 127 for c in name) or type(push) is not bool):
            raise ValueError('chat policy requires unique exact JIDs, text labels and boolean push')
        seen.add(jid)
        result.append({'jid': jid, 'name': name, 'push': push})
    return result
