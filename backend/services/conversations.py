"""Durable, single-owner voice conversations. Nothing is stored in browser storage."""

import json
import hashlib
import os
import re
import time
from pathlib import Path
from uuid import UUID, uuid4

from config import BACKEND_DIR
from database import Database
from services.conversation_retention import RetentionPolicy


def conversation_database_path():
    path = Path(os.getenv("ORBIT_CONVERSATION_DB") or "var/conversations.sqlite3").expanduser()
    return path if path.is_absolute() else BACKEND_DIR / path


class ConversationStore(Database):
    def __init__(self, path=None):
        super().__init__(path or conversation_database_path())
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS voice_conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS voice_memory_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS voice_runtime_errors (
                    session_id TEXT PRIMARY KEY, code TEXT NOT NULL, message TEXT NOT NULL, created REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS voice_memory_sessions (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES voice_conversations(id),
                    created REAL NOT NULL, closed REAL);
                CREATE TABLE IF NOT EXISTS voice_messages (
                    id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES voice_conversations(id),
                    session_id TEXT NOT NULL REFERENCES voice_memory_sessions(id), item_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user','assistant')), content TEXT NOT NULL,
                    created REAL NOT NULL, interrupted INTEGER NOT NULL DEFAULT 0,
                    provisional INTEGER NOT NULL DEFAULT 0, UNIQUE(session_id,item_id));
                CREATE INDEX IF NOT EXISTS voice_messages_conversation ON voice_messages(conversation_id,id);
                CREATE TABLE IF NOT EXISTS voice_saved_activities (
                    id TEXT NOT NULL, conversation_id TEXT NOT NULL REFERENCES voice_conversations(id),
                    session_id TEXT NOT NULL REFERENCES voice_memory_sessions(id),
                    event TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL,
                    PRIMARY KEY(conversation_id,id));
            """)
            db.execute('BEGIN IMMEDIATE')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(voice_conversations)')}
            if 'retained' not in columns:
                db.execute('ALTER TABLE voice_conversations ADD COLUMN retained INTEGER NOT NULL DEFAULT 1')
            if 'first_input' not in columns:
                db.execute('ALTER TABLE voice_conversations ADD COLUMN first_input REAL')
            if 'last_voice_engagement' not in columns:
                db.execute('ALTER TABLE voice_conversations ADD COLUMN last_voice_engagement REAL')
                # Existing transcripts already represent an ongoing conversation.
                db.execute('''UPDATE voice_conversations SET last_voice_engagement=
                    (SELECT MAX(created) FROM voice_messages WHERE conversation_id=voice_conversations.id)''')
            session_columns = {row['name'] for row in db.execute('PRAGMA table_info(voice_memory_sessions)')}
            if 'finalized' not in session_columns:
                db.execute('ALTER TABLE voice_memory_sessions ADD COLUMN finalized REAL')
                db.execute('UPDATE voice_memory_sessions SET finalized=closed WHERE closed IS NOT NULL')
        os.chmod(self.path, 0o600)

    def _new(self, db, conversation_id=None):
        now, identifier = time.time(), UUID(conversation_id).hex if conversation_id else uuid4().hex
        db.execute("INSERT INTO voice_conversations(id,title,created,updated,retained) VALUES (?,?,?,?,0)", (identifier, "New conversation", now, now))
        db.execute("INSERT OR REPLACE INTO voice_memory_state VALUES ('current',?)", (identifier,))
        return identifier

    def _current(self, db, create=False):
        row = db.execute("SELECT c.id FROM voice_conversations c JOIN voice_memory_state s ON s.value=c.id WHERE s.key='current'").fetchone()
        if not row:
            row = db.execute("""SELECT c.id FROM voice_conversations c ORDER BY
                EXISTS(SELECT 1 FROM voice_messages m WHERE m.conversation_id=c.id AND m.role='user') DESC,
                c.retained DESC,c.updated DESC LIMIT 1""").fetchone()
            if row:
                db.execute("INSERT OR REPLACE INTO voice_memory_state VALUES ('current',?)", (row['id'],))
        return row['id'] if row else self._new(db) if create else None

    def create(self):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            self._prune_pending(db)
            identifier = self._new(db)
        return self.snapshot(identifier)

    def activate(self, conversation_id):
        identifier = UUID(conversation_id).hex
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM voice_conversations WHERE id=? AND retained=1', (identifier,)).fetchone():
                raise ValueError('Saved conversation not found.')
            db.execute("INSERT OR REPLACE INTO voice_memory_state VALUES ('current',?)", (identifier,))
        return self.snapshot(identifier)

    def bind_session(self, session_id, conversation_id=None):
        session_id = UUID(session_id).hex
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            identifier = UUID(conversation_id).hex if conversation_id else self._current(db, create=True)
            if not db.execute("SELECT 1 FROM voice_conversations WHERE id=?", (identifier,)).fetchone():
                raise ValueError("Saved conversation not found.")
            db.execute("INSERT INTO voice_memory_sessions(id,conversation_id,created) VALUES (?,?,?)", (session_id, identifier, time.time()))
        return identifier

    def session_conversation(self, session_id):
        with self.connection() as db:
            row = db.execute("SELECT conversation_id FROM voice_memory_sessions WHERE id=?", (UUID(session_id).hex,)).fetchone()
        if not row:
            raise ValueError("This voice session has no saved conversation. Start a new voice session.")
        return row['conversation_id']

    def save_voice_error(self, session_id, code, message):
        """Short-lived operational metadata, with no transcript or provider payload."""
        now = time.time()
        with self.connection() as db:
            db.execute('DELETE FROM voice_runtime_errors WHERE created<?', (now - 3600,))
            db.execute('INSERT OR REPLACE INTO voice_runtime_errors VALUES (?,?,?,?)',
                       (UUID(session_id).hex, code, message, now))

    def voice_error(self, session_id):
        with self.connection() as db:
            row = db.execute('SELECT code,message FROM voice_runtime_errors WHERE session_id=? AND created>=?',
                             (UUID(session_id).hex, time.time() - 3600)).fetchone()
        return dict(row) if row else None

    def _metadata(self, row):
        return {"id": row['id'], "title": row['title'], "created_at": row['created'], "updated_at": row['updated'], 'retained': bool(row['retained'])}

    def is_retained(self, conversation_id):
        with self.connection() as db:
            row = db.execute('SELECT retained FROM voice_conversations WHERE id=?', (conversation_id,)).fetchone()
        return bool(row and row['retained'])

    def claim_voice_engagement(self, conversation_id, *, now, wake_after, opening_only=False):
        """Atomically gate greetings across reconnects; store only timing metadata.

        Normal user turns always refresh engagement. An idle opening refreshes
        it only when due, so merely reconnecting cannot postpone a real welcome.
        This never retains a short transcript or changes the conversation title.
        """
        identifier = UUID(conversation_id).hex
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT last_voice_engagement FROM voice_conversations WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise ValueError('Saved conversation not found.')
            latest = db.execute('SELECT MAX(created) FROM voice_messages WHERE conversation_id=?', (identifier,)).fetchone()[0]
            previous = max((stamp for stamp in (row['last_voice_engagement'], latest) if stamp is not None), default=None)
            kind = 'first' if previous is None else 'return' if now - previous >= wake_after else None
            if not opening_only or kind:
                db.execute('UPDATE voice_conversations SET last_voice_engagement=? WHERE id=?',
                           (max(previous or now, now), identifier))
        return kind

    def touch_voice_engagement(self, conversation_id, *, now):
        with self.connection() as db:
            db.execute('''UPDATE voice_conversations SET last_voice_engagement=
                MAX(COALESCE(last_voice_engagement,?),?) WHERE id=?''', (now, now, UUID(conversation_id).hex))

    def _message(self, row):
        return {"id": row['id'], "role": row['role'], "text": row['content'], "created_at": row['created'],
                "interrupted": bool(row['interrupted']), "conversation_id": row['conversation_id']}

    def list(self, limit=20, offset=0):
        policy = RetentionPolicy.from_env()
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            self._prune_pending(db)
            rows = db.execute("""SELECT c.*, (SELECT COUNT(*) FROM voice_messages m WHERE m.conversation_id=c.id) AS message_count
                FROM voice_conversations c WHERE c.retained=1 ORDER BY c.updated DESC,c.created DESC,c.id LIMIT ? OFFSET ?""", (limit, offset)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM voice_conversations WHERE retained=1").fetchone()[0]
        return {"conversations": [{**self._metadata(row), 'message_count': row['message_count']} for row in rows], "total": total,
                "next_offset": offset + limit if offset + limit < total else None,
                'retention': {'min_seconds': policy.min_seconds, 'min_user_messages': policy.min_user_messages}}

    def snapshot(self, conversation_id=None):
        with self.connection() as db:
            identifier = UUID(conversation_id).hex if conversation_id else self._current(db)
            if identifier is None:
                return {"conversation": None, "messages": [], "activities": []}
            row = db.execute("SELECT * FROM voice_conversations WHERE id=?", (identifier,)).fetchone()
            if not row:
                raise ValueError("Saved conversation not found.")
            messages = db.execute("SELECT * FROM voice_messages WHERE conversation_id=? ORDER BY id DESC LIMIT 60", (identifier,)).fetchall()
            activities = db.execute("SELECT event FROM voice_saved_activities WHERE conversation_id=? ORDER BY created DESC LIMIT 500", (identifier,)).fetchall()
        return {"conversation": self._metadata(row), "messages": [self._message(item) for item in reversed(messages)],
                "activities": [json.loads(item['event']) for item in reversed(activities)]}

    def transcript(self, conversation_id, limit=100, offset=0):
        identifier = UUID(conversation_id).hex
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM voice_conversations WHERE id=?", (identifier,)).fetchone():
                raise ValueError("Saved conversation not found.")
            rows = db.execute("SELECT * FROM voice_messages WHERE conversation_id=? ORDER BY id LIMIT ? OFFSET ?", (identifier, limit, offset)).fetchall()
            total = db.execute("SELECT COUNT(*) FROM voice_messages WHERE conversation_id=?", (identifier,)).fetchone()[0]
        return {"messages": [self._message(row) for row in rows], "total": total,
                "next_offset": offset + limit if offset + limit < total else None}

    def add_message(self, session_id, item_id, role, text, *, created_at=None, interrupted=False, provisional=False):
        if role not in {'user', 'assistant'} or not text or not text.strip():
            return
        session_id = UUID(session_id).hex
        identifier, now = self.session_conversation(session_id), time.time() if created_at is None else created_at
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT id FROM voice_messages WHERE session_id=? AND item_id=?", (session_id, item_id)).fetchone()
            if role == 'user' and not provisional and not existing:
                # Replace the final STT segments with the committed turn, without duplicates.
                db.execute("DELETE FROM voice_messages WHERE session_id=? AND provisional=1 AND created<=?", (session_id, now + 0.05))
            db.execute("""INSERT INTO voice_messages(conversation_id,session_id,item_id,role,content,created,interrupted,provisional)
                VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(session_id,item_id) DO UPDATE SET
                content=excluded.content,interrupted=excluded.interrupted,provisional=excluded.provisional""",
                (identifier, session_id, item_id, role, text, now, int(interrupted), int(provisional)))
            db.execute("UPDATE voice_conversations SET retained=1,updated=MAX(updated,?), first_input=CASE WHEN ?='user' THEN COALESCE(first_input,?) ELSE first_input END, title=CASE WHEN title='New conversation' AND ?='user' THEN ? ELSE title END WHERE id=?",
                       (now, role, now, role, " ".join(text.split())[:72], identifier))

    def commit_session_memory(self, session_id, messages, activities, *, first_input=None):
        identifier = self.session_conversation(session_id)
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            for item in messages:
                db.execute("""INSERT INTO voice_messages(conversation_id,session_id,item_id,role,content,created,interrupted,provisional)
                    VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(session_id,item_id) DO UPDATE SET
                    content=excluded.content,interrupted=excluded.interrupted,provisional=excluded.provisional""",
                    (identifier, session_id, item['item_id'], item['role'], item['text'], item['created_at'], int(item['interrupted']), int(item['provisional'])))
            for event in activities:
                db.execute('INSERT OR IGNORE INTO voice_saved_activities VALUES (?,?,?,?,?,?)',
                           (event['id'], identifier, session_id, json.dumps(event), event['started_at'] / 1000,
                            (event.get('finished_at') or event['started_at']) / 1000))
            first_user = next((item['text'] for item in messages if item['role'] == 'user'), 'New conversation')
            latest = max((item['created_at'] for item in messages), default=time.time())
            db.execute("""UPDATE voice_conversations SET retained=1,updated=MAX(updated,?),first_input=COALESCE(first_input,?),
                title=CASE WHEN title='New conversation' THEN ? ELSE title END WHERE id=?""",
                       (latest, first_input, ' '.join(first_user.split())[:72], identifier))

    def save_activity(self, session_id, event):
        session_id = UUID(session_id).hex
        identifier, now = self.session_conversation(session_id), time.time()
        with self.connection() as db:
            row = db.execute("SELECT * FROM voice_saved_activities WHERE conversation_id=? AND id=?", (identifier, event['id'])).fetchone()
            existing = json.loads(row['event']) if row else None
            if existing and existing['status'] in {'succeeded', 'failed'}:
                return existing
            if existing and existing['status'] == 'uncertain' and event['status'] == 'running':
                return existing
            started = row['created'] if row else now
            public = {**event, "started_at": started * 1000}
            if event['status'] != 'running':
                public['finished_at'] = now * 1000
            db.execute("INSERT INTO voice_saved_activities VALUES (?,?,?,?,?,?) ON CONFLICT(conversation_id,id) DO UPDATE SET event=excluded.event,updated=excluded.updated",
                       (event['id'], identifier, session_id, json.dumps(public), started, now))
            db.execute("UPDATE voice_conversations SET retained=1,updated=MAX(updated,?) WHERE id=?", (now, identifier))
        return public

    def close_session(self, session_id, *, final=False):
        session_id = UUID(session_id).hex
        now = time.time()
        with self.connection() as db:
            db.execute("UPDATE voice_memory_sessions SET closed=COALESCE(closed,?) WHERE id=?", (now, session_id))
            if final:
                db.execute('UPDATE voice_memory_sessions SET finalized=COALESCE(finalized,?) WHERE id=?', (now, session_id))
            for row in db.execute("SELECT * FROM voice_saved_activities WHERE session_id=?", (session_id,)).fetchall():
                event = json.loads(row['event'])
                if event['status'] == 'running':
                    event.update(status='uncertain', finished_at=now * 1000)
                    db.execute("UPDATE voice_saved_activities SET event=?,updated=? WHERE conversation_id=? AND id=?", (json.dumps(event), now, row['conversation_id'], row['id']))
            if final:
                self._prune_pending(db)

    def _discard(self, db, identifier):
        current = db.execute("SELECT value FROM voice_memory_state WHERE key='current'").fetchone()
        db.execute('DELETE FROM voice_saved_activities WHERE conversation_id=?', (identifier,))
        db.execute('DELETE FROM voice_messages WHERE conversation_id=?', (identifier,))
        db.execute('DELETE FROM voice_memory_sessions WHERE conversation_id=?', (identifier,))
        if current and current['value'] == identifier:
            # Keep only an empty draft ID so an already-open page can start again.
            db.execute("UPDATE voice_conversations SET retained=0,first_input=NULL,title='New conversation' WHERE id=?", (identifier,))
        else:
            db.execute('DELETE FROM voice_conversations WHERE id=?', (identifier,))

    def _prune_pending(self, db):
        rows = db.execute("""SELECT c.id FROM voice_conversations c WHERE c.retained=0 AND NOT EXISTS
            (SELECT 1 FROM voice_memory_sessions s WHERE s.conversation_id=c.id AND s.finalized IS NULL AND s.created>?)""", (time.time() - 1800,)).fetchall()
        for row in rows:
            self._discard(db, row['id'])

    def remove_existing_short(self, *, policy=None):
        policy = policy or RetentionPolicy.from_env()
        removed = 0
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute("""SELECT c.id,c.first_input,
                COUNT(CASE WHEN m.role='user' AND m.provisional=0 THEN 1 END) AS users,
                MIN(CASE WHEN m.role='user' THEN m.created END) AS first_user,MAX(m.created) AS latest
                FROM voice_conversations c LEFT JOIN voice_messages m ON m.conversation_id=c.id
                WHERE c.retained=1 AND NOT EXISTS (SELECT 1 FROM voice_memory_sessions s
                    WHERE s.conversation_id=c.id AND s.finalized IS NULL AND s.created>?) GROUP BY c.id""", (time.time() - 1800,)).fetchall()
            for row in rows:
                if not policy.qualifies(user_messages=row['users'], first_input=row['first_input'] if row['first_input'] is not None else row['first_user'],
                                        latest=row['latest'] or 0, any_user=row['first_user'] is not None):
                    self._discard(db, row['id'])
                    removed += 1
        return removed

    def recent_context(self, conversation_id, max_messages=40, max_chars=24000):
        with self.connection() as db:
            rows = db.execute("SELECT * FROM voice_messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?", (conversation_id, max_messages)).fetchall()
        selected, remaining = [], max_chars
        for row in rows:
            text = row['content'][:min(8000, remaining)]
            if not text:
                break
            selected.append({**self._message(row), "text": text})
            remaining -= len(text)
        return list(reversed(selected))

    def search(self, query, limit=8, conversation_id=None):
        if not isinstance(query, str) or not query.strip() or len(query) > 200:
            raise ValueError("Use 1-200 characters of research or conversation keywords.")
        words = list(dict.fromkeys(re.findall(r'\w+', query.casefold())))[:12]
        if not words:
            raise ValueError("Include a word to search saved conversations.")
        clauses = ['c.retained=1', *["instr(lower(m.content),lower(?))>0" for _ in words]]
        values = list(words)
        if conversation_id:
            clauses.append('m.conversation_id=?')
            values.append(UUID(conversation_id).hex)
        with self.connection() as db:
            rows = db.execute("SELECT m.*,c.title AS conversation_title FROM voice_messages m JOIN voice_conversations c ON c.id=m.conversation_id WHERE " + ' AND '.join(clauses) + " ORDER BY m.id DESC LIMIT ?", [*values, limit]).fetchall()
        matches = []
        for row in rows:
            text = row['content']
            start = max(0, text.casefold().find(words[0]) - 180)
            matches.append({**self._message(row), "text": text[start:start + 1200],
                            "conversation_title": row['conversation_title'], "truncated": len(text) > 1200})
        return {"matches": matches}

    def read_message(self, message_id, offset=0, length=6000):
        with self.connection() as db:
            row = db.execute("SELECT * FROM voice_messages WHERE id=?", (message_id,)).fetchone()
        if not row:
            raise ValueError("Saved message not found.")
        text = row['content']
        return {**self._message(row), "text": text[offset:offset + length],
                "next_offset": offset + length if offset + length < len(text) else None}

    def import_legacy_messages(self, entries):
        """One-time import of committed browser transcripts from the old worker log."""
        imported = 0
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute("SELECT 1 FROM voice_memory_state WHERE key='legacy_log_import_v1'").fetchone():
                return 0
            known = {row['id'] for row in db.execute('SELECT id FROM voice_memory_sessions')}
            for entry in entries:
                session_id = UUID(entry['session_id']).hex
                if session_id in known:
                    continue
                created = entry['created_at']
                db.execute('INSERT OR IGNORE INTO voice_conversations(id,title,created,updated) VALUES (?,?,?,?)', (session_id, 'New conversation', created, created))
                db.execute('INSERT OR IGNORE INTO voice_memory_sessions(id,conversation_id,created,closed,finalized) VALUES (?,?,?,?,?)', (session_id, session_id, created, created, created))
                key = 'legacy:' + hashlib.sha256(f"{created}:{entry['role']}:{entry['text']}".encode()).hexdigest()
                cursor = db.execute('INSERT OR IGNORE INTO voice_messages(conversation_id,session_id,item_id,role,content,created) VALUES (?,?,?,?,?,?)',
                                    (session_id, session_id, key, entry['role'], entry['text'], created))
                imported += cursor.rowcount
                db.execute("UPDATE voice_conversations SET created=MIN(created,?),updated=MAX(updated,?),title=CASE WHEN title='New conversation' AND ?='user' THEN ? ELSE title END WHERE id=?",
                           (created, created, entry['role'], ' '.join(entry['text'].split())[:72], session_id))
            db.execute("INSERT INTO voice_memory_state VALUES ('legacy_log_import_v1',?)", (str(time.time()),))
        return imported
