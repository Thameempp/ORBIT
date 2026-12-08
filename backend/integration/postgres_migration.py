"""One-time copy of Orbit's queue, audit history, call ledger and latency samples."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from config import BACKEND_DIR
from database import database_path
from models import reminder_source_identity
from services.automation_store import AutomationStore
from services.outbound_store import OutboundStore
from services.postgres import connect, database_url
from services.voice_latency import VoiceLatencyStore

AUTOMATION = ('automation_meta', 'automation_seen', 'automation_notifications', 'automation_batches',
              'reminder_history', 'reminder_google_outbox')
OUTBOUND = ('call_requests', 'call_status_events', 'outbound_sessions')
LATENCY = ('voice_latency_turns', 'voice_latency_summary')


def copy(source, tables, target):
    if not source.is_file():
        return {}
    result = {}
    with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True)) as sqlite:
        sqlite.row_factory = sqlite3.Row
        existing = {row[0] for row in sqlite.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in tables:
            if table not in existing:
                continue
            count = 0
            for row in sqlite.execute(f'SELECT * FROM {table}'):
                data = dict(row)
                if table == 'automation_notifications':
                    data.setdefault('source_key', reminder_source_identity(json.loads(data['payload'])))
                if table == 'reminder_history':
                    # Audit IDs are database-local. Preserve entries even when the
                    # destination has already used the same numeric IDs.
                    data.pop('id')
                    duplicate = target.execute('SELECT 1 FROM reminder_history WHERE reminder_id=? AND revision=? '
                                               'AND action=? AND created=? AND before_data=? AND after_data=?',
                                               tuple(data[name] for name in ('reminder_id', 'revision', 'action', 'created',
                                                                            'before_data', 'after_data'))).fetchone()
                    if duplicate:
                        continue
                columns = ','.join(data)
                placeholders = ','.join('?' for _ in data)
                count += target.execute(f'INSERT INTO {table} ({columns}) VALUES ({placeholders}) ON CONFLICT DO NOTHING',
                                        list(data.values())).rowcount
            result[table] = count
    return result


def migrate(automation, outbound, latency, dsn):
    AutomationStore(automation, dsn=dsn)
    OutboundStore(outbound, dsn=dsn)
    VoiceLatencyStore(latency, dsn=dsn)
    with connect(dsn) as target:
        target.execute('BEGIN IMMEDIATE')
        result = copy(automation, AUTOMATION, target)
        result.update(copy(outbound, OUTBOUND, target))
        result.update(copy(latency, LATENCY, target))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--automation', type=Path, default=database_path())
    outbound_path = Path(os.getenv('SIP_CALL_STATE_DB') or 'var/sip_calls.sqlite3')
    parser.add_argument('--outbound', type=Path, default=BACKEND_DIR / outbound_path)
    parser.add_argument('--latency', type=Path, default=BACKEND_DIR / 'var/voice_latency.sqlite3')
    args = parser.parse_args()
    if not (dsn := database_url()):
        parser.error('Set ORBIT_DATABASE_URL to the destination database.')
    print(json.dumps(migrate(args.automation, args.outbound, args.latency, dsn), indent=2))


if __name__ == '__main__':
    main()
