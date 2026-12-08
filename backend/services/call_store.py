"""SQLite ledger for cross-worker call idempotency; no conversation data."""

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from services.postgres import connect
DEDUP_SECONDS = 600
RETENTION_SECONDS = 86400
TERMINAL_STATUSES = frozenset({"completed", "busy", "failed", "no-answer", "canceled"})
CALL_STATUSES = TERMINAL_STATUSES | {"queued", "initiated", "ringing", "in-progress"}


class DuplicateCallError(RuntimeError):
    pass


class CallStore:
    keep_request_keys = False

    def __init__(self, path: Path, *, dsn=''):
        self.path = Path(path)
        self.dsn = dsn
        if not dsn:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            if self.dsn:
                db.execute('BEGIN IMMEDIATE')
            db.execute("""
                CREATE TABLE IF NOT EXISTS call_requests (
                    request_id TEXT PRIMARY KEY,
                    recipient TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    created REAL NOT NULL,
                    state TEXT NOT NULL,
                    call_sid TEXT,
                    result TEXT
                )
            """)
            db.execute("CREATE INDEX IF NOT EXISTS recipient_idx ON call_requests(recipient)")
            db.execute("CREATE INDEX IF NOT EXISTS call_sid_idx ON call_requests(call_sid)")
            db.execute("""
                CREATE TABLE IF NOT EXISTS call_status_events (
                    call_sid TEXT PRIMARY KEY, status TEXT NOT NULL, created REAL NOT NULL
                )
            """)

    @contextmanager
    def connection(self):
        if self.dsn:
            with connect(self.dsn) as db:
                yield db
            return
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def active_request(self, db, recipient):
        return None

    def reserve(self, request_id, recipient, payload, *, recipient_cooldown_seconds=DEDUP_SECONDS, on_reserved=None):
        if isinstance(recipient_cooldown_seconds, bool) or not isinstance(recipient_cooldown_seconds, int) or not 1 <= recipient_cooldown_seconds <= 86400:
            raise ValueError("Recipient cooldown must be between 1 and 86400 seconds.")
        now = time.time()
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            # Unknown requests never expire: a crash may follow API acceptance.
            if not self.keep_request_keys:
                db.execute("DELETE FROM call_requests WHERE created < ? AND state IN ('accepted', 'rejected')",
                           (now - RETENTION_SECONDS,))
            db.execute("DELETE FROM call_status_events WHERE created < ?", (now - RETENTION_SECONDS,))
            row = db.execute(
                "SELECT * FROM call_requests WHERE request_id = ?", (request_id,)
            ).fetchone()
            if row:
                if row["payload"] != payload:
                    raise DuplicateCallError("Idempotency key was already used with different call parameters.")
                return self.replay(row)
            active = self.active_request(db, recipient)
            if active:
                if active["payload"] == payload:
                    result = self.replay(active)
                    db.execute("INSERT INTO call_requests VALUES (?, ?, ?, ?, 'accepted', ?, ?)",
                               (request_id, recipient, payload, active["created"], active["call_sid"], json.dumps(result)))
                    return result
                raise DuplicateCallError("A call to this recipient is already connecting, active or unresolved.")
            row = db.execute(
                """SELECT * FROM call_requests WHERE recipient = ? AND
                   (state IN ('pending', 'unknown') OR (created > ? AND state = 'accepted'))
                   ORDER BY created DESC LIMIT 1""",
                (recipient, now - recipient_cooldown_seconds),
            ).fetchone()
            if row:
                if row["payload"] != payload:
                    raise DuplicateCallError("A recent call to this recipient uses different parameters.")
                result = self.replay(row)
                # Preserve this alias key beyond the recipient cooldown too.
                db.execute(
                    "INSERT INTO call_requests VALUES (?, ?, ?, ?, 'accepted', ?, ?)",
                    (request_id, recipient, payload, row["created"], row["call_sid"], json.dumps(result)),
                )
                return result
            db.execute(
                "INSERT INTO call_requests VALUES (?, ?, ?, ?, 'pending', NULL, NULL)",
                (request_id, recipient, payload, now),
            )
            if on_reserved:
                on_reserved(db, now)
            return None

    @staticmethod
    def replay(row):
        if row["state"] == "accepted":
            return json.loads(row["result"])
        raise DuplicateCallError(
            f"Previous call request is {row['state']}; no new call was placed. "
            "Check Twilio call logs before attempting another request."
        )

    def accept(self, request_id, result):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            # A very short call may finish before calls.create returns locally.
            event = db.execute(
                "SELECT status FROM call_status_events WHERE call_sid = ?", (result.get("call_sid"),)
            ).fetchone()
            if event:
                result["call_status"] = event["status"]
            db.execute(
                "UPDATE call_requests SET state = 'accepted', call_sid = ?, result = ? WHERE request_id = ?",
                (result.get("call_sid"), json.dumps(result), request_id),
            )

    def fail(self, request_id, *, rejected):
        with self.connection() as db:
            db.execute(
                "UPDATE call_requests SET state = ? WHERE request_id = ?",
                ("rejected" if rejected else "unknown", request_id),
            )

    def update_status(self, call_sid, status):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            event = db.execute(
                "SELECT status FROM call_status_events WHERE call_sid = ?", (call_sid,)
            ).fetchone()
            if event and event["status"] in TERMINAL_STATUSES:
                return
            db.execute(
                "INSERT INTO call_status_events VALUES (?, ?, ?) "
                "ON CONFLICT(call_sid) DO UPDATE SET status = excluded.status, created = excluded.created",
                (call_sid, status, time.time()),
            )
            rows = db.execute(
                "SELECT request_id, result FROM call_requests WHERE call_sid = ? AND state = 'accepted'",
                (call_sid,),
            ).fetchall()
            for row in rows:
                result = json.loads(row["result"])
                if result["call_status"] in TERMINAL_STATUSES:
                    continue
                result["call_status"] = status
                db.execute(
                    "UPDATE call_requests SET result = ? WHERE request_id = ?",
                    (json.dumps(result), row["request_id"]),
                )
