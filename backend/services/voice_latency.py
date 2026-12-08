"""Text-free voice timings and persisted rolling percentile summaries."""

import json
import math
import time

from config import BACKEND_DIR
from database import Database

WINDOW = 1000
STAGES = ('endpoint_ms', 'stt_final_ms', 'llm_first_token_ms', 'tts_first_byte_ms', 'first_audio_ms')


class VoiceLatencyStore(Database):
    def __init__(self, path=BACKEND_DIR / 'var' / 'voice_latency.sqlite3', *, dsn=None):
        super().__init__(path, dsn=dsn)
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.executescript("""
                CREATE TABLE IF NOT EXISTS voice_latency_turns (
                    id TEXT PRIMARY KEY, speech_end REAL NOT NULL, timings TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS voice_latency_order ON voice_latency_turns(speech_end,id);
                CREATE TABLE IF NOT EXISTS voice_latency_summary (
                    id INTEGER PRIMARY KEY, data TEXT NOT NULL
                );
            """)

    def save(self, turns):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            for turn_id, (speech_end, timings) in turns.items():
                db.execute('INSERT INTO voice_latency_turns VALUES (?,?,?) ON CONFLICT(id) '
                           'DO UPDATE SET timings=excluded.timings', (turn_id, speech_end, json.dumps(timings)))
            db.execute('DELETE FROM voice_latency_turns WHERE id IN (SELECT id FROM voice_latency_turns '
                       'ORDER BY speech_end DESC,id DESC LIMIT 2147483647 OFFSET ?)', (WINDOW,))
            turns = [json.loads(row[0]) for row in db.execute('SELECT timings FROM voice_latency_turns')]
            stages = {}
            for key in STAGES:
                values = sorted(turn[key] for turn in turns if key in turn)
                count = len(values)
                stages[key] = {'count': count, 'p50': values[math.ceil(.50 * count) - 1] if count else None,
                               'p95': values[math.ceil(.95 * count) - 1] if count else None}
            summary = {'turns': len(turns), 'window': WINDOW, 'updated_at': time.time(), 'stages': stages}
            db.execute('INSERT INTO voice_latency_summary VALUES (1,?) ON CONFLICT(id) '
                       'DO UPDATE SET data=excluded.data', (json.dumps(summary),))

    def summary(self):
        with self.connection() as db:
            row = db.execute('SELECT data FROM voice_latency_summary WHERE id=1').fetchone()
        return json.loads(row[0]) if row else {'turns': 0, 'window': WINDOW, 'stages': {}}
