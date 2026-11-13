"""Import available historical browser transcripts once; never import phone callers."""

import argparse
import json
import re
from datetime import datetime
from pathlib import Path

from config import BACKEND_DIR
from services.conversations import ConversationStore

ANSI = re.compile(r'\x1b\[[0-9;]*m')
ROOM = re.compile(r'orbit-web-([a-f0-9]{32})')


def log_entries(path):
    with Path(path).open(errors='replace') as source:
        for line in source:
            if 'conversation_item_added ' not in line:
                continue
            line = ANSI.sub('', line)
            try:
                data = json.loads(line.split('conversation_item_added ', 1)[1])
                match = ROOM.fullmatch(data.get('room', ''))
                role, text = data.get('role'), data.get('lk.pii.text')
                if not match or role not in {'user', 'assistant'} or not isinstance(text, str) or not text.strip():
                    continue
                created = datetime.strptime(line[:23], '%Y-%m-%d %H:%M:%S,%f').timestamp()
            except (ValueError, TypeError, AttributeError):
                continue
            yield dict(session_id=match[1], role=role, text=text, created_at=created)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--log', type=Path, default=BACKEND_DIR / 'var/voice-worker.log')
    args = parser.parse_args()
    count = ConversationStore().import_legacy_messages(log_entries(args.log))
    print(json.dumps({'imported_messages': count, 'source': 'committed browser voice log', 'one_time': True}))


if __name__ == '__main__':
    main()
