"""Persist dispatch state and atomically claim outbound jobs across local workers."""

import json
import time

from services.call_store import CallStore
from services.postgres import database_url

TERMINAL = {"completed", "failed", "unknown"}


class OutboundStore(CallStore):
    keep_request_keys = True

    def __init__(self, path, *, dsn=None):
        super().__init__(path, dsn=database_url() if dsn is None else dsn)
        with self.connection() as db:
            if self.dsn:
                db.execute('BEGIN IMMEDIATE')
            db.execute("""
                CREATE TABLE IF NOT EXISTS outbound_sessions (
                    session_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    room_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    data TEXT NOT NULL,
                    created REAL NOT NULL,
                    updated REAL NOT NULL
                )
            """)
            db.execute('CREATE INDEX IF NOT EXISTS outbound_room ON outbound_sessions(room_name)')
            db.execute('CREATE INDEX IF NOT EXISTS outbound_request ON outbound_sessions(request_id)')

    def active_request(self, db, recipient):
        # Called inside reserve's transaction, across API/monitor processes.
        return db.execute("""SELECT r.* FROM call_requests r JOIN outbound_sessions s
            ON s.request_id=r.request_id WHERE r.recipient=? AND
            (s.status IN ('dialing','active','unknown') OR (s.status='connecting' AND s.created>?))
            ORDER BY s.created DESC LIMIT 1""", (recipient, time.time() - 120)).fetchone()

    def create_session(self, session_id, request_id, data):
        with self.connection() as db:
            self._create_session(db, session_id, request_id, data, time.time())

    @staticmethod
    def _create_session(db, session_id, request_id, data, now):
        db.execute("DELETE FROM outbound_sessions WHERE updated < ? AND status IN ('completed', 'failed')", (now - 86400,))
        db.execute("INSERT INTO outbound_sessions VALUES (?, ?, ?, 'connecting', ?, ?, ?)",
                   (session_id, request_id, data['room_name'], json.dumps(data), now, now))

    def reserve_session(self, session_id, request_id, recipient, payload, data, *, batch_id=None, **options):
        def create(db, now):
            if self.dsn and batch_id:
                batch = db.execute('SELECT state FROM automation_batches WHERE id=? FOR UPDATE', (batch_id,)).fetchone()
                if batch is None or batch['state'] != 'dispatching':
                    raise ValueError('This automation batch is no longer eligible to dial.')
            self._create_session(db, session_id, request_id, data, now)
        return self.reserve(request_id, recipient, payload, **options,
                            on_reserved=create)

    def by_request(self, request_id):
        with self.connection() as db:
            row = db.execute('SELECT session_id FROM outbound_sessions WHERE request_id=?', (request_id,)).fetchone()
        return self.session(row[0]) if row else None

    def unresolved(self, limit=20):
        with self.connection() as db:
            rows = db.execute("SELECT session_id FROM outbound_sessions WHERE status IN ('connecting','dialing','active','unknown') "
                              'ORDER BY updated LIMIT ?', (limit,)).fetchall()
        return [session for row in rows if (session := self.session(row[0]))]

    def provider_event(self, *, room=None, participant=None, carrier_sid=None, status=None,
                       occurred_at=None, answered=False, sip_call_id=None):
        """Apply independently authenticated evidence, including after a worker crash."""
        if not room and not carrier_sid:
            return
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            if room:
                rows = db.execute('SELECT * FROM outbound_sessions WHERE room_name=?', (room,)).fetchall()
            else:
                rows = db.execute('SELECT * FROM outbound_sessions WHERE data LIKE ?', ('%'+carrier_sid+'%',)).fetchall()
            for row in rows:
                data = json.loads(row['data'])
                if participant and participant != data.get('participant_identity'):
                    continue
                if not room and carrier_sid != data.get('twilio_call_sid'):
                    continue
                if carrier_sid and data.get('twilio_call_sid') not in (None, carrier_sid):
                    continue
                self._apply_provider_event(db, row, data, carrier_sid=carrier_sid, status=status, occurred_at=occurred_at,
                                           answered=answered, sip_call_id=sip_call_id)

    @staticmethod
    def _apply_provider_event(db, row, data, *, carrier_sid, status, occurred_at, answered, sip_call_id):
        timestamp = occurred_at or time.time()
        if timestamp + 1 < row['created']:
            return
        if carrier_sid:
            data['twilio_call_sid'] = carrier_sid
        if sip_call_id:
            data['sip_call_id'] = sip_call_id
        if (answered or status == 'active') and not data.get('answered_at'):
            data['answered_at'] = timestamp
        current = row['status']
        if status == 'ended':
            status = 'completed' if data.get('answered_at') else 'failed'
        if current == 'completed' or current == 'failed' and status not in ('completed',):
            status = current
        if status == 'dialing' and current == 'active':
            status = current
        status = status or current
        data['provider_event_at'] = max(timestamp, data.get('provider_event_at', 0))
        if status in ('active', 'completed'):
            data.pop('error', None)
        db.execute('UPDATE outbound_sessions SET status=?,data=?,updated=? WHERE session_id=?',
                   (status, json.dumps(data), time.time(), row['session_id']))
        if status in ('active', 'completed', 'failed'):
            result = session_response({**data, 'session_id': row['session_id'], 'status': status,
                                       'created_at': row['created'], 'updated_at': time.time()})
            db.execute("UPDATE call_requests SET state='accepted',result=? WHERE request_id=? AND state IN ('pending','unknown')",
                       (json.dumps({'success': True, 'mode': 'livekit_sip', **result}), row['request_id']))

    def session(self, session_id):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM outbound_sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not row:
                return None
            data = json.loads(row["data"])
            status = row["status"]
            updated = row["updated"]
            if status == "connecting" and time.time() - row["created"] > 120:
                status, updated = "failed", time.time()
                data["error"] = "No voice worker accepted this job within 120 seconds."
                db.execute("UPDATE outbound_sessions SET status = ?, data = ?, updated = ? "
                           "WHERE session_id = ? AND status = 'connecting'",
                           (status, json.dumps(data), updated, session_id))
                db.execute("UPDATE call_requests SET state='rejected' WHERE request_id=? AND state IN ('pending','unknown')",
                           (row['request_id'],))
            return {**data, "session_id": session_id, "request_id": row["request_id"],
                    "status": status, "created_at": row["created"], "updated_at": updated}

    def claim(self, session_id, *, room_name, phone_number):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM outbound_sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not row:
                raise ValueError("Outbound session is missing from the shared call ledger.")
            data = json.loads(row["data"])
            if row["room_name"] != room_name or data["phone_number"] != phone_number:
                raise ValueError("Outbound dispatch does not match its saved session.")
            if row["status"] != "connecting":
                return None
            # Dispatched jobs cannot be replayed hours later to trigger a call.
            if time.time() - row["created"] > 120:
                raise ValueError("Outbound dispatch expired before a worker accepted it.")
            db.execute("UPDATE outbound_sessions SET status = 'dialing', updated = ? WHERE session_id = ?",
                       (time.time(), session_id))
            return data

    def list_sessions(self, *, limit=20, offset=0):
        with self.connection() as db:
            total = db.execute("SELECT COUNT(*) FROM outbound_sessions").fetchone()[0]
            rows = db.execute("SELECT session_id FROM outbound_sessions ORDER BY created DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        calls = []
        for row in rows:
            session = self.session(row["session_id"])
            if not session:
                continue
            contexts = session.get("reminder_context", [])
            title = next((item.get("title") or item.get("subject") or item.get("summary") for item in contexts if item.get("title") or item.get("subject") or item.get("summary")), None)
            result = {**session_response(session), "title": title or "Personal check-in", "item_count": len(contexts)}
            calls.append(result)
        return {"calls": calls, "total": total, "next_offset": offset + limit if offset + limit < total else None}

    def update_session(self, session_id, status=None, **updates):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT status, data FROM outbound_sessions WHERE session_id = ?", (session_id,)).fetchone()
            if not row:
                return
            data = json.loads(row["data"])
            data.update(updates)
            next_status = row["status"] if row["status"] in TERMINAL else (status or row["status"])
            db.execute("UPDATE outbound_sessions SET status = ?, data = ?, updated = ? WHERE session_id = ?",
                       (next_status, json.dumps(data), time.time(), session_id))

    def dispatch_failed(self, session_id, request_id):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute("UPDATE call_requests SET state='unknown' WHERE request_id=? AND state='pending'", (request_id,))
            return bool(db.execute("UPDATE outbound_sessions SET status='unknown',updated=? WHERE session_id=? AND status='connecting'",
                                   (time.time(), session_id)).rowcount)


def session_response(session):
    """Only expose operational fields; phone, prompt and credentials stay private."""
    result = {key: session[key] for key in (
        "session_id", "status", "room_name", "dispatch_id", "participant_identity",
        "sip_call_id", "sip_participant_id", "created_at", "updated_at", "error", "provider",
        "answered_at", "agent_ready_at", "greeting_started_at",
    ) if key in session}
    if session.get("answered_at") and session["status"] == "completed":
        result["duration_seconds"] = max(0, round(session["updated_at"] - session["answered_at"]))
    return result
