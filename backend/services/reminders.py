"""Editable reminders backed by the same SQLite queue the automatic caller uses."""

import json
import time
from datetime import datetime, time as day_time, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

from database import database_path
from models import DELIVERY_STATES, reminder_record, reminder_source_identity
from schemas import ReminderCreate, ReminderUpdate
from services.automation_store import AutomationStore
from services.google_auth import GoogleSettings


class ReminderNotFound(ValueError):
    pass


class ReminderConflict(ValueError):
    pass


class ReminderService:
    def __init__(self, store=None, *, timezone_name=None, owner_phone=None):
        self.store = store or AutomationStore(database_path())
        google = GoogleSettings.from_env() if timezone_name is None or owner_phone is None else None
        self.timezone = timezone_name or google.timezone
        self.owner_phone = owner_phone if owner_phone is not None else google.owner_phone

    @staticmethod
    def future(value, now):
        if value.tzinfo is None or value.utcoffset() is None or value.timestamp() <= now:
            raise ValueError("remind_at must be in the future and include a UTC offset, such as +05:30.")

    def get(self, reminder_id):
        with self.store.connection() as db:
            row = db.execute("SELECT * FROM automation_notifications WHERE id=?", (reminder_id,)).fetchone()
        if not row:
            raise ReminderNotFound("Reminder not found.")
        return reminder_record(row, self.timezone)

    def list(self, *, status=None, query="", limit=20, offset=0):
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("limit must be 1-100 and offset must be nonnegative.")
        clauses, values = [], []
        if status:
            if status not in DELIVERY_STATES:
                raise ValueError("Unknown reminder status.")
            states = DELIVERY_STATES[status]
            clauses.append("state IN (" + ",".join("?" for _ in states) + ")")
            values.extend(states)
        if query:
            clauses.append("instr(lower(payload),lower(?))>0")
            values.append(query)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self.store.connection() as db:
            total = db.execute("SELECT COUNT(*) FROM automation_notifications" + where, values).fetchone()[0]
            rows = db.execute("SELECT * FROM automation_notifications" + where + " ORDER BY due,id LIMIT ? OFFSET ?", [*values, limit, offset]).fetchall()
        return {"reminders": [reminder_record(row, self.timezone) for row in rows], "total": total,
                "next_offset": offset + limit if offset + limit < total else None}

    def create(self, payload: ReminderCreate, *, now=None):
        now = time.time() if now is None else now
        if not self.owner_phone:
            raise ValueError("Set GOOGLE_OWNER_PHONE_NUMBER before scheduling a phone reminder.")
        self.future(payload.remind_at, now)
        reminder_id = self.store.enqueue("manual:" + self.owner_phone, "manual_reminder", uuid4().hex, {
            "kind": "manual_reminder", "title": payload.title, "notes": payload.notes,
        }, payload.remind_at.timestamp(), payload.remind_at.timestamp() + 86400, now)
        return self.get(reminder_id)

    def change(self, reminder_id, *, expected_revision, action, payload=None, minutes=None, sync_google=False, now=None):
        now = time.time() if now is None else now
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            locking = ' FOR UPDATE' if self.store.dsn else ''
            row = db.execute("SELECT * FROM automation_notifications WHERE id=?" + locking, (reminder_id,)).fetchone()
            if not row:
                raise ReminderNotFound("Reminder not found.")
            if row["revision"] != expected_revision:
                raise ReminderConflict("Reminder changed. Fetch its latest revision before updating it.")
            if row["state"] == "uncertain":
                raise ReminderConflict("The previous call outcome is uncertain. Reconcile its call logs before scheduling another call.")
            before = reminder_record(row, self.timezone)
            data, due, expires, state, batch_id = json.loads(row["payload"]), row["due"], row["expires"], row["state"], row["batch_id"]
            if data.get('google_sync') == 'pending':
                raise ReminderConflict('Wait for the previous Google sync before editing this reminder.')
            changes = {}
            target = None
            if action in {"update", "snooze"}:
                if action == "snooze":
                    if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= 43200:
                        raise ValueError("Snooze minutes must be between 1 and 43200.")
                    target = datetime.fromtimestamp(now, timezone.utc) + timedelta(minutes=minutes)
                else:
                    changes = payload.model_dump(exclude_unset=True, exclude={"expected_revision", "sync_google"})
                    target = changes.pop("remind_at", None)
                    data.update(changes)
                if target is not None:
                    self.future(target, now)
                    due, expires, state, batch_id = target.timestamp(), target.timestamp() + 86400, "pending", None
                    data["schedule_overridden"] = True
                    data.pop('synced_local_date', None)
                    identity = reminder_source_identity(data)
                    if identity:
                        local_target = target.astimezone(ZoneInfo(self.timezone))
                        until = datetime.combine(local_target.date() + timedelta(days=1), day_time(), tzinfo=local_target.tzinfo).timestamp()
                        db.execute("INSERT INTO automation_meta VALUES (?,?,?) ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value",
                                   (row["scope"], "reminder_override:" + identity, json.dumps({"until": until, "id": reminder_id})))
                        # Retire other queued default alerts for this same Google item.
                        for sibling in db.execute("SELECT * FROM automation_notifications WHERE scope=? AND state='pending' AND id<>?", (row["scope"], reminder_id)).fetchall():
                            if reminder_source_identity(json.loads(sibling["payload"])) == identity:
                                db.execute("UPDATE automation_notifications SET state='canceled',updated=? WHERE id=?", (now, sibling["id"]))
                                self.store.audit(db, sibling["id"], sibling["revision"], "superseded", {"state": "pending"}, {"state": "canceled", "replacement_id": reminder_id}, now)
                if not sync_google and changes:
                    data['local_fields'] = sorted(set(data.get('local_fields', [])) | set(changes))
                elif state in {"dispatching", "dispatched", "active"}:
                    raise ReminderConflict("The reminder is already in a call. Supply a new remind_at to schedule a follow-up.")
            elif action in {"complete", "cancel"}:
                state, batch_id = ("done" if action == "complete" else "canceled"), None
            else:
                raise ValueError("Unknown reminder action.")
            revision = row["revision"] + 1
            if sync_google:
                from services.reminder_google_sync import queue_change

                queue_change(db, reminder_id, revision, data, action, changes, target, now, self.timezone, row['scope'])
            db.execute("UPDATE automation_notifications SET payload=?,due=?,expires=?,state=?,batch_id=?,revision=?,updated=? WHERE id=?",
                       (json.dumps(data), due, expires, state, batch_id, revision, now, reminder_id))
            changed = db.execute("SELECT * FROM automation_notifications WHERE id=?", (reminder_id,)).fetchone()
            after = reminder_record(changed, self.timezone)
            self.store.audit(db, reminder_id, revision, action, before, after, now)
        return {**after, "existing_call_may_continue": before["delivery_state"] in {"dispatching", "dispatched", "active"}}

    def update(self, reminder_id, payload: ReminderUpdate, *, now=None):
        return self.change(reminder_id, expected_revision=payload.expected_revision, action="update", payload=payload,
                           sync_google=payload.sync_google, now=now)

    def history(self, reminder_id, *, limit=50, offset=0):
        self.get(reminder_id)
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("limit must be 1-100 and offset must be nonnegative.")
        with self.store.connection() as db:
            rows = db.execute("SELECT * FROM reminder_history WHERE reminder_id=? ORDER BY id DESC LIMIT ? OFFSET ?", (reminder_id, limit, offset)).fetchall()
        return {"history": [{"id": x["id"], "revision": x["revision"], "action": x["action"],
                             "before": json.loads(x["before_data"]), "after": json.loads(x["after_data"]),
                             "created_at": datetime.fromtimestamp(x["created"], timezone.utc).isoformat()} for x in rows]}
