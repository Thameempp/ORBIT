"""Persist dispatch state and atomically claim outbound jobs across local workers."""

import json
import time

from services.call_store import CallStore

TERMINAL = {"completed", "failed", "unknown"}


class OutboundStore(CallStore):
    def __init__(self, path):
        super().__init__(path)
        with self.connection() as db:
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

    def active_request(self, db, recipient):
        # Called inside reserve's transaction, across API/monitor processes.
        return db.execute("""SELECT r.* FROM call_requests r JOIN outbound_sessions s
            ON s.request_id=r.request_id WHERE r.recipient=? AND
            (s.status IN ('dialing','active','unknown') OR (s.status='connecting' AND s.created>?))
            ORDER BY s.created DESC LIMIT 1""", (recipient, time.time() - 120)).fetchone()

    def create_session(self, session_id, request_id, data):
        now = time.time()
        with self.connection() as db:
            db.execute(
                "DELETE FROM outbound_sessions WHERE updated < ? AND status IN ('completed', 'failed')",
                (now - 86400,),
            )
            db.execute(
                "INSERT INTO outbound_sessions VALUES (?, ?, ?, 'connecting', ?, ?, ?)",
                (session_id, request_id, data["room_name"], json.dumps(data), now, now),
            )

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
