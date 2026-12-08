"""Durable Google observations, reminder queue and outbound notification batches."""

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

from database import Database
from models import reminder_source_identity


class AutomationStore(Database):
    def __init__(self, path: Path, *, dsn=None):
        super().__init__(path, dsn=dsn)
        with self.connection() as db:
            if self.dsn:
                db.execute('BEGIN IMMEDIATE')
            db.executescript("""
                CREATE TABLE IF NOT EXISTS automation_meta (
                    scope TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
                    PRIMARY KEY(scope, key)
                );
                CREATE TABLE IF NOT EXISTS automation_seen (
                    scope TEXT NOT NULL, source TEXT NOT NULL, item_id TEXT NOT NULL,
                    PRIMARY KEY(scope, source, item_id)
                );
                CREATE TABLE IF NOT EXISTS automation_notifications (
                    id TEXT PRIMARY KEY, scope TEXT NOT NULL, kind TEXT NOT NULL,
                    payload TEXT NOT NULL, due REAL NOT NULL, expires REAL NOT NULL,
                    state TEXT NOT NULL, batch_id TEXT, created REAL NOT NULL, updated REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS automation_due
                    ON automation_notifications(scope, state, due);
                CREATE TABLE IF NOT EXISTS automation_batches (
                    id TEXT PRIMARY KEY, scope TEXT NOT NULL, state TEXT NOT NULL,
                    session_id TEXT, error TEXT, created REAL NOT NULL, updated REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS reminder_google_outbox (
                    reminder_id TEXT NOT NULL, revision INTEGER NOT NULL, job TEXT NOT NULL,
                    state TEXT NOT NULL, attempts INTEGER NOT NULL, available REAL NOT NULL, scope TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(reminder_id,revision)
                );
                CREATE INDEX IF NOT EXISTS reminder_google_due ON reminder_google_outbox(state,available);
            """)
            # Upgrade the existing queue in place; never replace existing call history.
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(automation_notifications)")}
            if "revision" not in columns:
                db.execute("ALTER TABLE automation_notifications ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
            if 'source_key' not in columns:
                db.execute('ALTER TABLE automation_notifications ADD COLUMN source_key TEXT')
                for row in db.execute('SELECT id,payload FROM automation_notifications').fetchall():
                    identity = reminder_source_identity(json.loads(row['payload']))
                    if identity:
                        db.execute('UPDATE automation_notifications SET source_key=? WHERE id=?', (identity, row['id']))
            db.execute('CREATE INDEX IF NOT EXISTS automation_link ON automation_notifications(scope,kind,source_key,state)')
            batch_columns = {row['name'] for row in db.execute('PRAGMA table_info(automation_batches)')}
            if 'recoverable' not in batch_columns:
                db.execute('ALTER TABLE automation_batches ADD COLUMN recoverable INTEGER NOT NULL DEFAULT 0')
            sync_columns = {row['name'] for row in db.execute('PRAGMA table_info(reminder_google_outbox)')}
            if 'scope' not in sync_columns:
                db.execute("ALTER TABLE reminder_google_outbox ADD COLUMN scope TEXT NOT NULL DEFAULT ''")
                db.execute("UPDATE reminder_google_outbox SET scope=COALESCE((SELECT scope FROM automation_notifications "
                           "WHERE id=reminder_google_outbox.reminder_id),'')")
            db.execute("""CREATE TABLE IF NOT EXISTS reminder_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reminder_id TEXT NOT NULL REFERENCES automation_notifications(id),
                revision INTEGER NOT NULL, action TEXT NOT NULL,
                before_data TEXT NOT NULL, after_data TEXT NOT NULL, created REAL NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS reminder_history_item ON reminder_history(reminder_id,id)")
            db.execute("""CREATE VIEW IF NOT EXISTS reminders AS
                SELECT id,scope,kind AS source,payload,due AS remind_at,expires,state AS status,
                       revision,batch_id,created,updated FROM automation_notifications""")
        if not self.dsn:
            os.chmod(path, 0o600)

    def get(self, scope, key, default=None):
        with self.connection() as db:
            row = db.execute("SELECT value FROM automation_meta WHERE scope=? AND key=?", (scope, key)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, scope, key, value):
        with self.connection() as db:
            db.execute("INSERT INTO automation_meta VALUES (?, ?, ?) ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value",
                       (scope, key, json.dumps(value)))

    @staticmethod
    def _enqueue(db, scope, kind, item_id, payload, due, expires, now):
        key = hashlib.sha256(json.dumps([scope, kind, item_id]).encode()).hexdigest()
        identity = reminder_source_identity(payload)
        if identity:
            override = db.execute("SELECT value FROM automation_meta WHERE scope=? AND key=?", (scope, "reminder_override:" + identity)).fetchone()
            if override:
                override = json.loads(override[0])
                if override["until"] > now and override["id"] != key:
                    return None
        payload = {**payload, "reminder_id": key}
        created = db.execute("""INSERT OR IGNORE INTO automation_notifications
            (id,scope,kind,payload,due,expires,state,batch_id,created,updated,source_key)
            VALUES (?, ?, ?, ?, ?, ?, 'pending', NULL, ?, ?, ?)""",
            (key, scope, kind, json.dumps(payload), due, expires, now, now, identity)).rowcount
        if created:
            Database.audit(db, key, 1, "created", None, {"due": due, "state": "pending", "payload": payload}, now)
        return key

    def enqueue(self, scope, kind, item_id, payload, due, expires, now):
        with self.connection() as db:
            return self._enqueue(db, scope, kind, item_id, payload, due, expires, now)

    def sync_source(self, scope, kind, item_id, payload, due, expires, now, *, create=True):
        identity = reminder_source_identity(payload)
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            locking = ' FOR UPDATE' if self.dsn else ''
            rows = db.execute('SELECT * FROM automation_notifications WHERE scope=? AND kind=? AND source_key=? '
                              "ORDER BY CASE WHEN state='pending' THEN 0 ELSE 1 END,created DESC" + locking,
                              (scope, kind, identity)).fetchall()
            for row in rows:
                old = json.loads(row['payload'])
                if row['state'] != 'pending':
                    if item_id is not None and old.get('source_schedule_key') == item_id:
                        return
                    continue
                if old.get('google_sync') == 'pending':
                    return
                if due is None:
                    db.execute("UPDATE automation_notifications SET state='canceled',revision=revision+1,updated=? WHERE id=?", (now, row['id']))
                    self.audit(db, row['id'], row['revision'] + 1, 'google_removed', {'state': 'pending'}, {'state': 'canceled'}, now)
                else:
                    changes = {key: value for key, value in payload.items() if key not in old.get('local_fields', [])}
                    updated = {**old, **changes, 'source_schedule_key': item_id}
                    date_anchor = old.get('synced_local_date')
                    remote_date = payload.get('due_date') or payload.get('start', {}).get('date')
                    if date_anchor and remote_date and date_anchor != remote_date:
                        updated.pop('synced_local_date', None)
                        updated['schedule_overridden'] = False
                    if updated.get('schedule_overridden'):
                        due, expires = row['due'], row['expires']
                    if updated != old or due != row['due'] or expires != row['expires']:
                        db.execute('UPDATE automation_notifications SET payload=?,due=?,expires=?,revision=revision+1,updated=? WHERE id=?',
                                   (json.dumps(updated), due, expires, now, row['id']))
                        self.audit(db, row['id'], row['revision'] + 1, 'google_updated', {'due': row['due']}, {'due': due}, now)
                return
            if create and due is not None:
                self._enqueue(db, scope, kind, item_id, {**payload, 'source_schedule_key': item_id}, due, expires, now)

    def scheduled_links(self, scope):
        with self.connection() as db:
            rows = db.execute("SELECT kind,payload FROM automation_notifications WHERE scope=? AND state='pending' "
                              "AND kind IN ('task_due','calendar_due')", (scope,)).fetchall()
        return [(row['kind'], json.loads(row['payload'])) for row in rows]

    def google_sync_due(self, now):
        with self.connection() as db:
            return db.execute("SELECT 1 FROM reminder_google_outbox WHERE state IN ('pending','running') AND available<=? LIMIT 1",
                              (now,)).fetchone() is not None

    def observe_tasks(self, scope, source, records, now, *, notify_initial=False):
        """Baseline and new-item notifications commit together, including across restarts."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            initialized = db.execute("SELECT 1 FROM automation_meta WHERE scope=? AND key=?", (scope, "baseline:" + source)).fetchone()
            for item_id, payload in records:
                new = db.execute("INSERT OR IGNORE INTO automation_seen VALUES (?, ?, ?)", (scope, source, item_id)).rowcount
                if (initialized or notify_initial) and new and payload is not None:
                    self._enqueue(db, scope, "new_task", source + ":" + item_id, payload, now, now + 86400, now)
            db.execute("INSERT OR IGNORE INTO automation_meta VALUES (?, ?, 'true')", (scope, "baseline:" + source))

    def pending(self, scope, now, limit=20):
        with self.connection() as db:
            db.execute("UPDATE automation_notifications SET state='expired', updated=? WHERE scope=? AND state='pending' AND expires<=?", (now, scope, now))
            rows = db.execute("SELECT * FROM automation_notifications n WHERE scope=? AND state='pending' AND due<=? AND expires>? "
                              "AND NOT EXISTS (SELECT 1 FROM reminder_google_outbox o WHERE o.reminder_id=n.id AND o.state IN ('pending','running')) "
                              "ORDER BY due,created,id LIMIT ?",
                              (scope, now, now, limit)).fetchall()
        return [{**dict(row), "payload": {**json.loads(row["payload"]), "reminder_id": row["id"], "reminder_revision": row["revision"]}} for row in rows]

    def cancel(self, notification_id, now):
        with self.connection() as db:
            db.execute("UPDATE automation_notifications SET state='canceled', updated=? WHERE id=? AND state='pending'", (now, notification_id))

    def claim_batch(self, scope, notification_ids, now, *, expected_revisions=None):
        if not notification_ids:
            return None
        batch = "auto_" + uuid4().hex
        with self.connection() as db:
            if not self.dsn:
                db.execute("BEGIN IMMEDIATE")
            locking = ' FOR UPDATE SKIP LOCKED' if self.dsn else ''
            for notification_id in sorted(notification_ids):
                row = db.execute("SELECT state,scope,expires,due,revision FROM automation_notifications n WHERE id=? "
                                 "AND NOT EXISTS (SELECT 1 FROM reminder_google_outbox o WHERE o.reminder_id=n.id AND o.state IN ('pending','running'))" + locking,
                                 (notification_id,)).fetchone()
                if (not row or row["state"] != "pending" or row["scope"] != scope or row["expires"] <= now
                        or row["due"] > now or (expected_revisions is not None and row["revision"] != expected_revisions.get(notification_id))):
                    return None
            db.execute("INSERT INTO automation_batches (id,scope,state,created,updated,recoverable) VALUES (?, ?, 'dispatching', ?, ?, 1)",
                       (batch, scope, now, now))
            for notification_id in notification_ids:
                db.execute("UPDATE automation_notifications SET state='dispatching', batch_id=?, updated=? WHERE id=?", (batch, now, notification_id))
        return batch

    def finish_batch(self, batch_id, state, now, *, session_id=None, error=None):
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE automation_batches SET state=?,session_id=COALESCE(?,session_id),error=?,updated=? WHERE id=?", (state, session_id, error, now, batch_id))
            if state == "deferred":
                db.execute("UPDATE automation_notifications SET state='pending',batch_id=NULL,updated=? WHERE batch_id=?", (now, batch_id))
            else:
                for row in db.execute("SELECT id,revision,state FROM automation_notifications WHERE batch_id=?", (batch_id,)).fetchall():
                    if row["state"] != state:
                        self.audit(db, row["id"], row["revision"], "delivery_" + state, {"state": row["state"]}, {"state": state, "batch_id": batch_id, "session_id": session_id}, now)
                db.execute("UPDATE automation_notifications SET state=?,updated=? WHERE batch_id=?", (state, now, batch_id))

    def recover(self, now):
        """A crashed dispatch may have placed a call. Never automatically redial it."""
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE automation_notifications SET state='uncertain',updated=? WHERE state='dispatching'", (now,))
            db.execute("UPDATE automation_batches SET state='uncertain',error='Service stopped during dispatch; inspect call logs before retrying.',updated=? WHERE state='dispatching'", (now,))

    def active_batches(self, scope):
        with self.connection() as db:
            return [dict(x) for x in db.execute("SELECT * FROM automation_batches WHERE scope=? AND state IN ('dispatching','dispatched','active','uncertain')", (scope,))]

    def summary(self):
        with self.connection() as db:
            counts = {x["state"]: x["n"] for x in db.execute("SELECT state,COUNT(*) AS n FROM automation_notifications GROUP BY state")}
            batches = [dict(x) for x in db.execute("SELECT id,state,session_id,error,created,updated FROM automation_batches ORDER BY created DESC LIMIT 5")]
        return {"notifications": counts, "recent_batches": batches, "monitor": self.get("runtime", "status", {})}
