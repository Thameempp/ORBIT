"""Poll Google for new items and due reminders, then dispatch the Orbit SIP worker."""

import argparse
import asyncio
import fcntl
import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import date, datetime, time as day_time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from config import BACKEND_DIR
from services.automation_store import AutomationStore
from services.call_store import DuplicateCallError
from services.gmail import GmailService
from services.google_auth import GoogleIntegrationError, GoogleSettings
from services.google_calendar import GoogleCalendarService
from services.google_client import GoogleClient, resource_id
from services.google_tasks import GoogleTasksService
from services.outbound_store import OutboundStore
from services.phone_verification import PhoneVerificationError, UnverifiedRecipientError
from services.sip_calls import initiate_sip_call
from services.sip_config import SIPSettings

logger = logging.getLogger("uvicorn.error.orbit.automation")


@dataclass(frozen=True)
class AutomationSettings:
    enabled: bool
    state_db: Path
    poll_seconds: int = 10
    calendar_lead_minutes: int = 15
    task_reminder_hour: int = 9
    call_interval_seconds: int = 30
    batch_size: int = 3
    email_query: str = ""

    @classmethod
    def from_env(cls):
        load_dotenv(BACKEND_DIR / ".env")
        enabled = os.getenv("ORBIT_AUTOMATION_ENABLED", "false").strip().lower()
        if enabled not in {"true", "false"}:
            raise ValueError("ORBIT_AUTOMATION_ENABLED must be true or false.")
        path = Path(os.getenv("ORBIT_AUTOMATION_STATE_DB") or "var/automation.sqlite3")
        if not path.is_absolute():
            path = BACKEND_DIR / path
        values = {}
        for field, key, default, low, high in (
            ("poll_seconds", "ORBIT_AUTOMATION_POLL_SECONDS", 10, 5, 3600),
            ("calendar_lead_minutes", "ORBIT_CALENDAR_REMINDER_MINUTES", 15, 1, 120),
            ("task_reminder_hour", "ORBIT_TASK_REMINDER_HOUR", 9, 0, 23),
            ("call_interval_seconds", "ORBIT_AUTOMATION_CALL_INTERVAL_SECONDS", 30, 5, 86400),
            ("batch_size", "ORBIT_AUTOMATION_BATCH_SIZE", 3, 1, 10),
        ):
            try:
                value = int(os.getenv(key) or default)
            except ValueError:
                raise ValueError(f"{key} must be an integer.") from None
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low} and {high}.")
            values[field] = value
        return cls(enabled == "true", path, email_query=os.getenv("ORBIT_AUTOMATION_EMAIL_QUERY", "").strip(), **values)


class AutomationMonitor:
    def __init__(self, settings=None, google=None, *, store=None, client=None, dial=None):
        self.settings = settings or AutomationSettings.from_env()
        self.google = google or GoogleSettings.from_env()
        self.store = store or AutomationStore(self.settings.state_db)
        self.client = client or GoogleClient(self.google)
        self.gmail = GmailService(self.client)
        self.tasks = GoogleTasksService(self.client)
        self.calendar = GoogleCalendarService(self.client)
        self.dial = dial or initiate_sip_call
        self.scope = None

    def report(self, state, now, **details):
        self.store.set("runtime", "status", {"state": state, "heartbeat": now, **details})

    async def pages(self, fetch, key):
        token, seen, items = "", set(), []
        while True:
            result = await fetch(token)
            items.extend(result.get(key, []))
            token = result.get("next_page_token")
            if not token:
                return items
            if token in seen:
                raise GoogleIntegrationError("Google repeated a page token; this source will be checked again next poll.")
            seen.add(token)

    async def poll_email(self, now):
        timestamp = now.timestamp()
        baseline = self.store.get(self.scope, "email_started")
        if baseline is None:
            self.store.set(self.scope, "email_started", timestamp)
            self.store.set(self.scope, "email_cursor", timestamp)
            return
        cursor = self.store.get(self.scope, "email_cursor", baseline)
        after = int(max(baseline, cursor - 300, timestamp - 86400))
        query = f"in:inbox after:{after} before:{int(timestamp) + 1}"
        if self.settings.email_query:
            query += " (" + self.settings.email_query + ")"
        messages = await self.pages(lambda token: self.gmail.list_messages(query, 20, token), "messages")
        for message in messages:
            received = int(message.get("internal_date") or 0) / 1000
            if received <= baseline or received < timestamp - 86400 or "INBOX" not in message.get("labels", []):
                continue
            self.store.enqueue(self.scope, "new_email", message["id"], {
                "kind": "new_email", "message_id": message["id"],
                "subject": message.get("subject", "")[:200], "from": message.get("from", "")[:200],
            }, timestamp, received + 86400, timestamp)
        # Advance only after all pages and queue writes succeeded. Overlap covers indexing delay.
        self.store.set(self.scope, "email_cursor", timestamp)

    async def poll_tasks(self, now):
        timestamp = now.timestamp()
        local = now.astimezone(ZoneInfo(self.google.timezone))
        initialized = self.store.get(self.scope, "tasks_initialized", False)
        lists = await self.pages(lambda token: self.tasks.list_task_lists(20, token), "task_lists")
        for task_list in lists:
            list_id = task_list["id"]
            items = await self.pages(lambda token: self.tasks.list_tasks(list_id, 20, True, token), "tasks")
            records = []
            for task in items:
                pending = task.get("status") == "needsAction"
                payload = {"kind": "new_task", "task_id": task["id"], "task_list_id": list_id,
                           "title": task.get("title", "")[:200]}
                records.append((task["id"], payload if pending else None))
                if not pending or not task.get("due"):
                    continue
                due_date = date.fromisoformat(task["due"][:10])
                if due_date > local.date() or local.hour < self.settings.task_reminder_hour:
                    continue
                expires = datetime.combine(local.date() + timedelta(days=1), day_time(), tzinfo=local.tzinfo)
                key = json.dumps([list_id, task["id"], due_date.isoformat(), local.date().isoformat()])
                self.store.enqueue(self.scope, "task_due", key, {
                    **payload, "kind": "task_due", "due_date": due_date.isoformat(), "reminder_date": local.date().isoformat(),
                }, timestamp, expires.timestamp(), timestamp)
            self.store.observe_tasks(self.scope, "tasks:" + list_id, records, timestamp, notify_initial=initialized)
        self.store.set(self.scope, "tasks_initialized", True)

    def event_alarm(self, event):
        start = event.get("start", {})
        if start.get("dateTime"):
            begins = datetime.fromisoformat(start["dateTime"].replace("Z", "+00:00"))
            if begins.tzinfo is None:
                raise ValueError("Google calendar event is missing a UTC offset.")
            return begins - timedelta(minutes=self.settings.calendar_lead_minutes), begins
        if start.get("date"):
            zone = ZoneInfo(self.google.timezone)
            begins = datetime.combine(date.fromisoformat(start["date"]), day_time(self.settings.task_reminder_hour), tzinfo=zone)
            ends = date.fromisoformat(event["end"]["date"])
            return begins, datetime.combine(ends, day_time(), tzinfo=zone)
        raise ValueError("Google calendar event has no start date.")

    async def poll_calendar(self, now):
        events = await self.pages(lambda token: self.calendar.list_events(now, now + timedelta(days=1), 20, token), "events")
        for event in events:
            if event.get("status") == "cancelled":
                continue
            alarm, expires = self.event_alarm(event)
            if alarm <= now < expires:
                start = event["start"]
                key = json.dumps([self.google.calendar_id, event["id"], start], sort_keys=True)
                self.store.enqueue(self.scope, "calendar_due", key, {
                    "kind": "calendar_due", "event_id": event["id"], "calendar_id": self.google.calendar_id,
                    "summary": event.get("summary", "")[:200], "start": start,
                }, alarm.timestamp(), expires.timestamp(), now.timestamp())

    async def still_relevant(self, item, now):
        data, kind = item["payload"], item["kind"]
        if kind == "manual_reminder":
            return True
        try:
            if kind == "new_email":
                value = await self.client.request("gmail", "GET", "/messages/" + resource_id(data["message_id"]), params={"format": "metadata"})
                labels = value.get("labelIds", [])
                return ("TRASH" not in labels and "SPAM" not in labels) if data.get("schedule_overridden") else "INBOX" in labels
            if kind in {"new_task", "task_due"}:
                value = await self.client.request("tasks", "GET", "/lists/" + resource_id(data["task_list_id"]) + "/tasks/" + resource_id(data["task_id"]))
                if value.get("status") != "needsAction" or value.get("deleted"):
                    return False
                if kind == "task_due" and not data.get("schedule_overridden"):
                    return (value.get("due", "")[:10] == data["due_date"] and
                            now.astimezone(ZoneInfo(self.google.timezone)).date().isoformat() == data["reminder_date"])
                return True
            value = await self.client.request("calendar", "GET", "/calendars/" + resource_id(data["calendar_id"]) + "/events/" + resource_id(data["event_id"]))
            if value.get("status") == "cancelled":
                return False
            if data.get("schedule_overridden"):
                return True
            if value.get("start") != data["start"]:
                return False
            alarm, expires = self.event_alarm(value)
            return alarm <= now < expires
        except GoogleIntegrationError as error:
            if "not found or is inaccessible" in str(error):
                return False
            raise

    def call_blocked(self, now):
        if self.store.get(self.scope, "dispatch_uncertain", False):
            return "An earlier automation dispatch is uncertain. Inspect call logs before resuming automatic calls."
        last = self.store.get("runtime", "last_call_attempt", 0)
        if now.timestamp() - last < self.settings.call_interval_seconds:
            return "Waiting for the interval between notification calls."
        sip = SIPSettings.from_env()
        calls = OutboundStore(sip.state_db)
        with calls.connection() as db:
            rows = db.execute("SELECT session_id FROM outbound_sessions WHERE status IN ('connecting','dialing','active','unknown')").fetchall()
        for row in rows:
            session = calls.session(row["session_id"])
            if session.get("phone_number") == self.google.owner_phone and session["status"] in {"connecting", "dialing", "active", "unknown"}:
                return "An existing call is active or unresolved; no overlapping call will be placed."
        return None

    def reconcile(self, now):
        batches = self.store.active_batches(self.scope)
        if not batches:
            return
        calls = OutboundStore(SIPSettings.from_env().state_db)
        for batch in batches:
            session = calls.session(batch["session_id"]) if batch["session_id"] else None
            if not session:
                self.store.finish_batch(batch["id"], "uncertain", now.timestamp(), error="Saved call session is missing; inspect call logs.")
                self.store.set(self.scope, "dispatch_uncertain", True)
            elif session["status"] in {"active", "completed", "failed", "unknown"}:
                state = "uncertain" if session["status"] == "unknown" else session["status"]
                self.store.finish_batch(batch["id"], state, now.timestamp(), error=session.get("error"))
                if state == "uncertain":
                    self.store.set(self.scope, "dispatch_uncertain", True)

    @staticmethod
    def greeting(items):
        # Item details stay in context; wait for the person's response first.
        return "Hi, it's Orbit. Have you got a moment for a quick update?"

    async def dispatch(self, now):
        if self.store.get("runtime", "paused", False):
            return {"dispatch": "paused"}
        items = self.store.pending(self.scope, now.timestamp())
        if not items:
            return {"dispatch": "idle"}
        blocked = self.call_blocked(now)
        if blocked:
            return {"dispatch": "waiting", "reason": blocked}
        selected = []
        for item in items:
            if await self.still_relevant(item, now):
                selected.append(item)
                if len(selected) >= self.settings.batch_size:
                    break
            else:
                self.store.cancel(item["id"], now.timestamp())
        # The switch may change while Google relevance checks are awaiting I/O.
        if self.store.get("runtime", "paused", False):
            return {"dispatch": "paused"}
        batch = self.store.claim_batch(self.scope, [x["id"] for x in selected], now.timestamp(),
                                       expected_revisions={x["id"]: x["revision"] for x in selected})
        if not batch:
            return {"dispatch": "idle"}
        try:
            result = await self.dial(
                self.google.owner_phone, idempotency_key=batch, greeting=self.greeting(selected),
                reminder_context=[x["payload"] for x in selected],
                recipient_cooldown_seconds=self.settings.call_interval_seconds,
            )
        except (DuplicateCallError, PhoneVerificationError, UnverifiedRecipientError, ValueError) as error:
            self.store.finish_batch(batch, "deferred", now.timestamp(), error=str(error))
            return {"dispatch": "waiting", "reason": str(error)}
        except BaseException:
            self.store.finish_batch(batch, "uncertain", now.timestamp(), error="Dispatch outcome uncertain; inspect LiveKit and carrier logs before retrying.")
            self.store.set(self.scope, "dispatch_uncertain", True)
            self.store.set("runtime", "last_call_attempt", now.timestamp())
            raise
        self.store.set("runtime", "last_call_attempt", now.timestamp())
        state = result.get("status")
        state = state if state in {"completed", "failed", "active"} else "dispatched"
        self.store.finish_batch(batch, state, now.timestamp(), session_id=result["session_id"])
        logger.info("Automatic notification dispatched batch=%s session_id=%s items=%d", batch, result["session_id"], len(selected))
        return {"dispatch": "accepted", "session_id": result["session_id"]}

    async def dispatch_local(self, now):
        previous_scope = self.scope
        self.scope = "manual:" + self.google.owner_phone
        try:
            with self.store.connection() as db:
                uncertain = db.execute("SELECT 1 FROM automation_batches WHERE scope=? AND state='uncertain' LIMIT 1", (self.scope,)).fetchone()
            if uncertain:
                self.store.set(self.scope, "dispatch_uncertain", True)
            self.reconcile(now)
            return await self.dispatch(now)
        finally:
            self.scope = previous_scope

    async def tick(self, now=None):
        now = now or datetime.now(timezone.utc)
        if not self.settings.enabled:
            self.report("disabled", now.timestamp())
            return
        if self.store.get("runtime", "paused", False):
            self.report("paused", now.timestamp())
            return
        if not self.google.owner_phone:
            self.report("waiting_for_owner_number", now.timestamp())
            return
        local_result = await self.dispatch_local(now)
        if not self.google.token_file.is_file():
            self.report("waiting_for_google", now.timestamp(), google_reason="Follow GOOGLE_SETUP.md and open /api/v1/google/connect in Orbit.",
                        local_reminders_enabled=True, **local_result)
            return
        profile = await self.client.request("gmail", "GET", "/profile")
        if not profile.get("emailAddress"):
            raise GoogleIntegrationError("Google account identity could not be confirmed.")
        self.scope = hashlib.sha256(json.dumps([
            profile["emailAddress"], self.google.owner_phone, self.google.calendar_id, self.settings.email_query,
        ]).encode()).hexdigest()
        # Recovery may have retained an uncertain batch from a crashed process.
        with self.store.connection() as db:
            uncertain = db.execute("SELECT 1 FROM automation_batches WHERE scope=? AND state='uncertain' LIMIT 1", (self.scope,)).fetchone()
        if uncertain:
            self.store.set(self.scope, "dispatch_uncertain", True)
        self.reconcile(now)
        errors = {}
        async def poll_source(name, poll):
            try:
                await poll(now)
            except (GoogleIntegrationError, ValueError) as error:
                errors[name] = str(error)
        await asyncio.gather(*(poll_source(name, poll) for name, poll in (
            ("gmail", self.poll_email), ("tasks", self.poll_tasks), ("calendar", self.poll_calendar),
        )))
        # Revalidate each queued item even if another source failed this poll.
        result = await self.dispatch(now)
        self.report("monitoring", now.timestamp(), source_errors=errors, local_dispatch=local_result, **result)

    async def run(self):
        lock_path = self.settings.state_db.with_suffix(".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with open(lock_path, "a+") as lock:
            os.fchmod(lock.fileno(), 0o600)
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                logger.info("Another Orbit process already runs the automation monitor.")
                return
            self.store.recover(time.time())
            logger.info("Orbit automatic Google notifications enabled; polling every %d seconds.", self.settings.poll_seconds)
            last_error = None
            try:
                if isinstance(self.client, GoogleClient):
                    await self.client.open()
                while True:
                    started = time.monotonic()
                    try:
                        await self.tick()
                        last_error = None
                    except Exception as error:
                        message = str(error) if isinstance(error, (GoogleIntegrationError, ValueError)) else "Automation error; inspect local logs. No automatic retry of uncertain calls."
                        self.report("error", time.time(), reason=message)
                        if message != last_error:
                            logger.warning("Orbit automation: %s", message)
                        last_error = message
                    await asyncio.sleep(max(0.1, self.settings.poll_seconds - (time.monotonic() - started)))
            finally:
                if isinstance(self.client, GoogleClient):
                    await self.client.aclose()
                self.report("stopped", time.time())
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def automation_status():
    settings = AutomationSettings.from_env()
    google = GoogleSettings.from_env()
    saved = AutomationStore(settings.state_db).summary() if settings.state_db.exists() else {}
    heartbeat = saved.get("monitor", {}).get("heartbeat", 0)
    paused = AutomationStore(settings.state_db).get("runtime", "paused", False) if settings.state_db.exists() else False
    return {"enabled": settings.enabled, "paused": paused, "google_authorized": google.token_file.is_file(),
            "owner_phone_configured": bool(google.owner_phone), "poll_seconds": settings.poll_seconds,
            "calendar_reminder_minutes": settings.calendar_lead_minutes, "task_reminder_hour": settings.task_reminder_hour,
            "timezone": google.timezone, "call_interval_seconds": settings.call_interval_seconds,
            "heartbeat_recent": time.time() - heartbeat < max(settings.poll_seconds * 3, 120), **saved}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="Run the monitor (can place automatic calls). Usually started by FastAPI.")
    mode.add_argument("--check", action="store_true", help="Inspect configuration and saved state without polling or calling.")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    if args.run:
        asyncio.run(AutomationMonitor().run())
    else:
        print(json.dumps(automation_status(), indent=2))
